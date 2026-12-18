# KR5 handoff for the next IRIS session

**Keep continuous review open.** Start at the last good artifact. GLM
produced one checked file, but its planned review never ran, its export
warnings could not trigger automatic repair, and its reply contradicted the
turn status. DeepSeek stopped before assembly. These are different failures.

Read [the measured baseline](der-clm-audit.md#kr5-unassisted-creative-review)
and [the acceptance gate](tasks.md#kr--unassisted-media-delivery-and-review).
Build history lives in MCM. Start with `pin_b58737d52f46` (follow-up trace),
`pin_1ac7d30faaf8` (paired results), `pin_2f9a00fe54b8` (DeepSeek) and
`pin_36ec1da779a9` (reasoning continuity). Application plate research
`pin_ebed62519b0b` is independent of this gate.

## First reproduce the failures

The run used efc43ebf plus existing local configuration changes.
36bcee9d recorded the first measurements. Use the original developer
machine for the private traces. Preserve old projects and compare in fresh
ones. The following PowerShell reads existing evidence from the repo root.
The panel writes a new report in the temporary directory.

```powershell
$field = 'D:/IRIS/scratch/alone/fieldwork'
$board = 'D:/IRIS/store/boards/krib-kr5-glm/board.json'
$logs = @("$field/krib-kr5-ds.out", "$field/krib-kr5-glm.out")
Get-FileHash -LiteralPath $logs -Algorithm SHA256
Select-String -LiteralPath $logs -Pattern 'Aborted .*downstream|split s3.*resolved|no plan step completed|checked export facts|coverage_stall|run grade|video_export obj:'
Get-FileHash -LiteralPath "$field/krib-kr5-glm/KRIB RUN promo.mp4"
$report = Join-Path $env:TEMP ("kr5-" + [guid]::NewGuid() + ".html")
.venv/Scripts/python.exe -m scripts.der_replay_panel --out $report --validate --board $board @logs
```

Original log SHA-256 values in DS, GLM order

```text
e0c06b34f9213054b4b7c432c165d5a655381a32cb2dd279ab817e840329fb21
c41a50d3ff95b46bf03326e5740ef27f2105ddc42d60533b8e132e8fb8bbd5ae
```

Compare each sibling project’s `trial.json` fields `reply.status`,
`reply.text`, `reply.turn_id` and `reply_s`. The existing local report
and contact sheet are in `D:/IRIS/KribRun/KR5-Review/`. Replay indexes
events and runs selected checks. It cannot reconstruct a provider decision
or prove which warning the model understood. Baseline exit code 1 includes
1 integrity, 4 tool-resolution and 7 vision-routing failures. Keep those
visible and separate from changes under test.

## Evidence trail

Line numbers are one-based in the original logs. Search by event if the
files differ. Code locations below are relative to `backend/`.

| GLM log | Observation | Consequence to investigate |
| --- | --- | --- |
| 1539, 3167, 4333 | Failures of x8 and x9 aborted successors including x12 (p7_review) and x13 (p8_deliver). | Review depended on the original plan surviving. |
| 1143–3916 | 18 edits against changed state were rejected on obj:b513e11292ba. | Check concurrent writers and stale base versions. The rejections alone do not prove a race. |
| 4332–4333, 4493, 4523 | steer-14 was assigned edit planning. It exported the movie successfully at 11:12:34 and settled successfully. | The exporting operation differed from the designated delivery part. Inspect the accepted lineage and receipt. |
| 4535, 4546, 4657 | No verified final assembly. Coverage stalled at 0.583 and steering replanned. | The generic diagnostic cannot distinguish missing receipt, owner mismatch and step eligibility. |
| 4566, 4674, 4723, 4737–4745 | A new review, steer-20, depended on steer-19. A video_edit call returned ok. The operation failed, review was aborted and the run ended with five facts open. | Compare tool outcome, expected output, node verdict, recovery counter and terminal text separately. |

Inspect `versions["obj:b513e11292ba-export"][0]` in the board. Its
`meta.from_version` is 28, preset final, checks passed. Compare its blob
digest with the file and the baseline. The three measured areas in
`meta.review.areas` were freeze, tone and overlay. The support for
automatic repair is narrower than detection. In `workspace/defects.py`
lines 24, 136–143 and 291, those three areas are low severity and
`open_defects` admits medium or higher. None could open a revision by
itself. The independent review operations were also aborted. This
explains how a 5.8 s warning could survive. It does not show that GLM
deliberately dismissed it.

| DeepSeek log | Observation | Consequence to investigate |
| --- | --- | --- |
| 1340–1654, 2409, 2517 | Repeated clip groups, followed by labeled sheets and optical-flow analysis. | Distinguish a repeated view from a new measurement on the same source. |
| 2918, 3920–3928 | s3 failed, five successors were aborted, nested winners restored s3 and s4 started at 10:46:19. | Preserve this recovery behavior. The split did not permanently lose s4. |
| 4533, 4568 | Audio analysis succeeded at 10:55:22. The 600 s stagnation check ended s4 at 10:56:19. | A successful call does not establish meaningful progress. No cut reached creative review. |

## Repair order and proof required

Use existing DER operations, evidence, board revisions and keeper recovery.
Keep one coherent task across native Workspace and Workbench callbacks.
Do not assign a fresh reasoning context to every operation. Preserve the
agent's choice of technique, medium and style.

1. **Trace evidence authority before changing routing.** Follow
   `agent/node_executor.py:1251` (film_export), `agent/kernel/der/run.py:638`
   (_film_delivery), `finalize.py:1691`, `agent/goal_contract.py:608`,
   then the final recheck in `run.py:2152` and synthesis in
   `agent/kernel/der/report.py`. Capture the candidate step, owner, accepted
   winner, receipt presence and rejection reason at each boundary. Avoid
   raw prompts and private payloads. The owner filter is a strong explanation
   for KR5. The exact skipped condition was not logged. Reproduce it before
   relaxing any check. Allow a replacement to inherit delivery only through
   explicit authorization for the same work. Recheck project, design,
   linked inputs, blueprint, export version, file identity and actual media.
   Reject losing branches, drafts, deleted outputs and stale files. Reopen
   affected facts on change. Preserve unrelated verified work. A valid file
   can satisfy delivery facts while review is pending. An error response
   should identify any surviving file and clearly state what remains open.
   Verify the same outcome in turn.end, visible text, UI and speech.

2. **Carry review obligations with the work.** Trace `workspace/video_tools.py:1923`,
   `workspace/defects.py:267`, `agent/kernel/der/node.py:2000`,
   `run.py:463` and `recovery.py:775`. Use the existing measurement,
   accepted operation and board identity to reconcile outstanding findings
   at settle, replan, retry and recovery. Replacing a reviewer should
   preserve unfinished checks for the current artifact. A user cancellation
   must stop execution. Resume only on authorized continuation. Retire
   superseded work, remeasure affected regions, and deduplicate equivalent
   findings. Check `agent/resume_ticket.py:127,238` explicitly. Five recent
   slips can omit an older obligation. Restore outstanding references and
   revalidate them before giving credit. Never replay a write on restart.

3. **Give the model a contextual decision.** Keep hard technical failures
   distinct from aesthetic observations. Supply the current artifact, user
   intent, affected interval or region, neighboring context and confidence
   via existing review surfaces. Let the agent correct it, retain it for a
   specific supported reason, or request more inspection. Missing evidence
   stays unresolved. Tie decisions to the reviewed revision. Require a
   fresh comparison after correction, including unchanged surroundings.
   Preserve existing rollback and round bounds. If exhausted, report
   unresolved quality. Avoid blanket severity promotion, forced cuts or
   provider-specific prompt patches. Compare an intentional hold with an
   accidental long freeze. Check moving color footage with clipped luma,
   transparent padding versus visible ink, and the supplied logo versus
   recreated lettering. These are diagnostic examples, not editing rules.

4. **Reconcile progress and retries.** Compare `progress_identity` in
   `agent/node_executor.py`, turn refresh at `agent/kernel/der/node.py:3290`
   and the clock in `run.py:146–159,957`. Trace what changed and why it
   earned local or turn credit. A novel verified measurement can advance
   the current operation without a write. Duplicated results, retries,
   annotation changes and token use alone should not renew the clock.
   Preserve the wall backstop. In `recovery.py:1528,1805` and
   `agent/tool_decision.py:2980`, recovery counts reported failures by
   objective and tool label. Check whether one failed operation can be
   counted twice. The log message alone does not establish two failed
   renderer calls. Measure stale writes per base version and reconcile
   current state before retrying. Retain parallel independent work and
   stale-write protection. Separate provider latency from render time.

## Before closing the gate

- Replay the recorded faults before and after each isolated change. The
  existing panel has limited scenarios. Label anything it cannot verify.
  Include same-plate edits, changed linked inputs, cancellation, missing
  probes, restart, regression rollback and a Workbench file changed after
  verification. Verify identical evidence rules through both tool paths.
- Run unchanged blueprint, pixel_lints, reel_program, revision_loop and
  video_inspect contract suites (138 passed at baseline). Follow the repo
  kernel manifest and globals checks for runtime changes. Keep existing
  tests and loads intact. Commit, pin and measure each stage with both models.
- Only then repeat the original brief in independent fresh projects on
  one frozen build, DeepSeek then GLM. Use the 25 originals, no previous
  edit or intervention. Compare full terminal status, tokens, wall time,
  retries, changed versions, review evidence and decoded output. Preserve
  an evidence chain from finding through disposition to current recheck.
  A retained artistic choice needs justification. It cannot demonstrate
  correction by itself. Require a real before/after improvement with
  unaffected siblings and consistent final reporting before closing.
