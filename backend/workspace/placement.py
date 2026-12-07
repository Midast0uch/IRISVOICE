"""Where a new plate goes when the backend makes it (agent artifacts, plan steps).

The same rule as the field's components/workspace/field/layout.ts (regions by
kind, first free slot, left to right, top to bottom), so a plate the agent adds
lands where the user would expect it. This rule is the incumbent of the Oracle's
future `board_place` job (REQ-22 AC6). Pure functions.
"""
from __future__ import annotations

from typing import Dict, Iterable, Tuple

REGIONS: Dict[str, Tuple[float, float, float, float]] = {
    "build": (40, 40, 760, 760),
    "make": (840, 40, 900, 560),
    "media": (840, 640, 900, 520),
    "run": (1780, 40, 520, 1120),
}
_REGION_OF = {
    "code": "build", "diff": "build", "file": "build", "document": "build", "data": "build",
    "note": "build", "task": "build", "pdf": "build", "frame": "build",
    "cad": "make", "model3d": "make", "animation": "make", "diagram": "make", "image": "make",
    "video": "media", "audio": "media", "page": "run", "terminal": "run",
}


def region_of(kind: str) -> str:
    return _REGION_OF.get(kind, "build")


def default_size(kind: str) -> Tuple[float, float]:
    return {
        "cad": (620, 340), "model3d": (620, 340), "video": (820, 300), "page": (420, 300),
        "diff": (290, 200), "note": (290, 200), "animation": (220, 200), "task": (300, 110),
    }.get(kind, (360, 260))


def _overlaps(a, b, gap: float) -> bool:
    return (a[0] < b[0] + b[2] + gap and a[0] + a[2] + gap > b[0]
            and a[1] < b[1] + b[3] + gap and a[1] + a[3] + gap > b[1])


def place_new(objects: Iterable[dict], kind: str) -> Dict[str, float]:
    """The first free slot of the kind's region (never fails)."""
    rx, ry, rw, _ = REGIONS[region_of(kind)]
    w, h = default_size(kind)
    taken = [(o["layout"]["x"], o["layout"]["y"], o["layout"]["w"], o["layout"]["h"])
             for o in objects if not o.get("removed_at") and not o["layout"].get("parked")]
    x0, y0 = rx + 40, ry + 70
    for row in range(200):
        for col in range(12):
            cand = (x0 + col * (w + 40) / 2, y0 + row * (h + 40) / 2, w, h)
            if cand[0] + w > rx + max(rw, w + 80):
                break
            if not any(_overlaps(cand, t, 24) for t in taken):
                return {"x": cand[0], "y": cand[1], "w": w, "h": h}
    return {"x": x0, "y": y0 + len(taken) * 30, "w": w, "h": h}
