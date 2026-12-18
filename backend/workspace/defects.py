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

import math
import re
from typing import Any, Dict, Iterable, List, Optional

SEVERITY = {"high": 3, "medium": 2, "low": 1}
DEFECTS_MAX = 8
# Video lint areas that stop a viewer READING the words (too small, text on text, at the
# frame edge, on busy picture) are defects. Looks, tone, cuts, rhythm, motion and the rest
# are taste: advice that never opens a revision by itself.
READING_LINTS = frozenset({"legibility", "text", "safe", "caption"})
ROUNDS_MAX = 2
TEXTURE_STRETCH_MAX = 2.0   # screen pixels per texel at which a scene texture is plainly soft
_ROUND_RE = re.compile(r"^Revise (obj:\S+?) \(round (\d) of \d\): (\d+) defect")
_PIN_RE = re.compile(r"^Revise (obj:\S+?) \(round \d of \d\): \d+ defect\(s\) measured on v(\d+):")


TEXT_VISIBLE_MIN = 0.75  # of a scene text's letters (a design may cover a corner of a title)
COLLISION_DEPTH = 0.05   # of the smaller layer's drawn height


def _rec(plate, version, tool, where, measure, observed, expected, severity) -> Dict[str, Any]:
    return {"plate": plate, "version": version, "tool": tool, "where": where, "measure": measure,
            "observed": observed, "expected": expected, "severity": severity}


MEASURE_TOOLS = frozenset({"page_check", "video_export", "scene_render", "image_export"})


def is_measurement(name: str, params: Optional[Dict[str, Any]]) -> bool:
    """A call whose result is a measurement of a plate (a clean one closes earlier marks).
    board_blueprint measures only as op=diff; its other ops write or read the plan."""
    return name in MEASURE_TOOLS or (name == "board_blueprint"
                                     and str((params or {}).get("op") or "").lower() == "diff")


def measured_plate(name: str, params: Optional[Dict[str, Any]], raw: Any) -> str:
    """The plate a measurement is ABOUT. A blueprint diff is called on the blueprint but
    measures the video plate it names in its result."""
    data = raw.get("result") if isinstance(raw, dict) and isinstance(raw.get("result"), dict) else raw
    data = data if isinstance(data, dict) else {}
    if name == "board_blueprint":
        return str(data.get("plate") or "")
    return str((params or {}).get("object_id") or data.get("address") or "")


def measured_version(name: str, raw: Any) -> Any:
    """The version of the MEASURED plate. An export's own "version" names its render copy:
    image_export -> export_pixels.to_design, video_export -> from_version,
    scene_render -> scene_version, page_check -> version (the page itself)."""
    data = raw.get("result") if isinstance(raw, dict) and isinstance(raw.get("result"), dict) else raw
    if not isinstance(data, dict):
        return None
    if name == "image_export":
        return (data.get("export_pixels") or {}).get("to_design")
    if name == "video_export":
        return data.get("from_version")
    if name == "scene_render":
        return data.get("scene_version")
    return data.get("version")


def from_tool(name: str, params: Dict[str, Any], raw: Any) -> List[Dict[str, Any]]:
    """Defects in ONE tool result. Unknown tools and failed calls give none."""
    data = raw.get("result") if isinstance(raw, dict) and isinstance(raw.get("result"), dict) else raw
    if not isinstance(data, dict):
        return []
    plate = measured_plate(name, params, raw)
    version = measured_version(name, raw)
    out: List[Dict[str, Any]] = []
    if name == "page_check" and data.get("ok") is not False:
        for view in data.get("views") or []:
            size = view.get("size")
            reading = view.get("observation")
            if isinstance(reading, dict) and reading.get("passed") is False:
                # A missing or ambiguous selector cannot establish a text mismatch.
                measured = "text" in reading and bool(reading.get("expected"))
                out.append(_rec(plate, version, name, {"viewport": size, "selector": reading.get("observe")},
                                "visible_text", reading.get("text", reading.get("error")),
                                reading.get("expected") or "one visible element", "medium" if measured else "low"))
                if not measured:
                    out[-1]["probe_only"] = True
                out[-1]["probe_scope"] = _probe_scope(size, reading, "visible_text")
            inter = view.get("interaction") or {}
            if inter and inter.get("passed") is False and (inter.get("matches") or 1) > 1:
                # The observe selector matched several elements: the probe could not measure
                # the claim (iris-484: observe "p" on a page with two paragraphs opened a
                # revision of a page that was right). A probe fault, not a page fault.
                out.append(_rec(plate, version, name, {"viewport": size, "selector": inter.get("observe")},
                                "probe_selector", f"{inter['matches']} elements match", 1, "low"))
            elif inter and inter.get("passed") is False:
                out.append(_rec(plate, version, name, {"viewport": size, "selector": inter.get("observe")},
                                "interaction", inter.get("after") or inter.get("error"),
                                inter.get("expected") or (params or {}).get("expected_text"), "high"))
                # A target that already showed the expected text cannot
                # establish a transition. Keep the failed check visible, but
                # never manufacture an interaction to satisfy this probe.
                before = " ".join(str(inter.get("before") or "").split())
                if (before and before == inter.get("after") and
                        before == " ".join(str(inter.get("expected") or "").split())):
                    out[-1]["probe_only"] = True
            if inter and inter.get("passed") is False:
                out[-1]["probe_scope"] = _probe_scope(size, inter)
            if view.get("errors"):
                out.append(_rec(plate, version, name, {"viewport": size}, "script_errors",
                                len(view["errors"]), 0, "high"))
            if view.get("overflow_x"):
                wide = "; ".join(str(x) for x in view.get("too_wide") or [])
                out.append(_rec(plate, version, name, {"viewport": size}, "horizontal_overflow", True,
                                f"no sideways scrolling. Too wide: {wide}" if wide else False, "medium"))
        for issue in (data.get("accessibility") or [])[:4]:
            out.append(_rec(plate, version, name, {}, "accessibility", issue, None, "low"))
    elif name == "video_export":
        plate = str(params.get("object_id") or plate)
        for problem in data.get("problems") or data.get("fix") or []:
            text = str(problem)
            measure = ("duration" if "duration" in text else "audio" if "audio" in text
                       else "loudness" if "LUFS" in text or "loudness" in text
                       else "black_picture" if "black" in text else "export_check")
            out.append(_rec(plate, version, name, {}, measure, text, None,
                            "high" if measure in ("duration", "audio") else "medium"))
        critic = data.get("critic") or {}
        if critic.get("lint_areas"):
            for n in critic["lint_areas"][:6]:
                area = str(n.get("area") or "")
                out.append(_rec(plate, version, name, {"area": area}, "lint", n.get("finding"), n.get("fix"),
                                "medium" if area in READING_LINTS else "low"))
        else:
            for finding in (critic.get("lints") or [])[:3]:
                out.append(_rec(plate, version, name, {}, "lint", finding, None, "low"))
    elif name == "image_export":
        # The marks belong to the DESIGN (object_id) at the design version this render
        # came from; data["plate"]/["version"] name the render copy, which nobody edits.
        delta = data.get("export_pixels") or {}
        if (delta.get("status") == "identical" and delta.get("from_design") is not None
                and delta.get("from_design") != delta.get("to_design")):
            out.append(_rec(plate, version, name, {"from_version": delta.get("from_design")},
                            "pixel_change", "identical", "changed", "medium"))
        for c in (data.get("cut_text") or [])[:4]:
            out.append(_rec(plate, version, name, {"layers": [c.get("name")]}, "cut_text",
                            f"the {' and '.join(c.get('sides') or [])} edge cuts {c.get('text')!r}",
                            f"the whole text inside the picture: layer {c.get('layer')} fits at {c.get('fits')}",
                            "medium"))
        lap = data.get("overlap") or {}
        shared = lap.get("pixels")
        if isinstance(shared, int) and shared > 0:
            # Anti-aliased edges of two touching layers share a few pixels at alpha >= 128.
            # Below 1 % of the smaller layer it is a touch, not a collision: advice only - unless
            # the letters reach into each other (depth, see imagecomp._ink_depth). Looked at
            # 2026-12-15: 0.212 (iris-523, 0.97 % shared) and 0.096 both collide; every poster
            # that reads well measures 0.
            smaller = min([p for p in (lap.get("layer_pixels") or []) if p] or [shared])
            out.append(_rec(plate, version, name,
                            {"layers": lap.get("layers"), "front": lap.get("front"),
                             "bounds": lap.get("bounds_xyxy")},
                            "overlap_pixels", shared, 0,
                            "medium" if shared >= 0.01 * smaller
                            or float(lap.get("depth") or 0) >= COLLISION_DEPTH else "low"))
    elif name == "board_blueprint" and is_measurement(name, params):
        # Claim-to-evidence rows of the video against its blueprint: a missing promise is
        # broken work, a changed one is a defect until repaired or re-planned with a reason.
        for r in [r for r in data.get("rows") or [] if r.get("status") in ("missing", "changed")][:DEFECTS_MAX]:
            out.append(_rec(plate, version, name, {"claim": r.get("claim")}, "blueprint_row",
                            r.get("found"), r.get("planned"), "high" if r["status"] == "missing" else "medium"))
    elif name == "scene_render":
        inspection = data.get("inspection") or {}
        status = data.get("status") or inspection.get("status")
        if status == "incomplete":
            out.append(_rec(plate, version, name, {}, "inspection", "incomplete", "complete", "medium"))
        # Owner 2026-12-15: texture stretch is a scene defect. The render measures, per mapped
        # texture, how many screen pixels one texel covers at the most magnified visible
        # sample; above 1 the picture is up-scaled. 2 or more is plainly soft (medium, it opens
        # a revision); between 1 and 2 is advice (low).
        for row in inspection.get("texts") or []:
            seen = row.get("visible")
            if not isinstance(seen, (int, float)) or (seen >= TEXT_VISIBLE_MIN and not row.get("flush")):
                continue
            ways = [f"{how} at position {row[k]}" for k, how in (("clear_at", "clear of it"), ("in_front_at", "in front"))
                    if row.get(k)]
            out.append(_rec(plate, version, name, {"object": row.get("object_id")}, "hidden_text",
                            f"{row.get('text')!r} can be seen, but it lies on another object in the same plane"
                            if seen >= TEXT_VISIBLE_MIN else
                            f"only {round(seen * 100)} % of {row.get('text')!r} can be seen, another object covers it"
                            if row.get("drawn") else f"{row.get('text')!r} cannot be seen, it is outside the picture",
                            "every letter visible, and off the other object or clearly in front of it" + (f": {row.get('object_id')} fits {' or '.join(ways)}" if ways else ""),
                            "medium"))
        peak = inspection.get("peak") if isinstance(inspection.get("peak"), dict) else {}
        ppt = peak.get("pixels_per_texel")
        if isinstance(ppt, (int, float)) and ppt > 1:
            rec = _rec(plate, version, name, {"object": peak.get("object_id"), "map": peak.get("field")},
                       "texture_stretch", round(float(ppt), 2), 1,
                       "medium" if ppt >= TEXTURE_STRETCH_MAX else "low")
            # Owner 2026-12-15: an edit cannot add detail a small picture does not have, so this
            # mark is REPORTED with the size that would be sharp - it opens no revision
            # (iris-501/502: the revision explored files, made no edit and closed).
            src = peak.get("source")
            if (isinstance(src, (list, tuple)) and len(src) == 2
                    and all(isinstance(v, (int, float)) and v > 0 for v in src)):
                rec["needs"] = (f"a source image of at least {math.ceil(src[0] * ppt)}x"
                                f"{math.ceil(src[1] * ppt)} px (now {int(src[0])}x{int(src[1])})")
            else:
                rec["needs"] = f"a source image about {math.ceil(ppt)} times larger per side"
            out.append(rec)
    return out[:DEFECTS_MAX]


def call_plate(call: Dict[str, Any]) -> str:
    """The plate a recorded call measured. A node's call record keeps only some argument
    keys (object_id is not one), so read the address from args or the call's target."""
    plate = str((call.get("args") or {}).get("object_id") or "")
    if not plate:
        target = str(call.get("target") or "").split(" ")[0]
        plate = target if target.startswith("obj:") else ""
    return plate


def measure_scope(name: str, params: Dict[str, Any], raw=None) -> str:
    """What part of a plate one measurement covers, when it covers only a part: an
    image_export overlap looks at ONE layer pair. Two pairs are two measurements - a clean
    second pair must not close a collision in the first."""
    if name == "video_export" and isinstance(raw, dict):
        data = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        if isinstance(data.get("critic"), dict) and data["critic"].get("unavailable"):
            return "incomplete"
    pair = (params or {}).get("overlap") if name == "image_export" else None
    return "overlap:" + "|".join(sorted(str(x) for x in pair)) if isinstance(pair, list) and pair else ""


def _probe_scope(size, probe, kind="interaction"):
    import hashlib
    import json

    fields = [probe.get(k) for k in ("click", "observe", "expected")]
    return kind + ":" + str(size) + ":" + hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def page_scopes(data):
    """Use returned viewports, including clean ones. Layout alone cannot clear a click."""
    scopes = []
    for view in data.get("views") or ():
        if not isinstance(view, dict) or not view.get("size"):
            continue
        size = str(view["size"])
        scopes.append("layout:" + size)
        probe = view.get("interaction")
        if isinstance(probe, dict) and probe.get("observe"):
            scopes.append(_probe_scope(size, probe))
        reading = view.get("observation")
        if isinstance(reading, dict) and reading.get("observe"):
            scopes.append(_probe_scope(size, reading, "visible_text"))
    return scopes


def open_defects(calls: Iterable[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """The LATEST measurement per (plate, tool, scope) decides; an earlier one it superseded does not."""
    latest: Dict[tuple, List[Dict[str, Any]]] = {}
    for call in calls or []:
        if not isinstance(call, dict) or "defects" not in call:
            continue
        key = (call.get("measured_plate") or call_plate(call), call.get("tool"), call.get("measure_scope") or "")
        if key[1:] == ("video_export", ""):
            latest.pop(key[:2] + ("incomplete",), None)
        if "page_scopes" in call:
            # A later desktop-only report says nothing about a phone.
            for scope in call["page_scopes"]:
                latest[key[:2] + (scope,)] = []
            for defect in call.get("defects") or ():
                scope = defect_scope(defect)
                if scope:
                    latest.setdefault(key[:2] + (scope,), []).append(defect)
            continue
        for other in latest:            # cut text is read on the WHOLE picture, whatever pair was asked
            if other[:2] == key[:2] and other != key:
                latest[other] = [d for d in latest[other] if d.get("measure") != "cut_text"]
        latest[key] = list(call.get("defects") or [])
    by_plate: Dict[str, List[Dict[str, Any]]] = {}
    for (plate, _tool, _scope), defects in latest.items():
        serious = [d for d in defects if SEVERITY.get(d.get("severity"), 0) >= SEVERITY["medium"]]
        if serious and plate:
            by_plate.setdefault(plate, []).extend(serious)
    return by_plate


def final_marks(logs: Iterable[Iterable[Dict[str, Any]]]) -> List[Dict[str, str]]:
    """Every serious mark still open at the end of a run, for the reply. The logs are read
    TOGETHER in plan order, so a later step's re-measurement closes an earlier mark; the same
    mark is one entry. Each entry has "line" (evidence for the reply writer), "say" (one plain
    sentence for the user), "word" (what a reply that names it contains) and "needs" (set only
    when the user must supply something). Owner 2026-12-15: report it - a mark is never dropped
    (iris-501/502 hid a soft texture; iris-504 hid a text collision its revision never edited)."""
    calls = [c for log in (logs or []) for c in (log or [])]
    out = []
    for plate, defects in open_defects(calls).items():
        seen = set()
        for d in defects:
            if _key(d) in seen:
                continue
            seen.add(_key(d))
            where = d.get("where") or {}
            needs = str(d.get("needs") or "")
            m = d.get("measure")
            if m == "visible_text" and d.get("probe_only"):
                say = f"Could not verify one visible text target on {where.get('viewport')}."
                word = "unverified"
            elif d.get("probe_only"):
                say = (f"The {where.get('viewport')} view already showed the expected text. "
                       "The click remains unverified.")
                word = "unverified"
            elif m == "texture_stretch":
                say = (f"The picture on {where.get('object') or 'an object'} is stretched "
                       f"({d.get('observed')} screen pixels per image pixel), so it looks soft; "
                       f"for a sharp result send {needs}.")
                size = re.search(r"\d+x\d+", needs)
                word = size.group(0) if size else "larger"
            elif m == "overlap_pixels" and isinstance(where.get("layers"), list):
                say = (f"{' and '.join(str(x) for x in where['layers'])} still overlap "
                       f"({d.get('observed')} shared pixels).")
                word = "overlap"
            elif m == "cut_text":
                say = f"In the picture, {d.get('observed')}."
                word = "cut"
            elif m == "hidden_text":
                say = f"In the scene, {d.get('observed')}."
                word = "seen"
            elif m == "horizontal_overflow":
                say = f"The page still scrolls sideways at {where.get('viewport') or 'some widths'}."
                word = "sideways"
            else:
                say = (f"{str(m).replace('_', ' ')} on {plate} is still open (observed "
                       f"{d.get('observed')}, expected {d.get('expected')})"
                       + (f"; it needs {needs}." if needs else "."))
                word = str(m).replace("_", " ")
            out.append({"line": f"{plate} {_describe(d)}" + (f"; needs {needs}" if needs else ""),
                        "say": say, "word": word, "needs": needs})
    return out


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


def _key(d: Dict[str, Any]) -> str:
    where = ",".join(f"{k}={v}" for k, v in sorted((d.get("where") or {}).items()) if k != "bounds")
    if d.get("measure") == "visible_text":
        return f"{d.get('tool')}|{defect_scope(d)}"
    return f"{d.get('tool')}|{d.get('measure')}|{where}"


def named_layers(defects: List[Dict[str, Any]]) -> Optional[List[str]]:
    """The layers the marks name, or None when any mark names none (a page overflow, a video
    lint area): then the revision's fix cannot be told from a side effect by layer."""
    out: List[str] = []
    for d in defects or []:
        layers = (d.get("where") or {}).get("layers")
        if not isinstance(layers, list) or not layers:
            return None
        out += [str(x) for x in layers]
    return out or None


def changed_neighbors(before_body: Any, after_body: Any, named: List[str]) -> Optional[List[str]]:
    """Layers that differ between two versions of a layered plate and that no mark named
    (D41 step 4: "unchanged neighbors are compared against the pinned previous version").
    None when either body is not a layered program."""
    import json

    try:
        a, b = json.loads(before_body), json.loads(after_body)
    except (TypeError, ValueError):
        return None
    la, lb = (a.get("layers") if isinstance(a, dict) else None), (b.get("layers") if isinstance(b, dict) else None)
    if not isinstance(la, list) or not isinstance(lb, list):
        return None

    def key(ly):
        return str(ly.get("id") or ly.get("name"))

    old = {key(x): x for x in la if isinstance(x, dict)}
    new = {key(x): x for x in lb if isinstance(x, dict)}
    named_set = set(named)
    out = []
    for k in sorted(set(old) | set(new)):
        if old.get(k) == new.get(k):
            continue
        ly = new.get(k) or old.get(k)
        if k in named_set or str(ly.get("name")) in named_set:
            continue
        out.append(str(ly.get("name") or k))
    return out


def defect_scope(d: Dict[str, Any]) -> str:
    """The measure_scope of the call that can see this defect again (see measure_scope)."""
    where = d.get("where") or {}
    if d.get("tool") == "page_check" and where.get("viewport"):
        size = str(where["viewport"])
        if d.get("measure") in ("interaction", "probe_selector", "visible_text"):
            return d.get("probe_scope") or "interaction:" + size + ":" + str(where.get("selector"))
        return "layout:" + size
    layers = (d.get("where") or {}).get("layers") if d.get("measure") == "overlap_pixels" else None
    return "overlap:" + "|".join(sorted(str(x) for x in layers)) if isinstance(layers, list) and layers else ""


def revision_outcome(plate: str, before: Dict[str, Any], after: List[Dict[str, Any]],
                     measured: bool, after_version: Any,
                     measured_scopes: Optional[set] = None,
                     neighbors: Optional[List[str]] = None) -> Dict[str, Any]:
    """Compare a revision's re-measurement with the marks it was asked to fix (T17.4).

    before = {"version": n, "defects": [...]} from the revision goal; after = the serious
    defects of the latest measurement on the same plate (same tools, same parameters).
    verdict: better (some fixed, none new), worse (new marks and none fixed), mixed,
    same (nothing fixed, nothing new), unchanged (no new version - no edit, so nothing
    fixed), unmeasured (the step never measured again)."""
    old = {_key(d): d for d in before.get("defects") or []}
    # An inconclusive probe cannot clear an existing interaction defect
    # or make a layout correction count as a regression.
    new = {_key(d): d for d in after or [] if not d.get("probe_only") or _key(d) in old}
    v0 = before.get("version")
    # A mark the re-measurement did not look at is neither fixed nor open (iris-488: a
    # full export without the overlap pair turned a collision into "fixed").
    # Cut text is read on the whole picture by EVERY image_export, whatever pair it was asked
    # for (iris-523 fixed it, and the result said "not measured again").
    tools_run = {t for t, _ in measured_scopes or ()}
    unseen = set() if measured_scopes is None else {
        k for k, d in old.items() if (d.get("tool"), defect_scope(d)) not in measured_scopes
        and not (d.get("measure") == "cut_text" and d.get("tool") in tools_run)}
    if unseen and len(unseen) == len(old):
        measured = False
    # No new version means no edit, measured again or not: every mark is still open
    # (iris-501: x3 made no edit and never re-rendered; "not measured again" read as unknown).
    unchanged = v0 is not None and after_version is not None and str(after_version) == str(v0)
    if unchanged:
        # No new version: nothing was edited, so nothing can be fixed (iris-483 called a
        # probe-less re-check of the same v3 "better").
        verdict = "unchanged"
    elif not measured:
        verdict = "unmeasured"
    else:
        fixed_n, new_n = len(old.keys() - new.keys() - unseen), len(new.keys() - old.keys())
        verdict = ("better" if fixed_n and not new_n else "worse" if new_n and not fixed_n
                   else "mixed" if fixed_n else "same")
    pairs = []
    for k, d in old.items():
        still = new.get(k)
        label = _describe(d).split(": observed")[0]
        if unchanged:
            pairs.append(f"{label}: still open, v{v0} observed {d.get('observed')}; no edit made")
        elif not measured or k in unseen:
            pairs.append(f"{label}: v{v0} observed {d.get('observed')}; not measured again")
        elif still:
            pairs.append(f"{label}: still open, v{v0} {d.get('observed')} -> v{after_version} {still.get('observed')}")
        else:
            pairs.append(f"{label}: fixed, v{v0} {d.get('observed')} -> v{after_version} as expected")
    for k in ([] if unchanged else new.keys() - old.keys()):
        pairs.append(f"{_describe(new[k])}: NEW on v{after_version}")
    if verdict == "better" and neighbors:
        verdict = "mixed"   # the marks are fixed, but parts nobody marked changed too
    if neighbors:
        pairs.append(f"also changed, not marked: {', '.join(neighbors[:5])}")
    elif neighbors is not None:
        pairs.append("unmarked layers unchanged")
    text = (f"revision {plate}@v{v0} -> {plate}@v{after_version}: {verdict}. " + "; ".join(pairs))[:900]
    return {"verdict": verdict, "pairs": pairs, "text": text, "before_version": v0,
            "after_version": after_version}
