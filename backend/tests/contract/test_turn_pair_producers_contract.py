"""A turn pair's halves keep their own producers (2026-12-08).

Measured on the live store: 58 of 98 `context_chunks` rows labelled `tool_name='user_turn'`
held ONLY the agent's reply. `submit_turn_pair` stored "User: ...\\nAssistant: ..." as one
text; `fragment_and_store` cut a long pair into windows that all carried `user_turn`, and
`evidence._user_half` cannot cut a window that has no "User:" prefix - so the agent's own
reply (in the promo runs: blueprint part goals) came back in later step prompts labelled
"the user stated", across runs.

Pinned here: a pair longer than one chunk stores the user's words as `user_turn` and the
reply as `assistant_turn` (producer agent_step, weight 0.5); a short pair stays one row
(test_memory_user_turn_contract pins that). Guard: fails on the old writer.
"""
from __future__ import annotations

from types import SimpleNamespace


def test_a_long_turn_pair_never_labels_the_reply_as_the_user(tmp_path):
    from backend.agent.mcm_protocol.actions import pacman_fragment as pf
    from backend.memory.episodic import EpisodicStore

    st = EpisodicStore(db_path=str(tmp_path / "pair.db"), biometric_key=b"\0" * 32)
    user = "Make a professional product promo video of the IRIS whiteboard workspace."
    reply = ("I didn't finish this task. Done so far: - Make blueprint part 'p5-voice' on the board. "
             * (st._CHUNK_MAX_CHARS // 40 + 5))
    assert pf.submit_turn_pair(SimpleNamespace(episodic=st), "s1", user, reply, zone="trusted") is True
    pf._FRAGMENT_QUEUE.join()

    rows = st.db.execute("SELECT content, tool_name FROM context_chunks").fetchall()
    user_rows = [c for c, t in rows if t == "user_turn"]
    agent_rows = [c for c, t in rows if t == "assistant_turn"]
    assert user_rows and agent_rows
    assert all("blueprint part" not in c for c in user_rows), "the reply was labelled as the user's"
    assert all(c.startswith("User:") or user[:20] in c for c in user_rows)
    assert all("Make a professional" not in c for c in agent_rows)


def test_the_reply_ranks_and_reads_as_the_agents_answer():
    import inspect

    from backend.memory import episodic
    from backend.memory.memory_rank import producer_weight

    assert producer_weight("assistant_turn") == producer_weight("der_step") < producer_weight("user_turn")
    assert '("der_step", "assistant_turn")' in inspect.getsource(episodic.EpisodicStore.retrieve_context_chunks)
