# NIGHT SIGNAL cross-stage fault closure

A run or a patch passing CI does not prove that a complete issue reached readers.
Record the candidate IDs and the reached boundary, not only the last error string.

| Boundary | Evidence and causal mechanism | Correction or closure test |
|---|---|---|
| Discovery versus usable Evidence | Dec 3: 16 deferred events, 17 headline records, 16 unique URLs. All 17 body attempts recorded; 16 have official/alternate searches and one appeared in the last alternate pass after official selection. The records do not identify a network, paywall, extraction, or mismatch cause for every URL. | Re-evaluate qualifying unresolved leads including URLs not retained by the material-search counters. One tail official pass under the original deadline. Distinguish headline inventory from body resolution. Still require per-URL attempts/outcomes and source/date/subject proof before calling a candidate resolved. |
| Grounded editorial output | 30 Dec 3 structured validation rejects, four other editorial deferrals; tags overlap. Eight invalid value-class tags, seven unsupported summary tags and six invalid point tags. A stored draft put its watch topic into a value-class field. Normalization could also lose the raw point position. | Repair only allowed enum values and located sentence positions with immutable same-event fact IDs. Revalidate the full event and preserve other points. Segmented drafts use exact group IDs and keep accepted groups under the same request; unbound references and unsupported claims fail closed. |
| Transport and resource accounting | 247 calls (246 measured), 648047 input and 63857 output tokens on Dec 3. No recorded quota/time block. HTTP 502/503/504 used to follow the full-draft rejection path. Input share alone is not proof of waste. | Separate transient transport/protocol from an editorial rejection; retry the same bounded input and preserve recovery feedback. Measure matched old/new input, output, wall time and qualified decisions without lowering quality. |
| Release preparation and replay | Dec 3 quality gate rejected clipped punctuation, then isolated replay found two prior-day repeats. Same artifact originally retried unchanged. | #142 rejects direct known defects earlier and blocks unchanged independent replay. Still require immutable per-attempt provenance and a bounded path for positively validated changed-only handoffs; test a stale failure against a different approved corrected artifact, and concurrent release entrants. |
| Public completeness | A missing issue pending field defaulted to zero. Some valid complete legacy issues omit it. | Reconcile the sealed packet, all accepted/rejected/pending review IDs, Evidence digest, issue and receipt. Absence is zero only if the independently bound ledgers prove it. Static historical byte attestation is not completeness. |
| Pages, concurrency and deadlines | Earlier Actions timeout left an accepted Pages deployment queued; not the Dec 3 pre-Pages failure. Multiple publisher trigger surfaces use different concurrency keys. | Keep service-status fail-closed. Test canonical release serialization and cross-entry deployment identity, stale refs and interrupted handoffs; no second send on unknown/queued Pages state. Do not treat an Actions success, incomplete edition, or late receipt as on-time completion. |

For acceptance, require an independent replay for each implemented boundary and reader-visible evidence on subsequent releases. A complete day needs a same-issue, on-time reader receipt and no unresolved material gap. Seven consecutive independently qualified days are needed for the delivery goal. An isolated replay of Dec 3 does not change its deadline outcome or prove the old backlog resolved.


## Production observations in the existing evening audit

The 19:15 JST publication watchdog now retains the exact daily reader audit,
the collection counters and independently produced editor counters where the
Evidence digest matches, and the two historical backlog ledgers. A missing
or expired artifact is unknown. Registered-source reuse measures only
registered-source requests. Other discovery attempts and reader delivery
are observed separately.

To compare two fully measured full editor runs, use
`python3 scripts/night_signal_vision_measurement.py --compare old.json new.json`.
The receipts must match the issue, Evidence, packet and all validated
editorial decisions, with zero pending events. A different decision set, an
estimate, a missing measurement or a partial continuation cannot support a
savings claim. The watchdog only reads existing artifacts. It makes no
additional source requests or model calls for this measurement.

The audit records reader completeness and the seven-day delivery result
through the existing reader receipts. The independent audit of material
omissions remains a separate observation and is explicitly marked as such.
Pending candidate closure still requires actual historical reader evidence.
