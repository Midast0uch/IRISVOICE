# Oracle tab redesign + app notifications — implementation plan

Date: 2026-11-30. Design: `docs/plans/2026-11-30-oracle-tab-design.md` (approved).
Owner addition (2026-11-30): **however a new job surfaces, it must be part of notifications, and
notifications must work in the app** — the panel is built in the chat view and the dashboard,
the backend is not.

## Findings that shape the plan (checked 2026-11-30)

- UI: `components/chat/NotificationsPanel.tsx` (rows, clear all, grant/deny for `permission`,
  progress for `task`); bell + badge in `components/chat/ChatHeader.tsx`; the dashboard takes
  props only. Row shape (`components/chat-view.tsx:72-80`): `id, type ('alert'|'permission'|
  'error'|'task'|'completion'), title, message, timestamp, read, progress?`.
- Two separate copies of the state (`chat-view.tsx` and `dashboard-wing.tsx`); the only rows
  are two client-made notices ("Copied to clipboard", "File ready"). No hook, store or REST.
- Backend: nothing produces rows. `iris_gateway.py` sends `{"type": "notification", payload:
  {text}}` twice (audio test) and the frontend drops it (no case). `notification_response`
  (grant/deny) IS handled (`iris_gateway.py:6717`).
- Push from any thread: `memory_live._ws_send` peeks at the gateway's loop and ws manager and
  broadcasts (`run_coroutine_threadsafe(ws.broadcast(msg), loop)`).
- Frontend dispatch: `hooks/useIRISWebSocket.ts` `switch (type)`; `memory_event` is forwarded
  as a window event (`iris:ws_message`), the pattern to follow.
- No OS-level notification: Tauri has no notification plugin (adding one is a cargo dependency:
  ask first). Out of this build.

## Wave 1 — notifications that work

DONE = a notification produced in the backend appears in the panel of BOTH the chat view and
the dashboard, survives a reload, can be marked read and cleared, and the bell's count is right.

1. `backend/notifications.py` (one module):
   - `notify(kind, title, message, *, link=None, key=None) -> dict|None` — `kind` in the UI's
     closed set (alert, error, task, completion; `permission` stays with PermissionCard);
     `key` dedupes (a second notify with the same key is a no-op); never raises, never blocks
     (the file write runs on `lane("notifications")`).
   - Store: `data/notifications.json`, newest first, capped at 200 rows, atomic temp + rename,
     one writer (the lane). Loaded once, lazily.
   - Push: `{"type": "notification:new", "payload": row}` through the memory_live sender
     (made public as `memory_live.ws_broadcast`, one sender for both).
   - `list_rows(limit)`, `mark_read(ids|None)`, `clear()`.
2. `backend/api/notifications.py`: `GET /api/notifications?limit=`, `POST /api/notifications/read
   {ids?}` (none = all), `POST /api/notifications/clear`; router registered where the memory
   router is.
3. The gateway's two `{"type": "notification"}` sends go through `notify()` (kind alert).
4. Frontend: `lib/notifications/store.ts` — one store (useSyncExternalStore): loads
   `GET /api/notifications` once, appends on the window event `iris:notification`, `markAllRead`,
   `clear`, `addLocal` (the two client notices stay local, not persisted). `useIRISWebSocket`
   gets a `notification:new` case that dispatches `iris:notification`. `chat-view.tsx` and
   `dashboard-wing.tsx` read the store instead of their own `useState` copies. A row with a
   `link` is clickable: `memory:` links open the memory surface at that focus
   (`setMemoryFocus` / the `open_memory` card action path).
5. Tests: `contract/test_notifications_contract.py` (dedupe by key, cap 200, persistence across a
   reload of the module, read/clear, push message shape, never raises when no client); a jest
   test for the store (load, append on event, mark read, clear).

## Wave 2 — Oracle backend (design sections 4, 5, 5b)

1. `surface_queries`: the paging reader (`rowid` pages of 3000, stop at the window edge, cap
   20,000); `hours` (24 bins per cohort), `today`; `oracle_decisions(consumer, from, to)`.
2. `/api/memory/oracle`: `hours`, `today`, `ready`/`ready_why`, `eta`, `jobs`, `word`.
   Declarations gain `plain`; `ORACLE_JOBS` order exported.
3. `GET /api/memory/oracle/decisions`.
4. User labels: table `oracle_user_labels` via `db.app_write`; `POST /api/memory/oracle/label`
   and `/label/undo`; the report reads them as `label_source = "user"` (own cohort).
5. Owner switch: `data/oracle_owner_switch.json`; `_owner_allow_list` = env UNION file (mtime
   cache); `POST /api/memory/oracle/switch` with the READY check re-run on the server.
6. **Oracle notifications** (owner): one check `oracle_watch()` on a lane at backend start and
   every 10 minutes (two small file reads + the declarations; never on the answer path):
   - a declared consumer not in `data/oracle_known_consumers.json` -> `notify("alert",
     "New Oracle job: <word>", "<job question>. It starts watching.", link="memory:oracle:<id>",
     key="oracle:new:<id>")`. The first run seeds the file silently (no flood of old jobs).
   - a consumer that becomes READY -> `notify("alert", "<word> is ready to decide", ...,
     key="oracle:ready:<id>:<stamp>")`.
   - an owner switch on/off -> `notify("completion", ...)`.
   Deep link `oracle:<id>` in `focusRef`: Oracle lens, that sector focused.
7. Tests: one contract test per design rule (section 8 of the design).

## Wave 3 — the iris (design sections 2, 3)

Rungs (`uSecGap`, banded `ft`), state colours from `acts.mode`, tick ring (SVG layer), hour
column, replay into the pupil, decision card with right/wrong, sector card ETA + switch,
pupil card savings, stats corner totals, birth state, groups/words from the API; remove
`#orclist` and the hard-coded `JOB_ORDER` / `ORACLE_PLAIN`.

## Wave 4 — docs and the live check

`MEMORY-INTERFACE.md` §3.6, `oracle.md` §4.6 / §11.1, PROGRESS Standards row for the read cost.
Live: backend + frontend, a short web/browser eval, then: ticks, a replay, a label, a switch
on/off cycle on a test consumer, a forced "new job" notification in both panels.

## Not this

OS notifications (cargo dependency - ask), permission rows in the panel (PermissionCard owns
them; a second place to answer would race it), user labels feeding the bar, suggesting jobs.
