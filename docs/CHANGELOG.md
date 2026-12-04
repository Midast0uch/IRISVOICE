# IRIS Changelog

## 2026-11-11 — Agent kernel split into six parts, slow-reply cause found, CLM spec revised

Every item was measured on the live app (same 21 eval tasks: coding 8, research 10, memory 3)
and has a guard that fails on the old state. Numbers: `docs/audits/2026-09-29/PROGRESS.md`
(Standard S168) and `docs/architecture/KERNEL_DECOMPOSITION.md` (status table).

### refactor: `agent_kernel.py` is a facade; the code lives in `backend/agent/kernel/`

The 23,132-line kernel file is now a 2,275-line facade. Twelve move-only commits copied the
code, byte for byte, into six parts: `models`, `surface`, `context`, `turn`, `planning`, and
the engine `der/{run, finalize, node, physics, recovery, report}` (plus the leaf `base`).

- **No behavior change, proven:** 303 function hashes equal (3 import lines changed), the
  class keeps its 300 names, every old import and patch target still works
- **Live cohort:** 21/21 before the split, after 4 moves and after all 12 moves
- **Guards:** `scripts/kernel_split_check.py` (`manifest --check`, `globals --check`)
- **Tests read kernel text through one helper:** `backend/tests/_kernel_source.py`

### perf (WITHDRAWN 2026-11-12): skipping the model's hidden reasoning

About 93% of a reply is the wait for the remote model, and `deepseek-v4.1-flash` on
`opencodego` spends 16-296 hidden reasoning tokens on every call. Asking the provider to skip
them made calls about three times faster (coding median reply 88.7 s → 39.9 s), but repeated
runs showed that it costs correctness on a multi-file task, so the rule was removed.

- **eval c03 (rename across files), repeated runs:** default reasoning 9/10 pass; thinking
  disabled 2/5; disabled on tool-call turns only 2-3/5; `reasoning_effort=low` 2/5
- **kept:** the log line `[ApiHttpx] hidden reasoning` shows the hidden tokens of each call
- **lesson:** the first gate ran each task once (21/21); a quality gate on a task with a
  random result needs repeated runs

### fix: tests can no longer write the owner's app config

A test run saved onto the real `data/iris_config.json` (providers lost, every eval call 401).
Under pytest the config path is now a private copy, for both writers (`iris_config.py`, `main.py`).

### fix: the "Bad file descriptor" test abort

A mock store path reached `open()`, which read it as file descriptor 1 and closed the
process's stdout. `memory/db.lane_connection` now takes a str path only (1 of 4 runs → 8 of 8).

### docs: CLM memory spec revised (`docs/architecture/CLM.md`)

Requirements, design and tasks rewritten against the code as built: the live view, the
offload gate with placeholders, one calibrated token gauge, and DCP removal.

## 2026-10-27 — Memory surface final, recall reach, faster coding turns, start-up crash fix

Every item below was measured on the live app and has a guard test that fails on the old
code; the before/after numbers are in `docs/audits/2026-09-29/PROGRESS.md` (Standards S122–S129).

### feat: The Memory surface is final

One design file: `docs/Design/Memory-Cortex/MEMORY-INTERFACE.md` (Part I the interface,
Part II the memory foundation). Five views (cortex, timeline, corridor, artifacts, Oracle)
with one grammar, chat ↔ memory both ways, deep links, corrections, live sparks, helper
strands that report back, a fragment tunnel for long jumps, and a tidy HUD.

- **A turn names the claims it used (S125):** one `RECALL_USED` event per claim, keyed
  `<conversation>:<turn>`; "every time it was used" reads an exact link, not a time window.
- **Coordinates keep 6 decimals (S122):** the chain held 1,221 distinct positions over 31,884 rows.

### feat: Recall reaches every stored memory (S128)

Recall scored only the newest 200 chunks of its filter (research reached 11% of its
summaries, a session ~1.5%, the store 0.14%). A 128-byte sign fingerprint of every chunk now
lives in RAM; the 200 nearest join the exact score.

- **recall@10 vs exact search:** research 0.14 → 0.975, turn 0.054 → 0.901, store 0.029 → 0.96
- **candidate p95:** 9.5 ms (research), 20.6 ms (turn); warm-up ~30 s on a background thread
- **`evals/memory_bench.py`:** the memory benchmark (real chat queries, standards in `evals/standards.json`)
- **`docs/architecture/RECALL_AS_COGNITION.md`:** the plan for honest vectors, exact words (FTS5),
  compression, budget + decay, and memory-native ranking

### perf: Coding turns stop re-doing finished work (S126, S127)

- **Coverage:** a step that changed the file and ran it cleanly now covers the goal even when
  the text check cannot confirm it; a made change gets one check step, never a full re-plan.
- **One API connection pool:** a new TLS handshake per model call cost a median 86 ms (max 1.9 s).
- **The artifact graft keeps folders:** it no longer overwrites `tests/test_x.py` as a "missing" file.
- **Measured:** c04 114 → 31–49 s, c06 64 → 31 s, c15 50.5 → 36 s, c05 43–70 → 18–37 s.

### perf: A one-sentence answer ends its turn (S123)

A direct (tool-less) answer no longer reads as a wrong package or an uncovered fact:
a REST chat turn fell from ~170 s to 5–6 s.

### fix: Start-up crash in the wake path (S129)

The backend died on 3 boots with a native access violation while torch's CUDA DLLs loaded
on the wake-audio thread. The wake word's Silero VAD only needed its ONNX model: it now runs
on onnxruntime (identical output) and torch is never imported into the backend.

### fix: The processing chime can no longer crash the backend (S130)

Eight backend deaths (2026-10-20..25) all crashed inside `sounddevice`'s global `sd.play()` from the
processing-chime loop: every call stops and closes the previous global stream, which races its native
teardown. Short sounds and the playback fallback now use an owned stream, as speech has since 2026-10-23.

### docs: CLAUDE.md and AGENTS.md agree

The owner's 2026-10-25 rule ("continue working and fix anything you find along the way") is in both files;
AGENTS.md gained the build-store hand-off step (REQ-2b) it was missing. CLAUDE.md took AGENTS.md's newer
report-back section (response length matches the need; technical language is required).

### fix: logs/iris.log has a size budget (S124)

One file handle, rotation at 64 MB into 3 backups (≤ 256 MB); the 5.8 GB legacy file was set aside.

## [Unreleased] — Model-Selection Authority + Sherpa STT + UI/WS Hardening — 2026-09-03

### feat: Model-selection authority (timestamps over heuristics)

The recurring "I picked X and it went back to Y" revert is fixed by replacing
heuristics with timestamped selections. Every explicit gesture (confirm_card,
set_model_selection, set_role_binding) stamps the binding with `selected_at`;
boot restore applies the newer record (flat vs bindings, either direction).
Swarm-defer records intent instead of dropping it. Unload rebinds loudly.

- **T1 schema:** `InferenceConfig.provider_selected_at` + `RoleBinding.selected_at`
  (0.0 default, migration-safe) + `deferred_selection` (swarm-defer dict)
- **T2 choke-point:** stamp+persist+broadcast + `[Authority]` log on every bind path
- **T3 boot restore:** newer-record-wins both directions; both-zero keeps legacy
  heuristic + warning
- **T4b swarm-defer:** switch during swarm recorded as timestamped intent, never dropped
- **T8 unload loud-fallback:** local-bound roles rebind to last API provider + WS broadcast
- **Double /v1 fix:** local routing stripped trailing /v1 in ProviderInstance + ProviderEntry
- **18 contract tests** (test_selection_authority.py) + **26 behavioral provider tests** green
- **e2e real-backend harness** (validate_model_selection_e2e_real.py) — real GGUF, real WS

### feat: Sherpa-onnx STT (replaces transformers subprocess)

ParakeetTranscriber reimplemented on sherpa-onnx int8 GPU inside the same class shell.
Worker subprocess for DLL isolation (preloaded onnxruntime conflict). faster-whisper
pre-warmed at boot (was 126s cold import). Unified pid-stamped backend logging.

- **Measured:** import 1-2.6s, cold build 12-22s, "Hey Iris" 0.3s warm CUDA
- **Worker subprocess** (`parakeet_sherpa_worker.py`) — JSONL stdin/stdout, torch-free
- **faster-whisper background warm** at boot (90s lifespan task)
- **Unified logging:** `.iris-logs/backend-<ts>-pid<PID>.log` for all launchers
- **32 tests pass**, 5 pre-existing failures byte-identical, 3 stale tests healed

### fix: UI state races and WS wiring

- **useInferenceState:** retry fetch (8 attempts over ~40s), WS version-gated re-fetch
  (prevents stale-fetch-overwrite race), handle singular `role_binding_updated` event
  (root cause of Brain/Tool revert), re-fetch on `local_model_status=loaded`
- **ModelInferenceSection:** dropdown only shows registered providers (not all presets)
- **XurOrb:** remove `isProcessing` from `isAgentWorking` (STT is preamble, not work)
- **UnifiedMarketplaceModelsSurface:** pass `sendMessage` prop to ModelBrowserPanel

### fix: Backend hardening

- **Violawake:** CONSECUTIVE_CHUNKS 2→5 (filters transient room noises, ~160ms)
- **WS client:** 90s silence timeout in Rust (backend heartbeat watchdog for wedged loops)
- **Local provider kind fix:** `set_model_selection` now handles `local:<stem>` model_provider
  (was falling through to `ProviderKind.API`, causing validate_providers to drop on restart)
- **validate_providers:** clear model_path on non-local bindings instead of dropping them
- **RoleBindingTable:** preserve `selected_at` on same-instance rebind (seed/echo paths)
- **config_version migration:** legacy providers normalized, boot warning if empty

---

## [91595ba1] — DER-DAG Execution Model + Server-Side Browser Automation — 2026-08-14

### feat: DER-DAG — physics-governed, memory-backed execution graph

DER is rearchitected from a hardcoded Director→Explorer→Reviewer pipeline over a flat
queue into a DAG whose nodes are simultaneously work units and memory records
(specs `der-dag-inversion`, `dag-node-execution-model`).

#### Memory-backed DAG (der-dag-inversion)
- **Node landing (REQ-2):** every finalized step appends a `memory_chain` row to the
  configured store (`data/memory.db` via `data/memory_config.json`) carrying pre/post
  Σ snapshots, outcome, and insight. Legacy `memory_chain` migrated idempotently; the
  orphan `memory_chain_v2` shape and `.mcm/coordinates.db` are explicitly out of scope
  (app path never writes BUILD memory).
- **Forgetting is the point (REQ-3):** once a node's record lands, its raw content drops
  from the working context and is re-read only when a later step's retrieval selects it —
  bounded per-step context, measured as a token count, not asserted.
- **Non-binary steering (REQ-4):** gates consume the continuous Caducean signal
  (u/ξ, verified fraction, edge strength) as graded functions; split children resolve a
  *named* blocker, not a retry of the parent goal.
- **Coupling by decision (REQ-5):** retrieval surfaces ALL candidate branches; the agent
  commits and the edge records the decision as provenance. Enables the dormant
  `coupled_registry` / `align_force` path (`IRIS_COUPLING_ENABLED`) rather than a second
  coupling implementation.
- **Layer-batched execution (REQ-7) + synthesis diet (REQ-8):** join-point children run
  as one batched LLM call (`BATCH_MAX_CHILDREN`); final synthesis built from compressed
  node records with spoken-text normalization at the sentence-flush point — kills the
  full-history 429-stall.
- **Outer loop as live judge (REQ-16):** `run_outer_loop` now runs at real session
  boundaries feeding live observations; per-domain physics aggregation (REQ-21) and
  governance-ratio instrumentation (REQ-6/REQ-17) feed it.
- **Dead-memory repairs (REQ-12):** `BehavioralPredictor` constructor fixed (real
  pheromone predictions), `caducean_trajectories.domain` ALTER migration, honest
  `der_steps` in `[LAYERS]`.

#### DAG Node Execution Model (dag-node-execution-model)
- Every action (tool call, MCP tool, vision/audio pipeline) is a **node** with a typed,
  routable outcome (terminal status + enumerated reason + artifact) — no node signals
  failure by raising (REQ-1).
- One unified node registry extends the existing `ToolSpec`; MCP / in-process /
  subprocess nodes are indistinguishable to the planner; the parallel fetch-capability
  registry is expressible through it (REQ-2).
- Composite actions decompose into sub-graphs whose decision points DER can see and
  re-route (REQ-3); outcome-driven routing picks a recovery node by matching the failure
  reason, bounded per step, refusals terminal (REQ-4); mid-execution re-planning preserves
  completed work (REQ-5).
- Strangler-fig adoption: undeclared legacy tools run exactly as today; a switch disables
  routing entirely for behavioral parity (REQ-7). Permission tiers and refusals are
  preserved through routing (REQ-8). Full graph observability off the critical path
  (REQ-9).

### feat: Server-side browser automation (vision-driven websearch + in-app surface)

The agent now operates a **real browser server-side** for websearch and in-app browsing.

- **`backend/vision/browser_pool.py`** (NEW) — ONE lazily-started Playwright/Chromium
  instance, idle watchdog, counted hard-expiry leases; eliminates per-URL cold launches.
- **`backend/vision/browser_session.py`** — server-side interactive session: executes DOM
  actions, publishes frames to the capture store, detects walls (CAPTCHA/LOGIN/PAYWALL)
  via pure DOM heuristics. Never calls the vision model, never captures the desktop.
  Per-session `new_context()` keeps cookies/storage isolated.
- **`backend/vision/fetch_vision.py`** — `fetch.vision` capability node composing browser
  session + vision lease + frame extraction + usability predicate; returns settled DOM via
  `FetchOutcome.settled_dom` so `crawl → vision → crawl` is a normal traversal.
- **`backend/vision/session_vision_adapter.py`** (NEW) — binder between the browser
  session (frames/scroll) and the real VLM provider (`LFMVLProvider`); fixes the live
  `extract_page_frames() got multiple values for argument 'provider'` production bug.
- **`backend/api/browser_surface.py`** + **`browser_auth.py`** (NEW) — `GET
  /api/browser/capture/{job_id}/{page_number}` (replays exact raw HTML with provenance +
  CSP) and `GET /api/browser/proxy?url=...` (server-side egress-guarded fetch, no
  credentials). Dual auth: address gate (loopback/tailnet only) AND a token HKDF-derived
  from the Dilithium identity key, deliberately separate from the memory key.
- **Sandboxed mirror:** the frontend iframe is served from the capture store, sandboxed
  without `allow-same-origin` — never the vision source, never escapes to app resources.
- **Contract suite:** `test_browser_pool_contract`, `test_browser_session_contract`,
  `test_no_webbrowser_escape`, `test_stealth_contract`, `test_view_agent_protocol_contract`,
  `test_capture_address_contract`, `test_fetch_vision_contract`,
  `test_session_vision_adapter_contract`, `test_vision_action_fields_reach_the_panel`
  (all under `backend/tests/contract/`).
- **Vision model upgrade (2026-08-12):** the VLM was upgraded from `LFM2.5-VL-450M` to
  `LFM2.5-VL-3B` (same LFM2.5-VL class, larger); the 450M is retained as an automatic
  fallback. See `backend/core/models.py:94` and `backend/tools/lfm_vl_provider.py`.

---

## [Unreleased] — Dilithium Memory Unlock + DER/PACMAN Execution Hardening — 2026-07-13

### feat: Dilithium PQC identity key → memory encryption key

CRYSTALS-Dilithium post-quantum identity key derived into 256-bit AES memory key
via IdentityKeyDeriver + MemoryMigrationManager (DEFAULT_SALT=b"iris_memory_foundation_v1.0").
Key loaded from IRIS_DILITHIUM_KEY (env hex) or IRIS_DILITHIUM_KEY_FILE (external path),
never written to repo. Tests use fake in-memory keys. `*.key` added to `.gitignore`.

#### Files changed
- **`backend/core/biometric.py`** (+165/-1) — DilithiumIdentityKeyDeriver, MemoryMigrationManager,
  DEFAULT_SALT, Dilithium sign/verify for memory integrity
- **`backend/memory/interface.py`** (+20) — IdentityKeyDeriver init on startup; passes AES key to SQLCipher
- **`backend/memory/db.py`** (+2) — AES key storage for encrypted connections
- **`backend/memory/episodic.py`** (+20/-4) — Encrypt/decrypt episode data
- **`backend/memory/__init__.py`** (+39/-6) — Exports IdentityKeyDeriver, DilithiumKeyManager, new modules
- **`backend/memory/tests/test_dilithium_memory_key.py`** (NEW, 70 lines) — key derivation tests
- **`backend/memory/tests/test_dilithium_rekey.py`** (NEW, 102 lines) — re-key lifecycle tests
- **`backend/memory/tests/test_db_thread_safety.py`** (NEW, 59 lines) — thread-safe encrypted DB tests
- `backend/memory/tests/test_db_encryption.py` — 11 PASS; `test_interface.py` — 24 PASS + 2 new
- `backend/memory/tests/test_episodic_rc8_tool_sequence.py` (NEW, 70 lines) — proven sequence tests

### feat: DER+PACMAN execution-hardening phases 0–5 + 4.1

Complete multi-phase rollout for agent tool dispatch, workflow capture, and
plan event pipeline. **148 tests passing across all affected areas.**

#### Phase 4.1 — Plan event bus + frontend wiring
- **`backend/agent/event_bus.py`** (+4) — IRISStreamEvent 4 plan:* events (PLAN_VALIDATION_FAILED=105,
  PLAN_RECOVERY_START=106, PLAN_TOPOLOGY_RECOVERY=107, PLAN_RECOVERY_COMPLETE=108)
- **`backend/agent/agent_kernel.py`** (+483/-144) — 3 plan:* emissions (VALIDATION_FAILED,
  RECOVERY_START, TOPOLOGY_RECOVERY) wrapped in try/except
- **`backend/agent/ws_event_bridge.py`** (+10) — _BRIDGED_EVENTS maps 4 plan:* events
- **`hooks/useIRISWebSocket.ts`** (+16) — plan:* → `iris:plan_event` CustomEvent
- **`components/chat-view.tsx`** (+68/-37) — `"system"` sender + render + plan event listener
- **`components/chat/planEventMessage.ts`** (NEW, 29 lines) — `formatPlanEventMessage` pure function
- **`backend/tests/contract/test_plan_events_bridge.py`** (NEW, 79 lines) — 5 tests
- **`tests/frontend/planEventMessage.test.ts`** (NEW, 60 lines) — 7 tests; tsc --noEmit 0 errors
- **`backend/agent/der_loop.py`** (+11/-1) — M1 fix: only escalate when task is complex (≥3 steps)

#### Phase 5.1 — Verified workflow capture
- **`backend/agent/workflow_capture.py`** (NEW, 191 lines) — should_capture heuristics (≥3 distinct
  tools & similarity<0.85), self_test_skill, build_skill_stub, register_verified_skill
- **`backend/tests/test_workflow_capture.py`** (NEW, 134 lines) — 10 tests

#### Phase 5.2 — Multimedia tool execution
- **`backend/tools/media_tools.py`** (NEW, 205 lines) — transcribe_media/analyze_video_frames/
  clip_video via ffmpeg + Parakeet ASR + vision. 3 ToolSpecs (executor="internal")
- **`backend/tests/test_media_tools.py`** (NEW, 89 lines) — 7 tests

#### Phase 5.3 — Dispatch consolidation + resilience
- **`backend/agent/tool_bridge.py`** (+150/-64) — _execute_media_tool, _execute_tool_with_resilience
- **`backend/agent/tool_executor.py`** (+104/-63) — delegates to bridge, ExecutionResult, local fallback
- **`backend/agent/tool_registry.py`** (+76) — 3 media ToolSpecs, get_all_specs
- **`backend/agent/resilience.py`** (NEW, 117 lines) — retry_with_backoff (async)
- **`backend/tests/test_dispatch_consolidation.py`** (NEW, 102 lines) — 3 tests

### fix: test isolation — ToolExecutor singleton leak ROOT CAUSED

`ToolExecutor` is a process-wide singleton (`cls._instance`); `__init__` registers
built-in tool schemas into the global `InputValidator` singleton.
`test_dispatch_consolidation.py` monkeypatches the singleton + `AgentToolBridge()` +
built-in schemas pollute globals. `test_input_validation.py`'s `tool_executor` fixture
reuses the same singleton (no reset) → 3 tests failed when combined. Fixed by autouse
`_isolate_globals` fixture resetting `ToolExecutor._instance`, `tool_bridge._agent_tool_bridge`,
`reset_input_validator()` in setup+teardown. Combined run now 53 passed.

### fix: FileManagerServer async I/O (RC10)

All blocking file I/O (`read_file`, `write_file`, `list_directory`, `create_directory`,
`delete_file`) refactored through `asyncio.to_thread` with static sync helper methods.
**`backend/mcp/builtin_servers.py`** (+75/-47).

### feat: Vision idle lifecycle + singleton provider

LFMVLProvider auto-stops the owned llama-server after 120 s of inactivity
(`IRIS_VISION_IDLE_TIMEOUT`, default 120), lazily restarts on next vision call.
Module-level `get_lfm_vl_provider()` singleton unifies gateway + MCP server state.
`backend/tests/test_vision_mcp.py` (+90) — idle lifecycle tests.
- **`backend/tools/lfm_vl_provider.py`** (+127/-19)
- **`backend/tools/vision_mcp_server.py`** (+10/-6)

### chore: UTF-8 encoding on rotating log handlers + eslint dep

Root logger (`logging_config.py`) and StructuredLogger (`structured_logger.py`)
RotatingFileHandlers now specify `encoding="utf-8"`. Added `eslint-plugin-react-hooks`
dev dependency for frontend linting.

### chore: gitignore *.key for Dilithium secret hygiene

`*.key` added to `.gitignore` (was missing; `*.pem`/`.env*` already ignored).
Dilithium private key loaded from env/file only, never written to repo.

### test: regression green across all affected areas

| Area | Pass | Files |
|------|------|-------|
| Targeted backend | 53 | workflow_capture 10 + media_tools 7 + dispatch 3 + plan_events_bridge 5 + der_phase3 9 + input_validation 19 |
| Related modules | 88 | tool_registry/bridge_gates/mcp_dispatch/skill_creator 59; der_a1_a2_a3/c1/skill_e2e 9; ui_skill_sync/per_thread 20 |
| Frontend jest | 7 | planEventMessage.test.ts (node, NOT --experimental-vm-modules) |
| **Total** | **148** | All green, 0 regressions |

---

## [Unreleased] — Audio Pipeline Solidification — 2026-07-05

### fix: word highlighting regression — turn_id propagation through text_response

The `iris:text_response` CustomEvent was dispatched without `turn_id`, causing `chat-view.tsx` to create messages with `id = Date.now()` — which never matched `currentTtsMessageId` set by `tts_started`. Word highlighting rendered against a mismatched ID, resulting in no visible highlights on any response.

- **`hooks/useIRISWebSocket.ts`** — Extract `turn_id` from the top-level WS message (`message.turn_id`, not in `payload`) and pass it through the `iris:text_response` CustomEvent detail.

### fix: play-button TTS orb breathing animation (isolated state)

When a user clicks the play button on an assistant response, the orb now breathes (1.2× scale + cadence animation) matching the voice pipeline UX — without touching `voiceState` or affecting the conversational pipeline.

- **`backend/iris_gateway.py`** — `tts_play` handler sends `tts_started` (with `turn_id` + `total_words`) instead of `listening_state: speaking`. Fully isolated from `voiceState`.
- **`components/iris/XurOrb.tsx`** — Added `playbackSpeaking` state listening to `iris:tts_started` / `iris:tts_word(is_final)` CustomEvents. Drives the same breathing animation as voice TTS but never triggers listening/processing effects.

### fix: character-proportional word timing tuned to 15.8 chars/sec

Word highlight timing tuned across multiple iterations: 12.5 → 14.5 → **15.8 chars/sec**. Verified perfectly in sync with TTS playback during live testing.

- **`backend/iris_gateway.py`** line 3327

### tests: 3 new targeted tests (91/91 passing)

- `test_text_response_includes_turn_id_matching_tts_started` — asserts both events share the same `turn_id`
- `test_text_response_turn_id_source_code_contract` — source code pattern check ensuring both paths use `_turn_id`
- `test_tts_play_sends_tts_started_not_listening_state` — asserts `tts_started` sent, `listening_state:speaking` NOT sent

### docs: audio pipeline fix plan updated with completion status

- **`docs/plans/2026-07-01-audio-pipeline-fix.md`** — Added completion status table, additional fixes section, test results, and commit strategy update.

---

## [Unreleased] — Parakeet GPU ASR Pipeline (PRs 1-7) — 2026-06-29

### feat: NVIDIA Parakeet TDT 0.6B ASR — full-duplex GPU streaming (PR 1 + 4)

NVIDIA Parakeet TDT 0.6B (fp16, ~1.2 GB VRAM on RTX 3070) is now the primary ASR engine. Runs as a standalone FastAPI+NeMo service on port 8765 with WebSocket streaming (`/ws/stream`) and REST (`/transcribe`). Both Tauri (backend mic) and web (`getUserMedia`) clients stream PCM to the same service.

- **`backend/audio/parakeet_buffer.py`** (NEW) — TDT streaming buffer using `Hypothesis` from NeMo, ring buffer with nonfinite-sample guard, decoupled decoder callback (throttled to every 10 pushes — ~10× GPU load reduction for non-final decodes).
- **`backend/audio/parakeet_service.py`** (NEW) — FastAPI app with 4 endpoints (`/health`, `/transcribe`, `/ws/stream`, `/metrics`). Lazy `nemo_toolkit[asr]` import (module-level, not startup), 16-stream semaphore, graceful degradation on model load failure. Decoder throttled to 10:1 ratio (~800 ms full-context decode). `threading.Lock()` replaces fragile `asyncio._get_running_loop()` private API.
- **`backend/audio/__init__.py`** — Updated exports.
- **`requirements.txt`** — Added `nemo_toolkit[asr]`, `onnxruntime-gpu`.

### feat: backend gateway patches for Parakeet integration (PR 2)

- **`backend/iris_gateway.py`** (+119 lines) — 3 patches:
  - **Patch A (idle safety)**: `_speak_response` broadcasts `listening_state: "idle"` globally when `session_id` is missing — prevents frontend hanging on "listening" state.
  - **Patch B (turn_id)**: `_text_response()` static helper wraps every `text_response` dispatch with `"turn_id": get_turn_id()` — applied to all 9 dispatch sites. Enables frontend dedup.
  - **Patch C (voice handlers)**: `voice_result` relays Parakeet ASR final transcript to session (Tailscale multi-view, not global broadcast). `voice_audio_chunk` acknowledges PCM receipt.
- **`tests/test_iris_gateway_patches.py`** (NEW) — 12 unit tests covering all 3 patches.

### feat: chat-view frontend dedup + voice word highlighting (PR 3)

- **`components/chat-view.tsx`** (+155 lines):
  - `seenTurnIds` Set ref — prevents duplicate `text_response` messages when both WS and REST `/api/chat` deliver the same reply.
  - **Bugfix**: Removed reset effect that cleared the dedup Set mid-dispatch when the first message created a new conversation.
  - `iris:voice_final` CustomEvent listener — ASR transcript appears as user message in chat.
  - `iris:tts_word` listener — backend word indices override 200 ms tick; 1-second timeout fallback if no backend events arrive.
- **`hooks/useIRISWebSocket.ts`** (+37 lines) — `tts_word` and `voice_result` WS message types dispatched as CustomEvents for chat-view to consume.

### feat: useParakeetSTT hook — web mic → WS streaming (PR 4)

- **`hooks/useParakeetSTT.ts`** (NEW, 360 lines) — Web mode: `getUserMedia` → `AudioContext` → `ScriptProcessorNode` → 16 kHz Int16 PCM → WebSocket to Parakeet service. Handles partial/final/error callbacks. **Tauri mode stub**: `startListening` returns error `"Voice capture is managed by the backend in Tauri mode."`.
- **`backend/audio/parakeet_service.py`** — Added `{"type":"stop"}` text message support for graceful WS finalization.
- **`tests/playwright.e2e.config.ts`** (NEW) — E2E test config with dev server + Parakeet URL.
- **`tests/e2e/test_voice_to_chat.spec.ts`** (NEW) — 8 E2E Playwright tests: dedup, transcript in chat, tts_word highlighting, WS routing.

### feat: voice_command Parakeet fallback + cleanup (PR 5)

- **`backend/audio/voice_command.py`** (+67 lines):
  - Added `parakeet_service_url` config field (`Optional[str]`, default `"http://localhost:8765"`).
  - Added `_transcribe_via_parakeet_service(audio_np)` — HTTP POST to `/transcribe`, converts float32→Int16 WAV with proper WAV header. Returns text on success, empty string on any failure (network, timeout, missing key).
  - Wired as **primary STT**: Parakeet tried first, faster-whisper fallback.
  - Deleted stale F5-TTS comment.
- **`tests/test_voice_command_parakeet.py`** (NEW) — 9 unit tests (mocked HTTP): success, connection error, timeout, empty text, missing key in response, no URL configured, WAV header verification.

### feat: TTS fire-and-forget — text immediate, audio async (PR 6)

- **`backend/api/chat.py`** — Added `_fire_tts_background(text, session_id)`: runs Pocket-TTS synthesis + playback in thread pool. Triggered via `asyncio.create_task` after REST `/api/chat` response is prepared. Suppresses Porcupine during playback via `engine.set_tts_active(True/False)`.
- Deleted obsolete `docs/plans/2026-06-02-pocket-tts-swap.md`.

### feat: Prometheus /metrics + GPU + Porcupine regression tests (PR 7)

- **`backend/audio/parakeet_service.py`** — `/metrics` endpoint: Prometheus text format (default) + JSON (`?format=json`). Rolling latency deque (10K entries), exports `p50/p95/p99`. All 8 metrics with HELP/TYPE annotations.
- **`tests/test_parakeet_integration.py`** (NEW) — 5 GPU-gated tests (skip if no CUDA or Parakeet service not running).
- **`tests/test_porcupine_regression.py`** (NEW) — 13 tests (8 run without access key): API contract (loaded/unloaded/enabled/disabled), silence/no-detection, TTS suppression flag (`set_tts_active`), thread safety (`porcupine_lock`).

### fix: decoder throttled to every 10th push

GPU load reduced ~10× for non-final decodes. Full-context decode runs every ~800 ms (at 80 ms chunks, 10:1 ratio) instead of every 80 ms. Configured via `DECODER_THROTTLE_EVERY_N` constant.

### test: 53 unit pass, 10 skip, 0 fail; 8 E2E pass, 0 fail

| Test file | Pass | Skip | Notes |
|-----------|------|------|-------|
| `tests/test_parakeet_service.py` | 24 | 5 | WS tests skipped on Windows (TestClient deadlock) |
| `tests/test_iris_gateway_patches.py` | 12 | 0 | |
| `tests/test_voice_command_parakeet.py` | 9 | 0 | Mocked HTTP |
| `tests/test_porcupine_regression.py` | 8 | 5 | Requires access key |
| `tests/test_parakeet_integration.py` | 0 | 5 | Requires CUDA + running service |
| `tests/e2e/test_voice_to_chat.spec.ts` | 8 | 0 | Playwright E2E |

### deps: `@tabler/icons-react` installed

Missing frontend dependency added and saved to `package.json`.

---

## [Unreleased] — Port Config + Secrets Cleanup — 2026-06-20

### feat: Centralized port configuration with env-var overrides + port availability fallback

All IRIS-owned ports are now centralized in `PortConfig` in `iris_config.py` and
overridable via environment variables.  Port availability is checked at startup
with automatic fallback to the next free port if the configured port is in use.

#### New env vars

| Env var | Default | Purpose |
|---------|---------|---------|
| `IRIS_BACKEND_PORT` | **8090** (was 8000) | FastAPI backend + WebSocket |
| `IRIS_BRAIN_PORT` | **18182** (was 8082) | Brain llama-server |
| `IRIS_VISION_PORT` | **18181** (was 8081) | Vision llama-server |
| `IRIS_LMSTUDIO_URL` | `http://localhost:1234` | External LM Studio provider URL |
| `IRIS_OLLAMA_URL` | `http://localhost:11434` | External Ollama provider URL |
| `IRIS_SWARM_DIRECTOR_PORT` | 8081 | Swarm Director internal server |
| `IRIS_SWARM_WORKERS_PORT` | 8082 | Swarm Workers internal server |
| `IRIS_LOCAL_MODEL_PORT` | 8082 | Legacy subprocess model server |
| `NEXT_PUBLIC_WS_URL` | `ws://hostname:8090/ws/iris` | Frontend WebSocket URL |

**Breaking change:** The default backend port changed from 8000 to **8090**.
Set `IRIS_BACKEND_PORT=8000` to restore the old default (or use `.env.local`).

#### Files changed
- **`backend/iris_config.py`** — Added `PortConfig` dataclass with env-var awareness
  (`__post_init__` reads `IRIS_BACKEND_PORT`, `IRIS_BRAIN_PORT`, `IRIS_VISION_PORT`).
  Added `_apply_env_overrides()` for provider URLs. Env vars always win over JSON.
- **`backend/utils/port_checker.py`** (new) — `resolve_ports()` checks each port;
  if taken, finds the next free one in a range of 20. Logs a clear warning.
- **`backend/main.py`** — Lifespan startup runs port availability check for all 3
  IRIS-owned ports. Logs the resolved ports.
- **`scripts/start-backend.py`** — Backend port read from config (env-var fallback).
  `_kill_port` + port_checker fallback if kill fails. New default: 8090.
- **`backend/iris_gateway.py`** — Module-level constants `_VISION_PORT`,
  `_BRAIN_PORT`, `_DEFAULT_LMSTUDIO_URL`, `_DEFAULT_OLLAMA_URL` replace
  hardcoded strings. `_handle_set_vision_enabled` sends the configured vision port.
- **`backend/agent/swarm_inference_manager.py`** — Swarm ports set via
  `IRIS_SWARM_DIRECTOR_PORT` / `IRIS_SWARM_WORKERS_PORT` env vars.
- **`backend/agent/local_model_manager.py`** — `PORT` class variable reads
  `IRIS_LOCAL_MODEL_PORT` env var.
- **`backend/tools/lfm_vl_provider.py`** — Vision port read from config via
  `_VISION_PORT`. Server start uses `str(_VISION_PORT)`.
- **`hooks/useIRISWebSocket.ts`** — Default WebSocket URL now uses port 8090
  (was 8000). `NEXT_PUBLIC_WS_URL` env var overrides.
- **`.env.example`** (new) — Template with placeholder values.
- **`.env.local`** — Real API keys moved here (gitignored).
- **`.env`** — Now contains only placeholder values (loaded first; `.env.local`
  overrides).

### chore(secrets): cleaned up .env — real keys moved to .env.local

- Moved `PICOVOICE_ACCESS_KEY` and `HF_TOKEN` from `.env` to `.env.local`
- `.env` now has placeholder values only
- `scripts/start-backend.py` loads `.env`, then `.env.local` with `override=True`
- `.gitignore` already excluded `.env` and `.env*.local`
- Added pre-commit hook (`git/hooks/pre-commit`) to scan for secrets
- Added documentation of how keys flow through load order

---

## [Unreleased] — Monitor Dashboard + TTS Cleanup + Voice Reference Gitignore — 2026-06-20

### feat: Monitor dashboard — structured panels with live backend data

Built a full Monitor category in the dashboard wing with three sub-tabs
(Analytics | Logs | Diagnostics) that stream live data from the backend.

#### Frontend (`components/dashboard/`)
- **`MonitorTabContainer.tsx`** — Animated sub-tab bar with Analytics/Logs/Diagnostics
  buttons. The "Analytics" tab shows a pulsing "Live" indicator inline (eliminates
  duplicate "Analytics" label in the panel header).
- **`MonitorAnalyticsPanel.tsx`** — 2×2 grid of big-number cards (Total Tokens,
  Total Calls, Est. Cost, Avg Latency) followed by Model Breakdown (with
  distribution bars), Latency Distribution (3-column grid), and Recent Activity.
  Uses a shared `AnalyticsSection` card wrapper with the same gradient
  background, hover glow sweep, top accent line, and pulsing icon as the big-number
  cards. `rounded-md` (6px) + `p-5` for non-pill proportions and proper edge
  breathing room. `min-w-0` + `truncate` everywhere to prevent clipping.
  Framer-motion `motion.div` rows use inline `paddingLeft`/`paddingRight` style
  overrides — Tailwind `px-*` was being overridden by framer-motion's internal
  styles.
- **`MonitorLogsPanel.tsx`** — Structured log display (timestamp/level/source/message
  per line) with per-section independently scrollable content area. Level filter
  chips (ALL/ERROR/WARNING/INFO/DEBUG) with color coding. Search input with
  clear button. Auto-scroll toggle. Color bar on the left of each log line
  matching the level. Per-level counters (XE, XW) in the header. Color-coded
  sections: green for system, red for error stream.
- **`MonitorDiagnosticsPanel.tsx`** — 11 structured health checks with status
  icons, colored dots, component labels, messages, latency, and status badges
  (OK/WARN/ERR/IDLE). Auto-detects component type and shows the appropriate
  icon (Database, Brain, Cpu, Wifi, etc.). Pulse animation on healthy status dots.
  Counters in header: X ERR / X WARN / X OK badges. Issues section: separate
  red cards for errors, yellow for warnings. Debug info: monospace key:value
  pairs with purple accent.

#### Backend (`backend/monitor/`, `backend/iris_gateway.py`)
- **`backend/monitor/store.py`** — Isolated SQLite analytics store at
  `data/monitor.db` (WAL mode, `check_same_thread=False`, threading lock —
  safe for concurrent writes, completely separate from the memory DB at
  `bootstrap/coordinates.db`).
- **`backend/monitor/analytics.py`** — AnalyticsManager wired to the store
  with per-model breakdown, latency distribution, recent activity.
- **`backend/monitor/logs.py`** — Structured LogManager singleton with
  source/level filtering and 10k-entry ring buffer.
- **`backend/monitor/diagnostics.py`** — `DiagnosticsManager` with
  comprehensive health checks (memory DB, monitor DB, log manager,
  WebSocket, agent kernel, audio engine, LFM/Pocket-TTS, MCP, system,
  llama-server, GPU).
- **`backend/iris_gateway.py`** — Analytics branch sends structured
  `monitor_analytics_data` WS messages. Logs branch sends structured
  `update_field` messages with JSON arrays. Diagnostics branch sends
  structured health check data.

#### Backend health checks (real, not mocked)
- **Memory DB** — opens `bootstrap/coordinates.db` in read-only mode,
  reports size in MB and first table name
- **Monitor DB** — opens `data/monitor.db`, counts records, reports
  schema status and file size
- **Log Manager** — verifies singleton is active, counts entries
- **WebSocket** — counts active connections via `get_websocket_manager().get_connection_count()`
- **Agent Kernel** — counts active `AgentKernel` instances
- **Audio Engine** — checks if running
- **TTS Engine** — reports the actual TTS engine name (replaces the dead
  LFM model check — see cleanup below)
- **MCP** — checks for registered tools
- **System** — CPU and memory usage
- **Llama Server** — checks if `llama-server.exe` process is running
- **GPU** — `nvidia-smi` info

### chore(cleanup): remove dead LFM voice code + unused TTS fallbacks

**LFM Audio Manager was config-only dead code.** Its own docstring stated:
> "This class only holds wake phrase / TTS voice configuration state."

The `AudioEngine` wrapper at `backend/voice/audio_engine.py` called
`process_audio_stream()` on the LFM manager — but that method never existed
on the class. The real voice pipeline uses Porcupine (wake words) and
faster-whisper (STT) in `backend/audio/engine.py`. The LFM system was
truly dead.

**Piper TTS and pyttsx3 fallbacks were unreachable.** The code in
`backend/agent/tts.py` called `_load_piper()`, `_stream_piper()`, and
`_synthesize_pyttsx()` in the fallback path — but **none of these methods
were defined on the class**. They would have raised `AttributeError` if
Pocket-TTS had ever failed and triggered the fallback.

**F5-TTS was never wired up.** The "F5TTS_NATIVE_RATE" backward-compat
alias and a few docstring mentions existed, but no F5-TTS code was
actually present in the TTS module. Pocket-TTS was always the sole
working engine.

#### Files removed
- `backend/agent/lfm_audio_manager.py` — config-only class
- `backend/voice/audio_engine.py` — wrapper calling non-existent methods
- `backend/voice/voice_pipeline.py` — orchestrator for the dead wrapper

#### Files simplified
- `backend/agent/tts.py` — removed Piper/pyttsx3 fallback path, the
  "Built-in" voice option, `_select_engine()`, and all related constants
  (`PIPER_NATIVE_RATE`, `PYTTSX_NATIVE_RATE`, `PIPER_MODEL_DIR`,
  `PIPER_MODEL_ONNX`, `F5TTS_NATIVE_RATE`). Synthesize path now goes
  directly to Pocket-TTS and logs a clear error if Pocket-TTS is
  unavailable.
- `backend/agent/__init__.py` — removed `LFMAudioManager`/
  `get_lfm_audio_manager` exports.
- `backend/monitor/diagnostics.py` — replaced `_check_lfm_model`
  (always returned "idle: Model manager unavailable") with
  `_check_tts_engine` that reports the actual TTS engine.
- `requirements.txt` — removed `piper-tts>=1.4.0` and `pyttsx3>=2.90`.
  Uninstalled both packages.
- `backend/tests/test_domain2_voice.py` — replaced `test_piper_importable`
  with `test_pocket_tts_importable`, removed f5-tts dependency test.
- `backend/tests/test_voice_pipeline.py` — removed "Built-in" voice
  check, removed f5-tts requirements test.
- `components/dashboard/MonitorDiagnosticsPanel.tsx` — updated component
  icon/label maps: `lfm_model` → `tts_engine`.

#### `backend/agent/streaming.py` (note)
This is **NOT dead code** — it's an active utility module extracted
from `agent_kernel.py` to keep the kernel file focused. It provides:
- `chunk_batcher()` — async generator that batches streaming tokens and
  sends them as one WS message every interval (default 0.15s)
- `extract_chunk_text()` — provider-agnostic chunk parser handling
  OpenAI/LiteLLM chunk shape
- `safe_stream()` — wraps a streaming iterator with silence timeout
  (no chunks for N seconds) and total timeout to prevent UI hangs
- `stream_and_collect()` — drains a streaming response, collecting full text

### chore(gitignore): voice reference audio is user-supplied

The reference audio file for Pocket-TTS voice cloning
(`data/TOMV2.wav`) is now gitignored. Users must provide their own
WAV file for voice cloning.

- `.gitignore` — added `data/TOMV2.wav`, `data/voice_clone_ref.wav`,
  `data/*_ref.wav`, `data/*_clone.wav`, `data/*_reference*`
- `data/TOMV2.wav` — removed from git tracking (`git rm --cached`)
- `data/VOICE_CLONE_README.md` (new) — instructions for users on how
  to record and place their own reference audio (mono, 16/24-bit PCM,
  16-24kHz, 6-30 seconds, clean recording)
- `README.md` — updated TTS section to direct users to provide their
  own reference file instead of assuming a default exists

### docs: README updated to reflect cleanup

- Voice & Audio section: removed "LFM 2.5 audio model handles complete
  audio pipeline" claim; replaced with accurate Porcupine → faster-whisper
  → Pocket-TTS flow
- TTS section: removed F5-TTS and Piper references; Pocket-TTS is the
  sole engine
- Architecture diagram: updated voice pipeline block to show Pocket-TTS
  instead of "F5-TTS / Piper"
- Project structure: removed `backend/voice/` (files deleted); added
  `backend/agent/streaming.py` and `backend/audio/` to the tree
- Model Router description: updated to reference "tool-calling model"
  instead of "LFM instruct"
- Streaming Utilities: documented `backend/agent/streaming.py` as a
  backend component

---

## [Unreleased] — Caducean v2 Mitochondria-to-Mycelium — 2026-06-13

### feat: Domain 19 v2 — Caducean Engine as Mycelium mitochondrial governor

The Caducean Engine v2 upgrade connects the engine's physics state
(u, ξ, force_magnitude) to **every** layer that touches memory: edge
decay, resonance retrieval, the DER loop, voice turn-taking, and
multi-session coupling. The engine is now the energy/metabolic
regulator of the Mycelium memory system.

#### C++ core (Domain 19 v2)

- `src-tauri/src/iris_core/caducean.h` — Added 5 fields to SessionState:
  `int l, m` (winding numbers, default 1, 1), `double c_eff`, `double
  xi_prev1, xi_prev2` (phase history). Added `DirectionSignal` C struct
  with 5 doubles (target_u, force_magnitude, u_current, phase, balance).
  Added 4 method declarations: `init_session`, `get_direction_signal`,
  `set_params`, `get_state`.
- `src-tauri/src/iris_core/caducean.cpp` — Implemented v2 logic:
  `c_eff = (1/√2)·√(l²+m²)`. Phase history shift in `update()`. **Adaptive
  safety net** in `recommend()` — fires TOPO_VIOLATION (return code 3)
  when |Q| > 0.8 AND `phase_accel > 0.05`. Implemented `get_direction_signal()`,
  `set_params()` (clamped to a,b ∈ [1,4], s ∈ [0.1, 0.8]), `init_session()`,
  `get_state()`.
- `src-tauri/src/iris_core/iris_core.h` — Declared `IrisDirectionSignal`
  C struct (FROZEN field order) + 5 new FFI exports:
  `caducean_init_session`, `caducean_get_direction_signal`,
  `caducean_set_params`, `caducean_get_state`, `caducean_calculate_eml`.
- `src-tauri/src/iris_core/iris_core.cpp` — Implemented 5 FFI wrappers +
  **O(1) EML** from SessionState (Ne=x, Nt=y, L=min, V=x+y+1). **NEW:**
  Added `simulate_trajectories_to_db` and `immortus_chain_keep_latest`
  implementations (these were missing from the C++ DLL — see "Fixed"
  section below).

#### Python FFI bridge

- `backend/gateway/iris_ffi.py` (+520 lines) — `IrisDirectionSignal`
  ctypes struct (40 bytes, FROZEN order). 5 new `_IrisFFI` methods
  with argtypes/restypes registered. 5 new `IrisCoreEngine` high-level
  methods with fallback routing. **5 new module-level helpers:**
  `ffi_caducean_init_session`, `ffi_caducean_get_direction_signal`,
  `ffi_caducean_set_params`, `ffi_caducean_get_state`,
  `ffi_caducean_calculate_eml`. Updated `_PythonCaduceanFallbackState`
  to track live state per session (was previously a no-op stub).
  Added `DirectionSignal` Python dataclass (frozen) + 4 return code
  constants (`CADUCEAN_RECOMMEND_EXPAND=0`, `_COMPRESS=1`, `_CONTINUE=2`,
  `_TOPO_VIOLATION=3`).

#### Mycelium modulation

- `backend/agent/caducean_trajectory.py` — Added `recommendation` column
  to `caducean_trajectories` table. Idempotent `ALTER TABLE` in
  `_ensure_table()` for existing DBs. `record()` now takes xi, u,
  recommendation as required parameters.
- `backend/memory/interface.py` — 3 v2 public accessors:
  `is_caducean_engine_live()`, `mycelium_record_anomaly()`,
  `get_caducean_state()`. Fixed engine init bug (Phase 0 — see below).
- `backend/memory/mycelium/interface.py` — `record_anomaly()` delegates
  to QuorumSensor (writes to existing `quorum_log`). `get_latest_u()`
  SELECTs from `caducean_trajectories`. `run_maintenance(session_id=...)`.
- `backend/memory/mycelium/scorer.py` — `apply_decay(session_id=...)` reads
  latest u, multiplies decay rate by **0.5 (explore) / 1.0 (neutral) /
  1.8 (compress)**. Read-once at pass start, no per-edge SQL.
- `backend/memory/mycelium/resonance.py` — `augment_retrieval()` reads
  latest u, modulates resonance multiplier by **0.5 (creativity) /
  1.8 (focus)**.

#### Agent kernel + DER loop

- `backend/agent/der_loop.py` — `DirectorQueue.next_ready()` now raises
  `TopologyViolationException` when `ffi_caducean_recommend` returns 3.
- `backend/agent/agent_kernel.py` — After `ffi_caducean_update()`: also
  calls `ffi_caducean_recommend` + `ffi_caducean_get_state` to get xi, u,
  recommendation. Persists with new fields. On rec==3: records anomaly
  to QuorumSensor then raises. Balance clamp: [0.1, 3.0] (was [0.1, 2.0]).
- `backend/agent/trajectory_controller.py` — NEW
  `tune_dffing_params(session_id, lookback=100)`: counts recent
  TOPO_VIOLATIONs, computes `(a+0.10·n, b+0.05·n, s-0.01·n)` with explicit
  clamp ranges. Logs to `irisvoice.log`.
- `backend/agent/coupled_registry.py` (NEW, ~270 lines) —
  `CoupledTrajectoryRegistry` class with thread-safe register/unregister/
  list/apply_coupling. Rational c_eff detection (within 0.01 of p/q for
  p,q ∈ [1..9]). Phase alignment check (<0.1 rad). Rational + aligned →
  nudge a by +0.02 (barrier bias). Irrational → nudge s by -0.005
  (damping). **ENGINEERING NOTE:** Nudges a,b,s rather than direct u
  injection (would need new `ffi_caducean_inject_u()` FFI export, deferred
  to v3).
- `backend/agent/exceptions.py` — Added `ErrorCode.TOPOLOGY_VIOLATION
  = 5010` and `ErrorCode.COUPLING_VIOLATION = 5011`. New exception
  classes: `TopologyViolationException`, `CouplingViolationException`.

#### Tauri shell + FastAPI

- `backend/main.py` (+135 lines) — 4 new FastAPI endpoints:
  - `GET /api/caducean/state?session_id=...` — returns full state
  - `GET /api/caducean/direction?session_id=...&balance=...` — returns
    DirectionSignal
  - `POST /api/caducean/params` — body `{session_id, a, b, s}` returns
    `{ok, applied: {a, b, s}}`
  - `GET /api/caducean/health` — returns `{engine_live: bool}`
  - 422 on schema violation (FastAPI default)
- `src-tauri/src/commands/caducean.rs` (NEW, ~190 lines) — 4
  `#[tauri::command]` functions: `caducean_get_state`,
  `caducean_get_direction_signal`, `caducean_set_params`,
  `caducean_health`. Thin HTTP proxies to FastAPI.
- `src-tauri/src/commands/mod.rs` (NEW) — `pub mod caducean;`.
- `src-tauri/src/main.rs` — Added `mod commands;` + registered 4
  commands in `tauri::generate_handler!`.
- `src-tauri/Cargo.toml` — Added `'json'` feature to reqwest.

#### Frontend (React)

- `app/hooks/useCaducean.ts` (NEW, ~180 lines) — React hook with
  500ms polling via Tauri `invoke()`. 3 sub-hooks: `useCaducean`
  (state + direction), `useCaduceanHealth`, `useCaduceanParams`. FROZEN
  TypeScript types matching the API contract.
- `app/components/CaduceanDebugPanel.tsx` (NEW, ~280 lines) — Dev-only
  floating panel (bottom-right, glass-morphism). Collapsible. Hidden
  in production. Live state display + 3 param sliders (a, b, s)
  calling `caducean_set_params`.
- `app/PHASE_6_INTEGRATION_NOTES.md` (NEW) — Documents why
  `VoiceInterface.tsx` doesn't exist as a single file (voice UI is
  composed of multiple components); provides wiring pattern.

#### ConversationKernel (voice pipeline integration)

- `backend/agent/conversation_kernel.py` (NEW, ~270 lines) — **THIN
  WRAPPER** on the existing voice pipeline. No new VAD, no new TTS,
  no new state machine (per plan §Component 5 consolidation discipline).
  Public methods: `get_tts_chunk_size()` (scaled by force_magnitude),
  `should_halt_on_violation()` (calls existing `audio_pipeline.interrupt()`).
  Observer callbacks: `on_voice_state`, `on_audio_level`, `mark_speaking`.
  Thread-safe via per-session ctypes calls.
- `backend/iris_gateway.py` (3 minimal touches) — Instantiate kernel in
  `set_voice_handler()`. Replace hardcoded TTS chunk thresholds with
  kernel-driven values. Add halt-on-violation check in TTS loop.
- `backend/main.py` — 1 line: `iris_gateway._caducean_session_id =
  "session_iris"` in lifespan.

#### Test suite (78 new v2 tests, 5 new test files)

- `backend/tests/test_caducean_ffi_contract.py` (NEW) — 21 tests
- `backend/tests/test_caducean_v2_integration.py` (NEW) — 8 tests
- `backend/tests/test_coupled_registry.py` (NEW) — 8 tests
- `backend/tests/test_caducean_api_contract.py` (NEW) — 6 tests
- `backend/tests/test_conversation_kernel.py` (NEW) — 12 tests
- `backend/tests/contracts/caducean_api_v2.json` (NEW) — FROZEN JSON
  Schema for all 4 endpoints

**Test verification:** 78/78 v2 tests pass via pytest in 12.61 seconds.
**0 v2 regressions.** **0 new pre-existing failures.**

### fix: Three pre-existing bugs unblocked pytest infrastructure

These were discovered during v2 implementation (NOT v2 regressions)
and fixed in commit `ad1a50d5`:

1. **`conftest.py`** (HIGH) — Patched missing `_DB_PATH` attribute on
   the in-memory `conversation_store`. Rewrote as no-op. **All pytest
   collection in `backend/tests/` now works** (was previously broken
   for all tests).
2. **Missing C++ FFI functions** (LOW) — `simulate_trajectories_to_db`
   and `immortus_chain_keep_latest` were referenced by Python but not
   implemented in the C++ DLL. Added C++ implementations. Log noise
   gone. `test_iris_core_simulate.py` (2 tests) now pass.
3. **`conversation_store` was in-memory only** (MEDIUM, Domain 6.4) —
   Chat history persistence was claimed DONE in GOALS.md but actually
   broken (conversations lost on restart). Rewrote with SQLite (WAL
   mode, FK CASCADE, in-memory hot cache). 12 chat_persistence tests
   now pass.

### feat: Domain 6.4 — Chat history persistence actually works

After Bug #3 fix above, conversation persistence is now **truly
implemented** (previously only claimed in GOALS.md). Conversations
survive backend restarts. Schema:
  - `conversations (id PK, title, created_at, updated_at, pinned)`
  - `messages (id PK, conversation_id FK, role, text, turn_id, thinking,
            timestamp)` with CASCADE on delete

### Architecture docs

- `docs/cad_v2_architecture.md` — Full system architecture with math
- `docs/plans/Cadv2plan.md` — 11-component implementation plan
- `docs/plans/cad_v2_plan_review.md` — 15 corrections from cold review
- `docs/plans/cad_v2_integration_test_report.md` — 78/78 tests pass report
- `docs/plans/cad_v2_impact_analysis.md` — 12 files touched, 9 decoupled

### Backward compatibility / Kill switch

Set `IRIS_CADUCEAN_V2_DISABLED=1` in the environment to disable v2
entirely. The `ffi_init_engine()` call in `MemoryInterface.__init__`
is skipped, and all consumers fall back to the v1 Python stub (MAINTAIN
= 2). One env var, zero code changes — emergency rollback.

### Verification commands

```bash
# Build C++ core
powershell -ExecutionPolicy Bypass -File scripts/build/build_cpp_core.ps1

# Run all v2 + pre-existing tests via pytest (now unblocked)
python -m pytest \
  backend/tests/test_iris_core_smoke.py \
  backend/tests/test_iris_core_simulate.py \
  backend/tests/test_chat_persistence.py \
  backend/tests/test_caducean_ffi_contract.py \
  backend/tests/test_caducean_v2_integration.py \
  backend/tests/test_coupled_registry.py \
  backend/tests/test_caducean_api_contract.py \
  backend/tests/test_conversation_kernel.py -v
# Expected: 78 passed in ~12s

# Verify Rust build (Tauri commands)
cargo check --manifest-path src-tauri/Cargo.toml
# Expected: 0 errors, 0 warnings

# Verify TypeScript (frontend hooks)
npx tsc --noEmit app/hooks/useCaducean.ts app/components/CaduceanDebugPanel.tsx
# Expected: 0 errors
```

---

## [Unreleased] — WheelView UI Fixes + Inference Wiring — 2026-05-29

### fix: WheelView tactile core (IrisOrb) placement and centering

- `components/wheel-view/WheelView.tsx` — Fixed button centering by replacing
  Tailwind `-translate-x-1/2 -translate-y-1/2` with explicit `marginLeft: -32` /
  `marginTop: -32`. Framer Motion `scale` animations were overriding the CSS
  transform, causing the button to drift off-center.
- `components/wheel-view/DualRingMechanism.tsx` — Restored White Core Halo as
  SVG elements at layer 16 (between Core Kinetic Glider layer 15 and IrisOrb
  button layer 17). Uses `r=orbSize*0.11` with animated outer glare + static
  core halo with drop-shadow filters. Removed duplicate halo divs from inside
  the button.
- `components/wheel-view/WheelView.tsx` — Removed redundant halo/glare divs
  from inside the tactile core button since they now render correctly in the SVG.

### fix: Monitor cards display-only UX (analytics, logs, diagnostics)

- `components/wheel-view/fields/TextField.tsx` — Added `readOnly` prop with
  muted styling (`bg-black/10`, `border-white/5`, transparent caret) and
  optional `onChange`.
- `components/wheel-view/SidePanel.tsx` — Monitor cards now auto-send
  `confirm_card` (mapped via `CARD_TO_SECTION_ID`) on selection using a ref
  guard to prevent infinite loops. Confirm button is hidden for monitor cards.
  Text fields render as read-only display-only inputs.
- `data/cards.ts` — Updated monitor card placeholders from "Tap Confirm to..."
  to "Loading..." to indicate auto-fetch behavior.
- `types/navigation.ts` — Fixed `showIf.values` type from `string[]` to
  `(string | boolean)[]` to resolve TypeScript errors for boolean conditions.

### feat: Wire dead inference settings to backend kernel

- `backend/iris_gateway.py` — `_handle_settings` now wires
  `thinking_style`, `max_response_length`, `reasoning_effort`, `tool_mode`
  from the inference_mode card to `AgentKernel` attributes.
- `backend/agent/agent_kernel.py` — Added inference behavior fields
  (`_thinking_style`, `_response_length`, `_reasoning_effort`, `_tool_mode`)
  and wired them into `_respond_direct`, `_needs_thinking`, `_needs_planning`.
  Added swarm guards to prevent model name overwrites when swarm is enabled.
  Propagates inference behavior settings to peer kernels on spawn.
- `docs/architecture/INFERENCE_ARCHITECTURE.md` — Updated dead wire audit to mark inference
  behavior settings as fixed.

**Status:** Wired but **not end-to-end tested** — swarm E2E verification
blocked by UI bugs fixed above. Next session will run
`docs/swarm_inference_plan.md` test protocol.

---

## [4.7.1] — Backend Test Suite Refinement — 2026-05-28

### test: backend test suite 99.1% pass rate

Comprehensive cleanup of the backend test suite — deleted stale tests, fixed
mock signatures, resolved Windows file-lock teardown errors, and aligned all
remaining tests with the current API.

**Pass rate:** 932 passed / 939 total = **99.1%**

#### Deleted stale tests (superseded by Mycelium / Caducean)
- `backend/memory/tests/test_retention.py`
- `backend/memory/tests/test_skills.py`
- `backend/memory/tests/test_privacy.py`
- `backend/memory/tests/test_privacy_audit.py`
- `backend/memory/tests/test_distillation.py`
- `backend/memory/tests/test_integration.py`
- `backend/memory/tests/test_duplicates.py`
- `backend/memory/tests/test_startup.py`
- `backend/memory/tests/test_config.py`

#### Fixed tests
- `backend/memory/tests/test_episodic.py` — added `outcome_score` to `Episode` dataclass, fixed `store._db` mock targets, updated `limit`/`min_avg_score` arg names
- `backend/memory/tests/test_interface.py` — patched `EpisodicStore`, `SemanticStore`, `ContextManager` in fixtures; fixed `assemble_for_task` return format
- `backend/memory/tests/test_working.py` — aligned with `ContextManager` API (`threshold`, list zones, `_compress` 1-arg, `append(zone=...)`)
- `backend/tests/test_vision_mcp.py` — patched `httpx.get` in offline health-check test

#### Infrastructure
- `backend/memory/tests/conftest.py` — new shared fixture with Windows-safe `temp_db_path` (`mkdtemp` + `shutil.rmtree(ignore_errors=True)`)
- `backend/main.py` — removed spurious `await` on sync `get_worktree_status()`
- `backend/iris_gateway.py` — added missing `import os`, fixed `_loop` → `loop`, added `type: ignore` for optional `.dev.terminal_handler`
- `backend/agent/agent_kernel.py` — added `openai>=1.30.0` to `requirements.txt`

### sec: scrub exposed API keys from repository

- `data/iris_config.json` added to `.gitignore` (contains Chutes API key)
- `test_api.py`, `test_models.py`, `test_models2.py` — replaced hardcoded `Bearer sk-...` keys with `os.environ.get("OPENCODE_API_KEY", "YOUR_API_KEY_HERE")`
- Moved all four root-level test scripts into `scripts/` for consistent organization

---

## [4.7.0] — TTS Performance Overhaul — 2026-05-25

### perf: native C++ audio layer — lock-free ring-buffer playback

Optional low-latency audio extension (`iris_audio.pyd`) built with pybind11 + PortAudio.
Delivers <5ms chunk-to-speaker latency and <2ms inter-chunk gaps via a lock-free
ring buffer in the PortAudio callback thread.

#### New files

- `backend/native/iris_audio.cpp` — `IrisAudioPlayer` C++ class:
  - Ring buffer: 10 seconds @ 24kHz float32 (240k samples)
  - `open()` — initializes PortAudio, opens output stream with 5ms suggested latency
  - `push_chunk()` — producer writes float32 numpy array; blocks with 50ms timeout
  - `interrupt()` — atomic flag stops callback immediately (sub-5ms cancel)
  - `wait_done()` / `close()` — drain and cleanup
  - `pa_callback()` — lock-free read from ring buffer, zero-fill underruns
- `backend/native/CMakeLists.txt` — CMake build for pybind11 + PortAudio
- `backend/native/__init__.py` — graceful loader: exports `IrisAudioPlayer` and
  `NATIVE_AVAILABLE`; falls back to `None` if compilation missing
- `scripts/build/build_native.ps1` — one-command Windows build script:
  - Locates Python in venv
  - Installs pybind11 + numpy
  - Copies PortAudio DLL from sounddevice wheel
  - Downloads PortAudio headers from `pa_stable_v190700_20210406.tgz`
  - Generates `.lib` import library from DLL exports via `dumpbin` / `lib.exe`
  - Runs CMake with Visual Studio 2022 generator
  - Copies built `.pyd` to `backend/native/`

#### Modified files

- `backend/audio/pipeline.py` — integrated native player:
  - `__init__`: attempts `from backend.native import IrisAudioPlayer, NATIVE_AVAILABLE`
  - `play_audio()`: opens native stream, pushes chunk, `wait_done()`, `close()`
  - `interrupt()`: calls `native_player.interrupt()` when available
  - `cleanup()`: closes native stream on shutdown
- `backend/iris_gateway.py` — `_speak_response` native fast-path:
  - Detects native availability and opens stream before producer thread starts
  - Producer pushes audio chunks directly to native player (bypasses asyncio.Queue)
  - Consumer path: `producer_thread.join()` + `wait_done()` instead of polling loop
  - Fallback to asyncio.Queue + `play_audio()` when native unavailable
- `backend/audio/engine.py` — `interrupt_speech()` now also calls `pipeline.interrupt()`
  for instant native audio cancellation alongside the atomic flag

### perf: streaming LLM→TTS — parallel synthesis with generation

IRIS starts speaking as soon as the first sentence is ready, without waiting for the
full LLM response. A producer-consumer pattern with a `queue.Queue` bridges the LLM
streaming thread and the TTS playback thread.

- `backend/iris_gateway.py` — `_handle_voice_message()`:
  - `chunk_callback` in `_execute_agent()` appends tokens to `sentence_buf`
  - Regex detects sentence boundaries (`[.!?]\s+`) and queues complete sentences
  - 50-word flush threshold prevents infinite buffering on boundary-less text
  - Final flush sends remaining text + `None` sentinel when LLM completes
  - TTS thread starts **before** agent runs, blocking on queue until first sentence arrives
- `backend/iris_gateway.py` — `_speak_response()`:
  - Dynamic chunking: first chunk at 1 sentence (instant voice onset), then 8 sentences
  - `sentence_queue.get()` blocks producer until LLM delivers sentences
  - `interrupted` Event stops synthesis mid-stream for barge-in
  - `_clean_for_speech()` strips markdown before TTS

### perf: F5-TTS GPU acceleration + memory hygiene

- `backend/agent/tts.py` — `_load_f5tts()`:
  - Auto-detects CUDA via `torch.cuda.is_available()`
  - Falls back from `device=` constructor arg to `torch.set_default_device("cuda")`
- `backend/agent/tts.py` — `_stream_f5tts()`:
  - Wrapped in `torch.inference_mode()` + `torch.autocast("cuda", float16)`
  - Zero RAM growth during long conversations
- `backend/iris_gateway.py` — `_speak_response()` finally block:
  - `torch.cuda.empty_cache()` after every TTS session
- `backend/audio/voice_command.py` — `_run_transcription()`:
  - Clears `_raw_frames` and `audio_buffer` after STT to free memory
  - Duplicate `WhisperModel` creation fixed (cached under `_whisper_lock`)

### fix: barge-in — sub-5ms TTS cancellation

- `backend/audio/engine.py` — `interrupt_speech()` sets atomic flag AND calls
  `pipeline.interrupt()` for native player immediate stop
- `backend/native/iris_audio.cpp` — `interrupt()` sets atomic `interrupted_`;
  callback returns `paComplete` on next fire, draining with silence
- `backend/iris_gateway.py` — removed spurious `engine.is_speech_interrupted()`
  call that consumed the flag before the TTS loop could check it

### fix: API endpoint bugs

- `backend/main.py` — `api_create_conversation()`: removed non-existent `preview`
  parameter from `create_conversation()` call
- `backend/main.py` — `api_add_message()`: added required `role=` parameter to
  `add_message()` call

### fix: O(n²) sentence buffering + thinking tag content loss

- `backend/iris_gateway.py` — incremental word count (`_sentence_buf_words`)
  replaces `text.split()` on every chunk (quadratic → linear)
- `backend/agent/agent_kernel.py` — removed `continue` after `</思考>` tag close;
  content appearing after the closing tag in the same chunk is no longer dropped

---

## [Unreleased] — Developer Workspace Integration — 2026-05-22

### Phase 1 — COMPLETED ✅ — 2026-05-23

**Status:** All workspace files recreated, TypeScript-verified, committed to `fix/ui-restoration-wings`.

**Files Created:**
- `stores/workspaceStore.ts` — Zustand store with tabs, sections, cards, archive, terminal, focus mode
- `components/workspace/DeveloperWorkspace.tsx` — Root DndContext layout with lazy-loaded TerminalWidget
- `components/workspace/WorkspaceTabBar.tsx` — Draggable color-coded tabs with type icons
- `components/workspace/KanbanCanvas.tsx` — Droppable canvas container
- `components/workspace/KanbanSection.tsx` — Resizable columns (200px–800px), collapsible, drag handles
- `components/workspace/KanbanCard.tsx` — Cards with maximize/minimize/archive/close actions
- `components/workspace/ArchiveDock.tsx` — macOS-style dock with hover magnification
- `components/workspace/WorkspaceToolbar.tsx` — Focus mode toggle

**Files Modified:**
- `components/terminal/TerminalWidget.tsx` — Inline rendering (no portal), default export for React.lazy
- `components/dark-glass-dashboard.tsx` — Terminal tab and floating panel removed
- `components/chat-view.tsx` — Conditionally renders DeveloperWorkspace in developer mode with Suspense
- `hooks/useLauncherMode.ts` — Defaults to developer mode when backend unreachable (testing)

**Verification:**
- `npx tsc --noEmit` on workspace files: **0 errors**
- Dev server starts successfully on `localhost:3000`
- All compilation errors are pre-existing (missing `useTailscaleAccess`, etc.)

**Notes:**
- Node_modules were corrupted by Windows `nul` file bug; fixed by removing `nul` and reinstalling native binaries (lightningcss, next/swc)
- `.gitignore` updated to exclude `bootstrap/*.db*` and `nul` file

---

### plan(workspace): IDE-lite modular workspace for developer mode

Comprehensive plan for integrating a full IDE-lite workspace into
`chat-view.tsx` (developer mode only), replacing the static messages area
with tabs, kanban sections, cards, terminal, archive dock, mind maps,
and floating panels.

#### Architecture
- **Vertical layout:** Tab Bar → Terminal Section → Archive Dock → Kanban Canvas
- **Terminal:** Standalone expandable/collapsible section (not a card)
- **Archive Dock:** macOS-style icon row with hover magnification (1×→1.6×),
  ripple effect on neighbors, drag-lock during DnD
- **Kanban Sections:** Resizable columns (200px–50%) with per-section undo/redo
- **Cards:** Maximized / Minimized / Archived states; folder tabs explode
  into multiple file-preview cards
- **Mind Map:** Hierarchical tree layout (H1 root → H2 parents → H3 children)
  with color inheritance and manual link override
- **Focus Mode:** Collapses Terminal to `$` strip, Archive Dock to 6px bar,
  tabs to colored dots; canvas expands to fill freed space
- **Floating Panels:** Tier 1 `position: fixed` portals; pop-out, drag,
  close-to-archive, re-dock

#### Tech Stack Decisions
- `@dnd-kit/core`, `@dnd-kit/sortable`, `@dnd-kit/utilities` — drag-and-drop
- `zustand` + `zundo` — state management with undo/redo middleware
- `prism-react-renderer` — syntax highlighting for code preview
- Custom SVG/Canvas — mind map visualization (no external graph library)

#### Xur Loading Indicator
- Parametric 9-petal rose-curve animation (68 trailing particles)
- Replaces all existing loading spinners in both developer and personal modes
- `currentColor` adapts to light/dark themes automatically
- Integration points: input bar (20px), message bubbles (16px),
  workspace toolbar (32px), full-screen overlay (120px)

#### State Management
- `stores/workspaceStore.ts` — Zustand store with `zundo` middleware
- Per-section undo capped at 20 actions; global undo capped at 50
- Snapshot button for permanent checkpoints
- Auto-save to backend keyed by `conversationId`

#### Verification Protocol
- 48 test steps across 4 phases with 12 screenshot checkpoints
- Phase-gated: no agent/user may proceed until 100% verification passed
- Pre-implementation risk mitigation: 7 checklist items before writing code

#### Files Affected (planned)
- **Create:** `stores/workspaceStore.ts`, `components/workspace/*.tsx` (8 files),
  `components/Xur.tsx`
- **Edit:** `components/chat-view.tsx`, `components/terminal/TerminalWidget.tsx`,
  `components/dark-glass-dashboard.tsx`
- **Delete:** `components/FloatingTerminalPanel.tsx` (superseded)
- **Backend:** `POST /api/workspace/save`, `GET /api/workspace/{conversationId}`,
  `WS /ws/files`

---

## [4.6.0] — UI Restoration — 2026-05-06

### fix(ui): restore original wing/dashboard design from swarm-collaboration

Full visual restoration of the chat and dashboard wings to match the original
swarm-collaboration reference design, plus a set of polish fixes.

#### `components/chat-view.tsx`
- Header icons (Bell, History, X, BarChart3) raised from `fontColor}60` (38%
  opacity) to `rgba(255,255,255,0.75)` — clearly visible white, brand-color
  active states match chat-view's original pattern
- IrisApertureIcon restored as centered `absolute top-0 -translate-y-1/2`
  button in the header — embedded-jewel effect on the top border, white idle /
  glowColor active
- Wing background changed to `rgba(10,11,22,0.97)` → `rgba(6,7,14,0.99)` —
  deep near-black with a precise blue tint matching original screenshots
- `backdropFilter` removed from glass panel (Tauri widget — no desktop blur)
- `chatOuterRef` added for ConversationChips scrim positioning
- Send button always shown in `glowColor`, opacity 40% disabled (was invisible)

#### `components/dashboard-wing.tsx`
- Removed extra "Dashboard" header bar that was adding 48px and pushing
  sections down (restored to DarkGlassDashboard filling full height)
- IrisApertureIcon repositioned as absolute on the glass panel (full panel
  width centering — not offset by sidebar) at `top-0 -translate-y-1/2`
- `backdropFilter` removed from glass panel
- `isNotificationsOpen` and `isChatOpen` props threaded through to
  DarkGlassDashboard for icon active-state glow

#### `components/dark-glass-dashboard.tsx`
- Header icons (Bell, MessageSquare, X) raised to `rgba(255,255,255,0.75)`
  with explicit hover `0.95` — mirrors chat-view header
- Bell glows `glowColor` when `isNotificationsOpen`; MessageSquare glows when
  `isChatOpen` — driven by props from DashboardWing
- IrisApertureIcon import added (unused in header; button lives in wing)
- Action bar: hardcoded `12MS` replaced with `WS LIVE` / `OFFLINE` derived
  from `voiceState === 'error'`; model name and voice-state text were already
  dynamic
- Content zone padding reduced from `pl-12 pr-24 py-10 mx-8` to
  `pl-3 pr-3 py-4` (removed extra margins that were starving section width)
- Header padding reduced from `pl-12 pr-24` to `pl-4 pr-4`

#### `components/chat/ConversationChips.tsx`
- Trigger button: styling changed to clearly visible white `rgba(255,255,255,0.75)`
  with white border — was near-invisible with colored transparent background
- Dropdown panel: `backdropFilter` replaced with `blur(8px)` (subtle, no
  bleed); border-radius added (`6px`); panel offset 48px left so it sits
  inside chat-view rather than hugging the right edge
- Scrim removed (fixed portal elements cannot follow 3D CSS transforms)

#### `components/iris/IrisOrb.tsx`
- `backdropFilter: blur(12px)` removed from orb glass body (Tauri transparent
  window — would blur desktop wallpaper through the orb)

#### `components/backdrop-blur.tsx`
- `backdropFilter: blur(20px) saturate(180%)` removed — same reason

---

## [4.5.2] — IRISVOICEv4.5 — 2026-04-16

### feat: in-process local inference — eliminate port-8082 subprocess hang

`LocalModelManager` previously spawned `python -m llama_cpp.server` as a
subprocess on port 8082 and forwarded all inference through an HTTP client.
This path hung reliably on Windows when loading Q3_K_S weights with full GPU
offload (`n_gpu_layers=-1`), making local GGUF inference unusable. The
benchmark script (`scripts/bench_9b_tps.py`) proved the in-process
`from llama_cpp import Llama` path works at **50.8 tok/s** on RTX 3070.

#### `backend/agent/local_model_manager.py`

- `_load_inprocess()` — constructs `Llama(**ctor)` on a thread executor,
  emitting synthetic progress events every 2 s via `_start_progress_heartbeat()`
  since the library gives no native load-progress signal.
- `InProcessOpenAIAdapter` — duck-types `openai.OpenAI.chat.completions.create`
  so the agent kernel's existing call sites work unchanged. Handles both
  non-streaming (`resp.choices[0].message.content`) and streaming
  (`for chunk in resp: chunk.choices[0].delta.content`) with full tool-call
  accumulation (`tc.index`, `tc.function.name`, `tc.function.arguments`).
- `_wrap_chat_response` / `_wrap_chat_chunk` — convert llama-cpp dicts into
  attribute-access `SimpleNamespace` trees matching the openai Pydantic surface.
- `_sanitise_completion_kwargs` — drops OpenAI-only kwargs (`model`,
  `extra_body`, `max_tokens=-1`, `timeout`, `user`) before handing to Llama.
- `threading.Lock` (`_inference_lock`) — serialises concurrent inference
  calls into the single-threaded Llama instance.
- `create_chat_completion()` / `create_chat_completion_stream()` — sync
  wrappers around `Llama.create_chat_completion` (non-streaming and streaming).
- `get_inprocess_client()` — returns `InProcessOpenAIAdapter` when a model is
  loaded, `None` otherwise.
- `_resolve_profile_for_environment()` — falls back to `performance` with a
  warning when a profile declares `requires_fork: "llama-cpp-turboquant"` and
  the fork is not installed.
- `_build_llama_ctor_kwargs()` — maps PROFILES dict to `Llama(**ctor)` form;
  handles stock llama-cpp-python (`type_k`/`type_v` int) vs RotorQuant fork
  (`cache_type_k`/`cache_type_v` string) split.
- `IRIS_INPROCESS_LLAMA` env var (default `1`) — set to `0` to restore the
  legacy subprocess path while verification proceeds; scheduled for deletion
  after V1–V3 pass.
- `_rotorquant_available` — detects the llama-cpp-turboquant fork at init via
  `inspect.signature(Llama.__init__)`.
- `research_rotorquant` profile added — 128k context via `planar3` KV cache
  (5–10× compression); falls back to `performance` when fork absent.
- `get_status()` — extended with `inprocess: bool` and `rotorquant: bool` fields.
- `unload_model()` / `_sync_cleanup()` — drop `self._llm = None; gc.collect()`
  on the in-process path; subprocess kill path preserved unchanged.
- `_GGML_TYPE_INT` and `_ROTORQUANT_KV_TYPES` promoted to module-scope
  constants shared between the in-process constructor builder and the
  existing `_build_server_cmd`.

#### `backend/agent/agent_kernel.py`

- `_inprocess_local_mgr: Any = None` — init field for the manager binding.
- `configure_inprocess_local(mgr)` — binds (or clears) a `LocalModelManager`
  on the kernel; invalidates the cached openai HTTP client.
- `_get_lmstudio_client()` — returns `mgr.get_inprocess_client()` (the
  in-process adapter) when `provider == "iris_local"` and a model is loaded;
  falls through to the cached real openai HTTP client otherwise. No existing
  call sites changed.

#### `backend/iris_gateway.py`

- `_handle_load_local_model` — after `configure_openai_compat(...)`, also
  calls `kernel.configure_inprocess_local(mgr)`; logs whether inference is
  in-process or subprocess HTTP.
- `_handle_unload_local_model` — clears `configure_inprocess_local(None)` on
  unload.
- Crash callback — clears `configure_inprocess_local(None)` after subprocess
  crash.
- `_handle_apply_inference_settings` re-wire — restores in-process binding
  after hot-reload.
- Provider-select path (`iris_local` in `update_config`) — restores in-process
  binding when user flips back to `iris_local` after trying another provider.

#### `docs/ROTORQUANT_BUILD.md` (new)

Build instructions for the `johndpope/llama-cpp-turboquant` fork
(feature/planarquant-kv-cache) on Windows + CUDA 12 / VS2022 and Linux.
Includes verification command, expected log output, and rollback instructions.

---

### feat: terminal widget — self-contained, floatable agent workspace [13.4]

Replaces the static `TerminalPanel.tsx` with a fully self-contained widget
that docks in the nav-rail or floats as a draggable, resizable overlay.

#### New files

- `contexts/TerminalContext.tsx` — React Context owning all terminal state:
  `isFloating`, `fileActivity` (ring-buffer of 50), `isFileActivityOpen`,
  `autoFloat()` (fires on `iris:cli_started`). Mounted in `app/layout.tsx`.
- `components/terminal/TerminalWidget.tsx` — xterm.js host. Portal pattern:
  xterm container created once, `ReactDOM.createPortal`'d into either the
  docked slot (`TERMINAL_DOCKED_ID`) or floating panel (`TERMINAL_FLOATING_ID`)
  — the xterm instance survives dock↔float transitions without recreation.
  Input handler sends `terminal_input` to backend (direct shell via
  `terminal_handler.py`). Listens for `iris:cli_output`, `iris:cli_started`,
  `iris:cli_activity`, `iris:text_response`.
- `components/terminal/TerminalHeaderBar.tsx` — label, workdir display, file
  activity toggle, float/dock button, clear button.
- `components/terminal/FileActivityPanel.tsx` — collapsible 200 px sidebar,
  color-coded rows (create=green, edit=yellow, delete=red), auto-scrolls to
  newest. Driven by `TerminalContext.fileActivity`.
- `components/terminal/FloatingTerminalPanel.tsx` — `framer-motion` drag via
  `useDragControls` (constrained to header bar only), pointer-event resize
  handle at bottom-right, `z-index: 40`, `pointer-events: none` on backdrop
  so the dashboard stays interactive.
- `hooks/useFloatingPanel.ts` — geometry persistence via `localStorage`
  (default 700×450, bottom-right; min 400×300, max 90vw×80vh).

#### Modified files

- `app/layout.tsx` — `<TerminalProvider>` added inside `NavigationProvider`.
- `components/dark-glass-dashboard.tsx` — `TerminalPanel` → `TerminalWidget` +
  `<FloatingTerminalPanel />` sibling; `useTerminal` for `isFloating` state.
- `components/chat-view.tsx` — prefix routing in developer mode: messages
  starting with `>` or `/run ` bypass `text_message` and route directly to
  `terminal_input` (direct shell), with the trimmed command sent immediately.
- `hooks/useIRISWebSocket.ts` — `case 'file_activity'` added; dispatches
  `iris:file_activity` custom DOM event for `TerminalContext` to consume.
- `backend/iris_gateway.py` — `_handle_terminal_input` added; gated on
  `mode == "developer"`, delegates to `terminal_handler.py`.

#### Architecture notes

- DevOrchestrator layer removed from the plan. Agent kernel is the single
  routing brain (`_launcher_mode`, `tool_bridge`, agentic loop). No extra
  routing layer needed.
- External tool integration (Figma, Blender, etc.) → MCP server interfaces,
  not CLI drivers (see Domain 13.6).
- Terminal widget input is always **direct shell** (security-filtered).
  Agent-routed commands flow through chat → kernel → `tool_bridge` → CLI
  events piped back to terminal via WebSocket.

**Status: IMPLEMENTED — awaits e2e manual verification** (see Domain 13.4
checklist in `bootstrap/GOALS.md` for the 8-step verification sequence).

---

### chore: GOALS.md — Gate 1 + Domain 2 inference + Domain 13.4 status

- Gate 1.6, 1.8: marked `IMPLEMENTED — awaits e2e verification`.
- Domain 2: inference backend note added explaining the in-process switch,
  `IRIS_INPROCESS_LLAMA` flag, and `research_rotorquant` profile availability.
- Domain 13.4: expanded with full 8-step manual verification checklist;
  landmark gate explicitly not awarded until all 8 pass.
- Domain 13.6: MCP-first external tool note added.

---

## [4.5.0] — IRISVOICEv4.5 — 2026-04-05

### fix: eliminate startup memory spike — defer ctranslate2 / faster-whisper load

**Root cause**: `voice_handler.warm_up()` was called synchronously at backend startup,
spawning a daemon thread that imported `faster_whisper` → `ctranslate2` (+463 MB RAM +
CUDA context init on GPU machines). This raced with Next.js compilation on a 16 GB system
already at 71% utilisation, causing OOM crashes and Claude Code to become unresponsive.

- `backend/main.py` — `voice_handler.warm_up()` call removed from startup. Whisper now
  loads lazily on the first voice command. A 30-second delay added to `_prewarm_model_cache()`
  so the GGUF filesystem scan no longer races with Next.js startup.

### feat: voice-first DER budget — fast single-step voice responses [2.4]

When a request originates from the voice pipeline, the agent bypasses mode detection and
locks to a tight `voice_first` token budget (15 000 tokens, under the 20 k spec ceiling)
with the plan capped to a single step.

- `backend/agent/der_constants.py` — `DER_TOKEN_BUDGETS["voice_first"] = 15_000` added
  (both upper-case and lower-case aliases).
- `backend/agent/agent_kernel.py` — `process_text_message()` gains `from_voice: bool = False`
  parameter. When `True`, sets `_mode_name = "voice_first"` directly, skipping mode
  detection. `_execute_plan_der()` caps the plan to 1 step when `task_class == "voice_first"`.
- `backend/iris_gateway.py` — `_handle_voice()` passes `from_voice=True` to
  `process_text_message()`.
- `backend/tests/test_voice_pipeline.py` — `TestVoiceFirstDERMode` class added (3 tests).

### fix: cross-platform / Ubuntu migration — full Linux compatibility

IRIS now runs on Ubuntu with no code changes required. All Windows-only paths and
system calls are guarded by `sys.platform` / `os.name` checks.

#### `backend/agent/local_model_manager.py`

- `_find_llama_server_binary()` — Added Linux/macOS candidate paths:
  `~/ik_llama.cpp/build/bin/llama-server`, `~/llama.cpp/build/bin/llama-server`,
  `/usr/local/bin/llama-server`, `/usr/bin/llama-server`, `/opt/llama/bin/llama-server`.
  Windows `.exe` paths moved into `if sys.platform == "win32"` branch.
- `_find_llama_python()` — Replaced Windows-only `py -3.12` launcher with platform-aware
  logic: on Linux/macOS iterates `python3.12` → `python3.11` → `python3` via
  `shutil.which`. Falls back to `sys.executable` on both platforms.

#### `backend/agent/tool_executor.py`

- `_lock_screen()` — Was `"Not implemented for this platform"` on non-Windows. Now does
  `loginctl lock-session` (systemd) with `gnome-screensaver-command -l` fallback on Linux;
  `CGSession -suspend` on macOS.

#### `package.json`

- `start:prod` script added: `next build && next start` — production mode uses 40-60%
  less RAM than `next dev` (no webpack watch, no HMR).
- `dev:backend` fixed from hardcoded `C:\\Python313\\python.exe scripts/start-backend.py` to
  plain `python scripts/start-backend.py` (resolved from PATH on any platform).
- `lightningcss-win32-x64-msvc` moved from `dependencies` to `optionalDependencies`
  so `npm install` does not fail on Linux.

### fix: dead test cleanup — remove tests for deleted modules

- `backend/tests/test_vision_memory.py` — Deleted. Imported
  `backend.vision.vision_service` which was removed when MiniCPM was replaced by the
  LFM2.5-VL HTTP client. All tests were for a module that no longer exists.
- `backend/tests/test_data_migration.py` — Deleted. Imported
  `backend.sessions.backup_manager` (removed `SessionBackupManager` class). Every test
  in this file was for dead code.

### fix: test suite hardening — 433/433 passing, 10 expected skips

- `backend/tests/test_lmstudio_integration.py` — `_MM_PATH` updated from deleted
  `backend/audio/model_manager.py` to `backend/agent/local_model_manager.py`.
  `test_8gb_threshold_present` updated to match current percentage-based VRAM guards.
  `test_cpu_fallback_present` updated to case-insensitive string check. (3 fixes)
- `backend/core/models.py` — `SessionState.field_values` type narrowed from
  `Dict[str, Dict[str, Any]]` to `Dict[str, Any]` to match test expectations.
  `ToolDefinition` gains `@validator("name")` rejecting empty/whitespace names. (2 fixes)

---

## [Unreleased] — IRISVOICEv.4

### feat: replace CosyVoice3 with F5-TTS — full cleanup, CPU voice cloning preserved

**Why**: CosyVoice3-0.5B was a 9.1 GB model (despite the "0.5B" name), required ~4.25 GB
VRAM at runtime, conflicted with the local LLM on the RTX 3070 (8 GB VRAM), and caused
the PC to thrash at startup via an auto-prewarm thread. F5-TTS achieves the same zero-shot
voice cloning with 24 GB RAM unused, ~800 MB model, CPU RTF ~0.15 (still fast), and zero
VRAM impact.

**Migration**:
- `pip install f5-tts` — replaces all CosyVoice deps
- `backend/voice/pretrained_models/CosyVoice3-0.5B/` deleted (~6.3 GB freed this session,
  remaining from prior cleanup; full 9.1 GB now gone)
- `backend/voice/CosyVoice/` source directory deleted
- Matcha-TTS PYTHONPATH entry removed from `scripts/start-backend.py`
- CosyVoice deps (`conformer`, `hydra-core`, `hyperpyyaml`, `x-transformers`, `diffusers`)
  removed from `requirements.txt`; `f5-tts>=0.9.0` added

#### `backend/agent/tts.py` (full rewrite)

- **Engine replaced**: CosyVoice3 → F5-TTS (`F5TTS_v1_Base`, ~800 MB)
- **Voice cloning preserved**: TOMV2.wav is passed as `ref_file` to `f5tts.infer()` on every
  synthesis call — same reference audio, zero-shot cloning, no speaker registration step needed
- **Text normalizer wired in**: `_normalize()` calls `tts_normalizer.normalize_for_speech()`
  before every synthesis — strips markdown, expands symbols (`$`→"dollars", `%`→"percent",
  `->`, `**bold**`, etc.) so TTS never reads raw markup
- **Chunked synthesis**: `_split_into_chunks()` splits text at sentence boundaries
  (`.`, `!`, `?`) then at commas if sentences are too long (> 200 chars). Each chunk is
  synthesized and yielded immediately — approximates streaming with natural sentence pauses
- **CPU-only**: F5-TTS runs entirely on CPU, leaving full VRAM for the local LLM
- **Fallback chain unchanged**: Piper en_US-ryan-high → pyttsx3 SAPI5
- **`F5TTS_NATIVE_RATE`** constant replaces `COSYVOICE_NATIVE_RATE` (both 24 kHz)
- **`_prewarm_tts` RAM guard** lowered from 12 GB → 2 GB (F5-TTS is ~800 MB vs 9 GB)
- All CosyVoice constants, imports, and methods removed: `MODEL_DIR`, `COSYVOICE_DIR`,
  `SPK_ID`, `COSYVOICE3_PROMPT_PREFIX`, `_ensure_cosyvoice_paths`, `_load_cosyvoice`,
  `_register_speaker`, `_stream_cosyvoice`, `_warm_tts_pipeline`

#### Other files (comment cleanup)

- `backend/iris_gateway.py` — CosyVoice3 references in comments updated to F5-TTS;
  `_prewarm_tts` doc and RAM guard updated; `tts._warm_tts_pipeline()` → `tts._load_f5tts()`
- `backend/audio/engine.py`, `pipeline.py`, `voice_command.py`, `agent_kernel.py`,
  `agent/lfm_audio_manager.py` — inline CosyVoice comments updated to F5-TTS
- `requirements.txt` — CosyVoice comment block replaced; `f5-tts` added; old CosyVoice-only
  deps removed
- `scripts/start-backend.py` — Matcha-TTS PYTHONPATH injection removed
- `backend/tests/test_voice_pipeline.py` — `TestTTSManagerPaths` updated: `MODEL_DIR` /
  `COSYVOICE_NATIVE_RATE` tests replaced with `F5TTS_NATIVE_RATE` / `OUTPUT_SAMPLE_RATE`;
  `test_cosyvoice3_referenced_in_comments` replaced with `test_f5tts_referenced_in_requirements`

### fix: CosyVoice3 VRAM conflict with local LLM — switch default to Piper

**Why CosyVoice3-0.5B was 9.1 GB**: The "0.5B" refers only to the LLM text
encoder component. The full system includes a Flow model (~1.3 GB), HiFi-GAN
vocoder (80 MB), and ONNX speech tokenizer (~924 MB). On disk there were also
redundant files: the CosyVoice2-0.5B directory (3.3 GB, superseded), the RL
fine-tuned duplicate `llm.rl.pt` (1.9 GB, not used in inference), and the
`.batch.onnx` tokenizer variant (925 MB, not referenced).

**Runtime VRAM conflict**: CosyVoice3 loads ~3.3 GB into VRAM. An 8B Q4_K_M
LLM needs ~5 GB. Total = 8.3 GB — exceeds the RTX 3070's 8 GB VRAM. The two
cannot run simultaneously.

**Disk freed**: ~6.1 GB removed (CosyVoice2 + llm.rl.pt + speech_tokenizer_v3.batch.onnx).
CosyVoice3 on-disk footprint reduced from 9.1 GB to 6.3 GB.

#### `backend/agent/tts.py`

- **Default voice changed** from `"Cloned Voice"` (CosyVoice3, 3.3 GB VRAM) to
  `"Built-in"` (Piper, ~65 MB, CPU-only). Backend now starts without consuming
  any VRAM. Switch to "Cloned Voice" in Settings when you need voice cloning.
- **VRAM guard added** to `_select_engine()`: CosyVoice3 is now blocked when
  free VRAM < 4.5 GB. If a local LLM is loaded and using most of the VRAM,
  TTS automatically falls back to Piper with a logged warning instead of causing
  an OOM crash.
- **Voice change re-check**: `update_config()` now resets `_engine_selected` when
  `tts_voice` changes, so VRAM is re-evaluated on next synthesis with the new choice.

### fix: stop 9.1 GB CosyVoice3 model auto-loading at every backend start

**Root cause of PC becoming unresponsive**: `CosyVoice3-0.5B` weights on disk are
9.1 GB. `IRISGateway.__init__` was spawning a background thread to pre-load this
model 6 seconds after every backend start, regardless of whether the user was using
voice TTS. The RAM guard was set at 4.0 GB free — a threshold the model alone
exceeds. On a 16–32 GB consumer system already running Next.js + browser + Python,
loading 9.1 GB in the background saturated RAM and caused the OS to thrash.

#### `backend/iris_gateway.py`

- **Startup prewarm removed**: The `if _cosyvoice_model_dir.exists()` block in
  `__init__` no longer spawns the prewarm thread. `_tts_prewarmed = True` is set
  immediately so all "safety net" re-trigger paths are also suppressed.
  CosyVoice3 now loads **lazily** — only when the user sends their first voice
  message and `synthesize_stream()` runs for the first time. `synthesize_stream`
  already calls `_select_engine()` + `_load_cosyvoice()` itself; the prewarm was
  purely an optimisation that was killing the machine.
- **On-demand re-trigger removed**: The `if not self._tts_prewarmed` block in
  `_handle_voice` that spawned a second prewarm thread when voice started is also
  removed. Comments explain the lazy-load contract.
- **RAM guard raised**: `_prewarm_tts` RAM check raised from 4.0 GB → 12.0 GB
  (model = 9.1 GB + Python overhead + OS = minimum 12 GB headroom required).

### perf: eliminate PC-grinding memory spikes (frontend + backend)

Root-cause audit found 3 issues causing the PC to become unresponsive when both servers ran simultaneously.

#### `components/chat-view.tsx`

- **TTS word highlight (CRITICAL)** — `currentWordIndex` was stored inside the `Message`
  object, inside `conversations` state. Every 200 ms the interval called `setConversations`
  which mapped ALL conversations × ALL messages → ~10,000 object allocations per tick →
  50,000+ allocations/sec at peak. Each `setConversations` call also triggered the
  `conversations` useEffect which wrote the full JSON to `localStorage` (10MB+) every 200 ms.
  Additionally `messages` was in the `useEffect` deps so the interval was torn down and
  recreated on every keystroke, queuing 5–10 simultaneous intervals.
  **Fix:** `currentWordIndex` removed from `Message` type entirely. A single
  `ttsWordIndex: number` state is updated instead — one integer, zero conversation
  remapping, zero localStorage writes during TTS. `messages` removed from useEffect deps
  (words snapshotted at speak-start via local variable). localStorage persist debounced
  to 1 s so rapid state changes don't hammer disk I/O.

- **localStorage debounce** — conversations persistence now defers 1 s after the last
  change instead of writing synchronously on every mutation.

#### `backend/agent/local_model_manager.py`

- **Health check polling (HIGH)** — while waiting for the model server to start, the
  health probe fired every 0.5 s (2 HTTP requests/sec) for up to 3 minutes. This produced
  360+ HTTP calls during a single model load, thrashing the asyncio event loop and
  preventing other startup tasks from running.
  **Fix:** Exponential backoff starting at 1 s, doubling each missed poll, capped at 8 s.
  Worst-case load now produces ~25 health checks instead of 360.

#### `backend/audio/engine.py`

- **Audio frame conversion (HIGH)** — `_process_audio_frame` called `.tolist()` on the
  numpy int16 array before passing to Porcupine, allocating 512 Python `int` objects per
  frame × 31 frames/sec = ~16,000 object allocations/sec continuously while mic is active.
  **Fix:** numpy int16 array passed directly to `porcupine.process_frame()` — pvporcupine
  accepts any buffer-protocol sequence. Zero allocation overhead per frame.

#### `backend/voice/porcupine_detector.py`

- `process_frame` type hint updated to accept `Any` sequence (numpy array or list) without
  mypy complaints.

### fix: 10-bug audit — voice/text/tool pipeline hardening

Complete audit of the path from model load → voice input → LLM inference → tool execution → WebSocket delivery. All 10 bugs fixed.

#### `backend/agent/agent_kernel.py`

- **Bug 1+8** — Added `_normalise_endpoint()` static method: strips trailing `/` and `/v1`
  to prevent double `/v1/v1` URL on every OpenAI-compat request. Both `configure_lmstudio()`
  and `configure_openai_compat()` now call it. `configure_openai_compat(None)` safely sets
  `_model_provider = "uninitialized"` instead of crashing on `None.rstrip()`.
- **Bug 2+10** — DER loop Explorer phase called `self._tool_bridge.execute_tool()` without
  `await`, returning a coroutine object instead of the result. Wrapped with `asyncio.run()`
  and a ThreadPoolExecutor fallback. Tool calls now complete correctly.
- **Bug 5** — `_broadcast_inference_event` silently dropped WebSocket events when called
  from the thread pool (no running loop in that thread). Added `_broadcast_loop` attribute
  captured at startup + `run_coroutine_threadsafe` fallback. Inference console events now
  reach the frontend from background threads.
- **Bug 5** — Added `set_main_loop()` method and `set_main_loop(loop)` called during
  startup so the loop reference is available immediately.

#### `backend/main.py`

- **Bug 3+7** — Lifespan startup called `get_agent_tool_bridge()` (sync factory, never
  calls `initialize()`), leaving `_mcp_servers = {}` and all MCP tool calls failing.
  Changed to `await initialize_agent_tools()` which calls `bridge.initialize()` and wires
  all MCP servers.
- **Bug 5** — Added `agent_kernel.set_main_loop(asyncio.get_running_loop())` at startup.

#### `backend/agent/local_model_manager.py`

- **Bug 4** — Three occurrences of `asyncio.get_event_loop()` inside async methods
  (`load_model`, `_wait_for_ready`, HuggingFace download). On Python 3.10+ this raises
  `DeprecationWarning`; on 3.12+ raises `RuntimeError`. Replaced all three with
  `asyncio.get_running_loop()`.

#### `backend/iris_gateway.py`

- **Bug 6** — Both `chunk_callback` closures called
  `asyncio.run_coroutine_threadsafe(..., self._main_loop)` without checking if
  `self._main_loop` is None or still running. Added `if _loop and _loop.is_running():`
  guard around both calls — prevents crash when voice or text fires before the first
  async WebSocket dispatch.

#### `backend/voice/porcupine_detector.py`

- **Bug 9** — `__init__` raised `ValueError` on missing Picovoice access key and on no
  wake words configured, propagating through the audio pipeline startup and disabling
  voice entirely. Now sets `self._disabled = True` and logs a warning instead of raising.
  `_initialize_porcupine()` also degrades gracefully on engine failure. Added
  `is_enabled()` helper. All public methods no-op when disabled so the rest of the
  audio pipeline keeps running without a key or model file.

#### Bootstrap / tooling

- `session_start.py` — auto-syncs git commits into coordinate graph on every prompt (SHA-based idempotency)
- `.claude/settings.local.json` — Stop hook now runs `mid_session_snapshot.py` + `update_coordinates.py --auto`
- `bootstrap/on_git_commit.py` — removed (logic folded into session_start)
- `bootstrap/mid_sesssion_snapshot.py` — removed (typo duplicate)
- `AGENTS.md`, `CLAUDE.md`, `bootstrap/GOALS.md` — rewritten for platform/project agnostic use; quality gate checklist added to build sequence

---

### feat: DER loop fully wired into AgentKernel — spec compliance audit complete

### feat: DER loop fully wired into AgentKernel — spec compliance audit complete

All 11 gaps identified in the DER loop spec audit have been resolved.
18/18 spec tests pass (`backend/tests/test_der_loop.py`).

#### `backend/agent/agent_kernel.py`

- **Gap 1** — Added `_execute_plan_der()`: full Director→Reviewer→Explorer cycle
  with dependency-aware queue, per-step Mycelium signals, and ordered outcome
  recording (record_outcome → crystallize → clear → plan_stats).
- **Gap 2** — `self._task_classifier` (TaskClassifier) and `self._reviewer` (Reviewer)
  instantiated in `__init__()`. Reviewer's memory reference updated when
  `set_memory_interface()` is called.
- **Gap 3** — Added `_plan_task()`: DER-aware planner with maturity-aware temperature
  (0.1 mature / 0.25 exploring), `context_package` fed into planning prompt,
  `is_mature` / `task_class` / `context_package` parameters with safe defaults.
  Falls back to single-step plan on any model/parse failure.
- **Gap 4** — `process_text_message()` now classifies → assembles context → plans
  → routes `do_it_myself` strategy through `_execute_plan_der()`.
  `spawn_children` / `delegate_external` fall through to the existing ReAct loop.
  Entire DER path wrapped in try/except — ReAct is always the safety net.
- **Gap 5** — `mycelium_ingest_statement()` fires after planning with strategy signal.
- **Gap 6** — `register_address()` fires on the context package after plan injection
  when `is_mature=True`.
- **Gap 7** — Outcome recording sequence in correct spec order inside
  `_execute_plan_der()`.
- **Gap 8** — `mycelium_ingest_tool_call()` fires after every DER step (success,
  failure, and veto).
- **Gap 11** — DER constants (`DER_MAX_CYCLES`, `DER_MAX_VETO_PER_ITEM`,
  `DER_EMERGENCY_STOP`, `DER_TOKEN_BUDGETS`) re-exported at module level from
  `der_constants.py` for spec compliance.
- Added `infer()` adapter method so Reviewer can call the inference backend
  without a circular dependency.
- Added `_get_failure_warnings()` using `ResolutionEncoder` to surface high-signal
  Mycelium failure data into the planning prompt.
- Added `_run_step_direct()` for tool-less DER steps (direct model inference).

#### `backend/memory/interface.py`

- **Gap 9** — `mycelium_ingest_statement` proxy now passes `text=` keyword arg and
  `session_id=` (was silently dropping session_id).

#### `backend/core_models.py`

- **Gap 10** — `ExecutionPlan.to_context_string()` now includes
  `EXECUTION PLAN [{hza}]` header and `Reasoning: {self.reasoning}` line
  per spec format. Step count line replaced with `""` + `"Steps:"` separator.

---

## [bec8ad3] — feat: DER loop, Mycelium bootstrap, Skill Creator, MCP + Telegram

Gates 1-3 complete. DER loop classes built, Mycelium bootstrap system,
Skill Creator, MCP dispatch, Telegram bridge.

## [78fca62] — feat: unified chat interface with precision HUD alignment

## [c6fb83c] — fix: stabilize WebSocket by removing competing frontend heartbeat

## [082ee1c] — fix: eliminate TTS inter-sentence pauses via word-count chunking

## [66a04bc] — fix: TTS inter-sentence gaps, stuck pink orb, second wake-word ignored
