# CLM - Context Lifecycle Management: architecture and blueprint

The [DER continuity specification](../specs/workspace-hub/tasks.md#der-continuity-across-workspace-and-workbench-req-26-ac13)
tracks what must survive a change of execution attempt across both domains.

### DER execution boundaries (2026-12-17)

The queue identifies work, the context view controls model input, and the project
owns the artifact. Calls inside a node can reuse a view. A retry, split or fallback
can rebuild it. The new view gets the original goal, bounded parent evidence and
recent observed effects. A record can contain excerpts. When a detail matters,
expand the reference or read the current source. An unavailable reference cannot
stand in for an observation.

At a hard edge, `inherit_observations` copies the predecessor's file and board
revision stamps. Different stamps for one target require a fresh read. Order-only
edges and unrelated siblings do not contribute stamps. Split children get private
copies including outstanding receipts. The selected child supplies the parent's
state on settlement. The queue's existing all-settled fallback still distinguishes
completion from independent verification.

Both fixed tools and model-picked calls enter `_dispatch_observed` in
`kernel/der/node.py`. A pending receipt precedes dispatch. A transport exception
leaves the outcome unknown. The same key cannot be blindly repeated. A confirmed
producing call is also protected on re-entry. Checks can run again. A refusal is
an observation for the next decision and supplies no positive verification label.
Do not recover a permission grant from a receipt.

User steering is consumed at step boundaries. A replacement plan gets fresh
queue IDs, including when the planner sends the same local IDs twice. Recovery
maps dependency edges and result placeholders together, preserves the Workbench
brief and checks for missing inputs and cycles before retiring pending items.
A retired branch cannot submit new proposals. A stop or switch detected during
a guarded call prevents publication at the next check. This does not rewind work
already committed before the new direction was accepted.

### Working memory and restart (2026-12-18)

The model can curate its working view with `recall_memory(set_aside=..., summary=...)`.
The latest successfully stored source-backed note follows the producing operation
to its hard consumers and same-work continuations. Earlier notes remain in the
record. The current note is advisory and cannot verify a goal. No private model
reasoning is required or recorded. Prompt compression alone cannot decide which
creative choices should survive.

### Editable focus inside DER

Each operation starts with its goal, visible queue inputs, outstanding facts and
available file or plate observations. The model can maintain one short working
note alongside that structure. This also works before any result is large enough
to offload. In a Python-only Workbench call the existing `purpose` supplies the
current intent. In a native tool call `step_summary` without `step_done=true`
updates the note. Omission keeps it, an empty string clears it, and the last
explicit value in a batch wins. A closing summary still serves closure.

The latest note occupies up to 400 characters in the refreshed task view.
When the model explicitly replaces or clears its focus, the outgoing view
omits the superseded annotation from the earlier call. The newest annotation
stays visible. The original transcript preserves every argument. Closing
summaries, oversized notes, code, executable parameters, results and call IDs
stay intact. Edits describe intent and can precede
a failed call. They confer no evidence, permissions, progress credit or long-term
memory. A source-backed pin and a working note can coexist. A same-work retry
inherits focus. A settled hard input can contribute a 200-character preview.
Order-only neighbors and competing candidates cannot publish notes that way.
The keeper restores checkpointed notes except for invalidated rows and their
hard dependents. Edits since the last scheduling checkpoint can be lost.

The refreshed state travels with the last tool or user message on an outgoing
copy. A tool result keeps its role, so an agent's latest purpose no longer
appears as a separate user turn after that result. The original transcript,
tool pairs and offload references survive unchanged.

On repeated observations CLM groups the count with recent outcomes by kind
and up to four unresolved findings at the last observed plate versions.
This reuses call records, including callbacks inside scripts. A desktop check
can leave an earlier phone finding open. The group is advisory and requires
no new reads. The existing repeat guard still decides when to stop a strategy.
See [DER recovery](DER_DAG.md#current-execution) for the native tool path and
[the replay](../specs/workspace-hub/der-clm-audit.md#reconsidering-a-stalled-operation)
for the limits of model-directed reorganization.

### Result retention

DER can shorten an optional background input on the outgoing request
when offload is enabled and recall is available. The completed operation
must be in the same evidence scope with one successful readable source,
a checked reference, a large result and a closing summary of 1–600
characters. Direct dependencies, unresolved work, competing results,
bound stops and records already carrying notes or slips remain outside
this shortcut. The verifier, Oracle and Workbench step history retain
the original. A new scope can bring back the larger view.

In the [six-sheet trials](../specs/workspace-hub/der-clm-audit.md#six-sheet-memory-and-coverage)
both models recovered the requested codes. Neither independently chose
`set_aside` in those trials. Automatic retention and model-directed
organization need separate evidence.

For automatic offload the result block carries its own short outcome, subject,
revision or findings count where available, plus the existing expansion address.
Explicit reasons and unresolved items take priority. The savings calculation
prices each result's actual placeholder. The original stays behind its reference.
Availability still depends on the record being complete and readable.

The keeper ticket saves a bounded projection of the active queue. Restoring
reconstructs a view from the current project, up to five recent tool observations
per operation and the latest model note. A restored note or a historical command
result never supplies fresh verification. The Python namespace, original prompts
to workers, check expressions, tool arguments and permission grants are not
rehydrated as executable state. See [restart measurements and limits](../specs/workspace-hub/der-clm-audit.md#process-recovery-and-revision-coverage).

**CLM** controls what a model sees in its window: a block leaves the window only through
a gate, keeps an address in the record, and returns byte for byte. It is the context half
of the app's memory design; its execution surface, the Workbench (CLM-11), has its own
document: [`WORKBENCH.md`](./WORKBENCH.md).

The original implementation notes below date from `kernel-split-2026-11-11`. The specs
are the source for intent and measurement; the code is the source for names.

- Requirements: [`docs/architecture/CLM.md`](../../docs/architecture/CLM.md) (CLM-0 .. CLM-11)
- Design (decisions, rounds, ripple map): [`docs/architecture/CLM.md`](../../docs/architecture/CLM.md)
- Tasks and measured results: [`docs/architecture/CLM.md`](../../docs/architecture/CLM.md)
- Kernel layout (where node code lives): [`KERNEL_DECOMPOSITION.md`](./KERNEL_DECOMPOSITION.md)
- Execution model these plug into: [`DER_DAG.md`](./DER_DAG.md)

This is the **app's** context machinery. It is not the MCM dev-memory SDK
(`backend/agent/mcm.py` is a separate, lite port; see `CLAUDE.md`).

---

## 1. The live context view

### 1.1 Purpose

Before CLM, a window that was too full was cut blind: the router dropped the oldest
messages and logged a number. What left had no address and could not return. The model
could not see how full its window was, and three places estimated tokens differently.

CLM replaces the blind cut with a **view over a record**:

- **Record** (append-only): `tool_results` rows in `conversations.db`, plus the existing
  stores (`context_chunks`, `memory_chain`, pins, `memory_events` in `data/memory.db`).
- **View** (in memory, rebuilt per turn or per DER run, never persisted): the list of
  blocks the model sees, each with a reference into the record.

Plain picture: the window is a desk. A paper leaves the desk only into the filing
cabinet, a slip with its number stays on the desk, and the paper comes back by number.
The router cap stays as a last safety net; any drop it makes that the view did not make
is counted as a **blind drop** (an alarm, expected 0).

### 1.2 Components

| Component | File : symbol | Job |
|---|---|---|
| Block, Ref, ContextView | `backend/agent/context_view.py` : `Ref`, `Block`, `ContextView.admit/admit_live/render/units/set_aside/set_aside_batch/restore` | Hold blocks and zones; render provider messages; apply an offload batch; restore a unit |
| Placeholder | `context_view.py` : `render_placeholder`, `parse_placeholder` | One line that names the record row, time frame, domain, reason |
| Offload gate | `context_view.py` : `offload_decision`, `OffloadDecision`, `unit_saving`, `MIN_SAVING` (256), `held_resolver`, `offload_refusal_counts` | Decide if a unit may leave; nine counted refusal reasons (`REFUSE_NO_REF`, `REFUSE_UNREADABLE`, `REFUSE_INCOMPLETE`, `REFUSE_PROTECTED`, `REFUSE_NEWEST`, `REFUSE_OPEN_ITEMS`, `REFUSE_BREAK_EVEN`, `REFUSE_ALREADY_ASIDE`, `REFUSE_NOT_IN_VIEW`) |
| Gauge | `backend/agent/context_gauge.py` : `estimate_tokens`, `ContextGauge.observe/ratio/estimate`, `GAUGE`, `record_blind_drop`, `blind_drop_snapshot` | The one count function: a conservative char estimate times an EMA ratio (alpha 0.3, clamp 0.25..4.0) per (provider, model), fitted to the server's `usage.prompt_tokens`. No tokenizer is loaded |
| Node loop (the pressure site) | `backend/agent/node_executor.py` : `run_node`, `_SHRINK_MARGIN` (0.20), `_gauge_line`, `_ledger_section`, `_clip`, `_ref_line`, `clm_node_stats` | Build the node view, run the shrink at the boundary, re-stretch, emit events |
| Node hooks (record, readability, events, pins, ledger) | `backend/agent/kernel/der/node.py` : `_clm_offload_on`, `_clm_node_hooks` (`record_result`, `ref_readable`, `on_clm_event`, `write_pin`), `_clm_dead_ends`, `_clm_recall_menu`, `_clm_menu_budget` | Bind the record and the event sink to a `NodeContext` |
| Record write/read | `backend/conversation_store.py` : `add_tool_result`, `get_tool_result` (table `tool_results`) | Queue a result on a lane; read it by id |
| Expand / set-aside surface | `backend/agent/tool_bridge.py` : `_expand_tool_result`, `_expand_workbench`, `_audit_pin`, and the `recall_memory` branches `expand` / `set_aside` | The model gets a block back by reference |
| Router cap as alarm | `backend/agent/inference/router.py` : `_cap_messages_to_window` reports to `record_blind_drop` | Safety net, counted |
| Per-call prompt accounting | `backend/agent/inference/router.py` | [Reading the DER usage line](DER_DAG.md#4-node-execution-and-model-views) separates the schema estimate, provider counts and cache hits |
| Baseline instrument | `backend/agent/inference/clm_baseline.py` | Measurement only (section 2) |

`NodeContext` fields that carry CLM (all in `node_executor.py:NodeContext`):
`record_result`, `ref_readable`, `on_clm_event`, `window`, `write_pin`, `dead_ends`. With
none of them set, `run_node` behaves exactly as before (flag off = byte for byte).

### 1.3 Behavior

- **The record.** `record_result` writes a tool result to `tool_results` only when it is
  longer than `_CLM_KEEP_CHARS` (2,500 chars), the tool is not a read tool in
  `_DER_READ_TOOLS`, and it is not `recall_memory` (`_CLM_NO_RECORD`). The write is
  queued (`add_tool_result` never blocks the caller). Row: `id`, `conversation_id`,
  `turn_id`, `step_id`, `call_ord`, `tool`, `target`, `chars`, `cut`, `content`,
  `created_at`.
- **Offload.** At a node boundary, when the gauge count exceeds
  `(window - reserve) * (1 - 0.20)`, `run_node` picks units (a tool call stays with its
  result) by the default order: duplicate tool results, results of verified steps, recalled
  chunks not referenced since admit, old history. A unit leaves only if
  `offload_decision` passes: ref readable (`ref_readable`, a bounded wait on the queued
  write), complete unit, not protected, not the newest unit, open items carried, saving at
  least `MIN_SAVING`. The unit is replaced by its placeholder; the digest (the step result)
  and the open items stay.
- **Re-stretch.** The model calls `recall_memory` with `expand=<ref>` (handled in
  `_expand_tool_result`), or a trigger fires inside `run_node`; the original bytes return.
  Four named failure cases (`pruned`, `reingestable`, `forgotten`, `error`) are shown,
  never an empty reply.
- **Model edits.** `recall_memory` accepts `set_aside` as a string of result references
  separated by spaces or commas, with a reason and optional summary.
  Inside a permitted Workbench script, the synchronous callback reaches the same
  node-local handler. It is bound only during execution and cleared on return or
  error. A memory move does not earn new task evidence. Outside a node the
  bridge returns `case: "not_in_a_node"`. The harness shrink works with a model
  that never edits.
- **Gauge line.** Tool results carry a one-line gauge (`_gauge_line`: used / window,
  count set aside).
- **The band in the chat footer (2026-11-23).** The pill draws the view as a rubber band hung
  on the model switcher. `run_node` reports the view's size through `NodeContext.on_gauge`
  (`_band`): once before a shrink (stretched past the limit) and once at every model call.
  `kernel/der/node.py:_live_band` multiplies it by the gauge's learned ratio, so the numbers
  are the server's tokens; `kernel/context.py:note_context_view` keeps one reading per live
  node (removed in the node's `finally`) and `_emit_context_usage` adds `_context_band` to
  `context:usage`: `now_tokens`, `now_window`, `limit_tokens` (where CLM sets results aside,
  0 with the hooks off), `peak_tokens`, `aside`, `aside_tokens`, `views`. While nodes run it is
  the fullest view against its own model's window; at rest it is the last call. The older keys
  keep their meaning (`used_tokens` = the turn's largest call). Band length is the square root
  of the share, because real views live in the first tenth of a 128k window. It moves in both
  modes; only `IRIS_CLM_OFFLOAD=1` gives it a limit post and a set-aside count. Guard:
  `test_context_band_contract.py`, `tests/frontend/components/ContextPill.test.tsx`.
- **Windows (2026-11-23).** The band, the gauge and the model switcher take a model's window from
  one resolver, `kernel/context.py:window_for`: the provider's own `/models` list (or Ollama's list,
  cloud models only), else the public catalog models.dev by exact id (`provider_catalog.catalog_window`,
  a kept copy in `data/model_windows.json`, refreshed daily off the answer path, capped by what the
  account is served), else a loaded local server's `n_ctx`, the table, then 8,192 logged. The snapshot
  sends `model_windows` (a model nobody states a window for is absent). A model switch sends
  `context:usage` at once. **On a 1M window CLM sets aside only past ~790k tokens**: the rubber band
  works for small windows and is nearly slack on large ones. Guard: `test_model_windows_contract.py`.
- **Pins with provenance.** `write_pin` creates a `PinStore` pin of type `model_summary`
  with tags `model_summary`, `author:model`, `clm`, `conv:<id>`, then links it with
  `derives_from` to each source ref on the `memory_events` lane. A pin never replaces its
  sources and never renders in a system block.
- **Dead-end ledger and open items.** `_clm_dead_ends` reads `dead_ends_for(conn,
  "<session>:<turn>")` (`backend/memory/memory_events.py`); `_ledger_section` renders them
  as a protected block. A repeated dead-end action triggers a re-stretch.
- **DCP removal (CLM-9).** `backend/agent/dcp.py` is deleted. Its job (dedup, error purge)
  is the reversible default order above. `git grep` finds no `dcp.py` module.

### 1.4 Events and where they surface

| Event | Emitted from | Surfaces |
|---|---|---|
| `OFFLOADED` | `node_executor.py:run_node` via `ctx.on_clm_event` | `memory_events` (lane); `memory/surface_queries.py` maps it to "set a thought aside" |
| `RESTRETCHED` | `run_node`, and `tool_bridge.py:_expand_tool_result` on a successful expand | same; "brought a thought back" |
| `PREMATURE_EVICTION` | `run_node`, when a ref returns within a few calls of its offload | same; "let a thought go too early". Count per block kind = the signal that the order or margin is wrong |

The sink is `_clm_node_hooks.on_clm_event`, which calls `_emit_event(kernel, label,
payload)` (`kernel/base.py`). The labels are already in the closed alphabet
(`memory/event_alphabet.py`); no new label was added.

### 1.5 Flags

| Flag | Read at | Default | Meaning |
|---|---|---|---|
| `IRIS_CLM_OFFLOAD=1` | `kernel/der/node.py:_clm_offload_on` | **on in `.env` since 2026-11-23** (owner); code default off when unset | Passes the CLM hooks into `NodeContext`. `0` or unset: the node as before |
| `IRIS_CLM_BASELINE=1` | `inference/clm_baseline.py` (`ENV`) | off | One JSON line per model call and per direct-context assembly in `logs/clm_baseline.jsonl`, written on `lane("clm_baseline")` |
| `IRIS_CLM_DUMP_DIR=<dir>` | `clm_baseline.py` | unset | With baseline on, also dumps message lists to that directory |

Check the live state in `docs/architecture/CLM.md` before relying on a default; the gate
results are written there with date and measurement.

### 1.6 Failure and fallback

- Ref unresolved at assembly: the block renders, marked unresolved, and is counted.
- Gate wait expires or ref unreadable: the block stays. Nothing is dropped on a timeout.
- View raises: the call site falls back to the old list builder, logs, and increments
  `view_fallback` (`context_view.py:count_view_fallback`, `view_fallback_count`). Alarm; expected 0.
- Invalid model edit (unknown id, protected block): the tool returns the reason and valid ids.

### 1.7 Guards

`backend/tests/contract/`: `test_view_parity_contract.py`, `test_view_parity_node_contract.py`
(same inputs, same bytes with no edit), `test_view_offload_gate_contract.py`,
`test_view_refs_contract.py`, `test_context_gauge_contract.py`,
`test_router_gauge_wiring_contract.py`, `test_clm_record_expand_contract.py`,
`test_clm_pin_provenance_contract.py`, `test_view_agent_protocol_contract.py`.
`backend/tests/behavioral/`: `test_clm_offload_node_behavior.py`,
`test_clm_zones_ledger_behavior.py`. `backend/tests/unit/test_view_scaler_injection.py`.

---

## 2. Measurement

CLM's baseline, view parity and offload results are in
[`docs/architecture/CLM.md`](../../docs/architecture/CLM.md) (Waves 0-6, TG-0 .. TG-6).
The Workbench's A/B results are in [`WORKBENCH.md`](./WORKBENCH.md#3-measured-results).

## 3. Status (2026-11-22) - the spec is not finished

- **Built and guarded:** Waves 0-6 code (view, gauge, offload gate, expand by reference with
  the named failure cases, the three events, pins with provenance, zones, the dead-end
  ledger, re-stretch, the landmark header, the counter report, the direct-path offload).
- **TG-2:** cloud arm off 23/28, on 24/28; small-model arm (LFM3-1.7B, 8,192 tokens) 5/14
  both arms, 9 `OFFLOADED` on the on arm, 0 `RESTRETCHED`. Offload changes no pass and
  breaks none. Not closed: blind drops per arm, the standards row per arm and an x06
  re-run are still to read. **`IRIS_CLM_OFFLOAD` is on since 2026-11-23** on the owner's word;
  TG-2 itself is still open.
- **Fixed on the way (2026-11-22):** the internet gate no longer refuses a memory question
  on the Oracle's `web_intent` guess (`kernel/turn.py:_web_off_reply`; x06 passes live);
  DER links in the shared link store are named `node:<session>:<step>`, written once
  (unique index `idx_pin_links_unique`) and bounded (`der_links.DER_LINKS_MAX_ROWS`).
- **Still to run:** the direct-path offload live, the Round 6 full gate and its small-model
  arm, TG-4, TG-5. The verdicts are kept in the tasks status block.

