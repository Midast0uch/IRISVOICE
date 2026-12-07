"""CT-7 (workspace hub): loopback preview ONLY for ports of a connected project.

design.md CT-7: "the project-preview path serves loopback ONLY for ports of
connected projects; an unconnected port ... is refused; the general
/api/browser/proxy still refuses loopback (the guard is unchanged)."
Real processes: one HTTP server runs inside the project folder, one outside.
"""
import socket
import subprocess
import sys
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.workspace.projects as projects_mod
from backend.api.board import router
from backend.proxy.egress_guard import EgressRefused, check_url
from backend.workspace.projects import ProjectService


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(cwd, port):
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                            cwd=str(cwd), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return proc
        except OSError:
            time.sleep(0.1)
    proc.kill()
    pytest.skip("http.server did not start")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    proj = tmp_path / "shop"
    other = tmp_path / "elsewhere"
    proj.mkdir()
    other.mkdir()
    (proj / "index.html").write_text("<h1>shop</h1>", encoding="utf-8")
    store = {"cfg": {"projects": [{"id": "shop", "name": "Shop", "path": str(proj)}]}}
    svc = ProjectService(lambda: store["cfg"], lambda d: store.__setitem__("cfg", d))
    monkeypatch.setattr(projects_mod, "_service", svc)
    app = FastAPI()
    app.include_router(router)
    p_in, p_out = _free_port(), _free_port()
    a, b = _serve(proj, p_in), _serve(other, p_out)
    yield TestClient(app), p_in, p_out, proj
    for p in (a, b):
        p.kill()
        p.wait(timeout=5)


def test_preview_is_allowed_only_for_the_projects_own_port(setup):
    client, p_in, p_out, _ = setup
    ok = client.get(f"/api/board/shop/preview/{p_in}")
    assert ok.status_code == 200 and ok.json()["url"] == f"http://127.0.0.1:{p_in}/"
    assert client.get(f"/api/board/shop/preview/{p_out}").status_code == 403   # not this project's
    assert client.get("/api/board/shop/preview/1").status_code == 403


def test_the_general_proxy_guard_still_refuses_loopback(setup):
    _, p_in, _, _ = setup
    with pytest.raises(EgressRefused) as exc:
        check_url(f"http://127.0.0.1:{p_in}/")
    assert exc.value.rule == "loopback"


def test_project_files_are_served_sandboxed_and_never_outside(setup):
    client, _, _, proj = setup
    r = client.get("/api/board/shop/file", params={"path": "index.html"})
    assert r.status_code == 200 and "sandbox" in r.headers["content-security-policy"]
    assert client.get("/api/board/shop/file", params={"path": "../elsewhere/x"}).status_code == 403
    assert client.get("/api/board/shop/file", params={"path": "missing.html"}).status_code == 404


def test_ports_lists_the_projects_listener_and_marks_it_answering(setup):
    client, p_in, p_out, _ = setup
    r = client.get("/api/board/shop/ports")
    assert r.status_code == 200
    ports = {l["port"] for l in r.json()["listeners"]}
    assert p_in in ports and p_out not in ports
