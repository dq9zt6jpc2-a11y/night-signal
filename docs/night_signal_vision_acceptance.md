# NIGHT SIGNAL Vision acceptance — 2026-12-02 JST

This is a verification contract, not a completion declaration. It complements
the requirements and incident audit. Preserve all original timestamps and
original Evidence. A green CI or merge is not an actual publication.

| Question | Acceptance evidence | Remaining countermeasure / status |
|---|---|---|
| Did we resolve every known pending candidate? | The original candidate IDs and the reader receipt's exact corrected issue SHA, verified persistent pages, and strict subset of pending IDs. | Reconcile with `python3 scripts/night_signal_archive_backlog_audit.py .`. Unavailable historical reviews are explicitly unknown; the fixed Dec 2 baseline is not proof about all dates. |
| Did source recovery actually work? | A sealed Evidence SHA, an independently fetched official article with original publication date and actual late acquisition time, unchanged original records, strict review/validator, matching root and dated reader pages. | Same-day route and deferred first-publication binding are CI tested (#113/#116). Require an actual accepted run. For older issues, use a separate isolated historical supplement with explicit source capture, new fact IDs and mapped target candidate; do not treat page chrome, paywall or missing body as proof of no news. The separate historical supplement is implemented and verified against the actual Tokyo CPI PDF; production archive publication and reader verification remain outstanding (#134). |
| Did we cover all important changes across all watch topics? | Daily source/check and discovery results, multilingual and platform attempts, missing-source distinction, independent official/industry/local-language postaudit for each configured topic; unresolved important gaps fail completeness. | Read-only evening audit is scheduled; actual independent daily results are outstanding. A large card count does not demonstrate coverage. |
| Is each article correct and useful? | Source-grounded facts and dates, category, novelty versus prior three issues, no redundant cards, no advertisement or unsupported text; independently spot-check risk-bearing claims against the official source. | Existing CI and gates are retained. Prior accepted articles may still be wrong; use a separate explicit audited correction path for a proven published defect rather than deleting an accepted card in the pending-only route. |
| Can the system recover from service/transport errors without duplicate work? | Same inputs and successful checkpoints reused; bounded deterministic retry; no new model calls for deployment-only faults; exact reader receipt after recovery. | Historical publication has bounded pre-write reader retry. The exact installation checkpoint and stable Pages request IDs permit same-run recovery without recollection or model calls; a different main commit or ambiguous dispatch fails closed. Live fault recovery remains unproved. |
| Does every issue publish fully by 19:00? | Seven consecutive dates with an actual dated first complete reader receipt by 19:00 JST, pending=0, matching root/date pages, no unresolved material post-audit gaps. | Dec 2 failed. Earliest possible new seven-day proof is Dec 9 after the 19:15 audit, only if every issue Dec 3–9 actually qualifies; failures reset streak. Late corrections do not alter historical SLA. |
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

## December 2 incident — separate baseline and resource bottleneck

The December 2 reader-visible provisional revision (publication commit
`59f60c59dded18559666d566c8a274ca53b5d353`) has 105 reviewed candidate IDs,
44 cards, one exclusion and 60 pending IDs. This is **not** the earlier
60-candidate Nov 28–Dec 1 baseline. The additional immutable ledger is
`archive-recovery/backlog-2026-12-02-edition.json`, with the original
review/packet/Evidence blobs; reconcile it separately using
`python3 scripts/night_signal_archive_backlog_audit.py . --baseline archive-recovery/backlog-2026-12-02-edition.json`.
Do not declare the new ledger resolved because the issue has rolled off main.

The Dec 2 failure inventory: 37 inference time reserve, nine unavailable
bodies, five transport timeouts, four validator rejections, three invalid
fact-window selections, two segmented-output failures. Run 46839884180
reported 44 calls (31 measured, 13 estimates) and an upper accounting amount
of 3,657.0638 neurons on top of 5,434.166; run 46842566750 used another
407.2366 estimated neurons with no measured completion. Run 46845419743
had no model calls because the prior total was 9,498.4664 against the 9,500
local safety limit. The latter is not a measured actual provider bill.

A recognized December policy revision now uses compact, semantically aligned
instructions; the fixed packet still contains the identical 105 event objects
and all previous updates and fact IDs. Bounded simple batches may include
exact event-local novelty context; identities and validators remain isolated.
A malformed fact-window selection retains the whole affected window for full
editorial validation, without caching malformed output. This is a reduction
in input payload bytes, not proof of token savings or production quality.
No free-plan cap, deadline, coverage scope, or publication gate changes.
December 2 cannot pass the 19:00 SLA after the fact. The seven-day proof
must restart with the next genuinely complete on-time issue.

A second failure was reproduced when applying the Dec 2 correction after
#123: the current candidate filter changed the original sealed request/event
boundaries and the validator stopped the correction. The exact publication
commit replay accepted the proposed four pending exclusions and five explicit
published defects (39 cards, 56 pending; the other 39 cards byte-identical).
Current deterministic rendering/gates also passed on the isolated replay.
The diagnostic fixture is not a publication request. One removed entry is a
real Korean economic statistic misclassified as Japan; consider explicit
reclassification rather than silently counting its underlying fact as false.
The proposed frozen operator route requires byte-identical current review,
packet, Evidence and issue to an ancestor publication commit, executes the
original deterministic reviewer in an isolated Git worktree, checks all
unaffected cards and exact pending IDs, and uses the current publisher and
reader verification gates. It does not install old code, relax quality,
advance the release marker, or establish actual live publication.

## Pending-only scheduled fallback when free inference is exhausted

The independently scheduled editor may propose an explicit, citeable
pending-only patch against a reader-verified provisional edition only when the
regular editor cannot safely continue (bounded resource/transport failure, no
active collection/editor/publisher or unsettled owner lease). It uses the
included ChatGPT scheduled-task capability, not paid API calls. Continue using
the ordinary editor when it is available. No extra quota, new collection,
blind retry of rejected outputs, new source outside Evidence, or change to a
previously accepted card is permitted.

A patch has `automated_pending_recovery: true` and the full exact
`source_commit` of the reader-visible publication; all changes must be from
`pending_validation` to a validated publication or evidence-grounded
exclusion. A missing body stays pending for source recovery. Do not infer an
exclusion from the resource limit. The dedicated read-only PR preflight
replays the exact snapshot and current render gates. Require the actual check
success, current base/head, verified public issue, no overlapping owner or
workflow, and JST time before 18:30 before merging a single patch. Production
independently checks the live provisional edition and start window. No
automatic merging after the cutoff. A partial patch remains provisional.
Record actual reader verification and exact remaining IDs; no record is
counted resolved by local replay or green CI alone. The legacy historical
pending ledger still requires a persistent archive receipt. This is a
countermeasure, not proof that the next day's scheduled fallback will run or
all candidates will finish within the deadline.

## December 3 00:18 JST verified incident handoff (not completion)

The original Dec 2 reader version remained byte-for-byte identical to the
original frozen site, across 47 files, at 00:18:14 JST, with 44 articles and
60 unresolved candidate IDs. The exact first correction built at
`ee84fb6b069f5c3b14b6749558975970f15e3f0c` has 56 pending/44 articles;
GitHub Pages service read-only probe run 46908975271 at 00:17:07 JST
reported `deployment_queued` and the reader's content did not match.
Do not count the four resolved decisions as reader-visible or POST again
while the request is queued or ambiguous.
The clean reader observation is retained in
`archive-recovery/audits/2026-12-02/2026-12-03-001814-reader.json`.

PR #130 implemented date-scoped source-body cleanup and topic filters,
using nine exact source documents (fact-candidate inventory 378→224;
not proof of token or candidate-count savings). PR #133 merged as
`c7b7aa3ef77e3484482a8bb930531c625612fb89`, with CI 46910816562 passed.
It includes a captured and separately hashed official November 27 CPI
PDF (actual source capture run 46909112722); isolated historical replay
preserves all 30 previously accepted articles, adds one and moves
12→11 pending. PR #134 is the archive request; PR #126 is the independently
validated Dec 1 three-candidate correction (19→16 pending); neither is
reader-verified. PR #132 repeated frozen correction preflight succeeded
(40 articles, 53 pending); the cumulative archival replay is separately
retained as a fixture and does not authorize a publication outside its
window. The last accepted day-of-issue decisions and cards survive
archive replay except for the four separately justified exact-title
published errors; any other accepted change must fail closed.

PR #135 addresses the service/runner distinction in all three retry routes:
reuse a delayed service success for reader audit, never resubmit a queued
or ambiguous request, and only retry after explicit terminal failure or
proof that both deployment steps were skipped. Preserve a distinct service
receipt; it is not reader or deadline proof. Validate and merge the code
before counting it as installed. Do not lower any completeness, funding,
time, evidence or no-overlap condition to make a run appear green.
