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

## Execution boundaries, 2026-12-17

The preceding section describes the original audit. The following results came
after implementation. Keep the existing scheduler. An independent reader can
overlap another reader. A mutation that depends on a read must observe its
revision even if the reader ran in a different context. A model can pick its own
decomposition, media, layout and order within those dependencies.

### One change at a time

1. **Evidence.** Project the same two inputs into an empty continuation, the
   existing `_gathered_by` → `_der_node_evidence` path, or a retained ContextView.
   Use `context_gauge.estimate_tokens` on the rendered messages without a tool
   catalog. Counts below are estimates for the boundary alone. A fresh view
   contained neither input. Both other approaches retained both short inputs
   when comparing text after trimming surrounding whitespace. The record trims
   a trailing newline, so use the original file for byte comparisons.

   | Inputs | Fresh | Record | Retained view |
   |---|---:|---:|---:|
   | c15 original roman.py and test_roman.py | 11 | 253 | 253 |
   | Night desk v2 and measured 390px viewport width report | 11 | 155 | 154 |
   | c12 ledger.py | 29 | 753 | 2,167 |
   | 614 scene obj:59ebd4c5ce89@v1 | 29 | 753 | 3,804 |

   For the two larger sources only the retained view carried the last 60
   characters. The record retained both the address and the first 60 characters.
   A retained view helps when the next step needs detail from the same source.
   Recheck the revision first. A bounded excerpt cannot prove a missing detail.
   These are controlled projections, not live model comparisons.

2. **Overlap.** Run the existing parallel-node fixture with the same three
   300 ms actions, using off/on/on/off order. Keep its phase admission and
   queue, vary only parallel starts. The interval from first work start to last
   finish was 1.299–1.301 s for a chain in both modes. Two independent steps
   followed by their join took 1.300–1.301 s serialized and 0.800–0.801 s
   parallel. No join started before its last input. With an exclusive browser,
   parallel mode took 0.903–0.904 s and still serialized browser operations.
   The fixture uses timed bodies and stub settlement. These timings include
   admission between starts and exclude planning and synthesis.

3. **Real turns.** The default backend reached health 200 but its restored
   local route refused connections. The d1 check on port 8082 failed. Use the
   previous fieldwork harness with a private configuration and OpenCode Go
   DeepSeek v4.1 Flash in both roles. This exercises the WebSocket, kernel,
   Workbench and tools with lifespan off. It does not exercise packaged startup,
   the local Oracle or all durable learning lanes. Turn time ends at turn.end.
   Sums of logged model durations and usage are per turn, distinct from the
   context estimates above.

   | Fieldwork run | Turn s | Model s | Prompt / completion tokens | Independent outcome |
   |---|---:|---:|---:|---|
   | der-917-c15-ds | 107.93 | 29.81 | 40,089 / 2,445 | 10 hidden passes |
   | der-918-c15-ds | 47.57 | 33.37 | 23,753 / 2,349 | 10 hidden passes |
   | der-919-c15-ds, serial | 53.43 | 35.29 | 26,834 / 2,997 | 10 hidden passes |
   | der-917-pagefix-ds | 110.52 | 61.73 | 194,147 / 4,823 | v3 fits both viewports |
   | der-919-pagefix-ds, serial | 49.82 | 22.43 | 132,476 / 1,324 | text present, overflow missed |
   | der-920-pagefix-ds, serial after inspection fix | 78.36 | 38.47 | 281,462 / 3,607 | v4 fits both viewports |

   The first two coding runs used the original c15 task and files, one Workbench script,
   one file write and one pytest command. The first request rendered the project
   root plus a full stop as `..`. Two parent reads failed, then a directory
   probe and two current reads succeeded. Quoting the root before punctuation
   removed the ambiguity. The second run read both files directly. The write
   completed about 42 s and 35 s into the respective turns. The pytest command
   alone took 54.623 vs 3.454 s and its verbosity differed. Do not attribute the
   whole improvement to the path fix. Workbench reported zero claim wait.
   With parallel starts disabled, the third run used two scripts and edit_file.
   It passed the same checks. The model chose its own actions in every run.

   On the board, s1 ran six scripts, s2 edited the page and a dynamically
   added x3 repaired overflow. Writes landed after about 45 s and 81 s. Independent Edge rendering of saved HTML found
   1,424 px document width at v2. At v3 it matched both 390 and 1,280 px.
   The mobile image showed the requested line immediately below the heading,
   with the original hours and seating text still visible. This verifies an
   editable page revision. It establishes no film-quality or aesthetic verdict.

   The serial page run chose one node. Its successful page_check was on v2.
   It then changed the body with board_update. Both saved revisions measured
   1,424 px wide at both viewports. The engine previously skipped inspection
   if the address appeared anywhere in the check log. Replaying those exact
   revisions now measures v3 and proposes a v3 repair. Apply the same ordering
   and version rule to image exports, retaining their overlap scope. A check
   of a single size cannot cover both phone and desktop. Graph shape changed
   between the live runs, so the times do not isolate the scheduler.

   The final serial trial used three Workbench scripts, then a page edit. The
   automatic v2 inspection found one defect and x3 repaired it in two edits.
   The final page_check ran against v4. Independent Edge renders measured 390
   and 1,280 px respectively, with the original content intact. The mobile
   screenshot was also reviewed directly. This differs from the v2-check/v3-edit
   ordering verified by replay. The live trial confirms the end result.

   Prompt traffic remains expensive. In the last run ten consecutive tool
   requests carried 25,384 to 27,595 input tokens apiece. These totals include
   repeated context. They are neither unique data nor simultaneous occupancy.
   The existing menu budget is 15% of the route window. The million-token route
   leaves room for every schema even when the next decision needs few. Keep
   discovery and creative choice intact when comparing menu changes. These
   timings do not justify dropping tools across lenses.

### Ripple checks and limits

- Two readers of one temporary file raced to replace it. One succeeded, the
  other was refused. Reopening allowed correction. Deletion stayed deleted.
  A second external edit originally returned cached success. With the stored
  publication stamp, the real bridge returned `stale_input` and preserved it.
- A board edit during a derived write prevented the output upsert. A separate
  plate edit left work usable. Reopening advanced a subsequent edit to v3.
  An old read on one required edge, or conflicting stamps on two edges, stopped
  fixed-tool writers on both surfaces. A switch to another project canceled
  the attempt and switching back did not revive it.
- Dropped the reply after actual temporary board_add and write_file calls.
  Both exact retries returned partial_success without a second dispatch.
  Reopening the store showed one new plate and the intended file. This proves
  persistence of the artifacts. Receipts expire with the queue. A restarted
  process must inspect the output before continuing.
- Cold restart used three processes with one temporary project. The first
  saved v1 and seeded one Workbench step. The second wrote v2 and changed the
  file. A third process read v2 and the edited bytes. Its new interpreter
  received zero prior steps. The in-process pause/resume latch is separate.
  DirectorQueue is constructed from the plan at entry. No persisted queue
  restores a pending command on boot.
- Replacing a two-step plan originally dropped the second step's dependency
  and check. A second replacement reused steer-1 and steer-2. After remapping,
  the second pair was steer-3 and steer-4, with the edge, placeholder and check
  intact. A cycle and an unknown predecessor both left the valid queue intact.
- The 614 split carried the same part and an independent copy of its stamps
  and pending receipt. Keep ordinary joins separate from split winner selection.
  A canceled attempt cannot undo an already completed side effect. Different
  arguments, raw process writes and independent external systems remain outside
  exact replay suppression.
- No routing, mandatory review, lens sequence, new memory store or extra graph.
  The live cases do not isolate model quality by overlap or view strategy.
  Repeat under matched warm and cold conditions before changing the scheduler.
  Roll back in reverse commit order. The existing IRIS_DER_PARALLEL=0 switch
  serializes node starts only.


## Prompt cost, 2026-12-17

Serial DER, independent projects, OpenCodeGo DeepSeek v4.1 Flash in both
roles. The fieldwork harness exercises the real WebSocket and tools without
desktop startup. The local d1 server was offline. Compare turn reply time,
excluding speech. The route can choose a different plan on every run.

| Task and run | Calls with usage | Prompt | Completion | Reply seconds |
|---|---:|---:|---:|---:|
| Workspace page 920, baseline | 17 | 281,462 | 3,607 | 78.36 |
| Workspace page 921, shorter menu | 20 | 201,501 | 4,730 | 117.40 |
| Workspace page 922, lookup result keys added | 14 | 159,019 | 4,403 | 90.33 |
| Workspace page 923, loopback change | 10 | 71,408 | 2,795 | 51.00 |
| Workbench C15 919, baseline | 8 | 26,834 | 2,997 | 53.43 |
| Workbench C15 922, revised menu | 6 | 15,223 | 1,546 | 35.03 |
| Workbench C15 923, loopback change | 6 | 15,683 | 1,364 | 23.42 |

Ten ordinary tool calls accounted for 264,291 of 281,462 page input tokens.
The first included only 4,635 message characters. Serializing the same 67-tool
registry with closing fields before and after the change reduced the page menu
from 83,447 to 61,802 characters. Names, order and the active guides matched
for page, scene, video, image and blueprint tasks. All four shortened page
manuals were retrievable via `tool_help`. The comparison isolates menu size.
Changes in total calls, output length and elapsed time also reflect agent choices.

Run 921 spent eight scripts on one lookup. Workbench now shows the dictionary
keys beside board lookup signatures. Run 922 used three scripts. Its seven
ordinary calls had 69 tools. Of all 159,019 input tokens, 123,392 were reported
cached. The baseline has no cache breakdown. Transport sent two extra hedged
requests in 922 and three in 921. Only winning responses report usage here.
Do not infer billed cost from the table.

### Local decision latency

A failed d1 load clears the decision engine's load guard so the next
decision can recover. With nothing listening at 127.0.0.1:8094, three
consecutive warm-client loads took 2.035, 2.063 and 2.020 seconds on Windows.
Changing only the models probe's TCP connect timeout to 100 ms gave 0.114,
0.103 and 0.103 seconds. All six correctly returned unavailable. The read
budget stays five seconds. A slow connection can miss one decision and
retry on the next. This does not measure a healthy d1 server.

C15 runs 922 and 923 each had eight misses, six responses and no hedges.
Summed router time fell from 23.55 to 19.60 seconds. Both passed 10/10
hidden checks. Page 923 had eleven misses, no hedges and 39,552 cached
input tokens. Inspection found one defect on revision 2 and zero on 3.
An independent Edge render confirmed that revision 2 measured 1,424 pixels
wide in both viewports. Revision 3 measured 390 and 1,280 respectively,
kept the existing copy and put Open daily below the heading. Probe work
can overlap. Multiplying miss counts by probe time overstates the savings.

The Wave 2 tool server suite has four failures reproduced with the d1 change
removed. The 26B GGUF is missing and the local tool, provider and vision
bindings differ from the fixtures. No user configuration or tests changed.

## Full promo trace, 2026-12-17

The input was a 44-second reference sampled every two seconds and its
demuxed AAC audio. No prior project assets were supplied. The fieldwork
harness used the real agent, WebSocket and board. It bypassed desktop
startup, so the native ledger was unavailable. The evidence below comes
from router, dispatch, scheduler and transport logs and the persisted board.
GPU d1 served decisions. It did not author or validate the film.

| Run | Seconds | Router input | Router output | Observed result |
|---|---:|---:|---:|---|
| 611, prior brief with original score | 4,295 | 1,574,713 | 441,040 | Watch it change, multiple sets and closing reveal |
| 924, current defaults | 1,228 | 1,807,409 | 78,014 | Reference and music studied. Board stage initially offline. Workbench s3 did not settle within 600 s. |
| 925, shorter brief, stage online | 782 | 33,243 | 12,318 | Blueprint only. Separate transport responses spent 8,218 and 24,602 reasoning tokens with no usable answer. |
| 926, tool-call reasoning disabled in isolated process | 871 | 5,279,465 | 37,375 | 44 s silent comment clip, no restyles or board reveal |
| 927, corrective turn on 926 | ~556 | 1,861,961 | 39,531 | Stopped manually after 26 successful scripts named Measure underline extent. Missing outputs kept the loop in exploration. |
| 928, native menu on 926 | 46 | 63,770 | 3,159 | No repaired film. |
| 929, continuous original graphic | 2,438 | 798,978 | 85,380 | First export at about 1,843 s. Selected version four at 2,017 s. Stopped redundant recovery after export. |

Do not treat these as a controlled speed comparison or invoice. Responses
include repeated prefixes and exclude some discarded requests. 926 reported
4,608,000 cached input tokens and 267 Oracle decisions with median 267 ms
latency. Thirty-nine scene edits and 38 renders preceded the composite.
The reference was available to 926. No reference inspection was confirmed
in that turn. The temporary model setting was never enabled in the app.

### Why a component was delivered as a film

The graph retained the dependencies. Direction added x3 (world), x4
(restyles), x5 (comments), x6 (board, needs x4 and x5) and x7 (timeline,
needs x3 through x6). After three recovery attempts x4_s0_s0 failed.
The board and timeline nodes never started. Sibling x5_s0 exported a
graphic linked to code version 5 and completed. Its reel had one 44 s
item, empty layers and audio, and null music. ffprobe found H.264 only.
A two-second frame sample showed the same meadow under all four requests.

The goal contract reported one of one covered. In
`kernel/der/run.py` the short-film path looks backwards for an
`image_png` receipt from **any** completed item. Even if the queue
verdict is partial, the non-canceled response stamps the session using
the receipt's presence and reports a saved film. The response came from
IRIS. No model synthesis was required to make this error.

The acceptance boundary needs to distinguish an intermediate export
from the current final assembly and surface blocked dependencies. A
request for music needs evidence from the exported stream. The graph
must allow creative alternatives that actually meet the brief. Neither
one clip nor a specific number of cuts determines quality. Repeated
successful reads with unchanged output also need to count toward
stagnation even when script variable names and paths change.

### Intervention and limits of the comparison

929 used the pre-change process and an explicit single-program brief.
DeepSeek authored Lumen Tide on the board. Four transformations share a
continuous world. The plate labels remain small and artwork intrudes on
the end card. The reference informed pacing. The soundtrack was muxed
separately. Stream hashes matched the selected original video and supplied
audio. Of 798,978 reported input tokens, 471,424 were reported cached.
78 D1 decisions took 17.84 seconds in aggregate (median 250.5 ms).
These counts cover reported calls through the manual stop. They do not
include unreported provider work. Different prompts and settings prevent
attributing the improvement to D1 or the queue change.

The repaired delivery check replayed against 926 returns
`no verified export from the final assembly`. The intermediate reel also
lacks the requested audio. Workers now see current queue effects before
their next request and keep their part when recovering. The live session
is turn-scoped. There is no background model inference between calls.

### Verification and speed experiment

The changed code ran on the live DeepSeek harness. The coding fixture
930 passed all ten hidden cases. Its 123.1 s reply included 87.1 s inside
one command. Running the test command separately took 55.8 s including
startup, with 13 visible checks passing. No inference speedup is claimed.

| Night desk, same request | Reply | Input | Generated | Revision tools | Independent Edge result |
| --- | ---: | ---: | ---: | ---: | --- |
| 930, shared queue | 125.7 s | 203,992 | 4,491 | 70 | v3 contains Open daily and fits 390 and 1280 |
| 931, experimental measured menu | 301.5 s | 120,342 | 16,951 | 7 | v2 contains Open daily, width 1424 on both screens. IRIS reported the remaining overflow. |

The menu experiment reduced tool estimates from roughly 19,404 to
2,008 tokens per revision call. The second plan differed, several calls
were hedged, and 264 s went to inference. The run did not establish
a speed or quality gain. Keep the experiment out of the default path.
The targeted regression run passed 475 checks on rerun. One Windows
child cleanup assertion failed once under load and remains a risk.

## Cross-model speed baseline (2026-12-17)

At 96309d43, serial DER scheduling for comparison, CLM offload and Workbench
on. The isolated IRIS WebSocket harness bound both roles to OpenCode Go.
No local D1 service was started. The app lifespan was disabled. Fresh projects
ran the unchanged c15_iterate_until_green fixture and Night desk page request
twice per model. No prescribed plan or creative sequence. Times exclude speech.
Input includes reported cache hits. Missing or discarded work is not priced.

| Run | Model | Task | Reply s | Model s | Calls | Input | Cached | Output | Hedges |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 932 | DeepSeek v4.1 Flash | Code | 68.77 | 17.3 | 6 | 15785 | 5297 | 1608 | 0 |
| 933 | DeepSeek v4.1 Flash | Code | 26.55 | 22.9 | 5 | 6341 | 0 | 1368 | 0 |
| 934 | GLM 5.3 Flash | Code | 31.12 | 22.1 | 7 | 20014 | 0 | 832 | 0 |
| 935 | GLM 5.3 Flash | Code | 63.00 | 42.0 | 14 | 41959 | 6720 | 1210 | 0 |
| 932 | DeepSeek v4.1 Flash | Page | 71.64 | 61.2 | 16 | 171485 | 136704 | 5295 | 0 |
| 933 | DeepSeek v4.1 Flash | Page | 86.04 | 78.0 | 13 | 136349 | 88320 | 3771 | 1 |
| 934 | GLM 5.3 Flash | Page | 96.45 | 82.8 | 21 | 210038 | 126560 | 2932 | 5 |
| 935 | GLM 5.3 Flash | Page | 117.93 | 100.0 | 25 | 294895 | 166880 | 3378 | 1 |

Every coding result passed 10 hidden checks. Edge independently confirmed
the requested line below the heading, existing text and no overflow at 390,
820 and 1280 on all four final pages. Plans varied. These fixtures measure
coding and DOM repair, not general creative quality or model equivalence.

### Isolation probes

- In the Workbench manager fixture (seven fresh workers), the median
  time to acquire and execute the assignment was 154 ms. Reacquiring
  the live interpreter and reading the variable took 0.84 ms. Closing
  it took 151 ms. Keep per-conversation reuse and existing cleanup.
- Replaying the parallel contract fixture with its original 1.5 s
  independent steps and dependent join, serial times were 5.329, 4.987
  and 4.751 s. With existing parallel scheduling they were 3.230, 3.261
  and 3.251 s. Every join followed both completions. This isolates the
  scheduler with simulated work. Keep real dependencies and claims.
- In a trace replay using step IDs and tool outcomes as abbreviated
  labels, DirectorQueue.session_view took 1.3, 2.4 and 4.9 microseconds
  per read (medians over the 933 coding, 934 page and 929 film calls).
  Sending only changes would remove 0, 1012 and 4663 characters in
  those replays. A fresh model call might then lack the last observation.
  Keep the snapshot until a consumer can prove it still holds that state.
- Both models reused prompt prefixes. The four page runs reported
  518464 cached tokens out of 812767. Provider cache accounting is
  observational. The API does not expose an equivalent cold request
  without changing the payload. Do not remove tools to force a hit.
- 935 suppressed identical Python calls twice. The two model proposals
  still took 4.77 s and 4070 input tokens. The script was never dispatched
  again for those calls. Preserve the unknown-outcome guard on side effects.
- The baseline's seven speculative sends preceded a response. No logged
  transport error retry occurred. Seven rejected page operations were
  separate parameter errors. As of 0432cb79 the winning request, status,
  threshold and elapsed time are visible for new races. Losing work and
  provider billing remain unknown.

### Retained execution changes

1. **Page measurement** (fe1a076a). Alternate the serial and concurrent
   functions in the same interpreter using 930's fitted page and 931's
   overflowing page. Each invocation launched Chromium. Six observations
   per arm gave medians of 2.538 and 1.713 s. Hashes of all three PNGs
   and the full measurement payload (substituting image digests for
   filenames) were identical within each fixture. Order, network
   restrictions, fresh contexts, 400 ms settle and click checks remain.
   The existing render slot covers up to three isolated pages at once.
2. **Video inspection** (f697a27c). Reuse the decode inside an inspection.
   Keep the black detector on the full stream and scaling only on the
   contact sheet. Alternating old/new/new/old on saved silent and audio
   files gave medians of 6.24 and 3.42 s for these two operations.
   Contact sheet hashes matched. Both clips had no black spans. Whole
   inspection times were 8.42, 7.28, 7.94 s before and 5.58, 4.37,
   9.11 s after. Default and custom frame lists gave matching full
   payload hashes after replacing paths with file digests. One run
   regressed. No cached page, script or user-editable file is trusted.
3. **Revision eligibility** (62814b1f). In 939 a heading was clicked to
   verify a line that already read Open daily. IRIS asked for a change
   to that same value and added JavaScript to the page. Replaying the
   check failed all three interaction assertions before and after, but
   proposed one edit before and none after. A second replay of the
   recorded x3, x4, x5 proposals now accepts x3 and x4 only. x5 alone
   occupied 51.6 s without reducing any marks. This is avoidable work
   on that trace, not a predicted end-to-end saving.
4. **Dispatcher** (cab89e13). Dispatch the malformed page check three
   times through the real bridge with failure-counter resets. Three
   executions became one. The corrected request ran in that turn and
   the original ran again on a fresh turn. A rejected call costs little
   locally. The guard cannot recover tokens already spent proposing it.
   Failed checks no longer replace earlier observations with clean ones.

### Excluded experiment

936 to 939 added argument descriptions to the Workbench signatures and
the native click field. No model name, workflow or new instruction about
taste was involved. Both DeepSeek pages (72.4 and 55.0 s) and GLM pages
(99.1 and 185.0 s) kept the copy and matched the baseline mobile screenshot
hash. GLM edit rejections went from four to zero across two runs, but
verification rejections went from three to six. One page acquired
unrequested behavior. The signature changes were removed.

Six races in these four turns split evenly between the original and
duplicate winning. These measurements cannot tell when the loser would
have finished. Keep the existing latency rule and distinguish speculative
requests from HTTP retries, model corrections and graph revisions.

### Shared retry guard and viewport overlap (cab89e13)

Same fixtures and provider as 932 to 935. Failures count logged tool
failures. A rejected input suppressed before dispatch is separate.

| Run | Model | Task | Reply s | Model s | Calls | Input | Cached | Output | Hedges | Failures |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 940 | GLM | Code | 44.83 | 32.9 | 7 | 19959 | 4480 | 876 | 0 | 0 |
| 940 | GLM | Page | 113.00 | 99.9 | 29 | 217935 | 161280 | 3057 | 1 | 13 |
| 941 | DeepSeek | Code | 55.57 | 16.2 | 7 | 23123 | 10880 | 1631 | 0 | 0 |
| 941 | DeepSeek | Page | 85.46 | 69.2 | 17 | 191642 | 155904 | 5344 | 0 | 0 |
| 942 | DeepSeek | Code | 35.41 | 23.4 | 7 | 21848 | 10496 | 1752 | 0 | 0 |
| 942 | DeepSeek | Page | 101.13 | 87.3 | 16 | 189826 | 175744 | 6579 | 1 | 0 |
| 943 | GLM | Code | 124.63 | 23.3 | 7 | 20018 | 4480 | 837 | 0 | 0 |
| 943 | GLM | Page | 80.18 | 63.4 | 23 | 176666 | 95200 | 2127 | 1 | 9 |

Every coding trial passed all ten hidden checks. All pages retained
copy and fit the three widths. Each independent mobile PNG matched
the passing baseline byte for byte. No consistent end-to-end speedup.
In 943 s2 spent 86.28 s executing pytest and s3 another 11.94 s running
the same command with no recorded intervening edit. Independent
verification may require a fresh process. A command string cannot
establish equivalent inputs or safe reuse.

Each GLM page suppressed one identical rejection. The worker also
changed arguments, hit the same validation rule and sometimes caught
ToolError inside Python. In 940 two consecutive probes each had two
failed callbacks and a successful script exit. A changed printout could
renew the work window. DeepSeek pages spent 69.2 and 87.3 s in model
calls without any logged tool failure. These are separate costs.

### Callback evidence in isolation

Repeated the two GLM pages from 940 and 943 with the same prompts.
The change returns the failed last callback and bounded parameter
schema from the node's own catalog. It preserves the script exit
status and prevents all-failed callbacks from earning more exploration
on stdout alone. See [FAULTLINE](../../architecture/FAULTLINE.md#replaying-a-rejected-call-2026-12-17).

| Run | Model | Task | Reply s | Model s | Calls | Input | Cached | Output | Hedges | Failures |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 944 | GLM | Page | 72.46 | 50.9 | 19 | 165894 | 125440 | 1816 | 1 | 2 |
| 945 | GLM | Page | 72.95 | 60.9 | 20 | 212546 | 129920 | 1941 | 0 | 4 |

Mean reply 96.59 to 72.71 s, total calls 52 to 39, input including
cache hits 394601 to 378440, output 5184 to 3757. Logged failures
22 to 6. Both workers corrected each rejected script callback on the
next attempt. In 945 a native edit also rejected a missing field and
a stale page check recovered by reopening the plate. All six width
checks passed, both mobile hashes matched and neither page added script.
These are small independent samples on a single fixture. Only GLM
exercised the callback change in this comparison. DeepSeek had zero
logged failures in 941 and 942. No inference about film quality, D1
latency or parity across models follows from these measurements.

### Verification ownership and external command cost (2026-12-17)

In 934 and 943 the implementation and verification steps both ran the
same pytest command. Each produced 13 passes twice. In 943 the shell was
running after 0.1 s at 16:42:12. The first terminal output arrived at
16:43:37, well before the next node and close to the end of the 86.28 s
dispatch. The second dispatch took 11.94 s. The historical log cannot
attribute the full silent interval inside the child.

A fresh GLM trace (946, 39.30 s) observed the real model-call boundary.
The implementation worker saw pending work and tested after writing.
The next worker's dependency result **and outgoing messages** contained
13 passed. Its goal explicitly said to run pytest. It ran again. Shell
spawn took 12 and 3 ms. The two isolated calls took 2.737 and 2.098 s.
The change fence deliberately requires reviewing a file-changing batch
before closing. Its follow-up gives the writer a chance to test too.
DeepSeek (947, 39.33 s) used Workbench scripts for both steps. The first
script's title mentioned testing, but the next worker had no literal
13 passed. A script title alone cannot prove two runs. Both projects
passed all ten independent checks.

The Windows isolated command path launches Git Bash with no profile.
It resolves python to C:\Python314\python.exe here. A bare CreateProcess
from IRIS resolved a different Python 3.13. With the interpreter pinned
to 3.14, four alternating runs each of the unchanged suite measured
1.818 s median through Bash and 1.726 s direct. All passed 13. One
earlier Bash run took 14.536 s with 0.08 s reported by pytest. A warm
cProfile run spent 1.292 of 2.223 s in plugin entry-point loading.
The shell overhead cannot account for the long tail. Keep interpreter,
plugin discovery, shell semantics and test isolation unchanged.

### Verification experiments and controls

The diagnostic wrapper used in 946 to 953 passed a shallow copy of
NodeContext to the loop. Rebinding history could leave tool selection
with stale data. The outgoing messages really contained the earlier
pass in 946, but use 954 onward for performance. The corrected observer
keeps the original context and restores its generation callback at exit.
954 reproduced both 13-pass runs, even with the original history.

| Trial | GLM reply s | DeepSeek reply s | Decision |
| --- | ---: | ---: | --- |
| 948/949 richer pending assignment | 48.58 | 25.06 | Removed. A read step did the edit. |
| 950/951 snapshot before request | 65.79 | 38.43 | Removed. Same overreach. |
| 952/953 omit duplicate testing directive | 27.28 | 20.81 | Removed. GLM still ran twice. |
| 954/955 corrected baseline | 25.19 | 15.63 | GLM two runs, DeepSeek combined edit and run. |
| 956/957 post-write shortlist | 34.39 | 32.78 | Neither exercised the branch. In 956 the read step had already edited. |
| 958/959 narrow file menus | 30.74 | stopped | No consistent protection. |
| 960/961 narrow file menus | 38.38 | 28.49 | Removed. 960 ran once but used 10 model calls. 961 had a brief and bypassed narrowing. |

In 950 bare pytest took 37.99 s. Spawn took 5 ms. The verbose session
header first appeared after 30 s and the plugin listing 7 s later.
Do not pool different executables as equivalent timing samples.

959 issued 18 Workbench scripts within its first step. Repeated checks
were still being proposed after the model saw 13 passed. Stopped that
isolated process after 216647 reported input tokens. Its saved project
passed the hidden checks, but the agent failed to finish. Script titles
cannot establish how many child processes ran. No recorded private
reasoning or hidden command output is needed for these findings.

### Workbench progress observations

The progress window hashed the rendered digest. Its first line always
includes wall time. Two real worker processes each printed the same
value nine times with varied elapsed time, then a changed value.
The old key counted nine distinct results in each first group. The new
key counted one and then two after the actual change. Use the bounded
stdout, stderr, returned value and changed variable previews before
formatting. Raw timing and recall handles remain visible. This key is
local to a node and never authorizes replay or a successful verdict.
It does not equate different user output, including durations printed
by a child process, or prove which variation kept 959 alive.

962 GLM replied in 26.38 s (7 calls, 20113 input, 866 output, two shell
runs). 963 DeepSeek replied in 27.98 s (7 calls, 22196 input, 1505 output,
one shell run). Both passed 10/10 hidden checks. The change removes a
false progress signal. Neither short live trial demonstrated a speed gain.

### Post-write review follow-up

With the progress fix retained, narrowing the next tool choice after a
successful edit (964 GLM 38.21 s, 965 DeepSeek 24.43 s) added tool_help
before GLM repeated pytest. Extending the shortlist through review
(966 GLM 33.20 s, 967 DeepSeek 31.22 s) encountered combined assignments.
Neither exercised the separate-verifier branch. A further GLM run 968
did exercise it. The writer requested help, read the file, tried a
nonexistent command handle and returned to the full menu for recovery.
It ran pytest and the downstream step did too. 29.85 s, 10 calls and
33430 input tokens versus 7 calls and 20113 input in 962. All five
projects passed independent checks. Neither shortlist is retained.

The planner can assign an execution goal while an earlier worker can
already perform it. Dependency evidence is advisory, and the writer's
post-change review is a safety fence. Workbench scripts can also act
beyond a read goal. Tool visibility, a successful process exit and
whether a future assignment is already satisfied are separate concerns.
Any future reuse must distinguish a requested fresh run from reviewing
existing evidence, establish the checked inputs, command, environment
and outcome, and invalidate on changes or uncertainty. No command cache,
role restrictions, additional prompt instructions or provider branches
were shipped. Historic outlier attribution and cross-node deduplication
remain open.

## Audit of verification authority at 43926380

**Decision.** Keep the existing DAG. Do not wire goal coverage directly
to dispatch. A high score can precede the action the user requested.

In GLM runs 943, 954 and 962, coverage reached 1.000 after the first
read and remained there through the edit and test. In 954 the first
settlement was at 17:11:53. The two pytest runs passed later. In the
932 968 coding logs, 25 first settlements had only read_file or
run_python purposes beginning with Read in the recorded node calls.
24 already had C=1.000. A purpose is a label, not proof of what a script
did. Across 14 page trials, eight first settlements had C=1.000.
These selected runs are diagnostic, not an accuracy estimate.

### Reproducing the distinction

Used the unchanged der-954-c15-glm.request with goal_contract.extract_required.
It yielded one change fact combining the edit, test protection and confirmation.
Called mark_coverage on that Contract with one VERIFIED result at a time.
The strings below isolate the rules. They are diagnostic inputs, not transcripts.

| Evidence supplied | _checked_after_change | C |
| --- | --- | ---: |
| Read test and implementation files | false | 0 |
| Same text plus a separate check: passed line | true | 1 |
| Successful write_file roman.py only | false | 1 |
| Successful run_command python -m pytest other.py only | true | 1 |
| Passing test_roman.py command followed by a successful roman.py write | false | 1 |

The Workbench manifest in node_executor.py:3299 3307 carries a local
check result. finalize.py:1054 credits that step. goal_contract.py:174 202
accepts the check marker without binding it to tested files. With no
change in the same result, the command search starts at action zero.
Lines 288 299 and 804 805 allow a successful write alone. This explains
how an accurate local observation can overstate the global outcome.
The probe demonstrates sufficiency, not which branch fired on every run.

The present consumer in finalize.py:2025 2076 first requires an exhausted
queue before considering a continuation. Coverage suppresses extra planning
there. It does not remove s3 from a live plan. In 954 and 962 the verifier
saw the passing output and still had an explicit run assignment. Reusing
C as a skip signal would turn an overstatement into missing work.

### Where the decision belongs

Paths below are relative to backend/agent. Line references use 43926380.
This follows the DER branch. Turn routing can also answer directly or
fall back to ReAct. No changes to execution were made in this audit.

| Boundary | Current behavior and usable state | Limit |
| --- | --- | --- |
| Request to plan | kernel/turn.py:1925,2037,2237 calls planning, checks bypass and enters kernel/der/recovery.py:295,338. kernel/planning.py:853 builds step goals. | A plan predicts work. A step's expected output can be prose. |
| Plan to live graph | kernel/der/run.py:1035 1063,1122 1198 copies dependencies, expected outputs, inputs, outputs, checks and tools into QueueItem. The goal contract tracks required facts, additions and blocked facts. | A local check can be about gathering inputs. There is no general binding between each result and a later obligation. |
| Creative planning | run.py:284,435,479,602 seeds direction where applicable, handles expansion and gives blueprint parts precedence over overlapping proposals. Proposals settle before post-step processing at 1477. | A proposal, direction or blueprint describes intent. It cannot validate a render. Preserve the agent's choice of parts and expansion. |
| Ready to start | der_loop.py:692 753 and run.py:1459 1519 select ready work, exclude in-flight ids and handle steering. Hard parents must complete. Soft edges order work. kernel/der/node.py:1944 1994 enters the phase domain, claims resources, retries eligible exceptions and posts finished ids. | Readiness currently asks whether work can start. A check for an already satisfied obligation would belong after steering and before starting the worker. Revalidate at the action boundary if anything changed while waiting. |
| Knowledge at entry | node.py:3880 3924 gathers prior results, gives required parents priority and copies stamps once. der_loop.py:323 340 conflicts become an unknown stamp. evidence.py:211,274 and node.py:3531 3556 add relevant memory and step evidence. | Recall, inherited text and a live read have different authority. A shared model name gives no shared inference history. |

### Within the worker and at settlement

1. **CLM.** node_executor.py:2086 2105 builds each request. ContextView
   in context_view.py:96 236 groups paired calls and results. The hooks
   in kernel/der/node.py:1153 1176 store eligible longer results in the
   conversation store by conversation, turn, step and call. Some read
   tools, short outputs and excluded tools bypass this recorder.
   node_executor.py:2150 2324 restores evidence, compresses eligible
   units and adds the latest DirectorQueue.session_view to outbound
   messages. The view is bounded to eight rows. A readable reference
   restores a past observation. It says nothing about current validity.
2. **Workbench.** node.py:415 558,3574 3810 chooses a code node or
   native actions, claims the conversation interpreter, seeds task,
   goal, steps, memory and files, and handles fallback. A mixed node
   can also offer Python. The namespace persists across scripts.
   worker.py:186,526 595 executes sh and Python. Nested tools use
   the node's dispatch, while open(), sh() and subprocess calls inside
   Python are not individually native actions. An outer exit code or
   script title cannot certify a particular test. The bridge and
   node_executor.py:3121 3160 preserve callback failures and compare
   worker observations for progress. Never use that hash as a file
   identity, a durable receipt or a cross-node cache key.
3. **Dispatch.** node.py:1295 1399 checks liveness, scopes file and board
   observations, and guards uncertain effects. Producing operations
   keep receipts. Successful commands and scripts deliberately drop
   their receipt. Only same-work inheritance copies effect receipts.
   tool_decision.py:2498 2630,2820 2862 already distinguishes epochs,
   board revisions, repeated calls, rejected inputs and cached writes.
   Its prefix-based write cache excludes run_command. Its file epoch
   covers a named set of native mutations, not all external writes.
   Extending that cache to shell strings would replay arbitrary effects
   and could accept stale tests.

4. **Workspace.** node.py:1600 1825,3835 3851 retains node_call_log,
   runs applicable inspections and compares revisions. In
   backend/workspace/defects.py:218 295 the latest findings are grouped
   by plate, tool and scope. That key alone does not include the
   measured version. Keep the version and evidence settings when
   comparing results. A failed measurement cannot clear a defect.
   WorkspaceRepair.current in node_executor.py:1567 checks target and
   render heads. This is a stronger precedent for reuse than text matching.
5. **Settlement.** kernel/der/finalize.py:252 398 handles cancelled and
   losing work. Lines 1054 1107,1458,1622 1658,1865 distinguish the
   step verdict, graph completion, goal coverage and asynchronous
   physics update. physics.py:27,63,884 and der_loop.py:889 919 handle
   fold-back. A verified split winner can settle the parent, but after
   all children settle a completed child can also win. A completed id
   alone is insufficient. Keep proposal, ledger, review, UI and outcome
   handling on the existing settlement path.
6. **Change while working.** recovery.py:362,714,859,1163 handles
   steering, cancellation and suspension. planning.py:2468 amends goals.
   Pause/resume retains terminal ids. Recheck the active contract,
   owner, project, workdir and input identities on resume, replacement,
   joins and revision. Discard stale or losing results as proof. If an
   effect may already have happened, inspect before attempting it again.
7. **Delivery.** run.py:2029 2050,2276 2503 handles domain verdicts,
   ordered turn-end work, open facts, success, partial and failure replies.
   report.py:727,842 handles synthesis. For films, run.py:560 599 checks
   the accepted owner, project, blueprint, timeline and export heads,
   media requirements and file existence. It cannot establish subjective
   quality, prove the audio source or detect every in-place file change.

### Workspace replay and safe reuse

Reopened 46 saved revisions for page runs 932 945 in headless Edge,
scripts disabled, network blocked. All 42 final views at 390, 820 and
1280 px had the requested copy and fit the viewport. Of the earlier
views with the copy, 48 overflowed and six fit. In 940 and 941 the
first successful edit added the line. Coverage was 1 before the next
edit. At 390 px the saved second revision measured 1424 px scroll width,
the third 390. The user asked to add a line. The layout repair was a
separate quality decision. Skipping that work based on text coverage
would have preserved the overflow.

goal_contract.py:560 674 already separates plate content presence
from observed links. finalize.py:1635 1653 merges positive presence
facts. A missing term on a later read need not revoke a past positive
entry in that merge. Treat it as history until the current head is checked.

**Proposed next implementation, in order**

1. Preserve the scope of a real check at its producer. Associate it
   with the existing queue item and call log. Separate input collection,
   file mutation, verification and delivery even when one script does
   several. Keep credit for a manifest that really answers a data
   question. Never let a generic passed marker prove all change facts.
2. At dispatch, first record what would have been reused without changing
   any decisions. Start with versioned Workspace measurements and
   explicit Workbench checks. Require matching check, target, full input
   versions and settings. For code include project, interpreter, environment
   and relevant dependencies. Unknown inputs, opaque scripts, external
   state, failed checks or an explicit independent rerun require fresh work.
3. Only after comparing those predictions with actual fresh results
   should a review-only obligation consume existing proof. Reconfirm
   before publishing, preserve source call ids and avoid a fictitious
   tool event. Keep the graph dynamic. No new graph, prompt, model
   branch or prescribed sequence is needed to measure this.

The decision must distinguish a request to execute again from one to
establish a property. Where the plan does not distinguish them, keep
the assignment. Benchmark matching plans as well as freely generated
plans. Count false skips, stale accepts, extra calls, actual tool time,
tokens, hidden checks and independent render verdicts.

## Command latency investigation, separate from DER scheduling

The native path is tool_bridge.py:4687 4741,4811 4826 into
backend/dev/subprocess_manager.py:545 632. Despite the older session
shell description, agent commands use run_isolated. Strings use the
configured shell, argv lists launch directly. Workbench worker.py:186 237
uses Popen with shell selected by argument type. A script can run
several children. Comparing its total tool duration with a single
native command would mix different boundaries.

Of the retained c15 logs from 917 to 968, these nine slow dispatches
had both a running event and terminal output. The threshold here is
eight seconds for reporting. Event timestamps have one-second precision.
First output can be buffered.

| Trial | Dispatch seconds | Running to first received line, seconds |
| --- | ---: | ---: |
| 917 | 54.623 | 53 |
| 930 | 87.133 | 85 |
| 932 | 47.625 | 47 |
| 940 | 14.797 | 14 |
| 941 | 15.859 | 14 |
| 942 | 9.781 | 9 |
| 943 first | 86.278 | 85 |
| 943 second | 11.935 | 12 |
| 950 | 38.000 | 30 |

In the verbose 930 and 932 runs the header itself arrived late.
The long interval was inside a launched command, before observed output.
That excludes a pre-dispatch model wait as its primary explanation.
Quiet output alone cannot distinguish disk waits, import work,
collection, a test or a blocked child. A second execution adds cost
independently of this tail.

### Matched interpreter profiles

Git Bash resolved python to C:\Python314\python.exe and pytest to
the Python312 Scripts launcher. Its embedded interpreter path confirms
3.12. Copied the same run 943 Python files to one temporary project.
Ran the two resolved interpreters with -m cProfile -o timing.dat -m pytest
test_roman.py -q through the same Bash and noninteractive environment
in order 12,14,14,12,12,14. Plugin discovery remained enabled. Each
trial passed 13 tests. No forced cold cache. Wall time includes profiling.
These runs compare the installed environments, not Python releases alone.

| Environment | Wall seconds | Plugin entry point loading, cumulative seconds | pytest reported seconds |
| --- | --- | --- | --- |
| 3.12 | 2.530, 1.601, 1.616 | .241, .254, .245 | .57, .47, .47 |
| 3.14 | 2.450, 2.341, 2.496 | 1.186, 1.178, 1.349 | .06, .05, .05 |

Median wall time was 1.616 versus 2.450 s. Plugin entry point loading
consumed about half of the 3.14 wall time. Code opens and filesystem
metadata calls were prominent in both profiles. These timings do not
reproduce or explain the 85-second silent interval. No justification
for disabling plugins, changing interpreters or caching arbitrary commands.

The next useful measurement on a slow run is per-command timing for
queue entry, spawn, first line, exit and drain, correlated with child
CPU and I/O deltas. Pair with import and collection timing on an
isolated replay. Use existing command handles and omit arguments and
output from telemetry. Keep the two execution paths separate.

### Verification of this audit

181 passed, one pre-existing skip across 12 targeted modules covering
DER seams, steering, pause, goal coverage, Workbench, CLM offload,
revision handling and command time limits. The skipped permission
round-trip in behavioral/test_goal_contract_coverage.py documents a
bridge setup change. No test inputs, assertions or runtime code changed.

## Scoped evidence rollout (EA1 through EA3)

### EA1 on 84dea00b plus call capture

The existing call record carries a small evidence field. Native node calls and
Workbench callbacks classify the raw result before any CLM excerpt. Direct
dispatcher calls use the same classifier in a separate item field because a
synthetic node log would change legacy settlement. A script can complete
while a nested call fails. Keep both records, without inferring their temporal
order from a merged log. A local check belongs to the script. A command
requires an integer exit code, and a running handle is pending. A zero exit
says nothing about which requirements were exercised. Measurement status
means a report arrived. Read its findings, measured subject and measured
version before drawing conclusions. Film delivery still has its own gate.
Automatic inspections retain their existing version and findings fields.
No new model input, persistent cache or permission is created.

Live protocol for all stages uses serial DER in the isolated WebSocket
harness, Workbench and CLM offload enabled, opencodego DeepSeek V4.1 Flash
and GLM 5.3 Flash. Each gets c15_iterate_until_green and the same seeded
pagefix. Reply seconds exclude speech. Tokens are the sum of transport
records in the trial log including auxiliary calls. The coding verdict is
the unchanged hidden suite on a copy. The page screen checks visible
"Open daily" and document width at 390, 820 and 1280 in Edge with script
and networking disabled. This detects horizontal overflow and missing copy.
It does not score aesthetics or prove complete layout quality. One sample
per cell measures behavior and cost, with no statistical speed claim.

Stage 970 (EA1), reply s / tokens. DeepSeek coding 33.30 / 24297,
GLM coding 34.36 / 21021. Each passed 10 hidden tests. DeepSeek page
99.46 / 222797, GLM page 85.57 / 179245. Both final v3 heads placed
the text below the heading and fit all widths. Both v2 heads had the
text but measured 1424 pixels wide at 390. GLM already had C=1.
This is a concrete reason to keep content progress separate from
geometry and version-specific inspection. 228 tests passed, one existing
skip. No scheduling change.

### EA2 on 353c3195 plus observation at dispatch

At step entry after steering, consider only completed hard parents. Exclude
failed, vetoed, superseded, cancelled and losing nodes. Soft ordering,
concurrent hints and unrelated prose cannot supply a check. Rebuild the
comparison on each attempt, independently of inherited edit guards. Compare
local predicates only as assignment metadata. At the concrete call compare
the digest of tool and full JSON arguments, retaining conflicts and missing
records. A difference can be as small as a timeout. A match can still have
different inputs. Both paths execute. No command, source, output, digest
or user text enters the new diagnostic lines.

Stage 971. DeepSeek coding 25.05 s / 7337 tokens, GLM coding 28.39 s /
26800 tokens. Both passed 10 hidden tests. GLM s3 repeated the exact s2
command request after exit zero. DeepSeek completed two scripts with
local checks. Its reported pytest result inside a script has no separate
native process observation. GLM page 63.25 s / 188576 tokens. Both
later page checks differed from their required parent's requests.
The two v3 reports recorded three and zero findings. Treating reports
as equivalent by tool name and version alone would lose this distinction.

DeepSeek page 80.52 s / 167289 tokens. Both final v3 heads passed
the three widths and below-heading check. The DeepSeek s2 automatic
inspection found one defect. The observer saw only the edit because
automatic inspections bypass the dispatcher. Include these in EA3
when attaching revision validity. Existing revision handling did see
that defect and triggered x3.

### EA3 on db6dd210 plus invalidation

Snapshot the session, turn, project binding (including working directory)
and goal version at entry. A missing or changed binding excludes the
parent. An exact match is compared again at dispatch. Ambiguous inherited
stamps or conflicting reports remain unresolved. Shell and interpreter
inputs can include environment, imports, network and unobserved files.
A matching zero exit therefore has unknown input validity. Preserve
missing exit codes through the tool bridge. A handle marked failed,
stopped or timed out cannot attest success.

For an exact board match, compare the measured plate to the live head.
A missing, unreadable or changed version cannot establish currency.
Automatic checks have request identity now too. A missing version is
unknown to the observer. The existing local auto-inspection deduplication
rule remains intact (test_revision_loop_contract). Rebuild goal board facts at
each settlement so a removed or rolled back head cannot leave positive
presence facts behind when the next read is empty. Historical evidence
and advisory C can still mention earlier progress.

Ripple boundaries. No new model message, renderer, tool menu, scheduler
state, CLM payload requirement, UI event or durable authority. Split
children and resumed steps reconstruct comparisons from available
settled parents. A lost snapshot is unknown. Effect receipts and actual
write guards remain independent. The observer cannot grant permission,
skip work, silence an explicit check or promote a delivery. An edit
after comparison can still invalidate a snapshot. Any future skip
would require atomic validation at use, declared inputs and a separate
decision on whether independent execution was requested.

Stage 972. DeepSeek coding 33.69 s / 24618 tokens. The first step
passed a local check on a read and C reached 1.0. An agent amendment
advanced the goal version and s2 excluded that parent. It then wrote
and ran a command. GLM coding 45.38 s / 20402 tokens. A script import
failed on sh. Recovery and a later native command remain in the cost.

Both coding runs passed 10 hidden tests. GLM page 72.01 s / 78453
tokens. DeepSeek page timed out at 240 s, 536759 tokens across the
full log including shutdown, 38 run_python calls, no settled step.
Both final v2 pages included the copy but measured 1424 px at every
tested width. GLM's last report left only a probe warning in the
revision decision. The single (plate, page_check, empty scope) slot
can erase a different viewport's actionable report. DeepSeek's loop
occurred before cross-node reconciliation. These are separate failures.
The temporary stricter auto-inspection dedup condition was withdrawn
before commit to preserve the existing checked-page contract. All
successful page reports in 972 had versions. 263 passed, one skip
including four additional command modules. Some regression checks
overlapped live runs (970 startup and late 972 timeout). Do not use
these single-run timings as a controlled latency comparison.

### EA4 motivated by der-972-pagefix-glm

The browser measures phone at 390, tablet at 820 and desktop at 1440.
A 1424px document fits only the last. Keep the latest measurement per
returned viewport. An interaction also binds click, observed selector
and expected text. A plain layout measurement cannot close a click
finding. The same scopes enter open_defects, revision_outcome and
final_marks. Request digests at the dispatch observer alone do not
change those readers. Other media retain their existing units such as
a particular layer pair. These scopes describe what was actually
examined. They prescribe no design, template or sequence of actions.

Controlled replay on the saved der-972-pagefix-glm v2 in Chromium.
Run page_check at all three built-in widths, then desktop alone. Feed
the same raw observations through f075cbbe and EA4. Both initially
reported horizontal overflow on phone and tablet. After the successful
desktop-only check f075cbbe returned no open defects. EA4 retained
both. This reproduces the loss mechanism. The original log lacks all
raw viewport arrays, so the replay does not prove the exact historical
arguments. A separate read-only replay of 20 recorded page reports
against their final heads, reconstructing matching session and goal
bindings, yielded eight revision changes, six current reports with
findings and six current reports without findings. The timed-out trial
had no settled measurement to replay.

Stage 973. DeepSeek coding 40.73 s / 28425 tokens, GLM coding
26.46 s / 20943 tokens. Both passed 10 hidden tests. GLM's repeated
command was classified command_inputs_unknown and ran. DeepSeek page
88.61 s / 159750 tokens, GLM page 64.79 s / 167505 tokens. DeepSeek's
identical page request after editing was classified revision_changed
and ran. Both v2 pages overflowed. Both v3 final pages put Open daily
below the heading and fit 390, 820 and 1280 independently.

Outstanding risk. The 972 timeout occurred inside s1 before settlement.
The Workbench progress window in node_executor can renew on a distinct
script observation outside checked exploration. The log does not retain
each fingerprint or the reason the window renewed. Instrument those
decisions before narrowing what counts as discovery. A passing rerun
does not demonstrate that this loop is fixed. No speedup, universal
agent quality or readiness for unattended verification reuse is claimed.

Final regression gate on EA4. 263 passed, one existing skip across
19 targeted modules. Kernel globals and manifest checks passed.
No assertions, test inputs, provider prompts or creative plans changed.

## Workbench progress audit after 84cba95b

Trial der-972-pagefix-ds, conversation conv-af6f681844. The application
conversation store retained 38 run_python source records and one separate
large result for s1. The live log records 38 successful script dispatches,
one code node, no node settlement, no exploration or check-failure logs
and timeout at 240 seconds. First two edit attempts are scripts 9 and 11.
Every script from 14 through 38 contains board_open. Later scripts
recompute placement and reassign s2 despite still being in s1. Some
contain conditional writes. Source alone does not prove those ran.
The final script computes placement, count and preservation again,
sets wrote_this_run false and returns another s2 dictionary.

run_node renewed the existing eight-answer window on novel Workbench
fingerprints including stdout, returned value and changed variable
previews. Nested calls reached the evidence log after the progress
decision. A fresh description of a known state could renew indefinitely.
No per-call fingerprint trace survived, so exact renewal indices are
unknown. The failure window depends on a check and cannot catch an
unchecked successful script. The code path also advertises automatic
closure for a brief even when it lacks an executable check. Trace
checked versus unchecked separately. No access to private reasoning
is required to identify these boundaries.

### Progress stage 974

Read-only replay of the first literal board_open from each of scripts
14 through 38 against the saved v2 returned 25 reads and one distinct
identity. No generated code was executed in replay. Conditional edits,
different measurements and newly assigned outputs are separate signals.
This does not predict which answer the model would have given after a
stall. The original 38-call sequence was never a fixed workload.

Keep one set per code attempt. Compare nested successes by object and
revision or bounded output for unversioned calls. For measurements use
request, measured subject, version and findings. Repeated observations
cannot recover credit by changing a wrapper's purpose, scratch variables
or summary. A first assigned declared output can still advance work.
Native versioned products also use this identity. Keep standalone
computation on the existing discovery rule. These are progress hints
only. No result is cached, no call skipped and no verification granted.

Live der-974 under the EA protocol. DeepSeek coding 21.30 s / 24969
tokens, GLM 36.84 s / 32405, both 10 hidden tests. DeepSeek page 71.06 s /
200552 tokens, three scripts in checked s1. GLM 65.48 s / 185678, six
scripts in unchecked s1. Both final v3 heads passed all widths and
placement. GLM's fifth script made a new edit but a later callback
failed. The failure correctly stayed visible, yet the script failed
to credit the edit. Address this independently.

### Progress stage 975

Credit a distinct confirmed callback mutation even if the enclosing
script then fails. The script, nested error and check statuses do not
change. A read followed by failure gets no such exception. GLM s1 call
5 again edited successfully then mis-specified the click check. Its
trace now reads callback_delta=write renewed=True with the error
preserved. No retry budget or check outcome changed.

DeepSeek coding 27.86 s / 24135 tokens, GLM coding 32.06 s / 32071,
both 10 hidden tests. DeepSeek page 71.41 s / 143758 tokens, four
scripts. GLM page 100.63 s / 214818, eight scripts. GLM v3 still
measured 1408 px at 390 and needed v4. This was slower than 974.
Both final pages passed the three widths and below-heading check.

### Progress stage 976

Compute the brief and check once. Select the existing completion
language by the executable predicate. Remove the automatic-closure
promise from unchecked Workbench nodes even when descriptive context
exists. Keep the special pair/gather paths. No task-specific directions,
new retry limit, model branch or new authority for a status message.

DeepSeek coding 26.80 s / 7961 tokens. GLM coding 38.38 s / 32371.
Both passed 10 hidden tests. DeepSeek page 76.20 s / 162052 tokens.
GLM page 72.85 s / 168621. Both v3 heads passed all widths and
placement. DeepSeek unchecked s1 closed after three scripts, with
call 3 a repeat that did not renew. GLM unchecked s1 closed after
seven scripts. Call 5 did not renew, then 6 and 7 did.

| Page trial | Code-node tokens | Ordinary node tokens | Whole trial tokens |
| --- | ---: | ---: | ---: |
| 972 DeepSeek timeout | 533662 | 0 | 536759 |
| 973 DeepSeek before progress changes | 27914 | 126146 | 159750 |
| 976 DeepSeek | 9441 | 147294 | 162052 |
| 973 GLM before progress changes | 23189 | 139439 | 167505 |
| 976 GLM | 24087 | 139980 | 168621 |

These are single live trials with independently generated plans. The
successful pre-change runs used slightly fewer total page tokens. No
consistent whole-turn speedup is established. The repeat comparison
is directly observable on both models. Model choice to close a node
remains variable. The next cost investigation belongs in ordinary
node request construction and tool schemas. Pure scripts without tool
observations can still vary their output. No general proof of progress
or of creative quality follows from a script fingerprint.

Regression gates. 974 and 976 each passed 391 tests with one existing
skip across 24 modules. 975 passed 236 across 11 modules. Kernel
globals and manifest verified at each stage. Unchanged tests include
20 productive edits past the historical cap, stalls, batching, folds,
callbacks, browser, revision, CLM, and checked Workbench behavior.

## Ordinary node token audit after e6a2eae6

976 pagefix used seven ordinary requests per model, each with 70
functions. DeepSeek prompt 144937, cached 139648, completion 2357.
GLM prompt 139162, cached 76160, completion 818. Transport tool
estimates summed to 135827 and 135825 respectively. The estimator
counts Python string characters divided by 3.5 and can exceed real
prompt tokens. Never subtract it as an exact provider breakdown.
DeepSeek c15 took a Workbench route without any ordinary request.
GLM c15 had five 23-tool requests with about 4557 estimated schema
tokens each. Cached tokens count towards reported usage. Latency,
billing and window pressure are different quantities.

Trace: kernel/turn.py converts the permitted registry. der/node.py
selects by surface, part and repair, then uses the CLM window budget.
With large context windows it fits the entire menu. Older logic
shortened only off-target descriptions over 1024 characters.
node_executor adds two close fields per ordinary tool, shrinks CLM
messages, and supplies the tool block again on each call, including
closure to preserve prefix reuse. Workbench code mode instead sends
a slim Python schema and callback hints. No persistent provider
session is assumed. In a 68-tool offline registry replay without the
live additions, 18755 estimated tokens included 5738 in parameter
descriptions and 5112 in function descriptions. video_edit alone
retained 6544 characters of parameters even with a short introduction.
The message history was not the dominant input on these runs.

### Schema stage 977

Defer optional argument descriptions for ancillary board families
outside the node's working set when the help tool and registry entry
are available. Preserve argument types, constraints, required help,
object and base-version guidance. Keep menu admission and tool order
unchanged. Full documentation remains in tool_help. No change to
Workbench code mode. Offline comparison of page, video, image, scene,
CAD and coding at 8192, 128000 and 1000000 tokens kept identical tool
order and non-description schema fields in all 18 cases.

| 977 trial | Reply s | Total | Ordinary calls | Ordinary prompt | Cached | Menu estimate per call |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DeepSeek coding | 36.53 | 24750 | 3 | 17191 | 14336 | 4557 |
| GLM coding | 59.91 | 26833 | 4 | 21438 | 13440 | 4557 |
| DeepSeek page | 88.57 | 139397 | 7 | 125057 | 105344 | 16355 |
| GLM page | 69.94 | 190811 | 9 | 157050 | 115360 | 16355 |

Both coding runs passed ten hidden tests. Both pages passed three widths
and placement. GLM needed v4 after v3 still measured 1408px at 390.
GLM coding included a 24.53 s pytest dispatch. Uncached ordinary page
prompt increased from 5289 to 19713 for DeepSeek and decreased from
63002 to 41690 for GLM. A new prefix starts cold. The schema saving is
15.7 percent per ordinary page request. Total tokens and speed vary.

The isolated harness disables lifespan startup. main.py normally starts
the dedicated d1 server. Both 976 and 977 logged repeated unavailable
Oracle probes. ToolDecisionBox.choose_node_tool can return no decision,
leaving the original menu intact. A healthy d1 still needs an eligible
decision. Do not treat these runs as measurements of an active Oracle.

### D1 control 978, same code as 977

Start the standard dedicated sidecar on port 8094 for the isolated
harness using d1_server.ensure_running. Verify the model before
launching the four serial tasks. No override of decision thresholds.
The coding class map protects all 47 unclassified board tools and
tool_help on narrowed requests. That preserves access but means even
the short menus still carry 56-59 tools on the observed page tasks.

| Trial | Reply s | Total | Ordinary calls | Ordinary prompt | Cached | Uncached prompt |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DeepSeek coding | 48.47 | 29366 | 4 | 18714 | 1152 | 17562 |
| GLM coding | 220.08 | 36316 | 4 | 17246 | 3360 | 13886 |
| DeepSeek page | 103.31 | 130352 | 7 | 109648 | 62080 | 47568 |
| GLM page | 88.12 | 177728 | 9 | 137511 | 67200 | 70311 |

Both coding results passed ten hidden tests and both pages passed
the three viewport screens. GLM coding included a Workbench restart
and overlapped the end of the regression run. Do not compare its
latency directly. Of 199 regression cases 198 passed together and one
scene test timed out during browser load. The same unchanged test in
isolation passed on 09197b9e and the revised code, 32.41 and 16.71 s
respectively for the entire pytest runs.

### Candidate ordering experiment 979

After filtering, place tools outside the coding class map first in
each class shortlist. In a fixed registry replay of READ, WRITE+RUN
and RUN this raised common leading schema cost from about zero to
1778 coding and 13575 board tokens with no change in list membership
or total estimated tokens. Prefix length is an opportunity for cache
reuse. It is not a cache guarantee.

| Trial | Reply s | Total | Ordinary calls | Ordinary prompt | Cached | Uncached prompt |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DeepSeek coding | 15.90 | 20981 | 3 | 13094 | 4352 | 8742 |
| GLM coding | 26.72 | 15175 | 3 | 9885 | 0 | 9885 |
| DeepSeek page | 27.81 | 144752 | 9 | 138140 | 74880 | 63260 |
| GLM page | 94.64 | 190179 | 11 | 168472 | 112000 | 56472 |

Both models passed hidden coding and viewport checks. GLM retried an
invalid edit. DeepSeek switched from 57 tools to the original full 70
and back to 57. Uncached input at those calls was 1760, 14365, 14238.
Reordering only the shortlists failed to protect that boundary.

### Node-local prefix stage 980

Order the private ordinary menu once before selection when the class
decision is enabled and a chooser exists. The groups keep their relative
order. Admission, authority, registry order, tool definitions and the
Workbench script menu do not change in this stage. The full menu and
its filtered forms can now start with the same definitions.

| Trial | Reply s | Total | Ordinary calls | Ordinary prompt | Cached | Uncached prompt |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DeepSeek coding | 42.76 | 19003 | 3 | 11208 | 4608 | 6600 |
| GLM coding | 68.25 | 42976 | 4 | 16233 | 3360 | 12873 |
| DeepSeek page | 78.60 | 128985 | 7 | 112074 | 70272 | 41802 |
| GLM page | 65.70 | 162140 | 8 | 120509 | 68320 | 52189 |

Both coding results passed ten hidden tests. Both v3 pages placed
the text under the heading with no horizontal overflow at 390, 820
or 1280. DeepSeek page tools 59 / 70 / 57 had cache counts 13696 /
512 / 13440. Ordering cannot guarantee cache residence. GLM coding
still repeated verification in an earlier Workbench script and used
more total tokens than 978 despite fewer uncached ordinary tokens.

Against the D1-on control 978, uncached ordinary prompt fell in all
four cells, 149327 to 113464 combined. Total transport usage including
planning, scripts, closure and synthesis moved from 373762 to 353104.
These are single independent plans, not matched generation traces.
Do not infer a fixed speedup, invoice saving or model-wide quality
guarantee. Do not turn the class map into a media allow-list. The
largest remaining repeated input is the always-retained board family.
Further reductions must preserve readable guidance when an agent
discovers a new operation mid-step. No new prompt directives, provider
switches or retries were introduced.

Final gate: 199 passed, one warning across 11 existing targeted
modules including menu narrowing, CLM, call closure, plate references,
revision and Workbench. No benchmark ran alongside the final suite.
The previously timed-out scene case passed unchanged. The temporary
d1 sidecar ended with the benchmark process.

## D1 tool discovery audit after a2777535

In der-980-pagefix-ds and -glm the live decision log contained 14
tool picks. Eleven named cad_edit or cad_inspect, two edit_file, one
board_find. None named page_edit or page_check. These are advisory
picks and did not mean the model ran CAD. The registry order on a
broad board node puts CAD before page operations. _order_engine_names
protects developer and vision priorities, then _compose_engine_menu
takes a prefix and reserves DELEGATE and NONE. At the observed 32
candidates only 30 ordinary names can be scored. A later tool cannot
win. Class filtering then retains unclassified tools, so the model
still pays to read definitions D1 never compared.

Reuse the current board goal matching, explicit planner names, registry
help, permission-filtered menu, observation history and pre-call shadow
path. Workbench already executes through the node's callback allow-list,
but its five signature hints are distinct from ordinary function schemas.
The callback model receives no per-action D1 shortlist. Neither the
model menu nor the Oracle's score confers permission. Preserve controls,
the original class map and gates, the allowed set, optional exploration,
creative parts, and automatic repair menus. Benchmark with d1 verified.

### der-981 | Put admitted relevant names before the D1 cutoff

Same harness as der-980, verified D1 on 8094, one trial per cell.
DeepSeek and GLM respectively, reply seconds / total recorded tokens

- c15 36.99 / 18,799 and 72.96 / 33,501. Both passed 10 hidden checks.
- pagefix 84.05 / 96,979 and 97.72 / 165,847. Both final v3 pages
  passed visible copy below heading and no overflow at 390/820/1280.
  Both intermediate v2 pages overflowed. No speed claim.

All 12 logged advisory picks now named page tools. Aligning each pick
with the first subsequent logged run_node action before the next pick
gave 5 matches in 9 paired actions (three unpaired), previously 0/11.
Matching an action is agreement, not independent verification of quality.
The scorer still misses board_open and sometimes confuses editing with
checking. GLM repeated invalid page_edit and page_check parameters in
the separate Python path. A better top choice alone cannot fix that.
The ordinary GLM requests still carried 56-58 schemas. The next experiment
changes presentation only. Keep the control slots, dispatch permissions,
class map, and calibration policy intact.

### der-982 | Discover additional tool families through registry help

Same four verified D1 runs as der-981. DeepSeek and GLM respectively

- c15 23.68s / 20,285 tokens and 42.49s / 19,197. Both passed 10/10.
- pagefix 45.47s / 90,334 and 74.34s / 151,030. Both v3 heads passed
  the same six viewport checks combined. Both v2 heads overflowed.
- Estimated schemas per ordinary page request fell from 14,196 to
  10,929 tokens and 14,455 to 11,825. Prompt cache and call counts
  varied. The coding control also varied despite no board projection.
  Do not attribute wall time changes to the menu alone.

Registry replay on 68 tools exposed 44 definitions initially. All 24
other names were listed and resolved through the bridge. Promoting
scene, video and CAD families grew the view to 47, 59 and 63. Clearing
focus returned all 68. Neither live page run queried help. GLM again
used a positional board_open argument and guessed nested page_edit
operations and conditional page_check parameters inside Workbench.
A later ordinary edit used an invalid set_html argument too. Names
alone do not communicate these contracts. These trials measure page
repair and coding, not creative variety or readiness to enforce a
Workspace class policy.

### der-983 | Supply argument contracts with Workbench callback hints

Reused the registry's required keys, descriptions of nested operations
and optional-field requirements for the existing five signature hints.
The Workbench proxy requires keywords for Workspace callbacks. Its old
signature display looked positional. No extra model or ranking call.

Same D1 sidecar and provider, one live run per cell, DeepSeek then GLM

- c15 22.45s / 17,317 tokens and 36.08s / 15,221. Both passed 10/10.
- pagefix 79.64s / 124,673 and 72.13s / 141,806. Both final pages had
  exactly one copy of the line, visible below the heading without
  overflow at 390/820/1280. DeepSeek fixed overflow in v2 then added
  the line in v3. GLM added it in v2, still overflowed in v3 and fixed
  the width in v4.
- GLM Workbench requests 9 to 6 versus der-982, failed scripts 3 to 1.
  It opened and edited correctly on first attempt but still supplied
  incomplete interaction arguments to page_check. DeepSeek Workbench
  requests 3 to 4 with zero dispatch failures. It inspected the original
  page first, triggering repair before the requested edit. Ordinary
  requests rose 6 to 8, and 8 to 9 for GLM. Both took longer than
  der-980 pagefix despite lower total tokens. The coding controls varied
  too. Do not promise an end-to-end latency gain.

Recommendation for D1: retain tool_choice and measure Workspace family
coverage and next-action agreement separately on real held-out runs.
The current action-class evidence is about coding. A possible shadow
job would predict which operation's schema will be needed at the next
model boundary using object kind, revision and open evidence. Measure
usable coverage, bad argument calls, total tokens, latency and final
quality against the current projection. Never use the model's chosen
action alone as a success label or put a blocking prediction on each
Python callback. A lookup failure, unsupported parameter combination
and a stale revision require different evidence.

### Why der-983 page replies took longer than der-980

Reconstructed from der-98{0,1,2,3}-pagefix-{ds,glm}.out under
D:/IRIS/scratch/alone/fieldwork. Union of transport starts to router
usage through synthesis (one-second timestamps, overlap of plan and
label counted once). Dispatch durations use one TOOL_DISPATCH kind=tool
entry per page_check, including failures. Oracle picks use logged
latency_ms. These cover different parts of the path, not a complete
additive accounting of wall time.

| Trial | Reply s | Transport s approx | page_check s | D1 picks s | node + code completion tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| 980 DS | 78.60 | 66 | 3.13 | 1.70 | 3631 |
| 981 DS | 84.05 | 67 | 3.12 | 1.08 | 3264 |
| 982 DS | 45.47 | 37 | 3.59 | 0.98 | 2472 |
| 983 DS | 79.64 | 59 | 13.14 | 1.86 | 4789 |
| 980 GLM | 65.70 | 52 | 7.26 | 1.94 | 1486 |
| 981 GLM | 97.72 | 74 | 12.33 | 1.80 | 1717 |
| 982 GLM | 74.34 | 58 | 11.21 | 1.91 | 1445 |
| 983 GLM | 72.13 | 50 | 11.66 | 2.35 | 1191 |

DeepSeek 983 checked the original page, then the width repair and
then the copy change. GLM 983 needed v4 to eliminate overflow. Keep
verification after mutation. Fewer input tokens do not imply fewer
generated tokens, requests, revisions or browser measurements. No
evidence here for suppressing checks or imposing an action sequence.

## Plate capability audit (2026-12-17) | ownership and traversal

Scope is the existing execution path at 148bd2ba. Historical boards
and logs demonstrate reachability only. No consumer or policy change.

### 1. Who owns a capability?

- BoardService.KINDS (backend/workspace/board_service.py:75) describes
  18 stored kinds. The board's element_registry (board_tools.py:244)
  reads lib/workspace/elements.json. Its 25 entries include camera,
  dock, selection and other UI elements. The page actions list only
  board_add kind=page. Media groups unlike objects. board_read offers
  these even on a blank board, with details via elements=true.
- The executable definitions live in tool_registry._board_tool_specs
  and the registered catalog. The kernel intersects them with node mode
  and workspace_output. Authorization and live domain checks still run
  at dispatch. Neither a type nor a registry help response grants access.
  The same kind can represent a video program and its exported blob.
  Object role, operation and version matter alongside kind.
- board_read returns user_context from view_report. voice_target prefers
  holds, rejects ambiguous, removed and parked targets and expires stale
  reports after 120 seconds. This is gesture evidence. It need not equal
  a background worker's target. Do not make UI selection a shared cursor.

### 2. Does a dependency edge move a worker to a plate?

No. Each tool addresses an object. A worker can issue several calls
within the same node. board_read and board_find expose addresses and
outgoing link strings. board_open reads a head, board_add can link,
and board_layout can manage links. BoardService.link records produced,
depends, comment or user relations. None schedules another DER step.

Read-only trace under D:/IRIS/scratch/alone/fieldwork, matched to
D:/IRIS/store/boards by trial ID. In der-929-studio-ds, x3_s0 ran
alone between node start and done. Successful actions addressed
document 70af47b82e12, code 5b47f34e4e10 (graphic, update, reopen)
and video 1e235d759685 (edit, export). x4 later opened the export.
The plate switches did not require splitting x3_s0. This predates
dynamic discovery. In der-983-pagefix-glm, s1 used Workbench callbacks
to read, open, edit and check, including a failed check followed by a
successful one. The enclosing Python call can succeed even when a
callback failed. Measure both.

### Why traversing only visible board links misses real work

In iris-611-studio-ds the v3 video head has just one outgoing board
link, produced to its export. Its Reel contains two media handles and
graphic_source points to code 241f73ec4968 v4. The v3 head in
iris-612-studio-ds also references code despite only an export link.
iris-614-studio-ds has five distinct media handles and one export link.
These observations come from the saved programs, without assuming the
media is still available. Traverse typed inputs via composition.py,
plateref and media provenance, separately from user-authored links.
A missing edge is not proof of independence. A nearby scene is not
proof of use in a cut. Keep explicit version pins and ambiguous or
unavailable inputs visible.

### 3. What survives a plate change?

- Inside a node, both routes enter kernel/der/node.py _execute and
  _dispatch_observed. _fill_plate can supply a missing address for
  covered calls from a repair, revision pin or sole used plate. With
  several plates and no pin it declines to guess. This is a target
  convenience, not a semantic model of a parent and its sources.
- A dispatch tracks board observations through ContextVar. The stamp
  includes head version, update time and removal. BoardService._writable
  checks live inputs and refuses conflicting, stale or removed ones.
  der_loop.inherit_observations copies stamps along required dependency
  edges. A conflicting join requires a fresh read. Sibling hints never
  imply authority. A check of one revision cannot verify a later edit.
- DirectorQueue.session_view refreshes at model boundaries through
  run_node._shrink and _outgoing on both routes. It presents at most
  eight other steps, 200 characters each. The shared live effect is a
  last observation. It does not carry a complete arrangement of layers.
  CLM can set aside older results and restore references. That preserves
  access to recorded data without continuously showing the full scene.
- _der_node_evidence supplies bounded summaries, gathered facts, ruled
  out options and up to three child outcomes. _attempt_evidence carries
  up to six calls. Workbench seeds task, goal, steps, memory and files
  through admission policy. Its namespace belongs to a conversation,
  with one code node holding the claim. A script sees callback results
  directly. The next model call sees what is surfaced through the
  script and context, not the whole interpreter. A fallback carries up
  to five callbacks plus the last enclosing call. Workbench manager
  lifetime ends on idle, close, workdir change or backend shutdown.
- _der_step_brief reads blueprint.inventory at blueprint node start.
  It skips parked plates and plan cards, takes up to 40 entries and
  budgets 1,800 characters around composition summary and batch notes.
  composition.snapshot derives video roots, timeline, sources, comments
  and export state. Multiple unresolved roots are listed. The summary
  is neither a continuous subscription nor an equivalent projection
  for every other lens. A sibling revision or a new medium warrants a
  targeted reread before relying on layout or committing an edit.

### 4. Can the agent discover an unplanned operation?

There are three different sets. Keep them distinct in any future fix.

1. Mode and catalog. board_relevant checks task or goal prefixes.
   workspace_output, part specs, browser availability, specialized
   menus and repair scope constrain the operation set. Direct mode
   can bypass the model loop. A web_page output, for example, has
   board_add, board_update and page_check. The generic discovery
   projection does not override this scope.
2. Ordinary admission. With IRIS_CLM_OFFLOAD=1 on broad menus,
   _clm_menu_budget spends 15% of the window on schemas. Priority
   comes from the existing five-name board matcher, explicit names,
   output tools and part tools. run_node builds allowed from the
   resulting ctx.tools (node_executor.py:2090,2865). A budget cut can
   therefore remove a callable operation before D1 is asked.
3. Presentation. _focus is computed from already offered tools.
   The ordinary chooser ranks candidates before its cap. After its
   shortlist, _discovery_menu advertises deferred names through help.
   When focus is active, help, successful typed opens and attempted
   board calls can grow it. It accumulates families within that node,
   without following links or dropping an earlier focus on a switch.
   A miss clears it, restoring the admitted view. With no initial
   focus, typed promotion is skipped. Registry documentation can
   describe a tool outside allowed, but cannot authorize or restore it.

Workbench branches only on eligible nodes without _required. Its
callback allow-list intersects the mode menu with the full offered
catalog, excludes recursive Python and applies the browser gate.
It is independent of the ordinary CLM schema budget. A code node
sees Python plus bounded signature hints and, on the standard broad
non-browser script path with help, a directory. It can request
tools.tool_help inside a script. A typed callback result does not
rebuild that directory or change the ordinary model's focus. The
script has no per-statement D1 choice. A fallback may therefore know
an operation by name yet encounter a different admissible set.

### Registry replay and decision

Local, read-only replay of register_builtin_tools, to_function_schema,
NODE_TOOLS plus NODE_BOARD_TOOLS and recall_memory, _clm_recall_menu,
board_tools_for_goal and _OUTPUT_TOOLS, _clm_menu_budget and
_discovery_menu. No previous menu, planner tools, forced pick, provider
or Workbench Python addition. Goal equals task. 67 schemas before the
budget, including 47 board tools. This isolates menu construction.

| Task | Window | Admitted | Board | Deferred from admitted | page_edit |
| --- | ---: | ---: | ---: | ---: | --- |
| Add the line "Open daily" under the heading of my Night desk page on the Workspace board. | 32768 | 21 | 5 | 0 | absent |
| Same request replacing only Add with Put | 32768 | 26 | 6 | 2 | present |
| Add wording | 1000000 | 67 | 47 | 24 | present |
| Put wording | 1000000 | 67 | 47 | 26 | present |

Both 32K variants had page_check and tool_help. The prefix ad in
_BOARD_NEED matches Add and gives image_edit and image_export two
priority positions. With board_read and board_open, only page_check
fits the five-name priority list before the budget pass. The later
uncapped focus pass cannot recover page_edit. The earlier million-token
live page runs should not be attributed to this small-window failure.

Recommended order, without changing execution in this audit

1. Separate the authorized node catalog from the schema display
   budget. Share one operation lookup across both routes. Retain
   specialized restrictions, browser toggle, claims and write guards.
   Verify discovery and invocation separately on small and large
   windows, including a denied tool and a Workbench fallback.
2. Derive the current target and its usable operations from explicit
   addresses, typed reads, role, version and known bindings. Keep the
   parent objective and return address when visiting a source. Use
   existing observation stamps and composition readers for targeted
   refresh on changes. Preserve ambiguity, user holds, pinned history,
   new plates and blank-board creation. No automatic traversal of
   cycles, unrelated links, new graph database or per-lens script.

3. Reassess D1 only after comparing that deterministic baseline to
   the existing tool_choice on held-out cross-medium work. The
   remaining prediction question is which additional authorized
   capability, if any, is worth surfacing before the next model
   request when neither plate state nor explicit intent answers it.
   Include an abstention and an on-demand route regardless of rank.
   Score ordinary actions and the first relevant Workbench callback
   separately. Capture the pre-call view and distinguish an unused
   prediction from an inaccessible tool. Model agreement alone is
   insufficient. Check successful operations, revision correctness,
   dropped links, visual quality and independent completion first,
   then unnecessary schemas, retries and latency. A conditional field
   error on a known tool is an argument problem, not a discovery miss.

No new consumer is justified by the reachability evidence alone.
Nothing in this audit authorizes D1 to select plates, change pinned
versions, enforce a creative sequence or decide that work is complete.

### Verification for this audit

184 passed, one warning. Unchanged contract modules for board tools,
composition state, DER graph expansion, plate references, revision
loop, Workbench callbacks, node tool menu narrowing, tool choice
menu reachability and CLM record expansion, plus the CLM offload
node behavioral module. These checks do not establish parity across
window sizes or creative quality. The Add/Put result above is an
independent registry replay. No live provider run or generation was
needed for this documentation-only audit.

## PC1 | Budgeted display, mode-scoped board access (der-984)

The earlier audit describes the baseline. The kernel now retains the
board subset of its mode-filtered catalog before advisory and CLM
cuts. Missing names remain callable through native dispatch and
discoverable via help. The next ordinary request can show one
requested schema with full parameter definitions. CLM counts it
before shrinking history. Python-only contexts do not inherit this
native allowance. Workbench callbacks keep their independent gate.

The registry replay above at 8,192, 32,768 and 1,000,000 tokens covered
all 47 board names either directly or through the directory for both
wordings, a generic board request and a promo request. At 32K Add still
needed help, Put exposed page_edit immediately. This checks reachability
of names separately from live calls. The isolated D1 runs used a large
window, not a forced small-window provider configuration.

| Provider model | c15 reply s / tokens | pagefix reply s / tokens |
| --- | --- | --- |
| DeepSeek V4.1 Flash | 54.28 / 28,481 | 64.13 / 117,720 |
| GLM 5.3 Flash | 58.39 / 25,396 | 113.30 / 148,062 |

Both passed 10 hidden coding checks and produced one copy below the
heading with no overflow at 390, 820 and 1280 on v3. GLM used 12
Workbench requests and one failed page_check, with repeated reads.
A GLM coding command alone took 20.025s. No speed claim.

## PC2 | Plate-aware operation discovery (der-985)

Replaced ambiguous ad prefix matching with an exact short noun and
advertising terms. In the same registry replay, both Add and Put
immediately exposed page_edit, with all 47 names visible or listed
at each window. Explicit unpinned addresses can prioritize applicable
operations from already loaded board headers. Unknown and cold targets
fall back to ordinary discovery. A board_open result carries scoped
operation names for scripts and native callers. Python signatures
prioritize applicable operations. A program and its rendered file
get different suggestions. Direct reads and write guards still apply.

Read-only BoardService.rehearsal on der-929, iris-611 and iris-614
studio boards identified video_edit and video_export for editable
programs, video_inspect for exported video, and scene operations on
model3d. Both der-984 page boards resolved page_edit and page_check.
No renderer or filesystem writes to those boards.

| Provider model | c15 reply s / tokens | pagefix reply s / tokens |
| --- | --- | --- |
| DeepSeek V4.1 Flash | 53.01 / 19,212 | 117.82 / 160,020 |
| GLM 5.3 Flash | 81.63 / 22,935 | 111.52 / 129,092 |

Both coding runs passed 10/10. Final page heads (DS v4 and GLM v3)
had one copy below heading and passed all three widths. GLM had two
invalid page checks and one failed edit. DeepSeek used 12 ordinary
requests, up from eight in der-984. Its higher time and token count
remain part of the result. These are individual trials.

## PC3 | Revision-bound observations (der-986)

A successful board_open leaves bounded metadata in the existing
call evidence for both paths. Reuse the CLM session view to compare
loaded headers, including embedded graphic sources, without changing
write authority. See DER_DAG.md for limits and dependency scope.

In an isolated rehearsal of iris-611-studio-ds, video 9758e8ce2a0a
v3 referenced graphic source 241f73ec4968 v4. A source edit to v5
reported changed, deletion reported unavailable and restore and
reopen retained the pinned v4 alongside current v5. The real board
was untouched. This checks references, not scene quality.

| Provider model | c15 reply s / tokens | pagefix reply s / tokens |
| --- | --- | --- |
| DeepSeek V4.1 Flash | 98.78 / 32,754 | 38.89 / 55,404 |
| GLM 5.3 Flash | 57.18 / 24,275 | 87.40 / 133,227 |

Both coding runs passed 10/10. Both v3 pages had one copy under the
heading at 390, 820 and 1280 without overflow. DeepSeek and GLM logged
4 and 7 observation refreshes respectively, zero skipped. Neither
coding run logged a plate refresh. GLM again attempted a partial
page_check, clicked a static heading and submitted a malformed
set_html classified as a crash. PC4 and PC5 address these distinct
issues. Latency remains variable.

## PC4 | Page evidence (der-987)

Observe alone reads one visible CSS match. An optional expected_text
compares whitespace-normalized text. Click still requires both fields
and a transition. Separate scopes include viewport, selector and
expected value. A bad selector is inconclusive. It cannot establish
a mismatch or trigger a correction by itself.

Rehearsing the GLM der-985 v3 page, h1 + p returned Open daily on all
three browser sizes with no interaction proof. Adding click=h1 failed,
as did the wrong expected text. Ambiguous, absent and null selectors
gave no proof. The live pagefix runs both finished at v3 with one copy
below the heading at all three widths. DeepSeek used 82,921 tokens in
63.64s and GLM 201,770 in 171.79s. GLM still tried an invalid request.
Its later script lost views on a repeated page_check. Isolated replay
confirmed the third call returned the outer success/result wrapper.
PC6 follows up on this failure separately.

## PC5 | Rejected edits and indexing (der-988)

The registry exposes op and common edit fields. The bridge preserves
invalid_params. Missing arguments now name the field. Invalid batches
return before upsert. Index -1 selects the last matched element.
Rehearsal through the bridge left der-985 GLM v3 intact after an empty
batch, invalid item, malformed second edit, bad CSS selector and
out-of-range index. A final -1 edit updated only the last paragraph.

DeepSeek 68.33s / 116,179 tokens and GLM 76.79s / 102,050. Both final
v3 pages had one copy under the heading without overflow at all three
widths. GLM initially submitted an invalid observe, then measured
the text successfully at all three sizes on both v2 and v3. Only v3
passed layout. DeepSeek ran layout without a static reading. No live
malformed set_html this round, so the category check relies on replay.

## PC6 | Cache payload parity (der-989)

On der-987 GLM a board repeat immediately preceded KeyError on views.
The third identical page_check on a rehearsal of der-985 returned
success/result instead of views at top level. The existing dispatch
repeat fixture also returned a string on the first write and a dict
on its retry. Both cache stores now take the already projected
DispatchResult.result. Replaying the same inputs preserved views and
the string. One file write executed and the third attempt remained
blocked. Three v3 readings returned Open daily. After a local edit
the same selector read Changed at v4 and failed the old expectation.

| Provider model | c15 reply s / tokens | pagefix reply s / tokens |
| --- | --- | --- |
| DeepSeek V4.1 Flash | 28.86 / 20,460 | 79.20 / 91,537 |
| GLM 5.3 Flash | 107.22 / 18,866 | 86.76 / 125,685 |

88 dispatch and Workbench tests passed. Both models passed 10 hidden
checks each. DS v3 and GLM v4 each had one copy below the heading
without overflow at 390, 820 and 1280. GLM recovered from an invalid
observe. No live cache hits on these four runs, so replay establishes
the fix. These are individual serial trials with parallel DER disabled.
They establish neither a speed trend nor creative quality. No new D1
consumer or model-specific prompts.

## KR1 | Delivery and stall audit

The unaided krib-solo-glm trace split 24 candidate clauses and kept
12. "Make a finished" was a fragment. "Deliver the MP4 in this project"
and "tell me where it is" stayed open after a file existed. C stayed
at 0.75 and the streak gate fired after s4 and steer-7. This was a
replan, not evidence of a parent splitting the cut across workers.
The baseline was manually stopped at the owner's request during steer-12.

Native final export receipts had no equivalent on Python callbacks.
A reused export lost its measurements and could mask a failed check.
The common call evidence now carries receipts. Finalize checks the
current design, export, blueprint owner, project, file stamp, check
status and requested audio before applying delivery facts. A verified
path is available to the final reply. These facts cannot judge taste.
The existing cap and one-step film duration rules remain in place.
177 targeted tests passed, one skipped. No tests modified.

### KR2 - current frames and authored motion (2026-12-17)

GLM's nine rendered versions revised the ending while the same two
0.1x passages stayed in place. A style supplied implicit repeated beat
effects after linting. Leave beat hits to the author. Read effective
effects and normalized timing in review. A true freeze clones one frame.
Sample held and very slow joins alongside the overview. With no matching
export, use a current preview and label it, never pass an older sheet as
current. Workbench preserves the last tool-produced sheet for vision.
Replay of v30 found both joins. Four samples of the held source shared
one hash while the moving source had four. Four out-of-order requests
including a duplicate took 8.93 seconds in one render. The unchanged
13-suite media/Workbench selection passed 252 checks. A checked current
single delivery at queue completion leaves remaining facts to bounded
continuation instead of a wholesale coverage replan. It grants no
creative approval and does not defeat topology or failure recovery.

### KR3 - first replay, project inputs (2026-12-17)

DeepSeek krib-kr2-ds (723.76 s, 524547 recorded transport tokens)
saved a blueprint but never imported the inputs. Nine dependent steps
were abandoned before the recovery split. Its proposal repeated enough
request terms to show 10/12 addressed. Reserve delivery facts even before
the first receipt. The planner and Workbench had a folder view that the
native direction, production and recovery contexts lacked. Reuse ground
on the matching bound project only, names/sizes without reading text
bodies. Allow read-only inspection during direction. A separate failure
lost 120 seconds to two identical 60-second reads after a truncated
55.9-second response. Combine those default windows on slow truncation
only, preserving caller deadlines. The unchanged 23-suite selection
passed 280, skipped one. A 50ms listing cutoff truncated four of six
heads on one loaded run (isolated baseline passed, unchanged rerun
passed). No timing limit changed in ground.

At 23:49:14 GLM krib-kr2-glm revised v15 to v16 (verdict same).
The goal tracker still lacked orientation and chosen duration although
the probe measured 1920x1080 and 66.7 s. Carry the stream through both
paths. At 23:49:16 finalize enqueued a bounded cover step. The resulting
queue was no longer complete, so the check on complete delivery alone
missed this order. Coverage-rate steering replaced the check before it
ran. Count pending bounded fact checks alongside original steps in
_plan_steps_open across Workbench and Workspace. Ordinary discovery,
other recovery triggers, and the per-fact attempt limit are unchanged.

### KR3 - recorded trials and offline replay (2026-12-18)

The trial gate was exercised. Creative acceptance failed. Same brief,
original files only, independent folders. Totals below sum transport
records, including repeated input. They omit some discarded responses.
Different builds make these unsuitable for a model ranking.

| Trace | Wall time | Recorded tokens | Observed outcome |
| --- | ---: | ---: | --- |
| krib-kr3-ds | 961.80s | 2,687,002 | Error. P2 audio draft only. P1 shot-map document missing. Recovery succeeded on audio but failed for P1, blocking assembly. No final movie to judge. |
| krib-kr3-glm | interrupted | 4,531,703 | Invalid comparison. I changed code during the run. Lazy loading paired old reel with new lints. Five text measurements failed. |
| krib-kr4-glm | 1733.45s | 1,063,046 | Clean 9eae43b1, error. Imported sources and prepared assets, then three assembly completions spent 19,402 + 35,786 + 35,786 tokens without usable output. The 600s no-progress guard ended the turn. No final movie. |

Diagnostic only: the interrupted GLM plate obj:1993e68f4728 v13
matches export version 5 by SHA-256. 42.14s H.264/AAC, 1080p30.
Audio correlation puts Ark at 24.705s. 11/30 shot starts within 60ms
of detected beats (median deviation 101.5ms). Two 0.4s freeze flags at
11.07 and 24.90. Transparent graphic in the program, source cards
still visible across the closing sequence. Revisions did not establish
motion continuity. Earlier v6 and v10 repeat imagery at 31.28-33.38.
Offline review reuses frame fingerprints for an advisory comparison.

GLM owner collision: x8 added x13 while x10 already owned assembly.
Replaying the recorded proposal with the original dependency list and
saved part kept x10, preserved x7/x8/x9 and retained the proposal in
its brief. Explicit part IDs are more reliable than language. Only an
exact action and ID title gets automatic matching. No general semantic
deduplication claim. The repeated generic recheck instruction was
removed. Its causal effect on model choices has not been measured.

#### Replay scope

Run python -m scripts.der_replay_panel --out replay.html --validate
--board path/to/board.json trace.out (more logs accepted). Keep local.
Event filtering and warning jumps use line numbers. The coverage replay
isolates a logged pending check and calls _plan_steps_open under four
states. The overlay replay uses the stored source version, not the head.
Neither reconstructs hidden model state. Older runs lack per-image
attachment receipts. Never infer perception from a successful tool call.

Standing checks still red: integrity expects "sub-task" while the split
line says "2 parts". Tool resolution has four failures including a
synchronous fixture reaching a coroutine runner. Vision routing
expects the earlier local lease ladder vs current shared fallback
(seven checks). These are outstanding discrepancies. No test changes.
Current targeted vision autoload, tool decision and narration selection
passed 35 tests. Other selections overlap, do not add them. 252 passed
after missing measurements were scoped separately. 270 passed and one
skipped on plan changes. 82 passed for frame review. 22 passed on
transport after f0de8b2e. The retry change has no live confirmation.

Next evidence needed: receipt of each model-visible reference, exact
artifact and revision consumed by a review, finding with measured scope,
then the same probe on the changed result. Keep absent evidence unknown.
Mark a review incomplete when probes fail. Use independent human review
for taste. Freeze code across trials, including modules imported lazily.

## Reasoning continuity first pass

Commits `9da6788e`, `61f74e36`, `740de541`. MCM decisions
`pin_68f4b25b99e6`, `pin_e99c06b2663b`, `pin_872ea103d2dd`.
See [DER §0](../../architecture/DER_DAG.md#0-the-idea-in-one-paragraph).

### What changed at each boundary

| Boundary | Effect and limits |
| --- | --- |
| Queue to initial context | Exclude withdrawn work and split candidates from previous results, including Workbench steps. Hide a held parent's failed result. Retry evidence still comes from its own node record and calls. |
| Parallel work to next call | Order eight advisory rows by dependency relationship. Hard ancestry is cycle bounded. Concurrent operations can still use distinct requests. Live updates do not interrupt an in-flight inference. |
| Split to join | Nested children recover the parent's input priorities. Only the selected leaf supplies trace provenance after settlement. Existing outcome rules still decide the winner. Isolation here concerns context. Concurrent side effects still require the resource guards. |
| Edit to next decision | Show up to four current-turn open facts even without an open plate. Compare metadata for up to six recent file keys and six plate addresses. Direct reasoning lacks the tool loop's plate refresh. A probe cannot resolve a conflicting read. These limits can omit relevant changes. |
| CLM and tool discovery | Budget the advisory message during shrink, restore and tool gauge estimation. Inspect the unsupplemented transcript for the last tool. The extra message previously hid board_open from the short-window blueprint path. |
| Stop, steer, restart | Existing turn and binding guards remain authoritative. A cold board requires reopening. Queue observations and winner references remain process-local. |

### Offline measurements

Reconstructed 35 operations from blueprint AMEND step, after and goal fields
in krib-kr2-ds, krib-kr3-ds, krib-kr3-glm and krib-kr4-glm logs.
Compared DirectorQueue.session_view at `1d51b7b7` and `61f74e36` once per
operation, with no invented result bodies. Counted direct predecessor IDs
shown as settled and estimated each advisory message with context_gauge.

| Projection scenario | Visible inputs before / after | Estimated tokens before / after |
| --- | --- | --- |
| All preceding operations settled in log order | 48/48 → 48/48 | 2935 → 3194 |
| Earlier dependency levels settled, peers active | 48/48 → 48/48 | 2993 → 3255 |
| Synthetic saturation, every non-input sibling showing an effect | 25/48 → 48/48 | 3706 → 3888 |

The saturation row is a ranking stress case, not an observed schedule.
Ordinary replay gives no evidence that losing direct inputs caused the
promo failures. Dependency depths remained 8, 9, 5 and 5. These estimates
exclude file and plate metadata, model output and actual elapsed time.

In a separate temporary-project exercise, a two-level split published the
selected leaf once. Using the extracted refresh functions and real file
and board services, an external edit changed the displayed file status and
plate head from v1 to v2. Both stale writes failed. A fresh board service
reported unavailable before a read and v2 afterward. The queue stayed in
memory during this exercise. This covers a cold board and leaves full
process recovery open.

Targeted suites yielded 194 passes and one existing permission-bridge skip,
then 136 passes in overlapping CLM, blueprint and executor suites. Kernel
globals and manifest checks passed. Remaining evidence includes complete
queue recovery, invalidation of previously covered goal facts, and paired
model runs measuring repeated work, critical path, actual tokens and
independently verified quality. No claim about model taste follows from
the replay.

## Process recovery and revision coverage

2026-12-18. Applies to real turns holding a keeper ticket. The earlier
process-local observations above describe the baseline. Changes include
`3a1c4305`, `369fbba9`, `fa5613cc` and `1fcb1ad8`. See
[CLM](../../architecture/CLM.md#working-memory-and-restart-2026-12-18).

### Lifecycle and limits

- Save an operation projection at dispatch and settlement. A replacement
  ticket claims the interrupted turn before REST dispatch. Validate the
  registered project and workdir, preserve operation IDs and both edge
  types, and reconstruct pending goals through the normal permission path.
  Completed IDs suppress redispatch. An active split recovers at the parent.
  Stale observations reopen the operation and its hard descendants.
- A fingerprint precedes effect dispatch. Keep ambiguous writes fenced
  across changed arguments for the same normalized file or plate. Legacy
  tickets with no target fall back to tool identity. A separate operation
  can run a command again when the former operation settled with one
  successful command. That is fresh execution under current permissions.
  External calls, shell aliases and effects internal to arbitrary scripts
  have no exactly-once guarantee.
- Revision evidence is observed metadata. Native file and board tools
  contribute stamps. The Workbench worker observes up to 64 project reads
  per execution and the parent retains up to 64 per operation. A subprocess
  or external service can have other inputs. Replacing the same file
  between two probes can escape detection if its stamp is identical.
  Coverage is recomputed without stale rows. Old transcript excerpts
  remain historical. A fresh independent witness can still cover the fact.
- A resumed board change can use the original turn's agent upsert only
  for a single unambiguous current head and single change goal. Require a
  matching fresh read and reported measurement, current content and no
  findings on that measurement. A requested behavior or delivery still
  needs its own evidence. Text in source alone proves neither precise
  visual placement nor taste. Missing history leaves the claim open.
- Existing ticket expiry, retry and inventory limits apply. The projection
  has a 512,000 serialized character limit. Checkpoint failures are logged
  and can leave an earlier checkpoint. An unavailable or mismatched folder
  prevents automatic recovery. A full interpreter image, transcripts and
  previously granted permissions are outside the ticket.

### Measurements

One run per cell on OpenCodeGo, DeepSeek V4.1 Flash and GLM 5.3 Flash.
Local logs in D:/IRIS/scratch/alone/fieldwork. Times are seconds to
turn.end for fresh trials and elapsed resume_all seconds in a new backend
process for recovery. Token totals sum ApiHttpxTransport recorded usage
across roles. They include repeated context. Trials use the developer
WebSocket harness, temporary configuration and isolated keeper folders.
The harness disables normal app lifespan and logs missing FFI ledger,
voice and D1 services. The models use the actual provider and tools.
No production speed or installed-app sign-off follows from these numbers.

| Trial | DeepSeek seconds / tokens | GLM seconds / tokens |
| --- | ---: | ---: |
| Fresh c15, der-rc01 | 82.56 / 26,965 | 23.55 / 20,966 |
| Fresh pagefix, der-rc01 | 147.66 / 103,952 | 81.13 / 137,712 |
| Interrupted c15, der-cold02 | 19.58 / 20,196 | 15.85 / 16,438 |
| Interrupted c15, der-cold03 | 12.52 / 13,363 | 15.57 / 5,933 |
| Changed board, der-coldpage02 | 80.81 / 128,847 | 46.76 / 92,986 |
| History reconciliation, der-coldpage03 | 47.17 / 66,319 | 65.14 / 127,335 |
| Scoped reconciliation, der-coldpage04 | 59.17 / 61,008 | 30.53 / 34,673 |

Both coding outputs passed the original 13 visible and 10 hidden checks
including the unchanged-test check. The initial temporary hidden runner
stalled across drives. The completed runs isolated the pytest root beside
the fixture on D: with the same tests. Independent Edge measurements of
the fresh pages found the requested adjacent paragraph in both. Overflow
at 390, 768 and 1440 pixels was 0/0/0 for DeepSeek and 1034/656/0 for GLM.
The GLM desktop probe missed the smaller widths.

For the coding replay both models started with the same captured GLM
ticket. Cold01 returned from chat without entering DER. Correcting the
strategy exposed the duplicate command refusal in cold02. Cold03 ran
only step s3 and got exit zero. In a separate forced-exit replay changing
one file retained one of two settled operations. Replaying an edit with
different arguments to the interrupted file was refused. A different
file remained writable.

For the board replay both models started with the same DeepSeek ticket
observing v1 and separate copies of the v3 board. Coldpage01 was exploratory.
The original report was still in the project and DeepSeek read it. GLM
duplicated the line at v4 then removed the duplicate at v5. The report
was moved out for subsequent trials. Coldpage02 preserved v3 on both
engines but coverage stayed at zero and two additional operations ran.
The confirmation path now follows the original turn group in board history.

Coldpage03 DeepSeek settled both scheduled operations. GLM expected the new
text in the heading itself and proposed a revision. The recovery fence
refused the repeated edit. A clean check of a different scope could still
hide an earlier finding in the coverage calculation. Coverage now consumes
the existing `open_defects` projection. During replay a phone finding at
v3 survived a desktop pass at v3 and a phone pass at v2. Only a phone
pass at v3 cleared that finding.

Coldpage04 on the code in `66f21def` completed s1 and s2 on both models,
with both recorded coverage values at 1.000. Neither model requested an
edit that needed to be blocked. The complete sequence of HTML bodies in
both copies equalled the original three versions. Comparing coldpage02
and coldpage04, reported tokens fell by 53% and 63% respectively. These
are individual trials with variable model choices and machine load.
They do not isolate a CLM speedup. The last targeted revision, goal,
composition and restart run passed 151 tests with one existing bridge
fixture skip. Earlier overlapping suites passed 298 and 176 tests. The
original fixture remains unchanged. MCM `pin_425cadecc4f5` records the
scope check.

The CLM exercise rendered separate expandable results for a successful
command, a plate check with one finding at v3 and a file read. All three
retained their original references. This checks the representation. It
does not show that either model spontaneously writes useful summaries or
that CLM caused any benchmark timing change. The long-term design remains
an editable working view over durable records. The model may revise its
own summary. A changed summary cannot replace observed evidence.

## Model control of working memory, 2026-12-18

The live baseline exposed a gap between the ability to evict a result and
the ability to carry an idea. Of 40 node generations, 14 exposed Python alone.
The other 26 offered `recall_memory` with `set_aside`. Neither model invoked it.
The working view now starts with the task and observations. The model can
revise focus using existing call fields independently of a source pin. See
[editable focus](../../architecture/CLM.md#editable-focus-inside-der).

The table reports reply seconds / recorded provider tokens for one unassisted
run per cell. Both models used the same provider and unchanged task requests.
The coding fixture was c15. The Workspace fixture requested “Open daily”
immediately under a heading on a page seeded with horizontal overflow.

| Model and task | Baseline der-clm01 | Editable focus der-clm03 | Repeat visibility der-clm04 |
| --- | ---: | ---: | ---: |
| DeepSeek V4.1 Flash, coding | 37.5 / 25,092 | 31.9 / 21,219 | 22.4 / 24,197 |
| GLM 5.3 Flash, coding | 38.8 / 32,613 | 21.7 / 21,270 | 22.4 / 21,368 |
| DeepSeek, page | 62.3 / 136,325 | 53.9 / 120,972 | 88.1 / 122,176 |
| GLM, page | 53.1 / 145,704 | 72.0 / 218,049 | 51.8 / 132,729 |

All coding outputs passed 13 visible and 10 hidden checks. All page edits placed
the text correctly. Offline Edge measured zero horizontal overflow at 390,
768 and 1440 px for DeepSeek and for GLM in der-clm03. GLM retained 1034,
656 and 0 px of overflow respectively in the other two runs. Provider delays,
plan choice and machine load varied. No speed or quality guarantee follows.
The discarded der-clm02 prototype broke Workbench D6 by adding a third argument.
The original contract passed unchanged after removing that prototype.

In der-clm03 the working view appeared in 46 of 46 node generations. The trace
matched an existing local note in 24 and an upstream note label in 14. These
counts can overlap. DeepSeek revised focus via Python purpose and native
summaries. GLM used purpose, which can simply label an action. In der-clm04
GLM received repeated-observation feedback twice and continued calling Python
until the repeat guard intervened. Visibility alone did not resolve the loop.

Recovery was measured separately by replaying recorded inputs and focus from
both models through isolated keeper directories at the interrupted boundary.
The old checkpoint omitted all seven file and plate stamps. The fixed version
retained all seven and invalidated five stale notes. One unversioned note
remained advisory. No interrupted operation settled. Median write times per
snapshot over ten writes ranged from 6.5–9.0 ms before and 6.7–7.0 ms after.
An unchanged live page checkpoint separately preserved its 25-character
note for the dependent operation. Only recorded revisions can be compared.

Focused runs passed 229, 60 and 16 checks respectively with overlap. The DER
panel parsed 12 logs. Its broader integrity, tool resolution and vision routing
harnesses failed 1, 4 and 7 checks respectively. The same failures reproduced
when loading the four changed Python modules from baseline bcff49aa. They
include split narration, synchronous tool fixtures passed to coroutine
dispatch, and the local vision fallback ladder. These remain open.

## Reconsidering a stalled operation

### Trace and decisions, 2026-12-18

In der-clm04-pagefix-glm (conv-ba0dc69949), s1 was assigned to locate
Night desk. GLM also inserted the requested line, corrected an invalid check,
measured overflow on phone and tablet at v2, then narrowed its check to
desktop. Changing the printed representation produced no new observation.
Of eight script proposals, six executed. The guard rejected the final two.
The model had received repeat feedback. The external trace shows what it
saw and did, without establishing its internal motivation.

A second failure happened after that stop. A split legitimately withdrew
repair x3 to prevent concurrent writers. The winning child did not remeasure
the page, so the repair disappeared. Another failure surfaced on DeepSeek
during replication. A note matched enough words to support a goal. When
the page advanced to v3, losing that support vetoed a separate current edit.
That led to two more goal pushes and a terminal error on a responsive page.

| Change in sequence | What the comparison established |
| --- | --- |
| 38f76817 attach working state to the last observation | The wire now ends in a tool result in this case. Both presentations elicited another page check from GLM and board_open from DeepSeek. |
| a487f48b reconcile withdrawn repairs on settlement | Replaying the queue went from no repair to one. A narrower check left the two defects open. An unavailable or different project could not inherit them. On live replay GLM got x5 after the split. |
| 901d7a83 group recent outcomes and outstanding scopes on repeat | Replacing the general count with recorded facts still elicited the same action from each model in the paired probe. GLM again needed the split. |
| 51537171 distinguish expired content support from explicit gates | Isolating the stale note with saved board data and reconstructed coverage inputs changed DeepSeek's current edit plus note from 0 to 1 coverage. The edit alone and GLM stayed at 1. |
| 51eecf96 native reconsideration at the repeat guard | GLM proposed the repeated check twice again. With time and calls remaining it switched to board_find within s1. The original repair x3 survived without a split. GLM corrected an invalid page_edit and later an invalid check. DeepSeek closed the initial operation without the switch. |

### Replay and live measurements

For der-reconsider01 through 03 a fresh board received the first six
recorded GLM actions. Generation resumed at the decision that previously
looped. Runs 01 and 02 compared two presentations on the same input,
discarding the control answer. Their totals include that extra generation.
Run 03 used only the current path. Both final replays closed successfully,
with exactly one requested line immediately after the heading and zero
overflow in offline Edge at 390, 768 and 1440 CSS pixels.

| Forced prefix | DeepSeek seconds / tokens | GLM seconds / tokens |
| --- | ---: | ---: |
| 01 role comparison after split repair | 120.2 / 251202 error | 57.9 / 127161 |
| 02 grouped evidence comparison | 60.7 / 108402 | 50.0 / 127563 |
| 03 final recovery | 73.6 / 123161 | 56.5 / 114932 |

The separate der-rethink series used fresh unassisted WebSocket tasks at
each cumulative stage. Workbench fixed c15 Roman conversion. Workspace
inserted Open daily below the Night desk heading on a page with seeded
1400px overflow. DS is DeepSeek V4.1 Flash and GLM is GLM 5.3 Flash.
Each cell reports reply seconds / summed transport tokens for one trial.

| Stage | DS code | GLM code | DS page | GLM page |
| --- | ---: | ---: | ---: | ---: |
| 01 baseline | 28.1 / 25042 | 25.8 / 21779 | 44.2 / 129727 | 38.4 / 116380 |
| 02 observation role | 33.8 / 24884 | 31.7 / 21381 | 78.2 / 113445 | 49.4 / 113214 |
| 03 split reconciliation | 38.1 / 25126 | 23.7 / 21227 | 55.2 / 92076 | 43.5 / 112693 |
| 04 grouped evidence | 31.1 / 10790 | 28.0 / 33255 | 69.9 / 155647 | 44.9 / 121530 |
| 05 coverage | 34.0 / 25375 | 17.6 / 15721 | 66.4 / 134485 | 50.8 / 151481 |
| 06 native recovery | 39.0 / 25292 | 21.1 / 21288 | 66.9 / 175066 | 37.9 / 129977 |

All 24 fresh trials returned ok. Every code output passed the 13 visible
and 10 hidden cases. Every page had the required adjacent paragraph and
zero horizontal overflow at all three widths. In stage 06 DeepSeek's two
repair edits were different. It restored a missing style element after
its first repair. The fresh baseline did not reproduce the original loop.

Focused suites at the five stages passed 149, 66, 149, 151 (one existing
skip) and 189 checks respectively, with overlap. Kernel globals and 408
manifest entries checked cleanly. No test inputs or thresholds changed.

Transport hedging occurred and the shared Oracle was unavailable. The
harness used isolated working projects with long-term memory and speech
inactive. These runs measure DAG and CLM behavior. They establish neither
a speed improvement nor creative quality across media. The guard changes
execution strategy using existing tools and evidence without adding prompt
instructions. Fully autonomous context reorganization remains unproven.
A stronger demonstration would show a model independently updating its
focus and changing strategy before intervention across unseen tasks.

## Working memory across operations

2026-12-18. An autonomous choice needs a visible model action. A change
made by CLM counts as runtime behavior. A scripted replay only establishes
whether a control works.

- **0268073b** connected authorized Workbench callbacks to the same
  `set_aside` handler used by native calls. Previously the callback reached
  the bridge's outside-node refusal. In der-autoclm01, a forced four-action
  prefix added a 4,800-character payload and submitted an actual reference
  from Python. Both next views carried SET ASIDE. DeepSeek finished in
  98.3 s / 150253 tokens and GLM in 72.7 s / 115683. Both saved exactly one
  adjacent paragraph without overflow. The script chose the reference.
- **Rejected experiment** hid all nonclosing focus annotations from replayed
  tool arguments. In der-autoclm02 both models then omitted purpose on the
  next script. GLM still repeated. DeepSeek had a checked output in this
  plan, so its next decision was not directly comparable to GLM's.
- **fa06e578** keeps the newest model edit visible. In der-autoclm03 both
  provider views retained one of six purposes while the record retained six.
  DeepSeek chose board_open then closed (59.3 s / 76083). GLM repeated twice
  and used the existing native fallback (47.7 s / 112774). Both pages passed.
  In fresh der-free03 GLM independently changed focus from reading to rewriting
  to testing. DeepSeek replaced native step summaries on open and edit.
  The later GLM verification saw a passing command but ran pytest again.
  Reconciliation logged command_inputs_unknown. No assumption of unchanged
  command inputs was introduced.
- **7dffb0d1** reuses a short model-authored close and a recoverable source
  for optional settled plate reads. This changes the context presented to
  later operations. The normal dependency, tool execution, review and
  synthesis evidence remain intact.

### Fresh WebSocket measurements

Each cell shows reply seconds / summed transport tokens. DS used DeepSeek
V4.1 Flash and GLM used GLM 5.3 Flash. Each stage ran independently on new
projects. Stage 00 is the previous der-rethink06 baseline.

| Stage | DS c15 | GLM c15 | DS page | GLM page |
| --- | ---: | ---: | ---: | ---: |
| 00 baseline | 39.0 / 25292 | 21.1 / 21288 | 66.9 / 175066 | 37.9 / 129977 |
| 01 callback | 58.0 / 21614 | 25.1 / 27170 | 50.7 / 108195 | 42.2 / 113272 |
| 02 rejected | 37.0 / 23709 | 20.2 / 15817 | 68.4 / 95363 | 38.9 / 120377 |
| 03 retain latest | 34.1 / 24290 | 32.3 / 20706 | 55.8 / 122026 | 38.4 / 114528 |
| 04 background reads | 46.5 / 20982 | 24.4 / 20024 | 51.4 / 126875 | 63.5 / 186466 |

All 16 new trials finished successfully. Each coding result passed 13 visible
and 10 hidden cases. Offline Edge measured one requested paragraph directly
under the heading and zero horizontal overflow at 390, 768 and 1440 pixels.
Single trials, transport hedges and an unavailable shared Oracle limit timing
interpretation. These runs used isolated projects without speech or long-term
memory. The tests did not measure film quality.

### Six-sheet memory and coverage

The existing pressure task reads six long sheets, returns ordered codes
and reopens the first sheet. Each node can finish after one read. In this
case earlier results reside in the DAG inputs, outside the active node's
offload units. The effective window was far larger than the task.
At the seventh opening the first user message went from 22095 to 10795
characters for DeepSeek and 20979 to 9984 for GLM. One DeepSeek view
held five optional records of 844–889 characters and one 3098-character
direct input. At a scope change the larger view can return.

| Stage | DS seconds / tokens | GLM seconds / tokens | DER coverage DS / GLM |
| --- | ---: | ---: | --- |
| der-keep03 | 124.5 / 308529 | 64.3 / 294279 | 6/6, 5/6 |
| der-keep04 | 67.3 / 273809 | 59.1 / 263922 | 5/6, 5/6 |
| der-keep05 | 65.6 / 250287 | 46.7 / 220114 | 6/6, 6/6 |

Each run returned all six codes in order and restored seven source records
byte for byte in the harness. The first required fact carried the request
lead-in. Name matching selected Workspace and missed the observed address.
**9d941ee5** uses versioned successful opens for explicit address lists.
Where requested it checks first-visit order and reopening the first plate
after the others. The read gate does not certify the content of the answer.
We separately compared both final texts and observed call sequences against
the fixture. Both final runs had zero blocked facts. Replaying the four
prior sequences with reconstructed plate metadata, a missing or failed
read, a missing reopen, a changed version, wrong order or an answer alone
could not receive full read coverage.

Focused runs passed 189 checks for the callback and each focus variant,
245 for the background projection and 151 with one existing skip for
coverage. Counts overlap. No prompts, tests, retry limits or provider-specific
policies were added. A model can change its focus, and the runtime can
compress background inputs using that model's own summary. Neither provider
demonstrated spontaneous set_aside on these fresh tasks. Consistent
self-directed reorganization before a repeat guard remains unproven.

## KR5 unassisted creative review

2026-12-18. Frozen HEAD `efc43ebf` with the same pre-existing local
configuration changes. The harness checked HEAD and the tracked runtime
diff at the run boundaries. Independent WebSocket turns through OpenCode
Go, Workbench and CLM offload enabled. Each project started with the same
25 files, including six raw captures, Ark and the Apex Loop kit. The
unchanged request SHA-256 was
`64056ff0553093540c5fe0b11e470564cd761f81dea15ec596547bf14a0c0dbd`.
No prior edit, additional direction, manual repair or production code
change. Isolated runs omit the normal speech and memory stack. Transport
totals include repeated input and can omit discarded requests.

### DeepSeek V4.1 Flash

`krib-kr5-ds`, turn `46768808-53a`, **error** in 1872.32 s,
2,170,777 recorded tokens. The final failure report included literal
DSML for blueprint help. The run logged 12 hedges and two transport
stall warnings. The shot search requested the same two groups of three
clips three times. Large requests followed those calls. Request size
alone cannot establish what the model understood.

At 10:41:18 the attempt stall on s3 aborted s4–s8. Nested recovery
resolved both splits at 10:46:19. The original s4 started immediately.
At 10:55:22 a further audio analysis succeeded. At 10:56:19 the turn
stopped with s4 unsettled under the 600 s stagnation check. See
[the two progress measures](../../architecture/DER_DAG.md#progress-within-an-execution-attempt-2026-12-17).
Recovery restored the next operation. The turn never produced the
required edit. No board revision, draft or final movie was available.
Source inspection supplies no evidence of review or correction of a cut.

### GLM 5.3 Flash

`krib-kr5-glm`, turn `5ffd09f3-681`, **error** in 1023.53 s,
4,873,921 recorded tokens. Board revision 53. Eighteen video edits
were rejected against changed or missing state. A second reel remained
empty. The actual reel `obj:b513e11292ba` reached v28, with one final
export at v1 and no draft. The project file `KRIB RUN promo.mp4`
matched the v28 receipt, SHA-256
`33e1632d12f851ba0a489e03da295f01443c9d15b5038422a6dae5237f428c62`.
Independent decode confirmed 1240 frames, 41.33 s, 1920×1080, 30 fps,
H.264 and AAC. All original input hashes remained intact on both arms.

| Evidence | Independent observation |
| --- | --- |
| Music | Waveform correlation of the opening three seconds with Ark peaked at 24.844 s (0.991). Of 15 joins in the 16-shot program, six starts fell within 60 ms of the IRIS beat grid after applying that offset. Median distance 97 ms. This measures scheduled joins, not perceived accents. |
| Opening | The transparent title moved over real gameplay without a rectangle. The graphic built KRIB RUN from styled letter spans. It did not use the supplied transparent logo file. |
| Motion | Two slow shots at 0.45× and 0.5×. From v20 through v28 the freeze items s10 and s14 retained 6.0 and 5.5 s spans. Decoded 96×54 luma differences below 1/255 showed holds around 10.63–16.47 and 24.43–29.77 s. The flag and crown shots lose momentum before switching scenes. |
| Payoff | Around 37.33–40.67 s luma barely changed despite moving footage. The final ramp shot used additive brightness +1.05. The source has detail where the output is washed out. This was not a third freeze command. |
| Correction | Export at 11:12:34 flagged a 5.8 s freeze. No explicit video_review call, later design revision or second export. A successful video_edit return alone did not advance the head. There is no after-render showing improvement. |

After two replans the assembly step steer-19 failed, steer-20 was
aborted and the run was capped at coverage 0.583 with five facts open.
These included landscape and project delivery despite the checked file.
The reply claimed completion. Trace receipt propagation through coverage
and final synthesis separately from the creative defects. Do not infer
that all five facts were satisfied or that a model saw the warning.

### Gate decision

**Open.** Both runs failed end to end. One file was playable. Neither
showed a verified correction. Preserve the unchanged brief for comparison.
Use the local fieldwork logs `krib-kr5-ds.out` and `krib-kr5-glm.out`
with the GLM board and the replay command above. The panel extracted
289 and 418 events respectively. The existing integrity (1), tool
resolution (4) and vision routing (7) discrepancies reproduced. The panel
does not demonstrate that vision routing caused either outcome.
