"""Contract: an MCP tool call from ANOTHER event loop answers at once (2026-12-02).

A DER step dispatches tools with asyncio.run() in a worker thread - a second loop. MCPClient's connection (pipes,
reader task, pending futures) belongs to the loop that connected it. Before the fix the step's future never woke when
the answer arrived on the owner loop: every Gmail call "did not answer" after the 30 s bound (Gmail itself answered in
0.9 s) and an email task retried for 10+ minutes. Measured on the old client: 30.01 s; fixed: 0.0 s.
"""
import asyncio
import sys
import threading
import time
from pathlib import Path

from backend.mcp.client import MCPClient

FIXTURE = str(Path(__file__).resolve().parents[1] / "fixtures" / "echo_mcp.py")


def test_tool_call_from_a_second_loop_answers_fast():
    async def scenario():
        c = MCPClient("echo-cross-loop", "stdio")
        assert await c.connect_stdio(sys.executable, [FIXTURE])
        out = {}

        def worker():  # the DER step pattern: a fresh loop in a worker thread
            t0 = time.monotonic()
            out["res"] = asyncio.run(c.call_tool("echo", {"text": "cross"}))
            out["s"] = time.monotonic() - t0

        th = threading.Thread(target=worker)
        th.start()
        while th.is_alive():  # the owner loop keeps running, as the backend's main loop does
            await asyncio.sleep(0.05)
        await c.disconnect()
        return out

    out = asyncio.run(scenario())
    # 5 s: far above a local echo round trip, far below the 30 s request bound the old code always hit
    assert out["s"] < 5.0, f"cross-loop tool call took {out['s']:.1f} s (the answer was lost on the other loop)"
    text = (out["res"] or {}).get("content", [{}])[0].get("text", "")
    assert "echo: cross" in text
