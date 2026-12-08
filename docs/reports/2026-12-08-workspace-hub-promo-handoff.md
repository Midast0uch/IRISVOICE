# Handoff 2026-12-08 - workspace hub: the promo gate, the graph that grows, the studio plates

For the next agent. Branch `chore/repo-cleanup-2026-12-03` (local only, nothing pushed; never
push without the owner). Read `docs/architecture/WORKSPACE_HUB.md` first (the whole
whiteboard architecture: store, frontend, DER side, blueprint, media engines, 3D, critics,
gate), then this, then `docs/architecture/DER_DAG.md` section 10, then
`docs/specs/workspace-hub/tasks.md` (T5.8, Wave 8 - T8.5/T8.6/T8.7 are the newest).

## 1. The goal and how it is measured

Owner (D26): IRIS itself makes an exceptional product promo video of the whiteboard from ONE
short prompt, with its own board and media tools - no prepared demo, no orchestrated
workflow, not dependent on model intelligence. Whatever stops it is a gap in the tools or the
engine. The owner's music: `C:\Users\midas\Downloads\Zack Griffin - Feel It _ House _ NCS -
Copyright Free Music.mp3` (NCS, credit it). Owner wants "the tools of a full studio, every
artist's domain" - Final Cut / Premiere level video, our own Blender-like 3D, image, page,
sound. Plates feed plates. Push the agent to overachieve, but effects as ACCENTS.

## 2. The method (keep it)

The promo gate: `scripts/gates/workspace_hub_promo.py`
```
.venv/Scripts/python.exe scripts/gates/workspace_hub_promo.py --music "<the mp3>" \
  --project iris-promo --name B14 --timeout 5400 --hint "<the B1 hint>"
```
- ONE thread `promo-gate-thread`, a new strand per run, the board and the scratch folder
  `D:\IRIS\scratch\iris-promo` cleared by the script. Logs and traces:
  `D:\IRIS\scratch\promo_runs\<run>.log/.json`; keep good videos in `...\promo_runs\videos\`.
- Owner chose B runs only now (prompt + hint). The hint (B1): "first build a realistic demo
  project on the board with its tools (a code file, a diff, plan tasks in different states, a
  live web page, a diagram, an image, a user comment with your reply), then film the board in
  motion with board_film (camera moves, stepping inside plates, the pointer) rather than only
  stills. Keep it 30-60 seconds."
- Before EVERY restart for a run: stop the backend, remove the gate thread's resume ticket
  (`backend/agent/resume_ticket.py`, `D:\IRIS\keeper\resume.json`), start, wait /health, wait
  ~25 s for `[d1Server] up`. Otherwise the self-heal resume re-runs the old turn ("Still
  working on your previous request", run lasts 1 s - the gate now records that as an error).
- Watch a run with a Monitor on `logs/iris.log` filtered to: `blueprint compiled`, `write
  refused`, `Aborted`, `Critical-failure` (graft_attempts=0 = a continuation, >0 = a repair),
  `stopped at its bound`, `video_export`, `failure tool=`, `turn budget`, `success synthesis`.
  Exports land in `C:\Users\midas\Videos\IRIS\` (drafts end "(draft)", 960x540).
- Trace a stall: `[run_node]` lines per call + `[DER] node start/done`; the step's own words
  are not logged - read TOOL_DISPATCH failures. The `-> ok` label was wrong for board tools
  until f84b5e77/c1274760 (trust TOOL_DISPATCH success=).
- Every fix: a guard that FAILS on the old code (prove it: `git archive HEAD backend lib |
  tar -x -C <scratch>`, copy the new test in, run it there), targeted suites only, kernel
  checks after a kernel edit (`scripts/kernel_split_check.py globals --check`, `manifest
  --write`), commit with `git commit -F <file>`. Never change a test to pass; an owner rule
  change may change an INPUT (fixture) - say so in the commit.
- Do not change code mid-run expecting it to apply: the running backend has the old code.
  Fix, commit, let the run finish (or stop it), restart, next run.

## 3. Run history (what each run taught)

| Run | Result | Gap found -> fix (commit) |
|---|---|---|
| A13 | 59 s, stills + captions | plan grew only by failure; direction fixed at plan time -> graph expansion + direction node (61b1dafe) |
| A14 | killed by the runner | non-JSON ws frame -> runner skips it; tool_help on guessed names (4bc699b3) |
| B2 | 2/8 parts | a producing step at its call limit aborted 6 parts -> continuation for any step, blueprint parts critical (296b9431) |
| B3 | no video | loose plan_expand goals + blueprint did the same work (f6a1c9c7); bound words lost in the STATUS text -> NodeResult.bound_stop (e27bae31) |
| B4 | stopped | "cut off ... still missing" read as terminal -> a producing stop is never terminal (9d555a28) |
| B5 | 4/8, 20 min | plan cards drowned the content; parts searched for earlier output; vague checks; turn clock reset only on success; parts shape (38ae1e5e) |
| B6 | 41.6 s draft, no final | checker scripts / OCR to satisfy checks; size "1920x1080" refused; desktop-screenshot tool on board steps; one clip per call (a13dbe79, 3ad9d0cc); review refused a -draft plate (09b4d6cd) |
| B7 | **37.2 s 1920x1080 final, reviewed 3x** (`videos/B7.mp4`) | the stuck gate re-planned away 9 open blueprint parts (b9146701) |
| B8 | drafts only | layer effects stored as JSON text crashed every export, logged "ok" (fb037cb6); blueprint refused over tool names (31a58da2) |
| B9-B10 | no blueprint | partial re-writes (58627f37); parts beside the object / aliases (1163cc97); look-tool refusal (aee0e6a4); board tool `ok:false` never counted as failure (f84b5e77) |
| B11 | exports failed | an export with check problems answered without "error" -> bridge KeyError (c1274760) |
| B12 | blueprint first try, 34 min, partial | owner: shake on every beat; show features one by one; variety -> T8.7 (a6e8bb39) |
| B13 | running at handoff | first run with T8.5 3D, T8.6 audio fx, T8.7 accents/features |

## 4. What is DONE (with the guard that holds it)

Engine (DER, see DER_DAG.md section 10):
- Graph growth: soft edges (`QueueItem.soft_depends_on`, `DirectorQueue._deps_met`),
  `der_expand_graph` + `plan_expand` tool, the direction node (`der_seed_direction`), the
  blueprint compile (`_der_graft_blueprint`) superseding sketch steps.
  Guards: `test_der_graph_expansion_contract.py`, `test_blueprint_contract.py`.
- Long work continues: `_der_productive_stop` + `NodeResult.bound_stop`; continuations for
  any step outside the repair budget; progress resets the turn clock; the stuck gate never
  re-plans an open blueprint. `der/recovery.py _der_handle_step_failure`, `_der_streak_gate`.
- Failures are failures: `node_executor._failed` reads `ok:false` and bare `error`.
- Oracle d1 on its own GPU server: `backend/agent/d1_server.py` (:8094; p50 16 ms, 21/21);
  `test_d1_own_server_contract.py`. deepseek-v4 on opencodego is a vision model.
- Memory: a long turn pair no longer stores the agent's reply as "the user stated"
  (`pacman_fragment.submit_turn_pair`, `test_turn_pair_producers_contract.py`). The repair of
  the 58 old rows: `scripts/repair_turn_pair_producers.py` (dry run by default) - WAITS FOR THE
  OWNER'S OK, run only with the backend stopped.

Workspace tools (`backend/workspace/`):
- `blueprint.py` - `board_blueprint` (catalog, seed, write, read): one schema for all media;
  enforced detail standard (3+ concrete details, a check that names a look tool - added
  automatically when measurable; scripts and vague checks refused), merge of partial writes,
  aliases, product pieces need `features`, `alternatives` advised; the board inventory and
  BATCH_NOTE reach every part's brief. Taste axes: `lib/workspace/craft/_taste.md`.
- Video (`video_tools.py`, `media/reel.py`, `media/layers.py`, `media/review.py`): reel with
  layers, looks, transitions, beats, voice, music, audio fx chain (T8.6), critic with
  accents and features scores; `_load` resolves -draft/-export plates; layer fields
  normalized; WxH sizes.
- Image plate (`image_tools.py`), page plate (`page_tools.py`), craft notebooks
  (`lib/workspace/craft/*.md`, `backend/workspace/craft.py`).
- 3D scene plate T8.5 (`media/scene3d.py`, `scene_tools.py`): scene program, rigs with IK,
  frame-exact renders through SwiftShader; `test_scene_plate_contract.py` (turntable gate).

## 4b. Added after the first handoff pin (same day)

- 3D exchange formats (65949236): the scene page is an ES module graph served from
  `https://iris.local` by `scene3d.route` (three r160 + jsm loaders/exporters; model folders
  served so .gltf siblings load); `model` objects import glb, gltf, fbx, obj, stl, ply, dae,
  usdz, 3mf (fit, clip, anim_speed - an imported character's clips play frame-exact);
  `scene_export` writes glb (with animations), gltf, obj, stl, ply, usdz. `.blend` cannot be
  read or written outside Blender - say so; Blender imports the glb.
  Guard: test_blender_exchange_formats_round_trip.
- 3D craft notebook `lib/workspace/craft/scene.md` (8 grammar topics with levers, 6 lenses,
  critique) - `craft_guide medium=scene`.
- Blueprint from B13 live: PARTS_MAX 16; a feature may name several parts; a rewrite with
  renamed parts replaces instead of appending (13 -> 24 -> 32 bug).

## 4c. Third round (owner approved the relabel; "finish the open items")

- Memory relabel APPLIED: 58 rows -> assistant_turn, 0 left (41 real user_turn rows).
- CT-13 `eq` (GPL) removed (fb5e00c3): reel.tone() = lutyuv (eq's luma formula, quoted) +
  hue=s; every grade, the colour chain and the beat flash; allow-list drops eq.
- Short step labels in the user's reply (report._step_label) and a department's budget for
  blueprint parts / direction - 24 calls, 600 s (node._der_node_budget) (46d37194).
- Character creation (99cbbc28): scene3d `character` - a THREE.Bone skeleton with parts on
  the bones (height, build, head, hair, colors) and AnimationClips idle / walk / run / wave /
  point / talk / cheer / sit that play frame-exact and export with the bones in the glb.
  Not yet: a SKINNED mesh (one deforming surface with skin weights), facial expression,
  clothing as separate parts, blending two clips, retargeting a Mixamo clip onto our rig.
- B14 started on all of it (the first run with 3D characters, audio fx, accents/features).

## 4d. Fourth round (owner: progress not a timed budget; 3D creatures of every kind)

- Progress window for EVERY DAG node (a08977ee): a node runs while its calls produce; stops
  after 8 calls without a producing call (not a productive stop - no continuation loop);
  folds into a fresh continuation when its context reaches 60 % of the window; 80 calls /
  1800 s only as a backstop; a producing call inside a node notes turn progress.
  `node_executor.NodeContext.stall_calls / fold_at`, `kernel/der/node._der_node_budget`;
  IRIS_DER_NODE_PROGRESS=0 restores the old caps. Guard: tests/unit/test_node_progress_window.py.
- Blueprint: a feature may name its part loosely (0e12ed83).
- Creatures (4154ffc1): scene3d `creature` - rig presets humanoid / quadruped / bird / serpent
  / tentacle / custom bones; ONE SkinnedMesh per body and per garment on one Skeleton (joint
  weights blended); procedural textures (skin, fabric, denim, knit, plaid, stripes, dots,
  leather, fur, scales, wood, marble, metal, camo, checker) for any material; faces with
  expressions and face_keys; clothing parts; clips per rig, layered with masks and
  blend_keys; Mixamo retargeting.
  Fifth round (owner: "do the remaining open 3d items and the problems you found"):
  - Seams gone: each bone chain is one sculpted surface (distance field + marching cubes),
    garments cut at the joint; `surface: parts` keeps the old build.
  - Faces bold by default + `face_scale` for wide shots.
  - Retarget by bone DIRECTION between rest poses; guarded with a skeleton built the Mixamo
    way (T-pose, cm, Y along bones). The old SkeletonUtils copy failed it (arms stayed down).
  - `board:project_changed` is now emitted (connect, default, a turn that moves project) and
    refreshes every window's project list.
  Still open in 3D: a file downloaded from Mixamo itself (Adobe login); bone twist is not
  retargeted; no face blend shapes. Details: docs/architecture/WORKSPACE_HUB.md 6.3.

## 5. What needs more work (priority order)

1. **3D to Blender level (owner 2026-12-08, "I want it all")**: file import/export of every
   exchange format Blender uses - glTF/GLB, FBX, OBJ, STL, PLY, Collada (.dae), USD/USDZ, 3MF
   (import through three's examples/jsm loaders, ES modules: load `three.module.min.js` and
   the addons as data: URLs through an importmap in `scene3d.html`); export GLB/glTF, OBJ,
   STL, PLY, USDZ. `.blend` itself cannot be read without Blender - tell the owner.
   STILL OPEN after 65949236: character creation: a parametric humanoid (body proportions, skinned mesh on a standard
   skeleton), clothing as parts, rigging (bones + skin weights), animation clips (idle, walk,
   wave, point, talk) and playing an imported model's clips (Mixamo FBX/GLB); materials
   (PBR, textures from the image plate), cameras with depth of field, environment lighting.
   A 3D craft notebook (`lib/workspace/craft/scene.md`) with the same depth as video.md:
   grammar topics (form and silhouette, light, material, camera and lens, composition,
   motion and timing, character and pose, environment), each principle with levers, lenses
   (product hero, isometric diorama, low-poly, clay, cinematic, toy, glass and neon). Add
   `scene` to the craft media, `scene_render` frames to video_review's sources.
2. **The promo live gate** - a run where the blueprint holds to a full-size final export AND
   shows features one by one AND uses a 3D / voice part (T8.5/T8.6/T8.7 live gates).
3. Speed: parts need many continuations (12 calls per node); one clip per call is fixed by
   the batch note but watch it. The review loop can export an unchanged cut (B6).
4. A failed turn's reply quotes the direction goal verbatim instead of summarising.
5. CT-13: the existing allow-list has `eq` (FFmpeg builds it only with --enable-gpl) - check.
6. Not for the video, propose separately: CAD solid modelling (T5.2/T5.3/T5.7/T8.4), the
   installer (Wave 7), observability (Wave 6).
7. Follow-ups from the owner: a verdict route/button (good/mixed/bad on outputs); named
   assets in memory.db only after a passing gate; browser/Phonon audio sourcing; the owner
   to run `python -m playwright install chromium` (pinned 1223 missing; 1217 fallback).

## 6. Pitfalls met in this work

- Python heredocs in bash: `"\n"` / `\b` inside a replacement string became a real newline or a
  BACKSPACE character (regexes silently stopped matching, two syntax errors). Use the Edit
  tool for code with escapes, or build the text with `chr(92)`; check `s.count(chr(8)) == 0`.
- A docstring edit closed a docstring early (recovery.py) - parse with `ast.parse` before
  writing.
- `mcm-cad` MCP did not connect in this session; record pins when it is back (this file is
  the record).
- Promo exports and drafts accumulate in `C:\Users\midas\Videos\IRIS\`.
