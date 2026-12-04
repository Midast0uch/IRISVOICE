# IRIS Voice â€” Full Audio Pipeline Architecture

> **DEFINITIVE REFERENCE** â€” Last updated 2026-10-26 (wake confirm: the pipeline opens only when whisper tiny hears "Iris" in the wake clip â€” fires AND near misses are judged before the chime; whisper is warmed at boot for that one job; Phonon-2 stays the ears for every request â€” see [Wake confirm](#wake-confirm--the-name-check-before-the-pipeline-opens)). Previous: 2026-09-30 (execution audit: TTS now loads WITH the backend â€” /health + /ready are 503 until the worker is ready; warm-up sentence before "ready"; idle unload off by default, growth recycle + immediate reload; concurrent-spawn 300 s hang fixed; set_voice local-shadow fixed; the cold start is bounded by the C: hard disk â€” see Known Issues). Previous: 2026-09-07 (session-306: AC28.2 TTS worker leak fixed via MKL fast-MM off; REQ-28 lifecycle).
> This document is the single source of truth for the audio pipeline. If the
> code and this document ever disagree, treat this as a bug and update both.
> All values below are verified against `backend/audio/voice_command.py`,
> `backend/iris_gateway.py`, `backend/agent/tts.py` and
> `backend/audio/tts_worker.py` (pre-REQ-28 sections last verified at commit
> `106a271e`; TTS lifecycle sections verified live 2026-09-07, Session 302).

---

## Table of Contents

1. [Overview](#overview)
2. [Component Inventory](#component-inventory)
3. [Complete Flow â€” Wake Word to TTS Playback](#complete-flow--wake-word-to-tts-playback)
4. [Thread Architecture](#thread-architecture)
5. [WebSocket Events (Backend â†’ Frontend)](#websocket-events-backend--frontend)
6. [VAD State Machine](#vad-state-machine)
7. [TTS Streaming Pipeline](#tts-streaming-pipeline)
8. [Word Highlighting Sync](#word-highlighting-sync)
9. [Barge-In Architecture](#barge-in-architecture)
10. [Half-Duplex Gate (Echo Avoidance)](#half-duplex-gate-echo-avoidance)
11. [Voice State Machine](#voice-state-machine)
12. [Memory Budget](#memory-budget)
13. [Error Recovery](#error-recovery)
14. [Test Coverage](#test-coverage)
15. [Known Issues & Recent Fixes](#known-issues--recent-fixes)
16. [Agent-Initiated Narration](#agent-initiated-narration-speaktool--conversationkernel)
17. [Stop Listening Voice Command](#stop-listening-voice-command)

---

## Overview

```
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚                          IRIS VOICE â€” AUDIO PIPELINE                           â”‚
â”‚                                                                                 â”‚
â”‚  â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”    â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”    â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”    â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”    â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â” â”‚
â”‚  â”‚  WAKE    â”‚â”€â”€â”€â–¶â”‚   VAD    â”‚â”€â”€â”€â–¶â”‚   STT    â”‚â”€â”€â”€â–¶â”‚   LLM    â”‚â”€â”€â”€â–¶â”‚   TTS    â”‚ â”‚
â”‚  â”‚  WORD    â”‚    â”‚          â”‚    â”‚          â”‚    â”‚          â”‚    â”‚          â”‚ â”‚
â”‚  â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜    â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜    â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜    â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜    â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜ â”‚
â”‚       â”‚               â”‚               â”‚               â”‚               â”‚        â”‚
â”‚  Violawake       Energy-based    Phonon-2      Provider-agnostic  Pocket-TTS â”‚
â”‚  (custom ONNX    + silence       live stream   (agent card picks  (subprocess)â”‚
â”‚  head + OWW      detection       (CPU, WS)     the provider)                  â”‚
â”‚  backbone)                                                          â”‚          â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
```

The pipeline runs five sequential phases plus a cross-cutting half-duplex gate
and a barge-in interrupt path. Each phase runs in its own thread or async
task. State transitions are coordinated via `threading.Event` objects and
WebSocket broadcasts.

---

## Component Inventory

| Component | File | Role | Threading |
|-----------|------|------|-----------|
| **AudioEngine** | `backend/audio/engine.py` | Manages mic input stream, frame listeners, half-duplex gate (`_tts_active`), the 3 s wake ring, and the pre-open wake judge (`set_wake_judge`, `_judge_wake_then_open`, `take_wake_verdict`) | Single-threaded callback + one `iris-wake-judge` daemon thread per judgement |
| **AudioPipeline** | `backend/audio/pipeline.py` | PortAudio I/O streams, native C++ player, device enumeration | Callback + main |
| **ViolawakeWakeWordDetector** | `backend/voice/violawake_detector.py` | Custom ONNX wake head + OpenWakeWord backbone, 320-sample frames, CPU-first | Audio callback |
| **TTSManager (proxy)** | `backend/agent/tts.py` | Proxy to the Pocket-TTS subprocess worker; loads at backend startup (`main.py` lifespan â†’ `prewarm()` â†’ `_load_until_ready`), backend not ready until TTS is (`readiness()` gates /health + /ready); idle unload OFF by default (`IRIS_TTS_IDLE_TIMEOUT_S=0`), growth recycle (`IRIS_TTS_MAX_GROWTH_MB`, 500) then immediate reload; respawns on demand (singleflight); sends JSONL, yields audio | Proxy (main) + reaper daemon |
| **TTS Worker (subprocess)** | `backend/audio/tts_worker.py` | Pocket-TTS model + hash-guarded voice-state disk cache (`data/tts_voice_cache/`, 10.7s encode â†’ ~0s load) + streaming synthesis + post-synthesis heap compact (gc â†’ `_heapmin` â†’ trim) in a SEPARATE PROCESS. Spawn env sets `MKL_DISABLE_FAST_MM=1` (operator override respected) â€” without it Intel MKL retains ~18MB per synthesis forever (see Known Issues, session-306) | Subprocess |
| **VoiceCommandHandler** | `backend/audio/voice_command.py` | VAD, recording, STT orchestration, cadence detection, activation beep | Multi-threaded (VAD + STT + beep) |
| **Phonon2StreamClient** | `backend/audio/phonon2_stream.py` | Live streaming STT client: opens the fermion server's WS `/v1/audio/stream` per utterance, feeds 16 kHz mono frames from the capture callback, surfaces interim hypotheses (~0.35 s first, ~2/s) and the final segment at end-of-speech; `finish()` returns the transcript, `abort()` drops the stream on cancel/no-speech. Hotwords (â‰¤25) bias the vocabulary. Word timestamps on finals. | Reader thread per utterance |
| **Phonon2 server manager** | `backend/audio/phonon2_stream.py` | Spawns the fermion server (`fermion serve phonon-2`, port 8766, CPU/AVX2) at backend boot; health-polled, sticky-failure, 20-min idle exit with respawn on the next utterance. The engine is a SUBPROCESS â€” torch never loads in the backend process. Also serves `POST /v1/audio/transcriptions` (the Whisper API shape) for `transcribe_media`. | Boot warm thread |
| **faster-whisper (wake judge + fallback)** | `backend/audio/voice_command.py` | tiny/int8 CPU, two jobs: (1) the WAKE JUDGE â€” `_judge_wake_clip` reads the 3 s wake clip, one pass, 24 tokens (`_WAKE_JUDGE_STT`), and the pipeline opens only if it holds "Iris"; warmed at boot (`main.py` idle-gated slot after Phonon-2) because of this job; (2) the FINAL-segment fallback when the Phonon-2 stream is cold, dead or empty. It never transcribes a request while Phonon-2 is up. | Judge thread / STT thread |
| **CadenceDetector** | `backend/audio/cadence_detector.py` | Spectral flux â†’ 0-1 cadence envelope | Inline |
| **iris_gateway** | `backend/iris_gateway.py` | TTS orchestration, WS events, word timing, state management, stop-listening sleep state (`_sleeping_sessions`) | Multi-threaded (producer + consumer + word monitor + cadence) |
| **WS Manager** | `backend/ws_manager.py` | WebSocket broadcast/send with session tracking | Async |
| **useIRISWebSocket** | `hooks/useIRISWebSocket.ts` | WS event dispatch â†’ React state | React effect |
| **XurOrb** | `components/iris/XurOrb.tsx` | Orb component, voice state rendering | React |
| **OrbCanvas** | `components/iris/orb/OrbCanvas.tsx` | Canvas-based 3D orb, breath animations | Canvas RAF |
| **chat-view** | `components/chat-view.tsx` | Word highlighting, response rendering | React effect |
| **SpeakTool** | `backend/agent/tools/speak_tool.py` | Agent-initiated TTS speech (fire-and-forget, rate-limited, bounded) | EventBus emit |
| **ConversationKernel (narration)** | `backend/agent/conversation_kernel.py` | Single narration path for agent speech; broadcasts audio_envelope / listening_state | Worker thread |

---

## Complete Flow â€” Wake Word to TTS Playback

### Phase 1: Wake Word Detection
```
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚  Violawake (custom ONNX head + OpenWakeWord backbone)    â”‚
â”‚                                                          â”‚
â”‚  - ARMED at backend startup (main.py lifespan calls      â”‚
â”‚    audio_engine.initialize_detector()) â€” NOT mid-session â”‚
â”‚  - Runs continuously on AudioEngine input stream AFTER   â”‚
â”‚    arming (see AUDIO DIAG "Wake word: READY")            â”‚
â”‚  - Listens for "Hey Iris" (custom ONNX model at          â”‚
â”‚    data/hey iris_237_1788045452.onnx)                    â”‚
â”‚  - On detection â†’ main.py _on_wake_word_sync â†’           â”‚
â”‚    _on_wake_word_async fires voice_command_start to the  â”‚
â”‚    WS session for client "iris" (see Session Routing)    â”‚
â”‚  - AudioEngine half-duplex gate: _tts_active = True      â”‚
â”‚    drops incoming frames during TTS (echo avoidance)     â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                        â”‚ wake word detected
                        â–¼
```

**Arming lifecycle (IMPORTANT â€” common "wake word not working" cause):**
- Violawake is initialized **once at backend startup**, inside the FastAPI
  lifespan, *before* `audio_engine.start()`:
  ```python
  # backend/main.py (lifespan)
  if audio_engine.initialize_detector():   # arms Violawake
      logger.info("[AUDIO DIAG] ... wake word detection active")
  audio_engine.start()                       # starts the 31 Hz audio callback
  ```
- Until that init completes, the 31 Hz audio callback logs
  `wake_detector_initialized=False. Wake word detection never started.` and drops
  frames. **The backend is READY in ~22 s (measured 2026-09-03; STT, TTS and
  the STT server is boot-warmed - nothing heavy preloads â€” nothing heavy preloads at boot);
  saying "Hey Iris" during that window is silently dropped.** Wait for the
  `AUDIO DIAG ... Wake word: READY` line before testing the wake word.
- `engine.start()` does NOT arm Violawake on its own â€” only `initialize_detector()`
  does. Do not rely on `start_recording` / orb-click to arm it; it is armed at
  startup regardless of UI interaction.

**Configuration** (in `backend/audio/engine.py`):
```python
"activation_sound": "backend/sounds/liquid-bubble-3000.wav",  # activation chime
```

#### Wake confirm â€” the name check before the pipeline opens

Violawake is a cheap EAR, not the judge: its score does not separate the
phrase from other sound (a click, TV speech and the owner all score ~0.59 â€”
header of `violawake_detector.py`). A speech-to-text pass does. So since
2026-10-25 the detector only nominates, and STT decides:

```
audio callback (AudioEngine._process_audio_frame)
  â”œâ”€ detector FIRES ("Wake word detected")            â”€â”
  â””â”€ detector NEAR MISS: an utterance closed ABOVE the â”œâ”€â–¶ _judge_wake_then_open(word, fired)
     bar with a run >= NEAR_MISS_MIN_RUN (2) chunks,   â”‚     [iris-wake-judge daemon thread,
     no fire, outside the 2 s cooldown                â”€â”˜      one judgement at a time]
                                                               wait for the tail (0.15 s fire,
                                                               0.6 s near miss), copy the 3 s ring
                                                               â†’ VoiceCommandHandler._judge_wake_clip
                                                               â†’ whisper tiny, one pass, 24 tokens
                                                               â†’ wake_phrase_heard(text)?
                                    REJECTED â—€â”€â”€ no â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¤  log "[WakeConfirm] pre-open REJECTED"
                                    (no chime, no recording)  â”‚
                                                              â””â”€â”€ yes â†’ hold clip + verdict,
                                                                        _on_wake_word_detected(word)
                                                                        â†’ routing below â†’ the take's
                                                                          _begin_wake_confirm reuses
                                                                          the verdict (no second STT)
```

- **Why near misses:** the owner's normal "Hey Iris" scored peaks 0.70â€“0.75
  but stayed above the bar for only 1â€“3 chunks; the streak gate needs 4
  (`CONSECUTIVE_CHUNKS`), so only a drawn-out "heyyyy iris" fired (live
  2026-10-25 22:13â€“22:14; the fire that worked had a run of 14).
- **Why before the chime:** the earlier gate (2026-10-24) ran INSIDE the take,
  so TV and taps still opened the pipeline â€” chime + recording â€” before the
  confirm rejected them.
- **Busy rule:** the judge refuses while a take records (the detector keeps
  scoring the user's own request).
- **Off switch:** `IRIS_WAKE_PREOPEN_JUDGE=0` â†’ the in-take confirm alone.
- **Guards:** `backend/tests/contract/test_wake_preopen_judge_contract.py`
  (noise fire opens nothing; a near miss the judge confirms opens; the take
  reuses the verdict; busy while recording; one short decode).

**Phonon-2 is the ears; whisper is only the gate.** Every request after the
chime streams through Phonon-2 (Phase 3). The judge uses whisper because the
two jobs differ: Phonon-2 decodes WHILE the user speaks (final ~0.4 s after
speech ends), but the wake clip is already finished when the judge gets it.
Measured 2026-10-25/26 on the recorded clips in `logs/wake_triggers/`:

| Judge candidate | Names heard (14 real "Hey Iris") | False opens (379 noise clips) | Time |
|---|---|---|---|
| Phonon-2, whole clip sent at once | â€” | â€” | median 4.9 s, 19/38 empty |
| Phonon-2, fed at real speed (an always-on stand-in) | hears "Hey Iris." in its partials | not measured | the "Iris" partial 6â€“9 s after the phrase |
| whisper tiny, full decode (temperature fallback) | 14 (the labels) | 0 | live median 3.7 s, max 67 s |
| **whisper tiny, one pass, 24 tokens (in use)** | **13** | **1** | **median 1.43 s, p90 1.80 s** |
| whisper tiny + `hotwords="Iris"` | 13 | 8 | median 0.46 s |
| sherpa-onnx KWS 3.3M, "HEY IRIS" (best thr 0.05) | 7 | 0 | always on, ~8 % of one core |

Open: ~1.4 s before the chime is still slow. The strongest next step is a
better wake head (an openWakeWord "Hey Iris" model trained with the recorded
clips as negatives), so fewer clips reach the judge and the phrase fires
cleanly.

#### Wake Word â†’ Session Routing

When the judge confirms "Hey Iris" (or, with the judge off, when Violawake
fires), the registered callback runs (`engine.set_wake_word_callback`, wired in
`main.py`). The routing is:

```
Judge confirms "Hey Iris"
  â†’ engine._on_wake_word_detected(word)        [judge thread; audio thread when the judge is off]
  â†’ main.py _on_wake_word_sync(word)           [debounce + cooldown]
  â†’ asyncio.run_coroutine_threadsafe(
        _on_wake_word_async(word), _main_event_loop)
  â†’ _on_wake_word_async:
       session_id = ws_manager.get_session_id_for_client("iris")   # Priority 1
       if None: active_sessions = ws_manager.get_active_session_ids()  # Priority 2
       if None: session_id = "voice_headless"                       # Priority 3
     â†’ gateway.handle_voice_message("voice_command_start", session_id, ...)
  â†’ iris_gateway._handle_voice â†’ voice_handler.start_recording()
```

- **Requires an active frontend WebSocket session for client `"iris"`**
  (the frontend connects to `ws://host:8090/ws/iris` in `useIRISWebSocket.ts`).
  If no browser is connected, the headless fallback (`voice_headless`) is used.
- **Cooldown**: `_WAKE_WORD_COOLDOWN_SEC` (in `main.py`) debounces repeated
  detections so one utterance doesn't open multiple recordings.
- The wake callback and the orb double-click / VOICE-label click all converge on
  the SAME `voice_command_start` â†’ `_handle_voice` path (see Voice State Machine).


### Phase 2: Voice Activity Detection (VAD)
```
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚  VoiceCommandHandler._capture_frame()                    â”‚
â”‚  (registered as AudioEngine frame listener)              â”‚
â”‚                                                          â”‚
â”‚  - Accumulates float32 PCM frames into _raw_frames[]    â”‚
â”‚  - Energy-based VAD loop (auto_stop=True):               â”‚
â”‚    â”œâ”€ VAD_ENERGY_THRESHOLD = 0.006 RMS                   â”‚
â”‚    â”œâ”€ VAD_MIN_SPEECH_SEC = 0.15s (ignore blips)          â”‚
â”‚    â”œâ”€ VAD_SILENCE_SEC = 1.2s â†’ end of utterance          â”‚
â”‚    â””â”€ VAD_MAX_DURATION_SEC = 30s (hard cap)              â”‚
â”‚  - VAD_POLL_INTERVAL_SEC = 0.015s (CPU-efficient wait)   â”‚
â”‚  - Broadcasts audio_envelope WS events during recording  â”‚
â”‚    { rms, cadence, phase: "listening" }                  â”‚
â”‚  - CadenceDetector.process() â†’ spectral flux envelope    â”‚
â”‚    (tracks speech rhythm for orb breathing)              â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                       â”‚ VAD detects end-of-speech
                       â–¼
```

**VAD State Machine** (see [VAD State Machine](#vad-state-machine) for details):
- `PRE_SPEECH` â†’ wait for RMS â‰¥ threshold
- `IN_SPEECH` â†’ wait for sustained silence
- `DONE` â†’ return True/False

**Barge-in VAD flush**: When recording is triggered by barge-in, the first
~400ms of captured frames are dropped via `flush_ms=400`. This lets residual
TTS echo from the interrupted playback decay before VAD speech detection begins.

### Phase 3: Speech-to-Text (STT) â€” live streaming
```
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚  VoiceCommandHandler â€” streaming STT (Phonon-2, CPU)     â”‚
â”‚                                                          â”‚
â”‚  0. start_recording() â†’ _phonon2_warm_up() (no-op when   â”‚
â”‚     the server is up) + begin_utterance(): the stream    â”‚
â”‚     opens; a cold server spawns in the background and    â”‚
â”‚     this utterance falls to whisper (the same cold-start â”‚
â”‚     contract the GPU engine had).                        â”‚
â”‚                                                          â”‚
â”‚  1. _capture_frame feeds EVERY frame twice:              â”‚
â”‚     â”œâ”€ _raw_frames (the whisper-fallback safety net)     â”‚
â”‚     â””â”€ Phonon2StreamClient.feed_frame (non-blocking;     â”‚
â”‚        the sounddevice callback never waits)             â”‚
â”‚     Interim hypotheses (~0.35 s first, ~2/s) flow to    â”‚
â”‚     the gateway â†’ voice_interim WS event â†’ the UI shows  â”‚
â”‚     provisional text while the user speaks.              â”‚
â”‚                                                          â”‚
â”‚  2. _vad_wait_for_speech_then_silence() returns bool    â”‚
â”‚     â”œâ”€ False / cancel â†’ _phonon2.abort() (drop stream)  â”‚
â”‚     â”‚  and skip STT (prevents hallucination)            â”‚
â”‚     â””â”€ True â†’ _finalize_via_phonon2()                   â”‚
â”‚        â”œâ”€ finish(): {"type":"end"} â†’ the server's       â”‚
â”‚        â”‚  segmenter closes the final (~0.7 s silence    â”‚
â”‚        â”‚  or 30 s cap) â†’ done.text                     â”‚
â”‚        â”œâ”€ stt_backend="phonon-2" + first-partial        â”‚
â”‚        â”‚  latency in _last_stt_timing                  â”‚
â”‚        â””â”€ "" on any failure â†’ whisper                   â”‚
â”‚                                                          â”‚
â”‚  3. Fallback: faster-whisper (tiny/int8, ~40MB CPU)      â”‚
â”‚     â”œâ”€ FINAL segments only â€” interim hypotheses are      â”‚
â”‚     â”‚  best-effort and never routed here               â”‚
â”‚     â”œâ”€ _get_whisper uses a _whisper_loading FLAG (not a  â”‚
â”‚     â”‚  lock held across the cold import) â€” a concurrent  â”‚
â”‚     â”‚  caller waits up to 5s then returns None          â”‚
â”‚     â””â”€ transcribe(captured_buffer, beam_size=1)          â”‚
â”‚                                                          â”‚
â”‚  â†’ _on_command_result callback with client_id            â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                       â”‚ transcribed text
                       â–¼
```

Measured (2026-10-08, live): first interim hypothesis **0.62 s** from
speech start, **~2 updates/s**, final transcript **~0.8 s** after speech
ends, exact transcript on the smoke utterance, **0 VRAM** (the engine is
CPU/AVX2 in its own server process).

### Phase 4: LLM Processing (Provider-Agnostic)
```
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚  iris_gateway._on_command_result()                       â”‚
â”‚                                                          â”‚
â”‚  1. Send user bubble via text_response (turn_id)         â”‚
â”‚  2. Broadcast listening_state = "processing_conversation"â”‚
â”‚  3. Start STTPROC loop sound (data/STTPROC.wav)          â”‚
â”‚     â”œâ”€ 3x gain (file is -27.4 dBFS, target -17.9 dBFS)  â”‚
â”‚     â”œâ”€ Resample to 24kHz                                 â”‚
â”‚     â”œâ”€ Loops until TTS playback starts                   â”‚
â”‚     â””â”€ Stops on _sttproc_stop event                      â”‚
â”‚  4. AgentKernel._model_provider determines the backend: â”‚
â”‚     â”œâ”€ "lmstudio"        â†’ LM Studio local API          â”‚
â”‚     â”œâ”€ "iris_local"      â†’ In-process llama-cpp-python   â”‚
â”‚     â”œâ”€ "local"           â†’ LFM HuggingFace model         â”‚
â”‚     â”œâ”€ "api"             â†’ Remote API (OpenAI key)       â”‚
â”‚     â”œâ”€ "openai_compatible" â†’ Any OpenAI-compat server    â”‚
â”‚     â”œâ”€ "cohere"/"deepseek"/"anthropic"/"groq"           â”‚
â”‚     â”‚                    â†’ Named remote APIs via LiteLLM  â”‚
â”‚     â””â”€ "local" + ":"     â†’ Ollama native API             â”‚
â”‚                                                          â”‚
â”‚  5. Streaming response â†’ sentence queue                  â”‚
â”‚  6. chat_chunk WS events â†’ frontend for progressive text â”‚
â”‚  7. text_response WS event â†’ final assembled response    â”‚
â”‚  8. listening_state WS: "processing" â†’ "speaking"         â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                       â”‚ sentence from LLM
                       â–¼
```

### Phase 5: Text-to-Speech (TTS) â€” Streaming

**Worker lifecycle (2026-09-30, owner: "TTS ready with the backend"; replaces
the REQ-5 lazy boot and the REQ-28 idle unload default):** the `main.py`
lifespan calls `get_tts_manager().prewarm()`, which runs `_load_until_ready()`
on a daemon thread alongside the rest of startup. `_load_until_ready` spawns
the worker (`_ensure_worker`, 300 s startup budget for CALLERS) and then keeps
reading for the worker's "ready" line in 30 s slices past that budget, so a
slow cold load is adopted, never abandoned. `TTSManager.readiness()` reports
`loading | ready | error | disabled | not_started`; while it is `loading`,
`/health` answers **503** `{"status": "starting", "tts": {...}}` and `/ready`
503, so the frontend hook and the eval preflight wait instead of starting a
turn during the load. A FAILED load is reported with 200 + `tts.status =
error` (never waited on forever). The worker synthesizes one warm-up sentence
("Ready.") before it prints `ready`, so the first real sentence skips the
one-time prompt cost (15.6 s measured cold on 2026-09-29, 171 ms after).
Idle unload is OFF by default (`IRIS_TTS_IDLE_TIMEOUT_S=0`; a positive value
restores it): Session 366 reverted an earlier "off" because memory grew
without bound, and that growth is now capped by the growth recycle
(`IRIS_TTS_MAX_GROWTH_MB`, default 500 MB over the post-load baseline) â€” after
a growth recycle the reaper reloads the worker at once (`tts-recycle-load`), so
it stays warm. Waiters: every `_wait_ready` caller stops as soon as ANY waiter
has read the single "ready" line (`self._ready`), in 0.5 s slices; before this,
concurrent first speakers waited their whole 300 s budget with the spawner
holding `_proc_lock` (every TTS caller silent).

*Previous lifecycle (REQ-28, verified live 2026-09-07), kept for history:* the
worker did NOT start with the backend; the first frontend WS connect fired
`prewarm()`, any synthesis path spawned on demand via `_ensure_worker` (300 s
startup budget), and after `IRIS_TTS_IDLE_TIMEOUT_S` seconds with no terminal
synthesis event (then default 600 s) the reaper sent graceful `shutdown`,
waited 10 s, killed if needed, and detached â€” the next request respawned
transparently (singleflight via the existing locks; crash recovery unchanged). Measured
live: bootâ†’no worker; connectâ†’worker in ~7 s; first speech 54,720 samples in
1.22 s; idle 97 s â†’ process gone; next request â†’ ready in 6 s, 52,800 samples.
Floor effect: idle total 3350.7 â†’ 1302.8 MB (âˆ’2047.9 MB returned, harness
measured). Voice-state cache: TOMV2 encode (10.7 s) runs once ever, then
`voice_state_<sha>.pt` (3.5 MB) loads in ~0 s. Post-synthesis compact runs
after every request (success or failure) and can never fail the synthesis.
Worker spawn env sets `MKL_DISABLE_FAST_MM=1` (session-306, AC28.2): without
it the worker grows ~25MB per synthesis, linear with no plateau (Intel MKL
fast-MM retains per-call scratch; invisible to all TTS logging, which only
reports speed/events). With it: ~7MB/synth residual CRT fragmentation, same
RTF (~1.9x), same audio. Pinned by `test_worker_spawn_disables_mkl_fast_mm`
(+ override test) â€” see Known Issues for the full story and the re-check
procedure.

```
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚  iris_gateway._speak_response()                          â”‚
â”‚                                                          â”‚
â”‚  1. Generate _turn_id (uuid4) â€” shared across:          â”‚
â”‚     â”œâ”€ tts_started event (sent immediately)             â”‚
â”‚     â””â”€ text_response (assistant) event (sent later)     â”‚
â”‚     This prevents the frontend from missing the first N  â”‚
â”‚     tts_word events due to re-entrancy race.             â”‚
â”‚                                                          â”‚
â”‚  2. Broadcast tts_started { turn_id, total_words }       â”‚
â”‚     â””â”€ Frontend sets currentTtsMessageId from turn_id   â”‚
â”‚        so the word highlight listener is registered      â”‚
â”‚        BEFORE tts_word events arrive.                    â”‚
â”‚     Also used by play-button TTS path (isolated state): â”‚
â”‚        XurOrb.playbackSpeaking listens to tts_started    â”‚
â”‚        and drives the same breathing animation without   â”‚
â”‚        touching voiceState.                              â”‚
â”‚                                                          â”‚
â”‚  3. Producer thread: _producer()                         â”‚
â”‚     â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â” â”‚
â”‚     â”‚  Pocket-TTS streaming synthesis (SUBPROCESS)    â”‚ â”‚
â”‚     â”‚  - TTSManager proxy sends text to tts_worker.py â”‚ â”‚
â”‚     â”‚  - Worker (separate process) synthesizes â†’      â”‚ â”‚
â”‚     â”‚    streams base64 audio chunks back             â”‚ â”‚
â”‚     â”‚  - Proxy yields float32 PCM chunks              â”‚ â”‚
â”‚     â”‚  - Pushes chunks to native player OR audio_queueâ”‚ â”‚
â”‚     â”‚  - Broadcasts audio_envelope {rms, phase:"speaking"}â”‚
â”‚     â”‚  - Tracks total samples for cadence timing      â”‚ â”‚
â”‚     â”‚  - _playback_event.set() on FIRST chunk pushed  â”‚ â”‚
â”‚     â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜ â”‚
â”‚                                                          â”‚
â”‚  4. Consumer path (native OR fallback):                  â”‚
â”‚     â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â” â”‚
â”‚     â”‚  Native C++ ring-buffer player (sub-5ms latency)â”‚ â”‚
â”‚     â”‚  OR sounddevice (PortAudio) fallback            â”‚ â”‚
â”‚     â”‚  - playback_started_event passed to play_stream()â”‚ â”‚
â”‚     â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜ â”‚
â”‚                                                          â”‚
â”‚  5. Word-highlight thread: _monitor_words()              â”‚
â”‚     â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â” â”‚
â”‚     â”‚  Dynamic while-True loop (re-checks _all_words) â”‚ â”‚
â”‚     â”‚  - Character-proportional timing at 15.8 chars/sâ”‚ â”‚
â”‚     â”‚  - Fires tts_word WS events                     â”‚ â”‚
â”‚     â”‚  - is_final=True only after stream close         â”‚ â”‚
â”‚     â”‚  - Barge-in: catch up remaining words at 30ms   â”‚ â”‚
â”‚     â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜ â”‚
â”‚                                                          â”‚
â”‚  6. Cadence thread: _broadcast_native_cadence()          â”‚
â”‚     â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â” â”‚
â”‚     â”‚  - Uses RMS from producer as cadence envelope   â”‚ â”‚
â”‚     â”‚  - Sends audio_envelope {rms, cadence, "speaking"}â”‚
â”‚     â”‚  - ~10 Hz broadcast rate                        â”‚ â”‚
â”‚     â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜ â”‚
â”‚                                                          â”‚
â”‚  7. Post-stream interrupt monitor (1s window):            â”‚
â”‚     - Polls engine.is_speech_interrupted() for 1s       â”‚
â”‚     - If interrupted, broadcasts idle envelope           â”‚
â”‚                                                          â”‚
â”‚  8. finally block:                                       â”‚
â”‚     - Set _sttproc_stop (always, unconditional)         â”‚
â”‚     - Stop word monitor thread (signal + join 3s)       â”‚
â”‚     - On SUCCESS: conversation mode â†’ auto-relisten      â”‚
â”‚                   single-shot â†’ send idle                â”‚
â”‚     - On ERROR: send idle (unsticks orb from "speaking") â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                       â”‚ audio played
                       â–¼
```

### Phase 6: Frontend Rendering
```
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚  useIRISWebSocket.ts                                     â”‚
â”‚                                                          â”‚
â”‚  WS events received:                                     â”‚
â”‚  â”œâ”€ listening_state â†’ setVoiceState()                    â”‚
â”‚  â”‚   "idle" | "listening" | "speaking" | "processing"   â”‚
â”‚  â”œâ”€ audio_envelope â†’ { rms, cadence, phase }             â”‚
â”‚  â”‚   â”œâ”€ phase="listening" â†’ setAudioLevel(rms)           â”‚
â”‚  â”‚   â”‚                          setCadenceLevel(cadence) â”‚
â”‚  â”‚   â”œâ”€ phase="speaking" â†’ setTtsAudioLevel(rms)         â”‚
â”‚  â”‚   â”‚                          setCadenceLevel(rms)     â”‚
â”‚  â”‚   â””â”€ phase="idle" â†’ zeros all levels                  â”‚
â”‚  â”œâ”€ tts_started â†’ setCurrentTtsMessageId(turn_id)        â”‚
â”‚  â”‚   setTtsTotalWords(total_words)                       â”‚
â”‚  â”œâ”€ tts_word â†’ dispatch iris:tts_word CustomEvent        â”‚
â”‚  â”‚   { word_index, total_words, is_final }               â”‚
â”‚  â”œâ”€ chat_chunk â†’ dispatch iris:chat_chunk CustomEvent    â”‚
â”‚  â””â”€ chat_message â†’ setLastTextResponse()                 â”‚
â”‚                                                          â”‚
â”‚  XurOrb.tsx                                              â”‚
â”‚  â”œâ”€ voiceState prop â†’ orb animation state                â”‚
â”‚  â”œâ”€ audioPhase prop â†’ "listening" | "speaking" | "idle"  â”‚
â”‚  â”œâ”€ audioLevel (listening RMS) â†’ orb scale/pulse         â”‚
â”‚  â”œâ”€ ttsAudioLevel (speaking RMS) â†’ orb glow              â”‚
â”‚  â”œâ”€ cadenceLevel â†’ breathing rhythm (spectral flux       â”‚
â”‚  â”‚   during listening, RMS during speaking)              â”‚
â”‚  â””â”€ handleDoubleClick â†’ startVoiceCommand()              â”‚
â”‚                                                          â”‚
â”‚  chat-view.tsx                                           â”‚
â”‚  â”œâ”€ Listens for iris:tts_word â†’ updates ttsWordIndex     â”‚
â”‚  â”‚   (highlights current word in response text)          â”‚
â”‚  â”œâ”€ useEffect deps: [ttsTotalWords, message?.words]      â”‚
â”‚  â”‚   (re-runs when ttsTotalWords arrives from tts_started)â”‚
â”‚  â””â”€ fallbackActive = false initially, enabled after 1s   â”‚
â”‚      timeout fires without backend events                â”‚
â”‚                                                          â”‚
â”‚  OrbCanvas.tsx                                           â”‚
â”‚  â”œâ”€ Canvas-based 3D orb rendering                        â”‚
â”‚  â”œâ”€ breathMode/breathLevel props â†’ animation driver     â”‚
â”‚  â””â”€ Smooth interpolation between states                  â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
```

---

## Agent-Initiated Narration (SpeakTool â†’ ConversationKernel)

Agent-initiated speech â€” web-search progress ("Searching the web forâ€¦"),
fillers ("One moment"), `ask_user` reminders, and any background narration â€”
is the SAME output stream as a normal LLM response. There is ONE frontend
narration contract; both TTS drivers feed it.

### The single narration contract

The frontend "speaking / thinking" indicator (orb + chatview) is driven ONLY
by two WS messages:

  * `audio_envelope`  â€” `{ rms, cadence, phase: "speaking" | "idle" }`
  * `listening_state` â€” `{ state: "speaking" | "idle" | ... }`

Both the normal response path (`iris_gateway._speak_response`) and the
agent-initiated path (`ConversationKernel._speak_utterance`) broadcast these.
This is the unification: "utterance" and "narration" are one concept â€” the
act of the agent speaking.

### SpeakTool (fire-and-forget emitter)

`backend/agent/tools/speak_tool.py`:

  * `speak(text, priority, interrupt)` emits `UTTERANCE_START` on the EventBus
    and returns immediately (never blocks the DER loop).
  * Text bounded to `MAX_TEXT_CHARS = 500`; pending speaks rate-limited
    (`MAX_PENDING = 3` within a 10s window) so a runaway agent can't flood TTS.
  * `UTTERANCE_START` / `UTTERANCE_DONE` are a BACKEND-INTERNAL contract
    (consumed by `SpeakBroadcaster` for external channels â€” Telegram, MCP).
    The frontend does NOT listen to them; it listens to `audio_envelope` /
    `listening_state` (above).

### ConversationKernel._speak_utterance (the single narration path)

`backend/agent/conversation_kernel.py`:

  1. `_on_utterance_start` (subscribed to `UTTERANCE_START`) spawns a daemon
     worker thread â†’ `_speak_utterance(text, interrupt)`.
  2. Resolves session_id (`session_id_getter` â†’ `voice_handler._active_session_id`
     â†’ `"default"`).
  3. Broadcasts `listening_state: speaking` + `audio_envelope` (phase speaking).
  4. Serializes playback via the shared `_NARRATION_PLAYBACK_LOCK` (below) and
     calls `pipeline.play_stream(tts.synthesize_stream(text))`.
  5. Broadcasts `audio_envelope` (phase idle) + `listening_state: idle`.

Because steps 3 and 5 use the SAME messages as `_speak_response`, the orb /
chatview "speaking" indicator now fires for agent speech exactly as it does
for a normal response â€” web search, fillers, and any background task the user
is waiting on.

### Serialization (no cut-off)

`_NARRATION_PLAYBACK_LOCK` (module-level in `conversation_kernel.py`, exposed
via `narration_playback_lock()`) serializes ALL TTS playback:

  * `ConversationKernel._speak_utterance` holds it for the full playback.
  * `iris_gateway._speak_response` waits on it (non-holding) at the start of
    its producer thread, so a response can't cut an in-flight agent utterance
    off mid-word (the web-search "Searchingâ€¦" cut-off bug).

This fixes the TTS utterance cut-off that occurred when the DER loop advanced
and the next step's audio overlapped the still-playing utterance.

---

## Stop Listening Voice Command

The user can release the microphone hands-free by saying a stop-listening
phrase. This is detected from the **transcribed speech text** â€” it does NOT
require a separate wake word or a second Violawake model. The wake word
("Hey Iris") only *opens* the session; a stop-listening phrase *closes* it.

### Trigger phrases

`iris_gateway._STOP_LISTENING_PHRASES` (matched after filler stripping via
`_normalize_for_sleep`):

- "stop listening" / "stop listening now"
- "go to sleep" / "sleep now" / "sleep mode"
- "that's all" / "thats all"
- "stop now"
- "pause listening"

Fillers stripped before matching (`_STOP_LISTENING_FILLERS`): "hey iris",
"okay", "please", "iris", "um", "uh", "yo". So "hey iris stop listening" and
"okay stop listening now" both match.

### State

`iris_gateway._sleeping_sessions: set` â€” session IDs that have been put to
sleep. Initialized in `__init__` alongside the other session-state sets.

### Entering sleep â€” `_enter_sleep_mode(session_id)`

Async coroutine invoked (via `run_coroutine_threadsafe`) from
`_on_voice_result` when a stop phrase is detected:

1. `self._sleeping_sessions.add(session_id)`
2. `self._conversation_sessions.discard(session_id)` â€” drops conversation
   mode so the next wake word starts a fresh turn
3. `voice_handler.cancel_recording()` â€” releases VAD / recording / ASR
4. Broadcasts `listening_state: "idle"` â€” orb returns to idle

**Violawake stays armed.** Only the heavy VAD/STT/TTS path is released; the
native C++ wake-word listener keeps running at low power, so a later
"Hey Iris" re-opens the session.

### Interception point â€” `_on_voice_result`

After the loop-availability check and BEFORE the empty-transcript branch,
the transcript is tested with `_matches_stop_listening()`. On a match the
gateway calls `_enter_sleep_mode(...)` and **returns immediately** â€” the
LLM is never queried and TTS never fires. Normal commands fall through to
the normal pipeline unchanged.

### Auto-relisten suppression â€” `_should_auto_relisten`

Extracted helper used by the `_speak_response` finally block. Returns
`True` only when:

- the session is in conversation mode, AND
- `session_id not in self._sleeping_sessions`

So a response that finished just before the user said "stop listening" will
NOT auto-relisten and re-open the mic â€” the session stays asleep until the
next wake word.

### Wake-word re-entry â€” `_handle_voice`

On a new wake-word detection, `self._sleeping_sessions.discard(session_id)`
clears the sleep flag so the session behaves normally again. (Barge-in does
NOT clear sleep â€” sleep and an active recording cannot coexist; the user
must wake the assistant to resume.)

### Voice State Machine addition

A `SLEEP` state is added to the voice state machine (see
[Voice State Machine](#voice-state-machine) for the full diagram):

```
SLEEP â†’ (wake word) â†’ RECORDING   (re-opens the session)
SPEAKING / IDLE â†’ (stop-listening phrase) â†’ SLEEP   (mic released, wake word armed)
```

---

## Thread Architecture

```
iris_gateway._speak_response()
â”‚
â”œâ”€â”€ Producer Thread (_producer)
â”‚   â”œâ”€â”€ Pocket-TTS synthesis via SUBPROCESS (tts_worker.py)
â”‚   â”‚   - TTSManager proxy sends text, reads base64 audio chunks
â”‚   â”‚   - Worker runs in a SEPARATE PROCESS (no GIL contention)
â”‚   â”œâ”€â”€ Push to native player OR audio_queue
â”‚   â”œâ”€â”€ Broadcast audio_envelope WS events (~10 Hz)
â”‚   â””â”€â”€ _playback_event.set() on first chunk
â”‚
â”œâ”€â”€ Consumer (main thread via pipeline)
â”‚   â”œâ”€â”€ Native C++ ring-buffer player (sub-5ms)
â”‚   â”‚   â””â”€â”€ OR sounddevice fallback (PortAudio)
â”‚   â””â”€â”€ playback_started_event parameter
â”‚
â”œâ”€â”€ Word-highlight Thread (_monitor_words)
â”‚   â”œâ”€â”€ Dynamic while-True loop (re-checks _all_words)
â”‚   â”œâ”€â”€ Character-proportional sleep at 15.8 chars/sec
â”‚   â”œâ”€â”€ Wait for _total_written_for_words > 0 (first chunk)
â”‚   â”œâ”€â”€ _word_monitor_stop event for kill
â”‚   â””â”€â”€ Barge-in: catch up remaining at 30ms intervals
â”‚
â”œâ”€â”€ Cadence Thread (_broadcast_native_cadence)
â”‚   â”œâ”€â”€ Uses RMS from producer
â”‚   â””â”€â”€ Broadcasts audio_envelope {phase:"speaking"} at 10 Hz
â”‚
â”œâ”€â”€ Post-stream Interrupt Monitor (main thread)
â”‚   â”œâ”€â”€ Polls engine.is_speech_interrupted() for 1s
â”‚   â””â”€â”€ If interrupted, broadcasts idle envelope
â”‚
â””â”€â”€ VoiceCommandHandler (recording phase)
    â”œâ”€â”€ _capture_frame() â€” AudioEngine frame listener
    â”œâ”€â”€ VAD loop thread â€” energy-based silence detection
â”‚     â”œâ”€â”€ Phonon2StreamClient â†’ fermion server WS (CPU) (JSONL)
â”‚     â”‚   â””â”€â”€ OR _whisper.transcribe() â€” CPU fallback
    â””â”€â”€ CadenceDetector.process() â€” spectral flux
```

**Thread safety guarantees:**
- `_word_monitor_stop` is instance-level â€” each new `_speak_response` sets
  the old event to kill the old monitor, then creates a fresh Event.
- Old monitor thread joined with 500ms timeout.
- WS broadcasts use `run_coroutine_threadsafe()` from threads to the
  main asyncio loop.
- `self._main_loop` is captured at iris_gateway init for thread-safe calls.

---

## WebSocket Events (Backend â†’ Frontend)

| Event | Payload | When | Purpose |
|-------|---------|------|---------|
| `listening_state` | `{ state: "idle" \| "listening" \| "speaking" \| "processing" \| "processing_conversation" }` | State transitions | Orb animation mode |
| `audio_envelope` | `{ rms, cadence, phase }` | During recording + playback (~10 Hz) | Orb breathing/speaking |
| `audio_level` | `{ level }` | During recording (legacy) | Old IrisOrb compatibility |
| `tts_started` | `{ turn_id, total_words }` (flat, not nested) | Before TTS playback starts | Frontend sets currentTtsMessageId early |
| `tts_word` | `{ word_index, total_words, is_final }` | During TTS playback | Word highlighting in chat |
| `chat_chunk` | `{ chunk }` | LLM streaming | Progressive text rendering |
| `text_response` | `{ text, sender, turn_id }` | LLM complete (user + assistant) | Final response display |
| `chat_message` | `{ content, turn_id, thinking }` | LLM complete | Final response display (legacy) |

---

## VAD State Machine

The VAD runs in `VoiceCommandHandler._vad_wait_for_speech_then_silence()`.
It is a four-state machine with adaptive noise-floor calibration (retuned
live over 0.5 â†’ 0.6 â†’ **0.8**; see history below).

### Parameters (from `backend/audio/voice_command.py`)

```python
VAD_ENERGY_THRESHOLD: float = 0.006  # fallback floor when no frames yet
VAD_MIN_SPEECH_SEC: float = 0.3      # ignore blips shorter than this
VAD_SILENCE_SEC: float = 0.8         # base end-of-speech silence (live 2026-09-04: 0.5 cut mid-sentence pauses, 0.8 covers breaths)
VAD_SILENCE_SEC_MAX: float = 1.8     # hard cap on adaptive silence (long utterances; raised 1.2 -> 1.8 in dc7139bc, 2026-10-07)
VAD_MAX_DURATION_SEC: float = 30.0   # hard cap on recording length
VAD_POLL_INTERVAL_SEC: float = 0.015 # how often VAD loop checks for new frames
```

### Tuning history (why 0.8, not 1.2)

Session 155 set 1.2 for natural pauses; a later session moved 0.5 â†’ 0.6;
commit `230ce06f` (live 2026-09-04) moved 0.5 â†’ **0.8** because 0.5 cut
mid-sentence pauses, with 0.8 covering breaths. The adaptive cap is **1.8**,
not the base â€” raised from 1.2 in `dc7139bc` (2026-10-07) because the 1.2 cap
binned against the ramp's Ã—1.5, so long utterances never exceeded ~1.18s.
Tests pin 0.8 / 0.3 / 1.8-max (`TestVADSilenceThreshold`).

### State Transitions

```
CALIBRATE
  â”‚ first ~0.5s of frames sampled as ambient (median, RMS >= 0.1 excluded
  â”‚ so beep echo can't poison it); constant drone from frame 0 becomes the
  â”‚ floor and NEVER triggers speech (anti-false-trigger by design)
  â–¼
PRE_SPEECH
  â”‚ rms >= 3.0x floor (hysteresis; floor-adaptive, 0.006 fallback)
  â”‚ sustained for VAD_MIN_SPEECH_SEC (0.3s)
  â–¼
IN_SPEECH
  â”‚ rms < 1.5x floor sustained for VAD_SILENCE_SEC (0.8s)
  â”‚ (long utterances stretch the allowance along a ramp up to the 1.8s cap)
  â–¼
DONE â†’ return True (speech detected and ended naturally)
```

### Return Values

- **True**: Speech was detected and ended naturally. Proceed to transcription.
- **False**: Only silence was captured (timeout or max duration). **Skip
  transcription** to avoid the STT engine hallucinating text from silence.

### Barge-in VAD Flush

When recording is triggered by barge-in (`flush_ms=400`), the first ~400ms
of captured frames are dropped. This lets residual TTS echo from the
interrupted playback decay before VAD speech detection begins. The flush
is applied at frame level in `_capture_frame()`.

---

## TTS Streaming Pipeline

The TTS pipeline is a producer-consumer pattern with a separate word-highlight
thread. All three threads coordinate via `threading.Event` objects.

### Producer (_producer)

The producer thread runs Pocket-TTS synthesis. It:
1. Pops sentences from `sentence_queue`
2. Synthesizes each sentence â†’ float32 PCM chunks
3. Pushes chunks to the native player OR `audio_queue` (fallback path)
4. Broadcasts `audio_envelope` events at ~10 Hz with RMS/cadence
5. Sets `_playback_event` on the first chunk pushed to the device

### Consumer (native path)

The native C++ ring-buffer player receives chunks from the producer.
- `playback_started_event` is set on first chunk
- `engine.pipeline._native_player.wait_done()` blocks until playback completes
- The consumer thread joins the word-highlight thread after playback

### Consumer (fallback path)

Uses `sounddevice.OutputStream` for PortAudio-based playback:
- Creates an async stream callback that writes chunks from `audio_queue`
- Sets `_playback_event` on first chunk written
- Closes the stream on barge-in (discards buffered audio) or stops/closes on
  normal completion

### Word-Highlight Thread (_monitor_words)

**Contract** (enforced by `TestTTSWordEventIntegration` in
`backend/tests/test_voice_pipeline.py`):
1. **All expected indices appear** (monotonically non-decreasing)
2. **No premature is_final** (`is_final=True` only after stream close)
3. **Barge-in**: remaining words catch up at 30ms intervals;
   `is_final` on the last catch-up word
4. **Dynamic word count**: re-reads `len(_all_words)` each iteration to
   catch words added by the producer from later sentences

**Timing algorithm** (character-proportional, 15.8 chars/sec):
```python
_char_prop = len(_all_words[_i]) / _total_chars_now
_est_tts_dur = _total_chars_now / 15.8
_word_dur = max(0.03, _est_tts_dur * _char_prop)
```

**Why character-proportional and not `_sd_stream.time`?**
`_sd_stream.time` is unreliable on Windows WASAPI/MME. Character-proportional
sleep is deterministic, matches the native path (proven working), and has
no OS-specific audio API dependency.

**Why 15.8 chars/sec?**
This rate closely matches the actual Pocket-TTS synthesis speed. Tuned through
multiple iterations: 12.5 (too slow, highlights lagged) â†’ 14.5 (closer) â†’
15.8 (verified perfectly in sync with TTS playback during live testing).
The `tts_started` event includes `total_words` so the frontend can derive
character-proportional timing independently.

---

## Word Highlighting Sync

Word highlighting is a three-component system: backend word events, frontend
state, and frontend rendering.

### Backend: Word Events

The word monitor thread broadcasts `tts_word` events:
```json
{
  "type": "tts_word",
  "payload": {
    "word_index": 0,
    "total_words": 5,
    "is_final": false
  }
}
```

The `tts_started` event is sent **before** the first `tts_word`:
```json
{
  "type": "tts_started",
  "turn_id": "uuid4-here",
  "total_words": 5
}
```

### Re-entrancy Race Fix

**Problem**: If `tts_started` arrives before `text_response` (assistant),
the frontend's `currentTtsMessageId` is null when the first `tts_word` events
arrive, causing the useEffect to return early and miss the first N words.

**Fix**: Both `tts_started` and `text_response` (assistant) use the **same**
`_turn_id` (generated at the start of `_speak_response`). The frontend
sets `currentTtsMessageId` from `tts_started.turn_id` immediately, so the
word highlight listener is registered before the first `tts_word` event.

### Multi-Sentence Coverage Fix

**Problem**: The original word monitor used `for _i in range(0, _wn)` which
captured the word count once at start. Words from later sentences added by
the producer were never broadcast.

**Fix**: Dynamic `while True` loop that re-reads `len(_all_words)` each
iteration. When `_i >= _current_wn`, the monitor waits for the producer to
add more words (50ms poll) or for the stream to close.

### Fallback Timing Fix

**Problem**: The frontend had `fallbackActive = true` from the start. The
200ms interval incremented `wordIndex` before the first backend event
arrived, causing the highlight to move faster than the audio.

**Fix**: `fallbackActive = false` initially. The 1-second timeout fires only
if no backend events arrive, then enables the fallback as a safety net.

### Frontend: Rendering

`chat-view.tsx` listens for `iris:tts_word` CustomEvents:
```typescript
useEffect(() => {
  const handler = (e: CustomEvent) => {
    const { word_index, total_words, is_final } = e.detail;
    setTtsWordIndex(word_index);
    setTtsTotalWords(total_words);
    setFallbackActive(false);  // Backend event received
  };
  window.addEventListener('iris:tts_word', handler);
  return () => window.removeEventListener('iris:tts_word', handler);
}, [ttsTotalWords, message?.words?.length]);
```

The effect re-runs when `ttsTotalWords` changes (from `tts_started` event).

---

## Barge-In Architecture

Barge-in is the ability for the user to interrupt TTS playback by speaking.
It involves coordinated state changes across audio, STT, and TTS layers.

### Barge-In Flow

```
User speaks during TTS playback
  â”‚
  â–¼
VAD detects speech (energy threshold)
  â”‚
  â–¼
iris_gateway.is_speech_interrupted() returns True
  â”‚
  â–¼
_speak_response() sets `interrupted` event
  â”‚
  â”œâ”€ Consumer path: closes _sd_stream (discards buffered audio)
  â”‚   OR sets _sttproc_stop (native path)
  â”‚
  â”œâ”€ Word monitor: catch up remaining words at 30ms intervals
  â”‚   (is_final on last catch-up word)
  â”‚
  â””â”€ Cadence thread: stops broadcasting speaking envelopes
  â”‚
  â–¼
start_recording(play_beep=False, flush_ms=400)
  â”œâ”€ flush_ms=400 drops first ~400ms of frames (TTS echo decay)
  â””â”€ play_beep=False skips activation chime
  â”‚
  â–¼
VAD loop runs with cleaned audio â†’ STT â†’ LLM â†’ TTS
```

### Barge-In VAD Flush

When recording is triggered by barge-in, the first ~400ms of captured
frames are dropped via `flush_ms=400`. This lets residual TTS echo from
the interrupted playback decay before VAD speech detection begins. Without
this flush, the VAD would immediately detect the echo as speech, causing
a phantom "yeah" response.

### STTPROC Stop (Always)

The STTPROC processing loop is stopped **unconditionally** in the
`_speak_response` finally block. Previously it was only stopped on the
first audio chunk push, which left the loop running forever if barge-in
happened before the first chunk.

---

## Half-Duplex Gate (Echo Avoidance)

The half-duplex gate prevents the microphone from capturing TTS playback
audio (which would cause echo and false VAD triggers).

### Mechanism

```python
# In AudioPipeline._input_callback:
if self._tts_active:
    return  # drop frame, don't forward to listeners
```

### Transitions

- **TTS starts**: `engine.set_tts_active(True)` â†’ mic frames dropped
- **TTS ends**: `engine.set_tts_active(False)` â†’ mic frames forwarded
- **Activation beep**: Wrapped in `set_tts_active(True/False)` so the
  half-duplex gate drops frames captured while the sound is audible

### Why Not Full-Duplex?

Full-duplex (simultaneous playback + recording with echo cancellation) is
complex and error-prone. Half-duplex is simpler, more reliable, and
sufficient for voice assistant use cases where the user is not expected
to speak during TTS playback (except for barge-in, which has its own
mechanism).

---

## Voice State Machine

```
IDLE â†’ (wake word / double-click) â†’ RECORDING â†’ PROCESSING â†’ SPEAKING â†’ IDLE
  â†‘                                                                          â”‚
  â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ conversation mode: auto-relisten â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
  â–²                                                                          â”‚
  â””â”€â”€ stop-listening phrase â†’ SLEEP (mic released, wake word armed) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜

SLEEP â†’ (wake word) â†’ RECORDING   (re-opens the session)

Error path: any state â†’ ERROR â†’ IDLE (2s delay)
```

### State Transitions

| From | To | Trigger |
|------|-----|---------|
| IDLE | RECORDING | Wake word detected, orb double-click, or VOICE label click |
| RECORDING | PROCESSING | VAD detects end-of-speech |
| PROCESSING | SPEAKING | LLM response ready, TTS starts |
| SPEAKING | IDLE | TTS playback complete (single-shot mode) |
| SPEAKING | RECORDING | Conversation mode auto-relisten |
| SPEAKING / IDLE | SLEEP | Stop-listening phrase detected in transcript |
| SLEEP | RECORDING | Wake word ("Hey Iris") detected |
| any | ERROR | Exception in pipeline |
| ERROR | IDLE | 2s delay, unsticks orb |

### Orb Click Behavior

`handleOrbClick` in `XurOrb.tsx`:
- If `isSpeaking` â†’ calls `cancelVoiceCommand()` to stop TTS
- If idle â†’ calls `startVoiceCommand()` to begin recording

### Three Voice-Activation Triggers (must be visually identical)

All three paths converge on the SAME state machine and the SAME orb rendering,
so the listening animation (glow halo + cadence breathing) is identical
regardless of how listening started:

| Trigger | UI action | Code path |
|---------|-----------|-----------|
| Wake word | "Hey Iris" (Violawake, **armed at backend startup**) | Violawake callback â†’ `main.py` `_on_wake_word_async` â†’ `voice_command_start` |
| Double-click | double-click orb (any state) | `handleDoubleClick` â†’ `startVoiceCommand` |
| VOICE label | click "â†‘â†‘ Voice" label (idle only) | `handleLabelClick('voice')` â†’ `startVoiceCommand` |

> **Arming note:** the wake word is the ONLY trigger that does not require a prior
> UI interaction â€” Violawake is armed in the FastAPI lifespan (`main.py`) at backend
> startup, independent of the orb. The other two triggers *start a recording
> session*; the wake word *opens* the session by firing the same `voice_command_start`
> the others send. All three converge on `iris_gateway._handle_voice`.

- `startVoiceCommand` (in `useIRISWebSocket.ts`) optimistically sets
  `voiceState="listening"`, dispatches `iris:voice_state_change`, and sends
  `voice_command_start` over the WS. The backend handler
  `iris_gateway._handle_voice` (line 1863) treats `voice_command_start` from
  double-click OR wake word identically â€” it broadcasts `listening_state:
  listening` and streams `audio_envelope` phase `"listening"` (cadence envelope
  drives the orb breathing). `useCadenceDetection` + `OrbCanvas` glow refs are
  shared, so the data/cadence path is already consistent.
- **Orb prominence fix (2026-07-15):** `XurOrb.tsx` previously forced
  `orbRetreatScale = 0.85` / `orbOpacity = 0.85` whenever a wing was open â€”
  *including during listening* â€” so a click/double-click with a wing open
  breathed at reduced prominence versus the wake word (which runs from idle at
  full prominence). Now `orbRetreatScale` / `orbOpacity` only diminish when the
  orb is **idle** behind an open wing (`isWingsOpen && !isVoiceActive`); during
  any voice-active state the orb is full prominence in EVERY orb state
  (idle / chatview open / dashboard wing open), matching the wake word.
- The VOICE label stays **hidden** when wings are open (`labelsVisible =
  !isWingsOpen && !menuOpen`) â€” intended UX. Double-click still reaches the orb
  because the orb is at `zIndex: 100` while wings sit at `zIndex: 5â€“20` and
  never overlap the orb.
- Glow color is theme/brand-color driven (`getThemeConfig().glow.color`, default
  'aether' = cyan `hsl(190,100%,50%)`) and is identical for all three triggers.

---

## Memory Budget

LLM memory depends on the user's selected provider (see Phase 4). These are
the fixed audio-pipeline costs:

| Component | VRAM | RAM | When |
|-----------|------|-----|------|
| Phonon-2 STT server (CPU) | 0 | ~600 MB | Spawned at backend boot; 20-min idle exit, respawns on next utterance |
| faster-whisper (int8) | 0 | ~40 MB | Final-segment fallback if the stream is cold/dead/empty |
| Violawake (ONNX + OWW) | 0 | ~50 MB | Always (wake word) |
| sherpa-onnx runtime | 0 | (included above) | No torch at STT runtime; cuDNN via torch bundle |
| Native C++ player | 0 | ~1 MB | During TTS playback |
| Pocket-TTS worker (subprocess) | 0 | **~2.05â€“2.3 GB commit** (~1.1 GB resident fresh, decaying toward ~0.3 GB over idle hours; 438 MB weights on disk) â€” **resident while the backend runs** (2026-09-30: loads at startup, no idle unload by default; capped by the 500 MB growth recycle + reload). Spawn env MUST carry `MKL_DISABLE_FAST_MM=1` (else +25MB/synth leak, session-306) | From backend startup; recycled (and reloaded at once) only on growth |
| **Total (audio pipeline, phonon-2, TTS live)** | **0** | **~2.5 GB commit** | measured 2026-09-07: backend 1.30 + worker 2.05 GB |
| **Total (audio pipeline, phonon-2, TTS idle)** | **0** | **~1.3 GB commit** | measured 2026-09-07 post-unload (was 3.35â€“3.59 GB before REQ-28). Since 2026-09-30 the worker is not unloaded when idle, so the LIVE row applies at rest too (owner accepted the memory for "ready with the backend") |
| **Total (audio pipeline, whisper)** | **0** | **~95 MB** | â€” |

**Watchdog thresholds** (in `backend/core/memory_watchdog.py`):
- Warning: 5000 MB
- Critical: 7000 MB

LLM provider memory (separate, user-selected):
| Provider | VRAM | RAM |
|----------|------|-----|
| LM Studio (local model) | varies by model | varies by model |
| iris_local (llama-cpp) | varies by GGUF | varies by GGUF |
| Ollama | varies by model | varies by model |
| Remote API (OpenAI, Anthropic, etc.) | 0 | ~10 MB (HTTP client) |

---

## Error Recovery

| Failure | Recovery |
|---------|----------|
| STT server down/cold | Final falls back to faster-whisper (CPU) |
| STT stream error | Falls back to faster-whisper, logs error once |
| STT hallucination from silence | `_vad_wait_for_speech_then_silence()` returns False â†’ skip transcription |
| TTS synthesis error | `_succeeded=False` â†’ sends idle state (unsticks orb) |
| TTS subprocess crash | TTSManager proxy restarts the worker; next synthesis retries |
| Native player fails | Falls back to sounddevice (PortAudio) |
| WebSocket disconnect | Frontend reconnects, state resets to idle |
| LM Studio unreachable | Shows fallback model list (expected when not using LM Studio) |
| PortAudio init slow | Lazy-loaded on first audio use, not at startup |
| STTPROC infinite loop | Fixed: always stopped in `_speak_response` finally block |
| Word monitor thread leak | Fixed: `_word_monitor_stop` is instance-level, old thread killed + joined |
| Barge-in echo | Fixed: `flush_ms=400` drops first ~400ms of frames |
| Output device "Default" string | Fixed: resolve "Default" â†’ None for sounddevice compatibility |
| Timer(2.0) orphan | Fixed: stored as `_idle_timer`, cancelled on next recording start |
| Activation beep during barge-in | Fixed: `play_beep=False` skips beep during re-recordings |
| .env PICOVOICE_ACCESS_KEY missing (Porcupine era) | Legacy row: Violawake needs no key and runs fully offline; kept for history |
| STT hallucination after barge-in | Fixed: RMS guard (`< 1e-4`) skips STT on near-silence |
| STT server cold on first utterance | The boot warm covers it; a cold utterance falls to whisper; `_transcribe_via_the old engine` waits (bounded 25s) for the GPU engine instead of bailing to whisper |
| faster-whisper cold import (~126s) blocks a live turn | Fixed (2026-09-03): `_get_whisper` uses a `_whisper_loading` flag, not a lock held across the import â€” the +90s warm-up never blocks a live transcription thread (waits up to 5s then skips whisper) |
| TTS worker dies mid-synthesis on long text | **ROOT CAUSE FOUND + GUARDED (2026-09-07; was OPEN since 2026-09-03)**: the documented deaths match the stderr-pipe backpressure incident signature exactly (same date, ~853-char synthesis, 30 s of silence, manager kills a *healthy* worker) â€” fixed since `3b09f929` added the stderr drain thread. Reproductions now SURVIVE: 2500 chars â†’ 61.7 s, 3.0M samples, alive; 7500 chars â†’ 196.5 s, 9.2M samples, alive. Residual measured risk (not fragility): one synthesis retains ~0.15â€“0.19 MB/char in native arenas (+1082 MB for 7500 chars), so ~10k+ char single requests could OOM â€” mitigated by the `_MAX_SINGLE_SYNTH_CHARS=2000` sequential-split guard in `synthesize_stream` (identical audio, compact runs between pieces; pinned by `test_tts_lifecycle.py` split tests). Remaining sub-item (untouched): reset `_tts_active` even when the producer is stuck â€” still open. The 30 s chunk-gap timeout is intentionally NOT shortened (healthy chunks stream continuously; only true silence trips it). |

---

## Test Coverage

### Test Files

- `backend/tests/test_voice_pipeline.py` â€” 88 unit/integration tests + 3 new regression tests (91 total)
- `backend/tests/test_latency_metrics.py` â€” 8 latency metric tests
- `backend/tests/test_chunk_callback_nonstreaming.py` â€” 6 chunk callback / DER path tests
- `backend/tests/test_barge_in.py` â€” 40+ tests
- `backend/tests/test_conversation_kernel.py` â€” 12 tests
- `backend/tests/test_voice_pipeline.py::TestStopListening` â€” 21 tests (phrase match incl. fillers/negatives, pipeline interception skips LLM/TTS, auto-relisten suppression, sleep entry, wake-word re-entry)
- `backend/tests/contract/test_narration_broadcast.py` â€” 4 tests (narration speakingâ†’idle order, serialization via the lane scheduler's single worker (REQ-7 AC7.1; the narration lock is removed), no-broadcast unwired, gateway wires broadcaster). Session-309 deduplicated the stale root twin into this file.
- `backend/tests/behavioral/test_tts_memory_envelope_behavior.py` â€” concurrent first speaks spawn exactly one worker (hung before 2026-09-30, see Known Issues), warm-worker reuse, reap-then-speak respawn
- `backend/tests/unit/test_tts_lifecycle.py` â€” 16 tests (REQ-28: no spawn in the constructor (the boot load comes from the lifespan since 2026-09-30), once-per-process prewarm, unload decision matrix, graceful reap + active sparing, respawn after reap, voice-state cache hit, post-synthesis compact hook, 2000-char split guard, worker spawn sets `MKL_DISABLE_FAST_MM=1` + respects operator override)
- `backend/tests/contract/test_tts_subprocess_contract.py` â€” worker JSONL protocol (ping/synthesize/shutdown), float32 chunks at 24 kHz, crash recovery (spawns a REAL worker)
- `backend/tests/unit/test_tts_pocket_load.py` â€” model-load contract; 1 test stale at HEAD (`test_tts_manager_uses_language_not_variant` pins the pre-split in-process loader â€” reported, not modified)

### TestWordMonitorCharacterProportional (6 unit tests)

Verifies the character-proportional algorithm contracts:
- Word events fire in order
- Total events match word count
- Barge-in catch-up fires is_final
- Multi-sentence word coverage

### TestTTSWordEventIntegration (7 integration tests)

**Contract** (enforced by these tests):
1. All expected indices appear (monotonically non-decreasing)
2. No premature is_final (is_final=True only after stream close)
3. Barge-in: remaining words catch up at 30ms intervals
4. Multi-sentence: words from later sentences are broadcast

**Test cases**:
- `test_tts_word_events_for_single_sentence`
- `test_barge_in_catchup_integration`
- `test_tts_started_events_include_turn_id`
- `test_multi_sentence_dynamic_word_count`
- `test_text_response_includes_turn_id_matching_tts_started`
- `test_text_response_turn_id_source_code_contract`
- `test_tts_play_sends_tts_started_not_listening_state`

**Critical**: `_make_mock_gateway` uses `AsyncMock` for `broadcast_to_session`
and `send_to_client`. `MagicMock` lacks `__await__` in Python 3.14, so
`run_coroutine_threadsafe()` would raise `TypeError` silently.

### Contract Warning

The `_monitor_words` function has a contract comment:
```python
# CONTRACT: TestTTSWordEventIntegration enforces:
#   1. All expected indices appear (monotonically non-decreasing)
#   2. No premature is_final (is_final=True only after stream close)
#   3. Barge-in: remaining words catch up at 30ms intervals
# DO NOT change this function without updating the tests.
```

---

## Known Issues & Recent Fixes

### The wake word needed "heyyyy iris", noise opened the pipeline, the first open failed (fixed 2026-10-25/26)

**Symptom (owner, live 2026-10-25 21:58â€“22:30).** Several tries per wake, only
a drawn-out "heyyyy iris" worked; background noise still opened the pipeline;
on the first open the request was dropped ("Buffer had 0 frames"); the second
reply took 99 s to its first word.

**Causes (logs + `logs/stackdump.log`).**
1. The streak gate (4 chunks) failed the owner's normal phrase (runs 1â€“3).
2. The 2026-10-24 confirm ran inside the take, so noise got a chime and a
   recording first.
3. The confirm used whisper, which was not loaded: import + load ~35 s, the
   confirm gave up at 20 s and rejected a real "Hey Iris". Phonon-2 had been
   warm since 22:07 and did transcribe the request.
4. The 99 s reply: a 14 s stall in the turn-start chain recall (an index added
   for the memory surface stole the planner â€” S119) and 7 extra DER steps,
   because no prompt told the agent the turn was spoken ("I cannot process
   audio").

**Fixes.** The pre-open judge (above, S120); whisper warmed at boot; the judge
decodes one short pass; `idx_memory_chain_created_by_domain`; a CHANNEL line in
the planning and step prompts of spoken turns (`_voice_turn_note`).

### TTS cold start landed inside turns; concurrent-spawn hang; set_voice always failed (fixed 2026-09-30)

**Symptom (coding eval c11, 2026-09-29).** The worker spawned on the first WS
connect at 23:16:21 and reported ready at 23:21:27 â€” **5 min 6 s**, past the
300 s startup deadline, so every synthesis in between logged "Worker startup
timed out" and produced ZERO audio. Its model load (23:20:23 â†’ 23:21:23)
landed inside a coding turn and starved the CPU: the step's `pytest` took
~110 s instead of ~2 s. The first real sentence then paid "Prompting text
took 15622 ms" (171 ms for the next).

**Where the 5 minutes went (measured).** 3 min 47 s of Python imports before
the model load (`from pocket_tts import TTSModel`; torch 54 s + pocket_tts
55 s = **110 s cold on an idle machine vs 5.1 s warm** â€” the same files
cached), 61.5 s model load, 2.8 s voice state from cache. Root cause of the
cold number: **C: is a 97%-full 7200 rpm hard disk** (Toshiba DT01ACA100, 28 GB
free) holding Python, site-packages, the HF cache and `data/memory.db`; D: is
an almost empty NVMe SSD. The same cold-read cost shows up in SQLite scans
and `pytest` startup. A move of the hot folders to D: is planned (owner
decision 2026-09-30; plan in `docs/audits/2026-09-29/`).

**Fixes.**
- TTS loads with the backend and the probes gate on it (Phase 5 lifecycle
  above) â€” no turn can start during the load.
- Warm-up sentence before "ready" â€” removes the 15.6 s first-sentence cost.
- Idle unload off by default; growth recycle + immediate reload.
- **Concurrent-spawn hang:** only the waiter that read the single "ready" line
  stopped; the others (including the spawner, holding `_proc_lock`) waited out
  their 300 s budget. `_wait_ready` now stops on `self._ready`.
  `test_tts_memory_envelope_behavior.py::test_concurrent_first_speak_spawns_exactly_one_worker`
  hung at 120 s on the old code; it passes now.
- **`set_voice` always reported `voice_error`:** `_voice_state = None` inside
  `main()` had no `global`, so the name was local to all of `main()` and the
  success check read that local `None` after `_load_voice_state()` had set the
  module value (same defect class as CADUCEAN_ARCHITECTURE.md Â§10 rule 7).
  `main()` now declares `global _voice_name, _voice_state` once.

### Parakeet silently ran on CPU for ~9 days â€” bad cuDNN path + silent fallback (fixed 2026-09-12)

**SYMPTOM**: the sherpa worker spawned a ~750 MBâ€“1.3 GB `python.exe`
(`backend.audio.parakeet_sherpa_worker`) on the first wake word and built the
recognizer **on CPU**, while this document (line 70) and
`HANDOFF_AUDIO_PIPELINE.md:261` both state Parakeet is GPU. The operator's
"my Parakeet was always on my GPU" was correct for the **old transformers
worker** (`parakeet_worker.py`, hardcoded `device_map="cuda:0"`) and had been
false since the 2026-09-03 sherpa swap.

**ROOT CAUSE (two defects, one silent)**:
1. `backend/audio/parakeet_sherpa.py:_torch_lib_dir()` returned
   `<site-packages>/lib` instead of `<site-packages>/torch/lib`. torch bundles
   cuDNN 9 (`cudnn64_9.dll`) in `torch/lib`, so the directory it put on the
   DLL search path held no cuDNN. ORT then failed
   `Error loading ... cudnn64_9.dll ... missing` and `build_recognizer()`
   caught it and retried `cpu`.
2. `PROVIDER` defaulted to `"cpu"` and `IRIS_PARAKEET_PROVIDER` was set
   **nowhere** (verified: unset at Machine, User, and Process level), so the
   GPU path was never even requested.
3. The fallback logged only `provider 'cuda' failed (...) â€” trying next`,
   which reads as a routine retry. Nothing distinguished "GPU built" from
   "silently downgraded to CPU".

**EVIDENCE**: every `recognizer built (provider=...)` line in the log history
from 2026-09-04 through 2026-09-12 10:15 reads **`provider=cpu`** (13 builds).
The first `provider=cuda` build is 2026-09-12 10:34, after the fix.

**FIX**:
- `_torch_lib_dir()` now joins `os.path.dirname(_spec.origin)` + `lib`
  (i.e. `<torch>/lib`) â€” the directory that actually contains the cuDNN DLLs.
- `.env` now sets `IRIS_PARAKEET_PROVIDER=cuda`, matching the documented
  operator decision.
- `build_recognizer()` logs a loud `FALLBACK: requested provider=... but built
  provider=...` warning whenever the built provider differs from the requested
  one, so a downgrade can never be quiet again.

**VERIFIED LIVE (2026-09-12)**: a real `voice_command_start` built
`recognizer built (provider=cuda)` in ~53 s, and `nvidia-smi` listed the
worker PID in its compute-apps set with GPU memory rising 1301 â†’ 1667 MiB.
Honest limit: per-process VRAM attribution reads `[Insufficient Permissions]`
on this box, so the GPU evidence is the explicit build line + the PID in the
compute-apps list, not a clean per-process number.

**PINNED**: `backend/tests/contract/test_parakeet_provider_contract.py`
(CT-PP1..CT-PP4) â€” proven-failable: reverting the fix fails 2 of the 5
assertions (the path shape and the loud fallback).

**LESSON**: a fallback that keeps the feature working is not automatically a
safe fallback â€” if it can silently move work off the hardware the user chose,
it must be loud, and the chosen provider must be pinned by a test.

### Wake Word "not working after restart" â€” startup-window timing (documented 2026-07-17)

**SYMPTOM**: After a backend (re)start, saying "Hey Iris" does nothing â€” the orb
doesn't react and no recording starts.

**ROOT CAUSE (timing, not a code regression)**: Violawake is armed in the FastAPI
lifespan via `audio_engine.initialize_detector()` (`main.py`), which runs *before*
`audio_engine.start()`. But Violawake arms inside the FastAPI lifespan: if
"Hey Iris" is spoken before `initialize_detector()` returns, it is silently
dropped. The backend itself is READY in ~22 s (measured 2026-09-03), so this
window is now seconds, not minutes. Until `initialize_detector()` returns,
logs `wake_detector_initialized=False. Wake word detection never started.` and drops
frames. If "Hey Iris" is spoken during that load window, it is silently dropped. The
`AUDIO DIAG ... Wake word: READY` line marks the point Violawake is live.

**VERIFIED**: The current backend startup log shows
`[AUDIO DIAG] ... Wake word: READY | Pipeline: RUNNING | wake word detection active`
â€” so the wake word IS armed and functional once the backend has finished loading.

**RESOLUTION / guidance**:
- Wait for the `AUDIO DIAG ... Wake word: READY` line (or ~30 s after backend start)
  before testing the wake word.
- The wake word does NOT require any orb click or UI interaction to arm â€” it is armed
  at startup. (The earlier belief that it needed an orb double-click was incorrect;
  that only *starts a recording session*, which the wake word also does via its own
  callback.)
- Requires an active frontend WS session for client `"iris"` (the frontend connects
  to `ws://host:8090/ws/iris`); without a connected browser the headless fallback
  (`voice_headless`) is used.
- See [Phase 1: Wake Word Detection â†’ Arming lifecycle](#phase-1-wake-word-detection)
  and [Wake Word â†’ Session Routing](#wake-word--session-routing) for the full path.

### Session 158 (2026-07-15) â€” Orb Listening Animation Consistency (double-click + VOICE label == wake word)

**RESOLVED**:
- Requirement: the orb's listening animation (glow halo + cadence breathing)
  must be IDENTICAL for the three voice-activation triggers â€” "Hey Iris" wake
  word, double-click orb, and VOICE label click â€” in EVERY orb state (idle,
  chatview open, dashboard wing open). The wake word is the proven-consistent
  reference standard.
- Root cause of the inconsistency: `XurOrb.tsx` forced `orbRetreatScale = 0.85`
  and `orbOpacity = 0.85` whenever `isWingsOpen` â€” *including during
  listening/speaking* â€” so a click/double-click with a wing open breathed at
  reduced prominence versus the wake word (which runs from idle at full
  prominence). The data layer was already shared (backend
  `iris_gateway._handle_voice` line 1863 treats `voice_command_start` from
  double-click OR wake word identically; `useCadenceDetection` + `OrbCanvas`
  glow refs shared), so only the visual prominence diverged.
- Fix: `orbRetreatScale` / `orbOpacity` now only diminish when the orb is
  **idle** behind an open wing (`isWingsOpen && !isVoiceActive`). During any
  voice-active state the orb is full prominence regardless of wing state, so
  all three triggers render the same listening animation. VOICE label stays
  hidden when wings open (intended UX); double-click still reaches the orb at
  `zIndex: 100` (wings at `zIndex: 5â€“20`, never overlap).
- Verification (live, 2026-07-15):
  - **Backend reaction**: a WebSocket client sent `voice_command_start` to
    `ws://localhost:8090/ws/<client_id>` and received `listening_state:
    listening` immediately, then `audio_envelope` phase `"listening"` with a
    rising cadence envelope (0.0 â†’ 0.75) â€” the exact signal that drives orb
    breathing. This is the shared handler for both click/double-click triggers.
  - **Orb visual**: drove the UI in a browser â€” double-click orb Ã—2 and VOICE
    label click Ã—2. Screenshots confirm idle = calm dot (no halo); all four
    listening shots show the identical large glowing/breathing halo,
    consistent regardless of trigger. Glow color is theme-driven (cyan/teal for
    the default 'aether' theme, RGB â‰ˆ 21,63,77), identical across triggers.
  - Each trigger was verified twice, satisfying the "verify each trigger twice"
    protocol (orb change + backend reaction).

### Session 156 (2026-07-13) â€” Agent Narration Unification

**RESOLVED**:
- Agent-initiated speech (SpeakTool / fillers / ask_user) now drives the SAME
  frontend "speaking" indicator as normal LLM responses. Previously
  `ConversationKernel._speak_utterance` called `pipeline.play_stream()`
  directly and emitted no `audio_envelope` / `listening_state`, so web-search
  progress, fillers, and background narration showed no UI. Now it broadcasts
  `audio_envelope` (phase speakingâ†’idle) + `listening_state` (speakingâ†’idle) â€”
  the single narration contract.
- TTS utterance cut-off fixed via `_NARRATION_PLAYBACK_LOCK` shared between
  `ConversationKernel._speak_utterance` and `iris_gateway._speak_response`.
  The response waits for any in-flight agent utterance before playing, so it
  can't cut narration off mid-word.
- Design decision: "utterance" == "narration" (one concept). `UTTERANCE_START`
  / `UTTERANCE_DONE` remain a backend-internal contract for `SpeakBroadcaster`
  (external channels); the frontend consumes only `audio_envelope` /
  `listening_state`.

### Session 157 (2026-07-13) â€” Stop Listening Voice Command

**RESOLVED**:
- Hands-free "stop listening" voice command, detected from the **transcribed
  speech text** (no separate wake word / Violawake model). Phrases: "stop
  listening", "go to sleep", "that's all", "pause listening", etc. (fillers
  like "hey iris" / "okay" stripped first via `_normalize_for_sleep`).
- `iris_gateway._sleeping_sessions: set` tracks asleep sessions.
  `_enter_sleep_mode()` adds the session, drops conversation mode, calls
  `voice_handler.cancel_recording()`, and broadcasts `listening_state: idle`.
  Violawake stays armed â€” a later "Hey Iris" re-opens the session.
- Interception in `_on_voice_result`: a stop phrase returns early (skips
  LLM/TTS). Normal commands are unaffected.
- Auto-relisten suppressed via extracted `_should_auto_relisten()` helper
  (adds `session_id not in self._sleeping_sessions`), so a response that
  finished just before "stop listening" won't re-open the mic.
- Wake-word re-entry in `_handle_voice` clears the sleep flag
  (`_sleeping_sessions.discard`). Barge-in does NOT clear sleep (sleep and an
  active recording cannot coexist).
- 25 new tests pass: `TestStopListening` (21) + `test_narration_broadcast.py`
  (4). Pre-existing failures in `test_domain2_voice.py` (DER_TOKEN_BUDGETS
  KeyError) and `test_barge_in.py::test_idle_timer_is_daemon` are unrelated to
  this change.

### Session 155 (2026-07-05) â€” Pipeline Solidified (commit 3997c3ca)

**RESOLVED**:
- Word highlighting regression â€” `turn_id` not propagated through
  `iris:text_response` CustomEvent. Backend sends `turn_id` at top level of
  WS message but handler only destructured from nested `payload`. Fixed:
  extract `message.turn_id` and pass through CustomEvent detail.
- Play-button TTS orb breathing â€” orb did not animate when user clicks play
  button on assistant response. Fixed: `tts_play` backend sends `tts_started`
  (with `turn_id` + `total_words`) instead of `listening_state: speaking`.
  Frontend XurOrb added `playbackSpeaking` state listening to
  `iris:tts_started`/`iris:tts_word(is_final)` for isolated breathing.
- Character-proportional timing tuned to **15.8 chars/sec** (was 12.5, then
  14.5). Verified perfectly in sync with TTS playback during live testing.
- 3 new targeted regression tests added (91/91 passing):
  - `test_text_response_includes_turn_id_matching_tts_started`
  - `test_text_response_turn_id_source_code_contract`
  - `test_tts_play_sends_tts_started_not_listening_state`

### Session 154 (2026-07-05) â€” Major Checkpoint (commit fa9313c7)

**RESOLVED**:
- Re-entrancy race (tts_started missing turn_id) â€” frontend now registers
  word highlighting listener immediately
- Multi-sentence word coverage â€” dynamic while True loop re-checks
  `len(_all_words)` instead of fixed-range for
- Fallback timing race â€” `fallbackActive` starts false, enabled only after
  1s timeout without backend events
- AsyncMock for WS manager in tests â€” `MagicMock` lacks `__await__` in
  Python 3.14, `run_coroutine_threadsafe` silently failed
- `_turn_id` in `text_response` â€” assistant responses now use same `_turn_id`
  as `tts_started` (was generating separate UUID)
- 140 tests passing (130 legacy + 6 unit + 4 integration)

**REMAINING TWEAKS** (all resolved in session 155):
- VAD sensitivity tuning (`VAD_SILENCE_SEC` increased from 0.75s to 1.2s)
- Word highlighting sync (`chars_per_sec` tuned from 10 â†’ 12.5 â†’ 14.5 â†’ 15.8)

### Session 153 (2026-07-04) â€” Barge-In + STTPROC Fix (commit 42f9c9cf)

**RESOLVED**:
- STTPROC infinite loop â€” always stopped in `_speak_response` finally block
- Concurrent word monitor threads killed â€” `_word_monitor_stop` is
  instance-level
- Barge-in VAD echo flush â€” `flush_ms=400` drops first ~400ms of frames
- Word highlighting: character-proportional timing (replaced unreliable
  `_sd_stream.time`)
- `is_final` skipped on barge-in â€” main thread's `is_final` broadcast is
  skipped when `interrupted.is_set()`

### Session 152 (2026-07-03) â€” Output Device + Word Highlight Fix (commit 4b5d676f)

**RESOLVED**:
- Output device "Default" string fix â€” `"Default"` â†’ `None` in three places
  (engine.py, voice_command.py, iris_gateway.py). STTPROC and beep now work.
- Word monitor `is_final` fix â€” `is_final: True` sent from main thread
  after stream closes.

### Session 151 (2026-07-02) â€” Parakeet Hallucination Fix (commit 2cc1b307)

**RESOLVED**:
- VAD/Parakeet hallucination fix â€” `_vad_wait_for_speech_then_silence()`
  returns `bool`, `_run_transcription()` skips Parakeet when `False`, RMS
  guard (`< 1e-4`). Prevents phantom "yeah" responses.

### Session 150 (2026-07-01) â€” Comprehensive Architecture

- Created this document as the definitive reference for the audio pipeline.
- All values verified against `backend/audio/voice_command.py` and
  `backend/iris_gateway.py`.

### Session 286 (2026-09-03) â€” Parakeet STT engine swap (transformers â†’ sherpa-onnx, GPU)

**RESOLVED** (the 8-minute cold STT):
- The transformers subprocess worker took ~500 s cold (torch import chain +
  723-tensor Python dispatch on HDD) before Parakeet transcribed anything; the
  faster-whisper fallback was itself import-bound (`import ctranslate2` = 126 s
  cold). Prior "17 s warm" figures are warm-page-cache-only.
- `ParakeetTranscriber` (`backend/audio/voice_command.py`) reimplemented on the
  sherpa-onnx native runtime (int8 v3 transducer, `IRIS_PARAKEET_PROVIDER`
  default `cuda` with CPU fallback) inside the same class shell: same lazy
  first-speech build, same `_loading`/`_loaded`/`_load_error` flags, same
  `parakeet*` latency strings, same 20-min idle VRAM release, decode bounded by
  `TRANSCRIBE_TIMEOUT_SEC`. New factory module `backend/audio/parakeet_sherpa.py`;
  `sherpa-onnx` pinned in `requirements.txt`. Word timestamps on
  `last_timestamps` (reserved for long-form video transcription).
- Measured (Hey Iris wav, RTX 3070): import 1â€“2.6 s, ready 12â€“22 s cold,
  "Hey Iris" 0.3 s warm CUDA / 0.16 s CPU, idle backend 0.39 GB (nothing STT
  loads at boot). 32 tests pass; 5 failures byte-identical to pre-change
  baseline (stale transformers seam + gateway drift â€” reported, not reconciled);
  the swap healed 3 stale `_load_model_worker` tests.
- Rejected with evidence: official v3 GGUF via llama-server (llama.cpp has no
  Parakeet support â€” needs parakeet.cpp/transcribe.cpp/sherpa instead),
  community fp16 export under CUDA EP (transcribes garbage; correct on CPU),
  TensorRT (no transducer support), a new sidecar server (transcriber already
  provides the isolation; a port only adds ops surface).
- Dormant on purpose: `parakeet_worker.py` stays on disk because
  `test_memory_optimization_contract.py` pins its source (deleting it needs a
  spec change first); `parakeet_service.py` (:8765) untouched (separate service).
  Deleted data only: transformers fp16 cache, rejected fp16 export, install
  tarball (~2.9 GB reclaimed). Model lives at
  `data/models/parakeet-sherpa/...v3-int8/`.
- TTS double-click warm-up (`iris_gateway.py` `voice_command_start` mirrors the
  wake-word warm-up) verified live in the backend log same session.

### Session 286b (2026-09-03) â€” Worker subprocess isolation + cold-start honesty

**RESOLVED** (two live-session failures the clean-room pilots missed):
- The in-process sherpa engine failed in production: the backend preloads PyPI
  `onnxruntime` for the wake-word backbone, and Windows binds the sherpa CUDA
  provider against the already-loaded incompatible build (plus the env carries
  BOTH `onnxruntime` 1.25 and `onnxruntime-gpu` 1.27 overwriting each other).
  Pilots never saw it â€” they ran in processes without the preloaded ORT.
- The engine now runs in a dedicated worker SUBPROCESS
  (`backend/audio/parakeet_sherpa_worker.py`, JSONL stdin/stdout, torch never
  imported â€” cuDNN located by path probe, parent prepends it to PATH at spawn).
  The worker owns the only ORT in its process, so no package upgrade can
  re-break GPU STT. Same public surface (`_ensure_loaded`, flags, `parakeet*`
  latency strings, 20-min idle-exit) â€” pipeline and mocked tests unchanged.
- Cold first-speech watchdog ERROR: `import ctranslate2` costs ~126 s on HDD
  *on the transcription thread* â†’ 60 s watchdog â†’ orb ERROR. faster-whisper
  now warms in background 90 s after boot (`main.py` lifespan); first
  transcription is instant thereafter. The old "~1â€“2 s" comment corrected.
- Backend file logging unified: EVERY launcher (manager, direct,
  Tauri sidecar) now writes `.iris-logs/backend-<ts>-pid<PID>.log` in-process
  (`backend/core/logging_config.py`); pid-stamped so concurrent instances
  never interleave. `IRIS_LOG_DIR` still overrides the directory.

**Lesson recorded**: component benchmarks are not system verification â€” the
process environment (preloaded modules, cold disk, real audio) IS part of the
system under test. Pilots must run backend-like from now on.

### Session 302 (2026-09-07) â€” TTS lifecycle rework + leak verdict (REQ-28)

> AMENDED session-306: the "flat, retained arenas not a leak" verdict below
> was overturned by deeper probing (4 syntheses are not enough to see a
> +25MB/synth slope through Â±30MB noise â€” 30 syntheses showed it linear, no
> plateau). See "Session 306 â€” TTS worker memory leak (Intel MKL fast-MM)"
> for the corrected root cause, fix, and guards. The lifecycle mechanics in
> this section (lazy/prewarm/unload/cache/compact) stand as written.

**RESOLVED** (the 2.3 GB idle worker):
- Leak probe (own worker, 3 syntheses + 60 s idle): 2307.5 â†’ 2275.5 / 2304.2 /
  2277.5 â†’ 2277.4 MB â€” flat within Â±30 MB noise. Verdict: **retained arenas,
  not a leak** (no per-use growth; freed native memory stays committed).
- Lifecycle now: lazy at boot (`IRIS_TTS_EARLY_SPAWN=1` restores old spawn),
  pre-warm on WS connect (`main.py` endpoint, non-blocking, once per process),
  idle unload after `IRIS_TTS_IDLE_TIMEOUT_S` (default 600 s, graceful
  `shutdown` â†’ 10 s wait â†’ kill), transparent respawn on next synthesis.
  All five transitions proven live against the real backend (see Phase 5).
- Voice-state disk cache (`data/tts_voice_cache/voice_state_<sha>.pt`, 3.5 MB):
  10.7 s TOMV2 encode â†’ ~0 s load; respawn ready in 6 s (was ~19 s+).
- Post-synthesis compact in the worker after every request: `gc.collect()` â†’
  ucrt `_heapmin` decommit â†’ working-set trim. Best-effort, can never fail
  a completed synthesis.
- Doc honesty: `tts.py` claimed "~100 MB RAM" (weights-only figure) for a
  2.3 GB process â€” corrected to measured commit/resident figures.
- `test_tts_pocket_load` repointed at the worker's `_load_model` (same
  language-not-variant requirement, correct address â€” was pinning the
  pre-split in-process proxy).

### Session 306 (2026-09-07) â€” TTS worker memory leak, fixed (Intel MKL fast-MM)

**SYMPTOM**: TTS worker private bytes grew ~25MB per synthesis, linear over
30 syntheses (+745MB), no plateau â€” two independent workers reproduced it.
The old Session-302 probe (4 syntheses) read it as flat noise.

**WHY NO LOG CAUGHT IT (blind spot, read this first)**: every line the TTS
stack logs describes *speed and events* â€” synthesis time, real-time factor,
chunks, ready/reap transitions. All of those looked perfect (RTF stayed
~1.9x). Nothing anywhere in the pipeline logs *native memory*, and Python's
garbage collector cannot see the hoard (below). A leak that costs speed
would have paged us; a leak that costs only bytes is silent. Any future
native-memory suspicion must be answered with private-bytes measurement
(`scripts/measure_memory.py` pattern), never with log inspection.

**ROOT CAUSE**: Intel MKL (the math library torch uses for CPU number
crunching) runs its own private memory manager that keeps per-call scratch
"in case it's needed again" â€” and never gives it back. Each sentence filed
~18MB into that private cabinet. Python-side forensics proved the negative:
threads flat at 1, Python object count flat, shared voice state flat at 3MB,
`copy_state=False` corrupts audio (the per-call deepcopy is load-bearing â€”
never touch it), torch profiler names only already-freed transients,
single-threaded run changes nothing, KV-cache sizing is proportional to text.
The ~19MB of per-call torch temporaries is freed correctly; MKL kept its cut.

**FIX** (`backend/agent/tts.py`, worker spawn env â€” 12 lines, zero behavior
change): `MKL_DISABLE_FAST_MM=1` (operator override respected; ignored on
non-MKL builds). MKL then allocates through plain malloc so freed blocks are
reused. Measured through the real spawn path: slope 25 â†’ 7MB/synth, warm
first-audio still 0.2s, same voice, same RTF. Pinned by
`test_worker_spawn_disables_mkl_fast_mm` (+ override test) in
`test_tts_lifecycle.py` â€” deleting the flag fails the suite.

**RESIDUAL (known, bounded, not silently dropped)**: ~7MB/synth linear
through 40 syntheses â€” CRT-heap fragmentation from torch transient churn,
no code retainer, no plateau. No fix exists that doesn't trade something
away (periodic respawn costs latency churn, fewer threads costs speed, a
custom allocator is platform-fragile). Bounded in practice by the existing
600 s idle-unload. AC28.2's literal â‰¤50MB/10 gate stays red (+75/10);
revisit only with a library-side allocator fix or an accepted recycle design.

**RE-CHECK PROCEDURE (if memory suspicion returns)**: 1) sample worker
private bytes across â‰¥10 real syntheses (first-synth arena setup excluded
from slope math); 2) compare threads / gc-object count / shared-state bytes
across the run â€” if all flat, suspect native allocator, not code; 3) test
`MKL_DISABLE_FAST_MM` and thread-count variants in-process before touching
any call path; 4) never "fix" by buffering streaming calls (regresses
first-audio latency) or by weakening the gate.

### Session 302b (2026-09-07) â€” test-harness reconciliation (no production change)

**RESOLVED** â€” pre-existing reds triaged, harness repaired, assertions intact:
- VAD drift: `VAD_SILENCE_SEC` 0.8 (live-tuned `230ce06f`) vs tests/doc
  pinning 0.6/1.2, plus the loop's CALIBRATE mechanics the old stimulus
  never fed. Tests re-pinned to 0.8/0.3/1.2-max with cited evidence; frames
  tests now lead with quiet calibration; new drone test pins the
  calibration floor (constant noise never triggers). Doc Â§VAD rewritten.
- Mock drift: `test_voice_pipeline` gateway mock + `test_latency_metrics`
  gateways gained the `_voice_handler` / `_active_conversation_id` attrs
  the real `__init__` sets; parakeet mock fixed to the failed branch
  (`_loading=False` + `_load_error`, the path the test names â€” a bare
  MagicMock is truthy for `_loading` and took the wrong branch).
- Global pollution: both `test_speak_tool.py` files save/restore
  `agent_kernel._agent_kernel_instances` around each test â€” this alone
  healed the switch_conversation + voice_command contract failures (their
  logic was fine; phantom `_FakeKernel`s were the cause).
- `test_tts_pocket_load` repointed at the worker's `_load_model` (same
  language-not-variant requirement, correct address).
- Audio sweep after fixes: **250 passed, 0 failed** (integration
  voice file excluded â€” needs a physical mic; hangs headless regardless
  of code).
- Long-text repro (2500 chars, own worker): 61.7 s â†’ 3,019,200 samples,
  worker alive â€” the "dies on long text" OPEN row did NOT reproduce;
  commit +477 MB retained on the long job (short-job deltas remain flat).
  Row left OPEN pending a second reproduction, not closed on one datapoint.

---

**END OF DOCUMENT** â€” If you find a discrepancy between this document and
the code, either fix the code to match the doc, or update the doc to match
the code. Never let them diverge silently.
