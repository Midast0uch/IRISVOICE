"""Resolve the source checkout the agent works in.

The launcher lets the user pick a GitHub repo in developer mode. That choice
is stored as ``active_source_path`` in data/iris_config.json. Git endpoints and
the agent's file tools must use that path, not the directory the backend was
started from — otherwise the UI shows one repo while the agent edits another.

Falls back to the backend's own repo when no source is selected, so personal
mode and first-run behaviour are unchanged.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CONFIG = _REPO_ROOT / "data" / "iris_config.json"


def get_source_root() -> str:
    """Absolute path of the active source checkout (or the backend repo)."""
    try:
        cfg = json.loads(_CONFIG.read_text(encoding="utf-8"))
    except Exception:
        return str(_REPO_ROOT)
    path = cfg.get("active_source_path")
    if not isinstance(path, str) or not path.strip():
        return str(_REPO_ROOT)
    resolved = os.path.normpath(os.path.abspath(os.path.expanduser(path.strip())))
    # A worktree has .git as a FILE (a gitdir link), a normal clone as a
    # directory. Accept either. A stale config must never redirect the agent
    # to a random folder.
    if not os.path.isdir(resolved) or not os.path.exists(os.path.join(resolved, ".git")):
        return str(_REPO_ROOT)
    return resolved


def source_info() -> dict:
    """Report the active source for the UI. Never returns credentials."""
    try:
        cfg = json.loads(_CONFIG.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    root = get_source_root()
    is_backend = os.path.normcase(root) == os.path.normcase(str(_REPO_ROOT))
    # Only claim a GitHub repo when its checkout actually exists. A cancelled
    # or deleted clone must not show as ACTIVE SOURCE while the agent is really
    # using the backend repo.
    repo = cfg.get("active_github_repo") if not is_backend else None
    return {
        "path": root,
        "repo": repo,
        "is_backend_repo": is_backend,
    }
