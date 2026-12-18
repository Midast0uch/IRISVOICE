# Workspace Hub - the whiteboard (architecture)

Status 2026-12-12. Read this before touching anything under `backend/workspace/`,
`components/workspace/`, `lib/workspace/` or the board tools. It is the map; the spec
(`docs/specs/workspace-hub/{requirements,design,tasks}.md`) is the contract, and the run
history is `docs/reports/2026-12-08-workspace-hub-promo-handoff.md`.

**Start here for current work.** Prioritize code-driven creation, cross-plate interoperability,
editability and iteration, and 2D illustration quality together. The user and agent share
one project board. Creative sources include JavaScript, HTML, SVG and native programs.
Use direct edits for art direction and precision. Keep text, tasks and data directly readable.
The smaller-model hypothesis is that reliable feedback and reusable tools can close the
quality gap. Measure that gap on independent runs.

Read [REQ-33 and REQ-34](../specs/workspace-hub/requirements.md#creative-priorities),
[D37](../specs/workspace-hub/design.md#creative-verification) and the
[implementation order and five MCM pins](../specs/workspace-hub/tasks.md#creative-work-order).
The baseline is commit `c7928874`, landmark `lm_1d5dcc7bc93fc2a9`. It demonstrates
individual workflows. No model has earned a 10/10 benchmark score yet.

```
 user  <->  WorkspaceHub (Next.js, own canvas engine)  <-- board:* WS events / REST -->  board_service (store, versions)
                                                                                          ^
 voice/chat turn -> AgentKernel -> DER graph -> node (run_node) -> tool_bridge -> board_tools.HANDLERS
                      |  direction node: board_blueprint (plan)          |-> video_tools  (Reel: ffmpeg)
                      |  blueprint parts -> graph steps                  |-> image_tools / page_tools (Chromium)
                      |  plan_expand (grow the graph)                    |-> scene_tools  (Scene: three.js in Chromium)
                      |  progress window per node                        |-> craft_guide (lib/workspace/craft/*.md)
                      v                                                  '-> video_review / page_check (critics)
                   report (spoken + shown)                        exports -> C:\Users\<user>\Videos\IRIS
```

---

## 1. The board itself (store, objects, events)

**The clerk.** `backend/workspace/board_service.py` is the only owner of board state
(`get_board_service()`). Every op is applied in memory first, then saved on the board's lane.

- **Data model** (`_empty_board`): one dict per project board - `rev, objects, versions,
  comments, snapshots, views, history{undo,redo}, blob_bytes`.
- **Object** (a plate): `id` (`obj:<hex12>`, or `task:<card>:<n>` / `art:<id>` from the feed),
  `kind`, `module`, `title`, `links`, `source{by,...}`, `head_version`, `status`,
  `layout{x,y,w,h,folded,parked,window,parent_frame}`, `view_state`, timestamps, `removed_at`
  (soft remove).
  - `KINDS` (18): document, code, data, diagram, page, image, diff, file, video, audio, animation,
    model3d, cad, pdf, note, task, frame, terminal.
  - `TASK_STATUSES`: backlog, in_progress, review, learned, superseded, missing.
  - `LINK_KINDS`: produced, depends, comment, user.
- **Versions**: each edit is a version (`n, parent, by, meta, body` inline up to 200,000 chars,
  or `blob{sha256,bytes,mime,path}`). An edit against an old `base_version` becomes a branch,
  never an overwrite. A media plate's version body is its JSON program.
- **Undo**: one agent turn is one undo group (group = turn id); `HISTORY_MAX` 200,
  `SNAPSHOTS_MAX` 50.
- **Storage**: `resolve_board_store_dir()` = `resolve_memory_store_path().parent / "boards"`
  (on the owner machine `D:/IRIS/store/boards/`). Per board: `<project>/board.json`,
  `<project>/blobs/<sha256>`, `<project>/blobs/media_index.jsonl`. Blob budget 4 GiB per board.
  A corrupt file is renamed `board.json.corrupt-<ts>` and the board starts empty; a newer schema
  makes it read-only.
- **Concurrency**: an RLock per board; saves go to `durability_queue.lane("board:<project>")`,
  coalesced (one waiting save per board writes the newest state), written tmp + fsync +
  `os.replace`, retried with backoff up to 30 s. `hold`/`release` (TTL 5 s) mark a plate the user
  is holding so the agent does not move it under the hand.
- **Comments** (REQ-5, D20, REQ-20): a comment holds its plate, version, anchor and words. It waits
  (it is in the prompt of the project's next turn, `kernel/context.py _open_comment_refs`) or goes
  now: `POST .../comments {send_now}` picks the project's strand
  (`conversation_store.conversation_for_board`: the one last used for the project, else a new thread
  named after it) and returns `turn_text`; the hub hands it to the chat (`sendCommentNow` ->
  `iris:open_conversation` -> chat-view), which sends it as a normal `text_message` with
  `board_comment`. The gateway marks it taken (`_take_board_comment`) and puts the turn's one answer
  on the plate too (`_answer_board_comment`); a stopped turn gives it back. A comment one strand took
  is not shown to another. Guard: `backend/tests/contract/test_board_comment_turn_contract.py`.
- **Project of a turn** (`projects.py resolve_for_turn`): the message's own `project_id` (a comment),
  else the strand's saved one, else its thread's, else the board on screen (`view_project_id`, which
  binds a strand that has none), else the default (never saved). Saved in
  `conversations.board_project`; `conversations.project_id` is another thing, the MEMORY's folder id.
- **Events** (`set_emitter`; `backend/api/board.py install_board_events` broadcasts
  `{type, payload}` to ALL clients; each hub filters by project): `board:saved`,
  `board:object_upserted`, `board:object_removed`, `board:layout`, `board:comment_added`,
  `board:comment_answered`, `board:snapshot_saved`, and `board:project_changed`
  `{project_id, reason: connected|default|turn, conversation_id?}` from `projects.py` (a folder
  connected, the default changed, a conversation's turn moved to another project; a repeat turn in
  the same project is silent). `BoardSync.refreshProjects` refetches the project list on it; the
  view does not jump to the agent's project (REQ-21). Guards:
  `backend/tests/contract/test_project_changed_event_contract.py`,
  `tests/frontend/workspace/projectChanged.contract.test.ts`.

**REST** (`backend/api/board.py`, prefix `/api/board`): projects (list, connect, default);
`GET /{p}` (the board); objects (upsert, versions, restore_version, view_state, restore);
layout, hold, link, remove, undo, redo; comments (add, reply, resolve, pending); snapshots;
views and view_report; blobs (upload up to 512 MB, `GET /{p}/blobs/{sha}` with Range);
ports, run, jobs (stop, logs), `preview/{port}` (only a connected project's port);
`file?path=` (a project HTML file under CSP sandbox). No route serves the export folder.
The legacy `/api/workspace/*` (data/workspaces/) stays only for `migrate.py`.

**Around the store:**

| Module | Job |
|---|---|
| `projects.py` | Which project a turn works in: `resolve_for_turn` (turn's project, the conversation's last, the default, then `personal`). Projects in `data/iris_config.json`. |
| `board_feed.py` | An event-bus subscriber (TASK_START, TOOL_CALL/RESULT/ERROR, TASK_DONE/FAIL, DOCUMENT_RENDER) that writes on lane `board-feed`: one **plan card** (task object) per DER plan step, BACKLOG -> IN PROGRESS -> LEARNED / REVIEW, and `art:<id>` objects for artifacts. Zero kernel edits. `board_read` keeps plan cards out of the content regions. |
| `placement.py` | Regions `build, make, media, run` with fixed rects; `place_new`, `default_size`. Mirrors `components/workspace/field/layout.ts`. |
| `ports.py` | The local TCP ports a project's own processes listen on (dev servers): listeners, `port_map` (from the project's .env/package.json/compose), run/stop (IRIS stops only jobs it started), `preview_allowed`. |
| `migrate.py` | One-time move of old `data/workspaces/<conversation>.json` into the personal board (dry run by default). |

**Board tools** (`board_tools.py`, `run()` dispatches and never raises; it falls through to the
video, image, page and scene `HANDLERS`): `board_read, board_find, board_open, board_add,
board_update, board_remove, board_layout` (move, resize, fold, park, window, dock, frame, link,
arrange), `board_task, board_comments, board_reply, board_comment, board_snapshot,
board_verdict, craft_guide, board_blueprint`, plus the media tools of section 6.
`backend/tests/contract/test_board_tools_contract.py` asserts `NODE_BOARD_TOOLS` equals the union of
all `HANDLERS` (37 names). `board_tools.element_registry` reads `lib/workspace/elements.json`.

## 2. The frontend (the field, plates, the Keel)

The frontend is a mirror. It never decides truth; every change goes through `boardApi` and comes
back as a `board:*` event.

- `components/workspace/WorkspaceHub.tsx` - composes the Keel and the Field, loads the mirror,
  sends ops. Mounted by `components/dark-glass-dashboard.tsx`.
- `components/workspace/field/` - our own canvas engine (D25; `@xyflow/react` was approved but
  the field is our own):
  - `Field.tsx`: the field; only the visible plates render.
  - `camera.ts`: the camera runs outside React in a rAF loop.
  - `input.ts`: the gesture router (wheel, keys, drag; `AgentQueue` so agent moves never fight the
    user's hand).
  - `Plate.tsx`: one plate; its body switches on `kind` (code/file/data/terminal -> lines, diff,
    note, document/pdf, image/diagram -> design program or blob, video -> `<video>` or Reel
    progress, audio, page -> sandboxed iframe, task).
  - `layout.ts`: regions and placement (mirror of `placement.py`).
- `components/workspace/Keel.tsx` - the fixed backbone outside the camera (REQ-18, D17):
  Waits for you, Plan (the plan cards), Dock, Live (ports, polled every 10 s), Views, Filter.
- `components/workspace/BoardSync.tsx` - mounted at the app root; applies `board:*` events
  (via `hooks/useIRISWebSocket.ts`) to `stores/boardStore.ts` (zustand); save state refresh
  debounced 300 ms.
- `lib/workspace/boardApi.ts` - REST client; an ordered offline queue in localStorage
  (`flushBoardQueue`); `blobUrl(p, sha)`.
- `lib/workspace/addLensItem.ts` - puts a chat artifact or diff on the board as `art:<id>`, so a
  new version of the artifact is a new version of the plate.
- `lib/workspace/elements.json` - THE registry of board elements (22 types) and **stage moves**
  (20: fit, region, frame, reveal, zoom, inside, fill, out, select, thread, xur, narrate, keel,
  clear, wait, pace, pointer, click, hidePointer, pan). The agent's `board_film` moves and its
  understanding of the board (REQ-22) both come from this file.
- `app/workspace/stage/page.tsx` - the board for the recorder (`?project=&clean=1`), opened only
  by IRIS's headless browser; `window.__irisStage` runs the stage moves.
  `app/workspace/plate/page.tsx` - one plate in its own window.

**Filming the board** (`media/capture.py`): headless Chromium (`media/chromium.py` finds the
Playwright build) opens the stage page on `IRIS_FRONTEND_URL` (default `http://127.0.0.1:3000`),
runs moves through `__irisStage`, and records frames by CDP screencast. One stage at a time
(`capture._lock`): a recording blocks `board_view` and the reverse. Caps: a shot 60 s, a
recording 300 s. So the frontend must be running for `board_film` / `board_view`.

Not to confuse: `docs/architecture/WORKBENCH.md` (CLM-11) is a per-conversation Python worker
for DER nodes, not the whiteboard.

---

## 3. How the agent works on the board (the DER side)

### Execution and evidence across plates

A node owns an operation. The queue carries the parts, hard inputs, current
observations and open work between operations. Each inference still has a
bounded view. A split, recovery or change of plate can change that view.
The blueprint records intent. The board records what was actually made.
Neither a working note nor an earlier verdict verifies a changed artifact.

On ordinary nodes the active plate helps rank tools. A successful open
through a native tool or an authorized Workbench callback can refresh that
focus. Other admitted families remain discoverable. See
[tool discovery](DER_DAG.md#when-workspace-tools-become-visible-2026-12-17)
and [working memory](CLM.md#editable-focus-inside-der).

Page HTML and a credentialless project preview retain their existing
sandboxes. Hosting an external editor with persistent state and delegated
operations is an open T11.7 integration question (proposal `pin_ebed62519b0b`).
The existing preview grants no such authority.

The board is not driven by a fixed workflow. The agent gets ONE prompt; the DER graph plans,
grows and runs the work. What makes that work on creative tasks (all in `backend/agent/kernel/der/`,
design in `docs/architecture/DER_DAG.md` section 10):

| Piece | Where | What it does |
|---|---|---|
| Direction node | `run.py` `der_seed_direction`, `DIRECTION_GOAL`, `creative_turn` | A creative turn (media/board words) gets a first step that reads the craft catalog and writes a blueprint. Its approach carries `blueprint.catalog_text()` (the tool catalog), so the plan is made **before** tools are discovered. |
| Blueprint compile | `run.py` `_der_graft_blueprint` | When the blueprint is written, its parts become graph steps (bound `_DER_BLUEPRINT_PARTS` = 16); the sketch steps the planner made first are superseded. Each part step gets the blueprint brief. |
| Graph growth | `run.py` `der_expand_graph`, node `plan_expand` tool | Any node may add steps (not only on failure): `after` = hard dependency, `before` = soft (`QueueItem.soft_depends_on`, `DirectorQueue._deps_met`). Bounds per step/turn, cycle and duplicate checks. `der_settle_proposals` folds them in. |
| The brief | `node.py` `_der_step_brief`, `node_executor._user_message` | Every part step sees "THE BRIEF THIS STEP BUILDS TO" (cap 8000 chars, since 2026-12-09: the design system alone can be 6000): the blueprint + `blueprint.inventory(turn)` (what already exists: media names, plates, exports) + `BATCH_NOTE` (work in batches). |
| Progress window | `node.py` `_der_node_budget`, `node_executor.run_node` | A node runs while its calls PRODUCE. It stops after `stall_calls` (8) calls with nothing produced (not a productive stop: no continuation), and folds into a continuation when its context reaches `fold_at` (0.6) of the window. 80 calls / 1800 s remain only as a runaway backstop. A producing call also calls `der_note_progress` (the turn's stagnation window). Code mode runs on the same window: a NEW `run_python` result counts as producing, a repeated one does not, with a 16-call backstop (`IRIS_DER_CODE_BACKSTOP_CALLS`). |
| Continuation | `recovery.py`, `physics.py` `_der_productive_stop`, `NodeResult.bound_stop` | A node that stopped while producing hands over to a fresh continuation step, outside the repair budget (`DER_MAX_GRAFTS`); the terminal-failure reading and the split block are cleared for it. |
| No re-plan over a live blueprint | `recovery.py` streak gate | The stuck gate does not re-plan away the blueprint while its parts are open (B7 lesson). |
| Failure reading | `node_executor._failed` | `ok:false` and a bare `error` are failures (board tools return those, not exceptions). |
| Step labels | `report.py` `_step_label` | The direction step is reported as "Planned the piece (direction and blueprint)"; others by their first line. |

Tool lists for nodes (`backend/agent/node_executor.py`):

- `NODE_BOARD_TOOLS` - every board tool a node may call (board_*, video_*, image_*, page_*,
  scene_*, craft_guide, board_blueprint, board_verdict, video_review).
- `NODE_PRODUCING_TOOLS` identifies candidate effects. [Progress accounting](DER_DAG.md#progress-within-an-execution-attempt-2026-12-17)
  also checks version and observation identity across native and scripted calls.
- `_BOARD_PREFIXES` - step words that make a step a board step (screen/desktop tools stay off
  it: `node.py` `_DESKTOP_RE`).

Tool specs the model sees: `backend/agent/tool_registry.py` (board specs, `_plan_tool_specs`
for `plan_expand` and `tool_help`, `ORACLE_HINTS`). Dispatch: `backend/agent/tool_bridge.py`
`_execute_board_tool` -> `board_tools.HANDLERS` (errors are built from `error`, `problems` or
`fix`). Action envelope: `backend/agent/tool_envelope.py`.

### 3a. A film of up to 60 s (2026-12-16)

Structure and creativity are two steps. `der_seed_direction` sees `new_short_film(task)` and asks for the SHORT
blueprint (`blueprint.film_direction`, `film_tool`): idea, look, facts, beats, materials. `write_film` turns it into
steps: one per material (a 3D scene at 4K, or a picture; a plate the user has is used as it is) and one film step
that waits for them softly. With music, `film_score` takes the track on the board and the part whose drop falls about
a quarter of the way in. The film step sees its materials (`_material_notes`), answers with the whole program in a
code block (`free_writing.program_in`), and the harness places, films and shows it, replaces it in the cut after a
correction, adds the track and exports (`_own_call` in `run_node`). Without a blueprint the film is still made in one
step. In a program: `iris.picture`, `iris.clip`, `iris.keys`, `iris.flight`, `iris.rush`, `iris.xurorb`.

## 4. The blueprint (plan with structure, any medium)

`backend/workspace/blueprint.py`, tool `board_blueprint` (ops: `catalog`, `seed`, `write`, `read`, `diff`).

- **Why.** Before it, the agent discovered tools while making the video and produced thin,
  repetitive work. The blueprint makes it plan the whole piece first, in detail, then build
  part by part - and lets it revise the plan (write again) when it sees a better idea.
- **One blueprint for every medium.** Fields: `goal, audience, concept, design, taste, parts,
  deliver, features, alternatives, acts`. `design.looks` names the piece's looks. A part has
  `id, media, make, details (>= 3 concrete), tools, check, after, look`. Works for a video, a
  page, a poster, a 3D render or a sound.
- **The detail standard** (`validate`): each part needs `DETAILS_MIN` (3) concrete details
  (`_CONCRETE_RE`: numbers, colors, quotes, tool names); `design` needs `DESIGN_KEYS_MIN`
  keys; a `check` must name a look tool (`_LOOK_TOOLS`; added automatically when the check is
  measurable, refused when it is a script or vague - `_SCRIPT_RE`). A product piece
  (`_PRODUCT_RE`) needs `features` (>= 3), each mapped to the parts that show it; part ids
  are matched loosely (`_match_part`). `alternatives` (2-3 concepts) are advised.
- **Forgiving input.** Partial writes merge into the last one (`_merge_attempt`); renamed parts
  replace rather than append; parts given as a JSON string, a dict or under an alias
  (`steps, shots, scenes, ...`) are accepted (`_parts_list`). Refusals return a `fix` list the
  model can apply in one go.
- **Exploration** (owner 2026-12-08): every blueprint weighs every style dimension for THIS
  piece - `exploration {motion_design, effects, transitions, camera, elements, three_d, images_2d,
  type, sound, library}`, a sentence each ("not here: why" is an answer) - and names its `lenses`.
  Nothing is forced: a rule that required a 3D part was rejected by the owner; the rule is to
  consider, not to use. `EXPLORE` in blueprint.py; the direction goal asks for it.
- **Taste.** `seed` draws random taste axes from `lib/workspace/craft/_taste.md` so two runs do
  not converge on one look.
- **Depth floor** (2026-12-08): in a timed piece (`_TIMED_WORDS_RE`), every part states at
  least one exact time (`_TIMED_RE`: in/out seconds or frames, a hold, a sync point). The floor
  is the seven field groups in `craft/_spirit.md` - intent, timing, parameter, relationship,
  check, failure mode, dependency - not a fixed count: the intent (emotion, pace, genre)
  decides the timing.
- **Looks** (2026-12-08): `design.looks` names the piece's looks (each a set of choices:
  palette, grade, type, field, elements) and every visual part names one (`look`). A visual
  blueprint needs at least 2 looks, and at least 2 in use. `_spirit.md` holds the ladder
  (framing, hero, field, grade, palette) and the asset-role question: as the background, in
  the background, or the subject.
- **Acts** (2026-12-08): the piece's own critic gate per act - `acts: [{id, seconds: [start, end],
  look, parts, check}]`. Advice when absent (an old plan stays valid), refused when present and
  incomplete: bad seconds, an unknown look or part, a vague check, or a part in no act. The deliver
  part runs each act's check as it finishes it.
- **Blueprint against reality** (`op=diff`, 2026-12-08): reads the video plate and its export
  head and returns claim-to-evidence rows: export version against the cut's current version,
  duration, size/fps, loudness against the program target, sound cues, palette hex values,
  deliver part, and features to parts. Each row is `aligned`, `changed`, `missing`, `extra`
  or `unverifiable` (with the reason). The agent repairs the artifact, or writes the blueprint
  again with the change and a reason. On the real B19 board it found the delivered export was
  built from cut v25 while the agent read v28. Guard: `test_blueprint_contract.py`.
- **Bounds.** `PARTS_MAX` 16, `BRIEF_MAX` 6000, `CATALOG_MAX` 5000, `INVENTORY_MAX` 1800, per-turn
  memory bounded at 200 turns.

## 4.5 Composition state (REQ-26, D30)

`backend/workspace/composition.py` derives a bounded, read-only snapshot of how the work fits together:
board revision, root plates and head versions, related media and source availability, open user comments,
resolved Reel timing, and export lineage/staleness. It is not a second store, a writer, a cache or a
Caducean phase domain. The board service owns writes; `execution.der_nodes` schedules independent work;
fold-back reads a fresh snapshot.

`media/reel.py::resolve_composition` is the single clock for the renderer, `video_edit op=read` and the
critics: transition-adjusted shots/cuts, shot-bound versus absolute layer lifetimes, skipped layers and
beat offsets. `blueprint.inventory()` carries a 700-character composition summary beside the existing
plate/media addresses; `board_blueprint op=diff` requires an explicit or planned root instead of picking
the newest video. Root order: explicit target, blueprint deliver target, turn composition, then an
unambiguous sole candidate. Multiple candidates are listed, never guessed.

User intent follows the whole ripple map: open plate comments remain visible after earlier delivery;
chat messages use the REQ-20 turn/steer path and never mutate an in-flight program; program edits and
branches stale their old exports; layout changes affect only future board captures; holds, remove/restore,
undo and project isolation keep their existing rules. The complete contract and change table:
`docs/specs/workspace-hub/{requirements.md,design.md}` (REQ-26/D30) and
`docs/specs/workspace-hub/composition-state-plan.md`.

## 4.6 Plate references - how plates use each other (D40)

**The idea.** One plate uses another plate's output through a **reference**, not a flattened
copy: `obj:<id>[@v<n>][#<part>]`, e.g. `obj:9c15cccc410e@v5#l2` = layer `l2` of that image
design as it was at version 5. Think of a shortcut on a desktop versus a photocopy: the copy
drifts the moment the original changes and nobody notices; the shortcut always knows what it
points at, and can tell you when the original has moved on. Before D40 every cross-plate use
went through an export (`media:<hash>` pixels), so a Reel shot or an image layer lost its
layers, its editability and its link to the source.

**Where it lives.** `backend/workspace/plateref.py` (one module, no new tool). Spec: D40 in
`docs/specs/workspace-hub/design.md#plate-references`, task T16. Guards:
`backend/tests/contract/test_plate_reference_contract.py`.

```
 writer                         pin (save)                 store                    resolve (render)                 consumer output
 image_edit  src=obj:P#Sun  ->  plateref.pin_program  ->  obj:P@v3#l2 in the   ->  video_tools._media_path       ->  pixels of P v3, layer l2
 video_edit  clip=obj:P     ->  (exact version,           consumer's program       -> plateref.resolve              (rendered once, cached by
 scene_edit  image=obj:P#l2 ->   stable part id)          (a new version)          -> image_tools.isolate +          plate+version+part)
 POST /objects (user)       ->                                                       imagecomp.render
                                                                                   status: plateref.status -> board_open.references,
                                                                                   composition.references, blueprint brief
```

**How it connects the pieces:**

| Piece | Role in references |
|---|---|
| `plateref.pin` / `pin_program` | Turns what the agent or user wrote (`obj:P#Sun`, `obj:P`) into the pinned form (`obj:P@v3#l2`) **on save**. Only media fields are touched: `src`, `clip`, `voice`, and scene texture fields. `code_plate`, lineage and other `obj:` addresses stay as they are. |
| `video_tools._media_path` | The one chokepoint every consumer already uses to turn a media value into a file. An `obj:` value is handed to `plateref.resolve`, so image layers, Reel shots, overlays, layers, audio, music and scene textures all resolve the same way, with no per-tool code. |
| `plateref.resolve` | Image design -> composite, or one layer alone on a transparent canvas (`image_tools.isolate`, the same code as `image_export layer=`). Drawing -> one `data-layer` group. File plates (pictures, video files, sound, renders, exports) -> that version's blob. Reel program -> its export of that exact version. Code, page, scene and text plates are refused with the step that makes media. |
| Cache (`<board>/plateref_cache.json`) | Key = plate, version, part id, renderer version -> blob sha. Versions are immutable, so a cached render never goes stale. Bounded to 512 entries; a lost entry only costs one re-render. Blobs dedupe in the store. |
| `plateref.status` | The one staleness rule for references: `current`, `changed` (with `refresh` = the re-pin text and `part_at_head` = unchanged / changed / removed), `unavailable` (source removed: the pinned version still renders), `missing`, `unpinned`. |
| `board_tools.board_open` | Returns `references` for image, Reel and scene plates: what each use is pinned to and whether the source moved on. |
| `composition.snapshot` | Lists references in `media` and adds `references` with status; `blueprint._composition_summary` brings changed or unavailable sources into the next node's brief ("uses obj:P@v3#l2: source changed (now v4). Re-pin only if the newer version is intended."). |
| `video_tools._lineage` | Every export records `references` used, so a final file can say which source versions it was built from. |
| `api/board.py POST /objects` | The user's path pins references too (the UI writes program bodies without the agent tools). |
| `scene_tools._textures` | A design, layer or pinned-version texture stays a reference and renders through the same resolver; plain render-plate addresses keep their older `_source` binding. |

**Rules (each guards a failure the copy path had or invites):**

1. **Pinned, never following.** A reference never moves to a newer version by itself (T13.1:
   never silently rebind). A newer head shows `changed` until the user or agent re-pins it with
   the `refresh` value.
2. **Refuse, never substitute.** Missing plate or version, a removed source for a NEW use, an
   ambiguous layer name (the reply lists the ids), a part on a file plate, a kind with no media,
   or another project: each is refused with the reason. A removed source keeps rendering its
   pinned version for existing uses.
3. **No cycles by construction.** A reference can only name a version that already exists, so
   references form a DAG; a depth guard (6) still stops a corrupt chain.
4. **No paths.** A reference names board data only. It cannot read a file outside the board
   (unlike `_media_path` file paths, which are an open finding).
5. **Same pixels as an export.** A layer reference and `image_export layer=` share `isolate`, so
   they agree. A blended layer alone composites as normal; `status` says so.

**What it is not.** Not a live link that updates consumers, not a copy, not a new tool. The
agent learns it from four short tool-schema descriptions (`src`/`clip` accept
`obj:<plate>[@v<n>][#layer]`), kept small for the node menu budget.

**Related turn fixes found while proving it live (iris-464/465, 2026-12-14).** `board_read`
with a query naming several plates now falls back to any-word matches (`query_note`) instead of
an empty map. A step's menu need joins the step goal and the user's request
(`kernel/der/node.py`), and "add/put/insert ... into my video/reel" needs `video_edit`
(`node_executor.board_tools_for_goal`). Putting the/my existing parts into an existing plate
is an assembly edit, not a new piece: no direction node (`run.py _assembly_edit`). A Workspace
change fact is covered only by a board write, never by a read whose output names the plates
(`goal_contract._asks_for_board_change`); read ops of write tools are marked `(read)`.

**Open (T16.2-T16.3).** Interface: a "linked from <title> v<n> · <layer>" label, a changed
badge with Re-pin, and dragging a layer onto another plate to create a reference (interface
agent; owner reviews first). More sources as their media paths exist: page capture, scene
render, code outputs by name.

## 5. Craft guidance, the library and the motion kit (taste without a workflow)

**Glossaries, not grammar** (owner 2026-12-08). `backend/workspace/craft.py`, tool
`craft_guide(medium, topic?, lens?)`; texts in `lib/workspace/craft/`. The old "## Grammar" was
instructional ("cut on the beat") and every promo came out the same. Each medium now has a
`## Glossary` of `### <family>` blocks: the words of every artist of that medium (editor,
cinematographer, motion designer, typographer, colorist, VFX, sound designer, composer, modeler,
rigger, animator, lighter ...), each `- **term** - definition. -> the tool + params or the library
kind that realizes it`. Terms are ingredients, not rules. Sizes: video 19 families / 242 terms,
audio 11/162, image 14/~170, page 9/~170, board 9/~130, scene 14/271. Lenses (`Feels like:`) are
styles made of glossary terms; several lenses can work together. `## Toolbox`, `## Critique`
(questions) stay. Terms the engines cannot realize yet are marked "-> library kind ..." - they are
the engine backlog (e.g. 3D: booleans, DOF, toon outline, particles; video: datamosh, luma mattes).

- `_spirit.md` - wear the hat the plate needs; weigh every dimension, then choose; take your time
  at the plate like a painter (block, refine, look with the critic); build your own library;
  combine plates; variety before choice; make, look, push. It also carries the **depth floor**
  (2026-12-08): every lens answers intent, timing, parameter, relationship, check, failure mode
  and dependency. These are questions, not grammar - they do not prescribe the look.
  `video.md` has the per-lens questions (editing, motion graphics, sound in the cut, 3D inside
  the film, 2D image, live page, board staging).
- `_taste.md` - a goal-first style reasoning scaffold (2026-12-10): thesis + anti-goal, mechanisms,
  parameters, relationships and failure modes across nine axes. An unseeded `board_blueprint op=seed`
  offers three optional sparks and lens menus with no assigned taste; an explicit seed reproduces a
  full draw for a remake. Random palettes/openings/pacing never override the prompt.
- Guard: `test_board_tools_contract.py::test_every_craft_notebook_has_a_glossary_lenses_critique_and_stays_small`.

**The studio library** (`backend/workspace/library.py`, tool `board_library`). Tagged JSON items,
kinds `motion, transition, effect, look, text, scene3d, sound, layout`: `{id, kind, name,
description, tags, styles, lenses, media, tool, params (a ready call), slots ({{slot}} values to
fill), notes, version, made_by, parent}`. 16 base items ship in `lib/workspace/library/<kind>/`
(kinetic title, line-draw mark, counter stat, UI highlight box, lower third, diagonal shape wipe,
circle iris, smooth push, light leak, one punch on the drop, filmic look, typewriter caption, hero
object turntable, mascot presenter, riser into impact, split screen). The agent's own items go to
`<app store dir>/library/<id>.json` (op=save; versioned; 500 max) and override a base id. Ops:
`list` (kind, tag, lens, q), `get` (id, fill -> the call with slots filled), `save`. Guard:
`test_studio_library_contract.py`.

**The motion kit** (`lib/workspace/motion/iris-motion.js`, injected by
`media/scenes.with_motion_kit` into every `video_graphic` and layer page as `window.M`): ease (30
curves + cubicBezier + steps), progress / tween, stagger (start, end, center, edges, random), spring
(closed form), splitText (chars, words, lines), drawPath, counter, a seekable `timeline()` (to,
from, fromTo, set, call, stagger; seek(t) is a pure function of t) and `play(...)` which drives
`window.render(t)`. It is ours: GSAP's "no charge" licence is proprietary and restricts tools that
build animations without code, so it is not vendored.

Rule: guidance gives terms, styles and starting points - never a fixed recipe. The owner's test is
that ANY model reaches the same quality from one short prompt (D26).

## 6. The media engines (plates are programs)

Every media plate stores a JSON program in the board object; tools edit the program (each edit
is a new version); a render turns it into a file. Media made by tools lives in the board blob
store as `media:<first 16 hex of sha256>` (`video_tools._store`, `_mname`, `media_index`,
`_lineage`); a project with a folder also gets a copy in `<project>/iris-media/`. Work files
go to `<temp>/iris_media`. ffmpeg comes from `IRIS_FFMPEG`, then `resources/ffmpeg/`, then
PATH (`media/ffmpeg.py`; encoder libx264, else hardware, else mpeg4).

### 6.1 Video - IRIS Reel (`backend/workspace/video_tools.py`, `media/reel.py`, `media/layers.py`)

Two parameters matter when comparing the plan with actual motion.
`freeze: true` holds one frame for the item duration. The in/out
interval therefore controls the hold, subject to overlap with adjacent
shots. In `reel.tone`, brightness is **added** to normalized luma
before clipping. Neutral brightness is 0. Neutral contrast is 1.
A shot can retain moving chroma while losing nearly all luma detail.
Inspect frames in color as well as measuring grayscale differences.
See the [KR5 comparison](../specs/workspace-hub/der-clm-audit.md#kr5-unassisted-creative-review).

- Tools: `board_view`, `board_film` (film the real board while stage moves run - fly, zoom,
  step inside a plate, pointer; returns `shows`, the features filmed up close), `board_record`,
  `video_graphic` (any HTML/CSS/JS animation, alpha), `video_text`, `video_card`, `video_voice`
  (IRIS TTS), `video_music`, `video_sound`, `video_import`, `video_beats`, `video_edit`,
  `video_export`, `video_inspect`, `video_review`.
- Program: `items` (shots: in/out, still, speed, reverse, motion, color, transition, effects,
  look), `layers` (tracks of text/image/shape/html over shots, with keys, enter/exit, blends),
  `overlays`, `audio` (music, voice, sounds, each with an `fx` chain), `looks` (named grade/token
  sets a shot follows) and `look` (the global grade).
- **Look before you render** (2026-12-08): `video_edit op=read` returns the program as structure.
  `video_inspect` on a cut program (no export yet) builds a STORYBOARD - one frame per shot from
  its source, tiled - at about a second per shot, so the whole cut is visible without a ~200 s
  export. `video_export` reuses an existing export when the cut version and the preset match.
  `video_edit op=preview at=[seconds]` renders the COMPOSITE at those times (overlays, layers,
  text) - one resolve for all times, only the picture work live at them. Measured 2026-12-08 on
  B20: 145 s for 2 frames, of which 113.6 s setup (mostly the headless graphic render). The
  graphic cache now keeps rendered captions and layers by content (measured 2026-12-08:
  12.41 s first render, 0.00 s second resolve).
- Engine: `reel.compile_program` builds ONE ffmpeg filter graph. **LGPL filters only** (CT-13,
  `backend/tests/contract/test_reel_program_contract.py`); `eq` is GPL and was replaced by
  `reel.tone()` (lutyuv + hue). Effects: punch, shake, glitch, flash, chroma, drift; beat-locked
  effects are bounded (`_BEAT_FX_MAX`). Audio fx: echo, eq bands, high/low pass, compressor,
  pitch, chorus, reverse, stereo width (`AUDIO_FX`).
- **Open - deterministic board capture (T8.13, not started).** `board_film` films the board in real
  time (CDP screencast), so moves stutter with paint load. Design: an init script on the stage page
  installs a dormant virtual clock (`__vt`): after `start()` it owns `performance.now`, `Date.now`,
  `requestAnimationFrame` (queued, run on `advance(dt)`), timers with a delay, and the page's Web
  Animations (paused, `currentTime` set from the clock - plate glides and the pointer are CSS
  transitions). The recorder then loops: run the steps whose `at` has come, `advance(1000/60)`,
  wait two real rAFs, `Page.captureScreenshot` -> 60 fps frames; motion blur = render N sub-frames
  and `tmix=frames=N` (LGPL) before `fps=60`. `stop()` hands queued callbacks back to the real
  clock. The camera follow (`Field.tsx` loop) is per frame, so a steady virtual 60 fps makes it
  deterministic. board_record stays real-time (it films IRIS at work).
- Safety: `layers.normalize_layer` at render (effects stored as JSON text once crashed every
  export while the log said ok - B8); `validate_layer` rejects non-object fields.
- `video_edit` takes batches (`items=[...]`, `layers=[...]`, `sounds=[...]`). Sizes accept
  presets or `WxH` (`parse_wh`). `_load` resolves `-draft`/`-export`/`-render` plate names.
- `video_export` writes the MP4 to `_export_dir()` (= `~/Videos/IRIS`, env `IRIS_EXPORT_DIR`;
  images go to `~/Pictures/IRIS`, env `IRIS_IMAGE_EXPORT_DIR`), inspects it and lists problems; `save_as` names it in the media index. Renders are bounded by
  `_RENDER_SLOTS` (`IRIS_MEDIA_RENDERS`, default 2).

### 6.2 Image and page (`image_tools.py`, `page_tools.py`, `media/imagecomp.py`, `media/capture.py`)

#### Code-first creative plates

Keep the editable source upstream. In Blueprint, choose the visual technique for the subject
and the closest required view. Record in each relationship what the next plate consumes and
how to check the result. Prefer parameter changes and deterministic rebuilds. Reserve direct
marks for art direction and precision corrections. Keep corrections on separate layers.

| Source | Edit | Reuse |
| --- | --- | --- |
| JavaScript code plate | `board_update` a named parameter or function | `image_edit op=from_code` for still passes, `video_graphic object_id` for motion |
| HTML page | `page_edit` DOM or CSS | `image_edit op=create object_id` for static, top-level `data-layer` siblings |
| Layered SVG image | `board_update` unique edits or Drawing tools | `image_export` with optional layer name |
| Image design | `image_edit` transforms, masks, compositing and effects | Reference it (`obj:<id>#<layer>`, section 4.6), or export the composite or passes as project media |
| Scene | `scene_edit` geometry, surface, camera and motion | `scene_render` still or clip, `scene_export` textured GLB |
| Reel | `video_edit` items, overlays, layers and sound | Follow the bound source revision, render the revised source and replace that use |

**JavaScript.** Execution requires an explicit render call. Reading a code plate never
executes it. The offline browser provides Three.js and full-size transparent canvases via
`iris.layer(name)`. Initialize the renderer once with `preserveDrawingBuffer:true`, then
define `window.render(t)` from time in seconds. Use a fixed seed and absolute transforms.
The first call to each name establishes its order. Still capture supports up to 16 outputs
and 32 megapixels total. Keep names stable. `image_edit op=rebuild` on the resulting image
plate updates the linked pixels while preserving layout, masks, opacity and additional
layers. Replacing the pixel source detaches that layer. Changed output names require a new
stack. Inspect the isolated outputs on the design plate. Export again to refresh its composite.
Video samples the source code directly. Apply any later design corrections separately in Reel.

**Drawing.** The source is an SVG with a viewBox and up to 32 named top-level groups.
Use `data-paint="watercolor"` for the WebGL2 pigment pass and `data-wet` from 0 to 1.
Rust generates the repeatable grain and displacement field in WebAssembly. The rebuild
command is in `lib/workspace/paper.rs`. The preview falls back to vectors if rendering
fails. Replay reconstructs drawing order from groups and marks, without historical timing.

**Verification.** Check the source, full-size composite, transparent boundaries and a
second time or angle in the receiving plate. An unlit image panel preserves painted color.
A textured primitive responds to lighting. A mesh needs geometry for changes of viewpoint.
The Blender exchange path carries textures and sampled position, rotation and scale tracks
in GLB. Inspect the exported file, since a successful preview alone cannot verify exchange.
Rebuilding one plate does not silently replace downstream assets.

- **Image plate** (`image_tools.py`): `image_edit` keeps a layered design program (the same layer
  kinds as video: text, image, shape, html; transform, effects, masks, crop, real blend modes
  computed in `media/imagecomp.py`), one edit per call, each a version. `image_export` draws it
  to PNG/JPG/WebP at any scale (presets: square, portrait, story, landscape, poster, banner,
  thumbnail, og, or `WxH`), puts it on the board and returns the picture to look at.
  `size` also reads a pair written as text (`"[1080, 1350]"`, `"1080,1350"`) through the shared
  `video_tools.parse_wh`, and `create`/`settings` resolve it with one `_canvas_size` (2026-12-08:
  B17 sent the text form three times and the settings op crashed on `int('[')`). A correctable
  refusal carries a `fix` list, so it does not spend the tool's failure budget
  (`tool_decision._input_feedback`).
- **Page plate** (`page_tools.py`): `page_edit` makes DOM-aware edits on the page's HTML with
  BeautifulSoup (CSS selector -> text, attributes, styles, classes, insert/replace/remove, CSS
  rules), never by string search. `page_check` opens the page at phone, tablet and desktop in
  headless Chromium: screenshots, script errors, horizontal overflow, basic accessibility.
  A page plate filmed with `board_film` is "live UI" footage for a video.
- **Rendering HTML to frames** (`media/scenes.py`, `media/capture.py`, `media/chromium.py`):
  cards, kinetic text and `video_graphic` animations are HTML pages stepped frame by frame
  (`_STEP_JS`) in headless Chromium, so any JS animation the agent writes is deterministic.
- **Beats** (`media/beats.py`): ffmpeg decodes to 11 kHz mono; numpy finds onsets, tempo, bars
  and loud sections.

### 6.3 3D - IRIS Scene (`scene_tools.py`, `media/scene3d.py`)

- Our own engine: three.js r160 (from `node_modules/three`) run in headless Chromium. The page is
  an ES-module graph served from the fake origin `https://iris.local` by `scene3d.route` (the
  route serves three's jsm files and the scene's models). WebGL headless needs SwiftShader
  (`GL_ARGS`). `media/scenes.render_graphic(..., gl=True)` waits for `__sceneReady`.
- Tools: `scene_edit` (the program: objects, materials, lights, camera keys, rigs), `scene_render`
  (still, turntable or animation; keeps a copy of the still), `scene_export` (glb, gltf, obj,
  stl, ply, usdz). Import: glb, gltf, fbx, obj, stl, ply, dae, usdz, 3mf. `.blend` is not
  readable without Blender - convert to glb.
- Objects: primitive shapes, text, image, `model` (imported file; fit, clip, mixer), `character`
  (rigid humanoid rig), `creature` (any rig: humanoid, quadruped, bird, serpent, tentacle,
  custom bones) - ONE skinned mesh with two-bone weight blending, procedural textures
  (`TEXTURES`: skin, fabric, denim, knit, plaid, fur, scales, wood, metal...), faces with
  expressions and blink (`EXPRESSIONS`, `face_keys`), clothing parts (`CLOTHES`), clips per rig
  (`RIG_CLIPS`), layered clips with masks and `blend_keys`, and retargeting
  (`retarget: {src, clip}`).
- **The skin is sculpted** (`surface: sculpt`, default): `boneChains` splits the skeleton into
  chains (a bone continues its parent's chain when it starts where the parent ends: torso+neck+head,
  each limb, a tail, each tentacle). Each chain is ONE indexed surface: a smooth distance field
  over its bones (`boneField`, `fieldAt`, `smin` with a blend width per bone pair), polygonized by
  marching cubes (three's `edgeTable`/`triTable`, `SCULPT_CELLS` bound), normals from the field
  gradient, weights blended across each joint by distance. Chains never weld (an arm next to the
  torso stays free) and meet by insertion at shoulders and hips; garments are cut at the joint.
  `surface: parts` keeps the old per-bone capsules.
- **Faces** are bold by default; `face_scale` 0.5-2 enlarges them for wide shots.
- **Retargeting** matches bone DIRECTIONS between the two rest poses (`retargeted`): per bone,
  the source's world rotation since its rest, after an alignment that turns our rest bone onto the
  source's, then the root's motion scaled by hip height. So a Mixamo rig (T-pose, centimetres,
  Y along each bone) drives our A-pose rig; copying world rotations (SkeletonUtils) did not.
  `window.__bones(t)` returns every creature bone's world position (used by the guards).
- Limits: `OBJECTS_MAX` 200, `SECONDS_MAX` 30. Guard: `backend/tests/contract/test_scene_plate_contract.py`
  (incl. a Mixamo-built skeleton and the sculpted-skin checks).
- Open: no test with a file downloaded from Mixamo itself (needs the owner's Adobe login; the
  guard builds a skeleton the Mixamo way); twist around a bone's axis is not retargeted (only its
  direction); no blend shapes on the face. CAD solids (REQ-9, IRIS Forge) are not built.

### 6.4 Sound

`video_music` (moods ambient/pulse/cinematic/bright, or the user's file), `video_sound`
(whoosh, riser, impact, tick, chime, swipe), `video_voice` (IRIS TTS, `VOICE_MAX_CHARS` 600),
`video_beats` (`media/beats.py`: beat times for cutting). All mixed in the Reel program with
`fx` (`reel.audio_fx_chain`). Guard: `backend/tests/contract/test_audio_fx_contract.py`.

## 7. Critics (make, look, push)

### What the agent saw

`video_review` evaluates the program even when no matching render exists.
It looks for a final export, then a draft, whose `from_version` matches
the design head. Record the version, preset and blob hash. A result saying
`no current render` describes the timeline. A matching hash identifies
the render, but frame extraction can still fail. Check the actual probes.
Sampling around joins exposes the approach, overlap and exit. Sparse
samples cannot prove a smooth handoff or an audible beat match.

For a correction, trace the finding to a change, compare that interval
on both renders and inspect the surrounding shots on the delivered version.
Keep a failed probe visible. Count review coverage, verified delivery and
creative quality separately. A revision count alone establishes none of
them. See [review across operations](DER_DAG.md#review-and-delivery-across-dag-boundaries-2026-12-18).

- `video_review` -> `media/review.py review_program`: scores length (for the purpose), hook,
  motion, rhythm, layers, sources, content, transitions, sound, style (pays for ACCENTS:
  effects on more than `ACCENT_SHARE` 0.35 of shots read as wallpaper), features (distinct
  features filmed up close vs `FEATURES_TARGET` 5); an `ambition` number and `notes` that push
  (a provocation, not a fix). `vision_critique` adds a contact-sheet critique when a vision
  model is available.
- **Pixel lints** (`media/lints.py`, in `video_review` once there is an export): `hard_cuts` (a
  drop in the correlation of normalized 48x27 thumbnails at 10 fps below 0.25 - on the dark board a
  real cut moves the mean grey by only 0.01-0.04, so brightness misses it), `soft_changes`
  (0.25-0.6: transitions, fast moves), `unique_looks` (shot fingerprints clustered),
  `uniform_pct` (flat 12x12 blocks), `min_text_px` (from the program's text layers),
  `caption_overlaps` (unbacked text over busy SOURCE picture), `dup_rate` and `longest_freeze_s`;
  each crossing becomes a finding with a fix. A fade through black counts as a cut. Measured on
  old runs: B6 15 shots / 1 look / 67 % flat / a 3.7 s freeze; B7 76 % flat. Guard:
  `test_pixel_lints_contract.py`.
- **The reference-study lints** (2026-12-09, implemented): `luma_floor_share` + `luma_median`,
  `tonal_range`, `cut_energy_min`, `subject_area` (the largest connected busy region),
  `depth_planes` (sharpness spread over busy blocks, 1-3, an estimate), `end_card_delta`,
  `actor_frames` (a skin-tone area - a face or hand; cursors are not detected),
  `ink_clipped_at_edge`, `text_collisions`, `overlay_empty`, `overlay_continuity` (an overlay that
  spans shots but lands on no cut) and `overlay_occludes_subject`. Depth and actor stay reported
  facts: a flat UI is naturally one plane.
- **A finding is a relation the references satisfy** (2026-12-09, B22 study): `low_energy_cut_share`,
  `total_s`, `longest_take_pct`, `end_card_present` and `ui_px` (the plate type on screen, sampled
  by `Stage.record` from `window.__irisStage.uiPx()`; `UI_PX_MIN` = 10). The same code gives B22
  five true findings and ref-1 and ref-2 none. The numbers of the four films:
  `docs/reports/2026-12-09-reference-study-worksheet.md`.
- **Numbers are harmony, not a formula** (owner, 2026-12-08): a lint is a gate or a review input,
  never a target to maximise - one number can be gamed, a coupled set is hard to game. The
  reference study (ref-1 22 looks, ref-2 20 looks, B19 1 look; ref-2 is 59 % flat and still
  professional) left a further backlog in `pin_ef4aa2e9e0ab` and `pin_d328c0a70e82`
  (hero_type_pct, claim_evidence, mark_consistency, caption_dropout, focus_dim_pct and others).
- `page_check`, `image_export`, `board_view`, `video_inspect` are the other look tools. A
  blueprint check must name one of them.
- The board content warning (`video_tools._board_says`, `THIN_BOARD` 4): filming an empty board
  is flagged.

## 8. Measuring creative work

Use REQ-34 for independent scoring. The historical promo gate below exercises many
boundaries in one task. Its prompts, reference outputs and assisted runs belong to
development. Keep them out of held-out scoring and out of product logic.

- `scripts/gates/workspace_hub_promo.py`: one prompt (+ the B1 hint), one thread
  `promo-gate-thread`, a new strand per run, a clean board, the owner's music. B runs only.
- Watch `logs/iris.log` (blueprint compiled/refused, scene/video tool calls, exports, errors).
- Before a restart: drop the gate thread's resume ticket (`backend.agent.resume_ticket._path`),
  or the old turn re-runs.
- Results: exports in `C:\Users\<user>\Videos\IRIS`; kept runs in `D:\IRIS\scratch\promo_runs\`
  (best measured: B22, 45 s, 1080p, delivered 2026-12-09 - the base floor; B7 was the old best
  37.2 s). Run history and every lesson: the handoff report, sections 3-6, and the pins in
  `pin_724591302405`.
- d1 (the Oracle) has its own llama-server on :8094 (`backend/agent/d1_server.py`, GPU), so a
  vision/tool model in the local slot never evicts it.

## 9. Rules that keep it working

1. A plate is a program, never baked pixels: edits are versions, renders are derived.
   One plate uses another by a pinned reference (`obj:<id>@v<n>#<part>`, section 4.6), not a copy.
2. Every board tool returns `{ok, ...}` or `{ok:false, error|problems, fix}` - never raises to
   the node. A fallback logs.
3. LGPL-only media filters (CT-13). No GPL ffmpeg filters, no Blender dependency.
4. Bound everything: parts, objects, layers (`LAYERS_MAX` 120), items (`PROGRAM_ITEMS_MAX` 80),
   seconds, renders in flight, per-turn memory. A guard counts the same CALL, not the same tool:
   the failure budget is per (tool, args), so a corrected retry is allowed and an identical
   repeat still stops.
5. Guidance, not workflow: add levers to craft files and tool specs; never script the piece.
6. The graph may grow at any time (`plan_expand`); failure is not the only reason to add a step.
7. A change is done when a promo gate run shows it (DONE = a measured run), not when tests pass.

## 10. Where to start

| You want to | Read |
|---|---|
| Why a run failed | `logs/iris.log` grep `[DER]`, `[blueprint]`, `[run_node] conv=promo-gate-thread`; the handoff section 6 |
| Add a media capability | the medium's engine (6.x) + its tool spec in `tool_registry.py` + the craft file + a contract test |
| Change planning | `blueprint.py` (guard `backend/tests/contract/test_blueprint_contract.py`) + `kernel/der/run.py` + `DER_DAG.md` section 10 |
| Change a node's limits | `kernel/der/node.py _der_node_budget` + `backend/tests/unit/test_node_progress_window.py` |
| What is open | handoff section 5; `docs/specs/workspace-hub/tasks.md` |

## 11. Wave 7 (the beta installer) - what the whiteboard adds to it

Wave 7 (tasks.md T7.1-T7.5) is LAST and its steps stand; the board adds these to the bundle and
the clean-profile test. Method: one change at a time in `scripts/build/build_backend.py` /
`build_share.py`, each with a check that FAILS when the piece is missing, then the clean-profile run.

1. **Bundle what the board needs at run time:** `lib/workspace/` (craft, library, motion kit,
   elements.json), `node_modules/three/build` + `examples/jsm` (the scene page imports them through
   `scene3d.route`), the LGPL FFmpeg + ffprobe (`resources/ffmpeg/`, notice + source link; fail the
   build on `--enable-gpl`, C8/CT-13), and a Playwright **chromium headless shell** (media renders
   and the stage recorder need it; `media/chromium.py` finds it via `PLAYWRIGHT_BROWSERS_PATH`).
   Never bundle the owner's store, boards, library shelf or models.
2. **Paths resolve, never hard-code:** boards/blobs/library live under
   `resolve_memory_store_path().parent` (`%LOCALAPPDATA%\IRIS\data` in an installed build); exports
   go to `~/Videos/IRIS` and `~/Pictures/IRIS` (`IRIS_EXPORT_DIR`, `IRIS_IMAGE_EXPORT_DIR`). The
   owner's machine uses D: (store, venv) - nothing in the build may point there.
3. **The frontend is required for filming:** `board_film` / `board_view` open
   `IRIS_FRONTEND_URL/workspace/stage` - the installed app must serve that route.
4. **WebGL in the headless shell** needs the SwiftShader args (`scene3d.GL_ARGS`); test a
   `scene_render` still on the clean profile.
5. **Clean-profile test (T7.3) for the board:** connect a project, add a note, `video_graphic` with
   a library item, `scene_render` a still, `video_export` a 5 s cut, `board_library op=save`;
   the store starts empty and no owner path appears in logs or UI.
6. **d1** (the Oracle) runs its own llama-server on :8094 (`backend/agent/d1_server.py`); the
   installer either bundles its model or the app must run without it (it is shadow-only).
