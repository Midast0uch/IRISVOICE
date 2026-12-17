# DER and CLM across Workbench and Workspace

2026-12-17 · Source baseline `63cbaa25` · Audit only

**Recommendation.** Keep the DAG, its scheduler and independent verification. Rework how
IRIS constructs the next model request after a change of step, retry or continuation.
Decide separately what work is ready, which operations can safely overlap, and what
evidence the next call needs. One logical assistant can use several calls without
introducing separate agents or sharing every message. See also the
[production lifecycle audit](lifecycle-audit.md).

## What the graph means

DER stands for Director, Explorer, Reviewer. These are roles. Explore, implement,
verify is a useful way to describe a task. A task may loop through those activities
inside one step, distribute them over several steps, or require only one of them.
The Reviewer can inspect a proposed step before it runs. Verification of the result
is a separate operation. Neither requires a dedicated model call in every case.

```text
request → plan and constraints → Director selects ready work
                                    ↓
                          preflight review ↺ refine or veto
                                    ↓
                    execute → tool results ↺ next call
                                    ↓
                     settle proposals and assess outcome
                       ↓            ↓              ↓
                 release edges   recover       stop or report
                       └────────────┴──→ Director
```

| Unit | What it owns | When it changes |
|---|---|---|
| Conversation | User history, access to stored results, Workbench process while alive | Can span turns. A process can expire independently. |
| Turn | One request, plan, budget, cancellation, updates and response | Can contain many ready nodes or take a direct route. |
| DAG node | Goal, dependencies, evidence and settlement | Can dispatch a fixed tool directly or run a model loop. |
| Execution attempt | One invocation of the node loop with messages and a CLM view | A retry or fallback can start another view under the same step ID. |
| Inference request | The rendered messages, tool menu and output allowance for this call | Several calls can use the same evolving view. A call in flight cannot see future edits. |

Context continuity here means the next call can use prior observations, decisions,
constraints and unresolved checks. It never depends on access to hidden reasoning.

## Lifecycle at the audited revision

Source locations below are relative to `backend/agent/` unless otherwise marked.

1. **Entry.** `kernel/turn.py:1810–2080` guards the active turn, prepares the planning
   context and selects a plan or direct reply. `kernel/context.py:151,459,553–695`
   restores conversation context, resolves windows by role and maintains context
   readings. A dropped direct-chat history segment can leave a history reference.
   This does not restore an executor's message list on a later turn.
2. **Plan.** `kernel/planning.py:14–23,853–892,1300–1338` converts ordinary plan
   dependencies into edges. Missing or empty dependencies normally chain to the
   preceding step. Explicit start permits independent work. A qualifying new film
   can enter through a single initial step. `kernel/der/run.py:283–398,467–575,963–1036`
   builds the queue, seeds direction when appropriate and can later graft parts.
   A native blueprint and a free-writing plan can yield different topologies.
3. **Readiness.** `der_loop.py:631–692` excludes active, held and settled items. Hard
   inputs require completion. Soft edges wait for settlement and can survive failure.
   `kernel/der/run.py:1388–1418` settles a finished node first or starts ready work.
   Graph readiness alone guarantees neither simultaneous model service nor safe writes.
4. **Before execution.** The kernel gathers neighborhood and node information,
   bounds the working signal and consults the Reviewer when present
   (`kernel/der/run.py:1464–1782`). `der_loop.py:1129–1165` can use heuristics when
   maturity or relevant contracts and warnings are absent. Review errors fall back
   to pass. A veto is recorded separately from an executed tool failure.
5. **Dispatch.** `kernel/der/node.py:1735–1785,3583–3767` enters the execution phase,
   acquires applicable resource claims and runs the step with transient retry handling.
   A preselected tool with a bridge can run directly. A goal without a tool normally
   enters `_der_run_node`. Earlier queue results are collected from other items that
   have a result, in queue order. This is wider than the declared predecessors and
   is a snapshot taken before the loop. A concurrent sibling may finish later.
6. **Model view.** `kernel/der/node.py:2677–2697,3292–3329` supplies the task,
   evidence, parent, review feedback, available tools, brief and optional CLM hooks.
   `node_executor.py:1152–1176,2066–2108,2290–2305,2468–2545` constructs a fresh
   message list and ContextView per invocation, protects the opening messages,
   appends tool exchanges and renders for each inference through the router. A
   view failure falls back to that invocation's message list.
7. **CLM during execution.** With offload enabled, `kernel/der/node.py:1115–1180`
   records eligible formatted results over 2,500 characters using
   `backend/conversation_store.py:870–1009`. Read tools and excluded calls such
   as recall have different treatment. A cut row cannot guarantee exact expansion.
   `node_executor.py:755–831,2130–2305,3071–3086` applies ordinary clipping and
   budget-dependent offload separately. A readable reference can restore a stored
   result. That guarantee covers what was recorded, after formatting. It cannot
   recover facts omitted before recording, an unrecorded edit or an entire prior view.
8. **Settlement.** `node_executor.py:630–681` builds a summary, actions, bounded
   output and available references. `kernel/der/node.py:3565–3581` retains the call
   log and returns the step result. `kernel/der/run.py:1409–1418` processes proposals
   before post-step handling. Proposal acceptance and successful verification are
   separate events. `kernel/der/finalize.py:264–397,828–840,1052–1082` routes
   outcomes, bounds evidence and can accept a successful Workbench harness check
   directly. Other results use the verifier and applicable repair checks. A completed
   dependency alone does not certify that the project meets the user's request.
9. **Recovery and feedback.** Failures can travel through
   `kernel/der/recovery.py:1450–1915` or the failed-verification branch in
   `kernel/der/finalize.py:1140–1235`. Separate transport trouble from semantic
   failure. Weak unverified evidence alone does not justify a race. The kernel
   waits for relevant physics at decision points, submits updates on the ordered
   lane and may consult for more work (`finalize.py:1537,1864,2019–2073`).
   Steering, suspension and graph amendments live in `recovery.py:361,713,902,1136`.
10. **Exit.** `kernel/der/run.py:1915–1949,2164–2202,2295–2403` stops unsettled work,
    records outcome and budget evidence and selects partial or success reporting.
    `kernel/der/report.py:695–841` and `kernel/turn.py:2403–2489` return bounded
    evidence to the conversation. Durable project files, board versions, conversation
    results and memory references have different lifetimes. Reopen must check what
    currently exists. A retained conversation ID cannot certify an unchanged project.

## Where continuity breaks

| Boundary | Evidence and consequence |
|---|---|
| Parent → split child | `kernel/der/physics.py:833–886` stores prior summary, gathered evidence, parent and remaining work. `run.py:1606–1652` assembles a node record into `coordinate_signal`. The normal goal path at `node.py:2863,3300–3321` does not read this field. `evidence.py:211–218` identifies the same disconnect. Other excerpts, memory and parent text may still carry a fact. Never assume every recorded fact was delivered. |
| Native plan → recovery | Blueprint grafting sets origin, tools, output and spec separately (`run.py:364–369`). The explicit copy of the full part metadata in this split path is conditional on a truthy `_part_output` (`physics.py:879–886`). Native goals can carry an ID in their spec without an output string (`backend/workspace/blueprint.py:833–844`). Check this path separately from free writing. Exposure established by code, no attribution to a particular failed film. |
| Attempt → retry | `node.py:1763–1767` retries the callable. `run.py:1889–1906` re-enters step execution. Prior gathering skips the item itself. A new invocation can therefore have a live artifact and no prior conversation about it. Inspect committed side effects before replaying. Transport resends within one call are distinct. |
| Earlier evidence → next prompt | `kernel/base.py:105–121` caps per-step results. `node_executor.py:1154–1175` clips the original task, brief and combined prior results. The combined block keeps head and tail. A crucial dependency in the middle can disappear while an unrelated completed result survives. Neither clipping nor filtering needs a full context window. |
| Workbench → normal tools | `node.py:3334–3366,3456–3549` can rerun with the original normal context after a code attempt. Its new message list does not inherit the previous attempt's exchanges. Files, variables or external effects may already have changed. |
| Workspace → next observation | `node.py:1339–1354` reads inventory at node start. A shared design update can refresh waiting nodes (`run.py:475–505`). Running prompts do not subscribe to client broadcasts. On a new screenshot, `node_executor.py:436–443,3323–3332` replaces older image-bearing messages. This can remove earlier reference imagery and accompanying text from that view. Review must reopen exact revisions when comparisons matter. |

### Workbench

The process is conversation-scoped while alive (`workbench/manager.py:1–6`).
The worker executes in one Python namespace (`workbench/worker.py:44,551,623`).
The client serializes requests (`workbench/client.py:468–508`). DER also exclusively
claims Workbench for a code node, taking browser first when both are needed. Splitting
two tasks that both need that namespace can add waiting with no interpreter overlap.

The seed includes task, goal, steps, memory and files when admitted. The `steps`
variable receives the same earlier excerpts collected by DER. The code prompt keeps
300 characters per earlier result and points to “full text: steps”
(`kernel/der/node.py:378,522–545,3497–3499,3610–3626`). That means a fuller excerpt,
with no guarantee of original bytes. Recheck the file or stored tool reference for
exact evidence. Write-class and detected post-change steps route to regular tools
(`node.py:397–428,496–520`). A continued coding task can cross that boundary.
Check file content, diff, command, exit status and test target against the same revision.

### Workspace

The board already holds shared objects and versions. `backend/workspace/board_service.py:350–360`
increments the project revision. `backend/api/board.py:625–644` broadcasts to clients.
The blueprint supplies intent and inventory, and composition resolves actual inputs.
The brief, the scheduled step, the producing node, the resulting object and its revision
are different identities. A replacement can have the same producer and a different ID.
An intentional old pin should remain fixed. A changed live dependency calls for review.
Many tool calls on one node can still yield a poor composition. A longer window alone
cannot establish geometry, occlusion, timing or artistic quality.

## What the recorded runs establish

### Workspace

Recomputed from local `D:/IRIS/scratch/alone/fieldwork/iris-{611,612,613,614}-studio-ds.out`.
Counted complete `EVENT context:usage` readings with active views and positive limits.
For each reading, the kernel reports the fullest active view by window fraction and
sums set-aside counts (`kernel/context.py:55–66`). Each reported window was 1,000,000
tokens. These are IRIS telemetry estimates. They do not establish provider capacity.

| Run | Starts / settled | Readings | Max simultaneous views sampled | Highest now_tokens | Highest now_tokens / limit_tokens | Answer length retries |
|---|---:|---:|---:|---:|---:|---:|
| 611 | 7 / 7 | 70 | 4 | 44,992 | 4.8% | 3 |
| 612 | 3 / 3 | 15 | 1 | 36,296 | 4.0% | 1 |
| 613 | 3 / 1 | 4 | 2 | 13,684 | 1.9% | 0 |
| 614 | 3 / 2 | 27 | 2 | 80,932 | 8.6% | 3 |

All 116 readings showed zero set-aside units. Cumulative spend can exceed a window
by counting successive calls. These samples do not support CLM eviction as the
primary explanation. They cannot rule out ordinary clipping or unsampled events.
613 was manually stopped for incorrect assignments. 614 launched at `84264b08`
before the pending-brief and removed-object fixes. Earlier runs used other builds.
The trials were isolated and are not a controlled comparison of graph shapes.

**614 timeline, local clock.** Direction finished at 10:51:17. The scene and music
started together. The score settled 273.9 seconds later. The scene remained on the
critical path. At 11:22:20 a read timeout triggered a retry of step 3. The nearest
single-view readings either side were 80,932 and 38,210 tokens. At 11:22:30 the loop
opened the blueprint and replacement scene together. The smaller view is consistent
with a new attempt. The logs cannot identify a particular forgotten fact. The last
successful render at 11:22:57 preceded turn end at 11:32:57 by exactly 600 seconds.
This matches the default stagnation interval (`run.py:128–158,1359`, `node.py:2848–2858`).
Without a specific budget event this attribution remains provisional. A transport
length retry at 11:29:24 occurred inside that interval. The scene remained unsettled,
the shots, edit and finish never started and the run reported incomplete at 2,579 s.
There was no editor node in this trial to blame for a bad scene handoff.

Two tool-model calls lasted 360.94 and 478.81 seconds and ended in invalid tool
requests. Their combined 839.75 seconds describe call duration, not recoverable wall
time. Parallel overlap, transport retries, ineffective edits, missing context and
visual judgment require separate measures. No hidden model reasoning was examined.

### Workbench

Recomputed from the result JSON files referenced by
`evals/results/wb_gate-20261122-*/blocks.json` for the five IDs below. Each arm ran
c08, c10, c12 and c15 three times each. Times are median `reply_s`, excluding speech.

| Gate ID | Pass off / on out of 12 | Seconds off / on |
|---|---:|---:|
| 125231 | 12 / 11 | 57.05 / 49.00 |
| 134829 | 12 / 12 | 54.55 / 48.75 |
| 143106 | 12 / 12 | 40.85 / 37.60 |
| 145643 | 12 / 12 | 34.05 / 31.25 |
| 164917 | 12 / 12 | 28.35 / 33.40 |

In 164917, iterating to green fell from 49.5 to 25.8 s while adding a method to
a long class rose from 24.5 to 38.9 s. These historical gates varied Workbench
availability. They do not isolate which nodes used it, graph width or context reuse.
Do not pool builds or infer a universal routing rule from these differences.

## Decide what to split

DER already has distinct forms of expansion. Preserve their different completion rules.

| Operation | Completion rule | Use when |
|---|---|---|
| Planned or discovered parallel branches | Join on all required dependencies. Order-only edges can tolerate missing outputs. | Independent outputs are all needed and can be produced safely. |
| Same-depth continuation | One successor resumes productive work after a bound, subject to progress checks. | The objective remains valid and the next action follows directly from observed work. |
| Alternative recovery paths | The first verified child can resolve a held parent. Otherwise wait for settlement and take a completed child if available. All failures fail the parent. | Alternatives solve the same problem and losing attempts cannot corrupt a shared artifact. |
| Independent verification | Evaluate the exact candidate against the original acceptance evidence. | A fresh assessment reduces anchoring or an external check can decide directly. |

See `der_loop.py:796–865`, `kernel/der/physics.py:111–192,673–707` and
`kernel/der/finalize.py:1140–1235`. The graded width function delegates low
verification coverage (at most 0.25) to the magnitude of u, permitting three at low
magnitude. Above that it returns one. A productive continuation forces one at the same
depth. These are recovery controls. They do not estimate whether planned branches
read overlapping inputs, share a writer, or cost more to reconstruct than to continue.

**A separate decision is when to keep context.** With default progress settings,
`node_executor.py:2468–2492` attempts shrink before evaluating the 60% fold threshold
or low answer room after tool use. The stall and backstop paths are separate
(`node.py:1293–1337`, `node_executor.py:3412–3456`). The shrink threshold depends on
answer reserve and margin. A fold can precede pressure-driven eviction. Measure the
actual stop reason before tuning either. A productive continuation currently preserves
selected state and creates a new view. It does not resume a suspended inference.

**Suggested decision order, independent of lens.**

1. Keep an explicit dependency when one result determines another. Preserve separate
   graph steps for progress and verification even when they should share evidence.
2. Keep one writer when operations share a mutable file, interpreter, browser session
   or board object. Two independent hypotheses may be evaluated on immutable copies.
   Only reconcile a winner against the current project. Never race irreversible effects.
3. For closely coupled work, carry the last verified baseline, the relevant change,
   observed failure, rejected alternatives and the next unresolved check. Examples
   include edit → failing test → correction and camera → preview → placement adjustment.
   A small task can stay in the same loop. A new view can recover just those facts.
4. For independent reads, calculations or outputs, allow overlap when the time saved
   on the critical path exceeds extra waiting, rereading, integration and conflict
   costs. A score can run beside geometry once duration is settled. A score locked to
   changing cuts still depends on timing. Two names in a plan do not prove independence.
5. Give independent verification the request, exact candidate and criteria, withholding
   the author's self-assessment where possible. Report remaining uncertainty explicitly.

## Ripple map and failure cases

A tracked Python search for seven central entry points (DirectorQueue,
_der_run_node, _der_finalize_step, _execute_plan_der, _der_split_width,
_der_post_step, _der_take_finished) matched 133 files, including 108 with test in
the path. This is a textual exposure estimate. Neither direct dependency count nor
runtime coverage follows from it.

| Surface | Preserve if DER changes | Edge case to reproduce |
|---|---|---|
| Planner, Director, dynamic expansion | Stable node IDs, hard and soft edges, bounds and cycle checks | User revises direction as a join becomes ready. No stale start, duplicate or deadlock. |
| Reviewer and permissions | Review reason, tool scope, project and session isolation | Veto before execution. A resumed attempt must not reuse expired authority. |
| CLM and conversation store | Role budget, protected goals, paired tool calls, source identity and explicit missing references | Write pending, reference pruned, recalled content stale, smaller model window, history forgotten. Re-read safely or surface missing evidence. |
| Workbench and tools | Browser-before-Workbench claims, cleanup, exact diff, interpreter lifetime | Workdir changes, process dies, script times out after writing or a user edits the same file. Reconcile before replay. |
| Workspace and board | Object ID, actual version, part binding, deliberate pins, comments and undo | Removed object replaced under the same part, ambiguous source, changed dependency mid-render, intentional overlap. Keep unaffected work intact. |
| Parallelism and recovery | One settlement per node, winner selection, no duplicate side effects | Both alternatives finish together, all fail, one loses after writing, retry after unknown acknowledgement. Cancellation alone cannot undo a write. |
| Phase scheduling and physics | Separate resource admission from cognitive split choices. Retain ordered writes and wait where decisions depend on them. | Delayed physics result, cold storage, exclusive claims, router contention or disconnected user. No live u/xi read in the phase scheduler. |
| Verification, learning and memory | Distinguish attempt, execution, completion, verified outcome and user acceptance | A retry can yield several observations for one node. Avoid counting them as independent verified successes or learning from canceled output. |
| Events, UI, voice, resume | Existing event shape, progress identity, user steering, honest partial responses | Late result after cancellation, old turn updates a new card, speech declares success after a failed check, restart with missing files. |

## Rework decision and how to test it

**First choice.** Keep the scheduler and graph. Rework the point where the next
attempt obtains evidence. Use existing IDs, records, artifact revisions and CLM
references. Prefer declared inputs and unresolved checks over unrelated excerpts.
At action boundaries reconcile what actually changed. Make changes discoverable
without copying every sibling transcript into every call. Avoid a second graph,
permanent agent identities, mandatory model reviews and lens-specific recipes.

**Compare before replacing.** Hold model, permissions, starting revision, task,
resource conditions and acceptance checks fixed. Alternate order and separate cold
and warm runs. First compare today's evidence transfer against restored evidence on
the same graph. Next vary overlap with the existing parallel switch, holding the graph
constant. That switch serializes scheduling but still creates new contexts. Finally
compare one evolving view with distinct views on the same dependent work. Changing
all three at once makes a speedup uninterpretable.

For both a coding repair and a creative revision, capture which exact input reached
each attempt, first usable output, verified final result, unrelated changes, duplicate
reads and writes, retries, elapsed critical path, claim wait, model service, tool time
and tokens. Include a user edit, cancellation, cold resume and a missing reference.
Use hidden project tests and independent visual assessment. Keep user constraints
fixed while allowing different valid approaches. A faster failed result loses.

**Full replacement becomes reasonable** if the current queue cannot represent required
dependency, cancellation or ownership semantics safely, or controlled runs still show
material scheduling cost or correctness loss after evidence continuity is restored.
Require a concrete failing trace first. Compare old and candidate scheduling decisions
on recorded events without replaying writes. Migrate one boundary at a time behind
the existing kernel facade, keep a rollback to the previous path, and verify both
domains before retiring it. The present measurements do not establish that need.

## Verification and limits

Existing, unmodified suites at the audit baseline, run with Python pytest:

- 134 passed, one warning, in 43.62 s. Behavioral suites for CLM offload, pressure
  re-stretch and composition state. Contracts for Workbench round 5 node, round 4 W3,
  CLM record/expand, DER DAG seams and blueprint.
- 23 passed in 12.42 s. Contracts for DER fold forward, graph expansion and parallel
  nodes, including dependency ordering, exclusive access, cancellation and split races.

These tests establish existing behavior. They do not demonstrate an improvement from
a proposed architecture. No runtime, test inputs, production boards or model settings
were changed. No new paid model trial or release assessment was performed.
