# IRIS Voice

> A voice-controlled desktop assistant for Windows.

IRIS Voice is a voice-controlled desktop assistant for Windows. You can speak or type a request. IRIS can answer, use tools, work with local files and show what it remembers.

The app uses a Next.js and React frontend, a Python FastAPI backend and a Tauri desktop shell. It supports local GGUF models and OpenAI-compatible remote providers.

IRIS is under active development. This document describes the current code and measured results. It does not claim production readiness or a whole-suite test pass rate.

## TABLE OF CONTENTS

- [1. OVERVIEW](#1--overview)
- [2. TECHNICAL IDEAS](#2--technical-ideas)
- [3. CORE FEATURES](#3--core-features)
- [4. QUICK START](#4--quick-start)
- [5. MEASURED RESULTS](#5--measured-results)
- [6. MEMORY AND ENCRYPTION](#6--memory-and-encryption)
- [7. VERIFICATION](#7--verification)
- [8. PROJECT LAYOUT](#8--project-layout)
- [9. DOCUMENTATION MAP](#9--documentation-map)
- [10. DEVELOPMENT RULES](#10--development-rules)
- [11. LICENSE](#11--license)

---

## 1.  OVERVIEW

- **Voice conversation.** Violawake listens for "Hey Iris". Phonon-2 streams speech-to-text on the CPU. faster-whisper provides a final-transcript fallback. Pocket-TTS speaks the reply.
- **Agent work.** A planner splits a task into steps. The agent calls file, shell, browser, desktop and MCP tools, checks the results and replies.
- **Local memory.** An encrypted SQLCipher store holds conversations, events, claims, artifacts and decision records. The Memory surface lets you inspect and correct that data.
- **Model choice.** You can select a local model or an OpenAI-compatible provider. The current shared local model server defaults to port 8082.
- **Desktop and web UI.** The same backend serves the Tauri widget and the Next.js web interface.

---

## 2.  TECHNICAL IDEAS

These terms have specific meanings in IRIS. The linked documents give the full design and the code references.

| Term | Plain meaning | Technical meaning |
|---|---|---|
| Caducean state | IRIS tracks the phase of work instead of counting steps. | The `x, y, xi, u` state influences execution and memory behavior. |
| Winding numbers | Different work lanes can move at different cycle speeds. | Integer pairs `(l, m)` set the effective cycle speed. |
| EML | A session signal summarizes the current memory and attention state. | Session accumulators provide the value without a hot-path database query. |
| Homeostasis | Control parameters return toward a stable baseline. | Timed relaxation prevents repeated updates from pushing parameters to a limit. |
| Anti-phase scheduling | Work starts at different times to reduce bursts. | Phase separation spreads inference jobs without a central rate counter. |
| Context offload gates | Large blocks can leave the model window and return later. | A gate stores a reference and restores the exact content when requested. |
| DER-DAG | A plan becomes a graph of bounded work units. | Each node carries an execution result and a compressed memory record. |
| Oracle | A local model chooses among supplied answers. | d1 returns a typed decision distribution. It acts only after the owner enables it and its measured bar passes. |

Read [Caducean architecture](./docs/architecture/CADUCEAN_ARCHITECTURE.md), [DER-DAG](./docs/architecture/DER_DAG.md) and [Oracle architecture](./docs/architecture/oracle.md) for the details.

---

## 3.  CORE FEATURES

This section is the slide deck. Each slide has a rendered SVG visual, a use case, why it matters, the technical path and how it connects. The SVGs are static assets, so GitHub can show them without a JavaScript player.

The path through the system: voice or text enters a turn, routing chooses a direct answer or a DER plan, DER runs nodes with tools such as the browser and Workbench, CLM bounds each model window, memory supplies context and records outcomes, the Oracle narrows allowed choices, and the reply is shown and spoken.

![System overview: a request enters a turn, routes to a direct reply or a DER plan, uses tools, passes through CLM and memory, and returns a display reply and a spoken line.](./docs/assets/slides/00-overview.svg)

### Slide 1 - Voice and conversation

**Use case.** Ask a question or give a coding task by voice. You see live words and the full reply, and you hear a short answer.

**Why it matters.** This gives hands-free use and keeps code and long detail on screen. Local wake and speech-to-text also keep the audio path on your machine.

![Slide 1: the wake word opens listening, Phonon-2 streams speech to text, the agent answers, and Pocket-TTS speaks a shorter line.](./docs/assets/slides/01-voice.svg)

Violawake detects the wake phrase on the CPU. Phonon-2 sends interim transcripts while you speak and a final transcript when you stop. The agent forms a reply, then Pocket-TTS speaks the selected text. A display reply and its spoken line can differ, so internal tool details stay out of speech.

The [audio pipeline document](./docs/architecture/audio-pipeline.md) covers voice activity detection, interruption, streaming, word highlighting and latency measurements.

**How it connects.** The final transcript enters the same turn entry as typed text. That turn decides direct or DER. The reply path then returns a full display value and a short spoken value.

### Slide 2 - Memory

**Use case.** Ask about a decision from an earlier thread, or let a new task use related research without repeating it.

**Why it matters.** Continuity makes IRIS useful across sessions. Because the Memory surface is visible and correctable, you can challenge a wrong fact instead of living with it.

![Slide 2: a turn recalls relevant memory before planning, executes, stores its outcome, and exposes the record through the Memory surface. Corrections change later recall.](./docs/assets/slides/02-memory.svg)

Memory keeps a durable record of conversations, tool outcomes, claims, artifacts and decisions. The model does not read the whole store. Recall selects relevant chunks and references for the current turn.

The store has several roles:

- Working context holds the blocks selected for the current model call.
- Episodic memory records what happened in earlier turns and tasks.
- Semantic memory holds distilled claims and their supporting evidence.
- `memory_chain` records ordered transitions and references, not nested copies of payloads.
- The Memory surface lets you inspect threads, claims, uses and Oracle decisions. Corrections become user evidence.

Application memory and development-agent memory use separate stores and recall paths. See the [Memory interface design](./docs/Design/Memory-Cortex/MEMORY-INTERFACE.md) and [memory setup](./docs/architecture/MEMORY_SETUP.md).

**How it connects.** Recall happens before planning. Direct and DER outcomes fragment back into the store after execution. Corrections change future recall, and CLM uses the same record for results it sets aside.

### Slide 3 - Context Lifecycle Management

**Use case.** A tool reads a large document. Its short conclusion stays in the prompt, and the full text returns only when a later step asks for that reference.

**Why it matters.** Without CLM, a long task stops at the window limit or loses evidence. CLM keeps the exact original data recoverable while the model continues.

![Slide 3: CLM measures the context view, checks an offload gate, replaces a completed result with a reference, and restores the exact bytes when a later step needs them.](./docs/assets/slides/03-clm.svg)

CLM controls what the model sees when its context window fills. Think of the window as a desk. CLM moves a completed paper into a filing cabinet and leaves its reference on the desk. The model can request the original paper later.

A context view holds blocks and references. Near the model window limit, an offload gate can move a complete unit into the record and leave a short placeholder. `recall_memory` can restore the original bytes by reference. A shared gauge estimates use against each model's own window. Any blind router drop is counted as an alarm.

CLM also records `OFFLOADED`, `RESTRETCHED` and `PREMATURE_EVICTION` events. These events show what the system set aside and whether it brought the content back too soon.

The CLM specification is not complete. Read the [CLM status and architecture](./docs/architecture/CLM.md) before you rely on a gate or a completion claim.

**How it connects.** Every model call, direct or DER, reads through a bounded window. A result set aside by CLM can return through `recall_memory`. The Workbench uses `wb:` references for values that stay in its worker.

### Slide 4 - Workbench

**Use case.** Read twenty CSV files, compute totals and return one checked summary instead of sending every row through the model.

**Why it matters.** This cuts repeated model calls and context growth. A concrete check also gives the step outside evidence, while worker limits keep the resource cost bounded.

![Slide 4: a planner brief seeds a persistent Python worker. The tool model writes code, the worker runs the check, and a failed check returns a bounded repair path.](./docs/assets/slides/04-workbench.svg)

The Workbench gives an eligible DER step a persistent Python worker for its conversation. Values stay in the worker namespace. The model receives bounded digests and `wb:` references instead of every full tool result. This reduces repeated context growth during file analysis, data processing and command runs.

The planner declares the expected outputs and a check for the step. The tool model writes and runs Python. The worker evaluates the check without another model call. After two real failed checks, one Brain call supplies a repair outline. The tool model remains responsible for the final execution.

File-changing steps stay on the normal tool-menu path. Worker count, memory, execution time, callbacks and retained output have explicit limits. A failed or unavailable Workbench can fall back to that menu path. See [Workbench architecture](./docs/architecture/WORKBENCH.md).

**How it connects.** The Workbench runs inside a DER node through `run_python`. Its digest and check result become step evidence. Browser observe callbacks use the same tool dispatch, so permissions and claims still apply.

### Slide 5 - In-app browser

**Use case.** Open a product list, compare items, fill a form or log in. If a CAPTCHA appears, you use the same live page and then resume IRIS.

**Why it matters.** Many tasks need the live site, not a search snippet. The isolated page, guarded proxy and visible pause control keep the agent useful without giving web content access to the app.

![Slide 5: IRIS opens a live page, observes its elements, acts, reads the result and shows the same page in a sandboxed panel. The user can pause IRIS, take control and resume.](./docs/assets/slides/05-browser.svg)

IRIS can use a real web page, not only a text search result. `browser_open` loads a URL. `browser_observe` lists numbered elements and page text. `browser_act` clicks, types, selects, scrolls or presses keys. `browser_read` returns the page text and links. `browser_explore` reads related pages from one open page.

The same session appears in the app's browser panel. It shows the agent's page as a live view or a replay of the exact captured bytes. A typed URL uses the guarded proxy. The content frame is sandboxed without `allow-same-origin`, so page content cannot read app resources. The surface checks the network address and a separate surface token that is not the memory encryption key.

You can watch, press **Pause IRIS**, use the page yourself, then press **Resume IRIS**. A CAPTCHA hand-over uses the same live page. Click safety can ask before a risky action. The agent does not retry an element that you or the gate refused.

A plan step can use the browser through normal tool dispatch. A briefed multi-page browser step can also use Workbench callbacks for `browser_observe`, while the interactive action stays in the normal node path. A crawl can escalate to the browser, settle the page, then return to crawl.

**How it connects.** A DER node calls the browser tools. Page text returns as evidence, and the capture feeds the panel. Crawl can enter the browser and return with settled DOM. The Workbench can compute over observed browser data in a briefed multi-page step.

### Slide 6 - DER execution and Caducean control

**Use case.** Update three related files, run the affected tests and report which check failed. Steps can depend on one another, and a node can call several tools.

**Why it matters.** A plan makes long work visible and recoverable. Each node records an outcome, so a failure can be handled and a success can support the final answer with evidence.

![Slide 6: the planner fills a Director queue, a node runs a bounded tool loop, and finalize verifies, records and fragments each outcome. Recovery or a continuation returns to the queue.](./docs/assets/slides/06-der.svg)

The planner writes goal-oriented steps and dependencies. DER executes ready nodes, verifies their results and records compressed node records. Side work such as ledger writes and physics updates uses ordered lanes when the reply does not need to wait for it.

The Caducean controller describes the current phase of work. It can influence expansion, compression, memory decay and recall behavior. The phase scheduler does not read the live cognitive state. This boundary keeps scheduling separate from cognition. See [DER-DAG](./docs/architecture/DER_DAG.md) and the [concurrency model](./docs/architecture/CADUCEAN_CONCURRENCY_MODEL.md).

**How it connects.** Routing chooses DER only for tool-backed work. Each ready node draws memory context and a model window. Finalize records the outcome and decides whether the turn continues.

### Slide 7 - Oracle and model routing

**Use case.** A step could read a file or run a test. The Oracle narrows the choice to the right tool class, and the tool model picks the exact tool and writes its arguments.

**Why it matters.** A narrow menu reduces wrong turns without letting a small model take over. Shadow rows and the four-key gate stop it from acting before its evidence is good.

![Slide 7: d1 scores a supplied menu. A class margin or top-k shortlist narrows the options, while a four-key gate decides whether the Oracle may act. The tool model still makes the exact pick.](./docs/assets/slides/07-oracle.svg)

The Oracle sorts and picks among answers supplied by the caller. It does not predict future outcomes or write prose. The current d1 backend borrows the shared model server on port 8082 and uses the native Decision Index API with zero generated text tokens.

Each consumer starts in shadow mode. Its answer can replace the incumbent only when the owner enables it, its scoped evidence passes the measured bar, a fitted threshold exists for the active engine and the configuration is current. A failure returns control to the existing rule or model path.

The [Oracle document](./docs/architecture/oracle.md) names the current consumers, evidence cohorts and measured status. The [model-routing document](./docs/architecture/model-routing.md) explains Brain, tool, local and remote roles.

**How it connects.** The Oracle sits before a bounded decision. It can narrow the tool menu or turn route, but the model or rule still executes. Its rows join the same memory ledger used for evidence.

### Slide 8 - Reply and visibility

**Use case.** Ask for a code change. The chat shows the full explanation or diff, and the voice gives the result and the next check.

**Why it matters.** The two channels serve different needs. Full text preserves detail, speech stays short, and the guard stops a success claim when no tool did the work.

![Slide 8: one reply exit guards labels and claims, sends full text to chat and a short line to TTS, ends the turn and persists the assistant message to its own conversation.](./docs/assets/slides/08-reply.svg)

`_process_structured_response` applies the speak/show contract. `_finalize_response` strips copied labels, removes context marks and checks a claimed memory deletion against a real delete event. The gateway persists the assistant message to the turn's own conversation, and `turn.end` carries the final text and spoken line.

**How it connects.** This closes the loop. Step results become one display reply and one spoken line. The persisted turn then becomes memory for the next request.

---

## 4.  QUICK START

### Prerequisites

- Windows 10 or 11
- Python 3.10 or later
- A current Node.js LTS release and npm
- Git
- A microphone and speakers for voice use
- A local GGUF model directory, or an OpenAI-compatible provider

Native C++ builds also need Visual Studio 2022 Build Tools and CMake. GPU model serving can use a compatible CUDA toolkit.

### 1. Clone and install

Run these commands from PowerShell:

```powershell
git clone <repository-url>
cd IRISVOICE
python -m venv .venv
& .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm install
Copy-Item .env.example .env
```

Set `IRIS_MODELS_DIR` in `.env` to the directory that contains your GGUF models:

```env
IRIS_MODELS_DIR=D:\path\to\your\models
```

Configure a remote provider in Settings if you do not use a local model.

### 2. Build optional native components

The Python fallbacks remain available when a native build is absent.

```powershell
# C++ memory and Caducean core
& scripts/build/build_cpp_core.ps1

# llama-server for local model serving and compatible MTP models
& scripts/build/build_llama_server.ps1

# Native low-latency audio playback
& scripts/build/build_native.ps1
```

### 3. Start IRIS

Start the backend in one terminal:

```powershell
python scripts/start-backend.py
```

Start the production frontend in a second terminal:

```powershell
npm run start:prod
```

Use these alternatives during development:

```powershell
# Frontend with hot reload
npm run dev

# Tauri desktop development build
npm run dev:tauri

# Backend and frontend together
npm run start:all

# Check microphones, speakers and related devices
python scripts/check_devices.py
```

Open the web interface at `http://127.0.0.1:3000`. The backend listens at `http://127.0.0.1:8090`, and its OpenAPI page is at `http://127.0.0.1:8090/docs`.

### Default local ports

| Service | Port |
|---|---:|
| Next.js frontend | 3000 |
| FastAPI backend and WebSockets | 8090 |
| Shared local model server for vision and Oracle | 8082 |
| Phonon-2 streaming speech recognition | 8766 |

Environment variables can override these defaults. `IRIS_BRAIN_PORT=18182` belongs to a separate legacy Brain configuration. It is not the shared vision and Oracle endpoint.

---

## 5.  MEASURED RESULTS

These measurements belong to the stated runs. They are not guarantees for another model, machine or workload.

| Area | Measured result |
|---|---|
| Phonon-2 first interim transcript | 0.62 s from speech start |
| Phonon-2 interim updates | About 2 updates per second |
| Phonon-2 final transcript | About 0.8 s after speech ends |
| Voice pipeline on the Phonon-2 path | About 750 MB RAM and 0 VRAM |
| Violawake wake-word model | About 50 MB RAM and 0 VRAM |
| Oracle decision latency, d1 run on 2026-10-08 | p50 139 ms and p90 320 ms |
| Coding tasks c10, c02 and c05 on 2026-10-08 | 8 to 19 s, 3 of 3 passed |
| Coding tasks c08, c10 and c12 on 2026-11-23 | 17 to 35 s warm, all passed |
| Cross-thread memory question x06 on 2026-11-23 | 12.2 s, 2 of 2 passed |
| Context pill against the model token count | Within 4 percent |
| C++ Caducean decision microbenchmark | 87 ns against about 50 microseconds in Python, about 570 times faster |

The C++ `iris_core.dll` also uses a single-writer database path, RE2 regular expressions and a pre-keyed read pool. Python fallbacks remain available.

See [audio architecture](./docs/architecture/audio-pipeline.md), [Oracle architecture](./docs/architecture/oracle.md) and the [current work order](./docs/audits/2026-09-29/PROGRESS.md) for measurement conditions and current limits.

---

## 6.  MEMORY AND ENCRYPTION

IRIS separates application memory from the memory used by coding agents. Application data belongs to the IRIS store. Build history belongs to the development tools.

The application store uses SQLCipher encryption at rest. In the current development setup, `data/memory_config.json` selects `key_source=keychain`. A passphrase-derived AES key is held in the Windows keychain.

Dilithium is the intended release path for the identity key. The current keychain configuration does not derive its AES key from Dilithium. Do not describe the current setup as post-quantum encryption.

OAuth credentials and GitHub tokens use the OS keyring. Do not write credentials to the repository, logs or documentation.

---

## 7.  VERIFICATION

Use the project virtual environment for Python tests:

```powershell
& ".venv\Scripts\python.exe" -m pytest backend/tests/contract -q
```

Run a file or a small directory set when you diagnose a failure. A full contract-tree run can still stop on an embedding-model load and a live sidecar thread. Do not use that known condition to report a suite pass rate.

Other checks:

```powershell
# Frontend and backend JavaScript tests through the root Jest projects
npx jest

# TypeScript check
npx tsc --noEmit

# Voice-to-chat browser tests
npx playwright test tests/e2e/test_voice_to_chat.spec.ts --config=tests/playwright.e2e.config.ts

# Rust desktop checks
cargo test --manifest-path src-tauri/Cargo.toml
```

On 2026-12-05, the contract-cleanup set passed **380 tests across 37 targeted files**. One third-party deprecation warning remained. This was a targeted result, not a full-suite result.

The project uses unit, contract and behavioral tests. A contract change needs a reason tied to the current specification. Do not weaken an assertion or its input to make a failure disappear.

Read the [testing strategy](./docs/guides/TESTING_STRATEGY.md) and [validation checklist](./docs/verification/BACKEND_VALIDATION_CHECKLIST.md) before a release check.

---

## 8.  PROJECT LAYOUT

```text
IRISVOICE/
├── app/                    Next.js routes and layouts
├── components/             React interface components
├── contexts/               React providers
├── hooks/                  WebSocket, audio and interface hooks
├── lib/                    Shared TypeScript code
├── backend/
│   ├── agent/              Planning, execution, models and tools
│   ├── audio/              Voice input and output
│   ├── memory/             Application memory and recall
│   ├── tests/              Unit, contract and behavioral tests
│   ├── iris_gateway.py     WebSocket message router
│   └── main.py             FastAPI application
├── src-tauri/              Rust desktop shell and C++ core
├── tests/                  Jest and Playwright configuration and tests
├── evals/                  Measured task suites and results
├── scripts/                Startup, build and verification scripts
├── docs/                   Architecture, guides, APIs and reports
├── requirements.txt        Python dependencies
└── package.json            Frontend and desktop commands
```

New kernel work belongs under `backend/agent/kernel/`. `backend/agent/agent_kernel.py` is a compatibility facade. See [kernel decomposition](./docs/architecture/KERNEL_DECOMPOSITION.md).

---

## 9.  DOCUMENTATION MAP

- [Current work order and standards](./docs/audits/2026-09-29/PROGRESS.md)
- [Caducean architecture](./docs/architecture/CADUCEAN_ARCHITECTURE.md)
- [Caducean concurrency model](./docs/architecture/CADUCEAN_CONCURRENCY_MODEL.md), including phase scheduling in section 9
- [Caducean technical overview](./docs/architecture/CADUCEAN_TECHNICAL_OVERVIEW.md)
- [DER-DAG execution](./docs/architecture/DER_DAG.md)
- [Context Lifecycle](./docs/architecture/CLM.md)
- [Workbench](./docs/architecture/WORKBENCH.md)
- [Oracle](./docs/architecture/oracle.md)
- [Model routing](./docs/architecture/model-routing.md)
- [Memory setup](./docs/architecture/MEMORY_SETUP.md)
- [API configuration](./docs/api/configuration.md)
- [WebSocket messages](./docs/api/websocket-messages.md)
- [Live testing checklist](./docs/guides/LIVE_TESTING_CHECKLIST.md)

---

## 10.  DEVELOPMENT RULES

- Route model calls through `InferenceRouter.generate`.
- Resolve the application store through `resolve_memory_store_path` and its approved write path.
- Keep heavy model loads out of module import and reply hot paths.
- Use ordered durability lanes for side-lane writes.
- Run the smallest meaningful test first, then the affected contract set.
- Record measured conditions with every benchmark.
- Do not commit credentials, local databases or private configuration.

---

## 11.  LICENSE

No standalone `LICENSE` file is present in this checkout. Ask the repository owner before redistribution.
