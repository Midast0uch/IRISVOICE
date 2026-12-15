"""The owner's Oracle settings and a past turn never reach a test (conftest, 2026-12-15).

Ordered pair on purpose: the first test leaves the three leaks behind exactly as a module that
imports backend.main and runs the DER does; the second must start clean."""
import os

from backend.agent import decision_engine as de, oracle_owner_switch as sw


def test_a_the_leaks_are_left_behind():
    os.environ["IRIS_DECISION_ENFORCE"] = "web_intent"      # load_dotenv writes os.environ directly
    de.set_scope(turn_id="a-turn-that-never-ends")


def test_b_the_next_test_starts_clean():
    assert "IRIS_DECISION_ENFORCE" not in os.environ
    assert de.scope_now() == {}
    assert not sw.PATH.exists() and de._owner_allow_list() == frozenset()
