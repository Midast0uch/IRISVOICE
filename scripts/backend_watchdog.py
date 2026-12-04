"""Keep the backend alive: restart it when the process dies OR hangs.

WHY (measured 2026-11-02/03): the backend dies with a native access violation
(0xC0000005, exit code 3221225477) under heavy write traffic. The crash has
no Python traceback: the faulting thread is native (the writer thread inside
iris_core.dll), so the only recovery is a restart. Five deaths cost five
traffic batches.

WHAT IT DOES: it watches the pid file that iris_process_manager.py writes and
restarts the service when the process is gone.

THE HANG CASE (added 2026-11-05, measured the same day). A dead pid is not the
only failure. Under a long paced traffic run the backend stopped answering
while its process stayed ALIVE: /health returned 503 (the TTS readiness gate)
and never recovered, so the eval harness's preflight failed every task with
"backend is not answering on http://127.0.0.1:8090". 36 of 52 tasks were lost
that way, and this watchdog did nothing because the pid was alive. The TTS
worker normally reloads itself after its own crash and the backend stays
healthy (measured 2026-11-03 03:52-03:56), so a TRANSIENT 503 must still be
tolerated - restarting on one would kill healthy cold boots, which measured
12.4s to 292.4s to reach /health 200.

So the rule is PERSISTENCE, not the status code: a non-200 health answer for
PERSISTENT_POLLS consecutive polls (default 12 x 30s = 360s, deliberately
longer than the slowest cold boot ever measured here) restarts the service.
Any 200 resets the streak. The streak is logged on every change so a hang is
visible in the log instead of inferred.

THE KEEPER (2026-12-02, docs/plans/2026-12-02-self-heal-keeper-design.md step 1). Owner decision: after any
crash the agent CONTINUES, always. So the old "one health-restart per pid, then a human should look" stop is gone:
every death or hang is restarted, with a growing wait (BACKOFF_S) so a crash loop cannot burn the machine. Each
restart writes ONE record, KEEPER_DIR/last_exit.json (when, why, which pid, its log, the crash-trace tail, the code
version); the backend reads it at start and raises a notification (backend/notifications.notify_keeper_restart).
It stays small: standard library only, a Windows API liveness check instead of a tasklist process per poll, and the
.iris-logs folder kept to a budget (LOG_KEEP newest files per service; it held 1,560 files / 5.7 GB).

USAGE:
    python scripts/backend_watchdog.py            # run in the foreground
    python scripts/backend_watchdog.py --once     # one check, then exit
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PID_DIR = REPO_ROOT / ".iris-pids"
BACKEND_PID = PID_DIR / "backend.pid"
MANAGER = REPO_ROOT / "scripts" / "iris_process_manager.py"
PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
POLL_S = 30.0
LOG_DIR = REPO_ROOT / ".iris-logs"
LOG_KEEP = int(os.environ.get("IRIS_KEEPER_LOG_KEEP", "20"))
CRASH_LOG = REPO_ROOT / "logs" / "crash_traceback.log"
# Where the keeper's own records live: on the SSD next to the app store when D:\IRIS exists.
KEEPER_DIR = Path(os.environ.get("IRIS_KEEPER_DIR") or (
    r"D:\IRIS\keeper" if Path(r"D:\IRIS").is_dir() else str(REPO_ROOT / "data" / "keeper")))
# Wait before restart N within RESTART_WINDOW_S: 0 s, 30 s, 2 min, then 10 min each - never "give up".
BACKOFF_S = (0, 30, 120, 600)
RESTART_WINDOW_S = 600
# Consecutive non-200 health polls before a restart. 12 x 30s = 360s. The
# slowest cold boot measured on this machine reached /health 200 in 292.4s, so
# 360s leaves ~68s of margin over a legitimate boot while still cutting a hang
# off in six minutes instead of never.
PERSISTENT_POLLS = int(os.environ.get("IRIS_WATCHDOG_PERSISTENT_POLLS", "12"))
HEALTH_URL = os.environ.get(
    "IRIS_WATCHDOG_HEALTH_URL", "http://127.0.0.1:8090/health")


def _pid_alive(pid: int) -> bool:
    """True when the pid exists and has not exited. Windows: OpenProcess + GetExitCodeProcess (no child process);
    elsewhere / on an API failure: the old tasklist query."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            try:
                code = ctypes.c_ulong()
                ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
                return bool(ok) and code.value == 259  # STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        except Exception:  # noqa: BLE001 - fall through to tasklist
            pass
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True, timeout=20,
        ).stdout
    except Exception:
        return False
    return str(pid) in out


def _read_pid() -> int:
    try:
        return int(BACKEND_PID.read_text(encoding="utf-8").strip())
    except Exception:
        return 0


def _restart(reason: str) -> bool:
    """Restart the backend through the manager (it owns the pid file)."""
    env = dict(os.environ)
    # The Oracle sample fraction must survive the restart: the calibration
    # traffic needs the sampled consumers to record rows.
    env.setdefault("IRIS_ORACLE_SAMPLE_FRACTION", "0.5")
    # the .venv Python, never "python" on PATH: only .venv has sqlcipher3 for the encrypted app store
    cmd = [str(PYTHON), str(MANAGER), "start", "--detach", "backend", "--",
           str(PYTHON), "scripts/start-backend.py"]
    print(f"[watchdog] restarting the backend ({reason})", flush=True)
    try:
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env,
                              capture_output=True, text=True, timeout=180)
    except Exception as exc:  # noqa: BLE001 - a failed restart must not kill the watchdog
        print(f"[watchdog] restart failed: {exc!r}", flush=True)
        return False
    if proc.returncode != 0:
        print(f"[watchdog] restart returned {proc.returncode}: "
              f"{(proc.stderr or proc.stdout or '')[-300:]}", flush=True)
        return False
    print("[watchdog] restart requested", flush=True)
    return True


def _tail(path: Path, nbytes: int = 2000) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, path.stat().st_size - nbytes))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _write_exit_record(pid: int, why: str, attempt: int, wait_s: int) -> None:
    """KEEPER_DIR/last_exit.json - the one crash record the backend and the agent read. Never raises."""
    try:
        logs = sorted(LOG_DIR.glob(f"backend-*pid{pid}.log"), key=lambda f: f.stat().st_mtime) if pid else []
        if not logs:  # the log is named after the launcher's pid, not always the tracked one: the newest log then
            logs = sorted(LOG_DIR.glob("backend-*.log"), key=lambda f: f.stat().st_mtime)[-1:]
        try:
            head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(REPO_ROOT),
                                  capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:  # noqa: BLE001
            head = ""
        rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "pid": pid, "why": why, "restart": attempt,
               "wait_s": wait_s, "log": str(logs[-1]) if logs else "", "log_tail": _tail(logs[-1], 1500) if logs else "",
               "crash_trace_tail": _tail(CRASH_LOG, 1500), "git_head": head, "notified": False}
        KEEPER_DIR.mkdir(parents=True, exist_ok=True)
        tmp = KEEPER_DIR / "last_exit.json.tmp"
        tmp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
        os.replace(tmp, KEEPER_DIR / "last_exit.json")
    except Exception as exc:  # noqa: BLE001 - a record never stops a restart
        print(f"[keeper] exit record not written: {exc!r}", flush=True)


def _prune_logs() -> None:
    """Keep the newest LOG_KEEP files per service prefix (backend-, frontend-, ...). Never raises."""
    try:
        groups: dict = {}
        for f in LOG_DIR.glob("*.log"):
            groups.setdefault(f.name.split("-", 1)[0], []).append(f)
        removed = 0
        for files in groups.values():
            files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
            for old in files[LOG_KEEP:]:
                try:
                    old.unlink()
                    removed += 1
                except OSError:
                    pass  # a log still open by its process stays
        if removed:
            print(f"[keeper] log budget: removed {removed} old log files", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[keeper] log budget skipped: {exc!r}", flush=True)


COMMAND_POLL_S = 2.0
FRONTEND_CMD = ["npm", "run", "dev"]


def _take_command() -> "dict | None":
    """The agent's request (scripts/keeper_request.py), or None. Moved to command.done once read."""
    path = KEEPER_DIR / "command"
    try:
        cmd = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        print(f"[keeper] unreadable command ({exc!r}) - dropped", flush=True)
        cmd = None
    try:
        os.replace(path, KEEPER_DIR / "command.done")
    except OSError:
        pass
    return cmd


def _run_command(cmd: dict) -> None:
    """Restart what the agent asked for. Never raises."""
    target, reason = cmd.get("target"), str(cmd.get("reason") or "")
    try:
        if cmd.get("action") != "restart" or target not in ("backend", "frontend"):
            print(f"[keeper] refused command {cmd}", flush=True)
            return
        print(f"[keeper] agent asked: restart {target} ({reason})", flush=True)
        subprocess.run([str(PYTHON), str(MANAGER), "stop-named", target], cwd=str(REPO_ROOT),
                       capture_output=True, text=True, timeout=120)
        if target == "backend":
            _write_exit_record(_read_pid(), f"restart requested by the agent: {reason}", 0, 0)
            _restart(f"requested by the agent: {reason}")
        else:
            subprocess.run([str(PYTHON), str(MANAGER), "start", "--detach", "frontend", "--", *FRONTEND_CMD],
                           cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=180)
    except Exception as exc:  # noqa: BLE001 - a bad command never kills the keeper
        print(f"[keeper] command failed: {exc!r}", flush=True)


def _sleep_watching_commands(seconds: float) -> bool:
    """Sleep up to ``seconds``, acting on an agent command as soon as it lands (True when one ran), and waking at once
    when the backend process dies - a cheap WinAPI check every 2 s, so a crash is seen in ~2 s, not up to POLL_S
    (measured 2026-12-02: 17 s of a 1 min 42 s recovery was waiting for the next 30 s poll)."""
    end = time.time() + seconds
    pid = _read_pid()
    while time.time() < end:
        cmd = _take_command()
        if cmd:
            _run_command(cmd)
            return True
        if pid and not _pid_alive(pid):
            return False   # back to the loop: it sees the dead pid and restarts now
        time.sleep(COMMAND_POLL_S)
    return False


def _health() -> str:
    """The backend's health answer: "ok", "starting" (503) or "down" (no
    answer at all). Never raises - a watchdog that can crash is not a
    watchdog."""
    # http.client, not urllib.request: urllib pulls in email/ssl/mimetypes for nothing - the keeper must stay small
    # (measured 2026-12-02: 25.3 MB with urllib). Same answer: 200 ok, 503 starting, nothing = down.
    try:
        import http.client
        from urllib.parse import urlsplit

        u = urlsplit(HEALTH_URL)
        conn = http.client.HTTPConnection(u.hostname or "127.0.0.1", u.port or 80, timeout=10)
        try:
            conn.request("GET", u.path or "/")
            resp = conn.getresponse()
            code = resp.status
            body = resp.read(4096).decode("utf-8", "replace")
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - any failure is "down"
        return "down"
    if code == 503:
        return "starting"
    if code == 200:
        return "ok"
    # A 503 body carries {"status":"starting","tts":{"status":"loading"}}; any
    # other non-200 is still "not ready", which the persistence rule treats the
    # same way.
    try:
        if json.loads(body).get("status") == "starting":
            return "starting"
    except Exception:  # noqa: BLE001 - an unreadable body is still non-200
        pass
    return "starting"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--once", action="store_true",
                    help="check once, restart if the backend is gone, then exit")
    args = ap.parse_args()

    streak = 0
    last = ""
    restarts: list = []  # times of recent restarts, for the back-off

    def keep(pid: int, why: str) -> None:
        """Record why, wait the back-off, restart. Always - the agent continues (owner decision 2026-12-02)."""
        now = time.time()
        restarts[:] = [t for t in restarts if now - t < RESTART_WINDOW_S]
        wait_s = BACKOFF_S[min(len(restarts), len(BACKOFF_S) - 1)]
        _write_exit_record(pid, why, len(restarts) + 1, wait_s)
        if wait_s:
            print(f"[keeper] restart {len(restarts) + 1} in {RESTART_WINDOW_S // 60} min - waiting {wait_s}s",
                  flush=True)
            time.sleep(wait_s)
        restarts.append(time.time())
        _restart(why)

    _prune_logs()
    while True:
        pid = _read_pid()
        if pid and not _pid_alive(pid):
            keep(pid, f"pid {pid} is gone")
            streak = 0
        elif not pid:
            print("[watchdog] no backend pid file yet", flush=True)
        elif pid:
            # The pid is alive: is it actually SERVING? A live process that
            # answers 503 forever is the hang this branch exists for.
            state = _health()
            if state == "ok":
                if streak:
                    print(f"[watchdog] health recovered after {streak} "
                          f"non-200 polls", flush=True)
                streak = 0
            else:
                streak += 1
                if state != last or streak in (1, PERSISTENT_POLLS):
                    print(f"[watchdog] health={state} streak={streak}"
                          f"/{PERSISTENT_POLLS} (pid {pid} alive)", flush=True)
                if streak >= PERSISTENT_POLLS:
                    # a hung backend is stopped first (its port and models must be free for the new one)
                    subprocess.run([str(PYTHON), str(MANAGER), "stop-named", "backend"], cwd=str(REPO_ROOT),
                                   capture_output=True, text=True, timeout=120)
                    keep(pid, f"pid {pid} alive but health={state} for {streak} polls (~{streak * POLL_S:.0f}s)")
                    streak = 0
            last = state
        if args.once:
            return 0
        if _sleep_watching_commands(POLL_S):
            streak = 0   # a requested restart is not a hang


if __name__ == "__main__":
    sys.exit(main())
