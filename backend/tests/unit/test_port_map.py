"""T2.4b (REQ-6 AC3, D7): the port map reads frontend -> api -> db from a project's own files."""
import json

from backend.workspace.ports import PortService


def test_port_map_links_frontend_to_api_to_db(tmp_path):
    (tmp_path / "frontend").mkdir()
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend" / ".env").write_text("VITE_API_URL=http://localhost:8000/api\n", encoding="utf-8")
    (tmp_path / "backend" / ".env").write_text(
        "PORT=8000\nDATABASE_URL=postgres://u:p@localhost:5432/shop\n", encoding="utf-8")
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"dev": "vite --port 5173"}}), encoding="utf-8")
    m = PortService.port_map(str(tmp_path))
    roles = {p["port"]: p["role"] for p in m["ports"]}
    assert roles[5173] == "frontend" and roles[8000] in ("api", "backend") and roles[5432] == "database"
    pairs = {(l["from_port"], l["to_port"]) for l in m["links"]}
    assert (5173, 8000) in pairs and (8000, 5432) in pairs


def test_run_commands_come_only_from_the_project(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"dev": "next dev -p 3001", "test": "jest", "start": "node s.js"}}), encoding="utf-8")
    cmds = {c["name"]: c for c in PortService.run_commands(str(tmp_path))}
    assert set(cmds) == {"dev", "start"} and cmds["dev"]["port"] == 3001
    assert cmds["dev"]["cmd"] == "npm run dev"
