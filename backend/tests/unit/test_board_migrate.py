"""T2.2 / REQ-10 AC5: old per-conversation hub files move to the personal board once,
the old files are kept, and a second run changes nothing."""
import json

from backend.workspace import migrate
from backend.workspace.board_service import BoardService


def test_migration_moves_tabs_and_views_once_and_keeps_old_files(tmp_path):
    old = tmp_path / "workspaces"
    old.mkdir()
    (old / "c1.json").write_text(json.dumps({
        "tabs": [{"id": "t1", "path": "C:/p/a.py", "label": "a.py", "isVirtual": False},
                 {"id": "t2", "path": "", "label": "virtual", "isVirtual": True}],
        "views": [{"id": "v1", "kind": "artifact", "title": "Plan", "format": "markdown", "content": "# x"},
                  {"id": "v2", "kind": "diff", "title": "Fix", "diffs": [{"path": "a.py"}]}],
    }), encoding="utf-8")
    (old / "empty.json").write_text(json.dumps({"tabs": [], "sections": []}), encoding="utf-8")
    svc = BoardService(base_dir=tmp_path / "boards")
    assert migrate.run(svc, old, dry_run=True)["objects"] == 3
    assert svc.read("personal")["objects"] == []             # a dry run writes nothing
    assert migrate.run(svc, old, dry_run=False)["objects"] == 3
    kinds = sorted(o["kind"] for o in svc.read("personal")["objects"])
    assert kinds == ["diff", "document", "file"]
    assert (old / "c1.json").exists()                         # old files kept
    assert migrate.run(svc, old, dry_run=False)["status"] == "already migrated"
    assert len(svc.read("personal")["objects"]) == 3
