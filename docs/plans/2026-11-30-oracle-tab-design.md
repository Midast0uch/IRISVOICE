# Oracle tab redesign — design

Date: 2026-11-30. Status: approved by the owner (design), not built.
Surface: the memory cortex's Oracle lens (`lib/memory/scene/engine.ts`, `GET /api/memory/oracle`).
Read first: `docs/architecture/oracle.md` (section 0 above all: never mix results),
`docs/Design/Memory-Cortex/MEMORY-INTERFACE.md` §3.6 (the Oracle view this replaces).

## 0. Owner revision, 2026-11-30 (after the first build) - read first

- **The hourly tick ring is gone.** The owner did not like it; separate dots felt disconnected too. In its place: the
  **living rim** - one band of light around the iris, made of the same kind of points as its fibres. Each recent
  decision is a swell in the band at its job's angle (newest where the slice ends); a live decision pulses out of the
  pupil along its job's fibres and becomes the newest swell, pushing the older ones along; a wrong one is a red bruise
  that heals as it ages; the band breathes faster while the Oracle is busy. Hover the rim: the nearest decision in one
  line; click: the light goes back into the pupil (a replay of its options) and its card docks on the right with
  "was it the right choice? yes / no". The hour level is gone (API `recent.latest`: each job's newest 40 decisions).
- **Alive without Follow:** live Oracle decisions always reach the lens (they were dropped unless Follow was on).
- **Plain language, not dumbed down:** each job card leads with what the job does (`about`), what it is doing now,
  its last day, the checks it passed and what it still needs; the technical lines sit under "details". A first-visit
  card explains the eye. Breadcrumb names the job and the decision; ← → move between jobs; no wheel zoom here.
- **The first missing rung is pulsing white** (amber already means "trying out").
- **Lens changes:** with the galaxy on, the skin's points never pass through the old sphere: they swirl out of a vortex
  at the core; the rim exhales outward and dissolves when the lens is left.
- **Your verdicts in the report:** `consumer_enforcement_report.py --labels user` measures them as their own cohort
  (label_source "user"); it never writes the bar record.

Second owner revision, 2026-12-01 ("which slice is which"; "the eye moves left and gets cut off"; "less information
once I click"):

- **The eye never moves.** In the Oracle lens the reading panel is always open on the right; the iris sits centred in
  the space left of it and the camera distance fits the iris, its rim and the slice names into that space (resize-aware).
- **Every slice has its name** outside the rim, with what it does now in its status colour (and "new" for a new job);
  a clear seam separates the slices; hover a name to light its slice, click it to open the job.
- **The resting panel is an overview:** what the Oracle is, the last day's total, and every job grouped by the kind of
  question (understanding you / choosing what to do / keeping you safe / checking the work), each a clickable row;
  "how to read the eye" replaces the first-visit card (open until closed once).
- **The job card has sections:** what it does, the question it answers, now, last day, its latest decisions (clickable),
  and "before it may decide alone" as a checklist with each check's number against its limit; details are labelled rows.
- **The decision card:** the question, the answers it weighed as bars, what happened (and why IRIS used its own rule
  when the job was below its threshold), your verdict, older/newer.

Sections 2-3 below describe the first build; where they mention ticks and hours, section 0 replaces them.

## 1. Why

The tab showed what each consumer EARNED (the bar) and nothing it DID. Measured on
2026-11-30: five consumers read "trusted" while two decide; route_v2's "trusted" came from
parity rows that copy a rule; browser_next and click_safety were missing; the per-day picture
of right and wrong decisions did not exist. The owner wants the tab to serve four goals, in
this order:

1. **Trust and correct** — were its recent decisions right; mark a wrong one so it learns
   from real use (today it learns almost only from eval runs).
2. **Explain one decision** — what it chose, against what, how sure, in which turn.
3. **See it learn** — which part of the bar holds a job back, and how far it is.
4. **See what it saves** — measured time saved, with its source.

And one new capability: **switch a job on from the tab** once it has truly earned the bar.

The first fix (a list panel beside the iris, 2026-11-30) is withdrawn: it competed with the
iris and did not fit the lens. Everything below lives IN the iris.

## 2. The picture — one meaning per element

```
                 hourly ticks (24 h)   <- outer ring: how much it decided, red tip = a wrong one
              ┌───────────────────┐
              │ rung 10  (acting) │   <- one sector per consumer, equal, grouped by purpose
              │ ...               │      ten rungs = the ten bar clauses, inside -> out
              │ rung 1   (rows)   │      lit = met · amber = the first missing · faint = not reached
              └────────(pupil)────┘   <- live decisions only: ray in, options as arcs
```

| Element | Meaning | Built on |
|---|---|---|
| Sector | one declared consumer; equal width; grouped by purpose (`JOB_ORDER`) | `ORC`, `NSEC`, `aInfo.x` |
| Fibre colour | the STATE: cyan trusted (it decides), amber trying out (sampled), grey watching, dim measuring-only. From `acts.mode`, never from the bar alone | `uSecState` |
| Ten rungs | the bar's clauses in the bar's order (`_bar_clauses` ids: rows, classes, minority, auroc, rule, precision, wilson, rows_above, ece, acting); a clause that does not apply is drawn faint and skipped | `aInfo.y` (`ft`) banded into 10; replaces the continuous `uSecProg` fill |
| White rung | the first missing clause — what holds the job back; a pulsing WHITE band (amber already means "trying out"; seen live 2026-11-30) | new uniform `uSecGap[32]` |
| Outer ticks | 24 hourly bins: length = decisions that hour (log scale), red tip = at least one wrong decision that hour; acted decisions solid, shadow decisions faint | new SVG layer like `liveSvg` |
| Amber sector outline | READY: every rung lit, switchable, not on — the job can be switched on (section 5) | new |
| Pupil | live decisions only (unchanged): the ray from the sector, options as arcs | `pupilDecision`, `liveSvg` |

Colour has one meaning each: cyan/amber/grey are states; red appears ONLY for wrong decisions;
amber outline only for READY. The first sketch's beads (cyan = trusted AND right) are dropped.

**The day's totals do not sit on the pupil** (owner, 2026-11-30). In the Oracle lens the HUD
stats corner (`#stats`, top right — the claims · moments · strands line in the other lenses)
shows "N decisions today · M acted", with the same open/close detail it has today. The pupil
stays free for the live arcs.

## 3. Interaction

Same grammar as the rest of the memory (MEMORY-INTERFACE §4.1): hover identifies, click
focuses, Esc steps out one level.

| Gesture | Result |
|---|---|
| hover a rung | its clause in words, value against limit ("ranks its errors - AUROC 0.63, needs 0.65") |
| hover a sector | the sector card (kept): state, what it does now (`acts.why`), the bar on which stamp |
| click a sector | focus card (kept: ladder, curve, history) + one line "needs N more rows - about M days at the current rate" + the switch (section 5) |
| hover a tick | "14:00 - 23 decisions, 21 right, 1 wrong, 1 unlabelled" |
| click a tick | the decisions of that hour as a short column of rows beside the sector (newest first, at most 20, each: chosen vs needed, % sure) |
| click a decision | REPLAY: the ray runs from the tick into the pupil, the pupil redraws that decision's options as arcs; the decision card opens (below) |
| hover the pupil | the Oracle card (kept) + measured time saved, each figure with its source (section 4.4) |
| Esc | decision -> hour -> sector -> ring |

**Decision card** — chosen answer; the needed answer (the reference) when one exists; % sure;
route (class / shortlist / sampled / enforced / shadow); stamp; time; "open its turn"
(`turn:<conv>:<turn>`, "not in this view" for eval turns); and **right / wrong** (section 4.3).
Parity rows say "agreed / disagreed with the incumbent", never "right / wrong".

## 4. Data

### 4.1 `GET /api/memory/oracle` (extended)

Per consumer, beside today's fields (`state`, `acts`, `stamp`, `clauses`, `first_missing`,
`curve`, `history`, `retired`):

- `hours`: 24 bins `{h, n, acted, right, wrong, unlabelled}` for the last 24 hours, per
  cohort kept apart — a bin carries the counts of the consumer's ACTED cohorts and, separately,
  its shadow cohorts (oracle.md §0: never pool). Labels by the report's own rule
  (`surface_queries._decision_label`: `decision_label` + `class_margin_confidence`).
- `ready`: bool + `ready_why` (section 5).
- `eta`: `{rows_needed, rows_per_day, days}` or null (rows_needed from the `rows` clause and
  the `rows_above` clause; rows_per_day from the last 7 days of that cohort).

Top level: `today: {decisions, acted}` for the stats corner; `window: {from, to, rows}`.

**Read cost.** A time filter cannot stop SQLite's backward scan (measured 2026-11-30: the
24 h query with `created_at >=` read the whole table, 9.4 s cold, plan `SCAN system_events`).
The reader pages back by `rowid` (`WHERE rowid < ? ORDER BY rowid DESC LIMIT 3000`, 0.02 s a
page) and stops at the first row older than the window, with a hard cap of 20,000 rows. 24 h
was 4,466 rows on 2026-11-30 (two pages). No new index (an index can take the answer path's
planner: standard S2).

### 4.2 `GET /api/memory/oracle/decisions?consumer=&from=&to=` (new)

The decisions of one hour for one consumer: at most 20, newest first, each
`{event_id, at, session, turn, chosen, reference, confidence, route, stamp, label_source,
label, options: [{name, p}] (top 8), user_label}`. Options come from `candidates` /
`candidate_probs` as the live tap already reads them (`memory_live._options`). Read-only,
bounded, same paging reader.

### 4.3 The user's label — `POST /api/memory/oracle/label` (new write)

`{event_id, verdict: "right" | "wrong"}`; `POST .../label/undo` within 10 minutes, once (the
corrections pattern, `backend/memory/corrections.py`).

- Stored in a new table `oracle_user_labels(event_id PRIMARY KEY, verdict, at)` in the app
  store, written only through `db.app_write` on the memory interface's writer.
- The ledger row is never edited.
- The report reads user labels as their OWN cohort: `label_source = "user"`. A user label is
  never pooled with eval or outcome labels; `consumer_enforcement_report.py --labels user`
  measures it on its own. Whether user labels may feed the bar is a later owner decision; this
  design only records and shows them.
- The card shows the user's verdict when one exists ("you said: wrong").

### 4.4 Time saved

Only measured figures, each with its cohort: a committed `benchmarks/oracle_savings.json`
(`[{consumer, task, with_s, without_s, run, date, note}]`), seeded from the measured rows in
oracle.md §8.1 (c14: 73 s with the class decision vs 126 s without; c13: 59.7 s vs 77.6 s) and
appended by hand or by the A/B script when a new same-conditions run is made. No figure is
derived per decision. With no entry the card says "not measured".

## 5. Switching a job on from the tab (reverses MEMORY-INTERFACE §3.6 "the view never toggles")

Today the owner's switch is `IRIS_DECISION_ENFORCE` in `.env`, read at start; a change needs a
restart (oracle.md §11.1).

- **Store:** `data/oracle_owner_switch.json` `{consumer: {on, at}}`, written atomically
  (temp + rename) by `POST /api/memory/oracle/switch {consumer, on}`.
  `decision_engine._owner_allow_list` returns the env list UNION the file's `on` entries; the
  file is read when its mtime changes (as `oracle_calibration` does), so a switch applies at
  the next decision, no restart. The env list still works; the file cannot switch OFF an env
  entry (the card says "switched on in .env").
- **Switch on is offered only when READY**, all of:
  1. the consumer is in `CONSUMERS` (a full decision path), not in `REFUSED_CONSUMERS`, not in
     `NO_DECISION_SITE`;
  2. its bar record is `enforced` on the active identity (`_bar_record_enforced`);
  3. a threshold is fitted for that identity and the configuration is not stale
     (`_enforcement`'s keys 3 and 4);
  4. the record is SCOPED (`config.criteria_version` present) and its cohort is labelled by an
     outside label, not parity (the route_v2/binary-v1 trap: earned by copying the rule).
  The server re-checks every condition at the POST; the button is only a view of the check.
- **Not ready:** the card says what is missing in words (`ready_why`), e.g. "it has only a
  sampled path - switching it on needs a decision site in code" (browser_next, click_safety),
  "earned, but nothing in IRIS reads its answer" (user_feedback).
- **Switch on:** two steps in the card (the button, then "yes, let it decide"). **Switch off:**
  one click, always available. Every change is appended to the bar history file with
  `by: "owner"`, and the card shows "switched on by you, <date>".
- **State today (2026-11-30):** nothing new is ready. tool_choice and web_intent are on (env);
  route_v2's live cohort fails the AUROC clause; browser_next / click_safety lack a full path;
  tool_approval has no site; call_closing is refused. The switch matters for jobs that earn the
  bar later.

## 5b. New jobs and new sectors

**How a job is born today (checked 2026-11-30): code only.** Nothing in IRIS suggests or
creates an Oracle job. A new one needs, in code: a declaration (`CONSUMER_DECLARATIONS`), a
job (`ORACLE_JOBS` / `CONSUMER_JOBS`), a call site that asks it (`register_declared` +
`decide` / `shadow`), a row writer with a `criteria_version` stamp and a reference or outside
label, and - to be switchable - membership of `CONSUMERS` and a decision site (or a sampling
tier). oracle.md §9 decides whether a job fits at all: the answer must be IN the input (sort
or pick, never predict), it must save work on the answer path, and an incumbent plus an
outside label must exist.

**What the tab does with a new job - automatically, no frontend edit:**

- The view lists every DECLARED consumer (done 2026-11-30), so a new consumer gets a sector the
  moment it is declared, even before its first row or bar record.
- The purpose groups, their order and the plain words come from the BACKEND, not from
  `engine.ts`: `GET /api/memory/oracle` adds `jobs: [{name, question, order}]` (from
  `ORACLE_JOBS`) and a `word` per consumer (a new short `plain` field on the declaration). The
  hard-coded `JOB_ORDER` / `ORACLE_PLAIN` go. (Failure this prevents: web_intent's job
  `interpret_web` was missing from `JOB_ORDER` and sorted last.) A consumer with no `plain` word
  shows its id; a job with no order goes last - both visible, never hidden.
- **Birth state:** a new sector draws grey (watching), all rungs faint, the first rung ("enough
  examples") amber, and a small "new" mark on its label for its first 7 days (from the first
  row's time). Its tick ring fills as rows arrive. It needs nothing else from the owner.
- **Growth:** as the bar is met the rungs light; when all are lit and the READY rules hold
  (section 5) the amber outline appears and the owner can switch it on.
- **Retirement:** an undeclared bar row is marked `retired` and not drawn (done 2026-11-30);
  its sector leaves the ring at the next load.
- **Capacity:** `MAXSEC = 32` sectors (shader arrays). 8 are in use. Past 32 the lens draws
  the first 32 by job order and the stats corner says how many are not shown.

**Suggesting new jobs - not in this design.** Detecting candidate decision points (a repeated
incumbent choice over a fixed option set, with an outside label available) is a separate,
offline analysis and an owner decision. The tab shows jobs; it does not propose them. If such
an analysis is built later, its candidates belong in a report, never as sectors, until code
declares them.

## 6. Removed

The list panel (`#orclist`, `renderOrcList`, its CSS in `markup.ts`) and the continuous
`uSecProg` fill. Its data moves into the rungs, the ticks and the cards.

## 7. Errors

- Ledger unreadable: rungs and states still draw from the bar record; the tick ring is absent
  and the stats corner says "recent decisions could not be read". Never a 500 for the lens.
- A label or switch write fails: the card says so, nothing changes on screen, the server logs
  with a request ref (`_serve`).
- An older backend without the new fields: the lens draws as today (fields optional).

## 8. Tests and guards (contract tests; each must fail on the old code)

- `hours`: bins per cohort, never pooled; labels by the report's rule; the reader stops at the
  window edge and never reads past the cap; a 24 h read on a 100k-row fixture stays under one
  page count bound.
- `decisions`: bounded (20), options top 8, eval turns flagged.
- user label: stored in its own table, the ledger row unchanged, undo once within 10 minutes,
  the report keeps `label_source = "user"` apart.
- switch: refused for each failing READY condition (one test per condition, including the
  parity-stamp case); applies without restart (`decides()` sees it after the file write);
  off always allowed; the env entry cannot be switched off from the file.
- view: no store write outside the two endpoints.
- new job: a consumer added only to `CONSUMER_DECLARATIONS` (+ a job in `ORACLE_JOBS`) appears in the view with its group, order and word from the API, birth state, no `engine.ts` edit; `engine.ts` holds no consumer or job id list (a source test).
- Live check: backend + a short web/browser eval; the ticks, a replay and a label on a real
  row; a switch on/off cycle on a test consumer with the gate log line
  (`Oracle enforcement: deciding=[...]`).

## 9. Not this

A pooled score; per-decision time-saved estimates; user labels feeding the bar (later owner
decision); creating new consumers from the tab; a 7-day view (the hour ring first); any
redesign of the other lenses; new indexes on `system_events`.

## 10. Docs to change with the build

`MEMORY-INTERFACE.md` §3.6 (the view may switch a READY job; rungs, ticks, replay),
`oracle.md` §4.6 (the owner-switch file beside the env list) and §11.1.
