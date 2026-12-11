# Workspace Composition State Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Give every DER node one bounded, current view of how plates, user intent, timing and exports fit together, so independent work folds back into a coherent composition.

**Architecture:** Derive a read-only projection from `board_service` and the media programs. Keep Reel as the only timeline authority and the board service as the only writer. Use the existing `execution.der_nodes` domain for nonlinear scheduling; do not create a workspace-state phase domain.

**Tech Stack:** Python 3, FastAPI board services, Reel JSON, pytest, existing Next.js board mirror (no frontend state store added).

**Spec contract:** `requirements.md` D30 + REQ-26; `design.md` "Composition state"; `tasks.md` Wave 9 (T9.1-T9.5).

**DONE =** the REQ-26 contracts pass, two independent edits and a mid-assembly user comment survive correctly, stale exports are visible, and a no-hint promo gate plus a comment/steer gate pass.

**NOT THIS =** no second board store, no new writer lane, no workspace-state phase domain, no automatic beat snapping, no mandatory continuity schema, no new editing recipe, no frame rendering inside inventory, no broad DER rewrite.

---

## Task 1 (T9.1): One resolved Reel timeline and layer lifetimes

**Files:**
- Modify: `backend/workspace/media/reel.py` (`_tr`, `timeline`, `total_length`)
- Modify: `backend/workspace/media/lints.py` (`text_lints`)
- Modify: `backend/workspace/video_tools.py` (`video_edit op=read`, layer resolution at render)
- Test: `backend/tests/contract/test_reel_program_contract.py`
- Test: `backend/tests/contract/test_pixel_lints_contract.py`

### Step 1: Add failing resolution contracts

Add cases that define the requirement before implementation:

```python
def test_resolved_timeline_includes_transition_adjusted_cuts_and_layer_spans():
    prog = {
        "items": [
            {"id": "s1", "clip": "media:a", "in": 0, "out": 2.0},
            {"id": "s2", "clip": "media:b", "in": 0, "out": 2.0,
             "transition": {"kind": "dissolve", "dur": 0.25}},
        ],
        "layers": [
            {"id": "shot", "type": "text", "on": "s1", "text": "shot"},
            {"id": "held", "type": "html", "at": 0.5, "length": 2.5},
        ],
    }
    resolved = reel.resolve_composition(prog)
    assert resolved["cuts"] == [1.75]
    assert resolved["total_s"] == 3.75
    assert resolved["layers"][0]["span_shots"] == 1
    assert resolved["layers"][1]["span_shots"] == 2
```

Also pin:
- `music.in + stored beats` gives the same beat offsets used by the critic.
- A transition overlap of at most 0.5 s does not by itself count as a held layer.
- An explicit `length` on an `on` layer can extend it across a cut.
- Absolute `at`/`length` uses the renderer's existing 3.0 s default only when length is absent.
- Empty items, missing layers and malformed motion return bounded empty/error data, not an exception.

### Step 2: Run the focused contracts and confirm failure

Run:

```powershell
& .venv\Scripts\python.exe -m pytest `
  backend/tests/contract/test_reel_program_contract.py `
  backend/tests/contract/test_pixel_lints_contract.py -q
```

Expected: the new resolution case fails because `reel.resolve_composition` does not exist. Existing tests must otherwise keep their current results.

### Step 3: Implement the minimal shared resolver

In `reel.py`, add one function that uses the existing `_tr`, `_len`, `timeline` and `total_length`:

```python
def resolve_composition(program: Dict[str, Any]) -> Dict[str, Any]:
    """Resolved shot intervals, cuts and layer lifetimes for render, read and critics."""
```

Return:
- `shots`: id, start, end and source in/out;
- `cuts`: shot starts after the first;
- `total_s`;
- `layers`: id, at, length, source shot id where present, and span count;
- `beat`: aligned share, median/max offset when `music.in` and `beats` exist.

Use the same helper for layer timing in `video_tools.py` and `media/lints.py`. Do not duplicate the `on`/absolute rules in the composition projection.

Change `video_edit op=read` to include `resolved: reel.resolve_composition(prog)` beside the existing program fields. Keep the current response shape additive.

### Step 4: Prove the old implementation fails and the new one passes

Copy `reel.py` aside with a scoped `git stash push -- backend/workspace/media/reel.py`, run only the new contract, confirm FAIL, then `git stash pop`.

Run the two focused files again. Expected: all pass, including the existing B20/B23 lint fixtures.

### Step 5: Record and commit

Run `record_edit` for each modified source file and `record_test` for both test files.

Commit only the intended files with `git commit -F <message-file>`:

```text
feat(workspace): share resolved Reel composition timing

- resolve transition-adjusted cuts and layer lifetimes once
- expose the same resolution to read, render and critics
- pin B20/B23 and layer-boundary contracts
```

---

## Task 2 (T9.2): The derived composition projection and full ripple map

**Files:**
- Create: `backend/workspace/composition.py`
- Test: `backend/tests/contract/test_composition_state_contract.py`
- Read: `backend/workspace/board_service.py` (`read`, `upsert`, comments, holds)
- Read: `backend/workspace/projects.py` (`resolve_for_turn`)

### Step 1: Write the failing state contracts

Use a temporary board root and the real `board_service`; do not mock version or comment behavior.

Cover these requirement cases:

1. A video root returns board `rev`, root head, resolved shots/layers and media lineage.
2. An open comment remains in the projection after `mark_delivered`; it keeps object, version, anchor and bounded text.
3. A layout-only change does not mark recorded media stale.
4. A program edit marks an export from the previous `program@version` stale.
5. An export that finishes from the old head keeps its own lineage and is not current.
6. An edit against an old `base_version` returns branch information; no version is overwritten.
7. Remove/restore changes source availability without deleting old media.
8. Two roots with no explicit selection return candidates and no arbitrary resolved root.
9. A malformed program returns a root-local error while other roots remain readable.
10. A second project's plates and comments never enter the snapshot.
11. Overflow sets `truncated=true` and reports counts; related roots/comments come first.
12. State construction makes no Chromium, FFmpeg, network or preview call (patch them to fail if called).

Example:

```python
def test_open_comment_survives_delivery_and_export_staleness_follows_head(board):
    cut = add_video(board, version=1)
    export = add_export(board, cut, from_version=1)
    comment = board.add_comment(PROJECT, cut["id"], "hold this title")
    board.mark_delivered(PROJECT, [comment["id"]])
    board.upsert(PROJECT, object_id=cut["id"], kind="video", title="cut",
                 body=new_program(), base_version=1, by="user")
    state = composition.snapshot(PROJECT)
    assert state["user_intent"]["open_comments"][0]["text"] == "hold this title"
    assert state["exports"][0]["stale"] is True
    assert state["exports"][0]["from_version"] == 1
```

### Step 2: Run the new contract and confirm failure

```powershell
& .venv\Scripts\python.exe -m pytest backend/tests/contract/test_composition_state_contract.py -q
```

Expected: import failure because `backend.workspace.composition` does not exist.

### Step 3: Implement the read-only projection

Implement:

```python
def snapshot(project_id: str, *, turn_id: str | None = None,
             root_id: str | None = None) -> Dict[str, Any]:
    """Current composition state; derived on demand, never persisted."""
```

Root order:
1. explicit `root_id` or the step/comment target supplied by the caller;
2. the blueprint deliver target recorded for `turn_id`;
3. the turn's existing composition;
4. otherwise candidates only, never newest-first selection.

Use `board_service.read(project_id)` for one consistent revision. Read heads and comments from that snapshot. Use `reel.resolve_composition` for video programs. Read export lineage from the existing export head metadata. Do not add a database, cache, event subscription, lock, lane or scheduler.

Bound roots, comments, text and candidates. Set `truncated` with omitted counts. Return malformed-program errors on their own roots only.

### Step 4: Run the contract and the existing board guards

```powershell
& .venv\Scripts\python.exe -m pytest `
  backend/tests/contract/test_composition_state_contract.py `
  backend/tests/contract/test_board_tools_contract.py `
  backend/tests/contract/test_project_changed_event_contract.py -q
```

Expected: all pass. Prove the new file's key stale/comment cases fail when the new module is withheld.

### Step 5: Record and commit

```text
feat(workspace): derive current composition state

- project roots, versions, comments and lineage from the board
- preserve user intent, branches and stale-export evidence
- bound ambiguity, malformed programs and project scope
```

---

## Task 3 (T9.3): Wire the projection into DER feedback and substrate guidance

**Files:**
- Modify: `backend/workspace/blueprint.py` (`inventory`)
- Modify: `backend/workspace/video_tools.py` (`video_edit op=read`, export/diff callers)
- Modify: `backend/agent/tool_registry.py` (existing video tool descriptions only)
- Modify: `lib/workspace/craft/video.md` (existing Critique only)
- Test: `backend/tests/contract/test_composition_state_contract.py`
- Test: `backend/tests/contract/test_blueprint_contract.py`
- Test: `backend/tests/contract/test_board_tools_contract.py`

### Step 1: Add failing consumer contracts

Pin:
- assembly/delivery inventory includes the current root, head, resolved cut summary and open comments;
- inventory stays within its existing character cap and reports truncation;
- `video_edit op=read` and `composition.snapshot` return identical shot/layer timing for one program;
- `board_blueprint op=diff` reports an old-head export as changed/stale;
- a layout-only revision does not create a stale-export finding;
- no consumer renders while building the summary.

### Step 2: Run the focused tests and confirm failure

```powershell
& .venv\Scripts\python.exe -m pytest `
  backend/tests/contract/test_composition_state_contract.py `
  backend/tests/contract/test_blueprint_contract.py `
  backend/tests/contract/test_board_tools_contract.py -q
```

### Step 3: Wire the existing consumers

Keep `blueprint.inventory()` as the DER entry point. Add a bounded `COMPOSITION STATE` section for relevant roots instead of creating a media-specific DER branch. Preserve the existing address/media list and `BATCH_NOTE`.

Use `composition.snapshot` in export/diff checks where it removes duplicate lineage logic. Do not change the DER prompt builder, dependency rules or continuation behavior.

Update only existing tool descriptions so they state the consequences of:
- `on` for shot-bound elements;
- absolute `at`/`length` for elements that can cross cuts;
- continuous HTML for a single sustained animation;
- transition overlaps changing resolved cut positions.

Keep the craft text as questions and options. Do not require a held layer, a cut ratio, a beat snap or a fixed storyboard.

### Step 4: Run focused tests and text-size guards

Run the command from Step 2 plus:

```powershell
& .venv\Scripts\python.exe -m pytest backend/tests/contract/test_pixel_lints_contract.py -q
```

Expected: all pass; craft guide remains bounded.

### Step 5: Record and commit

```text
feat(workspace): carry composition state into assembly feedback

- show resolved roots, timing, comments and lineage to later nodes
- keep read, diff and critic semantics aligned
- explain substrate choices without imposing an editing style
```

---

## Task 4 (T9.4): Nonlinear work and user-interaction behavioral proof

**Files:**
- Create: `backend/tests/behavioral/test_composition_state_behavior.py`
- Modify only if a contract exposes a defect: `backend/workspace/composition.py`, `board_service.py`
- Read: `docs/architecture/PHASE_DOMAINS.md`, `CADUCEAN_CONCURRENCY_MODEL.md`

### Step 1: Write the full-loop behavior test

Drive the real board service through this sequence:

1. Start a blueprint with one video root and two independent source plates.
2. Apply two independent plate edits concurrently with `ThreadPoolExecutor(max_workers=2)`.
3. Change one root concurrently with `base_version`; assert a branch or a new valid version, never a lost update.
4. Add a user plate comment while the simulated assembly is in flight.
5. Read the next-node projection; assert both edits and the comment are present.
6. Complete an export from the old root head; assert `stale=true` and current head unchanged.
7. Add a comment and an object in another project; assert neither enters the first project's state.
8. Assert no new phase-domain registration and no new durability lane is created.

Also cover:
- open comment after earlier delivery;
- hold blocking agent layout but not user layout;
- remove/restore;
- undo/redo;
- chat/steer semantics remaining under REQ-20 rather than mutating the program directly.

### Step 2: Run the behavioral test and existing concurrency guards

```powershell
& .venv\Scripts\python.exe -m pytest `
  backend/tests/behavioral/test_composition_state_behavior.py `
  backend/tests/contract/test_parallel_nodes_contract.py `
  backend/tests/contract/test_question_turn_anchor.py -q
```

Expected: all pass. Any shared-state defect is a finding; fix its owner, not the test inputs.

### Step 3: Record and commit

```text
test(workspace): prove nonlinear composition with user changes

- preserve concurrent independent edits and shared-root versions
- carry mid-assembly comments into the next composition view
- mark old-head exports stale without mutating user work
```

---

## Task 5 (T9.5): Live promo and user-comment gates, docs and landmark

**Files:**
- Modify: `docs/architecture/WORKSPACE_HUB.md`
- Modify: `docs/architecture/PHASE_DOMAINS.md`
- Modify: `docs/specs/workspace-hub/tasks.md` (results only)
- Use: `scripts/gates/workspace_hub_promo.py`
- Use: `.opencode/skills/app-testing/SKILL.md` Modes A/B

### Step 1: Run the targeted preflight

Run all focused tests from Tasks 1-4. Confirm the frontend stage returns 200, the backend `/health` returns 200, and d1 is up. Do not edit source, craft text or frontend files during a gate run.

### Step 2: Run the no-hint promo gate

Use the established launcher pattern with a new run name after B24:

```powershell
& .venv\Scripts\python.exe scripts/iris_process_manager.py stop-named backend
$env:IRIS_DER_TURN_BACKSTOP_S='14400'
npm run iris:start:backend
# poll http://127.0.0.1:8090/health, then launch run_B25.cmd detached
```

Clear only an old `promo-gate-thread` resume ticket. Keep the board/project clean under the gate's existing rules.

Measure:
- resolved cut/beat alignment;
- repeated accent share;
- layer continuity and entrance/exit behavior;
- stale/current export lineage;
- whether critic findings reach the agent before delivery;
- creative variety, so the fix does not collapse the film into one style.

### Step 3: Run the user-interaction gate

During assembly, add a plate comment that requests a visible but style-neutral change. Use a second run for chat/steer if the comment path cannot steer a running turn.

Verify:
- the next relevant node sees the comment with the correct object/version/anchor;
- the agent answers on the same thread;
- an in-flight export from an older head is not presented as current;
- user layout holds and the second project remain undisturbed;
- the UI mirror updates through the existing `board:*` events.

Capture logs and screenshots on failure under `screenshots/` with timestamped names.

### Step 4: Update the architecture records

In `WORKSPACE_HUB.md`, document the projection, its consumers, bounds and lineage rules.

In `PHASE_DOMAINS.md`, state explicitly:
- workspace composition state is not a phase domain;
- `execution.der_nodes` schedules independent work;
- board service owns writes;
- fold-back reads the latest derived composition.

Update Wave 9 checkboxes only for gates that actually passed.

### Step 5: Record the result

Use `record_test` with the gate evidence, `pin_add` with before/after measurements and remaining gaps, then `define_feature` and `crystallize_landmark` only after a live pass. Commit with `git commit -F <message-file>` and list every intentional test/spec change in the message.
