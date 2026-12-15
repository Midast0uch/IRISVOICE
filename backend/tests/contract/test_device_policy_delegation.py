"""
CT-6: resolve_device_policy is the single source of truth and _build_server_cmd
never contradicts it (REQ-11, T35).

- chat/tool → gpu device, argv contains -ngl -1, never 0
- embedding/rerank → cpu device, argv may contain 0, never forced to -1
- no-GPU + chat → loud RuntimeError, not silent CPU fallback
- no-GPU + embedding → succeeds with 0
"""

from unittest.mock import patch

from backend.agent.local_model_manager import LocalModelManager, PROFILES, resolve_device_policy

FAKE_SERVER = "C:/fake/llama-server.exe"
MODEL_PATH = "C:/models/test-model.Q4_K_M.gguf"


def _mgr():
    m = LocalModelManager()
    m._select_server_binary = lambda p: FAKE_SERVER
    return m


class TestCT6DevicePolicyDelegation:
    def test_chat_byte_identical_to_today(self):
        """CT-6 + CT-5: chat argv byte-identical after delegation (gpu -1)."""
        mgr = _mgr()
        params = dict(PROFILES["balanced"])
        with patch.object(mgr, "get_hardware_info", return_value={"cuda_available": True, "gpu_name": "RTX 3070", "vram_total_gb": 8.0, "vram_free_gb": 7.0}):
            cmd = mgr._build_server_cmd(MODEL_PATH, params, purpose="chat")
        assert "--n-gpu-layers" in cmd
        assert cmd[cmd.index("--n-gpu-layers") + 1] == "-1"
        # CT-5: no cpu offload flags
        assert "-cmoe" not in cmd
        assert "-ncmoe" not in cmd

    def test_tool_also_gpu(self):
        mgr = _mgr()
        params = dict(PROFILES["balanced"])
        with patch.object(mgr, "get_hardware_info", return_value={"cuda_available": True, "gpu_name": "RTX 3070", "vram_total_gb": 8.0, "vram_free_gb": 7.0}):
            cmd = mgr._build_server_cmd(MODEL_PATH, params, purpose="tool")
        assert cmd[cmd.index("--n-gpu-layers") + 1] == "-1"

    def test_embedding_may_use_cpu_zero(self):
        """embedding purpose must be allowed to emit n_gpu_layers 0."""
        mgr = _mgr()
        params = {"n_gpu_layers": 0, "n_ctx": 4096, "n_batch": 512}
        with patch.object(mgr, "get_hardware_info", return_value={"cuda_available": True, "gpu_name": "RTX 3070", "vram_total_gb": 8.0, "vram_free_gb": 7.0}):
            cmd = mgr._build_server_cmd(MODEL_PATH, params, purpose="embedding")
        assert cmd[cmd.index("--n-gpu-layers") + 1] == "0"

    def test_rerank_may_use_cpu_zero(self):
        mgr = _mgr()
        params = {"n_gpu_layers": 0, "n_ctx": 4096, "n_batch": 512}
        with patch.object(mgr, "get_hardware_info", return_value={"cuda_available": True, "gpu_name": "RTX 3070", "vram_total_gb": 8.0, "vram_free_gb": 7.0}):
            cmd = mgr._build_server_cmd(MODEL_PATH, params, purpose="rerank")
        assert cmd[cmd.index("--n-gpu-layers") + 1] == "0"

    def test_no_gpu_chat_fails_loud(self):
        """REQ-11 AC2: no GPU + chat must fail loud, not silent -1."""
        mgr = _mgr()
        params = dict(PROFILES["balanced"])
        with patch.object(mgr, "get_hardware_info", return_value={"cuda_available": False, "vram_total_gb": 0, "vram_free_gb": 0}):
            try:
                mgr._build_server_cmd(MODEL_PATH, params, purpose="chat")
                assert False, "should have raised RuntimeError for no GPU"
            except RuntimeError as e:
                assert "No supported GPU" in str(e)
                assert "chat" in str(e).lower()

    def test_no_gpu_embedding_succeeds_with_cpu(self):
        """REQ-11 AC3: no GPU + embedding must succeed on CPU."""
        mgr = _mgr()
        params = {"n_gpu_layers": 0, "n_ctx": 4096, "n_batch": 512}
        with patch.object(mgr, "get_hardware_info", return_value={"cuda_available": False, "vram_total_gb": 0, "vram_free_gb": 0}):
            cmd = mgr._build_server_cmd(MODEL_PATH, params, purpose="embedding")
        assert cmd[cmd.index("--n-gpu-layers") + 1] == "0"

    def test_resolve_device_policy_is_source_of_truth(self):
        """T32 AC4: resolve_device_policy is the only decision maker."""
        assert resolve_device_policy("chat").device == "gpu"
        assert resolve_device_policy("tool").device == "gpu"
        assert resolve_device_policy("embedding").device == "cpu"
        assert resolve_device_policy("rerank").device == "cpu"
        # eco profile (n_gpu_layers 0) must not smuggle CPU brain — chat wins
        # builder for chat must still emit -1 even if params say 0
        mgr = _mgr()
        eco_params = {"n_gpu_layers": 0, "n_ctx": 4096, "n_batch": 512}
        with patch.object(mgr, "get_hardware_info", return_value={"cuda_available": True, "gpu_name": "RTX 3070", "vram_total_gb": 8.0, "vram_free_gb": 7.0}):
            cmd = mgr._build_server_cmd(MODEL_PATH, eco_params, purpose="chat")
        assert cmd[cmd.index("--n-gpu-layers") + 1] == "-1", "eco 0 must be rejected for chat"


def test_the_tool_server_prompt_cache_is_bounded():
    """T17 gates 2026-12-14/15: the default 8192 MiB host prompt cache grew to 3.2-3.9 GB per
    run beside the ~6.8 GB model; on the 16 GB box free RAM fell under 300 MB and the memory
    guard stopped five live runs. The cache stays (it restores ~10k tokens per node switch)
    but bounded."""
    from backend.agent.local_model_manager import LOCAL_PROMPT_CACHE_MIB

    mgr = _mgr()
    params = dict(PROFILES["balanced"])
    with patch.object(mgr, "get_hardware_info", return_value={"cuda_available": True, "gpu_name": "RTX 3070",
                                                              "vram_total_gb": 8.0, "vram_free_gb": 7.0}):
        cmd = mgr._build_server_cmd(MODEL_PATH, params, purpose="tool")
    assert "--cache-ram" in cmd and cmd[cmd.index("--cache-ram") + 1] == str(LOCAL_PROMPT_CACHE_MIB)
    assert 0 < LOCAL_PROMPT_CACHE_MIB <= 2048
    # The slot's context checkpoints are separate memory (32 x 48.7 MB by default).
    assert cmd[cmd.index("--ctx-checkpoints") + 1] == "8"


def _read_batch(params, meta, moe=None, free_gb=7.0):
    """--ubatch-size the real builder sends for a model with these facts; None = server default."""
    from backend.agent import local_model_manager as lmm

    mgr = _mgr()
    gib = 1024 ** 3
    stats = (int(moe * gib), 1, {i: int(moe * gib / 24) for i in range(24)}) if moe else None
    hw = {"cuda_available": True, "gpu_name": "any", "vram_total_gb": 8.0, "vram_free_gb": free_gb}
    with patch.object(mgr, "get_hardware_info", return_value=hw), \
            patch.object(mgr, "parse_gguf_metadata", return_value=meta), \
            patch.object(mgr, "estimate_vram_gb", return_value=1.3), \
            patch.object(lmm, "_gguf_tensor_stats", return_value=stats), \
            patch.object(lmm.Path, "stat", return_value=type("S", (), {"st_size": int(6.7 * gib), "st_mode": 0o100644})()):
        cmd = [str(x) for x in mgr._build_server_cmd(MODEL_PATH, params, purpose="chat")]
    return int(cmd[cmd.index("--ubatch-size") + 1]) if "--ubatch-size" in cmd else None


def test_a_model_partly_in_system_ram_reads_in_large_batches():
    """Measured 2026-12-15 on two architectures: the CPU-side weights are copied to the GPU once per
    read batch, so a step prompt read 2.3x faster (MoE, 256 -> 1024) and 1.4x faster (dense, 512 ->
    1024) with no change in writing speed. The rule reads the LOAD, never a model name; the user's
    own value and the logical batch bound it; a model wholly on the GPU keeps the server default."""
    meta = {"architecture": "anyarch", "block_count": 36}
    base = dict(PROFILES["balanced"], n_ctx=32768)
    assert _read_batch(dict(base, n_gpu_layers=20), meta) == 1024                      # dense, part in RAM
    assert _read_batch(dict(base, cpu_moe=True), meta, moe=5.0) == 1024                # experts in RAM
    assert _read_batch(dict(base, cpu_moe=True), meta, moe=5.0, free_gb=0.1) == 1024   # all experts in RAM
    assert _read_batch(base, meta) is None                                             # wholly on the GPU
    assert _read_batch(dict(base, n_gpu_layers=36), meta) is None
    assert _read_batch(dict(base, n_gpu_layers=20, n_ubatch=64), meta) == 64           # the user's value
    assert _read_batch(dict(base, n_gpu_layers=20, n_batch=512), meta) == 512          # never above --batch-size
    assert _read_batch(dict(base, n_gpu_layers=20), {}) is None                        # unknown layer count


def test_the_kv_estimate_counts_the_cells_the_server_allocates():
    """The server log of a sliding-window, looped model (32k, q4_0, ubatch 64): 8 full layers = 288.00
    MiB, 40 window layers of 1,280 cells = 56.25 MiB. The old estimate gave every layer the whole
    context (~1 GB too much), so expert layers went to the CPU and writing fell 21 -> 15 tok/s."""
    from backend.agent.local_model_manager import _kv_cache_mib

    pattern = [True] * 5 + [False]
    looped = {"architecture": "a", "block_count": 24, "head_dim": 128, "n_head_kv": 8,
              "a.attention.sliding_window": 1024, "a.attention.sliding_window_pattern": pattern * 4,
              "a.loop.start": 6, "a.loop.end": 18, "a.loop.count": 3}
    assert _kv_cache_mib(looped, 32768, 64, "q4_0") == 288.0 + 56.25
    dense = {"architecture": "b", "block_count": 36, "head_dim": 128, "n_head_kv": 8}
    assert _kv_cache_mib(dense, 32768, 512, "f16") == 36 * 32768 * 8 * 128 * 2 * 2 / 2 ** 20   # nothing to save
    hybrid = {**dense, "b.attention.head_count_kv": [0, 8] * 18}
    assert _kv_cache_mib(hybrid, 32768, 512, "f16") == _kv_cache_mib(dense, 32768, 512, "f16") / 2
    assert _kv_cache_mib({"architecture": "c"}, 32768, 512, "f16") is None                    # unknown = old estimate
