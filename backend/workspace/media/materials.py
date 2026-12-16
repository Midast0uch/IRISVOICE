"""Materials and lights for the 3D scene plate: recipes an agent can read, change and keep.

A material is a small recipe, not a picture: {preset, tint, tile, roughness, ... , maps{}}. The
shelf gives starting points: pictured surfaces (resources/materials, Poly Haven, CC0) and
plain recipes with no pictures at all (glass, chrome, plastic ...). Any field overrides the
preset. `maps` swaps one picture for the agent's own (a media: name or a plate, so a colour
map can be edited in image_edit or drawn by a code plate) or drops it with "none".

An agent keeps a version with board_library op=save kind=material; its own pictures are kept
with it (library:<sha>), so it works on every board. `expand` copies a saved recipe into the
scene when it is used, so a later change to the library never changes a finished scene. The
base shelf itself is read-only.
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

DIR = Path(__file__).resolve().parents[3] / "resources" / "materials"
MAPS = ("color", "normal", "roughness", "ao", "metalness", "height")
REFS = ("media:", "obj:", "material:", "library:", "data:image/")
# field -> (low, high): every number a recipe may set
NUMBERS = {"roughness": (0, 1), "metalness": (0, 1), "clearcoat": (0, 1), "clearcoat_roughness": (0, 1),
           "transmission": (0, 1), "ior": (1, 2.333), "thickness": (0, 10), "attenuation_distance": (0.01, 100),
           "sheen": (0, 1), "sheen_roughness": (0, 1), "iridescence": (0, 1), "anisotropy": (0, 1),
           "normal_strength": (0, 5), "ao_strength": (0, 2), "relief": (-5, 5), "rotate": (-360, 360),
           "reflection": (0, 4)}
COLORS = ("tint", "attenuation_color", "sheen_color")
# Recipes with no pictures: light and reflections do the work.
PLAIN: Dict[str, Dict[str, Any]] = {
    "glass": {"name": "Clear glass", "tags": ["glass", "window", "bottle", "clear"],
              "start": {"color": "#ffffff", "transmission": 1, "roughness": 0.02, "ior": 1.5, "thickness": 0.3,
                        "metalness": 0}},
    "frosted-glass": {"name": "Frosted glass", "tags": ["glass", "soft", "screen", "blur"],
                      "start": {"color": "#ffffff", "transmission": 1, "roughness": 0.45, "ior": 1.45,
                                "thickness": 0.3, "metalness": 0}},
    "tinted-glass": {"name": "Deep coloured glass", "tags": ["glass", "bottle", "colour", "amber"],
                     "start": {"color": "#ffffff", "transmission": 1, "roughness": 0.03, "ior": 1.5, "thickness": 0.8,
                               "metalness": 0, "attenuation_color": "#d9822b", "attenuation_distance": 0.6}},
    "water": {"name": "Still water", "tags": ["water", "liquid", "pool", "clear"],
              "start": {"color": "#eaf7ff", "transmission": 1, "roughness": 0.04, "ior": 1.33, "thickness": 1,
                        "metalness": 0, "attenuation_color": "#3f9fc4", "attenuation_distance": 2}},
    "chrome": {"name": "Chrome", "tags": ["metal", "mirror", "car", "shiny"],
               "start": {"color": "#f2f4f7", "metalness": 1, "roughness": 0.04}},
    "brushed-steel": {"name": "Brushed steel", "tags": ["metal", "steel", "kitchen", "satin"],
                      "start": {"color": "#c3c7cc", "metalness": 1, "roughness": 0.34, "anisotropy": 0.8}},
    "gold": {"name": "Polished gold", "tags": ["metal", "gold", "jewel", "warm"],
             "start": {"color": "#ffc861", "metalness": 1, "roughness": 0.18}},
    "copper": {"name": "Satin copper", "tags": ["metal", "copper", "warm", "satin"],
               "start": {"color": "#e08a62", "metalness": 1, "roughness": 0.28}},
    "car-paint": {"name": "Car paint under clear coat", "tags": ["paint", "car", "gloss", "product"],
                  "start": {"color": "#a3122a", "metalness": 0.45, "roughness": 0.42, "clearcoat": 1,
                            "clearcoat_roughness": 0.03}},
    "ceramic": {"name": "Glazed ceramic", "tags": ["ceramic", "cup", "glaze", "white"],
                "start": {"color": "#f4f1ea", "metalness": 0, "roughness": 0.38, "clearcoat": 0.9,
                          "clearcoat_roughness": 0.06}},
    "soft-plastic": {"name": "Soft matte plastic", "tags": ["plastic", "toy", "matte", "product"],
                     "start": {"color": "#3d7bfd", "metalness": 0, "roughness": 0.55}},
    "rubber": {"name": "Black rubber", "tags": ["rubber", "tyre", "matte", "dark"],
               "start": {"color": "#16171a", "metalness": 0, "roughness": 0.92}},
    "satin-cloth": {"name": "Satin cloth", "tags": ["fabric", "cloth", "shine", "soft"],
                    "start": {"color": "#7a3b8f", "metalness": 0, "roughness": 0.5, "sheen": 1, "sheen_roughness": 0.25,
                              "sheen_color": "#f0d4ff"}},
    "soap-film": {"name": "Soap film", "tags": ["rainbow", "bubble", "iridescent", "thin"],
                  "start": {"color": "#ffffff", "metalness": 0, "roughness": 0.05, "transmission": 0.95,
                            "thickness": 0, "iridescence": 1}},
}


@functools.lru_cache(maxsize=1)
def index() -> Dict[str, Any]:
    """The fetched shelf; empty when scripts/fetch_material_library.py has not run."""
    try:
        return json.loads((DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"materials": {}, "lights": {}}


def pictured() -> Dict[str, Dict[str, Any]]:
    return index().get("materials") or {}


def lights() -> Dict[str, Dict[str, Any]]:
    return index().get("lights") or {}


def light_path(name: str) -> Optional[Path]:
    entry = lights().get(name)
    path = DIR / entry["file"] if entry else None
    return path if path and path.is_file() else None


def shelf() -> Dict[str, Dict[str, Any]]:
    """id -> library item for every base material and light, in board_library's shape."""
    out = {}
    for mid, m in {**PLAIN, **pictured()}.items():
        maps = m.get("maps") or {}
        about = f"{m['name']} for any 3D object, " + (
            f"with {', '.join(maps)} pictures; one tile is {max(0.8, m['tile_m'])} units wide" if maps else "made of light only, no pictures")
        out[mid] = {
            "id": mid, "kind": "material", "name": m["name"], "tags": m["tags"], "styles": [], "made_by": "base",
            "description": about, "tool": "scene_edit", "params": {"material": {"preset": mid}}, "starts_as": m["start"],
            **({"maps": {k: f"material:{mid}/{k}" for k in maps}, "tile": max(0.8, m["tile_m"]), "source": m["page"],
                "license": "CC0"} if maps else {}),
            "notes": (f"Use it as material={{preset: '{mid}'}} and override anything: color (paint over it, "
                      "its relief stays), tint (a glaze: multiplies, so it only darkens), tile, rotate, roughness, "
                      "normal_strength, relief, clearcoat, sheen, maps={color: your media: name or plate}. Keep your version "
                      "with op=save item={id, kind: 'material', name, description, tags, tool: 'scene_edit', "
                      "params: {material: {preset, ...}}}.")}
    for lid, li in lights().items():
        out["light-" + lid] = {
            "id": "light-" + lid, "kind": "light", "name": li["name"], "tags": ["light", *li["tags"]], "styles": [],
            "made_by": "base", "description": f"{li['name']}: lights the whole scene and shows in its reflections",
            "tool": "scene_edit", "params": {"op": "settings", "environment": f"light:{lid}"}, "source": li["page"],
            "license": "CC0",
            "notes": "environment_intensity, environment_rotation (degrees) and environment_show (backdrop) change it."}
    return out


def picture_path(ref: str) -> Optional[Path]:
    """The file behind material:<id>/<map> or library:<sha>.<ext>."""
    ref = str(ref)
    if ref.startswith("library:") and re.fullmatch(r"library:[a-f0-9]{64}\.(?:png|jpg|webp)", ref):
        from backend.workspace.library import user_dir

        path: Optional[Path] = user_dir() / "pictures" / ref[8:]
    else:
        m = re.fullmatch(r"material:([a-z0-9-]+)/([a-z]+)", ref)
        entry = ((pictured().get(m.group(1)) or {}).get("maps") or {}).get(m.group(2)) if m else None
        path = DIR / entry["file"] if entry else None
    return path if path and path.is_file() else None


def is_base(name: Any) -> bool:
    return name in PLAIN or name in pictured()


def expand(recipe: Dict[str, Any], saved: Dict[str, Dict[str, Any]], depth: int = 0) -> Dict[str, Any]:
    """A recipe whose preset is a saved one becomes base preset + fields, so the scene keeps
    this version whatever happens to the library later."""
    name = recipe.get("preset")
    if not name or is_base(name):
        return recipe
    item = saved.get(str(name))
    if not item or item.get("kind") != "material" or depth > 4 or not (item.get("params") or {}).get("material"):
        own = [k for k, v in saved.items() if v.get("kind") == "material" and v.get("made_by") != "base"]
        raise ValueError(f"no material {name!r}; one of {sorted([*PLAIN, *pictured(), *own])}")
    inner = expand(dict(item["params"]["material"]), saved, depth + 1)
    out = {**inner, **{k: v for k, v in recipe.items() if k != "preset"}}
    if inner.get("maps") or recipe.get("maps"):
        out["maps"] = {**(inner.get("maps") or {}), **(recipe.get("maps") or {})}
    out["made_from"] = f"{name}@v{item.get('version') or 1}"
    return out


def resolve(recipe: Dict[str, Any]) -> Dict[str, Any]:
    """Every value the renderer needs: the preset's start, then this recipe's own fields."""
    name = recipe.get("preset")
    if not name and not recipe.get("maps"):
        return recipe
    base = PLAIN.get(name) or pictured().get(name) or {}
    out = {"tile": max(0.8, base.get("tile_m", 1)), **(base.get("start") or {}), **{k: v for k, v in recipe.items() if k != "maps"}}
    maps = {k: f"material:{name}/{k}" for k in base.get("maps") or {}}
    maps.update(recipe.get("maps") or {})
    out["maps"] = {k: v for k, v in maps.items() if v and v != "none"}
    if recipe.get("color") and base.get("maps") and not (recipe.get("maps") or {}).get("color"):
        # Paint: the preset's own colour picture goes, its relief stays. `color` did nothing here, and a tint
        # only multiplies: dark green on a photo of dark brick is black (iris-545, 553, 560).
        out["maps"].pop("color", None)
        out["color"] = recipe["color"]
    elif out["maps"].get("color"):        # a pictured colour is tinted
        out["color"] = recipe.get("tint") or recipe.get("color") or "#ffffff"
    elif recipe.get("tint"):
        out["color"] = recipe["tint"]
    for key in ("roughness", "metalness"):
        if key in out["maps"]:            # the picture holds the value; a number scales it
            out[key] = recipe.get(key, 1)
    if not float(out.get("relief") or 0):
        out["maps"].pop("height", None)   # height moves the surface only when relief asks for it
    return out


def check(recipe: Dict[str, Any], path: str, *, known: bool = True) -> List[str]:
    errs = []
    for key, (lo, hi) in NUMBERS.items():
        v = recipe.get(key)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi):
            errs.append(f"{path}.{key}: expected {lo}..{hi}")
    for key in COLORS:
        if recipe.get(key) is not None and not re.fullmatch(r"#(?:[0-9a-fA-F]{3}){1,2}", str(recipe[key])):
            errs.append(f"{path}.{key}: a colour #rrggbb")
    tile = recipe.get("tile")
    if tile is not None:
        sizes = tile if isinstance(tile, list) and len(tile) == 2 else [tile]
        if not all(isinstance(t, (int, float)) and not isinstance(t, bool) and 0.01 <= t <= 1000 for t in sizes):
            errs.append(f"{path}.tile: the width of one tile in scene units (0.01..1000), or [width, height]")
    maps = recipe.get("maps")
    if maps is not None and not isinstance(maps, dict):
        errs.append(f"{path}.maps: an object of {list(MAPS)}")
    elif maps:
        for key, ref in maps.items():
            if key not in MAPS:
                errs.append(f"{path}.maps.{key}: one of {list(MAPS)}")
            elif ref and ref != "none" and not str(ref).startswith(REFS):
                errs.append(f"{path}.maps.{key}: a media: name, a picture plate, or none")
    name = recipe.get("preset")
    if known and name and not is_base(name):
        errs.append(f"{path}.preset {name!r}: not on the shelf (board_library op=list kind=material)")
    return errs
