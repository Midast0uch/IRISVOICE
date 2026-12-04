"""Contract: self-heal steps 2 and 4 (2026-12-02, owner: "the agent continues at all times" and restarts IRIS by
itself; design docs/plans/2026-12-02-self-heal-keeper-design.md).

  * a user turn holds a resume ticket on disk while it runs; any end removes it;
  * a ticket that survives (the backend died mid-turn) becomes ONE resume prompt naming the request and saying not to
    repeat what already happened; a task resumed MAX_RESUMES times is not resumed again;
  * a restart the agent asked for is resumed as "done" - never a second request (no restart loop);
  * scripts/keeper_request.py hands the keeper one command; the keeper reads it once and moves it aside;
  * the keeper restarts the backend with the .venv Python (sqlcipher3), never "python" from PATH.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture()
def keeper_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_KEEPER_DIR", str(tmp_path))
    return tmp_path


def test_a_turn_holds_a_ticket_only_while_it_runs(keeper_dir):
    from backend.agent import resume_ticket as rt
    from backend.agent.turn_protocol import TurnEmitter

    em = TurnEmitter(lambda msg: None, turn_id="t-1", conversation_id="c-1", prompt="check my email",
                     notify_end=False)
    assert rt._load() == {}, "a test / internal emitter writes no ticket"
    rt.write("t-2", "c-2", "check my email")
    assert "t-2" in rt._load()
    rt.clear("t-2")
    assert rt._load() == {}
    del em


def test_a_surviving_ticket_becomes_one_resume_prompt(keeper_dir):
    from backend.agent import resume_ticket as rt

    rt.write("t-9", "c-9", "send Sam the invoice")
    (keeper_dir / "last_exit.json").write_text(json.dumps({"why": "pid 42 is gone"}), encoding="utf-8")
    pending = rt.take_pending()
    assert [p["conversation_id"] for p in pending] == ["c-9"]
    assert rt.take_pending() == [], "a ticket is taken once"
    prompt = rt.resume_prompt(pending[0], rt._why())
    assert "send Sam the invoice" in prompt and "pid 42 is gone" in prompt and "do not repeat" in prompt
    # the resume turn's own ticket carries the count, and the original request (not the resume wording)
    rt.write("t-10", "c-9", prompt)
    t = rt._load()["t-10"]
    assert t["resumes"] == 1 and t["prompt"] == "send Sam the invoice"


def test_a_task_that_keeps_killing_the_backend_is_not_resumed_forever(keeper_dir, monkeypatch):
    import asyncio

    from backend.agent import resume_ticket as rt

    monkeypatch.setattr(rt, "START_DELAY_S", 0)
    ticket = {"prompt": "x", "resumes": rt.MAX_RESUMES - 1}
    rt.write("t-1", "c-1", rt.resume_prompt(ticket, "crash"))
    assert rt._load()["t-1"]["resumes"] == rt.MAX_RESUMES
    noted = []
    import backend.notifications as notes

    monkeypatch.setattr(notes, "notify", lambda *a, **k: noted.append(a))
    ran = asyncio.run(rt.resume_all())
    assert ran == 0 and noted, "stopped and the owner was told"


def test_a_requested_restart_is_resumed_as_done(keeper_dir):
    from backend.agent import resume_ticket as rt

    rt.write("t-1", "c-1", "apply the patch and restart yourself")
    assert rt.mark_restart_requested("backend: applied the patch") == 1
    prompt = rt.resume_prompt(rt.take_pending()[0], "anything")
    assert "YOU asked for this restart" in prompt and "do not request it again" in prompt


def test_the_request_reaches_the_keeper_once(keeper_dir, monkeypatch):
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "keeper_request.py"), "restart", "backend",
                          "--reason", "test"], capture_output=True, text=True, timeout=120,
                         env={**__import__("os").environ, "IRIS_KEEPER_DIR": str(keeper_dir)})
    assert out.returncode == 0, out.stderr
    sys.path.insert(0, str(ROOT / "scripts"))
    import backend_watchdog as wd

    monkeypatch.setattr(wd, "KEEPER_DIR", keeper_dir)
    cmd = wd._take_command()
    assert cmd and cmd["action"] == "restart" and cmd["target"] == "backend" and cmd["reason"] == "test"
    assert wd._take_command() is None and (keeper_dir / "command.done").exists()


def test_the_keeper_restarts_with_the_venv_python():
    src = (ROOT / "scripts" / "backend_watchdog.py").read_text(encoding="utf-8")
    assert '"--",\n           str(PYTHON), "scripts/start-backend.py"' in src
    assert '"python", "scripts/start-backend.py"' not in src
