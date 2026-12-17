# Workspace lifecycle audit | 2026-12-17

**Recommendation.** Retain DER, BoardService and Reel as the starting point. A second graph database or scheduler has no demonstrated need. There are already several kinds of edges. Some can be joined today. Others were never expressed by the producer.

**Scope.** Read-only investigation at `c3effd3b`. Trace the actual creation, handoff, delivery and next-turn reads of two DeepSeek projects. Stop at identifying gaps and evidence needed for a design decision. No runtime changes, new schema, prompt edits, new render, user project edits or new evaluation cases. The [existing REQ-26 contract](requirements.md#req-26-one-current-composition-state-for-the-agent-and-the-user-d30) and [composition plan](composition-state-plan.md) already call for a derived view over the board. Source locations below are relative to the repo at the audited commit. Historical runs predate some current protections.

## What can be reopened

| Evidence | 611 • Watch it change | 612 • Strawberry |
|---|---|---|
| Project | iris-611-studio-ds | iris-612-studio-ds |
| Original turn | f27d634b-041 | 2cc4c224-97f |
| Board revision | 70 | 17 |
| Blueprint plate | obj:9ba89d284259 v1 | obj:1937acc7f8e9 v1 |
| Blueprint beats / DER material steps | 10 / 4 | 3 / 1 |
| DER film dependencies in AMEND log | x7 after x3, x4, x5, x6 | x4 after x3 |
| Selected film code | obj:241f73ec4968 v4 | obj:b590ff64b230 v5 |
| Reel | obj:9758e8ce2a0a v3 | obj:5f805290ff14 v3 |
| Export | Reel ID plus `-export`, from v3 | Reel ID plus `-export`, from v3 |
| Timeline | 45 s, 1 item, 1 audio row | 10 s, 1 item, 1 audio row |
| Separate overlays / layers / subtitles | 0 / 0 / 0 | 0 / 0 / 0 |
| Board comment threads | 0 | 0 |
| Full document / blueprint reader characters | 8,272 / 6,000 | 3,476 / 3,476 |
| Reopened snapshot | 1 shot, 0 layers, 0 cuts | 1 shot, 0 layers, 0 cuts |

The selected code in each project contains literal media identifiers. Joining those identifiers to the project media index, then loading **the recorded revision** through BoardService, recovers the following. Counts are entries in the scene's objects array, excluding extra instances. Parents are explicit parent fields.

| Project and scene | Media ID suffix | Scene plate | Used / head | Objects | Parents |
|---|---|---|---|---:|---:|
| 611 Shed | b3b09bf8f45e3477 | obj:abbf4214f9d1 | 4 / 12 | 40 | 0 |
| 611 Courtyard | 7464d9157ca47f2c | obj:4e1849162e4b | 2 / 2 | 111 | 49 |
| 611 Orchard | d27e598d35dc9041 | obj:51423864ed25 | 2 / 2 | 70 | 0 |
| 611 Loft | a5d47848f42cfc1a | obj:4bd10ec06c95 | 24 / 24 | 90 | 0 |
| 612 Cart | 928246204639017d | obj:75c3346299f9 | 4 / 4 | 59 | 0 |

All nine referenced media blobs (five scene pictures, two graphics, two audio files) matched their SHA-256 address prefixes. Both graphic HTML blobs matched their full SHA-256. These checks establish file identity. They cannot identify which pixels the animation drew or whether every referenced asset appeared. The literal lookup is an audit technique for these programs. It cannot safely generalize to arbitrary generated JavaScript.

## Trace from request to next session

### 1. Project, request and direction

The trial record retains prompt, reply and reply time. The bridge binds board operations to the session project, live turn and project root, with a personal-board fallback. Board writes run off the event loop. The current new-film classifier looks for a duration, creation request and board context. For a matching new task the planner can seed one original-task step and DER inserts direction. This shortcut landed between the two trials. Both logs show direction before the material steps.

See `backend/agent/tool_bridge.py:4155`, `backend/agent/node_executor.py:1296`, `backend/agent/kernel/planning.py:881`, `backend/agent/kernel/der/run.py:529` and `backend/workspace/board_tools.py:1085`.

**Free writing has a narrower meaning in this code.** The film direction step requests a structured plan. Later, free writing lets the model return the program as a fenced code block. IRIS extracts the program and issues board operations. There is no separate durable creative essay required by this path. This corrects the earlier diagram that placed a universal free-writing phase before blueprinting. See `backend/agent/free_writing.py:1-45` and `backend/agent/node_executor.py:2344,2593-2611`.

### 2. Blueprint to scheduled work

The full writer renders Markdown plus fenced JSON, including part IDs, dependencies and any relationship descriptions. The short writer accepts structured beats, look, facts and materials, then writes a Markdown document. The same short writer has a page branch. The measurements here concern films only.

The short path bounds facts, material text (700 characters), look (600), subject (400 separately in current code) and new material count (3 through 20 seconds, otherwise 6). The saved 612 material ends mid-word. In 611 the materials section begins at character offset 5,424 and the abbreviated read ends inside the first material. The 6,000-character read limit is reversible by opening the document directly. Text discarded before the document was written cannot be recovered from that document. Retaining JSON alone would still leave local transforms, IDs and actual execution outcomes to resolve.

The compiler already steers aesthetic choices. It asks for a modern animated-feature look, warm key, cool rim and detailed surroundings. Landscape scene goals specify 4K stills. These are meaningful constraints on variety and cost. The evidence does not isolate how much they affected either model's taste.

See `backend/workspace/blueprint.py:550-581,824-853,865-910,1088-1206,1321-1338`.

### 3. DER expansion and result handoff

The compiler puts goals in a pending queue. DER consumes them, maps part IDs to steps and schedules the work. The material steps are independent, the film has soft dependencies, and the scheduling order in both logs matches the compiled plan. 611 also ran an additional x8 repair during production. A dependency tells DER that the film should follow a scene. It cannot specify which wheel belongs to which axle.

For each completed material the kernel looks backwards for an image result. It records a media or design reference, path, description and optional measured bounds against the part ID in a bounded, process-local turn record. The assembly node receives these materials and a board inventory. The record is keyed by turn and capped at 200 turns. A new process had empty records even for both original turn IDs. Board source metadata on the sampled creations records the turn and author. It did not supply the DER step or blueprint part ID. The saved logs still help reconstruct scheduling.

See `backend/agent/kernel/der/run.py:289,465-519`, `backend/agent/kernel/der/node.py:1339-1372,3524`, `backend/workspace/blueprint.py:72-96,1210-1224,1279-1318`.

### 4. Native edits, Board and UI

Scene edits preserve a JSON program with local object IDs, transforms, materials, camera and optional parents. The renderer builds a parent hierarchy. 611 used real parenting in one set. Four independently created versions of Pim have local names such as `pimbody` and `pim_body`. A spelling match across scenes provides no proof they share a canonical model.

The cart has one `wheels` object with local copies at (±0.8, 0.3, 0) and a 90° Z rotation. Applying the group rotation gives (−0.3, ±0.8, 0) before any parent transform. One copy goes below ground. This mistake exists **before compositing**. Reconstructing every missing reference would still recover the same bad wheel positions.

BoardService stores revisions, parent and branch information, history, links, comments and view state. It schedules an atomic board-file replacement and stores large content as blobs. A stale base can branch when a caller supplies a base version. Automatic code rewrites in the film path omit the base that the page path supplies. This is a concurrency risk, with no demonstrated collision in these runs. The UI receives board events and updates its mirror. The versions and restore APIs expose history. A display update alone cannot establish a semantic link.

See `backend/workspace/scene_tools.py:300-360`, `backend/workspace/media/scene3d.py:1510-1514,1595,1667`, `backend/workspace/board_service.py:228-305,350-401,462-599,695-717,766-857`, `hooks/useIRISWebSocket.ts:1985`, `components/workspace/BoardSync.tsx:54`, `backend/api/board.py:92,265,336-397`, `backend/agent/node_executor.py:2604-2611`.

### 5. Scene to rendered material

The latest preview and inspection are attached to the scene's view state with a version check. The media index independently records which scene and version generated a still. A preview can therefore be older than the current head. In 611 the shed inspection is v4 and the head is v12. The v12 body is a restore-shaped command, not an object list. The original v4 is readable. Current validation was changed after this run. The audit preserved both revisions.

612's saved inspection includes visible bounds. 611's saved inspections predate that signal. Current samples exclude instanced meshes from those bounds, including the cart wheel batch. Bounds describe the source image before camera movement. They do not describe a persistent editable subject, mask, depth or motion track.

See `backend/workspace/board_service.py:661-677`, `backend/workspace/scene_tools.py:521-603`, `backend/workspace/media/scene3d.py:2287,2339`, `backend/workspace/video_tools.py:202-253`, `backend/agent/node_executor.py:1933-1955,2959`.

### 6. Composition choices and review

The short-film executor explicitly requests a whole film in one program. It filters `video_graphic`, `video_edit` and `video_export` out of the model-facing generation menu and invokes those operations itself. It creates a Reel, adds or replaces a clip, adds the score when specified and exports. The model can invent motion in JavaScript. The executor has already decided the editable granularity of its normal delivery path.

611 drew into a Film canvas. 612 used Ground and Type canvases. Canvas layers are internal to code. Neither project exposed those as separate Reel layers. The source code survives, but Reel cannot independently retime a hand-drawn comment or bind it to the sign underneath it. The four visible comment examples in 611 have no corresponding saved board threads.

Each run generated four candidate graphics. An explicit selection can win. Otherwise the executor ranks missing contact sheet, text warning and motion warning, in order, favoring the newer candidate on ties. 611 selected 4/4 with a text warning. 612 selected 4/4 with all three flags clear. Earlier visual inspection recorded drawn wheels in cut three disappearing in cut four. The flags contain no comparison of wheel grounding or retention between candidates. A clear result is insufficient evidence of visual correctness.

See `backend/agent/node_executor.py:1836-1846,2019,2377-2419,2515-2541,2993-3028`, `backend/workspace/video_tools.py:638-774,1146-1291`.

### 7. Reel, delivery and lineage

Reel resolves timeline, layer lifetimes and cuts. The item stores the selected graphic's source digest and code revision. The export has a produced link, original program version, session, turn, blueprint address, output path and measurements. Both exports record empty plate-reference and lens lists, a null look and no seed or taste. This does not establish absence of artistic direction. Both documents contain a look.

A fresh blueprint diff returned five aligned rows (export, version, duration, size/fps and loudness), sound unverifiable and deliver part missing for **both** projects. The diff uses the structured blueprint or an empty dictionary. The short writer supplies text, and the full-format deliver part is absent. The sound row is explicitly unverifiable in code. A score stored via audio_add also counts as an audio entry under the diff's SFX count. Neither finding means an export or soundtrack was missing.

See `backend/workspace/media/reel.py:335`, `backend/workspace/video_tools.py:1277-1291,1699-1712,1837-1907`, `backend/workspace/blueprint.py:1342-1465`.

### 8. Reopening, comments and later edits

A fresh process can read the board and resolve a single Reel without the original turn. Multiple candidate roots require disambiguation. Explicit IDs and turn-supplied targets can resolve them. The full blueprint root resolver expects a structured target naming a video. With a new turn, blueprint inventory was empty and an unaddressed blueprint read failed. Direct board reads, explicit document reads and the composition snapshot succeeded. This tests service recovery. It does not establish what an autonomous model would find from a casual follow-up.

The snapshot's `sources` walks one hop of board links in either direction. The only neighbor of each Reel was its produced export. Graphic bindings appear separately. The code revisions were current, the exports matched Reel v3, and the snapshot reported no truncation. This is locally accurate. It says nothing about the scene versions referenced inside code. The shed illustrates why current Reel, current code and changed upstream scene can coexist. A deliberately pinned historical source is valid and should stay addressable.

Open comments are collected against the root and related IDs. This can recover a delivered comment on an explicitly linked plate. A scene known only through a literal in code is outside that particular traversal. Explicit board reads and comment-to-turn delivery are separate routes. Neither trial had a real comment thread to replay.

The early repair route narrows matching to an image, page or video according to request wording when that route is selected. It does not itself traverse from a rendered clip to a model3d child. Direct scene tools can still address a known scene and part. No destructive restore or edit was attempted.

See `backend/workspace/composition.py:62-88,112-184,185-258`, `backend/workspace/blueprint.py:1226-1338`, `backend/workspace/board_service.py:870-900`, `backend/agent/kernel/turn.py:1900-1918`, `backend/agent/node_executor.py:1438-1490`.

## Existing capabilities worth preserving

| Relationship | Existing implementation | Boundary |
|---|---|---|
| Step follows another | DER expansion and fold-back | Orders work, including dynamically added work |
| Scene child follows parent | scene3d native transforms | Within a scene, provided the author declares it |
| Version references another plate | `backend/workspace/plateref.py:130-152,200-324` | Supported fields and named outputs, with shape-specific part support. Cannot identify arbitrary canvas pixels |
| Overlay follows a viewport target | `backend/workspace/video_tools.py:557-574,1620-1632` and `media/reel.py:478` | Requires recorded viewport track and valid unblended interval. Procedural camera effects are restricted |
| Reel uses a code revision | graphic source binding | Preserves program identity, not every object drawn by that program |
| Export came from Reel | produced link and from_version | One-hop freshness |
| User intent survives delivery | Board threads and related-plate snapshot | Requires a real thread and a discoverable relationship |

## Decision order before implementation

1. **Recover what is already present.** Reproduce the five revision joins above without guessing from titles. Treat direct links, pixel dependencies and outputs as different evidence. Check ambiguity when the same pixels have more than one producer. The media reader retains graphic source variants but assigns the latest index record by media key. Never silently promote an old source to its newest head.
2. **Decide what must be remembered at creation.** The part-to-result association, declared identity across appearances and intended local attachment cannot reliably be recovered from pixels. Preserve arbitrary code as a valid creative medium. A program with no declared editable parts should be honestly described at program granularity.
3. **Separate creative choice from execution convenience.** The one-program route reduces planning overhead. It also commits to a representation before the model chooses how independently editable the work should be. Compare that trade-off against existing native capabilities before designing more workflows.
4. **Evaluate actual continuity.** A future live gate should reopen an existing project in a new turn, identify a precise target, preserve intentionally pinned uses, change only the intended appearances and undo the change. Verify the underlying source as well as visible results. A separate first-shot check is still needed because perfectly preserved wrong geometry stays wrong.

## Evidence and limits

- Read original trial records and completed run logs under `D:/IRIS/scratch/alone/fieldwork`. Read board files and media indices under `D:/IRIS/store/boards/<project>`. These are local development projects. No production memory query or model reasoning transcript was required.
- Reopened via the actual board service in fresh Python processes. Compared `blueprint.read`, `board_open`, `composition.snapshot`, `blueprint.diff`, Reel bindings, media indices, selected blobs and historical scene programs. No second agent run or interactive UI session. The UI path was source-traced only.
- Existing checks, unchanged, **77 passed in 15.30 s**. Run from the repository root with the project Python.

```text
python -m pytest -q backend/tests/contract/test_composition_state_contract.py backend/tests/behavioral/test_composition_state_behavior.py backend/tests/contract/test_blueprint_contract.py --disable-warnings --tb=short
```

The tests cover declared links, comments, concurrency, branches, export staleness and structured plans. Passing those checks did not demonstrate the cross-boundary joins observed here. These two runs cannot rank models or establish behavior for every lens. No new engine or layer is justified by this evidence alone.
