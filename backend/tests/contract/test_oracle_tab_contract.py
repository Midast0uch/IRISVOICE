"""Contract: the Oracle tab's backend (docs/plans/2026-11-30-oracle-tab-design.md, sections 4, 5, 5b).

  * the 24 h tick bins: per consumer, anchored at the newest row, parity rows apart from outside-labelled rows,
    a paging reader that stops at the window edge and at its cap;
  * one hour's decisions: bounded, with options and the user's own verdict;
  * the user's label: its own table, the ledger row untouched, undo once within 10 minutes;
  * the owner switch: refused unless READY (checked on the server), applies with no restart, an .env entry cannot be
    switched off from the tab, a switch makes a notification;
  * the Oracle watcher: first run seeds silently, a new job and a job that becomes ready each notify once;
  * every declared consumer has the tab's word and job order from the API (a new job needs no frontend edit).
"""
from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.api.memory as api
import backend.memory.surface_queries as sq
from backend import notifications as nt
from backend.agent import decision_engine as de
from backend.agent import oracle_owner_switch as sw
from backend.agent import oracle_watch as ow
from backend.utils import memory_live


def _ts(h, m=0):
    return f"2026-11-30 {h:02d}:{m:02d}:00"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """A plain store with the ledger's columns, the routes, and every state file in tmp."""
    db = tmp_path / "memory.db"
    con = sqlite3.connect(db, check_same_thread=False)
    con.execute("CREATE TABLE system_events (event_id TEXT PRIMARY KEY, session_id TEXT, event_type TEXT, outcome TEXT, "
                "interaction_payload TEXT, created_at TEXT)")
    con.commit()
    monkeypatch.setattr(sq, "memory_db_path", lambda: db)
    monkeypatch.setattr(api, "_store_conn", lambda: con)
    monkeypatch.setattr(api, "_BENCH", tmp_path / "bench")
    (tmp_path / "bench").mkdir()
    (tmp_path / "bench" / "consumer_bar_record.json").write_text("{}", encoding="utf-8")
    (tmp_path / "bench" / "oracle_calibration.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(sw, "PATH", tmp_path / "switch.json")
    monkeypatch.setattr(sw, "_cache", (None, frozenset(), {}))
    monkeypatch.setattr(ow, "STATE_PATH", tmp_path / "known.json")
    monkeypatch.setattr(nt, "STORE_PATH", tmp_path / "notifications.json")
    monkeypatch.setattr(nt, "_rows", None)
    monkeypatch.setattr(nt, "_write_pending", False)
    monkeypatch.setattr(memory_live, "ws_broadcast", lambda msg: True)
    monkeypatch.delenv("IRIS_DECISION_ENFORCE", raising=False)
    app = FastAPI()
    app.include_router(api.router)

    def add(eid, at, d, outcome=None, sid="conv-1"):
        con.execute("INSERT INTO system_events VALUES (?,?,?,?,?,?)",
                    (eid, sid, "tool_execution", outcome, json.dumps({"tool": "no_tool", "decision": d}), at))
        con.commit()
    yield TestClient(app), con, add
    # the notification store writes on a lane: drain it while STORE_PATH still points at tmp (2026-11-30: an undrained
    # write landed after the patch was undone and put a test row in the real data/notifications.json)
    from backend.utils.durability_queue import lane
    assert lane("notifications").flush(10.0)
    con.close()


def _tc(chosen, route, **kw):
    return {"consumer_id": "tool_choice", "chosen": chosen, "route": route, "confidence": 0.8,
            "criteria_version": "tc-decide-v9", **kw}


# ── the tick bins ──────────────────────────────────────────────────────────────────────────────────

def test_bins_are_anchored_at_the_newest_row_and_keep_parity_apart(env):
    _client, _con, add = env
    # inserted in time order, as the ledger writes them (rowid follows time)
    add("old", "2026-11-29 20:00:00", _tc("read_file", "class", outside_label=True))           # older than 24 h
    add("c", _ts(20, 50), {"consumer_id": "route_v2", "chosen": "der", "route": "sampled", "outside_label": "direct",
                           "label_source": "outcome", "confidence": .7})
    add("b", _ts(22, 10), _tc("run_python", None, brain_choice="read_file", shadow=True))     # parity: shadow only
    add("a", _ts(22, 30), _tc("read_file", "class", outside_label=True, label_source="action_class",
                              candidates=[{"name": "read_file", "prob": .9}]))
    got = sq.oracle_recent()
    assert got["window"]["anchor"] == sq.ts_of(_ts(22, 30)) and got["window"]["hours"] == 24
    assert got["window"]["decisions"] == 3                       # the old row is outside the window
    tc = got["consumers"]["tool_choice"]["hours"]
    assert len(tc) == 24
    assert tc[0] == {"h": 0, "n": 2, "acted": 1, "right": 1, "wrong": 0, "unlabelled": 0, "shadow": 1}
    assert sum(b["n"] for b in tc[1:]) == 0
    rv = got["consumers"]["route_v2"]["hours"]
    assert rv[1] == {"h": 1, "n": 1, "acted": 1, "right": 0, "wrong": 1, "unlabelled": 0, "shadow": 0}


def test_a_row_newer_than_the_anchor_counts_in_the_newest_hour_never_crashes(env):
    _client, _con, add = env
    add("a", _ts(10), _tc("read_file", None, brain_choice="read_file", shadow=True))
    add("b", _ts(23), _tc("read_file", None, brain_choice="read_file", shadow=True))
    add("late", _ts(9), _tc("read_file", None, brain_choice="read_file", shadow=True))       # newest rowid, oldest time
    got = sq.oracle_recent()                                     # the anchor is 09:00: both others are NEWER than it
    assert got["window"]["decisions"] == 3
    hours = got["consumers"]["tool_choice"]["hours"]
    assert hours[0]["n"] == 3 and sum(b["n"] for b in hours[1:]) == 0


def test_the_reader_pages_back_and_stops_at_its_cap(env, monkeypatch):
    _client, _con, add = env
    for i in range(10):
        add(f"r{i}", _ts(10, i), _tc("read_file", None, brain_choice="read_file", shadow=True))
    monkeypatch.setattr(sq, "ORACLE_PAGE", 3)
    assert sq.oracle_recent()["window"]["decisions"] == 10       # four pages of 3
    assert sq.oracle_recent(limit=5)["window"]["rows"] == 5        # the cap
    assert "rowid < ?" in sq.ORACLE_RECENT_SQL and "created_at" not in sq.ORACLE_RECENT_SQL.split("WHERE")[1]


# ── one hour's decisions and the user's label ──────────────────────────────────────────────────────

def test_one_hours_decisions_are_bounded_with_options_and_the_users_verdict(env):
    client, _con, add = env
    for i in range(25):
        add(f"d{i:02d}", _ts(9, i), {"consumer_id": "route_v2", "chosen": "der", "route": "sampled",
                                      "outside_label": "der", "label_source": "outcome", "confidence": .9,
                                      "candidates": [{"name": "der", "prob": .9}, {"name": "direct", "prob": .1}]})
    add("x", _ts(9, 30), _tc("read_file", None, brain_choice="read_file", shadow=True))
    t0, t1 = sq.ts_of(_ts(9, 0)), sq.ts_of(_ts(9, 59))
    rows = client.get(f"/api/memory/oracle/decisions?consumer=route_v2&frm={t0}&to={t1}").json()["decisions"]
    assert len(rows) == 20 and rows[0]["event_id"] == "d24" and all(r["user_label"] is None for r in rows)
    assert rows[0]["options"] == [{"name": "der", "p": .9}, {"name": "direct", "p": .1}]
    assert (rows[0]["label"], rows[0]["outside"], rows[0]["route"]) == (True, True, "sampled")
    assert client.post("/api/memory/oracle/label", json={"event_id": "d24", "verdict": "wrong"}).status_code == 200
    rows = client.get(f"/api/memory/oracle/decisions?consumer=route_v2&frm={t0}&to={t1}").json()["decisions"]
    assert rows[0]["user_label"] == "wrong"


def test_the_users_label_is_its_own_table_and_undoes_once(env, monkeypatch):
    client, con, add = env
    add("e1", _ts(9), _tc("read_file", None, brain_choice="read_file", shadow=True))
    before = con.execute("SELECT interaction_payload FROM system_events WHERE event_id='e1'").fetchone()
    assert client.post("/api/memory/oracle/label", json={"event_id": "e1", "verdict": "maybe"}).status_code == 400
    assert client.post("/api/memory/oracle/label", json={"event_id": "nope", "verdict": "right"}).status_code == 404
    r = client.post("/api/memory/oracle/label", json={"event_id": "e1", "verdict": "right"}).json()
    assert (r["verdict"], r["consumer"]) == ("right", "tool_choice")
    client.post("/api/memory/oracle/label", json={"event_id": "e1", "verdict": "wrong"})
    assert con.execute("SELECT verdict, prev FROM oracle_user_labels").fetchall() == [("wrong", "right")]
    assert con.execute("SELECT interaction_payload FROM system_events WHERE event_id='e1'").fetchone() == before
    assert client.post("/api/memory/oracle/label/undo", json={"event_id": "e1"}).json()["verdict"] == "right"
    assert client.post("/api/memory/oracle/label/undo", json={"event_id": "e1"}).status_code == 400   # once
    con.execute("UPDATE oracle_user_labels SET at = 0, prev = 'x'")
    con.commit()
    assert "too late" in client.post("/api/memory/oracle/label/undo", json={"event_id": "e1"}).json()["error"]


# ── the owner switch ───────────────────────────────────────────────────────────────────────────────

def _make_ready(monkeypatch, cid="route_v2"):
    """Every gate the server checks, satisfied for `cid` - so each test can break exactly one."""
    from backend.agent import oracle_calibration
    monkeypatch.setattr(de, "_bar_record_enforced", lambda: frozenset({cid}))
    monkeypatch.setattr(oracle_calibration, "threshold", lambda ident, c: 0.8)
    monkeypatch.setattr(de, "_config_stale", lambda: False)


def _bar(tmp_bench, cid, stamp):
    rec = {cid: {"consumer_id": cid, "status": "enforced", "rows": 500, "precision": .95, "ece": .02, "gap": "",
                 "config": {"backend_id": "e", **({"criteria_version": stamp} if stamp else {})}}}
    (tmp_bench / "consumer_bar_record.json").write_text(json.dumps(rec), encoding="utf-8")


def test_a_ready_job_switches_on_without_a_restart_and_notifies(env, monkeypatch):
    client, _con, add = env
    _make_ready(monkeypatch)
    _bar(api._BENCH, "route_v2", "route_v2/outcome-v2")
    add("o1", _ts(9), {"consumer_id": "route_v2", "chosen": "der", "route": "sampled", "outside_label": "der",
                       "label_source": "outcome", "confidence": .9, "criteria_version": "route_v2/outcome-v2"})
    row = next(c for c in client.get("/api/memory/oracle").json()["consumers"] if c["consumer"] == "route_v2")
    assert row["ready"] is True and row["switch"] == {"on": False, "by": None, "at": None}
    assert "route_v2" not in de._owner_allow_list()
    after = client.post("/api/memory/oracle/switch", json={"consumer": "route_v2", "on": True}).json()
    assert after["switch"]["on"] is True and after["switch"]["by"] == "tab" and after["ready"] is False
    assert "route_v2" in de._owner_allow_list()                  # the engine sees it now: no restart
    assert nt.list_rows()[0]["title"] == "choosing to answer or to plan: it decides now"
    off = client.post("/api/memory/oracle/switch", json={"consumer": "route_v2", "on": False}).json()
    assert off["switch"]["on"] is False and "route_v2" not in de._owner_allow_list()


@pytest.mark.parametrize("cid,stamp,cohort_label,why", [
    ("call_closing", "s", "outcome", "refused by design"),
    ("browser_next", "s", "outcome", "only a sampled path"),
    ("user_feedback", "s", "outcome", "needs a decision site"),
    ("route_v2", None, "outcome", "pools every label version"),
    ("route_v2", "route_v2/binary-v1", None, "copy the incumbent"),      # the parity trap
])
def test_switch_on_is_refused_unless_ready(env, monkeypatch, cid, stamp, cohort_label, why):
    client, _con, add = env
    _make_ready(monkeypatch, cid)
    _bar(api._BENCH, cid, stamp)
    add("p1", _ts(9), {"consumer_id": cid, "chosen": "der", "route": "shadow", "confidence": .9, "shadow": True,
                       "criteria_version": stamp, "brain_choice": "der",
                       **({"label_source": cohort_label, "outside_label": "der"} if cohort_label else {})})
    r = client.post("/api/memory/oracle/switch", json={"consumer": cid, "on": True})
    assert r.status_code == 400 and why in r.json()["error"]
    assert cid not in de._owner_allow_list() and not sw.PATH.exists()


def test_an_env_entry_cannot_be_switched_off_from_the_tab(env, monkeypatch):
    client, *_ = env
    monkeypatch.setenv("IRIS_DECISION_ENFORCE", "tool_choice")
    r = client.post("/api/memory/oracle/switch", json={"consumer": "tool_choice", "on": False})
    assert r.status_code == 400 and ".env" in r.json()["error"]
    assert "tool_choice" in de._owner_allow_list()


# ── the watcher and new jobs ───────────────────────────────────────────────────────────────────────

def test_the_watcher_seeds_silently_then_notifies_a_new_job_and_a_ready_job_once(env, monkeypatch):
    rows = [{"consumer": "tool_choice", "word": "picking the next tool", "job_question": "which next action?",
             "ready": False, "stamp": None}]
    summary = lambda: {"consumers": rows}                        # noqa: E731
    assert ow.check(summary) == [] and json.loads(ow.STATE_PATH.read_text())["known"] == ["tool_choice"]
    monkeypatch.setitem(de.CONSUMER_DECLARATIONS, "new_pick", de.ConsumerDeclaration("choice", {}))
    rows.append({"consumer": "new_pick", "word": None, "job_question": "a consumer not yet assigned to a job",
                 "ready": False, "stamp": None})
    made = ow.check(summary)
    assert [m["title"] for m in made] == ["New Oracle job: new_pick"] and made[0]["link"] == "memory:oracle:new_pick"
    rows[0]["ready"], rows[0]["stamp"] = True, "tc-decide-v9"
    assert [m["title"] for m in ow.check(summary)] == ["picking the next tool is ready to decide"]
    assert ow.check(summary) == []                               # nothing changed: nothing new
    assert len(nt.list_rows()) == 2
    assert set(ow.new_since()) == {"new_pick"}                   # the tab's "new" mark: announced jobs, never seeded ones


def test_the_rim_gets_each_jobs_newest_decisions_with_the_users_verdict(env, monkeypatch):
    """The living rim (owner 2026-11-30): the newest decisions of each job, newest first, at most ORACLE_LATEST, each
    with what it chose, against what, how sure, its options and - once given - the user's own verdict."""
    client, _con, add = env
    monkeypatch.setattr(sq, "ORACLE_LATEST", 3)
    for i in range(5):
        add(f"w{i}", _ts(9, i), {"consumer_id": "web_intent", "chosen": "yes", "route": "enforced", "shadow": True,
                                  "outside_label": "no" if i == 4 else "yes", "label_source": "outcome", "confidence": .8,
                                  "criteria_version": "web_intent/v4", "turn_id": f"t{i}"})
    client.post("/api/memory/oracle/label", json={"event_id": "w3", "verdict": "wrong"})
    got = next(c for c in client.get("/api/memory/oracle").json()["consumers"] if c["consumer"] == "web_intent")
    latest = got["recent"]["latest"]
    assert [x["event_id"] for x in latest] == ["w4", "w3", "w2"]
    assert (latest[0]["label"], latest[0]["reference"], latest[0]["acted"], latest[0]["turn"]) == (False, "no", True, "t4")
    assert latest[1]["user_label"] == "wrong" and latest[2]["user_label"] is None
    assert isinstance(latest[0]["t"], float) and latest[0]["options"] == []


def test_every_declared_consumer_says_what_it_does_in_plain_words(env):
    client, *_ = env
    got = {c["consumer"]: c for c in client.get("/api/memory/oracle").json()["consumers"]}
    for cid in de.CONSUMER_DECLARATIONS:
        assert got[cid]["about"] and len(got[cid]["about"]) > 60, f"{cid}: decision_engine.CONSUMER_ABOUT"


def test_the_report_measures_user_verdicts_as_their_own_cohort_and_never_writes(env, monkeypatch, capsys):
    """--labels user: only the rows the user labelled, scored by that verdict, label_source "user"; --write refused."""
    import sys
    from scripts import consumer_enforcement_report as rep
    client, con, add = env
    for i, chosen in enumerate(["yes", "no", "yes"]):
        add(f"u{i}", _ts(9, i), {"consumer_id": "web_intent", "chosen": chosen, "route": "shadow", "shadow": True,
                                  "brain_choice": "yes", "confidence": .8 + i / 100, "engine": "e"})
    client.post("/api/memory/oracle/label", json={"event_id": "u0", "verdict": "wrong"})   # parity said right
    client.post("/api/memory/oracle/label", json={"event_id": "u1", "verdict": "right"})   # parity said wrong
    db = str(sq.memory_db_path())
    rows, _ = rep.load_rows(db, user_labels=True)
    assert sorted((r["chosen"], r["correct"], r["label_source"]) for r in rows) == [("no", True, "user"), ("yes", False, "user")]
    parity, _ = rep.load_rows(db)
    assert all(r["label_source"] != "user" for r in parity) and len(parity) == 3
    monkeypatch.syspath_prepend(str(rep._REPO / "scripts"))   # main() imports _app_store as the script does when run
    monkeypatch.setattr(sys, "argv", ["x", "--db", db, "--labels", "user", "--write"])
    assert rep.main() == 2 and "REFUSED" in capsys.readouterr().out


def test_savings_are_only_measured_rows_with_their_source(env):
    client, *_ = env
    (api._BENCH / "oracle_savings.json").write_text(json.dumps(
        [{"consumer": "tool_choice", "task": "c14", "with_s": 73, "without_s": 126, "run": "oracle.md 8.1", "date": "2026-11"}]),
        encoding="utf-8")
    got = {c["consumer"]: c for c in client.get("/api/memory/oracle").json()["consumers"]}
    assert got["tool_choice"]["savings"][0]["run"] == "oracle.md 8.1" and got["web_intent"]["savings"] == []


def test_every_declared_consumer_has_the_tabs_word_and_job_order(env):
    client, *_ = env
    got = {c["consumer"]: c for c in client.get("/api/memory/oracle").json()["consumers"]}
    for cid in de.CONSUMER_DECLARATIONS:
        assert got[cid]["word"], f"{cid} has no word for the Oracle tab (decision_engine.CONSUMER_WORDS)"
        assert isinstance(got[cid]["job_order"], int) and got[cid]["job_question"]
