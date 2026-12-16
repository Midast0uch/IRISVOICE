# Established technology for every Workspace medium

Written 2026-12-16. Extends `pin_9a237fb073e6`; owner priority 4 in `pin_78467be46a74`: adopt
established technology before custom work. INSTALLED 2026-12-16 (owner approved):
FFmpeg 8.1.4 LGPL in `resources/ffmpeg`, `vl-convert-python` 1.9.0.post1, `build123d` 0.13.0 with
`bd-warehouse` 0.4.0. They have no agent tools yet. Poly Haven shelf (16 materials, 8 lights, 52 MB):
`scripts/fetch_material_library.py`, used by scene_edit (S199). The rest is not installed.

Rules for this list:
- Use what is already installed before adding anything.
- "Licence" is what a web search reported. Read the licence file itself before shipping.
- A library supplies parts. It does not supply a design: on 2026-12-15 the best posters used none.

| Medium | Already installed, use first | Best addition | Licence | Not for us |
| --- | --- | --- | --- | --- |
| Still image | `iris.layer` canvas code, library looks (ember-fox, amber-glass, night-transit), Tabler icons for small symbols | Our own small set of drawing examples; then selected Open Doodles | CC0 (newer packs may differ) | unDraw: no packs, no AI use. OpenMoji: share-alike |
| Motion graphics | Our motion kit (`iris-motion.js`), Framer Motion, three's LottieLoader | `dotlottie-web` to play Lottie files in plates and Reel | MIT | GSAP: free, but bans tools that build animation visually (T8.10) |
| Video edit | Reel on FFmpeg, `av`, OpenCV | None needed. Motion Canvas or Revideo only if Reel hits a limit | MIT | Remotion: paid licence above a small team |
| Music | `video_music`, librosa for beats | None needed now (ACE-Step dropped by the owner) | | |
| Sound design | `video_sound`, audio effect chain | Kenney audio packs as a starter shelf; Tone.js for composed sound | CC0; MIT | Freesound as a bulk source: licence differs per sound |
| Voice | Piper, pocket-tts | None needed now | check the voice model | |
| 3D scene | three 0.160 with HDR, GLTF, BVH and KTX2 loaders, trimesh | Curated Poly Haven light and material set; Quaternius and Kenney models | CC0 (licence pages read 2026-12-16); the Poly Haven API is now free for commercial use too | |
| CAD | `cadquery-ocp`, `manifold3d`, `trimesh`, OpenCascade kernel | build123d on the kernel we already have, with bd_warehouse parts | Apache-2.0; kernel LGPL-2.1 with exception | |
| Charts and data | None in the Workspace | Vega-Lite: a chart is a JSON description, so a small model can write it and we can check it | BSD-3-Clause | |
| Diagrams | Mermaid (used in chat, not in plates), XYFlow | Show Mermaid in the diagram plate | installed | |
| Pages | Tailwind, page tools with checks | A few complete page examples | ours | |
| Documents and PDF | python-docx, openpyxl, pypdf, Chromium print | Typst for designed PDFs | Apache-2.0 | |

## Order of work

1. Use installed parts that the Workspace ignores: Mermaid in plates, the library drawings, Tabler for symbols.
2. Charts: Vega-Lite. No chart tool exists, and the format suits small models.
3. CAD: build123d. T5.2, T5.3, T5.7 and T8.4 are all open and would otherwise be written by hand.
4. Starter shelves, curated with source, licence and hash: Poly Haven light, Kenney sound, a few 3D models.

Every step is proven the same way: one task, with and without the addition, on two models, judged by eye
or ear. An addition that does not improve the result is not kept.

## Blocks shipping

Resolved for FFmpeg: IRIS now uses the LGPL build. Open: bundle it in the installer with its notice (T7.1).
