"""event_family and the event_type:<family> consumers are RETIRED, completely (owner, 2026-11-30).

Measured before the retirement (app store, 2026-11-30):
  * the frame was the event's structure columns only (the label is hidden by design), and
    those are almost always empty - in the newest 5000 events outcome_key and trigger were
    never set - so the input was mostly "event: evidence none". One input carried three
    different references (memory, delivery, control); d1 answered "knowledge" nearly
    every time and agreed 14%;
  * their population - Layer-3 events, which no rule types (family NULL) - was 0 of
    120,177 events. They only ever scored samples of events a rule had already typed.

The INCUMBENT decides, as before: the rule labels every event (emit_event resolves the
family from the label registry). user_feedback - the same module, a different question
with a real frame - stays.

This pins that nothing half-remains: no registry entry, no job, no inheritance rule, no
bar, calibration or jobs record, no scoring pass, no report exception, no view exception.
Modelled on test_prediction_consumers_retired_contract.py (2026-11-29).
"""
import inspect
import json
import sqlite3
from pathlib import Path

import pytest

from backend.agent import consumer_bar as cb
from backend.agent import decision_engine as de
from backend.agent import event_oracle as eo
from backend.memory import event_alphabet as ea
from backend.memory import memory_events as me

_REPO = Path(__file__).resolve().parents[3]
_FAMILY_IDS = ("event_family", *(f"event_type:{f}" for f in sorted(ea.FAMILIES)))


@pytest.mark.parametrize("cid", _FAMILY_IDS)
def test_no_registry_still_names_it(cid):
    assert cid not in de.CONSUMERS
    assert cid not in de.CONSUMER_DECLARATIONS
    assert cid not in de.CONSUMER_JOBS
    assert cid not in de.NO_DECISION_SITE
    assert cid not in (de.TIER_SAMPLABLE | de.TIER_REFUSE_ONLY | de.TIER_JOIN_ONLY)
    assert cid not in cb.ACTING_ANSWER and cid not in cb.ACTING_ENFORCED
    # the event_type:<family> inheritance went with event_family: no borrowed shape, no job
    assert de.declared_type(cid) == ""
    assert de.oracle_job(cid).name == "general"


def test_the_classify_event_job_went_with_them():
    assert "classify_event" not in de.ORACLE_JOBS
    assert "classify_event" not in de.CONSUMER_JOBS.values()


def test_no_bar_calibration_or_jobs_record_names_them():
    bench = _REPO / "benchmarks"
    bar = json.loads((bench / "consumer_bar_record.json").read_text(encoding="utf-8"))
    cal = json.loads((bench / "oracle_calibration.json").read_text(encoding="utf-8"))
    jobs = json.loads((bench / "oracle_jobs.json").read_text(encoding="utf-8"))["jobs"]
    is_event = lambda k: k == "event_family" or str(k).startswith("event_type:")  # noqa: E731
    assert not [k for k in bar if is_event(k)]
    for identity, consumers in cal.items():
        assert not [k for k in consumers if is_event(k)], identity
    assert "classify_event" not in jobs


def test_the_scoring_pass_and_its_names_are_gone():
    for name in ("EVENT_FAMILY", "FAMILY_ORDER", "FAMILY_INSTRUCTION", "TYPE_INSTRUCTION",
                 "RULE_SAMPLE_ENV", "PASS_LIMIT", "PASS_MIN_INTERVAL_S", "type_consumer_id",
                 "family_labels", "family_criteria", "score_event", "schedule_pass",
                 "_collect_pending", "_event_frame", "_event_prompt", "_rule_sampled"):
        assert not hasattr(eo, name), f"event_oracle still has {name}"
    assert "schedule_pass" not in inspect.getsource(eo.observe_user_message)
    # user_feedback stays, alone
    assert eo.register_consumers() == [eo.USER_FEEDBACK]


def test_the_report_and_the_view_keep_no_exception_for_them():
    from backend.api import memory as api
    from scripts import consumer_enforcement_report as rep

    skipped = {}
    rows = [{"consumer_id": "event_type:memory"}, {"consumer_id": "event_family"},
            {"consumer_id": "user_feedback"}]
    assert [r["consumer_id"] for r in rep.declared_only(rows, skipped)] == ["user_feedback"]
    assert skipped["undeclared"] == 2
    assert "event_type:" not in inspect.getsource(api.oracle_summary)


def test_the_rule_still_labels_every_event():
    """The incumbent: emit_event types an event from the label registry, with no Oracle."""
    conn = sqlite3.connect(":memory:")
    try:
        me.ensure_schema(conn)
        assert me.emit_event(conn, label="BUG", evidence="none", thread_id="t", chain=False)
        family, label, source = conn.execute(
            "SELECT family, label, label_source FROM memory_events").fetchone()
        assert (family, label, source) == ("problem", "BUG", "rule")
    finally:
        conn.close()
