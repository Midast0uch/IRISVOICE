# Fresh-install IRIS build (no owner data) - plan (2026-12-02)

Owner: "a Tauri build version that doesn't have all my tailored preferences ... someone can download, install and test
things out themselves fresh".

DONE = an installer that, on a clean Windows user profile, installs IRIS, starts it, asks the new user for their own
passphrase and model choice, and shows empty memory, conversations and connections - with the owner's install untouched.
NOT THIS = changing the owner's dev setup or stores; shipping the owner's models, data, keyring entries or .env.

## Measured facts (2026-12-02)

- `iris-widget.exe` (`npx tauri build --no-bundle`, script `docs/plans/2026-12-02-pending/tauri_build.sh`) is ONLY the
  UI. It needs a real `.next` (Turbopack cannot resolve externals through the `.next` junction to D:).
- The backend is a Python FastAPI app on 127.0.0.1:8090 run from the repo. `src-tauri/src/main.rs` never starts a
  sidecar (`sidecar_child` is never set). `src-tauri/binaries/iris-backend-x86_64-pc-windows-msvc.exe` is from May
  2026 and stale.
- `iris-backend.spec` (PyInstaller) exists but: (a) its hidden-import list is from May (no phonon/sherpa/llama
  server/Oracle d1/MCP), (b) ONE-FILE mode unpacks to a temp folder on every start, (c) the backend finds `data/`
  relative to its own code - in one-file mode that is the temp folder, so nothing would persist.
- Paths: >= 85 path constructions in >= 45 backend files build `data/...`, `logs/...` etc. from the code's location
  (`parents[2]`, `dirname(dirname(__file__))`, `"data"` joins). A data-root refactor across all of them is large.
- The memory store's key: `backend/core/biometric.memory_key_source()` reads `data/memory_config.json`
  (`keychain` default, or `launcher` = a passphrase the launcher asks for; `derive_memory_key_from_passphrase`).

## The route (no 85-file refactor)

1. **PyInstaller ONE-DIR**, not one-file: the backend's code lives in a fixed folder of the install
   (`<install>/backend-bin/_internal/backend/...`), so every code-relative `data/`, `logs/` path lands in the install
   folder - stable across starts.
2. **Per-user install** (Tauri NSIS `installMode: "currentUser"`): the install folder is
   `%LOCALAPPDATA%\Programs\IRIS` - writable, per user. So a new user's `data/` starts EMPTY by construction, and the
   owner's `C:\dev\IRISVOICE\data` and `D:\IRIS\store` are never in reach (absolute owner paths must not appear in
   the bundle's config: check `memory_config.json`, `.env`, `resolve_memory_store_path` defaults).
3. **Bundle the one-dir backend as a Tauri resource** (`bundle.resources`), and have `main.rs` spawn
   `backend-bin/iris-backend.exe` from the resource dir on start, wait for `/health`, kill it on exit (the existing
   `sidecar_child` slot and ExitRequested handler are already there).
4. **First run**: write `data/memory_config.json` with `key_source: "launcher"` in the bundle, so the launcher asks the
   new user for THEIR passphrase and creates a new encrypted store. Nothing of the owner's is copied: no
   conversations, Oracle ledgers, notifications, integrations, keyring entries, `.env`.
5. **Models**: none bundled (GBs). First run offers a cloud provider + key, or a model download in the Models surface
   (`/api/models/hf/*` exists). The local tool model / Oracle d1 are optional downloads.
6. **Secrets**: no owner token in the bundle. `GOOGLE_CLIENT_SECRET` only at build time (2026-12-01 handoff), or
   leave Gmail to the user's own OAuth client.
7. **Build + check**: `tauri build` (NSIS, currentUser) -> install on a clean Windows profile or VM -> launcher asks
   passphrase -> empty memory/conversations/connections -> the owner's install unchanged.

## Risks to measure first

- PyInstaller with this dependency set (sqlcipher3, sherpa-onnx, onnxruntime, faster-whisper, llama server binaries,
  pvporcupine, pyaudio): build time and size on this HDD; missing hidden imports show only at run time - run the
  packed backend against `/health` and one chat turn before wiring Tauri.
- Any module that writes OUTSIDE the code-relative tree (absolute D:\IRIS paths, `~/.iris/credentials`,
  `~/.iris/integrations-off.json`, the keeper's `D:\IRIS\keeper`) - a fresh user gets their own `~` but the D:\IRIS
  defaults must fall back to the install folder when D:\IRIS does not exist (resume_ticket/keeper/notifications
  already fall back to `data/keeper`).
