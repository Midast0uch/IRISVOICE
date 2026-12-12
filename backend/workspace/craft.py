"""Craft lenses (workspace hub D29): the agent's understanding of each medium.

Plain picture: an experienced editor's notebook, not a manual. Each medium (video,
audio, image, page, board) has a short GRAMMAR (what makes the medium work), its
LEVERS (which tools create which effect), named LENSES (styles: what they feel like
and which levers make that feeling, with branch-offs), and a CRITIQUE (questions to
look at the result with). Lenses are seeds: the agent blends, inverts or leaves them
when the work asks for it.

The notebook is editable markdown in lib/workspace/craft/<medium>.md (the owner may
change it any time; it is read fresh when it changes). `craft_guide` returns one
medium's glossary + lens index, or one lens - bounded, so a step never loads more than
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

SELF_REVIEW = (
    "Inspect the actual result at use size. Ask yourself one question specific to its weakest point. "
    "What stands out first? What could someone misunderstand without my explanation? "
    "Which choice makes this distinctive, and what could I remove without loss? "
    "Cite one observable detail and its location. Preserve what works. "
    "Fix the cause and compare the same spot again, or explain why to keep it. "
    "Mark anything you could not inspect as unverified."
)
SPIRIT_MAX = 2400              # the shared stance (_spirit.md); studio + variety joined 2026-12-08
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
        return p.read_text(encoding="utf-8").split("\n", 1)[-1].strip()[:SPIRIT_MAX]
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
    def subs(block: str) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for m in re.finditer(r"^### (.+?)\n(.*?)(?=^### |^## |\Z)", block, re.S | re.M):
            out[m.group(1).strip().lower()] = m.group(2).strip()
        return out

    lenses = subs(sections.get("lenses", ""))
    # owner 2026-12-08: the instructional "grammar" became a GLOSSARY - the terms of every artist
    # of the medium, each pointing at the tool or library kind that realizes it (ingredients,
    # not rules: a rule like "cut on the beat" made every promo the same)
    dims = subs(sections.get("glossary") or sections.get("grammar", ""))
    parsed = {"mtime": mtime, "intro": intro, "sections": sections, "lenses": lenses, "dims": dims}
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


def guide(medium: str, lens: Optional[str] = None, turn_id: Optional[str] = None,
          topic: Optional[str] = None) -> Dict[str, Any]:
    """The medium's map (glossary families + lenses), one glossary family in full
    (`topic`), or one lens in full (`lens`)."""
    medium = (medium or "").strip().lower()
    if medium not in media():
        return {"ok": False, "error": f"medium is one of {media()}"}
    d = _parse(medium)
    query = (topic or lens or "").strip().lower()
    families = d["dims"] if topic else d["lenses"]
    if query and query not in families:
        # Match ordinary descriptions against the existing notebook. Never invent a tool or lens.
        terms = set(re.findall(r"[a-z0-9]{3,}", query)) - {"the", "and", "how", "make", "with", "for"}
        matches = []
        for mode, entries in (("topic", d["dims"]), ("lens", d["lenses"])):
            for name, body in entries.items():
                line = max(body.splitlines() or [""], key=lambda l: sum(t in l.lower() for t in terms))
                score = sum(3 if t in name else int(t in line.lower()) for t in terms)
                if score:
                    matches.append((score, mode, name, line[:220]))
        if matches:
            return {"ok": True, "medium": medium, "query": query,
                    "matches": [{mode: name, "example": line}
                                for _, mode, name, line in sorted(matches, reverse=True)[:4]],
                    "next": "Use the returned topic or lens name for the full entry."}
    if topic:
        key = topic.strip().lower()
        if key not in d["dims"]:
            return {"ok": False, "error": f"no glossary family {topic!r} for {medium}; families: {list(d['dims'])}"}
        return {"ok": True, "medium": medium, "topic": key, "text": d["dims"][key][:OUT_MAX],
                "next": ("terms are ingredients: pick what this piece needs, combine them across families "
                         "and lenses, and save what you build to the library (board_library op=save)")}
    if lens:
        key = lens.strip().lower()
        if key not in d["lenses"]:
            return {"ok": False, "error": f"no lens {lens!r} for {medium}; lenses: {list(d['lenses'])}",
                    "hint": "or invent your own from the glossary - the lenses are seeds"}
        note_lens(turn_id, medium, key)
        return {"ok": True, "medium": medium, "lens": key, "spirit": spirit(), "text": d["lenses"][key][:OUT_MAX],
                "remember": d["intro"][:400],
                "topics": list(d["dims"]),
                "toolbox": d["sections"].get("toolbox", "")[:1400],
                "critique": d["sections"].get("critique", "")[:800],
                "next": "craft_guide topic=<family> for that family's terms in full"}
    out = {"ok": True, "medium": medium, "spirit": spirit(), "seeds": d["intro"],
           "glossary": {k: v.split("\n", 1)[0] for k, v in d["dims"].items()},
           "lenses": {k: _feels(v) for k, v in d["lenses"].items()},
           "toolbox": d["sections"].get("toolbox", ""),
           "critique": d["sections"].get("critique", ""),
           "library": "board_library op=list kind=<motion|transition|effect|look|text|scene3d|sound|layout>",
           "next": ("craft_guide topic=<glossary family> for its terms in full; lens=<name> for a style in "
                    "full; several lenses can work together; blend, invert or invent as the work needs")}
    # The overview lists every family. Save the detailed lens guidance for a lens read.
    out["spirit"] = out["spirit"].split("## Depth floor", 1)[0].strip()
    total = sum(len(str(v)) for v in out.values())
    if total > OUT_MAX:
        out["toolbox"] = out["toolbox"][: max(400, len(out["toolbox"]) - (total - OUT_MAX))]
    return out
