"""Project ports: listeners, run commands, the port map and the preview check
(REQ-6 AC3-AC3c, T2.4/T2.4b, design.md C9).

Plain picture: for each connected project IRIS keeps a switchboard - which ports
the project's processes listen on, which commands start it, and which part talks
to which (frontend -> api -> db). IRIS stops only what IRIS started; a port held
by another program is shown as "in use by <process>", never killed.

The preview check (C9): a port may be previewed only when it belongs to a
connected project (a listener of the project's processes or a job IRIS started
for it). The hub then frames ``http://127.0.0.1:<port>/`` directly - its own
origin, so no app cookie or key can reach it - and the general proxy's egress
guard (backend/proxy/egress_guard.py) stays exactly as it is.

Every function here is blocking (psutil, file reads, a socket probe): callers run
it in a worker thread.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

logger = logging.getLogger(__name__)

LOG_LINES = 500          # per job, ring buffer
JOBS_MAX = 32            # IRIS-started dev servers at once
_RUN_SCRIPT_NAMES = ("dev", "start", "serve", "preview")
_URL_PORT = re.compile(r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0)[:](\d{2,5})")
_FLAG_PORT = re.compile(r"(?:--port[ =]|-p )(\d{2,5})")
_ENV_PORT = re.compile(r"^\s*([A-Z0-9_]*PORT)\s*=\s*['\"]?(\d{2,5})", re.M)
_ENV_URL = re.compile(r"^\s*([A-Z0-9_]*(?:URL|HOST|API|BACKEND|DATABASE)[A-Z0-9_]*)\s*=\s*['\"]?([^'\"\s#]+)", re.M)
_COMPOSE_PORT = re.compile(r"[\"']?(\d{2,5}):(\d{2,5})[\"']?")
_WELL_KNOWN = {5432: "postgres", 3306: "mysql", 6379: "redis", 27017: "mongodb", 5173: "vite",
               3000: "web", 8000: "api", 8080: "web", 4200: "angular", 9000: "web"}


def _under(path: Optional[str], root: str) -> bool:
    if not path:
        return False
    p = os.path.normcase(os.path.normpath(path))
    r = os.path.normcase(os.path.normpath(root))
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


class _Job:
    __slots__ = ("id", "project_id", "root", "name", "cmd", "proc", "started_at", "log", "exit_code")

    def __init__(self, project_id: str, root: str, name: str, cmd: str, proc: subprocess.Popen) -> None:
        self.id = f"job:{uuid.uuid4().hex[:10]}"
        self.project_id = project_id
        self.root = root
        self.name = name
        self.cmd = cmd
        self.proc = proc
        self.started_at = time.time()
        self.log: Deque[str] = deque(maxlen=LOG_LINES)
        self.exit_code: Optional[int] = None

    def info(self) -> Dict[str, Any]:
        code = self.proc.poll()
        if code is not None:
            self.exit_code = code
        return {"id": self.id, "project_id": self.project_id, "name": self.name, "cmd": self.cmd,
                "pid": self.proc.pid, "started_at": self.started_at,
                "running": code is None, "exit_code": self.exit_code}


class PortService:
    def __init__(self) -> None:
        self._jobs: Dict[str, _Job] = {}
        self._lock = threading.Lock()

    # ── listeners (AC3) ─────────────────────────────────────────────────────
    def listeners(self, root: str) -> List[Dict[str, Any]]:
        """Ports a process of this project listens on (cwd, exe or an argument under the root)."""
        import psutil

        out: Dict[int, Dict[str, Any]] = {}
        started = {j.proc.pid for j in self._jobs_for_root(root)}
        try:
            conns = psutil.net_connections(kind="inet")
        except Exception as exc:  # noqa: BLE001 - access denied on some systems: say so
            logger.warning("[ports] net_connections failed: %s", exc)
            return []
        for c in conns:
            if c.status != psutil.CONN_LISTEN or not c.laddr or not c.pid:
                continue
            port = c.laddr.port
            if port in out:
                continue
            try:
                proc = psutil.Process(c.pid)
                mine = c.pid in started or any(p.pid in started for p in proc.parents())
                if not mine:
                    try:
                        cwd = proc.cwd()
                    except Exception:  # noqa: BLE001 - access denied: try the command line
                        cwd = None
                    cmd = proc.cmdline()
                    mine = _under(cwd, root) or any(_under(a, root) for a in cmd if os.path.isabs(a))
                if mine:
                    out[port] = {"port": port, "pid": c.pid, "process": proc.name(),
                                 "address": c.laddr.ip, "started_by_iris": c.pid in started}
            except Exception:  # noqa: BLE001 - a process that exits mid-scan is skipped
                continue
        return sorted(out.values(), key=lambda x: x["port"])

    def holder_of(self, port: int) -> Optional[str]:
        """The process name holding a port (for "in use by <process>")."""
        import psutil

        try:
            for c in psutil.net_connections(kind="inet"):
                if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid:
                    return psutil.Process(c.pid).name()
        except Exception:  # noqa: BLE001
            return None
        return None

    # ── run commands (AC3) ──────────────────────────────────────────────────
    @staticmethod
    def run_commands(root: str, configured: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
        cmds: List[Dict[str, Any]] = [dict(c) for c in (configured or []) if c.get("name") and c.get("cmd")]
        names = {c["name"] for c in cmds}
        pkg = Path(root) / "package.json"
        if pkg.is_file():
            try:
                scripts = (json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {})
            except Exception:  # noqa: BLE001 - a broken package.json gives no commands
                scripts = {}
            for name in _RUN_SCRIPT_NAMES:
                if name in scripts and name not in names:
                    m = _FLAG_PORT.search(str(scripts[name]))
                    cmds.append({"name": name, "cmd": f"npm run {name}", "source": "package.json",
                                 "port": int(m.group(1)) if m else None})
        return cmds

    def _jobs_for_root(self, root: str) -> List[_Job]:
        with self._lock:
            return [j for j in self._jobs.values() if j.proc.poll() is None and _under(j.root, root)]

    def start(self, project_id: str, root: str, name: str,
              configured: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Start a KNOWN run command of the project (never a free command string)."""
        cmd = next((c for c in self.run_commands(root, configured) if c["name"] == name), None)
        if cmd is None:
            raise ValueError(f"unknown run command: {name}")
        with self._lock:
            live = [j for j in self._jobs.values() if j.proc.poll() is None]
            if len(live) >= JOBS_MAX:
                raise ValueError(f"too many running jobs ({JOBS_MAX}); stop one first")
            for j in live:
                if j.project_id == project_id and j.name == name:
                    return j.info()
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        proc = subprocess.Popen(cmd["cmd"], cwd=root, shell=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                creationflags=flags, text=True, encoding="utf-8", errors="replace")
        job = _Job(project_id, root, name, cmd["cmd"], proc)
        with self._lock:
            self._jobs[job.id] = job
            self._prune_locked()

        def _pump() -> None:
            try:
                for line in proc.stdout:  # type: ignore[union-attr]
                    job.log.append(line.rstrip("\n"))
            except Exception as exc:  # noqa: BLE001 - the reader ends with the process
                job.log.append(f"[iris] log reader stopped: {exc}")
            finally:
                try:
                    proc.stdout.close()  # type: ignore[union-attr]
                except Exception:  # noqa: BLE001
                    pass

        threading.Thread(target=_pump, daemon=True, name=f"iris-job-{job.id}").start()
        logger.info("[ports] started project=%s job=%s cmd=%s pid=%s", project_id, job.id, cmd["cmd"], proc.pid)
        return job.info()

    def _prune_locked(self) -> None:
        dead = [k for k, j in self._jobs.items() if j.proc.poll() is not None]
        for k in dead[: max(0, len(self._jobs) - JOBS_MAX)]:
            self._jobs.pop(k, None)

    def stop(self, job_id: str) -> Dict[str, Any]:
        """Stop a job IRIS started (its whole process tree). Anything else is refused."""
        import psutil

        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise ValueError(f"unknown job: {job_id} (IRIS stops only what it started)")
        if job.proc.poll() is None:
            try:
                parent = psutil.Process(job.proc.pid)
                for child in parent.children(recursive=True):
                    child.kill()
                parent.kill()
            except psutil.NoSuchProcess:
                pass
            try:
                job.proc.wait(timeout=5)
            except Exception:  # noqa: BLE001 - reported by info() as still running
                pass
        logger.info("[ports] stopped job=%s project=%s", job_id, job.project_id)
        return job.info()

    def jobs(self, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            return [j.info() for j in self._jobs.values()
                    if project_id is None or j.project_id == project_id]

    def logs(self, job_id: str, tail: int = 200) -> List[str]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise ValueError(f"unknown job: {job_id}")
        return list(job.log)[-max(1, min(tail, LOG_LINES)):]

    def job_pids(self, project_id: str) -> List[int]:
        with self._lock:
            return [j.proc.pid for j in self._jobs.values()
                    if j.project_id == project_id and j.proc.poll() is None]

    # ── port map (AC3, D7) ──────────────────────────────────────────────────
    @staticmethod
    def port_map(root: str) -> Dict[str, Any]:
        """Ports and links read from the project's own files (no execution)."""
        ports: Dict[int, Dict[str, Any]] = {}
        links: List[Dict[str, Any]] = []

        def _add(port: int, role: str, source: str) -> None:
            if 1 <= port <= 65535:
                ports.setdefault(port, {"port": port, "role": role, "source": source})

        rp = Path(root)
        env_files = [p for p in rp.glob(".env*") if p.is_file()][:8]
        for f in env_files + [p for sub in ("frontend", "backend", "web", "api", "client", "server")
                              for p in (rp / sub).glob(".env*") if p.is_file()][:8]:
            try:
                text = f.read_text(encoding="utf-8", errors="replace")[:65536]
            except OSError:
                continue
            owner = "frontend" if any(k in f.parent.name.lower() for k in ("front", "web", "client")) else \
                    "api" if any(k in f.parent.name.lower() for k in ("back", "api", "server")) else "app"
            for key, port in _ENV_PORT.findall(text):
                _add(int(port), owner, f"{f.name}:{key}")
            for key, url in _ENV_URL.findall(text):
                m = _URL_PORT.search(url) or re.search(r":(\d{2,5})(?:/|$)", url)
                if m:
                    target = int(m.group(1))
                    role = "database" if ("DATABASE" in key or target in (5432, 3306, 27017, 6379)) else "api"
                    _add(target, role, f"{f.name}:{key}")
                    links.append({"from": owner, "to_port": target, "source": f"{f.name}:{key}"})
        pkg = rp / "package.json"
        if pkg.is_file():
            try:
                scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}
                for name, cmd in scripts.items():
                    m = _FLAG_PORT.search(str(cmd))
                    if m:
                        _add(int(m.group(1)), "frontend", f"package.json:{name}")
                    elif name == "dev" and "vite" in str(cmd):
                        _add(5173, "frontend", "package.json:dev (vite default)")
                    elif name == "dev" and "next" in str(cmd):
                        _add(3000, "frontend", "package.json:dev (next default)")
            except Exception:  # noqa: BLE001
                pass
        for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
            f = rp / name
            if f.is_file():
                try:
                    for host, _ in _COMPOSE_PORT.findall(f.read_text(encoding="utf-8", errors="replace")[:65536]):
                        p = int(host)
                        _add(p, _WELL_KNOWN.get(p, "service"), name)
                except OSError:
                    pass
        # resolve "from": owner names -> the port of that role, when there is exactly one
        by_role: Dict[str, List[int]] = {}
        for p in ports.values():
            by_role.setdefault(p["role"], []).append(p["port"])
        resolved = []
        for ln in links:
            src = by_role.get(ln["from"]) or by_role.get("frontend" if ln["from"] == "app" else ln["from"])
            if src and len(src) == 1 and src[0] != ln["to_port"]:
                resolved.append({"from_port": src[0], "to_port": ln["to_port"], "source": ln["source"]})
        return {"ports": sorted(ports.values(), key=lambda x: x["port"]), "links": resolved}

    @staticmethod
    def probe(port: int, timeout: float = 0.8) -> Dict[str, Any]:
        """Is something answering HTTP on 127.0.0.1:port? (confirms the map live)"""
        import http.client

        t0 = time.perf_counter()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        try:
            conn.request("GET", "/")
            resp = conn.getresponse()
            return {"port": port, "answering": True, "status": resp.status,
                    "ms": round((time.perf_counter() - t0) * 1000, 1)}
        except Exception as exc:  # noqa: BLE001 - "not answering" is a state, not an error
            return {"port": port, "answering": False, "error": type(exc).__name__}
        finally:
            conn.close()

    # ── preview check (AC3b, AC3c, C9) ──────────────────────────────────────
    def preview_allowed(self, project_id: str, root: Optional[str], port: int) -> bool:
        """Loopback preview ONLY for a port of this connected project."""
        if not root or not (1 <= int(port) <= 65535):
            return False
        return any(l["port"] == int(port) for l in self.listeners(root))


_service: Optional[PortService] = None
_service_lock = threading.Lock()


def get_port_service() -> PortService:
    global _service
    with _service_lock:
        if _service is None:
            _service = PortService()
        return _service
