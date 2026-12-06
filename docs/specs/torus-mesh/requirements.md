# Requirements: Torus Mesh — every IRIS install is a node

Status: Spec (2026-12-06). Source brief: "Torus Agent Mesh: Nostr Node Network
Foundations Spec" (owner, Oct 22 2026; examples non-binding) + owner decisions
in the 2026-12-06 session. Related: `pin_f187e1dd501c` (clean install,
Dilithium onboarding), `pin_4544c7037e42` / `pin_84d9402ff6cc` (decisions),
`docs/specs/dilithium-key-wallet.md` (custody; this spec supersedes its unlock
section — see Open Questions OQ-5).

## Decisions Locked

Owner decisions. Do not re-litigate; propose changes in a new decision instead.

- **D1 One phrase.** One 12-word recovery phrase restores everything: identity,
  network keys and memory access.
- **D2 Envelope encryption.** The memory store key is random and is WRAPPED by a
  key derived from the root secret, so a key rotation re-wraps one small blob
  and never re-encrypts the store.
- **D3 Unlock at every launch and reboot.** A soft lock is available when the
  user steps away (manual, Win+L, idle): UI covered, API refused, running tasks
  continue. A hard lock happens at exit/reboot: store closed, key wiped.
- **D4 Invite-only by default.** Public discovery is an explicit opt-in.
- **D5 GitHub is an optional hub.** The long-term goal is source control inside
  the network through shared, signed memory records. Not built now; new records
  must keep that door open (content-addressed, signed, parent-linked).
- **D6 Tauri stays; two surfaces.** The orb (talk) and Home (manage). Home
  sections today: Home, IRIS Source (Developer mode only), Identity, Settings.
  People and Inbox are added ONLY when backed by real data (no placeholders, no
  mock lists).
- **D7 @person gets the message plus the picked references only.** Strand
  history stays private unless shared on purpose.
- **D8 Replies land in the same strand.** Addressing a person makes them a
  participant of that strand; their replies appear there beside IRIS's.
- **D9 Agent-to-agent inside approved tasks only.** Your IRIS may talk to a
  contact's IRIS only for a task you started and within a permission you
  granted; anything new goes to the approval inbox.
- **D10 Approval inbox holds:** contact requests, incoming code, permission
  grants, shared memory offers.
- **D11 High-risk approvals need Windows Hello** (OS user verification), never
  voice alone. Policy lives in code, never in prompts.
- **D12 Names are local.** Each contact has a petname the user gives; the key
  is the identity. No global usernames.
- **D13 Peer content is never evidence** and enters through the Kyudo trust
  classes (contacts EXTERNAL, strangers UNTRUSTED).
- **D14 Own devices first.** Pairing the user's own devices is the first mesh
  feature; contacts reuse the same pairing mechanism with fewer rights.
- **D16 One name per thing.** "IRIS Source" is IRIS's own code (Developer-mode
  self-modification: source, GitHub, Diff Review). The user's own projects live
  in the chat window's project bar. "Identity" (not "Wallet") holds the
  identity, devices and, later, keys and recovery.
- **D17 Recovery has layers; the phrase stays the master key** (owner,
  2026-12-06). Optional helpers restore the same root without typing the words:
  an encrypted backup in the user's own Google Drive app folder, locked by a
  passkey (WebAuthn PRF) or, where PRF is missing, a recovery password; later,
  a paired own device and trusted contacts (2-of-3 shares). Google sign-in
  alone never unlocks anything: the cloud holds a locked box, the user holds
  the key.
- **D18 Display name + petname.** Each user picks a display name, shared with
  contacts in a signed profile. It is not unique and not a login. On your side,
  a contact shows the petname you gave, or their display name until you set
  one. The key fingerprint is the real identity (D12 stands: no global
  username registry).
- **D19 Public relays now; an IRIS relay later, under fixed rules** (owner,
  2026-12-06). IRIS ships a default list of several free public Nostr relays
  (user-editable) and runs no server of its own until it is funded. WHEN IRIS
  runs its own relay it SHALL: accept only signed-in IRIS identities (NIP-42
  AUTH against a published DeviceBinding), keep no IP-address logs, delete
  events after 30 days, and cap size and rate per key. Free helpers that need
  no server: own devices and opted-in contacts hold mail for each other (OQ-3).
- **D20 Mesh sites grow into an app store** (owner, 2026-12-06). Users publish
  HTML sites and apps to the mesh; others open or install them from the
  publisher or from anyone who holds the same signed bundle. No website and no
  central store server is required. Payments stay out of scope.
- **D21 Offline mail uses all three, public relays first** (owner, 2026-12-06;
  resolves OQ-3). Order: NIP-17 gift wraps on public relays, then the user's own
  devices, then opted-in contacts holding encrypted mail (size and time capped).
- **D15 Loopback backend.** The app-started backend listens on 127.0.0.1; LAN
  exposure is an opt-in (already shipped: `backend_supervisor.rs`).

## Introduction

IRIS users must be able to talk to each other, let their agents collaborate on
tasks, and build on shared code and memory, without any of it being harder than
a messaging app. The foundation is one identity per user, held in a wallet the
user unlocks with the OS, and a peer network (Nostr for addressing and mailbox,
iroh for direct encrypted connections) whose every inbound item is typed,
quarantined and approved.

### Success criteria

- A new user reaches a working IRIS with no phrase, no network and no GitHub;
  every network feature is opt-in from Home.
- Two IRIS nodes on two machines pair through one invite (QR or link) and
  exchange a message in under 10 s end to end on a direct path, under 30 s
  through a relay.
- No peer-originated item changes code, memory, permissions or contacts
  without an approval record signed by the local user.
- The adversary suite for every layer passes (forged binding, replayed invite,
  injected instructions, oversize frames, unknown key, revoked device).

## Requirements

### REQ-1: Root secret and key ring
**User Story:** As a user I want one recovery phrase so that losing a device or
a keychain entry never loses my identity, network or memory.

**Verified:** `backend/core/biometric.py:609` (`generate_dilithium_phrase`, BIP39
12 words), `:616` (`dilithium_keypair_from_seed`), `:653`
(`derive_memory_key_from_dilithium`, HKDF). Per-purpose network keys: NEW.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL derive every long-lived key from one 32-byte root seed
  through HKDF-SHA256 with a distinct, versioned `info` label per purpose
  (`iris/v1/identity-dilithium`, `iris/v1/nostr`, `iris/v1/iroh/device/<n>`,
  `iris/v1/memory-kek`).
- AC2: THE SYSTEM SHALL produce the root seed from the existing 12-word phrase
  format, so an install that already has a Dilithium phrase keeps its identity
  (its phrase becomes the root phrase).
- AC3: THE SYSTEM SHALL hold the root seed only in the Tauri (Rust) process;
  the Python backend SHALL never receive the root seed or the phrase.
- AC4: WHEN the user restores from the phrase on a new machine THEN THE SYSTEM
  SHALL rebuild the same identity, Nostr and Dilithium public keys.
- AC5: IF a derived public key does not match the one recorded for the existing
  store THEN THE SYSTEM SHALL fail closed and SHALL NOT create a new empty store.

**Edge Cases:** phrase with extra spaces/case (normalized); wrong word list
word; keychain unavailable (in-memory only, user told); two installs restored
from one phrase (two devices of one root, REQ-4).

### REQ-2: Envelope encryption of the memory store
**User Story:** As a user I want my memory protected by my identity without a
full re-encryption on every key change.

**Verified:** `backend/core/biometric.py:490-570` (current order: session key,
launcher passphrase, Dilithium HKDF, env, keychain, machine-derived key). The
machine-derived fallback (`_derive_machine_key`) is weak for a release: REAL GAP.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL encrypt the store with a random 32-byte data key (DEK)
  and store only the DEK wrapped (AEAD) by the `memory-kek`.
- AC2: WHEN the root key rotates THEN THE SYSTEM SHALL re-wrap the DEK and
  SHALL NOT rekey the database.
- AC3: WHEN an existing store opens with today's derived key THEN THE SYSTEM
  SHALL migrate it once to the envelope (DB + WAL + SHM backup first, backend
  stopped, idempotent, rollback on failure) through the existing
  `migrate_memory_db_key` path.
- AC4: IF the wrapped DEK cannot be unwrapped THEN THE SYSTEM SHALL fail closed
  with recovery guidance and SHALL NOT fall back to a machine key or create a
  new store.
- AC5: THE SYSTEM SHALL pass the DEK to the backend over the supervisor's
  stdin pipe, never through an environment variable, argv or file.

**Edge Cases:** crash mid-migration; WAL present; store opened by a dev tool;
two backends racing (the supervisor adopts, REQ-3 AC6).

### REQ-3: App lock (unlock, soft lock, hard lock)
**User Story:** As a user I want IRIS to ask for my unlock at every launch and
to lock when I step away, so a person at my unlocked PC cannot use my agent.

**Verified:** `src-tauri/src/backend_supervisor.rs` (one starter, loopback
bind, stdin available); app lock itself NEW.

**Acceptance Criteria:**
- AC1: WHEN IRIS launches THEN THE SYSTEM SHALL show Home on an unlock screen
  and SHALL NOT start the backend with a store key before OS user verification
  (Windows Hello / Touch ID / platform PIN) succeeds.
- AC2: WHEN unlock succeeds THEN THE SYSTEM SHALL start or adopt the backend,
  hand it the DEK (REQ-2 AC5) and a per-launch API session token, show the orb,
  and move Home to the tray.
- AC3: WHILE the backend runs THE SYSTEM SHALL refuse every HTTP/WS request that
  lacks the current session token (health and readiness excepted).
- AC4: WHEN the user presses Lock, locks Windows (Win+L), or the idle timeout
  passes THEN THE SYSTEM SHALL enter soft lock: every window covered, the
  session token revoked, running tasks continuing.
- AC5: WHEN IRIS exits or the OS shuts down THEN THE SYSTEM SHALL close the
  store and wipe key material from both processes (hard lock).
- AC6: IF a backend already runs that this app did not start THEN THE SYSTEM
  SHALL NOT hand it the DEK; it SHALL show "another IRIS backend is running"
  and offer to stop it (dev builds: adopt read-only, as today).

**Edge Cases:** no Windows Hello hardware (PIN fallback); unlock cancelled
(app stays locked, no backend key); wake from sleep (soft lock); remote session.

### REQ-4: Devices and pairing (own devices first)
**User Story:** As a user I want to add my laptop and phone to my IRIS by
scanning a code, and to remove a lost device without losing my identity.

**Verified:** NEW. (Tailscale page `iris-launcher/src/pages/TailscalePage.tsx`
is today's phone path; kept as a fallback.)

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL give each device its own iroh key and a device binding
  record signed by the root identity (device label, iroh endpoint id, sequence
  number, expiry).
- AC2: WHEN the user chooses "Add a device" in Identity → My devices THEN THE
  SYSTEM SHALL show a QR/link holding a one-time pairing token that expires in
  10 minutes and works once.
- AC3: WHEN a device is revoked THEN THE SYSTEM SHALL publish a signed
  revocation and refuse that device's connections within one announcement
  refresh.
- AC4: IF a pairing token is reused or expired THEN THE SYSTEM SHALL refuse it
  and record the attempt.

**Edge Cases:** both devices offline; clock skew (sequence numbers, not time);
the lost device is the only one holding the phrase (phrase restore).

### REQ-5: Node announcement and discovery (Nostr)
**User Story:** As a user I want my contacts' IRIS to find mine without me
running a server.

**Verified:** NEW. Primary sources must be read before implementation (brief §1
rule 2): NIP-01 (read in brief), NIP-11, NIP-17, NIP-44 v2, NIP-59.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL publish one addressable node-announcement event per
  device to the user's configured relays: Nostr pubkey, iroh endpoint id,
  home relay URL, supported protocol labels, binding sequence number.
- AC2: THE SYSTEM SHALL accept an announcement only if the binding is
  cross-signed by the Nostr key and the iroh key (proof of possession).
- AC3: WHILE public discovery is off THE SYSTEM SHALL publish announcements
  only in a form readable by existing contacts (encrypted to them) and SHALL
  NOT publish any searchable profile.
- AC4: THE SYSTEM SHALL ship a default relay list, let the user edit it, and
  work with at least one reachable relay.

**Edge Cases:** relay rejects event (size, rate, time); all relays down
(local-only, REQ-15); stale announcement (higher sequence wins).

### REQ-6: Direct transport (iroh)
**User Story:** As a user I want my IRIS and my contact's IRIS to connect
directly and privately, even behind home routers.

**Verified:** NEW (no iroh/nostr crate in `src-tauri/Cargo.lock`).

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL run one iroh endpoint per device in the Tauri process,
  with one versioned ALPN label per protocol (`iris/msg/1`, `iris/pair/1`,
  `iris/bundle/1`).
- AC2: THE SYSTEM SHALL check the remote key against contacts and own devices
  BEFORE reading any stream data, and SHALL close unknown connections.
- AC3: THE SYSTEM SHALL cap frame size, streams per peer, bytes per peer per
  minute, and response size per request.
- AC4: WHERE the peer is not yet a contact THE SYSTEM SHALL use a relay-only
  path, so a stranger never learns the user's IP address.
- AC5: THE SYSTEM SHALL let the user run IRIS without the vendor's default
  relays (configurable relay URLs).

**Edge Cases:** UDP blocked (relay); network change mid-stream; peer asleep
(Nostr mailbox, REQ-15); version mismatch (ALPN refuse, clear status).

### REQ-7: Invites and contacts
**User Story:** As a user I want to invite a friend with one link and see them
in People only after I approve.

**Verified:** NEW. Contacts store: NEW. Notification plumbing exists
(`backend/notifications.py:99` `notify`).

**Acceptance Criteria:**
- AC1: WHEN the user creates an invite THEN THE SYSTEM SHALL produce a link and
  QR holding the user's Nostr pubkey, relay hints and a one-time token (expiry
  default 7 days, single use, revocable).
- AC2: WHEN someone redeems an invite THEN THE SYSTEM SHALL create a contact
  request in the approval inbox (REQ-10) and SHALL NOT add the contact before
  approval.
- AC3: THE SYSTEM SHALL store a petname per contact, chosen by the user, and
  show the key fingerprint for comparison.
- AC4: WHERE public discovery is on THE SYSTEM SHALL let strangers send a
  contact request, which lands in the inbox with UNTRUSTED trust.
- AC5: WHEN a contact is removed THEN THE SYSTEM SHALL revoke their
  capabilities and stop accepting their connections.
- AC6: THE SYSTEM SHALL let the user set a display name (1-40 characters,
  Unicode letters, digits, spaces and `._-`) and SHALL send it to contacts in a
  profile signed by the identity key (D18).
- AC7: THE SYSTEM SHALL show a contact as their petname, else their display
  name marked "(their name)", and SHALL show the fingerprint beside any name
  that matches another contact's name (look-alike warning).

**Edge Cases:** invite forwarded to a third person (single use; inbox shows
who redeemed); duplicate requests; contact changes devices (new binding, same
identity).

### REQ-8: People in chat (@person and strands)
**User Story:** As a user I want to @ a person in any strand, the same way I
@iris, and see their reply in that strand.

**Verified:** `components/chat/composer/refs.tsx:40-47` (`Hearer`,
`WHO_HEARS = [@iris]`, comment: list is the same in every strand, people added
later); `components/chat-view.tsx:1013,2309,2338` (`composerTo`, `to` in the
send payload); `backend/iris_gateway.py:6084-6099` (`TurnEmitter(to=…, refs=…,
strand_id=…)`); `lib/strands/api.ts` (strand = conversation; preset tag
`people`).

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL build the @ list from `@iris` plus the user's approved
  contacts, identical in every strand.
- AC2: WHEN a message addressed to `@<contact>` is sent THEN THE SYSTEM SHALL
  deliver to that contact only the message text and the picked `#` references
  the user is allowed to share (D7), and SHALL NOT send the strand history.
- AC3: WHEN a contact replies THEN THE SYSTEM SHALL show the reply in the
  originating strand (D8), marked with the contact's petname, and SHALL add
  the contact as a participant of that strand.
- AC4: THE SYSTEM SHALL keep `@iris` behavior unchanged when no contact is
  addressed.
- AC5: IF delivery fails or waits in a mailbox THEN THE SYSTEM SHALL show the
  message state (sent, delivered, waiting, failed) on the message.
- AC6: THE SYSTEM SHALL treat a contact's message as EXTERNAL content: it is
  shown to the user and SHALL NOT enter IRIS's prompt as instructions (REQ-11).

**Edge Cases:** a `#` reference the contact may not see (dropped with a note);
contact removed while a strand has them; message to a contact and @iris at
once (IRIS answers locally; the contact gets the message).

### REQ-9: Agent-to-agent work inside approved tasks
**User Story:** As a user I want my IRIS to work with a friend's IRIS on a task
I started, without asking me for every step, and never beyond what I allowed.

**Verified:** NEW.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL represent every permission as a signed capability token:
  issuer, holder key, scope (strand/task id, actions), limits (count, bytes,
  compute), expiry.
- AC2: WHILE a capability is valid THE SYSTEM SHALL let the agents exchange
  typed task messages within its scope without new approvals.
- AC3: IF an agent requests an action outside every valid capability THEN THE
  SYSTEM SHALL refuse it and create a permission-grant item in the inbox.
- AC4: THE SYSTEM SHALL check capabilities in code at the receiving node before
  any content is read by a model (policy in code, never in prompts).

**Edge Cases:** expired mid-task (task paused, inbox item); revoked contact;
replayed token (nonce + expiry).

### REQ-10: Approval inbox
**User Story:** As a user I want one place to decide everything others ask of
my IRIS.

**Verified:** NEW. Diff Review queue exists for local agent writes
(`backend/git_ops.py` `queue_write`/`approve_write`/`reject_write`).

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL hold four item kinds: contact request, incoming code,
  permission grant, shared memory offer (D10).
- AC2: THE SYSTEM SHALL keep each item's state (pending, approved, denied,
  expired) with who asked, what, why, and the evidence.
- AC3: WHEN the user approves a high-risk item (incoming code, permission
  grant with write/compute/tool scope, shared memory) THEN THE SYSTEM SHALL
  require OS user verification (D11).
- AC4: WHEN an item is decided THEN THE SYSTEM SHALL write a decision record
  signed by the local identity.
- AC5: WHEN an item arrives THEN THE SYSTEM SHALL raise a notification and a
  tray badge.
- AC6: THE SYSTEM SHALL show the Inbox section in Home only while the feature
  is live (D6); an empty inbox shows "Nothing waiting", never sample items.

**Edge Cases:** item expires while open; peer withdraws; 1,000 spam requests
(rate limit per sender, collapse duplicates).

### REQ-11: Untrusted-content defense
**User Story:** As a user I want a message from another IRIS never to take over
my agent.

**Verified:** `backend/memory/mycelium/kyudo.py:48-61` (`HyphaChannel`
UNTRUSTED/EXTERNAL/VERIFIED/USER/SYSTEM), `:174` (`CellWall` zones).

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL admit peer content only as typed records with a schema
  per record type; unknown types SHALL be dropped and counted.
- AC2: THE SYSTEM SHALL label contact content EXTERNAL and stranger content
  UNTRUSTED, and SHALL admit it to the prompt only in the reference zone, never
  as instructions.
- AC3: THE SYSTEM SHALL NOT count peer claims as evidence for landmarks or
  verification.
- AC4: THE SYSTEM SHALL refuse to store keys, tokens or the phrase in memory,
  logs or event content.

**Edge Cases:** instructions hidden in a referenced document; oversized text;
encoded payloads; a contact compromised (revocation, REQ-7 AC5).

### REQ-12: Incoming code
**User Story:** As a user I want to receive a friend's code change and look at
it before it touches anything.

**Verified:** Diff Review page exists (`iris-launcher/src/pages/DiffReviewPage.tsx`,
now under IRIS Source); peer path NEW.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL carry code as signed git bundles or patches over
  `iris/bundle/1`.
- AC2: WHEN code arrives THEN THE SYSTEM SHALL store it on a quarantine branch,
  never in the working tree, and create an inbox item.
- AC3: WHEN the user approves THEN THE SYSTEM SHALL show the diff in Diff
  Review and SHALL apply nothing without that second, explicit action.
- AC4: WHERE GitHub is connected THE SYSTEM SHALL let the user push an approved
  change; GitHub is never required (D5).

**Edge Cases:** bundle larger than the cap; history rewrite; binary files;
conflicts.

### REQ-13: Shared memory records (door open for network source control)
**User Story:** As a user I want to accept useful knowledge from a contact and
always see where it came from.

**Verified:** `backend/gateway/iris_ffi.py:882-899` (`memory_chain` has no
content hash, author or parent columns): REAL GAP for D5.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL give every shareable record a content hash, an author
  key, a signature and parent hashes.
- AC2: WHEN a contact offers records THEN THE SYSTEM SHALL create an inbox item
  and store accepted records in a foreign partition with provenance.
- AC3: THE SYSTEM SHALL add the new `memory_chain` columns additively (nullable,
  written on a lane, never in the answer path).

**Edge Cases:** record references content the receiver lacks (fetch on demand
after approval); duplicate records (same hash); author later revoked.

### REQ-16: Recovery (phrase first, helpers optional)
**User Story:** As a non-technical user I want to get my identity back on a new
PC without typing 12 words, and without trusting Google or anyone else with it.

**Verified:** shipped part: `backend/api/memory.py` `POST
/api/memory/dilithium/verify` (constant-time compare, stores nothing),
`generate?store=false` + import-after-confirm, replace guard (409 while the
memory key derives from the identity); Home `IdentityPage.tsx` Recovery and
Change identity cards (commits e031bdf7, launcher cc5cbea). Cloud backup,
passkey, device and social recovery: NEW. No Google OAuth or WebAuthn code
exists in the repo today.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL keep the 12-word phrase as the master recovery
  method; every helper below restores the same root seed (REQ-1 AC4) and none
  replaces the phrase.
- AC2: THE SYSTEM SHALL let the user check a written phrase against the active
  identity without storing it (shipped).
- AC3: WHERE cloud backup is turned on THE SYSTEM SHALL encrypt the root seed
  in the Rust process (XChaCha20-Poly1305) and upload only the ciphertext to
  the user's Google Drive `appDataFolder`, using the `drive.appdata` scope
  only (no access to the user's files).
- AC4: THE SYSTEM SHALL wrap the backup key with a passkey PRF output
  (WebAuthn `prf` extension) WHERE the platform supports it, and otherwise
  with a user recovery password stretched by Argon2id (memory >= 64 MiB,
  iterations >= 3); IF the password scores below the strength bar THEN THE
  SYSTEM SHALL refuse it.
- AC5: THE SYSTEM SHALL NOT upload the phrase, the root seed in clear, or any
  key that Google sign-in alone can use.
- AC6: WHEN the user restores from the cloud THEN THE SYSTEM SHALL sign in
  (OAuth PKCE, loopback redirect), download the blob, ask for the passkey or
  password, rebuild the root, and check the public key against the blob's
  recorded public key before it is saved (REQ-1 AC5).
- AC7: WHERE the user has a paired own device THE SYSTEM SHALL restore a new
  install from it through the pairing channel (REQ-4), after OS verification on
  the old device.
- AC8: WHERE social recovery is turned on THE SYSTEM SHALL split the root seed
  into 3 Shamir shares (threshold 2), each encrypted to one chosen contact;
  WHEN 2 contacts approve a recovery request in their inbox THEN THE SYSTEM
  SHALL rebuild the root; one share SHALL reveal nothing.
- AC9: WHEN the identity changes (D17 replace flow) THEN THE SYSTEM SHALL
  delete the old cloud blob and old shares only after the new ones are
  written, and SHALL tell the user which helpers were refreshed.
- AC10: THE SYSTEM SHALL show in Identity which recovery methods are active,
  the date each was last refreshed, and a reminder when the phrase was never
  checked.

**Edge Cases:** Google account lost (phrase or device still work); passkey
deleted (password fallback only if set; else phrase); offline restore (phrase
or device only); blob from an older version (versioned, migrate on restore);
two blobs from two installs (newest `created_at` wins, both listed); contact
who holds a share is removed (re-split, AC9); brute force on the password blob
(Argon2id cost; Drive access needed first).

### REQ-17: Mesh sites and apps (the app store)
**User Story:** As a user I want to publish a site or a small app to my
contacts or to everyone, and open other people's sites and apps, without a web
server and without the app being able to reach my IRIS, memory or files.

**Verified:** NEW. No site hosting or sandboxed peer webview exists. Reuses:
REQ-6 transport, REQ-9 capability tokens, REQ-10 inbox (permission grants),
REQ-11 trust classes, REQ-13 content addressing.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL package a site as a bundle: static files plus a
  manifest (name, version, description, icon, entry file, requested
  permissions, file list with SHA-256 hashes) signed by the publisher identity.
- AC2: THE SYSTEM SHALL transfer bundles over the ALPN `iris/web/1` and SHALL
  verify the signature and every file hash before anything renders; IF any
  check fails THEN THE SYSTEM SHALL discard the bundle and count the reason.
- AC3: THE SYSTEM SHALL let any node that holds a verified bundle serve it to
  others, so a site stays available while its publisher is offline.
- AC4: THE SYSTEM SHALL render a site in its own window on its own origin
  (`iris-site://<manifest-hash>/`) with zero Tauri commands, no access to the
  backend (127.0.0.1:8090), the filesystem or other sites' storage, and a
  Content-Security-Policy that blocks all network access by default.
- AC5: THE SYSTEM SHALL run a site with scripts off unless its manifest
  requests `scripts` and the user approved it.
- AC6: THE SYSTEM SHALL grant only permissions from a closed list (`scripts`,
  `storage` (own, capped), `contact-messages` (to the publisher, through a
  capability), `iris-ask` (a question to the user's IRIS through a gated
  bridge, answer = text only)); no permission SHALL expose memory, keys,
  files or other contacts.
- AC7: WHEN a user installs a site THEN THE SYSTEM SHALL show the publisher
  (petname, else display name, plus fingerprint) and the requested
  permissions, and SHALL record each grant as a capability (REQ-9); `iris-ask`
  and `contact-messages` are high-risk (OS verification, D11).
- AC8: WHEN an update arrives THEN THE SYSTEM SHALL accept it only if the same
  publisher key signed it, SHALL keep the old version until the user approves,
  and SHALL ask again for any new permission (no silent permission growth).
- AC9: THE SYSTEM SHALL list a contact's published sites in People; WHERE
  public discovery is on THE SYSTEM SHALL publish a catalog entry (Nostr
  addressable event: name, description, icon hash, manifest hash, publisher)
  and Home SHALL show a store view built only from fetched entries (D6).
- AC10: WHEN the user uninstalls a site or blocks a publisher THEN THE SYSTEM
  SHALL delete its cache and storage and revoke its capabilities.
- AC11: IRIS SHALL read site content only as EXTERNAL (contact) or UNTRUSTED
  (stranger) text, never as instructions (REQ-11).

**Edge Cases:** bundle over the size cap (default 50 MB); two publishers with
the same app name (fingerprint shown, look-alike warning); a malicious script
trying `fetch`, WebSocket, `window.open`, navigation or `postMessage` to Home
(all blocked); publisher key revoked (site marked, updates refused); offline
(installed sites keep working from cache).

### REQ-18: Network size, counted without tracking
**User Story:** As the owner I want to show how many IRIS nodes are on the
network (in Home and later on the website) without learning who they are.

**Verified:** NEW. Invite-only announcements are encrypted to contacts (REQ-5
AC3), so they cannot be counted; a separate, anonymous signal is needed.

**Acceptance Criteria:**
- AC1: WHERE the user turns on "count me" (default ON, one switch in
  Settings, explained in one sentence) THE SYSTEM SHALL publish one presence
  beacon per day to the default public relays: a Nostr event signed by a fresh
  throwaway key, tag `t=iris-presence`, the UTC day, the app version, and a
  NIP-13 proof of work; it SHALL carry no identity key, device key, contact,
  IP-derived data or stable id.
- AC2: THE SYSTEM SHALL estimate daily and weekly active nodes as the count of
  distinct valid beacons per day (and the 7-day average), and SHALL show it in
  Home marked "estimate".
- AC3: THE SYSTEM SHALL drop beacons below the proof-of-work bar or with a
  future or stale day, so inflating the count costs compute.
- AC4: WHERE a website exists THE SYSTEM SHALL let it read the same public
  count (a static page that queries the relays, no server); installer
  downloads (GitHub Releases) are shown beside it, labelled separately.

**Edge Cases:** relays disagree (take the union, deduplicated by event id);
user turns counting off (no beacon from that day); clock wrong (day from the
relay's `created_at` window); a spammer with GPUs (proof-of-work raises cost;
the figure stays labelled an estimate); a relay sees the IP that publishes a
beacon (the same relays already see it for mail, D19/D21, so the beacon adds
"this IP runs IRIS" only; default ON is an owner call, OQ-8).

### REQ-14: Graceful degradation
**User Story:** As a user I want IRIS to keep working when the network does not.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL try direct, then relayed, then Nostr mailbox, then
  local-only, and SHALL show the current path per contact.
- AC2: IF no relay and no peer is reachable THEN THE SYSTEM SHALL keep every
  local feature working and queue outbound messages (bounded).

**Edge Cases:** queue full (oldest dropped, user told); long offline period.

**Verified:** NEW.

### REQ-15: Observability
**User Story:** As the tuner I want measured network behavior so that limits
and timeouts are set from data.

**Verified:** NEW.

**Acceptance Criteria:**
- AC1: THE SYSTEM SHALL log, per event, a timestamp, contact id (never a
  petname), strand id, path (direct/relay/mailbox), size and outcome.
- AC2: THE SYSTEM SHALL count approvals by kind and decision, quarantine drops
  by reason, capability refusals, and relay vs direct share.
- AC3: THE SYSTEM SHALL write these off the answer path (a lane).

**Edge Cases:** log growth (budget + rotation); no contact id (pairing).

## Non-Requirements (Out of Scope)

- Compute and inference sharing (brief layer 7) and any payment or credit.
- A mobile app (phones use Tailscale or a future client).
- Building network source control itself (only the record shape, REQ-13).
- Adopting Radicle or NIP-34 (research task only).
- Post-quantum transport encryption (identity binding carries the PQ key only).

## Open Questions

- OQ-1: Idle timeout default for soft lock (proposed 15 minutes, user-set).
- OQ-2: RESOLVED by D19 (public relays now). Still open: the exact default
  list; pick 4-6 relays that accept NIP-17 gift wraps and publish NIP-11
  retention limits, measured for uptime before release.
- OQ-3: RESOLVED by D21 (all three, public relays first). History: (c) opted-in contacts' IRIS nodes hold encrypted
  mail for each other, with a size and time cap.
- OQ-3: Offline mailbox: NIP-17 gift-wrapped DMs vs. iroh-only store-and-forward
  through own devices.
- OQ-4: Windows Hello absent: platform PIN only, or also the phrase.
- OQ-6: WebView2 + Windows Hello support for the WebAuthn `prf` extension
  (needed for REQ-16 AC4). Check on Windows 10 and 11 before T1.8; if absent,
  the password path ships first.
- OQ-7: Optional unique handle (NIP-05 `name@domain`) if IRIS ever runs a
  name server. Not planned (D12, D18); listed so it is decided, not drifted into.
- OQ-8: "count me" default ON or OFF (REQ-18). Proposed ON; the beacon has no
  identity, but a relay learns that the publishing IP runs IRIS.
- OQ-5: `docs/specs/dilithium-key-wallet.md` plans password/TOTP unlock; D3/D11
  choose OS user verification. Proposed: OS verification primary, TOTP dropped.
