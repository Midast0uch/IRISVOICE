"""Forge evaluates immutable solids. Only the caller can commit a successful result."""
import ast
import hashlib
import json
import math
import operator
import re
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Lock

from .schema import PROGRAM

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="forge")
_slots = BoundedSemaphore(2)
_cache = OrderedDict()
_lock = Lock()


def evaluate(program, project):
    if not _slots.acquire(blocking=False):
        raise ValueError("CAD workers busy. Retry when a part finishes.")
    try:
        future = _pool.submit(_evaluate, program, project)
    except Exception:
        _slots.release()
        raise
    future.add_done_callback(lambda _: _slots.release())
    try:
        return future.result(timeout=10)
    except TimeoutError as exc:
        raise ValueError("Forge exceeded 10 seconds. Simplify the feature tree.") from exc


def _number(v, variables, stack=()):
    if type(v) in (int, float):
        if not math.isfinite(v) or abs(v) > 1e6:
            raise ValueError("dimension outside +/- 1000000")
        return float(v)
    if not isinstance(v, str) or len(v) > 160 or len(stack) > 16:
        raise ValueError("expected a number or $variable expression")
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}

    def visit(n):
        if isinstance(n, ast.Constant) and type(n.value) in (float, int):
            return _number(n.value, variables)
        if isinstance(n, ast.Name) and n.id.startswith("var_"):
            key = n.id[4:]
            if key in stack or key not in variables:
                raise ValueError(f"missing or cyclic variable: {key}")
            variables[key] = _number(variables[key], variables, (*stack, key))
            return variables[key]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return (-1 if isinstance(n.op, ast.USub) else 1) * visit(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in ops:
            return _number(ops[type(n.op)](visit(n.left), visit(n.right)), variables)
        raise ValueError("use numbers, $variables, parentheses and + - * / only")

    return visit(ast.parse(v.strip().replace("$", "var_"), mode="eval").body)


def _evaluate(program, project):
    import jsonschema
    from .faces import groups

    if len(json.dumps(program, allow_nan=False)) > 128000:
        raise ValueError("program exceeds 128 KB")
    error = next(jsonschema.Draft7Validator(PROGRAM).iter_errors(program), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message[:160]}")
    parts, variables = program["parts"], dict(program.get("vars", {}))
    built, checks = {}, {}
    deadline = time.monotonic() + 9.8

    def resolve(v):
        return [resolve(x) for x in v] if isinstance(v, list) else _number(v, variables)

    def visit(node, path, stack):
        if len(checks) >= 512 or len(path) > 512 or time.monotonic() > deadline:
            raise ValueError(f"{path}: simplify the feature tree")
        if not isinstance(node, dict):
            raise ValueError(f"{path}: expected operation object")
        op, child = node.get("op"), node.get("of")
        if op == "ref":
            ref = node.get("part")
            if not isinstance(ref, str) or ref not in parts or ref in stack:
                raise ValueError(f"{path}: missing or cyclic part reference {ref}")
            return part(ref, stack)
        if op in ("union", "difference", "intersection", "hull"):
            if not isinstance(child, list) or len(child) < 2:
                raise ValueError(f"{path}.of: need at least two operands")
            children = [visit(x, f"{path}.of[{i}]", stack) for i, x in enumerate(child)]
        else:
            children = [visit(child, path + ".of", stack)] if child is not None else []
        try:
            attrs = {k: v for k, v in node.items() if k != "of"}
            for k in attrs.keys() - {"op", "name", "text", "center", "keep"}:
                attrs[k] = resolve(attrs[k])
            data = [project, path, attrs, [c[0] for c in children]]
            key = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
            with _lock:
                found = _cache.get(key)
                if found:
                    _cache.move_to_end(key)
            if not found:
                solid, origins = _build(attrs, children, path)
                check = _check(solid)
                found = (key, solid, origins, check)
                with _lock:
                    _cache[key] = found
                    while len(_cache) > 256 or sum(x[3]["triangles"] for x in _cache.values()) > 300000:
                        _cache.popitem(last=False)
            checks[path] = dict(found[3])
            return found
        except (ValueError, KeyError, TypeError, ArithmeticError, SyntaxError, RuntimeError, IndexError) as exc:
            raise ValueError(f"{path}: {exc}") from exc

    def part(name, stack):
        if name not in built:
            if not re.fullmatch(r"[\w -]{1,64}", name):
                raise ValueError("parts: use a short part name")
            built[name] = visit(parts[name], "parts." + name, (*stack, name))
        return built[name]

    results = {}
    for name in parts:
        _, solid, origins, check = part(name, ())
        mesh = solid.to_mesh()
        results[name] = (mesh, dict(check, faces=groups(mesh, origins)))
    return results, checks


def _check(solid):
    import manifold3d as m
    if solid.status() != m.Error.NoError:
        raise ValueError(str(solid.status()))
    volume = solid.volume()
    if solid.is_empty() or not math.isfinite(volume) or volume <= 0:
        raise ValueError("empty solid or non-positive volume")
    if solid.num_tri() > 120000:
        raise ValueError("part exceeds 120000 triangles")
    pieces = solid.decompose()
    return dict(watertight=True, volume_mm3=volume, components=len(pieces),
                genus=sum(x.genus() for x in pieces), bbox=list(solid.bounding_box()),
                triangles=solid.num_tri())


def _build(a, children, path):
    import manifold3d as m
    from .faces import primitive

    M = m.Manifold
    op = a["op"]
    center = a.get("center", False)
    if not isinstance(center, bool):
        raise ValueError("center must be true or false")
    solids = [x[1] for x in children]
    if sum(x[3]["triangles"] for x in children) > 240000:
        raise ValueError("combine fewer triangles")
    labels = {k: v for x in children for k, v in x[2].items()}
    if op in ("union", "difference", "intersection"):
        kind = {"union": m.OpType.Add, "intersection": m.OpType.Intersect, "difference": m.OpType.Subtract}
        if op == "difference":
            for i, x in enumerate(children[1:], 1):
                labels.update({k: f"hole {i}" for k in x[2]})
        return M.batch_boolean(solids, kind[op]), labels
    if op == "hull":
        solid = M.batch_hull(solids)
    elif op in ("translate", "scale", "rotate", "mirror"):
        if len(a["by"]) != 3:
            raise ValueError("by needs three coordinates")
        return getattr(solids[0], op)(a["by"]), labels
    elif op == "split":
        nx, ny, nz, distance = a["plane"]
        if not any((nx, ny, nz)) or a["keep"] not in ("above", "below"):
            raise ValueError("use a plane normal and keep above or below")
        return solids[0].split_by_plane([nx, ny, nz], distance)[a["keep"] == "below"], labels
    elif op in ("pattern_linear", "pattern_polar"):
        n = int(a["count"])
        if not 1 <= n <= 256 or n != a["count"] or n * solids[0].num_tri() > 120000:
            raise ValueError("reduce the pattern or simplify its source")
        copies = [solids[0].translate([i * v for v in a["step"]]) if op == "pattern_linear"
                  else solids[0].rotate([0, 0, i * a["angle"]]) for i in range(n)]
        return M.batch_boolean(copies, m.OpType.Add), labels
    elif children:
        raise ValueError(f"{op} does not accept operands")
    elif op == "box":
        solid = M.cube(a["size"], center)
    elif op in ("cylinder", "cone"):
        top = a.get("top_radius", 0) if op == "cone" else a["radius"]
        solid = M.cylinder(a["height"], a["radius"], top, 64, center)
    elif op == "sphere":
        solid = M.sphere(a["radius"], 64)
    elif op in ("extrude", "revolve", "text"):
        if op == "text":
            profile = _text(a["text"], a["size"])
        else:
            points = a["points"]
            if not 3 <= len(points) <= 512 or any(len(p) != 2 for p in points):
                raise ValueError("use 3 to 512 [x,y] points")
            profile = m.CrossSection([points], m.FillRule.EvenOdd)
        solid = M.revolve(profile, 64, a.get("angle", 360)) if op == "revolve" else M.extrude(profile, a["height"])
    else:
        raise ValueError(f"unknown operation {op}")
    if solid.is_empty():
        raise ValueError("empty primitive")
    solid = solid.as_original()
    return solid, primitive(solid, str(a.get("name") or path)[:100], op)


def _text(text, size):
    import os
    from pathlib import Path
    import manifold3d as m
    from fontTools.pens.basePen import BasePen
    from fontTools.ttLib import TTFont

    if not isinstance(text, str) or not 1 <= len(text) <= 80 or size <= 0:
        raise ValueError("use 1 to 80 characters and a positive text size")
    contours = []

    class Outline(BasePen):
        def _moveTo(self, p):
            contours.append([])
            self._lineTo(p)

        def _lineTo(self, p):
            contours[-1].append([(p[0] + offset) * scale, p[1] * scale])

        def _curveToOne(self, p1, p2, p3):
            p0 = self._getCurrentPoint()
            for i in range(1, 13):
                t = i / 12
                u = 1 - t
                self._lineTo([u**3*x + 3*u*u*t*y + 3*u*t*t*z + t**3*w for x,y,z,w in zip(p0,p1,p2,p3)])

    font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
    if not font.is_file():
        raise ValueError("text requires the system Arial font")
    with TTFont(font) as f:
        scale = size / f["head"].unitsPerEm
        offset = 0
        glyphs, cmap = f.getGlyphSet(), f.getBestCmap()
        for char in text:
            if ord(char) not in cmap:
                raise ValueError(f"missing character {char}")
            glyph = glyphs[cmap[ord(char)]]
            glyph.draw(Outline(glyphs))
            offset += glyph.width
    return m.CrossSection(contours, m.FillRule.NonZero)
