"""Launcher mode capability gating — Domain 13.3.

Centralised authority for what is allowed in personal vs developer mode.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Optional, Set, Tuple

_CFG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "iris_config.json",
)


class CapabilitySet:
    """Named capabilities used across the backend."""

    TTS = "tts"
    VOICE = "voice"
    CHAT = "chat"
    TERMINAL = "terminal"
    REPO_ACCESS = "repo_access"

    # Personal mode gets the basic three
    _PERSONAL: Set[str] = {TTS, VOICE, CHAT}

    # Developer mode gets everything
    _DEVELOPER: Set[str] = {TTS, VOICE, CHAT, TERMINAL, REPO_ACCESS}

    # File-write tools. OWNER DECISION 2026-09-24: personal mode MAY write
    # files — "it's part of the allowed permissions". These used to sit inside
    # _REPO_TOOLS, so personal mode offered NO write tool at all: the planner
    # still planned "create a file", the step fell back to reasoning, nothing
    # was written, the card claimed "step 1 completed", the read then failed and
    # the DER grafted three times (live conv-144, pin_27c15924f5ab). Destructive
    # file operations KEEP their gate: delete_file stays in _REPO_TOOLS.
    _FILE_WRITE_TOOLS: Set[str] = {
        "write_file",
        "edit_file",
        "create_directory",
    }

    # Tools that require REPO_ACCESS in developer mode
    _REPO_TOOLS: Set[str] = {
        "delete_file",
        "git_status",
        "git_diff",
        "git_log",
        "git_commit",
        "git_create_branch",
        "git_checkout",
        "git_push",
        "github_get_user",
        "github_list_repos",
        "github_get_repo_branches",
        "github_generate_ssh_key",
        "github_list_ssh_keys",
        "github_delete_ssh_key",
        "github_connect_pat",
    }

    # Tools that require TERMINAL in developer mode
    _TERMINAL_TOOLS: Set[str] = {
        "run_command",
        # CLM-11 Round 3 (T7.11): "run_python" is NOT here. Personal mode offers it; its
        # scope is the session folder (the Workbench manager refuses a workdir at or
        # under the IRIS repo in personal mode, the worker confines writes to the workdir).
        # Gate 3 T4b: reads back retained shell output, so it is gated exactly
        # like the tool that produced it. Personal mode has no terminal, so the
        # retention history is empty there anyway — the gate states the rule
        # rather than relying on the store happening to be empty.
        "read_shell_output",
        "lock_screen",
        "shutdown",
        "restart",
        "gui_automate_click",
        "gui_automate_type",
    }

    # Workspace hub REQ-14 (2026-12-07): the tools a Personal-mode turn may use
    # INSIDE a connected user project (never on IRIS itself, never elsewhere).
    # Not here on purpose: git_push and github_* (outward-facing), lock_screen,
    # shutdown, restart and gui_automate_* (system control) - they keep the
    # Personal-mode block and its permission escalation.
    PROJECT_SCOPED_TOOLS: Set[str] = {
        "run_command",
        "read_shell_output",
        "delete_file",
        "git_status",
        "git_diff",
        "git_log",
        "git_commit",
        "git_create_branch",
        "git_checkout",
        "grep_files",
        "glob_files",
    }

    _CD_RE = re.compile(
        r"""(?:^|[;&|(]\s*)(?:cd|pushd|chdir|set-location|sl)\s+(?:/d\s+)?["']?([^"';&|\n]+)""",
        re.IGNORECASE,
    )
    _DOTDOT_RE = re.compile(r"""[^\s"']*\.\.[^\s"']*""")

    @classmethod
    def _protected_roots(cls) -> list:
        """Folders a Personal-mode project may never be or contain (REQ-14 AC4)."""
        roots = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # the IRIS repo
        try:
            from backend.memory.config import resolve_memory_store_path

            roots.append(str(resolve_memory_store_path().parent))           # the app data folder
        except Exception:  # noqa: BLE001 - a resolver failure only narrows nothing
            pass
        roots.append(os.path.dirname(os.path.abspath(sys.executable)))      # the runtime
        return [os.path.normcase(os.path.realpath(r)) for r in roots if r]

    @staticmethod
    def _under(path: str, root: str) -> bool:
        return path == root or path.startswith(root.rstrip(os.sep) + os.sep)

    @classmethod
    def user_project_root(cls, root: Optional[str]) -> Optional[str]:
        """The real path of a connected USER project, or None.

        None when there is no root, it is not a folder, or it is (inside, or
        contains) the IRIS repo, the app data folder or the runtime.
        """
        if not root or not isinstance(root, str):
            return None
        real = os.path.normcase(os.path.realpath(root))
        if not os.path.isdir(real):
            return None
        for prot in cls._protected_roots():
            if cls._under(real, prot) or cls._under(prot, real):
                return None
        return real

    @classmethod
    def project_scope_ok(cls, tool: str, target: Optional[str], project_root: Optional[str],
                         command: Optional[str] = None) -> Tuple[bool, str]:
        """REQ-14 AC3/AC6: may a Personal-mode turn run ``tool`` on ``target``?

        The target is resolved (symlinks, ``..``) before the check. A command
        that changes directory (cd / pushd / chdir / Set-Location / sl) to a
        place outside the project is refused, as is any ``..`` that leaves it.
        """
        if tool not in cls.PROJECT_SCOPED_TOOLS:
            return False, f"{tool} is not a project tool"
        root = cls.user_project_root(project_root)
        if root is None:
            return False, "no connected user project for this turn"
        real = os.path.normcase(os.path.realpath(str(target or root)))
        if not cls._under(real, root):
            return False, f"{target} is outside the active project"
        if command:
            for m in cls._CD_RE.finditer(command):
                dest = m.group(1).strip()
                if not dest or dest in ("-", "~"):
                    return False, "a command may not leave the project folder"
                full = dest if os.path.isabs(dest) else os.path.join(real, dest)
                if not cls._under(os.path.normcase(os.path.realpath(full)), root):
                    return False, f"the command changes directory outside the project ({dest})"
            for tok in cls._DOTDOT_RE.findall(command):
                full = tok if os.path.isabs(tok) else os.path.join(real, tok)
                if not cls._under(os.path.normcase(os.path.realpath(full)), root):
                    return False, f"the command reaches outside the project ({tok})"
        return True, ""

    @classmethod
    def get_mode(cls) -> str:
        """Read the persisted launcher mode from iris_config.json.

        REQ-16 AC3 + edge case: an ABSENT or unreadable config must NOT resolve
        to the most permissive policy ("personal", which AUTO_APPROVES
        SIDE_EFFECT tools). Fail CLOSED to "developer" — the more restrictive
        policy that requires approval for SIDE_EFFECT tools.
        """
        try:
            with open(_CFG_PATH, encoding="utf-8") as f:
                cfg = json.load(f)
            mode = cfg.get("mode")
            if mode in ("personal", "developer"):
                return mode
            # Absent / malformed mode value -> fail closed to the restrictive policy
            return "developer"
        except Exception:
            # Unreadable config -> fail CLOSED to the more restrictive policy
            return "developer"

    @classmethod
    def is_developer(cls) -> bool:
        return cls.get_mode() == "developer"

    @classmethod
    def check(cls, capability: str) -> bool:
        mode = cls.get_mode()
        allowed = cls._DEVELOPER if mode == "developer" else cls._PERSONAL
        return capability in allowed

    @classmethod
    def require(cls, capability: str) -> None:
        if not cls.check(capability):
            mode = cls.get_mode()
            raise PermissionError(
                f"Capability '{capability}' not allowed in '{mode}' mode"
            )

    @classmethod
    def blocked_tools(cls, project_root: Optional[str] = None) -> Set[str]:
        """Return the set of tool names BLOCKED in the current mode.

        NOTE: historically named `allowed_tools` but it actually returned the
        BLOCKED set (developer -> empty = block nothing). Renamed to
        `blocked_tools` in T20 to remove the inverted-name trap. Its only
        caller reads it correctly as `blocked = CapabilitySet.blocked_tools()`.
        """
        mode = cls.get_mode()
        if mode == "developer":
            # All tools allowed -> nothing blocked
            return set()
        # Personal mode: block repo and terminal tools - except the project
        # tools when the turn works in a connected user project (REQ-14 AC3).
        blocked = cls._REPO_TOOLS | cls._TERMINAL_TOOLS
        if cls.user_project_root(project_root):
            blocked = blocked - cls.PROJECT_SCOPED_TOOLS
        return blocked

    @classmethod
    def is_tool_allowed(cls, tool_name: str) -> bool:
        """Check if a specific tool name is allowed in the current mode."""
        mode = cls.get_mode()
        if mode == "developer":
            return True
        blocked = cls._REPO_TOOLS | cls._TERMINAL_TOOLS
        return tool_name not in blocked
