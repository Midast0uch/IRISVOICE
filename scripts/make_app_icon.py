"""Draw the IRIS app icon from the XurOrb design (docs/Design/XurOrb-Design.md): three concentric particle shells
(105% / 70% / 42%), depth-aware alpha, a cyan glow on a transparent background. Writes a 1024 px PNG; then
`npx tauri icon <png>` makes every size Tauri needs (src-tauri/icons).

    .venv/Scripts/python.exe scripts/make_app_icon.py [out.png]
"""
from __future__ import annotations

import math
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

SIZE = 1024
GLOW = (0, 212, 255)        # the default glowColor (#00d4ff)
CORE = (190, 245, 255)
random.seed(7)              # the same icon every run


def shell(draw: ImageDraw.ImageDraw, radius: float, count: int, dot: float, tilt: float, phase: float) -> None:
    """One particle shell: points on a sphere seen at a tilt; nearer points brighter and larger (depth-aware alpha)."""
    cx = cy = SIZE / 2
    golden = math.pi * (3 - math.sqrt(5))
    for i in range(count):
        y = 1 - (i / (count - 1)) * 2
        r = math.sqrt(max(0.0, 1 - y * y))
        th = golden * i + phase
        x, z = math.cos(th) * r, math.sin(th) * r
        # tilt around the x axis
        y2 = y * math.cos(tilt) - z * math.sin(tilt)
        z2 = y * math.sin(tilt) + z * math.cos(tilt)
        depth = (z2 + 1) / 2                     # 0 back .. 1 front
        px, py = cx + x * radius, cy + y2 * radius
        a = int(90 + 165 * depth ** 1.3)
        s = dot * (0.45 + 0.75 * depth)
        col = tuple(int(GLOW[k] + (CORE[k] - GLOW[k]) * depth * 0.6) for k in range(3))
        draw.ellipse([px - s, py - s, px + s, py + s], fill=(*col, a))


def ring(draw: ImageDraw.ImageDraw, radius: float, width: float, alpha: int) -> None:
    c = SIZE / 2
    draw.ellipse([c - radius, c - radius, c + radius, c + radius], outline=(*GLOW, alpha), width=int(width))


def main(out: str) -> None:
    c = SIZE / 2
    base = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))

    # a dark round backdrop: the cyan reads on a light AND a dark desktop
    bd = ImageDraw.Draw(base)
    bd.ellipse([24, 24, SIZE - 24, SIZE - 24], fill=(6, 14, 26, 255))
    rim = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ring(ImageDraw.Draw(rim), c - 30, 6, 120)
    base = Image.alpha_composite(base, rim.filter(ImageFilter.GaussianBlur(3)))

    # a faint inner halo (kept inside the backdrop)
    halo = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse([c - 330, c - 330, c + 330, c + 330], fill=(*GLOW, 70))
    base = Image.alpha_composite(base, halo.filter(ImageFilter.GaussianBlur(60)))

    # the shells' silhouettes, very soft (XurOrb's shells read as layered rings)
    rings = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rings)
    R = 400
    for rr, al in ((R * 1.00, 170), (R * 0.67, 140), (R * 0.40, 120)):
        ring(rd, rr, 10, al)
    base = Image.alpha_composite(base, rings.filter(ImageFilter.GaussianBlur(5)))

    parts = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    pd = ImageDraw.Draw(parts)
    shell(pd, R * 1.00, 200, 11.0, 0.55, 0.0)    # outer shell
    shell(pd, R * 0.67, 130, 10.0, -0.35, 1.3)   # middle shell
    shell(pd, R * 0.40, 80, 9.5, 0.9, 2.1)      # inner shell

    glow = parts.filter(ImageFilter.GaussianBlur(12))
    base = Image.alpha_composite(base, glow)
    base = Image.alpha_composite(base, glow)
    base = Image.alpha_composite(base, parts)

    # a small bright core
    core = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(core).ellipse([c - 70, c - 70, c + 70, c + 70], fill=(*CORE, 220))
    base = Image.alpha_composite(base, core.filter(ImageFilter.GaussianBlur(22)))
    base.save(out)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "src-tauri/icons/xurorb-1024.png")
