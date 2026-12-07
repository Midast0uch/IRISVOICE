"""CT-10 (workspace hub, REQ-14): one scope gate decides by mode AND project scope.

design.md CT-10: "in Personal mode run_command/git/grep/delete pass inside a
connected user project and are refused for the IRIS repo, the install and data
folders, a `..`/symlink escape and a `cd` out of the project; Developer mode
behavior is unchanged (a regression guard on today's rules)."
"""
import os
from pathlib import Path

import pytest

from backend.agent.tool_bridge import AgentToolBridge, bind_turn_session, reset_turn_session
from backend.capabilities import CapabilitySet

REPO = str(Path(__file__).resolve().parents[3])


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(CapabilitySet, "get_mode", classmethod(lambda cls: "personal"))


@pytest.fixture
def developer(monkeypatch):
    monkeypatch.setattr(CapabilitySet, "get_mode", classmethod(lambda cls: "developer"))


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "shop"
    (p / "src").mkdir(parents=True)
    return str(p)


def test_project_tools_pass_inside_a_user_project(personal, project):
    for tool in ("run_command", "git_status", "git_commit", "grep_files", "glob_files", "delete_file"):
        ok, why = CapabilitySet.project_scope_ok(tool, os.path.join(project, "src"), project, "npm test")
        assert ok, (tool, why)
    assert "run_command" not in CapabilitySet.blocked_tools(project)


def test_iris_repo_data_and_runtime_are_never_a_user_project(personal):
    assert CapabilitySet.user_project_root(REPO) is None
    assert CapabilitySet.user_project_root(os.path.join(REPO, "backend")) is None
    from backend.memory.config import resolve_memory_store_path

    assert CapabilitySet.user_project_root(str(resolve_memory_store_path().parent)) is None
    import sys

    assert CapabilitySet.user_project_root(os.path.dirname(sys.executable)) is None
    assert "run_command" in CapabilitySet.blocked_tools(REPO)


@pytest.mark.parametrize("command", ["cd ..", "cd /d C:\\Windows", "pushd ..\\..", "type ..\\secret.txt",
                                     "Set-Location ..", "npm test && cd .. && del x"])
def test_commands_that_leave_the_project_are_refused(personal, project, command):
    ok, why = CapabilitySet.project_scope_ok("run_command", project, project, command)
    assert not ok and why


def test_targets_outside_or_escaping_are_refused(personal, project, tmp_path):
    assert not CapabilitySet.project_scope_ok("delete_file", str(tmp_path / "other.txt"), project)[0]
    assert not CapabilitySet.project_scope_ok("grep_files", os.path.join(project, "..", "x"), project)[0]
    link = os.path.join(project, "escape")
    try:
        os.symlink(str(tmp_path), link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks need privileges on this machine")
    assert not CapabilitySet.project_scope_ok("grep_files", link, project)[0]


def test_outward_and_system_tools_stay_blocked_in_a_project(personal, project):
    blocked = CapabilitySet.blocked_tools(project)
    for tool in ("git_push", "github_list_repos", "lock_screen", "shutdown", "gui_automate_click"):
        assert tool in blocked
        assert not CapabilitySet.project_scope_ok(tool, project, project)[0]


def test_developer_mode_is_unchanged(developer, project):
    assert CapabilitySet.blocked_tools() == set()
    assert CapabilitySet.blocked_tools(project) == set()
    assert CapabilitySet.is_tool_allowed("run_command") and CapabilitySet.is_tool_allowed("git_push")


def test_personal_without_a_project_keeps_todays_block(personal):
    blocked = CapabilitySet.blocked_tools()
    assert {"run_command", "git_status", "delete_file"} <= blocked
    assert blocked == CapabilitySet._REPO_TOOLS | CapabilitySet._TERMINAL_TOOLS


def test_the_turn_thread_sees_only_its_own_sessions_project(personal, project):
    br = AgentToolBridge.__new__(AgentToolBridge)
    br.__init_bridge_state__()
    br.set_session_project("with", project)
    br.set_session_project("without", None)
    assert br._turn_user_project() is None                   # no turn bound on this thread
    tok = bind_turn_session("with")
    try:
        assert br._turn_user_project() == CapabilitySet.user_project_root(project)
    finally:
        reset_turn_session(tok)
    tok = bind_turn_session("without")
    try:
        assert br._turn_user_project() is None
    finally:
        reset_turn_session(tok)


def test_project_workdir_never_binds_the_iris_repo_and_never_overrides_a_tab(project):
    br = AgentToolBridge.__new__(AgentToolBridge)
    br.__init_bridge_state__()
    br.bind_project_workdir("s", REPO)
    assert "s" not in br._session_workdirs                   # no self-edit routing by accident
    br.bind_project_workdir("s", project)
    assert br._session_workdirs["s"] == project
    br.bind_project_workdir("s", None)                       # Personal board next turn: cleared
    assert "s" not in br._session_workdirs
    br._session_workdirs["t"] = "C:/tab/folder"              # bound by the composer / /run
    br.bind_project_workdir("t", project)
    assert br._session_workdirs["t"] == "C:/tab/folder"
