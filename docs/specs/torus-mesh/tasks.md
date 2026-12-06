# Tasks: Torus Mesh — every IRIS install is a node

> Each task links to a requirement (requirements.md) and carries a RIPPLE note
> (design.md Ripple-Effect Map). Build one wave at a time; each wave ends with
> its adversary tests green (brief rule 3). A wave that touches the answer path
> runs the measured loop (CLAUDE.md "BUILD + VERIFY IRIS").

## Wave 0 — Read and baseline (no code)

- [ ] T0.1 (REQ-5, REQ-6): read the primary texts: NIP-01, NIP-11, NIP-17,
  NIP-44 v2, NIP-59; iroh docs (endpoint, relay, discovery, ALPN); record any
  conflict with this spec in requirements.md Open Questions — RIPPLE: none
- [ ] T0.2 (REQ-1): pick crates and pin versions (iroh, nostr, bip39, hkdf,
  chacha20poly1305, windows `UserConsentVerifier`); check each against
  known-answer vectors before use — RIPPLE: `src-tauri/Cargo.toml`, build time
- [ ] T0.3: green baseline of the tests this spec touches:
  `backend/memory/tests/test_dilithium_rekey.py`,
  `backend/tests/contract/test_ws_event_contracts.py`,
  `backend/tests/contract/test_startup_readiness_standards.py` — RIPPLE: none

## Wave 1 — Key ring and envelope (local only)

- [ ] T1.1 (REQ-1 AC1-AC4): `src-tauri/src/keyring.rs`: phrase -> root seed ->
  HKDF keys; public keys; known-answer tests — RIPPLE: must match
  `biometric.py:616` Dilithium derivation for existing identities (AC2)
- [ ] T1.2 (REQ-1 AC2): migration: the existing Dilithium phrase/seed in the
  keychain becomes the root; prove the same public key — RIPPLE:
  `backend/api/memory.py:771-800` status/import/generate routes move behind Rust
  commands; keep the routes answering "managed by app" for old clients
- [ ] T1.3 (REQ-2 AC1-AC2): envelope: random DEK, wrap/unwrap with
  `iris/v1/memory-kek`, file + keychain copy — RIPPLE: backup/restore flow
- [ ] T1.4 (REQ-2 AC3): one-time migration of the current store to the DEK via
  `migrate_memory_db_key` (backup, idempotent, rollback) — RIPPLE:
  `biometric.py:810`; run offline on a COPY of the owner's store first
- [ ] T1.5 (REQ-2 AC4-AC5, REQ-3 AC2): supervisor writes DEK + session token to
  the backend's stdin; `scripts/start-backend.py` reads them; biometric.py
  first rung = stdin key; release build drops the machine-key fallback —
  RIPPLE: `backend_supervisor.rs`, `start-backend.py`, `biometric.py:490`
- [ ] T1.6 (REQ-1 AC5, REQ-2 AC4): fail-closed paths + Home recovery screen —
  RIPPLE: Home

- [x] T1.7 (REQ-16 AC2): phrase check without storing; confirm-before-save;
  replace guard — shipped e031bdf7 / launcher cc5cbea — RIPPLE: CT-9
- [ ] T1.8 (REQ-16 AC3-AC6): cloud backup in Rust: RecoveryBackup v1, Argon2id
  password wrap first, then passkey PRF after OQ-6 is answered; Google OAuth
  PKCE with `drive.appdata` only; Identity -> Recovery "Back up to Google" and
  restore screen "From Google" — RIPPLE: `Cargo.toml` (argon2, oauth2,
  reqwest), capabilities, Home restore flow, CT-9, B-5
- [ ] T1.9 (REQ-16 AC9-AC10): refresh helpers on identity change; recovery
  status list with dates and the "phrase never checked" reminder — RIPPLE:
  IdentityPage

## Wave 2 — App lock

- [ ] T2.1 (REQ-3 AC1-AC2): Rust `Lock`: Windows Hello / PIN verification;
  Home unlock screen; supervisor starts only after unlock — RIPPLE:
  `main.rs` setup order, `launcher.rs` window flow
- [ ] T2.2 (REQ-3 AC3): `SessionTokenMiddleware` in `backend/main.py`
  (exempt `/health`, `/ready`); WS token on connect — RIPPLE: every frontend
  fetch (api origin bridge), `ws_client.rs`, launcher `iris-api.ts`
- [ ] T2.3 (REQ-3 AC4): soft lock: Lock button, Win+L (WTS session events),
  idle timeout (OQ-1); cover all windows; revoke token — RIPPLE: orb window,
  wings windows
- [ ] T2.4 (REQ-3 AC5): hard lock on exit: zeroize keys in Rust; backend drops
  the DEK and closes the store — RIPPLE: `RunEvent::Exit` in `main.rs`
- [ ] T2.5 (REQ-3 AC6): adopted backend gets no key; Home shows why — RIPPLE:
  dev workflow (`npm run iris:start` stays keyless/dev key in debug only)

## Wave 3 — Own devices (pairing, iroh)

- [ ] T3.1 (REQ-6 AC1-AC3, AC5): `MeshNode` in Rust: iroh endpoint per device,
  ALPN `iris/pair/1`, `iris/msg/1`; frame/stream/byte caps; configurable relays
  — RIPPLE: firewall behavior (UDP socket; verify no prompt on a clean user)
- [ ] T3.2 (REQ-4 AC1): DeviceBinding create/sign/verify (all keys sign) —
  RIPPLE: CT-7
- [ ] T3.3 (REQ-4 AC2-AC4): Identity -> My devices: "Add a device" QR/link,
  one-time 10-minute token; revoke — RIPPLE: TailscalePage stays as fallback
- [ ] T3.5 (REQ-16 AC7): restore a new install from a paired own device, OS
  verification on the old device — RIPPLE: pairing ALPN `iris/pair/1`
- [ ] T3.4 (REQ-6 AC2): InboundGate: key check before any read; typed decode;
  counters — RIPPLE: REQ-15 logs

## Wave 4 — Nostr: announcements, invites, contacts

- [ ] T4.1 (REQ-5 AC1-AC4): announcements (encrypted to contacts while
  discovery is off); default public relay list (D19; OQ-2 list measured) — RIPPLE: Settings (relays)
- [ ] T4.2 (REQ-7 AC1-AC2): invites: link + QR, single use, expiry, revoke;
  redeem -> contact request — RIPPLE: deep link `iris://invite/...`
  (`main.rs` deep-link handler must route to Home, not the orb)
- [ ] T4.3 (REQ-10 AC1-AC2, AC5-AC6): approvals store + state machine + Inbox
  section in Home (appears when this task ships) + notification kinds —
  RIPPLE: `backend/notifications.py` KINDS, tray badge, Home sidebar
- [ ] T4.4 (REQ-7 AC3, AC5): contacts store, petnames, fingerprints, removal;
  People section in Home — RIPPLE: Home sidebar
- [ ] T4.6 (REQ-7 AC6-AC7, D18): display name + signed Profile; petname
  fallback order; look-alike warning — RIPPLE: Identity (own name), People,
  chat author label
- [ ] T4.7 (REQ-16 AC8): social recovery: Shamir 2-of-3 to chosen contacts;
  recovery request -> guardian inbox — RIPPLE: approvals store, CT-9
- [ ] T4.8 (REQ-18): presence beacon (throwaway key, NIP-13 PoW, daily),
  "count me" switch, Home network-size card (estimate) — RIPPLE: Settings,
  Home overview, future website page
- [ ] T4.5 (REQ-7 AC4): public discovery toggle (off by default) — RIPPLE:
  Settings

## Wave 5 — People in chat

- [ ] T5.1 (REQ-8 AC1): `WHO_HEARS` from `@iris` + contacts (fetched list) —
  RIPPLE: `refs.tsx:47`, Composer WhoPicker
- [ ] T5.2 (REQ-8 AC2): gateway routes non-`@iris` recipients to MeshNode;
  payload = text + allowed ref snapshots only (D7) — RIPPLE:
  `iris_gateway.py:6084`, CT-8
- [ ] T5.3 (REQ-8 AC3): inbound reply -> TurnEmitter turn with
  `author=@<contact>` in the originating strand; strand participants — RIPPLE:
  `turn_protocol.py` (CONTRACT LOCK CT-3), `lib/strands/api.ts`, chat-view turn
  rendering (author label)
- [ ] T5.4 (REQ-8 AC5): delivery states on messages — RIPPLE: chat-view
  message footer
- [ ] T5.5 (REQ-11, REQ-8 AC6): peer text enters memory as EXTERNAL /
  UNTRUSTED; never instructions; never evidence — RIPPLE: kyudo (CT-5),
  context assembly

## Wave 6 — Agent-to-agent and approvals

- [ ] T6.1 (REQ-9 AC1, AC4): capability tokens: issue, verify, revoke; check
  before any model reads content — RIPPLE: InboundGate
- [ ] T6.2 (REQ-9 AC2-AC3): agent task messages inside capabilities; outside
  -> permission-grant inbox item — RIPPLE: DER loop tool surface (new tool
  "message contact agent" gated by capability)
- [ ] T6.3 (REQ-10 AC3-AC4): high-risk approvals require OS verification;
  signed decision records — RIPPLE: Rust Lock command reused

## Wave 7 — Code and memory sharing (door open)

- [ ] T7.1 (REQ-12): signed git bundles over `iris/bundle/1`; quarantine branch;
  inbox; Diff Review shows peer changes; separate Apply — RIPPLE:
  IRIS Source -> Diff Review page, `git_ops.py` (new quarantine helpers only)
- [ ] T7.2 (REQ-13 AC1, AC3): `memory_chain` additive columns (content_hash,
  author_pub, parent_hashes, sig) written on a lane; schema parity script —
  RIPPLE: `iris_ffi.py:882`, `scripts/migrate_build_store_inheritance.py`
- [ ] T7.3 (REQ-13 AC2): memory offers -> inbox -> foreign partition with
  provenance — RIPPLE: memory recall must label foreign records

## Wave 7b — Mesh sites and the app store (D20, REQ-17)

- [ ] T7.4 (REQ-17 AC4-AC5): site window + `iris-site://` protocol + empty
  capability set + CSP; prove CT-10 with a hostile local test bundle FIRST,
  before any network code — RIPPLE: `main.rs`, capabilities
- [ ] T7.5 (REQ-17 AC1-AC3): bundle format, signing, hash check; transfer over
  `iris/web/1`; any holder serves — RIPPLE: MeshNode, InboundGate
- [ ] T7.6 (REQ-17 AC6-AC8, AC10): permissions as capabilities; install and
  update approvals; uninstall/block — RIPPLE: approvals store, REQ-9
- [ ] T7.7 (REQ-17 AC9): People shows contacts' sites; catalog events when
  discovery is on; Home "Apps" section (appears when this ships) — RIPPLE:
  Home sidebar, Settings (discovery)
- [ ] T7.8 (REQ-17 AC6 `iris-ask`): gated bridge, text in / text out, EXTERNAL
  label — RIPPLE: kyudo (CT-5), InferenceRouter lane

## Wave 8 — Degradation, observability, verification

- [ ] T8.1 (REQ-14): path ladder direct -> relay -> mailbox (OQ-3) ->
  local-only; per-contact path in People — RIPPLE: MeshNode
- [ ] T8.2 (REQ-15): lane-written network log + counters; budget + rotation —
  RIPPLE: `backend/utils/durability_queue`
- [ ] T8.3: contract tests CT-1..CT-8 (`tests/contract/`) — RIPPLE: locks
  supervisor stdin, auth, turn protocol, wire schema, Kyudo labels, approvals,
  bindings, outbound payload
- [ ] T8.4: behavioral B-1..B-4 on two machines/VMs (`tests/behavioral/`) —
  RIPPLE: needs the share installer (`scripts/build/build_share.py`)
- [ ] T8.5: `scripts/validate_mesh_traffic.py` standing harness with recorded
  good and adversarial traffic — RIPPLE: CI time

## Dependency / parallelization notes

- Waves 1 -> 2 are strictly ordered (lock needs the key ring and DEK).
- Wave 3 (iroh) can start in parallel with Wave 2 once Wave 1 lands: it uses the
  key ring, not the lock.
- Wave 4 needs Wave 3 (bindings) for announcements; T4.3 (inbox) and T4.4
  (contacts store/UI) can run in parallel.
- Wave 5 needs T4.4 (contacts). T5.1 (frontend) and T5.2 (gateway) run in
  parallel; T5.3 needs both.
- Wave 7b: T7.4 (sandbox) is local and can start any time; T7.5 needs
  Wave 3 (iroh); T7.6-T7.8 need Wave 6 (capabilities) and T4.3 (inbox).
- Waves 6 and 7 need Wave 5's outbound/inbound paths; they are independent of
  each other.
- NO-CHANGE-verified areas that only need a contract test: `turn_protocol.py`
  (CT-3), `kyudo.py` (CT-5), `chat-view.tsx` send path (CT-8).
- Code-changing areas reviewers should watch: `biometric.py` key order,
  `backend/main.py` middleware, `iris_gateway.py` recipient routing,
  `backend_supervisor.rs` handshake.
