"""Contract: app notifications have a backend (2026-11-30).

The panel (components/chat/NotificationsPanel.tsx, in the chat view and the dashboard) had nothing
behind it: no producer, no store, no route. This pins backend/notifications.py and its REST routes:

  * notify() makes a row in the panel's shape {id, type, title, message, timestamp, read, link?, key?},
    stores it newest first and pushes {"type": "notification:new", "payload": row};
  * a key already stored is not notified again (an event re-detected on every start notifies once);
  * the store survives a reload of the module (data file), is capped at MAX_ROWS, written atomically;
  * unknown kinds and "permission" are refused (PermissionCard owns permission prompts);
  * notify never raises: no client, a broken sender, an unwritable store;
  * GET /api/notifications, POST /read (ids or all), POST /clear.
"""
from __future__ import annotations

import importlib
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.notifications as nt
from backend.utils import memory_live
from backend.utils.durability_queue import lane


@pytest.fixture()
def store(tmp_path, monkeypatch):
    path = tmp_path / "notifications.json"
    monkeypatch.setattr(nt, "STORE_PATH", path)
    monkeypatch.setattr(nt, "_rows", None)
    monkeypatch.setattr(nt, "_write_pending", False)
    # 2026-12-01: notify() now reads the alert settings and queues the triage (a model call + a ledger row). Both are
    # isolated here like the store file: the settings in tmp, no engine (the rule's level, no row in the app store).
    from backend import notification_delivery
    from backend.agent import alert_triage

    monkeypatch.setattr(notification_delivery, "PATH", tmp_path / "notification_settings.json")
    monkeypatch.setattr(notification_delivery, "_cache", None)
    monkeypatch.setattr(alert_triage, "ENGINE", None)
    sent = []
    monkeypatch.setattr(memory_live, "ws_broadcast", lambda msg: sent.append(msg) or True)
    yield path, sent
    # drain the writer while STORE_PATH still points at tmp: an undrained write lands in the REAL store after the
    # patch is undone (found 2026-11-30 - a test row reached data/notifications.json)
    assert lane("notifications").flush(10.0)


def _flush():
    assert lane("notifications").flush(10.0)


def test_notify_makes_stores_and_pushes_one_row(store):
    path, sent = store
    row = nt.notify("alert", "New Oracle job: knowing when to search", "It starts watching.",
                    link="memory:oracle:web_intent", key="oracle:new:web_intent")
    # 2026-12-01 (owner: alert levels): + source, level, level_by (the rule's level until the triage decides)
    assert set(row) == {"id", "type", "title", "message", "timestamp", "read", "link", "key", "source", "level", "level_by"}
    assert (row["type"], row["read"], row["link"]) == ("alert", False, "memory:oracle:web_intent")
    assert sent == [{"type": "notification:new", "payload": row}]
    _flush()
    assert json.loads(path.read_text(encoding="utf-8"))[0]["id"] == row["id"]


def test_a_key_already_stored_notifies_once(store):
    _path, sent = store
    assert nt.notify("alert", "a", key="k1") is not None
    assert nt.notify("alert", "a again", key="k1") is None
    assert nt.notify("alert", "no key") is not None and nt.notify("alert", "no key") is not None
    assert len(sent) == 3


def test_the_store_survives_a_reload_newest_first_and_capped(store, monkeypatch):
    path, _sent = store
    for i in range(nt.MAX_ROWS + 5):
        nt.notify("task", f"n{i}")
    _flush()
    monkeypatch.setattr(nt, "_rows", None)          # a new process: load from the file
    rows = nt.list_rows(nt.MAX_ROWS)
    assert len(rows) == nt.MAX_ROWS and rows[0]["title"] == f"n{nt.MAX_ROWS + 4}"
    assert not path.with_name(path.name + ".tmp").exists()


@pytest.mark.parametrize("kind,title", [("permission", "t"), ("mystery", "t"), ("alert", "  ")])
def test_unknown_kinds_permission_and_empty_titles_are_refused(store, kind, title):
    assert nt.notify(kind, title) is None
    assert nt.list_rows() == []


def test_notify_never_raises(store, monkeypatch, tmp_path):
    def boom(_msg):
        raise RuntimeError("no socket")
    monkeypatch.setattr(memory_live, "ws_broadcast", boom)
    assert nt.notify("error", "still stored") is not None     # the push failed, the row stays
    bad = tmp_path / "a_dir"
    bad.mkdir()
    monkeypatch.setattr(nt, "STORE_PATH", bad)               # the store path is a directory: writes fail
    assert nt.notify("error", "unwritable store") is not None
    _flush()
    # and with the real sender and no gateway at all, there is simply nobody to hear it
    monkeypatch.undo()
    importlib.reload(memory_live)
    assert memory_live.ws_broadcast({"type": "x"}) is False


def test_read_and_clear(store):
    a, b = nt.notify("alert", "a"), nt.notify("alert", "b")
    assert nt.mark_read([a["id"]]) == 1 and nt.mark_read([a["id"]]) == 0
    assert [r["read"] for r in nt.list_rows()] == [False, True]
    assert nt.mark_read() == 1 and all(r["read"] for r in nt.list_rows())
    assert nt.clear() == 2 and nt.list_rows() == []
    assert nt.notify("alert", "again", key=None) is not None   # a cleared store takes new rows
    del b


def test_the_rest_routes(store):
    from backend.api.notifications import router
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    a = nt.notify("completion", "done")
    nt.notify("alert", "second")
    rows = c.get("/api/notifications").json()["notifications"]
    assert [r["title"] for r in rows] == ["second", "done"]
    assert c.post("/api/notifications/read", json={"ids": [a["id"]]}).json() == {"changed": 1}
    assert c.post("/api/notifications/read").json() == {"changed": 1}
    assert c.post("/api/notifications/clear").json() == {"removed": 2}
    assert c.get("/api/notifications").json() == {"notifications": []}
