# NIGHT SIGNAL Plus owner runbook

## Objective and fixed priorities

The service objective is automatic Web publication by 19:00 JST daily, without manual intervention. Publication after 19:00 is late. Keep the
existing 13:15 final Evidence collection window. The priority order is:

1. coverage of every configured category and watch topic;
2. evidence grounding, novelty precision, and complete Japanese summaries;
3. token and runtime efficiency without weakening 1 or 2;
4. no charge beyond the user's existing ChatGPT Plus subscription.

GitHub Actions owns Evidence collection and deterministic publication. A
ChatGPT Web Scheduled task included with the existing subscription owns one
compact editorial review through the GitHub plugin. The local Codex automation
is emergency/manual diagnostics only and is never the production owner. See
`docs/night_signal_web_owner.md` for the PC-independent task contract. Never call
GitHub Models, the OpenAI API, Copilot credits, or another paid AI service.

## Local emergency start gate

Work only in `/Users/shimadatakashi/Documents/Codex/2026-05-10/gpt`.

1. Set `ISSUE_DATE` to today's JST date.
2. Run `git fetch origin main` and `git rebase origin/main`. Retry a network
   failure once. Stop on a dirty worktree, conflict, or unexpected tracked diff.
3. Run `python3 scripts/publication_schedule_audit.py`.
4. Run `python3 scripts/publication_audit.py "$ISSUE_DATE"`. If it passes and
   root plus dated public URLs agree, stop without collection or review.

## Obtain final Evidence without duplicate work (local emergency only)

Run the single stage-aware helper:

```text
python3 scripts/night_signal_review_artifact.py "$ISSUE_DATE"
```

It inspects `unattended-collection.yml` once, watches one queued/active owner
instead of duplicating it, restores the newest valid final artifact, and dispatches
exactly one collector only when neither exists. It validates the issue date,
13:15 JST cutoff, packet contract, and Evidence hash before installing files.
Then run:

```text
python3 scripts/night_signal_plus_editor.py "$ISSUE_DATE" --prepare
```

This command must report zero repository model requests and zero additional paid
API requests. It must retain every distinct candidate event; there is no item cap.

## Perform one compact Web/Plus review

Read `state/$ISSUE_DATE/editor_packet.json`; do not read the full Evidence bundle
unless deterministic validation names a specific failed event. Review every
request and every event exactly once. `previous_updates` is novelty context only,
never a factual source. Each event's `novelty_context` gives explicit event dates
and the earliest known date; each Evidence entry keeps its source-publication date
and effective source class separately. A source-publication date by itself never
answers why the item is new today. Conversely, a missing explicit event date is
never by itself a reason to exclude a body-rich event. If current Evidence
describes a concrete announcement, decision, execution, result, number, condition,
or source-backed analysis and `previous_updates` contains no matching delta, treat
that body Evidence as sufficient novelty context. Do not require the article to
repeat its publication date inside the prose.

Vision is to recognize meaningful changes before they become obvious. Within
every category, distinguish actual technical capability, adoption, economics,
supply constraints, policy, investment, execution and competitive position from
noise. Look for dated primary evidence, including hiring changes, regulatory
filings, equipment orders, construction, power connections and real operating
results. A job ad is not proof of a project; distinguish replacement hiring from
expansion and an observed listing from a newly posted listing. Look for contrary
evidence, and do not invent a forecast or a causal link. No publication quota.

Separate the age of each reported action from the publication date of its
source. A mixed recap must be led by the distinct new action; omit obsolete
release specifications and other known facts except the minimal dated context
needed to understand that action. Keep the original fact IDs for grounding even
when a historical fact is not mandatory in the new summary. Newly disclosed
evidence about an older event may qualify, but label the disclosure rather than
the old event as new. Do not treat a completed search as proof of completeness:
review topic-level audit gaps and distinguish no supported change from source
unavailability. Do not publish candidates or operational diagnostics as news.

Write `state/$ISSUE_DATE/editor_review.json` with this shape:

```json
{
  "contract": "codex-plus-editor-v2",
  "issue_date": "YYYY-MM-DD",
  "evidence_sha256": "copy exactly from editor_packet.json",
  "cloud_handoff": {
    "execution_surface": "chatgpt-web-scheduled-task",
    "reviewed_at": "timezone-aware ISO timestamp"
  },
  "responses": [
    {
      "request_id": "copy exactly from the packet",
      "response": {
        "events": [
          {
            "event_id": "copy exactly from the packet",
            "decision": "publish",
            "items": [
              {
                "title": "natural Japanese title",
                "information_complete": true,
                "summary_points": [
                  {
                    "text": "source-backed Japanese fact",
                    "evidence_ids": ["e001"],
                    "source_fact_ids": ["e001:f01", "e001:f02"]
                  }
                ],
                "analysis": {
                  "inference": "labeled synthesis supported by multiple sources",
                  "counterargument": "strongest evidence-backed alternative",
                  "remaining_uncertainty": "what is still unknown",
                  "confidence": "high | medium | low",
                  "evidence_ids": ["e001", "e002"]
                },
                "topic_value_class": "technical_or_product_shift",
                "priority_class": "priority",
                "change_class": "new_event"
              }
            ]
          }
        ]
      }
    }
  ]
}
```

Allowed exclusion decisions are `duplicate_previous_event`,
`duplicate_current_issue_event`, `background_or_navigation`,
`wrong_entity_or_category`, `no_material_update`, and `insufficient_evidence`;
excluded events have an empty `items` array. A headline-only event must use
`insufficient_evidence` instead of `no_material_update` or
`background_or_navigation` unless body Evidence was resolved. Publish every
material delta without a count target. A new URL, date stamp, or background-only
rewrite is not a delta. For an already published event, publish only a concrete
new decision, execution, result, number, condition, or source-backed analysis.
Quarterly, annual, and final earnings results and material market moves remain
eligible whenever the same result or move is absent from `previous_updates`.
A zero-card or one-card category with several body-rich
`no_material_update` decisions is a recall warning, not proof that the category
had no news; recheck those decisions once before declaring the review complete.
Trusted media in `config/night_signal_publisher_portfolio.json` are searched in
a bounded, category- and topic-specific depth pass when body-rich Evidence from
a trusted source is missing. Open specialist media are tried before unrelated
or restricted sources; Google News and Bing remain discovery indexes rather
than source-quality substitutes.
Each weak topic gets separate single-domain official and specialist searches;
never combine several `site:` domains into one OR query. Count a targeted result
only when its article or publisher host matches that exact registered domain.
Use Google News once as a fallback when the primary Bing query is unavailable or
returns no on-domain result. Registered trusted Web seeds participate in this
depth search even when they are not duplicated in the publisher portfolio.
Restricted articles are discovery signals, not body Evidence; corroborate them
with an accessible primary source or independently readable report.
Quarterly, annual, and final earnings results and material
market moves remain eligible. Exclude only previews or routine low-impact ticks.

Breadth comes before analysis. Review every category, watch topic, and event;
never reduce the verified news set merely because an analysis cannot be formed.
Resolve important discovery results to official, regulatory, technical,
financial, specialist, or independently reported body text. Within one event,
preserve distinct facts contributed by different sources instead of selecting
one syndicated account and discarding the rest. Headline-only Evidence may stay
as an explicit insufficient-evidence candidate but cannot become a public update.

`topic_value_class` must be one of `decision_or_policy`,
`market_or_financial_impact`, `technical_or_product_shift`,
`operational_status_change`, `event_result_or_outcome`,
`material_schedule_change`, `risk_or_safety_signal`, or
`cultural_or_audience_signal`. The deterministic importer also normalizes the
documented legacy aliases; it must not request another model review only to
repair an equivalent class name.

Use all facts necessary to understand the event: subject and role, concrete
change, numbers, dates, scope, conditions, reasons, and results. Every title and
summary point must be natural Japanese. Every point must add information beyond
the title, cite all supporting Evidence ids, and list every `source_fact_id`
represented by that point. One sentence may cover several source-fact ids and
several items in one event may divide them. Do not infer facts or repeat generic
company descriptions.

Set `information_complete=true` only after accounting for every distinct,
current, article-specific supported fact needed to understand the accepted event.
Every id listed in Evidence `required_fact_ids` must be represented by at least
one accepted summary point. The importer rejects unknown ids, ids from another
event, ids whose Evidence is not cited by the point, and required ids omitted from
the whole event. `previous_updates` decide whether there is a publishable new
delta; after a publish decision, they must not remove current-source context needed
to understand the accepted event as a self-contained update.
The required-fact set is ranked across the whole event and bounded to three distinct
article-specific facts. This is a summary-completeness budget, not a news-item
cap: it prevents duplicated background, publisher chrome, and one long article
from crowding out other events, while preserving decisions, numbers, conditions,
reasons, results, and title-linked details first.
`article_fact_count` records the complete cleaned sentence inventory and
`source_fact_overflow_count` records how many lower-ranked facts from an unusually
long single article could not enter the bounded summary inventory. This is a
quality/self-improvement signal, not permission to claim full source coverage or
to stop the daily publication. Never describe overflow as zero omission.
One summary point is valid only when the Evidence contains one such fact beyond
the title. Do not add a minimum length, historical background, common knowledge,
predictions, generic importance, or paraphrase repetition. Never omit a supported
number, date, scope, condition, reason, or result merely to shorten the summary.

### Resume interrupted editing from saved responses

When a complete review does not yet exist, finish and save one manifest part
at a time. Use the existing issue review branch and write completed parts only to
`cloud-review/ISSUE_DATE/checkpoints/part-N.json`. Creating or updating this
path does not trigger publication. Include the issue date, exact Evidence SHA-256,
exact manifest commit SHA, current runbook blob SHA, part path from the manifest
and the regular response entries for every request in the part. A part is
complete only after every event in its requests has one reviewed decision and
each accepted summary passes the checks below. Do not save a placeholder part.

On continuation, inspect those checkpoint paths before editing. Reuse a checkpoint
only when all identifiers match the current immutable material and runbook, and
its request and event IDs match that part exactly without duplicates. If a
checkpoint is absent, invalid or for another version, complete that part. Use
the current file SHA for an update, and after any conflict read the latest file
again. If it now contains a valid checkpoint, retain it. Use the normal owner
liveness record to distinguish a live peer from a stopped run before taking
over. Save a checkpoint as soon as its part is complete, before reading more
parts or waiting on another operation.

Before writing `editor_review.json`, merge compatible responses in manifest
order and recheck the entire issue for omission, duplicates and consistency.
Do not publish from a checkpoint. Submit only the full review through the
existing exact validation and release path. Any later correction remains scoped
to the rejected requests reported by that validation.

For a complete initial review, save the draft to
`cloud-preflight/ISSUE_DATE/editor_draft.json` on
`night-signal-preflight-ISSUE_DATE`. Keep its commit SHA. The push starts the
same quality checks without changing the public site. Read the exact result at
`cloud-feedback/ISSUE_DATE/preflight/COMMIT_SHA.json` on
`night-signal-feedback-ISSUE_DATE`. Use only the result for that SHA. If
a result is not yet present, leave the draft intact for the next editorial
run. If it fails on editorial content, correct only the rejected requests and
save one revised draft. If results are missing, or the restore or infrastructure
step failed, preserve the draft and avoid repeating model work. The workflow hands off the identical passing draft for the current JST date if it
is still current and an official review is absent. Check its handoff record and
leave the official review intact. A post-deadline handoff remains a late issue.
The final public validation remains mandatory.

Before saving a review or correction, check each accepted event against the
exact source passages in both directions.

1. For each summary sentence, identify the distinct new assertion and the
   passage that supports it. Preserve the source's actor, action, legal or
   procedural status, date, number, unit, comparison period, and qualifications
   when material. Split a sentence if its independent assertions need
   different evidence. Use the source's terminology if a paraphrase introduces
   an extra implication. A citation alone does not establish support.
2. Read the title together with each point. If a point only restates the
   title or says that an unspecified outcome remains unknown, remove the
   redundant point. Preserve a material uncertainty explicitly established by
   the source, and verify that removing any point leaves its required facts
   represented elsewhere. Preserve the reported action independently of any
   allegation or prediction.
3. Read the underlying event facts back against the revised text. Check
   required IDs and material qualifiers in both the title and summary.
   Reconfirm that each required fact remains in a supported summary point
   after the revision. Keep details needed for the event to stand on its own.
4. For a correction, read both `rejected_requests` and `summary_diagnostics`
   in the latest feedback for the same issue and input. Use the precise
   sentence and reason to choose a fix. For
   `no_material_fact_after_normalization`, check title overlap and the
   sentence's concrete claim. For `unsupported_summary_point`, identify
   exactly which assertion lacks source support and repair only that assertion.
   Check the whole corrected event again before saving. Keep accepted events
   and all unrelated requests unchanged. If the source and validator still
   disagree, record the exact sentence, citation and failure for diagnosis.

`analysis` is optional and must never block an otherwise valid, information-
complete news item. Include it only when at least two independent body sources
for the same event support a useful synthesis. Keep verified facts in
`summary_points`; label the conclusion as inference and separately state the
strongest counterargument, remaining uncertainty, and confidence. If those
conditions are not met, omit `analysis` rather than padding it.

After the bounded official/specialist depth pass, keep any unresolved material
candidate in `source_gap_report.json` and the evaluation signals. Do not turn a
headline into a public update, but do not withhold other verified news or the
daily Web publication because one source body remains unavailable.

For requests marked `quality_route=true`, check tables, multiple numbers,
attributed analysis, and cross-source consistency especially carefully. Prefer
official/primary Evidence where present, but do not discard an independent source
that supplies a distinct supported fact.

Apply and validate once:

```text
python3 scripts/night_signal_plus_editor.py "$ISSUE_DATE" \
  --apply-review "state/$ISSUE_DATE/editor_review.json"
```

If validation fails, change only the named request/event. Do not regenerate
accepted responses. Permit at most two corrections for one event; on a repeated
systemic failure, stop with the exact validator reason instead of a blind retry.

## Render, commit, and publish

After review validation passes, run:

```text
python3 scripts/night_signal_publish.py "$ISSUE_DATE" \
  --deploy-existing --deploy-edited-final-evidence --verification-profile deploy
```

Fetch `origin/main` and require local HEAD to still equal it before committing.
Stage only the normal publication surfaces:

```text
git add -A -- .night-signal-issue-date 'night-brief-web-sample-*.html' details site state
```

Commit `Publish NIGHT SIGNAL for $ISSUE_DATE`, push `HEAD:main`, dispatch
`pages.yml` once for the same date, and use one `gh run watch --exit-status`.
Finally fetch/rebase, run `publication_audit.py` again, and verify both root and
dated public URLs show the same current date.

## Stage-aware recovery

- Evidence collection failed: inspect the failed log, correct only a code/config
  cause, or retry the same network command once. Never start parallel collectors.
  A delayed scheduled collector may resume the same-day Evidence chain after the
  deadline; the watchdog must still report the SLA miss until publication is
  verified. Late arrival is never a reason to leave the issue permanently absent.
- Review validation failed: write one small event-level correction overlay containing all
  rejected request/event entries; keep the large base review and all accepted
  responses unchanged.
- Render or quality gate failed: fix the exact deterministic contract mismatch;
  reuse Evidence and accepted review responses.
- Remote main changed before commit: do not rebase a generated issue. Restart
  from current main so code, Evidence, and output stay aligned.
- Push succeeded but Pages failed or live pages lag: do not recollect or re-review.
  redispatch/watch Pages once, then rerun only publication audit.
- Current issue is already committed but not public: deploy the committed issue;
  do not enter collection or review.
- Before each cloud-owner liveness write, fetch the current blob SHA and never
  reuse a SHA from an earlier run. On a SHA or ref conflict, refetch and retry
  only that heartbeat once. Neither task may pause, delete, or edit its own
  recurring schedule.
- The 16:00 Work-mode Web task is the sole scheduled editor. Reuse completed reviews. Record missing evidence immediately. Inspect compact feedback before reading any correction inputs. GitHub owns technical recovery.

CLI network or authentication commands may be retried once. Model turns, full
collection, full review, commits, and workflow dispatches must never be blindly
repeated. Browser, Computer Use, screenshots, and Web UI monitoring are forbidden.

## Continuous improvement loop

Every completed issue writes `state/$ISSUE_DATE/eval_report.json`. Compare the
current issue with up to three prior issues for source and discovery coverage,
local-language candidate yield, expanded-scope contribution, unavailable sources,
published facts, review requests, and review payload bytes. Treat the report as
diagnostic evidence, not as permission to weaken the collection contract.
Also track body-rich, trusted, and specialist Evidence, multi-source published
updates, non-body citations, unresolved source-depth gaps, facts per update, and
one-fact update ratio. Search-count growth alone is never proof of wider or
deeper coverage.

Runtime recovery may automatically reuse verified checkpoints and avoid duplicate
work. It must never auto-remove a source, locale, watch topic, quality gate, or
published fact requirement. Three consecutive zero-contribution expansion results
raise a precision-review signal; change the configuration only after checking
whether the cause is duplication, no new event, source failure, or a poor query.
After any change, require coverage and quality non-regression before accepting an
efficiency improvement.

## Model review

The scheduled execution surface assigns the model. Future View handles the weekly official OpenAI change check for both tasks. Promote only after evaluating representative evidence, quality, timing and available usage measurements.

## Operational proof

`publication_schedule_audit.py` proves the repository architecture only.
`night_signal_operational_audit.py` separately checks the current Evidence
handoff, primary/recovery Web-owner heartbeat, review, workflow feedback, and
final root/dated publication. A current remote heartbeat or review is required
before saying the PC-independent editor is activated. `publication-watchdog.yml`
may replay only deterministic post-review work once; it never substitutes an
unreviewed issue, recollects Evidence, or calls a model.

## Resource efficiency without editorial quotas

All sealed events must be accounted for; never reject an edition for request count, event count or total input bytes. Use the immutable packet once, reuse already validated decisions and correct only rejected facts or headings. Do not spend output on commentary, duplicate evidence, repeated background or reprinting source data. A simple supported decision needs only concise facts and exact IDs, whereas a complex new development needs all material facts and supported analysis. Do not compress away facts or change the existing validation threshold. The included Work owner reads each part once and must not regenerate accepted content. If actual model usage is not exposed, do not invent measurements. The separate free inference route reserves per-call estimated resources and time, reconciles prior runs and reported usage, and treats unaccounted inference as unknown; the verified provider Free plan is the actual no-paid-overage boundary. Retain unfinished events explicitly when compute or time is unavailable; never convert them into exclusions for efficiency. No additional paid service.

## Oversized immutable handoff and alternative owner eligibility

Normal handoff parts retain the existing requests array. An oversized logical request is preserved in ordered JSON-text fragments with request_id, fragment_index, fragment_count, and per-part SHA-256 in the manifest. These fragments reconstruct the original logical request exactly. The independent editor reads the full sealed artifact; the scheduled Web owner must not invent a request from truncated fragments. If fragmented data cannot be completely read/reconstructed within the available task resources, report the precise limitation without writing a partial or fabricated review. Do not compete with a queued/running editor or publication, or re-review an already reader-visible edition. A started heartbeat is a bounded 20-minute claim, not indefinite ownership. Recheck actual review/issue and independent runs before writing a claim or review. An expired claim cannot prevent the watchdog from recovering.
