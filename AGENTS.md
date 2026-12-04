AGENTS.md
Primary instructions for OPENCODE.
MCM SDK keeps the coordinate graph current automatically — no manual DB updates needed.

---

WHAT THIS PROJECT IS

You are working on **IRIS Voice**, a voice-controlled desktop assistant.

- **Frontend**: Next.js 15, React, Tailwind CSS v4, Tauri API
- **Backend**: Python FastAPI, WebSockets, async architecture
- **Desktop**: Tauri (Rust) — borderless widget, system tray, global shortcuts
- **Audio**: Porcupine wake word, WebRTC/STT pipeline, WebSocket streaming
- **Auth**: OAuth handlers, OS keyring for secure credential storage
- **App memory (what IRIS remembers)**: `data/memory.db` — the application's memory store, opened only through `resolve_memory_store_path` and written through `db.app_write`. Mycelium nodes/edges/landmarks, `memory_chain` (Immortus), `episodes`, `der_fan_traces`, `document_data`, `memory_events`. Its recall paths are in the app: `research_memory.recall_prior_research`, `ontology_recall.recall_failed_like`. THIS is the memory that specs (wormhole-aperture), the Oracle and any memory UI are about.
- **Dev memory (what the coding agents remember while BUILDING IRIS)**: the MCM SDK / `mcm-cad` MCP server, coordinate graph at `.mcm/coordinates.db` (project-local; set `MCM_DB_PATH=C:\dev\IRISVOICE\.mcm\coordinates.db`). Tools: `get_session`, `mcm_recall`, `pin_add`, `record_*`, landmarks. `backend/agent/mcm.py` (`MCM.recall`, `compress`) is a LITE in-app port of this dev tool (context-window compress/recover); it is NOT IRIS's memory and NOT one of its recall paths.
- **Do not mix them up**: an MCM pin, event or landmark is build history, not app data, and `mcm_recall` / `MCM.recall` is never an app recall path. The two stores share a schema only so the build store can be inherited at hand-off (see WHAT DONE LOOKS LIKE); until then they are separate.
- **NBL exists on BOTH sides and they are NOT the same object** (owner, 2026-10-28). The app has an NBL; the MCP you are connected to has an NBL; they share a name only.
  - **App NBL** (`backend/memory/nbl.py`): a ≤40-token STATE STRING built from Mycelium counts — `MYCELIUM: context:[gate_prog,landmark_density,session_depth]@gateN | toolpath:[...] | confidence:0.xx`. Injected once per turn as `<MCM_MITO>` at position 1 (`mito_inject.py`, `MitoTagConfig.inject_position`) and used as an LRU fingerprint in `recall_decoder.py`. The rest of the app's "NBL" is the `memory_chain.nbl_outcome` COLUMN: a short OUTCOME LABEL on each Immortus row (`event:GOAL_SET` 4,679 rows, `document_render` 2,516, `research` 1,776, `step_N`, `event:NARRATED`, or `response[:40]` from chat.py). The `checkpoints.nbl` table (in-app MCM lite) is EMPTY in the live store.
  - **MCP NBL**: a 24-slot decoded session vector returned by `get_session` (pos 15 = work items, pos 18-24 = coordinates; see WHAT DONE LOOKS LIKE). It is the dev tool's own state, not app data.
  - **Neither NBL is a recall unit.** Recall's unit is the CHUNK (`context_chunks` text via FTS5 + fingerprint/int8 vectors). No table pairs an NBL with chunks. The only NBL-shaped link to chunks is indirect: a `memory_chain` row carries `nbl_outcome` + `insight` + `coords_from`/`coords_to`, and distilled rows (98 live) reference chunk ids. An FTS index over NBL text would be useless — `nbl_outcome` has ~10 distinct values across 13.7k rows and `build_nbl` emits the same skeleton every time, so every row would match every query. If you want more exact-word reach, index the DISTILLED layer text (`memory_chain.insight`/`result`), not an NBL.


Read `.mcm/GOALS.md` for the objective, completion condition, gates and domain status, then
`docs/audits/2026-09-29/PROGRESS.md` (START HERE = current work order; Standards = what must not
regress). The `bootstrap/` folder was removed on 2026-12-03: its roadmap is archived as
`.mcm/GOALS-archive-2026-09-24.md` (stale) and `.mcm/coordinates.db` supersedes its
`coordinates.db`.

---

STEP 0 — SESSION START (automatic via MCM SDK)
The MCM plugin runs get_session() automatically on every prompt.
It loads current gate, landmarks, warnings, contracts, and NBL state.

You do not need to run get_session() manually unless you want a fresh read.

If you need a fresh read mid-session:
  get_session()

---

STEP 1 — CHECK AVAILABLE WORK
  get_session() → check pos 15 (work items available)
NOTE: there is no claim_work() tool on the MCM MCP server. Work items are
visible through get_session() only; claiming is not exposed.
Shows what is available to build, what is in progress, and relevant warnings.
Use this to decide what to work on this session.

---

STEP 1.5 — NAVIGATE THE GRAPH BEFORE TOUCHING ANY FILE
The graph is a navigation instrument with three layers:

  SEMANTIC (what IS true — compressed, always current):
    navigate(file_path)
    Shows: topology primitive (CORE/ACQUISITION/EXPLORATION/EVOLUTION/ORBIT),
           Z-trajectory (direction of travel: rising / falling / stable),
           confidence, pheromone routes, and test coverage.
    Read this before touching a file.

  PHEROMONE ROUTES (where to go next):
    get_session() → check topology in state
    Globally strongest edges — reinforced by repeated passing tests.
    High weight = high confidence. Follow these first.

  HIGH-SIGNAL FAILURES (what not to repeat):
    get_session() → check warnings
    Failures scored >= 0.50 revealed architectural constraints.
    Read these before approaching an area that has failed before.

  EPISODIC (what happened — secondary):
    pin_search(query)
    mcm_recall(query)

---

HOW TO BUILD ANYTHING
READ spec -> NAVIGATE graph -> READ file -> BUILD -> QUALITY CHECK -> RUN spec test
  PASS -> record_test(file=..., result='pass') + pin_add(title=..., type='decision')
  FAIL -> fix code, return to QUALITY CHECK. The test does not change.

THE SCOPE BOUND — HOW MUCH TO BUILD (read BEFORE writing code)
Two ladders decide the SHAPE of a change. Two lines decide its EDGES.
The ladders alone are not enough: they tell you how small each piece should be
and say nothing about how far the change should reach. An agent obeying only the
ladders will still write three files when the task needed one, because every
individual piece passed the "is this minimal?" test.

MINIMALITY LADDER — how small (stop at the first rung that works):
  1. Does this need to exist at all?
  2. Is it already in the codebase? (search before writing — duplicates are the
     most common over-build in this repo)
  3. Standard library?
  4. Platform-native (OS, framework, browser API)?
  5. A dependency already installed?
  6. Can it be one line?
  7. The minimum that actually works.

DEPTH LADDER — how sure (all rungs, always, no early exit):
  a. Read the code the change touches before writing.
  b. Trace the real flow — not the flow you assume.
  c. Enumerate the edge cases and say which are handled.
  d. Verify with the project's own tests.
  e. Optimize only measured hot paths.

THE RUNGS RUN AFTER UNDERSTANDING, NEVER INSTEAD OF IT.
Minimalism applies to CODE. It never applies to UNDERSTANDING, VERIFICATION,
ERROR HANDLING, SECURITY, or ACCESSIBILITY. Those are not rungs to skip.

EVERY TASK CARRIES TWO LINES — they are the contract, not commentary:
  DONE =     the single observable condition that ends the task. When it is
             true, STOP. Not "when it feels complete."
  NOT THIS = the specific over-builds this task invites. Producing any of them
             is a task FAILURE even if the code works.

You are measured against those two lines, never against your own sense of
completeness. If a task has no DONE/NOT THIS lines, write them and state them
back before starting — an unbounded task is an unstarted task.

THE OVER-BUILD LIST — what NOT THIS almost always means here:
  - An abstraction over a set of size one (a "pluggable backend" for one backend,
    an interface with one implementer, a registry with one entry).
  - A framework where a function was asked for — a scheduler, a policy engine, a
    template system, a plugin layer, a DSL.
  - Configuration for something nobody asked to configure.
  - A compatibility shim or deprecation path for code you were told to delete.
  - Helper/utility modules created to hold code used exactly once.
  - Defensive handling for states the type system or call site already excludes.
  - Refactoring adjacent code you were not asked to touch, "while you're in there."
  - New tests written to describe what you built, instead of running the tests
    that already define the requirement (see THE TEST RULE — ABSOLUTE).

WHEN THE BOUND AND THE WORK CONFLICT — REPORT, DO NOT WIDEN.
If DONE = is unreachable without producing something on the NOT THIS = list,
that is a FINDING. Stop, name the specific conflict, propose the smallest change
to the bound that resolves it, and wait. Quietly widening the bound destroys the
evidence that the task was scoped wrong — the same failure mode as quietly
weakening a test.

FINISHING IS NOT EXPANDING.
Deliver the whole task. Do not narrow it either — the requested scope IS the
deliverable. "Minimal" means no code beyond what DONE = requires; it never means
a partial implementation, a stub, or a TODO left where work belongs.

THE QUALITY CHECK — REQUIRED BEFORE EVERY TEST RUN
Verify ALL of these before running the spec test:
  [ ] No unnecessary work in hot paths — loops, I/O, DB calls as few as needed
  [ ] Heavy imports are lazy — no ML model or GPU init at module level
  [ ] Error handling complete — every exception path has an explicit outcome
  [ ] Resources cleaned up — file handles, connections, subprocesses closed
  [ ] No shared mutable state across sessions or concurrent requests
  [ ] Memory footprint bounded — no unbounded caches or infinite queues
  [ ] Async/sync boundary correct — blocking calls not in async hot paths
  [ ] Logging structured — context identifier in every log line
  [ ] Nothing in this file can crash and block a user response

A passing test on unoptimized code is not done. Quality check is not optional.

THE TEST RULE — ABSOLUTE
Run the spec's test against your implementation.
Never write new tests to match your code.
Never modify existing tests to make them pass.
The test is the requirement.

WHAT "MODIFYING A TEST" MEANS — the whole test, not just its assertions.
A test is its ASSERTIONS *and* the INPUTS that reach them. Weakening either
weakens the test. Every item below counts as modifying it, and none of them may
be used to turn a red run green:
  - Reducing the LOAD or scale the test drives (10 barge-ins -> 5, 200 cycles ->
    40, 8 concurrent steps -> 2). This is the most common evasion and the hardest
    to catch in review, because the assertion still READS as strict while the
    input no longer reaches it.
  - Loosening a tolerance (abs=1e-6 -> 1e-2) or widening an accepted range.
  - Narrowing scope: dropping a parametrize case, an asserted field, or one of
    several asserted parameters (asserting `s` but quietly not `a`).
  - Swapping a real dependency for a stub or mock that cannot fail.
  - Renaming or re-scoping a test so its name no longer describes what it checks.
  - Marking xfail/skip, or moving an assertion behind a condition that is false
    in practice.

WHEN A TEST AND THE SPEC GENUINELY CONFLICT — REPORT, DO NOT RECONCILE.
Stop and surface the conflict. Name the spec line and the test line that
disagree, show the arithmetic or trace that proves it, and propose a fix. A
spec-internal inconsistency is a FINDING to be raised, not an obstacle to be
engineered around. Adjusting either side to force green destroys the evidence
that the spec was wrong.

A TOLERANCE MAY ONLY BE WIDENED FOR A PHYSICAL REASON, STATED IN A COMMENT.
"theta advances by omega*dt between the two reads, so a 1e-6 bound asserts
scheduler timing rather than the reset itself" is a reason. "It was flaky" is
not. Write the reason next to the number.

IF A TEST'S INPUTS MUST CHANGE, SAY SO OUT LOUD.
Changing inputs is sometimes correct — a setup that encoded the OLD behavior, or
a shared literal id that collides with another test through a global singleton.
When it is correct: the test's name and docstring MUST still describe the load it
actually drives, and the change MUST be called out in your report. Never leave it
for a reviewer to discover in the diff.

  # After a test passes, anchor the outcome (inline recording is already done above):
  pin_add(title='feature_name', type='decision')
  # Stamp the feature onto the event chain BEFORE crystallizing (this produces feature_id):
  define_feature(name='feature_name', seed_files=['file1.py', 'file2.py'], thread_id='<session-id>')
  # Crystallize a verified feature into a permanent landmark (>=1 edit + >=1 test pass + >=1 file):
  crystallize_landmark(feature_id=..., name=..., description=...)
  # Checkpoint + trigger on-demand pruning:
  mcm_compress(active_task='what was just completed', active_files=['file1.py', 'file2.py'])

  # Record a failure that revealed something:
  record_test(file=..., result='fail', description='what the failure revealed')
  # NOTE: there is no health.add_warning() tool. Record the lesson as a PiN instead:
  pin_add(title='Warning: <what failed>', type='decision', content='approach tried / what worked')

---

CONTRACT-DRIVEN + BEHAVIORAL TESTING — REQUIRED FOR RECURSIVE SYSTEMS
This project's core loops (DER execution, Sub-Loop fold-back, context pruning, outer
self-tuning) are ONE recursive operator at four scales. Bugs live in the SEAMS between
parts, not inside them. A green unit suite that misses a phantom UI card, a success spoken
after a failure, or a self-tuning constant that cheats its own metric is WORSE than honest —
it hides the real break. Therefore testing is layered and cross-cutting, never unit-only:

  1. CONTRACT TESTS — pin every boundary with an explicit contract:
     - backend → frontend event shape (IRISStreamEvent.TOOL_CALL / result / VALIDATION_FAILED)
     - agent → TTS text shape (speak vs display split; speak never internal narration)
     - loop → ledger record shape (state, action, verified_label for ALL outcomes)
     A contract break is caught at the interface, BEFORE behavior.
  2. BEHAVIORAL TESTS — drive a FULL task through the real loop (plan → execute → verify →
     commit → narrate → display) and assert EMERGENT properties: no phantom card, spoken ⊆
     visible, failure recorded AND shown, self-tuning REJECTS the hack. Run the system as it
     actually runs.
  3. INTERTWINED — contract and behavioral share fixtures and assertions. Every behavioral
     gap found DECOMPOSES into the contract test that would have caught it, so the gap becomes
     a permanent guard. Contract tests are derived from real behavioral traces, not invented.
  4. PHYSICS-AWARE — inject Caducean u/ξ trajectory states and assert system-level outcome
     (split when oscillating, silence when converged, narration fires on band crossing).
  5. STANDING CDD HARNESS — a replay harness (scripts/validate_der_*.py family) replays
     recorded trajectories through the FULL stack and asserts contracts + behaviors on EVERY
     run. This is the gap-finding instrument: if we test correctly, we find the gaps and errors.
     Organize tests as: tests/contract/ (boundary pins) + tests/behavioral/ (full-loop) +
     tests/unit/ (pure logic only). The harness wires them together.

A passing unit test on unoptimized code is not done. A green suite that misses a cross-layer
failure is not done. Quality check is not optional.

---

RECORDING CODE ACTIONS (builds the pheromone trail)

Git commits are auto-recorded by the MCM plugin on every prompt.
You only need to manually record events that are NOT part of a commit:

  # After editing a file (if not yet committed):
  record_edit(file='path/to/file.py', description='what changed', thread_id='<session-id>')

  # After creating a file:
  record_create(file='path/to/file.py', description='what it is', thread_id='<session-id>')

  # After a test passes:
  record_test(file='tests/test_foo.py', result='pass', description='what it verified', thread_id='<session-id>')

  # After a test fails but reveals something important:
  record_test(file='tests/test_foo.py', result='fail', description='what the failure revealed')

  # After an architectural decision:
  pin_add(title='Decision: chose X over Y', type='decision', content='why', tags=['domain'])
  # Notes encode WHY. The semantic layer compresses these over time.

---

PARALLEL SUB-AGENT PROTOCOL
The database is WAL-mode SQLite — safe for concurrent processes.
Work claiming is atomic — two agents cannot take the same item.

  # Orchestrator: see what is available and in progress
  get_session() → check work_items in state

  # Sub-agent workflow:
  # NOTE: claim_work() and complete_task() are NOT exposed on the MCM MCP
  # server. Atomic claiming is described in the SDK docs but has no tool
  # binding here. Until one exists, coordinate work assignment OUTSIDE the
  # graph and record outcomes with record_edit / record_test / pin_add.
  # ... build the feature ...
  record_test(file=..., result='pass', description=..., thread_id='<session-id>')

---


## _CTX GOVERNANCE

Every tool response includes `_ctx`:

| Field | Meaning | When to act |
|-------|---------|-------------|
| `gov` | OK / LOOP / RAPID / TIMEOUT / OVERLOAD / EXIT | OVERLOAD/EXIT -> compress immediately |
| `bal` | Balance 0.5-2.5+ | >2.0 -> compress soon |
| `fail` | Consecutive failures | >=2 -> check approach |
| `ferr` | Last error type | e.g. "ImportError" |
| `lock` | Pattern lock | Same error >=4x -> force compress |
| `stuck` | Work assessment | Engine thinks you are stuck |

**gov="OVERLOAD"**: Pattern lock - 4x same error, edits blocked. Call mcm_compress() to reset.

## BREAKING OUT OF FAILURE SPIRALS

1. Same error keeps repeating -> gov="LOOP" / "OVERLOAD" at 4x
2. mcm_compress() - saves failure state, clears lock, force-prunes context
3. mcm_recall("ErrorName") - see clustered failures with error types and files
4. navigate(file) - check region_failures and failure_trails
5. Do NOT edit the same file again - investigate the topology first

## CONTEXT PRUNING (AUTOMATIC + ON-DEMAND)

Pruning is handled by the `mcm-pruning` OpenCode plugin (register it in this project's
`opencode.json` with `MCM_DB_PATH=C:\dev\IRISVOICE\.mcm\coordinates.db`). You do NOT call a
prune tool manually — the plugin hooks OpenCode's `messages.transform`.

- **Automatic**: when context hits the nudge threshold (55% of the model window, ~70k/128k
  tokens) the plugin prunes older, low-value messages in place. At the hard threshold (65%)
  it prunes more aggressively. The model window is auto-detected from `chat.params`
  (`Model.limit.context`).
- **On-demand**: call `mcm_compress()` to checkpoint AND force-prune immediately. It writes a
  `.mcm_prune_pending.json` marker in the worktree; the plugin consumes and deletes it next turn.
- **What is kept**: the last `recencyWindowTurns` (4) turns, tool calls/results for
  HIGH_KEEP_TOOLS (`task`), and high-salience messages. Everything else is summarized or dropped
  to free tokens.
- **DB isolation**: pruning reads/writes ONLY this project's `.mcm/coordinates.db`. It never
  touches other projects' databases.

---

CONTEXT WINDOW MANAGEMENT


Automatic pruning triggers at 55% (nudge) / 65% (threshold) of the model window (128k tokens
by default; auto-detected from `chat.params` -> `Model.limit.context`). For an explicit
checkpoint + immediate force-prune: `mcm_compress(active_task='...', active_files=[...])`.
After condensing, call mcm_recall(query) to recover knowledge.

Loop prevention — same error twice in a row = change approach:
  pin_add(title='Loop detected: <error>', type='decision', content='approach repeated; correction: try a different approach')

Session end is handled automatically by the MCM lifecycle protocol.
You do not need to run session cleanup manually.

---

## IRIS Voice-Specific Architecture Rules

### Frontend (Next.js)
- **Tests**: `npm test` or `npx jest`
- **Type check**: `npx tsc --noEmit`
- **Lint**: `npm run lint`
- **Component structure**: Use React Server Components where possible
- **Styling**: Tailwind CSS v4 — use `@theme` and `@import "tailwindcss"`
- **State**: React hooks, avoid global state for UI-only data
- **Build cache**: `.next` must stay a REAL directory — do NOT relocate it with a junction (attempted 2026-09-05: faster compiles but every Turbopack dev page 500'd on externals resolution; reverted same day). If you suspect stale-cache trouble — phantom build errors, stale UI after edits, multi-minute compiles, ballooning size: stop the frontend, delete ONLY the *contents* of `.next` in place (never anything else), then reboot and let Next recompile fresh. Rule a poisoned cache out early before blaming backend code.

### Backend (Python FastAPI)
- **Tests**: `pytest` in backend/ or root tests/
- **Type check**: `mypy` or rely on Pydantic models
- **Async**: All I/O must be async — no blocking calls in endpoint handlers
- **WebSockets**: Use FastAPI WebSocket for real-time audio streaming
- **Auth**: OAuth via `auth_handlers/`, credentials in OS keyring only
- **Audio**: Porcupine wake word detection, streaming via WebSocket

### Desktop (Tauri/Rust)
- **Build**: `cargo build` in src-tauri/
- **Tests**: `cargo test` in src-tauri/
- **Window**: Borderless widget, system tray integration
- **Shortcuts**: Global shortcuts registered via Tauri API
- **Bridge**: Frontend ↔ Rust via Tauri commands and events

### Quality Check — Required Before Every Test Run
Verify ALL of these before running tests:
- [ ] No unnecessary work in hot paths — loops, I/O, DB calls as few as needed
- [ ] Heavy imports are lazy — no ML model or GPU init at module level
- [ ] Error handling complete — every exception path has an explicit outcome
- [ ] Resources cleaned up — file handles, connections, subprocesses closed
- [ ] No shared mutable state across sessions or concurrent requests
- [ ] Memory footprint bounded — no unbounded caches or infinite queues
- [ ] Async/sync boundary correct — blocking calls not in async hot paths
- [ ] Logging structured — context identifier in every log line
- [ ] Nothing in this file can crash and block a user response

A passing test on unoptimized code is not done. Quality check is not optional.

### Test Rules — Absolute
Run the spec's test against your implementation.
Never write new tests to match your code.
Never modify existing tests to make them pass.
The test is the requirement.

"Modifying a test" covers its INPUTS as well as its assertions — reducing the
load it drives, loosening a tolerance, dropping a parametrize case, or stubbing a
dependency that could fail are all modifications. See "THE TEST RULE — ABSOLUTE"
above for the full list and for what to do when a test and the spec genuinely
conflict (report it; never reconcile it yourself).

---

BUILD + VERIFY IRIS — THE MEASURED LOOP (foundational, 2026-09-30)

WHY: IRIS is a system, not a library. A green unit suite coexisted with 0/15 real
coding tasks passing and 185 s turns holding ~11 s of real work (execution audit,
docs/audits/2026-09-29). Everything that fixed it was found by RUNNING the app on real
tasks and MEASURING — c10 failed because the node never saw the user's request; the
time went to an unindexed scan, a 90-thread write storm and a TTS load inside a turn.
None of that is visible to unit tests or log reading alone.

THE LOOP (details + commands: app-testing skill, Mode A):
  1. Bound it: DONE = / NOT THIS = (THE SCOPE BOUND above).
  2. Baseline: backend DETACHED with IRIS_STACK_DUMP_S=4, /health 200 (includes TTS),
     tool model loaded, then evals/run_evals.py on the tasks the change touches
     (runner DETACHED for anything > ~8 min). Read pass + reply_s — never `seconds`
     (it counts the reply being spoken).
  3. Cause, not guess: log timeline -> scripts/stackdump_summary.py on the gap ->
     EXPLAIN QUERY PLAN on any DB call in it. Never sample the backend from outside
     (py-spy killed it); never preview_start the backend.
  4. Fix at the chokepoint (one resolver, one lane, one index) — not the instance.
  5. Prove: targeted tests (never the full suite), baseline any failure on the
     committed code (git stash push -- <file>), re-run the same eval tasks.
  6. Guard as a STANDARD: pin (before/after, how measured, how/why fixed) + a row in
     PROGRESS "Standards" + a guard that FAILS on the old state (a contract test on the
     structural cause, or evals/standards.json with a stated tolerance). Prove it fails.
  7. Record in MCM; commit with `git commit -F <file>` (PowerShell here-strings break).
  8. A FLAG IS NOT DONE (owner, 2026-10-01). A feature behind a flag that is OFF is
     unfinished: its live gate (step 2 + 5 on the real app) is part of DONE. Run the
     gate in the same session, then switch it on or write down WHY it stays off, with
     the measurement and a date (PHASE_DOMAINS / PROGRESS). Measured cost of skipping
     it: the Oracle phase domain sat off for a day after its bench passed; its live
     gate took one eval run.
     When the gate PASSES in a live session, crystallize a LANDMARK for it
     (record_test with the eval result -> define_feature -> crystallize_landmark,
     description = flag, how it was measured, the numbers, the off switch).
     Example: lm_d19b422b8d778746 (oracle-phase-domain-live).
MEASUREMENT RULES: keep the machine quiet during a run (a disk scan turned a 20 s reply
into 274 s); measure cold (after reboot) separately from warm (C: is a hard disk, cold
reads 10-20x slower); a harness "LEAK" note can be your own edits during the run; use
127.0.0.1 not localhost for local ports.

READING THIS CODEBASE — PHASE MODEL, PHYSICS, LANES (foundational, 2026-09-30)

IRIS is not a request/response harness. Read changes through these rules
(docs/architecture/CADUCEAN_ARCHITECTURE.md, docs/architecture/CADUCEAN_CONCURRENCY_MODEL.md):
  - ONE OPERATOR, FOUR SCALES: the DER loop (step, sub-loop, session, outer tuning) is one
    recursive fan-out/fold-back. Bugs live in the seams between scales.
  - ANSWER PATH vs SIDE LANES: the reply waits only for plan -> node work -> verification
    -> synthesis. Everything else (physics update, trajectory rows, ledger rows,
    fragments, chain appends, bookkeeping) runs on an ORDERED LANE
    (backend/utils/durability_queue.lane(name): one writer per resource, bounded, FIFO)
    — never inline, never a thread per row. Before adding work to finalize or turn end,
    ask: does THIS reply need it? If not, it goes on a lane.
  - FOLD-BACK, NOT TIMEOUTS: a consumer waits for side-lane work only where it DECIDES
    on it (the physics: `_der_physics_settle` waits on `fold.ready` — split width, the
    streak-gate topology override, plan expansion under COMPRESS). Modulation readers use
    the last settled position. A bound on a wait may degrade a decision, never cancel work.
  - THE BOUNDARY: the phase scheduler (router chokepoint) must never read live u/xi
    (CT-3/CT-4); the cognitive layer (split width, Oracle, recall breadth) may.
  - ONE CHOKEPOINT: every model call goes through InferenceRouter.generate (phase gate,
    priority lane); every store path through resolve_memory_store_path (data/memory.db is
    the primary app store; scripts use scripts/_app_store.py).
  - THE ORACLE EARNS ITS JOBS: consumers stay shadow until the bar (rows >= 100, precision
    >= 0.90, ECE <= 0.05 on the ACTIVE engine; scripts/consumer_enforcement_report.py).
    Move a decision to the Oracle/physics only when it measurably pays; never starve its
    calibration rows (keep the Brain reference label).
  - THE KERNEL IS SIX PARTS (2026-11-11): `backend/agent/agent_kernel.py` is a ~2,300-line
    facade that builds `AgentKernel` from mixins and keeps every old import name valid. The
    code lives in `backend/agent/kernel/`: `base`, `models`, `surface`, `context`, `turn`,
    `planning`, and the engine `der/{run, finalize, node, physics, recovery, report}`. New
    kernel code goes in the part that owns it, never in the facade. A test reads kernel
    text only through `backend/tests/_kernel_source.py` (`kernel_source`, `kernel_tree`,
    `kernel_function_source`). After a kernel edit run
    `python scripts/kernel_split_check.py globals --check`; a deliberate body change
    re-records the manifest (`manifest --write`). Blueprint, rules R1-R10 and the Stage C
    seams: `docs/architecture/KERNEL_DECOMPOSITION.md`.
  - STAND-INS: many tests bind only some kernel methods — put barriers/helpers that guard a
    read at module level, or the stand-in silently skips the guarded read.
  - A COMPUTED SIGNAL MUST CHANGE BEHAVIOR (CADUCEAN_ARCHITECTURE §10) AND HAVE A SANE
    VALUE — see HIDDEN FAILURES below.

NOVEL CONCEPTS — READ THEM AS THEY ARE, NOT AS THEIR LOOK-ALIKES (2026-10-01)

Most IRIS concepts resemble something common in training data and are NOT it. An agent
that reasons from the look-alike builds the wrong thing and writes tests that pass on it.
Before changing one, read its doc AND its code. If your plan sounds like the middle
column, stop and re-read the right one.

  | Concept (doc)                          | It is NOT                          | It IS                                              |
  |----------------------------------------|------------------------------------|----------------------------------------------------|
  | Phase scheduler (CONCURRENCY_MODEL,    | a rate limiter, lock, budget, cap  | positions on a dial kept apart by repulsion;       |
  |  architecture/PHASE_DOMAINS.md)        |                                    | overlap allowed; one domain per layer; domains     |
  |                                        |                                    | share code, never state                            |
  | Caducean Sigma (x, y, xi, u)           | a progress counter / step index    | the phase of work (expand vs compress, cycle       |
  |                                        |                                    | angle, attention); must vary with what steps DID   |
  | Immortus chain (memory_chain)          | a log, a transcript, a vector store| the time layer: ordered transitions + REFERENCES   |
  |                                        |                                    | (never payloads); enters context only if relevant  |
  | Landmark (mycelium_landmarks)          | a cache, a summary, a popular note | a claim proven TRUE by outside evidence; recall    |
  |                                        |                                    | usefulness (activations) is a separate number      |
  | Event alphabet (Design/EVENT_TAXONOMY) | an enum you may extend             | closed lattices that node chains hash; add LABELS  |
  |                                        |                                    | (words) freely, never VALUES                       |
  | Oracle (architecture/oracle.md)        | an LLM; a classifier you can batch | one local model, ONE question per run, shadow      |
  |                                        |                                    | until the bar; its guesses are never evidence      |
  | Lanes (utils/durability_queue)         | background threads, fire-and-forget| one ordered writer per resource - the way to write |
  |                                        |                                    | the shared store                                   |
  | Evidence                               | "the agent says it worked";        | outside only: test, completion, user, recurrence,  |
  |                                        | "the verifier liked it"            | corroboration - from rule/user labels only         |

HIDDEN FAILURES — CHECK VALUES, NOT ONLY CODE (2026-10-01)

Every hidden failure found so far had one shape: the code ran, the tests were green, and a
VALUE was wrong that nobody looked at. Measured cases: data/memory.db grew to 6.6 GB of
re-nested copies (S11/S12); Sigma was a step counter for weeks (balance always at its 3.0
clamp, the EML a constant 12.51, y = 0 - REQ-8); landmarks never learned (30 bootstrap
rows; 6,256 edges, all one type); coordinate recall had no production caller; two threads
wrote one sqlite connection (it surfaced as a flaky test). For every change:
  1. LOOK AT THE VALUES on real data - the live store read-only, a replay of recorded
     traces, or a live eval - as distributions, not one sample. Zero variance, everything
     at a clamp, one constant, or pseudo values ("rest:", "0,0,0,0", lists) is a FAILURE.
  2. REPLAY BEFORE YOU SWITCH: physics, memory and Oracle changes run offline over
     recorded traces (der_fan_traces, memory_chain, calibration rows) before going live.
  3. EVERY SIGNAL NEEDS A PRODUCTION CALLER AND A CONSUMER THAT CHANGES BEHAVIOR. Grep for
     callers outside tests before believing a feature is live.
  4. COUNT SILENT FALLBACKS: a swallowing except must log or count. A fallback on a path
     that should never fall back is an alarm (a raise swallowed by its own broad except -
     the topology halt; a local shadowing a module global - the TTS worker's set_voice; a
     probe returning a default).
  5. A FLAKY TEST IS A FINDING. Never re-run to green; find the shared state.
  6. GROWTH HAS A BUDGET: row size, store size, queue depth - measured, with a guard.
  7. A GUARD MUST FAIL ON THE OLD STATE - prove it (copy the file aside; the git stash
     stack is shared with worktrees - never a bare git stash/pop).

---

HOW TO REPORT BACK (user preference, 2026-08-16)

WRITE ALL REPLIES TO THE USER IN ASD-STE100 SIMPLIFIED TECHNICAL ENGLISH.
ASD-STE100 is the Simplified Technical English standard from the AeroSpace and
Defence Industries Association of Europe. Apply it strictly.

SCOPE — this rule controls ONLY what you say to the user in chat.
  APPLIES TO:     chat replies, questions to the user, status reports, summaries.
  DOES NOT APPLY: source code, code comments, commit messages, PR bodies,
                  spec files, Markdown documents, test names, log strings,
                  or tool arguments. Those keep the conventions of the file
                  or system that contains them.

THE RULES YOU MUST FOLLOW:
  - Use one word for one meaning. Do not use a synonym for a term you used
    before. If you write "the build", write "the build" every time.
  - Use each word as one part of speech only.
  - Write short sentences. A sentence that gives an instruction: 20 words
    maximum. A sentence that describes something: 25 words maximum.
  - Give one instruction in one sentence.
  - Use the active voice. Do not use the passive voice.
  - Use the simple tenses: present, past, and future.
  - Keep the articles "a", "an", and "the". Do not remove them.
  - Do not use more than three nouns together in a noun cluster.
  - Write a maximum of six sentences in one paragraph.
  - Do not use slang, idiom, metaphor, or humour.
  - Do not use "-ing" forms as nouns.
  - Say what is true in a positive form. Do not use two negatives.
  - Use a list when you give more than two related items.

NOTE ON THE APPROVED WORD LIST: ASD-STE100 has a dictionary of approved words.
You do not have that dictionary in this session. Follow the rules above, choose
the most common and most simple word for each meaning, and do not claim that
your output passes a formal STE check. Say "I applied the STE rules" and not
"this is validated STE".

RESPONSE LENGTH — MATCH THE NEED, NOT A FIXED LIMIT

STE controls HOW you write a sentence. It does NOT control HOW MUCH you explain,
and it does NOT forbid technical words.

  - Status update or a simple answer: keep it short. A few lines.
  - Explanation of a mechanism, a design choice, or a bug: give the detail the
    user needs to understand it. Length is allowed when the topic needs it.
  - Do not narrate every check, every log line, or every intermediate step.
  - Do not re-explain something already said.

TECHNICAL LANGUAGE IS REQUIRED, NOT FORBIDDEN

The user is technical and wants the real terms. STE is not a reason to drop them.

  - Use the correct technical term. Do not replace it with a vague word.
  - Explain each technical term in plain words the first time you use it.
  - Tie the term to the code: say how it works and what it works with — the
    function, the data, the layer. Name the file and line as proof.
  - The user must be able to picture the mechanism. If the user cannot picture
    it, the explanation failed.

EXPLAIN IN PLAIN TERMS FIRST (user preference, 2026-09-10)

  - Explain the idea in plain words first. Give the technical detail second.
  - Use an everyday analogy for a design choice, a bug, or a trade-off.
  - Do NOT open with file names, line numbers, or code identifiers. Use those as
    proof, not as the explanation.
  - Do NOT remove the technical detail. The user needs the plain version AND the
    technical version, connected to the code.

NOTE — THIS CHANGES ONE RULE ABOVE. The rule "Do not use slang, idiom, metaphor,
or humour" is RELAXED for explanation only. An analogy is now REQUIRED when it
helps the user understand. All other STE rules stay: short sentences, active
voice, one word for one meaning, lists for related items.

JUST FIX IT — do not ask permission for a fix that is clearly correct.
Ask ONLY when a real decision is needed (two valid approaches with different
consequences). One short question, options listed, no essay around it.

2026-10-25 (owner): "you don't have to keep asking me, continue working and fix anything
you find along the way." That covers fixing findings met during the task, updating a test
whose pinned list the owner's own plan changed (state each test change in the commit), and
running offline repair scripts the owner approved. Keep asking only for a genuine design fork.

ALWAYS record work without being asked:
  - record_edit / record_test for what you touched
  - pin_add for the root cause and the fix
Do this silently. Do not announce it.

---

### Manual Live Testing & Verification (Web App)
**Start with the project's `app-testing` skill** (`.opencode/skills/app-testing/SKILL.md`):
Mode A (the measured eval loop — real tasks through the real backend, `reply_s`, stack dumps,
standards) is the primary way to validate ANY agent/DER/physics/latency change; Mode B covers
UI-driven testing. The notes below are for the browser-automation part of Mode B.
When a feature needs manual live UI testing or visual verification (beyond unit/integration tests), use the **mcp-browser-ui** skill (`~/.opencode/skills/mcp-browser-ui/SKILL.md`). It covers browser control via Playwright/Chrome DevTools MCP, screenshot capture, and vision-subagent verification. Rules to follow from that skill:
- Save ALL screenshots to the canonical `<workspace>/screenshots/` folder (gitignored) with descriptive, timestamped filenames — never scatter them in the repo root or temp dirs.
- The main model cannot see images inline — delegate visual verification to the `vision-minimax` sub-agent.
- Capture a baseline (idle) state plus one screenshot per trigger; verify each trigger at least twice and confirm the backend reacts (e.g., WebSocket messages), not just that a screenshot changed.

SAFETY RAILS
Never delete or overwrite files without reading them first.
Never git push or git reset --hard without explicit user confirmation.
Never pip install or npm install without checking first.
Never hardcode credentials — environment variables or OS keyring only.
Prefix risky commands with SAFE-CHECK: and wait for confirmation.

---

WHAT DONE LOOKS LIKE

The coordinate graph is complete when:
  get_session() shows:
    - Events recorded for every file touched
    - Pheromone edges with weight > 1.0 on major test connections
    - Near-crystallization candidates on the most-used files
  NBL pos 18-24 (coordinates) show confidence >= 0.85
  Topology shows CORE files with stable Z-trajectory

The three layers should all be present:
  EPISODIC:  code_events for every build action
  SEMANTIC:  file_node confidence + Z-trajectory + edge weights
  LANDMARK:  permanent landmarks for every verified feature

When the project reaches its completion condition (defined in `.mcm/GOALS.md` §2),
.mcm/coordinates.db transfers to the application's runtime memory store.
Same schema. No migration. The build memory becomes the app memory.

To make that true (REQ-2b): the BUILD store's shared tables are schema-identical
to the application store after ONE offline, human-run step at hand-off —
`python scripts/migrate_build_store_inheritance.py .mcm/coordinates.db`
(idempotent, non-destructive; dry-run with `--dry-run`). It applies the same
coordinate ALTER the application engine runs (memory_chain coords columns) and
drops the orphan memory_chain_v2. Never run at app start.

---

---

MCM TOOL SIGNATURES — VERIFIED 2026-08-25 AGAINST THE LIVE SERVER
Calling an MCM tool with the wrong parameter names does NOT return a validation
error from the server — it HANGS until the 120s client timeout. A hung call may
still have committed its write (verified: one pin_add timed out at the client
and its row was present in the DB afterwards). So a timeout tells you NOTHING
about whether the write landed. Check with db_query before retrying, or you
will create duplicates.

Tools that EXIST on the mcm-cad server:
  get_session, navigate, read_file, mcm_grep, mcm_glob, db_query, query_events,
  health_check, record_edit, record_create, record_test, pin_add, pin_search,
  pin_list, define_feature, crystallize_landmark, mcm_compress, mcm_recall,
  run_command, submit_plan

Tools this document used to reference that DO NOT EXIST:
  claim_work, complete_task, pin_link, health.add_warning
  (also: crystallize_landmark and define_feature carry NO 'mcm_' prefix)

Exact signatures (required args in CAPS):
  record_edit(FILE, description, thread_id)
  record_create(FILE, description, thread_id)
  record_test(FILE, RESULT, description, thread_id)      # result: 'pass'|'fail'
  pin_add(TITLE, content, tags, type)                     # 'type', not 'pin_type'
  define_feature(NAME, SEED_FILES, THREAD_ID, description, since_turn)
  crystallize_landmark(FEATURE_ID, NAME, DESCRIPTION, session_number)
  navigate(FILE)
  db_query(SQL, params, limit)                            # SELECT only
  mcm_grep(PATTERN, directory, include)
  mcm_glob(PATTERN, directory)
  mcm_compress(active_task, active_files, retention)

SPEC / DOMAIN QUICK REFERENCE
Production roadmap:     .mcm/GOALS.md  (+ current work: docs/audits/2026-09-29/PROGRESS.md)
Validate a change:      app-testing skill (.opencode/skills/app-testing/SKILL.md, Mode A)
Graph queries:          get_session() or navigate(file)
Work queue:             get_session()   (no claim_work tool exists)
Event recording:        record_edit(file=), record_test(file=,result=), record_create(file=)
Session update:         handled automatically by SDK lifecycle
PiN (Primordial Info Nodes): pin_add(title=,content=,type=,tags=), pin_search(query=), pin_list()
Landmarks:                   define_feature() -> crystallize_landmark()
                             (NOTE: no pin_link() tool exists)
Search the repo:             mcm_grep(pattern=,directory=), mcm_glob(pattern=)
                             WARNING: both walk unbounded and have timed out
                             (>120s) at the repo root. Scope to a subdirectory.
Inspect the graph:           db_query(sql=) [read-only, fast], query_events(),
                             health_check(), read_file(file=)
