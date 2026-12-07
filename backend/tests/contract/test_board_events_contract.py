"""CT-1 (workspace hub): board events and the REST surface carry one shape.

Pins the backend -> frontend boundary of design.md "WebSocket events (CONTRACT
LOCK)": every board change emits a ``board:*`` event with ``project_id`` and
``rev``; object events carry the BoardObject fields the store reads. Driven
through the real REST router on a temp board store.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.workspace.board_service as bs
from backend.api.board import router

OBJECT_FIELDS = {"id", "project_id", "kind", "title", "links", "source", "head_version",
                 "status", "layout", "view_state", "created_at", "updated_at", "removed_at"}
LAYOUT_FIELDS = {"x", "y", "w", "h", "folded", "parked", "window", "parent_frame"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    events = []
    svc = bs.BoardService(base_dir=tmp_path, emit=lambda e, p: events.append((e, p)))
    monkeypatch.setattr(bs, "_service", svc)
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    c.events = events
    c.svc = svc
    return c


def _last(client, name):
    return [p for e, p in client.events if e == name][-1]


def test_upsert_event_carries_the_board_object_shape(client):
    r = client.post("/api/board/p1/objects", json={"kind": "code", "title": "cart.ts", "body": "x"})
    assert r.status_code == 200
    ev = _last(client, "board:object_upserted")
    assert set(ev) >= {"project_id", "object", "version", "rev"}
    assert ev["project_id"] == "p1" and ev["version"] == 1
    assert OBJECT_FIELDS <= set(ev["object"]) and LAYOUT_FIELDS <= set(ev["object"]["layout"])
    board = client.get("/api/board/p1").json()
    assert board["objects"][0]["id"] == ev["object"]["id"]
    assert board["save_state"]["state"] in ("saving", "saved")


def test_every_operation_emits_a_board_event_with_project_and_rev(client):
    oid = client.post("/api/board/p1/objects", json={"kind": "note", "title": "n", "body": "a"}).json()["object"]["id"]
    other = client.post("/api/board/p1/objects", json={"kind": "note", "title": "m", "body": "b"}).json()["object"]["id"]
    calls = [
        ("post", "/api/board/p1/layout", {"changes": {oid: {"x": 10}}}, "board:layout"),
        ("post", "/api/board/p1/link", {"from": oid, "to": other, "kind": "depends"}, "board:object_upserted"),
        ("post", "/api/board/p1/comments", {"object_id": oid, "text": "why?"}, "board:comment_added"),
        ("post", "/api/board/p1/snapshots", {"name": "s"}, "board:snapshot_saved"),
        ("post", "/api/board/p1/remove", {"ids": [other]}, "board:object_removed"),
    ]
    for method, url, body, event in calls:
        before = len(client.events)
        r = getattr(client, method)(url, json=body)
        assert r.status_code == 200, (url, r.text)
        new = [e for e, _ in client.events[before:]]
        assert event in new, (url, new)
        for e, p in client.events[before:]:
            assert p["project_id"] == "p1" and isinstance(p["rev"], int), e


def test_refusals_are_typed_http_errors_not_500(client):
    assert client.post("/api/board/p1/objects", json={"kind": "nope", "title": "x"}).status_code == 400
    assert client.post("/api/board/p1/objects/obj:missing/restore_version", json={"n": 1}).status_code == 404
    assert client.get("/api/board/..%2Fx").status_code in (400, 404)
    assert client.post("/api/board/p1/remove", json={"ids": []}).status_code == 400


def test_undo_over_rest_restores_and_emits(client):
    oid = client.post("/api/board/p1/objects", json={"kind": "note", "title": "n", "body": "a"}).json()["object"]["id"]
    client.post("/api/board/p1/layout", json={"changes": {oid: {"x": 99}}})
    r = client.post("/api/board/p1/undo").json()
    assert r["entries"] == 1
    assert client.get("/api/board/p1").json()["objects"][0]["layout"]["x"] == 0.0
    assert _last(client, "board:object_upserted")["object"]["layout"]["x"] == 0.0


def test_view_report_is_user_context_not_board_state(client):
    oid = client.post("/api/board/p1/objects", json={"kind": "note", "title": "n", "body": "a"}).json()["object"]["id"]
    rev = client.get("/api/board/p1").json()["rev"]
    r = client.post("/api/board/p1/view_report", json={"selected": [oid], "inside": None, "junk": 1})
    assert r.status_code == 200
    rep = client.svc.view_report("p1")
    assert rep["hub"] == "open" and rep["selected"] == [oid] and "junk" not in rep
    assert client.get("/api/board/p1").json()["rev"] == rev      # never a board change
    assert client.svc.view_report("p2") == {"hub": "closed"}
