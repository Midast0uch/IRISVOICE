"""The Oracle's ``user_feedback`` consumer (docs/Design/EVENT_TAXONOMY.md section 6).

SHADOW (CLAUDE.md "THE ORACLE EARNS ITS JOBS": nothing here changes a decision; no
enforced mode exists):

  ``user_feedback``      every USER MESSAGE: confirmation | correction | preference |
                         refinement | new_request | none. The previous assistant turn
                         is part of the frame (a correction is relative to what the
                         agent said). The Oracle label becomes a ``memory_events`` row.

``event_family`` and ``event_type:<family>`` (events rules cannot type) were RETIRED
2026-11-30 (owner): their frame was almost always empty and no such event ever
occurred (0 of 120,177). Guard: contract/test_event_consumers_retired_contract.py.

Every decision writes ONE shadow row through the installed sink (the kernel installs
its ledger sink, like ``click_safety_shadow``). The Brain labels a bounded SAMPLE as the
reference label (default 1 in 3, and always when the Oracle's top probability is low),
on the light path (``infer``: the router chokepoint; a lane thread is BACKGROUND, so
the call is gated, never privileged). Scoring runs on the ``event_oracle`` lane and the
event write on the ``memory_events`` lane (one writer per resource): never on the answer
path, so a stalled Oracle or Brain costs the reply nothing.
"""
from __future__ import annotations

import logging
import os
import re
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("event_oracle")

USER_FEEDBACK = "user_feedback"
USER_OPTIONS = ("confirmation", "correction", "preference", "refinement", "new_request", "none")
# user_feedback option -> registered event label. "none" writes no event.
USER_LABELS: Dict[str, str] = {
    "confirmation": "CONFIRMATION",
    "correction": "CORRECTION",
    "preference": "PREFERENCE_STATED",
    "refinement": "GOAL_REFINED",
    "new_request": "GOAL_SET",
}
USER_INSTRUCTION = (
    # T4.3 (docs/specs/phonon2-d1-model-swap REQ-8 AC8.2, B3): the old question
    # conflated two dimensions (relation to the previous turn AND goal
    # setting), and the reference collapsed onto one class (2.4% minority).
    # One boundary per option forces each class to be reachable.
    "How does the user message relate to the previous assistant turn? "
    "Choose 'confirmation' when it approves what was done or said; "
    "'correction' when it fixes an error in what was done or said; "
    "'preference' when it states a standing rule for future turns; "
    "'refinement' when it narrows or adjusts the ACTIVE goal; "
    "'new_request' when it starts a NEW goal; "
    "'none' when it is standalone chatter that fits none of these."
)

# event_family and event_type:<family> RETIRED 2026-11-30 (owner): their input was
# structure columns that are almost always empty ("event: evidence none"; one input
# carried three different references) and their population - events no rule types -
# was 0 of 120,177 events. The rule labels every event; nothing replaces them.
# Guard: contract/test_event_consumers_retired_contract.py.

# Defaults; each is read from the environment on every use so it stays configurable.
BRAIN_RATE_ENV, BRAIN_RATE_DEFAULT = "IRIS_EVENT_ORACLE_BRAIN_RATE", 1.0 / 3.0
LOW_CONF_ENV, LOW_CONF_DEFAULT = "IRIS_EVENT_ORACLE_LOW_CONF", 0.5

_PREV_HALF = 200      # chars kept from each end of the previous assistant message
_TEXT_MAX = 400       # chars of the user message the frame carries

# Sentinel: adopt the module-level engine singleton. ``ENGINE = None`` means NO ENGINE -
# never "resolve the singleton", or a shadow scorer would silently load the model on
# first use. Tests replace ENGINE with a fake.
AUTO_ENGINE = object()
ENGINE: Any = AUTO_ENGINE

_ROW_SINK: Optional[Callable[[dict], None]] = None


def set_row_sink(sink: Optional[Callable[[dict], None]]) -> None:
    """Install (or clear) the process-wide row sink. Test seam / ledger wiring."""
    global _ROW_SINK
    _ROW_SINK = sink


def emit_row(row: Optional[dict]) -> None:
    """Hand a shadow row to the installed sink, else log it. Never raises."""
    if not row:
        return
    sink = _ROW_SINK
    if callable(sink):
        try:
            sink(row)
            return
        except Exception as e:  # noqa: BLE001 - an observer never blocks
            logger.debug("[event_oracle] row sink failed: %r", e)
    logger.info(
        "[event_oracle] shadow row consumer=%s chosen=%s brain=%s conf=%s",
        row.get("consumer_id"), row.get("chosen"), row.get("brain_choice"), row.get("confidence"),
    )


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class _RateGate:
    """Exact 1-in-N sampling without a random source: the same rate on any run, and
    testable. ``take()`` is True on the calls where the running total crosses 1."""

    def __init__(self) -> None:
        self._acc = 0.0
        self._lock = threading.Lock()

    def take(self, rate: float) -> bool:
        with self._lock:
            self._acc += max(0.0, min(1.0, rate))
            if self._acc >= 1.0 - 1e-9:
                self._acc -= 1.0
                return True
            return False


_GATES: Dict[str, _RateGate] = {}
_GATES_LOCK = threading.Lock()


def _brain_sampled(consumer_id: str) -> bool:
    with _GATES_LOCK:
        gate = _GATES.setdefault(consumer_id, _RateGate())
    return gate.take(_env_float(BRAIN_RATE_ENV, BRAIN_RATE_DEFAULT))


def _resolve_engine() -> Any:
    engine = ENGINE
    if engine is AUTO_ENGINE:
        from backend.agent.decision_engine import get_decision_engine

        engine = get_decision_engine()
    return engine


# ── consumer registration ───────────────────────────────────────────────────

def _register(consumer_id: str, instruction: str, labels: Sequence[str]) -> None:
    """Register fixed-label criteria; replace when the label set or the instruction
    moved, or when the spec predates REQ-4 (AC13.4). Registering is not enforcing.
    REQ-4: the DECISION TYPE comes from the declaration table (`register_declared`)."""
    from backend.agent.decision_engine import (
        get_consumer_spec,
        needs_upgrade,
        register_declared,
    )

    labels = tuple(labels)
    spec = get_consumer_spec(consumer_id)
    if (needs_upgrade(spec) or spec.labels != labels
            or spec.instruction != instruction):
        register_declared(consumer_id, instruction, labels)


def register_consumers() -> List[str]:
    """Register ``user_feedback``. Idempotent. Returns the consumer ids."""
    _register(USER_FEEDBACK, USER_INSTRUCTION, USER_OPTIONS)
    return [USER_FEEDBACK]


# ── the Brain reference label ───────────────────────────────────────────────

def _parse_choice(raw: str, options: Sequence[str]) -> Optional[str]:
    """The earliest whole-word option in the Brain's reply, or None."""
    text = (raw or "").lower()
    best: Optional[Tuple[int, str]] = None
    for opt in options:
        m = re.search(r"(?<![a-z0-9_])" + re.escape(opt.lower()) + r"(?![a-z0-9_])", text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), opt)
    return best[1] if best else None


def _brain_label(brain: Optional[Callable[[str], str]], prompt: str,
                 options: Sequence[str]) -> Optional[str]:
    if brain is None:
        return None
    try:
        return _parse_choice(brain(prompt), options)
    except Exception as e:  # noqa: BLE001 - the reference is optional
        logger.info("[event_oracle] brain label unavailable: %s", type(e).__name__)
        return None


def brain_for(owner: Any) -> Optional[Callable[[str], str]]:
    """One short Brain call on the LIGHT path (``infer``: the router chokepoint, no
    tools) - the click-safety judge pattern. None when the owner has no ``infer``."""
    infer = getattr(owner, "infer", None)
    if not callable(infer):
        return None

    # Round 4 W0: the call is tagged "label" in the baseline rows - only for an `infer`
    # that names the keyword (or takes **kwargs); a fixed-signature stand-in is called as before.
    import inspect as _inspect

    try:
        _params = _inspect.signature(infer).parameters
        _kw = any(p.kind is _inspect.Parameter.VAR_KEYWORD for p in _params.values())
        _tag = {"call_kind": "label"} if ("call_kind" in _params or _kw) else {}
        # Round 5 L1: 16 tokens were eaten by the provider's hidden reasoning and the call
        # was resent at 1040 (110 times in one log). Low effort + 64 tokens; same rule: only
        # for an `infer` that names the keyword (or takes **kwargs).
        if "reasoning_effort" in _params or _kw:
            _tag["reasoning_effort"] = "low"
    except (TypeError, ValueError):
        _tag = {}

    def _call(prompt: str) -> str:
        resp = infer(prompt, role="reasoning", max_tokens=64, temperature=0.0, **_tag)
        return getattr(resp, "raw_text", "") or ""

    return _call


def _decide(consumer_id: str, options: Sequence[str], goal: str, instruction: str):
    """One Oracle decision, or None (no engine / no answer). Never raises."""
    try:
        engine = _resolve_engine()
        if engine is None:
            return None
        return engine.decide(consumer_id, list(options), {"goal": goal}, instruction=instruction)
    except Exception as e:  # noqa: BLE001 - a shadow never raises
        logger.debug("[event_oracle] decide failed consumer=%s: %r", consumer_id, e)
        return None


def _row(consumer_id: str, ds: Any, reference: Optional[str],
         statement: Optional[str] = None) -> dict:
    row: Dict[str, Any] = {
        "consumer_id": consumer_id,
        "chosen": ds.chosen,
        "confidence": round(float(ds.confidence), 4),
        "engine_latency_ms": ds.engine_latency_ms,
        "shadow": True,
    }
    if reference is not None:
        row["brain_choice"] = reference
    if statement:
        # The frame the engine read. Recorded so the cohort can be replayed
        # offline for a question change (the alternative is 6-11 min of live
        # traffic PER CHANGE; MEASURED 2026-11-04: event rows carried no frame).
        row["state"] = statement
        # The report's honest dedupe key (docs/architecture/oracle.md 6.1
        # rule 1): a row counts once per distinct INPUT. Without it the
        # ledger key (consumer, engine, confidence, chosen, reference,
        # correct) collapses DIFFERENT events that the quantized engine
        # answered with the same confidence: measured 2026-11-03, 853 raw
        # presentation rows counted as 11 distinct and 224 event_family
        # rows as 23, so those consumers could never reach the 100-row bar.
        try:
            from backend.agent.surface_shadow import input_key as _input_key

            row["input_key"] = _input_key(consumer_id, statement, {"goal": statement})
        except Exception:  # noqa: BLE001 - the key is best-effort
            pass
    try:
        # REQ-6 AC6.3a (T5.0): the scope ids ride the row when the caller's
        # context carries them (bound as values here).
        from backend.agent.decision_engine import scope_now

        row.update(scope_now())
    except Exception:  # noqa: BLE001 - scope is best-effort
        pass
    return row


# ── 1. user_feedback: every user message ────────────────────────────────────

def last_assistant_text(owner: Any) -> str:
    """The previous assistant turn from the owner's conversation memory, bounded
    (head + tail). Empty when there is none. Never raises."""
    try:
        for m in reversed(list(getattr(getattr(owner, "_conversation_memory", None), "messages", None) or [])):
            if getattr(m, "role", "") == "assistant":
                text = (getattr(m, "content", "") or "").strip()
                if len(text) > 2 * _PREV_HALF:
                    text = text[:_PREV_HALF] + " ... " + text[-_PREV_HALF:]
                return text
    except Exception:  # noqa: BLE001
        pass
    return ""


def _user_frame(text: str, prev_assistant: str) -> str:
    prev = prev_assistant or "(none: this is the first message)"
    return f"Assistant said: {prev}\nUser replied: {text[:_TEXT_MAX]}"


def _user_prompt(frame: str) -> str:
    return (
        "Label how the user message relates to the previous assistant message.\n"
        "confirmation = the user accepts or confirms the result.\n"
        "correction = the user says the assistant was wrong.\n"
        "preference = a standing rule (always, never).\n"
        "refinement = the user changes or narrows the current goal.\n"
        "new_request = a new, separate goal.\n"
        "none = none of these (chit-chat, thanks without a verdict).\n\n"
        f"{frame}\n\nAnswer with exactly one word: "
        + ", ".join(USER_OPTIONS) + "."
    )


def run_user_feedback(
    text: str,
    prev_assistant: str,
    *,
    brain: Optional[Callable[[str], str]] = None,
    write_event: Optional[Callable[..., None]] = None,
    from_voice: bool = False,
) -> Optional[dict]:
    """Score ONE user message. Blocking (model calls): run it on the ``event_oracle``
    lane. Emits ONE shadow row (when the Oracle answered) and, when the label is not
    ``none``, hands ONE event to ``write_event(**emit_event kwargs)``. Returns a small
    result dict, or None when nothing labeled the message. Never raises."""
    try:
        register_consumers()
        frame = _user_frame(text, prev_assistant)
        ds = _decide(USER_FEEDBACK, USER_OPTIONS, frame, USER_INSTRUCTION)
        sampled = _brain_sampled(USER_FEEDBACK)
        low = ds is None or float(ds.confidence) < _env_float(LOW_CONF_ENV, LOW_CONF_DEFAULT)
        brain_label = (_brain_label(brain, _user_prompt(frame), USER_OPTIONS)
                       if (sampled or low) else None)
        if ds is not None:
            emit_row(_row(USER_FEEDBACK, ds, brain_label, frame))
        final = brain_label or (ds.chosen if ds is not None else None)
        if final is None:
            return None
        label = USER_LABELS.get(final)
        source = "brain" if brain_label else "oracle"
        if label is not None and write_event is not None:
            write_event(
                label=label, evidence="user", label_source=source,
                label_confidence=None if brain_label else round(float(ds.confidence), 4),
                payload={
                    "consumer": USER_FEEDBACK, "oracle": ds.chosen if ds is not None else None,
                    "oracle_p": round(float(ds.confidence), 4) if ds is not None else None,
                    "brain": brain_label, "from_voice": bool(from_voice),
                },
            )
        return {"option": final, "label": label, "label_source": source}
    except Exception as e:  # noqa: BLE001 - never blocks the lane
        logger.warning("[event_oracle] user_feedback failed: %r", e)
        return None


def observe_user_message(
    owner: Any, text: str, *, thread_id: Optional[str], turn_id: Optional[str] = None,
    from_voice: bool = False, episode_id: Optional[str] = None,
) -> bool:
    """THE user-message hook (``AgentKernel.process_text_message``: text and voice).

    Cheap and synchronous: read the previous assistant turn, resolve the store, queue
    ONE job. All model work is on the ``event_oracle`` lane, the write on the
    ``memory_events`` lane. ``episode_id`` is the row's "<conversation>:<turn>" (the strand
    contract, MEMORY-UX-PLAN 4.2); it falls back to the bare ``turn_id``.
    Returns whether the job was queued. Never raises."""
    try:
        if not (text or "").strip():
            return False
        from backend.utils.durability_queue import lane

        prev = last_assistant_text(owner)
        brain = brain_for(owner)
        mi = getattr(owner, "_memory_interface", None)
        conn = _resolve_conn(mi)

        def _write_event(**kw: Any) -> None:
            if conn is None:
                return
            lane("memory_events").submit(
                "memory_events:user_feedback", _emit, conn, mi, thread_id, episode_id or turn_id, kw,
            )

        queued = lane("event_oracle").submit(
            "event_oracle:user_feedback", run_user_feedback, text, prev,
            brain=brain, write_event=_write_event, from_voice=from_voice,
        )
        return bool(queued)
    except Exception as e:  # noqa: BLE001
        logger.debug("[event_oracle] observe skipped: %r", e)
        return False


def _resolve_conn(memory_interface: Any) -> Any:
    from backend.agent.ontology_recall import resolve_mycelium_conn

    return resolve_mycelium_conn(memory_interface)


def _emit(conn: Any, mi: Any, thread_id: Optional[str], episode_id: Optional[str],
          kw: Dict[str, Any]) -> None:
    """The ``memory_events`` lane job: the canonical writer, with the state address."""
    from backend.memory.memory_events import emit_event

    coords = None
    try:
        from backend.agent.caducean_trajectory import latest_coords_str

        coords = latest_coords_str(mi, thread_id or "")
    except Exception:  # noqa: BLE001
        pass
    emit_event(conn, thread_id=thread_id, episode_id=episode_id,
               sigma_from=coords, sigma_to=coords, **kw)
