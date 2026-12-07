"""Which Chromium the board's media tools launch (workspace hub D27).

Playwright looks for the exact browser build its package pins. When the package is
newer than the downloaded browsers (measured 2026-12-07: Playwright 1.60 wants
build 1223, the machine has 1200 and 1217), every launch fails with "Executable
doesn't exist". The media tools then use the newest installed headless shell
instead: one Chromium build apart speaks the same protocol for what they use
(page, screenshot, screencast). The pinned build always wins when present.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)
_cached: Optional[Dict[str, Any]] = None


def _browsers_dir() -> Path:
    env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if env and env != "0":
        return Path(env)
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ms-playwright"
    if os.uname().sysname == "Darwin":  # type: ignore[attr-defined]
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def _exe_in(d: Path) -> Optional[Path]:
    for rel in ("chrome-headless-shell-win64/chrome-headless-shell.exe",
                "chrome-headless-shell-linux64/chrome-headless-shell",
                "chrome-headless-shell-mac-arm64/chrome-headless-shell",
                "chrome-headless-shell-mac-x64/chrome-headless-shell",
                "chrome-win64/chrome.exe", "chrome-win/chrome.exe", "chrome-linux64/chrome", "chrome-linux/chrome"):
        p = d / rel
        if p.is_file():
            return p
    return None


def launch_kwargs(pw) -> Dict[str, Any]:
    """Extra kwargs for chromium.launch: {} when the pinned build exists, else the
    newest installed build's executable_path."""
    global _cached
    if _cached is not None:
        return _cached
    try:
        pinned = Path(pw.chromium.executable_path)
        if pinned.is_file():
            _cached = {}
            return _cached
    except Exception:  # noqa: BLE001 - fall through to the search
        pass
    base = _browsers_dir()
    best = None
    for d in base.glob("chromium*-*") if base.is_dir() else []:
        m = re.search(r"-(\d+)$", d.name)
        exe = _exe_in(d) if m else None
        if exe:
            rank = (int(m.group(1)), "headless_shell" in d.name)
            if best is None or rank > best[0]:
                best = (rank, exe)
    if best is None:
        raise RuntimeError("no Chromium is installed for Playwright (run: python -m playwright install chromium)")
    logger.warning("[media] Playwright's pinned Chromium is missing; using %s", best[1])
    _cached = {"executable_path": str(best[1])}
    return _cached
