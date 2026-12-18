# Tasks: Workspace Hub — the project whiteboard

> Each task links to a requirement. Waves run in order; tasks inside a wave may run in parallel where
> the notes say so. Each wave ends with its live gate (CLAUDE.md "A FLAG IS NOT DONE").
> Before starting: read `requirements.md` (Decisions Locked + Open Questions) and `design.md`.
> All open questions are resolved (D5, D7, D19, D20). UX is a primary goal equal to function (D22):
> every wave gate includes the REQ-21 AC7 UX pass.
> Read design.md "Constraints and solutions" (C1-C10) before any wave: every task keeps its guard.
> Handoff context: MCM pin pin_bf7430dd2fe8 (master, 2026-12-06) and pin_4c635cb84df8 (Wave 0, 2026-12-07).

<a id="creative-work-order"></a>
## START HERE — films, modelled worlds and the promo, 2026-12-16

Owner's goal: the workspace itself is the selling point. Structure (the short blueprint) and creativity (free
writing) work together; any model, the local one above all, makes work a viewer finds good. Judge by eye.
Sources and evidence: `docs/audits/2026-09-29/PROGRESS.md` S205-S212; the handoff pin of 2026-12-16 in MCM.

Built and committed:

- [x] T18.1 Free writing: the model writes a film or picture program as plain text; the harness places, films,
  shows, cuts and exports it (`backend/agent/free_writing.py`, `run_node`).
- [x] T18.2 Short film blueprint: idea, look, facts, beats, materials first, then one film (`blueprint.write_film`).
- [x] T18.3 Film tools in a program: `iris.picture`, `clip`, `keys`, `flight` (dives), `rush`, `xurorb`
  (`lib/workspace/motion/iris-film.js`); programs of 60 s; music placed on its drop.
- [x] T18.4 Modelled shapes: lathe, extrude, tube, blob, soft box, copies, fade, taper, bulge, stick; a render names
  what floats.
- [x] T18.5 Promo "One flight" v2 by the coding agent with the workspace's tools (project `promo-claude`).

Remaining, in this order:

The [lifecycle audit](lifecycle-audit.md) sets the following priorities for T18.6a.
Keep these gates open until the behavior survives a fresh turn.

- [ ] A / AC9. Recover both saved films and all five upstream uses, with explicit ambiguity.
- [ ] B / AC10. Reopen structured intent, actual part outputs and declared relationships.
- [ ] C / AC11. Show distinct, agent-chosen production paths across lenses including native
  edits and free writing. No required aesthetic or shot sequence.
- [ ] D / AC12. Evaluate initial geometry, then change one target, inspect affected and
  unaffected uses and undo. Include intentional exceptions and an independent visual check.

- [x] T18.6 The agent's own promo, end to end. iris-583 (DeepSeek, 2026-12-16): one request, no help, RESULT ok in
  2,267 s: plan, five places, one film of 45.0 s with music, two corrections of its own, export. iris-581 and 582
  ended without a film; the seven causes and their cures are PROGRESS S213 and S214. Once is not a rate: repeat it.
- [ ] T18.6a Quality of that film. Looked at: the dives, the snow globe, the coral gate, the message and the living orb are
  good; the harbour is broken (the camera stands against a wall for 7 s), the message stands still for 10 s and the last
  picture repeats four texts. In this order:
  1. Places without hidden thinking from the start. Five long answers of iris-583 were nothing but thinking (102,053 to
     118,167 characters, about 8 minutes each), so places ran out of time. Only the try AFTER a loss is made without it
     (`_THOUGHT_TOO_LONG`). Measure 3 places each way, looked at, before switching: for coding it cost correctness (S168).
  2. A place whose picture is mostly one near surface is not finished: measure it in the render as framing is (share of
     the picture within a short distance of the camera) and never hand such a place to the film while time is left; when
     time is up, leave it out.
  3. A film that stands still: compare frames of the sheet; name a stretch over 4 s with almost no change as work.
  4. The end holds the logo and the name; each sentence of the message is shown once.
  - 2026-12-17: Both arms failed all three first scene creates (one empty answer with thinking). No usable
    pairs to judge by eye, so keep the provider setting. The renderer now identifies the camera inside the quay
    and the upright paving. Blocked film sets lose their handoff reference. The sheet flags 30.4–39.4 s.
    Removed the instruction to recap all facts from both prompts. Repeat the live gate before closing.
  - Repeat iris-593-flight-ds took 1,989 s. The globe set failed to load three times and the film
    substituted a flat ring. The saved scene alone loaded in 5.59 s. Investigate the browser failure
    under live load before calling the quality gate complete.
- [ ] T18.7 The same request with the local model. iris-578 finished but was weak: an empty room, little motion,
  text against the right edge. Measure text against the safe edge of a program film as the poster check does.
  - fcfe3fe6 measures safe text. 7dd14f65 gave three local plan replays in 51, 41 and 35 s.
    Full local film quality is still open.
- [x] T18.8 Curation, live: iris-591-curate-ds (77 s). The 7.3 s comment changed the Night desk
  title block on the linked code v1 to v2. The same video v2 to v3 retains the 10 s interval, image,
  mix and transition. Inspected both frames and verified the new export and answered comment.
- [x] T18.9 `video_edit op=update` follows the new clip when the old clip ran in full. Real board replay
  2026-12-17 with both One flight exports went from 39.37 to 44.07 s and kept a deliberate 12 s cut.
- [x] T18.10 Pages and games through the same route (short blueprint, materials, free writing, look, correct).
  DeepSeek iris-586 v3 reserved a seat on three widths (166 s). iris-587 v4 Lantern Catch (919 s)
  included its illustrated forest, passed Start on three widths and completed a 20 s round and restart
  on touch and desktop. The illustration retry lost 490 s to malformed JSON before recovery.
  After ba4e3b48, iris-592 wrote both illustration and game as text. Verified embedded WebP,
  Start on three widths, touch and keyboard rounds to Finished (4 and 6), replay to Playing 0.
  1174 s under contention from a software lighting run. Do not infer a speed gain.
- [ ] T18.11 Long films (over 60 s) and voice still take the long blueprint; no such film has finished live.
- [x] T18.12 21198050 allows an earlier render to be kept, with its source hash. Without a choice,
  rank by available review sheet, safe text and motion, latest on ties. Live iris-593-flight-ds retained render 2 of 4, SHA prefix 930e0c060f56.
  Confirmed the 45 s, 1080p file with music. The selected cut still has the visual issues in T18.6a.
- [ ] T18.13 The gaps of our 3D engine: T19.1 to T19.7 below (REQ-37, D42). Blender stays out (REQ-25 AC4); files
  from it open and save already.
- [x] T18.14 Interface (for the interface agent): the region names overlap when plates span two regions
  (top left of the board); the plate shows raw markdown.
  27f54981 verified the headings with two spanning plates. Markdown retains source and line search.
- [ ] T18.15 Older open items: T4.8 AC3-AC6, T4.6 project and preview tools, T4.9 CT-21, the still-poster reply
  that speaks a file path, T7.1 bundling.

### Wave 13 — our own 3D engine closes its gaps (REQ-37, D42)

- [ ] T19.1 Cutting (AC1): measure the two ways of D42 on one arch, one window and one bite; build the better one as
  `cut`; refuse open and empty results; guard, tool text, live gate "castle wall with three arched openings".
  — RIPPLE: scene3d.py, scene_tools.py `_OBJECT_KEYS`, tool_registry.py, GLB export, `stick`, `__floating`.
  - c277ecc8: exact cuts 9-32 ms versus field 301-460 ms. Three arches exported as one GLB mesh
    (336 triangles), camera through the center, identical frame on return. Both model gates outstanding.
- [ ] T19.2 Light (AC2): `scene_render quality=final` for stills; tone and exposure equal to the fast renderer; time
  and noise measured; then the places of a film use it. Ask the owner before an install.
- [ ] T19.3 The bake (AC7): one small helper (fixed step, seed, bound, key by revision) with the out-of-order frame
  test. Build it with its first user, T19.4, never alone.
- [ ] T19.4 Cloth (AC3): pins, wind, contact; flag, curtain, tablecloth.
- [ ] T19.5 Sculpting by hand (AC4): strokes as data and the agent's use of them first; the brush panel in the scene
  studio goes to the interface agent (an "Interface work:" pin) after the owner agrees to it.
- [ ] T19.6 Water (AC5): waves and floating bodies, then ripples and drops.
- [ ] T19.7 Smoke and fire (AC6): sprites lit by the scene, then the small volume.

### DER continuity across Workspace and Workbench (REQ-26 AC13)

**Governing decision** ([DER §0](../../architecture/DER_DAG.md#0-the-idea-in-one-paragraph),
MCM `pin_36ec1da779a9`). Schedule operations independently of reasoning
contexts. Preserve continuity by default and justify isolation by its benefit.

- [x] Share the bounded task projection across Workbench and Workspace,
  isolate split candidates, reconcile the selected attempt and account for
  live context in CLM. [Implementation and replay limits](der-clm-audit.md#reasoning-continuity-first-pass).
- [x] Exercise ticketed process restart and revision invalidation on both
  engines. [Scope and remaining gaps](der-clm-audit.md#process-recovery-and-revision-coverage).
- [ ] Verify reasoning continuity across dependent nodes in both domains.
  Hold the DAG, model, permissions, starting revisions and acceptance checks
  fixed. Compare one evolving task view with separate views, then vary
  parallelism separately. Replay a mid-run user edit, a retry, compression
  and a restart. Trace which decisions, current revisions and open checks
  reach the next action. Confirm stale evidence cannot close a check.
  Compare verified outcomes, repeated work, critical path and token usage.
  Also verify that independent alternatives can diverge and return evidence
  without overwriting the selected result or prescribing a creative sequence.

The full promo exposed two gaps after the original gates. See the
[run evidence](der-clm-audit.md#full-promo-trace-2026-12-17). Use a single
turn queue across code and native work. Re-read it before model calls,
preserve ownership during recovery, and check the final assembly against
the request. A useful partial result must remain distinguishable from a
finished project. Independent jobs may overlap. No fixed creative sequence
or minimum shot count is required.

Start from the [audit and recorded baselines](der-clm-audit.md). In order:

- [x] Deliver the existing parent record to both model paths. Make bounded evidence
  explicit, protect the original goal and surface missing or ambiguous inputs.
- [x] Retain the relevant state of the same work across retries, fallback and productive
  continuation. Reconcile prior effects before repeating a write. Preserve part identity.
- [x] Refresh changed inputs at safe boundaries. Check stale dependencies before publishing,
  including deletion, user edits, intentional pins, process loss and restart.
- [x] Compare equivalent dependent and independent tasks. Hold the graph fixed while
  varying context reuse, then vary overlap separately. Measure critical path, tokens,
  repeated work and verified outcomes in both domains.
- [x] Reassess scheduling only after the preceding comparisons. Preserve join versus
  race semantics, resource ownership, steering, permissions, cancellation, side lanes,
  learning, progress and speech. Check the [ripple map](der-clm-audit.md#ripple-map-and-failure-cases)
  before rollout. A full replacement requires a reproduced limitation and rollback path.

#### Execution changes, 2026-12-17

See [measurements and remaining limits](der-clm-audit.md#execution-boundaries-2026-12-17).
The comparison separates fixed-input context projections, fixed-graph scheduler
replays and live outcomes. It does not establish a model-level speedup. Retain
the scheduler. Revert dependent commits first if rolling back.

- 137d5c0c and d35b9696 guard file and board publication. 6a5be732 checks
  uncertain effects at dispatch. 9be9ad67 carries stamps across required
  edges, splits and settlement, and checks the file cache before reuse.
- 2788a518 corrects a project path that appeared to name its parent. Three
  live c15 repairs passed ten hidden tests each. The second avoided three
  extra calls compared with the first.
- 0b338e65 binds a run to its project and working folder. The three-process
  restart check observed the user's new file and board revision, with no
  inherited interpreter steps. A restart creates a new queue. Exact retry
  suppression applies to the lifetime of the existing queue. A new process
  cannot infer whether an unacknowledged external command is safe to repeat.
- 7f09baab stages steering revisions before replacing the pending plan.
  Preserves hard and order-only dependencies, placeholders, planner checks
  and tools. Canceled nodes cannot expand the graph. Version and coverage
  of the last check now matter for page and image inspection.
  The final live page revision reached v4. The browser measured no horizontal
  overflow at either 390 or 1,280 px. The prior serial run retained overflow
  at both widths despite a successful tool check on an earlier version.
- 528 targeted tests plus 17 pause and steering checks passed. The follow-up
  run passed 233 tests including graph, revision and Workbench contracts.
  These groups overlap. Kernel globals and all 400 manifest entries matched.
  One Workbench test initially returned three of six file previews within
  its time budget. All 19 ground checks passed on the baseline and the
  unchanged 97-test group passed on rerun. No test inputs changed.

#### First implementation checks, 2026-12-17

- 1a84ce77. A delayed REPLAN or SPLIT event for a temporary store reached an engine
  bound to a different file. Observed before the fix on the committed baseline. The
  event reference now checks the expected store at append time. Both replan suites
  passed together, including a replay with zero writes to the wrong active engine.
  Four tests in `test_memory_events_behavior.py` failed before and after this change
  with SQLCipher installed. The fixture opens the encrypted file using plain sqlite3.
  No test changes. This environment still needs a compatible fixture.
- 490d49d9. The existing known-case fixture recorded a verified coding fix. Neither
  ordinary tools nor Workbench received it in the first request before this change.
  Both received the bounded record afterward. The model boundary used a fixture router.
- c8340bf4. The 614 native part lost its identity on a productive split with an empty
  output string. Replaying the saved plan now retains its goal, part ID, tools and
  check. Replaying the six calls before the timeout delivered the replacement scene
  address to the next model request. Repairs are scoped to their turn in execution,
  recovery, verification and grading. Repeated side effects still need independent
  reconciliation. These checks do not establish autonomous completion.
- cf2f69ec. When earlier results overflow the prompt, the model sees excerpts from
  required dependencies first. Replaying four large saved 611 scene bodies through
  the old and new prompt builders retained four step labels instead of one at 8,192
  tokens and four instead of two at 32,768 and 1,000,000. These are packing checks,
  not measurements of model comprehension. The 614 inventory listed all four live
  heads and excluded the removed scene. In a temporary Workbench process a refused
  98,970-character batch previously returned success with one stale step. It now
  clears the refused value and requests ordinary tool execution.
- Final targeted kernel, CLM, Workbench and Workspace run passed 359 tests with one
  warning in 183.32 s. Kernel globals and all 397 manifest entries matched. The
  separate memory behavior failures above remain open. No scheduler or model changes.
  Next verify edits during inference and retry after uncertain write acknowledgement.
  Compare reuse and overlap only after the input revision checks hold.

### Verification checkpoints, 2026-12-17

- REQ-26 AC9–12, [lifecycle audit](lifecycle-audit.md) dca373bb and scope 7679220f.
  The board owns shared production state. DER dependencies say when work can run.
  Keep the agent free to choose its decomposition, medium and treatment.
  - AC9. 040046fc and 6c875ef8 recovered all five recorded scene inputs across
    611 and 612 on reopen. The shed remained at v4 with head v12. Two sets of 20
    warm composition reads had medians of 0.98 and 0.64 ms. These measure reads only.
  - AC10. 68b79f30 retains structured short direction and material references.
    84264b08 records the producing turn, node and part. In 614 the score Reel
    identifies x4 / score. A music preview alone cannot prove delivery of a film.
  - AC11. 8dc41bcf exposes native plans and free writing. Same plain request,
    four parts in 613 and five in 614. Stopped 613 after the kernel assigned the
    parent film to individual parts. 84264b08 corrected that fallback. 867b98c5
    reduced seven warnings to one on replay of 614's first plan by respecting
    shared direction and recognizing scene creation. 4823d005 replayed versions
    1 and 4 of the same plan. Only pending nodes with the prior brief refreshed.
    No duplicate scheduling. The final targeted run passed 86 tests and both
    kernel checks. The 614 process started at 84264b08.
  - AC12. bf062f75 surfaced a buried wheel and hub in 612. In an isolated copy,
    changing only those groups cleared the warnings. Undo and reopen restored
    all heads. This was an assisted repair. Autonomous correction remains open.
  - Open across lenses. Verify exact inputs at node start and detect changes to
    relevant sources before publishing. A branch on a stale target protects edits
    to that target alone. Preserve deliberate pins. Measure independent creative
    review and both models on fresh work, including reuse after a restart.
- T18.6a, REQ-26. See the [composition assessment](foundations.md#can-the-work-survive-a-change-of-agent--2026-12-17).
  Iris-610 had four portrait previews because "short" in ordinary prose overrode 16:9.
  170122b1 prioritizes numeric ratios. 29dd42b9 preserves quoted titles. Iris-611 made an
  original landscape film in 4,295 s with stereo audio. First cut showed only one of the
  four intended comments. Fourth showed four, with clipping and character drift.
  Keep the quality gate open. The written brief described the product demo in detail.
- 91f670a8 restored repeated meshes in final lighting on the saved shed scene. 4f51114d
  and b3fea6c5 allow a late first picture to be reviewed and the corrected picture to be
  rendered. 738d36a4 refuses the eight corrupting replacements from the repair attempt.
  91a35fc4 introduced shared subject data. e2175f75 removed shot-specific coaching.
- 0c451371 and 843429bb record out-of-range camera stops and source times. Replaying
  the first and fourth cuts at 1080p30 found indices 1–3 versus 0–4. 61610804 passes
  visible source bounds to the film step. c4c78a7e returns real board and inner media
  rectangles. Verified on the 611 stage with the orchard framed. A media element can
  extend beyond the clipped plate. Automatic capture during free writing remains open.
- Iris-612 development probe, ten seconds from a plain request. fa8e39c8 entered direction
  without the redundant general plan. 3f107e60 let the model choose a bright score.
  One 495.87 s scene call returned no answer. The wheel batch rotated its two offsets
  together with its cylinders, placing one below ground. Spatial binding remains open.
  The 1,127 s run selected cut 4/4 with all three flags clear. Full decode passed
  (300 frames, 1080p, stereo). The scoop turns pink, but the painted wheels from cut
  three disappear in cut four and the cart floats. The 3D source stayed at v4.
  The harness lacked a speech pipeline for the spoken reply. The film has audio.
  TypeScript passed with the stage geometry changes.
- T18.6a remains open. In iris-593 the intended planet floor was an opaque plaster sphere.
  The shelves fit entirely inside it. d179cd83 and 9afb6c02 use existing ray hits to report
  hidden parts and withhold a buried set when a common opaque cover hides multiple parts.
  This is separate from the browser crash. The original globe was not rebuilt.
- iris-608 took 1,766 s. The supplied static comment already contained text, the blueprint
  changed the words and the film drew over them. The brief called for one change. This run
  cannot demonstrate original assets or four edits. ac9fae84 clarified scene parameters and
  5bb19452 separated controls from artwork. First previews arrived at 710–1,129 s and all
  four missed visual review at the 600 s cutoff. 4f51114d gives a late first picture one
  review opportunity. 54 contracts passed. Measure the cost and actual corrections live.
- iris-609 stopped during direction with no assets. “Create and export” and “16:9” each
  defeated short film detection. 7702924c recognizes both. The identical empty-board brief
  entered direction with one step in iris-610. This run predates 4f51114d. These are
  development runs, excluded from the deferred REQ-34 holdout.
- T4.1 ecb4a355 shared manifests (16 viewers, 28 tools), 39395346 viewer failure boundary and
  ab881e24 FFmpeg jobs. Five concurrent calls yielded two completions, two cancellations and
  one overflow refusal. Cross-project cancel refused. User choice between overlapping viewers
  and live fallback checks remain open.
- T6.1 43b9606a reports the last hour of board activity on Monitor. 110 backend checks,
  TypeScript and 32 frontend checks passed. Verify in the live Monitor after reconnecting.
- T7.1 8f8b3ceb checked the real Playwright 1.60.0 driver and the renderer assets. Scans passed
  for the 1641.2 MB frozen backend and the two binary-only inference folders.
- T19 DeepSeek. The 596 port failed at 2373 s with 18 renders taking 256 s and approximate
  model calls taking 1745 s. The 598 candle completed in 454 s. After d7c904be and 875fd6f3
  the 604 candle used the native flame on the first render and completed in 778 s. Model times
  rose from 258 to 592 s. No speedup claim. Both-model gate remains open.
- T19 follow-up. DeepSeek 603 traversed the castle in 492 s but duplicated a plate and
  entered a dark tunnel. With the preview limit in ebaf6938, port 607 used 9 calls and
  2 stills in 198.68 s versus 90 calls and 31 stills in 1757.48 s for 605. Same request,
  different scenes. The flat hull still misses the visual target. See pin_81ecd7db484a.
- Local 599 produced no candle clip despite exit 0. Five encoder trials timed out while
  NSIS ran on the same 16 GB host. Run separately and check the actual file. A missing
  scene operation and ambiguous water feedback also cost three calls before rendering.
- ca14e955 restored the 4K globe render from iris-593-flight-ds (S215). The opaque plaster
  still hides the interior. T18.6a needs a new visually successful film.
- 211aca68 T16.3 resolved page captures, scene renders and code graphics in three walkthroughs.
  A forged digest was refused. T16.2 remains subject to owner review.
- b1c05b59 Forge mesh walkthrough covered a through hole, section, measurements and export.
  The B-rep evaluator and the two-model gate remain outstanding.
- 3245570e restored camera keys in a replay of castle revision 77. The original autonomous
  attempt failed. e923e263 sends short silent scene clips through a single production step.
- 5b53d458 final light, five warm 4K pairs on RTX 3070. Final took 5.49 to 10.5 s and fast
  took 2.1 to 2.3 s. The software fallback stays bounded. Film integration remains open.
- 96b83f6f fixed-step cloth, 2d1d0061 sculpting with a browser save and undo,
  62cd7f90 water and 293ee439 smoke and fire passed the scene suite. Repeated frame checks
  and GLB exports cover the individual effects. Both model gates remain open.
- iris-594-castle-ds first part exhausted 80 calls. Revision 66 showed three cut arches and a red
  flag. Changes 2a59898d and c7eec508 target ignored light fields and repeated still review.
- 3e7f781c project tools passed a live temporary local server and preview walkthrough.
  0bb8d1f3 and 5f94036a connect chat, board and voice. The registry reports 25 entries with map,
  address and actions or reason. CT-21 and cross-surface live verification remain open.
- 257431a6 removed export footers from speech on three real poster replies.
  f32e6487 staged the share assets. The installer and clean-user checks remain open.

## Current work order — foundations across plates, 2026-12-13

**Interface first, owner 2026-12-14.** Apply REQ-36 and [D39](design.md#plate-studios)
to T14.3 and the other plates before resuming optional engine work. Keep
the existing creative acceptance gates and the formal benchmark deferral.

- [x] T15.1 Shared plate layout, selection, focused viewing, narrow controls and keyboard operation.
- [x] T15.2 Image studio with direct positioning, exact controls, source comparison, boundary evidence and a deliberate revision.
- [x] T15.3 Carry the hierarchy, contextual tools and lower evidence area into scene, drawing, Reel and playback.
- [x] T15.4 Carry the interaction into reading, code, responsive pages and the remaining structured plates. Verify selection-aware requests and cross-plate review.

**T15 interface evidence, 2026-12-14.** The shared studio covers the
currently installed plate views. Checked in Next against an isolated board
API with real media and saved revisions. Widths included 410 and 1320 px.

- Image selection, pointer movement, 1 and 10 px nudges, undo/redo, isolate,
  wipe, draft PNG, save/reopen and rejected stale second window. Tail / Face
  measured 7,037 pixels after moving the tail. Independent source alpha counts
  matched the UI for Letterpress / Crystal (65,326) and Overhead lines /
  Express (4,125). The threshold is 128 in both isolated passes. Shared area
  alone cannot establish whether the overlap is artistically intended.
- Verified scene lighting and surface inspection, drawing replay and visibility
  revision, shot selection, waveform, loop selection, 390 px page interaction,
  document outline, search, syntax and JSON row selection across pages.
- Followed a design to its code, saved a layer request and reopened a cell
  request on row 52. Rejected a stale comment. A request here is a comment
  for the next project turn. Live agent delivery and Tauri window behavior
  still need the integrated desktop gate.
- Scope of this pass covers the interface. Keep dedicated CAD, PDF rendering,
  animation, diagram editing and other module gates open where the workspace
  still shows source, extracted text or flat artwork. Keep the T14.3 engine
  evaluation and formal capability benchmarks separate.

**Plate references, owner 2026-12-14.** [D40](design.md#plate-references).

- [x] T16.1 Pinned plate references `obj:<id>@v<n>#<part>` with one resolver,
  cache and staleness rule. Image layers, Reel shots/overlays/layers/audio,
  scene textures and the user's object API. 16 contracts in
  `test_plate_reference_contract.py`. Live 2026-12-14 `iris-467-layerref`:
  Inkling put the Caption layer into the Promo as `obj:<poster>@v3#l2`, ok in
  411.9 s; independent resolve, export and frame check agree (PROGRESS S191).
  Earlier runs exposed and fixed board_read, menu, direction and coverage gaps.
  - 2026-12-16 audit: live gate passed (landmark workspace-plate-references-live, PROGRESS S191). T16.2 and T16.3 stay open.
- [ ] T16.2 Interface: linked-source label, changed badge with Re-pin, and
  drag a layer to another plate (interface agent; owner reviews first).
- [x] T16.3 More sources as their media paths exist: page capture, scene
  render and code outputs by name. Each keeps the pinned, refusal-first rules.

**Revision and verification loop, owner 2026-12-14 (top priority).**
[D41](design.md#revision-loop) (draft); inventory `pin_598604340189`.

- [x] T17.1 Defect record and producers for images and pages: `image_export`
  (pixel delta, overlap, repair hue) and `page_check` (problems, interactions)
  emit `{plate, version, where, measure, observed, expected, source, severity}`.
  `page_check` problems stop reading as ok.
  - 2026-12-14 built for pages, Reel export and scene status (`defects.py`);
    image records still open. Engine `page_check` on unchecked page plates.
  - 2026-12-16 audit: image, page, Reel, scene and hidden-text producers exist (`defects.py`); every T17.5 run used them.
- [~] T17.2 Blueprint part `check` reaches `item.check`; an inspect pass runs
  the named look tool after a producing part settles, at fixed coordinates.
  - 2026-12-14 the check rides as `item._part_check` (`item.check` is the
    workbench's Python expression). A check naming `image_export` gets an
    engine export of the image plate, with overlap on the two layers it names.
    Pages already get the engine `page_check`. Video and scene look tools wait
    on T17.5 (a full render per part is too costly to run blind).
  - 2026-12-16 audit: images and pages are inspected by the engine after a step. Open: video and scene parts.
- [x] T17.3 Open defects (UNVERIFIED included) graft one correction child per
  part with `expected_head` at the pinned version; at most 2 rounds; no round
  without a measurable change.
  - 2026-12-14 built as one revision goal per plate via `plan_expand` (2 rounds,
    must improve). `expected_head` is named in the goal text, not yet enforced.
  - 2026-12-14 enforced: a revision step's edits on its plate carry the measured
    version as `expected_head`; each own edit moves the pin. Video and scene
    marks name the program version (`from_version`, `scene_version`).
  - 2026-12-16 audit: one bounded revision per plate from the measured version (`expected_head`); a second open one is refused and a retried step withdraws its own (5de1f4bd).
  - 2026-12-17 verified the per-plate bound across sibling proposers. A failed check
    cannot clear earlier measurements. An inconclusive text transition stays visible
    without authorizing a rewrite. See [cross-model benchmarks](der-clm-audit.md#cross-model-speed-baseline-2026-12-17).
- [x] T17.4 Same-evidence re-measure plus unchanged neighbors; keep, roll back
  or stop; before/after pairs (pinned refs, both values) in the reply.
  - 2026-12-14 built: `_der_revision_outcome` compares the revision's latest
    measurement with its marks (better, worse, mixed, same, unmeasured). The
    pairs `obj:x@v1 -> obj:x@v2` go into the step result. A worse result
    restores the measured version while the revision's version is the head.
    Unchanged-neighbor comparison is still open.
  - 2026-12-15 built: when every mark names its layers (image overlap), the
    outcome compares the layers no mark named between the pinned version and
    the revision's version: "unmarked layers unchanged", or "also changed,
    not marked: X" and the verdict "better" becomes "mixed" (reported, not
    rolled back). Marks without layers (page overflow, video lint area) are
    not compared by layer.
  - 2026-12-16 audit: before/after, rollback and unmarked-layer comparison built (c3dddc7f, c435911f); a cut mark is counted again after a pair export (819bd4bb).
- [x] T17.5 Video (export problems, lints with purpose and `ui_px`, blueprint
  diff rows), then scene (inspection status). Live gate: unseen defective
  artifacts per plate kind on two models.
  - 2026-12-14: export lints get the `purpose` parameter and the filmed
    `ui_px`; reading lints (legibility, text, safe, caption) are medium
    defects, taste lints stay low. Scene "incomplete" was already a defect.
    Blueprint diff rows (missing = high, changed = medium) are defects on the
    video plate the diff names (`measured_plate`). Open: the live gate.
  - 2026-12-15 live gate, PAGE plate, Inkling (iris-487, RESULT ok, 1,208 s):
    seeded `body{min-width:1400px}`, prompt asked only for an "Open daily"
    line. The engine measured horizontal overflow on v2, opened revision x3,
    x3 edited v3-v7 from the pinned version, v7 page_check problems=0,
    outcome "better v2->v7", and the reply carried the before/after pair.
    Fixes found on the way: no-edit revision called "better" (9175d773),
    ambiguous click-probe selector as a page defect (63053f24), runaway hidden
    reasoning (41713cf5). Costs still open: x3 took 916 s (two ~300 s calls
    with ~300 output tokens - waiting, not decoding); run grade "capped" by
    s2 match=unclear. Open: image, video and scene gates; a second model.
  - 2026-12-15 live gate, IMAGE plate, Inkling (iris-491, RESULT ok, 746 s):
    seeded Title/Hours text collision (516 shared pixels), prompt asked only
    for a dark green background. The engine's new text-pair look found it on
    v4, revision x4 moved the hours, a real pair re-measure read 0 (reply:
    "before 516 -> after 0"). Fixes on the way: engine look after any image
    step (aa21c105), per-pair measure scope, unseen marks never "fixed"
    (ac2b9e31), node calls streamed for the repeat stop (9dba616b), prompt
    cache 2 GB + 8 checkpoints (b9e28d0e, ee212459: lowest free RAM 8.5 GB,
    was ~200 MB and five guard stops), edits are not new pieces (a3699316),
    node-step grade (83c328b0, bda1896f). Open: video and scene gates; a
    second model.
  - 2026-12-15 live gate, VIDEO plate, Inkling: iris-494 (RESULT ok, grade
    pass, 850 s) seeded a title past the left safe edge and asked only to
    add a "Visit us" caption and export. The export's reading lints opened a
    revision (2 marks), x4 moved the title inside 0.08..0.92 and re-exported:
    "better v6->v7". iris-493 (a mix change = a repair, 120 s) verified the
    mix but dropped the same mark; repairs now tell serious marks they did
    not change (6a4c14e6). The reply writer timed out once (iris-494) and
    the timeout resent to the second URL; fixed (fe91fcbc). Open: scene
    gate; a second model; T17.4 unchanged-neighbor comparison.
  - 2026-12-15 (owner): texture stretch is a scene defect. scene_render's
    inspection peak `pixels_per_texel` >= 2 is a medium `texture_stretch`
    mark (opens a revision), 1-2 is low advice. Measured: a 32x32 picture on
    a 4 x 2.25 plane at 960x540 = 16.2 px per texel.
  - 2026-12-15 gates iris-499..502 (DeepSeek image/page/scene, Inkling
    scene): page passed; image work right (pixels #0e3b2a) but reply said
    "not confirmed"; both scene replies hid the open texture mark after a
    revision that edited nothing (324ae45f). Owner decision: REPORT IT. A
    mark whose cure needs material the engine lacks carries `needs` (for
    texture stretch: the source size that would be sharp), opens no
    revision, and every final reply names it (`defects.user_marks`,
    `report._with_user_marks`: evidence row, then one appended sentence if
    the reply still leaves it out). 
    Live: iris-503 (DeepSeek scene, 121 s) reported "send a source image of
    at least 517x517 px (now 32x32)", no revision. iris-504 (DeepSeek image)
    got the green right but the revision x3 hit a provider rate limit, made
    no edit, and the reply said only "Done" over the open collision: the rule
    now covers EVERY serious mark still open at the end (`final_marks`, logs
    read together in plan order so a later fix closes it). iris-504 also ran
    run_command 15x with no socket AssertionError. iris-505: work right, reply
    "can't confirm" - the winning sub-step saw only "unchanged"; the reply
    now gets each edited plate's final saved state from the board
    (c481939e). iris-506 (DeepSeek image, 67 s): PASS - reply "#14532d",
    pixels 20,83,45, collision 516 -> 0, verdict better. iris-507 (Inkling
    scene, 958 s): report path PASS (3x "reported, not revised", reply asks
    for 517x517); the state row's instruction wording leaked into the reply
    and scene plates (kind model3d) lacked objects - fixed. Open: run grade
    capped on s3 match=unclear; Inkling 958 s; rect shapes default to a 4 px
    brand outline + 18 px radius (a full-bleed background shows a frame).
    Fixed the same day: closing call keeps its tool block (tool_choice none),
    the turn's menu order is each next node's prefix, scene id misses say
    the form, a board repeat on an unchanged board returns its result, and
    a full-frame rect has no default frame (d88bcb7e..907d1e0f). Proof
    iris-508 (Inkling scene): reply 958 -> 446 s, prompt reading 479 -> 240 s
    (54,407 -> 26,701 tokens), full re-reads 7 -> 5, loop 1 -> 0, grade pass,
    reply asks for 517x517.
  - 2026-12-15 (second session, iris-509..521). Judged on the saved plate and the
    pixels, never on the reply or the grade.
    DeepSeek video iris-510 PASS (136 s); iris-509 named the stale v6 file
    (b54c2ba8). DeepSeek image iris-506 passed before the cut-text check existed
    and its poster has a cut title: repeat it.
    Inkling video, open: 511/512 raw step dump and an export beside the revision
    (f86feda8, 0a81d364), all 60 tools on the export step (ba0e9f8a), 513 caption
    on the FIRST second (3f98e78d), 514 vague edge finding (a02615e2), 515 two
    texts overlap under a declared height (a1d78c23). Not repeated since.
    Inkling page, open: 516 guessed at "too wide" and shrank the heading
    (a1d78c23); 517 all right except the strip's padding (52c0d8e4). Not repeated
    since.
    Inkling image, open: 518 said "dark green" over a grey poster (3f826db4), 519
    stopped undone but said so (6d1d8cbe), 520 picture right, reply with garbled
    numbers (67ea8cd0) and no declared `fill` (fad7437b), 521 see the hand-off pin.
    522-524 (Inkling image): 522 passed its numbers in 447 s (picture not looked at), 523 failed by eye
    (texts interlock, S197), 524 PASS by eye in 575 s (one export took 87 s at 470 MB free RAM).
    Answer loops end since d8351067 (S196), one open revision per plate since 5de1f4bd. Left:
    Inkling video and page, DeepSeek image.
    525-527, looked at: Inkling video PASS (542 s), Inkling page PASS (412 s), DeepSeek image
    PASS (107 s). CORRECTION: iris-508 (Inkling scene) is NOT a pass: the sign hides 79 % of
    "Open daily". Hidden scene text is now a defect (hidden_text); repeat that gate. 500, 503
    and 510 hold by eye. These gates give the model a prompt and a plain plate, no reference:
    they prove edits, repairs and true replies, not design quality (owner, 2026-12-15).
    iris-543 (Inkling scene, 312 s): PASS by eye. The text was 0 % visible, hidden_text opened a
    revision, and it now stands clear below the sign. All four plate kinds have passed on both models.
    New stills go through one step (7ae45af5): DeepSeek 2 of 3 finished, Inkling 2 of 2, iris-538..542.
    Runs up to 518 used a read batch of 64 and a fixed GPU split, slower than the
    app; from 519 the app sizes the load (e941d41c). Never compare times across.

Read [REQ-35](requirements.md#req-35--reuse-accessible-controls-and-independent-revision-d38-owner-2026-12-13),
D38 and [the audit](foundations.md) first. Owner decisions `pin_28c65912c404`
and `pin_ee7bf2db73c9` supersede the sequencing below. Keep prior acceptance gates.

- [x] T14.1 Inventory current plate paths, locally available components, gaps and
  next evidence. No formal benchmarking in this phase.
- [~] T14.2 Three.js lighting and physical surfaces. Ship preview and checked
  save alongside agent controls. On 2026-12-14 verified local HDR lighting,
  partial material updates, clear coat, contact shading and transparent frames.
  See [evidence](foundations.md#t142-development-evidence--2026-12-14).
  Retain clean installation, map controls, exchange and cost checks. Continue
  T14.3 on actual image boundary failures alongside these remaining gates.
- [~] T14.3 Precision image editing and review. Exercise Paper.js, OpenCV,
  Skia/CanvasKit and OpenColorIO on actual boundary, typography and color gaps.
- [ ] T14.4 Optional production rendering. Integrate Blender Cycles, Geometry
  Nodes, Cryptomatte, OpenImageDenoise and Poly Haven assets. Evaluate Unreal
  Lumen and Nanite in a shared optional Unreal path under REQ-32.
- [ ] T14.5 Carry the same novice UI and revision loop through all rows of the
  audit. Continue T13.2 with unseen image, page and audio repairs. Keep T9.5
  and T10–12 open until their respective gates pass. T13.4 remains deferred.

## Creative acceptance order — 2026-12-12

Read [REQ-33 and REQ-34](requirements.md#creative-priorities) and
[D37](design.md#creative-verification). Apply these priorities within T14 and
retain the existing wave acceptance criteria.
Use the project-local MCM server to retrieve the following decisions by title with
`pin_search`. Verify the returned IDs. These are development records.

| Pin | Search title and purpose |
| --- | --- |
| `pin_5474d12f4baa` | Workspace 10/10 priorities and the smaller-model hypothesis |
| `pin_1d8887e9b4d4` | Workspace 10/10 benchmark protocol for independent Inkling runs |
| `pin_2faf207d7e72` | Workspace 10/10 for code-driven creation and cross-plate interoperability |
| `pin_83608c2ab689` | Workspace 10/10 for editability, iteration and autonomous verification |
| `pin_58ddedc0949e` | Workspace 10/10 for illustration and transfer to other media |

**Baseline.** Commit `c7928874` and landmark `lm_1d5dcc7bc93fc2a9` cover JS passes,
HTML layers, SVG painting, Reel source bindings and textured GLB motion. Inspect
`pin_523a9f75ec4d` and `pin_0c6842517799` for worked examples and failures.
These are development examples. Neither model has a measured suite score yet.

### Next implementation sequence

- [x] T13.1 (P0, T10.2) Trace JS into image designs and Reel uses. Show bound vs current
  versions, changed and missing sources, and changed vs preserved passes after rebuild.
  Check a one-parameter edit, a deliberately unchanged pass, local correction, divergent
  edit, reopen, undo and stale export. Never silently rebind a previous use.
  - Live evidence on 2026-12-12, `pin_e2c9bf1bdda5`, board `iris-revisions-447`.
    Changing one JS value changed Readout only. The source and exported composite
    differed inside the same rectangle [96,237,596,454) and Grid stayed byte-identical.
    Readout retained 81% opacity. Undo, redo, reopening and branching exposed the
    correct versions. A stale base creates a branch **and advances the head**.
    Removing the source reported it unavailable on both consumers while the original
    Reel HTML remained readable. Restoring it exposed the revision difference again.
  - Drawing and design plates were exercised at 1920 and 720 px window widths.
    Drawing replay shows SVG child order in five steps per layer. It cannot recover
    original stroke timestamps. Source isolation shows a pass before local edits.
  - Applying a fade to Readout at design v4 showed “Preview out of date” until
    export. Only the composite changed, within [194,237,596,454). The JS binding
    stayed on v2 with v3 available. Preserve both checks in future repair loops.
- [~] T13.2 (P0, T11.1–3) Give small models a short source-level repair loop. On a real
  defective output, inspect, locate, patch, compare and either verify or report the limit.
  Record first-pass vs recovered success and evidence cost. Repeat for an interaction and audio.
  - 2026-12-14 · Same-tree replay on `382d8820` (`repair-447/iris-453-*`): all five
    known cases ok. Pelagia 137.3 and 133.0 s, Night desk 151.8 s, Pavilion 111.8 s,
    Studio ident 144.6 s reply_s. Independent ffmpeg read −18.0 LUFS. Pavilion's Wall
    measured (143,92,0), hue 39° but dark amber: hue alone over-claimed “orange”, so
    the reply now states the measured color. An unclear target (`iris-454-ambig`,
    two posters) ended as an error in 43.4 s naming both plates, with no edit. A
    refuted head is restored at turn end only while still current (contract
    `test_workspace_repair_contract.py`). A new label case
    (“On my Night desk Workspace page, rename the Reserve button to Book now …”)
    first ran as a creative direction turn with no repair check (`iris-455-label`),
    because the repair verb had to open the request and “rename” was absent. After
    routing fixes it verified a button saying “Book” (`iris-456-label`, 108.8 s): the
    click was the only measured requirement. Requested labels are now measured.
    `iris-457-label` refused v3 (clicks passed, label missing) and verified v4
    showing “Book now” with hours unchanged in 142.7 s. Known click case still ok
    (`iris-455-click`, 117.5 s). Open: lightness/saturation targets, other
    multi-part requests (two layers, two pages), unseen subjects.
  - 2026-12-13 · Five Inkling development runs on the same repair build, before
    the later code-image creation changes. In `repair-447/iris-451-*`, both
    Pelagia replays reached v2 (228.88 and 199.47 s), 280° for 282° requested,
    with Bell and oral arms unchanged. Pavilion v4 (128.83 s) measured 38°
    for 39° requested with Caption unchanged. Night desk v3 (159.76 s) showed
    Seat reserved on phone and desktop and retained 8 pm. Studio ident v5
    (171.15 s) moved from −24 to −18 LUFS with identical decoded video hashes,
    120 frames at 30 fps. Timings are reply_s. These are known development
    cases. Ambiguous targets, multiple edits and downstream rollback remain open.
  - 2026-12-12 engineering gate on isolated board `iris-revisions-447`. The real
    [Workbench worker](../../architecture/WORKBENCH.md#workspace-checks-in-one-program-t132)
    ran authored scripts with board-tool callbacks. The operator supplied the edits.
    Three deliberately defective cases failed their initial checks and passed after
    repair. Timing below covers worker checks only, excluding edits and rendering.
    These are development cases outside the held-out corpus.
    - Image, three reads per check. Followed a stale binding to its source and changed
      one value. Grid stayed identical. Readout and final PNG both changed inside
      [97,237,696,454). Source v4, design v5 and render v4 agreed after reopening.
    - Interaction, two calls per check. Phone and desktop showed the wrong confirmation
      at v1 (6.66 s), then the expected text at v2 (1.84 s). Repeated on three viewport
      sizes (3.26 s). A click with unchanged text correctly failed.
    - Audio, two calls per check. A 4 s cut measured −23.8 LUFS (0.37 s), then
      −15.8 LUFS against a −16 target (0.38 s). Reopened draft matched cut v8.
      A separate 5 s bed measured 6.16 s including its tail.
  - Chromium checks covered shot navigation, filtering, real waveform display, looping
    a marked range in both players, viewport width, source view and restarting a page.
    Review marks are local. They do not trim the source.
  - Inkling 2 Mini trial through the headless IRIS WebSocket gateway. Both roles used
    the same local MoE model, 32,768 context and 18 GPU expert layers. Two fresh
    projects, same initial HTML and short request, no manual patches during either
    run. Each evaluation had an external 720 s observation limit. This is independent
    of the application's progress window. Headless startup omitted background services,
    including engine ledger initialization. Use the saved page for evidence.
    - `iris-lab-448` remained at v1. The direction step tried to plan a new piece.
      Clicking the button still showed the wrong state on phone and desktop.
    - `iris-repair-448` reached v2 after routing repairs directly. The model updated
      the source and reopened it. Independent browser checks saw the intended state
      on both sizes with CSS, article, title and button label intact. The first phone
      click timed out despite the correct resulting text. The same check passed on
      repeat. Neither gateway run reached a completed, verified reply in time.
    - The second lookup used 19 scripts. The run logged 13 board map reads.
      Follow-up changes advertise board_open for page and plate steps and show
      Workbench how to follow a unique map match to its versioned body in one program.
      Measure again before attributing any reduction to that change.
  - 2026-12-12 follow-up on the same interaction, model, profile and external limit.
    Timings run from the request after model load. Count completed Workbench scripts
    separately from callbacks and direct tools. Each build has one development run.
    - Exclude setup attempt 449. An unregistered project fell back to personal.
      The three emitted plan cards were soft removed and the other active objects
      compared unchanged. Register and verify the folder in the temporary config
      before sending a prompt. Check the actual project in the board feed.
    - 450 after lookup guidance. Source opened at 73 s, first saved edit at 105 s.
      Eight map reads and 23 scripts. Two replacements removed the output and
      script. Four board calls were blocked as duplicates. Both independent
      interaction checks failed on v3. No completed reply by 720 s.
    - 451 after protecting replacement arguments, prioritizing source edits and
      refreshing repeat detection after writes. One map read, nine scripts, two
      failed attempts recovered without intervention. Source opened at 89 s.
      After a rejected DOM replacement, an exact edit at 109 s changed only
      the state literal. Reopened v2 and verified phone and desktop at 129 s.
      Zero duplicate board blocks. Completed reply in 316.55 s. Nine additional
      direct tool attempts included eight redundant calls in the last step.
      Independent checks on unchanged v2 passed 3/3 desktop and 2/3 phone.
      The first phone attempt saw unchanged text. Preserve the original browser
      error when reporting unchanged text. Count this as autonomous recovery
      with a reliability issue. No held-out score follows from these runs.
    - A separate 210,544-byte page failed to return its full source before the
      blob read fix. Afterward a targeted edit retained the large payload and
      both browser sizes passed. Malformed replacements left v2 unchanged.
  - 2026-12-12 · Development run 454 failed (pin_bd2602989fa4). At the
    720 s harness limit an empty text layer had created v2 and the PNG still
    referenced v1. The requested layer was unchanged. Reject empty batches,
    unsupported fields in place of edits, invalid filters and stale base versions.
    Tool success, a newer head and a current export each need an independent
    check of the requested outcome.
    Retry 455 used the same prompt, profile and byte-identical initial PNG.
    The reply after 412.24 s identified both layers and acknowledged incomplete
    work. Source, design and export stayed at v1. Count as a failure. The desktop
    was also compiling the UI during the run, so timing is descriptive only.
  - Remaining gate. Pass verified revision and check evidence into later steps,
    avoid redundant exploration and investigate inconsistent first phone clicks.
    Require autonomous post-edit verification and a completed reply.
    Repeat on unseen interaction, image and sound cases. Capture elapsed time,
    script and callback counts, regressions and interventions. Keep partial outcomes
    separate. Any manual patch disqualifies an attempt from an autonomous pass.
- [~] T13.3 (P0, T12.1–3) Develop original illustration studies across multiple visual
  approaches. Compare style, lighting and fine detail at final size. Transfer isolated layers
  into motion and a new 3D view. Inspect alpha fringes, material response, contacts and timing.
  - 2026-12-13 · `iris-depth-451` repeated the camera measurement below with
    depth rejection. Adding detail maps preserved the 679 visible samples
    and the same color peak. Covered porcelain returned zero visible samples.
    Passage measured a mean error of 0.657/255 in the magnitude of the luma
    change across frames 35–36. Transparent MOV preserved alpha at the checked
    frame. Inspect thin edges, translucent surfaces and the full shot manually.
  - `iris-fjord-451` Blue Hour is a code-authored 2D development study by
    Codex. The owner's reference matches revision 2. The library item
    `alpine-lake` v1 reproduced revision 5 at 1440 × 900 byte for byte. Seeking
    to 0.75 s changed only Wind on water. The reflected depth slices are
    specific to this viewpoint. Keep other styles available. Judge autonomous
    creation on new briefs separately from library reproduction.
  - 2026-12-13 · Boundary review in `iris-edges-451/Compare.html`. In v2
    water extends beneath land. The terrain silhouette alone controls edge
    coverage. A direct 1920 × 1080 replay of the corrected island changed
    15,315 pixels, all at the silhouette. Separate badge renders showed
    that SVG baseline spacing shifted the center and cropping replaced the
    mask. Both now preserve the intended geometry. Existing designs keep
    their layer order. Use a fresh copy for the v2 stack.
    2026-12-13 • Ember Fox, Amber Glass and Night Transit rebuilt deterministically
    and isolated changes to Tail, Letterpress and Express. Inkling's unseen poster
    timed out with its five-layer JS on a document. Assisted replay found 45 and
    0 shared balloon/cloud pixels at 1200×900 and 1920×1080. A separate anchored
    copy reached 3952 and 9957. Independent delivery remains open. On the next
    fresh brief check whether the agent uses image_export overlap and delivers.
  - 2026-12-12 · P0 follow-up pin_7e05eabe5630, handoff pin_7cb4b4aed610.
    Treat the original terrain flythrough as a rejected draft. Scene renders
    now use PNG input, sample up to 13 camera views and retain the render and
    decoded image at the highest observed texture magnification. Reopen the
    scene and check inspection.current before comparing the two at 1:1.
    The projection measures local stretch in the view frustum. It can include
    occluded surfaces and miss short events. It cannot approve an artistic result.
  - Live iris-atlas-452 v14. Two 960 × 600 renders flagged the same color
    texture at (945, 286) at 1.50 s, 10.85 output pixels per texel along
    the most magnified direction. Frame mean absolute RGB errors were
    0.927, 1.336 and 1.350 on a 0–255 scale. Source detail needs review.
    In iris-glaze-457, separate roughness and tangent normal plates altered
    the same mesh under fixed light. The transparent clip comparison measured
    zero RGB error on the chosen frame. Alpha still requires separate review.
    Next verify visibility and temporal defects, distinguish delivery from
    draft previews and require verified repairs. Complete material, environment
    and art direction work before resubmitting a terrain study.
  - 2026-12-12 · Development evidence in iris-atlas-452 and iris-material-453,
    pin_c6c9e1f3c4ab. Pelagia separates water and animated bell geometry.
    Reusing the motion material at 960 × 684 yielded 366,899 transparent,
    255,509 partially covered and 34,232 opaque pixels on the isolated subject.
    Inspect edges on white and black in the design plate. Check the 30 fps
    motion study for continuity when replayed at different times.
  - The Narrows separates elevation, pigment and sunlight. Relighting changed
    sunlight alone. The first relief render exposed shadow stripes. Adjusting
    shadow bias improved the moving view. The exported grid has 263,169 vertices.
    Inspect grazing angles, silhouette detail and lighting against the original.
    A height field cannot describe overhangs. Use authored meshes for those.
    Both studies are editable library examples. Neither is a held-out attempt.
  - Shared editing policy (pin_c39293d445e4). A local model run can reveal
    general defects. Spend the implementation effort on the common tools.
    A human edit at v2 on iris-material-453 retained 68% opacity and screen
    blending through an agent rebuild at v3. Both source hashes stayed fixed.
    Use a real browser for saves. The recording stage isolates board mutations.
  - Pass image_export plate addresses to scene_edit for revision tracking.
    Keep the exact color and height pixels until an explicit update. Both the
    inspector and board_open should surface upstream changes. A design revision
    marks all of its bound passes for review, even if some pixels stayed the same.
    Raw media references remain independent snapshots.
- [ ] T13.4 (P0, T12.4) Freeze the separate evaluation corpus, thresholds and review process.
  Run the 240 attempts under REQ-34. Record failed and assisted runs. No claim of parity
  from one production or a passing engineering suite.
- [ ] T13.5 (transfer) Use new briefs to measure the effect on spatial rendering, animation,
  cinematic decisions, sound and interactive output. Prioritize the largest measured failures
  and retain verified reusable techniques. Repeat on unseen cases.

### Eight areas that guide each iteration

| Area | First useful change | Evidence required |
| --- | --- | --- |
| Professional rendering | Profile preview and final rendering, then improve light, materials, atmosphere and color where the image suffers. | Compare fixed views, cold/warm time, memory, cancellation and fallback output. |
| Procedural assets | Expose editable parameters, seeds, variation and independent passes for repeated detail. | Change density or scale and verify that unrelated geometry stays fixed. |
| Coherent art direction | Carry chosen medium, palette, lighting, texture scale and perspective into each receiving plate. | Compare isolated and assembled assets at the closest view. Justify deliberate contrast. |
| Animation and physics | Preserve camera curves, rigging, secondary motion, contact and timing across exchange. | Check trajectories, deformation, sliding, collisions and audio synchronization in rendered frames. |
| Visual intelligence and criticism | Inspect the weakest region, find its source and verify the correction against a control. | Measure defect localization, collateral changes and false success without hints. |
| Blueprint preproduction | Compare candidate compositions, light studies, animatics and transition ideas before full production. | Record which evidence selected the direction and which expensive rework it avoided. |
| Professional editing | Link selection to source, versions, parameter controls, comparison and undo in shared views. | A person and agent can revise the same object and recover previous states after reopening. |
| Creative experience library | Save verified editable techniques and limitations with provenance and correction examples. | Demonstrate reuse on a different task without leaking a project or benchmark solution. |

## Wave 0 — Decisions and baseline
- [x] T0.1 (OQ-2, OQ-4) DONE 2026-12-07: D19 xyflow, D20 comments wait + "send now" and the owner's
  one-conversation rule (new REQ-20): put the two open questions to the owner; write each answer into
  requirements.md "Decisions Locked".
- [x] T0.3 (C7): APPROVED 2026-12-07 (D21). INSTALLED + MEASURED 2026-12-07: `@xyflow/react` 13.0.3 (MIT;
  2.6 MB; adds @xyflow/system, classcat, react-compiler-runtime - MIT; bumps zustand 5.0.13 -> 5.1.0);
  `manifold3d` 3.5.5 (Apache-2.0 LICENSE in the wheel; 2.3 MB; cube(40) volume 64000.0); `cadquery-ocp`
  8.0.1.1.0 (wheel declares Apache-2.0 only and carries NO OCCT LGPL notice - IRIS ships the OCCT
  LGPL-2.1 notice + source link itself, C8; OCP 105 MB; cold `import OCP` 10.25 s -> lazy import in a
  worker, never on a turn). OPEN: cadquery-ocp pulled `vtk` 9.6.2 (~315 MB, BSD) and `matplotlib`
  3.11.2 + 7 deps (permissive) that D21 did not name - owner decision pending (keep, or remove them if
  OCP imports without them). RESOLVED 2026-12-07 (owner: remove what is not needed): OCP's native
  module loads DLLs from `vtk.libs`, so vtk STAYS (installed `--no-deps`); matplotlib + contourpy,
  cycler, fonttools, kiwisolver, pyparsing, python-dateutil, tzdata REMOVED (vtk's Python layer is never
  imported; `pip check` notes "vtk requires matplotlib" - expected; the installer build must install
  `cadquery-ocp` and `vtk` with `--no-deps`). Proof after removal: R3 fillet on one edge of a 40 mm
  cube = 63,922.7 mm³ (the D14 gate value), import + op 0.76 s warm. FFmpeg not downloaded yet (needs the source and file named to the owner).
  Original task text: verify each license and measure each installed
  size, then install. Get the owner's ONE approval for the dependency list: `@xyflow/react` (npm, MIT),
  `manifold3d` (pip into .venv, Apache-2.0 — re-verify the license file), `cadquery-ocp` (pip into
  .venv, OpenCascade B-rep kernel, D14 — verify the binding and OCCT licenses and measure the installed
  size), an LGPL FFmpeg Windows build (no --enable-gpl; list its filters against REQ-8 AC5). Nothing
  else may be added later without a new approval.
  - 2026-12-16 audit: approved, installed, measured. The LGPL FFmpeg 8.1.4 is in `resources/ffmpeg` and IRIS uses it (2026-12-16). vtk is gone: build123d brings the kernel without it.
- [~] T0.2 (all): baseline — run the three hub jest files (tests/frontend/workspace/viewsLane.test.tsx,
  tests/frontend/turnui/workspaceDrop.test.tsx, tests/frontend/stores/workspaceStore.focus.test.ts) and
  record pass state (2026-12-07: 3 suites, 22 tests, all pass, 67 s); run one developer-mode eval task that makes an artifact; note reply_s. — RIPPLE:
  none (read only).
  - 2026-12-16 audit: jest baseline recorded 2026-12-07 (22 pass). The reply_s baseline was blocked by the provider quota and never taken.

## Wave 1 — RETIRED by D23 (owner, 2026-12-07): no polish of the old hub
The old hub is replaced, not fixed. Its former tasks move:
- T1.1 undo -> T3.10 (one operation history in board_service; zundo removed with the old store).
- T1.2 persistence -> T2.1 / T2.5 (board_service storage; the old localStorage save is deleted when the
  store mirrors the backend).
- T1.3 boardSync -> T2.5 (always-mounted at the app root; listens to task, artifact, diff, `board:*`).
- T1.4 dead code -> the replacing commit of each part: T3.1 deletes KanbanCanvas/Section/Card,
  ArchiveDock (hub and chat-view strip), FloatingPanel + useFloatingPanel, WorkspaceToolbar, the
  TerminalSection and useFileWatcher call, isProcessing; T3.2 replaces AgentKanbanBoard; T3.4 replaces
  ViewsLane; T3.5 replaces WorkspaceTabBar; T2.1 deletes backend/config/workspace_manager.py. Tests that
  pin old parts (viewsLane, workspaceDrop, workspaceStore.focus) change in that same commit, stated in
  the commit message (CLAUDE.md 2026-10-25).

## Wave 2 — Backend board + projects (REQ-6, REQ-10, part of REQ-3/4)
- [x] T2.1 DONE 2026-12-07 (7bf86c8e). (REQ-10): `backend/workspace/board_service.py` — BoardObject/BoardVersion/CommentThread
  records, operations (upsert, version, move, link, comment, snapshot), one durability lane per board,
  storage under the resolved data dir, blobs by sha256 with a per-board budget. — RIPPLE: data-dir
  resolver (scripts/start-backend.py), durability_queue.
- [x] T2.2 DONE 2026-12-07 (backend/workspace/migrate.py, `python -m backend.workspace.migrate [--apply]`;
  measured: 1 old file, 0 objects - the old hub never sent a conversation id). (REQ-10 AC5): one-time migration of data/workspaces/<conversation>.json into project boards
  (dry-run flag; keep old files). — RIPPLE: main.py:2210-2254 old routes answer from migrated data for
  one release.
- [x] T2.3 DONE 2026-12-07 (8d803143; CT-5). (REQ-6 AC1, AC2, AC4, AC5): `backend/workspace/projects.py` — connect by folder or git URL,
  offline check, active project per strand; fill `active_project_id` (kernel/surface.py:2025) from the
  strand; context block (kernel/context.py:713-727); allowlist = active root (tool_bridge.py:4171-4190).
  — RIPPLE: run `python scripts/kernel_split_check.py globals --check`; manifest --write if a body
  changed on purpose; CT-5.
- [x] T2.4 DONE 2026-12-07 (backend/workspace/ports.py: listeners, run commands from the project only,
  IRIS-started jobs with bounded logs, stop only what IRIS started, "in use by"). (REQ-6 AC3): ports panel data — listeners per project (psutil net_connections filtered to
  the project's processes) + run commands start/stop/logs; never kill a process IRIS did not start. —
  RIPPLE: Tauri preview/open; .mcm/GOALS.md:75.
- [x] T2.4b DONE 2026-12-07 (port map from .env / package.json / compose + live probe; preview check +
  direct frame, see design C9; CT-7 with real processes). (REQ-6 AC3-AC3c, D7): port map — read each project's config/env (.env, package.json
  scripts, vite/next config, docker-compose) for frontend -> backend -> db links, confirm by a live
  request, draw them as board connectors; project-preview route for connected ports and project HTML
  files into the in-app browser (sandboxed, no credentials); CT-7. Do NOT relax egress_guard.py. —
  RIPPLE: browser_surface.py, useActiveFrameSrc.ts, Browser surface.
- [x] T2.4c DONE 2026-12-07 (CT-10): CapabilitySet.PROJECT_SCOPED_TOOLS / user_project_root /
  project_scope_ok (realpath, cd/pushd/Set-Location and `..` out refused; IRIS repo, data folder and
  runtime are never a user project); the menu offers them to a Personal turn in a user project (turn
  session on a ContextVar - get_available_tools() keeps its no-argument shape for its stand-ins); the
  runtime gate refuses outside the project with `scope_denied` (never escalated); the project folder
  is the turn's working root unless a tab/run bound one (never the IRIS repo). git_push, github_* and
  system tools keep the Personal block. REST: the hub's own project routes (/api/board/<p>/ports,
  run, preview, file) need no `_require_dev`; the git REST routes move to the scope check with the
  diff module (T4.2) - the only hub caller. (REQ-14): scope gate in backend/capabilities.py (`allows(tool, path, mode)`), path resolution
  before the gate, project-scoped REST routes, `project_create` with templates + git init; CT-10; fix the
  "developer mode" empty-state text. — RIPPLE: tool_registry.py:808/:824, main.py `_require_dev` routes,
  tool_bridge.py:2644-2660 (folder prompt stays for paths outside projects). Run in BOTH modes at the gate.
- [x] T2.5 DONE 2026-12-07 (8d803143; CT-1 both sides). REST `/api/board/<project>/*` + WS `board:*` events; CT-1. — RIPPLE: useIRISWebSocket.ts.
- [~] T2.6 gate 2026-12-07: unit + CT-1/CT-5/CT-7/CT-10 PASS. Live board half PASS (connect, board:*
  events incl. board:saved to a WS client, read "saved", ports, offline project refused before the
  turn). Live AGENT half BLOCKED by the model provider (429, then 402 free_tier_quota_exceeded - the
  owner's account); re-run `python scripts/gates/workspace_hub_wave2.py` when the provider answers. Original: unit + CT-1, CT-5 + behavioral B-5; live: connect a second folder project, switch,
  ask the agent to list files (root changes), switch back.

## Wave 3 — The canvas and objects (REQ-2, REQ-3, REQ-4)
- [x] T3.0 (REQ-16 AC10): DONE 2026-12-06 — concept v2 approved (D16): docs/Design/workspace-hub-2026-12-06/iris-workspace-field-v2.html.
  Original text: design gate — the concept in docs/Design/workspace-hub-<date>/ (IRIS ink theme,
  frontend-design skill): the field, plates, the Xur on the board, the work spine, trails, semantic zoom
  at three levels, the `◉` menu, comments as apertures, video/CAD/animation editors in place. The owner
  approves it before T3.1 starts; record the approval in Decisions Locked.
- [x] T3.1 FIRST SLICE 2026-12-07 (own engine, D25; field, regions, plates, trails, Xur, minimap, zoom levels,
  far labels counter-scaled, fit frames the plates; OS drop + paste; soft remove; UX pass in the browser pane
  found and fixed: undo only worked with the field focused, fit framed empty regions, zoom buttons lost the
  work, pointer capture ate double-click, far labels unreadable, a foreign drag crashed the drop). (REQ-2 AC1-AC2, AC5; REQ-16 AC1-AC9): canvas host with the OQ-2 library (xyflow recommended): pan, zoom,
  fit, minimap, frames, connectors, notes; offscreen placeholders; measure 500 objects at 60 fps and the
  REQ-2 AC5 budgets (open ≤ 500 ms, drag same frame); OS drop + paste (REQ-2 AC6); soft remove into
  "Removed" (REQ-2 AC4). Build T3.9 together with this task: the router owns every gesture from the
  first canvas commit. — RIPPLE: npm install approved (D21).
- [x] T3.8 2026-12-07 (Keel: all six sections, strip under 900 px, Dock drop target, Live ports + run/stop). (REQ-18, D17): the Keel — fixed column outside the camera; sections Waits for you, Plan,
  Dock, Live, Views, Filter (fold rows in the settings style); icon strip; K key; drop zone for parking.
  — RIPPLE: T3.2 (Plan section hosts the spine), REQ-6 ports (Live), job runner (Live), REQ-1 snapshots
  (Views).
- [x] T3.9 2026-12-07 (input.ts + camera.ts, CT-14 10 tests). (REQ-19, D18): input model — the gesture router (`components/workspace/field/input.ts`),
  BOARD / INSIDE / FILL states, click/drag split, camera goal with cancel, zoom hysteresis, keyboard
  parity, agent-action queue during user gestures; shortcut routing, find and multi-select (REQ-19
  AC11-AC13); CT-14. Do this BEFORE module work (Wave 5): every
  module mounts inside this router. — RIPPLE: T3.1 canvas library (OQ-2: if xyflow, disable its own
  wheel/drag handlers where they conflict — `panOnScroll`, `zoomOnDoubleClick` off — and route through
  input.ts); every module's wheel/drag handlers.
- [x] T3.2 2026-12-07 (backend/workspace/board_feed.py: plan steps -> task objects BACKLOG / IN PROGRESS /
  LEARNED / REVIEW from tool:call / result / error - the ledger, never a phantom; revisions supersede; the Keel
  Plan reads them; old AgentKanbanBoard + useAgentTaskEvents removed, D23). (REQ-2 AC3, REQ-4): AgentKanbanBoard becomes the work spine (REQ-16 AC3, same four states); plan steps -> BACKLOG via
  board_service from kernel/planning.py (on a lane); status from the ledger only (no phantom card). —
  RIPPLE: B-1; useAgentTaskEvents deriveStatus (:51-62).
- [x] T3.3 2026-12-07 (feed = event-bus subscriber, zero kernel edits; artifacts art:<document_id|turn_id>,
  diffs linked to their step; CT-2 + CT-4 (proven to fail on an inline write: 1.61 s)). (REQ-3 AC1, AC3): artifact/diff emit sites (event_bus.py:97, turn_protocol.py:510) also call
  board_service off the answer path; dedupe -> versions; CT-2, CT-4 (prove CT-4 fails on an inline
  write). — RIPPLE: kernel_split_check if kernel parts change.
- [x] T3.4 2026-12-07 (addLensItem -> board object art:<id>; workspaceDrop + projectBarLens tests rewritten, viewsLane test removed with the Views lane - D23). (REQ-3 AC4): drag and "To dashboard" (LensHost.tsx:70, :103; ArtifactChip.tsx; DiffMark.tsx;
  addLensItem.ts) produce the same BoardObject. — RIPPLE: tests/frontend/turnui/workspaceDrop.test.tsx
  (update, state it).
- [x] T3.5 2026-12-07 (◉ menu: note, comment, versions, park, fill, remove; project switcher at the Keel top). (REQ-2 AC4): selection actions (open, comment, edit, versions, remove) + project switcher in
  the hub header. — RIPPLE: composer ProjectBar.tsx:36.
- [x] T3.7 2026-12-07 (header controls + keys F/M/P/W/G/Enter/Space, drag with guides + snap + region light,
  resize, fold capsule, park to the Dock by drop or P, fill, own window = Tauri WebviewWindow on /workspace/plate
  (closing docks it back), held_by refusal, version history). Not yet live-tested in the Tauri shell. (REQ-17): plates — header controls + keys (F, W, G, Enter, Space); drag with guides and
  snapping; resize; fold to a capsule; `layout` and `view_state` on BoardObject (debounced on the board
  lane); own window = Tauri WebviewWindow on `/workspace/plate`, tether ghost, restore per board;
  `board_layout` tool with `held_by` refusal; agent actions animated (Xur, narration, undo); CT-12.
  Plus REQ-17 AC10-AC12: park in the Keel Dock (drag a folded plate there, or P), unpark by drag or
  open; fill the hub (⤢ / M, Esc back); agent park/unpark/fill/unfill;
  CT-15. —
  RIPPLE: src-tauri capabilities (second webview label); Next route for the plate page; BoardObject
  schema (CT-1).
- [x] T3.10 2026-12-07 (save state in the header; offline queue in localStorage, ordered, sent on return - CT-19
  client half; progress + errors on the plate; first-run guide; one history in board_service; one narration + one
  undo per IRIS turn; tips only at first). (REQ-21, D22): board states — save state and offline queue in the Keel header (persisted,
  ordered, re-applied), progress and errors on the plate, first-run guide, one operation history in
  board_service with inverse ops (store undo calls it; zundo kept only for view state or removed), agent
  turn grouping (one narration, one undo); CT-19, CT-20. — RIPPLE: T1.1 interim undo, T2.1 operations,
  T3.7 narration.
- [~] T3.6 gate 2026-12-07: UX pass in the browser pane done (six defects found and fixed, see T3.1); CT-2, CT-4,
  CT-14, CT-19 pass; B-1 core passes through the real event bus. Live B-1 through real agent turns and the
  reply_s check are BLOCKED by the provider quota (as T2.6). Original: gate: B-1 behavioral; live Mode B: a developer-mode task fills the board with no drag; reload
  keeps it; eval reply_s within baseline tolerance; REQ-21 AC7 UX pass with screenshots against concept
  v2.

## Wave 4 — Modules and comments (REQ-7, REQ-5)
- [~] T4.1 (REQ-7 AC1, AC3, AC4, AC5): manifest format, registry (frontend + backend), per-object error
  boundary, sidecar job runner (bounded queue, idle stop, cancel, progress events `module:*`). — RIPPLE:
  tool_registry.py:45 registration while enabled.
- [~] T4.2 (REQ-7 AC2): built-in modules: text/markdown, code, diff (reuse components/chat/diff/*),
  data/JSON, diagram, HTML page in a sandboxed iframe (REQ-3 AC5), image, PDF, audio, terminal/dev
  server (T2.4 data). — RIPPLE: ViewsLane.tsx ViewBody (:15-42) folds in.
  - 2026-12-16 audit: bodies exist for text, code, diff, data, diagram, page, image, audio, video, terminal, PDF and 3D (`Plate.tsx`). Open: rendered PDF pages and diagram editing (T15 note).
- [x] T4.3 (REQ-5 AC1-AC3): comment threads with module anchors; user edit -> new version + diff vs the
  agent's version. — RIPPLE: CT-6.
  - 2026-12-16 audit: threads, anchors, versions and undo tested (`test_board_service.py`). 2026-12-17 e7dbfeab exposes the diff from the nearest agent ancestor on board_open, including old-version branches.
- [~] T4.4 (REQ-5 AC2, AC4, AC5): agent tools board_read/board_comments/board_reply/board_add/
  board_update; open comments into context by relevance (kernel/context.py); comment_read and user_edit
  transitions as memory references (REQ-10 AC4). — RIPPLE: CT-3, CT-6; Oracle tool choice sees new
  tools (keep calibration rows, CLAUDE.md "THE ORACLE EARNS ITS JOBS").
  - 2026-12-16 audit: all tools built (0fea3622); open comments reach context, capped (CT-3, CT-6 tests). Open: `comment_read` / `user_edit` memory transitions are not in the code.
- [~] T4.6 (REQ-15 AC1-AC3, AC6-AC7): the rest of the facet tools — board_read/board_view/board_find/
  board_layout/board_task/board_snapshot, project_run/stop/ports, preview_open/preview_screenshot; tool
  descriptions and the planner's "board" step kind; Oracle shadow rows for new tools; CT-11. — RIPPLE:
  tool_registry.py, planning (step kinds), Oracle calibration (never delete rows).
  - 2026-12-16 audit: read, view, find, layout, task, snapshot built. Open: project_run / stop / ports and preview_open / preview_screenshot as agent tools.
- [ ] T4.7 (REQ-15 AC4-AC5): measure the tool model on content-heavy tools (page, anim script, Forge
  program) with the facet evals; route content to the reasoning role only where the bar fails; record the
  result as a standard (pin + PROGRESS row). Self-checks before "done" for every facet.
- [~] T4.8 (REQ-20 AC1-AC7): one conversation on every surface — comment turns in the project's
  conversation with the object chip in chat; "send now" through the chat steer/text gate; questions and
  permissions on the object + Keel, answered through the existing funnels; `@`/`#` object references in
  the composer; voice "this" resolution; stop in the Keel; a late steer re-sent as text; pending comments
  persisted. — RIPPLE: chat-view.tsx (:1821, :1859, :2277-2341), permissions.py:850-863 (project scope),
  ask_user_tool.py, steering.py; CT-16..CT-18, B-6. Needs T2.3 (`active_project_id` set).
  - 2026-12-16: AC1, AC2 (send now, one strand, one answer in two places), AC7 for comments and the thread's
    project are built; live gate iris-550 passed in 99 s. Open: AC3 (questions on the object), AC4 (`#` plates
    in the composer, links from a reply to its plate), AC5 (voice "this"), AC6 (state and stop in the Keel),
    a late steer re-sent as text.
- [~] T4.9 (REQ-22 AC1-AC5, D24): element registry (`lib/workspace/elements.ts`) + backend map walk;
  `board_read` returns the full map with Keel sections and `user_context`; `board:view_report` from the
  hub (debounced, in memory); `board_view` PNG with the address key; parity of every user control;
  CT-21. — RIPPLE: T3.1/T3.7/T3.8/T3.9 components each register their elements in the commit that
  builds them; REQ-16 AC8 list view reads the same registry.
  - 2026-12-16 audit: element registry, full map, user context, view report and board_view built. Open: CT-21 has no test.
- [ ] T4.10 (REQ-22 AC6-AC7): Oracle consumers `board_target` and `board_place` in SHADOW (declare,
  frame, rows with options, outside labels from undo / re-target / move); board tools into
  `tool_choice` and `tool_approval`; pick the job by oracle.md 4.2 (existing first); CT-22. Read
  docs/architecture/oracle.md sections 2, 4, 7, 9 first. — RIPPLE: decision_engine.py declarations,
  calibration rows (never delete), the Oracle tab lists the new consumers.
- [~] T4.5 gate: B-2 behavioral; live: comment on a code line -> agent answers on the thread and adds a
  version; undo restores.
  - 2026-12-16 audit: B-2 core passes as a contract test. Open: the live run.

## Wave 5 — Video and CAD modules (REQ-8, REQ-9)
- [~] T5.1 (REQ-8): video module — player with timeline/timecode comments; edit list (trim, split,
  join, audio mute/replace); FFmpeg sidecar with progress/cancel; preview proxy for odd codecs;
  `video_edit` tool. — RIPPLE: FFmpeg binary + LGPL/GPL build notice in REQ-12.
  - 2026-12-16 audit: player, timeline, trim by in/out, audio and `video_edit` live in Reel; used by every promo and T17 video run. Open: timecode comments and the preview proxy not verified.
- [ ] T5.2 (REQ-9 AC1-AC5, AC9-AC10): IRIS Forge engine in `backend/workspace/forge/` — program
  schema (the tool schema too), evaluator on manifold3d (lazy import, worker thread, 10 s and 2,000-op
  caps), per-op checks with the failing JSON path, face naming through booleans, sub-tree cache by hash
  (bounded), STL/OBJ/GLB/3MF/SVG writers; CT-9. No forma code. — RIPPLE: pip install only after T0.3.
- [ ] T5.3 (REQ-9 AC6-AC8): CAD module — tree + JSON editor with errors at the op, three.js viewer
  (shared renderer, C5; orbit, section, measure), check panel, exports; tools cad_generate / cad_edit
  (JSON patch) / cad_inspect / cad_export. — RIPPLE: three ^0.160.0 (lib/memory/scene uses it; do not
  upgrade blindly); Oracle tool choice sees new tools (keep its calibration rows).
- [~] T5.5 (REQ-13): animation module — the contract `{width,height,fps,duration,render(t,root)}`,
  the sandbox frame (C6, CT-8), player with scrubber and timecode comments, export: frame(t) -> PNG ->
  `jobs/encode` -> FFmpeg image2pipe -> new video object; tools anim_create / anim_edit / anim_export
  with the t = 0 / mid / end check. — RIPPLE: shares the FFmpeg job runner with T5.1 (do T5.1 first).
  - 2026-12-16 audit: code plates render `window.render(t)` to video (landmark workspace-code-driven-plates). Open: the anim_* contract, its player and the sandbox test CT-8.
- [~] T5.6 (REQ-8 AC5-AC7, D14): IRIS Reel — the edit program + pure edit ops (blade, ripple, roll,
  slip, slide, insert, overwrite, lift, extract), the filter_complex compiler, proxy render, scopes,
  captions from STT, loudness/ducking/denoise, export presets; agent tools video_edit / video_fx /
  video_color / video_audio / video_captions / video_inspect / video_export; CT-13. — RIPPLE: T5.1
  (the player and job runner); REQ-13 runner for titles; STT pipeline (read only).
  - 2026-12-16 audit: the edit program, LGPL filter check (CT-13), audio effects, looks, loudness and export built. Open: ripple, roll, slip and slide edits, scopes, captions from speech.
- [ ] T5.7 (REQ-9 AC11-AC13, D14): B-rep in Forge — OCP evaluator for sketch and feature ops, our own
  sketch solver (DOF, conflicts), fillet/chamfer/shell/draft/holes/patterns/sweep/loft, assemblies with
  mates and interference, measure and mass, drawings (HLR -> SVG/DXF/PDF), STEP/IGES import/export;
  Manifold kept for mesh objects and print checks; agent tools cad_sketch / cad_feature / cad_assembly /
  cad_drawing / cad_import. — RIPPLE: T5.2 (program schema, cache, face names); installer size (T7).
- [ ] T5.4 gate: B-3, B-4 behavioral + the C4 eval tasks (CAD cube 60,858 mm³ ± 0.5 % watertight, STL
  opens; trim 0:05-0:12 = 7.0 s ± 1 frame; ball animation 4.0 s exported to MP4); by hand and by the
  agent. Add D14 gates: "fillet one top edge of a 40 mm cube R3 and export STEP" (STEP re-imports,
  volume = 64,000 - (9 - 9pi/4) x 40 = 63,922.7 mm³ ± 0.5 %); "fully constrain this sketch" (DOF 0);
  "cut 0:05-0:12, add a cross-fade, captions, -14 LUFS" (duration, loudness ± 1 LU, cue count).

- [~] T5.8 (REQ-23, D26, D27): the promo gate (B runs only since 2026-12-08: prompt + B1 hint; best B7). Built 2026-12-07: board tools (T4.4/T4.6 core:
  board_read with the element registry, find, open, add, update, remove, layout, task, comments,
  reply, comment, snapshot), the stage (app/workspace/stage + Field stage handle: reveal, region,
  frame, zoom, inside, fill, out, select, thread, xur, narrate, keel, pace, pointer, click), the
  recorder (backend/workspace/media/capture.py), Reel v2 (media/reel.py: motion, speed, reverse,
  stills, color, per-cut xfade, overlay track with keyframes, subtitles, captions, voice, audio
  clips, ducked music, measured loudness correction), cards/text/graphics (media/scenes.py), beats
  (media/beats.py), the video tools (backend/workspace/video_tools.py) and the video/audio/SVG plate
  bodies. Gate: run A (prompt alone) and run B (prompt + hint) with
  scripts/gates/workspace_hub_promo.py; write the gaps; close them; repeat until A passes REQ-23 AC6.
  Follow-up (owner): the agent finds/extracts/makes audio with the browser and Phonon on its own plate.
  Follow-up (owner, 2026-12-07): after a successful gate run, keep named media assets in the app memory
  store (memory.db, by the agent's own names) instead of, or beside, the project folder, so no return
  path is needed. NOT before: assets in memory now would leak into later gate runs and spoil them.

## Wave 8 — Depth on every plate (D28, REQ-24, REQ-25)
- [x] T8.1 (REQ-24): Reel layers - tracks of text/image/graphic/clip/shape layers with transform
  keyframes (x, y, scale, rotation, opacity), entrance/exit animations, effects and blend modes;
  captions become text layers; `layer:<n>` / `shot:<n>` addresses; batches; CT-13 stays green.
  DONE 2026-12-08: media/layers.py + video_edit layer_add (normalize_layer at render - B8).
- [~] T8.2 (REQ-25 AC1): image plate editor + tools (image_edit program: layers, masks, adjustments,
  text, export) + the poster gate (A/B). TOOLS DONE (image_tools.py, media/imagecomp.py); open: the
  poster gate and the frontend editor.
- [~] T8.3 (REQ-25 AC2): page plate DOM tools + responsive checks + the landing-page gate. TOOLS
  DONE (page_tools.py: page_edit, page_check); open: the landing-page gate.
- [ ] T8.4 (REQ-25 AC3): CAD - T5.2/T5.3/T5.7 to full depth + the bracket gate.
- [x] T8.5 (REQ-25 AC4): IRIS Scene - our own 3D engine on three.js in the headless browser (scene
  program, materials, lights, cameras, rigs + IK, animation, frame-exact renders, GLB export; no
  Blender) + the turntable gate; renders feed video layers.
  BUILT 2026-12-08 (e23cab5f): media/scene3d.py (scene program: shapes, text + image panels,
  materials, lights + shadows, ground, fog, camera keys or orbit, object keys / spin / float,
  parents, rigs posed by angle keys or solved by IK each frame) + scene_tools.py (scene_edit,
  scene_render -> mp4, transparent mov or a still, a media name the video tools use); WebGL
  through SwiftShader in the headless shell. The turntable gate passes as
  backend/tests/contract/test_scene_plate_contract.py. Then (2026-12-08, 4154ffc1, 78a96127):
  import/export of glb, gltf, obj, stl, ply, usdz (+ fbx, dae, 3mf import), characters, creatures of
  any rig (sculpted skin per chain, textures, faces, clothes, clip blending, retarget by bone
  direction). Open: a board viewer for the scene plate; the agent using a 3D part in a promo run;
  a file downloaded from Mixamo itself; bone twist; face blend shapes.
- [x] T8.6 (owner's step 5, 2026-12-08): the audio effect chain - BUILT (4f5c4029): reel
  audio_fx_chain on every audio clip and the bed (reverb, echo, eq, high/low pass, compress,
  pitch with the length kept, telephone, chorus, reverse, width), LGPL filters (CT-13), a
  real-render guard (test_audio_fx_contract.py). Open: the live gate in a promo run.
- [x] T8.7 (owner feedback 2026-12-08): accents not wallpaper, one moment per key feature, a
  whole studio, variety before choice - BUILT (a6e8bb39): the critic's style score pays for
  accents (a shake on every beat is wallpaper), a "features" score from what board_film
  shows up close, blueprint `features` (required for a product piece) and `alternatives`,
  craft + spirit + direction goal. Open: the live promo run that shows it.
- [x] T8.8 (owner 2026-12-08): craft notebooks are GLOSSARIES, not grammar - every artist's terms in
  families, each term -> the tool or library kind that realizes it; lenses combine; the spirit
  (any hat, weigh everything, painter at the plate with the critic, build your library).
  lib/workspace/craft/*.md, craft.py; guard test_board_tools_contract (glossary test).
- [x] T8.9 (owner 2026-12-08): the studio library - tagged JSON items (motion, transition, effect,
  look, text, scene3d, sound, layout), 16 base items, the agent's own shelf in <store>/library,
  tool board_library (list/get fill/save). backend/workspace/library.py, lib/workspace/library/;
  guard test_studio_library_contract.py.
- [x] T8.10 (owner 2026-12-08): the motion kit (window.M: easing, stagger, splitText, drawPath,
  spring, counter, seekable timeline, play) injected into every video_graphic and layer page;
  ours (GSAP's licence is proprietary and restricts animation-builder tools - not vendored).
  lib/workspace/motion/iris-motion.js, media/scenes.with_motion_kit.
- [x] T8.11 (owner 2026-12-08): the blueprint EXPLORATION - every style dimension weighed (motion
  design, effects, transitions, camera, elements, 3D, 2D images, type, sound, library) plus the
  lenses combined; nothing forced (a 3D-required rule was rejected by the owner).
- [x] T8.12 (owner 2026-12-08): pixel lints in video_review (media/lints.py): hard cuts (structure
  correlation), soft changes, unique looks, flat %, smallest text, unbacked text over busy picture,
  duplicate-frame rate and longest freeze; guard test_pixel_lints_contract.py.
- [ ] T8.13 (owner 2026-12-08): deterministic board capture - board_film steps a virtual clock (rAF,
  performance.now, timers, Web Animations) frame by frame at 60 fps with optional sub-frame motion
  blur (ffmpeg tmix), instead of the real-time CDP screencast. NOT STARTED: design in
  docs/architecture/WORKSPACE_HUB.md 6.1 (open work); board_record stays real-time.

## Wave 9 — Composition state and coherence (D30, REQ-26)
Implementation detail and step order: `docs/specs/workspace-hub/composition-state-plan.md`.
- [x] T9.1 DONE 2026-12-10 (60 focused contracts; resolver guard fails on old Reel): one resolved Reel timeline and layer-lifetime reader shared by the renderer,
  `video_edit op=read` and `media/lints.py`. Prove transition-adjusted cuts, `on` versus absolute layers,
  beat offsets and the B20/B23 fixtures. Guard: `test_reel_program_contract.py` and
  `test_pixel_lints_contract.py`; do not change their inputs or tolerances to make them pass.
- [x] T9.2 DONE 2026-12-10 (19 projection contracts): `backend/workspace/composition.py`, the bounded read-only
  projection with roots, revisions, open comments, lineage, stale exports, ambiguity and project scope.
  New contract: `test_composition_state_contract.py`. Cover comments delivered earlier, layout-only
  changes, remove/restore, undo/branch, multiple roots and malformed programs.
- [x] T9.3 DONE 2026-12-10 (105 focused contracts): consume the projection in `blueprint.inventory()` and `video_edit op=read`;
  use the same lineage in `board_blueprint op=diff`. Keep all text bounded and never render during
  inventory. Update the existing video tool specs and craft critique for substrate consequences, not a
  fixed editing style.
- [x] T9.4 DONE 2026-12-10 (12 behavioral/concurrency tests): behavioral proof of nonlinear work: two independent plate edits survive;
  a shared-root edit branches; a comment during assembly reaches the next node; an old-head export is
  stale; a second project is untouched. No workspace-state phase domain and no new writer lane.
- [ ] T9.5 (REQ-26 AC8): live gates: the next no-hint promo run plus a mid-assembly plate-comment/steer
  run. Compare continuity, beat alignment, accent repetition, export lineage and user-visible truth.
  Update `docs/architecture/WORKSPACE_HUB.md` and `PHASE_DOMAINS.md`; landmark only after the live gate.

## Wave 10 — P0, trustworthy creation (REQ-27–29)

Keep T9.5 open. Each task ends at its observable gate. Do not add benchmark names, style defaults, a second planner, a new store or automatic retries.

**Creative quality and review criteria** (2026-12-11)

Judge the assembled artifact in its intended setting. A successful render, number of tools,
style label or structural score cannot establish quality. For each relevant dimension, record
the specific observation, where it occurred and whether it supports the intended effect.
Leave unavailable evidence unverified. Omit dimensions that do not apply.

| Dimension | Evidence to seek |
| --- | --- |
| Intent and clarity | What does someone notice first? Can they understand the action or make the next choice without a walkthrough? |
| Distinctiveness | Identify one decision specific to this audience or subject. What meaning would disappear if it were removed? |
| Hierarchy and precision | Inspect contrast, alignment, scale, legibility, edges and occlusion at actual use size, including the smallest important detail. |
| Continuity and physical credibility | Follow the same object, state or idea through changes. Check contact, anatomy, inertia, perspective, light and cause and effect where relevant. |
| Rhythm and restraint | Locate where attention stalls or moves too quickly. Check pauses, sound, emphasis and whether removing an element clarifies the work. |
| Editability | Reopen the source, change a meaningful parameter, verify its dependents and confirm unrelated work survives. |

During planning choose a distinctive direction and state the few relationships most at risk.
At review, generate one question from the actual result, starting with a measured finding or
an observed interaction if available. Compare the weakest place to the intended effect. Make
one targeted correction, then inspect the same location and its neighbors. Keep the stronger
version, or revert if it regresses. Stop when the brief is met or further changes lack
evidence. Report outstanding uncertainty. A prompt alone does not prove the loop ran.

**Implementation evidence so far** — A directly operated Workspace board produced an
editable timeline with authored graphics, a filmed interaction, a tracked label, sound and
a rendered scene. Live rehearsal exercised drag, resize, edit, comment, link, acceptance
and undo against a private board copy. Blueprint now passes relationships and review
questions into work steps. The unassisted comparison and rollback gates remain open.

- [~] T10.1 Source retention. Change video_graphic and _store, preserve source blob, actual media suffix, folder copies, effective settings and source link. Run test_board_tools_contract.py and test_video_inspect_contract.py. Exercise real opaque and alpha renders in an isolated project. Inspect bytes, reopen source and check quota, invalid path and folderless behavior. No migration of flattened files.
  - 2026-12-16 audit: source blob, typed files and folderless renders checked (a369c396, pin_fda7ca1b789b). Open: quota behaviour.
- [x] T10.2 Source revision. Bind uses to producing versions in board programs and composition.snapshot. Reopen after restart, distinguish identical pixels from different programs, revise one element, rerender only dependents and revert. No newest-by-default resolution.
  - 2026-12-16 audit: proven by T13.1 (one JS value changed one pass; Grid byte-identical; stale, undo, reopen) and by the pinned references of T16.1.
- [~] T10.3 Capture coordinates. Correct Field.targets and capture metadata. Run stageTargets.contract.test.ts and type check. Verify actual captured corners with expanded, collapsed and hidden chrome, partial visibility and differing viewport sizes. No hand-tuned offsets.
  - 2026-12-16 audit: `Field.targets` and viewport tracks corrected (a369c396). Open: the matrix of expanded, collapsed and hidden chrome.
- [ ] T10.4 After T10.3, align capture timestamps, prioritize requested targets and resolve attachments in Reel. Replay moving, cropped, retimed and overlapping layers. Record pixel error distribution, missing spans, latency and collision cases. No interpolation across cuts.
- [~] T10.5 Isolate rehearsal. Snapshot in stage, exercise actual selection, drag and resize first, then connect, edit, run, comment, accept and undo. Compare before/action/after and project hashes on success, abort and exception. No writes to the live board or external systems.
  - 2026-12-16 audit: rehearsal runs on a private board copy (83dccd6e, landmark workspace-rehearsal-action-frame-review). Open: hash comparison on abort and exception.
- [~] T10.6 Review truth. Inspect review_program, _shown, lints, export and review callers. Separate planned richness from observed outcomes. Compare static output from a motion-capable tool, decorated static subjects, genuine state changes, intentional holds and unavailable probes. No pass from tool origin. Run board, video and blueprint contracts.
  - 2026-12-14 audit: `_shown` and `features` keep instructed content apart from observed
    actions; motion stays unknown without a probe; lints measure decoded pixels and a freeze
    is advice, not a verdict. `video_export` claimed "picture checked" for a black-frame
    check only; it now names what it measured and leaves look, motion and meaning
    unjudged. 115 board, reel, lint, inspect and blueprint contracts pass. Still open: the
    critic's `level` (rich/solid/generic) weighs source kinds by tool origin, and the five
    comparison cases above have no recorded run.
- [ ] T10.7 Delivery. Trace two interrupted runs and a successful control from recorded events. Identify the exact terminating branch, fix only a demonstrated cause, then replay the same sparse tasks. Measure first-pass completion, reply_s, failed calls and repeated work. Verify resume after a user edit. No blanket budget increase.
- [ ] T10.8 Integration after T10.1–7. Run a short unassisted interaction with attached graphics, sound and a revision. Inspect current output, attachments and source after reopening. Then run the full T9.5 unassisted and steer gates. Keep results distinct. Record standards and landmark only on verified live success.

## Wave 11 — P1, creative feedback and workspace (REQ-30–31)

- [ ] Replay the same audience goal with two different examples through the production agent.
  Save prompt, model profile, tool errors, retries, interventions and output revision. Require
  zero operator edits to plans, calls, sources, timing and export. With sound muted, have a
  fresh viewer identify the feature, action and result from the finished work. Record missed
  claims with timestamps. Recheck after changing the example. A tool trace alone leaves
  comprehension unverified. Keep assisted runs separate from this gate.

- [~] T11.1 Extend blueprint and brief projection with optional author-selected relationships. Run blueprint and graph-expansion contracts with sparse and structured work. Check constraints survive a split, fold-back and resume without truncation.
  - 2026-12-16 audit: blueprint parts carry relationships into their steps. Open: no test that they survive a split or resume.
- [~] T11.2 After T10.6, adaptive review and repair. Inspect whole artifact, event windows, local geometry, motion and audio. Return evidence and uncertainty. Verify one source-local repair, unchanged siblings, regression rollback, unavailable vision and bounded stop. No generic questionnaire.
  - 2026-12-16 audit: the repair loop of T17 covers image, page, video and scene marks with rollback and a bound. Open: T10.6, audio and motion windows.
- [ ] T11.3 Craft discovery. Resolve everyday effect descriptions, surface valid related topics on misses and pair executable mechanisms with failure/correction examples. Compare failed lookups and artifact quality on unseen requests. No mandatory template.
- [ ] T11.4 WorkspaceHub, Field and Keel. Implement shared Field/Studio/Present navigation, semantic zoom, production visibility and inspector. Check keyboard-only traversal, contrast, focus restoration, reduced motion, large board responsiveness and clean capture.
- [ ] T11.5 After T10.2 and T11.4, anchor comments to region, revision and time. Verify targeted edit, stale-anchor handling, comparison and undo across views and project switches.

- [~] T11.6 Check task readability on real plans, long briefs, structured and malformed records, status-only revisions, folded cards and screen readers. Keep agent reads lossless. Verify review reasons and keyboard access in the live field.
  - 2026-12-16 audit: task plates show goal, status and reason (a369c396). Open: keyboard, folded and screen-reader checks.
- [ ] T11.7 Exercise one native and one authorized external operation in the same composition. Verify provenance, access denial, offline reopening, stale input, provider disconnect, local undo and retry without duplicate effects. No required MCP for core operations.

## Wave 12 — P2, spatial fidelity and transfer (REQ-32)

- [ ] T12.1 Exercise editable paths, type, masks and constrained motion. Compare sampled positions and deterministic rerender. Verify a local revision survives rescaling.
- [ ] T12.2 Run test_scene_plate_contract.py and inspect rendered scenes. Measure geometry, lighting, material response, contact, rig deformation, foot drift and camera continuity on rigid and articulated subjects. Expose missing evidence. No forced realism for stylized scenes.
- [ ] T12.3 Profile on target hardware. Compare cold/warm time, peak memory and output quality. Document optional engine decision, clean-install behavior and cancellation. No new required runtime.
- [ ] T12.4 Evaluate unassisted demonstration, diagram, kinetic type, physical object, character, interactive page, data presentation, multi-artifact assembly and revision. Reserve unseen prompts. Compare local and stronger models with identical tool access, brief, assets and budget. Record model/config, blueprint, tool sequence, failures, revisions, first usable time, total delivery, intervention, editability, defects and blinded preference across repeated runs. Report distributions by domain. No parity claim from one artifact.

Evidence baseline and scope decisions are in MCM pins pin_bd6b63a78905, pin_86d082739d5a, pin_8cfb80a89c82 and pin_0848f00d3a17.

## Wave 6 — Observability and standards (REQ-11)
- [~] T6.1 (REQ-11 AC1-AC2): structured logs + Monitor counts (objects by source, comments answered,
  module load/fail, sidecar runs, save time/size).
- [x] T6.2 (REQ-11 AC3): CT-4 as a standing guard; add a PROGRESS "Standards" row for board save time
  and the answer-path guard; pin before/after numbers (CLAUDE.md measured standards).
  - 2026-12-17 CT-4 passed with original load. S216 records ten saves and byte counts.
- [ ] T6.5 (REQ-22 AC8): the understanding evals ("what is waiting for me", "move this", "the chart on
  the left" among 30, "park everything that is done", "what am I looking at") on the real app; then a
  scoped Oracle report for board_target / board_place (oracle.md section 0 cohort rules) - switch a
  consumer on only if it earns the bar, else it stays shadow with the numbers written down.
- [ ] T6.4 (REQ-15 AC1): run every facet eval in BOTH modes on the real app; a facet that fails is not
  done (CLAUDE.md "A FLAG IS NOT DONE").
- [ ] T6.3: landmark per completed feature only after its live gate passes (record_test with the eval
  result -> define_feature -> crystallize_landmark).

## Wave 7 — Beta installer (REQ-12) — LAST
- [x] T7.1 (REQ-12 AC3, AC4): extend the release scan in scripts/build/build_backend.py /
  build_share.py to every bundled resource (llama.cpp-upstream junction included: binaries only, no
  logs, no models); bundle the LGPL FFmpeg + its notice and source link, and the Manifold notice; fail
  the build if `ffmpeg -version` shows --enable-gpl (C8).
- [x] T7.2 (REQ-12 AC1): `python scripts/build/build_share.py` -> one NSIS installer; report path, size,
  SHA-256.
  - 2026-12-17 build 7fe44372. Local copy verified at
    `D:/IRIS/Beta-7fe44372/IRIS Widget_0.1.0_x64-setup.exe` (1,442,143,382 bytes).
    SHA-256 `7d5a67e36b75f95c3fd83accf071ce9f35b6bca0bc2546ffcbdf8703f7f611a3`.
    BETA-TESTING.txt matched the tracked note. No existing clean profile or VM available.
- [ ] T7.3 (REQ-12 AC2): clean-profile test on a new Windows user account (or clean VM): install without
  admin, first run onboarding, defaults, empty store, no keyring entries, no conversations, no owner
  paths in UI/logs; try the board, a project connect, a CAD part, a video trim.
- [x] T7.4 (REQ-12 AC5): tester note (what to try, how to report, where logs are:
  %LOCALAPPDATA%\IRIS\data and logs/), placed next to the installer.
- [x] T7.5: give the owner the installer path, hash and the tester note. Do not upload it anywhere
  unless the owner asks.

## Dependency / parallelization notes
- Wave 1 is retired (D23); Wave 2 (backend board) starts first, Wave 3 builds the concept on it.
- T2.1-T2.2 (board storage) and T2.3-T2.4 (projects) touch different files and may run in parallel.
- T3.1 and T3.9 go together (one router from the first canvas commit); OQ-2 and the npm OK are done.
- Wave 4 T4.2 modules are independent of each other and may be split across agents (one module per
  agent; they share only the manifest format from T4.1).
- T5.1 (video) and T5.2-T5.3 (CAD) are independent; T5.5 (animation) needs T5.1's FFmpeg job runner.
- T5.2 and T0.3: the pip installs are approved (D21); install after the license and size checks.
- NO-CHANGE-verified areas (chat-view inline artifacts, dev_worktree, durability_queue) only need the
  contract tests listed; do not edit them.
- Wave 7 runs last, after every gate above has passed on the real app.

## Evidence authority across Workbench and Workspace

See [the lifecycle audit](der-clm-audit.md#audit-of-verification-authority-at-43926380).
Existing coverage C measures progress. Preserve the change-credit and
data-manifest contracts. Never use C or a model summary as a receipt.

- [x] EA1 Capture scoped evidence from actual calls on the existing
  node log. Separate local checks, mutation, completed command outcomes,
  versioned measurements and delivery. Preserve failures and uncertainty.
- [x] EA2 Observe reconciliation at live dispatch. Compare required
  parents to the pending assignment. Log missing, conflicting and
  potentially relevant evidence without executing less work. A request
  to run independently must still run.
- [x] EA3 Invalidate on changed or ambiguous inputs, amendment, stale
  ownership or mismatched revisions. Recheck before any future reuse.
  Measure each stage on both models, coding and board tasks. Keep
  scheduling unchanged until fresh independent outcomes validate reuse.
- [x] EA4 Keep independent viewport observations separate during revision
  and reporting. Recheck the final head at three widths on both models.

Ripple map covers plan and steering, ready selection, CLM offload,
native and nested Workbench calls, splits and joins, board inspections,
revision rollback, outcome labels, continuation, UI and delivery.
Check failed and missing results, in-flight commands, different targets,
opaque scripts, changes between read and publish, losing workers and
pause/resume. Retain every safety check and the agent's choice of plan.

## Plate capabilities across native nodes and Workbench (2026-12-17)

See der-clm-audit.md, Plate capability audit. Preserve creative choice.
The gates below precede reconsidering an additional Oracle consumer.

- [x] PC1 Keep the mode-authorized board catalog independent of CLM
  schema display. Preserve on-demand discovery and actual dispatch
  after a budget cut. Compare the Add and Put replay at small and large
  windows. Preserve native and callback restrictions, help misses, forced
  calls, specialized menus, browser isolation and fallback.
- [x] PC2 Share typed operation discovery between native and Python
  paths. Prefer explicit targets and observed kinds, versions and roles
  over word matches. Retain unrelated permitted operations on demand.
  Cover blank boards, ambiguous targets, source versus export, generic
  kinds and multiple media. Never make UI selection a global cursor.
- [x] PC3 Keep the objective and return address while visiting inputs.
  Reuse revision stamps, typed dependencies and the existing live view.
  Refresh at model boundaries. Show changed or unavailable inputs and
  preserve pinned history, open evidence, user edits and join conflicts.

Ripple map includes planning and steering, DAG splits and joins, native
and nested calls, CLM offload and restoration, blueprint inventory,
composition bindings, stale writes, fallback, undo/remove/restore,
session isolation and final verification. Bound per-node work. Do not
render or scan a project for every request. A dependency is not a new
scheduled step. Permissions, approval, cancellation, verification and
existing Oracle calibration remain authoritative. No new consumer.

Run unchanged relevant contracts and behavioral checks. Benchmark each
stage on both models on the same provider using the same isolated c15 and pagefix
tasks and verify final content and responsive widths independently.
Track errors, delivery, latency and tokens separately. Record replay
limits and independent creative gates in der-clm-audit.md.

### Related errors observed in PC2 and PC3

- [x] PC4 Allow an independent visible text reading on a page. Retain
  the stricter click transition contract. Scope evidence by viewport,
  selector and expected text so layout alone cannot settle a text claim.
- [x] PC5 Distinguish invalid DOM edits from runtime crashes in the
  handler and dispatch path. Reject invalid batches atomically and
  check selector indexing.

For these page-only changes repeat pagefix on both models with the same
independent browser checks. Use saved outputs for adverse-case replay.
Keep dispatch, permissions and evidence independent of provider.

- [x] PC6 Preserve dispatch result shape on a cache hit. In der-987
  a repeated page_check returned an extra result envelope and the
  Workbench script lost views. Compare fresh and replayed payloads on
  the same revision, including nested results, and keep the existing
  stale-input, expiry, turn and mutation checks. Rerun c15 and pagefix
  on both models.

### KR | Unassisted media delivery and review

Done when an isolated DeepSeek turn and then a fresh GLM turn have been
checked against the same raw assets and unchanged creative brief. Record
terminal status, elapsed time, tokens, file and board revisions, cuts,
beat alignment, holds, logo presentation and failures independently.
A playable export alone does not prove completion or taste.

- [x] KR1 Trace the coverage-stall replan. Preserve creation clauses
  and admit checked, revision-bound final exports from both tool paths.
  Never credit a draft, stale file, failed check or unrelated output.
- [x] KR2 Keep the review and renderer on the same composition clock
  and effects. Eliminate implicit repeated beat hits. Review slowed
  transitions in context. Distinguish current frames from timeline-only
  feedback and preserve measurements across valid export reuse.
- [x] KR3 Run unchanged targeted contracts and both live trials.
  Distinguish revision activity from measured improvement.
  Trials recorded in the DER/CLM audit. Neither model passed delivery.
- [ ] Clean end-to-end acceptance on one frozen build with independently
  reviewed output. Separate this result from running the trials.
  [KR5](der-clm-audit.md#kr5-unassisted-creative-review) ran both arms
  on efc43ebf. DeepSeek stopped before assembly. GLM delivered a checked
  MP4 but left the flagged freeze unchanged and ended in error. Continuous
  creative review and correction remain open under T10.6 and T11.2.
  For closure show the finding, changed interval, current render and
  independent comparison with surrounding shots, plus consistent delivery
  evidence and terminal status.
  [Next-session handoff](kr5-handoff.md) maps each failure to the original
  trace lines, code paths, proposed repair order and verification checks.

No changes to tests, model-specific coaching, forced shot templates,
runtime help, manual edits to the outputs or new D1 consumer.
