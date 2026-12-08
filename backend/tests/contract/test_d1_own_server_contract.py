"""The Oracle has its own server (owner 2026-12-07: "d1 should always be available even if
it needs another local model - we can run more than one local model").

Measured 2026-12-07: d1 lived on the shared chat-model server (:8082); the user's local
model slot held Inkling-2-Mini (unloaded), so the Oracle had no home all day - "shared
server not serving d1 ... Oracle unavailable" at every backend start - and every consumer
fail-closed. Pinned here:
  - the d1 backend scores on the d1 server's own port (IRIS_D1_SIDECAR=0 returns to the
    shared server);
  - a chat-model load's orphan sweep spares the d1 server, and boot starts it;
  - the server is on the GPU (owner 2026-12-07) with the batch the native Decision Index API
    needs;
  - deepseek-v4 on OpenCode Go is a vision model (a step on it sees its images itself).
"""
from __future__ import annotations

import inspect
from pathlib import Path


def test_the_oracle_scores_on_its_own_port(monkeypatch):
    from backend.agent import d1_server
    from backend.agent import decision_backend_d1 as db
    from backend.agent.local_model_manager import LocalModelManager

    monkeypatch.delenv("IRIS_D1_SIDECAR", raising=False)
    assert db._server_port() == d1_server.D1_PORT != LocalModelManager.PORT
    monkeypatch.setenv("IRIS_D1_SIDECAR", "0")
    assert db._server_port() == int(LocalModelManager.PORT)


def test_a_chat_model_load_spares_it_and_boot_starts_it():
    from backend.agent import local_model_manager as lmm

    sweep = inspect.getsource(lmm.kill_orphan_servers)
    assert "d1_server" in sweep and "_d1_port" in sweep
    main = (Path(__file__).resolve().parents[2] / "main.py").read_text(encoding="utf-8")
    assert "_d1_server_boot" in main and "ensure_running()" in main


def test_the_server_is_on_the_gpu_with_the_full_physical_batch(monkeypatch):
    """Owner 2026-12-07 "Move to GPU" (CPU measured p50 589 ms vs GPU p95 198 ms)."""
    import importlib

    from backend.agent import d1_server

    monkeypatch.delenv("IRIS_D1_GPU_LAYERS", raising=False)
    assert importlib.reload(d1_server)._NGL == "99"
    src = inspect.getsource(d1_server._spawn)
    for flag in ('"-ngl", _NGL', '"--batch-size", str(_CTX)', '"--ubatch-size", str(_CTX)', '"--cache-ram", "0"'):
        assert flag in src, flag


def test_deepseek_v4_on_opencodego_sees_images():
    from backend.agent.inference.provider import ProviderInstance, ProviderKind
    from backend.agent.inference.router import supports_vision

    inst = ProviderInstance(id="opencodego", label="opencodego", kind=ProviderKind.API, model="deepseek-v4.1-flash")
    assert supports_vision(inst) is True
