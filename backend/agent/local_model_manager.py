# CONFLICT-FLAG (stash pop 2026-09-06, resolved session-299): this file had a
# THREE-WAY generation skew, not a true two-way conflict — HEAD (4569 lines)
# vs working-tree "upstream" block (HEAD truncated at 3897 + encoding fixes)
# vs "stashed" block (2735-line ancestral version, .mcm paths, old parser).
# Restored to HEAD verbatim (last committed, complete); the 672-line tail the
# working copy had lost is back. Stash entries (git stash list) remain.
"""
LocalModelManager — GGUF model lifecycle manager for IRISVOICE v.3.

Two load paths coexist, selected by the IRIS_INPROCESS_LLAMA env var
(default ``"1"`` — in-process):

* **In-process (preferred)** — ``from llama_cpp import Llama`` runs in the
  backend process. An ``InProcessOpenAIAdapter`` duck-types the openai
  Python client's ``.chat.completions.create(**kwargs)`` surface so the
  agent kernel continues to call the same API it used against the
  subprocess server. This is the path that actually works at the
  measured 50.8 tok/s (RTX 3070, Qwen3.5-9B-Q3_K_S).

* **Legacy subprocess** — spawns ``python -m llama_cpp.server`` on port
  8082 and points the kernel at it via OpenAI HTTP. Kept alive behind
  ``IRIS_INPROCESS_LLAMA=0`` as a rollback lever while the in-process
  path is verified end-to-end; scheduled for deletion after V1–V3 pass.

Neither path auto-loads at startup — both only activate when the user
picks a model from the ModelsScreen.
"""

import asyncio
import atexit
import gc
import inspect
import io
import json
import logging
import os
import re
import signal
import struct
import subprocess
import sys
import threading
import time
from multiprocessing import cpu_count
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncGenerator, Dict, Iterator, List, Optional, Tuple
from dataclasses import dataclass

import httpx

# ── Hardware detection (import-guarded, matches audio/model_manager.py pattern) ──
try:
    import psutil

    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False

# NOTE: torch is NOT imported at module level — it costs ~360 MB.
# Imported lazily inside get_hardware_info() on first use.
TORCH_AVAILABLE = (
    False  # legacy flag — kept for backward compat, never set True at import
)

# ── HuggingFace Hub (import-guarded) ──
HF_HUB_AVAILABLE = False
try:
    from huggingface_hub import hf_hub_download

    HF_HUB_AVAILABLE = True
except ImportError:
    pass

logger = logging.getLogger(__name__)

# llama-server runs at -lv 5 so load progress is observable, but at that level
# it also prints ~10 "D" (debug) lines per generated token for the whole
# session; forwarding them grew logs/iris.log to 2 GB. Lines look like
# "8.19.557.938 D que    start_loop: ..." - progress parsing still sees them.
_LLAMA_DEBUG_LINE = re.compile(r"^\d+\.\d+\.\d+\.\d+ D ")

IRISVOICE_ROOT = Path(__file__).parent.parent.parent


# ── Engine choice by architecture (2026-12-06) ─────────────────────────────
# A llama.cpp build knows an architecture when its name is one of the arch strings compiled into llama.dll (or a
# static llama-server.exe). The answer is cached per (build, arch): at most a few dozen entries per process.
_ARCH_KNOWN: Dict[Tuple[str, str], bool] = {}


def _server_knows_arch(server_exe: str, arch: str) -> bool:
    key = (str(server_exe), arch)
    if key not in _ARCH_KNOWN:
        needle = b"\x00" + arch.encode("utf-8", "ignore") + b"\x00"
        found = False
        for cand in (Path(server_exe).with_name("llama.dll"), Path(server_exe)):
            try:
                if cand.is_file() and needle in cand.read_bytes():
                    found = True
                    break
            except OSError as exc:
                logger.warning(f"[LocalModelManager] arch probe: cannot read {cand}: {exc}")
        _ARCH_KNOWN[key] = found
    return _ARCH_KNOWN[key]


def _gguf_expert_bytes(path: Path) -> Optional[int]:
    """Bytes of the MoE expert tensors ('*_exps*') in a GGUF: the weights that --cpu-moe keeps in system RAM."""
    stats = _gguf_tensor_stats(path)
    return stats[0] if stats else None


def _gguf_tensor_stats(path: Path) -> Optional[Tuple[int, int, Dict[int, int]]]:
    """(expert tensor bytes, total parameter count, expert bytes per layer) from a GGUF's tensor table. None
    when the file cannot be read. Cached per (path, size, mtime)."""
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _EXPERT_BYTES:
        return _EXPERT_BYTES[key]
    import struct as _st

    _fixed = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    result: Optional[Tuple[int, int, Dict[int, int]]] = None
    try:
        with open(path, "rb") as f:
            def rd(fmt: str):
                n = _st.calcsize(fmt)
                return _st.unpack(fmt, f.read(n))[0]

            def skip_value(t: int) -> None:
                if t == 8:  # string
                    f.seek(rd("<Q"), 1)
                elif t == 9:  # array
                    et, n = rd("<I"), rd("<Q")
                    if et in _fixed:
                        f.seek(_fixed[et] * n, 1)
                    else:
                        for _ in range(n):
                            skip_value(et)
                else:
                    f.seek(_fixed[t], 1)

            if f.read(4) != b"GGUF":
                raise ValueError("not a GGUF file")
            rd("<I")
            n_tensors, n_kv = rd("<Q"), rd("<Q")
            align = 32
            for _ in range(n_kv):
                k = f.read(rd("<Q"))
                t = rd("<I")
                if k == b"general.alignment" and t == 4:
                    align = rd("<I")
                else:
                    skip_value(t)
            infos = []
            n_params = 0
            for _ in range(n_tensors):
                name = f.read(rd("<Q"))
                count = 1
                for _d in range(rd("<I")):
                    count *= rd("<Q")
                n_params += count
                rd("<I")
                _layer = -1
                if b"_exps" in name and name.startswith(b"blk."):
                    try:
                        _layer = int(name.split(b".")[1])
                    except ValueError:
                        _layer = -1
                infos.append((rd("<Q"), b"_exps" in name, _layer))
            data_start = -(-f.tell() // align) * align
        infos.sort()
        total = 0
        per_layer: Dict[int, int] = {}
        for i, (off, is_exp, layer) in enumerate(infos):
            end = infos[i + 1][0] if i + 1 < len(infos) else st.st_size - data_start
            if is_exp:
                total += end - off
                if layer >= 0:
                    per_layer[layer] = per_layer.get(layer, 0) + end - off
        result = (total, n_params, per_layer)
    except (OSError, ValueError, KeyError, _st.error) as exc:
        logger.warning(f"[LocalModelManager] expert size: cannot read tensor table of {path.name}: {exc}")
    if len(_EXPERT_BYTES) > 256:
        _EXPERT_BYTES.clear()
    _EXPERT_BYTES[key] = result
    return result


_EXPERT_BYTES: Dict[Tuple[str, int, int], Optional[Tuple[int, int, Dict[int, int]]]] = {}


# Partial expert offload (2026-12-06). Measured on Inkling 2 Mini UD-Q2_K_XL, RTX 3070 8 GB, 4-core CPU:
# all experts in RAM wrote 5.4 tok/s; looped layers 6-19 on the GPU wrote 26.3 tok/s; layers 6-21 filled the
# card (7.85/8 GB, 338 MiB free) and fell to 12-16 tok/s as the driver spilled VRAM to system RAM; 6-19 ran
# at full speed with 642 MiB free. _MOE_MARGIN_MIB sits between the two; the compute term is the measured
# buffer at --ubatch-size 256 (328 MiB) plus slack.
_MOE_MARGIN_MIB = 450

# The keys a user's custom load profile may set (Agent > Local model > custom; saved in
# inference.local_model_custom_params). One list for every writer (REST + WS).
CUSTOM_PARAM_KEYS = (
    "n_ctx", "n_gpu_layers", "cache_type_k", "cache_type_v", "n_batch", "n_ubatch", "n_threads",
    "parallel", "flash_attn", "cpu_moe", "moe_gpu_layers",
)


def _int_param(params: Dict[str, Any], key: str, lo: int, hi: int) -> Optional[int]:
    """params[key] as an int clamped to [lo, hi]; None when unset or not a number (the server default then)."""
    try:
        v = params.get(key)
        if v is None or v == "" or isinstance(v, bool):
            return None
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        logger.warning(f"[LocalModelManager] custom param {key}={params.get(key)!r} is not a number; ignored")
        return None
_MOE_COMPUTE_MIB = 350

# The read batch (--ubatch-size) of a model with weights in system RAM, MoE or dense. llama.cpp copies
# those weights to the GPU once per batch, so a larger batch pays the copy less often. Measured
# 2026-12-15 on an RTX 3070 8 GB, 10k-token step prompts (D:/IRIS/scratch/local-speed):
#   MoE, 11 expert layers in RAM:  256 -> 246 tok/s, 512 -> 382, 1024 -> 563; VRAM +165 / +508 MiB
#   dense 8B, 20 layers on GPU:    512 -> 770 tok/s, 1024 -> 1090, 2048 -> 1440; VRAM +79 / +381 MiB
# Writing speed did not change. A model wholly on the GPU keeps the server default.
_PARTIAL_UBATCH = 1024
_UBATCH_MIB_PER_TOKEN = 0.66      # compute buffer growth above 256, from the MoE rows


def _partial_ubatch(params: Dict[str, Any]) -> int:
    """The user's own value, else _PARTIAL_UBATCH, never above the logical batch."""
    own = _int_param(params, "n_ubatch", 1, 8192)
    return own or min(_PARTIAL_UBATCH, _int_param(params, "n_batch", 32, 8192) or 2048)


# Bytes per KV element, block headers included (q8_0 = 34 bytes per 32 values).
_KV_ELEMENT_BYTES = {"f32": 4.0, "f16": 2.0, "bf16": 2.0, "q8_0": 1.0625, "q5_1": 0.75, "q5_0": 0.6875,
                     "q4_1": 0.625, "q4_0": 0.5625}


def _kv_cache_mib(meta: Dict[str, Any], n_ctx: int, ubatch: int, cache_type: str) -> Optional[float]:
    """The KV cache llama-server allocates, from the model's own layer facts; None when they are missing.
    A sliding-window layer keeps window + read batch cells, not the context; a layer without attention keeps
    none; a looped layer keeps one cache per pass. Checked against the server log of an SWA + loop model
    (32k, q4_0, ubatch 64 -> 256-cell padding): 288.00 + 56.25 MiB. Ignoring the window reserved ~1 GB too much
    and pushed expert layers to the CPU."""
    arch = meta.get("architecture")
    layers, dim = meta.get("block_count"), meta.get("head_dim")
    heads = meta.get(f"{arch}.attention.head_count_kv") or meta.get("n_head_kv")
    element = _KV_ELEMENT_BYTES.get(str(cache_type or "f16").lower())
    if not (arch and layers and dim and heads and element and n_ctx):
        return None
    window = int(meta.get(f"{arch}.attention.sliding_window") or 0)
    pattern = meta.get(f"{arch}.attention.sliding_window_pattern")
    pattern = pattern if window and isinstance(pattern, (list, tuple)) and len(pattern) == layers else [False] * layers
    heads = heads if isinstance(heads, (list, tuple)) and len(heads) == layers else \
        None if isinstance(heads, (list, tuple, str)) else [heads] * layers
    if heads is None:
        return None
    start, end = int(meta.get(f"{arch}.loop.start") or 0), int(meta.get(f"{arch}.loop.end") or 0)
    count = int(meta.get(f"{arch}.loop.count") or 1)
    swa_cells = min(n_ctx, -(-(window + ubatch) // 256) * 256)
    cells = sum((swa_cells if pattern[i] else n_ctx) * int(heads[i]) * (count if start <= i < end else 1)
                for i in range(layers))
    return cells * int(dim) * 2 * element / 1024 ** 2


def _moe_cpu_layers(per_layer: Dict[int, int], budget_bytes: int, loop: Optional[Tuple[int, int, int]],
                    max_gpu: Optional[int] = None) -> List[int]:
    """Layers whose experts stay in system RAM. The GPU takes layers while they fit in budget_bytes: the layers
    a loop model repeats first (they run loop_count times per token), then the largest of the rest (CPU time
    per layer grows with its expert bytes). max_gpu (the user's own count) caps the GPU layers."""
    order = sorted(per_layer, key=lambda i: (
        0 if loop and loop[0] <= i < loop[1] else 1, -per_layer[i], i))
    gpu: set = set()
    left = budget_bytes
    for i in order:
        if max_gpu is not None and len(gpu) >= max_gpu:
            break
        if per_layer[i] <= left:
            gpu.add(i)
            left -= per_layer[i]
    return sorted(i for i in per_layer if i not in gpu)



def _moe_threads() -> int:
    """CPU threads for a load whose experts run on the CPU: the physical cores. Measured 2026-12-06 on a 4-core /
    8-thread CPU: 4 threads read a 912-token prompt at 38 tok/s, 8 threads at 27 tok/s."""
    try:
        import psutil

        return max(1, int(psutil.cpu_count(logical=False) or cpu_count()))
    except Exception:  # noqa: BLE001 - no psutil: every logical CPU, the old value
        return cpu_count()


def _find_upstream_llama_server() -> Optional[str]:
    """The upstream ggml-org llama-server: IRIS_LLAMA_SERVER_UPSTREAM, else llama.cpp-upstream/ in the repo (dev)
    or next to the installed backend exe (src-tauri bundle.resources ships the folder under that name)."""
    env_path = os.environ.get("IRIS_LLAMA_SERVER_UPSTREAM")
    _exe = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    try:
        _bundle_dir = Path(sys.executable).resolve().parent
    except (OSError, RuntimeError):
        _bundle_dir = None
    for cand in (
        Path(env_path) if env_path else None,
        IRISVOICE_ROOT / "llama.cpp-upstream" / _exe,
        (_bundle_dir / "llama.cpp-upstream" / _exe) if _bundle_dir else None,
        (_bundle_dir.parent / "llama.cpp-upstream" / _exe) if _bundle_dir else None,
    ):
        if cand is not None and cand.is_file():
            return str(cand)
    return None

# ── Quantization bits-per-weight table (for VRAM estimation) ──
QUANT_BPW: Dict[str, float] = {
    # Sub-2-bit families. Without these a Bonsai Q1_0 or a maple TQ1_0 fell to
    # the 4.85 default and its weights were priced 4-5x over — a 3.5 GB file
    # was estimated at 18 GB, which no card here has, so the deriver collapsed
    # its context to the floor.
    "TQ1_0": 1.69,
    "TQ2_0": 2.06,
    "Q1_0": 1.75,
    "Q2_0": 2.25,
    "IQ2_XXS": 2.06,
    "IQ2_XS": 2.31,
    "IQ2_S": 2.5,
    "IQ2_M": 2.7,
    "IQ3_XXS": 3.06,
    "IQ3_S": 3.44,
    "IQ3_M": 3.66,
    "IQ4_XS": 4.25,
    "Q2_K": 2.56,
    "Q3_K_S": 3.0,
    "Q3_K_M": 3.35,
    "Q3_K_L": 3.6,
    "Q4_0": 4.5,
    "Q4_K_S": 4.37,
    "Q4_K_M": 4.85,
    "Q4_K": 4.85,
    "Q5_0": 5.5,
    "Q5_K_S": 5.54,
    "Q5_K_M": 5.69,
    "Q5_K": 5.69,
    "Q6_K": 6.56,
    "Q8_0": 8.5,
    "F16": 16.0,
    "F32": 32.0,
    "BF16": 16.0,
}

# ── Hardware profile definitions ──
PROFILES: Dict[str, Dict[str, Any]] = {
    # CPU-only fallback — zero VRAM, minimal RAM footprint
    "eco": {
        "n_gpu_layers": 0,
        "n_ctx": 2048,
        "flash_attn": False,
        "cache_type_k": "f16",
        "cache_type_v": "f16",
        "n_batch": 512,
        "offload_kv_cache": False,
        "unified_kv_cache": False,
        "keep_model_in_memory": False,
        "use_mmap": True,
    },
    # VERIFIED: 45+ tok/s on RTX 3070 8GB with Qwen3.5-9B-Q3_K_S and Q4_K_M.
    # n_batch=2048 maximises prompt processing (prefill) speed.
    # q8_0 KV compression keeps VRAM overhead low at 32k context.
    # This is the IRIS standard for iris_local inference.
    "balanced": {
        "n_gpu_layers": -1,  # all layers on GPU — mandatory for 25+ tok/s
        "n_ctx": 32768,  # 32k context window
        "flash_attn": True,  # required: saves VRAM + faster attention
        "cache_type_k": "q8_0",  # compressed KV key cache
        "cache_type_v": "q8_0",  # compressed KV value cache
        "n_batch": 2048,  # max physical batch — fast prompt processing
        "offload_kv_cache": True,
        "unified_kv_cache": True,
        "keep_model_in_memory": True,
        "use_mmap": True,
    },
    # MTP-optimized profile for models with draft-mtp speculative decoding.
    # Uses compiled llama-server subprocess (required for self-MTP).
    "balanced_mtp": {
        "n_gpu_layers": -1,
        "n_ctx": 32768,
        "flash_attn": True,
        "cache_type_k": "q8_0",
        "cache_type_v": "q8_0",
        "n_batch": 2048,
        "offload_kv_cache": True,
        "unified_kv_cache": True,
        "keep_model_in_memory": True,
        "use_mmap": True,
        "mtp_n_max": 3,  # --spec-draft-n-max (1-6)
        "mtp_p_min": 0.75,  # --spec-draft-p-min (optional)
        "force_subprocess": True,  # MTP requires compiled llama-server
    },
    # High-throughput: same as balanced but context reduced for minimum first-token latency.
    # Use for fast iterative coding / tool-calling tasks.
    "performance": {
        "n_gpu_layers": -1,
        "n_ctx": 16384,
        "flash_attn": True,
        "cache_type_k": "q8_0",
        "cache_type_v": "q8_0",
        "n_batch": 2048,
        "offload_kv_cache": True,
        "unified_kv_cache": True,
        "keep_model_in_memory": True,
        "use_mmap": True,
    },
    # Voice latency: 8k context, smaller KV footprint = faster first-token for voice.
    "voice_first": {
        "n_gpu_layers": -1,
        "n_ctx": 8192,
        "flash_attn": True,
        "cache_type_k": "q8_0",
        "cache_type_v": "q8_0",
        "n_batch": 2048,
        "offload_kv_cache": True,
        "unified_kv_cache": True,
        "keep_model_in_memory": True,
        "use_mmap": True,
    },
    # Long-context: 100k window with Q4 KV compression to fit 8 GB VRAM.
    # Verified on RTX 3070 8GB with Qwen3.5-9B-Q3_K_S (4.32 GB weights +
    # ~1.8 GB Q4 KV at 100k tokens = 6.1 GB total).
    # Use for document analysis, large codebase queries.
    "research": {
        "n_gpu_layers": -1,
        "n_ctx": 102400,  # ~100k context
        "flash_attn": True,  # mandatory at this context length
        "cache_type_k": "q4_0",  # Q4 KV cache — halves VRAM vs q8_0 at long ctx
        "cache_type_v": "q4_0",
        "n_batch": 2048,
        "offload_kv_cache": True,
        "unified_kv_cache": True,
        "keep_model_in_memory": True,
        "use_mmap": True,
    },
}

# ── Phase 3: Device policy constants ──────────────────────────────────────
# TARGET_TPS — minimum acceptable tokens/sec for chat models. If measured
# throughput falls below this, the ConfigDeriver shrinks n_ctx (and then
# n_batch) to stay within VRAM. Env-overridable for tuning.
TARGET_TPS = float(os.environ.get("IRIS_TARGET_TPS", "25"))
# MIN_CTX — floor for context window shrinking. Never go below 4096.
MIN_CTX = 4096
# MAX_CTX — ceiling for context window expansion (default 32k, the
# largest common GGUF training context).
MAX_CTX = 32768
# SCAN_MAX_DEPTH — max directory depth for model scanning. Bounds the
# symlink-following walk so a circular symlink cannot loop forever (REQ-6).
SCAN_MAX_DEPTH = 8
# TPS_DEADBAND — fraction of TARGET_TPS within which no correction is written.
# A measurement between TARGET_TPS * (1 - TPS_DEADBAND) and TARGET_TPS * (1 + TPS_DEADBAND)
# is "close enough"; we neither shrink nor grow the cached context. This prevents
# thrashing the cache on noise around the target (REQ-4 AC5).
TPS_DEADBAND = 0.15

# ── DevicePolicy: the single source of truth for device/ladder/VRAM/target ──
# resolve_device_policy() is the ONLY function that decides:
#   - which device (gpu/cpu) a model loads on
#   - the degradation ladder (which knobs to turn when VRAM is tight)
#   - whether the model counts against the GPU VRAM budget
#   - the throughput target (None for non-chat purposes)
# All callers MUST go through this function — no if-guards elsewhere.

@dataclass(frozen=True)
class DevicePolicy:
    """Immutable decision about how a model should be loaded and run.

    Attributes:
        device: "gpu" or "cpu"
        ladder: Ordered tuple of degradation steps. For GPU chat models:
                ("ctx", "batch") — shrink context first, then batch.
                For CPU models: () — no degradation ladder.
        counts_against_vram: Whether this model's VRAM usage counts
                             toward the GPU budget. CPU models: False.
        throughput_target: Minimum acceptable tok/s. None for CPU
                          (embedding/rerank) — no throughput requirement.
    """
    device: str
    ladder: tuple[str, ...]
    counts_against_vram: bool
    throughput_target: Optional[float]


@dataclass
class CachedConfig:
    """A persisted, known-good config for a specific model + hardware combo.

    REQ-5: corrections from record_tps land here, not on the running model.
    """
    fingerprint: str          # path + size + mtime  (REQ-5 AC2)
    hw_fingerprint: str       # gpu name + total VRAM (REQ-5 AC4)
    config: Dict[str, Any]    # {n_ctx, n_gpu_layers, n_batch, ...}
    measured_tps: Optional[float] = None
    updated_at: float = 0.0


# Single source of truth for where local-model calibration state lives.
# See ConfigCache's docstring for why this is .iris-config/ and not .mcm/.
LOCAL_MODEL_CONFIGS_PATH = IRISVOICE_ROOT / ".iris-config" / "local_model_configs.json"

# ── VRAM ledger constants (REQ-13) ───────────────────────────────────────
# Ledger tracks VRAM claimed by every resident model so derive_config budgets
# against vram_total − ledger_total − headroom instead of instantaneous free.
# Values are conservative defaults; headroom is machine-specific and belongs in
# the calibration cache (Open Q11), but a constant is needed until calibrated.
_VISION_EXPECTED_GB = 1.2  # LFM2.5-VL-3B footprint (REQ-13 AC3)
_DEFAULT_HEADROOM_GB = 0.5  # slack for non-IRIS processes (Open Q11)
_OOM_SIGNATURES = (
    "out of memory",
    "oom",
    "vram",
    "cuda error",
    "signal aborted",
    "aborted",
    "killed",
    "ggml_assert",
    "failed to allocate",
    "insufficient vram",
    "memory allocation",
    "cublas",
    "device memory",
)


class ConfigCache:
    """Per-model config cache backed by .iris-config/local_model_configs.json.

    Keyed by model path. Each entry stores a CachedConfig. On a hardware
    change (hw_fingerprint mismatch) the entry is invalidated and re-derived.
    A corrupt file is discarded and derivation falls back to fresh (REQ-5 AC5).

    Location: ``.iris-config/`` at the project root, alongside the existing
    ``.iris-logs/`` and ``.iris-pids/`` runtime directories. This deliberately
    does NOT live in ``.mcm/`` — that directory is owned by the MCM SDK (it
    holds coordinates.db and multi-hundred-MB backups) and is gitignored, so
    application state stored there is invisible to version control and mixed
    in with a third-party tool's data. It also does NOT live next to
    SETTINGS_FILE, because MODELS_DIR is user-configurable and on this machine
    points at ~/.lmstudio/models — IRIS must not write its own config into a
    user's model library.
    """

    def __init__(self, cache_path: Optional[Path] = None) -> None:
        self.cache_path = cache_path or LOCAL_MODEL_CONFIGS_PATH
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            if self.cache_path.exists():
                with open(self.cache_path, "r", encoding="utf-8") as fh:
                    self._data = json.load(fh)
                if not isinstance(self._data, dict):
                    raise ValueError("cache root not a dict")
        except Exception as exc:  # corrupt / unreadable → discard, derive fresh
            logger.warning(
                f"[ConfigCache] cache unreadable ({exc}); starting fresh"
            )
            self._data = {}

    @staticmethod
    def _hw_fingerprint(hw: Dict[str, Any]) -> str:
        gpu = hw.get("gpu_name") or "no-gpu"
        vram = hw.get("vram_total_gb") or 0.0
        return f"{gpu}:{vram:.1f}GB"

    @staticmethod
    def _model_fingerprint(model_path: str, model_meta: Dict[str, Any]) -> str:
        try:
            p = Path(model_path)
            st = p.stat()
            return f"{model_path}:{st.st_size}:{int(st.st_mtime)}"
        except Exception:
            # Fall back to metadata-only fingerprint if file unstat-able
            return f"{model_path}:{model_meta.get('params_b')}:{model_meta.get('quant')}"

    def get(self, model_path: str, model_meta: Dict[str, Any],
            hw: Dict[str, Any]) -> Optional[CachedConfig]:
        """Return a valid cached config, or None if missing/invalid/stale."""
        self._ensure_loaded()
        key = self._model_fingerprint(model_path, model_meta)
        entry = self._data.get(key)
        if entry is None:
            return None
        if entry.get("hw_fingerprint") != self._hw_fingerprint(hw):
            # Hardware changed since caching → invalidate (REQ-5 AC4)
            logger.info(
                f"[ConfigCache] hw fingerprint mismatch for {model_path}; re-deriving"
            )
            return None
        return CachedConfig(
            fingerprint=entry.get("fingerprint", key),
            hw_fingerprint=entry.get("hw_fingerprint", ""),
            config=entry.get("config", {}),
            measured_tps=entry.get("measured_tps"),
            updated_at=entry.get("updated_at", 0.0),
        )

    def put(self, model_path: str, model_meta: Dict[str, Any], hw: Dict[str, Any],
            config: Dict[str, Any], measured_tps: Optional[float] = None) -> None:
        """Persist a config for the model + current hardware."""
        self._ensure_loaded()
        key = self._model_fingerprint(model_path, model_meta)
        self._data[key] = {
            "fingerprint": key,
            "hw_fingerprint": self._hw_fingerprint(hw),
            "config": config,
            "measured_tps": measured_tps,
            "updated_at": time.time(),
        }
        self._save()

    # ── Machine-scoped hardware calibration (NOT per-model) ──
    # A single real throughput measurement anywhere on the machine yields an
    # effective memory bandwidth; every model derives its own base_tps from that
    # one number divided by its own parsed size/quant. Keyed by hw_fingerprint so
    # a GPU swap invalidates it automatically (see CADUCEAN_ARCHITECTURE.md §10
    # rule 1 — the "compute-and-discard" defect, 5th instance). Kept in a SEPARATE
    # file from the per-model config cache so it never pollutes model entries and
    # existing per-model cache assertions are unaffected.
    _MACHINE_BW_PREFIX = "_machine_bw:"

    def _machine_path(self) -> Path:
        base = self.cache_path or LOCAL_MODEL_CONFIGS_PATH
        return base.with_name("local_model_machine_bandwidth.json")

    def _ensure_loaded_machine(self) -> None:
        if getattr(self, "_machine_loaded", False):
            return
        self._machine_loaded = True
        self._machine_data: Dict[str, Any] = {}
        try:
            p = self._machine_path()
            if p.exists():
                with open(p, "r", encoding="utf-8") as fh:
                    self._machine_data = json.load(fh)
                if not isinstance(self._machine_data, dict):
                    raise ValueError("machine cache root not a dict")
        except Exception as exc:
            logger.warning(
                f"[ConfigCache] machine cache unreadable ({exc}); starting fresh"
            )
            self._machine_data = {}

    def _save_machine(self) -> None:
        try:
            p = self._machine_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(self._machine_data, fh, indent=2)
        except Exception as exc:
            logger.warning(f"[ConfigCache] failed to save machine cache: {exc}")

    def put_machine_bandwidth(self, hw: Dict[str, Any], effective_bandwidth: float) -> None:
        """Persist the machine-level effective bandwidth (GB/s) for the current HW."""
        self._ensure_loaded_machine()
        key = self._MACHINE_BW_PREFIX + self._hw_fingerprint(hw)
        self._machine_data[key] = {
            "hw_fingerprint": self._hw_fingerprint(hw),
            "effective_bandwidth": effective_bandwidth,
            "updated_at": time.time(),
        }
        self._save_machine()

    def get_machine_bandwidth(self, hw: Dict[str, Any]) -> Optional[float]:
        """Return the cached machine bandwidth (GB/s), or None if uncalibrated/stale."""
        self._ensure_loaded_machine()
        key = self._MACHINE_BW_PREFIX + self._hw_fingerprint(hw)
        entry = self._machine_data.get(key)
        if entry is None:
            return None
        if entry.get("hw_fingerprint") != self._hw_fingerprint(hw):
            return None
        bw = entry.get("effective_bandwidth")
        return float(bw) if bw is not None else None

    def _save(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".json.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, indent=2)
            tmp.replace(self.cache_path)
        except Exception as exc:
            logger.warning(f"[ConfigCache] failed to persist cache: {exc}")


def _nvidia_smi_info(info: Dict[str, Any]) -> bool:
    """Fill *info* with GPU name / total / free VRAM from the NVIDIA driver.

    Returns True when the driver answered, False when nvidia-smi is missing or
    reports no device (so the caller can fall back). Mutates *info* in place
    only on success, so a failed probe cannot leave half-written fields.

    Deliberately shells out rather than importing a CUDA-linked library: this
    runs on every hardware refresh, and importing torch/llama_cpp here would
    initialise a CUDA context (360 MB + driver init) just to read two numbers.
    """
    # Retry once on timeout. nvidia-smi can take many seconds to answer while
    # the driver is busy — measured live at >10 s during backend startup with a
    # model loading. A single timeout used to fall straight through to the torch
    # branch, and with a CPU-only torch wheel that reports cuda_available=False,
    # so ONE slow driver call made every local model unloadable
    # ("GPU offload required"). The card is still there; the probe was just slow.
    proc = None
    for attempt, timeout_s in enumerate((20, 30)):
        try:
            proc = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,memory.free",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            break
        except subprocess.TimeoutExpired as exc:
            logger.warning(
                f"[LocalModelManager] nvidia-smi timed out after {timeout_s}s "
                f"(attempt {attempt + 1}/2): {exc}"
            )
        except (OSError, subprocess.SubprocessError) as exc:
            # Not installed / not on PATH — no point retrying.
            logger.debug(f"[LocalModelManager] nvidia-smi unavailable: {exc}")
            return False
    if proc is None:
        logger.warning(
            "[LocalModelManager] nvidia-smi did not answer; falling back to "
            "torch for GPU detection (a CPU-only torch build will report no GPU)"
        )
        return False
    if proc.returncode != 0:
        logger.debug(
            f"[LocalModelManager] nvidia-smi exit {proc.returncode}: "
            f"{(proc.stderr or '').strip()[:200]}"
        )
        return False

    line = next((ln for ln in proc.stdout.splitlines() if ln.strip()), "")
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 3:
        return False
    try:
        name, total_mib, free_mib = parts[0], float(parts[1]), float(parts[2])
    except ValueError:
        logger.debug(f"[LocalModelManager] nvidia-smi parse failed: {line!r}")
        return False

    info.update(
        {
            "cuda_available": True,
            "gpu_name": name,
            "vram_total_gb": round(total_mib / 1024.0, 1),
            "vram_free_gb": round(free_mib / 1024.0, 1),
        }
    )
    return True


def resolve_device_policy(
    purpose: str,
    user_override: Optional[str] = None,
) -> DevicePolicy:
    """Resolve the device policy for a given model purpose.

    This is the SINGLE source of truth for device/ladder/VRAM/target.
    D-1: One function, not four if-guards scattered across the codebase.

    Purpose → device mapping (D-2):
        chat       → GPU, ladder ("ctx","batch"), counts VRAM, target=TARGET_TPS
        embedding  → CPU, ladder (), no VRAM, no target
        rerank     → CPU, ladder (), no VRAM, no target
        tool       → GPU, ladder ("ctx","batch"), counts VRAM, target=TARGET_TPS

    user_override: If "gpu" or "cpu", flips BOTH device and
                   counts_against_vram together (D-2).
                   If None, uses the purpose-based default.

    Args:
        purpose: One of "chat", "embedding", "rerank", "tool".
        user_override: Explicit device override ("gpu" or "cpu"), or None.

    Returns:
        DevicePolicy with device, ladder, counts_against_vram, throughput_target.

    Raises:
        ValueError: If purpose is not recognized.
    """
    # Validate purpose
    valid_purposes = {"chat", "embedding", "rerank", "tool"}
    if purpose not in valid_purposes:
        raise ValueError(
            f"Unknown purpose '{purpose}'. "
            f"Valid purposes: {sorted(valid_purposes)}"
        )

    # Determine base device from purpose
    # chat and tool → GPU; embedding and rerank → CPU
    if purpose in ("chat", "tool"):
        base_device = "gpu"
        ladder = ("ctx", "batch")
        counts_vram = True
        target = TARGET_TPS
    else:  # embedding, rerank
        base_device = "cpu"
        ladder = ()
        counts_vram = False
        target = None

    # Apply user override: flips device AND counts_against_vram together
    if user_override is not None:
        override = user_override.lower()
        if override not in ("gpu", "cpu"):
            raise ValueError(
                f"Invalid user_override '{user_override}'. "
                f"Must be 'gpu' or 'cpu'."
            )
        device = override
        # When user overrides to GPU, model counts against VRAM.
        # When user overrides to CPU, model does NOT count against VRAM.
        counts_vram = (override == "gpu")
    else:
        device = base_device

    return DevicePolicy(
        device=device,
        ladder=ladder,
        counts_against_vram=counts_vram,
        throughput_target=target,
    )


_SPLIT_SUFFIX_PART = "-of-"
_ACTIVE_B_RE = re.compile(r"(?<![a-z0-9])a(\d+(?:\.\d+)?)b(?![a-z])", re.IGNORECASE)


def _active_params_b(stem: str) -> Optional[float]:
    """Active parameters of an MoE from its name ("Qwen3-30B-A3B" -> 3.0); None when the name does not say."""
    m = _ACTIVE_B_RE.search(stem.replace("_", "-"))
    return float(m.group(1)) if m else None

# REQ-5: vision projector files (llama.cpp CLIP adapters) are identified by
# this filename prefix and must never be offered as loadable brains — they
# are attached as metadata to their base model instead.
_MMPROJ_PREFIX_RE = re.compile(r"^mmproj[-_.]", re.IGNORECASE)
# An `mmproj` token anywhere in the stem: prismml ships
# "Ternary-Bonsai-2-27B-mmproj-BF16.gguf" (suffix style). Stripped for matching.
_MMPROJ_TOKEN_RE = re.compile(r"(^mmproj[-_.]|[-_.]mmproj(?=[-_.]|$))", re.IGNORECASE)

# ── GGML type string → llama_cpp integer constant ─────────────────────────
# Kept module-scope so _load_inprocess and _build_server_cmd share one source
# of truth. Values mirror llama_cpp.GGML_TYPE_* (verified against
# llama-cpp-python ≥ 0.3).
_GGML_TYPE_INT: Dict[str, int] = {
    "f32": 0,
    "f16": 1,
    "bf16": 30,
    "q4_0": 2,
    "q4_1": 3,
    "q5_0": 6,
    "q5_1": 7,
    "q8_0": 8,
    "q8_1": 9,
    "q2_k": 10,
    "q3_k": 11,
    "q3_k_s": 11,
    "q3_k_m": 11,
    "q4_k": 12,
    "q4_k_s": 12,
    "q4_k_m": 12,
    "q5_k": 13,
    "q5_k_s": 13,
    "q5_k_m": 13,
    "q6_k": 14,
    "q8_k": 15,
}

# TOOL_CTX_CAP — context ceiling for a local model loaded for TOOL-ONLY duty
# (an API/Ollama provider holds the reasoning role, the local model just turns a
# step into a tool call).
#
# A tool call sees the tool schemas, the current step and a little history — it
# does not need the brain's window. Sizing one at its native context is pure
# waste on a single-GPU box: TwIL-LM3 at its full 65536 occupies 6477 MB of an
# 8 GB card, where the same model at 16384 leaves ~2 GB free. Nothing else can
# use that memory, because only one local model fits at a time.
#
# A local model serving the REASONING role is never capped here — it does its
# own tool calling and needs the full window.
TOOL_CTX_CAP = int(os.environ.get("IRIS_TOOL_CTX_CAP", "16384"))

# Fidelity ranking of KV cache types, used ONLY to break a tie between two
# profiles that deliver the same context. Higher is more faithful. A tool model
# emits structured calls that must parse, so when the context is equal the
# less-compressed cache is the better pick.
_KV_QUALITY: Dict[str, int] = {
    "f32": 5, "f16": 4, "bf16": 4, "q8_0": 3, "q5_1": 2, "q5_0": 2,
    "q4_1": 1, "q4_0": 1,
}

# KV cache types that store one byte per element. Used to size the cache
# honestly: f16 is 2 bytes, and budgeting f16 for a q8_0 cache halves the
# context the deriver will hand the loader.
_ONE_BYTE_KV_TYPES = frozenset({"q8_0", "q8_1", "q4_0", "q4_1", "q5_0", "q5_1"})


def _rising_progress(cb):
    """One load reports one rising %. The server's own log stage starts again
    low (CUDA init 5 %) after the pre-spawn steps reached 18 % - live
    2026-10-03 the UI bar went 18 -> 5 -> 12. Errors always pass."""
    best = {"pct": -1}

    async def _cb(event):
        if event.get("phase") != "error" and event.get("status") != "error":
            pct = int(event.get("pct") or 0)
            if pct < best["pct"]:
                return
            best["pct"] = pct
        await cb(event)

    return _cb


# Host-RAM prompt cache of the local chat/tool llama-server (see _build_server_cmd).
LOCAL_PROMPT_CACHE_MIB = 2048
# Context checkpoints per slot of the same server (llama-server default 32).
LOCAL_CTX_CHECKPOINTS = 8

class LocalModelManager:
    """
    Manages GGUF model loading via llama-cpp-python server mode subprocess.
    Port 8082, OpenAI-compatible API.

    Loading contract:
      - NEVER auto-loads at startup
      - Only spawns subprocess when user calls load_model()
      - Registers atexit + SIGTERM cleanup to kill subprocess on backend exit
    """

    PORT = int(os.environ.get("IRIS_LOCAL_MODEL_PORT", "8082"))
    ENDPOINT = f"http://127.0.0.1:{PORT}/v1"

    # ── Model scan directory resolution ─────────────────────────────────────
    # Priority: IRIS_MODELS_DIR env var → LM Studio default → IRIS fallback
    # NOTE: This is the class-level default. Use set_models_directory() at
    # runtime to override from config (takes priority over env var).
    _env_dir = os.environ.get("IRIS_MODELS_DIR")
    _lmstudio_dir = Path.home() / ".lmstudio" / "models"
    _iris_fallback = IRISVOICE_ROOT / "models" / "gguf"
    if _env_dir:
        MODELS_DIR = Path(_env_dir)
    elif _lmstudio_dir.exists():
        MODELS_DIR = _lmstudio_dir
    else:
        MODELS_DIR = _iris_fallback

    SETTINGS_FILE = _iris_fallback / ".iris_model_settings.json"

    # ── Runtime models directory override ──────────────────────────────────

    @property
    def effective_models_dir(self) -> Path:
        """Return the effective models directory, checking instance override first."""
        if self._models_dir_override:
            return self._models_dir_override
        return self.MODELS_DIR

    def set_models_directory(self, path_str: str) -> None:
        """Override the models scan directory at runtime (from config via APPLY)."""
        if path_str and Path(path_str).exists():
            self._models_dir_override = Path(path_str)
        else:
            self._models_dir_override = None

    def __init__(self) -> None:
        # Always ensure the IRIS fallback dir exists for downloads
        (IRISVOICE_ROOT / "models" / "gguf").mkdir(parents=True, exist_ok=True)
        # Instance-level override for models directory (from config). When set,
        # this takes priority over the class-level MODELS_DIR / env var.
        self._models_dir_override: Optional[Path] = None
        # ── Legacy subprocess state (used when IRIS_INPROCESS_LLAMA=0) ──
        self._process: Optional[subprocess.Popen] = None
        # ── In-process Llama state (used when IRIS_INPROCESS_LLAMA=1) ───
        # Held lazily; constructed on the executor in _load_inprocess.
        self._llm: Any = None  # Optional[llama_cpp.Llama]
        # Serializes concurrent inference calls into the single Llama instance.
        # llama-cpp is thread-hostile — one call at a time through this lock.
        self._inference_lock = threading.Lock()
        self._current_model_path: Optional[str] = None
        self._current_profile: str = "balanced"
        self._current_params: Dict[str, Any] = {}
        self._current_model_meta: Dict[str, Any] = {}
        self._current_purpose: str = "chat"
        # REQ-4 AC4: true only when a projector was ACTUALLY passed to the
        # running server via --mmproj — never inferred from a sibling
        # mmproj-*.gguf merely existing on disk. Read by get_status() and by
        # iris_gateway.py to set ProviderInstance.vision_loaded truthfully.
        self._current_vision_loaded: bool = False
        self._current_draft_loaded: bool = False  # DSpark -md on the running server
        self._lock = threading.RLock()
        # [10.6] Async lock — prevents concurrent load_model() calls racing
        self._load_lock: Optional[asyncio.Lock] = None
        # Metadata cache: key = "path::mtime" -> parsed GGUF metadata dict
        # Persists across calls — only re-parsed when file changes (mtime check)
        self._metadata_cache: Dict[str, Dict[str, Any]] = {}
        # Hardware info cache — invalidated on model load/unload (VRAM changes)
        self._hw_cache: Optional[Dict[str, Any]] = None
        self._hw_cache_time: float = 0.0
        # [10.7] Watchdog task — detects subprocess crash after load
        self._watchdog_task: Optional[asyncio.Task] = None
        # [10.10] TPS rolling window — last 3 measurements for gradient warning
        self._tps_window: list = []
        self._tps_slow_warned: bool = False
        # [Phase 3 / REQ-5] Per-model config cache — corrections from record_tps
        # land here, never on the running model (REQ-4 AC4).
        self._config_cache = ConfigCache()
        # [REQ-13] VRAM ledger — tracks VRAM claimed by every resident model
        # so derive_config budgets against vram_total − ledger − headroom.
        # Vision reserve is present from birth (AC3) whether or not vision is resident.
        self._vram_ledger: Dict[str, float] = {"vision": _VISION_EXPECTED_GB}
        self._vram_headroom_gb: float = _DEFAULT_HEADROOM_GB
        # [REQ-12] Failure tracking — per-model retry count and unusable marks
        self._failure_counts: Dict[str, int] = {}
        self._unusable_models: Dict[str, Dict[str, Any]] = {}
        # MTP speculative-decoding metrics
        self._mtp_acceptance_window: list = []  # rolling acceptance rates
        self._mtp_draft_tokens_total: int = 0
        self._mtp_accepted_total: int = 0
        # Progress heartbeat task — synthesises load_progress events during
        # in-process load since Llama() gives no native progress.
        self._progress_task: Optional[asyncio.Task] = None
        self._register_cleanup()

    def _get_load_lock(self) -> asyncio.Lock:
        """Lazy-create asyncio.Lock (must be created in async context)."""
        if self._load_lock is None:
            self._load_lock = asyncio.Lock()
        return self._load_lock

    # ── VRAM ledger (REQ-13) ────────────────────────────────────────────
    def _vram_ledger_register(self, name: str, gb: float) -> None:
        """Register VRAM claimed by a resident model/process."""
        try:
            with self._lock:
                self._vram_ledger[name] = max(0.0, float(gb))
                logger.debug(f"[LocalModelManager] ledger register {name}={gb:.2f}GB total={sum(self._vram_ledger.values()):.2f}GB")
        except Exception as exc:
            logger.debug(f"[LocalModelManager] ledger register failed: {exc}")

    def _vram_ledger_release(self, name: str) -> None:
        """Release a ledger entry (AC4). Vision reserve is never released."""
        try:
            with self._lock:
                if name == "vision":
                    return
                self._vram_ledger.pop(name, None)
                logger.debug(f"[LocalModelManager] ledger release {name} total={sum(self._vram_ledger.values()):.2f}GB")
        except Exception as exc:
            logger.debug(f"[LocalModelManager] ledger release failed: {exc}")

    def _vram_ledger_total(self) -> float:
        with self._lock:
            return sum(self._vram_ledger.values())

    def _vram_ledger_budget(self, hw: Optional[Dict[str, Any]] = None) -> float:
        """Return vram_total − ledger_total − headroom (AC2), reconciled (AC5)."""
        try:
            if hw is None:
                hw = self.get_hardware_info()
            total = float(hw.get("vram_total_gb", 0) or 0)
            if total <= 0:
                return float(hw.get("vram_free_gb", 0) or 0) * 0.92
            ledger = self._vram_ledger_total()
            headroom = float(getattr(self, "_vram_headroom_gb", _DEFAULT_HEADROOM_GB))
            budget = max(0.0, total - ledger - headroom)
            logger.debug(f"[LocalModelManager] ledger budget total={total:.1f} ledger={ledger:.1f} headroom={headroom:.1f} -> budget={budget:.1f}GB")
            # AC5: phantom detection is done in _vram_ledger_reconcile(), not on every budget call,
            # because a future-reserved entry (vision + next brain) legitimately exceeds current used.
            return budget
        except Exception as exc:
            logger.debug(f"[LocalModelManager] ledger budget fallback: {exc}")
            try:
                return float((hw or {}).get("vram_free_gb", 0) or 0) * 0.92
            except Exception:
                return 0.0

    def _vram_ledger_reconcile(self) -> None:
        """Reconcile ledger against actual GPU usage (AC5)."""
        try:
            hw = self.get_hardware_info()
            total = float(hw.get("vram_total_gb", 0) or 0)
            free = float(hw.get("vram_free_gb", 0) or 0)
            if total <= 0:
                return
            used = max(0.0, total - free)
            ledger = self._vram_ledger_total()
            headroom = float(getattr(self, "_vram_headroom_gb", _DEFAULT_HEADROOM_GB))
            # If ledger claims far more than actually used, a process likely died without deregistering.
            if ledger > used + headroom + 2.0:
                logger.warning(f"[LocalModelManager] ledger phantom {ledger:.1f}GB > used {used:.1f}GB — reconciling")
                with self._lock:
                    for k in list(self._vram_ledger.keys()):
                        if k != "vision":
                            self._vram_ledger.pop(k, None)
        except Exception as exc:
            logger.debug(f"[LocalModelManager] ledger reconcile failed: {exc}")

    # ── Failure classification (REQ-12) ─────────────────────────────────
    @staticmethod
    def _classify_load_failure(msg: str) -> str:
        """Classify a load failure as vram_exhaustion or other."""
        try:
            low = (msg or "").lower()
            for sig in _OOM_SIGNATURES:
                if sig in low:
                    return "vram_exhaustion"
        except Exception:
            pass
        return "other"

    def _record_load_failure(self, model_path: str, n_ctx_attempted: int, failure_class: str, error_msg: str) -> None:
        """Record a load failure: OOM → negative correction (shrink), other → mark unusable (AC1/AC3)."""
        try:
            key = str(model_path)
            if failure_class == "vram_exhaustion":
                count = self._failure_counts.get(key, 0) + 1
                self._failure_counts[key] = count
                # Shrink n_ctx by 25% per retry, bounded at MIN_CTX
                new_n_ctx = max(MIN_CTX, int(n_ctx_attempted * 0.75))
                if new_n_ctx >= n_ctx_attempted:
                    new_n_ctx = max(MIN_CTX, n_ctx_attempted - 1024)
                logger.info(f"[LocalModelManager] failure {failure_class} attempt {count}/3 n_ctx {n_ctx_attempted}->{new_n_ctx} for {Path(model_path).name}")
                # Write negative correction via ConfigCache so next load uses smaller ctx
                try:
                    hw = self.get_hardware_info()
                    # Use current meta if available; fallback to minimal meta
                    meta = getattr(self, "_current_model_meta", {}) or {}
                    # Build a correction dict with reduced n_ctx
                    base_params = dict(getattr(self, "_current_params", {}) or {})
                    if not base_params:
                        base_params = {"n_ctx": new_n_ctx, "n_batch": 512, "n_gpu_layers": -1}
                    else:
                        base_params["n_ctx"] = new_n_ctx
                    # Persist via cache even if model_meta is stale — use file path fingerprint
                    # We attempt to put with whatever meta we have; if it fails, log and continue.
                    if meta:
                        self._config_cache.put(model_path, meta, hw, base_params, measured_tps=None)
                    # Also store ledger-unusable? No, OOM is retryable.
                except Exception as exc:
                    logger.warning(f"[LocalModelManager] failed to write OOM correction: {exc}")
            else:
                # Non-VRAM failure → mark unusable and do NOT shrink (AC3)
                self._unusable_models[key] = {"failure_class": failure_class, "error": error_msg[:500], "n_ctx": n_ctx_attempted, "ts": time.time()}
                logger.warning(f"[LocalModelManager] model marked unusable ({failure_class}): {Path(model_path).name}: {error_msg[:300]}")
        except Exception as exc:
            logger.debug(f"[LocalModelManager] _record_load_failure failed: {exc}")

    def get_failure_info(self, model_path: str) -> Optional[Dict[str, Any]]:
        """Return failure info for the REQ-7 readout (AC5)."""
        try:
            info = self._unusable_models.get(str(model_path))
            if info is not None:
                return dict(info)
            count = self._failure_counts.get(str(model_path), 0)
            if count:
                return {"failure_class": "vram_exhaustion", "retry_count": count}
        except Exception:
            pass
        return None

    def clear_failure_mark(self, model_path: str) -> None:
        """Clear unusable/retry marks (T7b re-calibrate)."""
        try:
            self._failure_counts.pop(str(model_path), None)
            self._unusable_models.pop(str(model_path), None)
            logger.info(f"[LocalModelManager] cleared failure marks for {Path(model_path).name}")
        except Exception as exc:
            logger.debug(f"[LocalModelManager] clear_failure_mark failed: {exc}")

    def get_ledger_snapshot(self) -> Dict[str, Any]:
        """Return ledger snapshot for REQ-7 readout / Open Q12."""
        try:
            hw = self.get_hardware_info()
            total = float(hw.get("vram_total_gb", 0) or 0)
            free = float(hw.get("vram_free_gb", 0) or 0)
            ledger = dict(self._vram_ledger)
            budget = self._vram_ledger_budget(hw)
            return {"vram_total_gb": total, "vram_free_gb": free, "ledger": ledger, "ledger_total_gb": sum(ledger.values()), "budget_gb": budget, "headroom_gb": self._vram_headroom_gb}
        except Exception as exc:
            logger.debug(f"[LocalModelManager] ledger snapshot failed: {exc}")
            return {"ledger": dict(getattr(self, "_vram_ledger", {})), "error": str(exc)}

    # ─────────────────────────────────────────────────────────────────────────
    # In-process inference (preferred path — IRIS_INPROCESS_LLAMA=1)
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _inprocess_gpu_capable() -> bool:
        """True when the installed llama-cpp-python can offload to the GPU.

        Importing llama_cpp here is cheap relative to a model load and this is
        only reached on the load path, never at startup.
        """
        try:
            import llama_cpp

            return bool(llama_cpp.llama_supports_gpu_offload())
        except Exception as exc:
            logger.debug(f"[LocalModelManager] llama_cpp GPU probe failed: {exc}")
            return False

    @classmethod
    def _inprocess_enabled(cls) -> bool:
        """Feature flag — default on, but only when the in-process runtime can
        actually reach the GPU.

        ``IRIS_INPROCESS_LLAMA=0`` still forces the subprocess path. What is new
        is the capability check: the wheel installed in this venv
        (llama-cpp-python 0.3.29) reports ``llama_supports_gpu_offload() ==
        False``, so the default in-process path accepted ``n_gpu_layers=-1``,
        ignored it, and ran every local model on the CPU with no error and no
        log line. The "GPU-ONLY, never accept n_gpu_layers=0" rule was enforced
        only in ``_build_server_cmd`` — the path this flag routes AWAY from.
        Rather than fail the load, fall back to the compiled CUDA llama-server,
        which is present and does honour the offload.
        """
        if os.environ.get("IRIS_INPROCESS_LLAMA", "1") == "0":
            return False
        if not cls._inprocess_gpu_capable():
            logger.warning(
                "[LocalModelManager] in-process llama-cpp-python has no GPU "
                "offload support; routing to the compiled llama-server instead "
                "(a CPU load is never an acceptable fallback for a local brain)"
            )
            return False
        return True

    def _build_llama_ctor_kwargs(
        self, model_path: str, params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Map a PROFILES dict into ``Llama(**kwargs)`` form (KV cache types
        as llama-cpp-python's ``type_k`` / ``type_v`` GGML ints)."""
        ctor: Dict[str, Any] = {
            "model_path": str(model_path),
            "n_gpu_layers": int(params.get("n_gpu_layers", -1)),
            "n_ctx": int(params.get("n_ctx", 8192)),
            "n_batch": int(params.get("n_batch", 2048)),
            "n_threads": int(params.get("n_threads", cpu_count())),
            "flash_attn": bool(params.get("flash_attn", True)),
            "use_mmap": bool(params.get("use_mmap", True)),
            "use_mlock": bool(params.get("keep_model_in_memory", False)),
            "offload_kqv": bool(params.get("offload_kv_cache", True)),
            "verbose": False,
        }

        k_name = (params.get("cache_type_k") or "").lower()
        v_name = (params.get("cache_type_v") or "").lower()

        # map string → GGML_TYPE integer.
        if k_name and k_name in _GGML_TYPE_INT:
            ctor["type_k"] = _GGML_TYPE_INT[k_name]
        if v_name and v_name in _GGML_TYPE_INT:
            ctor["type_v"] = _GGML_TYPE_INT[v_name]

        seed = params.get("seed")
        if seed is not None and int(seed) != -1:
            ctor["seed"] = int(seed)

        return ctor

    async def _start_progress_heartbeat(self, progress_cb) -> None:
        """Synthesise load_progress events every 500 ms until cancelled.

        Llama() gives no native progress signal from Python — this keeps the
        frontend's "model loading…" UI alive instead of staring at a frozen
        bar for the 15–30 s of GPU upload.
        """
        if progress_cb is None:
            return

        async def _pump() -> None:
            phases = [
                (5, "init", "Initialising llama-cpp runtime"),
                (20, "loading", "Reading GGUF from disk"),
                (50, "loading", "Uploading weights to GPU"),
                (80, "context", "Allocating KV cache"),
                (95, "context", "Warming up"),
            ]
            idx = 0
            try:
                while idx < len(phases):
                    pct, phase, msg = phases[idx]
                    try:
                        await progress_cb({"phase": phase, "pct": pct, "msg": msg})
                    except Exception:
                        pass
                    idx += 1
                    await asyncio.sleep(2.0)
                # After scripted phases, idle at 95% until caller cancels.
                while True:
                    await asyncio.sleep(2.0)
            except asyncio.CancelledError:
                return

        self._progress_task = asyncio.ensure_future(_pump())

    def _stop_progress_heartbeat(self) -> None:
        if self._progress_task is not None and not self._progress_task.done():
            self._progress_task.cancel()
        self._progress_task = None

    async def _load_inprocess(
        self,
        model_path: str,
        params: Dict[str, Any],
        progress_cb=None,
    ) -> bool:
        """Construct a `llama_cpp.Llama` on a thread executor (no subprocess).

        Returns True when the instance is ready for inference. Emits
        synthetic progress events via progress_cb (Llama itself gives none).
        """
        try:
            from llama_cpp import Llama
        except ImportError as exc:
            logger.error(f"[LocalModelManager] llama-cpp-python not importable: {exc}")
            if progress_cb:
                try:
                    await progress_cb(
                        {
                            "phase": "error",
                            "pct": 0,
                            "msg": "llama-cpp-python not installed in backend env",
                        }
                    )
                except Exception:
                    pass
            return False

        ctor = self._build_llama_ctor_kwargs(model_path, params)
        logger.info(
            f"[LocalModelManager] Loading in-process: "
            f"model={Path(model_path).name} n_ctx={ctor.get('n_ctx')} "
            f"n_gpu_layers={ctor.get('n_gpu_layers')} "
            f"flash_attn={ctor.get('flash_attn')}"
        )

        await self._start_progress_heartbeat(progress_cb)
        loop = asyncio.get_running_loop()
        try:
            llm = await loop.run_in_executor(None, lambda: Llama(**ctor))
        except Exception as exc:
            logger.exception(
                f"[LocalModelManager] In-process Llama construction failed: {exc}"
            )
            if progress_cb:
                try:
                    await progress_cb(
                        {
                            "phase": "error",
                            "pct": 0,
                            "msg": f"Load failed: {exc}",
                        }
                    )
                except Exception:
                    pass
            self._stop_progress_heartbeat()
            return False
        finally:
            self._stop_progress_heartbeat()

        self._llm = llm
        self._current_model_path = model_path
        self._current_params = params
        logger.info(
            f"[LocalModelManager] In-process Llama ready "
            f"(model={Path(model_path).name}, ctx={ctor.get('n_ctx')})"
        )
        if progress_cb:
            try:
                await progress_cb({"phase": "ready", "pct": 100, "msg": "Model ready"})
            except Exception:
                pass
        return True

    def create_chat_completion(self, **kwargs) -> Dict[str, Any]:
        """Synchronous wrapper around `Llama.create_chat_completion`.

        Kept sync to match the caller shape in agent_kernel (OpenAI Python
        client is sync). Serialised by `_inference_lock` — only one inference
        runs through the single Llama instance at a time.

        `stream=True` routes through `create_chat_completion_stream`.

        Returns an OpenAI-format dict — the caller (`InProcessOpenAIAdapter`)
        wraps it in attribute-access objects to match the Pydantic surface
        the kernel expects from the real openai client.
        """
        if self._llm is None:
            raise RuntimeError("LocalModelManager: no in-process model loaded")
        if kwargs.get("stream"):
            # Collapse to the streaming generator; caller decides what to do.
            return self.create_chat_completion_stream(**kwargs)  # type: ignore[return-value]
        with self._inference_lock:
            return self._llm.create_chat_completion(
                **_sanitise_completion_kwargs(kwargs)
            )

    def create_chat_completion_stream(self, **kwargs) -> Iterator[Dict[str, Any]]:
        """Token-by-token generator. Holds `_inference_lock` for the whole run.

        Yields OpenAI-format chunk dicts straight from llama-cpp-python.
        Caller is responsible for wrapping chunks in attribute-access objects
        if it speaks the openai Pydantic surface.
        """
        if self._llm is None:
            raise RuntimeError("LocalModelManager: no in-process model loaded")
        kwargs = _sanitise_completion_kwargs(kwargs)
        kwargs["stream"] = True
        with self._inference_lock:
            for chunk in self._llm.create_chat_completion(**kwargs):
                yield chunk

    def generate(self, prompt: str) -> str:
        """Single-prompt inference, for the callers that expect it (2026-09-27).

        WHY THIS EXISTS: several call sites call ``mgr.generate(prompt)`` -
        AgentKernel's synthesis path, ``inter_model_communication``, and
        InProcessTransport's legacy branch - but this class never had that
        method, so every one of them raised
        ``'LocalModelManager' object has no attribute 'generate'`` and degraded.
        Measured consequence: the planner produced no plan, the DER branch was
        never taken, ``[DER]`` stayed 0, and the step consumers wrote no rows.

        The real inference surface here is the OpenAI-compatible adapter bound to
        the local server, so this wraps THAT rather than opening a second
        inference path. Raises when no model is loaded, which is the same
        contract the callers already handle.
        """
        client = self.get_inprocess_client()
        if client is None:
            raise RuntimeError("No local model loaded for in-process inference")
        resp = client.chat.completions.create(
            model="local-model",
            messages=[{"role": "user", "content": prompt}],
        )
        return resp.choices[0].message.content or ""

    def get_inprocess_client(self) -> Optional["InProcessOpenAIAdapter"]:
        """Return an OpenAI-client shim bound to this manager, or None if no
        in-process model is loaded.

        Agent kernel's `_get_lmstudio_client()` calls this when the provider
        is ``iris_local`` and the feature flag is on. The adapter mimics
        ``openai.OpenAI().chat.completions.create(**kwargs)`` closely enough
        for the kernel's existing call sites — both the non-streaming
        ``resp.choices[0].message.content`` access and the streaming
        ``for chunk in resp: chunk.choices[0].delta.content`` iteration.
        """
        if self._llm is None:
            return None
        return InProcessOpenAIAdapter(self)

    # ─────────────────────────────────────────────────────────────────────────
    # Hardware info
    # ─────────────────────────────────────────────────────────────────────────

    def _invalidate_hw_cache(self) -> None:
        """Call after model load/unload — VRAM state changes, cache stale."""
        self._hw_cache = None
        self._hw_cache_time = 0.0

    def get_hardware_info(self, force_refresh: bool = False) -> Dict[str, Any]:
        import time as _time

        # Cache for 60 seconds — VRAM doesn't change unless a model loads/unloads
        # (which calls _invalidate_hw_cache). This avoids re-initializing CUDA on
        # every models-list request.
        if (
            not force_refresh
            and self._hw_cache is not None
            and (_time.monotonic() - self._hw_cache_time) < 60.0
        ):
            return self._hw_cache

        info: Dict[str, Any] = {
            "cuda_available": False,
            "gpu_name": "No GPU",
            "vram_total_gb": 0.0,
            "vram_free_gb": 0.0,
            "ram_total_gb": 0.0,
        }
        if PSUTIL_AVAILABLE:
            vm = psutil.virtual_memory()
            info["ram_total_gb"] = round(vm.total / (1024**3), 1)

        # ── Primary: nvidia-smi ────────────────────────────────────────────
        # The driver is the authority on what the GPU is and how much of it is
        # free. torch was the only detector here, and a CPU-only torch wheel
        # (torch 2.12.0+cpu) reports cuda_available=False on a machine with a
        # working CUDA llama-server — which made _preflight_resource_check
        # reject EVERY local model with "GPU offload required". A CPU build of
        # an unrelated library must never decide whether this box has a GPU.
        #
        # nvidia-smi is also the only source that reports TRUE free VRAM.
        # torch.memory_allocated() counts only torch's own allocations, so the
        # old vram_free_gb ignored the llama-server subprocess entirely and
        # reported the card as empty while a model was resident in it.
        if _nvidia_smi_info(info):
            info["models_dir"] = str(self.effective_models_dir)
            self._hw_cache = info
            self._hw_cache_time = _time.monotonic()
            return info

        # ── Fallback: torch (only if nvidia-smi is unavailable) ────────────
        # Lazy torch import — avoids 360 MB cost at startup.
        try:
            import torch as _torch

            _has_cuda = _torch.cuda.is_available()
        except ImportError:
            _torch = None
            _has_cuda = False

        if _has_cuda:
            try:
                props = _torch.cuda.get_device_properties(0)
                total = props.total_memory / (1024**3)
                allocated = _torch.cuda.memory_allocated(0) / (1024**3)
                reserved = _torch.cuda.memory_reserved(0) / (1024**3)
                used = max(allocated, reserved)
                info.update(
                    {
                        "cuda_available": True,
                        "gpu_name": props.name,
                        "vram_total_gb": round(total, 1),
                        "vram_free_gb": round(max(0.0, total - used), 1),
                    }
                )
            except Exception as e:
                logger.warning(f"[LocalModelManager] VRAM query failed: {e}")
        # NOTE: No llama_cpp fallback here. Importing llama_cpp at this point
        # triggers CUDA driver initialization, which spikes memory at startup.
        # GPU detection via llama_cpp only happens when the user explicitly loads
        # a model (load_model → _build_server_cmd). Until then, cuda_available
        # stays False and the UI shows the "No GPU" placeholder — this is correct
        # because no inference is running yet.

        info["models_dir"] = str(self.effective_models_dir)
        self._hw_cache = info
        self._hw_cache_time = _time.monotonic()
        return info

    # ─────────────────────────────────────────────────────────────────────────
    # Model scanning
    # ─────────────────────────────────────────────────────────────────────────

    def _iter_gguf_paths(self) -> List[Path]:
        """Depth-bounded walk that follows symlinks, deduped by resolved path.

        REQ-6: discovers models reachable ONLY through a symlink, exactly once.
        Circular symlinks are skipped (resolved paths are tracked). Depth is
        bounded by SCAN_MAX_DEPTH so a symlink loop cannot hang the scan.
        """
        root = self.effective_models_dir
        results: List[Path] = []
        seen: set = set()  # resolved paths already handled (files + dirs)
        from collections import deque

        queue: "deque[tuple[Path, int]]" = deque([(root, 0)])
        try:
            seen.add(root.resolve())
        except OSError:
            pass
        while queue:
            d, depth = queue.popleft()
            try:
                entries = list(os.scandir(d))
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_symlink():
                        target = Path(entry.path).resolve()
                        if target in seen:
                            continue
                        seen.add(target)
                        if entry.is_dir():
                            # Symlinked directory — follow it (depth-bounded).
                            if depth + 1 <= SCAN_MAX_DEPTH:
                                queue.append((Path(entry.path), depth + 1))
                        elif entry.name.endswith(".gguf"):
                            results.append(Path(entry.path))
                        # Symlinked non-gguf file → skip.
                        continue
                    # Regular (non-symlink) entry.
                    if entry.is_dir(follow_symlinks=False):
                        if depth + 1 <= SCAN_MAX_DEPTH:
                            queue.append((Path(entry.path), depth + 1))
                    elif entry.name.endswith(".gguf"):
                        rp = Path(entry.path).resolve()
                        if rp not in seen:
                            seen.add(rp)
                            results.append(Path(entry.path))
                except OSError:
                    continue
        return sorted(results)

    def scan_models(self) -> List[Dict[str, Any]]:
        """
        Walk MODELS_DIR for *.gguf files.
        Groups split-shard files (model-00001-of-NNNNN.gguf) under one entry.
        Returns list of model dicts with metadata.

        REQ-6: traversal follows symlinks (depth-bounded, circular-safe) so a
        model reachable only through a symlink is discovered exactly once.
        """
        settings = self.load_model_settings()
        seen_bases: Dict[str, Dict[str, Any]] = {}  # base_name -> entry
        # Raw parsed GGUF metadata per base_stem, kept only long enough to
        # re-plan a base model once its projector is matched below (REQ-4
        # AC3) — plan_load needs the full metadata (block_count, head
        # counts, ...), not just what survives onto the entry dict.
        base_metas: Dict[str, Dict[str, Any]] = {}
        # REQ-5: projector files are collected here instead of becoming their
        # own entries, then matched onto their base model in a second,
        # in-memory-only pass (no extra directory walk or stat storm).
        projectors: List[Tuple[Path, str, os.stat_result]] = []  # (path, stem, stat)
        # DSpark drafters (general.architecture 'dflash'): never a loadable
        # brain - each is attached to its base model below and loads with it.
        drafters: List[Tuple[Path, Dict[str, Any], os.stat_result]] = []

        for gguf_path in self._iter_gguf_paths():
            filename = gguf_path.name
            stem = gguf_path.stem  # without .gguf

            # Stat the file once — used for both size and cache key
            try:
                st = gguf_path.stat()
            except OSError:
                continue

            # REQ-5 AC1: mmproj-*.gguf is never a loadable brain — set it
            # aside for the vision-attach pass below instead of building an
            # entry for it.
            if self._is_projector_filename(filename):
                projectors.append((gguf_path, stem, st))
                continue

            # Detect split shards (e.g., model-00001-of-00003)
            is_shard = False
            shard_idx = 0
            base_stem = stem
            if _SPLIT_SUFFIX_PART in stem:
                parts = stem.rsplit(_SPLIT_SUFFIX_PART, 1)
                if len(parts) == 2 and parts[0][-6:].lstrip("-").isdigit():
                    base_stem = parts[0][:-7]  # strip "-NNNNN"
                    shard_str = parts[0][-5:]
                    is_shard = True
                    try:
                        shard_idx = int(shard_str)
                    except ValueError:
                        pass

            if base_stem in seen_bases:
                # Already have this model; only keep the first shard as load path
                if is_shard and shard_idx == 1:
                    seen_bases[base_stem]["path"] = str(gguf_path)
                seen_bases[base_stem]["shard_count"] = (
                    seen_bases[base_stem].get("shard_count", 1) + 1
                )
                continue

            # Metadata cache: key = "path::mtime" — avoids re-parsing unchanged files.
            # First call is slow (reads GGUF headers). Subsequent calls are instant.
            cache_key = f"{gguf_path}::{st.st_mtime}"
            if cache_key in self._metadata_cache:
                meta = self._metadata_cache[cache_key]
            else:
                try:
                    meta = self.parse_gguf_metadata(gguf_path)
                except Exception as e:
                    logger.debug(
                        f"[LocalModelManager] Could not parse GGUF header for {filename}: {e}"
                    )
                    meta = {}
                self._metadata_cache[cache_key] = meta

            if meta.get("architecture") == "dflash":
                drafters.append((gguf_path, meta, st))
                continue
            # A vision projector (arch 'clip') whose name the filename rule
            # missed (suffix style) is still never a loadable brain - it was
            # listed with a Load button (live UI 2026-10-03).
            if meta.get("architecture") == "clip":
                projectors.append((gguf_path, stem, st))
                continue

            size_gb = round(st.st_size / (1024**3), 2)
            quant = meta.get("quantization") or self._quant_from_filename(stem)

            # What the auto-loader WOULD do with this model, computed by the
            # same recommender + deriver the load path runs. The browser card
            # can then show the decision before the click instead of after.
            #
            # The old `vram_estimate_gb` was estimate_vram_gb(meta) with no
            # n_ctx, so it silently used the model's NATIVE context — 262144 for
            # Bonsai-27B — and printed a VRAM figure for a configuration nobody
            # would ever load. It was also gated on params_b, which most GGUFs
            # here do not carry, so it usually read 0.0 anyway.
            plan = self.plan_load(meta, size_gb)

            model_settings = settings.get(filename, {})

            entry = {
                "path": str(gguf_path),
                "filename": filename,
                "display_name": base_stem.replace("-", " ").replace("_", " "),
                "size_gb": size_gb,
                "architecture": meta.get("architecture", "unknown"),
                "params_b": meta.get("params_b", 0),
                "native_ctx": meta.get("context_length", 0),
                "quantization": quant,
                # VRAM at the context this model would actually be loaded with,
                # not at its native maximum.
                "vram_estimate_gb": plan["vram_gb"],
                "plan": plan,
                "loaded": (
                    self._current_model_path is not None
                    and Path(self._current_model_path).resolve() == gguf_path.resolve()
                ),
                "pinned": model_settings.get("pinned", False),
                "last_profile": model_settings.get("last_profile", "balanced"),
                "last_ctx": model_settings.get("last_ctx", 32768),
                "last_gpu_layers": model_settings.get("last_gpu_layers", -1),
                "shard_count": 1,
                # Mixture of experts (2026-12-06): only the active experts run per
                # token. active_params_b comes from the name ("30B-A3B") when it
                # says; the loader keeps every expert on the GPU today, so an MoE
                # that does not fit is reported as such (plan.reason).
                "is_moe": bool(meta.get("is_moe")),
                "expert_count": meta.get("expert_count"),
                "expert_used_count": meta.get("expert_used_count"),
                "active_params_b": _active_params_b(base_stem) if meta.get("is_moe") else None,
                "is_mtp_capable": meta.get("is_mtp", False)
                or "mtp" in filename.lower()
                or "mtp" in base_stem.lower(),
                # REQ-5 AC2: default to no-vision; the pass below attaches a
                # matching projector, if any. Models with no projector keep
                # these exactly as set here — no behavior change for them.
                "has_vision": False,
                "mmproj_path": None,
                "mmproj_size_gb": 0.0,
                # The DSpark drafter loaded with this model (pass below).
                "draft_path": None,
                "draft_size_gb": 0.0,
            }
            seen_bases[base_stem] = entry
            base_metas[base_stem] = meta

        # REQ-5 AC2: attach each projector to its base model by normalized
        # stem — the base model and its projector are quantized
        # independently (e.g. gemma-4-E4B-it-Q4_K_M base vs
        # mmproj-gemma-4-E4B-it-BF16 projector) and are frequently in
        # different directories, so path/directory is not a valid key.
        if projectors:
            stem_index: Dict[str, List[str]] = {}
            for base_stem, entry in seen_bases.items():
                key = self._normalize_stem_for_vision_match(base_stem)
                stem_index.setdefault(key, []).append(base_stem)

            for proj_path, proj_stem, proj_st in projectors:
                try:
                    proj_size_gb = round(proj_st.st_size / (1024**3), 2)
                    base_name = _MMPROJ_TOKEN_RE.sub("", proj_stem, count=1)
                    match_key = self._normalize_stem_for_vision_match(base_name)
                    matched_bases = stem_index.get(match_key, [])
                    if not matched_bases:
                        # Same folder, base name extends the projector's:
                        # "Ternary-Bonsai-2-27B-mmproj-BF16" serves
                        # "Ternary-Bonsai-2-27B-PTQ1_0" and its Abliterated
                        # variant (their quant token is not in QUANT_BPW).
                        matched_bases = [
                            b for b, e in seen_bases.items()
                            if Path(e["path"]).parent == proj_path.parent
                            and self._normalize_stem_for_vision_match(b).startswith(match_key + "-")
                        ]
                    if not matched_bases:
                        logger.debug(
                            f"[LocalModelManager] Orphan vision projector "
                            f"'{proj_path.name}' has no matching base model "
                            f"(match key '{match_key}') — excluded."
                        )
                        continue
                    for base_stem in matched_bases:
                        entry = seen_bases[base_stem]
                        if entry["has_vision"]:
                            # Multiple projectors matched the same base —
                            # keep the first, log the rest rather than
                            # clobbering a prior match.
                            logger.debug(
                                f"[LocalModelManager] Base model '{base_stem}' "
                                f"already has a projector; skipping additional "
                                f"match '{proj_path.name}'."
                            )
                            continue
                        entry["has_vision"] = True
                        entry["mmproj_path"] = str(proj_path)
                        entry["mmproj_size_gb"] = proj_size_gb
                        # REQ-4 AC3/AC5: the entry's plan/vram_estimate_gb was
                        # computed above BEFORE the projector was known —
                        # re-plan now that it is, so the browser card's VRAM
                        # figure and n_ctx already include the projector's
                        # footprint rather than promising a text-only config
                        # for a model that will load with --mmproj by default.
                        try:
                            replanned = self.plan_load(
                                base_metas.get(base_stem, {}),
                                entry["size_gb"],
                                mmproj_size_gb=proj_size_gb,
                            )
                            entry["plan"] = replanned
                            entry["vram_estimate_gb"] = replanned["vram_gb"]
                        except Exception as exc:
                            logger.debug(
                                f"[LocalModelManager] vision re-plan failed for "
                                f"'{base_stem}': {exc}"
                            )
                except Exception as e:
                    # A malformed/unreadable projector must degrade to
                    # has_vision=False on its base model, never crash the scan.
                    logger.debug(
                        f"[LocalModelManager] Could not attach projector "
                        f"'{proj_path}' to a base model: {e}"
                    )
                    continue

        for draft_path, draft_meta, draft_st in drafters:
            self._attach_drafter(draft_path, draft_meta, draft_st, seen_bases, base_metas)

        models = list(seen_bases.values())
        # Pinned models float to top
        models.sort(key=lambda m: (not m["pinned"], m["display_name"].lower()))
        return models

    # GPU memory a DSpark drafter costs beyond its file: its KV cache and
    # compute buffers, growing with the context. Measured 2026-10-03 (RTX
    # 3070, nvidia-smi after one completion, base alone vs base + drafter):
    # LFM2.5-2.6B drafter (0.19 GB file) +800 MiB at 8k ctx, +1040 MiB at 32k;
    # LFM2.5-VL-3B drafter (0.53 GB file) +1128 MiB at 8k.
    DRAFT_OVERHEAD_BASE_GB = 0.5
    DRAFT_OVERHEAD_PER_1K_CTX_GB = 0.01

    @classmethod
    def draft_reserve_gb(cls, draft_size_gb: float, n_ctx: Optional[int]) -> float:
        """What a drafter needs on the card at *n_ctx*: file + buffers + KV."""
        return (float(draft_size_gb or 0.0) + cls.DRAFT_OVERHEAD_BASE_GB
                + cls.DRAFT_OVERHEAD_PER_1K_CTX_GB * int(n_ctx or 8192) / 1024.0)

    def _attach_drafter(self, draft_path: Path, draft_meta: Dict[str, Any],
                        draft_st: os.stat_result, seen_bases: Dict[str, Dict[str, Any]],
                        base_metas: Dict[str, Dict[str, Any]]) -> None:
        """Pair a DSpark drafter with the base model it was trained for.

        The drafter names its base in ``general.base_model.0.name`` ("LFM2.5
        2.6B"); a base matches when its own name (``general.name``, else the
        file stem) starts with that name, compared on letters and digits only
        ("LFM2.5-2.6B-QAD-Q4_0" -> "lfm2526bqadq40"). An MoE base is skipped:
        measured 2026-10-03, LFM2.5-8B-A1B ran 194 -> 182 tok/s with its
        drafter (acceptance 0.50) - with ~1B active parameters the base step
        already costs about what drafting saves. Dense bases gained: 2.6B
        164 -> 259 tok/s (+58%), VL-3B 150 -> 181 (+20%).
        """
        def _key(name: Any) -> str:
            return re.sub(r"[^a-z0-9]", "", str(name or "").lower())

        want = _key(draft_meta.get("general.base_model.0.name"))
        if not want:
            logger.debug(f"[LocalModelManager] drafter {draft_path.name} names no base model - not used")
            return
        size_gb = round(draft_st.st_size / (1024 ** 3), 2)
        for base_stem, entry in seen_bases.items():
            meta = base_metas.get(base_stem, {})
            if not _key(meta.get("general.name") or base_stem).startswith(want):
                continue
            if meta.get("is_moe"):
                logger.debug(f"[LocalModelManager] drafter {draft_path.name} not paired with "
                            f"MoE base {base_stem} (measured slower)")
                continue
            if entry.get("draft_path"):
                continue
            entry["draft_path"] = str(draft_path)
            entry["draft_size_gb"] = size_gb
            try:
                _prev = entry.get("plan") or {}
                _draft_gb = self.draft_reserve_gb(size_gb, _prev.get("n_ctx"))
                replanned = self.plan_load(
                    meta, entry["size_gb"],
                    mmproj_size_gb=float(entry.get("mmproj_size_gb") or 0.0) + _draft_gb,
                )
                # The card names each cost: the vision figure stays the
                # projector's (it read "+1.9GB vision" for a 0.8 GB projector
                # once the drafter was folded in), the drafter gets its own.
                replanned["mmproj_gb"] = _prev.get("mmproj_gb", 0.0)
                replanned["draft_gb"] = round(_draft_gb, 2)
                entry["plan"] = replanned
                entry["vram_estimate_gb"] = replanned["vram_gb"]
            except Exception as exc:  # noqa: BLE001 - the card keeps its earlier plan
                logger.debug(f"[LocalModelManager] draft re-plan failed for '{base_stem}': {exc}")

    def _find_drafter_for_model(self, model_path: str) -> Tuple[Optional[str], float]:
        """``(draft_path, draft_size_gb)`` paired with *model_path* by
        scan_models, or ``(None, 0.0)``."""
        try:
            resolved = Path(model_path).resolve()
        except OSError:
            resolved = Path(model_path)
        for entry in self.scan_models():
            try:
                if Path(entry["path"]).resolve() == resolved:
                    if entry.get("draft_path"):
                        return entry["draft_path"], float(entry.get("draft_size_gb") or 0.0)
                    return None, 0.0
            except OSError:
                continue
        return None, 0.0

    def _find_projector_for_model(
        self, model_path: str
    ) -> Tuple[Optional[str], float]:
        """Return ``(mmproj_path, mmproj_size_gb)`` for *model_path*, or
        ``(None, 0.0)`` if it has no matching projector.

        REQ-4 AC3: reuses ``scan_models()``'s own projector-matching pass —
        the same stem-normalized match REQ-5 AC2 defines — rather than a
        second, potentially divergent heuristic. ``scan_models()`` already
        caches GGUF header parsing by ``path::mtime`` (``_metadata_cache``),
        so a load-time call here costs a directory walk + stat pass, not a
        second full metadata parse of every model on disk.
        """
        try:
            resolved = Path(model_path).resolve()
        except OSError:
            resolved = Path(model_path)
        for entry in self.scan_models():
            try:
                if Path(entry["path"]).resolve() == resolved:
                    mmproj_path = entry.get("mmproj_path")
                    mmproj_size_gb = float(entry.get("mmproj_size_gb") or 0.0)
                    return (mmproj_path, mmproj_size_gb) if mmproj_path else (None, 0.0)
            except OSError:
                continue
        return None, 0.0

    # ── GGUF value-type enum (ggml/src/gguf.cpp, gguf_type) ────────────────
    # There is exactly ONE encoding. An earlier revision of this method carried
    # three ("auto" / "standard" / "non_standard") on the belief that LM Studio
    # wrote a variant enum where 4=UINT32 and 8=STRING. It does not — every
    # file under ~/.lmstudio/models is ordinary GGUF v3. The heuristics
    # desynced the cursor on the first non-string value, so architecture (the
    # first key, and a string under either reading) survived while
    # context_length / block_count / embedding_length / head counts came back
    # None for nearly every model, and the few numbers that did land were
    # wrong. Everything downstream — derive_config, estimate_vram_gb, the
    # browser's quant/params/VRAM columns — was reading that noise.
    _GGUF_UINT8, _GGUF_INT8 = 0, 1
    _GGUF_UINT16, _GGUF_INT16 = 2, 3
    _GGUF_UINT32, _GGUF_INT32 = 4, 5
    _GGUF_FLOAT32, _GGUF_BOOL = 6, 7
    _GGUF_STRING, _GGUF_ARRAY = 8, 9
    _GGUF_UINT64, _GGUF_INT64, _GGUF_FLOAT64 = 10, 11, 12

    # struct format + byte width for every fixed-width GGUF scalar.
    _GGUF_SCALARS: Dict[int, Tuple[str, int]] = {
        0: ("<B", 1), 1: ("<b", 1), 2: ("<H", 2), 3: ("<h", 2),
        4: ("<I", 4), 5: ("<i", 4), 6: ("<f", 4), 7: ("<?", 1),
        10: ("<Q", 8), 11: ("<q", 8), 12: ("<d", 8),
    }

    # general.file_type -> quantization label (llama_ftype in llama.h). Only the
    # values that name a quantization we can price in QUANT_BPW are listed; an
    # unknown ftype falls back to the filename sniff.
    _GGUF_FTYPE_QUANT: Dict[int, str] = {
        0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0",
        9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S", 12: "Q3_K_M", 13: "Q3_K_L",
        14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K",
        19: "IQ2_XXS", 20: "IQ2_XS", 23: "IQ3_XXS", 25: "IQ3_S", 26: "IQ3_M",
        27: "IQ2_S", 28: "IQ2_M", 29: "IQ4_XS", 30: "BF16",
        36: "TQ1_0", 37: "TQ2_0",
    }

    def parse_gguf_metadata(self, path: Path) -> Dict[str, Any]:
        """Read a GGUF header and return both the raw KV pairs and the derived
        fields the loader needs.

        Derived keys (the contract callers depend on):
            architecture, model_name, params_b, context_length, block_count,
            embed_dim, n_head, n_head_kv, head_dim, quantization,
            is_mtp, is_moe

        Raw ``general.*`` / ``<arch>.*`` keys are returned alongside them
        for callers that read raw keys. Array values are collapsed to a short ``"<array:N>"`` marker
        so a 150 k-entry tokenizer vocabulary never lands in memory.

        Reads one bounded slice of the file rather than many small reads — the
        original motivation, which still holds on WSL / network mounts where
        per-read latency dominates. Returns ``{}`` for anything that is not a
        readable GGUF; callers already treat an empty dict as "unknown".
        """
        meta: Dict[str, Any] = {}
        raw: Dict[str, Any] = {}
        tensor_pos = 0
        try:
            file_size = path.stat().st_size
        except OSError:
            file_size = 0

        try:
            # Buffered reads against the open handle rather than one fixed
            # slurp. A fixed buffer has to be sized for the largest tokenizer
            # vocabulary in existence or it truncates mid-metadata — an 8 MB
            # slice already cut Bonsai-27B off at key 31 of 39. Seeking past
            # array payloads costs nothing and has no ceiling. The 1 MB
            # buffering keeps the WSL / network-mount case (many tiny reads
            # across a 9P boundary) fast, which is why this read was batched in
            # the first place.
            with open(path, "rb", buffering=1 << 20) as f:
                header = f.read(24)
                if len(header) < 24 or header[:4] != b"GGUF":
                    return meta
                version = struct.unpack("<I", header[4:8])[0]
                if version not in (1, 2, 3):
                    return meta
                kv_count = struct.unpack("<Q", header[16:24])[0]

                def _take(n: int) -> bytes:
                    chunk = f.read(n)
                    if len(chunk) < n:
                        raise EOFError(f"GGUF truncated: wanted {n}, got {len(chunk)}")
                    return chunk

                def _read_string() -> str:
                    length = struct.unpack("<Q", _take(8))[0]
                    if length > file_size:
                        raise ValueError(f"implausible GGUF string length {length}")
                    return _take(length).decode("utf-8", errors="replace")

                def _read_value(vtype: int) -> Any:
                    spec = self._GGUF_SCALARS.get(vtype)
                    if spec is not None:
                        fmt, width = spec
                        return struct.unpack(fmt, _take(width))[0]
                    if vtype == self._GGUF_STRING:
                        return _read_string()
                    if vtype == self._GGUF_ARRAY:
                        elem_type = struct.unpack("<I", _take(4))[0]
                        count = struct.unpack("<Q", _take(8))[0]
                        elem_spec = self._GGUF_SCALARS.get(elem_type)
                        if elem_spec is not None and count <= 256:
                            # Small number arrays are per-layer values (Inkling 2: head_count_kv per layer,
                            # 2026-12-06); read them. Large ones (token scores) stay skipped.
                            return list(struct.unpack(f"<{count}{elem_spec[0].lstrip('<')}", _take(count * elem_spec[1])))
                        if elem_spec is not None:
                            f.seek(count * elem_spec[1], 1)
                        elif elem_type == self._GGUF_STRING:
                            for _ in range(count):
                                f.seek(struct.unpack("<Q", _take(8))[0], 1)
                        else:
                            raise ValueError(
                                f"GGUF array of unknown type {elem_type}"
                            )
                        return f"<array:{count}>"
                    raise ValueError(f"unknown GGUF value type {vtype}")

                try:
                    for _ in range(kv_count):
                        key = _read_string()
                        vtype = struct.unpack("<I", _take(4))[0]
                        raw[key] = _read_value(vtype)
                except (EOFError, ValueError, struct.error) as exc:
                    # A malformed metadata block desyncs the cursor; every key
                    # after that point is unrecoverable. Keep what was read,
                    # mark it, and SAY so — silently returning a short dict is
                    # what made the previous parser's failures invisible.
                    meta["_partial"] = True
                    logger.warning(
                        f"[LocalModelManager] GGUF metadata for {path.name} "
                        f"stopped after {len(raw)}/{kv_count} keys: {exc}"
                    )
                else:
                    tensor_pos = f.tell()
                    mtp_window = f.read(65536)
        except OSError as exc:
            logger.warning(f"[LocalModelManager] cannot read GGUF {path.name}: {exc}")
            return meta

        meta.update(raw)
        if file_size:
            # The bytes that actually get uploaded to the device. Carried on the
            # metadata so every VRAM estimate has it without re-stat'ing, and so
            # a weights estimate never has to be reconstructed from a parameter
            # count times a quantization guess.
            meta["file_size_gb"] = file_size / (1024 ** 3)

        arch = raw.get("general.architecture")
        if isinstance(arch, str) and arch:
            meta["architecture"] = arch

        def _arch_key(suffix: str) -> Any:
            if not isinstance(arch, str):
                return None
            return raw.get(f"{arch}.{suffix}")

        name = raw.get("general.name")
        if isinstance(name, str):
            meta["model_name"] = name
            if "mtp" in name.lower():
                meta["is_mtp"] = True

        n_params = raw.get("general.parameter_count")
        if isinstance(n_params, int) and n_params > 0:
            meta["params_b"] = round(n_params / 1e9, 1)
        else:
            size_label = raw.get("general.size_label")
            if isinstance(size_label, str):
                parsed = self._params_b_from_size_label(size_label)
                if parsed is not None:
                    meta["params_b"], is_moe = parsed
                    if is_moe:
                        meta["is_moe"] = True
                        # An MoE label ("128x1.8B") does not reliably mean N experts of M each: Inkling 2 Mini
                        # (26.1B) multiplied out to 230.4B. Count the real parameters from the tensor table.
                        _stats = _gguf_tensor_stats(path)
                        if _stats and _stats[1] > 0:
                            meta["params_b"] = round(_stats[1] / 1e9, 1)

        for key, suffix in (
            ("context_length", "context_length"),
            ("block_count", "block_count"),
            ("embed_dim", "embedding_length"),
            ("n_head", "attention.head_count"),
            ("n_head_kv", "attention.head_count_kv"),
        ):
            val = _arch_key(suffix)
            # Per-layer head counts (Inkling 2: head_count_kv is a list of 24) take the largest - an upper
            # bound; skipping them fell back to the MHA formula and over-counted the KV cache 2.3x.
            if isinstance(val, list):
                val = max((v for v in val if isinstance(v, int)), default=None)
            if isinstance(val, int) and val > 0:
                meta[key] = val
        if _arch_key("expert_count"):
            meta["is_moe"] = True
            # 2026-12-06: kept for the model browser (N of M experts run per token)
            for key, suffix in (("expert_count", "expert_count"), ("expert_used_count", "expert_used_count")):
                val = _arch_key(suffix)
                if isinstance(val, int) and val > 0:
                    meta[key] = val

        # GQA/MQA head dimension. Prefer the explicit key; otherwise derive it
        # from embedding_length / head_count. This is what makes the KV-cache
        # estimate GQA-aware — sizing it off embed_dim assumes MHA and
        # over-counts by n_head/n_head_kv (6x on every model shipped here).
        head_dim = _arch_key("attention.key_length")
        if not isinstance(head_dim, int) or head_dim <= 0:
            embed, n_head = meta.get("embed_dim"), meta.get("n_head")
            if embed and n_head:
                head_dim = embed // n_head
        if isinstance(head_dim, int) and head_dim > 0:
            meta["head_dim"] = head_dim
        if "n_head_kv" not in meta and "n_head" in meta:
            meta["n_head_kv"] = meta["n_head"]  # MHA: every head carries a KV

        ftype = raw.get("general.file_type")
        quant = self._GGUF_FTYPE_QUANT.get(ftype) if isinstance(ftype, int) else None
        meta["quantization"] = quant or self._quant_from_filename(path.stem)

        if not meta.get("is_mtp") and tensor_pos:
            meta["is_mtp"] = self._has_mtp_tensors(mtp_window, 0)

        return meta

    @staticmethod
    def _params_b_from_size_label(label: str) -> Optional[Tuple[float, bool]]:
        """Parse ``general.size_label`` (e.g. ``"8B"``, ``"450M"``, ``"32x959M"``)
        into ``(params_in_billions, is_moe)``. Returns None if unparseable."""
        text = label.strip().upper()
        if not text:
            return None

        def _scale(part: str) -> Optional[float]:
            try:
                if part.endswith("M"):
                    return float(part[:-1]) / 1000.0
                if part.endswith("B"):
                    return float(part[:-1])
                return float(part)
            except ValueError:
                return None

        if "X" in text:  # MoE, e.g. "32x959M" -> 32 experts of 959M
            experts, _, per = text.partition("X")
            per_b = _scale(per)
            try:
                n_experts = int(experts)
            except ValueError:
                return None
            if per_b is None:
                return None
            return round(n_experts * per_b, 1), True
        val = _scale(text)
        return (round(val, 1), False) if val is not None else None

    @staticmethod
    def _has_mtp_tensors(buf: bytes, pos: int) -> bool:
        """Peek at the first tensor names for an ``mtp.`` prefix.

        The tensor block follows the KV block: each entry is
        ``name(str) n_dims(u32) dims(u64 * n_dims) type(u32) offset(u64)``.
        The previous implementation read those fields in the wrong order and
        re-read n_dims from bytes it had already consumed, so it walked off the
        record after the first tensor and never matched anything.
        """
        try:
            for _ in range(32):
                if pos + 8 > len(buf):
                    return False
                name_len = struct.unpack("<Q", buf[pos:pos + 8])[0]
                pos += 8
                if name_len > 1024 or pos + name_len > len(buf):
                    return False
                name = buf[pos:pos + name_len].decode("utf-8", errors="replace")
                pos += name_len
                if name.startswith("mtp.") or ".mtp." in name:
                    return True
                if pos + 4 > len(buf):
                    return False
                n_dims = struct.unpack("<I", buf[pos:pos + 4])[0]
                pos += 4
                if n_dims > 8:
                    return False
                pos += n_dims * 8 + 4 + 8  # dims + type + offset
        except (struct.error, IndexError):
            return False
        return False

    def _quant_from_filename(self, stem: str) -> str:
        """Fallback: extract quantization type from filename."""
        stem_upper = stem.upper()
        for quant in sorted(QUANT_BPW.keys(), key=len, reverse=True):
            if quant in stem_upper:
                return quant
        return "unknown"

    @staticmethod
    def _is_projector_filename(filename: str) -> bool:
        """REQ-5 AC1: `mmproj-*.gguf` (any separator/case) is a CLIP projector,
        never a loadable brain."""
        return bool(_MMPROJ_PREFIX_RE.match(filename))

    @staticmethod
    def _normalize_stem_for_vision_match(stem: str) -> str:
        """Reduce a GGUF stem to a name key for projector<->base-model matching.

        Separators are normalized and the trailing quantization/precision
        token (from QUANT_BPW, e.g. Q4_K_M, BF16, F16) is stripped, so
        'gemma-4-E4B-it-Q4_K_M' (base) and 'gemma-4-E4B-it-BF16' (projector,
        after stripping its 'mmproj-' prefix) both reduce to
        'gemma-4-e4b-it' and match by stem as REQ-5 AC2 requires — the base
        model and its projector are quantized independently and rarely share
        a literal filename.

        Only '.' is folded into the '-' separator, NOT '_' — QUANT_BPW keys
        (e.g. "Q4_K_M", "IQ2_XXS") are internally underscore-joined, so
        splitting on '_' too would shred a single quant token into three and
        make it unrecognizable.
        """
        normalized = stem.replace(".", "-")
        tokens = [t for t in normalized.split("-") if t]
        if tokens and tokens[-1].upper() in QUANT_BPW:
            tokens = tokens[:-1]
        return "-".join(t.lower() for t in tokens)

    # ─────────────────────────────────────────────────────────────────────────
    # VRAM estimation
    # ─────────────────────────────────────────────────────────────────────────

    def estimate_vram_gb(
        self,
        model_meta: Dict[str, Any],
        n_ctx: Optional[int] = None,
        *,
        file_size_gb: float = 0.0,
        kv_bytes: int = 2,
        mmproj_size_gb: float = 0.0,
    ) -> float:
        """
        Estimate VRAM requirement: weights + KV cache.

        D-3: VRAM estimate must include KV cache (context-dependent,
        not weights-only). The KV cache grows linearly with n_ctx and
        is computed from the model's architecture metadata.

        Weights: the GGUF's size on disk when known — that IS the byte count
        uploaded to the device, and it needs no quantization table. ``params_b
        × bits_per_weight`` is the fallback, and it is only ever an
        approximation (it misses the unquantized embedding/output tensors that
        a mixed quant keeps at higher precision).

        KV cache: ``2 (K+V) × n_layers × n_ctx × n_head_kv × head_dim ×
        kv_bytes``. The ``n_head_kv × head_dim`` term is the point — sizing the
        cache off ``embed_dim`` (= ``n_head × head_dim``) assumes multi-head
        attention and over-counts by ``n_head / n_head_kv``. Every model in
        this project is GQA with a 4:1 or 6:1 ratio, so the old formula
        inflated the cache 4-6x and the deriver shrank n_ctx to compensate for
        VRAM that was never going to be used.

        Args:
            model_meta: Parsed GGUF metadata dict.
            n_ctx: Target context length. If None, uses model_meta's
                   native context_length or MIN_CTX as fallback.
            file_size_gb: Size of the GGUF on disk, when the caller knows it.
            kv_bytes: Bytes per KV element — 2 for f16 (default), 1 for the
                      q8_0 cache the GPU profiles actually request.
            mmproj_size_gb: On-disk size of the vision projector (CLIP/mmproj
                             GGUF), when one will be attached with --mmproj.
                             REQ-4 AC3: it is a SEPARATE GGUF and is absent
                             from file_size_gb, so it is ADDED to the weights
                             term rather than assumed included. 0.0 when no
                             projector is attached (default, and every
                             existing caller).

        Returns:
            Estimated VRAM in GB (weights + projector + KV cache), or 0.0
            when neither the file size nor a parameter count is known.
        """
        params_b = model_meta.get("params_b", 0)
        quant = model_meta.get("quantization") or "Q4_K_M"
        bpw = QUANT_BPW.get(quant.upper(), 4.85)

        # ── Weights (context-independent) ──
        # parse_gguf_metadata carries the on-disk size, so callers that only
        # hold the metadata dict still get the exact byte count rather than a
        # params x bits-per-weight reconstruction.
        if file_size_gb <= 0:
            file_size_gb = float(model_meta.get("file_size_gb") or 0.0)
        if file_size_gb > 0:
            weights_gb = file_size_gb * 1.05  # driver/alloc overhead
        elif params_b:
            weights_gb = params_b * bpw / 8.0 * 1.1
        else:
            return 0.0

        if mmproj_size_gb > 0:
            # Same driver/alloc overhead factor as the base weights — the
            # projector is uploaded to the GPU the same way.
            weights_gb += mmproj_size_gb * 1.05

        # ── KV cache (context-dependent, D-3) ──
        # Use provided n_ctx, or fall back to metadata, or MIN_CTX
        if n_ctx is None:
            n_ctx = model_meta.get("context_length") or model_meta.get("n_ctx") or MIN_CTX

        block_count = model_meta.get("block_count", 0)
        n_head_kv = model_meta.get("n_head_kv", 0)
        head_dim = model_meta.get("head_dim", 0)
        embed_dim = model_meta.get("embed_dim", 0)

        if block_count and n_head_kv and head_dim and n_ctx:
            kv_per_token = 2 * block_count * n_head_kv * head_dim * kv_bytes
            kv_cache_gb = kv_per_token * n_ctx / (1024 ** 3)
        elif block_count and embed_dim and n_ctx:
            # No head counts in the metadata — fall back to the MHA shape.
            # Over-estimates on a GQA model, which is the safe direction.
            kv_cache_gb = 2 * block_count * n_ctx * embed_dim * kv_bytes / (1024 ** 3)
        elif params_b:
            # Neither shape available: ~1 byte of KV per parameter per token.
            kv_cache_gb = params_b * n_ctx * kv_bytes / (1024 ** 3)
        else:
            kv_cache_gb = 0.0

        return weights_gb + kv_cache_gb

    # ─────────────────────────────────────────────────────────────────────────
    # Profile resolution
    # ─────────────────────────────────────────────────────────────────────────

    def get_profile_params(
        self, profile: str, custom: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        base = dict(PROFILES.get(profile, PROFILES["balanced"]))
        if custom:
            base.update(custom)
        return base

    # Chat profiles ordered by the context they target, widest first. The
    # recommender walks this list and takes the first entry whose weights + KV
    # cache fit the free VRAM, so a model is never handed a profile the card
    # cannot hold — and never handed a smaller one than it can.
    _PROFILE_LADDER: Tuple[str, ...] = (
        "research",      # ~100k ctx, q4_0 KV
        "balanced",      # 32k ctx, q8_0 KV
        "performance",   # 16k ctx, q8_0 KV
        "voice_first",   # 8k ctx, q8_0 KV
    )

    def plan_load(
        self,
        model_meta: Dict[str, Any],
        file_size_gb: float = 0.0,
        purpose: str = "chat",
        mmproj_size_gb: float = 0.0,
    ) -> Dict[str, Any]:
        """Return the configuration this model WOULD be loaded with.

        One function, called by both the model browser (before the click) and
        by ``load_model`` (at the click), so the card cannot promise a context
        the loader will not deliver. Never raises — a model whose metadata
        could not be read reports ``fits=False`` with a reason rather than
        breaking the scan.

        Keys: ``profile``, ``n_ctx``, ``native_ctx``, ``kv_cache``,
        ``vram_gb``, ``vram_free_gb``, ``fits``, ``reason``, ``mmproj_gb``.

        mmproj_size_gb (REQ-4 AC3/AC5): on-disk size of the model's vision
        projector, when it has one and will be attached. It is a SEPARATE
        GGUF absent from ``file_size_gb`` — ADDED to the weights term here
        and in ``estimate_vram_gb``, not assumed included. Surfaced back on
        the plan as ``mmproj_gb`` so the model browser can show the added
        cost separately (Decisions Locked 6: gemma-4-E4B measured
        64.5 -> 42.1 tok/s, -35% generation, +1.2GB VRAM, when attaching —
        default to attaching, but the cost must be visible, never hidden).
        0.0 (default) reproduces the old text-only-only plan unchanged.
        """
        try:
            hw = self.get_hardware_info()
        except Exception as exc:
            # Docstring promise ("never raises") did not actually cover this
            # call — a broken hardware probe (T15: exposed once vision's
            # candidate discovery started calling scan_models(), which calls
            # plan_load() per model) used to crash the whole scan instead of
            # reporting fits=False. Degrade like "no CUDA device detected".
            logger.debug(f"[LocalModelManager] get_hardware_info() failed in plan_load: {exc}")
            hw = {"cuda_available": False, "vram_free_gb": 0.0}
        free = float(hw.get("vram_free_gb", 0.0) or 0.0)
        # A load first unloads the model in the one local slot, so its memory
        # is free for the next one. Without this every card read "won't fit"
        # while any model was loaded (live UI 2026-10-04: VL-3B "4096 ctx,
        # does not fit" with the 2.6B resident).
        try:
            _resident = self._current_model_path if self.is_loaded() else None
            if _resident:
                free += float(self._vram_ledger.get(str(_resident), 0.0))
        except Exception:  # noqa: BLE001 - a plan never fails on bookkeeping
            pass
        native = int(
            model_meta.get("context_length") or model_meta.get("n_ctx") or 0
        )
        plan: Dict[str, Any] = {
            "profile": "", "n_ctx": 0, "native_ctx": native, "kv_cache": "",
            "vram_gb": 0.0, "vram_free_gb": round(free, 1),
            "fits": False, "reason": "", "purpose": purpose,
            "mmproj_gb": round(mmproj_size_gb, 2) if mmproj_size_gb else 0.0,
        }
        if not hw.get("cuda_available"):
            plan["reason"] = "no CUDA device detected"
            return plan
        try:
            profile = self.recommend_profile(model_meta, file_size_gb, purpose=purpose)
            params = self.get_profile_params(profile, {})
            ceiling = int(params.get("n_ctx", MAX_CTX))
            if purpose == "tool":
                ceiling = min(ceiling, TOOL_CTX_CAP)
            # Reserve the projector's own footprint (+overhead) out of the
            # budget handed to context derivation, so a vision-capable model
            # is never derived a context that then overflows once --mmproj is
            # added back in below.
            mmproj_overhead_gb = mmproj_size_gb * 1.05 if mmproj_size_gb > 0 else 0.0
            derived = self.derive_config(
                model_meta,
                vram_budget_gb=max(0.0, free * 0.92 - mmproj_overhead_gb),
                file_size_gb=file_size_gb,
                kv_cache_type=params.get("cache_type_k", "q8_0"),
                max_ctx=ceiling,
            )
            _kv_bytes = 1 if str(params.get("cache_type_k", "f16")).lower() in _ONE_BYTE_KV_TYPES else 2

            def _vram_at(ctx: int) -> float:
                return self.estimate_vram_gb(
                    model_meta, n_ctx=ctx, file_size_gb=file_size_gb,
                    kv_bytes=_kv_bytes, mmproj_size_gb=mmproj_size_gb,
                )

            # The same rule as load_model: the profile's n_ctx is authoritative
            # and is cut only when it does not fit (the GPU-only ladder). The
            # card used the deriver's conservative cap and read "8k ctx" for a
            # model the UI then loaded at 32768 (live 2026-10-04).
            n_ctx = ceiling
            vram = _vram_at(n_ctx)
            if vram > free * 0.92:
                n_ctx = min(ceiling, derived["n_ctx"])
                vram = _vram_at(n_ctx)
            plan.update(
                profile=profile,
                n_ctx=n_ctx,
                kv_cache=params.get("cache_type_k", ""),
                vram_gb=round(vram, 2),
                fits=vram <= free * 0.92,
                purpose=purpose,
            )
            derived = {"vram_est_gb": vram}
            if not plan["fits"]:
                plan["reason"] = (
                    f"needs ~{derived['vram_est_gb']:.1f}GB, {free:.1f}GB free"
                )
                if model_meta.get("is_moe"):
                    plan["reason"] += " (MoE: expert offload to RAM is not in the loader yet)"
        except Exception as exc:
            plan["reason"] = f"could not plan: {exc}"
            logger.debug(f"[LocalModelManager] plan_load failed: {exc}")
        return plan

    def recommend_profile(
        self,
        model_meta: Dict[str, Any],
        file_size_gb: float = 0.0,
        purpose: str = "chat",
    ) -> str:
        """Pick the profile that gives this model the most context it can hold.

        The old implementation returned ``"balanced"`` for essentially every
        model and ``"performance"`` only when VRAM was tight — a two-state
        guess that ignored both the model's trained context and the card. This
        walks :attr:`_PROFILE_LADDER` widest-first and returns the first
        profile whose estimated footprint fits, clamped to the model's own
        trained context so a 4k model is never given a 100k profile.

        Model families that require particular kernels win outright: an MTP
        model needs ``balanced_mtp`` (speculative decoding, subprocess only).

        GPU-ONLY: ``eco`` is never recommended. If nothing fits, the narrowest
        GPU profile is returned and pre-flight decides whether to reject —
        rather than silently falling back to CPU.
        """
        if model_meta.get("is_mtp"):
            return "balanced_mtp"

        hw = self.get_hardware_info()
        vram = hw.get("vram_free_gb", 0.0)
        native_ctx = (
            model_meta.get("context_length") or model_meta.get("n_ctx") or MAX_CTX
        )

        # Score each profile by the context it can ACTUALLY deliver, not by
        # whether its literal n_ctx fits as-is. A first-fit walk rejects a
        # profile the moment its full context overflows — so Bonsai-27B, which
        # runs at 16k-24k, fell past `performance` (16384 flat) all the way to
        # `voice_first` (8192) even though the deriver would have narrowed the
        # wider profile to something better. Deriving inside the loop also lets
        # a q4_0-KV profile win on the strength of its cheaper cache.
        best_name, best_ctx, best_kv = "", 0, -1
        for name in self._PROFILE_LADDER:
            prof = PROFILES.get(name)
            if not prof:
                continue
            kv_type = str(prof.get("cache_type_k", "f16"))
            profile_ctx = min(int(prof.get("n_ctx", MIN_CTX)), int(native_ctx))
            if purpose == "tool":
                # Tool-only duty: stop competing on context. Past TOOL_CTX_CAP
                # every profile scores identically, so the tie-break below would
                # otherwise keep the first (widest) entry and its q4_0 KV — the
                # aggressive cache is the wrong default for a model whose whole
                # job is emitting well-formed structured calls.
                profile_ctx = min(profile_ctx, TOOL_CTX_CAP)
            if profile_ctx < MIN_CTX:
                continue
            try:
                derived = self.derive_config(
                    model_meta,
                    vram_budget_gb=vram * 0.92,
                    file_size_gb=file_size_gb,
                    kv_cache_type=kv_type,
                    max_ctx=profile_ctx,
                )
            except Exception as exc:
                logger.debug(f"[LocalModelManager] profile {name} not derivable: {exc}")
                continue
            n_ctx = min(profile_ctx, derived["n_ctx"])
            kv_quality = _KV_QUALITY.get(kv_type.lower(), 0)
            # More context wins; equal context is broken by KV fidelity.
            if (n_ctx, kv_quality) > (best_ctx, best_kv):
                best_name, best_ctx, best_kv = name, n_ctx, kv_quality

        if best_name:
            logger.info(
                f"[LocalModelManager] profile={best_name} selected: "
                f"usable n_ctx={best_ctx} purpose={purpose} "
                f"(native {native_ctx}, {vram:.1f}GB free)"
            )
            return best_name

        logger.info(
            f"[LocalModelManager] no profile fits {vram:.1f}GB free VRAM "
            f"(file={file_size_gb:.2f}GB); falling back to voice_first"
        )
        return "voice_first"

    # ─────────────────────────────────────────────────────────────────────────
    # ConfigDeriver: compute optimal n_ctx, n_gpu_layers, n_batch
    # ─────────────────────────────────────────────────────────────────────────

    def derive_config(
        self,
        model_meta: Dict[str, Any],
        target_tps: float = TARGET_TPS,
        base_tps: Optional[float] = None,
        vram_budget_gb: Optional[float] = None,
        *,
        file_size_gb: float = 0.0,
        kv_cache_type: str = "f16",
        max_ctx: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Derive the optimal inference config for a model.

        T2.2: ConfigDeriver — the single function that, given model_meta +
        hardware + target_tps, returns the largest n_ctx such that:
          a) estimated VRAM (weights + KV cache) fits in gpu_free_vram
          b) expected tps >= target_tps

        Binary-searches n_ctx from [MIN_CTX, MAX_CTX] and returns the config.

        D-2: n_gpu_layers is ALWAYS -1 for chat (full GPU offload, never CPU).
        D-3: VRAM estimate includes KV cache (context-dependent).

        Args:
            model_meta: Parsed GGUF metadata dict.
            target_tps: Minimum acceptable tokens/sec (default: TARGET_TPS).
            base_tps: Estimated base throughput at MIN_CTX. If None (default),
                      derive_config seeds it from a machine-level memory-bandwidth
                      calibration cached against the hw_fingerprint (P3.4 fix),
                      falling back to 50.0 only when uncalibrated. Used for the
                      throughput model: tps = base_tps * sqrt(MIN_CTX/n_ctx).
            vram_budget_gb: GPU VRAM budget in GB. If None, uses hardware info.

        Returns:
            Dict with keys: n_ctx, n_gpu_layers, n_batch, vram_est_gb, expected_tps
        """
        hw = self.get_hardware_info()
        if vram_budget_gb is None:
            # REQ-13 AC2: budget against vram_total − ledger − headroom, not instantaneous free
            try:
                vram_budget_gb = self._vram_ledger_budget(hw)
            except Exception:
                vram_budget_gb = hw.get("vram_free_gb", 0.0)

        # P3.4 fix (CADUCEAN_ARCHITECTURE.md §10 rule 1 — compute-and-discard): if the
        # caller did not supply a base_tps, seed it from a machine-level memory-bandwidth
        # calibration cached against the hw_fingerprint. This makes a single real
        # measurement anywhere on the machine correct for EVERY model's first load,
        # instead of each model having to be run slowly three times to learn its own
        # lesson. Falls back to the flat 50.0 only when no calibration exists yet.
        calibrated = False
        caller_supplied_base_tps = base_tps is not None
        if base_tps is None:
            base_tps = 50.0
            try:
                cache = getattr(self, "_config_cache", None)
                if cache is not None:
                    bw = cache.get_machine_bandwidth(hw)
                    if bw is not None:
                        _params_b = model_meta.get("params_b", 0) or 0
                        _quant = model_meta.get("quantization", "") or ""
                        _bpw = QUANT_BPW.get(_quant.upper(), 4.85)
                        if _params_b and _bpw:
                            seeded = bw / (_params_b * _bpw / 8.0)
                            if seeded > 0:
                                base_tps = seeded
                                calibrated = True
            except Exception:
                pass
        logger.info(
            f"[LocalModelManager] derive_config base_tps={base_tps:.1f} "
            f"(source={'machine_bandwidth' if calibrated else 'uncalibrated_default'})"
        )

        native_ctx = model_meta.get("context_length") or model_meta.get("n_ctx") or MAX_CTX
        # MAX_CTX is the DEFAULT ceiling, not an absolute one. It predates the
        # models in use here — TwIL-LM3 trains at 65536 and Bonsai-27B at
        # 262144, and clamping to 32768 leaves measured headroom unused (TwIL
        # holds 117.6 tok/s at its full 65536 on this card). A caller that has
        # chosen a wider profile passes its n_ctx as `max_ctx`; a bare call
        # keeps the conservative default, which is what the deriver's tests
        # pin.
        ceiling = int(max_ctx) if max_ctx else MAX_CTX
        max_ctx = min(native_ctx, max(ceiling, MIN_CTX))

        # Throughput model: tps decreases as n_ctx increases.
        # tps = base_tps * sqrt(MIN_CTX / n_ctx)
        # This captures the fact that larger context → more attention computation → lower tps.
        def expected_tps(n_ctx: int) -> float:
            if n_ctx <= 0:
                return 0.0
            return base_tps * (MIN_CTX / n_ctx) ** 0.5

        # The throughput model may only VETO a context when its base_tps means
        # something: a machine-bandwidth calibration, or a figure the caller
        # supplied deliberately. What it may NOT do is veto on the hardcoded
        # 50.0 fallback — `50 * sqrt(4096/n) >= 25` caps n_ctx at 16384 on any
        # cold machine no matter how much VRAM is free, a ceiling derived from
        # a constant rather than from the hardware. Measured on this box
        # (RTX 3070, full offload, q8_0 KV): TwIL-LM3 holds 117.6 tok/s at
        # 65536 and Bonsai-27B 38.1 at 16384, both far above TARGET_TPS, so the
        # sqrt curve does not describe a fully-offloaded model. VRAM is the
        # real constraint until a measurement says otherwise.
        enforce_tps = calibrated or caller_supplied_base_tps

        # KV cache element width. Defaults to f16 (2 bytes) so a bare call
        # stays conservative and agrees with estimate_vram_gb's own default;
        # load_model passes the profile's real cache type, and every GPU
        # profile asks for q8_0 (1 byte), which is what buys the extra context.
        kv_bytes = 1 if str(kv_cache_type).lower() in _ONE_BYTE_KV_TYPES else 2

        def fits(n_ctx: int) -> bool:
            est = self.estimate_vram_gb(
                model_meta, n_ctx=n_ctx,
                file_size_gb=file_size_gb, kv_bytes=kv_bytes,
            )
            if est <= 0:
                return True  # unknown footprint — preflight is the backstop
            if est > vram_budget_gb:
                return False
            return not enforce_tps or expected_tps(n_ctx) >= target_tps

        # Binary search for the largest n_ctx that fits.
        lo, hi = MIN_CTX, max_ctx
        best_n_ctx = MIN_CTX

        while lo <= hi:
            mid = (lo + hi) // 2
            if fits(mid):
                best_n_ctx = mid
                lo = mid + 1
            else:
                hi = mid - 1

        # REQ-2 AC6/AC7: conservative bias for uncalibrated machines — prefer smaller end
        if not calibrated and not caller_supplied_base_tps and best_n_ctx > 8192:
            conservative_cap = 8192
            logger.info(f"[LocalModelManager] uncalibrated conservative cap n_ctx {best_n_ctx}->{conservative_cap}")
            best_n_ctx = conservative_cap

        # Compute n_batch: scale with n_ctx, capped at 2048.
        # Larger context → larger batch for efficiency, but capped to avoid OOM.
        n_batch = min(max(best_n_ctx, 512), 2048)

        # D-2: n_gpu_layers ALWAYS -1 for chat (full GPU offload, never CPU offload).
        n_gpu_layers = -1

        # The returned key set is pinned by test_config_has_all_keys — it is an
        # exact-equality contract, so diagnostics go to the log, not the dict.
        logger.debug(
            f"[LocalModelManager] derive_config: n_ctx={best_n_ctx} of native "
            f"{native_ctx} (kv={kv_bytes}B/elem, tps_enforced={enforce_tps})"
        )

        return {
            "n_ctx": best_n_ctx,
            "n_gpu_layers": n_gpu_layers,
            "n_batch": n_batch,
            "vram_est_gb": self.estimate_vram_gb(
                model_meta, n_ctx=best_n_ctx,
                file_size_gb=file_size_gb, kv_bytes=kv_bytes,
            ),
            "expected_tps": expected_tps(best_n_ctx),
        }

    # ─────────────────────────────────────────────────────────────────────────
    # Subprocess lifecycle
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_load_progress(
        line: str, total_layers: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Parse a line of llama.cpp / llama-cpp-python server stdout into a
        progress event dict, or return None if the line carries no progress info.

        Progress events: {"phase": str, "pct": int, "msg": str}
        Phases: init → loading → context → ready

        total_layers: the model's layer count (GGUF block_count plus the output
        layer), when the caller knows it. Used to scale the per-layer
        ``load_tensors: layer N assigned to device ...`` stream into a
        percentage. When None, per-layer lines still report progress, just on a
        fixed low rung instead of a scaled one.
        """
        import re

        # CUDA device detection: first sign of life. PrismML reports the card as
        # "- CUDA0   : NVIDIA GeForce RTX 3070 (8191 MiB, 7114 MiB free)" — with
        # no literal "VRAM" — so requiring that word meant this event never
        # fired and a load emitted no progress at all until the server listened.
        if "ggml_cuda_init" in line or re.search(r"-\s*CUDA\d+\s*:", line):
            return {"phase": "init", "pct": 5, "msg": "CUDA device detected"}

        # Model header load begins
        if ("llama_model_load" in line or "llm_load_print_meta" in line) and (
            "loading" in line.lower()
            or "metadata" in line.lower()
            or "arch" in line.lower()
        ):
            return {"phase": "init", "pct": 10, "msg": "Reading model metadata"}
        # PrismML server: "llama_model_loader: loaded meta data with ..."
        if "llama_model_loader" in line and "meta data" in line:
            return {"phase": "init", "pct": 10, "msg": "Reading model metadata"}

        # Smooth bar: system info → 12% (covers the 10-15 gap where fast models jump from 10 to 15)
        if "system_info:" in line and "n_threads" in line:
            return {"phase": "init", "pct": 12, "msg": "System ready"}

        # Smooth bar: "srv  load_model: loading model '..." → 15% (TwIL shows this at 0.00.171)
        if "load_model: loading model" in line:
            return {"phase": "loading", "pct": 15, "msg": "Opening model file"}

        # Smooth bar: "srv    load_model: initializing slots, n_slots = 4" → 80% (TwIL 0.22.952)
        if "initializing slots" in line:
            return {"phase": "context", "pct": 80, "msg": "Initializing slots"}

        # Smooth bar: "slot   load_model: id  0 | task -1 | new slot" → 85%
        if "new slot, n_ctx" in line:
            return {"phase": "context", "pct": 85, "msg": "Building KV cache"}

        # Smooth bar: "srv    load_model: prompt cache is enabled" → 88% (TwIL 0.22.983)
        if "prompt cache is enabled" in line:
            return {"phase": "context", "pct": 88, "msg": "Enabling prompt cache"}

        # Per-layer offload stream — only emitted at verbosity 5. PrismML prints
        # one line per layer:
        #   "load_tensors: layer   0 assigned to device CUDA0, is_swa = 0"
        # This is the only genuinely incremental signal during a long load (the
        # tensor-count lines land all at once, after the work is already done),
        # so it drives the 20→75 band whenever the layer count is known.
        m = re.search(r"load_tensors:\s*layer\s+(\d+)\s+assigned", line)
        if m:
            n = int(m.group(1))
            if total_layers and total_layers > 0:
                frac = min(1.0, (n + 1) / float(total_layers))
                pct = 20 + int(frac * 55)
                return {
                    "phase": "loading",
                    "pct": pct,
                    "msg": f"Loading layer {n + 1}/{total_layers}",
                }
            return {"phase": "loading", "pct": 30, "msg": "Loading tensors"}

        # Tensor loading / GPU layer offloading
        # "llm_load_tensors: offloading 32 repeating layers to GPU"
        # "llm_load_tensors: offloaded 32/33 layers to GPU"
        m = re.search(r"offloaded?\s+(\d+)(?:/(\d+))?\s+(?:repeating\s+)?layers", line)
        if m:
            n = int(m.group(1))
            total = int(m.group(2)) if m.group(2) else n
            pct = max(15, min(75, int(n / max(total, 1) * 65) + 10))
            return {
                "phase": "loading",
                "pct": pct,
                "msg": f"Offloading layers {n}/{total} to GPU",
            }

        # Tensor loading generic: "llm_load_tensors: ggml ctx size"
        if "llm_load_tensors" in line and "ggml" in line:
            return {"phase": "loading", "pct": 20, "msg": "Loading tensors"}
        # PrismML server: "llama_model_loader: - tensor N: name type" for each tensor.
        # N goes from 0 to ~850 for a 27B model. Use N to compute a rough
        # percentage between 15% and 75% (~1% per 14 tensors).
        m = re.search(r"llama_model_loader: - tensor\s+(\d+):", line)
        if m:
            n = int(m.group(1))
            pct = min(75, 15 + n // 14)
            return {"phase": "loading", "pct": pct, "msg": "Loading tensors"}

        # Context / KV cache allocation
        if "llama_new_context_with_model" in line or (
            "kv cache" in line.lower() and "size" in line.lower()
        ):
            return {"phase": "context", "pct": 85, "msg": "Building KV cache"}
        # PrismML: "llama_new_context_with_model: n_ctx = N"
        if "llama_new_context_with_model" in line and "n_ctx" in line:
            return {"phase": "context", "pct": 85, "msg": "Building KV cache"}

        # Prompt cache / batch alloc
        if "llama_kv_cache_init" in line or "ggml_backend_alloc" in line:
            return {"phase": "context", "pct": 90, "msg": "Allocating compute buffers"}

        # Warmup pass — the last real step before the server binds and serves.
        # PrismML: "common_init_from_params: warming up the model with an empty
        # run - please wait ... (--no-warmup to disable)"
        if "warming up the model" in line:
            return {"phase": "context", "pct": 92, "msg": "Warming up model"}

        # HTTP worker pool coming up. This happens ~200 ms after launch, before
        # the model is even read — and the line says "HTTP server", so it used
        # to satisfy the readiness test below and report 98% immediately. It
        # must be matched BEFORE that test and must not count as progress past
        # startup.
        if "threads for HTTP server" in line:
            return {"phase": "init", "pct": 8, "msg": "Starting server"}

        # Server listening (about to be ready). Deliberately NOT 100 — the load
        # is not finished until load_model has confirmed the server answers its
        # health endpoint, and that is where the final 100 is emitted.
        if re.search(
            r"(listening|HTTP server listening|server started|server is running)",
            line,
            re.I,
        ):
            return {"phase": "ready", "pct": 98, "msg": "Server online"}

        # MTP speculative decoding metrics
        # llama-server prints: spec_decode_draft_tokens=N, spec_decode_draft_accepted=M
        m = re.search(r"spec_decode_draft_tokens[=:]\s*(\d+)", line)
        if m:
            return {
                "phase": "metrics",
                "type": "mtp_draft_tokens",
                "value": int(m.group(1)),
            }
        m = re.search(r"spec_decode_draft_accepted[=:]\s*(\d+)", line)
        if m:
            return {
                "phase": "metrics",
                "type": "mtp_accepted",
                "value": int(m.group(1)),
            }
        m = re.search(r"spec_decode_n_past[=:]\s*(\d+)", line)
        if m:
            return {"phase": "metrics", "type": "mtp_n_past", "value": int(m.group(1))}

        return None

    # ─────────────────────────────────────────────────────────────────────────
    # [10.5] Pre-load resource validation
    # ─────────────────────────────────────────────────────────────────────────

    def _preflight_resource_check(
        self, model_path: str, params: Dict[str, Any], model_meta: Dict[str, Any] = None,
        purpose: str = "chat", mmproj_size_gb: float = 0.0,
    ) -> Optional[str]:
        """
        Estimate VRAM/RAM requirements before spawning the subprocess.
        Properly accounts for partial GPU offloading (n_gpu_layers > 0).

        T3.3: Branches on resolve_device_policy(purpose). CPU purposes
        (embedding, rerank) skip the GPU check entirely.

        mmproj_size_gb (REQ-4 AC3): on-disk size of the vision projector that
        will be attached with --mmproj, if any. It is a SEPARATE GGUF not
        included in the base model's file size, so it is added to the
        weight-VRAM term here — a projector's CLIP tower is resident on the
        GPU independent of the base model's offload fraction. 0.0 (default)
        reproduces the old text-only check unchanged.

        Returns an error string if resources are insufficient, None if OK.
        Fails open (returns None) if hardware info is unavailable —
        we never block a load due to a failed check.
        """
        try:
            # T3.3: Branch on device policy FIRST. CPU purposes skip GPU check
            # entirely — they don't count against VRAM, so no need to stat the file.
            policy = resolve_device_policy(purpose)
            if policy.device == "cpu":
                logger.debug(
                    f"[LocalModelManager] CPU purpose '{purpose}' — skipping GPU pre-flight"
                )
                return None

            path = Path(model_path)
            if not path.exists():
                return f"Model file not found: {model_path}"

            file_gb = path.stat().st_size / (1024**3)

            hw = self.get_hardware_info()
            n_gpu = params.get("n_gpu_layers", -1)
            n_ctx = params.get("n_ctx", 8192)

            # Get total layer count from metadata or estimate from params
            total_layers = 0
            if model_meta:
                total_layers = model_meta.get("block_count", 0)
            if not total_layers and model_meta:
                params_b = model_meta.get("params_b", 0)
                if params_b:
                    # Heuristic: Qwen ~2.2 layers per B, Llama ~4 layers per B
                    total_layers = max(24, int(params_b * 2.5))

            # KV cache size. Use the same estimator the deriver uses, so the
            # two cannot disagree: this check used a flat
            # `(n_ctx/1000) * 0.1 GB` with a hand-tuned 4x discount for
            # >=48-layer models, which rejected a config derive_config had just
            # certified as fitting (and vice versa). One formula, fed the real
            # head counts and the profile's actual KV element width.
            kv_bytes = (
                1
                if str(params.get("cache_type_k", "f16")).lower() in _ONE_BYTE_KV_TYPES
                else 2
            )
            kv_cache_gb = max(
                0.0,
                self.estimate_vram_gb(
                    model_meta or {}, n_ctx=n_ctx,
                    file_size_gb=file_gb, kv_bytes=kv_bytes,
                )
                - file_gb * 1.05,
            )

            # Scale weight VRAM by fraction of layers offloaded to GPU
            if n_gpu != 0 and hw.get("cuda_available"):
                if n_gpu == -1:
                    # All layers on GPU
                    weight_vram = file_gb * 1.05
                    # --cpu-moe (2026-12-06): the expert tensors stay in system RAM, so only the rest of the
                    # weights go to the GPU. Measured from the tensor table, not guessed from the name.
                    if params.get("cpu_moe") and (model_meta or {}).get("is_moe"):
                        _exp_b = _gguf_expert_bytes(path)
                        if _exp_b:
                            weight_vram = max(0.0, file_gb - _exp_b / (1024 ** 3)) * 1.05
                            logger.info(
                                f"[LocalModelManager] pre-flight {path.name}: cpu_moe keeps "
                                f"{_exp_b / (1024 ** 3):.2f} GB of experts in RAM; GPU weights {weight_vram:.2f} GB"
                            )
                elif total_layers and n_gpu > 0:
                    # Partial offload: only offloaded layers go to GPU
                    offload_frac = min(n_gpu / total_layers, 1.0)
                    weight_vram = file_gb * 1.05 * offload_frac
                else:
                    # Fallback: assume all on GPU when we don't know layer count
                    weight_vram = file_gb * 1.05

                if mmproj_size_gb > 0:
                    # REQ-4 AC3: separate GGUF, absent from file_gb — its own
                    # CLIP tower is fully resident on GPU regardless of the
                    # base model's offload fraction.
                    weight_vram += mmproj_size_gb * 1.05

                vram_needed = weight_vram + kv_cache_gb
                vram_free = hw.get("vram_free_gb", 0.0)
                if vram_free > 0 and vram_needed > vram_free * 0.92:
                    return (
                        f"Insufficient VRAM: model needs ~{vram_needed:.1f} GB, "
                        f"{vram_free:.1f} GB free. Try a smaller quantization, "
                        f"reduce n_ctx, or reduce n_gpu_layers."
                    )
            else:
                # CPU load (n_gpu_layers == 0): NOT PERMITTED. Local models must
                # run on the GPU. Reject loudly instead of falling back to CPU.
                return (
                    "GPU offload required: local models must load onto the GPU "
                    "(n_gpu_layers must not be 0). No CPU fallback is allowed. "
                    "Ensure a CUDA build of llama-server is available and VRAM "
                    "is sufficient, or use a smaller model."
                )
        except Exception as e:
            logger.debug(f"[LocalModelManager] Pre-flight check skipped: {e}")
        return None  # fail open — never block load due to check error

    # ─────────────────────────────────────────────────────────────────────────
    # [10.7] Subprocess death watchdog
    # ─────────────────────────────────────────────────────────────────────────

    async def _run_watchdog(self, crash_cb=None) -> None:
        """
        Poll is_loaded() every 5 seconds after a successful model load.
        If the subprocess exits unexpectedly (OOM, segfault, etc.), call crash_cb
        so the gateway can broadcast a crashed event to the frontend.
        """
        try:
            while True:
                await asyncio.sleep(5)
                if not self.is_loaded():
                    # Process died — reset state
                    with self._lock:
                        self._current_model_path = None
                        self._current_profile = "balanced"
                        self._current_params = {}
                    self._invalidate_hw_cache()
                    logger.warning(
                        "[LocalModelManager] Model server exited unexpectedly"
                    )
                    if crash_cb:
                        try:
                            await crash_cb()
                        except Exception as e:
                            logger.debug(f"[LocalModelManager] crash_cb failed: {e}")
                    break
        except asyncio.CancelledError:
            pass  # normal — watchdog cancelled by unload_model()

    def _stop_watchdog(self) -> None:
        """Cancel the watchdog task if running."""
        if self._watchdog_task and not self._watchdog_task.done():
            self._watchdog_task.cancel()
            self._watchdog_task = None

    # ─────────────────────────────────────────────────────────────────────────
    # [10.9] Settings comparison — decide if reload is required
    # ─────────────────────────────────────────────────────────────────────────

    def would_require_reload(
        self, new_profile: str, custom_params: Dict[str, Any]
    ) -> bool:
        """
        Return True if applying new_profile + custom_params requires a subprocess
        restart (n_ctx or n_gpu_layers differ from current loaded params).
        Return False if only hot-applicable params changed (e.g. n_batch only).
        """
        new_params = self.get_profile_params(new_profile, custom_params)
        reload_keys = {"n_ctx", "n_gpu_layers"}
        for k in reload_keys:
            if new_params.get(k) != self._current_params.get(k):
                return True
        return False

    # ─────────────────────────────────────────────────────────────────────────
    # [10.10] TPS recording + gradient warning
    # ─────────────────────────────────────────────────────────────────────────

    def record_tps(
        self, tps: float, gpu_active: bool = True, purpose: Optional[str] = None
    ) -> None:
        """
        Record a TPS measurement and feed corrections to ConfigCache.

        T4.1: threshold is TARGET_TPS (not the old hardcoded 8 tok/s).
        T4.4: embedding/rerank purposes are NOT measured against TARGET_TPS —
              they return early, recording no correction and emitting no warning.
        T4.2: sustained sub-target throughput writes a reduced-context config to
              ConfigCache for the NEXT load.
        T4.3: nothing here reconfigures the running model — corrections only
              affect the next load (REQ-4 AC4).

        Args:
            tps: measured tokens/sec for the last generation.
            gpu_active: whether the model is running on GPU (kept for signature
                        compat; the real device decision comes from `purpose`).
            purpose: the model's purpose ("chat", "embedding", "rerank", "tool").
                     Defaults to the currently-loaded model's purpose.
        """
        # Resolve purpose: explicit arg wins, else the loaded model's purpose.
        if purpose is None:
            purpose = getattr(self, "_current_purpose", "chat") or "chat"
        # T4.4: CPU purposes (embedding, rerank) have no throughput target and
        # must never be measured against TARGET_TPS (REQ-4 AC6).
        try:
            policy = resolve_device_policy(purpose)
        except ValueError:
            policy = resolve_device_policy("chat")
        if policy.throughput_target is None:
            return

        threshold = policy.throughput_target  # TARGET_TPS for chat/tool
        self._tps_window.append(tps)
        if len(self._tps_window) > 3:
            self._tps_window.pop(0)

        if len(self._tps_window) < 3:
            return

        avg = sum(self._tps_window) / len(self._tps_window)

        # Within deadband → close enough, record nothing (REQ-4 AC5).
        if threshold * (1 - TPS_DEADBAND) <= avg <= threshold * (1 + TPS_DEADBAND):
            self._tps_slow_warned = False
            return

        # T4.2: write a correction to ConfigCache for the NEXT load.
        self._write_tps_correction(avg, threshold, policy)

    def _write_tps_correction(
        self, avg_tps: float, target: float, policy: "DevicePolicy"
    ) -> None:
        """Persist a corrected config to ConfigCache based on measured throughput.

        Calibrates the throughput model's base_tps from the actual measurement,
        then re-derives at the ORIGINAL target. This naturally yields:
          - measured < target  → smaller n_ctx (shrink, recover throughput)
          - measured > target  → larger n_ctx (grow, use the headroom)
        Never touches the running model (T4.3).
        """
        if not self._current_model_path or not self._current_model_meta:
            return
        if policy.device == "cpu":
            return  # CPU models are never corrected

        current_n_ctx = self._current_params.get("n_ctx", MIN_CTX)
        if current_n_ctx <= 0:
            return

        # Calibrate base_tps from the measurement:
        #   expected_tps(n) = base_tps * sqrt(MIN_CTX / n)
        #   => base_tps = avg_tps / sqrt(MIN_CTX / current_n_ctx)
        try:
            calibrated_base = avg_tps / ((MIN_CTX / current_n_ctx) ** 0.5)
        except ZeroDivisionError:
            calibrated_base = 50.0

        hw = self.get_hardware_info()

        # P3.4 fix (CADUCEAN_ARCHITECTURE.md §10 rule 1 — compute-and-discard, 5th
        # instance): calibrated_base is model-specific and was previously used once
        # then discarded. Convert it to a MACHINE-LEVEL constant by dividing out this
        # model's own weight footprint, then cache it against the hw_fingerprint so
        # EVERY future model's first load derives its own correct base_tps — not just
        # this model's next load. Reuses the existing closed loop; only the SCOPE
        # changes. A computed signal must change behavior, or it is not implemented.
        try:
            _params_b = self._current_model_meta.get("params_b", 0) or 0
            _quant = self._current_model_meta.get("quantization", "") or ""
            _bpw = QUANT_BPW.get(_quant.upper(), 4.85)
            if _params_b and _bpw:
                effective_bandwidth = calibrated_base * (_params_b * _bpw / 8.0)
                self._config_cache.put_machine_bandwidth(hw, effective_bandwidth)
                logger.info(
                    f"[LocalModelManager] machine bandwidth calibrated: "
                    f"{effective_bandwidth:.1f} GB/s (from {avg_tps:.1f} tok/s, "
                    f"{_params_b}B {_quant})"
                )
        except Exception as exc:
            logger.warning(
                f"[LocalModelManager] failed to cache machine bandwidth: {exc}"
            )

        direction = "shrink" if avg_tps < target else "grow"

        try:
            # REQ-13: use ledger budget, not instantaneous free
            try:
                budget = self._vram_ledger_budget(hw)
            except Exception:
                budget = hw.get("vram_free_gb", 0.0)
            derived = self.derive_config(
                self._current_model_meta,
                target_tps=target,
                base_tps=calibrated_base,
                vram_budget_gb=budget,
            )
            # REQ-2 AC7: grow incrementally rather than jumping to VRAM ceiling
            new_n_ctx = derived["n_ctx"]
            if direction == "grow" and current_n_ctx > 0:
                max_grow = max(int(current_n_ctx * 1.35), current_n_ctx + 4096)
                if new_n_ctx > max_grow:
                    logger.info(f"[LocalModelManager] grow capped {new_n_ctx}->{max_grow} (incremental)")
                    new_n_ctx = max_grow
            corrected = dict(self._current_params)
            corrected["n_ctx"] = new_n_ctx
            corrected["n_batch"] = derived["n_batch"]
            corrected["n_gpu_layers"] = -1
            self._config_cache.put(
                self._current_model_path,
                self._current_model_meta,
                hw,
                corrected,
                measured_tps=avg_tps,
            )
            logger.info(
                f"[LocalModelManager] TPS correction ({direction}): "
                f"measured {avg_tps:.1f} tok/s (target {target:.0f}) → "
                f"next-load n_ctx={corrected['n_ctx']}"
            )
        except Exception as exc:
            logger.warning(
                f"[LocalModelManager] failed to write TPS correction: {exc}"
            )

    # ──────────────────────────────────────────────────────────────────
    async def load_model(
        self,
        model_path: str,
        profile: str = "balanced",
        custom_params: Dict[str, Any] = None,
        purpose: str = "chat",
        progress_cb=None,  # async callable(event: dict) — optional progress hook
        crash_cb=None,  # async callable() — called if subprocess dies after load
        with_projector: bool = True,
        projector_path: Optional[str] = None,
    ) -> bool:
        """
        Stop existing subprocess (if any), spawn new llama-cpp-python server.
        Streams incremental load progress via progress_cb if provided.
        Returns True when /health responds 200.

        T3.3: Branches on resolve_device_policy(purpose). CPU purposes
        (embedding, rerank) skip GPU pre-flight and load on CPU.

        T3.1: GPU-only degradation ladder — if VRAM is tight, shrink n_ctx
        first (step 1), then n_batch (step 2). Never CPU offload.

        with_projector (REQ-4 AC1/AC2): when the base model has a matching
        vision projector, attach it with --mmproj by DEFAULT (True). Pass
        False to opt out and load text-only even though a projector exists.
        Absent from any caller written before this parameter existed —
        every such call keeps the new default (attach), so nothing already
        wired to load_model() changes behavior (CT-5).

        projector_path: use THIS projector file instead of the scan's match.
        The registry matches projectors by stem across directories, so a
        model mirrored on the D: SSD can otherwise load a C: HDD projector.

        [10.6] Held under _load_lock — concurrent calls return False immediately.
        [10.5] Pre-flight resource check before spawning subprocess.
        [10.7] Starts watchdog task after successful load.
        """
        if progress_cb is not None:
            progress_cb = _rising_progress(progress_cb)
        # ── Kill any orphaned llama-server processes before starting ──
        # Off the event loop: taskkill/tasklist are blocking subprocess calls
        # and must not stall WS heartbeats (frontend freeze, session 279).
        await asyncio.to_thread(kill_orphan_servers)

        # [10.6] Concurrent load guard
        lock = self._get_load_lock()
        if lock.locked():
            logger.warning(
                "[LocalModelManager] Load already in progress — rejecting concurrent request"
            )
            if progress_cb:
                try:
                    await progress_cb(
                        {
                            "phase": "error",
                            "pct": 0,
                            "msg": "Load already in progress — wait for current load to complete",
                        }
                    )
                except Exception:
                    pass
            return False

        async with lock:
            self._stop_watchdog()  # cancel any existing watchdog
            await self.unload_model()
            self._invalidate_hw_cache()  # VRAM state will change during load

            # Parse metadata early: the profile recommender, the deriver and
            # the pre-flight check all need the model's real shape.
            # Off the event loop: reads the GGUF header from disk — seconds on
            # a busy HDD, and WS heartbeats must keep flowing during load.
            model_meta = await asyncio.to_thread(
                self.parse_gguf_metadata, Path(model_path)
            )
            if model_meta.get("architecture") == "dflash":
                # A DSpark drafter only predicts tokens for its base model;
                # alone it is no model (the server fails: unknown arch 'dflash').
                logger.error(
                    f"[LocalModelManager] {Path(model_path).name} is a DSpark drafter, "
                    f"not a model - load its base model; the drafter loads with it."
                )
                return False
            if progress_cb:
                try:
                    await progress_cb({"phase": "metadata", "pct": 5, "msg": f"Reading metadata: {Path(model_path).name}"})
                except Exception:
                    pass
            try:
                file_size_gb = Path(model_path).stat().st_size / (1024 ** 3)
            except OSError:
                file_size_gb = 0.0

            # REQ-4 AC1/AC2: resolve the matching projector, if any, BEFORE
            # sizing anything else — the deriver and pre-flight both need to
            # reserve its footprint when it will be attached. Looked up
            # unconditionally (even when the caller opted out) purely for the
            # opt-out log line below; it costs a directory walk, not a second
            # metadata parse (_find_projector_for_model reuses scan_models's
            # own mtime-cached parsing).
            # Off the event loop: walks the models directory (HDD I/O while the
            # disk is busy with the load stalls WS heartbeats).
            if projector_path:
                mmproj_path = str(projector_path)
                try:
                    mmproj_size_gb = Path(mmproj_path).stat().st_size / (1024 ** 3)
                except OSError:
                    mmproj_size_gb = 0.0
            else:
                mmproj_path, mmproj_size_gb = await asyncio.to_thread(
                    self._find_projector_for_model, model_path
                )
            attach_projector = bool(with_projector) and bool(mmproj_path)
            # DSpark drafter paired by scan_models (speculative decoding). An
            # MTP model already drafts with its own heads (--spec-type draft-mtp).
            draft_path, draft_size_gb = await asyncio.to_thread(
                self._find_drafter_for_model, model_path
            )
            attach_draft = bool(draft_path) and "mtp" not in Path(model_path).name.lower()
            # Experts in RAM (decided below, once the profile and VRAM are known) turn the drafter off: the CPU
            # must verify every drafted token, and each token routes to its own experts. Measured 2026-12-06
            # (Inkling 2 Mini + DSpark): 22.6 tok/s without the drafter, 15.5 with it (accepted 154/303).
            if mmproj_path and not with_projector:
                logger.info(
                    f"[LocalModelManager] vision projector available for "
                    f"{Path(model_path).name} ({mmproj_size_gb:.2f}GB) but "
                    f"caller opted out (with_projector=False); loading text-only."
                )

            # AUTO PROFILE (REQ-1). "balanced" is the frontend's default for
            # every model, so every model got a 32k/q8_0 config regardless of
            # whether the card could hold it or the model was trained for it.
            # Let the recommender choose off the model's real shape and the
            # free VRAM; an explicit non-default profile from the user still
            # wins untouched.
            if profile in ("auto", "balanced") and not custom_params:
                # recommend_profile() probes hardware (nvidia-smi) — off-loop.
                recommended = await asyncio.to_thread(
                    self.recommend_profile,
                    model_meta, file_size_gb, purpose=purpose,
                )
                if recommended != profile:
                    logger.info(
                        f"[LocalModelManager] auto profile: {profile} -> "
                        f"{recommended} for {Path(model_path).name}"
                    )
                profile = recommended

            # Resolve requested profile; may fall back if the fork isn't
            # installed and the profile demands it.
            params = self.get_profile_params(profile, custom_params or {})
            # Track meta for ConfigCache corrections (REQ-5). Only used by
            # record_tps after a successful load; harmless if load fails.
            self._current_model_meta = model_meta
            self._current_purpose = purpose

            # REQ-5: consult ConfigCache for a known-good starting config. A
            # previous run's TPS correction (record_tps) lands here and is used
            # as the starting point for THIS load — never the running one.
            config_source = "profile"
            # The hardware probe shells out to nvidia-smi, which can block for
            # tens of seconds while the GPU driver is busy (measured >10s during
            # a model load; retry ladder is 20s+30s). The cache was just
            # invalidated above, so this call COLD-probes on the event loop and
            # froze WS heartbeats — the frontend dropdown + orb stall. Run it
            # off the loop and reuse the result for the deriver below.
            hw_info = await asyncio.to_thread(self.get_hardware_info)
            # Expert offload for every GPU profile (2026-12-06, owner: profiles must serve any engine/model).
            # An MoE whose file does not fit the free VRAM keeps its experts in RAM, and _moe_offload_args
            # puts back on the GPU as many as fit. Without this only the custom profile could load one.
            _free_gb = float(hw_info.get("vram_free_gb") or 0.0)
            if (
                model_meta.get("is_moe") and not params.get("cpu_moe")
                and params.get("n_gpu_layers", -1) == -1 and _free_gb > 0
                and file_size_gb * 1.05 > _free_gb * 0.92
            ):
                params["cpu_moe"] = True
                logger.info(
                    f"[LocalModelManager] {Path(model_path).name}: MoE {file_size_gb:.1f} GB > "
                    f"{_free_gb:.1f} GB free VRAM - experts to RAM, best experts back on the GPU (profile {profile})"
                )
            if params.get("cpu_moe") and attach_draft:
                logger.info(f"[LocalModelManager] DSpark drafter not attached: experts run in RAM ({Path(model_path).name})")
                attach_draft = False
            try:
                cached = self._config_cache.get(
                    model_path, model_meta, hw_info
                )
                if cached is not None:
                    params["n_ctx"] = cached.config.get("n_ctx", params["n_ctx"])
                    params["n_batch"] = cached.config.get("n_batch", params["n_batch"])
                    config_source = "cache"
                    logger.info(
                        f"[LocalModelManager] using cached config "
                        f"(n_ctx={params['n_ctx']}, measured_tps="
                        f"{cached.measured_tps}) as known-good start"
                    )
                elif not custom_params and not params.get("cpu_moe"):
                    # (Experts in RAM: the deriver sizes context against the WHOLE file on the GPU; the expert
                    # plan in _moe_offload_args sizes against the real split instead, so it is skipped.)
                    # REQ-1: no known-good cache and no user override → DERIVE the
                    # optimal config from model + hardware. This is the primary
                    # path; PROFILES supply the KV type and kernel flags, the
                    # deriver supplies the context that actually fits.
                    #
                    # Previously gated on `profile == "balanced"`, so the moment
                    # a model was auto-assigned any other profile the deriver
                    # was skipped and the profile's flat n_ctx literal was used
                    # unchecked against VRAM.
                    try:
                        # Reuse the off-loop probe from above (still warm in the
                        # 60s cache anyway); never re-probe on the event loop.
                        hw = hw_info
                        # REQ-4 AC3: reserve the projector's own footprint out
                        # of the budget handed to the deriver, so the FIRST
                        # context it proposes already leaves room for --mmproj
                        # instead of relying on the degradation ladder to
                        # discover that at pre-flight time.
                        _mmproj_reserve = (
                            mmproj_size_gb * 1.05 if attach_projector else 0.0
                        )
                        # REQ-13: ledger-aware budget
                        # Both helpers re-probe hardware (nvidia-smi) — off-loop.
                        try:
                            ledger_budget = await asyncio.to_thread(
                                self._vram_ledger_budget, hw
                            )
                        except Exception:
                            ledger_budget = hw.get("vram_free_gb", 0.0) * 0.92
                        derived = await asyncio.to_thread(
                            self.derive_config,
                            model_meta,
                            vram_budget_gb=max(0.0, ledger_budget - _mmproj_reserve),
                            file_size_gb=file_size_gb,
                            kv_cache_type=params.get("cache_type_k", "q8_0"),
                            # THE PROFILE (or the UI value that filled params)
                            # OWNS n_ctx. No load path may change it.
                            # (2026-09-27) Two earlier versions of this line both
                            # OVERRODE it: first TOOL_CTX_CAP as a ceiling (a
                            # flat 16384 that throttled the whole agent, because
                            # DER budgets every turn from the SMALLER of the two
                            # role windows), then a VRAM-derived value. Both were
                            # wrong for the same reason, and agent_kernel.py:1863
                            # settles it: ResolvedWindow treats the ACTUALLY
                            # LOADED n_ctx as "authoritative", outranking the
                            # profile table. So whatever this line picks becomes
                            # the context window of the entire agent, silently.
                            # The user sets the window with the profile. The
                            # deriver may size n_batch and n_gpu_layers, and may
                            # REPORT that the window will not fit, but it does
                            # not get to pick the window.
                            max_ctx=int(params.get("n_ctx") or MAX_CTX),

                        )
                        # The deriver may only NARROW a profile's context, never
                        # widen it past what the profile (and its KV type) was
                        # written for.
                        # The profile's value, VERBATIM - the same for tool and
                        # chat duty. See the max_ctx note above: because the
                        # loaded value is authoritative downstream, this line IS
                        # the context window of the whole agent. MIN_CTX is only
                        # a floor for a profile that specifies nothing at all.
                        params["n_ctx"] = int(params.get("n_ctx") or MIN_CTX)
                        params["n_batch"] = derived["n_batch"]
                        params["n_gpu_layers"] = derived["n_gpu_layers"]
                        config_source = "profile"
                        logger.info(
                            f"[LocalModelManager] n_ctx comes from the profile "
                            f"(authoritative, NOT derived); the deriver sized "
                            f"only batch/layers: "
                            f"profile={profile} n_ctx={params['n_ctx']} "
                            f"(native {model_meta.get('context_length')}), "
                            f"n_batch={params['n_batch']}, "
                            f"est_vram={derived['vram_est_gb']:.1f}GB, "
                            f"exp_tps={derived['expected_tps']:.1f}"
                        )
                        if progress_cb:
                            try:
                                await progress_cb({"phase": "derived", "pct": 10, "msg": "Sizing the load for this card"})
                            except Exception:
                                pass
                    except Exception as exc:
                        logger.warning(
                            f"[LocalModelManager] derivation failed, using profile: {exc}"
                        )
            except Exception as exc:
                logger.debug(f"[LocalModelManager] cache consult skipped: {exc}")

            # T6.1: log the resolved load config with its source for observability.
            logger.info(
                f"[LocalModelManager] load config source={config_source} "
                f"purpose={purpose} n_ctx={params.get('n_ctx')} "
                f"n_gpu_layers={params.get('n_gpu_layers')} "
                f"n_batch={params.get('n_batch')}"
            )

            # [10.5] Pre-flight resource check — fail fast before spawning,
            # with the GPU-only ctx/batch degradation ladder (T3.1). Wrapped
            # in a closure so it can be run TWICE: once reserving the
            # projector's VRAM (if attaching), and — per REQ-4's edge case
            # ("projector present but VRAM insufficient WITH it -> offer the
            # text-only load rather than failing outright") — a second time
            # without it, only if the first attempt fails.
            def _preflight_with_ladder(
                reserve_mmproj_gb: float,
            ) -> Tuple[Optional[str], Dict[str, Any]]:
                trial_params = dict(params)
                err = self._preflight_resource_check(
                    model_path, trial_params, model_meta, purpose=purpose,
                    mmproj_size_gb=reserve_mmproj_gb,
                )
                if err:
                    policy = resolve_device_policy(purpose)
                    if policy.device == "gpu" and policy.ladder:
                        degraded_params = self._degrade_config(
                            trial_params, model_meta, purpose=purpose,
                            mmproj_size_gb=reserve_mmproj_gb,
                        )
                        if degraded_params is not None:
                            retry_error = self._preflight_resource_check(
                                model_path, degraded_params, model_meta,
                                purpose=purpose, mmproj_size_gb=reserve_mmproj_gb,
                            )
                            if retry_error is None:
                                logger.info(
                                    f"[LocalModelManager] Degradation succeeded: "
                                    f"n_ctx={degraded_params.get('n_ctx')} "
                                    f"n_batch={degraded_params.get('n_batch')}"
                                )
                                return None, degraded_params
                            logger.warning(
                                f"[LocalModelManager] Degradation failed: {retry_error}"
                            )
                            return retry_error, trial_params
                return err, trial_params

            # _preflight_with_ladder is a sync closure that runs the resource
            # check (nvidia-smi) and the degradation ladder (which re-probes
            # hardware). Off-loop: it can shell out several times in a row.
            def _reserve_gb() -> float:
                return ((mmproj_size_gb if attach_projector else 0.0)
                        + (self.draft_reserve_gb(draft_size_gb, params.get("n_ctx"))
                           if attach_draft else 0.0))

            # The drafter only adds speed: it loads only when it fits at the
            # FULL config. Live 2026-10-03 (UI load of LFM2.5-2.6B): its
            # reserve sent the ladder from n_ctx 32768 to 8192 - a speed-up
            # must never cost the context. It is dropped before any cut.
            if attach_draft:
                _draft_err = await asyncio.to_thread(
                    self._preflight_resource_check, model_path, dict(params), model_meta,
                    purpose=purpose, mmproj_size_gb=_reserve_gb(),
                )
                if _draft_err:
                    logger.warning(
                        f"[LocalModelManager] DSpark drafter for {Path(model_path).name} "
                        f"does not fit at n_ctx={params.get('n_ctx')} ({_draft_err}); "
                        f"loading without it."
                    )
                    attach_draft = False

            preflight_error, params = await asyncio.to_thread(
                _preflight_with_ladder, _reserve_gb(),
            )

            if preflight_error and attach_projector:
                # Edge case (REQ-4): the projector doesn't fit — degrade to
                # text-only rather than failing the load outright. The user
                # still gets a working brain; they just don't get vision from
                # it (VL fallback / a tool call can still serve vision).
                logger.warning(
                    f"[LocalModelManager] vision projector for "
                    f"{Path(model_path).name} does not fit ({preflight_error}); "
                    f"retrying text-only."
                )
                attach_projector = False
                preflight_error, params = await asyncio.to_thread(
                    _preflight_with_ladder, 0.0
                )

            if preflight_error:
                logger.error(
                    f"[LocalModelManager] Pre-flight failed: {preflight_error}"
                )
                if progress_cb:
                    try:
                        await progress_cb(
                            {"phase": "error", "pct": 0, "msg": preflight_error}
                        )
                    except Exception:
                        pass
                return False
            if progress_cb:
                try:
                    await progress_cb({"phase": "preflight", "pct": 18, "msg": (
                        f"VRAM check passed - {params.get('n_ctx')} ctx"
                        + (" + vision" if attach_projector else "")
                        + (" + DSpark draft" if attach_draft else "")
                        + " - starting server")})
                except Exception:
                    pass

            # Detect MTP-capable models; they require compiled llama-server
            is_mtp = (
                model_meta.get("is_mtp", False)
                or "mtp" in Path(model_path).name.lower()
            )
            force_server = params.get("force_subprocess", False) or is_mtp

            # REQ-4 AC1/AC4: --mmproj is a compiled-server flag (_build_server_cmd);
            # the in-process llama_cpp binding here has no wired vision chat
            # handler. Route a vision-attached load to the subprocess path,
            # same as the other force_server special cases below, so
            # `vision_loaded` is only ever set True when a server that
            # actually understands --mmproj is the one that comes up.
            if attach_projector:
                force_server = True
                logger.info(
                    f"[LocalModelManager] Vision projector will be attached for "
                    f"{Path(model_path).name}; routing to compiled llama-server."
                )
            # -md is a compiled-server flag too.
            if attach_draft:
                force_server = True

            if is_mtp and self._inprocess_enabled():
                logger.info(
                    f"[LocalModelManager] MTP model detected ({Path(model_path).name}); "
                    f"routing to compiled llama-server subprocess for speculative decoding."
                )

            # Bonsai-family low-bit models (Q1_0 / Q2_0 binary/ternary) use
            # non-standard quantization formats that the stock llama_cpp_python
            # binding cannot load. Detect them by architecture or naming and
            # route directly to the server (PrismML fork), bypassing in-process.
            _is_bonsai = False
            if not force_server:
                _name = Path(model_path).name.lower()
                if any(tag in _name for tag in ("q1_0", "q2_0", "bonsai")):
                    _is_bonsai = True
                elif model_meta.get("general.file_type", 0) in (1, 2, 3):
                    # GGUF file types 1-3 correspond to Q1_0 / Q2_0 etc.
                    _is_bonsai = True
            if _is_bonsai:
                force_server = True
                logger.info(
                    f"[LocalModelManager] Bonsai low-bit model detected "
                    f"({Path(model_path).name}); routing to PrismML server."
                )

            # ── In-process path (preferred, but NOT for MTP / Bonsai low-bit) ─
            inproc_ok = False
            if self._inprocess_enabled() and not force_server:
                self._current_profile = profile
                ok = await self._load_inprocess(
                    model_path, params, progress_cb=progress_cb
                )
                if ok:
                    filename = Path(model_path).name
                    self.save_model_settings(
                        filename,
                        {
                            "last_profile": profile,
                            "last_ctx": params.get("n_ctx", 8192),
                            "last_gpu_layers": params.get("n_gpu_layers", -1),
                        },
                    )
                    # REQ-13 AC1: register brain footprint in ledger
                    try:
                        est = self.estimate_vram_gb(model_meta, n_ctx=params.get("n_ctx", 8192), file_size_gb=file_size_gb, kv_bytes=1 if str(params.get("cache_type_k", "q8_0")).lower() in _ONE_BYTE_KV_TYPES else 2)
                        self._vram_ledger_register(str(model_path), est if est > 0 else file_size_gb * 1.05)
                    except Exception:
                        pass
                    self._invalidate_hw_cache()
                    return True
                # In-process failed — fall back to server subprocess (the
                # stock python binding may not support this model format, e.g.
                # Bonsai Q1_0 binary / Q2_0 ternary tensors).
                logger.warning(
                    f"[LocalModelManager] In-process load failed for "
                    f"{Path(model_path).name}; falling back to server."
                )

            # ── Subprocess path (MTP, Bonsai low-bit, vision, or in-process fallback) ─
            # Probe-based command construction (nvidia-smi) — off-loop.
            cmd = await asyncio.to_thread(
                self._build_server_cmd,
                model_path, params, is_mtp=is_mtp,
                mmproj_path=mmproj_path if attach_projector else None,
                purpose=purpose,
                draft_path=draft_path if attach_draft else None,
            )
            logger.info(f"[LocalModelManager] Starting llama-server: {' '.join(cmd)}")

            loop = asyncio.get_running_loop()

            with self._lock:
                try:
                    self._process = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        # DECODE DEFENSIVELY (session-364, verified live). With
                        # text=True and no encoding/errors, Python decodes the
                        # server's output with the LOCALE codec and raises on the
                        # first byte that is not valid in it. llama-server's
                        # `-lv 5` output is not guaranteed UTF-8 (measured: one
                        # 0xc4 byte), so the reader thread DIED with
                        #   "stdout reader exited: 'utf-8' codec can't decode
                        #    byte 0xc4 in position 130: invalid continuation byte"
                        # and then NOBODY DRAINED THE PIPE. The ~64 KB pipe
                        # buffer filled, llama-server blocked forever in a write
                        # syscall, and the model never finished loading:
                        #   * /v1/models returned 503 "Loading model" forever,
                        #   * the server showed ~0 CPU and NO GPU allocation,
                        #   * every DER turn that needed a model call wedged.
                        # errors="replace" makes a stray byte a U+FFFD instead of
                        # a dead reader. Same pattern scripts/start-backend.py already
                        # uses for its own streams.
                        encoding="utf-8",
                        errors="replace",
                        bufsize=1,  # line-buffered so we get progress lines as they arrive
                        # Set CWD to the server binary's parent so the Windows
                        # DLL loader finds CUDA runtime DLLs shipped alongside
                        # the server (e.g. PrismML's cublas64_12.dll, etc.).
                        cwd=str(Path(cmd[0]).parent),
                    )
                    self._current_model_path = model_path
                    self._current_profile = profile
                    self._current_params = (
                        params  # [10.9] track for hot-apply comparison
                    )
                except FileNotFoundError:
                    logger.error(
                        "[LocalModelManager] llama-cpp-python not installed or python not found"
                    )
                    return False

            # ── Background thread reads stdout and pushes parsed events to queue ──
            progress_queue: asyncio.Queue = asyncio.Queue()
            # Track last server error for failure reporting (e.g. unknown architecture)
            _last_server_error = {"msg": ""}

            # Layer count scales the per-layer progress stream. The server emits
            # one `load_tensors: layer N assigned` line per transformer block
            # plus one for the output layer, so the stream is block_count + 1
            # long. Missing metadata degrades to unscaled progress, not to none.
            _block_count = int(model_meta.get("block_count") or 0)
            _total_layers = _block_count + 1 if _block_count > 0 else None

            def _read_stdout() -> None:
                try:
                    proc = self._process
                    if proc is None or proc.stdout is None:
                        return
                    for raw_line in proc.stdout:
                        line = raw_line.rstrip()
                        if not line:
                            continue
                        if not _LLAMA_DEBUG_LINE.match(line):
                            logger.debug(f"[llama-server] {line}")
                        # Capture server errors for failure reporting (e.g. unknown architecture 'dflash')
                        low = line.lower()
                        # A line that starts with "error" is the server's own reason for exiting (e.g. the
                        # upstream build's 'error: invalid argument: --mmap', 2026-12-06), not a timeout.
                        if "error loading model" in low or "unknown model architecture" in low or "exiting due to model loading error" in low or low.startswith("error"):
                            _last_server_error["msg"] = line.strip()
                            # Also push an immediate error progress event so frontend doesn't stay at 15%
                            try:
                                loop.call_soon_threadsafe(
                                    progress_queue.put_nowait,
                                    {"phase": "error", "status": "error", "pct": 15, "msg": line.strip(), "error": line.strip()},
                                )
                            except Exception:
                                pass
                        event = self._parse_load_progress(
                            line, total_layers=_total_layers
                        )
                        if event:
                            # Accumulate MTP metrics in background thread
                            if event.get("phase") == "metrics":
                                mtype = event.get("type")
                                val = event.get("value", 0)
                                if mtype == "mtp_draft_tokens":
                                    self._mtp_draft_tokens_total += val
                                elif mtype == "mtp_accepted":
                                    self._mtp_accepted_total += val
                                    # Compute rolling acceptance rate
                                    total = self._mtp_draft_tokens_total
                                    if total > 0:
                                        rate = self._mtp_accepted_total / total
                                        self._mtp_acceptance_window.append(rate)
                                        if len(self._mtp_acceptance_window) > 20:
                                            self._mtp_acceptance_window.pop(0)
                                        logger.info(
                                            f"[LocalModelManager] MTP acceptance: "
                                            f"{self._mtp_accepted_total}/{total} = {rate:.1%} "
                                            f"(rolling {sum(self._mtp_acceptance_window) / len(self._mtp_acceptance_window):.1%})"
                                        )
                            else:
                                loop.call_soon_threadsafe(
                                    progress_queue.put_nowait, event
                                )
                except Exception as exc:
                    logger.debug(f"[LocalModelManager] stdout reader exited: {exc}")
                finally:
                    loop.call_soon_threadsafe(
                        progress_queue.put_nowait, None
                    )  # sentinel

            reader = threading.Thread(
                target=_read_stdout, daemon=True, name="llm-stdout-reader"
            )
            reader.start()

            # ── Async wait loop — drain progress queue + poll for server ready ──
            # Poll with exponential backoff: starts at 0.5 s, doubles each miss up
            # to 2 s. The pre-342 backoff (1→2→4→8 s cap) cost a FAST model up to
            # 8 s of "already ready but unpolled" dead time at the tail; the cap
            # still bounds request rate to 0.5 Hz worst case, which is nothing
            # next to a multi-GB load. MoE models (LFM2.5 8B) need extra time for
            # expert routing init; bump to 300s for them.
            # 300 s for EVERY model, not 180 for a non-MoE one (2026-10-16). The
            # 180 s non-MoE deadline is SHORTER than a cold load of d1 on this
            # machine: measured 2026-10-16, llama-server start 14:11:23 ->
            # 14:14:28 "Timed out waiting for server to start" (185 s: missed by
            # seconds) while the server was alive and still loading (it logged
            # "load_model: loading model ..." one second later, 14:14:29).
            # A miss is NOT harmless. `_classify_load_failure` returns "other"
            # for a timeout -> "marked unusable: not retrying" -> unload_model()
            # -> :8082 serves nothing -> EVERY Oracle consumer returns None for
            # the whole process lifetime. That is silent by design ("every Oracle
            # call returns a score or None", oracle.md S1), so a cold start
            # quietly disables the entire Oracle programme.
            # 300 s is the app's existing cold-boot allowance: the TTS worker's
            # startup timeout is also 300 s (backend/audio/tts.py).
            _deadline_secs = 300.0
            deadline = loop.time() + _deadline_secs
            ready = False
            last_pct = 0
            poll_interval = 0.5  # seconds; grows with backoff

            async with httpx.AsyncClient(timeout=2.0) as client:
                while loop.time() < deadline:
                    if not self.is_loaded():
                        break  # process died

                    # Drain any queued progress events before polling health
                    while True:
                        try:
                            event = progress_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                        if event is None:
                            break  # stdout EOF
                        if progress_cb and event.get("pct", 0) > last_pct:
                            last_pct = event["pct"]
                            try:
                                await progress_cb(event)
                            except Exception:
                                pass

                    # Poll health endpoint
                    for path in ("/health", "/v1/models"):
                        try:
                            r = await client.get(f"http://127.0.0.1:{self.PORT}{path}")
                            if r.status_code == 200:
                                ready = True
                                break
                        except Exception:
                            pass

                    if ready:
                        break
                    await asyncio.sleep(poll_interval)
                    # Exponential backoff: 0.5 s → 1 s → 2 s (cap) per missed poll
                    poll_interval = min(poll_interval * 2, 2.0)

            if ready:
                # The subprocess path had no terminal event, so a load that
                # succeeded still reported 98% to the UI. The server answering
                # its health endpoint IS the load completing, so this is where
                # 100% belongs — mirroring the in-process path, which emits
                # {"phase": "ready", "pct": 100} on exactly this condition.
                if progress_cb:
                    try:
                        await progress_cb(
                            {"phase": "ready", "pct": 100, "msg": "Model ready"}
                        )
                    except Exception:
                        pass
                filename = Path(model_path).name
                self.save_model_settings(
                    filename,
                    {
                        "last_profile": profile,
                        "last_ctx": params.get("n_ctx", 8192),
                        "last_gpu_layers": params.get("n_gpu_layers", -1),
                    },
                )
                # REQ-4 AC4: truthful only here — the server that just came up
                # actually got --mmproj on its argv (or didn't).
                self._current_vision_loaded = attach_projector
                self._current_draft_loaded = attach_draft
                # REQ-13 AC1: register brain footprint. SINGLE-RESIDENT: release
                # the previous brain's ledger claim BEFORE registering the new one,
                # so a model switch swaps (1.2 vision + old) -> (1.2 vision + new)
                # instead of leaking the old claim and over-committing the card.
                try:
                    _prev_brain = None
                    for _k in list(self._vram_ledger.keys()):
                        if _k != "vision":
                            _prev_brain = _k
                            break
                    if _prev_brain and _prev_brain != str(model_path):
                        self._vram_ledger_release(_prev_brain)
                    est = self.estimate_vram_gb(model_meta, n_ctx=params.get("n_ctx", 8192), file_size_gb=file_size_gb, kv_bytes=1 if str(params.get("cache_type_k", "q8_0")).lower() in _ONE_BYTE_KV_TYPES else 2)
                    self._vram_ledger_register(str(model_path), est if est > 0 else file_size_gb * 1.05)
                except Exception:
                    pass
                self._invalidate_hw_cache()  # refresh VRAM after model occupies GPU
                # [10.7] Start watchdog — detects subprocess death after load
                self._watchdog_task = asyncio.ensure_future(
                    self._run_watchdog(crash_cb=crash_cb)
                )
                logger.info(
                    f"[LocalModelManager] Model ready at {self.ENDPOINT} "
                    f"(vision_loaded={attach_projector})"
                )
                # REQ-12: clear prior failure marks on success (successful config is what stays)
                try:
                    self._failure_counts.pop(str(model_path), None)
                except Exception:
                    pass
            else:
                # Use captured server error if available (e.g. unknown architecture 'dflash')
                _captured = _last_server_error.get("msg", "") if "_last_server_error" in locals() else ""
                _proc = self._process
                _rc = _proc.poll() if _proc is not None else None
                if _captured:
                    err_msg = _captured
                elif _rc is not None:
                    err_msg = f"llama-server exited with code {_rc} before it was ready"
                else:
                    err_msg = (
                        f"Timed out waiting for server to start "
                        f"({int(_deadline_secs)}s)"
                    )
                logger.error(f"[LocalModelManager] {err_msg}")
                # Also push a final error progress event so frontend doesn't stay at 15% if the earlier 15% error was missed
                if progress_cb:
                    try:
                        await progress_cb({"phase": "error", "status": "error", "pct": 15, "msg": err_msg, "error": err_msg})
                    except Exception:
                        pass
                # REQ-12 AC1/AC4: classify and record failure before retry logic
                try:
                    fclass = self._classify_load_failure(err_msg)
                    # Re-probes hardware for the failure ledger — off-loop. This
                    # runs on the error path, when the user is waiting on the UI.
                    await asyncio.to_thread(
                        self._record_load_failure, model_path,
                        params.get("n_ctx", MIN_CTX), fclass, err_msg,
                    )
                    # Surface failure class in log/readout (AC5); bound at 3 already in _record_load_failure
                    if fclass == "vram_exhaustion":
                        cnt = self._failure_counts.get(str(model_path), 0)
                        if cnt >= 3:
                            logger.error(f"[LocalModelManager] load failed 3x OOM for {Path(model_path).name}: giving up, surface to user")
                    elif fclass == "other":
                        logger.error(f"[LocalModelManager] model {Path(model_path).name} marked unusable ({fclass}): not retrying")
                except Exception as exc:
                    logger.debug(f"[LocalModelManager] failure classification failed: {exc}")
                await self.unload_model()
            return ready

    def _degrade_config(
        self,
        params: Dict[str, Any],
        model_meta: Dict[str, Any],
        purpose: str = "chat",
        mmproj_size_gb: float = 0.0,
    ) -> Optional[Dict[str, Any]]:
        """
        T3.1: Degradation ladder for GPU-only models.

        When VRAM is tight, shrink n_ctx first (step 1 of ladder),
        then n_batch (step 2). Never CPU offload — n_gpu_layers stays -1.

        Uses derive_config() to binary-search the largest n_ctx that fits
        in the GPU VRAM budget. If even MIN_CTX doesn't fit, returns a
        last-resort config with MIN_CTX and n_batch=256.

        Args:
            params: Original inference params (n_ctx, n_gpu_layers, n_batch).
            model_meta: Parsed GGUF metadata.
            purpose: Model purpose ("chat", "tool", "embedding", "rerank").
            mmproj_size_gb: REQ-4 AC3 — reserve the vision projector's own
                footprint out of the VRAM budget before deriving n_ctx, so a
                degraded config still leaves room for --mmproj. 0.0 (default)
                when no projector is being attached.

        Returns:
            Degraded params dict, or None if degradation is not applicable
            (e.g. CPU purpose or no VRAM budget).
        """
        policy = resolve_device_policy(purpose)
        if policy.device != "gpu" or not policy.ladder:
            return None

        hw = self.get_hardware_info()
        # REQ-13: ledger-aware budget
        try:
            vram_budget = self._vram_ledger_budget(hw)
        except Exception:
            vram_budget = hw.get("vram_free_gb", 0.0) * 0.92
        if mmproj_size_gb > 0:
            vram_budget = max(0.0, vram_budget - mmproj_size_gb * 1.05)

        if vram_budget <= 0:
            return None

        # Use derive_config to find the largest n_ctx that fits in VRAM
        config = self.derive_config(
            model_meta,
            target_tps=policy.throughput_target or TARGET_TPS,
            base_tps=None,
            vram_budget_gb=vram_budget,
        )

        # Build degraded params — D-2: n_gpu_layers ALWAYS -1
        degraded = dict(params)
        degraded["n_ctx"] = config["n_ctx"]
        degraded["n_gpu_layers"] = -1
        degraded["n_batch"] = config["n_batch"]

        # T6.1: log the degradation step with its reason (VRAM tight → ctx→batch).
        logger.info(
            f"[LocalModelManager] degradation (reason=VRAM tight, GPU-only ladder): "
            f"n_ctx {params.get('n_ctx')} -> {degraded['n_ctx']}, "
            f"n_batch {params.get('n_batch')} -> {degraded['n_batch']}, "
            f"n_gpu_layers stays -1"
        )

        return degraded

    async def unload_model(self) -> bool:
        # Kill any orphaned llama-server processes to free VRAM.
        # Off the event loop: taskkill/tasklist are blocking subprocess calls
        # and must not stall WS heartbeats (frontend freeze, session 279).
        await asyncio.to_thread(kill_orphan_servers)

        # [10.7] Cancel watchdog before stopping subprocess
        self._stop_watchdog()
        self._stop_progress_heartbeat()

        # ── In-process path: drop the Llama instance and let GC free VRAM ──
        if self._llm is not None:
            _prev_path = self._current_model_path
            with self._inference_lock:
                self._llm = None
            # gc.collect() over a freed multi-GB model can hold the GIL for
            # hundreds of ms — run it off the event loop.
            await asyncio.to_thread(gc.collect)
            with self._lock:
                self._current_model_path = None
                self._current_params = {}
                self._current_vision_loaded = False
                self._current_draft_loaded = False
            # REQ-13 AC4: release ledger entry
            if _prev_path:
                self._vram_ledger_release(str(_prev_path))
            self._invalidate_hw_cache()
            logger.info("[LocalModelManager] In-process model unloaded")
            return True

        # ── Legacy subprocess path ─────────────────────────────────────────
        # Detach the process under the lock, then terminate/wait OFF the
        # event loop: wait(timeout=5) is a blocking call and used to freeze
        # WS ping/pong (frontend dropdown + orb freeze) for up to 5s.
        with self._lock:
            proc = self._process
            if proc is None:
                return True
            self._process = None
            _prev = self._current_model_path
            self._current_model_path = None
            self._current_params = {}  # [10.9] reset param tracking
            self._current_vision_loaded = False
            self._current_draft_loaded = False

        def _terminate_server() -> None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            except Exception as e:
                logger.warning(f"[LocalModelManager] Error stopping subprocess: {e}")

        await asyncio.to_thread(_terminate_server)
        if _prev:
            self._vram_ledger_release(str(_prev))
        self._invalidate_hw_cache()
        logger.info("[LocalModelManager] Model unloaded")
        return True

    async def health_check(self) -> bool:
        # In-process: simply check the Llama instance exists. Subprocess:
        # probe HTTP endpoints as before.
        if self._llm is not None:
            return True
        for path in ("/health", "/v1/models"):
            try:
                async with httpx.AsyncClient(timeout=2.0) as client:
                    r = await client.get(f"http://127.0.0.1:{self.PORT}{path}")
                    if r.status_code == 200:
                        return True
            except Exception:
                pass
        return False

    def is_loaded(self) -> bool:
        # In-process wins: if a Llama instance is held we're loaded.
        if self._llm is not None:
            return True
        with self._lock:
            return self._process is not None and self._process.poll() is None

    def get_status(self) -> Dict[str, Any]:
        loaded = self.is_loaded()
        inprocess = self._llm is not None
        return {
            "loaded": loaded,
            "model_path": self._current_model_path if loaded else None,
            "profile": self._current_profile if loaded else None,
            # REQ-3 AC1 / CT-L7: expose the REAL configured context of the
            # loaded model — the authoritative source for context-window
            # resolution (overrides any table entry).
            "n_ctx": self._current_params.get("n_ctx") if loaded else None,
            "purpose": self._current_purpose if loaded else None,
            # Endpoint is only meaningful when we're running the subprocess
            # HTTP server; in-process has no URL.
            "endpoint": None if inprocess else (self.ENDPOINT if loaded else None),
            "pid": None
            if inprocess
            else (self._process.pid if loaded and self._process else None),
            "inprocess": inprocess,
            # REQ-4 AC4: truthful only when --mmproj was actually passed to
            # the running server for THIS load — never derived from a
            # sibling projector file merely existing on disk.
            "vision_loaded": self._current_vision_loaded if loaded else False,
            "draft_loaded": self._current_draft_loaded if loaded else False,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # Subprocess command builder
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _find_llama_server_binary() -> Optional[str]:
        """
        Locate ik_llama.cpp's llama-server binary.
        Priority: IK_LLAMA_SERVER env var → PATH → common install locations.
        Returns full path string, or None if not found.
        """
        import shutil

        # 1. Explicit override
        env_path = os.environ.get("IK_LLAMA_SERVER")
        if env_path and Path(env_path).is_file():
            return env_path
        # 1b. Tauri-bundled binary (the widget ships llama-server via
        # externalBin). Resolved next to the running backend executable so
        # the vision model / legacy subprocess path work out-of-the-box.
        try:
            from backend.binaries import find_binary as _find_bundled

            bundled = _find_bundled("llama-server", env_var="IRIS_LLAMA_SERVER")
            if bundled and Path(bundled).is_file():
                return bundled
        except Exception:
            pass
        # 2. PATH lookup
        found = shutil.which("llama-server")
        if found:
            return found
        # 3. Common install locations — platform-aware
        if sys.platform == "win32":
            candidates = [
                # PrismML fork — supports Bonsai Q1_0 (1-bit) and Q2_0
                # (ternary) on CUDA. Preferred for all Bonsai-family models.
                IRISVOICE_ROOT
                / "llama.cpp-prismml"
                / "bin"
                / "llama-server.exe",
                Path.home() / "ik_llama.cpp" / "build" / "bin" / "llama-server.exe",
                Path.home() / "llama.cpp" / "build" / "bin" / "llama-server.exe",
                IRISVOICE_ROOT
                / "llama.cpp"
                / "build"
                / "bin"
                / "Release"
                / "llama-server.exe",
                IRISVOICE_ROOT / "llama.cpp" / "build" / "bin" / "llama-server.exe",
                Path("C:/tools/llama-server.exe"),
                Path("C:/llama/llama-server.exe"),
            ]
        else:
            # Linux / macOS
            candidates = [
                Path.home() / "ik_llama.cpp" / "build" / "bin" / "llama-server",
                Path.home() / "llama.cpp" / "build" / "bin" / "llama-server",
                IRISVOICE_ROOT / "llama.cpp" / "build" / "bin" / "llama-server",
                Path("/usr/local/bin/llama-server"),
                Path("/usr/bin/llama-server"),
                Path("/opt/llama/bin/llama-server"),
            ]
        for c in candidates:
            if c.is_file():
                return str(c)
        return None

    def _select_server_binary(self, model_path: str) -> Optional[str]:
        """The llama-server build for this model (one seam; tests stub it).

        The upstream ggml-org build runs every model whose architecture it knows; the PrismML build (LM Studio
        engine 2.67.0) is the fallback. Measured 2026-12-06, LFM3-1.7B Q8_0 on the RTX 3070: upstream loads in
        2.6 s vs 8.9 s, reads 7,428 vs 2,005 tok/s, writes 152 vs 139 tok/s; Inkling 2 ('inkling2_loop') runs
        only on upstream. The Bonsai Q2_0 file that once kept PrismML first loads on neither build."""
        primary = self._find_llama_server_binary()
        upstream = _find_upstream_llama_server()
        if not upstream or not primary or Path(upstream) == Path(primary):
            return upstream or primary
        try:
            arch = self.parse_gguf_metadata(Path(model_path)).get("architecture")
        except Exception as exc:  # noqa: BLE001 - an unreadable header: upstream, the load reports a real error
            logger.warning(f"[LocalModelManager] engine choice: GGUF header unreadable for {model_path}: {exc}")
            return upstream
        if not isinstance(arch, str) or not arch or _server_knows_arch(upstream, arch):
            return upstream
        if _server_knows_arch(primary, arch):
            logger.info(f"[LocalModelManager] engine choice: arch {arch!r} -> PrismML llama-server {primary}")
            return primary
        logger.warning(f"[LocalModelManager] engine choice: no installed llama-server knows arch {arch!r}")
        return upstream

    @staticmethod
    def _find_llama_python() -> str:
        """
        Find the best Python interpreter for running llama_cpp.server.
        Prefers one with CUDA support; falls back to sys.executable.

        Logic:
          1. Check sys.executable (current interpreter) for CUDA support
          2. Check IRIS_LLAMA_PYTHON env var override
          3. Try py -3.12 (Python 3.12 has pre-built CUDA wheels)
          4. Fall back to sys.executable regardless
        """

        def _has_cuda(python_exe: str) -> bool:
            try:
                result = subprocess.run(
                    [
                        python_exe,
                        "-c",
                        "import llama_cpp; exit(0 if llama_cpp.llama_supports_gpu_offload() else 1)",
                    ],
                    capture_output=True,
                    timeout=10,
                )
                return result.returncode == 0
            except Exception:
                return False

        def _has_llama(python_exe: str) -> bool:
            try:
                result = subprocess.run(
                    [python_exe, "-c", "import llama_cpp"],
                    capture_output=True,
                    timeout=10,
                )
                return result.returncode == 0
            except Exception:
                return False

        # Env override
        env_py = os.environ.get("IRIS_LLAMA_PYTHON")
        if env_py and Path(env_py).is_file():
            return env_py

        # Check current interpreter first (fast path)
        if _has_cuda(sys.executable):
            return sys.executable

        # Try to find a Python 3.12 with CUDA/llama support
        import shutil

        if sys.platform == "win32":
            # Windows: use py launcher
            py_candidates: List[str] = []
            py_launcher = shutil.which("py")
            if py_launcher:
                try:
                    result = subprocess.run(
                        [
                            py_launcher,
                            "-3.12",
                            "-c",
                            "import sys; print(sys.executable)",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    if result.returncode == 0:
                        py_candidates.append(result.stdout.strip())
                except Exception:
                    pass
        else:
            # Linux/macOS: check versioned executables in PATH
            py_candidates = []
            for name in ("python3.12", "python3.11", "python3"):
                found_py = shutil.which(name)
                if found_py and found_py != sys.executable:
                    py_candidates.append(found_py)

        for py312 in py_candidates:
            if _has_cuda(py312):
                logger.info(f"[LocalModelManager] Using Python with CUDA: {py312}")
                return py312
            elif _has_llama(py312):
                logger.info(f"[LocalModelManager] Using Python (no CUDA): {py312}")
                return py312

        # Fall back to current interpreter even without CUDA
        return sys.executable

    def _dense_partly_on_cpu(self, model_path: str, n_gpu: Any) -> bool:
        """Some layers on the GPU and some in system RAM (-1 = all on the GPU, 0 = none)."""
        try:
            n = int(n_gpu)
            if n <= 0:
                return False
            meta = self.parse_gguf_metadata(Path(model_path))
            layers = int(meta.get(f"{meta.get('architecture')}.block_count") or meta.get("block_count") or 0)
            return 0 < n < layers
        except Exception as exc:  # noqa: BLE001 - unknown = the server default batch
            logger.info(f"[LocalModelManager] layer count of {model_path} unknown ({exc}); default read batch")
            return False

    def _moe_offload_args(self, model_path: str, params: Dict[str, Any]) -> List[str]:
        """llama-server args for 'MoE: experts in RAM'. Fills the free VRAM with experts (see _moe_cpu_layers)
        and keeps the rest in RAM with -ot; --cpu-moe (all in RAM) when nothing fits or a value is unknown."""
        path = Path(model_path)
        try:
            meta = self.parse_gguf_metadata(path)
            stats = _gguf_tensor_stats(path)
            free_mib = float(self.get_hardware_info().get("vram_free_gb") or 0.0) * 1024
        except Exception as exc:  # noqa: BLE001 - a failed plan keeps every expert in RAM, which always fits
            logger.warning(f"[LocalModelManager] MoE offload plan for {path.name} failed: {exc}; --cpu-moe")
            return ["--cpu-moe"]
        if not stats or not stats[2] or free_mib <= 0:
            return ["--cpu-moe"]
        expert_b, _n_params, per_layer = stats
        file_b = path.stat().st_size
        kv_bytes = 1 if str(params.get("cache_type_k", "f16")).lower() in _ONE_BYTE_KV_TYPES else 2
        n_ctx = params.get("n_ctx", 8192)
        kv_b = max(0.0, self.estimate_vram_gb(meta, n_ctx=n_ctx, file_size_gb=1.0, kv_bytes=kv_bytes) - 1.05) * 1024 ** 3
        ubatch = _partial_ubatch(params)
        exact = _kv_cache_mib(meta, int(n_ctx), ubatch, str(params.get("cache_type_k", "f16")))
        if exact is not None:
            kv_b = exact * 1024 ** 2
        compute_mib = _MOE_COMPUTE_MIB + _UBATCH_MIB_PER_TOKEN * max(0, ubatch - 256)
        budget = int(free_mib * 1024 ** 2 - (_MOE_MARGIN_MIB + compute_mib) * 1024 ** 2
                     - (file_b - expert_b) * 1.05 - kv_b)
        arch = meta.get("architecture")
        loop = None
        if arch and meta.get(f"{arch}.loop.count"):
            loop = (int(meta.get(f"{arch}.loop.start") or 0), int(meta.get(f"{arch}.loop.end") or 0),
                    int(meta.get(f"{arch}.loop.count") or 1))
        _want = _int_param(params, "moe_gpu_layers", 0, len(per_layer))
        if _want is not None:
            # The user's own count is taken as given (the custom profile does not size for you).
            budget = 1 << 62
        cpu = _moe_cpu_layers(per_layer, budget, loop, max_gpu=_want)
        logger.info(
            f"[LocalModelManager] MoE offload {path.name}: free {free_mib:.0f} MiB, "
            + (f"user count {_want}" if _want is not None else f"expert budget {max(budget, 0) / 1024 ** 2:.0f} MiB")
            + f" -> {len(per_layer) - len(cpu)}/{len(per_layer)} expert layers "
            f"on GPU, in RAM: {cpu}"
        )
        if len(cpu) == len(per_layer):
            return ["--cpu-moe"]
        args = ["--ubatch-size", str(ubatch)]
        if cpu:
            args += ["-ot", "blk\\.(" + "|".join(str(i) for i in cpu) + ")\\.ffn_.*_exps\\.=CPU"]
        return args

    def _build_server_cmd(
        self,
        model_path: str,
        params: Dict[str, Any],
        is_mtp: bool = False,
        mmproj_path: Optional[str] = None,
        purpose: str = "chat",
        draft_path: Optional[str] = None,
    ) -> List[str]:
        """
        Build the inference server command.

        draft_path: a DSpark drafter paired with this model (scan_models) ->
        ``-md <draft> --spec-type draft-dspark``, fully on the GPU.
        Prefers ik_llama.cpp's llama-server binary when available.
        Falls back to python -m llama_cpp.server (llama-cpp-python).

        ik_llama.cpp flags use hyphens and different names:
          --ctx-size instead of --n_ctx
          --batch-size instead of --n_batch
          --n-gpu-layers instead of --n_gpu_layers
          --threads instead of --n_threads

        mmproj_path (REQ-4 AC1/AC2): when set, ``--mmproj <path>`` is passed
        so the base model actually sees. ``None`` (default) reproduces the
        old text-only argv unchanged — the caller (``load_model``) is
        responsible for resolving whether a projector exists AND whether the
        caller opted in (default: yes).
        """
        llama_server = self._select_server_binary(str(model_path))
        if llama_server is None:
            # No server binary at all. Fail loud — never fall back to CPU.
            raise RuntimeError(
                "No llama-server binary found (expected "
                "llama.cpp-prismml/bin/llama-server)."
            )

        if llama_server:
            # ── ik_llama.cpp / compiled llama-server ───────────────────────
            logger.info(
                f"[LocalModelManager] Using compiled llama-server: {llama_server}"
            )
            cmd = [
                llama_server,
                "--model",
                str(model_path),
                "--port",
                str(self.PORT),
                "--host",
                "127.0.0.1",
                "--threads",
                str(_int_param(params, "n_threads", 1, 256) or (_moe_threads() if params.get("cpu_moe") else cpu_count())),
            ]
            # ── Concurrency bound (2026-09-27, owner instruction) ──────────
            # The app never set the slot count, so the server used its own
            # default: `-np` defaults to -1 (auto), and AUTO CHOSE 4 on this box
            # - measured in /props (`total_slots: 4`) with slots 0..3 all in use.
            # Four concurrent generations share ONE GPU and one KV budget, and
            # on an 8 GB card that thrashes. Measured consequence: a turn ran
            # 143 s with the generation counter frozen and `print_timing` never
            # appearing, while the model itself answered in about a second
            # (prompt eval 724 ms, eval 288 ms, ~140 tok/s).
            #
            # ONE slot serialises the work with NO artificial delay and shrinks
            # the KV footprint. Nothing chosen is given up: the old value was an
            # unset default, not a decision. IRIS_LOCAL_PARALLEL overrides it on
            # a card with room.
            try:
                _parallel = int(os.environ.get("IRIS_LOCAL_PARALLEL", "1"))
            except Exception:  # noqa: BLE001 — a bad value must not block a load
                _parallel = 1
            _parallel = _int_param(params, "parallel", 1, 16) or _parallel
            if _parallel > 0:
                cmd += ["--parallel", str(_parallel)]
                logger.info(
                    "[LocalModelManager] server slots bounded to %d "
                    "(IRIS_LOCAL_PARALLEL overrides; -np auto picked 4 here "
                    "and four concurrent generations thrash an 8GB card)",
                    _parallel,
                )
            # Verbosity 5 is what makes load progress observable. At the default
            # (3) the server prints no tensor or layer lines at all, so
            # _parse_load_progress matches nothing and the UI sees only the one
            # event emitted when the server starts listening — which is why a
            # load never appeared to reach 100%. Level 5 adds one
            # `load_tensors: layer N assigned to device ...` line per layer;
            # that per-layer stream is what drives a real progress bar.
            cmd += ["-lv", "5"]
            if mmproj_path:
                # REQ-4 AC1: attach the vision projector by default whenever
                # the base model has one and the caller did not opt out.
                # Decisions Locked 6: costs measured ~-35% generation
                # (64.5 -> 42.1 tok/s on gemma-4-E4B) and +1.2GB VRAM — the
                # cost is surfaced (plan_load/pre-flight), never hidden, but
                # the DEFAULT is still to attach.
                cmd += ["--mmproj", str(mmproj_path)]
                logger.info(
                    f"[LocalModelManager] Attaching vision projector: {mmproj_path}"
                )
            # REQ-11: purpose-aware device enforcement — delegate to resolve_device_policy
            # chat/tool stay GPU-only (fail loud without GPU); embedding/rerank may use CPU.
            policy = resolve_device_policy(purpose)
            if policy.device == "gpu":
                hw_for_gpu = self.get_hardware_info()
                if not hw_for_gpu.get("cuda_available"):
                    raise RuntimeError(
                        f"No supported GPU available for purpose '{purpose}': "
                        "local chat/tool models must run on GPU (n_gpu_layers=-1). "
                        "Install a CUDA build of llama-server or use a cloud provider."
                    )
                n_gpu = params.get("n_gpu_layers")
                if n_gpu is None or n_gpu == 0:
                    if n_gpu == 0:
                        logger.warning(
                            "[LocalModelManager] Rejecting CPU offload (n_gpu_layers=0) "
                            f"for purpose '{purpose}'; forcing full GPU offload."
                        )
                    n_gpu = -1
                cmd += ["--n-gpu-layers", str(n_gpu)]
            else:
                # CPU purpose — honor policy, permit 0
                n_gpu = params.get("n_gpu_layers")
                if n_gpu is None:
                    n_gpu = 0
                cmd += ["--n-gpu-layers", str(n_gpu)]
            # Mixture of experts: keep the expert weights in system RAM, the
            # shared layers on the GPU (llama-server --cpu-moe). Only from a
            # custom profile the user chose (owner 2026-12-06: "an option to
            # choose a custom profile"); never set by a built-in profile, so no
            # existing load changes. A dense model ignores the flag.
            if params.get("cpu_moe"):
                cmd += self._moe_offload_args(model_path, params)
            # Disable llama.cpp's own auto-fit search.
            #
            # b9591 defaults to `--fit on`, which probes device memory to adjust
            # any argument we left unset. We leave nothing meaningful unset —
            # derive_config already sized n_ctx / n_batch / n_gpu_layers against
            # measured free VRAM — so the search is redundant, and it fights our
            # numbers by silently overriding them.
            #
            # It is also slow to the point of looking like a hang: measured on
            # this box, LFM2.5-8B-A1B (MoE, 32 experts) sat in "fitting params to
            # device memory ..." for 12-36 MINUTES and never reached the serving
            # loop, while TwIL and Bonsai-27B converged in seconds. load_model's
            # deadline is 180 s, so every affected model would be reported as
            # "Server did not start within timeout" — a false failure on a model
            # that loads fine. llama.cpp's own log points at this: "for bugs
            # during this step try to reproduce them with -fit off".
            cmd += ["--fit", "off"]
            # Session-342 load-latency fix (measured 2026-09-19): llama.cpp's
            # default warmup is a throwaway forward pass whose ONLY effect is
            # to JIT-compile kernels before first use. On the pinned VL model
            # it consumed ~24 s of a 40.2 s load — 60% of the total — while
            # the first real inference pays that same cost anyway (~1-2 s,
            # amortised into the response the user is already waiting for).
            # Time-to-ready drops 40.2 s -> ~16 s. No memory, correctness, or
            # throughput change: the generated kernels are identical, just
            # compiled on first demand instead of before the server serves.
            # NOT added to the legacy llama_cpp.server path below — that
            # branch is CPU-bound and only kept for pre-flight protection.
            cmd += ["--no-warmup"]
            # The d1 Oracle/vision server: no host-RAM prompt cache. Oracle
            # prompts share ~4 tokens (lcp = 4), so the cache never paid, yet it
            # kept EVERY prompt (default 8192 MiB): after a 2026-10-13 eval run
            # 592 prompts / 1.6 GB, each decision spent 240-380 ms on the cache
            # update (3-6 ms after boot) and the per-request cache listing wrote
            # ~10 MB/min into the backend log on the HDD.
            from backend.agent.decision_backend_d1 import is_d1_build

            _is_d1 = is_d1_build(model_path)
            if _is_d1:
                cmd += ["--cache-ram", "0"]
            else:
                # The chat/tool server: a BOUNDED host-RAM prompt cache. It pays - two node
                # steps taking turns on one slot restored ~10k cached tokens in ~45 ms per
                # switch (iris-488: 8 restores; re-processing is ~100 tok/s, so ~100 s each).
                # But the 8192 MiB default grew to 3.2-3.9 GB per T17 gate run (one 17.8k-token
                # prompt with its checkpoints = 1.08 GB) on top of the ~6.8 GB model, and on a
                # 16 GB machine free RAM fell under 300 MB: the memory guard stopped iris-478,
                # 482, 485, 486 and 489. 2048 MiB keeps the two most recent prompts.
                cmd += ["--cache-ram", str(LOCAL_PROMPT_CACHE_MIB)]
                # The slot's own context checkpoints (hybrid/SWA models need them to reuse a
                # prefix) are separate memory: up to 32 x 48.7 MB = 1.5 GB; the T17 runs kept
                # 20-31 alive and grew 6.1 -> 8.0 GB before the prompt cache filled (iris-490
                # stopped at 215 MB free). Restores used the newest ones; 8 keep ~390 MB.
                cmd += ["--ctx-checkpoints", str(LOCAL_CTX_CHECKPOINTS)]
            if params.get("n_ctx"):
                cmd += ["--ctx-size", str(params["n_ctx"])]
            _n_batch = int(params.get("n_batch") or 0)
            if _is_d1:
                # The native Decision Index API builds ONE graph for the whole
                # prompt, so the PHYSICAL batch must cover it. llama.cpp's
                # physical batch defaults to 512 and the logical batch does
                # NOT raise it: a 27-tool menu (1631 tokens, measured
                # 2026-11-01) was rejected with "input (1631 tokens) is too
                # large to process. increase the physical batch size (current
                # batch size: 512)" - every Oracle decision failed closed.
                #
                # The physical batch is set EQUAL to the context window, so
                # the window is the only limit: any prompt that fits the
                # window fits the batch. Measured on this 8 GB card (2B +
                # mmproj): ctx 8192 / batch 4096 = +2096 MiB VRAM, 3.5 s to
                # ready; ctx 8192 / batch 8192 = +2776 MiB, 2.5 s to ready.
                # The 680 MiB buys the removal of a silent fail-closed on a
                # long menu (the 120-option ceiling is 3954 tokens with
                # short descriptions and ~7.2k with the longest real ones).
                _n_batch = max(_n_batch, int(params.get("n_ctx") or 8192))
            if _n_batch:
                cmd += ["--batch-size", str(_n_batch)]
                if _is_d1:
                    cmd += ["--ubatch-size", str(_n_batch)]
            _n_ubatch = _int_param(params, "n_ubatch", 1, 8192)
            if not _n_ubatch and ("--cpu-moe" in cmd or self._dense_partly_on_cpu(model_path, n_gpu)):
                _n_ubatch = _partial_ubatch(params)
            if _n_ubatch and not _is_d1 and "--ubatch-size" not in cmd:
                cmd += ["--ubatch-size", str(_n_ubatch)]
            _fa = params.get("flash_attn")
            if isinstance(_fa, str) and _fa in ("on", "off", "auto"):
                cmd += ["--flash-attn", _fa]
            elif _fa:
                cmd += ["--flash-attn", "on"]
            if params.get("cache_type_k"):
                cmd += ["--cache-type-k", params["cache_type_k"]]
            if params.get("cache_type_v"):
                cmd += ["--cache-type-v", params["cache_type_v"]]
            # mlock pins the mmap'd weights in physical RAM. That is worth it
            # only when layers actually run on the CPU. Under FULL GPU offload
            # the weights are uploaded to VRAM and the host mapping is dead
            # weight after load — measured live: llama-server held a 3.8 GB
            # working set for a 4.8 GB model that was already resident in VRAM,
            # on a 16 GB machine. Lock only on partial offload.
            _mlock = bool(params.get("keep_model_in_memory")) and n_gpu != -1
            if params.get("keep_model_in_memory") and not _mlock:
                logger.info(
                    "[LocalModelManager] skipping mlock: full GPU offload "
                    "(n_gpu_layers=-1) makes the locked host copy redundant"
                )
            # One --load-mode flag (2026-12-06): the upstream build removed --mmap / --mlock, and the PrismML
            # build marks them deprecated in favour of it; both accept none | mmap | mlock | mmap+mlock.
            _mmap = bool(params.get("use_mmap", True))
            cmd += ["--load-mode", ("mmap+mlock" if _mlock else "mmap") if _mmap else ("mlock" if _mlock else "none")]
            if params.get("offload_kv_cache"):
                cmd += ["--kv-offload"]
            else:
                cmd += ["--no-kv-offload"]
            seed = params.get("seed")
            if seed is not None and seed != -1:
                cmd += ["--seed", str(int(seed))]

            # ── MTP speculative decoding flags ─────────────────────────────
            if is_mtp:
                cmd += ["--spec-type", "draft-mtp"]
                mtp_n_max = params.get("mtp_n_max", 3)
                cmd += ["--spec-draft-n-max", str(mtp_n_max)]
                mtp_p_min = params.get("mtp_p_min")
                if mtp_p_min is not None:
                    cmd += ["--spec-draft-p-min", str(mtp_p_min)]
                logger.info(
                    f"[LocalModelManager] MTP enabled: --spec-type draft-mtp "
                    f"--spec-draft-n-max {mtp_n_max}"
                )
            elif draft_path:
                cmd += ["-md", str(draft_path), "--spec-type", "draft-dspark",
                        "--n-gpu-layers-draft", "-1"]
                logger.info(f"[LocalModelManager] DSpark drafter attached: {Path(draft_path).name}")
        else:
            # ── llama-cpp-python fallback ──────────────────────────────────
            # Flag reference (llama_cpp.server v0.3+):
            #   --type_k / --type_v expect GGML_TYPE integer (F16=1, Q4_0=2, Q8_0=8, Q4_K=12)
            #   --offload_kqv  bool  (default: True)
            #   --flash_attn   bool
            _GGML_TYPE = {
                "f32": 0,
                "f16": 1,
                "bf16": 30,
                "q4_0": 2,
                "q4_1": 3,
                "q5_0": 6,
                "q5_1": 7,
                "q8_0": 8,
                "q8_1": 9,
                "q2_k": 10,
                "q3_k": 11,
                "q3_k_s": 11,
                "q3_k_m": 11,
                "q4_k": 12,
                "q4_k_s": 12,
                "q4_k_m": 12,
                "q5_k": 13,
                "q5_k_s": 13,
                "q5_k_m": 13,
                "q6_k": 14,
                "q8_k": 15,
            }
            python_exe = self._find_llama_python()
            logger.info(
                f"[LocalModelManager] llama-server not found; using {python_exe} -m llama_cpp.server"
            )
            cmd = [
                python_exe,
                "-m",
                "llama_cpp.server",
                "--model",
                str(model_path),
                "--port",
                str(self.PORT),
                "--host",
                "127.0.0.1",
                "--n_threads",
                str(cpu_count()),
            ]
            if mmproj_path:
                # llama_cpp.server's CLI flag for the CLIP/mmproj adapter
                # (Settings.clip_model_path) — same intent as --mmproj on the
                # compiled server, different flag name (REQ-4 AC1).
                cmd += ["--clip_model_path", str(mmproj_path)]
                logger.info(
                    f"[LocalModelManager] Attaching vision projector: {mmproj_path}"
                )
            n_gpu = params.get("n_gpu_layers")
            if n_gpu is not None:
                cmd += ["--n_gpu_layers", str(n_gpu)]
            if params.get("n_ctx"):
                cmd += ["--n_ctx", str(params["n_ctx"])]
            if params.get("n_batch"):
                cmd += ["--n_batch", str(params["n_batch"])]
            if params.get("flash_attn"):
                cmd += ["--flash_attn", "true"]
            if params.get("cache_type_k"):
                type_int = _GGML_TYPE.get(params["cache_type_k"].lower(), 1)
                cmd += ["--type_k", str(type_int)]
            if params.get("cache_type_v"):
                type_int = _GGML_TYPE.get(params["cache_type_v"].lower(), 1)
                cmd += ["--type_v", str(type_int)]
            if params.get("use_mmap"):
                cmd += ["--use_mmap", "true"]
            if params.get("keep_model_in_memory"):
                cmd += ["--use_mlock", "true"]
            if params.get("offload_kv_cache"):
                cmd += ["--offload_kqv", "true"]
            seed = params.get("seed")
            if seed is not None and seed != -1:
                cmd += ["--seed", str(int(seed))]

        return cmd

    async def _wait_for_ready(self, timeout: float = 90.0) -> bool:
        # Probe both /health (ik_llama.cpp) and /v1/models (llama-cpp-python)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        async with httpx.AsyncClient(timeout=2.0) as client:
            while loop.time() < deadline:
                if not self.is_loaded():
                    return False
                for path in ("/health", "/v1/models"):
                    try:
                        r = await client.get(f"http://127.0.0.1:{self.PORT}{path}")
                        if r.status_code == 200:
                            return True
                    except Exception:
                        pass
                await asyncio.sleep(0.75)
        return False

    # ─────────────────────────────────────────────────────────────────────────
    # HuggingFace download
    # ─────────────────────────────────────────────────────────────────────────

    async def download_model(
        self, repo_id: str, filename: str, dest_dir: Optional[Path] = None
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Download a GGUF file from HuggingFace Hub.
        Yields progress dicts: {status, progress_pct, bytes_downloaded, total_bytes, error?}
        """
        if not HF_HUB_AVAILABLE:
            yield {
                "status": "error",
                "error": "huggingface_hub not installed",
                "progress_pct": 0,
            }
            return

        dest = (dest_dir or self.MODELS_DIR) / filename
        if dest.exists():
            yield {"status": "complete", "progress_pct": 100, "path": str(dest)}
            return

        yield {"status": "starting", "progress_pct": 0, "filename": filename}

        loop = asyncio.get_running_loop()
        try:
            path = await loop.run_in_executor(
                None,
                lambda: hf_hub_download(
                    repo_id=repo_id,
                    filename=filename,
                    local_dir=str(dest_dir or self.MODELS_DIR),
                ),
            )
            yield {
                "status": "complete",
                "progress_pct": 100,
                "filename": filename,
                "path": path,
            }
        except Exception as e:
            yield {
                "status": "error",
                "error": str(e),
                "progress_pct": 0,
                "filename": filename,
            }

    # ─────────────────────────────────────────────────────────────────────────
    # Per-model settings persistence
    # ─────────────────────────────────────────────────────────────────────────

    def load_model_settings(self) -> Dict[str, Any]:
        if not self.SETTINGS_FILE.exists():
            return {}
        try:
            return json.loads(self.SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def save_model_settings(self, filename: str, settings: Dict[str, Any]) -> None:
        all_settings = self.load_model_settings()
        existing = all_settings.get(filename, {})
        existing.update(settings)
        all_settings[filename] = existing
        try:
            self.SETTINGS_FILE.write_text(
                json.dumps(all_settings, indent=2), encoding="utf-8"
            )
        except Exception as e:
            logger.warning(f"[LocalModelManager] Could not save model settings: {e}")

    def toggle_pin(self, filename: str) -> bool:
        """Toggle pin state for a model. Returns new pin state."""
        settings = self.load_model_settings()
        current = settings.get(filename, {})
        new_pin = not current.get("pinned", False)
        self.save_model_settings(filename, {"pinned": new_pin})
        return new_pin

    # ─────────────────────────────────────────────────────────────────────────
    # Cleanup
    # ─────────────────────────────────────────────────────────────────────────

    def _register_cleanup(self) -> None:
        atexit.register(self._sync_cleanup)
        try:
            signal.signal(signal.SIGTERM, lambda *_: self._sync_cleanup())
        except (OSError, ValueError):
            pass  # SIGTERM not available on Windows console

    def _sync_cleanup(self) -> None:
        # In-process instance — best-effort drop. Python's GC will free the
        # CUDA context when the interpreter exits even if we skip this.
        if self._llm is not None:
            try:
                self._llm = None
                gc.collect()
                logger.info("[LocalModelManager] In-process model released on shutdown")
            except Exception:
                pass
        with self._lock:
            if self._process is not None:
                try:
                    self._process.terminate()
                    self._process.wait(timeout=3)
                except Exception:
                    try:
                        self._process.kill()
                    except Exception:
                        pass
                self._process = None
                logger.info("[LocalModelManager] Subprocess killed on shutdown")


# ─────────────────────────────────────────────────────────────────────────
# Helpers + OpenAI-client adapter for the in-process path
# ─────────────────────────────────────────────────────────────────────────

# openai-client kwargs that aren't meaningful to Llama.create_chat_completion,
# or that map differently. We strip these before handing kwargs to llama-cpp.
_OPENAI_ONLY_KWARGS = frozenset(
    {
        # "model" is required by openai; Llama already knows which weights are loaded.
        "model",
        # "extra_body" carries provider-specific hints like chat_template_kwargs.
        # Stock llama-cpp-python does not consume it; silently drop.
        "extra_body",
        # Timeouts are HTTP concerns.
        "timeout",
        # Not yet supported by our path.
        "user",
        "response_format",
        "logit_bias",
        "seed",  # Llama accepts via ctor, not per-call
    }
)


def _sanitise_completion_kwargs(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Drop kwargs meaningful only to the OpenAI HTTP client; translate where
    straightforward. Returns a new dict — does not mutate input."""
    out: Dict[str, Any] = {}
    for k, v in kwargs.items():
        if k in _OPENAI_ONLY_KWARGS:
            continue
        # max_tokens=-1 is OpenAI shorthand for "no cap"; llama-cpp wants None.
        if k == "max_tokens" and v == -1:
            continue
        out[k] = v
    return out


def _wrap_chat_response(data: Dict[str, Any]) -> Any:
    """Convert a `Llama.create_chat_completion` dict into an attribute-access
    object tree so caller code can do `resp.choices[0].message.content` —
    matching the shape the kernel expects from the real openai Pydantic
    response.

    Tool calls are handled: each tool_call dict gets wrapped such that
    ``tc.id``, ``tc.function.name``, ``tc.function.arguments`` are all
    attribute-accessible, and ``tc.index`` is set so the kernel's
    accumulation loop (which works off stream-style indices) is happy.
    """

    def _wrap(obj: Any) -> Any:
        if isinstance(obj, dict):
            return SimpleNamespace(**{k: _wrap(v) for k, v in obj.items()})
        if isinstance(obj, list):
            return [_wrap(i) for i in obj]
        return obj

    wrapped = _wrap(data)

    # llama-cpp returns usage as a dict with prompt_tokens / completion_tokens
    # — the wrapping above turns it into a SimpleNamespace already. Nothing
    # extra to do on the non-streaming path.
    return wrapped


def _wrap_chat_chunk(chunk: Dict[str, Any]) -> Any:
    """Convert a streaming chunk dict into the object shape the kernel
    iterates over: ``chunk.choices[0].delta.content``,
    ``chunk.choices[0].delta.tool_calls[i].{index,id,function.name,function.arguments}``,
    ``chunk.choices[0].finish_reason``.
    """
    # llama-cpp chunk shape matches OpenAI closely; the generic wrapper works.
    wrapped = _wrap_chat_response(chunk)
    # Defensive: some llama-cpp builds emit choices[].delta without a
    # `content` attribute on empty deltas — ensure it's at least present.
    try:
        for ch in wrapped.choices:
            if not hasattr(ch, "delta"):
                ch.delta = SimpleNamespace(content=None, tool_calls=None)
            else:
                if not hasattr(ch.delta, "content"):
                    ch.delta.content = None
                if not hasattr(ch.delta, "tool_calls"):
                    ch.delta.tool_calls = None
    except Exception:
        pass
    return wrapped

    # Orphan process guard
    # ──────────────────────────────────────────────────────────────────


def kill_orphan_servers() -> None:
    """Kill any stray llama-server processes from previous sessions.

    Module-level function callable from LocalModelManager and
    SwarmInferenceManager. Uses taskkill (Windows) / pkill (Linux/Mac)
    to kill ALL llama-server processes by name, not just tracked ones.

    Prevents orphaned subprocesses from accumulating when:
    - A model load is interrupted (process spawned but never tracked)
    - Multiple APPLY clicks create overlapping subprocesses
    - The backend restarts but leaves child processes running
    """
    import subprocess as _sp
    import platform as _pf

    system = _pf.system().lower()

    # ── NEVER KILL THE EMBEDDING SIDECAR (2026-09-28) ──────────────────────
    # Everything below this guard kills by IMAGE NAME:
    #     taskkill /F /IM llama-server.exe      (and pkill -f llama-server)
    # and the embedding sidecar IS a llama-server.exe
    # (backend/memory/embedding_sidecar.py, --port 18183, cpu-only).
    # Measured: the sidecar starts healthy and warms up, the CHAT model is then
    # loaded, and the sidecar is simply GONE — no exit line, nothing logged. From
    # then on every embedding silently falls back to the hash path, so every
    # memory written is semantically meaningless (the same degradation as the
    # "500 -> sidecar embed failed -> using hash fallback" warnings, but
    # permanent).
    # This is the same error as the one made by hand on 2026-09-27 that killed
    # the MCM server: sweeping by process NAME catches processes that merely look
    # alike. Kill by PID instead, and never one that owns the sidecar's port.
    _sidecar_port = 18183
    try:
        from backend.memory import embedding_sidecar as _es

        for _attr in ("PORT", "SIDECAR_PORT", "EMB_PORT", "EMBEDDING_PORT"):
            _val = getattr(_es, _attr, None)
            if isinstance(_val, int) and 0 < _val < 65536:
                _sidecar_port = _val
                break
    except Exception:  # noqa: BLE001 — the default port is the fallback
        pass

    # Wave 2 (docs/specs/phonon2-d1-model-swap T2.5): the tool model server's port,
    # resolved the same way so the sweep's spare-rule tracks the configured
    # port, not a hardcoded number.
    _tool_port = 8091
    try:
        from backend.agent import tool_model_server as _tms

        _val = getattr(_tms, "TOOL_MODEL_PORT", None)
        if isinstance(_val, int) and 0 < _val < 65536:
            _tool_port = _val
    except Exception:  # noqa: BLE001 — the default port is the fallback
        pass

    # The d1 server (backend/agent/d1_server.py, 2026-12-07): the Oracle's own CPU
    # llama-server - a chat-model load must never take the Oracle with it.
    _d1_port = 8094
    try:
        from backend.agent import d1_server as _d1s

        _val = getattr(_d1s, "D1_PORT", None)
        if isinstance(_val, int) and 0 < _val < 65536:
            _d1_port = _val
    except Exception:  # noqa: BLE001 — the default port is the fallback
        pass

    if PSUTIL_AVAILABLE:
        _killed = _spared = 0
        try:
            for _proc in psutil.process_iter(["pid", "name", "cmdline"]):
                try:
                    _info = _proc.info
                    if (_info.get("name") or "").lower() != "llama-server.exe":
                        continue
                    _cmd = " ".join(_info.get("cmdline") or [])
                    if (f"--port {_sidecar_port}" in _cmd
                            or f":{_sidecar_port}" in _cmd):
                        _spared += 1          # the embedding sidecar — leave it
                        continue
                    # Wave 2 (docs/specs/phonon2-d1-model-swap T2.5): the TOOL model
                    # server is also a llama-server.exe by image name
                    # (backend/agent/tool_model_server.py, --port 8091, the
                    # local LFM2.5-2.6B for the tool_execution role). Same
                    # spare-rule as the sidecar, or every chat-model load
                    # silently kills the tool server and every tool call
                    # fails until the next boot.
                    if (f"--port {_tool_port}" in _cmd
                            or f":{_tool_port}" in _cmd):
                        _spared += 1          # the tool model server — leave it
                        continue
                    if (f"--port {_d1_port}" in _cmd
                            or f":{_d1_port}" in _cmd):
                        _spared += 1          # the d1 Oracle server — leave it
                        continue
                    _proc.kill()
                    _killed += 1
                except Exception:  # noqa: BLE001 — one bad proc must not stop it
                    continue
            logger.info(
                "[LocalModelManager] orphan-server sweep: killed %d, spared %d "
                "(the embedding sidecar on port %d and the tool model server "
                "on port %d are never killed by name)",
                _killed, _spared, _sidecar_port, _tool_port,
            )
        except Exception as _sweep_exc:  # noqa: BLE001
            logger.warning(
                "[LocalModelManager] orphan sweep failed (%r); skipping rather "
                "than falling back to a kill-by-name that would take the "
                "embedding sidecar too", _sweep_exc,
            )
        return

    # No psutil: the only remaining method is kill-by-image-name, which would
    # destroy the sidecar. Skipping the sweep is strictly safer than performing
    # it — an orphan chat server costs memory, but a dead sidecar silently
    # corrupts every embedding written afterwards.
    logger.warning(
        "[LocalModelManager] orphan-server sweep SKIPPED: psutil unavailable and "
        "the fallback kills llama-server by image name, which would also kill "
        "the embedding sidecar on port %d", _sidecar_port,
    )
    return
    try:
        if system == "windows":
            _sp.run(
                ["taskkill", "/F", "/IM", "llama-server.exe"],
                capture_output=True,
                timeout=10,
            )
            _sp.run(
                [
                    "taskkill",
                    "/F",
                    "/FI",
                    "WINDOWTITLE eq *llama_cpp.server*",
                    "/IM",
                    "python.exe",
                ],
                capture_output=True,
                timeout=10,
            )
        else:
            _sp.run(
                ["pkill", "-f", "llama-server"],
                capture_output=True,
                timeout=10,
            )
            _sp.run(
                ["pkill", "-f", "llama_cpp.server"],
                capture_output=True,
                timeout=10,
            )
    except Exception:
        pass  # best-effort; if kill fails there's nothing to do


class InProcessOpenAIAdapter:
    """Duck-types ``openai.OpenAI`` narrowly enough for the agent kernel's
    three call sites:

      client.chat.completions.create(**kwargs)          → non-streaming dict → wrapped obj
      client.chat.completions.create(..., stream=True)  → iterator of wrapped chunks

    All access patterns that the kernel uses on the returned object
    (``resp.choices[0].message.content``, ``resp.choices[0].message.tool_calls``,
    ``chunk.choices[0].delta.content``, ``chunk.choices[0].delta.tool_calls``,
    ``chunk.choices[0].finish_reason``, ``resp.usage.prompt_tokens``, etc.)
    go through ``_wrap_chat_response`` / ``_wrap_chat_chunk``.

    NOT a general-purpose OpenAI replacement — specifically targets the
    ``iris_local`` provider path in ``AgentKernel``. Other providers still
    use the real openai HTTP client.
    """

    def __init__(self, mgr: "LocalModelManager") -> None:
        self._mgr = mgr
        # openai-python style surface: client.chat.completions.create(...)
        self.chat = self
        self.completions = self

    def create(self, **kwargs) -> Any:
        if kwargs.get("stream"):
            return _WrappedStream(self._mgr.create_chat_completion_stream(**kwargs))
        raw = self._mgr.create_chat_completion(**kwargs)
        return _wrap_chat_response(raw)


class _WrappedStream:
    """Iterator over wrapped streaming chunks.

    Kept as a class so the kernel can ``for chunk in resp: ...`` — matching
    how the real openai client's stream object behaves.
    """

    def __init__(self, inner: Iterator[Dict[str, Any]]) -> None:
        self._inner = inner

    def __iter__(self) -> "_WrappedStream":
        return self

    def __next__(self) -> Any:
        raw = next(self._inner)
        return _wrap_chat_chunk(raw)


# ── Singleton ──────────────────────────────────────────────────────────────
_local_model_manager: Optional[LocalModelManager] = None
_manager_lock = threading.Lock()


def get_local_model_manager() -> LocalModelManager:
    global _local_model_manager
    if _local_model_manager is None:
        with _manager_lock:
            if _local_model_manager is None:
                _local_model_manager = LocalModelManager()
                # The owner's saved models folder (Settings > Agent > Local model, or Surfaces > Models) - it was
                # applied only at the moment it was saved, so a restart fell back to the default (2026-12-01).
                try:
                    from backend.iris_config import load_config

                    _md = (load_config().inference.models_directory or "").strip()
                    if _md:
                        _local_model_manager.set_models_directory(_md)
                except Exception as _e:  # noqa: BLE001 - the default folder still works
                    logger.warning("[LocalModelManager] saved models folder not applied: %r", _e)
    return _local_model_manager
