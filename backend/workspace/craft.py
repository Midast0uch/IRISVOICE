"""Craft lenses (workspace hub D29): the agent's understanding of each medium.

Plain picture: an experienced editor's notebook, not a manual. Each medium (video,
audio, image, page, board) has a short GRAMMAR (what makes the medium work), its
LEVERS (which tools create which effect), named LENSES (styles: what they feel like
and which levers make that feeling, with branch-offs), and a CRITIQUE (questions to
look at the result with). Lenses are seeds: the agent blends, inverts or leaves them
when the work asks for it.

The notebook is editable markdown in lib/workspace/craft/<medium>.md (the owner may
change it any time; it is read fresh when it changes). `craft_guide` returns one
medium's grammar + lens index, or one lens - bounded, so a step never loads more than
it needs (the node-chains anti-bloat rule). Which lenses a turn read is remembered for
the lineage of what that turn exports (the hook for node chains, Stage C).
"""
from __future__ import annotations

import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

CRAFT_DIR = Path(__file__).resolve().parents[2] / "lib" / "workspace" / "craft"
OUT_MAX = 6000                 # chars returned by one craft_guide call
_TURNS_MAX = 200               # turns whose lens reads are remembered (bounded)

_cache: Dict[str, Any] = {}
_lock = threading.Lock()
_turn_lenses: "OrderedDict[str, List[str]]" = OrderedDict()


def media() -> List[str]:
    return sorted(p.stem for p in CRAFT_DIR.glob("*.md") if not p.stem.startswith("_")) if CRAFT_DIR.is_dir() else []


def spirit() -> str:
    """The shared stance every notebook carries (_spirit.md): aim past done, combine plates."""
    p = CRAFT_DIR / "_spirit.md"
    try:
        return p.read_text(encoding="utf-8").split("\n", 1)[-1].strip()[:1400]
    except OSError:
        return ""


def _parse(medium: str) -> Dict[str, Any]:
    p = CRAFT_DIR / f"{medium}.md"
    mtime = p.stat().st_mtime
    hit = _cache.get(medium)
    if hit and hit["mtime"] == mtime:
        return hit
    text = p.read_text(encoding="utf-8")
    intro = text.split("\n## ", 1)[0].split("\n", 1)[-1].strip()
    sections: Dict[str, str] = {}
    for m in re.finditer(r"^## (.+?)\n(.*?)(?=^## |\Z)", text, re.S | re.M):
        sections[m.group(1).strip().lower()] = m.group(2).strip()
    lenses: Dict[str, str] = {}
    for m in re.finditer(r"^### (.+?)\n(.*?)(?=^### |^## |\Z)", sections.get("lenses", ""), re.S | re.M):
        lenses[m.group(1).strip().lower()] = m.group(2).strip()
    parsed = {"mtime": mtime, "intro": intro, "sections": sections, "lenses": lenses}
    with _lock:
        _cache[medium] = parsed
    return parsed


def _feels(body: str) -> str:
    m = re.search(r"Feels like:\s*(.+?)(?:\n|$)", body)
    return m.group(1).strip() if m else body.split("\n", 1)[0][:120]


def note_lens(turn_id: Optional[str], medium: str, lens: str) -> None:
    if not turn_id:
        return
    with _lock:
        used = _turn_lenses.setdefault(turn_id, [])
        key = f"{medium}/{lens}"
        if key not in used:
            used.append(key)
        _turn_lenses.move_to_end(turn_id)
        while len(_turn_lenses) > _TURNS_MAX:
            _turn_lenses.popitem(last=False)


def lenses_used(turn_id: Optional[str]) -> List[str]:
    with _lock:
        return list(_turn_lenses.get(turn_id or "", []))


def guide(medium: str, lens: Optional[str] = None, turn_id: Optional[str] = None) -> Dict[str, Any]:
    medium = (medium or "").strip().lower()
    if medium not in media():
        return {"ok": False, "error": f"medium is one of {media()}"}
    d = _parse(medium)
    if lens:
        key = lens.strip().lower()
        if key not in d["lenses"]:
            return {"ok": False, "error": f"no lens {lens!r} for {medium}; lenses: {list(d['lenses'])}",
                    "hint": "or invent your own from the grammar - the lenses are seeds"}
        note_lens(turn_id, medium, key)
        return {"ok": True, "medium": medium, "lens": key, "spirit": spirit(), "text": d["lenses"][key][:OUT_MAX],
                "remember": d["intro"][:400],
                "levers": d["sections"].get("levers", "")[:1800],
                "critique": d["sections"].get("critique", "")[:800]}
    out = {"ok": True, "medium": medium, "spirit": spirit(), "seeds": d["intro"],
           "grammar": d["sections"].get("grammar", ""),
           "levers": d["sections"].get("levers", ""),
           "lenses": {k: _feels(v) for k, v in d["lenses"].items()},
           "critique": d["sections"].get("critique", ""),
           "next": "craft_guide with lens=<name> for one lens in full; blend or invent as the work needs"}
    total = sum(len(str(v)) for v in out.values())
    if total > OUT_MAX:
        out["levers"] = out["levers"][: max(400, len(out["levers"]) - (total - OUT_MAX))]
    return out
