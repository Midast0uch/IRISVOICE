# Workspace foundation audit

2026-12-13 · D38 · REQ-35 · T14 · Windows development checkout

This is a capability and dependency inventory. Formal REQ-34 runs are deferred.
Read it before choosing the next effect or adding a library. A package on this
machine establishes availability only. A code path establishes implementation.
Require a real artifact and revision check for verification and a clean install
for distribution. Keep the four P0 outcomes and the earlier live gates.

## How to choose the next change

1. Pick a recurring failure with an observable consequence. Preserve the source,
   original output and a control region. Stop polishing the example once it
   identifies the failure or demonstrates the repair.
2. Trace the plate, tool, renderer and receiving plate. Check existing functions,
   bundled dependencies and maintained implementations before writing an effect.
3. Prefer a change that removes work across subjects. Keep the lowest-cost
   working path and document what the higher-fidelity path actually improves.
   A prettier frame cannot compensate for a broken revision or missing export.
4. Ship effect controls, agent access and verification together. Keep immutable
   references to upstream inputs and settings. Preserve the clean-install path.
5. Record evidence, unsupported cases and the next gate here and in MCM. Keep
   incomplete trials out of the benchmark corpus and mark assisted work.

## Plate inventory and next checks

| Surface | Evidence in this checkout | Next user action and verification |
| --- | --- | --- |
| Projects, Field, Studio, Present, Keel | Board service, project files, mirror, input router, version history and stage. T9.1–4 recorded. | Find a changed source, focus it by keyboard and return to the same selection. Check narrow layout, focus, reduced motion, isolation and clean presentation capture. T9.5 stays open. |
| Tasks, comments, collaboration | Board feed and composition projection carry current work. Anchor and full conversation gates remain open. | Point at a region or timestamp and revise it. A moved target must surface as stale. Verify thread, diff and undo after switching projects. |
| Notes, documents, PDF, code, diff, files, terminal | Field body dispatch includes line and text views. A displayed payload does not establish a full editor or native PDF review. | Reuse current source, diff and file views. Show kind, editable source and next action. Check page or line anchors, long bodies, binary handling and read-only fallbacks. Never execute prose as code. |
| Data, charts, diagrams and drawings | Data has a text path. Image and diagram dispatch and drawing replay exist. Replay gives order only. | Bind a visible mark to a value or path. Revise one value and confirm labels, units and unrelated marks at two sizes. Preserve source precision. |
| Images and graphics | JS, SVG and HTML feed imagecomp in Chromium. Pillow measures isolated alpha. Layer comparison and inspected edits are available. | Let a novice select two layers and see where they cross. Distinguish isolated overlap from final visibility. Verify clipping, transforms, text metrics and changes after resize and reopen. |
| Pages and interaction | page_tools and Playwright support responsive review. T13.2 records inconsistent first mobile clicks. | Show the actual target and resulting state on desktop and phone. Repair at source and replay with no hidden second click. |
| Scene, models, characters | scene3d and scene_tools use Three.js, geometry, material maps, camera keys, IK, retargeting, frame inspection and model exchange. | Try lighting on the same frame, save and reverse it. Next check contact, depth, articulated motion and transfer of textures, units and clips. A GLB does not preserve every host setting. |
| CAD and fabrication | manifold3d 3.5.5, cadquery-ocp 8.0.1.1.0 and trimesh 4.12.2 installed. No workspace Forge package found. | Reuse kernels behind the specified editable operations. Show dimensions and failing feature. Require bracket and watertight volume gates, STEP and mesh round trips before claiming CAD completion. |
| Animation, capture and Reel | scenes, capture, layers, reel and FFmpeg provide timed graphics, media and composition. T8.13 and T10.3–5 open. | Scrub and track a point through crop, retime and overlap. Verify frame clock, actual interaction, reopened links, sync and export. Keep rehearsal separate from project edits. |
| Sound | beats and Reel effects exist. NumPy, SciPy, soundfile and librosa are available locally. | Hear a matched before/after interval. Check integrated loudness, clipping, tails, latency and timing against picture. Preserve neighboring tracks. |
| Review, library, planning and delivery | Blueprint, craft, library, review and lints exist. OpenCV is already used in frame analysis. T13.2 failures include a wrong plate kind and a missing final check. | Link each finding to a source revision, element and evidence. Surface incomplete delivery even after successful tool calls. Reopen the result and inspect actual dependencies. |
| External operations, monitoring and installer | Project operations, media resolvers and board events exist. T11.7, Waves 6–7 remain open. | Check availability, provenance, disconnect, cancellation, local recovery, duplicate effects and clean-profile installation. Report missing dependencies before expensive work. |

## Technology plan

All entries are requested. Order reflects reuse and dependency constraints.
Expose the visible result first. Keep engine names, precision and overrides in
details. Preserve stylized work and do not force realism on every plate.

| Capability | First integration and visible control | Evidence or stop condition |
| --- | --- | --- |
| Three.js environment lighting | Local RoomEnvironment and PMREM. Compare **Scene lights** with **Studio** on the first frame. | Same camera and background. Confirm highlights, transparency and restoration. Keep old scenes unchanged. |
| HDRI and Poly Haven | Installed RGBELoader. **Light from a panorama** using an authorized local HDR. Offer opt-in [Poly Haven assets](https://polyhaven.com/en/license) with source, license, hash and offline project copy. | Check orientation, exposure, missing files and offline reopen. Separate lighting from visible backdrop. Keep asset provenance and respect access terms. |
| Physically based materials | Extend current metalness, roughness, normal and height support. **Surface finish** with labeled map slots and optional physical glass. | Distinguish color from linear data maps. Compare several angles and scale. Do not silently treat ambient occlusion as roughness. Check exchange loss. |
| GTAO | Installed GTAOPass. **Contact shading** with an off control. | Check grounding, halos, thin details, alpha, motion flicker and cost. Keep depth inspection independent from postprocessing. |
| Paper.js | **Join, cut and intersect** editable paths. No top-level paper package found. | Compare native SVG and Canvas first. Require stable holes, winding, tangencies and edits after scaling. Keep path data editable. |
| OpenCV | Extend existing lints via **Show alignment** and boundary overlays. | Compare final pixels with isolated masks, expose confidence and hidden areas. No quality verdict from one threshold. |
| Skia / CanvasKit | **Precision raster preview** for vector, text or effect gaps. No top-level canvaskit-wasm found. | Compare against existing browser rasterization. Check font shaping, alpha, startup, memory and native-size parity before accepting another runtime. |
| OpenColorIO | **Match colors across plates** with explicit input, working and display transforms. PyOpenColorIO absent from this environment. | Use a known color chart through scene, image and video. Detect double transforms and preserve existing sRGB sources. |
| Blender Cycles and Geometry Nodes | **Final lighting** and **Procedural detail**. Optional background Blender job from saved settings, editable node parameters and seed. No Blender executable on PATH or bpy in the project environment. | Compare identical geometry and camera with native preview. Inspect noise, lighting, normals, memory, cancellation and missing-engine recovery. Preserve procedural source independently of baked meshes. |
| Cryptomatte and OpenImageDenoise | **Select object or material** and **Reduce render noise** via Blender passes first. | Check edges through overlap, transparency and motion. Compare noisy and cleaned detail. Retain original passes. No standalone oidn Python module detected. |
| Unreal Lumen and Nanite | **Live indirect light** and **Dense geometry** through one optional Unreal workflow. UnrealEditor absent from PATH. | Separate lighting from geometry gains. Check material, animation and camera transfer, startup, GPU memory, deployment and cancellation. No mandatory editor launch. |

## Implementation references

Check the locally installed version against these upstream references before
adopting an example. The checkout uses Three.js r160.

- Scene lighting and surfaces use [RoomEnvironment](https://threejs.org/docs/pages/RoomEnvironment.html),
  [physical materials](https://threejs.org/docs/pages/MeshPhysicalMaterial.html)
  and [GTAOPass](https://threejs.org/docs/pages/GTAOPass.html).
- For precision graphics compare [Paper.js path operations](https://paperjs.org/reference/pathitem/),
  [Skia CanvasKit](https://skia.org/docs/user/modules/canvaskit/),
  [OpenCV components](https://docs.opencv.org/3.4.19/d2/d75/namespacecv.html)
  and [OpenColorIO](https://opencolorio.org/) against the existing path.
- Offline production references include [Blender background rendering](https://docs.blender.org/manual/en/3.3/advanced/command_line/render.html),
  [Geometry Nodes](https://docs.blender.org/manual/en/latest/modeling/geometry_nodes/introduction.html),
  [Cryptomatte and passes](https://docs.blender.org/manual/en/latest/render/layers/passes.html)
  and [Open Image Denoise](https://www.openimagedenoise.org/).
- Real-time engine decisions need separate [Lumen lighting](https://dev.epicgames.com/documentation/unreal-engine/lumen-performance-guide-for-unreal-engine)
  and [Nanite geometry](https://dev.epicgames.com/documentation/unreal-engine/nanite-technical-details) evidence.

## T14.2 development evidence · 2026-12-14

Scratch board in `D:/IRIS/scratch/iris-foundations-451`. The Scene inspector
requests a transient first frame, capped at 960 px on the longest side. The
agent can use `scene_edit` create/settings with `environment=studio` or `none`.
The renderer builds the reflection map once per page. The room supplements
existing lights. No external assets are required. Scene and image inspector saves
and agent scene edits check the inspected head under the board lock.

On the same 800 × 500 metal subject the HTTP preview and agent still matched
for each setting. PNG SHA-256 prefixes were `ad95fa3114ae` at v1,
`4e10cdff77ef` at v2 and `ad95fa3114ae` at v3 after removing the room.
The changed rectangle was [226,55,597,432). Invalid lighting, a stale preview
and a stale save each returned 400. A transparent still used to return opaque
white at (1,1). After preserving browser transparency the corner was RGBA
(0,0,0,0) and alpha spanned 0–255.

The following checks extend this evidence to the live plate and a moving camera.
Clean installation, broader material exchange and resource costs remain open.

### Local HDR lighting · 2026-12-14

Use **Import a panorama** on a scene, or set `environment` to a project
`.hdr` file or existing board media. The source keeps the full board hash.
Switch to scene lights or studio for a comparison. An imported file stays in
the project's media even if the preview is closed. This path accepts 2:1 RGBE
images up to 4096 × 2048 and 32 MiB. Lighting is separate from the background.

In `D:/IRIS/scratch/iris-light-451`, a procedural 512 × 256 panorama lit the
same 800 × 500 copper object. Preview, render and a second render with only
the board reference returned PNG prefix `7b675b3d41ad`. Studio and scene lights
retained their previous hashes. Missing media and paths outside the project
were refused. Asset catalog access, lighting transfer on model export, exposure
and panorama rotation remain open.

### Surface revision and live controls · 2026-12-14

Mesh primitives support Matte, Polish and Clear coat on the scene plate.
Agent material patches merge named fields so changing the finish preserves
color, textures and metalness. Compare at the same frame with unchanged light.
Clear coat uses Three.js MeshPhysicalMaterial. Zero returns to the standard
material. Imported models, unlit panels and rigged bodies retain their own
materials. Check material transfer separately on each model export format.

In the local Next.js plate against a scratch board API, keyboard activation
previewed Studio and Matte at 1140 × 700. Clear coat was compared, saved and
reopened on v3 at 390 × 780. Importing the same panorama and previewing Polish
then closing retained v3. The full app WebSocket and simultaneous clients
were outside this check. The first cold Next.js requests timed out before the
page compiled. Subsequent requests used the same cache and completed.

In a second two-object scene, agent tools changed clearcoat alone on a green
sphere. Preview and saved PNG matched at `eb2dc57f145e`. The changed region
was [169,136,400,364), clear of the other sphere. After reloading from disk the
original color, roughness and metalness remained. Removing clear coat restored
`3f07270404f7` exactly. Values outside 0–1 were rejected.

### Contact shading · 2026-12-14

Use **Contact shading** or `scene_edit` create/settings with
`contact_shading=true`. Default off. Three.js GTAOPass uses visible geometry
and a fixed denoising pattern. Apply its blend over the original camera frame.
Hidden surfaces are unavailable and thin or transparent geometry can mislead
the depth pass. Inspect silhouettes, motion and contact before delivery.

The initial full-frame composer brightened 479 partially transparent pixels
by more than four levels in at least one RGB channel. The direct blend reduced
that count to zero with unchanged alpha. On the 600 × 400 floor study,
shaded → unshaded → shaded produced PNG prefixes `ef36af5c1c55`,
`c77cdf6a016d`, `ef36af5c1c55`. The plate's keyboard toggle switched the
preview and closing it retained v3. The 18-frame transparent camera move
in `D:/IRIS/scratch/iris-light-451/Dolly.mov` had no RGB or alpha error at
frame 8 and zero motion luma error for frames 7–8. This checks encoding
fidelity only. More motion, cost and transparency checks remain.

## Operational findings

- Renderer target recorded locally as RTX 3070, 8 GB. Confirm the actual renderer
  on a run. A GPU in the machine does not prove browser acceleration. Playwright
  1.60.0 reported missing pinned Chromium and selected local headless shell 1217.
  Verify the shipped browser and Three.js addons on a clean profile.
- The workspace FFmpeg resolver selected a WinGet Gyan 8.0.1 full build with
  `--enable-gpl`. Keep it out of the release package under C8. Verify an
  approved build, actual encoder availability and notices before Wave 7.
- Apply D21 and C7–8 to any new package or optional runtime. Record actual
  size, licensing, cold and warm behavior, memory, cancellation and fallback
  separately. No new mandatory runtime for the first lighting change.

## Universal repair and diagnostic policy

Use the same source operations and evidence for all agents. Read the actual kind,
revision, affected uses and desired result. Capture a control, change the smallest
source, rebuild and compare at the same coordinates or time. Confirm saved version,
unchanged siblings, current export and reopened output. Restore a regression only
if the inspected version is still current. A concurrent edit requires a fresh read.
Expose unverifiable details, missing output and manual help in the final report.

When a failure is ambiguous, replay the tool operation directly first. A failing
direct replay implicates the shared path. If it succeeds, compare fresh isolated
development copies using Inkling and the owner's OpenCode DeepSeek Flash 4.1
option if available. Confirm the provider's actual model identifier, matched tools,
inputs, permissions and budget. Use only suitable development fixtures. Keep
credentials out of artifacts. Different outcomes suggest a model or interaction
issue and do not establish causality. Do not route production work by model name.
These checks never replace the deferred Codex/Inkling REQ-34 evaluation.

## Can the work survive a change of agent? · 2026-12-17

The useful test is to reopen an exported project, switch models and ask for
one change to one object. The replacement must find the same object in every
shot, preserve unaffected work, show the difference and let the user undo it.
That is the value Workspace can provide beyond sending a brief to a model.

### Evidence from Watch it change

DeepSeek v4.1 Flash inside IRIS made iris-611-studio-ds from an empty board.
The reference informed a written brief. No reference visuals or audio were
copied. The export decoded fully at 1920 × 1080, 1,350 frames, 45 s, stereo AAC.
It fails visual acceptance. Keep this project out of the independent holdout.

| Stage | Elapsed | What mattered |
| --- | ---: | --- |
| Start through direction | about 7 min 32 s | A general plan timed out and retried before a second planner authored the blueprint. |
| Parallel materials | 51 min 36 s | The windmill finished last. Two failed model calls took 451.89 and 545.91 s. After 08:45:07 only that set was still running. |
| Film assembly and export | 12 min 27 s | Four full renders took 388.45 s together. The final export took 18.86 s. |

Wall time was 4,295 s. Model calls overlapped. Never sum their durations as
wall time. The owner's under-15-minute reference is an experience target.
The reference project's scripts had access to different inputs and operations,
so these timings cannot rank the underlying models.

The reference captured the actual stage, measured the media rectangles inside
the plates and used those rectangles to place moving content. It could render
specific timestamps before paying for an entire cut. The embedded run drew a
board inside a canvas. Reel received one 45 s graphic, zero separate overlays
and a music track. The editable JS survived. The four visible comments were
drawn examples, with no corresponding board comment operations.

The storyboard was consistent. The separate sets gave the recurring character
three different bodies. The film received flattened stills. It panned one image
under fixed sign lettering, gave a comment the camera's transform, and rotated
an entire room for a local motion request. The first cut drew four comments but
showed only one at the intended time. The agent repaired the omitted opening
on review. The fourth cut still clipped a comment at 16.5 s. A separate renderer
defect dropped repeated meshes during final lighting, even with valid transforms.

### Engineering priorities

1. Keep the board, Reel and original source revisions authoritative. Let one
   owned subject appear by reference in several places. Store the target id,
   local position, scale, parent transform and time span of each requested
   change. Keep screen controls outside scene transforms. Preserve the option
   to write free-form programs for original effects.
2. Review before expensive export. Resolve pre-change, change and visible hold
   times from the same clock. Render those frames, including cuts, at readable
   size. Compare target placement and unaffected regions. Reserve subjective
   judgments for the viewer. A sparse sheet cannot establish that a short cue
   landed correctly.
3. Preserve the last valid revision on repair. Reuse verified materials and
   retry the failed operation. Remove redundant planning, repeated full exports
   for local placement checks and generic source writes that bypass validation.
4. Use the real stage for product demonstrations. Measure visible plate edges
   separately from inner artwork. Require an actual recorded comment and a
   corresponding version change before claiming that an edit was performed.
5. Compare models only after matching tools, source access, budgets and review
   evidence. Measure first usable preview, time to correct one object, reuse of
   previous work and total export time. Keep a failed first attempt in the record.

The new visibility samples are coarse source-image bounds. The camera trace
records the nearest scene during a flight, even when another layer covers it.
Neither proves a visible, correctly attached edit. Stable object references,
screen-space compositing and verified before/after behavior remain open.
