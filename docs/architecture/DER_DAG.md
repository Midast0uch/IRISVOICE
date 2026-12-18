# DER-DAG — architecture concept map

Updated 2026-12-18 for the reasoning continuity decision (MCM `pin_36ec1da779a9`).
See [the lifecycle audit and measurements](../specs/workspace-hub/der-clm-audit.md#execution-boundaries-2026-12-17),
[CLM](CLM.md) and [Workbench](WORKBENCH.md).

Original map verified against the code at commit `e9059e33` + the speed changes of
2026-10-05 (branch `feat/agent-multi-step-tool-execution`); graph growth, the direction
node, the blueprint and long-work continuations added 2026-12-07/08 (§10, branch
`chore/repo-cleanup-2026-12-03`, verified live on promo gate B7). Line numbers drift;
search by the function name. `K` = `backend/agent/agent_kernel.py`; the kernel's code lives
in `backend/agent/kernel/` (`der/run.py`, `node.py`, `finalize.py`, `physics.py`,
`recovery.py`).
Related: `docs/architecture/CADUCEAN_ARCHITECTURE.md` (physics), `docs/architecture/CADUCEAN_CONCURRENCY_MODEL.md`
(lanes, fold-back), `docs/architecture/oracle.md`, `docs/architecture/PHASE_DOMAINS.md`
(its Execution row is stale — see §9), `docs/audits/2026-09-29/PROGRESS.md` (Standards).

---

## 0. The idea in one paragraph

**Reasoning continuity is the governing design principle. A DAG node represents
an operation. Give it an independent reasoning context only when the work
benefits from one.** This applies across Workbench, Workspace and every lens.

For dependent work, preserve one evolving understanding of the task across
operations. Carry the user's intent, decisions, constraints, artifact owners,
current revisions and unresolved checks through the existing DAG and CLM.
Reconcile changes at decision and publication boundaries. A tool can run
without a model call. Parallel operations can share a task without creating
independent agents. A new model request need not restart the reasoning.

Use a separate view when it adds value, such as an independent critique or
isolated exploration of competing approaches. Return findings with their
sources and revisions so the parent can check them against current work.
Future multi-agent execution should use this same contract. Persistence means
recoverable task state and evidence, without requiring an always-on model,
a shared transcript or a second graph.

**Implementation status.** Workbench and Workspace now project current task
state from the same DirectorQueue at model boundaries. Each operation still
constructs its own request. See the [replay and limits](../specs/workspace-hub/der-clm-audit.md#reasoning-continuity-first-pass)
and the [earlier comparison](../specs/workspace-hub/der-clm-audit.md#rework-decision-and-how-to-test-it).
Serial execution alone cannot prove continuity.

1. `context_sources` excludes cancelled, superseded and unresolved split
   attempts from prior results and live context. During a split, children
   retain their own parent record. Once settled, the parent publishes the
   selected result and the winning leaf ID. Reconciliation follows that ID
   back to the original observations, including after a nested split.
2. `session_view` ranks required inputs, upstream work, ordering hints and
   remaining siblings in that order. A soft dependency grants no write
   rights or verification credit. Direct reasoning sees the queue, file
   observations and open goal facts. Native and Workbench tool loops also
   refresh plate metadata when board tools are admitted.
3. CLM budgets the refreshed view with the outgoing request. Tool sequencing
   reads the underlying transcript. Observing metadata never acknowledges a
   new revision. Existing dispatch and publication guards retain authority.
4. `resume_ticket` snapshots operation IDs, dependency edges, project binding,
   status and observations at dispatch and settlement for ticketed turns.
   After restart, validate the project and resume through the normal DER
   strategy. Rebuild unsettled operations as goals. A held split resumes
   through its parent. Reopen changed operations and hard dependents.
   Never restore the old Python interpreter or a permission decision.
5. `goal_contract.revision_coverage` compares observed file and plate stamps
   against current metadata at coverage decisions and delivery. It filters
   invalid rows before recomputing coverage, preserving independent evidence.
   See [process recovery and revision coverage](../specs/workspace-hub/der-clm-audit.md#process-recovery-and-revision-coverage).

### Current execution

For a settled background plate read, the outgoing context can use the
model's closing summary, a small excerpt and the source reference.
This requires a single successful read with recorded readability, the
same evidence scope and access to recall. Direct dependencies keep their
normal evidence budget. Recovered notes, unresolved splits, failed or
vetoed attempts and missing references do not qualify. The original
result remains available for verification and synthesis. See the
[model-control measurements](../specs/workspace-hub/der-clm-audit.md#working-memory-across-operations).

If the existing repeat guard stops a Workbench operation whose last call
succeeded, DER can continue the same goal once through the native tool menu.
This requires a live turn, available alternatives, remaining time and calls,
and no required script check. The native attempt receives compact prior
evidence. Script and callback records remain available at settlement. The
switch earns no completion credit by itself.

If a retry split displaced a repair, settlement follows the winning lineage
and reconciles withdrawn measurements for the same project, plate and live
version. Only outstanding actionable findings can reenter normal expansion.
This preserves the single writer and the existing revision limits. At goal
coverage, an expired text match loses its supporting vote. Explicit negative
checks and delivery requirements retain authority.

A **node identifies work**. DER decides which goals are ready, the phase domain
admits work, and CLM determines what evidence reaches each model request. One node
can take several calls. A retry can start a fresh view while retaining the same
work identity. Concurrent nodes can call the same model with different views.
They coordinate through queue records and the actual project. The existing
verification and goal contract determine what remains. Caducean Σ informs how
work expands or condenses. No lens requires a fixed creative sequence.

```mermaid
flowchart LR
  U[User message] --> G[Gateway] --> K[process_text_message]
  K -->|chat| D[_respond_direct<br/>1-node reply]
  K -->|task| P[Planner<br/>_plan_task, effort=low]
  P --> Q[(DirectorQueue<br/>DAG of QueueItems)]
  Q --> S{Scheduler loop<br/>DAG = what is ready<br/>phase domain = when}
  S --> N1[Node: run_node<br/>model + tools loop]
  S --> N2[Node: run_node]
  N1 --> F[_der_finalize_step<br/>verify · record · coverage · score]
  N2 --> F
  F -->|open fact / not done| Q
  F -->|verify failed| SP[Split → child nodes<br/>first VERIFIED child wins]
  SP --> Q
  F -->|all done| SY[Synthesis<br/>_synthesize_response]
  SY --> R[Reply + speech]
  F -. lanes .-> L[(physics · memory_events<br/>one writer each)]
  F -. shadow .-> O[Oracle rows]
```

---

## 1. Turn entry and routing

| Step | Where | Role |
|---|---|---|
| Gateway | `iris_gateway.py` `_handle_chat` (`text_message`), voice path `from_voice=True`; HTTP twin `api/chat.py` | Passes text, session, conversation, `chunk_cb`, `reasoning_cb`, `turn_id`, card context |
| `process_text_message` | K | Call class USER_TURN; Oracle `observe_user_message` (shadow, lane); `_turn_end_settle` folds back last turn's bookkeeping |
| Routing | `_needs_planning` → `compile_dag(...).requires_der_kernel`; `_should_skip_der` (web gate) is final | No plan → `_respond_direct` (a 1-node graph) |
| DER lock | `_der_active` | Chit-chat during a running DER is answered directly; a new task gets "Still working…" |
| Pre-plan | `_sanitize_task`, task classifier, Mycelium context package, mode detector | Voice forces `voice_first` mode |
| Plan + start | up to 3 `_plan_task` attempts; a trivial plan → `_respond_direct` | TASK_START, card gate |
| `_der_execute_with_recovery` | K | `DerLinkWriter`, work units; runs `_execute_plan_der`; TopologyViolation → re-init + 1 retry |

## 2. Planning — goals, never tools

```mermaid
flowchart TB
  T[original_task] --> PL["_plan_task<br/>router.generate('reasoning', effort=low)"]
  PL --> PJ["_parse_planner_json<br/>PlanStep(tool=None, depends_on)"]
  PJ --> DEP["_plan_step_deps<br/>['start'] = none · [] = previous · ids"]
  DEP --> QI["QueueItem + seeded NodeRecord<br/>(one per step)"]
  QI --> DQ[DirectorQueue]
  T --> GC["goal_contract.extract_required<br/>→ Contract(required facts)"]
  GC --> ST[self._goal_contract_state]
```

- **Planner** (`_plan_task`): one Brain call, `max_tokens=4096`, `reasoning_effort="low"`
  (sent only to providers that take it; mercury-2.5 hidden reasoning ~1,300-1,650 → ~250 tokens).
- **Steps are goals**: `PlanStep.tool=None`. The node chooses tools. (Owner rule: no
  planner wording for speed.)
- **Edges**: `depends_on` from the planner; `_plan_step_deps` normalises it.
- **Goal contract** (`goal_contract.py`): `extract_required(request)` splits the request
  into required facts (a list after a colon = one fact per item; commas inside calls or
  quotes do not split). Stored in `kernel._goal_contract_state` with C (coverage) and g = 1 − C.
- Known gap: the planner parse never reads `expected_output`, so `map_to_steps` maps
  nothing and node verification has no expectation (§9).
- **The planner's plan is a sketch, not the final shape** (§10). A creative board turn
  starts with a **direction node** that explores first and writes a **blueprint**; the
  blueprint's parts replace the sketch steps that have not started. Any node may add goals
  it discovers (`plan_expand`). The graph grows from what the work finds, not only from
  failure.

## 3. Scheduling — one scheduler, DAG decides WHAT, phase domain decides WHEN

| Piece | Where | Role |
|---|---|---|
| Loop | `_execute_plan_der` | Runs while the queue has work, budgets allow it and no stop is pending. Default stagnation window 600 s since `der_note_progress`. Default wall backstop 3600 s, doubled when `_der_film` is set. |
| `DirectorQueue.next_ready(exclude=inflight)` | `der_loop.py` | Items whose hard `depends_on` are all completed and whose `soft_depends_on` have all SETTLED (`_deps_met`); skips completed/vetoed/failed/`split_pending`; under rec==1 prefers critical items |
| `_der_start_node` | K (module level) | One daemon thread per node; `execution.der_nodes` phase domain `enter`; resource claim; `run_step` with retry |
| `_der_take_finished` / `_der_post_step` | K (module level) | On the loop thread: failure → `_der_route_step_failure` + `_der_handle_step_failure`; success → `_der_finalize_step`, `_der_graft_missing_artifacts`, `_der_settle_split` |
| Phase domain | `_der_node_domain()` → `phase_domain.get_phase_domain("execution.der_nodes", period 0.5 s, k 0.6)` | Load from the provider rate meter, never live u/xi (CT-3/4); fail-open |
| Claims | `_der_claim` | One browser page and one Workbench namespace per conversation. Acquire browser before Workbench. Screen access is global. |
| Split race | `hold_split_parent`, `settle_split` | First verified child wins. If all settle without verification, the first completed child can resolve the parent. If none completed, the parent fails. |
| Switch | `IRIS_DER_PARALLEL=0` | One node at a time (and no sibling calls inside a node) |

Per boundary (between node starts): topology halt check, steering inbox
(`_der_check_steering`, which also runs the **streak gate**), live context refresh,
mid-loop recall, Reviewer veto, pre-execution validation.

### One turn across execution paths

The DirectorQueue is the live session for this turn. A queue item identifies
work. It does not own the conversation, or require an independent agent. The
original request, part brief, prior results and checks still seed the model.
At each model boundary the native and Workbench loops read the same
`DirectorQueue.session_view`. Direct reasoning reads it at entry. Updates
are bounded to eight entries, with failure and active changes first. They
are charged to the context window. A model is idle between requests.
It can see a change on the next request, including one made while it was
waiting on a tool. The dispatcher still checks the binding and the observed
inputs at the point of use. The session view cannot authorize writes.

A split to investigate a blocker keeps the part ID, tool set, brief and
acceptance check, including for native parts without a typed output. A
recovery probe can follow its own approach without treating the whole
project as its deliverable. Race losers and canceled or superseded items
do not contribute active observations.

For a short film the blueprint names the final part. A successful intermediate
render is available to other work but cannot close the film. The final
step needs an export from the current timeline. The measured duration and
requested audio are checked inside the loop, then the queue owner rechecks
the assembly, blueprint, timeline and export versions and the file at
delivery. Audio presence cannot prove track identity or creative quality.
See [the full promo trace](../specs/workspace-hub/der-clm-audit.md#full-promo-trace-2026-12-17).

### What warrants another attempt (2026-12-17)

There are three distinct decisions. A slow inference can race a second
request. Log which response arrived first, HTTP status, delay and elapsed
time. This race sends no additional tool action. A tool failure flows
through [FAULTLINE](FAULTLINE.md#replaying-a-rejected-call-2026-12-17).
Changing arguments or advancing the input revision allows another
attempt. A measurement that actually ran may justify a graph revision.

For a measured correction, count revisions for the plate across the
turn in `der_expand_graph`. A later proposer cannot restart the two-round
budget. A superseded proposal withdrawn for a split consumed no round.
Existing checks on the measured version, improvement and active owner
still apply. Each plate retains its own budget.

Workbench progress is node-local. Compare the bounded worker output,
return value and variable previews before display formatting. A new
elapsed time or output handle alone cannot renew the progress window.
This does not certify a task or cache command results. See the
[verification trials](../specs/workspace-hub/der-clm-audit.md#verification-experiments-and-controls).

A failed inspection cannot close earlier findings. Both script callbacks
and native dispatch omit the measurement when it did not run. A successful
inspection with no findings can still clear its measured scope. If a
click leaves the expected text unchanged from before the click, the
interaction remains unverified. This alone cannot justify changing the
page. Other defects such as overflow still trigger correction.

### 3.1 What crosses an edge

| Boundary | Evidence and action |
|---|---|
| Required dependency | Prioritize relevant results in the bounded prompt. Copy observed file and board revisions. Conflicting stamps require a fresh read. |
| Order-only dependency | Wait for settlement. No inherited revision stamps or implied success. |
| Retry or menu fallback | Rebuild the view from the goal, parent record and recent effects. Check the same item's receipts before redispatch. |
| Split or productive continuation | Copy revision stamps and receipts into each child. A continuing blueprint part keeps its ID, goal, tools and check. Only the winner folds its observations back. |
| Steering | At the next step boundary, validate the replacement before retiring work. Remap dependencies and result placeholders to fresh IDs. Preserve the brief, tool scope and checks. Canceled branches cannot propose new goals. |
| Pause or restart | Resume the live queue after a pause. A new process starts a new queue and must inspect persisted artifacts. In-memory receipts and Python variables are gone. |

### 3.2 What changes during a call

`_execute_plan_der` binds the active project and workdir before fan-out.
`_dispatch_observed` guards fixed tools, model-selected tools and Workbench
callbacks. A stopped turn, lost race or changed binding blocks the next guarded
operation. A pending receipt records uncertainty if the reply is lost. It cannot
prove success or grant permission. A cache hit for a guarded file write must
still match the published file. FileManager rechecks the target before replace.
The board checks live targets and unversioned media inputs under its lock.
An explicit version pin keeps its historical meaning. Other plates remain usable.
An already committed effect cannot be canceled retroactively. Raw script writes
and external commands have no general atomic rollback.

## 4. Node execution and model views

```mermaid
flowchart LR
  RS[_der_run_step_execution] -->|item.tool is None| RN[_der_run_node<br/>adapter]
  RS -->|fixed tool| BX[ToolDecisionBox.dispatch]
  RN --> NX["node_executor.run_node(goal, NodeContext)"]
  NX -->|tool calls| EX[_execute: claim · _der_before_call<br/>box.dispatch · _der_after_call]
  EX --> TB[tool_bridge.execute_tool<br/>permission tier]
  NX -->|read-only siblings| PS[_prefetch_siblings<br/>side by side]
  NX --> NR["NodeResult → as_step_result()<br/>summary + Actions + Tool results"]
```

- **`NodeContext`**: `generate` (router, role `tool_execution`), `execute`, `format_result`,
  `tools` (`NODE_TOOLS`, + screen tools only for a screen goal), `prior_results`,
  `task` (the user's words verbatim), `max_calls=12`, `budget_s=300`, `result_chars=8000`,
  `helper_role` (the Brain helps a struggling tool model once), `sees`/`look` (vision),
  `expected`, `parent_goal`, `review_note`, `parallel_ok`, `brief` (the plan's approach -
  the blueprint's design system - plus, for a blueprint part, the board inventory read at
  node start; `_der_step_brief`, shown as "THE BRIEF THIS STEP BUILDS TO", up to 3400 chars).
- **Menu**: `NODE_TOOLS` (+ `plan_expand`, `tool_help` on every step) + the board/media family
  when the goal or the turn is about the board; the desktop-screen family stays off a
  board step unless its goal names the user's desktop.
- **Prompt cost**: count messages and tool schemas separately. The menu budget
  is 15% of the route window. This ceiling can accommodate every tool on a
  large route even when the next decision needs only a few. The normal
  tool loop explains its closing arguments once in the system message and keeps
  the two typed fields on each function. When the menu includes `tool_help` and
  has a known board task, `_clm_menu_budget` can shorten long ancillary manuals.
  It preserves the selected tools' full guides and every retained parameter
  schema. The original registry remains available through `tool_help`.
- **Diagnosing expensive turns**. In the router's `real usage` lines group by
  `kind`. Compare `tools` and `tool_est` with the provider's `prompt` count.
  The estimate already contributes to the prompt. Cached input is also a
  subset of the prompt. Missing cache data is unknown. Count transport
  hedges separately because the losing attempt may have no usage record.
  See [the paired runs](../specs/workspace-hub/der-clm-audit.md#prompt-cost-2026-12-17).
- **Workbench**. Board lookup signatures include the result keys so a script
  can read the returned dictionary directly. The callback still checks the
  current binding and revision before dispatch.
- **Closing**: ordinary node tools take `step_done`/`step_summary`; a closing answer whose calls all
  succeed ends the node (a change first gets one more call to look at its effect).
- **Natural split**: calls of one answer that are all read-only and claim-free run side by side.
- **Result shape**: each call keeps its own head (`NODE_BLOCK_HEAD=2500`, share = 8000/n)
  so a three-search node hands all three answers on (S53).
- Writes on the item: `node_calls`, `node_call_log` (what the step did), `node_digest`
  (repeat key), `bound_stop` (the node closed at its call limit or time budget -
  `NodeResult.bound_stop`; a fact, because the model's own STATUS text replaces the bound
  words in the result), `proposed_goals` (from `plan_expand`, grafted when the step settles).
- Deadlines (`_der_tool_deadline`): run_command / run_python 630 s, browser and gather their
  own, a **long_running** tool (film, render, export, review) at least 900 s, else 90 s.

### When Workspace tools become visible (2026-12-17)

Mode, node and output restrictions set the authority boundary. CLM
budgets the ordinary presentation. Admitted board operations displaced
by that budget remain discoverable with help and available through
authorized Workbench callbacks. An ordinary request can surface a
requested deferred schema. Python nodes retain the Python interface.
Neither path bypasses dispatch checks.

The kernel prioritizes the goal, task and planner tools before D1's
candidate cap. The existing tool_choice decision uses the pre-call
snapshot. Its coding class label cannot establish Workspace operation
accuracy. On broad nodes with help, discovery uses active families,
tool requests and typed plate operations. A successful board_open
through either path supplies the plate kind and role. Explicit targets
can use loaded board headers. Priorities change as targets change.
Tools from other families remain reachable. Workbench lists admitted
callbacks with bounded signature hints and can request full help.
There is no D1 decision per Python statement.

A successful open also leaves a compact observation in the call
evidence. DER uses its existing dependency and retry history to refresh
the session view. It keeps the first and recent addresses (six total),
up to six bindings per observation and twelve header comparisons.
Links and embedded source references retain their recorded revisions.
Changed or unavailable sources require a fresh decision. Reading the
summary never acknowledges a new version, retargets a source, loads
a cold board or establishes visual quality. Independent branches do
not inherit each other's private observations.

### Replaying tool results (2026-12-17)

Both the unchanged-board repeat guard and successful write cache store
the value exposed by DispatchResult.result. The bridge envelope is
consumed once on fresh dispatch. A cache hit preserves payload fields
at the same depth for native and Workbench callers. The existing turn,
board revision, mutation, expiry and published-file guards still decide
when reuse applies. Reuse itself proves no new progress.

### Ordinary tool menus and prompt reuse (2026-12-17)

`_clm_menu_budget` selects the window-sized presentation before
deferring ancillary Workspace documentation. A tool outside the
active families can omit optional parameter prose when its registry
guide is available through `tool_help`. Required arguments, revision
guards and validation constraints remain. Code nodes use the separate
Workbench Python schema and callback path.

`run_node` adds close arguments on a private copy. With class decisions
active it puts the tools retained by every class first. Oracle still
chooses from the original candidates and may abstain. A per-call
shortlist filters the private copy without reordering the shared prefix.
This changes presentation only. It cannot authorize a tool or convert
a model answer into verification.

To diagnose cost, separate transport roles, ordinary calls, prompt
tokens, cached tokens and completion tokens. `tool_est` is an estimate
inside the prompt, not another charge. Check the d1 readiness log.
An isolated backend without lifespan startup may have no Oracle.
See the [ordinary node audit](../specs/workspace-hub/der-clm-audit.md#ordinary-node-token-audit-after-e6a2eae6).

### Progress within an execution attempt (2026-12-17)

Distinguish the attempt from the turn. The attempt measures local
observations and effects. The turn clock in `kernel/der/run.py` reads
`_der_last_progress`. A successful step, a first confirmed plate opening
or a qualifying production call can refresh it. Drawing has special
handling under the wall backstop. A Python analysis or `video_beats` read
can succeed without refreshing that clock. The diagnostic “no plan step
completed” reports the elapsed window. It does not mean the process was
idle. Dispatch and transport checks can stop an unsettled operation.

In [KR5](../specs/workspace-hub/der-clm-audit.md#kr5-unassisted-creative-review)
the split restored downstream work. The next operation timed out while
planning. For diagnosis record the last accepted progress event, tool
outcomes, finished operations and the limit that fired separately.

The existing stall window counts answers without progress. Tool calls
batched in one answer still count as one look. A productive context fold
can continue. A stall does not create a productive continuation.

* For a Workbench script with callbacks, compare the underlying observations
  before the script's narration. A repeated read of the same version with
  the same arguments does not renew the window. New observed revisions,
  distinct measurements and first assignments to declared outputs can.
  A confirmed new write survives a later exception as progress only.
* Native versioned products use the same identity. Unversioned callback
  identity falls back to target and a bounded result excerpt. This can
  miss changes outside the excerpt or count volatile output as new.
  Direct unversioned writes keep their existing credit. Pure computation
  without callbacks retains the Workbench observation fingerprint.
* The sets belong to one attempt. No tool execution, approval or replay
  decision reads them. The progress trace carries counts and categories
  without code or result text. An executable predicate selects automatic
  check closure. A descriptive brief alone uses the existing status path.

See the [38-script trace and benchmark](../specs/workspace-hub/der-clm-audit.md#workbench-progress-audit-after-84cba95b).

### Evidence at dispatch (EA1-EA4, 2026-12-17)

A node can advance coverage without establishing the final condition.
Keep three decisions separate.

* **Progress.** Goal coverage C, local predicates, script observations
  and output excerpts support planning and continuation. CLM may
  compress these views. A successful local check has local scope.
* **Comparison.** `node_executor.call_evidence` records structured
  outcomes beside calls. `kernel/der/node.py` compares settled hard
  parents at entry and exact requests at dispatch. A digest groups
  observations within the attempt. It conveys no permission. A running
  process, a missing exit code and an observed zero are distinct.
  An opaque command has unknown input dependencies even after exit zero.
  Script internals need their own observable calls for comparison.
* **Verification and delivery.** Board checks bind to the measured
  object and revision, including automatic inspections. Page layout
  findings close per returned viewport. A click probe also binds the
  action, observed selector and expected text. A matching
  revision can still have defects. Settlement refreshes head content
  facts, dropping obsolete positives. Revision, film and final delivery
  gates remain responsible for their respective decisions.

The observer has no skip path. It excludes invalid parents and stale
turn/session/project/directory/contract bindings. Reconciliation reruns
on entry after a split or retry. Loss of observations on resume means
unknown. Required checks still execute. Any future reuse decision must
revalidate live ownership, inputs and the requested scope at that
decision, including edits after comparison. Preserve independent runs.
See the [audit and dual-model measurements](../specs/workspace-hub/der-clm-audit.md#scoped-evidence-rollout-ea1-through-ea3).

## 5. Finalize — check, record, decide (`_der_finalize_step`)

Before settlement, `_der_auto_inspect` checks the last published revision.
A page check before a later edit cannot cover that edit. A single viewport
cannot cover phone and desktop. Image measurements must match the relevant
overlap scope. Skip a superseded output instead of directing an automatic
repair at a new user version. A tool's successful return only establishes that
the operation ran. The measurement determines whether the issue remains.

Order of work for one settled node (inline unless marked **lane**):

1. **Verify** — `_verify_step_result` (exit code ≠ 0 → UNVERIFIED; empty → FAILED).
   Verify failure may **split** the step (`_split_step`, width from physics after
   `_der_physics_settle`), parent held until a child wins.
2. **Commit row** — `record_commit` → **lane `memory_events`**.
3. **Edge scoring** — `_der_score_step_outcome` (**inline on purpose**: the next step's
   tool choice, AVOID header and recovery graft read it; `[DER] slow step scoring` > 0.25 s).
   Writes the fan trace and the (region, mediator) edge; FAILED → miss episode.
4. **Mediator + node record** — `_der_mediator_for` (the node's decisive call); a step
   without a record gets one here (S52); stamps outcome, domains, content summary, mediator.
5. **Goal coverage** — `mark_coverage`: a fact with its own NAME needs that name; a nameless
   fact needs one of its OWN words or a passing run after the last file change. Updates C, g;
   up to 2 ceiling facts per VERIFIED step.
6. **Links** — `DerLinkWriter.write_node_links` → **lane `memory_events`**.
7. **Physics** — `_der_submit_physics` → **lane `physics`**: EML, `ffi_caducean_update`,
   `recommend` → `fold.rec`, trajectory row, Immortus chain append. Consumers that DECIDE
   on it wait on `fold.ready` (`_der_physics_settle`): the split and the continuation gate.
8. **Envelope + progress** — `item.envelope`; TASK_PROGRESS / DER_STEP / card snapshot.
9. **Continuation gate** — when the queue is complete (AGENTIC/FULL):
   - goal contract met → no consult;
   - rec==1 (COMPRESS) → no consult, but an open required fact still gets a cover step
     (`_goal_contract_cover_step`, fixed text, max 2 pushes per fact, then BLOCKED);
   - otherwise `_der_plan_next_step` (one Brain consult) may add an `explorer_N` goal.

```mermaid
flowchart TB
  V{verify} -->|FAILED/UNVERIFIED| SPL[split / failure routing]
  V -->|VERIFIED| REC[record + coverage + score]
  REC --> LN[(lanes: commit · links · physics)]
  REC --> CG{queue complete?}
  CG -->|no| NEXT[next ready node]
  CG -->|yes| MET{contract met?}
  MET -->|yes| END[turn end]
  MET -->|no, COMPRESS| PUSH[cover open fact]
  MET -->|no| CONS[consult: next goal]
  PUSH --> NEXT
  CONS --> NEXT
```

**Failure paths**: `_der_route_step_failure` (skipped for node steps — §9) →
`_der_handle_step_failure`: `mark_failed`, `abort_descendants` (hard edges only; a soft
edge never aborts), then one of:
- **continuation** - the step stopped at its bound while PRODUCING (`_der_productive_stop`:
  `bound_stop` and a successful producing call): a same-depth child continues the work for
  ANY step, critical or not; it spends neither the repair budget nor the repair-amendment
  bound, its status words are never read as an unrecoverable cause, and it notes progress
  for the turn clock. Bounded per chain by `DER_CONTINUATIONS_MAX` (12);
- **repair** - a critical step that made nothing: `_split_step` children through
  `_der_amend_graph` (bound `_AMENDMENT_BOUND` 3) within `DER_MAX_GRAFTS` (3);
- **abort** - otherwise; the dependents were already aborted.
The held parent (`hold_split_parent`) revives its aborted dependents when a child wins.
Recovery (`_der_maybe_open_recovery`, `_der_graft_recovery_plan`) adds goal-only items.

**Streak gate** (`_der_streak_gate`, at boundaries): repeated/empty/mismatched envelopes →
replan through `_der_apply_steering`; capped at 2 fires; never when the contract is met;
never while a **blueprint part is open** (B7: the coverage arm read long production as
stuck and its re-plan replaced 9 open parts with a sketch). Its re-plan reuses the card
origin `user_steering` - read that origin as "re-plan", not as a user message.

## 6. Turn end

| Step | Where |
|---|---|
| Budget / terminal events | `_der_budget_exit`, TASK_DONE / TASK_FAIL |
| Bookkeeping | one job on lane `memory_events` (`_turn_end_submit`); folded back at the next turn |
| Answer | success → `_der_synthesize_success_outcome` → `_synthesize_response`; failure (and contract not met) → `_der_synthesize_outcome`; deterministic fallbacks for both |
| Evidence | `_der_node_record_evidence`: gather/read steps give their raw result within `_step_evidence_cap`; marked `bounded` so the prompt does not cut it again |
| Blocked facts | `_goal_contract_name_blocked` names them in the answer |
| Grade | `_der_report_run_grade` (from coverage C when a contract exists) |
| Speech | narration vs reply split, speech lanes |

The DER reply is produced whole and then sent in chunks; true streaming belongs to the
turn protocol (execution audit Phase 3).

## 7. Cross-cutting systems

```mermaid
flowchart LR
  subgraph Model calls
    RG[InferenceRouter.generate<br/>role → provider · phase gate · window cap] --> TR[transport<br/>hedge · 5xx retry x3 · reasoning resend]
  end
  subgraph Store
    AW[db.app_write] --> NW[native one writer<br/>iris_core group commit]
    RD[reads: per-thread connection]
  end
  subgraph Lanes
    LP[lane physics] --- LM[lane memory_events] --- LO[lane oracle_shadow]
  end
  subgraph Learning
    OR[Oracle shadow consumers] --- MY[Mycelium edges] --- IM[Immortus chain]
  end
```

- **One model chokepoint**: `InferenceRouter.generate` — roles (`reasoning`, `tool_execution`),
  phase gate, window cap, per-call `thinking` / `reasoning_effort` passed only to transports
  that take them. Transport: hedge after max(3 s, 2 × p90), 5xx retried to the 3rd attempt,
  reasoning-cut answers resent with ≥ 1,024 tokens of room.
- **One writer** (`backend/memory/db.py`): `app_write` → native group-commit writer;
  `app_flush` only for a reader that decides on its own write; reads on the caller's
  own connection.
- **Lanes** (`utils/durability_queue.lane`): one ordered writer per resource; work the
  reply does not need goes here.
- **Caducean physics**: Σ = (x, y, ξ, u). `recommend`: 0 EXPAND, 1 COMPRESS, 2 CONTINUE,
  3 TOPO_VIOLATION. The scheduler never reads live u/ξ; the cognitive layer may.
- **Oracle**: sorts and picks (`decision_engine`, `event_oracle`); tool_choice and web_intent
  decide, the rest stay shadow or sampled until the bar (rows ≥ 100, precision ≥ 0.90,
  ECE ≤ 0.05). See `docs/architecture/oracle.md` section 1.
- **Research memory**: `PRIOR RESEARCH` + `CROSS-CHECK` head on search results; one record
  per distinct finding (S55).

## 8. Data objects

| Object | Where | Key fields |
|---|---|---|
| `PlanStep` | `core_models.py` | step_id, description, tool (None), depends_on, criticality, expected_output |
| `QueueItem` | `der_loop.py` | step_id, depends_on (hard), soft_depends_on (order-only), tool, params, critical, approach (the brief), node_record, envelope, is_subloop, result; runtime: node_call_log, node_digest, bound_stop, proposed_goals, continuation_n, _origin_kind (direction / blueprint / discovery), _expansion (origin, proposer, why), _race_lost |
| Blueprint | `backend/workspace/blueprint.py` (a board plate) | goal, audience, concept, design, taste (seeded), parts [id, make, media, tools, details, check, after], deliver |
| `NodeRecord` | `der_loop.py` | node_type, objective_anchor, content_summary, expected_output, outcome, verified_fraction, mediator, domains, required/covered/blocked facts |
| `DirectorQueue` | `der_loop.py` | items, completed/vetoed/failed ids, split_pending, mode, streak counters |
| `NodeContext` / `NodeResult` | `node_executor.py` | see §4 |
| `Contract` / `Coverage` | `goal_contract.py` | required, ceiling, version / covered, blocked, C, g |
| fold handle | `_der_submit_physics` | ready, rec, coords |
| `ToolResultEnvelope` | `tool_envelope.py` | status, summary, wrapper, raw_ref |

## 9. Health — what is solid and what is not

**Solid (each guarded by a test that fails on the old code; live gates green):**
parallel DAG with split race (S47/S50), one writer (S42-S49), goal coverage that tells
facts apart (S51-S53, S56), cover push under COMPRESS and records for every step (S52),
node mediator (S54), per-call evidence (S53), 5xx retry, reasoning-resend floor.
Live 2026-10-05: r09 three-fact task 10/10 on the final DAG code; 15/15 coding + research
tasks across gates 3-6.

**Seams fixed 2026-10-05** (guard: `backend/tests/contract/test_der_dag_seams_contract.py`):
1. *No expectation on planner steps.* The planner emits goals only (no `expected_output`,
   a measured choice: fewer malformed plans). Node verification is therefore by outside
   evidence: the node's own status, exit codes, and `_node_failed_after_change` (a node
   that changed files and whose last run after that change failed is UNVERIFIED; a step
   that only observes failing tests is not). Facts map to the planner step whose goal
   names them (`map_to_steps` reads the description).
2. *Node failures skipped two paths.* `_der_route_step_failure` routes on the node's failed
   decisive call; `_der_graft_missing_artifacts` reads `_step_calls`, resolves file names in
   the session's project folder, and skips files a queued step still names.
3. *Dead code.* The semaphore executor (`_der_exec_steps_concurrent`,
   `_der_run_step_execution_async`, `DER_MAX_CONCURRENT_STEPS`) is deleted;
   `all_ready_items` is a read-only frontier view with the same COMPRESS fallback as
   `next_ready`; `PHASE_DOMAINS.md` names the live phase domain.
4. *Names.* `der_loop.py` uses the native rec names (EXPAND 0, COMPRESS 1, CONTINUE 2,
   TOPO_VIOLATION 3).
5. *Misread evidence.* When every required fact is covered (C = 1.0) but the reply says a
   part is missing, the reply is written once more, told that every part has evidence
   (`_claims_missing`).

**Graph growth, solid since 2026-12-08** (guards: `test_der_graph_expansion_contract.py`,
`test_blueprint_contract.py`, `test_d1_own_server_contract.py`; live: promo gate B7 made a
37.2 s 1920x1080 video end to end in 28 min, reviewed and re-exported three times):
direction node, blueprint compile, discovery expansion with soft edges, producing-stop
continuations for any step, the board inventory in the brief, the stuck gate that leaves
an open blueprint alone, the Oracle on its own GPU server (decision p50 16 ms).

**Still open:**
1. `agent_kernel.py` is ~22k lines; most of DER lives there (execution audit Phase 5).
   (Since 2026-11-11 the code is split into `backend/agent/kernel/`; the facade remains.)
2. Facts without a name use own words or a passing run as evidence - weaker than names.
3. True reply streaming waits for the turn protocol (execution audit Phase 3).
4. Long production is slow: a part has 12 calls and media steps need many continuations;
   the review loop can export an unchanged cut (B6). A failed turn's reply quotes the
   direction goal verbatim instead of summarising it.

---

## 10. Graph growth — the plan grows from what the work finds (2026-12-07/08)

Plain picture: a film crew. The producer's first list is a sketch. A director scouts the
location, then writes the shooting script - every scene, every prop, the look - and the
crew shoots from the script. When a crew member finds something the script missed, they
add a scene; when a shoot runs long but is getting footage, it continues the next
morning instead of being cancelled. Before this, the DAG could add a step only to repair a
failure.

```mermaid
flowchart TB
  P[planner sketch] --> D["direction node<br/>(creative board turn)"]
  D -->|craft notebooks · board_read/view · seed| BP["board_blueprint op=write<br/>detail standard → fix list or plate"]
  BP -->|"_der_graft_blueprint<br/>(when the step settles)"| PARTS[part steps, after = part edges<br/>critical · brief = design system]
  PARTS -.supersede.-> P
  N[any node] -->|plan_expand goals| EX["der_expand_graph<br/>after = hard · before = soft"]
  PARTS --> R{stopped at its bound<br/>while producing?}
  R -->|yes| C[same-depth continuation<br/>no repair budget · progress noted]
  R -->|no, made nothing| RP[repair split, DER_MAX_GRAFTS]
```

| Piece | Where | Role |
|---|---|---|
| Soft edges | `QueueItem.soft_depends_on`, `DirectorQueue._deps_met` | An order-only edge: wait until the step settles (done, failed or vetoed); its failure never aborts the waiter |
| `der_expand_graph` | `der/run.py` | Grafts goals: `after` = hard deps (default the proposer; pending steps allowed; a batch's own part ids resolve), `before` = soft deps added to steps not started; duplicate and cycle refusal; bounds 4 per step / 12 per turn (blueprint: its own 12); refused after the turn's card settled; logged `kind=expand` with origin, proposer, why |
| `plan_expand` | tool on every step; recorded in `der/node.py` `_execute` | The node records proposals on its item; the loop grafts them on its own thread when the step settles (`der_settle_proposals`) |
| Direction node | `der_seed_direction` at queue build (`creative_turn`: board-relevant + a creative noun; `IRIS_DER_DIRECTION=0` off) | Step `direction` first, the planned roots wait for it softly; its brief starts with the media tool catalog |
| Blueprint | `backend/workspace/blueprint.py`, tool `board_blueprint` (catalog, seed, write, read) | One schema for every medium; the detail standard (3+ concrete details per part, a check that names a look tool, real tools, no loops, a delivery part) returns a fix list instead of storing a vague plan; parts accepted as a list, a JSON string or an object |
| Compile | `_der_graft_blueprint` | Each new part one step (critical, `_origin_kind` blueprint), the design system the brief of every open step, the sketch steps not started vetoed as superseded (and anything that needed one hard); the writing step's loose `plan_expand` goals give way |
| Board inventory | `blueprint.inventory`, `_der_step_brief` | A part starts knowing the content plates (address, kind, title) and the media made so far; plan cards are not content (`board_read` keeps them in `keel:plan`) |
| Taste | `lib/workspace/craft/_taste.md`, `op=seed` | One option per axis + a lens per medium from a recorded seed; the seed and taste go into the export lineage |
| Continuation | `_der_productive_stop`, `_der_handle_step_failure` | See §5 failure paths |
| Oracle home | `backend/agent/d1_server.py` (:8094, GPU, `IRIS_D1_SIDECAR` / `IRIS_D1_GPU_LAYERS`) | d1 no longer borrows the chat-model slot; started at boot, spared by the orphan sweep |

Measured path (promo gate, one prompt + the B1 hint): A13 plan grew only by repairs →
A14 direction node grew it by discovery → B2 blueprint compiled, 2 of 8 parts (no
continuation for non-critical steps) → B3-B6 each trace fixed one seam (loose goals vs
blueprint, bound words lost, terminal reading, plan cards as content, scripts as checks,
one clip per call) → B7 a finished, reviewed video.

## Review and delivery across DAG boundaries (2026-12-18)

A part ID identifies its owner. A dependent waiting on the proposer can
receive a refinement in its brief before it starts. A bounded fact check
counts as pending work when coverage steering runs. The ordinary failure
and topology guards remain independent. The shared work view reports
state without a blanket instruction to repeat verification.

A native board node sees a bounded names-only listing when the active
project and working directory agree. Native and Workbench media callbacks
carry tool-produced sheets into the next model turn. One batch may include
up to six independent inspection sources. A new batch replaces old views.
Receiving a tool result does not establish that the agent understood it.

Keep file delivery, probe coverage and creative acceptance separate.
A checked export is tied to the design and export heads and file stamp.
An incomplete probe cannot clear a prior complete review. Overlay geometry
uses top-left coordinates, while text layers have their own anchor.
Container margins alone do not establish that visible ink was clipped.

Known discrepancy in KR5: a matching, checked export existed while
coverage still reported orientation and file delivery open. The final
text claimed completion while `turn.end` reported an error. Inspect
the export receipt, open facts, terminal status and final text together.
The narrative cannot override the recorded outcome. The run did not
establish why coverage failed to consume the receipt.

[Recorded trials, replay command and unresolved checks](../specs/workspace-hub/der-clm-audit.md#kr3---recorded-trials-and-offline-replay-2026-12-18).
