# Handoff 2026-12-01 - Oracle tab, alert triage, notifications, integrations / MCP, Models

Branch `kernel-split-2026-11-11`, fast-forwarded onto `main` with this commit. Session commits, oldest first:
`09d6cf29`, `33de3470`, `7d2c51a0` (Oracle tab) · `4a3869cf` (alert sources) · `f9a17bd4` (alert_triage) ·
`4d93584f` (Telegram bot setup) · `ab93be05` (Marketplace removed, MCP, Models) · `c661da70` (sign-in form, models
folder) · `1e191478` (Telegram two-way) · `67b243a0` (integrations via the MCP manager, Discord) · `50c50b20`
(connect-or-build MCP) · `661a7731` / `4537b093` / `c60c62b7` / `ed3ba9e2` (Gmail OAuth) · `fbc5e541` (servers start).

## 1. Complete (verified)

### Oracle tab redesign (Memory Cortex)
- Eye stays fixed beside an always-open dock panel; every slice named outside the rim (mode colours, seams);
  overview grouped by job kind + "how to read the eye"; plain job cards (what it does, question, now, last day,
  latest decisions, "before it may decide alone" checklist, switch); decision card with option bars + verdict.
- Files: `lib/memory/scene/engine.ts`, `lib/memory/scene/markup.ts`, `backend/api/memory.py`
  (`_oracle_ready`, `_bench_label_sources`), `backend/agent/oracle_watch.py`, `backend/agent/oracle_owner_switch.py`,
  `docs/plans/2026-11-30-oracle-tab-design.md`.

### alert_triage - an Oracle job for alert urgency (LIVE, switched on)
- Rule incumbent; floor: crash/security never below important; decides above its threshold when switched on.
- Earned on the owner-policy answer key: 255 alerts, 28 families. Bar `alert_triage/v3`: OOF AUROC 0.734,
  ECE 0.035, threshold 0.833, precision 0.923 (Wilson 0.856), 18/20 fold seeds. Oracle 0.774 / held-out 0.700 vs
  rule 0.506 / 0.350. Standard S180 (`docs/audits/2026-09-29/PROGRESS.md`), landmark `lm_a30061690e34a3ff`.
- Files: `backend/agent/alert_triage.py`, `backend/agent/decision_engine.py` (CONSUMERS, `triage` job, declaration
  within the 120-char `_OPTION_TEXT_CAP`), `evals/safety/alert_sheet.py`, `scripts/bench_alert_triage.py`
  (ledger `data/oracle_bench/alert_triage.db`), `scripts/consumer_enforcement_report.py` + `scripts/fit_oracle_calibration.py`
  (`--only CONSUMER`), `benchmarks/consumer_bar_record.json`, `benchmarks/oracle_calibration.json`,
  `docs/architecture/oracle.md` §6.7.

### Notifications
- Sources: failed / long (>= 60 s) turns (`backend/agent/turn_protocol.py`), crashed last run
  (`backend/notifications.notify_last_crash`), Oracle news, security events, outside senders.
- Levels by triage, delivery by level (`backend/notification_delivery.py`), settings card
  Customize > Notifications (`components/dashboard/NotificationSettingsCard.tsx`), level chip in
  `components/chat/NotificationsPanel.tsx`, store `lib/notifications/store.ts`.
- Telegram bot set up in-app (keyring) + two-way inbox: `backend/channels/telegram_notifier.py`,
  `backend/channels/telegram_inbox.py`; spoken replies to Telegram are an OFF switch
  (`backend/agent/tools/speak_broadcaster.py`).
- REST: `backend/api/notifications.py` (settings, test, incoming, telegram).

### Integrations + MCP (Marketplace removed)
- Automate > Integrations = `components/integrations/IntegrationsSettingsCard.tsx` (services, MCP servers like
  Claude Code `/mcp`, paste `{"mcpServers": ...}`, Discord allow list + invite) + `IntegrationListPanel.tsx`
  + the real sign-in form `AuthFlowModal.tsx`.
- Custom servers: `backend/mcp/custom_servers.py` (store `data/mcp_servers.json`, secrets in keyring, env
  allowlist), `backend/mcp/server_manager.py` (env, `unregister_server`), `backend/mcp/client.py` (handshake
  `notifications/initialized`, Streamable HTTP, stderr tail), REST `backend/api/mcp_servers.py`.
- Connect-or-build for any app, order enforced in code (no skill): `backend/mcp/builder.py` (`mcp_search` on
  registry.modelcontextprotocol.io, `TEMPLATE` + `mcp_scaffold_server`, NEXT_STEPS); agent tools in
  `backend/agent/tool_registry.py` + `backend/agent/node_executor.py` NODE_TOOLS; dispatch in `backend/agent/tool_bridge.py`.
- Integrations run THROUGH the MCP manager: `backend/integrations/lifecycle_manager.py` (`McpManagedProcess`),
  credentials keep/flatten fields (`backend/integrations/models.py`, `credential_store.py`), OAuth from the app
  (`backend/integrations/oauth_flow.py`, `backend/api/integrations_auth.py`, `auth_handlers.py`), Discord inbox
  (`backend/channels/integration_inbox.py`, `backend/api/channels.py`), registry `integrations/registry.json`,
  servers `integrations/servers/{gmail,outlook,imap,discord}/index.js` (npm deps installed, all four start).
- **Gmail is LIVE**: IRIS ships its own Google OAuth client ID (registry, public); the secret is in the owner's
  keyring (for distribution: `GOOGLE_CLIENT_SECRET` at build time, never git). Owner signed in; server running,
  8 tools.

### Models surface
- `components/dashboard/ModelsSurface.tsx`: folder line (change / default), local list, Hugging Face Hub:
  newest from labs + popular (`/api/models/hf/discover`), whole-Hub GGUF search with paging, filters (fits GPU /
  GPU + RAM / any, type, sort, hide gated), est size per quant, "on disk" marks. Backend in `backend/main.py`
  (`/api/models/folder`, `/api/models/hf/*`); saved folder applied at start (`backend/agent/local_model_manager.py`).

## 2. Left to do

Owner actions:
1. Telegram: rotate the token pasted in chat (@BotFather `/revoke`), save the new one, "find my chat", live-test
   alerts + two-way.
2. Discord: create the bot (token, Application ID, intents Message Content + Server Members), turn on, invite,
   allow yourself; live-test tools, two-way, channel topics. Discord ALERTS go to a channel id (card gives no hint
   how to find one - small UX follow-up); no DM-to-owner alert path.
3. Gmail for OTHER users: pick path A (gmail.send only + IMAP app password; verification, no CASA) or B (full
   scopes; verification + yearly paid CASA). Today IRIS asks readonly + send + modify (= B). Consent screen in
   Testing mode = only listed test users (max 100). Add `GOOGLE_CLIENT_SECRET` to the packaging step.
4. Outlook: Microsoft app registration (client id); review rules not checked.

Not built: Telegram ACCOUNT login (MTProto stub; needs telethon + my.telegram.org api id); inbound mail -> alerts;
HF token in-app for gated models; Discord allow list per server.

Not live-tested: Outlook / IMAP / Discord with real accounts; a real remote (Streamable HTTP) MCP server.

Test gaps / decisions: Jest did not finish on this disk (frontend relies on tsc); `test_oracle_tool_hints_contract`
fails on committed code too (wants DELEGATE/NONE hints the registry omits on purpose) - owner decision;
alert_triage live rows wait for owner verdicts; Oracle slice bands still abstract for non-technical users;
`mcp_search` matches loosely (owner approves every add).

## 3. Learned (keep)
- Most defects were the SAME class: a loader returns a dataclass / object where the caller expects a dict
  (`MCPServerConfig.get`, `OAuthConfig.get`, `CredentialPayload` dropping unknown keys, `save()` calling `to_dict`
  on a dict). Read both sides of a boundary before trusting it.
- A green unit suite hid a fully dead MCP layer (nothing connected, nothing saved, every sign-in crashed). Only a
  real process + a real account found it: run the thing.
- Background lanes outlive test fixtures: a test alert's triage wrote the real `data/notifications.json`
  (fixed in `backend/tests/conftest.py`).
- The d1 backend cuts option text at 120 chars; a long option line silently loses its examples.
- A full `consumer_enforcement_report.py --write` re-measures every consumer; use `--only`.
- The detached backend cannot open a visible window: open URLs with `os.startfile` (default browser). Google blocks
  OAuth inside embedded app browsers.
- MCP servers must not answer notifications; SDK servers refuse requests before `notifications/initialized`.
- A user pasting the client ID into the secret field gives `invalid_client`; validate input shape at the edge.

## 4. Tests added
`backend/tests/contract/test_alert_triage_contract.py`, `test_integrations_mcp_contract.py`,
`test_mcp_builder_contract.py` (fixtures `backend/tests/fixtures/echo_mcp.py`, `strict_mcp.py`); guards proven to
fail on the old state where noted in each commit.
