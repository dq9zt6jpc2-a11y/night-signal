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
