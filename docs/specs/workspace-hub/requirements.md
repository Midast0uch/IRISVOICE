# Requirements: Workspace Hub — the project whiteboard

Status: Spec (2026-12-06); readiness review 2026-12-07 (UX fixes below); Wave 0 in progress. Source: owner request 2026-12-06 ("it was supposed to be a
whiteboard where you can track work and view artifacts of every kind ... missing port connection of
other projects ... modular and modded to do everything from video editing, CAD editing and generation
... the user should be able to make comments or edit things in the workspace hub and agent see them
... maybe add https://github.com/wrong-nebula/forma ... the source code we need, not the MCP server").
Handoff pin: see `tasks.md` header. Code map traced 2026-12-06 (cited below as file:line).

## Decisions Locked

Owner decisions. Do not re-litigate; propose changes in a new decision instead.

- **D1 One board per project.** The hub is a whiteboard (a free canvas with pan and zoom) that holds
  every kind of work object for ONE project: tasks, artifacts, diffs, files, notes, comments, and
  module objects (video, 3D/CAD, ...). Switching project switches the board.
- **D2 Every artifact kind lands on the board.** What the agent makes appears on the board of the
  project it works in, without a drag. The drag and "To dashboard" stay as manual routes.
- **D3 The user's comments and edits reach the agent.** A comment or an edit on a board object is
  something the agent can see and answer, the same way it sees a chat message.
- **D4 Modular.** Viewers and editors are modules. Video editing and CAD editing/generation are
  modules, not special cases in the hub.
- **D5 Our own CAD engine (owner, 2026-12-06; replaces "use forma's source").** IRIS Forge: our own
  operation layer on the Manifold kernel, built with forma's IDEAS (script as source of truth, checks
  after every operation with rollback, semantic face names) and no forma code (forma is GPL-3.0).
- **D6 The spec ends with a beta build.** The last task produces a fresh Windows installer (Tauri
  NSIS .exe) that someone else can download and install: none of the owner's settings, keys,
  conversations or memory inside; the app is ready for beta testing at that point.
- **D7 "Port connection" (owner, 2026-12-06).** The ports of other projects that IRIS works on — their
  backend, frontend and so on — show on the hub with the connections between them (frontend -> backend
  -> database), and HTML files and those ports open with their real content in the app's own browser
  (the in-app Browser surface), not an outside browser.
- **D8 Animations (owner, 2026-12-06).** The agent makes SVG + JavaScript animations on the board and
  they export to video (REQ-13).
- **D9 FFmpeg is the one media tool (owner, 2026-12-06).** Video editing and animation export use
  FFmpeg only; playback uses the webview's own video element.
- **D10 Both modes (owner, 2026-12-06).** Personal mode uses the whiteboard too and can create and run
  new coding projects (REQ-14). Developer mode adds only the right to change IRIS itself.
- **D11 Video editing is on the whiteboard.** A video object opens its editor on the board itself
  (REQ-8); trimmed and joined results are new video objects beside the source.
- **D12 The agent uses every facet of the board** through tools, each proven by an eval (REQ-15).
- **D13 Its own style; UX first (owner, 2026-12-06).** The whiteboard must not look like Figma or any
  design tool. It uses the IRIS theme (ink, hairlines, the Xur, the spine, the edge light) and its UX is
  a first-class requirement with its own design gate (REQ-16).
- **D14 Professional tools, not bare bones (owner, 2026-12-06).** Between CAD and video editing, every
  professional tool listed in REQ-8 AC5 and REQ-9 AC11 is available to the user AND to the agent as tool
  operations. For CAD this moves an exact-geometry (B-rep) kernel, fillets on any edge and STEP into
  scope (REQ-9), and replaces the earlier "mesh only in v1" limit.
- **D15 Plates you and IRIS both hold (owner, 2026-12-06, concept v2).** Every plate can be folded,
  dragged, resized and opened in its own window by the user and by the agent, and a plate keeps its full
  state through all of these (REQ-17). Concept: docs/Design/workspace-hub-2026-12-06/
  iris-workspace-field-v2.html with BRAINSTORM-v2.md.
- **D16 Concept v2 APPROVED (owner, 2026-12-06) — the design gate (REQ-16 AC10, T3.0) is passed.**
  The reference for the look and the plate behaviour is docs/Design/workspace-hub-2026-12-06/iris-workspace-field-v2.html
  (with BRAINSTORM-v2.md beside it). Build to it. Where this spec differs from the concept, THE SPEC
  WINS; the known differences are:
  - the left rail is the Keel (REQ-18), not the concept's "plan · recipe box" list; "recipe box" is
    only the demo project's name and is not a product term;
  - a single click on a plate only selects it; in the concept a click also flew the camera (REQ-19);
  - the wheel over an entered plate goes to the plate, not the board (REQ-19);
  - folded plates can park in the Keel's Dock and any plate can fill the hub (REQ-17 AC10-AC11);
  - the concept's "own window" is a floating panel in the page; the product uses a real Tauri
    WebviewWindow (REQ-17 AC4).
- **D17 The rail is the Keel (owner, 2026-12-06).** The left column is not a plan list. It is the
  Keel: the fixed backbone of the board that holds the plan, a dock for folded plates, saved views,
  what waits for the user, live ports and jobs, and the filters of the field (REQ-18).
- **D18 Navigation without conflicts (owner, 2026-12-06).** Zoom, pan and clicks on plates must never
  fight each other. One gesture has one owner, and a click never moves the camera (REQ-19).
- **D19 Canvas library: xyflow (owner, 2026-12-07; resolves OQ-2).** `@xyflow/react` (MIT) draws the
  board; a free-draw layer may follow later. It is kept only if the 500-object measure (C5) passes.
- **D20 Comments wait, with "send now"; one conversation on every surface (owner, 2026-12-07; resolves
  OQ-4).** A board comment waits for the next turn of its project and shows as pending; "send now"
  delivers it at once. The owner added: the chat view and every way the agent and the user talk must work
  with the board without friction. The board is one more surface of the SAME conversation, never a
  second channel with its own rules (REQ-20).
- **D22 UX is a primary goal, equal to function (owner, 2026-12-07).** "Exceptional UX is a primary
  goal along with the functionality." A wave whose function passes but whose UX checks (REQ-21) fail is
  not done. The readiness review of 2026-12-07 added REQ-21 and the UX criteria marked "(UX review)".
- **D23 Build to the concept; the old hub gets no polish (owner, 2026-12-07).** "There's a new concept
  for design for the whiteboard, so a lot of the old code of the workspace doesn't really matter."
  The board is built from concept v2 (D16). The old hub (kanban sections and cards, archive dock,
  floating panels, Views lane, tab bar, focus presets, the zundo undo) gets no fixes; each old part is
  deleted in the commit where its new part replaces it. REQ-1 is met by the NEW board (see REQ-1 note).
- **D24 The agent understands and acts on EVERY element of the board; the Oracle helps (owner,
  2026-12-07).** "The agent should be able to interact and understand all elements and components with
  the whiteboard." Every element the user can see or use - plates and the parts inside them, regions and
  frames, links, comment apertures, the Keel and each of its sections, the minimap, the camera, the
  selection, the input state, own windows, the save state - has a stable address, a place in the
  agent's board map, and an agent action (or is marked read-only on purpose). The Oracle (d1, which
  reads screenshots for its own choices) takes the board's PICK jobs where it earns them (REQ-22).
- **D25 (PROPOSED 2026-12-07, owner may veto) The field runs on our own small engine, not xyflow.**
  REQ-19/D18 give every pointer, wheel and key to ONE router (input.ts). With xyflow, its pan, zoom,
  node drag, selection and click handling all had to be switched off, leaving only a transform
  container - which the approved concept already implements in about 20 lines. The field
  (components/workspace/field/) therefore has its own camera (camera.ts), visible-only rendering
  (C5) and canvas trails, as in concept v2. `@xyflow/react` stays installed but unused until the
  owner decides; removing it is one `npm uninstall`.
- **D26 (owner, 2026-12-07) The completion measure: IRIS makes a product promo video of the
  whiteboard.** "A good measurement of completion for the spec is have the agent in iris create a
  product feature promo video for the whiteboard workspace. Anything that is missing or doesn't allow
  the agent to plan, design and construct the video to export and give to the user will be a good
  indicator of what's missing. This shouldn't be dependent on the intelligence of the model." The
  agent works from ONE short prompt (plus a music file the owner supplies) and builds what it needs
  itself: "I want the agent to create the demo from a prompt with a plate and its tools, not an already
  orchestrated workflow." So the tools are small composable steps (no one-call producer, no prepared
  demo board, no fixed storyboard); the video is a PLATE whose edit program the agent writes; and
  the tools must cover a professional tech video in ANY style: camera moves, zooms, transitions,
  overlays, motion graphics, text animation, color, sound, music on the beat. Measured by A/B
  (owner): run A = the prompt alone; run B = the prompt plus a hint; each place B beats A is a gap to
  close in the tools or their descriptions, never in a hidden script.
- **D27 (2026-12-07) The board stage: the agent films and sees the REAL board.** The hub has a stage
  page (app/workspace/stage) that IRIS opens in its own headless Chromium on 127.0.0.1 and drives
  through `window.__irisStage` - the same moves a person makes (fly, zoom, step inside, fill, open a
  thread, a demo pointer and clicks, camera pace). The CDP screencast gives real paint timing; FFmpeg
  makes the clip. `board_view` uses the same stage. Chromium is already installed for IRIS's
  browser tools, so this adds no runtime. Future (owner): the agent also uses the browser and
  Phonon to find, listen to and extract audio, or makes it, on its own plate.
- **D28 (owner, 2026-12-07) Depth on every plate, element by element.** "Effects and other tools
  should be able to affect individual elements, clips, images etc ... I hope you are expanding this
  level of depth and detail to other plate types - images, artifacts, CAD editing and generation, a
  blender plate for 3D images and scenes ... there are several layers of depth for all these things
  that must be built in and available to the agent." Every plate is an editor the agent drives at
  the depth of a professional tool, and every visual element is its own addressable layer with
  its own time, transform, effects and blend - never baked into another element. Each plate type
  gets a completion gate like the promo gate (D26): one prompt, IRIS alone, A/B against a hint.
- **D29 (owner, 2026-12-07) Craft lenses that spark the agent, and lineage for reuse.** "These have
  to empower the agent's creativity for each medium ... I don't want a deterministic instructional
  manual but playbooks for plates and the workboard ... so a lightbulb goes off for the agent."
  Each medium has a craft notebook (lib/workspace/craft/<medium>.md, editable by the owner):
  grammar, levers (which tools make which effect), named lenses (styles: how they feel, which
  levers make the feeling, where they branch - seeds to blend, invert or leave) and a critique.
  The agent reads them on demand (craft_guide, bounded). Seeds are written once, general, not
  tuned by runs. References: the agent may study a video in the browser without saving it, and
  may download YouTube files for study without asking. Every export carries LINEAGE (turn,
  program version, lenses read, look) and the user's VERDICT (board_verdict, outside evidence,
  never a version) - the substrate node chains (wormhole-aperture Stage C) will extract from;
  full chain extraction stays in that spec's order. Next: a critic per medium (video_review),
  media_reference style profiles, the audio plate effect chain, CAD and the 3D engine.
- **D30 Composition state is derived, shared and nonlinear (owner, 2026-12-09).** The agent and the
  user need one current view of how the parts fit: board revision, plate versions, resolved timing,
  media lineage, open comments and the current chat intent. This is a READ-ONLY projection of the
  board and the media programs, never a second store. It is NOT a Caducean phase domain: the existing
  `execution.der_nodes` domain decides when independent nodes start; the board service owns writes;
  fold-back reads the latest composition. Continuity and coherence come from shared time, shared space
  and whole-piece feedback, never from a required editing style (REQ-26).
- **D21 Dependency list approved (owner, 2026-12-07; C7).** `@xyflow/react`, `manifold3d`,
  `cadquery-ocp`, an LGPL FFmpeg build. Each is installed only after its license is verified and its
  installed size measured; an item that fails is removed and reported. Nothing else without a new
  approval. The owner asked about other operating systems: see design.md C10 (Linux is a carried roadmap
  domain; Tauri targets msi, deb, appimage).

## Introduction

The hub today is a set of parts with no writers. Sections, cards, archive and pop-outs exist in the
store but nothing creates them; undo/redo call a handle that does not exist; snapshots live only in
memory; agent task events reach the board only while the hub is open; agent artifacts never reach it.
IRIS also has a project list that does not route the agent. This spec turns the hub into the place
where a project's work is tracked, seen, discussed with the agent and edited — for any kind of
artifact, through modules.

### Success criteria
- A fresh task on project P, in Personal or Developer mode, puts its plan, its live status and every artifact it
  produced on P's board, with no user action; a reload shows the same board.
- A user comment on a board object appears in the agent's next turn context for that project and the
  agent's reply attaches to the same object (measured: comment -> visible to agent within one turn).
- One conversation on every surface: a comment turn shows in the project's chat, a question the agent
  asks can be answered from the chat, the board or by voice, and answering it once clears it everywhere.
- Switching the active project changes the agent's working root, its file allowlist and the board.
- A video can be trimmed and a 3D part generated and edited from the board, by the user and by the
  agent, each producing a new versioned board object.
- `build_share.py` produces an installer that, on a clean Windows user profile, starts with default
  settings, an empty memory store, no keys and no owner paths.

## Requirements

### REQ-1: The hub's existing parts work
**User Story:** As the owner I want the buttons the hub already shows to do what they say, so that I
can trust the board before it grows.

**Verified:** undo/redo call `getState().temporal` (components/workspace/DeveloperWorkspace.tsx:208,
:353-354); zundo exposes `temporal` on the store API, not the state (node_modules/zundo/dist/index.js
:63-66). `addSection`/`addCard`/`setProcessing` have no caller outside stores/workspaceStore.ts (grep
2026-12-06). Snapshots are not persisted (stores/workspaceStore.ts:410-441). Task events are heard
only while the hub is mounted (hooks/useAgentTaskEvents.ts:126-140). Views are not persisted
(stores/workspaceStore.ts:128-129). `useFileWatcher` only logs (DeveloperWorkspace.tsx:241-257).
Dead: TerminalSection (DeveloperWorkspace.tsx:25-124), WorkspaceToolbar.tsx, backend/config/
workspace_manager.py.

**D23 note (2026-12-07):** these criteria are now met by the NEW board, not by fixing the old hub:
AC1 by the board-service operation history (REQ-21 AC6), AC2/AC4 by board_service storage (REQ-10),
AC3 by the always-mounted boardSync (design "Components"), AC5 by deleting each old part when its new
part replaces it.

**Acceptance Criteria:**
- AC1: WHEN the user presses Undo or Redo THEN THE SYSTEM SHALL revert or reapply the last board
  change, and the buttons SHALL be enabled exactly when a step exists.
- AC2: WHEN the user saves a snapshot THEN THE SYSTEM SHALL persist it with the board, and Restore
  SHALL work after a reload.
- AC3: THE SYSTEM SHALL record agent task events for the board whether or not the hub is open.
- AC4: THE SYSTEM SHALL persist board views and objects across a reload.
- AC5: THE SYSTEM SHALL remove each control that has no behavior behind it, or give it one; no
  control SHALL render that never changes state (dead code removed, not hidden).

**Edge Cases:** undo past the first change (disabled); snapshot of an empty board; a task event for a
board of a project not loaded (stored, shown on open); a corrupted saved board (load fails loud,
keeps the file, starts empty).

### REQ-2: The board is a whiteboard
**User Story:** As a user I want a free canvas where I arrange, group and connect my work, so that I
can see a project at a glance instead of in fixed columns.

**Verified:** NEW. Today: fixed kanban column + Views lane (DeveloperWorkspace.tsx:389-407). No canvas
library installed (package.json: @dnd-kit, framer-motion, zustand, zundo, three; no xyflow, tldraw,
excalidraw).

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL show the board as a canvas with pan, zoom, fit-to-content and a minimap.
- AC2: THE SYSTEM SHALL let the user place, move, resize, group (frames) and connect (arrows) board
  objects, and add a free note anywhere.
- AC3: THE SYSTEM SHALL show the agent's task tracking as the work spine in the Keel's Plan section
  (REQ-16 AC3, REQ-18 AC2) with
  the four states of AgentKanbanBoard.tsx:28-33 (backlog, in progress, review, learned), backlog fed by
  the plan (REQ-4).
- AC4: WHILE an object is selected THE SYSTEM SHALL show its actions (open, comment, edit with its
  module, version history, remove). Remove is soft (UX review): the object goes to a "Removed" list in
  the Keel's Views section, restorable with its versions and comments, and Undo brings it back at once.
- AC6 (UX review): THE SYSTEM SHALL create objects from what the user brings: files dropped from the OS
  (Tauri drag-drop) or pasted (Ctrl+V: files, images, text, URLs) land at the pointer as objects of the
  detected kind (a URL becomes a page object through the in-app browser path, C9); an unknown file
  becomes a file object, never an error.
- AC5: THE SYSTEM SHALL stay responsive (60 fps pan) with 500 objects on one board; object bodies
  outside the view SHALL render as lightweight placeholders. Measured budgets (UX review): the hub shows
  the last view and is interactive within 500 ms of opening (warm, 200 objects); a dragged plate follows
  the pointer in the same frame; an agent object appears on the board within 1 s of its event.

**Edge Cases:** an object whose module is missing (generic card with the raw data and a "module not
installed" note); 0 objects (a short how-to on the empty canvas); a very large artifact (preview
truncated, full body opened on demand).

### REQ-3: Every artifact kind reaches the board
**User Story:** As a user I want everything the agent makes to appear on the project's board, so that
nothing lives only in a scrolled-away chat.

**Verified:** the backend emits `document:render` (backend/agent/event_bus.py:97, turn_protocol.py:
510); the frontend forwards it to `iris:document_render` (hooks/useIRISWebSocket.ts:1993-1997); only
chat-view listens (components/chat-view.tsx:1535). Kinds: backend/agent/artifact_policy.py:327
(document, code, data, diagram, page, image); frontend formats components/chat/lens/artifactMeta.ts:
15-23; diff shape lib/diffs/api.ts:5-26; drag MIME lib/lens/dragPayload.ts:10.

**Acceptance Criteria:**
- AC1: WHEN the agent produces an artifact or a diff in a task THEN THE SYSTEM SHALL add a board
  object for it on that task's project board, linked to the task and the strand.
- AC2: THE SYSTEM SHALL support at least these kinds: document, code, data, diagram, page, image,
  diff, file, video, audio, animation (SVG/JS), 3D model (GLB/STL/OBJ/3MF), CAD program (Forge), PDF.
- AC3: WHEN the same artifact is updated THEN THE SYSTEM SHALL add a version to the existing object,
  never a duplicate object.
- AC4: THE SYSTEM SHALL keep the manual routes (drag, "To dashboard") and they SHALL produce the same
  object shape as AC1.
- AC5: IF an HTML page artifact is shown THEN THE SYSTEM SHALL render it in a sandboxed frame with no
  access to the app, the API or the user's keys.

**Edge Cases:** an artifact in a chat with no project (goes to the "Personal" board); a binary over
the size budget (stored by reference to its file, not inline); an artifact deleted from disk (object
marked missing, history kept).

### REQ-4: Work is tracked on the board
**User Story:** As the owner I want to see what is planned, running, waiting for review and learned,
so that I can steer the agent's work.

**Verified:** AgentKanbanBoard.tsx:18-19 (BACKLOG never filled), :35-38 (status map); task events
mapped at hooks/useIRISWebSocket.ts:1961-1980; only start/done/fail change status
(useAgentTaskEvents.ts:51-62).

**Acceptance Criteria:**
- AC1: WHEN a DER plan is made THEN THE SYSTEM SHALL put its steps in BACKLOG as task objects that
  move through IN PROGRESS, REVIEW and LEARNED as the steps run.
- AC2: THE SYSTEM SHALL let the user add a task by hand, and the agent SHALL see hand-made tasks as
  requests (REQ-5).
- AC3: WHEN a step fails THEN THE SYSTEM SHALL show it in REVIEW with the failure reason; the board
  SHALL never show a success the ledger does not hold (no phantom card).
- AC4: THE SYSTEM SHALL link each task object to its artifacts and diffs (connectors) and to its
  strand (open thread).

**Edge Cases:** a plan replaced mid-run (old steps marked superseded, not deleted); 50+ tasks (older
LEARNED tasks fold into a summary object; cap stays MAX_AGENT_TASKS per live frame).

### REQ-5: The user's comments and edits reach the agent
**User Story:** As a user I want to comment on or edit anything on the board and have the agent see
it, so that the board is a conversation surface, not a display.

**Verified:** NEW for the hub: views have only a close button (components/workspace/ViewsLane.tsx:
86-93). The only correction path today is memory (backend/memory/corrections.py, POST
/api/memory/correct; backend/api/memory.py:14-16).

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL let the user attach a comment to a board object or to a region/line/frame/
  timecode/part inside it (the anchor depends on the module).
- AC2: WHEN the user comments THEN THE SYSTEM SHALL deliver it to the agent as a turn input for the
  object's project, with the object reference and the anchor, and the agent's reply SHALL attach to
  the same comment thread.
- AC3: WHEN the user edits an object with its module THEN THE SYSTEM SHALL save a new version and the
  agent SHALL see the edit as a diff against the version it made.
- AC4: THE SYSTEM SHALL give the agent tools to read the board, read and answer comments, and add or
  update objects on the active project's board; every agent change SHALL be a new version the user
  can undo.
- AC5: THE SYSTEM SHALL bring an open comment into the agent's context only when it belongs to the
  active project and is unresolved or new since the agent's last turn (relevance, not a dump).

**Edge Cases:** a comment while the agent is mid-turn (queued for the next turn, shown as pending);
a comment on a deleted object (kept with the history); a user edit and an agent edit on the same
version (the second becomes a branch version, never a silent overwrite).

### REQ-6: Other projects connect to IRIS
**User Story:** As the owner I want to connect other projects (folders and repos) to IRIS and switch
between them, so that the agent and the board work on the project I choose.

**Verified:** /api/projects list/add/active exist (backend/main.py:2110-2190); "active" only writes
config and does not move anything (:2143-2146); `active_project_id` is read but never assigned
(backend/agent/kernel/surface.py:2025); the tool allowlist already includes every configured project
path (backend/agent/tool_bridge.py:4171-4190); developer mode uses a worktree (backend/dev_worktree.py,
kernel/context.py:713-727). .mcm/GOALS.md:75 asks the hub to list running dev servers. The in-app
browser fetches through /api/browser/proxy (backend/api/browser_surface.py:259) and its egress guard
refuses loopback, private and link-local addresses (backend/proxy/egress_guard.py header), so a
project's localhost port cannot be shown there today.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL let the user connect a project by folder path or git URL (clone) and give it
  a name; it SHALL appear in the hub's project switcher and in the composer's project bar.
- AC2: WHEN the user switches the active project THEN THE SYSTEM SHALL set the agent's working root
  and file allowlist to that project for new turns, load its board, and show the project in the turn
  context.
- AC3: THE SYSTEM SHALL show the ports of each connected project (backend, frontend, database,
  others: detected listeners and the project's run commands) with start, stop and logs, and SHALL draw
  the connections between them on the board (for example frontend :3000 -> api :8000 -> db :5432, read
  from the project's config/env files and confirmed by live requests where possible).
- AC3b: WHEN the user opens a project port or an HTML file of a project THEN THE SYSTEM SHALL show its
  real content in the app's in-app browser (a board object or the Browser surface), sandboxed, with no
  credentials or app cookies forwarded.
- AC3c: THE SYSTEM SHALL allow loopback addresses in the in-app browser ONLY for ports that belong to a
  connected project (detected or started by IRIS) and ONLY through a dedicated project-preview path; the
  general proxy's egress guard (backend/proxy/egress_guard.py refuses loopback/private addresses, SSRF
  defense) SHALL stay unchanged.
- AC4: IF a project path is missing or not readable THEN THE SYSTEM SHALL mark the project offline and
  refuse to make it active, with the reason.
- AC5: THE SYSTEM SHALL keep IRIS's own source (iris-main, developer mode worktree) as one project
  among others, with its existing protections.

**Edge Cases:** two IRIS windows on different projects (the project is per strand/turn, not a global
singleton); a project inside another project (the deepest root wins); a port held by another app
(shown as "in use by <process>", never killed by IRIS).

### REQ-7: Modules
**User Story:** As a user and as a module author I want viewers and editors to be modules, so that the
hub can open any kind of work and new kinds can be added without changing the hub.

**Verified:** NEW. SURFACE_IDS is a fixed array (components/dark-glass-dashboard.tsx:116); tools are a
static ToolSpec class (backend/agent/tool_registry.py:45). The set of modules is large from day one
(REQ-3 AC2 kinds + REQ-8 + REQ-9), so a registry is not an abstraction over one.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL describe each module by a manifest: id, version, the object kinds it opens,
  its viewer, its optional editor, its optional agent tools, its optional backend part (a sidecar
  process with a declared command), and the permissions it needs.
- AC2: THE SYSTEM SHALL ship built-in modules for: markdown/text, code (with syntax), diff, data
  table/JSON, diagram, HTML page (sandboxed), image, PDF, audio, video (REQ-8), 3D/CAD (REQ-9),
  animation (REQ-13), and terminal/dev server (REQ-6 AC3).
- AC3: WHERE a module declares agent tools THE SYSTEM SHALL register them only while the module is
  enabled, and they SHALL pass the same permission and approval rules as built-in tools.
- AC4: IF a module fails to load or crashes THEN THE SYSTEM SHALL show the object in the generic card
  and keep the hub running.
- AC5: WHERE a module has a backend part THE SYSTEM SHALL run it as a separate process with a bounded
  lifetime, stopped when unused, and never inside the answer path.

**Edge Cases:** two modules claim one kind (the user picks a default per kind); a module removed with
objects on boards (generic card, data kept); a module's sidecar missing its binary (module disabled
with the reason).

### REQ-8: Video editing on the whiteboard
**User Story:** As a user I want to view, cut and join video clips on the board, and ask the agent to
do it, so that video work happens where the project lives.

**Verified:** NEW.

**Acceptance Criteria:**
- AC0: THE SYSTEM SHALL open the video editor in place on the whiteboard (the object expands into an
  editor panel on the canvas; no separate app or window), and every edit result SHALL appear as a new
  video object linked to its source.
- AC1: THE SYSTEM SHALL play video objects with a timeline, frame step and timecode comments.
- AC2: THE SYSTEM SHALL support trim, split, join, mute/replace audio, and export (MP4/WebM), each
  edit saved as a new version with an edit list (non-destructive; the source file is never changed).
- AC3: THE SYSTEM SHALL give the agent the same operations as tools taking the same edit list.
- AC4: THE SYSTEM SHALL run the media work in a separate process (FFmpeg) with progress and cancel.
- AC5 (D14): THE SYSTEM SHALL offer these professional tools, each as a user control AND as an agent
  tool operation on the same edit program (IRIS Reel, design.md):
  - timeline: multi-track video, audio and title tracks; track lock, mute, solo; markers; snapping;
  - edits: blade (split), ripple delete, ripple / roll / slip / slide trims, insert and overwrite,
    lift and extract, gaps;
  - transitions: video cross-fades and wipes (FFmpeg `xfade` family), audio cross-fade (`acrossfade`);
  - keyframes: on position, scale, rotation, opacity, crop and every numeric effect value, with linear
    and eased curves;
  - color: exposure, contrast, saturation, white balance, lift/gamma/gain wheels, curves, 3D LUT import
    (.cube, `lut3d`);
  - speed: constant speed, reverse, freeze frame, speed ramps; audio keeps its pitch (`atempo`);
  - compositing: picture-in-picture, blend modes, masks (rectangle, ellipse, polygon), chroma key
    (`chromakey`/`colorkey`);
  - repair: stabilization (`deshake`), video denoise (`nlmeans`), audio denoise (`afftdn`);
  - text: titles and lower thirds (rendered by the animation runner, REQ-13, so fonts and motion match
    the board), captions from IRIS speech-to-text with an editor, export as SRT/VTT or burned in;
  - sound: loudness normalisation to a target (`loudnorm`, EBU R128), ducking under speech
    (`sidechaincompress`), gain and fades per clip, per-track meters;
  - scopes: waveform, vectorscope, histogram (FFmpeg `waveform`/`vectorscope`/`histogram` on the proxy);
  - media: proxy files for smooth playback, relink missing media, export presets (web 1080p, vertical
    9:16, square, ProRes-like intermediate where the LGPL build allows, audio only, GIF).
- AC6: THE SYSTEM SHALL use only FFmpeg filters present in the shipped LGPL build; IF a filter needs a
  GPL build (for example `vidstab`, `hqdn3d`) THEN THE SYSTEM SHALL use the LGPL alternative named in
  AC5 and SHALL NOT ship the GPL one (guard CT-13).
- AC7: THE SYSTEM SHALL render the edit program to a preview at proxy size for scrubbing and to full size
  only on export, both as background jobs with progress and cancel.

**Edge Cases:** a codec the viewer cannot play (transcode a preview proxy); a long export (progress
on the object, cancel removes the partial file); FFmpeg not found (module disabled, reason shown).

### REQ-9: CAD and 3D module (IRIS Forge, our own engine)
**User Story:** As a user I want to generate and edit 3D parts on the board — by hand and by asking the
agent — and export them for printing or CAD, so that design work is part of a project.

**Verified:** NEW. three ^0.160.0 is installed (used by lib/memory/scene). Owner decision D5
(2026-12-06): our own engine, no forma code. Design ideas taken from forma (wrong-nebula/forma 0.4.5,
GPL-3.0-or-later, read 2026-12-06) — ideas only: a script is the source of truth; mesh checks after
every operation with rollback; semantic face names (top, bottom, side, hole). Shape kernel: Manifold
(elalish/manifold, Apache-2.0 per its repo — re-verify the license file before Wave 5), Python package
`manifold3d`. IRIS: src-tauri/Cargo.toml MIT, package.json ISC.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL store a CAD object as its Forge program — a JSON operation tree (the editable
  source, schema-checked) — plus its last evaluation (checks, parts, warnings) and a GLB preview.
- AC2: THE SYSTEM SHALL evaluate a Forge program in ONE place, the backend engine
  (`backend/workspace/forge/`), for the user and for the agent, so both see identical results.
- AC3: THE SYSTEM SHALL support in v1: primitives (box, cylinder, cone, sphere, polygon extrude,
  revolve, text outline extrude), booleans (union, difference, intersection), transforms (translate,
  rotate, scale, mirror), patterns (linear, polar), hull, split by plane, and named parts; units mm by
  default.
- AC4: WHEN a program is evaluated THEN THE SYSTEM SHALL check every operation's result (solid and
  manifold, volume > 0, components, genus, bounding box) and, IF a check fails, SHALL stop at that
  operation, keep the previous version current, and report the operation's path in the tree (the
  "line number" of a JSON program).
- AC5: THE SYSTEM SHALL keep semantic face names through booleans (faces keep the name of the
  primitive face they came from; faces from a subtracted body are named "hole"/"cut"), so a user
  comment or an agent edit can point at "top of base" or "hole 2".
- AC6: THE SYSTEM SHALL show the part in a 3D viewer (orbit, section plane, measure) with the program in
  an editor (tree view + JSON), and WHEN the program changes THEN THE SYSTEM SHALL re-evaluate and show
  the checks and any error at its operation.
- AC7: THE SYSTEM SHALL give the agent tools `cad_generate` (write a program from a request; the program
  schema is the tool schema, so the model writes valid JSON), `cad_edit` (a JSON patch on the program),
  `cad_inspect` (checks, faces, measures) and `cad_export`; a failed check SHALL be reported to the
  agent, never saved as the current version.
- AC8: THE SYSTEM SHALL export STL, 3MF, GLB, OBJ, SVG (section or projection drawing) and PNG render.
- AC9: THE SYSTEM SHALL cache evaluated sub-trees by content hash (bounded by size) so an edit
  re-evaluates only the changed branch.
- AC10: THE SYSTEM SHALL NOT include any forma source, binary or WASM.
- AC11 (D14): THE SYSTEM SHALL offer these professional tools, each as a user control AND as an agent
  tool operation on the same Forge program:
  - parametric feature tree with a rollback bar, suppress, reorder, and variables/equations (`$width`);
  - 2D sketches on any plane or face: line, arc, circle, spline, slot, polygon, offset, trim, extend,
    fillet/chamfer in sketch; constraints (coincident, horizontal, vertical, parallel, perpendicular,
    tangent, equal, symmetric, midpoint, fix) and dimensions (distance, angle, radius); the solver
    shows degrees of freedom left (fully defined / under / over);
  - solid features: extrude (blind, through all, up to face, symmetric, with draft), cut, revolve,
    sweep along a path, loft between profiles, fillet and chamfer on any edge, shell, draft, rib, hole
    wizard (simple, counterbore, countersink, tapped with thread data), linear / polar / curve patterns,
    mirror, split, combine, thicken;
  - reference geometry: planes, axes, points;
  - assemblies: parts placed with mates (fixed, coincident, concentric, distance, angle, slider,
    revolute), degrees of freedom shown, interference check, exploded view;
  - inspection: measure (distance, angle, radius, area), mass properties (volume, mass from material,
    centre of mass), section view, draft analysis, wall thickness, print checks (overhang, min wall,
    watertight);
  - drawings: 2D views (front, top, side, iso, section, detail) with dimensions and a title block, export
    SVG, DXF and PDF;
  - exchange: import STEP, IGES, STL, 3MF, OBJ; export STEP, IGES, STL, 3MF, OBJ, GLB, DXF.
- AC12: THE SYSTEM SHALL evaluate the feature tree on an exact-geometry kernel (B-rep) so that fillets,
  chamfers, shells, drafts and STEP export are exact, and SHALL keep the mesh kernel (Manifold) for mesh
  objects: imported STL/3MF/OBJ, mesh repair, and print checks.
- AC13: THE SYSTEM SHALL solve sketch constraints in the backend engine (one solver for user and agent);
  the editor MAY solve locally while the user drags a point, but the saved result SHALL be the backend's.

**Edge Cases:** a fillet radius too large for the edge (that feature fails with its tree path, the
previous version stays current); an over-constrained sketch (the conflicting constraints are named);
a STEP file with many bodies (each becomes a part in an assembly); a program too large (operation cap
2,000, evaluation time cap 10 s, then stop with the
reason); an imported mesh that is not solid (kept as a mesh object with the check report, usable only
after a repair op or as a reference); a boolean that produces nothing (empty result is a failed check);
very small features below the tolerance (warning, not an error).

### REQ-10: Storage and memory boundary
**User Story:** As the owner I want boards stored safely, per project, outside the repo, and the agent
to learn from comments without the memory store filling with board data.

**Verified:** boards save to `<repo>/data/workspaces/<conversation_id>.json` (backend/main.py:
2210-2254), keyed by conversation, not project; the app store is `data/memory.db` via
resolve_memory_store_path and db.app_write (CLAUDE.md); Immortus chain holds references, never payloads.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL store each board per project under the resolved app data folder (the same
  resolver family as the memory store), never inside a project's source tree.
- AC2: THE SYSTEM SHALL store large binaries (video, meshes) as files by content hash, referenced by
  the board, with a size budget per board and a visible total.
- AC3: THE SYSTEM SHALL write board changes on an ordered lane (backend/utils/durability_queue), never
  inline in a turn's answer path.
- AC4: WHEN the agent reads a comment or a user edit THEN THE SYSTEM SHALL record the transition with a
  reference (object id, version, comment id) in the app memory, never the payload.
- AC5: THE SYSTEM SHALL migrate existing per-conversation boards into the matching project board once,
  keeping the old files until the migration is confirmed.

**Edge Cases:** disk full (the save fails loud, the board stays in memory, the user is told); two
writers (one lane per board); a board file from a newer version (opened read-only).

### REQ-11: Observability
**User Story:** As the tuner I want measured signals for the board, so that I can see whether it is
used and whether it is fast.

**Verified:** NEW.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL log, scoped by project and strand: objects added by source (agent, drag,
  user), comments delivered to the agent and answered, module load time and failures, sidecar runs
  (duration, exit code), board save time and size.
- AC2: THE SYSTEM SHALL expose these counts on the Monitor place.
- AC3: THE SYSTEM SHALL keep a guard that fails if a turn's answer path waits on a board write.

**Edge Cases:** high event volume (aggregated per minute, off the answer path); no project (logged as
"personal").

### REQ-12: Beta installer
**User Story:** As the owner I want a fresh installer to give to testers, so that they install IRIS
with none of my data and test it themselves.

**Verified:** scripts/build/build_share.py (release backend from git-tracked source only, no .env, no
data/, secrets/DB/owner-path scan; llama-server .exe/.dll only; tauri build with
src-tauri/tauri.share.conf.json, per-user NSIS); first start links data to %LOCALAPPDATA%\IRIS\data
(scripts/start-backend.py). The share config bundles ../llama.cpp-upstream (a junction to
D:\IRIS\engines\llama.cpp-b13034).

**Acceptance Criteria:**
- AC1: WHEN all other requirements pass their gates THEN THE SYSTEM SHALL be built with
  `python scripts/build/build_share.py` into one NSIS installer, with its path, size and SHA-256
  reported.
- AC2: THE SYSTEM SHALL pass a clean-profile install test: a new Windows user account (or a clean VM)
  installs without admin rights, starts, shows onboarding, has default settings, an empty memory store,
  no API keys in the keyring, no conversations, no owner paths in any UI or log.
- AC3: THE SYSTEM SHALL fail the build if the release scan finds secrets, databases, owner paths,
  owner benchmark logs or model files that were not meant to ship, inside every bundled resource
  (including the upstream engine folder).
- AC4: THE SYSTEM SHALL include FFmpeg (an LGPL build, see design "Constraints"), the Manifold
  notice (Apache-2.0) and the OpenCascade / cadquery-ocp notices (LGPL-2.1 with exception, Apache-2.0)
  with their license notices and source links, or disable those modules with a clear reason when a binary is not shipped.
- AC5: THE SYSTEM SHALL ship a short tester note (what to try, how to report, where logs are).

**Edge Cases:** the tester has no GPU (local model features fall back to API providers, stated in the
note); the tester's port 8000/8090 is taken (the backend supervisor reports port_busy); a second
install over an old beta (data kept, schema migrated).

### REQ-13: Animation module (SVG + JavaScript, export to video)
**User Story:** As a user I want the agent to make animations from SVG and JavaScript on the board, play
them, comment on a moment, and export them as video, so that motion work joins the project's video work.

**Verified:** NEW. The HTML page sandbox (REQ-3 AC5) already isolates agent code; the video module
(REQ-8) already owns FFmpeg; WebView2 (Tauri on Windows) is Chromium.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL define one animation contract: a module script exporting
  `{ width, height, fps, duration, render(t, root) }`, where `render` draws the frame for time `t` into
  an SVG root or a canvas and depends on `t` only (no timers, no random without a seed, no network).
- AC2: THE SYSTEM SHALL run animations inside a sandboxed frame (scripts allowed, no same-origin, a CSP
  with no network) and SHALL drive them only through messages (`seek(t)`, `play`, `pause`,
  `frame(t) -> image`).
- AC3: THE SYSTEM SHALL play an animation on the board with a scrubber and let the user comment on a
  timecode (REQ-5 anchors).
- AC4: WHEN the user or the agent exports THEN THE SYSTEM SHALL step `t` frame by frame, have the sandbox
  rasterize each frame (SVG serialized to an image and drawn on a canvas, or the canvas itself) and post
  the bytes out, and SHALL encode them with the FFmpeg of REQ-8 into MP4 or WebM; the result SHALL be a
  new video object linked to the animation.
- AC5: THE SYSTEM SHALL give the agent tools `anim_create` / `anim_edit` (write the script against the
  contract) and `anim_export`, and SHALL check a new script by rendering t = 0, mid and end in the
  sandbox before saving it (a throw or a blank frame is a failed check reported to the agent).
- AC6: THE SYSTEM SHALL bound exports (max 4K, max 10 minutes, progress, cancel deletes partial files).

**Edge Cases:** a script that loops forever in `render` (the sandbox frame is killed after a per-frame
time cap and the export fails with the frame number); external fonts or images (must be embedded as data,
no network); a frame size not even (padded for the encoder).

### REQ-14: Both modes use the whiteboard and run coding projects
**User Story:** As a Personal mode user I want the same whiteboard and the power to create and run new
coding projects, so that Developer mode only adds the right to change IRIS itself.

**Verified:** Owner rule: Developer mode = self-modification only (memory "iris-developer-mode-only-
self-modification"). Today Personal mode CAN write files (`_FILE_WRITE_TOOLS`, backend/capabilities.py
:34-45, owner decision 2026-09-24) but CANNOT run commands, use git, search code or delete:
`_PERSONAL = {TTS, VOICE, CHAT}` (:28), `_REPO_TOOLS` git_*/delete_file (:48-64), `_TERMINAL_TOOLS`
run_command (:67-80); grep_files/glob_files are `developer_only=True` (backend/agent/tool_registry.py
:808, :824); 29 REST routes use `_require_dev` (backend/main.py:1493-1505); the board's empty state says
"run a task in developer mode" (components/workspace/AgentKanbanBoard.tsx:121).

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL offer the whole whiteboard (REQ-1..REQ-13) in Personal and Developer mode alike.
- AC2: THE SYSTEM SHALL let the user and the agent create a new coding project in either mode: a folder
  under the user's projects location (never inside the IRIS install or repo), an optional template
  (empty, web app, Python app, static site), `git init`, and a board for it.
- AC3: WHILE the target path is inside a connected USER project THE SYSTEM SHALL allow, in Personal mode,
  the project-scoped tools: run_command (cwd inside the project), git_* on that project's repo,
  grep_files/glob_files inside it, delete_file inside it (to the recycle bin, with approval), dev-server
  start/stop and the port map — with the same approval rules as Developer mode.
- AC4: THE SYSTEM SHALL keep IRIS's own source, install folder, data folder and the user's other folders
  out of reach in Personal mode exactly as today; Developer mode alone may change IRIS (iris-main).
- AC5: THE SYSTEM SHALL decide each gate by SCOPE (which project the path belongs to) plus mode, in ONE
  place (CapabilitySet), and the REST routes a project needs (git status/diff/log for that project, ports,
  previews) SHALL use the same scope check instead of a blanket developer-only 403.
- AC6: IF a command or a path resolves outside the active project (symlink, `..`, absolute path,
  `cd` in a command) THEN THE SYSTEM SHALL refuse it in Personal mode and say why.

**Edge Cases:** a project the user connects that sits inside the IRIS repo (refused in Personal mode);
a command that starts a long server (it becomes a dev-server object with stop and logs, never a turn
that waits forever); the user switches mode mid-task (the next tool call uses the new gate).

### REQ-15: The agent uses the board at every facet
**User Story:** As the owner I want the agent to work on the board as well as I can — read it, add to it,
arrange it, answer on it, edit with every module, run the project and check its own work there — so
that the board is the agent's workspace, not only my view of it.

**Verified:** NEW. The agent today reaches the hub only through task events (hooks/useIRISWebSocket.ts
:1961-1980). Tool calls are made by the loaded tool model; the Brain serves reasoning and vision
(memory "iris-tool-model-does-tool-calls"); every model call goes through InferenceRouter.generate;
the Oracle picks tools in shadow until its bar (CLAUDE.md "THE ORACLE EARNS ITS JOBS").

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL give the agent a tool for every facet in this matrix, and each tool SHALL have
  an eval task that passes on the real app (design.md "Agent facet matrix"):
  see the board (text map + an image for vision), find objects, add/update objects, arrange (move,
  group into frames, connect, auto-layout), track work (tasks and status), comment and answer, take and
  restore snapshots, manage projects (create, connect, switch), run projects (dev servers, ports),
  preview and check a running app in the in-app browser (screenshot of the preview), and drive every
  module (code, diff, page, data, diagram, image, video, animation, CAD).
- AC2: THE SYSTEM SHALL put a short board summary of the turn's project into the turn context only when
  it is relevant (the request names the board, an object, a comment, or the project's work), capped in
  size, as references the agent can open with a tool.
- AC3: THE SYSTEM SHALL describe the board tools so the planner chooses them: each tool's description
  names when to use it, and the plan step for "show/put/arrange on the board" maps to them (the Oracle
  keeps shadow rows for the new tools and its calibration rows stay intact).
- AC4: WHERE a tool's argument is large generated content (a Forge program, an animation script, a page)
  THE SYSTEM SHALL measure whether the tool model writes it correctly in the evals; IF it fails the bar
  THEN the content SHALL be written by the reasoning role through InferenceRouter and the tool model makes
  only the call — decided by measurement, recorded as a standard.
- AC5: THE SYSTEM SHALL let the agent check its own output on the board before it reports success: a CAD
  check report, an animation frame check, a preview screenshot of a running page, a diff that applies.
  IF the check fails THEN the task SHALL go to REVIEW with the reason (no phantom success, CLAUDE.md
  contract tests).
- AC6: THE SYSTEM SHALL keep every agent change on the board undoable by the user and visible as "by
  IRIS" with the turn that made it.
- AC7: THE SYSTEM SHALL keep the tool schemas small enough for the tool model (one object per call, no
  nested free-form blobs except the content argument of AC4) and provider-agnostic (CT-3).

**Edge Cases:** the board is huge (the summary lists frames and counts, the agent pages with
board_find); the hub is closed (the agent still reads and writes through the backend; checks that need a
render report "not verified yet" and run when the hub opens); two agents in two strands on one board
(versions branch, never overwrite).

### REQ-16: Its own look and feel — the IRIS field, not a design-tool clone
**User Story:** As the owner I want the whiteboard to look and feel like IRIS — not like Figma, Miro or
any design tool — with UX that makes the board effortless, so that it reads as the same living system
as the orb, the chat spine and the dashboard.

**Verified:** The IRIS design language is set by the owner-approved concepts in
docs/Design/chatview-2026-10-06/ (README: "Living Spine" rev 3 and the dashboard rev 4): ink
backgrounds (`--iris-ink` #04050c, `--iris-ink-2`, `--iris-ink-3`, css-src/globals.css:778-783,
1017-1019), hairlines (`--iris-hair`), mono labels (`--iris-mono`), the Xur and its particle trail
(three neighbouring brand hues), the edge light with its aperture, the spotlight, rows with a lit
hairline when open, the amber dot for a change (`--iris-run`), the `◉` menu, the Lens. Memory vision:
the orb as an organism ("inside, not around").

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL draw the board as the IRIS "field": an ink canvas with a sparse depth dust that
  moves with zoom (no white page, no square grid, no drop shadows), objects as ink plates with
  hairline edges and mono labels, and the user's brand palette (Customize) as the only accent hues.
- AC2: THE SYSTEM SHALL make the agent visible as the Xur, not as a named arrow cursor: the Xur travels
  across the field to the object it works on, new agent objects are drawn out of its trail, and the
  running task step is the bead the Xur rides (the chat spine's rule).
- AC3: THE SYSTEM SHALL show work as a spine, not as kanban columns: a project's plan is a spine of
  beads (dim = backlog, lit with the Xur = running, amber = review, crystal = learned), and links are
  trails whose light flows in the direction of the dependency; a live port link pulses when it answers.
- AC4: THE SYSTEM SHALL use semantic zoom: far = frames, status lights and counts; middle = plates with
  title, kind and status; near = the full content and its editor in place (video, CAD, animation, code).
- AC5: THE SYSTEM SHALL use the IRIS controls only: the `◉` menu at the pointer (no fixed shape toolbar),
  `/` and typing to command, `@` and `#` as in the composer, and voice ("IRIS, group these and link them
  to the tests").
- AC6: THE SYSTEM SHALL show comments as small light apertures on their anchors (no sticky-note pins)
  that open their thread in the Lens beside the object; a change the user has not seen carries the amber
  dot.
- AC7: THE SYSTEM SHALL use the spotlight for focus: the focused object at full light, the rest dimmed
  (the approved spotlight values), and SHALL keep motion slow and purposeful, with
  `prefers-reduced-motion` honoured everywhere (trails and dust become still).
- AC8: THE SYSTEM SHALL be usable by keyboard alone (move between objects, open, comment, arrange) and
  SHALL offer a list view of the board for screen readers, with visible focus and readable contrast on
  ink.
- AC9: THE SYSTEM SHALL keep the UX rules: things appear on their own (no setup), every action is one
  gesture or one sentence, nothing is ever lost (versions, undo, snapshots), the agent is visible but
  quiet (no pop-ups for routine work), and the board opens where the user left it.
- AC10: THE SYSTEM SHALL pass a design gate before the canvas is built: a concept file in
  docs/Design/workspace-hub-<date>/ in the IRIS ink theme, approved by the owner (the same process as
  the chat view concepts).
  PASSED 2026-12-06: concept v2 approved (D16), docs/Design/workspace-hub-2026-12-06/iris-workspace-field-v2.html.

**Edge Cases:** a light palette chosen in Customize (the field follows the palette's ink; contrast
rules still hold); 500 objects (dust and trails reduce first, content never); a low-power machine
(trails off automatically when frame time is over budget, C5).

### REQ-17: Plates you and IRIS both hold (fold, drag, resize, own window)
**User Story:** As a user I want to fold, move, resize and pop out any plate — and let IRIS do the same —
without losing what the plate shows, so that I arrange the board my way and keep a video or a preview on
another screen while I work.

**Verified:** NEW. Concept v2 (D15) shows each behaviour; Tauri 2 WebviewWindow is the window API
(src-tauri already creates windows; verify the capability file allows a second webview label).

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL give every plate a header with a grip, fold, fill (⤢), own-window and `◉`
  control, shown on hover or keyboard focus, and SHALL support the keys F (fold), M (fill), P (park),
  W (own window), G (grab, then arrows move, Enter drops, Esc cancels), Enter (step inside, REQ-19) and
  Space (`◉` menu). A double-click on the header folds; a double-click on the body steps inside.
- AC2: WHEN the user drags a plate by its header THEN THE SYSTEM SHALL move it with alignment guides,
  snap to neighbour edges within 8 screen px, light the region under the pointer, keep its links live,
  and save the position on drop.
- AC3: WHEN a plate is folded THEN THE SYSTEM SHALL show it as a capsule (glyph, title, status light,
  count) at the same place with its links kept; unfold restores its size.
- AC4: WHEN a plate is opened in its own window THEN THE SYSTEM SHALL open a Tauri WebviewWindow that
  renders the same board object, leave a tether ghost ("in its own window · bring back") at its place,
  and dock it back on close or "bring back".
- AC5: THE SYSTEM SHALL keep a plate's state through fold, move, resize, own window and dock: the object
  data lives in the board service, and the module's view state (for example the video playhead, the
  CAD selection and camera, the scroll position, the open sketch) is saved to the object's
  `view_state` (debounced) and read by the view that opens next, so the change is a re-render, not a
  reset (CT-12).
- AC6: THE SYSTEM SHALL give the agent the same actions through `board_layout` (move, fold, unfold,
  resize, own window, dock) on the same object state, and SHALL show each agent action on the board
  (the Xur goes to the plate, the plate's edge light turns to the brand colour, a one-line narration,
  and an undo toast). (UX review) The agent's layout actions of ONE turn group into ONE narration line
  and ONE undo entry ("IRIS arranged 12 plates · undo"), so a busy turn never stacks toasts (REQ-16 AC9:
  visible but quiet).
- AC7: IF the user holds or drags a plate THEN THE SYSTEM SHALL NOT let the agent move it; IF the user
  has not asked and has set no rule THEN THE SYSTEM SHALL NOT let the agent open a plate in its own
  window.
- AC8: THE SYSTEM SHALL remember own-window placement (position, size, monitor) per board and restore
  it on the next start; IF that monitor is gone THEN THE SYSTEM SHALL place the window on the primary
  monitor.
- AC9: WHILE a plate is in its own window THE SYSTEM SHALL let the agent edit it as before (tools address
  the object, never the window) and SHALL show the agent's presence in that window's title bar.
- AC10 (park in the Dock): WHEN the user drags a folded plate onto the Keel's Dock section (or presses P
  on it) THEN THE SYSTEM SHALL park it there: the capsule leaves the field, shows in the Dock with its
  status light and count, and the field space is free. WHEN a parked capsule is dragged back onto the
  field (or opened from the Dock) THEN THE SYSTEM SHALL put it where it was dropped, or at its last
  field place when opened. An unfolded plate dragged onto the Dock SHALL fold first, then park. Parked
  plates keep their links (drawn to the Dock entry), their state and their IRIS activity (the status
  light still pulses).
- AC11 (fill the hub): WHEN the user chooses "fill" on a plate (the ⤢ control or the M key) THEN THE SYSTEM SHALL show that plate over the whole board area of
  the hub (the Keel narrows to its icon strip, the field is hidden behind it), with the same module
  and the same state; Esc, M or ⤡ SHALL return it to its place on the field. Fill is inside the hub;
  the OS full screen of an own-window plate is the window's own control.
- AC12: THE SYSTEM SHALL give the agent `park`, `unpark`, `fill` and `unfill` in `board_layout`, under
  the same held_by rule (AC7); the agent SHALL NOT fill a plate while the user is working in another
  plate unless asked.

**Edge Cases:** the main window closes while plates are in their own windows (they close and dock; the
state is already saved); two views edit the same object at once (the board service orders the writes,
the last write wins per field, both views re-render); the agent and the user act on one plate in the
same second (the user wins, the agent's action is dropped with a narration line); reduced motion (no
glide; plates jump and the Xur jumps); the Dock holds many capsules (it scrolls, sorted with "needs
you" first, then working, then the rest; it never pushes the Plan section off the Keel); a plate is in
fill and IRIS starts work on another plate (a small Xur shows in the Keel strip on that plate's entry,
no camera move); fill on a plate that is in its own window (the window gets focus instead).

### REQ-18: The Keel — the board's fixed backbone (replaces the "plan list" rail)
**User Story:** As a user I want one fixed column beside the field that always tells me what the
project is doing, what waits for me and where my things are, and lets me park and find plates, so that
the field stays clear for the work itself.

**Verified:** NEW (D17). The concept v2 rail shows only the Plan section.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL show the Keel on the left of the field, outside the camera (it never zooms or
  pans), at a readable size, with these sections in this order, each folding like a settings section:
  Waits for you, Plan, Dock, Live, Views, Filter. The project switcher and its mode sit at its top.
- AC2 (Plan): THE SYSTEM SHALL show the project's plan as the spine of beads (REQ-16 AC3) with the
  goal of the plan as its title (the user's words, never "recipe box" or a placeholder), progress
  ("3 of 7 · 2 running"), and per bead its state and its plate; hovering a bead lights its plate,
  clicking it brings that plate into view (REQ-19 AC6), and a running or review bead throws a light
  trail to its plate. Beads can be reordered or added by the user and by IRIS (`board_task`).
- AC3 (Waits for you): THE SYSTEM SHALL list, newest first, everything that needs the user: diffs to
  keep or undo, review beads, open comment threads with an IRIS reply, failed checks, CAD sketches
  that are not fully defined, exports that finished. Each entry opens its plate; the section is
  hidden when empty.
- AC4 (Dock): THE SYSTEM SHALL hold parked plates (REQ-17 AC10) and plates in their own window (marked
  ↗, click focuses the window), so the user can find every plate that is not on the field.
- AC5 (Live): THE SYSTEM SHALL show the connected project ports with their state (answering, stopped,
  error) and start/stop for each (REQ-6), and the running jobs (renders, exports, evaluations) with
  progress and cancel.
- AC6 (Views): THE SYSTEM SHALL save and restore named views (camera + which plates are folded, parked
  or filled), offer "whole project" and "where IRIS is", and list board snapshots (REQ-1).
- AC7 (Filter): THE SYSTEM SHALL filter the field by kind, by region, by "made by IRIS / by me" and by
  status; filtered-out plates dim (they are not removed), and the filter shows its count.
- AC8: THE SYSTEM SHALL let the user collapse the Keel to an icon strip (each section an icon with a
  count and a status light) and SHALL keep the strip when a plate fills the hub (REQ-17 AC11).
- AC9: THE SYSTEM SHALL make every Keel entry reachable by keyboard (K focuses the Keel; arrows move;
  Enter opens) and readable by screen readers as a list.

**Edge Cases:** a project with no plan yet (Plan shows "No plan yet — ask IRIS or type /plan"); 40+
beads (the done beads fold into "12 learned ▸"); a project with no ports (Live hides its port part);
narrow hub width (the Keel starts as the strip under 900 px of board width).

### REQ-19: Navigation and input without conflicts (zoom, pan, click, drag)
**User Story:** As a user I want zoom, pan, clicks and drags on the board to always do what I expect —
never zoom when I meant to scroll a plate, never fly away when I meant to click — so that working
inside plates and moving around the field never fight each other.

**Verified:** NEW (D18). Concept v2 shows the conflicts this requirement removes: a click on a plate
body flew the camera, and the wheel over any plate zoomed the board.

**Acceptance Criteria:**
- AC1 (two states): THE SYSTEM SHALL have exactly two input states: BOARD (the field takes navigation)
  and INSIDE a plate (that plate's module takes every pointer, wheel and key input in its body). The
  state SHALL be visible: an entered plate has a lit edge and the hint line says "inside <title> · Esc
  to leave".
- AC2 (one owner per gesture): THE SYSTEM SHALL give each pointer gesture one owner, decided at
  pointer-down by what is under the pointer, and SHALL keep that owner until pointer-up (pointer
  capture); a gesture that starts on the field never becomes a plate drag, and one that starts in a
  plate header never pans the field.
- AC3 (click vs drag): THE SYSTEM SHALL treat a press that moves less than 4 screen px and lasts less
  than 400 ms as a click, and anything else as a drag; a drag never fires a click on release.
- AC4 (in BOARD state):
  - wheel and touchpad pinch zoom the field around the pointer, at any position, including over a plate;
  - Shift+wheel pans sideways, touchpad two-finger scroll pans;
  - drag on empty field pans; Space+drag pans from anywhere, even over a plate;
  - drag on a plate header moves the plate; drag on the resize corner resizes it;
  - click on a plate selects it (lit edge, actions shown) and NEVER moves the camera;
  - double-click on a plate body, or Enter on a selected plate, steps INSIDE it (the camera frames it
    only if less than 60 % of it is in view);
  - click on empty field clears the selection.
- AC5 (INSIDE a plate):
  - wheel, drag and clicks in the body go to the module (scroll code, orbit CAD, scrub and zoom the
    timeline); the board does not zoom or pan;
  - Ctrl+wheel goes to the module's own zoom where it has one (timeline, CAD, image), else nothing;
  - the plate header keeps its controls (fold, fill, own window, ◉);
  - Esc, a click on empty field, or a double-click outside the plate steps back to BOARD.
- AC6 (camera moves only on intent): THE SYSTEM SHALL move the camera on its own only for: a bead or
  Waits-for-you click, a Views entry, a minimap click, "fit", or a step-INSIDE that needs it; never on
  a single click, never on an agent action unless the user turned on "follow IRIS". Any user input
  (wheel, drag, key) SHALL stop a running camera move at once.
- AC7 (zoom levels are stable): THE SYSTEM SHALL change the semantic zoom level with hysteresis (enter
  near at 1.05, leave at 0.95; enter far at 0.42, leave at 0.48) so a small wheel turn at a boundary
  does not flicker, and SHALL keep the plate under the pointer under the pointer when the level
  changes.
- AC8 (hit targets): THE SYSTEM SHALL keep every control at least 24 screen px at any zoom (controls do
  not scale below that); at far zoom plate bodies are not interactive (a click selects, a double-click
  zooms to the plate's region at middle).
- AC9 (keyboard parity): Tab and the arrows move the selection between plates in reading order by
  region; Enter steps inside; Esc steps out; + and - zoom; arrows pan in BOARD state when nothing is
  selected; the keys of REQ-17 AC1 work on the selected plate.
- AC10 (IRIS never steals input): WHILE the user is in a gesture or INSIDE a plate THE SYSTEM SHALL NOT
  let an agent action move the camera, the plate under the pointer, or the focus.
- AC11 (shortcuts have one owner, UX review): THE SYSTEM SHALL route editing shortcuts by input state:
  INSIDE or FILL -> the module first (Ctrl+Z undoes the text edit, Delete deletes the selected sketch
  line); BOARD -> the board (Ctrl+Z undoes the last board operation, Delete soft-removes the selected
  plates, Ctrl+C / Ctrl+V copy and paste plates, Ctrl+A selects the plates in view). Esc goes to the
  module first only while the module has an action in progress (a line being drawn, a trim being
  dragged); otherwise Esc steps out. A shortcut the module does not handle passes to the board.
- AC12 (find, UX review): THE SYSTEM SHALL let the user press Ctrl+F (or type `/find`) to find a plate by
  title, kind or content, list the matches as the user types, and bring the chosen one into view (an
  intent camera move, AC6).
- AC13 (multi-select, UX review): THE SYSTEM SHALL select several plates by Shift+click or by a
  Shift+drag rectangle on the field, and SHALL move, fold, park, group into a frame, link or remove them
  as one operation with one undo entry.

**Edge Cases:** a touchpad that sends pinch as Ctrl+wheel (treated as pinch, AC4); a mouse with only a
wheel (zoom is the default; a setting swaps wheel to pan and Ctrl+wheel to zoom); a plate larger than
the view when INSIDE (the module scrolls; the board does not); an iframe preview INSIDE (it keeps its
own scroll; Esc is caught by the board first only when the iframe has no focus — else the header's ✕
leaves); a pen or touch screen (tap = click, long-press = ◉ menu, two-finger drag = pan, pinch = zoom).

### REQ-20: One conversation on every surface (chat, board, voice)
**User Story:** As a user I want to talk to IRIS from the chat, the board or by voice and see the same
conversation everywhere, so that I never repeat myself, answer twice, or miss a question because I was
looking at the other surface.

**Verified (2026-12-07, channel trace):** one WebSocket `/ws/{client_id}` (backend/main.py:4542).
Chat sends `text_message` (components/chat-view.tsx:2322) and runs a turn under the per-session lock
(main.py:4709-4736). Typing during a turn sends `steer` (chat-view.tsx:2277-2301), consumed at the next
DER step (backend/agent/steering.py; kernel/der/recovery.py:387-477). The agent asks through ONE
first-wins funnel: `question:ask` -> `question_response` -> `AskUserTool.resolve_answer`
(ask_user_tool.py:403; iris_gateway.py:6853-6869), also reached by voice (`resolve_via_voice`,
ask_user_tool.py:460). Permissions use `permission:request` -> `notification_response` ->
`respond_to_permission` (permissions.py:882), and the card shows only in its own conversation
(permissions.py:850-863). Text input has no `kind` field; it carries `refs` and `referenced_cards`.
FINDING: `active_project_id` is read (kernel/surface.py:2025) but never set, so no turn knows its
project today (fixed by T2.3, REQ-6).

**Acceptance Criteria:**
- AC1 (one thread): THE SYSTEM SHALL run every board turn in the project's conversation (the chat
  thread the user last used for that project; if none exists, a new thread named after the project), so a comment
  turn appears in the chat view as a user message with a chip of the object and anchor, and the agent's
  reply is ONE turn whose text shows both in the chat and on the comment thread (one `turn.end`, never
  two copies that can differ).
- AC2 (one inbox): THE SYSTEM SHALL send chat text, voice, a board comment's "send now" and a steer
  through the existing paths: no turn running -> `text_message` with the board refs; a turn running ->
  `steer` into that turn. A comment without "send now" waits (D20) and goes with the project's next
  turn, from any surface, in arrival order.
- AC3 (one answer): WHEN the agent asks a question or requests a permission THEN THE SYSTEM SHALL show
  it in the chat, in the Keel "Waits for you" (REQ-18 AC3) and on the object it concerns, and SHALL
  accept the answer from any of them or by voice through the same funnel; the first answer wins and
  the other surfaces clear on `question:answered` / `permission:granted|denied`.
- AC4 (references both ways): THE SYSTEM SHALL let the chat composer reference board objects (`@`/`#`,
  as `referenced_cards`) with object id and version, and SHALL make every board object the agent names
  in a chat reply a link that lights and brings its plate into view (REQ-19 AC6).
- AC5 (voice on the board): WHEN a voice request says "this", "that" or "here" THEN THE SYSTEM SHALL
  resolve it to the selected or held plate and its anchor and say which one it used; the spoken line
  stays a subset of what is shown (speak vs display split, kernel/surface.py:305-490).
- AC6 (state everywhere): THE SYSTEM SHALL show the same turn state on the orb, the chat and the board
  (thinking, working on plate X, waiting for you), and a stop from any surface stops the turn.
- AC7 (no lost words): THE SYSTEM SHALL never drop user input: a steer that arrives after its turn ended
  becomes the next turn input, and a pending comment survives a reload and an app restart.

**Edge Cases:** a comment on project P while the chat shows project Q (it waits on P; the Keel of P and
the project switcher show the count); the hub closed when the agent asks (chat and orb carry it; the
board shows it on open); two surfaces answer at once (first wins, the second gets "already answered");
voice "this" with nothing selected (IRIS asks which plate); a permission for an object on a parked plate
(the Dock entry carries the mark).

### REQ-21: The board never surprises or loses the user (UX review, D22)
**User Story:** As a user I want the board to feel calm and trustworthy — it always tells me what it is
doing, never loses my work, and never makes me wait without a sign — so that I can rely on it as my
working place.

**Verified:** NEW (readiness review 2026-12-07). The spec covered function and input, but not these
cross-cutting states.

**Acceptance Criteria:**
- AC1 (offline): IF the backend is not reachable THEN THE SYSTEM SHALL keep showing the last board,
  show one quiet "offline — changes wait" line in the Keel header, keep the user's edits in an ordered
  local queue (persisted), and send them when the connection is back; nothing is dropped silently.
- AC2 (saved state): THE SYSTEM SHALL show the save state of the board in the Keel header (saved / saving
  / not saved with the reason) and never show "saved" for a write the lane did not confirm.
- AC3 (progress): WHEN an action takes longer than 300 ms (a module load, a Forge evaluation, a render)
  THEN THE SYSTEM SHALL show progress ON the plate that waits (not a global spinner), with cancel where
  the work can be cancelled.
- AC4 (errors in place): IF an action fails THEN THE SYSTEM SHALL show the reason on the plate that
  failed, in plain words, with the next step ("Retry", "Open the log", "Ask IRIS to fix it"); a failure
  never only goes to a log.
- AC5 (first run): WHEN a board is empty THEN THE SYSTEM SHALL show a short, dismissible guide on the
  field: the three gestures (wheel zooms, drag pans, double-click enters), drop a file, ask IRIS — and
  SHALL show it again only from the help entry.
- AC6 (undo is safe): THE SYSTEM SHALL make every user and agent board change undoable through ONE
  operation history kept by the board service (inverse operations), so undo works the same after a
  reload, across own windows, and for agent changes.
- AC7 (UX gate): each wave's live gate SHALL include a Mode B UX pass in the browser pane with
  screenshots checked against concept v2 and this requirement (no layout jump on open, no flicker at a
  zoom boundary, focus always visible, no lost input), and the measured budgets of REQ-2 AC5.

**Edge Cases:** the backend comes back with a newer board version than the local queue's base (the
queued operations re-apply on top; a real conflict becomes a branch version, never a silent overwrite);
an undo of an agent change while the agent still works on that plate (the undo wins; the agent's next
step sees the restored version); a very slow disk (the save state stays "saving" with the time, never a
false "saved").

### REQ-22: The agent understands every element of the board (D24)
**User Story:** As the owner I want IRIS to see and understand the whole board the way I see it -
every plate, every part inside a plate, every Keel entry, what I have selected and where I am looking -
and to act on any of it, so that "this", "the chart on the left" or "what is waiting for me" always
mean the same thing to IRIS as to me.

**Verified (2026-12-07):** REQ-15 gives a tool per module facet but no rule that covers the board's own
components (Keel sections, minimap, camera, selection, input state, own windows, save state), and no
user context (what the user sees now). The Oracle (docs/architecture/oracle.md) is d1-2B: it answers
ONE typed question per run over options IN its input and reads a screenshot for its own choice
(`/v1/systemone` with `images`, about 0.5 s); it never writes text and never answers a free-text
vision call - free-text looks go to the Brain through the vision ladder (oracle.md section 1). It owns
sort and pick jobs only, never predictions (oracle.md section 9), and every new consumer starts in
shadow until the bar (oracle.md section 7).

**Acceptance Criteria:**
- AC1 (one element registry): THE SYSTEM SHALL keep ONE registry of board element types (plate,
  part-in-plate anchor, region/frame, link, comment aperture, Keel section and entry, minimap, camera,
  selection, input state, own window, save state, Removed list, job, port). Each type SHALL declare its
  stable address form (for example `obj:<id>`, `obj:<id>#line:18`, `keel:waits/<n>`, `link:<a>-><b>`),
  how it appears in the board map, and its agent actions or "read-only (reason)". CT-21 fails when a
  type lacks any of these.
- AC2 (the board map): THE SYSTEM SHALL make `board_read` return, within its cap, a structured map of
  the board: regions and frames with their plates (title, kind, status, version, made by), links,
  open comments, every Keel section's content (Waits for you, Plan with bead states, Dock, Live ports
  and jobs, Views, Filter), the save state, and the USER CONTEXT (selected plates, the plate the user is
  INSIDE or has filled, the part under the cursor inside it, the camera's visible region, own windows).
  A large board pages through `board_find`; every entry carries its address.
- AC3 (user context reaches the backend): THE SYSTEM SHALL send the user context from the hub to the
  board service as a debounced view report (on change, at most every 500 ms; in memory, never
  persisted, never in the undo history) so `board_read` and voice "this" (REQ-20 AC5) read what the
  user sees NOW; with the hub closed the context says "hub closed".
- AC4 (parity): THE SYSTEM SHALL give the agent an action for every user control on the board (the
  REQ-17 plate controls, REQ-18 Keel actions, REQ-19 select/find/multi-select, REQ-2 add/link/remove,
  snapshots, views, filters, comments, module controls) through the board tools; an action the agent
  must not take alone (remove more than 10 plates, stop a port it did not start) goes through the
  existing approval rules. Camera moves by the agent stay under REQ-19 AC6 ("follow IRIS").
- AC5 (seeing): THE SYSTEM SHALL let the agent look at the board as an image: `board_view` returns a
  PNG of the board, a region or one plate, rendered by the hub (the same renderer as the thumbnails,
  C5), with each visible plate's address drawn as a small label key so the image and the map line up.
  Free-text understanding of the image goes to the Brain through the vision ladder; the Oracle never
  answers free text.
- AC6 (Oracle pick jobs, shadow first): THE SYSTEM SHALL add these Oracle consumers, each a PICK over
  options in its input (oracle.md section 9), each starting in shadow beside its incumbent, each
  recording rows with the full option list so an answer key can replay them:
  - `board_target`: which element does this request mean? Options = the visible plates and parts
    (addresses + labels) + "none of these"; image = the board view; incumbent = the selection rule then
    the tool model. Label (outside evidence): right when the user keeps the result; wrong when the user
    undoes it or re-targets within 60 s or says "no, the other one".
  - `board_place`: where does a new agent plate go? Options = the free slots the layout rule offers in
    the related region/frame; incumbent = the auto-layout rule. Label: wrong when the user moves the plate
    more than one plate-width within 120 s.
  - The board tools join the existing `tool_choice` consumer (its class role) and `tool_approval`
    (safe to run unasked?) - no new job where an existing one fits; their calibration rows stay intact.
  A consumer acts only after the owner switches it on AND it passes the bar (precision, ECE, rows) on
  the active engine (CLAUDE.md "THE ORACLE EARNS ITS JOBS"); a failed or missing Oracle answer returns
  None and the incumbent decides, with no visible difference to the user.
- AC7 (cost): THE SYSTEM SHALL ask the Oracle only when the incumbent is unsure (more than one
  candidate after the selection rule, or no selection) or on its sample rate, never on every turn, and
  never inside the answer path for longer than its measured latency (about 0.5 s with an image).
- AC8 (proof): THE SYSTEM SHALL prove understanding with evals on the real app (C4): "what is waiting
  for me?" names every Waits-for-you entry; "move this next to the tests" with a plate selected moves
  that plate; "open the chart on the left" picks the right plate among 30; "park everything that is
  done" parks exactly the learned plates; "what am I looking at?" names the INSIDE plate and the part
  under the cursor.

**Edge Cases:** two plates with the same title (the map and the label key carry addresses; the agent
asks when the Oracle and the rule disagree and the user gave no selection); the hub closed (the map has
no user context and no image; the agent says so instead of guessing); a plate in its own window (its
address stays the same; the map marks the window); a filter that dims plates (dimmed plates stay in the
map, marked "filtered"); the Oracle server down (None; the incumbent decides).

### REQ-23: A video plate the agent edits into any professional video (D14, D26, D27)
**User Story:** As the owner I want IRIS to plan, film, edit and export a professional video - a
product promo of the whiteboard first - from one prompt, using its board and media tools, so that
the result does not depend on a hand-made workflow or on the model's luck.

**Acceptance Criteria:**
- AC1 (the plate): THE SYSTEM SHALL keep a video as a plate whose body is its edit program (IRIS
  Reel JSON); each edit is a new version the user can undo; the plate shows the program as a timeline
  and an export shows as a playable plate linked to it.
- AC2 (footage of the product): THE SYSTEM SHALL let the agent film the real board (`board_film`) with
  timed stage moves - fit, region, frame, reveal, zoom, inside, fill, out, select, thread, xur,
  narrate, keel, pace, pointer, click - and take a picture of it (`board_view`).
- AC3 (any style): THE SYSTEM SHALL give the program per-shot camera moves (zoom/pan with easing),
  speed, reverse, stills, color (eq, temperature, grades, vignette, grain, blur, sharpen), a transition
  into each shot from the FFmpeg xfade set, an overlay track with position keyframes, opacity and
  fades, subtitles, a lower-third caption per shot, a voice line per shot, free audio clips, a music
  bed ducked under the voice, a loudness target, and landscape / vertical / square / 4K sizes.
- AC4 (make anything): THE SYSTEM SHALL let the agent make media: cards in the IRIS look
  (`video_card`), animated text presets (`video_text`), ANY motion graphic it writes as HTML/CSS/JS
  filmed frame by frame with transparency (`video_graphic`), IRIS's voice (`video_voice`), music beds
  (`video_music`), sound effects (`video_sound`), the user's own files (`video_import`, each on its
  own plate) and the beat map of a track (`video_beats`).
- AC5 (checked before "done"): WHEN the agent exports THE SYSTEM SHALL verify duration against the
  program, the audio stream, loudness (+-1.5 LU) and black picture, return frame pictures to look at,
  and report problems instead of success (CLAUDE.md "no phantom success").
- AC6 (the gate, D26): THE SYSTEM SHALL pass the promo gate: from the prompt in
  scripts/gates/workspace_hub_promo.py, IRIS alone exports a promo that shows the board's features
  (the element registry), is cut on the music, credits the music, and passes AC5; the A/B gaps are
  written down and closed.

### REQ-24: The video is layers, not baked shots (D28)
**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL keep a video program as tracks of elements: footage shots on the main track
  and LAYERS above it; a layer is text, image, graphic (HTML/JS), clip or shape, with its own start
  and length, entrance and exit animation, transform keyframes (x, y, scale, rotation, opacity,
  anchor), effects (blur, glow, shadow, glitch, chroma, color) and a blend mode (normal, screen,
  add, multiply, overlay, lighten, darken).
- AC2: A caption SHALL be a text layer the agent can edit, move, retime and restyle on its own; the
  `caption` shortcut on a shot creates that layer, never a baked picture.
- AC3: Every layer and shot SHALL be addressable (`layer:<n>`, `shot:<n>`) so one edit changes one
  element; a batch edits many in one call.
- AC4: The export check (REQ-23 AC5) holds; every filter stays LGPL (CT-13).

### REQ-25: Depth on the other plates (D28)
**Acceptance Criteria:**
- AC1 (image plate): a layered image editor - layers (image, text, shape, graphic), masks, crop and
  transform, adjustments (exposure, contrast, curves, color, blur, sharpen), filters, blend modes,
  smart objects from board plates, export PNG/JPG/WebP/SVG. Gate: "design a launch poster for the
  whiteboard" from one prompt, judged by A/B.
- AC2 (page/artifact plate): DOM-aware edits (select by selector, change text/style/attributes,
  insert components), responsive previews (phone, tablet, desktop), screenshots, accessibility
  check, export. Gate: "build a landing page for the whiteboard" checked at three sizes.
- AC3 (CAD plate): the Forge program of REQ-9 to its full depth (T5.2/T5.3/T5.7): sketches with
  constraints, features (extrude, revolve, fillet, chamfer, shell, holes, patterns, sweep, loft),
  assemblies with mates, measure and mass, drawings, STEP/STL/3MF export, renders for video
  layers. Gate: "design a wall bracket for a 2 kg shelf" - checks pass, STEP re-imports.
- AC4 (3D scene plate - IRIS's OWN engine, owner 2026-12-07: "I don't want a Blender install, just
  our own version of 3D image generation, rigging and scene creation"): scenes as a JSON program
  (like Forge and Reel) rendered by three.js (already a dependency) in the headless browser - no
  install, no GPU needed (software WebGL): objects (primitives, Forge/CAD meshes, GLB/OBJ imports),
  PBR materials, lights, cameras, offline environment lighting, fog; rigging (skeletons, skinned
  meshes, procedural rigs, IK) and keyframed animation; stills, turntables and camera moves
  rendered frame by frame; GLB export; renders land as image/video plates and as video layers.
  Real-time PBR quality (Eevee-like); a path tracer is a later module. Gate: "a product scene of the
  whiteboard on a laptop, rendered as a 6 s turntable" used in the promo.
- AC5: every plate's tools follow the board rules: small schemas, batches, versions per edit, undo,
  save_as, envelope families, the step-menu family, short media names.

### REQ-26: One current composition state for the agent and the user (D30)
**User Story:** As the owner I want independent agent nodes and my own edits to compose into one
coherent result, so that expressive parts do not lose timing, intent or lineage at their boundaries.

**Acceptance Criteria:**
- AC1 (derived snapshot): THE SYSTEM SHALL derive a bounded, read-only composition snapshot from the
  active project board. It carries the board revision, root plate ids and head versions, related media,
  open comments with object/version/anchor, resolved composition details and export lineage. A truncated
  snapshot says so; it never silently drops the overflow.
- AC2 (one time authority): Reel's transition-aware timeline SHALL be the single authority for shot
  starts, cuts and duration. The renderer, read/inspect path and critics SHALL use the same resolution
  for shot-bound (`on`) and absolute (`at`/`length`) layer lifetimes. The state SHALL expose beat offsets
  when a program carries a music grid; it SHALL NOT snap or impose a cut style.
- AC3 (user intent): Open comments on related plates SHALL reach the next relevant node even after
  delivery to an earlier turn. The current chat request accompanies the snapshot through the existing
  DER prompt path. A new chat message starts or steers a turn under REQ-20; it SHALL NOT silently rewrite
  an in-flight composition. A comment that conflicts with the blueprint is surfaced, not silently applied.
- AC4 (the ripple map): A program edit, branch, undo/redo, restore or removal SHALL update the current
  head and mark dependent renders/exports current or stale by their recorded lineage. An export that
  finishes after a source edit keeps its old lineage and SHALL NOT be presented as current. A layout
  edit changes future board captures only; existing recorded media stays valid. A held plate refuses
  agent movement under the existing hold rule. Existing media and old versions remain addressable.
- AC5 (nonlinear work): Independent nodes MAY update independent plates concurrently through the board
  service. Shared-root edits produce versions or branches, never silent overwrites. Fold-back reads the
  latest board revision. THE SYSTEM SHALL use `execution.der_nodes` for scheduling and SHALL NOT create
  a workspace-state phase domain, a second board store or a new writer lane.
- AC6 (scope and ambiguity): A snapshot stays inside the turn's project. Root selection follows an
  explicit step/comment target, then the blueprint deliver target, then the turn's existing composition.
  Multiple plausible roots are listed; the newest plate is never chosen implicitly. Offline projects
  follow the existing turn-boundary rule.
- AC7 (cheap feedback): The blueprint inventory or composition read path SHALL include the bounded
  summary for assembly/delivery nodes. `video_edit op=read` SHALL expose the resolved timeline. State
  construction parses programs only; it does not render frames, run FFmpeg or wait for a preview.
- AC8 (gates): The B23 fixture reports beat drift, repeated accents and restarted layers; the B20
  fixture does not force those findings. A user comment during assembly appears in the next node's
  state. Two independent plate edits both survive. An export from an old head is marked stale. The
  live promo and comment gates pass without a fixed storyboard or editing recipe.
- AC9 (recover). Follow a selected derivative to the exact revision of its inputs, distinguishing
  inputs from products. Preserve pins, report missing or ambiguous origins, and include related
  comments. Opening a project never advances a reference. The [lifecycle audit](lifecycle-audit.md)
  identifies five recoverable scene uses across two saved productions.
- AC10 (preserve). Keep structured creative intent alongside readable direction. Preserve the
  binding from part to actual result through reopen, including declared identities and attachments.
  An opaque program can remain editable at program granularity. Never infer identity from spelling.
- AC11 (creative autonomy, all lenses). The user and agent choose medium, sequence, style, tool
  combinations and degree of decomposition. Support both free writing and native edits. Convenience
  paths must leave a choice, including reuse and revision. Do not grade variation by forcing randomness.
- AC12 (verify). Distinguish file validity from evidence of a requested change. Measure placement
  in the correct coordinate space, visibility and unaffected regions where observable. Surface
  uncertainty. A heuristic cannot veto intentional artistic choices or certify a whole composition.
- AC13 (DER continuity across Workspace and Workbench). A node identifies work. Model views
  may span several calls and a retry may need a new view. At either boundary, deliver
  the applicable parent evidence, decisions, outstanding checks and actual input revisions.
  Preserve attribution and distinguish a past observation from a current fact. The
  [DER and CLM audit](der-clm-audit.md) defines the baseline and verification cases.

### REQ-27 — Editable, reproducible work (D31, P0)

1. Every newly generated asset with authored source retains that source in its project independently of the rendered derivative. A folder copy has the appropriate extension for its bytes. A folderless board retains the same source identity.
2. A selected derivative resolves to the exact input revision, dependencies, actual format, dimensions, clock and render settings. Two inputs producing identical pixels remain distinguishable. Legacy flattened assets are identified as such. Never fabricate recovered source.
3. Reopen, change one element, regenerate affected derivatives and compare with the prior version. Preserve unrelated work. A failed save, quota error, stale reference or missing dependency is visible and recoverable. Never follow a path outside the connected project.

### REQ-28 — Geometry and interaction (D32, P0)

1. A subject can be referenced by stable identity and a local point, edge, handle or region. A visible anchor resolves through field, viewport, crop, fit and output transforms at presentation time. Preserve unclipped extents separately from visible area. Report unavailable, occluded and ambiguous targets explicitly.
2. During a pan, resize, cut or retime, an attachment follows its subject or explicitly loses tracking. No substitution by nearest plate. On synthetic known transforms the projected anchor agrees within one output pixel for rounding. Report real capture error separately.
3. Demonstrations support selection, drag, resize, connections, edits, execution, comments, acceptance and undo through real product behavior in an isolated copy. Verify state and visible consequences. Pointer decoration alone cannot establish an action. Cancel, failure and replay leave the original project unchanged.

### REQ-29 — Truthful delivery and continuity (D33, P0)

1. Report requested, observed, contradicted and unobservable claims separately. A tool name, command, effect, export or successful probe alone cannot establish motion, legibility, intent or action completion.
2. Keep structural checks separate from viewer judgments. Evaluate the actual output revision, including timing and relevant sound. Preserve deliberate stillness and silence. Missing perception degrades confidence explicitly.
3. On interruption identify last durable work, unmet deliverables and stop reason. Resume against the current project and user changes without recreating completed assets. No silent budget extensions. A claim of delivery requires accessible current outputs.

### REQ-30 — Creative decisions and revision (D34, P1)

1. The author chooses purpose, subject, intended change, continuity, style and invariants only where useful. Existing sparse prompts and blueprints remain valid. No mandatory palette, cut count, duration, narration, technique, shot sequence or questionnaire.
2. Given a draft, identify a weak relationship using evidence, locate its editable source and propose a minimal change. Re-evaluate the same evidence after applying it. Show unresolved tradeoffs and regressions. Preserve explicit user constraints over inferred preferences.
3. Craft discovery accepts ordinary descriptions of desired effects, returns applicable capabilities and alternatives, and distinguishes available operations from conceptual guidance. Examples are editable, optional and attributable.

### REQ-31 — One workspace at multiple scales (D35, P1)

1. Field, Studio and Present share project, object, selection, version and undo history. Returning restores the previous camera and keyboard focus. Present excludes internal work by default and supports explicit inclusion.
2. At low zoom show meaningful summaries, dependency direction, merges, verification state and unresolved decisions. At high zoom expose the work. Keyboard and screen reader users can navigate the same relationships without relying on color or animation.
3. A user can point at a region, element or time range, request a revision, inspect source and dependents, compare and revert. A stale comment retains its original anchor and asks for resolution if remapping is ambiguous.

4. Task plates, distant labels and the Keel use plain-language goal and status. Keep the original structured payload and full brief available on demand. Retain the brief when a failure adds a reason. Do not infer a successful outcome from a missing reason.
5. Native tools cover core creation and revision without an external connection. When a user connects a tool, its artifacts, dependencies and evidence appear in the same board history with provider attribution, permissions and clear limits on editing and undo. Disconnecting must leave retained local work accessible.

### REQ-32 — Spatial creation and model transfer (D36, P2)

1. Support reproducible editable vector and spatial scenes. Respect material, anatomy, lighting, contact and camera constraints chosen for the medium. A requested articulated or physical scene needs actual geometry and motion evidence. A warped still cannot establish it.
2. A clean installation retains the integrated rendering path. Optional engines must demonstrate a measured capability gain, disclose availability and never require users to launch another application.
3. Measure independent creation and revision on held-out tasks across media. Compare models at equal access and disclose quality, latency, resource use and intervention separately. Claims of parity require external evaluation.

<a id="creative-priorities"></a>
### REQ-33 — Four creative priorities (D37, P0)

Owner decision, 2026-12-12. These outcomes set the order for creative work across
REQ-26–32. Prioritize the slices of later waves needed to establish them now.
Keep the existing correctness, accessibility, security and project isolation gates.

| Priority | Acceptance evidence | Failure examples |
| --- | --- | --- |
| Code-driven creation | From a sparse brief, produce a useful editable source, identify a visible element's controlling parameter, change it and reproduce the result after reopening. Record seed, dependencies, time and render settings where relevant. | Only flattened pixels remain, a hidden external generator supplies the work, or a replay changes the subject. |
| Cross-plate interoperability | Trace the exact producing revision through the receiving plate, export and reimport. Check transparency, color, units, coordinates, sound sync, textures and keyframes as applicable. Detect missing and changed inputs. | A render succeeds but a texture disappears, a clip silently changes source, or another project supplies data. |
| Editability and iteration | Identify a defect, repair the smallest responsible source, rebuild affected uses and compare the same evidence. Preserve unrelated layers, masks, timing and user corrections through undo, redo, save, reopen and concurrent edits. | A correction disappears, a stale preview looks current, or an intentional older use is overwritten. |
| 2D illustration quality | Produce original work in the appropriate medium. Inspect full-size detail, silhouette, light, perspective, edges, composition and fidelity to the brief, both alone and in the receiving composition. Meet the visual gate below. | The agent applies a generic style regardless of purpose, hides defects behind other layers, or needs a manual rescue. |

An agent may use direct marks for precision or a missing capability. Prefer an editable
parameter or native program for repeatable work. A person can still edit the result.
Prove transfer separately in 3D, motion, cinematography, sound, interactive work and
judgment. A precise change can still be a poor artistic decision.

### REQ-34 — Independent benchmark and evidence (D37)

This is the proposed scoring protocol. Freeze each suite before scoring. The earlier
subjective ratings and the demonstrations in the project history do not count as scores.

1. Freeze ten unseen cases for each REQ-33 priority, including non-promo work. Record
   input assets, short brief, permitted tools, resource limits, output format, invariants,
   observable changes, failure conditions, tolerances and viewing conditions in advance.
   Keep development examples, solved prompts and review answers outside the evaluation context.
2. Give Codex and Inkling 2 Mini identical access, assets and briefs in fresh isolated
   projects. Run three independent attempts per case and model with matched seed schedules
   and comparable resources. This yields 240 runs. Log exact model/profile, hardware,
   revision, time, inference and tool usage, interventions, failure reasons and evidence.
3. One case earns one point only when all three attempts meet every applicable criterion.
   Autonomous retries consume the original run allowance. Assistance, missing evidence,
   lost edits, false completion or a broken handoff cannot earn a pass. Retain failures.
   Report points out of ten separately per model and priority, raw success counts,
   first-pass success, recovery after failure and iteration cost. Mark unrun cases unmeasured.
4. For visual work, use licensed or authorized professional references and three independent
   reviewers blinded to model identity. At least two must judge the result ready to ship
   at the agreed viewing conditions. An unresolved critical defect or brief violation vetoes
   the pass. Archive individual judgments and locations of defects alongside objective checks.
5. A 10/10 applies only to that suite and version. Use fresh briefs for generalization.
   Measure whether smaller models improve at diagnosing and repairing defects without stronger
   model help. Publish transfer results separately from the four P0 scores.

### REQ-35 — Reuse, accessible controls and independent revision (D38, owner 2026-12-13)

1. Apply the [foundation audit](foundations.md) across the workspace before another
   bespoke effect. Pursue every technology listed there. Distinguish installed,
   integrated, verified and distributable. Record a blocked integration and the
   evidence needed to resume it. Preserve D21, C7–8, project isolation and REQ-32.
2. Pair each capability with controls on the relevant plate. A first-time user
   can discover the visible effect, preview it safely, compare, cancel, save a
   revision and recover the original without knowing a renderer name. Include
   keyboard, narrow layout, progress, error and unavailable-engine states.
3. Every agent gets the same source operations, constraints and observable evidence.
   Check the inspected version at write time. Compare the intended change and
   unchanged surroundings after rebuild and reopen. Report uncertainty, stale
   derivatives and incomplete work. A render receipt alone cannot verify quality.
4. Defer formal REQ-34 runs by owner request. Retain the protocol and holdout
   isolation. Optional matched development comparisons through OpenCode are
   diagnostic only. Keep model names and provider selection outside plate logic.

### REQ-36 — Plate interaction and visual hierarchy (owner 2026-12-14)

1. Give the subject the largest continuous region. In an open plate, provide
   a searchable order of parts, a centered working view and controls for the
   current selection. Keep compact board previews quiet. Retain IRIS type,
   surface colors and the accent of the active plate.
2. Beginners can select a part, see what will change, try the edit in context,
   compare, cancel and deliberately save. Keep checking, changed, unavailable,
   stale and saved states distinct. Do not require a source editor to use the
   visual controls. Keep source access and exact values for expert work.
3. The same subject stays selected across inspector changes. Preserve the
   working view when hiding controls. Provide keyboard operation, visible focus,
   a narrow layout with reachable controls and a clean viewing mode. Do not
   make the full toolset permanently occupy a small plate.
4. Give IRIS the same targets as the person. Attach a request to the active
   plate, selection, revision and relevant frame or coordinates when available.
   Show evidence against the correct revision before accepting changes. An
   ordinary comment cannot be represented as a completed agent operation.
5. Use the [plate design map](design.md#plate-studios) for each surface.
   Gate each implementation on its real workflow, including keyboard,
   save/reopen, conflict behavior and narrow and wide views.

### REQ-37 — The 3D engine closes its gaps (owner 2026-12-16)

**User story:** As a user I describe or point at what I want in 3D, and IRIS builds it in its own engine. I never
need Blender, not to install it and not to learn it (REQ-25 AC4). Extends REQ-25 AC4.

**Acceptance criteria:**
- AC1 (cutting): WHEN a scene names a body and what is cut from it, THE SYSTEM SHALL subtract, join or intersect
  them into one closed body that keeps its materials, casts correct shadows and exports to GLB. A cut that leaves
  nothing, or an open body, is refused with the reason. Gate: a castle wall with three arched openings a camera
  flies through.
- AC2 (light): THE SYSTEM SHALL offer a final-quality still with light that bounces, soft shadows from large
  lights, and glass and water that bend and focus it. The fast renderer stays for editing and for film frames.
  Gate: the same five scenes side by side, judged by eye; time per 4K still measured on this PC's GPU and on
  software rendering.
- AC3 (cloth): WHEN an object is marked as cloth with the points that hold it, THE SYSTEM SHALL make it hang, fold,
  lie on other bodies and move in wind. Gate: a flag, a curtain and a tablecloth, none of them passing through
  what they touch.
- AC4 (sculpting by hand): THE SYSTEM SHALL let the user push, pull, smooth, flatten and pinch a body with a brush in
  the scene studio, with size, strength and mirror, undo for each stroke, and a saved version. The agent has the
  same strokes as data. Gate: the user changes a face by hand, the agent then changes another part, and both stay.
- AC5 (water): THE SYSTEM SHALL offer a water surface with waves, floating bodies that bob, and ripples and splashes
  where something touches it. Gate: a ship at sea and a drop falling into a glass.
- AC6 (smoke and fire): THE SYSTEM SHALL offer smoke, steam, fog and flame that rise, drift, thin out and are lit by
  the scene. Gate: a candle, a chimney and fog in a valley.
- AC7 (all of them): a simulation is the same on every run and at every time asked for, in any order (a film frame, a
  still, a preview); its cost is bounded and measured; small models can ask for each with a few named values; and a
  render names what went wrong (cloth inside a body, water above its edge) as it names floating things (S211).

**Edge cases:** a cut body that another part is stuck to (stick); cloth on a moving body; a film that starts in the
middle of a simulation; export of baked motion to GLB; a machine without a GPU.

## Non-Requirements (Out of Scope)
- Real-time multi-user editing of one board (the torus mesh spec covers sharing later).
- A module store / downloading third-party modules from the internet (manifests are local for now).
- (Removed by D14: B-rep, STEP, fillets and professional video tools are now in scope — REQ-8 AC5,
  REQ-9 AC11-AC13.)
- CAM toolpaths, FEA simulation, sheet-metal unfolding and surface modelling (class-A surfaces); they
  may follow on the same B-rep kernel later.
- Node-based compositing (a Nuke-style graph), 3D motion tracking and multicam sync in video.
- Signing the installer with a paid code-signing certificate (testers may see SmartScreen).

## Open Questions
- **OQ-1 Forma license — RESOLVED 2026-12-06, see D5 (our own engine, no forma code).**
- **OQ-2 Canvas library — RESOLVED 2026-12-07, see D19.** xyflow/React Flow (MIT; node/edge board, good for cards + connectors) vs
  Excalidraw (MIT; hand-drawn whiteboard, free drawing) vs tldraw (production use needs a license key).
  Recommended: xyflow for the board, with a free-draw layer later if needed. Measure 500 objects first.
- **OQ-3 "Port connection" — RESOLVED 2026-12-06, see D7.**
- **OQ-4 Comment delivery — RESOLVED 2026-12-07, see D20 and REQ-20.** A board comment starts a turn at once (like a chat message) or waits for
  the next turn in that project. Recommended: waits, with a "send now" button.
