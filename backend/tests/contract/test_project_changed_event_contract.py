"""CT-1 (workspace hub): `board:project_changed` is emitted, not only listened for.

design.md "WebSocket events (CONTRACT LOCK)" names `board:project_changed`, and the
frontend routes it (hooks/useIRISWebSocket.ts -> BoardSync.refreshProjects), but until
2026-12-08 no backend code emitted it: a folder connected in one window, a new default,
or a turn that moved a conversation to another project left every other window with a
stale project list. Pins: connect, default and a turn that MOVES emit it; a repeat turn
in the same project and a re-connect of a known folder do not (no event storm per turn).
"""
import pytest

import backend.workspace.board_service as bs
from backend.workspace.projects import PERSONAL, ProjectService


@pytest.fixture
def setup(tmp_path, monkeypatch):
    events = []
    svc = bs.BoardService(base_dir=tmp_path / "boards", emit=lambda e, p: events.append((e, p)))
    monkeypatch.setattr(bs, "_service", svc)
    store = {"cfg": {}}
    projects = ProjectService(lambda: store["cfg"], lambda d: store.__setitem__("cfg", d))
    folder = tmp_path / "shop"
    folder.mkdir()
    return projects, folder, events


def _changed(events):
    return [p for e, p in events if e == "board:project_changed"]


def test_connect_and_default_announce_the_project(setup):
    projects, folder, events = setup
    pid = projects.connect_folder(str(folder))["id"]
    assert _changed(events) == [{"project_id": pid, "reason": "connected"}]
    projects.connect_folder(str(folder))                      # known folder: nothing changed
    assert len(_changed(events)) == 1
    projects.set_default(pid)
    assert _changed(events)[-1] == {"project_id": pid, "reason": "default"}


def test_a_turn_announces_only_when_the_conversation_moves(setup):
    projects, folder, events = setup
    pid = projects.connect_folder(str(folder))["id"]
    events.clear()
    projects.resolve_for_turn("c1", None)                     # first turn binds c1 -> personal
    projects.resolve_for_turn("c1", None)                     # same project: silent
    assert [p["reason"] for p in _changed(events)] == ["turn"]
    assert _changed(events)[0] == {"project_id": PERSONAL, "reason": "turn", "conversation_id": "c1"}
    projects.resolve_for_turn("c1", pid)                      # moved to the shop
    assert _changed(events)[-1] == {"project_id": pid, "reason": "turn", "conversation_id": "c1"}
    assert len(_changed(events)) == 2
