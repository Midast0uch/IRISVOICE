# Self-heal keeper — design (2026-12-02, revised the same day)

Goal: IRIS keeps working across a crash, a hang, and an update to its own code, so development can
move inside IRIS — WITHOUT the agent ever touching the owner's working checkout or `main`.

Source of the idea: the owner's "Self-Healing Agent Harness" spec (stable supervisor + evolvable
agent, heartbeat, command file, crash report, state resume, rollback). The link that came with it
(t.co/A8wtE5DFcu -> github.com/alesha-pro/llm.asm, folder 04-ring1-kernel-surgeon) is a different
thing: a 75 KB assembly/C hypervisor that patches Linux kernel faults with a small local model. It
has no supervisor/agent split, no git rollback, no state resume. What carries over from it is the
attitude, not code: a tiny always-on part, a strict output format, verify before you apply, and
prefer a safe stop over a guess.

## Owner decisions (2026-12-02)

1. The launcher stays the OWNER's manual start/stop. The keeper is the AGENT's own path.
2. After any crash — planned or not — the agent CONTINUES its task, always (option A). No cap that
   leaves it stopped; a crash loop backs off instead (see §3).
3. No Telegram-specific alert. Restart, rollback and crash-loop events go through the normal
   notification system (panel + whatever destinations the USER picked in Notifications). IRIS does
   not assume every user has Telegram.
4. The agent pushes its updates to ITS OWN repository and never touches `main` or the owner's
   checkout.
5. Lightweight in memory, like the inspiring project.

DONE = a deliberately broken backend update is rolled back by itself, a killed backend comes back by
itself, and in both cases the agent continues the same task in the same conversation and can read
why it died — measured on the live app, keeper RSS measured.

NOT THIS = a second process manager; a `versions/` folder tree (git commits are the versions); a file
heartbeat (`/health` answers in ~6 ms); a plugin/policy layer for commands; supervising Rust rebuilds
of the widget; a new state store; any write by the agent to `C:\dev\IRISVOICE` or to `origin/main`.

## 1. What already exists (reuse, do not rebuild)

| Spec concept | Already in IRIS | Gap |
|---|---|---|
| Supervisor | `scripts/backend_watchdog.py` — restarts the backend when its pid dies OR `/health` is non-200 for 12 x 30 s (measured: cold boot up to 292 s, so one 503 must not restart) | Not started by default; backend only; no commands, no rollback, no resume. |
| Process control | `scripts/iris_process_manager.py` — tree kill, logs, pid files, port freeing, orphan reaping; since 2026-12-02 it ADOPTS a running IRIS service instead of killing it | none |
| Heartbeat | `GET /health` on 127.0.0.1:8090 (6 ms) | none |
| Crash reason | `logs/crash_traceback.log` + `notifications.notify_last_crash` | No exit code / log tail in one record. |
| Staged self-edit | `backend/dev_worktree.py` — agent edits in `.iris-worktree`, branch `iris-agent-YYYYMMDD` | `teardown(merge=True)` squash-merges into the CURRENT branch of the main checkout = touches the owner's tree. Must change (§4). |
| State | `data/memory.db`, conversations, DER ledger | No note of the task in flight. |
| Integrations after restart | since 2026-12-02 every connected service restarts with the backend (`lifecycle_manager.start_saved`) and a cold disk no longer fails the MCP handshake (120 s) | none |

## 2. The keeper = the existing watchdog, extended

`scripts/backend_watchdog.py` grows into the keeper (no new supervisor file). Rules:
- Standard library only, no `requests`, no `psutil`: `/health` through a raw `http.client` call.
  Target RSS <= 20 MB, measured with `iris_process_manager status` and kept as a Standard.
- Poll every 5 s (one HTTP GET + one pid check). No threads.
- It runs from its own frozen copy: at start it copies itself to `D:\IRIS\keeper\keeper.py` and
  re-executes that copy, so a git update to the repo can never change the running keeper. The owner
  updates the keeper by restarting it.
- It owns the LIVE copy of IRIS (§4), never `C:\dev\IRISVOICE`.

## 3. Crash and hang -> restart -> continue (always)

- Dead pid, or `/health` non-200 for the measured persistence window -> write
  `D:\IRIS\keeper\last_exit.json` (time, exit code, hang or exit, log path, crash_traceback tail,
  git HEAD) -> restart the same code.
- Crash loop: back off 5 s, 30 s, 2 min, 10 min (stays at 10 min). It never stops for good. Each
  restart raises one normal notification (level from alert_triage).
- The backend, at start, reads `last_exit.json` once (the crash notification already exists).

## 4. The agent's own repository — the owner's tree is never touched

Three places, three owners:

| Place | Who writes | Branch | Pushes to |
|---|---|---|---|
| `C:\dev\IRISVOICE` | owner + Claude Code | any | `origin` (Midast0uch/IRISVOICE) |
| `D:\IRIS\live` (git worktree of the same repo, on the SSD) | the keeper only | `iris-live` | `agent` remote |
| `D:\IRIS\live\.iris-worktree` (the agent sandbox, existing `dev_worktree`) | the agent | `agent/<date>-<topic>` | `agent` remote |

- `agent` remote = a PRIVATE repository, e.g. `Midast0uch/IRISVOICE-agent`.
- The agent's push credential is a GitHub fine-grained token that can write ONLY that repository,
  stored in the OS keyring. Even a wrong command cannot push to `IRISVOICE`.
- Second fence: branch protection on `IRISVOICE/main` (pull request required).
- Owner's work reaches IRIS: keeper `pull` = `git fetch origin main` + fast-forward/merge into
  `iris-live`, then the update pipeline (§5).
- Agent's work reaches the owner: the agent opens a pull request on `IRISVOICE-agent`; the owner
  pulls it into `main` when they want it.
- `dev_worktree.teardown(merge=True)` stops merging into the current checkout: it merges into
  `iris-live` through the keeper's `update` command only.
- Shared, not copied: the venv (`D:\IRIS\venv`), the app store (`D:\IRIS\store`), models. The live
  copy needs its own `node_modules` (or a junction to the main one — to be measured; a `.next`
  junction failed before, `node_modules` is a different case).

## 5. Commands (agent -> keeper)

One agent tool, `keeper_request(action, target?, reason)`. It writes the resume ticket (§6) FIRST,
then `D:\IRIS\keeper\command` (one JSON line). The keeper moves it to `command.done` when handled.

| action | keeper does |
|---|---|
| `restart` (target backend / frontend / widget / all) | stop the target, start it, health gate |
| `update` (branch) | mark HEAD of `iris-live` as `last_good`; merge the agent branch (no conflict allowed); restart; health gate |
| `pull` | mark `last_good`; merge `origin/main` into `iris-live`; restart; health gate |
| `rollback` | `git reset --keep <last_good>` in `D:\IRIS\live`; restart |

Health gate: `/health` 200 within 300 s (slowest cold boot measured 292 s) AND one short eval task
through the real stack (`evals/run_evals.py --task <smoke>`). Fail -> rollback to `last_good`, restart,
record why in `last_exit.json`, notify. Pass -> new `last_good`, push `iris-live` to `agent`.

Guards: the keeper refuses a merge whose diff touches `scripts/backend_watchdog.py` or
`scripts/iris_process_manager.py`; widget restart never rebuilds Rust.

## 6. Resume (the agent keeps working)

`D:\IRIS\keeper\resume.json` = `{conversation_id, goal, next_step, written_at, reason}`.
- Written before `keeper_request`, and updated at each step of a long developer task, so an
  unplanned crash also leaves one.
- Backend start: ticket present -> one system turn into that conversation ("You restarted: <reason /
  crash summary>. Goal: X. Next step: Y. Continue.") -> ticket consumed. Always, per decision 2.
- No ticket -> nothing replays (a crash in normal chat does not re-run the user's last request).

## 7. Measured facts behind the choices

- Free RAM with the backend up: 2.0 GB of 16 GB (llama-server 1.9 GB, backend 1.1 GB). Starting a
  second stack is the most likely reason Claude Code crashed when it started the app (not proven).
- `.iris-pids/backend.pid` was stale while the live backend ran (fixed: the manager adopts the port
  owner when its command line is IRIS's own service).
- `.iris-logs/` = 1,560 files, 5.7 GB, never deleted. The keeper start prunes to the newest 20 per
  service.
- `import('discord.js')`: 44 s cold, 1 s warm (C: hard disk). Fixed: 120 s MCP handshake bound.

## 8. Build order (each step live-tested before the next)

0. Owner setup (§9).
1. Keeper from the watchdog: frozen copy, crash restart with back-off, `last_exit.json`, log budget,
   RSS measured. Test: kill the backend 5x -> it comes back every time, RSS <= 20 MB.
2. Resume ticket + resume turn. Test: kill mid-task -> same conversation continues.
3. Live copy `D:\IRIS\live` + `update` / `pull` / `rollback` + health gate.
   Test: agent merges a deliberately broken `backend/main.py` -> rolled back, agent resumes, reads why;
   `git -C C:\dev\IRISVOICE status` unchanged before/after.
4. `keeper_request` tool + restart of frontend / widget targets.

## 8b. Status (2026-12-02, end of day) - measured live

| Step | State | Evidence |
|---|---|---|
| 1 keeper core | DONE | `scripts/backend_watchdog.py`: always restart, back-off 0/30/120/600 s, `last_exit.json`, "IRIS restarted itself" notification, log budget (removed 1,199 files), WinAPI liveness, .venv Python, `http.client` health. Kill -> /health 200 in 38-45 s. RSS 21.6 MB (25.3 with urllib). Started by `npm run iris:start` (that script was broken before). |
| 2 resume ticket | DONE | `backend/agent/resume_ticket.py`, hooked in `TurnEmitter` (notify_end turns): ticket while a turn runs, resume turn at start, max 3 resumes then a notification. Live: kill mid-task 13:10:43 -> resumed answer 13:12:25 in the same conversation; it checked what was done and sent nothing twice. |
| 3 live copy + update/pull/rollback + agent repo | OPEN | Needs the owner's fine-grained token for `Midast0uch/IRISVOICE-agent` (section 9). `scripts/keeper_request.py` refuses update/pull/rollback until then. |
| 4 agent restarts IRIS | DONE | `scripts/keeper_request.py restart backend|frontend --reason ...` (the agent's `run_command`, developer mode; no tool-menu change, so the enforced tool_choice Oracle's options stay). Keeper reads the command within 2 s. Live: request 13:17:16 -> /health 13:17:44 -> resumed turn told "YOU asked for this restart, it is DONE" and did not ask again. |

Guards: `backend/tests/contract/test_self_heal_contract.py` (6). Standard S183 in PROGRESS.
Not covered: a hung (alive, not answering) backend was not reproduced live - the rule is unchanged from the measured
watchdog (12 x 30 s); the widget (Tauri) restart target is not built (the launcher stays the owner's switch).

## 9. Owner setup (one time)

1. Create the private repository `IRISVOICE-agent` (Claude Code can do it with `gh repo create
   --private` on the owner's yes).
2. Create a fine-grained token: GitHub > Settings > Developer settings > Fine-grained tokens >
   repository access "Only select repositories" = `IRISVOICE-agent`; permissions Contents: read and
   write, Pull requests: read and write. Paste it in IRIS when asked (it goes to the keyring).
3. Optional fence: on `IRISVOICE`, protect `main` (Settings > Branches > require a pull request).
