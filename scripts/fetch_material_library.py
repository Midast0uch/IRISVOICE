"""Fetch the 3D starter shelf (materials and lights, Poly Haven, CC0) into resources/materials.

    python scripts/fetch_material_library.py            # fetch what is missing, write index.json
    python scripts/fetch_material_library.py --check    # verify every file against index.json

index.json is tracked: it holds the source URL and checksum of every file and how each base
material starts. The pictures are not tracked (about 50 MB). Owner approved 2026-12-16.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "resources" / "materials"
API = "https://api.polyhaven.com/"
AGENT = {"User-Agent": "iris-material-library"}
# our id: (Poly Haven id, name, tags, how it starts)
MATERIALS = {
    "oak": ("oak_veneer_01", "Light oak", ["wood", "furniture", "floor", "warm"], {"metalness": 0}),
    "rosewood": ("rosewood_veneer1", "Polished rosewood", ["wood", "furniture", "dark", "gloss"],
                 {"metalness": 0, "clearcoat": 0.4, "clearcoat_roughness": 0.2}),
    "worn-wood": ("wood_cabinet_worn_long", "Worn wooden boards", ["wood", "planks", "old", "rustic"], {"metalness": 0}),
    "brick": ("red_brick_03", "Red brick wall", ["brick", "wall", "building", "rough"], {"metalness": 0}),
    "concrete": ("concrete_floor_worn_001", "Worn concrete", ["concrete", "floor", "industrial", "grey"], {"metalness": 0}),
    "plaster": ("painted_plaster_wall", "Painted plaster wall", ["plaster", "wall", "interior", "matte"], {"metalness": 0}),
    "painted-metal": ("blue_metal_plate", "Painted blue metal", ["metal", "paint", "panel", "gloss"], {}),
    "tread-plate": ("metal_plate", "Steel tread plate", ["metal", "steel", "industrial", "floor"], {}),
    "rusty-metal": ("rusty_metal_02", "Rusty painted metal", ["metal", "rust", "old", "orange"], {}),
    "marble": ("marble_01", "Cream marble", ["marble", "stone", "floor", "polished"],
               {"metalness": 0, "clearcoat": 0.3, "clearcoat_roughness": 0.15}),
    "leather": ("brown_leather", "Brown leather", ["leather", "sofa", "bag", "warm"], {"metalness": 0}),
    "velvet": ("velour_velvet", "Red velvet", ["fabric", "cloth", "curtain", "soft"],
               {"metalness": 0, "sheen": 1, "sheen_roughness": 0.35, "sheen_color": "#ff9aa8"}),
    "denim": ("denim_fabric", "Blue denim", ["fabric", "cloth", "jeans", "woven"],
              {"metalness": 0, "sheen": 0.4, "sheen_roughness": 0.6}),
    "rock": ("rock_face_03", "Brown rock face", ["rock", "stone", "cliff", "nature"], {"metalness": 0}),
    "sand": ("aerial_beach_01", "Rippled sand", ["sand", "beach", "desert", "nature"], {"metalness": 0}),
    "grass": ("leafy_grass", "Leafy grass", ["grass", "lawn", "ground", "nature"], {"metalness": 0}),
}
LIGHTS = {
    "studio-softbox": ("studio_small_09", "Dark studio with soft boxes", ["studio", "product", "neutral"]),
    "studio-window": ("brown_photostudio_02", "Photo studio with windows", ["studio", "daylight", "soft"]),
    "fireplace": ("fireplace", "Room lit by a fire", ["indoor", "warm", "night", "cosy"]),
    "sunset": ("venice_sunset", "Sunset over a harbour", ["outdoor", "sunset", "warm"]),
    "city-night": ("shanghai_bund", "City lights at night", ["outdoor", "night", "city", "neon"]),
    "moonlight": ("kloppenheim_02", "Field under the moon", ["outdoor", "night", "blue", "calm"]),
    "overcast": ("overcast_soil_puresky", "Grey overcast sky", ["outdoor", "soft", "grey", "even"]),
    "sunny": ("kloofendal_48d_partly_cloudy_puresky", "Blue sky with clouds", ["outdoor", "day", "bright"]),
}
MAPS = {"color": ("diff",), "normal": ("nor_gl",), "roughness": ("rough",), "ao": ("ao",),
        "metalness": ("metal",), "height": ("disp",)}


def get(url: str, tries: int = 5) -> bytes:
    for n in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=60).read()
        except OSError:
            if n == tries - 1:
                raise
    return b""


def fetch(entry: dict, path: Path) -> dict:
    if not (path.is_file() and hashlib.md5(path.read_bytes()).hexdigest() == entry["md5"]):
        data = get(entry["url"])
        if hashlib.md5(data).hexdigest() != entry["md5"]:
            raise SystemExit(f"checksum differs: {entry['url']}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return {"file": path.relative_to(OUT).as_posix(), "url": entry["url"], "md5": entry["md5"], "bytes": entry["size"]}


def pick(files: dict, name: str) -> dict | None:
    """The 1k JPEG of one map. Fabrics name their colour maps 'col_1', 'Diffuse', 'coll1' ..."""
    for key, sizes in files.items():
        low = key.lower()
        hit = {"color": low in ("diffuse", "diff") or low.startswith(("col", "diff")), "normal": low == "nor_gl",
               "roughness": low.startswith("rough"), "ao": low == "ao", "metalness": low.startswith("metal"),
               "height": low.startswith("disp")}[name]
        got = sizes.get("1k", {}) if hit and isinstance(sizes, dict) else {}
        if got.get("jpg") or got.get("png"):
            return got.get("jpg") or got["png"]
    return None


def main() -> None:
    index = {"license": "CC0 1.0", "license_url": "https://polyhaven.com/license", "source": "Poly Haven",
             "materials": {}, "lights": {}}
    for mid, (src, name, tags, start) in MATERIALS.items():
        files, info = json.loads(get(API + "files/" + src)), json.loads(get(API + "info/" + src))
        maps = {}
        for m in MAPS:
            entry = pick(files, m)
            if entry:
                maps[m] = fetch(entry, OUT / mid / (m + Path(entry["url"]).suffix))
        size = info.get("dimensions") or [1000, 1000]
        index["materials"][mid] = {"name": name, "tags": tags, "page": f"https://polyhaven.com/a/{src}",
                                   "authors": sorted(info.get("authors") or {}), "tile_m": round(size[0] / 1000, 3),
                                   "start": start, "maps": maps}
        print(f"{mid:14s} {sum(x['bytes'] for x in maps.values()) / 1e6:5.1f} MB  {list(maps)}", flush=True)
    for lid, (src, name, tags) in LIGHTS.items():
        files, info = json.loads(get(API + "files/" + src)), json.loads(get(API + "info/" + src))
        got = fetch(files["hdri"]["1k"]["hdr"], OUT / "lights" / f"{lid}.hdr")
        index["lights"][lid] = {"name": name, "tags": tags, "page": f"https://polyhaven.com/a/{src}",
                                "authors": sorted(info.get("authors") or {}), **got}
        print(f"light {lid:14s} {got['bytes'] / 1e6:4.1f} MB", flush=True)
    (OUT / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")


def check() -> int:
    index = json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    files = [f for m in index["materials"].values() for f in m["maps"].values()] + list(index["lights"].values())
    bad = [f["file"] for f in files if not (OUT / f["file"]).is_file()
           or hashlib.md5((OUT / f["file"]).read_bytes()).hexdigest() != f["md5"]]
    print(f"{len(files)} files, {sum(f['bytes'] for f in files) / 1e6:.1f} MB, {len(bad)} missing or changed {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(check() if "--check" in sys.argv else main())
