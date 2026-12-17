# Design: Workspace Hub — the project whiteboard

Requirements: `requirements.md` (REQ-1..REQ-26). Code map traced 2026-12-06; readiness review 2026-12-07; composition state added 2026-12-09.

## Context

The hub lives in the dashboard Surfaces (`components/dark-glass-dashboard.tsx:2423-2433` mounts
`components/workspace/DeveloperWorkspace.tsx` when `activeSubApp === 'hub'`). Its state is one
zustand store with zundo history (`stores/workspaceStore.ts`), saved per conversation to
`<repo>/data/workspaces/<id>.json` (`backend/main.py:2210-2254`). Agent task events come over the
WebSocket and are re-dispatched as `iris:task_update` (`hooks/useIRISWebSocket.ts:1961-1980`); artifacts
as `iris:document_render` (`:1993-1997`), which only chat-view hears.

Constraints that bound the design (CLAUDE.md, CADUCEAN_CONCURRENCY_MODEL):
- The answer path waits only for plan -> node work -> verification -> synthesis. Board writes, version
  files, sidecar runs and memory references go on ordered lanes (`backend/utils/durability_queue.lane`).
- Every model call goes through `InferenceRouter.generate`; every store path through a resolver.
- New kernel code goes in the kernel part that owns it (`backend/agent/kernel/`), never in the facade;
  run `scripts/kernel_split_check.py globals --check` after a kernel edit.
- Developer mode = self-modification only; the board, modules, project creation, running projects and
  project switching work in both modes (D10, REQ-14).
- A flag is not done: each phase has a live gate on the real app (app-testing skill, Mode A/B).

## Architecture Overview

```mermaid
flowchart LR
  subgraph Frontend [Next.js dashboard]
    HUB[WorkspaceHub canvas<br/>xyflow per OQ-2] --> OBJ[Board object renderer]
    OBJ --> REG[Module registry<br/>manifests]
    REG --> MV[Module viewers/editors<br/>text code diff page image pdf audio video cad term]
    HUB --> PSW[Project switcher + ports panel]
    HUB --> CMT[Comment threads]
    BUS[boardSync hook<br/>always mounted] --> STORE[(workspaceStore<br/>per project)]
    HUB --> STORE
  end
  subgraph Backend [FastAPI]
    API[/api/board/*/] --> BSVC[board_service<br/>backend/workspace/]
    BSVC --> LANE[[lane board:project]]
    LANE --> FILES[(data dir/boards/project/board.json<br/>+ blobs by hash)]
    KERN[Agent kernel] -- artifact, diff, plan, task events --> BSVC
    KERN -- board tools --> BSVC
    BSVC -- comment turn input --> KERN
    PROJ[project_service] --> KERN
    SIDE[job runner<br/>FFmpeg process] <-- jobs --> BSVC
    BSVC --> FORGE[IRIS Forge<br/>Manifold, in-process, lazy]
    BSVC -- refs only --> MEM[(memory.db<br/>memory_events / chain)]
  end
  STORE <-- ws board:* events / REST --> API
```

Components:
- **board_service** (new package `backend/workspace/`): the one owner of board state on the backend.
  Holds object/version/comment records per project, applies operations, writes through one lane per
  board, emits `board:*` WebSocket events. It replaces the per-conversation JSON route and the dead
  `backend/config/workspace_manager.py`.
- **project_service** (new, `backend/workspace/projects.py`): wraps the existing `/api/projects`
  config, adds the active project PER STRAND/TURN (not a global), resolves its root and allowlist, and
  lists ports/dev servers.
- **Module registry** (frontend `lib/workspace/modules/`, backend `backend/workspace/modules/`):
  manifests, kind -> module lookup, sidecar job runner (bounded, cancellable, one queue per module).
- **boardSync** (frontend hook mounted at the app root, not in the hub): listens to task, artifact,
  diff and `board:*` events always, so nothing is lost while the hub is closed (REQ-1 AC3).

## Sequence / Data Flow

### One conversation on every surface (REQ-20, D20)
The board adds no new channel. It is a third client of the paths chat and voice already use:

| User action | Surface | Path (existing) | What the board adds |
|---|---|---|---|
| Comment, waits | board | stored pending; joins the project's next `text_message` as `refs` | pending mark on the aperture + Keel count |
| Comment, "send now" | board | `text_message` (no turn) or `steer` (turn running), the same gate as chat-view.tsx:2277 | refs `{object, version, anchor, comment_id}` |
| Answer a question | chat, board, voice | `question_response` -> `resolve_answer` (first wins) | the question on its object + Keel entry; clears on `question:answered` |
| Grant a permission | chat, board | `notification_response` -> `respond_to_permission` | the card shown for the PROJECT, not only its conversation |
| Stop | orb, chat, board | `stop` | a stop control in the Keel header |
| Voice "this" | voice | voice turn | selected/held plate + anchor sent as refs |

The comment turn's conversation is the project's conversation (D1: the board belongs to the project;
the strand carries the project, T2.3). `turn.end` carries one reply; `board_reply` attaches that reply's
id to the thread instead of a second text. A steer that misses its turn (the turn ended between gate and
send) is re-sent as `text_message` (REQ-20 AC7) — today that input can be lost.

### Agent artifact lands on the board (REQ-3)
```mermaid
sequenceDiagram
  participant K as Kernel (DER node)
  participant B as board_service
  participant L as lane board:P
  participant W as WebSocket
  participant F as boardSync + store
  K->>B: artifact/diff produced (project P, task T, strand S, kind, body or file ref)
  B->>B: dedupe by (P, artifact_id) -> new object or new version
  B-)L: enqueue write (object/version)  
  B-->>W: board:object_upserted {project, object, version}
  W-->>F: store.upsert(object) (board open or not)
  Note over K,B: the call returns at once; the answer path never waits on L
```

### User comment reaches the agent (REQ-5)
```mermaid
sequenceDiagram
  participant U as User (board)
  participant F as Frontend
  participant B as board_service
  participant K as Kernel (next turn, project P)
  U->>F: comment on object O, anchor A
  F->>B: POST /api/board/P/comments {object O, version v, anchor A, text}
  B-)B: lane write; mark thread open
  alt send now (OQ-4)
    B->>K: start turn input {kind: board_comment, refs}
  else default
    K->>B: context build: open comments for P since last turn
  end
  K->>B: board_reply(comment_id, text) / board_update(O, new version)
  B-->>F: board:comment_answered / board:object_upserted
  B-)B: memory ref {transition: comment_read, object O, comment c} (no payload)
```

## Data Models

```text
BoardObject {
  id: str                 # stable; artifact objects: "art:<artifact_id>"; diffs: "diff:<diff_id>"
  project_id: str
  kind: str               # document|code|data|diagram|page|image|diff|file|video|audio|model3d|cad|pdf|note|task|frame|terminal
  module: str | null      # chosen module id (default per kind)
  title: str
  x, y, w, h: float       # canvas geometry
  parent_frame: str|null  # grouping
  links: [{to: id, kind: "produced"|"depends"|"comment"|"user"}]
  source: {by: "agent"|"user"|"drag", strand_id?, task_id?, turn_id?}
  head_version: int
  status?: "backlog"|"in_progress"|"review"|"learned"|"superseded"|"missing"   # task objects
  created_at, updated_at: ISO
}
BoardVersion {
  object_id, n: int, parent: int|null, by: "agent"|"user"
  body?: str               # inline when <= 200,000 chars (lib/lens/dragPayload.ts cap)
  blob?: {sha256, bytes, mime, path}  # large/binary, stored by hash
  meta: {}                 # module data: diff hunks, edit list (video), Forge check report (cad), poster frame (anim)
  created_at
}
CommentThread {
  id, object_id, version: int, anchor: {type: "region"|"line"|"timecode"|"part"|"frame", value},
  state: "open"|"answered"|"resolved",
  messages: [{by: "user"|"agent", text, at, turn_id?}]
}
ModuleManifest {
  id, version, kinds: [str], viewer: str, editor?: str,
  tools?: [ToolSpec], sidecar?: {command: [str], health?: str, idle_stop_s: int},
  permissions: ["files:read"|"files:write"|"net"|"process"], license: str, source_url?: str
}
Project { id, name, root, kind: "folder"|"git", remote?, run_commands?: [{name, cmd, port?}], offline_reason? }
```

Storage: `<resolved data dir>/boards/<project_id>/board.json` (objects, comments, snapshots, view
state) + `blobs/<sha256>` (REQ-10 AC1-AC2). The resolver joins the existing data-dir resolution
(`scripts/start-backend.py` links data to %LOCALAPPDATA%\IRIS\data in installed builds).

WebSocket events (CONTRACT LOCK): `board:object_upserted`, `board:object_removed`,
`board:comment_added`, `board:comment_answered`, `board:snapshot_saved`, `board:project_changed`,
`module:job_progress`, `module:job_done`, `module:job_failed`.

Agent tools (first list; the canonical, complete list is the "Agent facet matrix" below) (REQ-5 AC4,
REQ-8 AC3, REQ-9 AC3): `board_read(project?, query?)`,
`board_comments(open_only)`, `board_reply(comment_id, text)`, `board_add(kind, title, body|file,
links?)`, `board_update(object_id, body|edit_list|script)`, `video_edit(object_id, edit_list)`,
`cad_generate(program)`, `cad_edit(object_id, json_patch)`, `cad_inspect(object_id)`,
`cad_export(object_id, format)`, `anim_create(script)`, `anim_edit(object_id, script)`, `anim_export(object_id, format)`.
They join the static tool registry (`backend/agent/tool_registry.py:45`); module tools register only
while their module is enabled (REQ-7 AC3).

## Key Decisions

1. **The backend owns the board; the store mirrors it.** Today the frontend store is the only truth
   and is saved whole every 2 s (`hooks/useWorkspacePersistence.ts:167-175`). Agent writes (REQ-3/5)
   need a backend owner, so the backend applies operations and the store applies events. Rejected:
   agent writes through the frontend (lost when no window is open).
2. **Per project, not per conversation** (D1). A strand carries its project; old per-conversation
   files migrate once (REQ-10 AC5).
3. **Active project per strand/turn**, passed into the turn context, not a global singleton:
   two windows on two projects stay correct (REQ-6 edge case). Fills the unassigned
   `active_project_id` (kernel/surface.py:2025) from the strand.
4. **Registry is justified**: 12+ built-in modules from day one (REQ-7 AC2).
5. **FFmpeg as a separate process; Forge in-process.** FFmpeg is a large external program (crash
   isolation, license separation, progress/cancel through its pipe). Forge is our own small library on
   `manifold3d`, lazy-imported, evaluated in a worker thread with a time cap — no process spawn per
   evaluation (see "Constraints and solutions").
6. **Versions, never overwrites.** Agent and user edits append versions; concurrent edits branch.
   Undo on the board is history over operations; undo of an object edit is "restore version n".
   (Readiness review) The operation history lives in board_service from Wave 2 on: each operation stores
   its inverse, so undo works after a reload, across own windows and for agent changes (REQ-21 AC6). The
   zundo fix of Wave 1 (T1.1) is the interim; in Wave 3 the store's undo calls the board service and zundo
   keeps only view-only state (selection, camera) or is removed. Shortcut routing: REQ-19 AC11.
7. **Comments enter context by relevance** (REQ-5 AC5): open/new threads of the active project only,
   capped, with references — the same rule as the Immortus chain (references, not payloads).
8. **Canvas: xyflow (OQ-2 recommendation) as the ENGINE only** (pan, zoom, hit-testing, edges,
   visible-only rendering); every pixel on top is ours — custom nodes, custom edges (trails), our own
   background (the field) and no stock controls, so nothing looks like a stock diagram tool (REQ-16).
   The 3D viewer reuses `three` (already installed).

## Constraints and solutions (brainstorm 2026-12-06)

Each house rule, the risk it puts on the hub, the chosen solution (with the options rejected), the
guard that proves no regression, and where Forge (our own engine) helps. Rule of thumb: the hub adds
capability beside the answer path, never inside it.

| # | Constraint | Risk for the hub | Solution | Guard (fails on the old state) |
|---|---|---|---|---|
| C1 | Answer path vs side lanes | Board saves, versions, thumbnails and exports slow every turn | Agent board tools allocate the version number in memory and return at once; the write goes on lane `board:<project>`. Artifact/task/plan objects come from a SUBSCRIBER on the existing event bus (`backend/agent/event_bus.py`), not from new code in the turn. Exports and FFmpeg jobs are background jobs that report by event. Only where the agent DECIDES on a result does it wait (fold-back): `cad_generate` returns the check report because the agent needs it. Rejected: inline writes (slow), fire-and-forget threads (lost writes, unordered). | CT-4 structural + a live eval: reply_s on the baseline eval tasks within tolerance before/after Wave 3 |
| C2 | One chokepoint per resource | A second board writer or a second path resolver splits truth | `board_service` is the only writer; `resolve_board_store_path()` sits beside `resolve_memory_store_path` in the same resolver family; one job runner owns every external process (FFmpeg). Forge is a library inside board_service's process, not a new store. | CT-1 + a test that no module imports the board file path directly |
| C3 | Kernel is six parts; facade frozen | Hub features leak into the kernel and break the split | Board feed = event subscriber (zero kernel edits for REQ-3/4). Kernel edits limited to two small seams: `kernel/context.py` (project block + open comments, REQ-5 AC5) and the active project from the strand in `kernel/surface.py:2025`. All hub tools live in `backend/agent/tools/` (board_*, cad_*, video_*, anim_*). | `scripts/kernel_split_check.py globals --check` after each kernel edit; manifest re-recorded on purpose only |
| C4 | A flag is not done (live gates) | Modules ship half-working behind switches | Each wave is ON by default once its gate passes; the gates are machine-checkable eval tasks added to `evals/`: "make a 40 mm cube with a 10 mm through-hole and export STL" (assert volume 60,858 mm³ ± 0.5 % (64,000 - pi x 5² x 40; the faceted hole keeps it inside the tolerance), watertight), "trim the clip to 0:05-0:12" (assert duration 7.0 s ± 1 frame), "animate a ball bouncing 3 times, 4 s, export MP4" (assert 4.0 s, 3 contact frames), "comment on line 18 and fix it" (assert reply on the thread + new version). | The evals themselves; a gate is a pass on the real app, recorded as a landmark |
| C5 | 500 objects at 60 fps | Heavy bodies (3D, video, iframes) freeze the canvas | Canvas renders only visible nodes; every heavy object shows a cached THUMBNAIL (PNG by content hash) until opened. ONE shared WebGL renderer for all 3D views (browsers cap live WebGL contexts at about 16), ONE live animation iframe at a time (others show their poster frame), video uses a poster frame + native player on open. Thumbnails are made once per version on the lane. | A perf test that loads 500 mixed objects and asserts frame time and context count (≤ 1 WebGL context, ≤ 1 live anim frame) |
| C6 | Sandbox for agent HTML/JS | Agent code reaches the app, keys or network | Iframe `sandbox="allow-scripts"` (never allow-same-origin), content from `srcdoc`, CSP `default-src 'none'; script-src 'unsafe-inline'; img-src data: blob:; style-src 'unsafe-inline'` (no connect-src, so no network); talk only by `postMessage` with a fixed message set. Same frame type for HTML pages and animations. | CT-8: a script in the frame that tries fetch, parent access, cookies or storage fails; the messages outside the set are dropped |
| C7 | npm/pip installs need the owner's OK | Dependency creep mid-implementation | ONE approval list in Wave 0, nothing added later without a new approval: `@xyflow/react` (MIT, canvas), `manifold3d` (pip, Apache-2.0, mesh kernel), `cadquery-ocp` (pip, the OCP binding of OpenCascade: binding Apache-2.0, OCCT LGPL-2.1 with exception — verify both; B-rep kernel, D14), FFmpeg Windows binary (LGPL build). Everything else is already installed (three, zustand, zundo, framer-motion) or written by us (GLB/3MF/STL writers, the animation runner). Forge removes the Rust/WASM toolchain a forma sidecar needed. | `package.json`/requirements diff reviewed against the list in each wave's commit |
| C8 | Licenses | A GPL piece forces IRIS to GPL | No forma code (D5). Manifold Apache-2.0 (notice shipped). OpenCascade LGPL-2.1 as shared libraries loaded by the Python package (replaceable; notice + source link). No GPL filters in FFmpeg (REQ-8 AC6, CT-13). Sketch solver is our own (no SolveSpace, GPL). FFmpeg as a SEPARATE program from an LGPL build (no `--enable-gpl`, so no libx264): H.264 via the Windows Media Foundation encoder (`h264_mf`) or the GPU encoder when present, WebM via libvpx (BSD), audio AAC/Opus built in. Notices + source link in the installer. | REQ-12 AC3 release scan: fails if a bundled binary lacks a notice or if `ffmpeg -version` shows `--enable-gpl` |
| C9 | Egress guard | A project preview opens the door to localhost for any page | Separate project-preview path, loopback only for ports of connected projects, the general proxy guard unchanged (D7, CT-7). Animations and pages have no network at all (C6). IMPLEMENTED 2026-12-07 (T2.4b): `GET /api/board/<p>/preview/<port>` checks the port is a listener of the project's processes (psutil, cwd/argv under the root) and returns `http://127.0.0.1:<port>/`, which the hub frames DIRECTLY - a reverse proxy breaks live dev servers (absolute asset paths, hot reload websockets), and a direct frame runs in the dev server's own origin, so no app cookie, key or same-origin API reaches it. Project files: `GET /api/board/<p>/file?path=` (realpath under the root) with `Content-Security-Policy: sandbox allow-scripts` (opaque origin). | CT-7 |
| C10 | Other operating systems (owner question, 2026-12-07) | A Windows-only piece blocks the Linux build (GOALS domain 15; Tauri targets msi, deb, appimage) | `@xyflow/react` is plain JavaScript. `manifold3d` and `cadquery-ocp` ship wheels for Windows, Linux and macOS (verify the Linux wheel when domain 15 starts). FFmpeg: one LGPL build per OS, found through one resolver; the H.264 encoder is chosen by probe: `h264_mf` (Windows), `h264_vaapi`/`h264_nvenc` when present, else `libopenh264` (BSD) or WebM (libvpx). `h264_mf` is never hard-coded. Tauri `WebviewWindow` (own-window plates) works on all three. | CT-13 runs on each built OS; an encoder probe test with `h264_mf` missing picks the next encoder |

How Forge helps these constraints (versus a forma sidecar):
- C1: evaluation is in-process and fast (Manifold booleans are milliseconds for typical parts); a
  sub-tree cache by content hash makes an edit re-evaluate only the changed branch, so the one place the
  agent must wait (the check report) stays short. No process spawn per evaluation.
- C2: one evaluator for user and agent (REQ-9 AC2), so there is never a "preview says A, export says B".
- C4: evaluation is deterministic — the same program gives the same volume — so gates assert numbers,
  not screenshots.
- C7/C8: one permissive pip package instead of a GPL Rust build; nothing to compile at install time.
- The agent writes JSON against the tool's own schema (REQ-9 AC7), so constrained decoding and the
  existing tool-call path (Oracle tool choice, the tool model) work unchanged — no new grammar to teach.

## IRIS Forge (our own CAD engine)

Approaches considered:
1. **Manifold kernel in the Python backend, our own op layer — CHOSEN.** One evaluator, permissive
   license, fast, robust booleans; the backend already owns tools and the board.
2. Manifold WASM in the frontend. Rejected for v1: the agent's tools would need an open window (lost when
   the hub is closed) or a second evaluator in the backend (two truths).
3. OpenCascade (B-rep, exact curves, STEP). Rejected as the FIRST kernel (large, slower, harder for an
   agent); D14 then moved B-rep into scope, so it joins as the second kernel in T5.7 — see "Professional
   CAD: two kernels behind one program".

Program (the source of truth, JSON):
```text
{ "forge": 1, "units": "mm",
  "parts": { "<name>": <node> },
  "vars": { "<name>": number } }                      # parameters the user and agent can change
<node> := {"op": "box", "size": [x,y,z], "center"?: bool, "name"?: str}
        | {"op": "cylinder"|"cone"|"sphere"|"extrude"|"revolve"|"text", ...}
        | {"op": "union"|"difference"|"intersection", "of": [<node>, ...]}
        | {"op": "translate"|"rotate"|"scale"|"mirror", "by": [...], "of": <node>}
        | {"op": "pattern_linear"|"pattern_polar", "count": n, "step"|"angle": ..., "of": <node>}
        | {"op": "hull", "of": [<node>, ...]} | {"op": "split", "plane": [...], "keep": "above"|"below", "of": <node>}
        | {"op": "ref", "part": "<name>"} | {"op": "import", "blob": "<sha256>"}   # mesh import (repair op later)
numbers may be "$var" expressions: "$width - 2*$wall"
```

Evaluation: depth-first; each node -> Manifold object -> check (status OK, solid, volume > 0, component
count, genus, bbox) -> cache by hash(node, resolved vars). The first failing node stops evaluation; its
JSON path (for example `parts.base.of[1]`) is the error location. Face names: each primitive tags its
faces (box: top/bottom/front/back/left/right; cylinder: top/bottom/side); Manifold keeps an original ID
per triangle run through booleans, so result faces map back to "<part>.<primitive name>.<face>", and faces
from the subtracted operand of a difference are named "hole" (numbered). Exports: STL, OBJ, GLB, 3MF
written by Forge (small writers, no new dependency), SVG by slicing/projecting to polygons, PNG by the
frontend's shared three.js renderer (thumbnail path, C5).

Location: `backend/workspace/forge/` (`schema.py` = the JSON schema used by the tools and the editor,
`evaluate.py`, `faces.py`, `export.py`), lazy-imported (`manifold3d` loads on the first CAD call, never
at backend start), evaluation in a worker thread with the 10 s cap.

## Professional CAD: two kernels behind one program (D14, REQ-9 AC11-AC13)

Plain picture: a carpenter has a precise drawing (exact lines and arcs) and a block of clay for quick
shapes. B-rep is the drawing: it knows a hole is a true circle, so a fillet or a STEP file is exact.
A mesh is the clay: triangles, fast and robust for imported scans and print checks.

- **B-rep kernel: OpenCascade through `cadquery-ocp`** (lazy import, worker thread). It evaluates the
  feature tree: sketch -> profile -> extrude / revolve / sweep / loft, fillet, chamfer, shell, draft,
  holes, patterns, booleans. It writes STEP, IGES and DXF, and tessellates to GLB for the viewer.
- **Mesh kernel: Manifold** keeps its job for mesh objects (STL/3MF/OBJ import, repair, mesh booleans)
  and for print checks on the tessellated solid (watertight, min wall, overhang).
- **One program, one evaluator entry.** The Forge program gains `sketch` and feature ops; each node says
  its kernel by its op, the evaluator dispatches, and the checks, the JSON-path errors, the face names
  and the sub-tree cache stay as designed. A user and the agent still call the same `evaluate()`.
- **Sketch solver: ours.** A small Newton / least-squares solver over the sketch's points and
  parameters (numpy, already installed): each constraint is a residual function; the solver reports the
  rank deficit as degrees of freedom left and names the constraints in conflict. The editor may run the
  same solver in TypeScript while dragging; the backend result is the saved one (REQ-9 AC13).
- **Face names through features.** OpenCascade's history (`BRepAlgoAPI` generated / modified shapes)
  maps each result face to the feature and profile edge that made it, so "fillet the top edges of
  Extrude 2" and a comment on "the upright face" both resolve.
- **Assemblies** are a Forge `assembly` node: part references plus mates; a small mate solver places the
  parts; interference = pairwise B-rep common volume > 0.
- **Drawings** come from OpenCascade hidden-line removal (`HLRBRep`) on each view, written as SVG / DXF;
  PDF from the SVG.
- Size budget: the OCP wheel is large (about 100 MB+ installed — measure it in T0.3); it is in the
  installer once and loads only on the first CAD call.

Agent tools for CAD (each takes or returns program JSON): `cad_generate`, `cad_edit` (JSON patch),
`cad_sketch` (add entities, constraints, dimensions; returns DOF), `cad_feature` (add or edit one
feature by type), `cad_assembly` (place, mate, interference), `cad_inspect` (measure, mass, checks,
section), `cad_drawing`, `cad_import`, `cad_export`.

## Professional video: IRIS Reel, an edit program (D14, REQ-8 AC5-AC7)

Same idea as Forge: the edit is a JSON program, the source of truth; FFmpeg renders it.

```text
{ "reel": 1, "fps": 30, "size": [1920,1080],
  "tracks": [ {"kind":"video"|"audio"|"title", "lock"?:bool, "mute"?:bool,
               "items":[ {"clip":"<media sha>", "in": s, "out": s, "at": s,
                          "speed"?: n | {"ramp": [[t,n],...]},
                          "fx"?: [ {"type":"color"|"lut"|"key"|"crop"|"blend"|"mask"|"stabilize"|"denoise", ...} ],
                          "keys"?: { "<param>": [[t, v, "ease"], ...] } },
                        {"transition":"xfade"|"acrossfade", "kind":"fade"|"wipeleft"|..., "dur": s} ] } ],
  "captions"?: {"src":"stt"|"file", "cues":[[t0,t1,text],...], "burn": bool},
  "mix"?: {"loudness": -14, "duck": {"under":"A2","by":-9}} }
```

- Every pro edit is a pure function on this program (blade, ripple, roll, slip, slide, insert,
  overwrite, lift, extract), shared by the editor and the `video_edit` tool — the same "one evaluator"
  rule as Forge.
- The renderer compiles the program to one FFmpeg `filter_complex` graph (trim/setpts per item, xfade,
  eq/curves/colorbalance/lut3d, chromakey, overlay, deshake, nlmeans, afftdn, atempo, sidechaincompress,
  loudnorm) and runs it on the job runner: proxy size for preview, full size on export.
- Titles and lower thirds are animation objects (REQ-13) rendered to frames and overlaid, so text looks
  like the board and needs no `drawtext` fonts setup.
- Captions come from IRIS's own speech-to-text on the audio track, then the user edits the cues.
- Scopes run FFmpeg's `waveform`, `vectorscope` and `histogram` on the proxy frame at the playhead.
- OpenTimelineIO export/import (Apache-2.0) is a later option for other editors; not a dependency now.

Agent tools for video: `video_edit` (any edit op on the program), `video_fx` (effects and keyframes),
`video_color`, `video_audio` (loudness, ducking, denoise, fades), `video_captions`, `video_inspect`
(scopes, loudness, duration), `video_export` (preset).

## Approved concept (D16)

The design gate is passed. Reference: docs/Design/workspace-hub-2026-12-06/iris-workspace-field-v2.html and BRAINSTORM-v2.md. Take from it the
field, regions, plate material (edge light + aperture + status light, glow under working plates), the
Xur on the field with narration and undo, the minimap, the semantic zoom and the module layouts. Do NOT
take from it: the plan-list rail (now the Keel), click-to-fly, and wheel-over-plate zoom (REQ-19), and
the in-page floating "window" (the product uses a WebviewWindow).

## The Keel (D17, REQ-18)

Plain picture: a ship's keel is the one fixed beam everything else hangs from. The field moves and
zooms; the Keel does not. It answers four questions at any time: what waits for me, what is IRIS
doing, where are my things, how do I get back to a view.

```text
┌ Keel ─────────────────┐
│ ◆ project ▾  Personal │   project switcher + mode
│ ▸ Waits for you   3   │   diffs, reviews, replies, failed checks, finished exports
│ ▾ Plan · <goal>       │   spine of beads, progress, trails to plates
│ ▸ Dock            4   │   parked capsules + plates in own windows (↗)
│ ▸ Live          2/3   │   ports (start/stop) + jobs (progress, cancel)
│ ▸ Views               │   named views, whole project, where IRIS is, snapshots
│ ▸ Filter              │   kind, region, by IRIS / by me, status
└───────────────────────┘   collapses to an icon strip (counts + status lights)
```

- The Keel is DOM outside the camera transform (as in the concept), so it is always readable.
- Each section is a fold row with the settings style (marker, label, count) — the same pattern the
  settings sections use (components/dark-glass-dashboard.tsx), so the user learns it once.
- Data: Plan from the plan/ledger (T3.2); Waits for you is a derived view over board objects
  (`needs_user` true: diff pending, review bead, thread with an unread IRIS reply, failed check, sketch
  DOF > 0, finished export unseen) — computed in the frontend from the board state, no new store;
  Dock from `layout.parked` / `layout.window`; Live from REQ-6 ports + the job runner; Views from the
  board file (`views[]`).
- Drop target: the Dock section is a drop zone for plate drags (REQ-17 AC10); during a plate drag it
  lights like a region does.

## Input model (D18, REQ-19)

Plain picture: one steering wheel, one driver. At pointer-down the board decides who drives this
gesture — the field, a plate header, a resize corner, or the module inside an entered plate — and
nobody else touches it until pointer-up.

```mermaid
stateDiagram-v2
  [*] --> BOARD
  BOARD --> INSIDE: double-click body / Enter on selected
  INSIDE --> BOARD: Esc / click empty field / double-click outside
  BOARD --> BOARD: click plate = select (camera still)
  INSIDE --> FILL: M / ⤢
  BOARD --> FILL: M / ⤢ on selected
  FILL --> INSIDE: Esc / M / ⤡ (entered from INSIDE)
  FILL --> BOARD: Esc / M / ⤡ (entered from BOARD; the plate stays selected)
```

Gesture router (one module, `components/workspace/field/input.ts`), decided at pointer-down:

| Pointer-down on | State | Owner | Wheel | Drag | Click |
|---|---|---|---|---|---|
| empty field | any | field | zoom at pointer | pan | clear selection / step out |
| plate header | any | plate (move) | zoom field (BOARD) | move with guides | select |
| resize corner | any | plate (resize) | — | resize | — |
| plate body, not entered | BOARD | field | zoom field | pan | select (no camera) |
| plate body, entered | INSIDE | module | module scroll | module | module |
| anything + Space held | any | field | — | pan | — |
| Keel | any | Keel | Keel scroll | drag a Dock capsule out | open entry |

- Click/drag split: 4 px and 400 ms (REQ-19 AC3), measured in screen px so zoom does not change it.
- Camera: one animated "goal" with cancel on any input (the concept's goal/cam pair, plus cancel).
- Zoom levels with hysteresis (REQ-19 AC7) and pointer-anchored zoom.
- Touchpad: browsers send pinch as `wheel` with `ctrlKey`; two-finger scroll as plain `wheel` with
  small deltas — in BOARD state plain wheel zooms by default; the setting "touchpad: scroll pans" swaps
  it (a mouse wheel cannot be told apart from a touchpad reliably, so it is a setting, not a guess).
- Agent actions queue while the user holds a gesture or is INSIDE, then run (REQ-19 AC10); a queued
  camera move is dropped, a layout change is applied without moving the camera.
- FILL behaves as INSIDE for input (the module owns the body); Esc leaves FILL to the state it came from.
- Shortcuts (REQ-19 AC11): the router asks the module first in INSIDE/FILL (`module.onKey(e)` returns
  handled or not); Esc goes to the module only while `module.busy()` is true. Multi-select (AC13) and
  find (AC12) live in the same router so no second key handler exists.
- OS drop and paste (REQ-2 AC6): Tauri's drag-drop event and the `paste` event both go through the
  router, which turns them into `board_add` operations at the pointer.

### UX budgets and states (REQ-21, D22)

| State or budget | Where it shows | Measured by |
|---|---|---|
| hub open to interactive ≤ 500 ms warm, 200 objects | - | T3.1 perf test (same harness as C5) |
| drag follows the pointer in the same frame | - | CT-14 DOM driver + frame time |
| agent object on the board ≤ 1 s after its event | - | B-1 timing |
| saved / saving / not saved | Keel header | CT-19 (no "saved" before the lane confirms) |
| offline, changes wait (queued, persisted) | Keel header | CT-19 (queue survives reload, re-applies) |
| progress > 300 ms | on the waiting plate | Mode B UX pass |
| error with next step | on the failed plate | Mode B UX pass |
| agent turn = one narration + one undo | field + Keel | CT-20 |

## Plates: fold, drag, resize, own window (D15, REQ-17)

Plain picture: a plate is a window onto an object, like a TV showing a channel. Moving the TV to
another room does not change the channel or rewind the show. The show lives in the board service; the
plate only shows it.

- **State split.** `BoardObject` holds the data (versions, comments). A new `layout` field holds
  `{x, y, w, h, folded, window: null | {label, x, y, w, h, monitor}}`. A new `view_state` field holds
  module view state (`{playhead, selection, camera, scroll, open_sketch}`), saved debounced (250 ms) on
  the `board:<project>` lane. Both are part of the object, so every view reads the same values.
- **Own window.** "Own window" calls a Tauri command that opens a WebviewWindow at
  `/workspace/plate?project=<p>&object=<id>`; that page mounts the same module component for that object,
  reads `view_state`, and subscribes to the same `board:*` events. The main field draws the tether ghost
  and a tether trail toward the window. Close or "bring back" sets `layout.window = null`.
- **Agent parity.** `board_layout(object, action, args)` writes `layout` through the board service and
  emits `board:layout` with `by: "agent"`; the field animates the change (the Xur, glide, narration,
  undo toast). A plate held by the user (pointer down or keyboard grab) carries a short-lived `held_by`
  mark; the agent's action on a held plate is refused with a reason.
- **Guides and snapping** are computed in the frontend from the visible plates only (C5).
- **Park (Dock).** `layout.parked = true` removes the plate from the field render (C5: fewer live
  plates) and adds it to the Keel's Dock; its links draw to the Dock entry; `layout.x/y` are kept so
  "open" returns it home. Dragging a capsule from the Dock to the field sets new x/y and parked = false.
- **Fill.** `layout.fill = true` is view-only and per window (not saved to the board, not seen by the
  agent as a layout change); the plate's module mounts in a full-area host above the field; the same
  component instance moves (portal), so state is kept even before `view_state` saves.
- Concept v2 (docs/Design/workspace-hub-2026-12-06/iris-workspace-field-v2.html) shows each piece; its
  detach moves the plate body into a floating panel to show that state is kept — the product uses a
  real WebviewWindow and `view_state`.

## Animation pipeline (REQ-13)

Approaches considered:
1. **Deterministic `render(t)` in the sandbox, frames posted out, FFmpeg encodes — CHOSEN.** One media
   tool (D9), works with the sandbox (C6), exact frame timing.
2. Screen-record a playing animation. Rejected: dropped frames, timing drift, needs capture APIs.
3. A headless browser renderer in the backend. Rejected: a second browser runtime to ship and update.
4. WebCodecs encoding in the webview. Possible later; rejected now to keep FFmpeg the one encoder.

Flow: the hub creates the frame with the script; play = the hub sends `seek(t)` at the display rate;
export = for each frame `t = i / fps`: `frame(t)` -> the sandbox calls `render(t, root)`, rasterizes
(SVG -> XMLSerializer -> Image -> canvas; or the canvas itself) and posts PNG bytes -> the hub streams them
to `POST /api/board/<project>/jobs/encode` -> the job runner pipes them to FFmpeg (`-f image2pipe`) ->
a new video object. A per-frame time cap kills a stuck frame. The agent's `anim_create` runs the same
sandbox headless-in-the-app (an offscreen hub frame) for the t = 0 / mid / end check — so the agent's
check needs the app window running; with no window the check is reported as "not verified yet" and runs
when the hub opens.

## Agent facet matrix (REQ-15)

Every facet the user has on the board, the agent has too. "Content" says which role writes a large
argument (REQ-15 AC4: the tool model by default, the reasoning role only if the eval says so). Each row
has an eval task in `evals/` (C4) and is part of CT-11.

| Facet | Agent tool(s) | Content | Self-check before "done" (REQ-15 AC5) | Eval task (pass = live gate) |
|---|---|---|---|---|
| See the board | `board_read` (text map: frames, objects, status, links, open comments), `board_view` (PNG of the board or a frame, for the vision role) | - | - | "What is blocked on the board?" names the REVIEW tasks |
| Find | `board_find(query, kind?, status?)` | - | - | "Open the bracket CAD part" finds it among 200 objects |
| Add / update | `board_add`, `board_update` (new version) | tool model; reasoning role if AC4 bar fails | object saved, version returned | "Put a summary of today's work on the board" |
| Arrange | `board_layout` (move, resize, fold, unfold, own window, dock, group into frame, connect, auto-layout a frame; refused on a held plate, REQ-17) | - | layout has no overlaps (geometry check) | "Group the API work in one frame and link it to its tests" |
| Track work | plan -> BACKLOG (automatic), `board_task(add/move/close)` | - | status only from the ledger | "Add a task to review the cart page" then it runs |
| Comment | `board_comments(open_only)`, `board_reply`, `board_resolve` | - | reply attached to the thread | B-2: line-18 comment fixed and answered |
| Snapshot | `board_snapshot(save/restore)` (taken automatically before a bulk change of > 10 objects) | - | restore returns the same object set | "Undo everything you changed on the board today" |
| Projects | `project_create(name, template)`, `project_connect(path|git_url)`, `project_switch` | - | folder exists, git init done, board created | "Start a new Vite app called recipes" in Personal mode |
| Run | `project_run(command_name)`, `project_stop`, `project_ports` | - | the port answers | "Run the recipes app" -> :5173 up and on the port map |
| Preview and check | `preview_open(port|html_path)`, `preview_screenshot` (through the project-preview path, C9) | - | screenshot shows the page, no error overlay | "Check the cart page renders" |
| Code / diff | existing file and git tools, scoped by REQ-14 | tool model | diff applies, tests the project defines pass | eval c-series tasks on a user project |
| Page / data / diagram / image | `board_add(kind=...)` | tool model / reasoning per AC4 | renders in the sandbox without a throw | "Make a chart of these numbers on the board" |
| Video | `video_edit`, `video_fx`, `video_color`, `video_audio`, `video_captions`, `video_inspect`, `video_export` (IRIS Reel program, D14) | tool model (edit list is small) | duration/stream checks from FFmpeg probe | trim 0:05-0:12 = 7.0 s ± 1 frame |
| Animation | `anim_create`, `anim_edit`, `anim_export` | reasoning role likely (script) — measured | t = 0 / mid / end frames render, not blank | 4 s bouncing ball exported to MP4 |
| CAD | `cad_generate`, `cad_edit`, `cad_sketch`, `cad_feature`, `cad_assembly`, `cad_inspect`, `cad_drawing`, `cad_import`, `cad_export` (D14) | reasoning role likely (program) — measured | Forge checks pass | 40 mm cube with 10 mm hole = 60,858 mm³ |

Discoverability (REQ-15 AC2-AC3): the board summary enters context only when relevant (the same
relevance rule as comments, capped, references only); tool descriptions say when to use each tool; the
planner's step kinds include "board" so a step like "show it on the board" maps to these tools; new
tools start in the Oracle's shadow and its existing calibration rows are never removed.

## How the agent understands the board (D24, REQ-22)

Plain picture: the agent gets three things a person in the room would have - a floor plan with
every item labelled (the board map), a photo (the board view), and someone pointing (the user
context: selection, the plate the user is inside, the cursor). The Oracle is a fast helper that, when
the agent is unsure WHICH item is meant, looks at the photo and points at one of the labelled items.

- **Element registry** (`lib/workspace/elements.ts`, mirrored as a list the backend `board_read` walks):
  one entry per element type with `address(…)`, `toMap(…)` and `actions` (or `readOnly: reason`).
  Adding a component to the hub without a registry entry fails CT-21. The registry is also what the
  keyboard focus order and the screen-reader list view use (REQ-16 AC8), so a person and the agent
  read the same structure.
- **View report** (frontend -> `board:view_report` over the WebSocket -> `board_service.set_view_report`,
  in memory only): `{selected[], inside, fill, cursor_part, visible_rect, windows[], keel_open[]}`,
  debounced 500 ms. `board_read` merges it as `user_context`.
- **Board view**: the hub renders a PNG with an address key per visible plate (the thumbnail renderer);
  the backend asks for it over the WebSocket with a timeout; no window -> "not available".
- **Oracle consumers** (`backend/agent/decision_engine.py`, declared like browser_next):

| Consumer | Kind | Job (existing first) | Options | Image | Incumbent | Outside label |
|---|---|---|---|---|---|---|
| `board_target` | pick | `route`-style choice with `vision_candidates`, or a new `pick_element` job if no job declares options + image (decided in T4.10, oracle.md 4.2 rules) | visible plates/parts by address + "none" | board view | selection rule, then the tool model | kept = right; undo or re-target within 60 s = wrong |
| `board_place` | pick | same job as `board_target` | free slots from the layout rule | region view | auto-layout rule | moved > 1 plate-width within 120 s = wrong |
| board tools | pick (class) | `tool_choice` (existing) | tool classes | - | as today | as today |
| risky board action | sort | `tool_approval` (existing) | yes / no | - | approval rules | the user's own permission answers |

  Rules kept from oracle.md: one question per run; the answer is in the input; reference fields never
  in the input; every consumer starts in shadow; rows keep the option list (answer-key replay);
  events use the closed alphabet (new LABELS only); None = the incumbent decides.

## Scope gate for both modes (REQ-14)

Today the gate is MODE only: Personal = {TTS, VOICE, CHAT} + file writes (backend/capabilities.py:28-45).
New rule in the same class, one place: `CapabilitySet.allows(tool, path_or_cwd, mode)`:

| Target scope | Personal mode | Developer mode |
|---|---|---|
| Inside a connected USER project | file write/edit, run_command (cwd inside), git_* on its repo, grep/glob, delete (recycle bin, approval), dev servers, previews | same |
| IRIS source / install / data folder | refused (as today) | allowed (self-modification, worktree) |
| Anywhere else on disk | refused for run/git/delete; writes ask for a folder (as today, tool_bridge.py:2644-2660) | as today |
| System tools (lock_screen, shutdown, gui automation) | refused (as today) | as today |

Path resolution happens before the gate (resolve symlinks and `..`; a command's cwd is pinned to the
project root; commands that `cd` outside are refused in Personal mode). REST routes that a project needs
(git status/diff/log, ports, previews) take the project id and pass the same check instead of
`_require_dev` (backend/main.py:1493-1505); routes about IRIS's own source keep `_require_dev`.
Guard CT-10 (below).

## Visual language — "the field" (REQ-16)

The board is not a design tool. It is the same living system as the orb and the chat spine, seen from
further away. Rules, each tied to an approved IRIS element:

| Element | IRIS source | On the board |
|---|---|---|
| Canvas | ink (`--iris-ink*`) | the field: ink with sparse depth dust (two layers, parallax on zoom); no grid, no white |
| Objects | settings rows (orb, lit hairline when open) | ink plates, hairline edge, mono label + kind glyph; selected = lit hairline; agent-made plates carry a faint brand-hue edge |
| Agent presence | the Xur and its trail | the Xur moves to where it works; its trail draws new objects in |
| Work | the spine with beads | plan = spine; dim / lit-with-Xur / amber / crystal beads; no kanban columns |
| Links | the trail light | trails with light flowing along the dependency; live port links pulse on a 200 response |
| Change | the amber dot (`--iris-run`) | the same dot on unseen changes |
| Comments | the edge-light aperture | a small aperture of light on the anchor; thread opens in the Lens |
| Focus | the spotlight | focused object full; others opacity 0.3, saturate(0.6), blur(2px) |
| Commands | the `◉` menu, `/`, `@`, `#`, voice | `◉` at the pointer; type or speak to act; no fixed shape toolbar |

Semantic zoom levels: far (frames + status lights + counts), middle (plates: title, kind, status,
thumbnail), near (content and its editor in place). The level changes what is drawn, not only its size,
which is also the main lever of the 500-object budget (C5).

Motion budget: trails and dust run at most one animation loop shared by the whole field; they stop when
the hub is hidden and under `prefers-reduced-motion`; they reduce first when frame time is over budget.

Design gate (REQ-16 AC10): before T3.1, make the concept in docs/Design/workspace-hub-<date>/ as a
self-contained HTML file in the IRIS ink theme (use the frontend-design skill), show it to the owner,
and record the approval in requirements.md "Decisions Locked". The structural mockup shown in chat on
2026-12-06 was layout only, in neutral colors; it is NOT the style.
PASSED 2026-12-06: concept v2 approved (D16) — see "Approved concept" below.

## Ripple-Effect Map

| Area / File | Change? | Classification | Why / Evidence |
|---|---|---|---|
| components/workspace/DeveloperWorkspace.tsx | Yes | CHANGE NEEDED | Becomes the canvas host; undo/redo handle fix (:208, :353-354); dead TerminalSection (:25-124) and useFileWatcher stub (:241-257) removed |
| stores/workspaceStore.ts | Yes | CHANGE NEEDED | Per-project objects/versions/comments; zundo temporal read from the store API; snapshots persisted (:410-441); views persisted (:128-129) |
| hooks/useWorkspacePersistence.ts | Yes | CHANGE NEEDED | Replaced by REST load + `board:*` events; per-project keys; agentTasks restored (:63-78) |
| hooks/useAgentTaskEvents.ts | Yes | CHANGE NEEDED | Listener moves to always-mounted boardSync (:126-140) |
| hooks/useIRISWebSocket.ts | Yes | CHANGE NEEDED | Forward `board:*` and `module:*` events (beside :1961-1997) |
| components/workspace/ViewsLane.tsx, KanbanCanvas/Section/Card, ArchiveDock, MindMapView, FloatingPanel, CodePreviewPanel, CardContentRenderer | Yes | CHANGE NEEDED | Folded into canvas objects + modules; unreachable parts deleted |
| components/workspace/WorkspaceToolbar.tsx | Yes | CHANGE NEEDED (delete) | No importer |
| components/workspace/AgentKanbanBoard.tsx | Yes | CHANGE NEEDED | Replaced by the work spine (REQ-16 AC3), same four states; backlog fed by plan (:18-19) |
| components/workspace/WorkspaceTabBar.tsx, FilePickerModal.tsx | Yes | CHANGE NEEDED | Tabs become file objects; composer ProjectBar still reads them (components/chat/composer/ProjectBar.tsx:36) |
| components/chat/lens/LensHost.tsx, ArtifactChip.tsx, DiffMark.tsx, lib/workspace/addLensItem.ts, lib/lens/dragPayload.ts | Yes | CHANGE NEEDED | "To dashboard"/drag produce a BoardObject of the same shape as agent objects (REQ-3 AC4) |
| components/chat-view.tsx:1535 | No | NO CHANGE (verified) | Keeps rendering artifacts inline; the board subscribes beside it |
| components/dark-glass-dashboard.tsx:116, :674-676, :1722, :2423-2433 | Yes | CHANGE NEEDED | Hub label counts per active project; mount unchanged |
| backend/main.py:2110-2254 | Yes | CHANGE NEEDED | Project routes delegate to project_service; workspace save/get replaced by /api/board/* (old routes answer from the migration for one release) |
| backend/config/workspace_manager.py | Yes | CHANGE NEEDED (delete) | No caller outside its package |
| backend/agent/event_bus.py:97, turn_protocol.py:510, artifact_policy.py:327 | Yes | CHANGE NEEDED | Artifact/diff emit also calls board_service (off the answer path) |
| backend/agent/kernel/surface.py:2025, kernel/context.py:713-727 | Yes | CHANGE NEEDED | active_project_id from the strand; project block + open comments in context |
| backend/agent/kernel/planning.py (plan made) | Yes | CHANGE NEEDED | Plan steps -> BACKLOG task objects via board_service lane |
| backend/agent/tool_bridge.py:4171-4190 | Yes | CHANGE NEEDED | Allowlist = active project root (+ iris-main protections), not every project at once |
| backend/agent/tool_registry.py:45 | Yes | CHANGE NEEDED | board_* tools; module tools registered by manifest |
| backend/api/browser_surface.py, hooks/useActiveFrameSrc.ts | Yes | CHANGE NEEDED | New project-preview path for connected-project ports and project HTML files (REQ-6 AC3b-c); same sandbox (no allow-same-origin) and CSP |
| backend/proxy/egress_guard.py | No | CONTRACT LOCK | Must keep refusing loopback/private for the general proxy; CT-7 pins it (a preview of an UNconnected port is refused) |
| backend/workspace/forge/ (new) | Yes | CHANGE NEEDED | Our engine on manifold3d (pip, owner OK in Wave 0); lazy import |
| evals/ (new tasks) | Yes | CHANGE NEEDED | C4 gate tasks: CAD cube, video trim, animation export, comment fix |
| backend/capabilities.py:28-80 | Yes | CHANGE NEEDED | Scope gate `allows(tool, path, mode)` (REQ-14); Personal mode keeps refusing IRIS's own folders |
| backend/agent/tool_registry.py:808, :824 | Yes | CHANGE NEEDED | grep_files/glob_files scoped instead of developer_only; new board/project/preview tools |
| backend/main.py:1493-1505 (29 `_require_dev` routes) | Yes | CHANGE NEEDED | Project routes take a project id and the scope check; IRIS-source routes keep `_require_dev` |
| components/workspace/AgentKanbanBoard.tsx:121 | Yes | CHANGE NEEDED | Empty-state text no longer says "developer mode" |
| backend/dev_worktree.py | No | NO CHANGE (verified) | Stays the iris-main developer-mode path (REQ-6 AC5) |
| backend/memory (corrections, events) | Yes | CHANGE NEEDED (small) | Reference rows for comment_read / user_edit transitions (REQ-10 AC4) |
| backend/utils/durability_queue | No | NO CHANGE (verified) | Used as-is: one lane per board |
| src-tauri/tauri.share.conf.json, scripts/build/build_share.py, build_backend.py, iris-backend.spec | Yes | CHANGE NEEDED | Bundle module sidecars + notices; scan every resource folder (REQ-12 AC3-AC4) |
| src-tauri/capabilities/*.json | Maybe | CHANGE NEEDED if the canvas needs file drop / dialog for projects | dialog:allow-open exists (default.json:22, launcher.json:14) |
| tests/frontend/workspace/viewsLane.test.tsx, tests/frontend/turnui/workspaceDrop.test.tsx, tests/frontend/stores/workspaceStore.focus.test.ts | Contract | CONTRACT LOCK then CHANGE | These pin today's lane/drop/focus; the owner's plan changes them — state each change in the commit (CLAUDE.md 2026-10-25) |
| WS event shapes `board:*`, `module:*` | No code yet | CONTRACT LOCK | CT-1, CT-2 below |
| Agent tool schemas board_*/video_*/cad_* | No code yet | CONTRACT LOCK | CT-3 |

## Error Handling
- IF a lane write fails THEN board_service SHALL keep the operation in memory, retry with backoff,
  surface "not saved" on the hub, and log with project id; never drop silently (count it).
- IF a sidecar exits non-zero or times out THEN the job SHALL fail with its stderr tail on the object,
  delete partial outputs, and leave the previous version current.
- IF a module viewer throws THEN an error boundary per object SHALL show the generic card.
- IF the active project goes offline mid-turn THEN the turn SHALL finish on the root it started with
  and the next turn SHALL refuse with the reason.
- IF a Forge check fails THEN the version SHALL not be saved; the check report SHALL be
  attached to the request (user or agent) as the reason.

## Composition state (REQ-26, D30)

**Execution continuity (AC13).** Independently determine which dependencies are ready,
which operations can overlap and what evidence the next attempt needs. Reuse the
existing node record, CLM references and project state. Keep branch-local experiments
scoped. A join may use any required result without inheriting sibling instructions,
permission grants or a losing attempt's conclusions. Preserve ordering, cancellation,
independent verification and creative choice. See the [impact map](der-clm-audit.md#ripple-map-and-failure-cases).

DER observes the revisions returned by board reads and its own committed changes.
Targeted operations bind the addressed plates. Resolving an unversioned media
reference adds that live input for the duration of the operation. Explicit version
pins keep their chosen version. The board service checks those inputs under its
existing project lock, including immediately before an upsert. A conflicting join,
removal or intervening edit requires fresh inspection. A change elsewhere on the
board can invalidate a cached inspection without invalidating this write. Manual
branching, isolated rehearsals, comments and undo retain their existing semantics.
Separate writes are separate commits. Refusing a later one cannot undo earlier
effects. No lens receives a required sequence of creative actions.

The [lifecycle audit](lifecycle-audit.md) traces the difference between scheduling, source
lineage and spatial attachment. DER orders work. Actual writes and media records identify
outputs. Native scene parents and tracks describe spatial relationships. Join these on read
using project-scoped IDs and revisions. Do not treat a scheduled predecessor, matching name
or current head as evidence of a binding. Preserve alternatives when several origins fit.
Keep automation optional across lenses. The same request may yield different valid plans.

**Shared state across parallel nodes (proposed next check).** Use the project board as a
blackboard. Each model call has its own messages. Today the board increments its revision
on commit and broadcasts changes to clients. A running node gets no automatic update to
those messages. At the next tool or model boundary, compare the project revision with the
node's last observation. Coalesce changes and read the latest state when needed. Let every
node discover that the project changed. Include shared decisions and affected inputs in
context, leaving the rest available on demand. Keep unrelated edits from restarting work.

Before publishing a result, check the specific inputs used, including changes during
generation. Retain intentional pins. If a live input changed, preserve the draft and
surface the difference for reconciliation. An event can be missed, so use the board for
recovery. DER edges still express readiness. No additional model call per event, fixed
creative sequence or copy of another node's conversation is required.

**One projection, no second truth.** `backend/workspace/composition.py` derives a bounded snapshot
from `board_service.read(project)` at call time. The board remains the only store and its existing
lane the only writer. `backend/workspace/media/reel.py` resolves the video timeline; the composition
module never duplicates transition arithmetic. No Caducean phase domain owns this state: the existing
`execution.der_nodes` domain schedules node starts, and fold-back reads a fresh projection.

```json
{
  "project_id": "iris-promo",
  "rev": 42,
  "roots": [{"id": "obj:cut", "kind": "video", "head_version": 18}],
  "composition": {
    "id": "obj:cut", "version": 18, "total_s": 29.95,
    "shots": [{"id": "s1", "start": 0.0, "end": 1.875}],
    "cuts": [1.575, 3.45],
    "layers": [{"id": "l2", "at": 0.0, "length": 1.875, "span_shots": 1}],
    "beat": {"aligned_share": 0.33, "offset_p50_s": 0.112}
  },
  "user_intent": {
    "open_comments": [{"thread_id": "c:1", "object_id": "obj:cut",
                        "version": 18, "anchor": {"type": "object"}, "text": "hold this title"}]
  },
  "exports": [{"id": "obj:cut-export", "from_version": 17, "current_version": 18, "stale": true}],
  "truncated": false
}
```

The current chat request is already part of `node_executor._user_message`; it accompanies this
projection rather than being read from a second conversation store. A later chat message follows the
REQ-20 turn/steer path. It never mutates an in-flight JSON program behind the node's back.

**Root selection.** Use the step's or comment's explicit target, then the blueprint deliver target,
then the turn's existing composition. If more than one root remains, return the candidates and no
resolved composition; never pick the newest plate. Plan cards, removed plates and unrelated old exports
stay out of the bounded summary.

**Ripple map.** Every change has a defined effect; none requires a global lock or a linear node order.

| Change | Immediate state | Derived-output effect | Next-node / fold-back behaviour |
|---|---|---|---|
| Program edit by agent or user | new head or branch, board rev +1 | export from an older `program@version` is stale | read the new head; preserve both branches |
| Layout, drag, resize | new layout, board rev +1 | none on recorded media | future `board_film` sees it; a held plate refuses agent movement |
| Open plate comment | thread on object/version/anchor, board rev +1 | no automatic render invalidation | include it even when delivered earlier; surface a blueprint conflict |
| New chat message | current/next turn intent under REQ-20 | no silent mutation of an in-flight program | next relevant prompt carries it with a fresh projection |
| Remove or restore | `removed_at` changes | old media remains valid | future renders report a missing source; restore makes it available |
| Undo, redo, snapshot restore | selected head/revision changes | recompute stale lineage | never assume a linear history |
| Export finishes after an edit | export records its original lineage | `stale=true` against the current head | do not deliver it as the current composition |
| Two nodes edit independent plates | two versions, one board revision order | both remain current | fold-back sees both; no lost update |
| Two nodes edit one root | versions or branches under `base_version` | compare each export to its own source | no silent overwrite; surface the branch |
| Project changes or goes offline | turn keeps its original root | no cross-project state | next turn resolves and validates its project again |

**Resolution contract.** `reel.timeline()`, `_tr()` and `total_length()` remain the shot authority. A
small `reel.resolve_layers()` result gives the renderer, `video_edit op=read`, composition projection
and `media/lints.py` the same layer `at`, `length` and shot spans. `on` uses its shot span unless an
explicit length extends it; absolute `at`/`length` can cross cuts; transition overlap alone does not
prove continuity. The state reports beat alignment from `music.in` plus the stored grid, with no snap.

**Bounds and failures.** Program parsing is synchronous and bounded; no Chromium, FFmpeg, frame decode
or network call runs in inventory construction. Related roots and comments come first, overflow counts
set `truncated=true`, malformed programs become an `error` on that root, and other roots remain readable.
Open comments are included whether pending or already delivered; `delivered` is a queue flag, not proof
that the intent was incorporated. Comment text is capped and retains its object/version/anchor reference.

**Where it is consumed.** `blueprint.inventory()` adds the bounded summary for assembly/delivery nodes;
`video_edit op=read` returns the same resolution; `board_blueprint op=diff` and export checks compare
lineage against it; `media/lints.py` consumes the shared resolution. Craft guidance explains substrate
choices (`on`, absolute timing, continuous HTML) without adding a mandatory schema or recipe.

## Creative execution and evidence (D31–D36)

Extend D30's resolved composition and existing DER nodes. The model chooses what matters and how it should feel. The workspace computes positions, clocks, dependencies and repeatable evidence. Keep project data in the board, never in the development graph. Use existing version writes and bounded projections. Inventory and step briefs must not trigger rendering, model loading or full source reads.

### D31 — Source and derivative

Start at video_tools.video_graphic. Put exact UTF-8 input in the existing content-addressed board blob store. Return its descriptor and index it with the movie, effective seconds, size, frame rate and alpha. For a connected folder, a source filename requests the text there and a separate movie alongside it. A movie filename requests the correct encoded suffix and a sibling source. Preserve the requested stem, including multiple dots. Use the same containment check for each path. Treat source as untrusted data, never execute from the inspector.

For versioned editing, link each use to the producing revision in the plate program. A media hash identifies bytes only. The last record per media name in media_index cannot disambiguate equivalent renders. Resolve by producing version, return conflicting candidates on old ambiguous data. Traverse reverse dependencies to mark stale outputs and reuse unaffected renders. Project copies are conveniences. Failed copies surface independently of blob success. Never rename or rewrite historical exports during discovery.

### D32 — One transform chain and real interactions

Use the field rectangle for visibility and the full captured viewport for normalized target coordinates. For viewport width W and field origin L, x = (L + fieldX * fieldWidth) / W. Carry signs outside the frame. Resolve source time from reel.resolve_composition, then map source pixel through trim, scale, crop, layer transform and camera into final pixels. Map pointer hits using the inverse. A legacy unknown transform needs recapture or explicit alignment.

Capture target geometry against the paint clock. Prioritize requested IDs before applying bounds. Interpolate only within continuous visible segments, never across cuts, identity changes or missing observations. Measure error on fast motion before choosing sample density. Expose anchor, offset, protected regions and intended overlap to layers. Evaluate collisions over their visible lifetime, offer alternate placements and report infeasibility.

Stage operates on a disposable board snapshot with isolated mutations, deterministic inputs and a reset point. Drive the existing gesture handlers or their shared operations. Record target, precondition, event time, resulting version/layout and visible region. Separate camera and pointer animation from document operations. Block external side effects in rehearsal, require existing execution authorization for real jobs and tear down on cancellation. Never let a preview commit a user edit.

### D33 — Evidence and delivery

Review the resolved output, keyed by project, composition version, source revisions and output hash. Keep ambition estimates advisory. Measure subject movement separately from camera, decorative movement and image noise. Feature coverage needs an identifiable subject and the requested state change during the used interval. Compare before, during and after, including the final composite. A static reference, deliberate hold or silent work has no universal penalty.

Inspect coarse whole-work samples first. Refine at action boundaries, cuts, visibility changes, text settles, sound onsets and suspicious spans. Use local crops for contrast, clipping, glyph overlaps, contact and target error. Return bounded findings with evidence location, method, uncertainty and severity. Missing vision, audio or stale output yields unknown for affected claims. Keep probes off the answer path except where a decision requires them.

Trace interruptions through DER plan, actual calls, errors, time and token exhaustion, graph expansion, termination and final response. Reconcile completed node evidence with current deliverables and changed comments at resume. Reuse existing checkpoints. Fix the measured stopping condition at its owner before adjusting budgets.

### D34 — Author, inspect, repair

Use blueprint exploration, lenses, parts, acts and checks. A part may say which object persists, what should change, which regions must remain legible and what evidence could show success. Carry only the relevant constraints and source addresses into each step. Derive specific questions after looking at the artifact. Separate measurable defects from preferences. Route each finding to its owning source through DER fold-back, re-render only affected ranges, compare at identical times and keep the previous version on regression. Stop on success, no measurable progress, conflicting intent or existing budget. Retain unresolved findings.

Craft entries connect desired effect to mechanism, parameters, interactions, failure examples, corrected examples and available tools. Offer natural-language matches and valid topic/lens choices on a miss. Retrieve only the relevant example. A lesson becomes reusable through verified outcomes and user preference, never model self-approval.

### D35 — Shared views

WorkspaceHub owns view selection. Field shows goals, branches, convergence and superseded work using existing edges. Semantic zoom replaces unreadable cards with thumbnails, waveforms, diffs or summaries. Studio opens the selected plate with a shared inspector for provenance, properties, dependents, issues and versions. Present uses explicit deliverable roots and visibility roles for work, reference, dependency and internal objects. Show a capture preview before export. Preserve keyboard navigation, focus, reduced motion and text alternatives. Store feedback in existing threads with revision, element, local region and optional time interval. Rebase only with proven identity.

Task presentation is a read-time projection. Keep the full planner description and its stable identifier for matching and execution. Prefer an explicit human-facing goal, otherwise extract a bounded first sentence or recognized text field. Preserve raw structured input in a disclosure. No model call per card. Review metadata must not replace the source brief.

Connected operations enter through existing tool dispatch and authorization. Carry project, provider, invocation, input revision, resulting artifact and verification in existing provenance. Use native plate types where supported. A remote-only result retains a reference and availability state. Store a local copy only when permitted. Never silently upload a native asset, rerun an external side effect on resume, or imply that local undo reverses a remote change.

### D36 — Geometry, physics and engine choice

Use editable paths, curves, masks, measured glyphs, parenting, constraints and deterministic time evaluation for 2D. Use Three.js scene programs for actual meshes, normals, bevels, texture scale, material response, exposure, light, shadows, camera focal length and focus. Probe multiple views, silhouette and depth. Use existing rig, IK, retargeting and __bones(t) to measure limb proportions, joint limits, planted-foot displacement, balance, contact, sliding and penetration. Respect stylized intent. Evaluate rigid-body contacts, momentum, friction and settling in consistent scene units.

Profile authoring, browser startup, CPU simulation, GPU draw/readback, encoding, memory and cold start separately. Consider an optional headless Blender job only for demonstrated gaps with cancellation, resource limits, packaging and license review. Consider Rust only for a measured bottleneck. Keep the installed WebGL path and existing job boundaries.

<a id="creative-verification"></a>
### D37 — Creative verification across plates (REQ-33, REQ-34)

**Runtime decision (2026-12-12).** Keep the browser renderer for DOM, Canvas and
Three.js. Defer [Psychoscript](https://github.com/anomalyco/psychoscript#suspend-and-resume)
until an interrupted multi-tool task shows a measurable problem with Workbench.
Compare the same task, tool permissions and model across both paths. Measure model
turns, elapsed time, recovery and duplicate writes after interruption. A suspended
program needs compatible runtime state and stable call identities. Commit or
restore scene and board revisions separately. A VM checkpoint cannot roll back a
completed host operation. Never assume Blender host functions are installed.

Use the existing Blueprint, board versions, composition snapshot, media index, Craft and
library. Keep a single source of truth in the project. Resolve producing revisions from
bindings. A graph link alone cannot prove which revision supplied a rendered asset.

1. **Envision.** Identify the audience, intended change and invariants. Choose a technique
   for the closest view and next use. For visually uncertain work, compare contrasting
   small studies before a costly render. Keep alternatives optional on routine edits.
2. **Create.** Use editable source, stable layer identities and deterministic parameters.
   Store local corrections separately. Derive named outputs that other plates can consume.
3. **Observe.** Inspect the assembled output and isolated passes. Compare the same
   crop, angle, frame, sound interval, interaction or data value across revisions.
4. **Diagnose and locate.** Ask what breaks the brief, what looks least credible,
   what should stay fixed and what evidence would disprove the diagnosis. Follow the
   selected use to its actual source, including the version used and current head.
   Surface unavailable sources. An intentionally pinned earlier revision remains playable.
5. **Correct and verify.** Change one cause. Compare expected changes and unaffected
   controls, verify the exported artifact and reopen it. Stop on verified success or
   report the remaining discrepancy and preserve the last useful revision. A hash change
   establishes changed bytes only. A matching hash cannot establish artistic quality.
6. **Remember.** Save reusable verified techniques with provenance, parameters, failure
   examples and before/after evidence. Exclude held-out solutions and project-private data
   from shared examples. MCM pins are engineering history only.

The user and agent need the same facts. Give the agent compact revision and change
information and the user readable source names, versions and isolated output previews.
On a source change, show affected uses before replacing them. Handle a branched save as
a competing revision. No automatic updates to unrelated placements or previous exports.

#### Plate controls and outlines

Use the field's ink, hairline, foreground and type variables for controls. Keep artwork,
page content and video colors unchanged. A thin perimeter and kind label identify
the medium, with violet for illustration, pink for video and animation, teal for
audio, cyan for pages, blue for code, indigo for 3D and amber for tasks. Keep the
center status bead separate. Animate only an active perimeter and honor reduced motion.
Keep instrument marks outside the content. Show real measurements such as selected
range, zoom, source revision, matching line and shot number. Any local review range
is transient. Rendering a range or changing a timeline requires an explicit edit.

### D38 — Foundation first across plates (REQ-35)

Start with [the capability inventory and integration order](foundations.md).
Trace the current production path, dependencies and original editable source.
Try an existing workspace operation, then installed components, then a maintained
external implementation. Write custom code only for a demonstrated remaining gap.
Keep each integration in its owning plate and existing job path. Do not build a
second editor, renderer registry or model-specific workflow. An optional engine
can derive a result from a revision. It must leave that revision usable offline.

For each method pair a plain-language control with the corresponding agent
operation. Preview without changing the saved source. Compare at the same frame,
crop and scale. Persist a deliberate edit through the board's checked revision
write, invalidate old evidence and repeat the observation. Reuse expected_head
for inspected edits. Preserve ordinary branch semantics elsewhere.

<a id="plate-studios"></a>
### D39 — Plate studios (REQ-36)

The owner's reference video `awFsO44AlngGI1Cx.mp4` informs the interaction
design. Preserve the IRIS field, type, tracing colors, keyboard ownership and
existing document programs. Use the same content in board, focus and own-window
views. Do not ship the reference or its artwork.

| Reference moment | IRIS interaction |
| --- | --- |
| 0:00–0:25 | Keep the subject centered between the hierarchy and a selection inspector. Put high-frequency actions in reach. Carry the selection into an IRIS request. |
| 0:27–0:42 | Put time below motion. Put the immediate manipulation and its numeric equivalent beside the subject. Show the change before committing it. |
| 0:47–0:50 | Keep candidate work separate, expose individual checks and give the user a way back to the original. |
| 1:02–1:27 | Let the lower region follow the task. Scrub motion, replay an interaction or inspect the input that caused a result. |
| 1:52–2:17 | Separate object adjustments from whole-scene settings. Hide editing controls for playback without losing selection. |

| Plate | Left hierarchy | Center and contextual actions | Right inspector and lower evidence |
| --- | --- | --- | --- |
| Layered image | Front-to-back thumbnails and visibility | Move the selected layer, zoom, compare and isolate | Exact pixel offsets, appearance, overlap and source revision |
| Drawing | SVG groups in paint order | Path, handles, color and replay | Selected style, visibility, stroke order and source |
| Scene and CAD | Objects, lights, rigs or feature tree | Camera view, framing and surface trials | Selected material or dimensions, scene lighting, contacts and build errors |
| Reel and animation | Shots and linked graphics | Viewer, playback and cue actions | Shot settings, sound and receiving source revision. Time strip below the viewer |
| Video and audio | Clips or cues | Playback with range controls | In/out, measured audio, waveform and actual timing |
| Pages | Targets and sections | Responsive viewport and interaction mode | State, device, actual click outcome and related source |
| Code, text, PDF and diff | Symbols, headings, pages or changed files | Read, find, select and compare | Selection context, annotations, revision and change review |
| Data, diagrams and tasks | Series, nodes or steps | Chart, dependency or work view | Values, units, upstream changes and recorded results |

IRIS can follow a visible element back to its producing code and forward
to every use. Keep edited pixels, isolated sources and final exports clearly
distinguished. An agent can describe a small proposed change with a control
region, and a person can check it on the same plate. Link to the existing
board revision and conversation rather than maintaining another project or chat.
Only expose operations the actual plate supports. Defer complex controls to
the relevant selection. Use the same layout primitives across media.

#### Spatial interaction across plates (owner, 2026-12-14)

The second reference, `IjzAZTTvivRAv4JL.mp4` at 0:14 through 0:19,
shows planes separating, individual passes coming forward and the composition
closing. The owner approved the IRIS exploded image treatment as the visual
reference for other plates. Preserve the sense of an endless field through
the window. Use the plate accent, star depth, luminous instrument markings
and visible connections between controls and their targets. Give each
medium a reason to use depth. Keep the original working view accessible.

- Image **Depth** projects actual aligned passes. Drawing **Depth** projects
  the SVG groups. Orbit, spacing, isolation and focus are inspection state.
  Apply layer edits through the existing revision controls. Hidden layers
  keep an empty plane. For flat artwork **Channels** separates RGB contributions
  and makes no claim about source objects. Complex masked programs still
  need an isolated render path before they can expose the same stack.
- Scene **Orbit** uses explicit positions and compresses distance from the
  origin. It shares selection with the inspector. Keep exact coordinates and
  the rendered camera view separate from this navigation map.
- Reel **Storyboard**, table **Records** and reader **Sections** move through
  the real ordered data. Bring a selection back to the cut, cell or line.
  Shot cards describe source records. They do not imply a current render.
- **Jog** on audio and video traces the marked interval and seeks the actual
  player. Page **Perspective** tilts the existing sandbox without restarting it.
- Share the spatial vocabulary with future native CAD, PDF and animation
  views. Until those modules exist, identify source and text views honestly.
  Never bake the workspace stars, connecting lines or control surfaces into
  exported artwork. Preserve keyboard navigation and reduced-motion behavior.

<a id="plate-references"></a>
### D40 — Plate references instead of flattened copies (owner 2026-12-14)

One plate uses another plate's output by **address, version and part**:
`obj:<id>[@v<n>][#<part>]`. It is a shortcut, not a photocopy. Code:
`backend/workspace/plateref.py`; guards: `test_plate_reference_contract.py`.

- **Pinned on save.** Agent tools (image_edit, video_edit, scene textures) and
  the user's `POST /objects` pin every reference to an exact version and a
  stable part id (`#Sun` → `#l2`). A reference never follows the head; a newer
  head reads `changed` with a `refresh` value until someone re-pins it (T13.1).
- **One resolver, one staleness rule.** `video_tools._media_path` sends every
  `obj:` media value to `plateref.resolve`, so image layers, Reel shots,
  overlays, layers, audio, music and scene textures resolve alike.
  `plateref.status` (current / changed / unavailable / missing / unpinned)
  feeds `board_open.references`, `composition.snapshot.references` and the
  blueprint composition brief. Older rules (code_source, exports, textures
  `_source`) stay; new consumers use this one.
- **What a reference yields.** Image design: its composite, or one layer alone
  on a transparent canvas (shared `image_tools.isolate`, the same as
  `image_export layer=`). Drawing: one `data-layer` group. File plates
  (pictures, video, sound, renders, exports): that version's stored file.
  Reel program: its export of that exact version, else a refusal naming
  video_export. Code, page, scene and text plates: refused with the step that
  makes media. Never resolved to something else.
- **Edge cases by construction.** Versions are immutable, so a render cache
  keyed (plate, version, part, renderer) never goes stale; the index
  (`plateref_cache.json`) is bounded at 512. A reference can name only an
  existing version, so references form a DAG; a depth guard (6) stops a
  corrupt chain. A removed source keeps rendering its pinned version and reads
  `unavailable`; a new reference to it is refused. Renamed or later-removed
  layers still resolve by id. Ambiguous names list the ids. References never
  read file paths and never cross projects. Only media fields (`src`, `clip`,
  `voice`, scene texture fields) are pinned; `code_plate` and lineage stay.
  A blended layer alone composites as normal; status says so.
- **Provenance.** Export lineage lists the references used.
- **Interface (owner reviews first).** A consumer shows "linked from
  <title> v<n> · <layer>" and a changed/unavailable badge with Re-pin. A user
  can drag a layer to another plate to create a reference. Pin:
  "Interface work: plate references".

<a id="revision-loop"></a>
### D41 — The revision and verification loop on the DER (owner 2026-12-14, top priority) — slice 1 built

**Goal.** Every Workspace artifact goes through *create → inspect → name defects →
correct → show the improvement*, for any model, through the same tools the user has.
The measurements already exist (inventory pin `pin_598604340189`); what is missing is the
loop that connects them to the DER. No new engine is needed for the first version.

**Plain picture.** A good editor does not say "looks fine". They mark the page ("the
caption overlaps the logo at 0:12"), the writer fixes exactly that, and the editor checks the
same spot again and the paragraphs around it. The DER already has the editor's desk
(finalize, split, repair children); D41 gives it the marked page.

1. **One defect record (the marked page).** `{plate, version, where (layer, element,
   time span or region), measure, observed, expected, source (request | blueprint check |
   lint | critic | interaction), severity}`. Producers are the existing measurements:
   `image_export` pixel delta and overlap, `page_check` problems and interactions,
   `video_export` problems, `_export_lints` and `lints.findings`, `blueprint op=diff`
   rows, scene inspection status, WorkspaceRepair refutations. Each producer maps to
   records; nothing new is measured.
2. **Checks become real checks.** A blueprint part's `check` reaches `item.check`
   (today `run.py` drops it), and an inspect pass runs after a producing part settles:
   the look tool the check names, at the same coordinates or times every iteration.
   `page_check` problems and `video_export` problems are defects, not "ok"; export-time
   lints get the real purpose and `ui_px`.
3. **Defects open a correction step, not a re-plan.** A settled part with open defects of
   severity ≥ medium grafts ONE correction child (`der_expand_graph`, hard edge, brief =
   the defect records). The child edits with `expected_head` at the pinned version (D40),
   so a concurrent edit cannot be overwritten. UNVERIFIED steps with defects qualify,
   not only FAILED ones.
4. **Re-measure the same evidence plus neighbors.** After the correction, the same
   measurement runs on the new version (same layer, region, time), and unchanged
   neighbors are compared against the pinned previous version. Better → keep;
   worse → WorkspaceRepair-style rollback to the pinned version (only while it is
   still head); same → stop and report. Bounded: at most 2 correction rounds per part;
   physics COMPRESS stops earlier. A round that changes nothing measurable does not
   earn another.
5. **Show the improvement.** The reply carries a before/after pair per corrected defect:
   pinned refs `obj:<id>@v<before>` / `@v<after>`, the measure and both values, and what
   stayed unchanged. Unresolved defects are listed, never hidden (S189 honesty).
6. **Agent- and user-neutral.** Defect records live on the plate version (meta), so the
   interface can show and act on them, and a user's comment becomes a defect record with
   `source: user`. The same loop runs whichever model is bound (no per-model logic).

**Slice 1, built 2026-12-14** (commits 223ce995, 7cf95fb5, e463824f; guards
`test_revision_loop_contract.py`):
- `backend/workspace/defects.py`: `from_tool` turns `page_check` (failed interaction,
  script errors, overflow; accessibility = low), `video_export` problems and
  `scene_render` "incomplete" into records; `call_plate` reads the measured plate from
  a call record (recorded args do not keep `object_id`); `open_defects` lets the latest
  measurement per plate decide; `revision_goal` writes the ONE correction goal.
- Recording: `node_executor.run_node` and code-mode callbacks (`_wb_callback_handler`)
  store `defects` and the `plate` a producing call made on every call record.
- `kernel/der/node.py` `_der_auto_inspect`: a page plate the step made or changed
  without checking it gets an engine `page_check` (phone, desktop) — the same for every
  model; its line reaches `result.calls` and so the step evidence and the reply.
  `_der_propose_revision`: open high/medium defects propose one revision goal per plate
  through `plan_expand`'s path (bounds, dedupe); at most 2 rounds; a round that did not
  reduce the count earns none; a repair turn keeps its own checker.
- Evidence: `goal_contract.plate_content_facts` credits a fact whose own terms (≥ 60 %,
  5-letter stems, page words mapped to tags) appear in a plate the turn wrote —
  presence, not correctness. `extract_required` splits the last list item at sentence
  ends. Making a new page or picture keeps `board_add` and the medium's tools on a cut menu.
- Live (Inkling, `repair-447` driver, `pagebuild`): iris-471 made a chat artifact
  (fixed); iris-472 C = 0.25; iris-473 page built and verified on phone, tablet and
  desktop, C = 0.75; the sentence-split fix aims at 1.0 and is not yet proven live.

**Next slices.** (2) Click facts take passed `page_check` interactions as evidence;
video export problems and lints (purpose, `ui_px`) as defects; blueprint part `check` to
`item.check` (`run.py` drops it); before/after pairs in the reply. (3) Scene inspection
and image overlap; the agent's own revision runs re-measure at the same coordinates.

**Guards.** A contract per producer (record shape), a behavioral test that drives a
defective artifact through the loop and asserts: defect named, correction made on the
pinned head, same evidence re-measured, neighbors unchanged, before/after in the reply,
regression rolled back. Live gate: unseen defective artifacts per plate kind, two models.

## Testing Strategy

Organized per CLAUDE.md: `backend/tests/unit` (pure logic), `backend/tests/contract` (boundary pins),
`backend/tests/behavioral` (full loop), `tests/frontend/...` (jest), plus live gates (app-testing).
Never the full suite; targeted files only.

Contract tests (CT):
- **CT-1 board events**: `board:object_upserted` etc. carry {project_id, object, version} with the
  BoardObject/BoardVersion fields above; the frontend store accepts exactly that shape.
- **CT-2 artifact -> object**: every artifact kind in artifact_policy.ARTIFACT_KINDS and every diff
  maps to one BoardObject kind and a module; an unknown kind maps to the generic card, never dropped.
- **CT-3 tool schemas**: board_*/video_edit/cad_* schemas are provider-agnostic (same rule as
  test_tool_schema_is_provider_agnostic) and every agent write returns the new version number.
- **CT-4 lane**: a turn's answer path never awaits a board write (structural check on the emit sites;
  must FAIL on a version that writes inline — prove it).
- **CT-5 project scope**: the tool allowlist for a turn equals the strand's active project root (+
  iris-main rules); a path in another project is refused.
- **CT-7 preview scope**: the project-preview path serves loopback ONLY for ports of connected
  projects; an unconnected port, a private LAN address and a redirect to either are refused; the
  general /api/browser/proxy still refuses loopback (the guard is unchanged).
- **CT-8 sandbox**: in the hub frame a script's fetch, parent/top access, cookies, storage and
  messages outside the fixed set all fail or are dropped (pages and animations).
- **CT-9 Forge**: the program schema is the tool schema; the 40 mm cube with a 10 mm hole evaluates to
  60,858 mm³ ± 0.5 % (64,000 - pi x 5² x 40; the faceted hole keeps it inside the tolerance) and is watertight; a difference that empties the part fails at its JSON path; face
  names survive a difference ("hole 1"); the same program gives byte-identical STL twice.
- **CT-10 scope gate**: in Personal mode run_command/git/grep/delete pass inside a connected user
  project and are refused for the IRIS repo, the install and data folders, a `..`/symlink escape and a
  `cd` out of the project; Developer mode behavior is unchanged (a regression guard on today's rules).
- **CT-12 plate state survives**: set a video object's `view_state.playhead` = 14.3 s and a CAD
  object's camera; open each in its own window view, then dock it; both read the same values. A
  `board_layout` by the agent on a plate with `held_by` set is refused.
- **CT-14 input ownership** (jest + a DOM driver on the field): a click on a plate body leaves the
  camera unchanged; a 3 px move counts as a click, a 5 px move as a drag (no click fired); wheel over
  an entered CAD plate changes the CAD camera and not the board scale; wheel over a non-entered plate
  zooms the board; Space+drag over a plate pans; a zoom step at 1.0 does not flip the level back and
  forth (hysteresis); an agent `board_layout` move during a held gesture is queued, not applied.
- **CT-15 park and fill keep state**: park a video plate with playhead 14.3 s, unpark it -> 14.3 s;
  fill and unfill a CAD plate -> same camera and selection; a parked plate's links resolve to its Dock
  entry.
- **CT-13 LGPL filters only**: every FFmpeg filter the Reel renderer can emit appears in
  `ffmpeg -filters` of the shipped build, and `ffmpeg -version` shows no `--enable-gpl`.
- **CT-11 facet coverage**: every facet row in "Agent facet matrix" has a registered tool and an eval
  task id; a facet with no tool or no eval fails the test.
- **CT-16 one answer funnel**: a `question:ask` answered from the board emits one `question:answered`;
  the chat card and the Keel entry clear; a second answer gets "already answered"; the same for a
  permission granted from the board.
- **CT-17 one reply**: a comment turn yields one `turn.end`; the chat message and the thread show the
  same reply id and text; the comment appears in the chat as a user message with the object chip.
- **CT-18 no lost input**: a steer sent after `turn.end` becomes the next turn's input; a pending comment
  survives a backend restart.
- **CT-19 save truth and offline queue**: the Keel shows "saved" only after the lane confirms the
  write; with the backend stopped, three user edits queue, survive a reload, and apply in order when the
  backend returns; a conflict becomes a branch version.
- **CT-20 quiet agent**: an agent turn with 12 `board_layout` actions yields one narration line and one
  undo entry; one undo restores all 12; a removed plate restores from "Removed" with its versions.
- **CT-21 element coverage**: every element type the hub renders is in the registry with an address
  form, a map entry and actions or a read-only reason; a component added without an entry fails; every
  user control in REQ-17/18/19 maps to an agent action (parity table check).
- **CT-22 Oracle board consumers stay honest**: `board_target` and `board_place` are declared, start in
  shadow, write rows with the full option list and no reference field in the input; with the Oracle
  down the incumbent's answer is used unchanged; neither acts before its bar record exists.
- **CT-6 comment context**: only open/new comments of the active project enter context, capped, as
  references.

Behavioral tests:
- **B-1** a developer-mode task on project P with a code artifact and a diff: board P gets plan steps in
  BACKLOG -> IN PROGRESS -> LEARNED, the artifact object, the diff object, links to the task; board Q
  unchanged; no phantom card on a failed step (it lands in REVIEW with the reason).
- **B-2** user comment on a line of a code object -> next turn context holds it -> agent replies with
  board_reply and a board_update version -> both visible; undo restores the previous version.
- **B-3** video: trim + join edit list via tool -> new version, source untouched, cancel removes partial.
- **B-4** CAD: cad_generate -> watertight part, STL export bytes valid; an edit that breaks the mesh is
  rolled back and reported.
- **B-5** project switch: allowlist, context block and board change together; offline project refused.
- **B-6** one conversation: comment "send now" on a code line while a turn runs -> steer consumed at the
  next step; the agent asks a question -> answered by voice -> the board and chat both clear; the reply
  shows once in chat and on the thread.

Live gates (each phase): Mode B UI drive in the browser pane (board, comments, modules) and Mode A
evals for the agent-facing tools (`evals/run_evals.py` on tasks that produce artifacts), reply_s not
regressed vs baseline; plus the Mode B UX pass of REQ-21 AC7 (screenshots against concept v2, the UX
budgets above). REQ-12: clean-profile install test.

## Scene plate interaction and review

Open a saved scene in Design. The orbit camera, selection and
inspection lighting belong to the viewer. They must stay out of production renders. Keep the starfield quiet. Cast shadows on authored surfaces only. Avoid decorative discs and platforms behind the model.
Focus frames the selected root. Tour passes close to that root and returns to the
subject framing. All fits the entire scene including the floor. Drag interrupts the flight. Camera can explicitly adopt an orbit pose
for a static shot. Render review remains the check for lighting, deformation and
the exported frame. A successful geometry load alone proves none of those.

Object IDs are shared by layer selection, transform keys, behavior links and comments.
A surface pick adds a child mesh path, zero-based triangle and material slot, world
point and paused time to the part anchor. These indices are local to the inspected
revision. Re-pick after remeshing. Design edits the object, never silently edits a
single triangle. Motion writes the scene's existing vector keys and chain angles.

Agents and the Interact inspector can reuse the same scene JSON. For example,
with scene objects named switch and platform, set the interactions field to

```json
[{"source":"switch","when":"click","target":"platform","property":"position",
  "axis":"y","amount":1.5,"delay":0.1,"seconds":0.8}]
```

Each link adds an eased offset to the current pose in Test. Multiple links can
share a source or target. Use click, start or near (distance in scene units),
position, rotation (degrees) or scale, and x, y or z. Timing is in seconds.
Use existing IDs, nonnegative delay and distance and positive duration. The plate
accepts up to 128 links. Test is local and reversible. Stop restores authored poses.
These links are preview behavior only. Game runtime export, arbitrary logic nodes,
topology editing and full character animation review remain separate capabilities.

### D42 — Cutting, light, cloth, sculpting, water and smoke in our own engine (REQ-37, owner 2026-12-16)

**Where things are.** `backend/workspace/media/scene3d.py` holds the scene program, its checks (`validate`,
`_modelled`) and the page (`_RUNTIME`, three.js r160, rendered in headless Chromium). `scene_tools.py` is the tool
(`_OBJECT_KEYS`, `_framing_advice`, `_floating_advice`); `tool_registry.py` tells the model. A field that is missing
from `_OBJECT_KEYS` or from the tool text does not exist for a model. The studio is
`components/workspace/field/SceneLens.tsx`.

**The rule that shapes all of it: `window.render(t)` draws any time alone.** Films ask for frames in order, stills and
previews do not. So a simulation never runs inside `render`. It is BAKED: a fixed step from time 0, a fixed seed, the
result kept for the scene revision (positions per step, or a small volume per step), and `render(t)` reads between two
steps. The bake is bounded in points, steps and bytes, and its key is the revision plus the simulated part.

| Gap | Shape of the solution | Try first | Watch for |
|---|---|---|---|
| Cutting | `cut: [{by: id, op: subtract, join or intersect}]` on an object; the cutter is not drawn | Two ways, measured on the same arch, window and bitten apple: (a) exact cutting of meshes, (b) the distance field and surface nets that `blob` already uses | (a) needs closed meshes; (b) rounds hard edges. Keep picture coordinates and the colour fade |
| Light | `quality: final` on `scene_render` for a still | A path tracer on the GPU page; films gain at once, because their places are stills | Noise at low sample counts, time on software rendering, glass in front of glass. Same tone and exposure as the fast renderer, or a scene changes when it is finished |
| Cloth | `cloth: {pins, wind, stiffness}` on a plane or an extrude | Points and springs solved by position, baked; contact against boxes, balls and the distance field of a blob | Passing through thin bodies; `bulge` stays the cheap answer for a still sail |
| Sculpting | `strokes: [{at, normal, radius, strength, mode, mirror}]` kept in the program | The same stroke function for the user's brush and the agent; strokes applied after the base shape | The base shape changes under the strokes: store them against the surface, re-land them as `stick` does. Undo is one stroke |
| Water | `water: {size, waves, level}`; `floats: true` on a body | Sum of waves for a sea (no bake needed), a baked height field for ripples; splashes as short-lived drops | A height field has no overhanging waves: say so, do not pretend |
| Smoke, fire | `smoke: {from, amount, rise, drift, color}`, `flame: {size}` | A small baked volume drawn by marching through it; soft sprites as the cheap level | Order against glass and water; light from the scene, not a flat grey |

**Order and reason.** Cutting first: openings, windows and doors are in almost every place a film visits, and cameras
dive through them. Light second: every still and every film place gains without a new idea from the model. Cloth third
(flags, curtains, clothes). Then sculpting, which is interface work and belongs to the interface agent for its panel.
Water and smoke last: today's drawn light and sprites cover many of their uses.

**Libraries.** Only three.js is installed. Known candidates to compare are three-bvh-csg and manifold for cutting, and
three-gpu-pathtracer (with three-mesh-bvh) for light. Check licence, size and fit with r160 when the work starts, and
ask the owner before any install. Cloth, strokes, waves and smoke can be our own code of a few hundred lines each.

**Guards.** For each gap: a picture or number test that fails on the old engine; the same frame twice and out of order
is identical; a bake over its bound is refused with the cure; the tool text names the field
(`test_the_tool_text_names_every_shape_the_engine_has` is the pattern); a live run with DeepSeek and one with the
local model, looked at.

