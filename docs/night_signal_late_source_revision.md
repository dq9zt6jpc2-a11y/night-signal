# Late primary-source recovery and archive backlog (2026-12-02 JST)

The immutable Evidence handoff is not overwritten. A same-day recovery request is an explicitly reviewed main-branch file at `operator-late-sources/YYYY-MM-DD/request.json`, in this format:

```json
{
  "contract": "night-signal-late-evidence-v1",
  "issue_date": "YYYY-MM-DD",
  "base_evidence_sha256": "the exact accepted evidence digest",
  "base_sha256": {
    "evidence.json": "sha256", "editor_packet.json": "sha256",
    "editor_review.json": "sha256", "issue.json": "sha256"
  },
  "documents": [
    {
      "category": "OpenAI",
      "url": "https://openai.com/actual-article",
      "title": "exact actual article title",
      "published_date": "YYYY-MM-DD",
      "watch_topic_ids": ["product_release"]
    }
  ]
}
```

An immediate request queues the existing serialized free-plan editor only if the current issue is already reader-verified and the JST clock is before 18:30. An explicitly deferred request can be lodged after sealing and before the first reader verification as described below. Direct registered official HTTPS source acquisition must have an exact dated nontruncated body; title and subject are checked. The base is kept unmodified and its four artifact hashes pinned. The appended revision retains its true later acquisition time and document hash. A complete revision is independently validated, and unchanged events are reused only when their full payload and local fact IDs are identical and the same validator passes. The publisher installs only a successful trusted trial artifact whose exact base still matches, rejects new pending and any loss of previously accepted cards, takes the ordinary base race guard and Pages reader verification route. The existing free-plan quota is unchanged. No source request is emitted automatically just because a search returned a headline.

Limitations: if the first reader-verified edition is still unavailable at the 18:30 start limit, if the source has no extractable publication date, if an actual corrected article replaces a previously published article, or if a new revision changes old article identities, this route rejects rather than silently altering the edition. It does not prove a real late-source release or on-time SLA. The original collection logs remain unchanged; newly acquired records are explicitly revision metadata, not retrospectively counted as original collection observations.

The independently inspected archive backlog is pinned in `archive-recovery/backlog-2026-12-02.json` to the exact Git source commit and blobs: Nov 28 30, Nov 29 11, Nov 30 0, Dec 1 19, total 60. Every candidate is still open; a snapshot is not a correction. Keep these references even after rolling archive pruning. Actual corrections require per-event source review and the same deterministic gates; publication and reader verification must be recorded separately.

The seven-day acceptance criteria remain the defined 2026-12-02–08 JST reader-side on-time complete-publishing run, quality and source coverage comparison, and comparable measured token totals with the same baseline workload. No synthetic test counts as a real live result.

Historical replay: original 11/29 Evidence Git blob ac44659bfc4290915e5fdaf699377ae34348320f and SHA256 b97c880588f51cc872011cdf63c3eec1fa05ef39cc8689577fc909726cc95325 match. Current code rejected the old edition because a new Asia monitoring topic had no historic observation. Current code with old config then rejected changed immutable event boundaries. An isolated snapshot using original publication commit 505fa96c67479912ad8586c7bb5db8a5fde4260e and its original previous issue history successfully applied three explicit pending exclusions: Falcon Finance token, South African sovereign rating, and already-covered Qatar qualifying video wrapper. Pending 11→8, all 32 existing cards byte-equivalent as canonical JSON. No reader publication or remote correction. A pinned isolated archive preflight helper was included; the archive deployment route was subsequently added under PR #114.
## Deferred intent after sealing but before first publication

A request may be submitted before the first same-day reader-visible edition. It
uses the same path and contract with
`"defer_until_first_reader_verification": true` and exactly two entries in
`base_sha256`: `evidence.json` and `editor_packet.json`. Their hashes must
match the immutable final handoff's `evidence_sha256` and `packet_sha256`; the
other two are not guessed before they exist. The first verified publication
wakes the dispatcher, which checks the live public version and exact original
seal, then stages a revision binding all four real artifact hashes. A single
committed request blob is correlated with a single editor run; no automatic
retry on an uncertain or failed dispatch. A different, independently reviewed
request is required for a new attempt. The source must still be directly
retrievable with an exact official body and date at staging. The 18:30 start
gate and 19:00 import gate are unchanged. If there is still no reader-verified
edition before 18:30, no revision is attempted; the request remains evidence
of deferred intent, not evidence that the original was staged or published.
