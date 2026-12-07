"""CT-5 (workspace hub): a turn's tool allowlist is its active project.

design.md CT-5: "the tool allowlist for a turn equals the strand's active project
root (+ iris-main rules); a path in another project is refused." Also pins the
project service's turn resolution (REQ-6 AC2, AC4).
"""
import os

import pytest

from backend.agent.tool_bridge import AgentToolBridge
from backend.workspace.projects import PERSONAL, ProjectError, ProjectService


@pytest.fixture
def two_projects(tmp_path):
    a = tmp_path / "alpha"
    b = tmp_path / "beta"
    a.mkdir()
    b.mkdir()
    cfg = {"projects": [{"id": "alpha", "name": "Alpha", "path": str(a)},
                        {"id": "beta", "name": "Beta", "path": str(b)},
                        {"id": "gone", "name": "Gone", "path": str(tmp_path / "missing")}]}
    store = {"cfg": cfg}
    svc = ProjectService(lambda: store["cfg"], lambda d: store.__setitem__("cfg", d))
    return svc, a, b, store


def _bridge(monkeypatch, cfg_path):
    br = AgentToolBridge.__new__(AgentToolBridge)
    br.__init_bridge_state__()
    monkeypatch.setattr(AgentToolBridge, "_IRIS_CONFIG_PATH", str(cfg_path))
    return br


def _allowed(br, sid, path):
    return any(br._path_under(os.path.normpath(path), r) for r in br._allowed_roots(sid))


def test_bound_session_reaches_only_its_project(tmp_path, monkeypatch, two_projects):
    svc, a, b, store = two_projects
    import json
    cfg_path = tmp_path / "iris_config.json"
    cfg_path.write_text(json.dumps(store["cfg"]), encoding="utf-8")
    br = _bridge(monkeypatch, cfg_path)
    # unbound: the registry rule (every connected project) stands
    assert _allowed(br, "s1", a / "x.py") and _allowed(br, "s1", b / "x.py")
    br.set_session_project("s1", str(a))
    assert _allowed(br, "s1", a / "src" / "x.py")
    assert not _allowed(br, "s1", b / "x.py")                    # another project: refused
    assert not _allowed(br, "s1", tmp_path / "elsewhere")
    assert _allowed(br, "s2", b / "x.py")                        # other sessions unaffected


def test_personal_scope_keeps_a_workdir_the_turn_bound(tmp_path, monkeypatch, two_projects):
    br = _bridge(monkeypatch, tmp_path / "none.json")
    wd = tmp_path / "eval-ws"
    wd.mkdir()
    br.set_session_project("s1", None)                           # Personal board: no folder
    assert not _allowed(br, "s1", wd / "f")
    br._session_workdirs["s1"] = str(wd)                         # bind_chat_workdir / eval harness
    assert _allowed(br, "s1", wd / "f")


def test_turn_resolution_order_and_offline_refusal(two_projects):
    svc, a, b, store = two_projects
    assert svc.resolve_for_turn("c1")["id"] == PERSONAL           # no request, no default
    assert svc.resolve_for_turn("c1", "beta")["id"] == "beta"     # the turn's own project
    assert svc.resolve_for_turn("c1")["id"] == "beta"             # the conversation's last one
    store["cfg"]["active_project"] = "alpha"
    assert svc.resolve_for_turn("c2")["id"] == "alpha"            # the default
    with pytest.raises(ProjectError, match="offline"):
        svc.resolve_for_turn("c3", "gone")
    assert svc.resolve_for_turn("c4", "no-such")["id"] == PERSONAL


def test_connect_refuses_a_missing_folder_and_dedupes(tmp_path, two_projects):
    svc, a, b, store = two_projects
    with pytest.raises(ProjectError):
        svc.connect_folder(str(tmp_path / "nope"))
    again = svc.connect_folder(str(a))
    assert again["id"] == "alpha"
    c = tmp_path / "Projects"
    c.mkdir()
    new = svc.connect_folder(str(c))
    assert new["id"] not in ("projects", "alpha", "beta") and new["online"]
