"""Defect records (D41, owner 2026-12-14): the revision loop's "marked page".

Plain picture: a good editor does not say "looks fine". They mark the exact spot ("the
click on #reserve does not show Seat reserved on phone"), the writer fixes that spot, and
the editor checks the same spot again. These records turn what the board's existing
measurements already return into such marks. Nothing new is measured here.

    {plate, version, tool, where, measure, observed, expected, severity}

severity: high (the request or the artifact is broken), medium (visible defect),
low (advice, never opens a revision by itself).
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

SEVERITY = {"high": 3, "medium": 2, "low": 1}
DEFECTS_MAX = 8
ROUNDS_MAX = 2
_ROUND_RE = re.compile(r"^Revise (obj:\S+?) \(round (\d) of \d\): (\d+) defect")
_PIN_RE = re.compile(r"^Revise (obj:\S+?) \(round \d of \d\): \d+ defect\(s\) measured on v(\d+):")


def _rec(plate, version, tool, where, measure, observed, expected, severity) -> Dict[str, Any]:
    return {"plate": plate, "version": version, "tool": tool, "where": where, "measure": measure,
            "observed": observed, "expected": expected, "severity": severity}


def from_tool(name: str, params: Dict[str, Any], raw: Any) -> List[Dict[str, Any]]:
    """Defects in ONE tool result. Unknown tools and failed calls give none."""
    data = raw.get("result") if isinstance(raw, dict) and isinstance(raw.get("result"), dict) else raw
    if not isinstance(data, dict):
        return []
    plate = str((params or {}).get("object_id") or data.get("address") or "")
    version = data.get("version")
    out: List[Dict[str, Any]] = []
    if name == "page_check" and data.get("ok") is not False:
        for view in data.get("views") or []:
            size = view.get("size")
            inter = view.get("interaction") or {}
            if inter and inter.get("passed") is False:
                out.append(_rec(plate, version, name, {"viewport": size, "selector": inter.get("observe")},
                                "interaction", inter.get("after") or inter.get("error"),
                                inter.get("expected") or (params or {}).get("expected_text"), "high"))
            if view.get("errors"):
                out.append(_rec(plate, version, name, {"viewport": size}, "script_errors",
                                len(view["errors"]), 0, "high"))
            if view.get("overflow_x"):
                out.append(_rec(plate, version, name, {"viewport": size}, "horizontal_overflow",
                                True, False, "medium"))
        for issue in (data.get("accessibility") or [])[:4]:
            out.append(_rec(plate, version, name, {}, "accessibility", issue, None, "low"))
    elif name == "video_export":
        plate = str(params.get("object_id") or plate)
        version = data.get("from_version")      # data["version"] names the export copy
        for problem in data.get("problems") or data.get("fix") or []:
            text = str(problem)
            measure = ("duration" if "duration" in text else "audio" if "audio" in text
                       else "loudness" if "LUFS" in text or "loudness" in text
                       else "black_picture" if "black" in text else "export_check")
            out.append(_rec(plate, version, name, {}, measure, text, None,
                            "high" if measure in ("duration", "audio") else "medium"))
        for finding in ((data.get("critic") or {}).get("lints") or [])[:3]:
            out.append(_rec(plate, version, name, {}, "lint", finding, None, "low"))
    elif name == "image_export":
        # The marks belong to the DESIGN (object_id) at the design version this render
        # came from; data["plate"]/["version"] name the render copy, which nobody edits.
        delta = data.get("export_pixels") or {}
        version = delta.get("to_design", version)
        if (delta.get("status") == "identical" and delta.get("from_design") is not None
                and delta.get("from_design") != delta.get("to_design")):
            out.append(_rec(plate, version, name, {"from_version": delta.get("from_design")},
                            "pixel_change", "identical", "changed", "medium"))
        lap = data.get("overlap") or {}
        shared = lap.get("pixels")
        if isinstance(shared, int) and shared > 0:
            # Anti-aliased edges of two touching layers share a few pixels at alpha >= 128.
            # Below 1 % of the smaller layer it is a touch, not a collision: advice only.
            smaller = min([p for p in (lap.get("layer_pixels") or []) if p] or [shared])
            out.append(_rec(plate, version, name,
                            {"layers": lap.get("layers"), "front": lap.get("front"),
                             "bounds": lap.get("bounds_xyxy")},
                            "overlap_pixels", shared, 0,
                            "medium" if shared >= 0.01 * smaller else "low"))
    elif name == "scene_render":
        status = data.get("status") or (data.get("inspection") or {}).get("status")
        version = data.get("scene_version", version)
        if status == "incomplete":
            out.append(_rec(plate, version, name, {}, "inspection", "incomplete", "complete", "medium"))
    return out[:DEFECTS_MAX]


def call_plate(call: Dict[str, Any]) -> str:
    """The plate a recorded call measured. A node's call record keeps only some argument
    keys (object_id is not one), so read the address from args or the call's target."""
    plate = str((call.get("args") or {}).get("object_id") or "")
    if not plate:
        target = str(call.get("target") or "").split(" ")[0]
        plate = target if target.startswith("obj:") else ""
    return plate


def open_defects(calls: Iterable[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """The LATEST measurement per (plate, tool) decides; an earlier one it superseded does not."""
    latest: Dict[tuple, List[Dict[str, Any]]] = {}
    for call in calls or []:
        if not isinstance(call, dict) or "defects" not in call:
            continue
        key = (call_plate(call), call.get("tool"))
        latest[key] = list(call.get("defects") or [])
    by_plate: Dict[str, List[Dict[str, Any]]] = {}
    for (plate, _tool), defects in latest.items():
        serious = [d for d in defects if SEVERITY.get(d.get("severity"), 0) >= SEVERITY["medium"]]
        if serious and plate:
            by_plate.setdefault(plate, []).extend(serious)
    return by_plate


def revision_pin(step_description: str) -> Optional[list]:
    """[plate, version] a revision goal measured, or None for any other step."""
    m = _PIN_RE.match(step_description or "")
    return [m.group(1), int(m.group(2))] if m else None


def _describe(d: Dict[str, Any]) -> str:
    where = ", ".join(f"{k} {v}" for k, v in (d.get("where") or {}).items() if v)
    want = f"; expected {d['expected']}" if d.get("expected") not in (None, "") else ""
    return f"{d['measure']}{' (' + where + ')' if where else ''}: observed {d.get('observed')}{want}"


def revision_goal(plate: str, defects: List[Dict[str, Any]], step_description: str) -> Optional[str]:
    """The ONE correction goal for a plate, or None when the loop must stop.

    Stops after ROUNDS_MAX rounds, and when a revision round did not reduce the number of
    serious defects on the same plate (a round that changes nothing measurable earns none)."""
    prior = _ROUND_RE.match(step_description or "")
    round_n = 1
    if prior and prior.group(1) == plate:
        round_n = int(prior.group(2)) + 1
        if round_n > ROUNDS_MAX or len(defects) >= int(prior.group(3)):
            return None
    version = next((d.get("version") for d in defects if d.get("version")), None)
    tools = sorted({d["tool"] for d in defects})
    lines = "; ".join(_describe(d) for d in defects[:DEFECTS_MAX])
    return (f"Revise {plate} (round {round_n} of {ROUNDS_MAX}): {len(defects)} defect(s) measured on "
            f"v{version}: {lines}. Change only what these defects name, editing from v{version}. "
            f"Then run {', '.join(tools)} again with the same parameters and report each defect as "
            f"fixed or still open, with the before and after values.")
