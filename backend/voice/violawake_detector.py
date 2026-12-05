#!/usr/bin/env python3
"""
Violawake Wake Word Detector

Drop-in replacement for PorcupineWakeWordDetector using the Violawake SDK
(custom ONNX head + OpenWakeWord backbone). Matches the same interface that
AudioEngine expects:

    - is_enabled() -> bool
    - sample_rate (property) -> int
    - frame_length (property) -> int
    - process_frame(audio_frame) -> (bool, Optional[str])
    - cleanup()

Engine-neutral since the Violawake migration (session 278). The detector loads
a custom ONNX wake head (the trained "Hey Iris" model) via
``violawake_sdk.WakeDetector(model=<path>)``.

Audit result (pin_4cbe8eb4afab): ``WakeDetector`` does NOT expose
``frame_length`` / ``sample_rate`` attributes, so this adapter hardcodes
320 samples / 16000 Hz per the spec.
"""

import logging
import os
import sys
from collections import deque
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# NO TORCH IN THE BACKEND (2026-10-27). violawake_sdk/vad.py imports the
# silero_vad PACKAGE at module level, and that package imports torch (the CUDA
# build: ~40 DLLs, 7-17 s warm, minutes on a cold disk). Every import of
# violawake_sdk loaded it on the iris-wake-audio-init thread while the rest of
# the boot ran; the backend died with a native access violation inside torch's
# _load_dll_libraries on 3 boots (2026-10-25 11:56 + 14:43, 2026-10-27 12:57;
# logs/crash_traceback.log). The VAD gate only ever ran Silero's ONNX model -
# torch only wrapped its arrays - so _SileroOnnxVAD below runs that same model
# with onnxruntime (already loaded for the wake head), and the package is
# kept out of this process: violawake's own "silero-vad not installed" branch
# (load_silero_vad = None) takes over. Nothing else in the backend imports it.
sys.modules.setdefault("silero_vad", None)

# Violawake / OpenWakeWord contract (verified in T0 audit):
# 16 kHz mono int16, 20 ms / 320-sample frames.
SAMPLE_RATE: int = 16000
FRAME_LENGTH: int = 320

# Default wake phrase label returned on detection.
WAKE_PHRASE: str = "Hey Iris"

# Detection threshold — MEASURED on the real microphone path (2026-10-07).
#
# The old 0.70 was measured with a synthetic TTS probe and is NOT reproducible.
# Live measurement, same waveform pushed through this same detector at five
# input levels spanning 25x (0.02 - 0.50 RMS):
#
#   "Hey Iris" (TTS) ........... 0.630 / 0.662 / 0.655 / 0.645 / 0.649
#   -> FLAT across level: the detector is not level-sensitive and there is NO
#      attenuation in the engine path (the same float32 frame feeds the wake
#      detector and the VAD). A live human utterance peaked at 0.594 with the
#      VAD reading RMS 0.2562 - i.e. the same place on the curve.
#   room / background noise (live, [WAKE-PROBE]) ... 0.227 - 0.544, usual 0.44-0.49
#
# So the phrase tops out near 0.59-0.65 and the OLD 0.70 bar sat ABOVE it: the
# wake word could never fire, at any volume, in any room. 0.55 sits between the
# measured noise peak (0.49) and the phrase peak (0.594) - tight by nature, so
# the streak gate (must hold above the bar across consecutive chunks, then
# release) is what filters clicks and transient noise, not the raw peak.
#
# The whole distribution had shifted down ~0.12 against the old comment while
# keeping its separation, so the FIX is the floor, not the model.
DEFAULT_THRESHOLD: float = 0.55

# The sensitivity control maps ONTO this band instead of being ignored below a
# floor. It was inverted as well as inert: `max(DEFAULT_THRESHOLD, sensitivity)`
# made a HIGHER "sensitivity" RAISE the bar, the opposite of the label, and
# anything under the floor did nothing at all (the stored value was 0.378 -> no
# effect). Now: sensitivity 0.0 = strictest (THRESHOLD_MAX), 1.0 = most
# sensitive (THRESHOLD_MIN). The 0.65 default lands on 0.555.
THRESHOLD_MIN: float = 0.45   # most sensitive end of the measured-safe band
THRESHOLD_MAX: float = 0.75   # strictest end (a little above the noise peak)


def threshold_for_sensitivity(sensitivity: float) -> float:
    """Map a 0.0-1.0 sensitivity onto the measured threshold band.

    Monotonically DECREASING in sensitivity, which is what the label promises:
    more sensitive = lower bar = fires more readily. Clamped to
    [THRESHOLD_MIN, THRESHOLD_MAX] so the control can never walk the bar into
    the room's own noise floor.
    """
    try:
        s = float(sensitivity)
    except (TypeError, ValueError):
        s = 0.65
    if s != s:  # NaN
        s = 0.65
    s = max(0.0, min(1.0, s))
    return THRESHOLD_MIN + (1.0 - s) * (THRESHOLD_MAX - THRESHOLD_MIN)

# ── Anti-retrigger / anti-false-positive guards ───────────────────────────
# The head's receptive window is ~720 ms, so one spoken "Hey Iris" holds the
# score above threshold across MANY consecutive 320-sample chunks. A plain
# "score > threshold" test therefore fires once per chunk: measured on
# 2026-09-01, a single utterance produced 18 detections in 290 ms (scores
# 0.702-0.721), each one re-entering AudioEngine's wake callback and
# restarting the VAD.
#
# These two guards collapse that burst to one trigger and reject loud
# transients, WITHOUT raising the threshold. The threshold cannot go up: the
# wake phrase's own live peak is only 0.748, so 0.70 is already a thin margin
# over the 0.599 worst-case background.
#
#   CONSECUTIVE_CHUNKS — the score must stay above threshold for this many
#     consecutive 320-sample chunks (~40 ms). A door slam, keyboard clack or
#     a speaker thump spikes one chunk and is gone; the wake phrase sustains.
#     The wake phrase produces 18+ consecutive hits, so 2 was too permissive:
#     transient room noises can sustain for 2-3 chunks.  8 (= ~256ms) filters
#     all non-speech transients while still catching the wake phrase with room
#     to spare: one utterance sustains 18+ consecutive hits, and the threshold
#     itself cannot rise (live peak 0.748 vs 0.70 floor), so chunk-count is the
#     only false-trigger lever. Raised 5 -> 8 live 2026-09-04 (loud-room falses).
#   COOLDOWN_SEC — after a detection, further detections are ignored for this
#     long. One utterance collapses to one trigger, and the activation chime
#     (which the mic hears) cannot re-fire the detector.
# HOW MANY CONSECUTIVE CHUNKS must sit above the bar before the streak ARMS.
# 2026-10-07: was 8 (320 ms). The loaded head is a TEMPORAL model - the SDK
# logs `Temporal model detected: seq_len=9`, so it already integrates ~360 ms
# of audio context before emitting ONE score. Requiring 8 further consecutive
# above-bar chunks demanded a second 320 ms of the same evidence, i.e. it
# re-asked a question the model had already answered, and the owner's bursty
# real speech could never satisfy it. Measured live at bar=0.540: a genuine
# attempt peaked 0.564 ABOVE the bar and still produced no detection, because
# a single chunk above the line is not a streak of 8. 4 chunks (~160 ms) is
# enough to reject a click while no longer double-counting the model's own
# temporal window. The streak is NOT the primary noise defence anyway - that
# is MIN_INPUT_RMS, which gates scores computed from silence.
CONSECUTIVE_CHUNKS: int = 4
COOLDOWN_SEC: float = 2.0
# A near miss needs 2 chunks above the bar: of 53 run=1 utterances in the
# 2026-10-25 21:58 log most were room/TV blips at peaks 0.55-0.62; the owner's
# short attempts reached runs of 2-3.
NEAR_MISS_MIN_RUN: int = 2
# ── The score does not discriminate; ENERGY and SHAPE must (2026-10-07) ────
#
# Captured trigger clips (logs/wake_triggers/) proved the peak score carries no
# information: a MOUSE CLICK scored 0.600, the owner's live voice 0.594, and a
# near-SILENT clip (peak 0.002 = -54 dBFS) also 0.594. Three unrelated sounds,
# one number. No threshold can separate them, so the gate now requires:
#
# 1. MIN_INPUT_RMS - real energy, as a FLOOR ONLY. The -54 dBFS clip scored
#    0.594 because the backbone seeds its mel buffer with np.ones (openWakeWord
#    does the same: `melspectrogram_buffer = np.ones((76, 32))` in reset()),
#    so after a quiet gap the first frames score high from no acoustic input.
#    This floor is deliberately LOW (digital silence only): at 0.010 it zeroed
#    67% of a real spoken phrase's chunks and broke the streak, i.e. it stopped
#    the wake word entirely. openWakeWord solves this properly with a Silero
#    VAD gate (vad_threshold, recommended 0.5) and by calling model.reset();
#    this constant is the poor stand-in until that is wired.
# 2. RELEASE_FLOOR derived from the bar - it used to be a fixed 0.65, coherent
#    while the bar was 0.70 but ABOVE the bar once the bar moved to 0.555, so
#    the two could disagree. It is now `bar - margin`.
# 3. NO shape gate. Requiring more consecutive chunks for weak input was tried
#    and removed: the head's score on speech is bursty (the longest run above
#    0.50 is ~4 chunks), so a longer streak rejected the wake word as surely
#    as it rejected the click.
MIN_INPUT_RMS: float = 0.002
RELEASE_FLOOR_MARGIN: float = 0.05
# Score above which a chunk counts as "part of an utterance" for the
# utterance-peak trace. Set well below the bar so a failing voice attempt is
# still reported - the point is to see how close a real phrase got.
UTTERANCE_TRACE_FLOOR: float = 0.20
# Silero speech-probability gate (2026-10-07). The wake score alone cannot
# reject a microphone tap: measured live, a tap peaks 0.72-0.76 and sustains
# ABOVE-bar runs of 18-26 chunks, while the owner's voice peaks 0.65-0.74.
# They overlap, and the tap OUTLASTS the voice, so neither the threshold, the
# streak, the energy floor, nor impulse/spectral features separate them
# (crest 2.94 vs 2.98, zcr 0.104 vs 0.113, flatness 0.0275 vs 0.0286 - all
# indistinguishable). Silero asks a different question - is this SPEECH? - and
# does separate them.
#
# THRESHOLD CALIBRATED FROM LIVE DATA, not from offline replay. An earlier
# value of 0.40 came from cold-start replay of the recorded clips and was
# WRONG: this model mis-scores from a cold start because its mel buffer is
# primed by continuous audio, so replay reads the taps as 0.221 mean and the
# phrase as 0.473 - both far above what the live values are.
#
# Live measured speech_mean over the qualifying streak:
#   microphone taps : 0.007 0.015 0.015 0.018 0.020 0.022 0.023 0.025 0.029 0.037 0.043
#   owner's voice   : 0.130 0.310 0.321 0.325 0.397   (0.397 was rejected at 0.40)
# So 0.15 rejects every measured tap with >3x margin and accepts the voice from
# 0.310 up. Setting 0.40 sat INSIDE the voice range and rejected the owner
# while the taps never approached it - the opposite of the intent.
VAD_SPEECH_MEAN_MIN: float = 0.15


class _SileroOnnxVAD:
    """Silero VAD on onnxruntime alone - the same packaged model
    (silero_vad/data/silero_vad.onnx) and the same windowing as
    ``violawake_sdk.vad.SileroVAD`` + ``silero_vad.utils_vad.OnnxWrapper``:
    512-sample windows at 16 kHz with a 64-sample context carried over, the
    (2, 1, 128) state carried over, int16 frames scaled to [-1, 1], short frames
    zero-padded, the maximum window probability returned. No torch."""

    _WINDOW = 512
    _CONTEXT = 64

    def __init__(self) -> None:
        import importlib.machinery

        import numpy as np
        import onnxruntime as ort

        # PathFinder reads the files without importing the package (it is
        # blocked in sys.modules above, and importing it would load torch).
        spec = importlib.machinery.PathFinder.find_spec("silero_vad")
        path = None
        if spec is not None and spec.submodule_search_locations:
            candidate = os.path.join(
                list(spec.submodule_search_locations)[0], "data", "silero_vad.onnx"
            )
            if os.path.isfile(candidate):
                path = candidate
        if path is None:
            # violawake[oww] installs openwakeword, which ships the same Silero
            # VAD model. PathFinder finds its files without importing torch,
            # so the no-torch guarantee still holds.
            spec = importlib.machinery.PathFinder.find_spec("openwakeword")
            if spec is not None and spec.submodule_search_locations:
                candidate = os.path.join(
                    list(spec.submodule_search_locations)[0],
                    "resources", "models", "silero_vad.onnx",
                )
                if os.path.isfile(candidate):
                    path = candidate
        if path is None:
            raise ImportError(
                "silero-vad model files not found (checked silero_vad/data "
                "and openwakeword/resources/models)"
            )
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self._np = np
        self._session = ort.InferenceSession(path, sess_options=opts, providers=["CPUExecutionProvider"])
        self._sr = np.array(SAMPLE_RATE, dtype=np.int64)
        self.reset()

    def reset(self) -> None:
        np = self._np
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, self._CONTEXT), dtype=np.float32)

    def process_frame(self, audio_bytes: bytes) -> float:
        """Speech probability 0.0-1.0 of one int16 PCM frame."""
        np = self._np
        if not isinstance(audio_bytes, (bytes, bytearray)) or len(audio_bytes) % 2:
            raise ValueError("audio_bytes must be int16 PCM bytes")
        pcm = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        probs = []
        for start in range(0, pcm.size, self._WINDOW):
            chunk = pcm[start:start + self._WINDOW]
            if chunk.size < self._WINDOW:
                chunk = np.pad(chunk, (0, self._WINDOW - chunk.size))
            x = np.concatenate([self._context, chunk[None, :]], axis=1)
            try:
                out, self._state = self._session.run(
                    None, {"input": x, "state": self._state, "sr": self._sr})
            except Exception as exc:  # noqa: BLE001 - the gate reads 0, as violawake's did
                logger.warning("[ViolawakeDetector] Silero ONNX VAD error (samples=%d): %s", pcm.size, exc)
                return 0.0
            self._context = x[:, -self._CONTEXT:]
            probs.append(float(out.reshape(-1)[0]))
        return max(probs, default=0.0)
#     collapse). Synthetic speech collapses to 0.576-0.589 on its first
#     below-threshold chunk (measured 2026-09-05, full and x0.3 gain).
#     BUT a live voice in a real room releases GRADUALLY (reverb tail):
#     observed live 2026-09-05, three true attempts released at
#     0.684-0.693 and a strict floor rejected all three. So a shallow cold
#     chunk (floor <= score <= threshold) does NOT disarm — it HOLDS the arm
#     awaiting either a collapse below the floor (fire) or a re-cross above
#     threshold (dither: the plateau never ended — reject). The 0.8 s window
#     still bounds the hold. The floor is DERIVED from the bar (bar - 0.05) and
#     is never a constant: as a fixed 0.65 it sat ABOVE the 0.555 bar and the
#     two could disagree (2026-10-07). dither is caught by the recross rule
#     instead of by depth.
#   REARM_QUIET_CHUNKS — after any fire or sustained-reject, this many
#     consecutive below-threshold 320-sample chunks (~0.5 s) must pass before
#     a new streak may arm. Bursty background (TV dialogue with pauses)
#     re-armed the old gate every 8 hot chunks and fired on every pause;
#     a genuine second phrase always has real silence before it (and the 2 s
#     cooldown covers the immediate repeat window anyway).
REARM_QUIET_CHUNKS: int = 25
#   PROFILER_MAX_THRESHOLD — ceiling for the SDK adaptive threshold (K4).
#     The profiler raises the bar only for frames near the noise floor
#     (quiet-room sustained mush, the 2026-09-04 false signature) and lowers
#     it toward the floor for clear speech. Floor stays DEFAULT_THRESHOLD
#     (0.70): in quiet conditions behavior is exactly today's, so no new
#     misses are possible there; x0.3-gain phrase still arms+fires (measured
#     2026-09-05), so 0.78 cannot clip real utterances either.
PROFILER_MAX_THRESHOLD: float = 0.78
#   RELEASE_WINDOW_SEC — after the streak gate passes, the score must drop
#     back below threshold within this long. A spoken phrase always ends;
#     sustained noise (TV dialogue, hums) never releases and therefore never
#     fires, no matter how long it holds above threshold. Window measured
#     from the arming instant (~8 chunks into the phrase); a "hey iris" is
#     ~300-700ms end to end, so 0.8s clears it with margin while an endless
#     sound ages out and disarms. When in doubt the detector stays silent:
#     a missed wake retries by speaking again, a false wake interrupts work.
RELEASE_WINDOW_SEC: float = 0.8


def _patch_onnx_single_thread() -> None:
    """Force Violawake's ONNX Runtime sessions to a single thread.

    ``violawake_sdk.backends.onnx_backend.OnnxBackend.load`` creates each
    session with the DEFAULT ``intra_op_num_threads`` (= number of physical
    cores, 8 on this machine). The wake detector runs at 31 Hz; between the
    tiny ~1ms 320-sample inferences the thread pool busy-waits, pinning
    ~325-400% CPU at idle (session 279 root cause). The frames are tiny, so
    1 thread is more than enough — measured 1.7% CPU vs 325% at 31 Hz.

    Idempotent: patches the class once. Only affects the wake detector's own
    sessions (the backend creates no other onnxruntime sessions).
    """
    try:
        from violawake_sdk.backends.onnx_backend import OnnxBackend, OnnxSession
    except Exception:
        return  # SDK not installed / backend module moved — leave as-is

    if getattr(OnnxBackend, "_iris_single_thread_patched", False):
        return

    def _load(self, model_path, **kwargs):
        import onnxruntime as ort
        from pathlib import Path

        providers = kwargs.get("providers", self._providers)
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        try:
            session = ort.InferenceSession(
                str(Path(model_path)), sess_options=so, providers=providers
            )
        except Exception as exc:
            from violawake_sdk._exceptions import ModelLoadError

            raise ModelLoadError(
                f"ONNX Runtime failed to load {model_path}: {exc}"
            ) from exc
        return OnnxSession(session)

    OnnxBackend.load = _load
    OnnxBackend._iris_single_thread_patched = True
    logger.info(
        "[ViolawakeDetector] ONNX sessions forced to single thread "
        "(intra_op_num_threads=1) — eliminates wake-detector thread-pool spin"
    )


class ViolawakeWakeWordDetector:
    """
    Wake word detector using the Violawake SDK with a custom ONNX head.

    Supports:
    - Custom ONNX wake head (the trained "Hey Iris" model)
    - CPU-first ONNX Runtime provider
    - Bounded 320-sample frame buffering (handles chunks not equal to 320)
    - Lifecycle status (disabled / loading / ready / error)
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        sensitivity: float = 0.65,
        providers: Optional[list] = None,
    ):
        """
        Initialize the Violawake wake word detector.

        Args:
            model_path: Path to the custom ONNX wake head. If None, resolved
                from WakeConfig (project-root default).
            sensitivity: Detection sensitivity (0.0-1.0). Mapped to a detector
                threshold with a floor of DEFAULT_THRESHOLD (0.70), which
                clears the measured worst-case background score (0.599).
            providers: ONNX Runtime providers. Defaults to CPU-first.
        """
        self._disabled = False
        self._disabled_reason: str = ""
        self._detector = None
        self._model_path = model_path
        self._sensitivity = sensitivity
        self._providers = providers or ["CPUExecutionProvider"]

        # Sensitivity maps ONTO the measured band (threshold_for_sensitivity):
        # 0.65 (the default) -> 0.555. A higher sensitivity value LOWERS the
        # bar, which is what the label promises; see THRESHOLD_MIN/MAX.
        self._threshold = threshold_for_sensitivity(sensitivity)
        # The deep-collapse release floor tracks the bar (see RELEASE_FLOOR):
        # a fixed constant could drift above the bar and break the release.
        self._release_floor = max(0.0, self._threshold - RELEASE_FLOOR_MARGIN)

        # Bounded remainder buffer for frames not aligned to 320 samples.
        # Max 319 samples after each call — never accumulates unbounded.
        self._remainder = bytearray()

        # Anti-retrigger state (see CONSECUTIVE_CHUNKS / RELEASE_WINDOW_SEC /
        # COOLDOWN_SEC / RELEASE_FLOOR / REARM_QUIET_CHUNKS).
        self._consecutive_hits = 0
        # Peak score of the current streak (for the detection log: the fire
        # happens on the below-threshold RELEASE chunk, whose own score is
        # meaningless — report what the phrase itself scored).
        self._streak_peak = 0.0
        # Highest score seen during the current UTTERANCE (any score above
        # UTTERANCE_TRACE_FLOOR, independent of the arm state). Emitted as one
        # line when the utterance ends. Without this, a real voice attempt that
        # fails to wake is indistinguishable from silence in the log: the
        # below-threshold branch has always been silent. It is the only way to
        # compare a live human attempt against the bar without a lab rig.
        self._utterance_peak = 0.0
        # Longest run of consecutive above-bar chunks in the current utterance,
        # plus the run in progress. Reported by the trace so a failed attempt
        # shows whether the streak gate or the bar was the blocker - peak alone
        # cannot distinguish "never reached the bar" from "reached it but not
        # for long enough".
        self._utterance_above_run = 0
        self._utterance_above_best = 0
        # NEAR MISS (2026-10-25): an utterance that closed ABOVE the bar with a
        # run of at least NEAR_MISS_MIN_RUN chunks and did not fire. The owner's
        # normal "Hey Iris" scored peaks 0.70-0.75 with runs of 1-3 (live
        # 2026-10-25 22:13-22:14) and only a drawn-out phrase reached 4. With a
        # pre-open judge (AudioEngine.set_wake_judge) the engine asks STT about
        # these; without one nothing reads the flag.
        self._near_miss = False
        # Silero VAD, loaded LAZILY and optionally (a missing dependency must
        # not disable the wake word - the gate is simply skipped). Fed one
        # frame per above-bar chunk; the deque holds exactly the frames that
        # make up the current streak, so its mean IS the mean Silero
        # probability of the evidence the streak gate accepted.
        self._vad = None
        self._recent_speech: deque = deque(maxlen=CONSECUTIVE_CHUNKS)
        try:
            self._vad = _SileroOnnxVAD()
            logger.info(
                "[ViolawakeDetector] Silero VAD gate active "
                f"(speech_mean_min={VAD_SPEECH_MEAN_MIN})"
            )
        except Exception as _vad_e:  # pragma: no cover - optional dependency
            logger.warning(
                f"[ViolawakeDetector] Silero VAD unavailable ({_vad_e}) - "
                "the speech gate is DISABLED and a microphone tap can trigger"
            )
        # Monotonic timestamp when the streak gate passed (armed, awaiting
        # the release); None while idle or disarmed.
        self._streak_armed_at: float | None = None
        self._last_detection_at = 0.0
        # Re-arm inhibit latch + consecutive-quiet counter. Set on every fire
        # or sustained-reject; cleared only after REARM_QUIET_CHUNKS of real
        # below-threshold audio, so bursty noise cannot re-arm on every pause.
        self._inhibit_arm = False
        self._quiet_chunks = 0
        # Whether the armed streak has seen a cold chunk yet. A hot chunk
        # AFTER a cold one means the sound never ended (dither) — reject.
        # Cold chunks before any hot recross hold the arm (gradual release).
        self._armed_saw_cold = False
        # Hot re-crossings consumed by the current arm. "Hey Iris" is TWO
        # words: hey [gap] IRIS is one phrase, so the FIRST recross continues
        # the streak (inter-word gap, not dither). The second recross proves
        # oscillation and rejects. Live 2026-09-05: true attempts re-crossed
        # at 0.737/0.745 across the hey-IRIS gap and the old rule killed them.
        self._arm_recrosses = 0
        # SDK adaptive-threshold profiler (K4). None when the installed SDK
        # predates it — the gate then runs on the fixed threshold exactly as
        # before, plus hysteresis and the re-arm gap.
        self._profiler = None

        # Lifecycle status for diagnostics.
        self._status = "loading"
        self._last_error: Optional[str] = None
        self._detection_count = 0

        self._initialize()

    # ------------------------------------------------------------------
    # Initialization
    # ------------------------------------------------------------------

    def _resolve_model_path(self) -> Optional[str]:
        """Resolve the ONNX model path from explicit arg or WakeConfig."""
        if self._model_path:
            return self._model_path
        try:
            from backend.agent.wake_config import get_wake_config

            return get_wake_config().get_model_path()
        except Exception as exc:
            logger.warning(
                f"[ViolawakeDetector] Could not resolve model path from WakeConfig: {exc}"
            )
            return None

    def _initialize(self) -> None:
        """Load the Violawake detector with the custom ONNX head."""
        model_path = self._resolve_model_path()
        self._model_path = model_path  # store resolved path for diagnostics
        if not model_path or not os.path.exists(model_path):
            self._disabled = True
            self._status = "error"
            self._last_error = f"ONNX model not found: {model_path}"
            self._disabled_reason = self._last_error
            logger.error(f"[ViolawakeDetector] {self._last_error}")
            return

        try:
            from violawake_sdk import WakeDetector

            # Force the Violawake ONNX sessions to a single thread BEFORE the
            # WakeDetector builds them. OnnxBackend.load() creates sessions with
            # the DEFAULT intra_op_num_threads (= physical cores, 8 here). The
            # wake detector runs at 31 Hz; between the tiny ~1ms 320-sample
            # inferences the thread pool busy-waits, pinning ~325-400% CPU at
            # idle (session 279). 1 thread is more than enough for these frames.
            _patch_onnx_single_thread()

            logger.info(
                f"[ViolawakeDetector] Loading custom ONNX head: {os.path.basename(model_path)} "
                f"(threshold={self._threshold}, providers={self._providers})"
            )
            self._detector = WakeDetector(
                model=model_path,
                threshold=self._threshold,
                providers=self._providers,
            )
            self._status = "ready"
            logger.info(
                f"[ViolawakeDetector] Ready — {os.path.basename(model_path)} "
                f"({SAMPLE_RATE} Hz, {FRAME_LENGTH} samples/frame)"
            )

            # SDK adaptive threshold (K4): per-frame dynamic bar driven by a
            # rolling noise-floor estimate. Raises only for near-floor frames
            # (quiet-room sustained mush). The floor is the CONFIGURED bar
            # (self._threshold, i.e. the sensitivity mapping), NOT the module
            # default: pinning min_threshold to DEFAULT_THRESHOLD used to
            # override the slider and hold the bar at 0.70. Absent on older
            # SDKs — the gate degrades to the fixed threshold, never to an error.
            try:
                from violawake_sdk import NoiseProfiler

                self._profiler = NoiseProfiler(
                    base_threshold=self._threshold,
                    min_threshold=self._threshold,
                    max_threshold=max(PROFILER_MAX_THRESHOLD, self._threshold),
                    frames_per_second=50.0,  # 320 samples @16 kHz = 20 ms
                )
                logger.info(
                    "[ViolawakeDetector] Adaptive threshold on "
                    f"(floor={self._threshold:.3f}, "
                    f"ceiling={max(PROFILER_MAX_THRESHOLD, self._threshold):.3f}, "
                    f"sensitivity={self._sensitivity:.2f})"
                )
            except Exception as exc:
                self._profiler = None
                logger.debug(
                    f"[ViolawakeDetector] NoiseProfiler unavailable ({exc}) — "
                    "fixed threshold"
                )
        except ImportError:
            self._disabled = True
            self._status = "error"
            self._last_error = (
                "violawake_sdk not installed. Run: pip install 'violawake[oww]'"
            )
            self._disabled_reason = self._last_error
            logger.error(f"[ViolawakeDetector] {self._last_error}")
        except Exception as exc:
            self._disabled = True
            self._status = "error"
            self._last_error = str(exc)
            self._disabled_reason = self._last_error
            logger.error(
                f"[ViolawakeDetector] Failed to initialize: {exc}", exc_info=True
            )

    # ------------------------------------------------------------------
    # Public API (matches PorcupineWakeWordDetector interface)
    # ------------------------------------------------------------------

    wake_phrase: str = WAKE_PHRASE

    def take_near_miss(self) -> bool:
        """True once per near miss (see _near_miss in __init__)."""
        hit, self._near_miss = self._near_miss, False
        return hit

    def is_enabled(self) -> bool:
        """Return True if the detector is ready to process frames."""
        return not self._disabled and self._detector is not None

    @property
    def sample_rate(self) -> int:
        """Required sample rate for audio input (16 kHz)."""
        return SAMPLE_RATE

    @property
    def frame_length(self) -> int:
        """Required frame length for audio input (320 samples)."""
        return FRAME_LENGTH

    def process_frame(self, audio_frame) -> Tuple[bool, Optional[str]]:
        """
        Process a single audio frame for wake word detection.

        Accepts any sequence of int16 samples (numpy array or list). Handles
        chunks not equal to 320 samples via a bounded remainder buffer.

        Returns:
            Tuple of (wake_word_detected, wake_word_name)
        """
        if self._disabled or self._detector is None:
            return False, None

        try:
            # Convert to int16 bytes and buffer.
            import numpy as np
            import time

            now = time.monotonic()

            frame = np.asarray(audio_frame, dtype=np.int16)
            self._remainder.extend(frame.tobytes())

            # Process complete 320-sample (640-byte) frames.
            detected = False
            while len(self._remainder) >= FRAME_LENGTH * 2:
                chunk = np.frombuffer(
                    self._remainder[: FRAME_LENGTH * 2], dtype=np.int16
                )
                del self._remainder[: FRAME_LENGTH * 2]

                score = self._detector.process(chunk)
                # Normalize once: a None score (SDK gap) is silence, never hot.
                s = 0.0 if score is None else float(score)
                # ENERGY GATE (2026-10-07): a score computed from a frame with
                # no acoustic energy is not evidence. The backbone seeds its mel
                # buffer with np.ones, so after a quiet gap the first frames
                # score ~0.6 from nothing - a captured clip at -54 dBFS RMS
                # scored 0.594 and started a recording. Ignore those scores
                # entirely: they may neither arm a streak nor hold one.
                _rms = float(np.sqrt(np.mean(np.square(chunk.astype(np.float32))))) / 32768.0
                if _rms < MIN_INPUT_RMS:
                    s = 0.0
                # Dynamic bar: SDK noise-profiler threshold when available,
                # else the fixed floor. In quiet conditions the profiler sits
                # at the floor, so behavior there is exactly the old gate.
                thr = (
                    float(self._profiler.update(chunk.astype(np.float32)))
                    if self._profiler is not None
                    else self._threshold
                )
                # UTTERANCE PEAK TRACE: one line per utterance, emitted when the
                # score falls back below the trace floor. Independent of the arm
                # state, so a real voice attempt that never reaches the bar is
                # still visible with the number it actually achieved.
                # `run` is the LONGEST run of consecutive above-bar chunks in
                # the utterance - the number that says whether the streak gate
                # could ever have been satisfied, which peak alone cannot show.
                if s > UTTERANCE_TRACE_FLOOR:
                    if s > self._utterance_peak:
                        self._utterance_peak = s
                if s > thr:
                    self._utterance_above_run += 1
                    if self._utterance_above_run > self._utterance_above_best:
                        self._utterance_above_best = self._utterance_above_run
                    # Feed the VAD only on above-bar frames so the deque holds
                    # exactly the streak's evidence. process_frame takes raw
                    # bytes and returns a speech probability in [0, 1].
                    if self._vad is not None:
                        try:
                            self._recent_speech.append(
                                float(
                                    self._vad.process_frame(
                                        chunk.astype(np.int16).tobytes()
                                    )
                                )
                            )
                        except Exception as _ve:  # never block a user response
                            logger.warning(
                                f"[ViolawakeDetector] VAD frame failed "
                                f"({_ve}) - disabling the speech gate"
                            )
                            self._vad = None
                            self._recent_speech.clear()
                elif self._utterance_peak > UTTERANCE_TRACE_FLOOR:
                    # MEASURED 2026-10-23 (two wedges in one day): this branch
                    # fired on EVERY frame whose score sat between the trace
                    # floor and the bar. Continuous microphone noise therefore
                    # logged ~50 lines/s; the JSON file handler saturated the
                    # hard disk, the event loop starved, /health timed out and
                    # the eval reported "backend stopped answering". A real
                    # attempt (peak within 80% of the bar) still logs at INFO;
                    # noise-band frames log at DEBUG. Detection is untouched -
                    # only the level of this diagnostic line changes.
                    _trace_level = (
                        logging.INFO
                        if self._utterance_peak >= 0.8 * thr
                        else logging.DEBUG
                    )
                    logger.log(
                        _trace_level,
                        f"[ViolawakeDetector] utterance peak="
                        f"{self._utterance_peak:.3f} bar={thr:.3f} "
                        f"run={self._utterance_above_best} "
                        f"(need {CONSECUTIVE_CHUNKS}) "
                        f"{'ABOVE' if self._utterance_peak > thr else 'BELOW'}"
                    )
                    if (
                        self._utterance_peak > thr
                        and self._utterance_above_best >= NEAR_MISS_MIN_RUN
                        and now - self._last_detection_at >= COOLDOWN_SEC
                    ):
                        self._near_miss = True
                    self._utterance_peak = 0.0
                    self._utterance_above_run = 0
                    self._utterance_above_best = 0
                if s <= thr:
                    # Below threshold — either idle (restart the streak) or the
                    # RELEASE of an armed streak: the sound ENDED the way a
                    # spoken phrase does, so this is the moment to fire.
                    # Sustained noise never releases and therefore never fires
                    # (peak-and-release, live 2026-09-04: TV dialogue held
                    # 0.70+ indefinitely and defeated the chunk-count gate at
                    # any count).
                    self._quiet_chunks += 1
                    if self._quiet_chunks >= REARM_QUIET_CHUNKS:
                        self._inhibit_arm = False
                    if (
                        self._streak_armed_at is not None
                        and now - self._streak_armed_at <= RELEASE_WINDOW_SEC
                    ):
                        # Deep collapse: the phrase truly ended — fire (below).
                        # Shallow cold (floor <= s <= threshold): HOLD the arm
                        # (armed_at preserved), do not disarm. A live voice
                        # releases gradually through reverb (observed
                        # 0.684-0.693 first-cold on true attempts); only a
                        # re-cross above threshold proves the sound never
                        # ended (dither — rejected on the hot path). The
                        # window still bounds the hold.
                        if s >= self._release_floor:
                            self._armed_saw_cold = True
                            self._consecutive_hits = 0
                            continue
                        self._streak_armed_at = None
                        self._consecutive_hits = 0
                        # Refractory period (unchanged semantics).
                        if now - self._last_detection_at < COOLDOWN_SEC:
                            logger.debug(
                                f"[ViolawakeDetector] suppressed within cooldown "
                                f"(score={s:.3f}, "
                                f"{now - self._last_detection_at:.2f}s since last)"
                            )
                            self._inhibit_arm = True
                            self._quiet_chunks = 0
                            self._armed_saw_cold = False
                            self._arm_recrosses = 0
                            continue
                        self._last_detection_at = now
                        detected = True
                        self._near_miss = False  # the trace above closed this utterance first
                        self._detection_count += 1
                        logger.info(
                            f"[ViolawakeDetector] Wake word detected: '{WAKE_PHRASE}' "
                            f"(peak={self._streak_peak:.3f})"
                        )
                        self._streak_peak = 0.0
                        self._inhibit_arm = True
                        self._quiet_chunks = 0
                        self._armed_saw_cold = False
                        self._arm_recrosses = 0
                        continue
                    # Idle blip, or an armed streak that outlived its window
                    # without releasing (sustained noise — reject quietly).
                    if self._streak_armed_at is not None:
                        logger.debug(
                            "[ViolawakeDetector] sustained score rejected "
                            "(no release within window)"
                        )
                        self._streak_armed_at = None
                        self._inhibit_arm = True
                        self._quiet_chunks = 0
                        self._armed_saw_cold = False
                        self._arm_recrosses = 0
                    self._consecutive_hits = 0
                    self._streak_peak = 0.0
                    continue

                self._quiet_chunks = 0
                # Hot chunk on an arm that already saw cold. First recross:
                # the hey-IRIS inter-word gap — continue the streak (keep the
                # ORIGINAL window deadline; a slow second lobe past 0.8 s
                # still ages out). Second recross: genuine oscillation
                # (dither) — reject. Checked BEFORE streak counting (the hold
                # zeroes the counter, so this must come first or hot chunks
                # just rebuild the streak).
                if (
                    self._streak_armed_at is not None
                    and self._armed_saw_cold
                ):
                    if self._arm_recrosses >= 1:
                        logger.debug(
                            "[ViolawakeDetector] dither rejected "
                            f"(second re-cross at score={s:.3f})"
                        )
                        self._streak_armed_at = None
                        self._consecutive_hits = 0
                        self._streak_peak = 0.0
                        self._inhibit_arm = True
                        self._quiet_chunks = 0
                        self._armed_saw_cold = False
                        self._arm_recrosses = 0
                        continue
                    self._arm_recrosses += 1
                    self._armed_saw_cold = False
                    self._consecutive_hits = 0
                    continue
                self._consecutive_hits += 1
                if s > self._streak_peak:
                    self._streak_peak = s
                # Streak gate. Uniform for all input strength: the shape gate
                # that scaled the requirement with RMS was removed after it was
                # measured. The head's score on speech is BURSTY (longest run
                # above 0.50 is ~4 chunks), so demanding more chunks for quiet
                # input rejected the wake word as surely as it rejected the
                # click - the head does not separate the two on energy alone.
                # Separating them needs the model/VAD work in the module header.
                if self._consecutive_hits < CONSECUTIVE_CHUNKS:
                    continue

                # VAD GATE (2026-10-07): the streak gate passed on the wake
                # score alone, which a microphone tap also satisfies (measured
                # 18-26 above-bar chunks, peak 0.76). Require Silero to agree
                # that the qualifying frames were SPEECH. This is the one
                # chokepoint: nothing arms without it, so no other path can
                # fire on a tap. Skipped entirely when Silero is unavailable,
                # so a missing optional dependency degrades to the old
                # behaviour instead of disabling the wake word.
                if self._vad is not None:
                    _speech = self._recent_speech
                    _mean = (sum(_speech) / len(_speech)) if _speech else 0.0
                    if _mean < VAD_SPEECH_MEAN_MIN:
                        logger.debug(
                            f"[ViolawakeDetector] VAD rejected streak "
                            f"(speech_mean={_mean:.3f} < "
                            f"{VAD_SPEECH_MEAN_MIN}, "
                            f"peak={self._streak_peak:.3f}) - not speech"
                        )
                        self._consecutive_hits = 0
                        self._streak_peak = 0.0
                        self._recent_speech.clear()
                        continue

                # Streak gate passed — ARM and wait for the release instead of
                # firing immediately. If the score never drops (constant hum,
                # TV dialogue), the deadline below disarms without firing, and
                # the streak restarts from zero so an endless sound can never
                # accumulate its way to a trigger.
                if self._streak_armed_at is None:
                    # Re-arm gap: after a fire or reject, bursty noise must
                    # show real silence before it may arm again.
                    if self._inhibit_arm:
                        self._consecutive_hits = 0
                        continue
                    self._streak_armed_at = now
                    self._armed_saw_cold = False
                    self._arm_recrosses = 0
                    continue
                if now - self._streak_armed_at > RELEASE_WINDOW_SEC:
                    logger.debug(
                        "[ViolawakeDetector] sustained score rejected "
                        "(hot past release window)"
                    )
                    self._streak_armed_at = None
                    self._consecutive_hits = 0
                    self._streak_peak = 0.0
                    self._inhibit_arm = True
                    self._quiet_chunks = 0
                    self._armed_saw_cold = False
                    self._arm_recrosses = 0
                    continue

            # Bound the remainder buffer (should never exceed 319 samples).
            if len(self._remainder) >= FRAME_LENGTH * 2:
                self._remainder = self._remainder[-FRAME_LENGTH * 2 + 2 :]

            return detected, WAKE_PHRASE if detected else None

        except Exception as exc:
            logger.error(f"[ViolawakeDetector] Error processing frame: {exc}")
            return False, None

    def update_sensitivity(self, wake_word_index: int, sensitivity: float):
        """Update detection sensitivity (requires re-initialization)."""
        if not 0.0 <= sensitivity <= 1.0:
            logger.warning(
                f"[ViolawakeDetector] Invalid sensitivity {sensitivity}, must be 0.0-1.0"
            )
            return
        self._sensitivity = sensitivity
        logger.info(
            f"[ViolawakeDetector] Updated sensitivity to {sensitivity} — re-initializing"
        )
        self.cleanup()
        self._initialize()

    def update_sensitivity_by_name(self, wake_word_name: str, sensitivity: float):
        """Update sensitivity by wake word name (single model — just updates)."""
        self.update_sensitivity(0, sensitivity)

    def get_status(self) -> dict:
        """Return lifecycle status for diagnostics."""
        return {
            "state": self._status,
            "phrase": WAKE_PHRASE,
            "model_name": os.path.basename(self._model_path or ""),
            "backend": "onnx-cpu",
            "last_error": self._last_error,
            "detection_count": self._detection_count,
            "enabled": self.is_enabled(),
        }

    def cleanup(self):
        """Clean up detector resources."""
        detector = getattr(self, "_detector", None)
        if detector is not None:
            try:
                detector.close()
            except Exception as exc:
                logger.debug(f"[ViolawakeDetector] close failed: {exc}")
            self._detector = None
        self._remainder = bytearray()

    def __del__(self):
        """Destructor to ensure cleanup."""
        self.cleanup()

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.cleanup()