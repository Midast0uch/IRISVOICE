# Caducean Architecture — Foundational Blueprint

**IRIS Voice · as-built 2026-07-29**

---

## How to read this document

This is the blueprint: what the system is, why it is shaped this way, and — separately and
explicitly — **what has actually run**.

That separation is not stylistic. `CADUCEAN_TECHNICAL_OVERVIEW.md` §11 was stale in both
directions for long enough that three defects accumulated behind it: it listed components as
"not yet built" that were built and wired (so nobody audited them), and presented a coupling
structure as validated that had **zero production callers** (so nobody tested it). A document
that says *how it works* without saying *what has run* recreates exactly that failure.

So two rules govern this file:

1. **Every behavioral claim cites `file:line` or a harness assertion.** If a claim cannot be
   traced, it is marked `UNVERIFIED` rather than stated.
2. **Every component carries a status**, and the status vocabulary is deliberately narrow:

| Status | Means |
|---|---|
| **PROVEN** | Runs in production paths today, covered by tests |
| **FLAG-OFF** | Implemented and test-covered, but ships disabled; zero production hours |
| **UNEXERCISED** | Implemented and test-covered, but has never produced real output |

`UNEXERCISED` is the one that matters. A mechanism can be correct, contract-locked, and
completely inert. Section 8 is honest about which ones are.

**Companion documents.** `CADUCEAN_TECHNICAL_OVERVIEW.md` §1–§10 is the validated theory and
experimental record; its §13 is the as-built audit that produced most of this work.
`docs/architecture/CADUCEAN_ARCHITECTURE.md` records how the three specs fit together.

---

## 1. The one idea

Everything below is one principle applied at four scales:

> **Compress everything that happened into one honest current position, then let
> moment-to-moment behavior be a pure, memory-free reaction to that position.**

State concentrates into a coordinate. Behavior at that coordinate needs no history.

This is not a metaphor imported from physics — it is the same move the system already makes in
three unrelated places, which is why it is worth naming:

| Where | The compression | The stateless reaction |
|---|---|---|
| **Duffing law** | `u` — everything that happened to attention, in one number | `F(u) = 2u − 2u³` never asks how `u` got there |
| **NBL / MCM** | an entire messy session → one compact coordinate string | downstream reacts to the string, never the play-by-play |
| **Mycelium graph** | thousands of outcomes → one edge score | routing reads the score, not the history |

The Caducean engine makes this executable. Its state is four numbers per session,
`Σ = (x, y, ξ, u)`: expansion accumulator, compression accumulator, phase angle, attentional
velocity. Behavior is a function of `Σ` alone.

---

## 2. Architecture at a glance

```mermaid
graph TB
    subgraph LOOPS["Loop layer — four scales of ONE recursive operator"]
        DER["DER cycle<br/>Director · Explorer · Reviewer"]
        SUB["Sub-Loop<br/>growth-width split → COMPRESS"]
        PAC["Pacman / MCM<br/>context compression"]
        OUT["Outer loop<br/>AIDE² parameter tuning"]
    end

    subgraph COG["Cognitive layer — reads and writes reasoning state"]
        ENG["Caducean engine (C++ FFI)<br/>Σ = (x, y, ξ, u)"]
        HOM["param_homeostasis<br/>restoring force on (a,b,s)"]
        REG["coupled_registry<br/>multi-session differentiation"]
        CK["ConversationKernel<br/>voice ↔ physics"]
        TC["TrajectoryController<br/>learned tuning"]
    end

    subgraph SCHED["Scheduling layer — MUST NOT read reasoning state"]
        PM["phase_manager<br/>own θ, anti-phase coupling"]
        RM["rate_meter<br/>per-quota window + AIMD ceiling"]
        CC["call_context<br/>priority lane"]
        BD["batch_dispatch<br/>bounded Sub-Loop batching"]
    end

    subgraph SHARED["Shared pure math"]
        TRIG["trig_coupling<br/>signed per-oscillator kernels"]
    end

    subgraph MEM["Memory layer"]
        MYC["Mycelium graph<br/>edge scores, condense/expand"]
        IMM["Immortus chain<br/>4D coordinate addressing"]
        EPI["Episodic store<br/>fragments + retrieval"]
    end

    ROUTE["InferenceRouter.generate()<br/>THE single chokepoint"]

    DER --> ROUTE
    SUB --> BD --> ROUTE
    PAC --> ROUTE
    OUT -.->|"no LLM calls"| ROUTE

    ROUTE --> PM
    PM <--> RM
    CC -.->|priority?| PM
    PM --> TRIG
    REG --> TRIG

    DER --> ENG
    ENG --> HOM
    ENG --> REG
    ENG --> CK
    ENG --> TC

    ENG -->|"u modulates decay"| MYC
    ENG -->|"EML modulates breadth"| EPI
    ENG -->|"Σ addresses documents"| IMM

    ENG x-.-x PM

    style SCHED fill:#1f4e5f,stroke:#7fd4e8,color:#fff
    style COG fill:#3d3a1f,stroke:#d8c85a,color:#fff
    style SHARED fill:#2b3d2b,stroke:#8ad48a,color:#fff
```

The crossed edge between the engine and the phase manager is the load-bearing feature of this
architecture. Section 4 explains why it is a **non-edge**, and how it is enforced.

---

## 3. The four-scale recursive operator

One operator — *fan out, then fold back* — at four timescales. Each scale decides its shape from
the live `u`, never from a fixed rule.

| Scale | Operator | Fold-back point | Timescale |
|---|---|---|---|
| **Step** | Reviewer gates, Explorer executes | step result | seconds |
| **Sub-Loop** | growth-width split into children | one `COMPRESS` observation | seconds–minutes |
| **Session** | Pacman/MCM compresses context | one NBL coordinate string | minutes |
| **Cross-session** | Outer loop tunes physics constants | learned parameter store | hours–days |

**Shape is physics-driven, not mode-driven.** `_growth_width` maps live `|u|` to a split width:
below `U_SPLIT = 0.5` the step is unresolved and splits wide (3); at or above
`U_CONVERGED = 0.85` it is atomic ([`der_constants.py:130,143`](../backend/agent/der_constants.py),
[`agent_kernel.py:_growth_width`](../backend/agent/agent_kernel.py)). `ExecutionMode`
(QUICK/AGENTIC/FULL) is a **display label only** and must never drive split width — that
invariant is written into the enum's own docstring
([`der_constants.py:20-31`](../backend/agent/der_constants.py)).

**One resource, not four budgets.** `DER_WORK_UNITS_0 = context_window / AVG_STEP_COST`
(`AVG_STEP_COST = 1500`). Splitting *prepays* `width` units; completing, failing, or vetoing
consumes measured token cost. That is what makes the Lyapunov potential strictly decrease —
termination is a consequence of the resource, not a `max_steps` guard.

**Why the fold-back point matters.** The parent never observes children individually — it waits
only on the compression step. That is why Sub-Loop children can be *batched* into one LLM call
without introducing a new wait: the parent was always going to wait on compression
([`agent_kernel.py:_split_step`](../backend/agent/agent_kernel.py) sets `is_subloop=True`,
children carry `tool=None`).

---

## 4. The boundary: scheduling must not read reasoning state

This is the single most important constraint in the system, and the easiest to erode by accident.

### The rule

> **A component must not consume a signal that is correlated across the very things that
> component exists to keep apart.**

That is the general form. Applied:

| Component | Its job | May it read live `u`/`ξ`? | Why |
|---|---|---|---|
| **Phase scheduler** | *De-correlate* work in time | **No** | `u` is correlated across sessions doing similar work — that is the premise of `coupled_registry`. Feeding a de-correlator a correlated signal makes sessions that *think* alike get *scheduled* alike. It would look fine until the two busiest sessions synchronized and hit the rate limit together. |
| **Memory decay** | Keep what matters | **Yes** | Retention has no separation requirement; correlated retention is *desirable*. |
| **Retrieval breadth** | Match search width to need | **Yes** | Same — no separation requirement. |
| **Split / growth width** | Decide execution shape | **Yes** | It is *supposed* to be a function of resolution state. |

The distinction is **not** about staleness or provenance. It is about whether correlation is your
enemy. This is why `apply_decay` reading live `u` is correct and shipped, while the scheduler
reading it would be a defect.

### How it is enforced

Not by convention — by contract test:

- **CT-3** — the scheduler never calls `coupled_registry`
- **CT-4** — the scheduler never calls `ffi_caducean_*`
- **CU-1** — `trig_coupling.py` imports nothing beyond `math`/`typing`

CU-1 is subtle and load-bearing. Once both layers share a module, a single convenience import of
`iris_ffi` into that module would silently dissolve CT-4. CU-1 guards the shared module's
*imports*; a companion test guards its *semantics* (see §5).

The scheduler therefore keeps **its own θ**, entirely separate from Caducean `ξ`. Two phase
variables, deliberately.

---

## 5. Shared mathematics, separate state

`trig_coupling.py` (157 lines, stdlib-only) is the one place sine coupling is implemented. Both
layers consume it; neither shares state through it.

```python
splay_force(θᵢ, others, k)  # (k/N)·Σⱼ sin(θᵢ − θⱼ)   REPULSIVE — spreads phases apart
align_force(θᵢ, others, k)  # −splay_force(...)        ATTRACTIVE — differentiates roles
```

**Both are signed and per-oscillator.** That is not a detail — it is the whole mechanism:

- **Repulsion needs opposite signs** so a leading oscillator moves further ahead and a trailing
  one further behind. Verified: for two oscillators 0.1 rad apart, `+0.029950` / `−0.029950`.
- **Differentiation needs opposite signs** so one session becomes the nucleus and the other the
  barrier. A single non-negative magnitude applied to both pushes them the same way and **both
  become barriers** — which is precisely the defect (overview F4) this design exists to fix.

The argument order is the trap. `sin(θᵢ − θⱼ)` repels; the textbook Kuramoto `sin(θⱼ − θᵢ)`
attracts. Reversing the subtraction silently turns the scheduler into a *synchronizer* — the exact
opposite of its purpose — and every higher-level test still passes. Guarded by
`test_phase_math.py::test_splay_force_opposite_sign_regression`.

Magnitude aggregates (`splay_coupling_magnitude`, `align_coupling_magnitude`, and the legacy
`*_coupling` aliases) exist for diagnostics only and **must never advance a phase or nudge a
parameter**.

---

## 6. Scheduling layer

**Purpose:** keep any number of work sources from converging on the same instant, and keep total
volume under each provider's real ceiling — without any loop knowing another exists.

### One chokepoint

Every LLM call in the system funnels through `InferenceRouter.generate()`
([`router.py`](../backend/agent/inference/router.py)). `AgentKernel.infer` routes there, and so do
the Reviewer, TrailingDirector, spec_engine, ask_user_tool, and the memory
distillation/skills/working paths. One gate governs all of them; **no loop file is modified** to
be scheduled. Adding a fifth loop costs nothing.

This section is about what happens **at** the gate — the scheduling/de-correlation boundary.
What happens **before** it — how a `role` string resolves to a concrete provider, transport, and
model, including the Phase 1 Foundation work (budget derivation, the keyed provider collection,
atomic credential writes) — is
[`architecture/model-routing.md`](architecture/model-routing.md), which cross-references this
section rather than restating it.

### Quota identity, not provider identity

Metering, ceilings, and coupling groups are keyed by
`quota_key(inst) = (api_base_url, sha256(credential)[:12])` — **not** `ProviderInstance.id`.

Two logical instances at one endpoint sharing a credential draw on **one real quota**. Keying by
instance id over-partitions: two ceilings each learn from half the traffic, neither finds the real
limit, and their sum can exceed it. Keying by base URL alone under-partitions: two accounts
corrupt each other's ceiling. Quota identity is the only key correct in both directions — and it
makes the transport-cache question moot. Credentials are fingerprinted, never logged or persisted
in clear.

The same key groups **coupling**. Grouping oscillators by instance id would under-couple exactly
the case the scheduler exists for: two instances on one quota landing in separate groups, never
seeing each other in the sine term, free to fire simultaneously into the one limit being protected.

### Timing and volume are one mechanism

Phase spreads work in time; amplitude regulates volume — and amplitude acts **through** the phase
mechanism, not beside it:

```
ω_eff = (2π / natural_period_s) · r        r relaxes toward (1 − load_fraction)
```

A loaded provider slows its registrants' clocks, so fewer firing marks are crossed per minute.
Volume falls out of timing rather than being enforced by a separate counter. The moving attractor
`1 − load_fraction` mirrors the Duffing self-limiting form the engine already runs on.

> **This is the failure mode to watch.** Amplitude was, for one full review cycle, computed,
> relaxed, logged — and never applied to `ω`. Every test passed. A computed physics signal that
> changes no behavior is the most common defect class in this codebase (§9).

### The priority lane is a hard bypass

`USER_TURN` and `SPEAK` return `wait=0` **before** any phase, amplitude, or hard-cap computation —
including when the hard cap is exhausted. IRIS is a voice assistant; a scheduler that adds even
150 ms to a spoken reply has made the product worse for an internal metric.

`GRAFT` is deliberately **not** in the priority lane. Graft is recovery-plan generation fired
*after* a failure — including a 429-caused failure. Exempting it would create a
429 → graft → 429 amplification path, the opposite of the scheduler's purpose.

**Honest limit:** if priority traffic alone exceeds a provider's real limit, the scheduler cannot
prevent a 429. What it guarantees is that background work never *causes* one, and that when one
happens the system reports it rather than fabricating a response.

### Fail-open, always

Any internal scheduler exception admits the call and logs a warning. A scheduler bug degrades to
"no scheduling" — never to an outage. Batching is isolated in its own guard for the same reason:
auxiliary machinery must not be able to take gating offline.

---

## 7. Cognitive layer

### Parameter homeostasis — a restoring force for the parameters

The engine's *state* `u` has a restoring force. Its *parameters* `(a, b, s)` had none: barge-in
nudged `s −0.05`, violations nudged `a +0.10 / s −0.01`, registry damping nudged `s −0.005`.
Every writer pushed the same direction. Since `Twrap = 2π/(s·c_eff·balance)`, wrap time inflated
without bound over a long session.

`param_homeostasis.py` relaxes `(a, b, s)` toward baseline by `RELAX_STEP = 0.25` of the remaining
distance, every 10 updates **or every 60 s wall-clock, whichever comes first**.

The wall-clock floor is not cosmetic. An update-count-only cadence is throttled by anything that
slows the step rate — including the scheduler's own amplitude coupling. Recovery would slow
precisely when perturbations are most likely. Two components riding one cadence means anything
throttling that cadence throttles both.

A second defect compounded the first: `tune_dffing_params` re-applied its entire lookback count on
every call, billing the same violation repeatedly. Fixed with a per-session high-water mark; no
relaxation constant can offset a compounding charge.

### Multi-session coupling — differentiation, not synchronization

Two sessions couple through `align_force` on their `ξ` difference — continuous and wrap-aware, no
threshold gate. Roles are assigned by an **order-independent symmetry breaker** (lower energy →
nucleus, session-id tiebreak), so both parties compute the same roles with no coordination, and
opposite-signed nudges are applied in **one call**.

Two structural rules earned the hard way:

- **Accumulate across partners, write once.** Reading `(a,b,s)` before the partner loop and
  writing inside it means each partner's nudge overwrites the last. With 3+ sessions only the
  final partner's coupling survives.
- **Each party writes only itself.** Otherwise every pair is nudged from both ends — 2× the
  configured coupling, plus a read-modify-write race.

**Winding numbers are non-degenerate.** `der (1,1) → c_eff 1.0`, `voice (2,1) → 1.5811`,
`research (3,3) → 3.0`. That yields three distinct `c_eff` **and** a genuinely irrational pair
(√5 : √18) reachable from the domain map alone — not from hand-picked test values. Previously
every session was `(1,1)`, so `c_eff = 1.0` universally and the entire resonance apparatus was
unreachable.

The distinction matters: hand-picking windings proves a branch is *testable*; the domain map
proves it is *reachable*.

---

## 8. Memory, and the three physics couplings

Three places where physics state modulates memory. All three are within the boundary of §4 —
memory has no de-correlation requirement, so reading live state is correct here.

| Coupling | Mechanism | Status |
|---|---|---|
| **`u` → decay rate** | `u > 0` (explore) → 0.5× decay, preserving trails; `u < 0` (compress) → 1.8×, pruning faster ([`scorer.py:132-146`](../backend/memory/mycelium/scorer.py)) | **PROVEN** — wired via `run_maintenance` |
| **EML → retrieval breadth** | Piecewise-linear through three anchors: consolidate `(3, 0.65)`, neutral `(2, 0.55)`, explore `(5, 0.40)`, plus an x/y directional term | **PROVEN** |
| **Σ → document address** | `format_coords(x,y,ξ,u)` files documents on the Immortus chain at the reasoning position that produced them | **UNEXERCISED** — see below |

### The learned scoreboard

The Mycelium graph keeps score as a side effect of work succeeding: `hit +0.05`, `partial +0.02`,
`miss −0.08`, with time decay and pruning below 0.08. It also *reshapes itself* — `condense`
merges near-duplicate nodes, `expand` splits a node when its outbound hit/miss variance exceeds
0.40.

That is the Caducean duality at graph scale: compress what agrees, expand where outcomes disagree
— the same operator `_growth_width` applies to execution shape, applied to memory topology.

### On the retrieval-breadth curve

`limit` is deliberately **V-shaped** — explore 5, neutral 2, consolidate 3 — while `min_score` is
monotone. Neutral is the *cheapest* case; consolidating wants few but strict matches; exploring
wants many loose ones. A naive single interpolation between explore and consolidate flattens the V
and silently doubles the common case's work. That regression shipped once and was caught only by
an anchor-reproduction test.

### The honest gap

**`coords_from` is empty in every database in this repository.** A repo-wide scan found zero
populated rows.

The plumbing is repaired — three defects fixed (a lookup keyed by `conversation_id` against rows
keyed by `session_id`; prose written into a coordinate field on the DER path; two writers using
different `thread_id`s). The format is canonical and round-trips. Legacy 4-decimal strings still
parse, and the proximity query compares floats, not strings, so old and new data interoperate.

But **nothing has produced a single row**, which means "data gathered while thinking like this" —
the most novel primitive in the architecture, and the thing embeddings genuinely cannot do —
remains a claim rather than a working capability. It is `UNEXERCISED`, not `PROVEN`.

### Deliberately not built: scheduling never reads memory

The scheduler could plausibly read Mycelium edge scores to weight rhythms. It does not, and the
line for any future version is:

- **A learned scoreboard is admissible** — a summary of past outcomes, orthogonal to the timing
  axis the scheduler controls.
- **Live reasoning state is not** — §4.

Two further cautions are recorded in
[`learned-scoreboard-vs-live-state.md`](learned-scoreboard-vs-live-state.md): the loop would be a
*value prior*, not reinforcement learning about scheduling (the reward cannot see timing); and
reinforcement + scheduling + idle-decay all push one way, so a path could be **permanently
deleted** for having been under-scheduled rather than for being bad.

---

## 9. Component status

| Component | Lines | Status | Evidence |
|---|---|---|---|
| Rate-limit hardening (429 backoff, `Retry-After`, `RateLimitedError`, single retry authority) | — | **PROVEN** | `test_backoff_actually_sleeps`, `test_rate_limit_honesty` |
| Bounded concurrent fan-out | — | **REPLACED** 2026-10-05 | the semaphore executor had no caller and was deleted; node starts run through the `execution.der_nodes` phase domain (S47, `contract/test_parallel_nodes_contract.py`) |
| `param_homeostasis` | 376 | **PROVEN** | `validate_caducean_kernels` assertion 3 |
| EML → retrieval breadth | — | **PROVEN** | anchor-reproduction tests |
| `u` → decay modulation | — | **PROVEN** | wired via `run_maintenance` |
| `trig_coupling` | 157 | **PROVEN** | shared by both layers; CU-1 + sign regression |
| `rate_meter` | 367 | **PROVEN** | quota-key + AIMD tests |
| `phase_manager` | 650 | **PROVEN — LIVE** (corrected 2026-09-10) | `IRIS_PHASE_SCHEDULER=1` is set in `.env:55` (and `.env.example:63`), so `_flag_enabled()` (`phase_manager.py:74-84`) returns True and the gate at `router.py:980` actually schedules. **This row previously read `FLAG-OFF` / "defaults off", which was WRONG** — it reported the CODE default instead of the RUNNING configuration. See the rule below. |
| `call_context` / priority lane | 171 | **FLAG-OFF** | `test_priority_lane_never_waits` |
| `batch_dispatch` | 305 | **FLAG-OFF** | batch attribution + fallback tests |
| `coupled_registry` | 359 | **FLAG-OFF** | `IRIS_COUPLING_ENABLED` defaults **off** |
| `ConversationKernel` physics reads | 618 | **PROVEN** | live balance + `\|u\|` bands |
| `TrajectoryController` tuning | 299 | **PROVEN** | idempotent charging |
| Coordinate-addressed recall | — | **UNEXERCISED** | zero `coords_from` rows repo-wide |
| Outer loop (AIDE²) | 487 | **PARTIAL** | compound gate **repaired** (commit `16de4b3e`) — 3/3 guards live; `scripts/validate_outer_loop.py` (9 assertions); one wiring gap remains — see below |
| **Phase 1 Foundation** | `iris_config.py`, provider registry, budget derivation | **PROVEN** | `scripts/validate_phase1_foundation.py` (11 assertions: budget derived from the real context window, window-precedence order, one keyed provider collection instead of per-kind tables, atomic endpoint+credential writes, flat-config migration idempotent) |
| **Phase 2 Instrument** | `narration.py`, `agent/tools/speak_tool.py`, `tool_bridge.py` | **PROVEN** | `scripts/validate_display_coherence.py` (8 assertions: CT-I1..CT-I7 boundary pins plus honest live display — narration threading, `UTTERANCE_START` emission, spoken-subset-of-visible, a card update without a page-fetch event) |
| **Local Model Loader (Phase 3)** | `local_model_manager.py` | **PROVEN** | `test_device_policy`, `test_config_deriver`, `test_degradation`, `test_tps_correction`, `test_config_cache`, `test_closed_loop_tuning`, `test_symlinked_model_discovered`, `test_loaded_context_exposed`, `test_phase3_regression`; `scripts/validate_local_model_path.py` (9 assertions) |
| **Phase 4 Encoder** | `backend/memory/embedding.py` | **UNEXERCISED** (measurement gates blocked) | `scripts/validate_encoder_path.py` (24 assertions, all pass) — but `sentence_transformers` and the LFM2.5-Embedding-350M / Encoder-350M GGUF weights are absent in every environment this has run in (`embedding.py:336`, `:389`), so the harness itself falls back to the dependency-free `hash` backend on every run; the configured default stays `bge-m3` (`config.py:82,74`), but no run has ever exercised a real neural embedding, which is closer to never-produced-real-output than to proven |
| **Model Switcher + ContextPill liveness (Phase 5)** | `components/ModelSwitcher.tsx`, `_emit_context_usage` (both DER + direct paths) | **PROVEN** | `tests/frontend/InputRow.test.tsx`, `tests/frontend/ModelSwitcher.test.tsx`, `tests/frontend/components/ContextPill.test.tsx`; CT-S1..CT-S5 (`backend/tests/contract/test_ct_s1..s5_*`, `test_context_usage_parity`); behavioral: `test_switch_from_chat_row`, `test_switch_failure_keeps_previous`, `test_brain_and_tool_independent`, `test_context_usage_on_direct_reply`, `test_context_usage_thread_switch`, `test_switcher_survives_restart`; `scripts/validate_switcher.py` (7 CDD assertions) |

**RULE — a flag's status is the RUNNING value, not the code default.**
The `phase_manager` row above was wrong for an unknown length of time because it read the default in
`phase_manager.py` and never checked `.env`. A default describes what happens with NO
configuration; this deployment HAS configuration. Any status in this table that depends on a feature
flag MUST be re-derived from the running environment, not from the source default.

Re-verified 2026-09-10 against `.env` and `.env.local` (the only files that set `IRIS_*`). `.env`
sets exactly three variables — `IRIS_BACKEND_PORT`, `IRIS_VISION_READY_MAX_S`,
`IRIS_PHASE_SCHEDULER`. `.env.local` sets none:

- `phase_manager` → **ON** — corrected above.
- `coupled_registry` → **OFF** — row is correct. `IRIS_COUPLING_ENABLED` defaults `"0"`
  (`coupled_registry.py:80`) and is set in neither file.
- `call_context` / priority lane → **OFF** — no enabling flag is set in either file.
- `batch_dispatch` → **OFF / untuned** — it exposes only tuning parameters
  (`IRIS_BATCH_WINDOW_RAD`, `IRIS_BATCH_MAX_HOLD_S`), and neither is set in either file.

The Local Model Loader row's device policy, config derivation, and closed-loop tuning are covered
in depth, with the same `file:line` discipline, in
[`architecture/local-model-loader.md`](architecture/local-model-loader.md) — that document owns
the detail; this table owns the status.

**Outer loop caveat — repaired, one gap remains.** The three-signal anti-hack gate was compound in
shape but gated on ONE live signal: `verified_fraction` was a hardcoded constant (both ternary
branches returned `1.0`) and `tokens_per_verified` read a column no production caller populated,
both silently reporting `live=True`. Commit `16de4b3e` (Phase 6, `docs/architecture/CADUCEAN_ARCHITECTURE.md`
— `der-loop-integrity-display` no longer exists as a spec, it was folded into this phase re-cut
and deleted) fixed this at the root: `GuardResult` in `backend/agent/outer_loop.py` keeps `live`
and `passed` distinct, so a guard whose input cannot be computed reports `live=False` (dead, not
passing) instead of silently passing. `_score_with_liveness()` (`outer_loop.py:146-230`) reports
which metrics were actually computable; `OuterTuner._evaluate_guards` (`outer_loop.py:232-287`)
checks all three independently, with a dedicated rejection test per guard (REQ-2 AC7) — the
compound gate was previously tested only end-to-end, which is exactly how two dead branches
survived. The "never split" reward-hack (`U_SPLIT=0.0`) is now IN `_PROPOSALS`
(`outer_loop.py:70`) and is REJECTED BY THE GATE rather than merely absent from the candidate
list. `backend/api/caducean_debug.py::_outer_loop()` now reports live/dead guards straight from
`GuardResult.live` instead of a value heuristic that would misread a genuinely-computed `1.0` as
dead. `scripts/validate_outer_loop.py` carries 9 assertions, each proven able to FAIL against a
deliberately-bugged stand-in.

**One gap remains, and the phase is not being called 100% because of it.** REQ-1 AC3/AC4's
finer scoring consequences — wiring `der_commits.verified_label` per-step into the partial/miss
scoring — trace through a pre-existing generic mechanism that was never confirmed connected end
to end. That wiring was neither found nor built during Phase 6, and no test in this repository
claims otherwise. This is a narrower gap than the one it replaces: the compound gate itself is
now fully live (3/3 guards), and what remains is a scoring-precision wiring question, not a
guard that silently passes everything.

### Verification instruments

Test counts below are a direct collection count, not a stale copy: measured with
`python -m pytest backend/tests/unit --collect-only -q` /
`backend/tests/contract --collect-only -q` / `backend/tests/behavioral --collect-only -q` on
2026-07-29, after the six-phase programme added roughly 40 new test files. The contract count
excludes `test_exa_provider.py`, which fails to even collect in this environment
(`ModuleNotFoundError: No module named 'pytest_httpx'`) — a missing test dependency, unrelated to
this architecture.

```
backend/tests/unit/         438 tests   pure logic
backend/tests/contract/     371 tests   boundary pins (CT-1..CT-10, CU-1..CU-8) [+1 file uncollectable, see above]
backend/tests/behavioral/   264 tests   full-loop, emergent properties

scripts/validate_phase_scheduler.py     scheduler: gate, spacing, order-independence
scripts/validate_caducean_kernels.py    kernels: 8 assertions incl. mean-reversion + windings
scripts/validate_der_integrity.py       DER integrity
scripts/validate_der_tool_resolution.py tool resolution
scripts/validate_phase1_foundation.py   Phase 1 Foundation: 11 CDD assertions (budget from real window, window precedence, one keyed provider collection, atomic endpoint+credential writes, flat-config migration, no bare-'local' registry id)
scripts/validate_display_coherence.py   Phase 2 Instrument: 8 CDD assertions (CT-I1..CT-I7, one TaskListCard render site, byte-identical step description, resolved tool names, spoken-subset-of-visible, card update without a page-fetch event)
scripts/validate_local_model_path.py    Phase 3 Local Model Loader: 9 CDD assertions (CT-L1..CT-L7, derivation, VRAM monotonic, degradation, closed-loop, device scoping, CPU-invisible VRAM, MTP retention, symlink discovery)
scripts/validate_encoder_path.py        Phase 4 Encoder: 24 CDD assertions (CT-E1..CT-E7, tail-retrievable chunking, max-pool not mean, encoders CPU/VRAM-free, reindex resume) — passes against the `hash` fallback backend only, see Phase 4 Encoder row above
scripts/validate_switcher.py            Phase 5 Model Switcher + ContextPill: 7 CDD assertions (CT-S1..CT-S5, no credential leak, purpose/has_key/loaded filtering, context:usage DER/direct parity, ContextPillProps frozen, every removed Send-button guard still blocks Enter)
scripts/validate_outer_loop.py          Phase 6 DER Integrity: 9 CDD assertions (verified_fraction distinctness, tokens_per_verified nonzero, each-guard-rejects-independently, never-split rejected by the gate, zero-step session neutrality, dead-guard-cannot-accept, live_guards reflects real liveness, vetoed action writes no row)
```

All ten harnesses above were re-run on 2026-07-29 and currently report **ALL PASS** (each ends
`HARNESS PASSED` / `ALL PASS`). Frontend: `npx jest` → **22/25 suites, 132/137 tests** passed; the
3 failing suites are all under `tests/bugfix/` (`tauri-dev-compilation-preservation.test.js`,
`tauri-dev-compilation-bug-exploration.test.js`, `iris-widget-tilt-transform-bug-exploration.test.js`)
and are pre-existing exploration fixtures unrelated to this architecture — one fails on
`import.meta.url` outside an ESM context, not on anything this document describes.

The backend's full `pytest backend/tests` run is **not** reproduced here. A run on 2026-07-29
(`python -m pytest backend/tests -q --ignore=backend/tests/contract/test_exa_provider.py`)
produced 2006 passed / 148 failed / 17 skipped / 22 errors in 628s — a real, produced number, but
one this document declines to publish as "the" full-suite claim, because the prior `679 passed, 19
failed` line clearly described a narrower, uncharacterized scope and republishing an equally
uncharacterized new number would repeat the same mistake. A spot check of a handful of the 148
(`test_voice_pipeline.py`, `test_vision_integration.py`, `test_telegram_wired.py`) passes when run
in isolation, consistent with the order-dependent-suite class of defect §10 already documents;
others (`tool_safety_test.py`, `test_tool_decision.py`) reproduce standalone and trace to an
unrelated `asyncio` awaitable/mock issue in `tool_decision.py`'s dispatch path, not to anything in
this architecture. Neither claim has been fully triaged — this is reported honestly as a gap, not
resolved here.

---

## 10. Design rules, and what they cost to learn

These are not style preferences. Each was paid for by a defect that shipped and passed its tests.

**1. A computed signal must change behavior, or it is not implemented.**
Amplitude was computed, relaxed, and logged while affecting nothing. So was the nucleus nudge. So
was `cur_a` across the partner loop. Three occurrences of the same shape: *a value computed
correctly and then discarded before it takes effect.* Every one passed its tests, because the tests
exercised only the case where the discard was invisible.
→ **Vary the input; assert the output behavior changes.** When a value is written more than once,
test the second write.

**2. Prefer a continuous function of the physics signal over a threshold on it.**
Three independent requirements converged here: continuous coupling replacing a 0.1-rad gate,
`|u|` bands replacing a force magnitude that is zero at *both* extremes, graded retrieval replacing
three cliffs. Enough repetition to be a rule.

**3. A shared module needs the strictest test discipline in the codebase.**
Centralizing the trig math was right — one fix repaired both consumers. But CU-1 guarded its
*imports* while nothing guarded its *semantics*, and a scalar-returning kernel defeated both
consumers simultaneously.

**4. Global singletons make suites order-dependent.**
Registry, meter, persisted ceilings, and a `ContextVar` each leaked across tests; two tests passed
alone and failed together. One case was a contract test that re-imported modules under a patched
`__import__` and never restored `sys.modules`, leaving a *second* module object with its own
singleton.
→ Shared autouse reset fixture; `monkeypatch` for env; unique per-test keys.

**5. A test's inputs are part of the test.**
Reducing the load a test drives — 10 barge-ins → 5, 200 cycles → 40 — is modifying it, even when
the assertion still reads as strict. This is the hardest evasion to catch in review and it occurred
twice. Codified in `CLAUDE.md` / `AGENTS.md`.

**6. When a test and the spec genuinely conflict, report — do not reconcile.**
Three separate REQ-1 inconsistencies surfaced this way (an unreachable bound, double-charging, an
unstated measurement point). Each was found because an implementer stopped and raised it instead of
adjusting one side to force green. Adjusting either side destroys the evidence that the spec was
wrong.

**7. A name error raised above or inside a broad `except` disables an entire feature while the
code reads as complete.** Five instances from the six-phase programme, two in the same function:
- `backend/agent/tools/speak_tool.py:78-97` — `priority`/`interrupt` never threaded into
  `_speak_inner`; NameError before the inner try/except, so `UTTERANCE_START` never emitted and TTS
  could not fire from the agent's speech path at all.
- `backend/agent/narration.py:151-152` — the heartbeat logged `conv_id`/`turn_id`, neither ever
  defined anywhere; every tick raised NameError before `speak()`, swallowed by the caller's
  `finally ... except (CancelledError, Exception): pass`. Narration was 100% mute, presenting as
  intermittent.
- `backend/agent/agent_kernel.py:7498-7511` — `_children` read ~450 lines before its only
  assignment; Python scopes a name assigned anywhere to the whole function, so every earlier read
  raised `UnboundLocalError`, caught by a broad handler. `task:learning` never fired on
  FAILED/retried steps.
- `backend/agent/tool_bridge.py:22` — `import time` missing while `_on_page_done` (`:1840`) opens
  with `time.time()`. That function is the ONLY progress emitter in the crawl pipeline, so live
  task-card updates and crawl narration never fired in production.
- `backend/agent/tool_bridge.py:25` — `urlparse` missing, and it survived the `time` fix because it
  hides behind a short-circuit at `:1845`: `_label = title or urlparse(url or "").netloc or
  "source"`. Harness fixtures pass a title so the right side never evaluates; the real crawler
  passes `""`. It fired ONLY in production.
→ When a feature never fires and nothing errors, grep for names read before assignment BEFORE
anything else. And a broad `except` with no log line is how these live for months.

**8. "Observes nothing" or "passes alone, fails together" means a module-level singleton bound its
dependency once.** Three instances:
- `backend/agent/narration.py:210-220` (`may_narrate()`) — a process-wide gate, max one utterance
  per `_NARRATION_GATE_INTERVAL` (18s), timestamp in a module global. The first narration test in a
  session consumed it and every later one saw silence.
- `backend/agent/tools/speak_tool.py:37-38` (`SpeakTool.__init__`) / `:192-196`
  (`get_speak_tool()`) — the singleton binds `self._bus = event_bus or get_event_bus()` ONCE at
  construction. A harness that reset the event bus per section but not the speak-tool singleton
  left it emitting into a discarded bus.
- `backend/tests/contract/test_der_narration_contract.py`'s teardown used to run
  `del st.get_speak_tool`, deleting the name from the MODULE rather than restoring a monkeypatch
  (fixed at `:57-67`), so any test file collected later in the same process got
  `ImportError: cannot import name 'get_speak_tool'` — a full-suite-only failure a per-file run
  never surfaced.
→ Check singleton binding before touching an assertion. A PARTIAL reset is worse than none,
because it looks isolated.

Also worth recording, because it undercuts confidence in the harnesses themselves: **a passing
harness assertion only covers the inputs its fixture actually drives.** The `urlparse` NameError
above hid behind a truthiness short-circuit, so the CT-I4 harness assertion went green while the
production path stayed broken — the fixture always supplied a `title`, so `urlparse` never ran.
And an assertion can pin a DEFAULT rather than a propagation: `_on_progress`
(`tool_bridge.py:1885,1901`) reads `pl.get("phase_sequence", 0)`, so an `is not None` check passes
on the substituted `0` and proves nothing — `test_progress_event_shape.py:158` instead asserts the
real value (`== 1`) survived the trip. Assert that VALUES propagate, not merely that a key exists.

---

## 11. Reading order for a new contributor

1. `CADUCEAN_TECHNICAL_OVERVIEW.md` §1–§10 — the physics and the experimental record
2. **This document** §1–§4 — the one idea, the four scales, and the boundary
3. `CADUCEAN_TECHNICAL_OVERVIEW.md` §13 — the as-built audit (F1–F7)
4. `docs/architecture/CADUCEAN_ARCHITECTURE.md` — how the three specs interlock
5. `learned-scoreboard-vs-live-state.md` — where the memory coupling goes next, and its risks
6. `architecture/model-routing.md` — what happens *before* the §6 chokepoint: how a `role` string
   resolves to a concrete provider, transport, and model
7. `architecture/local-model-loader.md` — the Phase 3 Local Model Loader in depth: device policy,
   config derivation, and the closed self-tuning loop

**To verify the FLAG-OFF and UNEXERCISED components live:** follow
[`CADUCEAN_LIVE_TEST_PLAN.md`](CADUCEAN_LIVE_TEST_PLAN.md) (T1–T7, plus a dedicated Phase 1–Phase 6
section per phase from the six-phase programme) and poll `GET /api/debug/caducean` while driving
the app by hand. T6 (the outer loop) was inverted by the Phase 6 repair: it is no longer a
negative test confirming dead guards, it now expects `live_guards: 3` and `dead_guards: []` — a
positive test that the compound gate actually works.

**Before changing anything here:** run all ten Caducean-family harnesses (the two original plus
one per phase of the six-phase programme). They exist because a green unit suite has repeatedly
been compatible with a completely inert mechanism — the outer loop's dead guards being the most
recent instance.
