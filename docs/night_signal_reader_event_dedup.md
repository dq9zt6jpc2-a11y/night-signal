# Reader event identity and Dec 4 replay

## Verified cause

Dec 4 sealed review stored the seven OpenAI headlines under seven distinct
(request ID, event ID) keys. The same Grok Build contract also had four
accepted keys in the SpaceX category. The prior importer only called the
duplicate-card merge inside one immutable key and category. The publication
gate verified unique headlines/slugs and reduced title signatures, not event
identity across requests and categories. Each of these entries individually
had a valid event response. Lowering a similarity threshold would not restore
a lost scope boundary and could collapse genuinely new steps.

## Countermeasure

Project all validated cards onto one reader list before rendering either
surface, with separate rules for exact reissues (same date, canonical article
URL and normalized headline) and explicitly confirmed event fingerprints
(action, entities, section, and narrow reporting window). Keep separate steps
such as rename vs. contract and planned vs. completed financing. Do not use
similarity alone or transitive groups. Uncertain matches stay separate.

Sources for the adjudicated example rules:
- Grok Build deal: https://openai.com/index/our-decision-on-cursor-following-its-acquisition-by-spacex/
- Dots rollout: https://openai.com/index/bringing-dots-to-more-people-in-chatgpt/
- Reported funding: https://www.ft.com/content/8426bab7-6a3a-474b-a900-e9cfc3a79b26
- IPO filing is confirmed, date is not: https://openai.com/ja-JP/index/openai-submits-confidential-s-1/

Rank the clearest existing card first. No automatic claim or citation rewrite:
the sibling reports remain linked under the representative, marked as reports
where applicable. Every original detail page, fact-source mapping and review
decision is retained. The editorial receipt distinguishes the number of reader
updates and logs the grouping back to request/event keys. The validated card
count and pending count continue to reconcile under the existing audit.
This adds no retrieval or paid inference and does not claim savings on
editor requests already performed. No older issue is changed by merging the
code; a safe archive correction and public reader verification are separate.

The regression test uses the pinned pre-fix Dec 4 Evidence, packet and review.
It also checks a differently dated deal, the actual brand rename, different
article selectors, today's reader Root/dated links, and unmodified state.

## Dec 5 origin-lineage regression

The published Dec 5 packet used nine distinct accepted event keys for four
underlying occurrences. Their visible cards did not share both a source
publication date and article URL. The earlier three reviewed patterns missed
the newly encountered reports. Use the originating release/report, the stage,
a matching fact from that event, and exact reviewed article selectors. The
article's publication day is a bounded corroboration window, not the identity:

| Occurrence | Origin | Validated cards → reader rows |
| --- | --- | ---: |
| MDA CHORUS launch | [MDA release](https://mda.space/article/mda-space-successfully-launches-satellites-for-mda-chorus-constellation) and [mission owner](https://www.spacex.com/launches/mdachorus) | 2 → 1 |
| Intuit/OpenAI NightFalcon open-source publication | [Intuit](https://www.intuit.com/blog/innovative-thinking/tech-innovation/nightfalcon-context-aware-security-review/) and [OpenAI](https://openai.com/ja-JP/business/customer-stories/intuit/) | 2 → 1 |
| OpenAI funding-target report | [Original FT report](https://www.ft.com/content/8426bab7-6a3a-474b-a900-e9cfc3a79b26) | 3 → 1 |
| OpenAI November-revenue report | [Original WSJ report](https://www.wsj.com/tech/ai/anthropic-ipo-openai-funding-a98add56) | 2 → 1 |

The two original press reports are attributed, not turned into issuer facts.
The specific financial reports do not merge the same issue's Oracle/NVIDIA or
regional trading reactions, a confirmed funding close, an IPO stage, or a
Dots release. A change in flight, release stage, date window or unknown
article selector also prevents projection under these rules. Reuse the
rule structure for new adjudicated origins rather than fuzzy topic labels.
A separate collection/editor investigation is needed before reducing
editor requests: this change cannot claim savings on already edited items.

On frozen Dec 5 data the dated page and root projection each show 71 rows
instead of 76. All 76 detail URLs, every source and the 46 unresolved events
are retained. The build tests the previous Dec 4 behavior without rewriting
its state or deploying a new issue. This evidence verifies only the replay,
not the live Dec 5 page, new future repeats, or today’s completeness.

## Dec 10: one event can appear in different categories

The Dec 10 saved issue had three Honda parent-company CEO appointment cards and
two reports of the same Dec 9 HRC farewell remarks (Honda and F1). The previous
reader projection only grouped known exact sources without article-selecting
query strings and a single section per verified rule. Two of the appointment
cards did not carry an explicit effective date in their summaries; the traced
underlying report and the same named appointment matter instead of forcing
a title/date similarity threshold.

The appointment uses Honda's [notice](https://global.honda/jp/news/2026/c261210b.html)
and the exact article variants cited in those three cards. The farewell cards
share [the Dec 9 report](https://f1-gate.com/honda/235716.html); the
[October HRC decision](https://honda.racing/ja/features/executive-changes-2027)
is a different stage and not the origin of those remarks. Distinct subsequent
news, untraced source variants and unrelated actions are not hidden.

Replaying the unchanged issue yields 37→34 rows on both surfaces. All 37 detail
URLs, original facts and sources, and 95 unresolved candidates are retained.
The patch changes reader projection only: it neither changes earlier editorial
queries nor publishes a replacement historical edition. A merge alone is not
proof of reader deployment or fewer GPT/Codex calls.

## General source-bound duplicate proof (prospective)

Beginning with the December 11 issue, an ungrouped reader card with an alternate
headline can join another category's row without naming a company, publication,
or category in a rule. The proof requires the same source publication date,
change class, normalized lead and complete set of confirmed facts, and one
shared exact article URL referenced by **every** fact on both cards. A substantial
shared headline phrase must occur in the common lead fact. Headline stage (including explicit planned/completed verb forms)
and number signatures must agree. Tracking parameters are removable, edition
selectors are not. No general similarity threshold is used.

Previously confirmed clusters retain priority. Intersect the whole group's
proof keys, not the edges of a chain. All article detail links, source
attribution and pending candidates are preserved. A stage, number, edition,
lead or other fact disagreement keeps both rows. Paraphrases with no exact
source-bound proof still require an independent editorial decision; this is
not a claim of general semantic duplicate recall. No model call or historical
rewrite is introduced.
