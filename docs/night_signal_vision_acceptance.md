# NIGHT SIGNAL Vision acceptance — 2026-12-02 JST

This is a verification contract, not a completion declaration. It complements
the requirements and incident audit. Preserve all original timestamps and
original Evidence. A green CI or merge is not an actual publication.

| Question | Acceptance evidence | Remaining countermeasure / status |
|---|---|---|
| Did we resolve every known pending candidate? | The original candidate IDs and the reader receipt's exact corrected issue SHA, verified persistent pages, and strict subset of pending IDs. | Reconcile with `python3 scripts/night_signal_archive_backlog_audit.py .`. Unavailable historical reviews are explicitly unknown; the fixed Dec 2 baseline is not proof about all dates. |
| Did source recovery actually work? | A sealed Evidence SHA, an independently fetched official article with original publication date and actual late acquisition time, unchanged original records, strict review/validator, matching root and dated reader pages. | Same-day route and deferred first-publication binding are CI tested (#113/#116). Require an actual accepted run. For older issues, use a separate isolated historical supplement with explicit source capture, new fact IDs and mapped target candidate; do not treat page chrome, paywall or missing body as proof of no news. This separate supplement is not yet implemented. |
| Did we cover all important changes across all watch topics? | Daily source/check and discovery results, multilingual and platform attempts, missing-source distinction, independent official/industry/local-language postaudit for each configured topic; unresolved important gaps fail completeness. | Read-only evening audit is scheduled; actual independent daily results are outstanding. A large card count does not demonstrate coverage. |
| Is each article correct and useful? | Source-grounded facts and dates, category, novelty versus prior three issues, no redundant cards, no advertisement or unsupported text; independently spot-check risk-bearing claims against the official source. | Existing CI and gates are retained. Prior accepted articles may still be wrong; use a separate explicit audited correction path for a proven published defect rather than deleting an accepted card in the pending-only route. |
| Can the system recover from service/transport errors without duplicate work? | Same inputs and successful checkpoints reused; bounded deterministic retry; no new model calls for deployment-only faults; exact reader receipt after recovery. | Historical publication has bounded pre-write reader retry. The exact installation checkpoint and stable Pages request IDs permit same-run recovery without recollection or model calls; a different main commit or ambiguous dispatch fails closed. Live fault recovery remains unproved. |
| Does every issue publish fully by 19:00? | Seven consecutive dates with an actual dated first complete reader receipt by 19:00 JST, pending=0, matching root/date pages, no unresolved material post-audit gaps. | Observation window starts Dec 2. Earliest seven-day proof is Dec 8 after the 19:15 audit; failures reset streak. Late corrections do not alter historical SLA. |
| Are tokens actually reduced at equal quality? | Paired, same-input, same-evidence and same-quality old/new run records; actual prompt/completion tokens, model calls, elapsed time, validated events, rejected/pending, provider usage; no estimate as actual. | Baseline logs missing measured usage cannot establish a percentage. Conditional off-production paired benchmark when daily release is complete and included free capacity is available. No extra paid API and no production deadline interference. |
| Is user intervention unnecessary? | Actual schedule heartbeat, source preparation, owner lease, review, deployment, reader audit; no external payment, manual approval or local PC. | Independently scheduled audit; distinguish configured, started, finished and reader verified. No guarantee of third-party availability or free inference quota. |

## Historical backlog reconciliation

The Dec 2 baseline lists 60 identified pending candidates across Nov 28–Dec 1;
26 older sampled review snapshots were unavailable. These are different
quantities. An unknown historical review is not a zero-pending review.
A reader-verified historical correction counts only if each remaining
candidate key is a strict subset of the original keys, its receipt binds the
exact issue hash and verified persistent page file set, and the preflight
matches the original source commit and candidate count. The script is
read-only. Its `--require-complete` flag exits nonzero while evidence is missing.
A pending candidate that requires newly acquired primary material cannot be
closed merely because the old sealed packet has an unusable body.

For a new baseline or an older recovered review, retain the original
dated baseline rather than modifying its original counts. Reconcile the
newly discovered history separately, including source provenance.

## Older snapshot audit and matched comparison baseline

The separate [legacy history audit](../archive-recovery/legacy-audit-2026-12-02.json) resolves the format of 26 previously unavailable review snapshots: 11 legacy issues have 374 exact title-matched decisions (adopt/reject), including 58 historical insufficient-evidence rejections; nine have an issue without a complete candidate ledger, six lack the saved issue state. This does not prove the correctness of any old decision or absence of important omissions. The 58 are retrospective materiality-audit candidates, not additional known pending_validation events; compare them with already published history before any correction. The CI audit re-reads original Git objects. Do not reuse old published or rejected claims as primary source proof.

For the token/method comparison, the pre-accounting/editor-cap policy at #102 (295fc6c6b9efd84250cd0c43bebb9aa0e0a2f411) and the new revision at #112 (10a6a833e009b47e78c95efe57c782aa3c435ede) are candidate code baselines. First prove both can consume the same immutable representative input and equivalent output quality. Instrument an older baseline only to record actual provider usage, not change its behavior. Later recovery/audit changes do not authorize separate production-model calls. If contracts are incompatible or actual usage is unavailable, report comparison unavailable, not a savings percentage.
