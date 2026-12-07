# Design: Workspace Hub — the project whiteboard

Requirements: `requirements.md` (REQ-1..REQ-12). Code map traced 2026-12-06.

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
- Developer mode = self-modification only; the board, modules and project switching work in both modes.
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
    SIDE[module sidecars<br/>ffmpeg, forma] <-- jobs --> BSVC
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
  meta: {}                 # module data: diff hunks, edit list (video), forma invariants (cad)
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

Agent tools (REQ-5 AC4, REQ-8 AC3, REQ-9 AC3): `board_read(project?, query?)`,
`board_comments(open_only)`, `board_reply(comment_id, text)`, `board_add(kind, title, body|file,
links?)`, `board_update(object_id, body|edit_list|script)`, `video_edit(object_id, edit_list)`,
`cad_generate(request, units)`, `cad_edit(object_id, script)`, `cad_export(object_id, format)`.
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
5. **Sidecars, not in-process engines**, for FFmpeg and forma: bounded processes, crash isolation,
   license separation (OQ-1 option a), and no heavy import in the backend (Quality check: lazy heavy
   imports).
6. **Versions, never overwrites.** Agent and user edits append versions; concurrent edits branch.
   Undo on the board is history over operations; undo of an object edit is "restore version n".
7. **Comments enter context by relevance** (REQ-5 AC5): open/new threads of the active project only,
   capped, with references — the same rule as the Immortus chain (references, not payloads).
8. **Canvas: xyflow (OQ-2 recommendation)**, rendered objects as custom nodes; offscreen bodies as
   placeholders (REQ-2 AC5). The 3D viewer reuses `three` (already installed).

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
| components/workspace/AgentKanbanBoard.tsx | Yes | CHANGE NEEDED | Becomes a frame object; BACKLOG fed by plan (:18-19) |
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
- IF forma rolls back an evaluation THEN the version SHALL not be saved; the invariant report SHALL be
  attached to the request (user or agent) as the reason.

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

Live gates (each phase): Mode B UI drive in the browser pane (board, comments, modules) and Mode A
evals for the agent-facing tools (`evals/run_evals.py` on tasks that produce artifacts), reply_s not
regressed vs baseline. REQ-12: clean-profile install test.
