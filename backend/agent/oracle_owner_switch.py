"""The owner's switch from the Oracle tab (design docs/plans/2026-11-30-oracle-tab-design.md section 5).

data/oracle_owner_switch.json = {consumer: {"on": bool, "at": epoch}}. decision_engine._owner_allow_list() is the env
list (IRIS_DECISION_ENFORCE, read at start) UNION the consumers this file switches on, re-read when its mtime changes:
a switch applies at the next decision, no restart. The file can switch a job ON beside .env, never OFF an env entry.

Kept OUT of decision_engine so the engine module still writes nothing (its CT-DE-5 rule). Whether a job is READY to be
switched on is the API's check (backend/api/memory.py): this module only refuses what the file itself cannot do.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

PATH = Path(__file__).resolve().parents[2] / "data" / "oracle_owner_switch.json"
_cache: Tuple[Optional[float], frozenset, dict] = (None, frozenset(), {})
_lock = threading.Lock()


def state() -> dict:
    """{consumer: {"on", "at"}} ({} when the file is absent or unreadable - logged)."""
    global _cache
    try:
        m = PATH.stat().st_mtime_ns
    except OSError:
        with _lock:
            _cache = (None, frozenset(), {})
        return {}
    with _lock:
        if _cache[0] != m:
            try:
                raw = json.loads(PATH.read_text(encoding="utf-8"))
                st = {c: v for c, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}
            except (OSError, ValueError) as e:
                logger.warning("[oracle_switch] file unreadable (%r) - nothing is switched on by it", e)
                st = {}
            _cache = (m, frozenset(c for c, v in st.items() if v.get("on") is True), st)
        return dict(_cache[2])


def switched_on() -> frozenset:
    """The consumers the file switches on (the engine keeps only members of its CONSUMERS)."""
    state()
    return _cache[1]


def set_switch(consumer_id: str, on: bool) -> dict:
    """Write one consumer's switch (temp + rename). ValueError for what the file cannot do."""
    from backend.agent import decision_engine as de  # noqa: PLC0415 - the engine imports this module lazily too

    if consumer_id not in de.CONSUMERS:
        raise ValueError(f"{consumer_id} cannot be switched on: it has no full decision path")
    if not on and consumer_id in de._env_allow_list():
        raise ValueError(f"{consumer_id} is switched on in .env (IRIS_DECISION_ENFORCE); remove it there")
    st = state()
    st[consumer_id] = {"on": bool(on), "at": time.time()}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
    tmp.replace(PATH)
    de._ENFORCEMENT_LOGGED = False     # the next decision logs who decides now
    state()
    logger.info("[oracle_switch] %s -> %s", consumer_id, "on" if on else "off")
    return st[consumer_id]
