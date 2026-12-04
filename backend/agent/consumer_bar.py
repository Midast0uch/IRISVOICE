"""Per-consumer enforcement bar record (REQ-31 AC31.5/AC31.6, T52).

The EVIDENCE TRAIL behind every enforcement decision: for each consumer, the
measured bar (rows, precision, ECE) that justified its flip OR its continued
shadow status.

Two things this exists to make impossible:
  * "why is this consumer enforced?" being unanswerable — the record names the
    rows, precision and ECE behind each decision; and
  * a flip measured at a SUPERSEDED configuration quietly surviving — the
    record stores the configuration it was measured at, so AC31.6's
    "no flip measured at a superseded configuration shall stand" is checkable
    rather than assumed.

The bar itself is TG-7's (authoritative per Decision C): >= 100 rows AND
precision >= 0.90 AND ECE within bound. A consumer that fails ANY clause stays
in SHADOW with the gap recorded — never a partial flip (AC18.4, AC22.4).
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

logger = logging.getLogger("consumer_bar")

# The repo-relative record. A temp path would be invisible to the next run.
BAR_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "benchmarks" / "consumer_bar_record.json"
)

# The STATE HISTORY (2026-10-25, memory surface Oracle view): one JSON line per
# consumer per CHANGE of status, appended by save_bar_record next to the record.
# The record itself holds only the latest state; this file is how a consumer's
# earned -> demoted -> earned path is told. Bounded: the last HISTORY_MAX lines.
HISTORY_NAME = "consumer_bar_history.jsonl"
HISTORY_MAX = 5000

# TG-7's bar (Decision C: the authoritative enforcement gate).
MIN_ROWS = 100
MIN_PRECISION = 0.90
# REQ-18 AC18.4: the ECE bound a flip must ALSO clear. A consumer with no
# measured ECE cannot be flipped on precision alone.
MAX_ECE = 0.05

# THE ACTING CLAUSE (2026-10-19). An asymmetric consumer changes behaviour in
# ONE direction only. The clauses above measure precision over the confidence in
# the CHOSEN answer, so for these consumers the direction that changes NOTHING
# can carry the bar. Measured on needs_action/v5 (111 rows): aggregate precision
# 0.9492 at the fitted threshold, while the acting answer ("no tool needed", the
# only one that moves a step to DIRECT) stood at 0.706 on 17 rows - about 5 of 17
# confident "no" decisions would have skipped a needed tool. So a consumer that
# ACTS on one answer must also clear precision and Wilson LB on THAT answer.
#
# Which answer acts, per consumer (the site's change, not the engine's guess):
# (needs_action, review_verdict and depth_met left 2026-11-10: retired.)
ACTING_ANSWER: Dict[str, str] = {
    "tool_approval": "yes",        # a confident "safe" would skip the user's prompt
}

# MEASURED ADOPTION. A consumer joins this set only after its cohort has been
# re-measured under the clause; otherwise a report run could silently demote a
# consumer that is deciding today, which is a policy change disguised as a tool
# run. needs_action adopted it first because its aggregate bar passed while its
# acting side did not.
# 2026-11-09: every asymmetric consumer adopts it. Measured on the d1-2B
# cohorts (all four below decide nothing today, so no status changes): the
# ACTING answer is right far less often than the other one - depth_met "no"
# 5% (yet depth_met/v4 fails only ECE 0.0516: a few more rows would have
# certified a consumer that pushes wrong extra work 95% of the time),
# tool_approval "no" 19%, review_verdict "veto" 0% (escalate_incomplete "yes"
# 59%, since retired). The pooled precision is carried by the side that
# changes nothing.
ACTING_ENFORCED = {
    "tool_approval",
}
MIN_ACTING_ROWS_ABOVE = 50

# THE HARDENED BAR (2026-10-05, Oracle Stage A). The three clauses above were
# measured to pass on evidence that proves nothing: the same input rescored many
# times counted as many rows (web_intent 654 distinct of 2690; presentation 2
# distinct of 918), a reference with one class passes any precision, and ECE on
# raw confidences says nothing about whether confidence RANKS errors. The extra
# clauses are read from an OUT-OF-FOLD calibration (scripts/fit_oracle_calibration):
#   * the reference needs both classes, the minority at least 5% of rows;
#   * error-detection AUROC >= 0.65 (0.5 is chance);
#   * a calibrated threshold exists: precision >= MIN_PRECISION there, with its
#     Wilson 95% lower bound >= MIN_WILSON_LB, on >= MIN_ROWS_ABOVE distinct rows.
MIN_MINORITY = 0.05
MIN_AUROC = 0.65
MIN_ROWS_ABOVE = 50
MIN_WILSON_LB = 0.85

# THE NO-ERROR-MASS WAIVER (2026-10-22, owner-approved after measurement):
# the minority and AUROC clauses exist to prove confidence RANKS errors, and
# they assume errors exist. A consumer that is genuinely near-perfect in its
# acting range cannot supply a 5% wrong class, so those clauses could never
# pass - the exam demands evidence of failure (measured: tool_choice/v4,
# 275 rows, 2 wrong = 0.7%; a 5% rate would have shown ~14 wrong, p < 1e-5).
# The waiver opens ONLY when the data statistically EXCLUDES the minority
# rate (one-sided binomial, p <= WAIVER_ALPHA): thin data never qualifies
# (100 rows with 4 wrong does not exclude 5%), one-class data is refused
# before it, and every remaining clause still applies at full strength.
# The waiver is re-derived on every recompute - the moment real errors
# accumulate to >= 5%, the full clauses snap back and can demote.
WAIVER_ALPHA = 0.01

# THE MINORITY COUNT (2026-11-11, owner: "fix the unsettled issues"): the
# minority clause exists to prove there are enough errors to RANK. A share
# measures that badly at scale: tool_choice/tc-decide-v9 had 110 wrong rows
# of 2353 (4.7%) - plenty to rank (OOF AUROC 0.736) - yet failed for being
# accurate, while not excluding 5% either. With at least MIN_MINORITY_ROWS
# minority rows the share clause is met by COUNT and the AUROC clause (and
# every other clause) must then pass in full; no waiver is granted. Thin data
# is unchanged: 150 rows with 6 wrong still fails the minority clause.
MIN_MINORITY_ROWS = MIN_ROWS_ABOVE

# REQ-6 AC6.1 (oracle-native-decision-surface): the SAMPLED rung's stated
# floor. `sampled` is reported between `shadow` and `enforced` ONLY when the
# consumer is sampling-eligible by the AC6.6 tier table (the caller passes it)
# AND at least one OUTCOME-labelled row exists - never inferred from a partial
# measurement. A consumer with zero outcome rows has only parity evidence and
# is reported shadow, however many incumbent-labelled rows it owns.
SAMPLED_MIN_OUTCOME_ROWS = 1


@dataclass(frozen=True)
class ConsumerBar:
    consumer_id: str
    rows: int
    precision: float
    ece: Optional[float]
    status: str          # "enforced" | "shadow" | "sampled" (AC6.1, Wave 5)
    gap: str = ""        # why it is NOT enforced ("" when enforced)
    config: Dict[str, Any] = field(default_factory=dict)

    @property
    def flipped(self) -> bool:
        return self.status == "enforced"


def derive_status(
    rows: int,
    precision: float,
    ece: Optional[float],
    *,
    min_rows: int = MIN_ROWS,
    min_precision: float = MIN_PRECISION,
    max_ece: float = MAX_ECE,
    honest: Optional[Dict[str, Any]] = None,
    sampling_eligible: bool = False,
    outcome_rows: int = 0,
) -> Tuple[str, str]:
    """``(status, gap)`` for one consumer's measurements.

    Returns ``("enforced", "")`` only when EVERY clause holds. AC6.1: a
    consumer that fails the enforcement bar but is sampling-eligible (tier
    table, caller-passed) AND has at least one OUTCOME-labelled row is
    ``sampled`` - the rung between shadow and enforced, producing the only
    evidence that can break the label ceiling. Zero outcome rows is a partial
    measurement of the rung and stays ``shadow``. Otherwise
    ``("shadow", <the first missing clause>)`` - the gap is recorded, never
    rounded up into a flip (AC22.4: no enforcement below the bar).

    ``honest`` is the out-of-fold measurement (``fit_consumer`` in
    scripts/fit_oracle_calibration.py). When given, the HARDENED bar applies and
    ``rows`` / ``precision`` / ``ece`` are ignored in favour of its numbers. The
    report and ``bar_rows`` always pass it. Without it only the three legacy
    clauses run - kept because contract tests pin that shape, not because it is
    enough to flip a consumer.
    """
    if honest is not None:
        status, gap = _derive_hardened(honest, min_rows, min_precision, max_ece)
    else:
        status, gap = _derive_legacy(rows, precision, ece,
                                     min_rows, min_precision, max_ece)
    if status == "enforced":
        return status, gap
    if sampling_eligible and outcome_rows >= SAMPLED_MIN_OUTCOME_ROWS:
        return "sampled", f"enforcement bar unmet ({gap}); rung live"
    return status, gap


def _derive_legacy(
    rows: int, precision: float, ece: Optional[float],
    min_rows: int, min_precision: float, max_ece: float,
) -> Tuple[str, str]:
    """The three pre-hardening clauses (extracted verbatim; the legacy shape
    is pinned by contract tests)."""
    if rows < min_rows:
        return "shadow", f"rows {rows} < {min_rows}"
    if precision < min_precision:
        return "shadow", f"precision {precision:.3f} < {min_precision:.2f}"
    if ece is None:
        # AC18.4: precision alone is NOT enough — an uncalibrated distribution
        # may not be enforced on.
        return "shadow", "ECE not measured (precision alone cannot flip)"
    if ece > max_ece:
        return "shadow", f"ECE {ece:.3f} > {max_ece:.2f}"
    return "enforced", ""


def _excludes_error_rate(n: int, wrong: int, rate: float,
                         alpha: float = WAIVER_ALPHA) -> bool:
    """True when <= ``wrong`` errors in ``n`` rows makes a ``rate`` error rate
    statistically implausible (one-sided binomial, p <= alpha).

    Pure Python in log space (no new dependency); exact for the sizes the bar
    ever sees. ``False`` on any degenerate input - the waiver fails closed."""
    if n <= 0 or wrong < 0 or wrong > n or not 0.0 < rate < 1.0:
        return False
    import math

    p = 0.0
    for k in range(0, wrong + 1):
        try:
            logpmf = (
                math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
                + k * math.log(rate) + (n - k) * math.log(1.0 - rate)
            )
        except ValueError:  # noqa: BLE001 - fail closed, never open
            return False
        p += math.exp(logpmf)
    return p <= alpha


def _derive_hardened(
    h: Dict[str, Any], min_rows: int, min_precision: float, max_ece: float,
) -> Tuple[str, str]:
    """The hardened clauses, in order; the first one missing is the gap."""
    n = int(h.get("rows_distinct") or 0)
    if n < min_rows:
        return "shadow", f"distinct rows {n} < {min_rows}"
    cls = h.get("classes") or {}
    a, b = int(cls.get("correct") or 0), int(cls.get("wrong") or 0)
    if a == 0 or b == 0:
        return "shadow", (
            f"reference has one class only (correct {a}, wrong {b}): "
            "precision and AUROC prove nothing"
        )
    minority = min(a, b) / (a + b)
    waiver = ""
    if minority < MIN_MINORITY:
        # THE NO-ERROR-MASS WAIVER (2026-10-22): see WAIVER_ALPHA above. The
        # wrong class is under 5% - either the evidence is thin (shadow, the
        # gap names it) or the consumer is genuinely that good and the data
        # excludes a 5% rate outright (the minority+AUROC clauses are
        # untestable, not failed; every other clause still applies in full).
        if _excludes_error_rate(n, b, MIN_MINORITY):
            waiver = (
                f"no-error-mass waiver: {b} wrong in {n} rows excludes a "
                f"{MIN_MINORITY:.0%} error rate (p <= {WAIVER_ALPHA}); "
                "minority+AUROC untestable, not failed"
            )
        elif min(a, b) >= MIN_MINORITY_ROWS:
            pass  # enough errors to rank: the AUROC clause must prove it
        else:
            return "shadow", f"minority class {minority:.1%} < {MIN_MINORITY:.0%}"
    oof = h.get("oof") or {}
    auroc = oof.get("auroc")
    if not waiver and (auroc is None or auroc < MIN_AUROC):
        return "shadow", f"oof AUROC {auroc} < {MIN_AUROC} (confidence does not rank errors)"
    # THE TRIVIAL-RULE CLAUSE (2026-11-09, owner): the model must beat a
    # rule that decides WITHOUT it - from the proposed tool alone, or the
    # base rate / most common answer (fit_oracle_calibration.rule_baseline,
    # same folds). Measured: on tool_approval such a rule passed the bar by
    # itself - it measured which tools were broken on this machine. It
    # judges the DECISION, so the no-error-mass waiver does not lift it. A
    # record fitted before the clause carries no baseline and is judged
    # without it until it is refitted.
    bl = h.get("baseline") or {}
    if bl.get("model") is not None and bl.get("rule") is not None \
            and bl["model"] <= bl["rule"]:
        return "shadow", (
            f"does not beat a trivial rule ({bl.get('metric')}: model "
            f"{bl['model']}, rule {bl['rule']} from the input key alone)"
        )
    t = h.get("threshold")
    above = int(h.get("rows_above") or 0)
    prec, wlb = oof.get("precision_at_t"), oof.get("wilson_lb")
    if t is None:
        return "shadow", (
            f"no calibrated threshold gives precision >= {min_precision:.2f} "
            f"(Wilson LB >= {MIN_WILSON_LB}) on >= {MIN_ROWS_ABOVE} distinct rows"
        )
    # A threshold in the file is not trusted on its own: re-check what it implies.
    if above < MIN_ROWS_ABOVE:
        return "shadow", f"rows above threshold {above} < {MIN_ROWS_ABOVE}"
    if prec is None or prec < min_precision:
        return "shadow", f"oof precision at threshold {prec} < {min_precision:.2f}"
    if wlb is None or wlb < MIN_WILSON_LB:
        return "shadow", f"Wilson lower bound {wlb} < {MIN_WILSON_LB}"
    ece = oof.get("ece")
    if ece is None or ece > max_ece:
        return "shadow", f"oof calibrated ECE {ece} > {max_ece:.2f}"
    # The ACTING clause: only the answer that changes behaviour is graded, and
    # only for consumers that adopted it (see ACTING_ENFORCED).
    if h.get("acting_required"):
        ans = str(oof.get("acting_answer") or "?")
        a_above = int(oof.get("acting_rows_above") or 0)
        a_prec = oof.get("acting_precision")
        a_wlb = oof.get("acting_wilson_lb")
        if a_above < MIN_ACTING_ROWS_ABOVE:
            return "shadow", (
                f"acting answer '{ans}' has {a_above} rows above threshold "
                f"< {MIN_ACTING_ROWS_ABOVE}"
            )
        if a_prec is None or a_prec < min_precision:
            return "shadow", (
                f"acting answer '{ans}' precision {a_prec} < {min_precision:.2f} "
                "(the aggregate is carried by the direction that changes nothing)"
            )
        if a_wlb is None or a_wlb < MIN_WILSON_LB:
            return "shadow", (
                f"acting answer '{ans}' Wilson LB {a_wlb} < {MIN_WILSON_LB}"
            )
    if waiver:
        return "enforced", waiver
    return "enforced", ""


def build_bar(
    consumer_id: str,
    measured: Dict[str, Any],
    *,
    config: Optional[Dict[str, Any]] = None,
) -> ConsumerBar:
    """One consumer's bar record from its measured numbers."""
    rows = int(measured.get("rows") or 0)
    precision = float(measured.get("precision") or 0.0)
    ece_raw = measured.get("ece")
    ece = None if ece_raw is None else float(ece_raw)
    status, gap = derive_status(
        rows, precision, ece, honest=measured.get("honest"),
        sampling_eligible=bool(measured.get("sampling_eligible")),
        outcome_rows=int(measured.get("outcome_rows") or 0),
    )
    return ConsumerBar(
        consumer_id=consumer_id, rows=rows, precision=round(precision, 4),
        ece=None if ece is None else round(ece, 4), status=status, gap=gap,
        config=dict(config or {}),
    )


def record_bars(
    measured: Dict[str, Dict[str, Any]],
    *,
    config: Optional[Dict[str, Any]] = None,
    config_of: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, ConsumerBar]:
    """Build and persist the bar record for every measured consumer.

    ``config`` is the SHARED measurement configuration. ``config_of(cid)``,
    when given, merges PER-CONSUMER fields on top of it (REQ-2 AC2.1: the
    decision identity and criteria hash belong to the decision point, not to
    the shared header).
    """
    record = {
        cid: build_bar(
            cid, m,
            config=(
                {**dict(config or {}), **dict(config_of(cid))}
                if config_of is not None else config
            ),
        )
        for cid, m in (measured or {}).items()
    }
    save_bar_record(record)
    return record


def history_path(record_path: Optional[Path] = None) -> Path:
    """The history file that sits beside a bar record."""
    return (Path(record_path) if record_path else BAR_PATH).parent / HISTORY_NAME


def read_history_lines(path: Path) -> list:
    """The parsed lines of a history file, oldest first. Absent/unreadable = [];
    a malformed line is skipped."""
    out: list = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("consumer") and row.get("status"):
                    out.append(row)
    except OSError:
        pass
    return out


def write_history_lines(path: Path, rows: list) -> None:
    """Replace the history file with the LAST HISTORY_MAX rows (temp file + rename)."""
    rows = rows[-HISTORY_MAX:]
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:     # LF on every OS: the file is committed
        fh.write("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    tmp.replace(path)


def append_history(record: Dict[str, ConsumerBar], path: Path,
                   at: Optional[str] = None) -> int:
    """Append one line per consumer whose status differs from its LAST line in
    ``path`` (or that has none). Returns the number of lines added. The compare
    is against the history itself, so a re-save of an unchanged record adds nothing.
    Best-effort: never raises."""
    try:
        existing = read_history_lines(path)
        last = {r["consumer"]: r["status"] for r in existing}
        stamp = at or datetime.now(timezone.utc).isoformat(timespec="seconds")
        added = [
            {"at": stamp, "consumer": cid, "status": bar.status, "gap": bar.gap}
            for cid, bar in sorted(record.items()) if last.get(cid) != bar.status
        ]
        if not added:
            return 0
        if len(existing) + len(added) > HISTORY_MAX:
            write_history_lines(path, existing + added)
        else:
            with open(path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write("".join(json.dumps(r, sort_keys=True) + "\n" for r in added))
        return len(added)
    except Exception as e:  # noqa: BLE001 - history is best-effort
        logger.warning("consumer_bar: history write failed (%r)", e)
        return 0


def save_bar_record(record: Dict[str, ConsumerBar], path: Optional[Path] = None) -> None:
    """Persist the record (and append any status change to the history file
    beside it). Best-effort — never raises."""
    target = Path(path) if path else BAR_PATH
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                {cid: asdict(bar) for cid, bar in record.items()},
                indent=2, sort_keys=True,
            ),
            encoding="utf-8",
        )
    except Exception as e:  # noqa: BLE001 — recording is best-effort
        logger.warning("consumer_bar: write failed (%r)", e)
        return
    append_history(record, history_path(target))


def load_bar_record(path: Optional[Path] = None) -> Dict[str, ConsumerBar]:
    """Read the record. An absent/unreadable file is EMPTY, never fatal."""
    target = Path(path) if path else BAR_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, ConsumerBar] = {}
    for cid, payload in (raw or {}).items():
        try:
            out[cid] = ConsumerBar(**payload)
        except Exception:  # noqa: BLE001 — a malformed row is skipped
            continue
    return out


def superseded_flips(
    record: Dict[str, ConsumerBar],
    deployed: Dict[str, Any],
    criteria_hash_of: Optional[Callable[[str], str]] = None,
) -> list:
    """AC31.6 + REQ-2 AC2.3: consumers ENFORCED on a configuration that has
    since moved.

    Returns their ids. A flip is only valid for the configuration it was
    measured at; when the deployed backend/cap/variant differs, the flip must
    be re-validated (or reverted to shadow) rather than silently standing.

    REQ-2 (docs/specs/oracle-native-decision-surface) adds the READOUT to the
    compared scalars and the CRITERIA to the comparison: a flip measured under
    the retired letter readout, or under criteria that have since been edited,
    cannot stand (AC2.3). `criteria_hash_of(cid)` supplies the DEPLOYED criteria
    hash - it is per-consumer, so it cannot live in the shared `deployed` dict.

    KNOWN LIMIT (AC13.8, stated not fixed): this function returns early unless
    ``bar.flipped`` - i.e. ``status == "enforced"``. A ``sampled`` consumer is
    therefore never reported as superseded. Acceptable today, because a sampled
    consumer is not enforcing anything, but it is a real gap once the sampled
    rung (Wave 5) is live.
    """
    out: list = []
    for cid, bar in (record or {}).items():
        if not bar.flipped:
            continue
        measured_at = bar.config or {}
        superseded = False
        for key in ("candidate_cap", "backend_id", "variant", "readout_mode"):
            if key in measured_at and key in deployed:
                if measured_at[key] != deployed[key]:
                    superseded = True
                    break
        if not superseded and criteria_hash_of is not None:
            recorded = measured_at.get("criteria_hash")
            wanted = criteria_hash_of(cid)
            if recorded and wanted and recorded != wanted:
                superseded = True
        if superseded:
            out.append(cid)
    return sorted(out)
