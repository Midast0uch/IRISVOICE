"""Goal contract — pure deterministic core (docs/specs/goal-contract-coverage, T1).

The contract is the TASK NODE's record, not a new store (KD-1). Coverage C is
the task node's verified_fraction (KD-2). The gap g = 1 - C is the forcing
term on the existing cognitive u (KD-3). This module is pure: deterministic,
zero LLM calls, zero I/O. Logging only.

Layer rule (REQ-10): this module imports NO oscillator/phase module. The gap
feeds the cognitive u path at the call site; the scheduler path is untouched.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

_FALLBACK_REQUIRED_CAP = 12
_FALLBACK_CEILING_CAP = 8

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "find", "search", "research",
    "compare", "whether", "how", "its", "any", "github",
    "documentation", "authoritative", "information", "please",
    "show", "give", "what", "when", "that", "this", "from",
    "into", "your", "about", "which", "their", "there",
    # Words that only ASK ("tell me how many games they won", "what it
    # shows"): a result never carries them, so as a fact's own terms they
    # left the fact open after the answer was found (live g04 2026-10-13:
    # terms tell/many/games/they, C stuck at 0.5, 3 zero-call steer nodes).
    "tell", "many", "much", "they", "them", "does", "shows", "says",
    "look", "have", "whoever",
})
# A year is the most specific word a fact can hold ("won in 1990"), and the
# word rule above needs a letter first, so it never saw one.
_YEAR_RE = re.compile(r"(?<![\d.,])(?:1[0-9]|20)\d{2}(?![\d.,]\d)")

_ENUM_PREFIX_RE = re.compile(r"^\s*(?:\d+[.)]\s+|\(\d+\)\s*|[-*•]\s+)")
_SPLIT_RE = re.compile(r"\s*(?:\n+|;+|\s+\d+[.)]\s+|\s*\(\d+\)\s*)\s*")
# A sentence end inside an item: a lowercase letter, digit or closing quote, then . ! or ?,
# then a capitalised word. "8 p.m." and "v2.1" do not end a sentence.
_SENTENCE_END_RE = re.compile(r"(?<=[a-z0-9\"')\]])[.!?]\s+(?=[A-Z][a-z])")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{3,}")
_AND_RE = re.compile(r"\s+and\s+", re.IGNORECASE)
# The lead-in is one clause: no sentence end before the colon ("...main.py.
# Example: f('a, b')" is not a list).
_LIST_LEAD_RE = re.compile(r"^((?:(?![.!?]\s)[^:]){3,}):\s+(.+)$", re.DOTALL)
_LIST_JOIN_RE = re.compile(r"^(?:and|or)\s+", re.IGNORECASE)
# A short question tail ("how many", "and when", "where exactly"): at most three
# words, opening with a question word.
_FOLLOW_UP_RE = re.compile(
    r"^(?:how|what|when|where|which|who|whom|whose|why)\b(?:\s+\S+){0,2}\s*[?.!]?$",
    re.IGNORECASE,
)
# A fragment a comma cut from ONE question ("For project quill, which provider did we pick
# FIRST, before the switch?"): it opens with a preposition, so it qualifies the clause beside
# it. As a fact "before the switch?" is covered only by a lucky word. Measured in x06
# 2026-11-23: a step that found the answer left it open, 2 more steps, ask 38-51 s vs 12 s.
_MODIFIER_RE = re.compile(
    r"^(?:for|in|on|at|from|of|by|with|within|before|after|during|since|until|as|than|"
    r"instead\s+of|according\s+to|based\s+on)\b",
    re.IGNORECASE,
)
# "Reply with the provider name only.": the FORM of the answer to the question asked beside
# it. Its words (reply, name, only) are in no result. Kept when no question stands beside it:
# then it is the only place that says what is wanted ("Open config.json. Reply with the port
# only.").
_REPLY_FORM_RE = re.compile(
    r"(?:(?<=[.!?])\s+|^\s*)(?:please\s+)?(?:reply|answer|respond)\s+(?:with|in)\b"
    r"[^.!?\n]*\bonly\s*(?:[.!]+(?=\s|$)|$)",
    re.IGNORECASE,
)
# A list comma, not one inside a call or a quote: "add(name, qty)".
_LIST_COMMA_RE = re.compile(r",(?![^()]*\))(?=(?:[^'\"]*['\"][^'\"]*['\"])*[^'\"]*$)")
# A prohibition ("do not change app.py") is kept by NOT acting, so no step can
# cover it; as a required fact it drew a push per boundary (eval c06,
# 2026-10-01: 36 pushes, reply 366 s). Nodes still see it - every node gets
# the user's request word for word (S5).
_PROHIBITION_RE = re.compile(
    r"^(?:and\s+|but\s+)?(?:do\s+not|don'?t|never|must\s+not|should\s+not|"
    r"shouldn'?t|without)\b",
    re.IGNORECASE,
)
# Page scaffolding a web tool result wraps around content: "--- Source: URL ---" headers,
# the "--- Attempted:" / "--- Dead:" / "--- Outlinks ..." machine lines, bare-URL outlink
# bullets, and the truncation marker. None of it is a deliverable, yet each line used to
# become a "discovered fact" (and a needless bonus pass) - spec A6 / RC6.
_SCAFFOLD_LINE_RE = re.compile(
    r"^\s*(?:-{3,}\s*(?:source|attempted|dead|outlinks)\b.*"
    r"|[-*•]\s+https?://\S+"
    r"|\(\+\d+\s+already-visited.*\)"
    r"|\[\.\.\.truncated\.\.\.\])\s*$",
    re.IGNORECASE,
)


def _goal_cap(name: str, fallback: int) -> int:
    """Read a GOAL_* cap lazily so this module never creates an import cycle."""
    try:
        from backend.agent import der_constants as _dc

        _val = getattr(_dc, name, fallback)
        return int(_val) if int(_val) > 0 else fallback
    except Exception:
        return fallback


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _clean_fact(text: str) -> str:
    _t = _ENUM_PREFIX_RE.sub("", (text or "").strip())
    _t = re.sub(r"\s+", " ", _t).strip().rstrip(".")
    return _t


def _distinctive_terms(text: str) -> List[str]:
    _seen: Dict[str, None] = {}
    for _w in _WORD_RE.findall(text or "") + _YEAR_RE.findall(text or ""):
        _lw = _w.lower()
        if _lw in _STOPWORDS:
            continue
        if _lw not in _seen:
            _seen[_lw] = None
    return list(_seen.keys())


_NAME_RUN_RE = re.compile(r"\b[A-Z][a-z]+\b(?: [A-Z][a-z]+\b)*")
_QUOTED_RE = re.compile(
    r"(?<![A-Za-z])'[^']*'|\"[^\"]*\"|`[^`]*`"
    r"|\S*[\\/]\S*?(?=[.,;:!?]?(?:\s|$))"  # a path; its sentence end stays
)


def _names_in(text: str) -> List[str]:
    """The names a fact holds, lowercased: runs of capitalized words
    ("Golden Gate Bridge", "Harry Potter"). Not names: a capital that only
    opens a sentence ("The", "Fix"), a code identifier ("ImportError",
    "DEFAULTS" - a reply about the fix need not repeat it), quoted text
    ("slugify('Hello, World!')" is an example, not a subject) and paths (the
    eval work folder "C:\\Users\\...\\Local\\Temp" gave c02 the names "users",
    "local", "temp": 2 pushes, reply 84 s)."""
    _out: List[str] = []
    text = _QUOTED_RE.sub(lambda _q: " " * len(_q.group(0)), text or "")
    for _m in _NAME_RUN_RE.finditer(text):
        _words = _m.group(0).split(" ")
        _before = text[:_m.start()].rstrip()
        if not _before or _before[-1] in ".!?:;":
            _words = _words[1:]
        _name = " ".join(_words).lower()
        if len(_name) >= 3 and _name not in _out:
            _out.append(_name)
    return _out


# One "Actions:" line of a node result (node_executor.NodeResult.as_step_result):
# "- run_command python -m pytest -q -> ok".
_ACTION_RE = re.compile(r"^- (\S+) ?(.*?) -> (ok|FAILED)\s*$", re.MULTILINE)
# A command that runs the code or its tests (not "ls", not "git status").
# Not after a dot: "cat greet.py" names a file, it runs nothing (".py", ".go").
_CHECK_CMD_RE = re.compile(
    r"(?<!\.)\b(?:pytest|unittest|python3?|py|node|npm|npx|jest|vitest|go|cargo|dotnet|mvn|gradle|make)\b",
    re.IGNORECASE,
)
_LAST_CMD_FAILED = "last command in this step exited non-zero"


# The closing line of a Workbench code step whose planner check passed
# (node_executor `_manifest_only` close: purpose, "Outputs:", "check: passed").
_HARNESS_PASSED_RE = re.compile(r"^check: passed\s*$", re.MULTILINE)


def _harness_check_passed(result: str) -> bool:
    """True when the step result is the outputs manifest of a code step whose
    brief `check` the harness ran and PASSED. A failed or absent check never
    matches. The manifest has no Actions/Output sections, so without this a
    passed check left its fact open (TG-7 v2 stage 1: gap opens 36 vs 23)."""
    return bool(_HARNESS_PASSED_RE.search(result or ""))


def _checked_after_change(result: str) -> bool:
    """True when the step RAN the code or its tests after its last file change
    and that run passed. A passing run is outside evidence for a spec fact a
    coding node's result does not repeat word for word ("raises ValueError if
    there is not enough" vs "- run_command python -m pytest -q -> ok"; live
    c10 2026-10-05: an own-word rule left that fact open, 2 pushes, reply
    15 -> 47 s)."""
    if not result or _LAST_CMD_FAILED in result:
        return False
    if _harness_check_passed(result):
        return True
    from backend.agent.node_executor import _CHANGE_TOOLS

    acts = _ACTION_RE.findall(result)
    last_change = max((i for i, a in enumerate(acts) if a[0] in _CHANGE_TOOLS), default=-1)
    return any(
        tool == "run_command" and ok == "ok" and _CHECK_CMD_RE.search(target)
        for tool, target, ok in acts[last_change + 1:]
    )


# A fact that asks for a CHANGE to a named file ("Make the tests in t.py pass
# by implementing f in d.py", "Fix the bug in x.py", "Save it to notes.txt").
_CHANGE_ASK_RE = re.compile(
    r"(?:^|[.!?]\s+)\s*(?:please\s+)?(?:make|implement|fix|add|write|create|edit|update|change|"
    r"refactor|rename|remove|delete|save|append|replace)\b", re.IGNORECASE)
_FILE_NAME_RE = re.compile(
    r"\b\w[\w-]*\.(?:py|js|ts|tsx|jsx|json|md|txt|csv|html|css|ya?ml|toml|cfg|ini|sh|rs|go|java|c|cpp|h)\b",
    re.IGNORECASE)


_OUTPUT_TAIL_RE = re.compile(
    r"\n(?:The last command in this step exited non-zero\.|\[node error:)")
_OUTPUT_BLOCK_RE = re.compile(r"^\[([^\]\n]+)\]$", re.MULTILINE)


def _tool_output(result: str) -> str:
    """The step result's ``Output:`` section, from calls that RAN only.

    The section is real tool output (node_executor.as_step_result), outside the
    model's summary. A block headed ``[tool error]`` is a call that did not run;
    its text is an error message, never evidence."""
    _at = (result or "").find("\nOutput:")
    if _at < 0:
        return ""
    _sec = result[_at + len("\nOutput:"):]
    _end = _OUTPUT_TAIL_RE.search(_sec)
    if _end:
        _sec = _sec[:_end.start()]
    _heads = list(_OUTPUT_BLOCK_RE.finditer(_sec))
    _kept = []
    for _k, _h in enumerate(_heads):
        if _h.group(1).endswith(" error"):
            continue
        _stop = _heads[_k + 1].start() if _k + 1 < len(_heads) else len(_sec)
        _kept.append(_sec[_h.end():_stop])
    return "\n".join(_kept)


# A fact that asks to RUN something ("Run the tests in this project").
_RUN_ASK_RE = re.compile(r"\b(?:run|re-?run|execute)\b", re.IGNORECASE)


def _check_ran(result: str) -> bool:
    """True when the step ran the code or its tests and the run EXECUTED, any
    exit code: an Actions line runs a check command and the Output section has
    a ``[run_command]`` block (a call that did not run is headed "error")."""
    if "\n[run_command]\n" not in (result or ""):
        return False
    return any(tool == "run_command" and _CHECK_CMD_RE.search(target)
               for tool, target, _ok in _ACTION_RE.findall(result))


def _asks_for_change(fact: str) -> bool:
    return bool(_CHANGE_ASK_RE.search(fact or "") and _FILE_NAME_RE.search(fact or ""))


_BOARD_WORDS_RE = re.compile(
    r"\b(?:workspace|board|plates?|posters?|videos?|reels?|promo|timeline|layers?|designs?|"
    r"illustrations?|drawings?|scenes?|images?|shots?|captions?)\b", re.IGNORECASE)
_BOARD_ASK_RE = re.compile(
    r"\b(?:add|put|place|insert|append|make|create|build|draw|edit|update|change|replace|remove|"
    r"move|recolou?r|rename|relabel|link|attach|export|render)\b", re.IGNORECASE)
_BOARD_CHANGE_TOOLS = frozenset({
    "board_add", "board_update", "board_task", "image_edit", "image_export", "page_edit",
    "video_edit", "video_export", "video_graphic", "video_text", "video_card", "video_voice",
    "video_music", "video_sound", "video_import", "cad_generate", "cad_edit", "cad_export",
    "scene_edit", "scene_render", "scene_export"})


def _asks_for_board_change(fact: str) -> bool:
    """A Workspace change ("add the Caption layer ... to my Promo video"): its evidence
    is a board write, never a read whose output names the plates (live iris-464: one
    board_read covered the whole request, C=1.0, and the honest reply was rewritten)."""
    return bool(_BOARD_ASK_RE.search(fact or "") and _BOARD_WORDS_RE.search(fact or "")
                and not _FILE_NAME_RE.search(fact or ""))


def _board_changed(result: str) -> bool:
    return any(tool in _BOARD_CHANGE_TOOLS and ok == "ok" and not target.endswith("(read)")
               for tool, target, ok in _ACTION_RE.findall(result or ""))


def _changed_or_checked(result: str) -> bool:
    """Outside evidence for a change fact: the step changed a file or ran the
    code/tests and passed, and its last command did not fail. Naming the files
    is not evidence: live c04 2026-10-13, a directory listing "covered" the
    fact, the turn never edited durations.py, its final pytest FAILED, and the
    run still graded pass and replied "I've completed the task"."""
    if not result or _LAST_CMD_FAILED in result:
        return False
    from backend.agent.node_executor import _CHANGE_TOOLS

    changed = any(tool in _CHANGE_TOOLS and ok == "ok" for tool, _t, ok in _ACTION_RE.findall(result))
    return changed or _checked_after_change(result)


def change_awaits_check(fact: str, results: Iterable[str]) -> bool:
    """True when ``fact`` asks for a change and a step of this turn already made one
    (a change tool ran ok): what the fact still lacks is ONE passing run of the code
    or its tests, not the work again. Live c05 2026-10-27: a 2-step plan (read, edit)
    left the fact open, the streak gate re-planned from the request and 3 new steps
    read, edited and checked again - reply 51 s against a 25 s standard."""
    if not _asks_for_change(fact):
        return False
    from backend.agent.node_executor import _CHANGE_TOOLS

    return any(
        tool in _CHANGE_TOOLS and ok == "ok"
        for res in (results or ()) for tool, _t, ok in _ACTION_RE.findall(str(res or ""))
    )


def cover_goal(fact: str, results: Iterable[str]) -> str:
    """The goal of the step that covers an open fact (the kernel's cover push)."""
    if change_awaits_check(fact, results):
        return (f"Run the code or its tests to check the change already made for: {str(fact)[:300]}. "
                "Change the files again only if that check fails.")
    return f"Cover the open required fact: {str(fact)[:300]}"


@dataclass(frozen=True)
class Contract:
    """The goal contract: floor (required) + ceiling (discovered) + version."""

    required: Tuple[str, ...]
    ceiling: Tuple[str, ...] = ()
    version: int = 1


@dataclass(frozen=True)
class Coverage:
    """Terminal coverage verdict for one contract state."""

    covered: Tuple[str, ...]
    blocked: Tuple[Tuple[str, str], ...]
    required_n: int
    ceiling_n: int
    C: float
    g: float
    rho: float = 0.0
    ds: float = 0.0


def _join_modifiers(parts: List[str]) -> List[str]:
    """Comma parts with each prepositional fragment joined to the clause it qualifies: the
    one before it, or the next when it opens the sentence. A list whose items ALL open with
    a preposition ("in Python, in Go, and in Rust") is a list: left alone."""
    def _modifies(part: str) -> bool:
        # a fragment that holds a comma of its own is a clause, not a qualifier
        return "," not in part and _MODIFIER_RE.match(part) is not None

    if all(map(_modifies, parts)):
        return parts
    out: List[str] = []
    lead = ""
    for _p in parts:
        if not _modifies(_p):
            out.append(f"{lead}{_p}")
            lead = ""
        elif out:
            out[-1] = f"{out[-1]}, {_p}"
        else:
            lead += f"{_p}, "
    return out


def extract_required(request: str) -> Tuple[str, ...]:
    """Derive the required-fact set deterministically (REQ-1 AC1.1, AC1.6).

    Zero LLM calls. Splits enumerated asks, numeric counts, and delimited
    deliverables; dedupes by normalized text; caps at GOAL_REQUIRED_FACTS_CAP.
    Falls back to a single fact equal to the request summary when nothing is
    extractable.
    """
    _raw = request or ""
    _stripped = _raw.strip()
    if not _stripped:
        logger.info("[goal-contract] extract fallback: empty request")
        return ("",)
    # Spec A6: drop web-page scaffolding lines first. A text that is ONLY scaffolding
    # has no deliverable at all (the empty fallback), not itself as a fact.
    _kept = [_ln for _ln in _stripped.splitlines() if not _SCAFFOLD_LINE_RE.match(_ln)]
    if len(_kept) != len(_stripped.splitlines()):
        _stripped = "\n".join(_kept).strip()
        if not _stripped:
            logger.info("[goal-contract] extract fallback: scaffolding only")
            return ("",)
    _asked = _REPLY_FORM_RE.sub(" ", _stripped).strip()
    if _asked != _stripped and "?" in _asked:
        logger.info("[goal-contract] reply form, not a deliverable: %r", _stripped[:120])
        _stripped = _asked
    _parts: List[str] = []
    for _chunk in _SPLIT_RE.split(_stripped):
        _chunk = (_chunk or "").strip()
        if not _chunk:
            continue
        # "Do X and give each one: A, B, and C" - the list after the colon is
        # what is asked for; the lead-in only says how. As a fact of its own it
        # can never be covered, and before the list was split it hid B inside
        # A's fact (eval r09, 2026-10-04: "the year the Golden Gate Bridge
        # opened" rode in the Eiffel Tower fact and was never searched).
        _lead = _LIST_LEAD_RE.match(_chunk)
        if _lead and ("," in _lead.group(2) or _AND_RE.search(_lead.group(2))):
            _chunk = _lead.group(2).strip()
        # A comma list first ("A, B, and C"), then "A and B" inside each item.
        _items = [_chunk]
        if len(_LIST_COMMA_RE.findall(_chunk)) >= 2:
            _subs = []
            for _s in (_LIST_JOIN_RE.sub("", _s.strip()) for _s in _LIST_COMMA_RE.split(_chunk)):
                if not _s:
                    continue
                # "... which season they had the most wins, and how many": a
                # short question tail asks more about the clause before it, it
                # is not a deliverable of its own. As a fact "how many" names
                # nothing, was never covered, drew 2 pushes of 8 empty nodes
                # (48 s) and a false "could not" in the reply (live 2026-10-12).
                if _subs and _FOLLOW_UP_RE.match(_s):
                    _subs[-1] = f"{_subs[-1]}, {_s}"
                    continue
                _subs.append(_s)
            # A determiner followed only by a modifier has no object yet.
            # Keep "create a short, animated film" together, without merging
            # noun lists such as "create a report, a poster, and a chart".
            if len(_subs) > 1 and re.fullmatch(
                    r"(?i)(?:make|create|build|produce|design|generate|write|render|export)\s+"
                    r"(?:a|an|the)\s+(?:finished|final|polished|short|long|playable|complete|"
                    r"editable|animated|interactive|responsive|new|simple|clean|professional)", _subs[0]):
                _subs[:2] = [", ".join(_subs[:2])]
            _joined = _join_modifiers(_subs)
            # joined down to ONE clause: that clause (its short question tail is already
            # in it), not the raw text an "and" would tear it from again
            if (len(_joined) > 1 or len(_subs) > 1) and all(len(_s) >= 8 for _s in _joined):
                _subs = _joined
                _items = _subs
        # The LAST item of a list must not swallow the sentences after it (live iris-473:
        # "a notice ... clicked. It must fit a phone ... Check it on phone and desktop" was
        # ONE fact). Only a split list: a lead-in sentence + its question stays one fact.
        if len(_items) > 1:
            _items = _items[:-1] + [_s.strip() for _s in _SENTENCE_END_RE.split(_items[-1]) if _s.strip()]
        for _item in _items:
            # Split "A and B" only when both sides carry substance, so a single
            # "research X and summarize" ask is not torn into fragments.
            if _AND_RE.search(_item):
                _sides = [_s.strip() for _s in _AND_RE.split(_item) if _s.strip()]
                if len(_sides) > 1 and all(len(_s) >= 12 for _s in _sides):
                    _parts.extend(_sides)
                    continue
            _parts.append(_item)
    _facts: List[str] = []
    _seen: Dict[str, None] = {}
    for _p in _parts:
        _f = _clean_fact(_p)
        if not _f:
            continue
        if _PROHIBITION_RE.match(_f):
            logger.info("[goal-contract] prohibition, not a deliverable: %r", _f[:120])
            continue
        _k = _norm(_f)
        if _k in _seen:
            continue
        _seen[_k] = None
        _facts.append(_f)
    if not _facts:
        logger.info("[goal-contract] extract fallback: no deliverable found")
        return (_stripped,)
    _cap = _goal_cap("GOAL_REQUIRED_FACTS_CAP", _FALLBACK_REQUIRED_CAP)
    if len(_facts) > _cap:
        logger.info(
            "[goal-contract] extract truncated: %d facts capped at %d",
            len(_facts), _cap,
        )
        _facts = _facts[:_cap]
    return tuple(_facts)


def _step_text(step: object) -> str:
    if step is None:
        return ""
    if isinstance(step, str):
        return step
    # "description" last: the planner emits goals only (no expected_output),
    # so without it no fact ever mapped to a step (r09: "3 omitted" every run).
    if isinstance(step, dict):
        for _k in ("expected_output", "expected", "text", "summary", "description"):
            _v = step.get(_k)
            if _v:
                return str(_v)
        return ""
    for _k in ("expected_output", "expected", "text", "summary", "description"):
        _v = getattr(step, _k, None)
        if _v:
            return str(_v)
    return ""


def map_to_steps(
    facts: Iterable[str],
    steps: Iterable[object],
) -> Tuple[str, ...]:
    """Return the facts NO step's expected_output covers (REQ-1 AC1.2/AC1.3).

    A fact is mapped when its normalized text appears in a step, or when all
    of its distinctive terms appear in a single step's expected_output.
    """
    _facts = [str(_f) for _f in (facts or ())]
    _texts = [_step_text(_s).lower() for _s in (steps or ())]
    _omitted: List[str] = []
    for _f in _facts:
        _fl = _f.lower()
        _terms = _distinctive_terms(_f)
        _mapped = False
        for _t in _texts:
            if not _t:
                continue
            if _fl and _fl in _t:
                _mapped = True
                break
            if _terms and all(_term in _t for _term in _terms):
                _mapped = True
                break
        if not _mapped:
            _omitted.append(_f)
    return tuple(_omitted)


def _outcome_verified(outcome: object) -> bool:
    """True when a settled node may cover a fact. ANSWERED = a DIRECT (tool-less) node's
    real answer, which nothing outside can verify (agent_kernel._gc_coverage_label)."""
    if outcome is None:
        return False
    if isinstance(outcome, str):
        return outcome.strip().upper() in ("VERIFIED", "OK", "PARTIAL", "ANSWERED")
    if isinstance(outcome, (tuple, list)) and outcome:
        return _outcome_verified(outcome[0])
    _status = getattr(outcome, "status", outcome)
    _val = getattr(_status, "value", _status)
    try:
        return str(_val).strip().upper() in ("VERIFIED", "OK", "PARTIAL", "SUCCESS")
    except Exception:
        return False


def _is_unverified(outcome: object) -> bool:
    if isinstance(outcome, (tuple, list)) and outcome:
        return _is_unverified(outcome[0])
    _status = getattr(outcome, "status", outcome)
    _val = getattr(_status, "value", _status)
    return str(_val or "").strip().upper() == "UNVERIFIED"


_TAG_WORDS = {"heading": ("<h1", "<h2", "<h3"), "button": ("<button",), "image": ("<img",),
              "picture": ("<img", "<picture"), "link": ("<a ",), "form": ("<form",),
              "list": ("<ul", "<ol"), "table": ("<table",), "video": ("<video",), "input": ("<input",)}
PLATES_CHECKED = 4
# A fact about what the page DOES (a click, a fit, a check) is not proven by its words in the
# body (live iris-476: "a notice that shows Seat reserved after the button is clicked" was
# covered by presence, no click was measured, and the reply said the click worked).
_BEHAVIOR_FACT_RE = re.compile(
    r"\b(?:click|tap|press|hover|submit|drag|toggle|scroll|fit|check|verify|verifie|test)"
    r"(?:s|es|d|ed|ing|ped|ping|ted|ting|ged|ging)?\b", re.IGNORECASE)  # not "testimonial"


def plate_content_facts(required, plates, project_id) -> Dict[str, bool]:
    """Facts whose parts are PRESENT in a plate this turn wrote (live iris-472: "a heading",
    "a Reserve button" and "a notice that shows Seat reserved" stayed open at C=0.25 because
    report-fact evidence looks only at tool output, where the page body never appears).

    A fact is present when at least 60% of its own terms appear in a written plate's current
    body (first 5 letters; page words map to tags: heading <h1>). Presence only: a fact about
    behavior or a check (click, fit, scroll, check) gets no credit here - its evidence is a
    measured check. Returns True entries only, so it never blocks other evidence."""
    import math

    from backend.workspace import board_tools as bt

    bodies = []
    try:
        data = bt.get_board_service().read(project_id)
        ids = {bt._addr(o["id"]): o["id"] for o in data["objects"]}
        for plate in list(dict.fromkeys(plates or []))[:PLATES_CHECKED]:
            oid = ids.get(plate)
            text = bt._text_head(bt.BoardToolContext(project_id), data["heads"].get(oid) or {}) if oid else None
            if isinstance(text, str) and text:
                bodies.append(text[:200_000].lower())
    except Exception as exc:  # noqa: BLE001 - presence is extra evidence; its absence is logged
        logger.info("[goal-contract] plate content unreadable project=%s: %r", project_id, exc)
        return {}
    out: Dict[str, bool] = {}
    for body in bodies:
        words = {w[:5] for w in re.findall(r"[a-z0-9]+", body)}
        for fact in required or ():
            if out.get(fact) or _BEHAVIOR_FACT_RE.search(fact):
                continue
            terms = _distinctive_terms(fact)
            if not terms:
                continue
            hits = sum(1 for t in terms if t[:5] in words or any(tag in body for tag in _TAG_WORDS.get(t, ())))
            if hits >= max(1, math.ceil(0.6 * len(terms))):
                out[fact] = True
    return out


def film_delivery_facts(required, request, receipt):
    """One checked export proves file delivery only. Never infer visual quality from it."""
    if not re.search(r"(?i)\b(video|film|promo|trailer|reel|mp4)\b", request):
        return {}
    if re.search(r"(?i)\b(two|three|multiple|separate|both|\d+)\s+(?:\w+ ){0,2}"
                 r"(videos|films|promos|trailers|versions|edits|exports|files)\b", request):
        return {}
    import os

    path = (receipt or {}).get("path") or ""
    video = (receipt or {}).get("video") or {}
    width, height = video.get("width"), video.get("height")
    shape = ""
    if isinstance(width, int) and isinstance(height, int) and min(width, height) > 0:
        shape = "square" if width == height else "landscape" if width > height else "portrait"
    facts = {}
    for fact in required:
        if re.search(r"(?i)\b(?:and|then|upload|publish|send|share)\b", fact):
            continue
        if (re.match(r"(?i)^(?:make|create|produce|assemble|render|export|deliver|save|return)\b", fact)
                and re.search(r"(?i)\b(?:video|film|promo|trailer|reel|mp4)\b", fact)):
            names = re.findall(r"(?i)\b[\w.-]+\.mp4\b", fact)
            facts[fact] = bool(path) and all(os.path.basename(path).casefold() == n.casefold() for n in names)
        elif re.fullmatch(r"(?i)(tell|show|give) me (where (it is|it was saved)|the (file )?path)[.!]?", fact):
            facts[fact] = bool(path)
        elif match := re.fullmatch(r"(?i)(?:in )?(landscape|portrait|square)(?: format)?[.!]?", fact):
            facts[fact] = bool(path) and match[1].lower() == shape
        elif re.fullmatch(r"(?i)(?:choose|pick) (?:the )?(?:length|duration)[.!]?", fact):
            facts[fact] = bool(path) and bool(receipt.get("duration"))
    return facts


def linked_board_facts(required, calls, results):
    """Trace explicit, labelled board links using observed reads in execution order.

    A plate can mention a successor without anyone having opened it. Likewise
    an expand instruction in a result footer is not evidence of recall.
    """
    request = " ".join(required)
    starts = set(re.findall(r"\bobj:[\w-]+", request))
    # For an enumerated read the lead-in belongs to the first address.
    # Lexical coverage otherwise picks a capitalized product name there,
    # and even a substring of an id can cover the remaining entries.
    if (len(starts) == len(required) > 1 and "board_open" in request
            and not _asks_for_board_change(request) and not _asks_for_change(request)
            and all(re.fullmatch(r"obj:[\w-]+", f) for f in required[1:])):
        first = re.search(r"\bobj:[\w-]+$", required[0])
        if first and first[0] not in required[1:]:
            addresses = [first[0], *required[1:]]
            opened = []
            versions = {}
            for call in calls:
                read = call.get("plate_read") or {}
                address = read.get("address")
                if (call.get("tool") == "board_open" and call.get("ok")
                        and type(read.get("version")) is int and address in starts
                        and address == call.get("target")):
                    if versions.setdefault(address, read["version"]) != read["version"]:
                        return dict.fromkeys(required, False)
                    opened.append(address)
            seen = list(dict.fromkeys(opened))
            if re.search(r"\bin order\b", request, re.I) and seen != addresses[:len(seen)]:
                return dict.fromkeys(required, False)
            facts = {fact: addr in seen for fact, addr in zip(required, addresses)}
            if re.search(r"\breopen\s+(?:the\s+)?first\b", request, re.I):
                facts[required[0]] = (len(seen) == len(addresses)
                                      and first[0] in opened[opened.index(seen[-1]) + 1:])
            return facts
    ends = set(re.findall(r"\b(?i:through|until)\s+([A-Z][A-Z0-9_-]*)\b", request))
    fields = set(re.findall(r"\bboard_open\s*\(\s*object_id\s*=\s*([a-zA-Z_]\w*)\s*\)", request))
    if len(starts) != 1 or len(ends) != 1 or len(fields) != 1:
        return {}
    start, terminal, link = starts.pop(), ends.pop(), fields.pop()
    expected = start
    successor = re.compile(rf"\b{link}\b\s*[:=]?\s*(obj:[\w-]+|{terminal})\b")
    seen = set()
    headers = []
    first_ref = None
    confirmed = False
    restricted = re.search(r"(?i)\bonly\s+board_open\b", request)
    for call in calls:
        if restricted and call.get("tool") not in ("board_open", "recall_memory"):
            expected = None
            break
        if not call.get("ok"):
            continue
        if call.get("tool") == "board_open":
            if call.get("target") != expected or expected in seen or expected == terminal:
                expected = None
                break
            header = call.get("board_header", "")
            links = set(successor.findall(header))
            if len(links) != 1:
                break
            if not headers:
                first_ref = call.get("ref")
            headers.append(header)
            seen.add(expected)
            expected = links.pop()
        elif (first_ref and expected == terminal and call.get("recalled_board") == first_ref
              and headers[0] in call.get("recalled_head", "")):
            confirmed = True
    complete = expected == terminal
    verdicts = {}
    for fact in required:
        if "recall_memory" in fact:
            verdicts[fact] = complete and confirmed and bool(re.search(r"(?i)\bfirst\b", fact))
        elif start in fact or "board_open" in fact or re.search(rf"\b{terminal}\b", fact):
            verdicts[fact] = complete
        if re.search(r"(?i)\b(?:one|single) step\b", fact):
            verdicts[fact] = verdicts.get(fact, complete) and len(results) == 1
        field = re.search(r"\b(?:all|each|every)\s+([A-Z][A-Z0-9_]+)\b", fact)
        if field:
            # A complete walk can still omit or reorder values. Compare the
            # actual answer with the reads, excluding appended tool evidence.
            key = re.compile(rf"\b{field[1]}\b(?:\s*[:=.-]\s*|\s+(?=\d))[\w-]+")
            answer = "\n".join(r.partition("\nActions:")[0].partition("\nTool results:")[0]
                               for r in results)
            values = [key.findall(h) for h in headers]
            # An inline confirmation may quote the value just reported. Consume
            # the next plate first so equal values on adjacent plates still count.
            position = 0
            for value in key.findall(answer):
                if position < len(values) and values[position] == [value]:
                    position += 1
                elif position == len(values) and confirmed and values[0] == [value]:
                    continue  # A final confirmation can quote the first header.
                elif not position or values[position - 1] != [value]:
                    position = -1
                    break
            verdicts[fact] = verdicts.get(fact, complete) and position == len(values)
    return verdicts


def stale_inputs(rows):
    """Indices whose observed inputs no longer match. Sample each resource once."""
    files, projects, heads = {}, {}, {}
    for paths, plates in rows:
        for key in paths:
            files[key] = None
        for project, oid in plates:
            projects.setdefault(project, set()).add(oid)
    if files:
        from backend.mcp.builtin_servers import _stamp

        for path in files:
            try:
                files[path] = _stamp(path)
            except (OSError, ValueError):
                files[path] = object()
    if projects:
        from backend.workspace.board_service import get_board_service

        for project, ids in projects.items():
            try:
                stamps = get_board_service().observation_stamps(project, ids)
                heads.update(((project, oid), stamp) for oid, stamp in stamps.items())
            except Exception as exc:
                logger.warning("[goal-contract] project=%s unavailable for revision check: %r", project, exc)
    return {i for i, (paths, plates) in enumerate(rows)
            if any(files[k] != stamp for k, stamp in paths.items())
            or any(k not in heads or heads[k] != stamp for k, stamp in plates.items())}


def recovered_write_facts(state):
    """Reconcile the existing board-write rule against history and a fresh inspection.

    Only an unambiguous single change can use this path. An old action, a read
    alone, and an inspection of another revision are all insufficient.
    """
    source = state.get("recovery_origin")
    required = state["contract"].required
    if (not source or len(required) != 1 or state["contract"].version != 1
            or not _asks_for_board_change(required[0]) or _BEHAVIOR_FACT_RE.search(required[0])
            or re.search(r"\b(export|deliver|render|save|download)\b", required[0], re.I)):
        return {}
    from backend.workspace.board_service import get_board_service

    project = state["revision_project"]
    try:
        writes = get_board_service().current_turn_writes(project, source)
    except Exception as exc:
        logger.warning("[goal-contract] turn=%s history unavailable: %r", source, exc)
        return {}
    if len(writes) != 1:
        return {}
    key, stamp = next(iter(writes.items()))
    addr = "obj:" + key[1].removeprefix("obj:")
    if set(re.findall(r"\bobj:[\w-]+", required[0])) - {addr}:
        return {}
    opened = False
    measurements = []
    for (_, plates), calls in zip(state["revision_inputs"], state["revision_calls"]):
        if plates.get(key) != stamp:
            continue
        for call in calls:
            read = call.get("plate_read") or {}
            if read.get("address") == addr and read.get("version") == stamp[0]:
                opened = True
            if (call.get("measured_plate") == addr and call.get("measured_version") == stamp[0]
                    and (call.get("evidence") or {}).get("status") == "reported"):
                measurements.append(call)
    if opened and measurements:
        from backend.workspace.defects import open_defects

        if open_defects(measurements).get(addr):
            return {required[0]: False}
        # A technical inspection cannot establish that requested text exists.
        # Require a current content match as well as the historical write.
        literals = re.findall(r'["“]([^"”]+)["”]', required[0])
        if literals:
            from backend.workspace import board_tools as bt

            try:
                head = get_board_service().read(project)["heads"].get(key[1]) or {}
                if head.get("n") != stamp[0]:
                    return {}
                body = bt._text_head(bt.BoardToolContext(project), head) or ""
                if not all(value in body for value in literals):
                    return {}
            except Exception as exc:
                logger.warning("[goal-contract] turn=%s content unavailable: %r", source, exc)
                return {}
        elif not plate_content_facts(required, [addr], project):
            return {}
        logger.info("[goal-contract] reconciled turn=%s write=%s version=%s", source, addr, stamp[0])
        return {required[0]: True}
    return {}


def revision_coverage(state):
    """Project only current rows. Never rewrite the history or grant new evidence."""
    rows = tuple(state.get("revision_inputs") or ())
    if not rows:
        return None
    stale = stale_inputs(rows)
    if not stale:
        return None
    contract = state["contract"]
    outcomes = list(state["outcomes"][:len(rows)])
    results = list(state["results"][:len(rows)])
    board = dict(state.get("board_facts") or {})
    original = mark_coverage(contract, outcomes, results, board_facts=board)
    for i in stale:
        outcomes[i], results[i] = "STALE", ""
    if board and any(rows[i][1] for i in stale):
        # Rebuild positive board claims from current contributors. Keep explicit
        # negative gates, including a missing delivery, authoritative.
        calls = [call for i, batch in enumerate(state.get("revision_calls", ())[:len(rows)])
                 if i not in stale for call in batch]
        plates = [c["plate"] for c in calls if c.get("plate")]
        current = linked_board_facts(contract.required, calls, results)
        if plates:
            current.update(plate_content_facts(contract.required, plates, state["revision_project"]))
        if any(c.get("film_export") for c in calls):
            current.update(state.get("delivery_facts") or {})
        # An expired content hint is absent. Turning it into an explicit
        # negative masks independent current writes in mark_coverage. Keep
        # all real gates, including a delivery that replaced a content hint.
        hints = state.get("content_only") or ()
        delivery = state.get("delivery_facts") or {}
        board = {fact: bool(ok and current.get(fact)) for fact, ok in board.items()
                 if not (ok and fact in hints and fact not in delivery and fact not in current
                         and _asks_for_board_change(fact))}
    fresh = mark_coverage(contract, outcomes, results, board_facts=board)
    return fresh, set(original.covered).difference(fresh.covered)


def mark_coverage(
    contract: Contract,
    node_outcomes: Iterable[object],
    results: Iterable[str],
    *, board_facts=None,
) -> Coverage:
    """Compute set-union coverage (REQ-2 AC2.1-AC2.5).

    A required fact is covered only if a VERIFIED child's result carries:
      - one of the fact's OWN names as whole words ("Golden Gate Bridge",
        "Harry Potter") - a name no other required fact holds; else
      - one of its OWN terms (a term no other required fact holds; all its
        terms when it has fewer than two own), or a passing run of the code
        or its tests after the step's last file change.
    In eval r09 (2026-10-04) a result about the Eiffel Tower covered "the
    year the first Harry Potter book was published" through "year", C read
    1.0 and the turn ended with 2 of 3 facts never searched. A fact's OWN
    words were not enough either: that search result carries a "PRIOR
    RESEARCH" block with "first", "published", "Gate" and "Bridge" (run
    conv-789), but not "Golden Gate Bridge" or "Harry Potter" - over 186
    stored single-topic searches the old rule covered more than one fact in
    every one, the name rule in none. A coding node's result says "8
    passed", not the words of the spec ("raises ValueError if there is not
    enough"): own terms alone left such a fact open in live c10 (2 pushes,
    blocked, reply 15 -> 47 s), hence the passing-run evidence.
    Facts with no distinctive terms are covered by VERIFIED status alone
    (weak check, logged).
    """
    _required = list(contract.required) if contract else []
    _outcomes = list(node_outcomes or [])
    _results = [str(_r or "") for _r in (results or [])]
    while len(_results) < len(_outcomes):
        _results.append("")
    _covered: List[str] = []
    _seen: Dict[str, None] = {}
    _lows = [_norm(_f) for _f in _required]
    _all_terms = [_distinctive_terms(_f) for _f in _required]
    _change_asks = [_asks_for_change(_f) for _f in _required]
    _board_asks = [_asks_for_board_change(_f) for _f in _required]
    _board = board_facts or {}
    for _i, _fact in enumerate(_required):
        if _fact in _board:
            if _board[_fact] and _norm(_fact) not in _seen:
                _seen[_norm(_fact)] = None
                _covered.append(_fact)
            continue
        _terms = _all_terms[_i]
        # A term another fact also holds ("year") cannot tell them apart.
        _shared = {_t for _j, _ts in enumerate(_all_terms) if _j != _i for _t in _ts}
        _own = [_t for _t in _terms if _t not in _shared]
        _match_terms = _own if len(_own) >= 2 else _terms
        _names = [
            _n for _n in _names_in(_fact)
            if not any(_n in _lows[_j] for _j in range(len(_required)) if _j != _i)
        ]
        if _names:
            # whole words: "bun" is not in "bundle"
            _name_re = re.compile(
                r"\b(?:" + "|".join(re.escape(_n) for _n in _names) + r")\b"
            )
        _hit = False
        if _board_asks[_i]:
            # A board change is covered by a board write in a step that did not fail.
            _hit = any(_board_changed(_res) and (_outcome_verified(_oc) or _is_unverified(_oc))
                       for _oc, _res in zip(_outcomes, _results))
            if _hit:
                _k = _norm(_fact)
                if _k not in _seen:
                    _seen[_k] = None
                    _covered.append(_fact)
            continue
        for _oc, _res in zip(_outcomes, _results):
            if not _outcome_verified(_oc):
                # A change fact's evidence is outside the verifier: a step that ran the
                # code or its tests after its last change, and passed, covers it even when
                # the text check could not confirm the step (UNVERIFIED; never FAILED).
                # Live c05 2026-10-27: the edit and a clean "python greet.py --shout" run
                # committed UNVERIFIED, C stayed 0, the turn re-planned 3 steps that redid
                # the work - reply 43-70 s against a 25 s standard.
                if (_change_asks[_i] and _is_unverified(_oc) and _terms
                        and _checked_after_change(_res)):
                    _hit = True
                    break
                # A BEHAVIOR fact's outside evidence is the tool's own OUTPUT.
                # An `Output:` section (node_executor.as_step_result, 2026-11-06)
                # is real tool output, NOT the model's summary (which echoes the
                # goal), so a passing check plus that output covers the fact.
                # MEASURED 2026-11-06 (c02_add_slugify): two behavior facts
                # stayed open on every UNVERIFIED step, C stalled at 0.333 and
                # the streak-gate re-planned 3 steps that redid the work.
                if (_is_unverified(_oc) and _terms and "Output:" in _res
                        and _checked_after_change(_res)):
                    _hit = True
                    break
                # A REPORT fact's outside evidence is the tool OUTPUT carrying
                # the fact itself, whatever the exit code: "tell me how many
                # tests fail" is answered by a RED pytest run ("3 failed").
                # Same match rule as a verified step (own names, else own
                # terms), read on the output of calls that RAN, never the
                # summary. MEASURED 2026-11-09 (c14_run_and_report): every
                # step ran pytest and found "3 failed", all UNVERIFIED, C
                # stayed 0.000 and the streak-gate re-planned 2 steps that
                # redid the run (reply 156 s); 14 of the 15 logged stalls with
                # a fact diagnostic had this shape.
                if (not _change_asks[_i] and _is_unverified(_oc) and _terms):
                    # "Run the tests in this project": the evidence is that the
                    # tests RAN. `pytest -q` prints no path and none of the
                    # fact's words (live c14 2026-11-09: one cover push).
                    if _RUN_ASK_RE.search(_fact) and _check_ran(_res):
                        _hit = True
                        break
                    _out = _norm(_tool_output(_res))
                    if not _out and _harness_check_passed(_res):
                        # The manifest's output values are the step's product.
                        _out = _norm(_res)
                    if _out and (_name_re.search(_out) is not None if _names
                                 else any(_t in _out for _t in _match_terms)):
                        _hit = True
                        break
                continue
            _low = _norm(_res)
            if not _terms:
                if _res.strip():
                    logger.info(
                        "[goal-contract] weak cover (no distinctive terms): %r",
                        _fact[:80],
                    )
                    _hit = True
                    break
                continue
            if _change_asks[_i]:
                _found = _changed_or_checked(_res)
            elif _names:
                _found = _name_re.search(_low) is not None
            else:
                _found = (any(_t in _low for _t in _match_terms)
                          or _checked_after_change(_res))
            if _found:
                _hit = True
                break
        if not _hit:
            # DIAGNOSTIC (2026-11-06): why a required fact stayed open. The
            # label decides the whole branch, so log it with the term and
            # passing-check evidence the credit rule consults.
            try:
                logger.debug(
                    "[goal-contract] fact open: %r terms=%r change_ask=%s "
                    "labels=%r checked_after_change=%r",
                    str(_fact)[:70], list(_match_terms)[:6], _change_asks[_i],
                    [str(_oc) for _oc in _outcomes][:4],
                    [bool(_checked_after_change(_r)) for _r in _results][:4],
                )
            except Exception:  # noqa: BLE001 - a diagnostic never blocks
                pass
        if _hit:
            _k = _norm(_fact)
            if _k not in _seen:
                _seen[_k] = None
                _covered.append(_fact)
    _n = len(_required)
    _c = (len(_covered) / _n) if _n else 1.0
    _c = max(0.0, min(1.0, float(_c)))
    _g = 1.0 - _c
    if not _n:
        logger.info("[goal-contract] degenerate contract: empty required set, C=1.0")
    return Coverage(
        covered=tuple(_covered),
        blocked=(),
        required_n=_n,
        ceiling_n=len(contract.ceiling) if contract else 0,
        C=_c,
        g=_g,
    )


def progress_ratio(prev_c: float, new_c: float, g: float, ds: float) -> float:
    """Dimensionless progress ratio rho = dC / (g * ds) (REQ-3 AC3.4).

    Never raises: degenerate inputs yield 0.0 (treated as not-stalled this
    cycle by the caller, per the design error table).
    """
    try:
        _g = float(g)
        _ds = float(ds)
        if _g <= 0.0 or _ds <= 0.0:
            return 0.0
        return max(0.0, (float(new_c) - float(prev_c)) / (_g * _ds))
    except Exception:
        return 0.0


def amend(
    contract: Contract,
    *,
    add: Iterable[str] = (),
    remove: Iterable[str] = (),
    source: str = "user",
    reason: str = "",
) -> Contract:
    """Amend the floor in place, preserving task identity (REQ-4).

    Floor protection: an agent-sourced amendment NEVER changes the floor —
    removals and floor adds from the agent are refused (agent discoveries go
    through add_ceiling). Only the user may add, remove, or repromote.
    """
    if contract is None:
        return Contract(required=tuple())
    _src = (source or "user").strip().lower()
    if _src not in ("user", "agent"):
        _src = "user"
    _adds = [str(_a) for _a in (add or ()) if str(_a or "").strip()]
    _rems = [str(_r) for _r in (remove or ()) if str(_r or "").strip()]
    if _src == "agent" and (_adds or _rems):
        logger.warning(
            "[goal-contract] amend refused: agent may not mutate the floor (%s)",
            reason[:120] if reason else "no reason",
        )
        return contract
    _req = list(contract.required)
    _keys = {_norm(_f) for _f in _req}
    _changed = False
    if _rems:
        _rem_keys = {_norm(_r) for _r in _rems}
        _new = [_f for _f in _req if _norm(_f) not in _rem_keys]
        if len(_new) != len(_req):
            _req = _new
            _keys = {_norm(_f) for _f in _req}
            _changed = True
    if _adds:
        _cap = _goal_cap("GOAL_REQUIRED_FACTS_CAP", _FALLBACK_REQUIRED_CAP)
        for _a in _adds:
            _f = _clean_fact(_a)
            if not _f or _norm(_f) in _keys:
                continue
            if len(_req) >= _cap:
                logger.info("[goal-contract] amend truncated at cap %d", _cap)
                break
            _req.append(_f)
            _keys.add(_norm(_f))
            _changed = True
    if not _changed:
        return contract
    return Contract(
        required=tuple(_req), ceiling=contract.ceiling,
        version=int(contract.version) + 1,
    )


def add_ceiling(contract: Contract, facts: Iterable[str]) -> Contract:
    """Add agent-discovered ceiling facts, capped, never blocking (REQ-4 AC4.2)."""
    if contract is None:
        return Contract(required=tuple())
    _cap = _goal_cap("GOAL_CEILING_CAP", _FALLBACK_CEILING_CAP)
    _floor = {_norm(_f) for _f in contract.required}
    _ceil = list(contract.ceiling)
    _keys = {_norm(_f) for _f in _ceil} | _floor
    _changed = False
    for _raw in facts or ():
        _f = _clean_fact(str(_raw or ""))
        if not _f or _norm(_f) in _keys:
            continue
        if len(_ceil) >= _cap:
            logger.info("[goal-contract] ceiling truncated at cap %d", _cap)
            break
        _ceil.append(_f)
        _keys.add(_norm(_f))
        _changed = True
    if not _changed:
        return contract
    return Contract(
        required=contract.required, ceiling=tuple(_ceil),
        version=int(contract.version) + 1,
    )


def is_blocked(reason: object) -> bool:
    """True when a reason blocks a fact (terminal + APPROVAL_UNAVAILABLE)."""
    if reason is None:
        return False
    _val = getattr(reason, "value", reason)
    _name = str(_val or "").strip().lower()
    if _name in ("approval_unavailable", "approval-unavailable"):
        return True
    try:
        from backend.agent.nodes.outcome import (
            Reason as _Reason,
            is_terminal_reason as _is_terminal,
        )

        if isinstance(reason, _Reason):
            return bool(_is_terminal(reason))
        try:
            return bool(_is_terminal(_Reason(_name)))
        except Exception:
            return False
    except Exception:
        return _name in ("robots_refused", "permission_denied")


_REMOVAL_MARKERS = (
    "drop", "remove", "delete", "forget", "skip", "ignore", "without",
    "exclude", "cut", "no longer need", "don't need", "dont need",
    "do not need", "not needed",
)
_ADD_CUES = ("also", "add ", "include", "plus", "as well", "additionally")


def _match_facts(needle: str, facts: Iterable[str]) -> List[str]:
    """Return the facts a free-text needle refers to (REQ-4 T7).

    Deterministic: normalized substring either direction, else distinctive-
    term overlap (>=2 shared terms, or >=50% of the fact's terms).
    """
    _n = _norm(needle)
    if not _n:
        return []
    _needle_terms = set(_distinctive_terms(needle))
    _hits: List[str] = []
    for _f in facts or ():
        _f = str(_f)
        _fl = _norm(_f)
        if not _fl:
            continue
        if _fl in _n or _n in _fl:
            _hits.append(_f)
            continue
        _fterms = _distinctive_terms(_f)
        if not _fterms or not _needle_terms:
            continue
        _shared = len(set(_fterms) & _needle_terms)
        if _shared >= 2 or _shared / max(1, len(_fterms)) >= 0.5:
            _hits.append(_f)
    return _hits


def step_fact_hits(uncovered: Iterable[str], step_text: str) -> Tuple[str, ...]:
    """Facts a step's text was working on (REQ-5 T9 mapping).

    Used both ways: which uncovered facts a failed step maps to (blocking),
    and which blocked facts an answer text already names (T9 naming check).
    """
    return tuple(_match_facts(step_text or "", uncovered))


def parse_steering_amendment(
    text: str,
    required: Iterable[str],
    blocked: Iterable[str] = (),
) -> Dict[str, Tuple[str, ...]]:
    """Parse user steering into a floor amendment (REQ-4 AC4.1, T7).

    Deterministic, zero LLM. Removal only on explicit removal markers;
    addition of genuinely new facts only on additive cues; a blocked fact
    mentioned without a removal cue is repromoted (unblocked). Anything
    else yields empty lists — steering is noted, the contract unchanged.
    """
    _req = [str(_f) for _f in (required or ())]
    _blocked = [str(_f) for _f in (blocked or ())]
    _adds: List[str] = []
    _removes: List[str] = []
    _repromotes: List[str] = []
    _text = (text or "").strip()
    if not _text:
        return {"add": (), "remove": (), "repromote": ()}
    _low = _text.lower()
    _clauses = [
        _c.strip() for _c in re.split(r"[\n;]+|\.\s+", _text) if _c.strip()
    ]
    for _cl in _clauses:
        _cl_low = _cl.lower()
        _marker_at = -1
        for _m in _REMOVAL_MARKERS:
            _pos = _cl_low.find(_m)
            if _pos >= 0:
                _marker_at = _pos + len(_m)
                break
        if _marker_at >= 0:
            _hits = _match_facts(_cl[_marker_at:], _req)
            for _h in _hits:
                if _h not in _removes:
                    _removes.append(_h)
            continue
        for _b in _match_facts(_cl, _blocked):
            if _b not in _repromotes:
                _repromotes.append(_b)
    if any(_cue in _low for _cue in _ADD_CUES):
        _existing = {_norm(_f) for _f in _req}
        for _cand in extract_required(_text):
            _stripped = _cand
            try:
                _stripped = re.sub(
                    r"^(?:also\s+add|also|additionally|add|include|including|"
                    r"plus|as\s+well\s+as)\s+",
                    "", str(_cand or "").strip(), flags=re.IGNORECASE,
                ).strip() or str(_cand)
            except Exception:
                _stripped = _cand
            if _norm(_stripped) in _existing:
                continue
            if _match_facts(_stripped, _removes):
                continue
            _adds.append(_stripped)
            _existing.add(_norm(_stripped))
    return {"add": tuple(_adds), "remove": tuple(_removes),
            "repromote": tuple(_repromotes)}
