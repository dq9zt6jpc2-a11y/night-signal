"""Edition-wide display identities; never merge or discard Evidence or reviews."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

# Dated, reviewed release identities. Restrict to the contemporary reporting
# window: a later rollout, a second agreement, or a round closing is new.
EDITORIALLY_CONFIRMED = (
    ("openai-spacex-grok-build-agreement-2026-12-02", "2026-12-02", "2026-12-04",
     "releases", ("openai", "spacex"), (
         r"openai", r"spacex", r"cursor|grok\s*build",
         r"再合意|(?:契約|合意).*(?:継続|締結)|(?:継続|技術利用).*合意",
     ), r"ブランド変更|買収完了|契約終了|契約を解除"),
    ("openai-dots-rollout-2026-12-02", "2026-12-02", "2026-12-04",
     "releases", ("openai",), (
         r"openai", r"\bdots\b", r"提供.*(?:開始|拡大)",
     ), r"不具合|提供終了|追加機能|障害"),
    ("openai-funding-report-2026-12-01", "2026-12-01", "2026-12-04",
     "reported_financing", ("openai",), (
         r"openai", r"(?<![0-9])200億ドル", r"調達", r"難航|苦戦|引き下げ|下方修正",
     ), r"調達(?:を|が)?完了|調達に成功|上場を実施"),
)


@dataclass(frozen=True)
class VerifiedOrigin:
    key: str
    kind: str
    first_source_day: str
    last_source_day: str
    section: str
    origin: str
    title: str
    fact: str
    veto: str
    # Exact traced article selectors; an issuer domain or an overlapping
    # keyword alone is not source ancestry. Order prefers the cleaner lead.
    sources: tuple[str, ...] = ()
    other_sections: tuple[str, ...] = ()
    first_issue_day: str = ""
    preferred_section: str = ""


_VERIFIED_FROM = "2026-12-05"
VERIFIED_ORIGINS = (
    # The issuer confirms one board decision, not three appointments. The
    # traced Toyo Keizai article needs its exact edition selector.
    VerifiedOrigin(
        "origin:honda-board-president-appointment-2026-12-10", "releases",
        "2026-12-10", "2026-12-10", "honda",
        "https://global.honda/jp/news/2026/c261210b.html",
        r"^(?:ホンダ|honda)(?=.*四[竈竃]\s*真人)(?=.*(?:新社長|次期社長|代表執行役\s*社長))",
        r"四[竈竃]\s*真人[^。]{0,45}(?:代表執行役\s*社長に[^。]{0,10}(?:昇格|就任)|次期社長に(?:就任|選ばれ))",
        r"就任した|就任済み|就任会見|新体制発足|就任日変更|撤回|辞退|延期|再任|候補に浮上",
        ("global.honda/jp/news/2026/c261210b.html",
         "global.honda/jp/news/2026/c261210a.html",
         "global.honda/en/newsroom/news/2026/c261210beng.html",
         "www.nikkei.com/article/DGXZQOUC07BHG0X01C26A2000000",
         "car.watch.impress.co.jp/docs/news/2163442.html",
         "toyokeizai.net/articles/-/967182?display=b"),
        first_issue_day="2026-12-10",
    ),
    # Both cards cite the same Dec 9 report on the farewell remarks. The
    # October board decision and the January succession are distinct stages.
    VerifiedOrigin(
        "origin:hrc-watanabe-farewell-report-2026-12-09", "releases",
        "2026-12-09", "2026-12-10", "f1",
        "https://f1-gate.com/honda/235716.html",
        r"(?=.*渡辺康治)(?=.*hrc).*(?:退任|別れのメッセージ)",
        r"12月9日[^。]{0,100}(?:動画メッセージを公開|渡辺康治[^。]{0,45}メッセージ|アブダビgpの現地から退任を表明)",
        r"後任のみ|就任した|就任済み|新体制発足|辞任撤回|後任変更|退任日変更",
        ("f1-gate.com/honda/235716.html",),
        other_sections=("honda",), first_issue_day="2026-12-10", preferred_section="f1",
    ),
    # The dated artist announcement and the traced report are two references
    # to the same opening announcement, not separate tour milestones.
    VerifiedOrigin(
        "origin:yoasobi-2man-arena-tour-2027-announcement-2026-12-06", "releases",
        "2026-12-06", "2026-12-08", "yoasobi_ikuta",
        "https://x.com/YOASOBI_staff/status/2129531316689326395",
        r"yoasobi.*2027年.*(?:ツーマン|2マン).*(?:ツアー).*発表",
        r"(?=.*2027年10月)(?=.*(?<![0-9])6都市)(?=.*(?<![0-9])12公演)(?=.*yoasobi\s*2man\s*arena\s*tour\s*2027)",
        r"出演者発表|ゲスト決定|ゲスト発表|先行受付|一般発売|追加公演|完売|公演中止|延期|開催地変更",
        ("skream.jp/news/2026/12/yoasobi_2man_arena_tour_2027.php",
         "x.com/YOASOBI_staff/status/2129531316689326395"),
    ),
    # Both issuers' Dec 7 Item 8.01 filings establish one terminated negotiation,
    # not closing, a price change, or a later resumption. Source lineage and a
    # substantive commitment-stage anchor are mandatory.
    VerifiedOrigin(
        "origin:spacex-tesla-terminated-combination-talks-2026-12-07", "merger_talks", "2026-12-07", "2026-12-08", "spacex",
        "https://www.sec.gov/Archives/edgar/data/1181412/000162828026077534/spcx-20261207.htm",
        r"(?=.*(?:tesla|テスラ))(?=.*(?:spacex|スペースx)).*(?:合併|経営統合|統合)協議.{0,12}(?:終了|打ち切|断念)",
        r"(?:協議を.{0,12}(?:終了|打ち切)|合意に至らなかった.{0,40}特別委員会.{0,18}解散)",
        r"協議再開|合併完了|統合完了|最終契約|株主承認|別件",
        ("www.itmedia.co.jp/news/article/2612/08/2000003804",
         "www.businessinsider.com/tesla-spacex-merger-off-elon-musk-talks-over-valuation-fail-2026-12",
         "xenospectrum.com/tesla-spacex-merger-talks-end-megapack"),
    ),
    VerifiedOrigin(
        "origin:mda-chorus-launch-2026-12-04", "releases", "2026-12-04", "2026-12-05", "spacex",
        "https://mda.space/article/mda-space-successfully-launches-satellites-for-mda-chorus-constellation",
        r"spacex.*(?:mda.*chorus|chorus.*mda).*打ち上げ",
        r"2026年12月4日[^。]{0,50}(?:7時55分|7:55)[^。]{0,120}(?:chorus|打ち上げ)",
        r"予定|計画|延期|失敗|試験終了|運用開始|新契約|追加の打ち上げ|第[2-9]回",
        ("www.basenor.com/blogs/news/spacex-falcon-9-launches-mda-chorus-earth-observation-mission-from-florida",
         "spaceq.ca/mda-chorus-radar-satellites-launch-falcon-9"),
    ),
    VerifiedOrigin(
        "origin:intuit-nightfalcon-initial-release-2026-12-03", "releases", "2026-12-03", "2026-12-05", "openai",
        "https://openai.com/ja-JP/business/customer-stories/intuit/",
        r"(?=.*openai)(?=.*intuit)(?=.*\bnightfalcon\b)(?=.*オープンソース)",
        r"(?=.*openai)(?=.*intuit)(?=.*\bnightfalcon\b).*オープンソース.{0,20}(?:公開|化)",
        r"公開予定|延期|新バージョン|新機能|更新|改良|再公開|公開を中止|採用|統合",
        ("openai.com/ja-JP/business/customer-stories/intuit",
         "www.intuit.com/blog/innovative-thinking/tech-innovation/nightfalcon-context-aware-security-review",
         "finance.biggo.jp/news/93bce154-fe24-4e6e-9b83-911c128c689f",
         "ai.freelance-job.com/article/6b1343ef01fd2761cd8a3043"),
    ),
    VerifiedOrigin(
        "openai-funding-report-2026-12-01", "reported_financing", "2026-12-01", "2026-12-05", "openai",
        "https://www.ft.com/content/8426bab7-6a3a-474b-a900-e9cfc3a79b26",
        r"openai.*資金調達",
        r"(?:200億ドル[^。]{0,80}調達|調達[^。]{0,80}200億ドル)",
        r"調達(?:を|が)?完了|調達に成功|新(?:たな|規)ラウンド|上場を実施",
        ("www.nikkei.com/prime/ft/article/DGXZQOCB025M50S6A201C2000000",
         "www.ft.com/content/8426bab7-6a3a-474b-a900-e9cfc3a79b26",
         "www.gizmodo.jp/article/2612-openai-funding-struggle-ai-investment",
         "eu.36kr.com/en/p/4095825654759937"),
    ),
    VerifiedOrigin(
        "origin:openai-nov-revenue-wsj-2026-12-04", "reported_revenue", "2026-12-04", "2026-12-05", "openai",
        "https://www.wsj.com/tech/ai/anthropic-ipo-openai-funding-a98add56",
        r"openai.*売上",
        r"(?:第4四半期[^。]{0,65}(?:売上|目標)|11月末[^。]{0,45}500億ドル)",
        r"株価|(?:株|先物).{0,5}(?:急落|下落)|公式決算|上場|ipo延期",
        ("newsdig.tbs.co.jp/articles/withbloomberg/3134108",
         "www.wsj.com/tech/ai/anthropic-ipo-openai-funding-a98add56",
         "biz.chosun.com/jp/jp-it/2026/12/04/7DLOYXCYKJH4BGMJSJAN2CJF34"),
    ),
)

_PRIORITY = {"top": 0, "priority": 1, "standard": 2}
_TRACKING = {"fbclid", "gclid"}
_ACTIVATION_DATE = "2026-12-04"
_FACT_PROOF_FROM = "2026-12-11"
# These are conservative headline distinctions, NOT semantic equivalence rules.
# Separate a future date, plan, decision, execution, cancellation or correction.
_HEADLINE_STAGES = tuple(re.compile(x) for x in (
    r"予定|見通し|計画|へ(?:$|[、。 ]|\s)|見込み|検討|協議|交渉|\bplan(?:s|ned)?\b|\btalks\b",
    r"発表|公表|発行|告知|\bannounc(?:e|es|ed|ement)\b",
    r"承認|決定|合意|締結|契約|\bapprov(?:e|es|ed|al)\b|\bagreement\b",
    r"開始|開設|発売|就任|稼働|着工|着陸|打ち上げ|\blaunch(?:es|ed)?\b|\bstart(?:s|ed)?\b",
    r"完了|完売|引き渡し|閉幕|決着|\bcomplet(?:e|es|ed|ion)\b|\bclosed\b",
    r"中止|停止|打ち切|撤回|失敗|延期|辞退|解除|\bcancell?ed\b|\bpostponed\b",
    r"更新|延長|改定|訂正|追加|修正|変更|再開|\bupdate[sd]?\b|\bextend(?:s|ed)?\b",
    r"(?:開始|発売|就任|稼働|着工|締結|決定|延長|公開)(?:する|させる)(?:[と、。]|$)|\b(?:will|scheduled to)\b",
    r"(?:開始|発売|就任|稼働|着工|締結|決定|延長|公開)(?:した|された|済み)|\b(?:has|have) (?:launched|started|completed)\b",
))
_HEADLINE_NEGATION = re.compile(r"未発表|未決定|見送り|否定|せず|しない|不成立|反対|拒否|異議|\bnot\b|\bdeny|\bdenied\b")


def normalize(text):
    return unicodedata.normalize("NFKC", str(text)).casefold().strip()


def origin_source_position(card, rule):
    # Canonical tracking is already removed; keep edition selectors exact.
    selectors = {host + path + ("?" + query if query else "")
                 for host, path, query in article_urls(card)}
    return next((i for i, source in enumerate(rule.sources) if source in selectors), None)


def verified_origin(card, issue_date):
    if issue_date < _VERIFIED_FROM:
        return None
    title = normalize(card.get("title", ""))
    source_day = card.get("source_published_date", "")
    fact_list = card.get("detail", {}).get("summary_basis", {}).get("confirmed_facts", [])
    if not isinstance(fact_list, list):
        return None
    # One fact, not a string assembled across unrelated paragraphs, must
    # contain the anchor. Source queries that select variants are preserved.
    for rule in VERIFIED_ORIGINS:
        if (issue_date >= rule.first_issue_day
                and rule.first_source_day <= source_day <= rule.last_source_day
                and card.get("section_id") in (rule.section, *rule.other_sections)
                and origin_source_position(card, rule) is not None
                and re.search(rule.title, title)
                and not re.search(rule.veto, title)
                and any(re.search(rule.fact, normalize(fact)) for fact in fact_list)):
            return rule
    return None


# Projection only. Never combine reviews or infer identity from a shared topic.
# Each tuple binds a subject, object and stage. Ambiguous matches stay separate.
_EDITION_EVENTS = (
    ("f1-v8-2030-approved", ("f1",), (r"f1", r"2030", r"v8", r"承認"), r"未承認|否決|撤回|延期|条件変更"),
    ("spacex-colossus3-land-use", ("spacex",), (r"spacex", r"colossus\s*3|スーパーコンピューティングキャンパス",
     r"cochise|コチセ|アリゾナ", r"用地承認|特別用途許可を承認"), r"着工|稼働|建設許可|異議|訴訟"),
    ("openai-device-deferral-2027", ("openai",), (r"openai", r"ハードウェア", r"2027年", r"延期"), r"再延期|撤回|否定|中止"),
    ("honda-president-202704", ("honda",), (r"ホンダ|本田", r"社長|グローバルceo",
      r"四[竃竈]真人|マヒト[・ ]?シカマ|島間真人"), r"正式就任|退任|辞任|初会見|取締役会で承認|撤回|延期|就任した|就任済み|就任会見|新体制発足|変更|辞退|再任|候補|工場|戦略発表"),
    ("honda-zrv-rs-202701", ("honda",), (r"zr[-‐–]?v", r"\brs\b|rsを", r"追加", r"2027年1月"),
     r"発売開始|発売した|受注|価格改定|延期"),
    ("tesla-spacex-merger-ended", ("spacex",), (r"tesla|テスラ", r"spacex|スペースx",
     r"(?:合併|統合)(?:交渉)?(?:が|は|を|に|の|価格で|条件で|交渉){0,4}(?:破談|決裂|不成立|打ち切り|中止)"),
     r"再開|再交渉|再提案|株価|訴訟|否定|cfo|発言|意欲"),
    ("aston-martin-wheatley-principal", ("honda","f1"), (r"アストン[・ ]?マーティン|aston martin",
     r"ウ[ィイ]ートリ[ーィ]?|wheatley", r"チーム代表|team principal", r"就任|起用|任命|発表|appoint|announce"),
     r"退任|辞任|初戦|初会見|撤回|延期|否定|候補|交渉"),
    ("spacex-cleared-airline-launch-data", ("spacex",), (r"spacex|スペースx", r"\bcleared\b|「cleared」",
     r"航空会社|航空機|airline", r"開始|発表|提供|launch data"), r"有料化|終了|追加|拡大"),
)


def edition_identity(card, issue_date):
    day = card["source_published_date"]
    if not ("2026-12-12" <= issue_date <= "2026-12-14" and "2026-12-09" <= day <= issue_date):
        return ""
    title = normalize(card["title"])
    matches = [key for key, sections, required, veto in _EDITION_EVENTS
               if card["section_id"] in sections and not re.search(veto, title)
               and all(re.search(pattern, title) for pattern in required)]
    return matches[0] if len(matches) == 1 else ""


def confirmed_event_identity(card, issue_date=None):
    """Known event fingerprint, not a topic or fuzzy sentence match."""
    from night_signal_subject_scope import START, agreement_key
    from night_signal_reader_claim_binding_v1 import START as CLAIM_START, transaction_key
    if (issue_date or "") >= CLAIM_START:
        transaction = transaction_key(card)
        if transaction:
            return transaction
    if (issue_date or "") >= START:
        agreement = agreement_key(card)
        if agreement:
            return agreement
    # Flight identifiers stay distinct through postponement, launch and recovery.
    if (issue_date or "") >= "2026-12-12" and card["section_id"] == "spacex":
        flight = normalize(card["title"])
        missions = re.findall(r"(?<![a-z])nrol[- ]?(\d+)(?!\d)", flight)
        if (len(missions) == 1 and "打ち上げ" in flight and "成功" in flight
                and re.search(r"回収|着陸", flight) and not re.search(r"延期|予定|中止|失敗|再検討|予測", flight)):
            return "nrol-launch-and-landing-" + missions[0]
    edition = edition_identity(card, issue_date or "")
    if edition:
        return edition
    rule = verified_origin(card, issue_date or "")
    if rule:
        return rule.key
    title = normalize(card["title"])
    source_day = card["source_published_date"]
    for key, start, end, _, sections, required, veto in EDITORIALLY_CONFIRMED:
        if (start <= source_day <= end and card["section_id"] in sections
                and all(re.search(pattern, title) for pattern in required)
                and not re.search(veto, title)):
            return key
    return ""


def article_urls(card):
    for source in card["detail"].get("sources", []):
        parts = urlsplit(str(source.get("url", "")))
        if parts.scheme not in {"https", "http"} or not parts.netloc or not parts.path.strip("/"):
            continue
        # Drop tracking only; article selectors and language variants are significant.
        query = "&".join(pair for pair in parts.query.split("&") if pair and
                         not pair.split("=", 1)[0].lower().startswith("utm_") and
                         pair.split("=", 1)[0].lower() not in _TRACKING)
        yield (parts.netloc.lower(), parts.path.rstrip("/"), query)


def exact_reissue_keys(card):
    # Common article URL alone is insufficient: one report can discuss several events.
    title_key = re.sub(r"[\s、，,。.!！?？:：「」『』]+", "", normalize(card["title"]))
    if title_key:
        return {(card["source_published_date"], title_key, url) for url in article_urls(card)}
    return set()


def normalize_proven_fact(fact):
    # Never remove words, ordinal markers, decimal points, signs or units.
    return re.sub(r"\s+", " ", normalize(fact)).rstrip("。")


def bound_fact_reissue_keys(card):
    """Conservative proof for different titles: same assertions from one common article."""
    urls = set(article_urls(card))
    basis = card["detail"].get("summary_basis", {})
    facts = basis.get("confirmed_facts")
    bindings = basis.get("fact_sources")
    title = normalize(card["title"])
    stages = tuple(i for i, pattern in enumerate(_HEADLINE_STAGES) if pattern.search(title))
    change = card.get("change_class")
    if not stages or not change or not isinstance(facts, list) or not isinstance(bindings, list):
        return set()
    if len(facts) < 2 or len(facts) != len(bindings) or not all(isinstance(f, str) for f in facts):
        return set()
    asserted = tuple(normalize_proven_fact(f) for f in facts)
    if len(set(asserted)) != len(asserted) or any(len(f) < 18 for f in asserted):
        return set()
    # Require a nontrivial phrase from the same lead fact in both titles.
    # Pairs matching only generic action words or only background facts stay separate.
    plain = lambda v: re.sub(r"[\W_]+", "", v)
    h, lead = plain(title), plain(asserted[0])
    anchors = {h[i:i+8] for i in range(max(0, len(h)-7))
               if h[i:i+8] in lead and sum(c.isalpha() for c in h[i:i+8]) >= 5}
    if not anchors:
        return set()
    # One common article must back *every* assertion on both cards. Never
    # promote a common background citation or a transitive A→B→C match.
    expected = set(facts)
    for item in bindings:
        if not isinstance(item, dict) or not isinstance(item.get("fact"), str) or item["fact"] not in expected:
            return set()
        expected.remove(item["fact"])
        refs = item.get("source_urls")
        if not isinstance(refs, list) or not all(isinstance(url, str) for url in refs):
            return set()
        urls.intersection_update(article_urls({"detail": {"sources": [{"url": u} for u in refs]}}))
        if not urls:
            return set()
    # Different headline numbers, times or currencies may be a new milestone
    # even when the two cards share the same background evidence.
    number_context = tuple(re.findall(r"[+−-]?\d[\d,.]*(?:[%年月日回個件人台万億兆倍]|usd|eur|円|ドル)?|[$¥€£]", title))
    return {("bound_facts", card["source_published_date"], change, stages, bool(_HEADLINE_NEGATION.search(title)),
             number_context, asserted[0], tuple(sorted(asserted)), url, anchor)
            for url in urls for anchor in anchors}


def lead_rank(card, identity, issue_date=""):
    rule = verified_origin(card, issue_date)
    if rule and rule.key == identity:
        position = origin_source_position(card, rule)
        other = bool(rule.preferred_section and card["section_id"] != rule.preferred_section)
        return (0, other, position, card["detail"]["slug"])
    if issue_date >= _VERIFIED_FROM and identity == "openai-funding-report-2026-12-01":
        return (1, 0, card["detail"]["slug"])
    title = normalize(card["title"])
    key = card["detail"]["slug"]
    if identity == "honda-president-202704":
        return ("四竈真人" not in title, "島間" in title, key)
    if identity.startswith("openai-spacex-"):
        return (card["section_id"] != "openai", "grok build" not in title,
                "spacexsi" in title, -len(card["detail"]["summary_basis"]["confirmed_facts"]), key)
    if identity.startswith("openai-dots-"):
        return ("plus" not in title, "全法人" in title,
                -len(card["detail"]["summary_basis"]["confirmed_facts"]), key)
    if identity.startswith("openai-funding-"):
        return ("ipo" in title, key)
    return (_PRIORITY.get(card.get("priority_class"), 3), key)


def group_reader_events(issue_date, cards):
    """Return projection rows and audit data. Every input slug remains reachable."""
    if issue_date < _ACTIVATION_DATE:
        return cards, []
    clusters = []
    for card in cards:
        identity = confirmed_event_identity(card, issue_date)
        keys = exact_reissue_keys(card)
        if issue_date >= "2026-12-12" and keys:
            # Independent syndications: identical dated headline AND lead claim.
            # Keep numbers, signs and punctuation (9.3 and 93 must never collide).
            head = normalize(card["title"])
            facts = card["detail"].get("summary_basis", {}).get("confirmed_facts") or []
            if len(head) >= 16 and isinstance(facts, list) and facts and isinstance(facts[0], str):
                lead = normalize(facts[0])
                if len(lead) >= 24 and lead != head and card.get("change_class"):
                    keys.add(("syndicated", card["source_published_date"], head, lead, card["change_class"]))
        for group in clusters:
            if identity and group["identity"] == identity:
                break
            if not identity and not group["identity"] and keys & group["keys"]:
                # Common key across *all* members; no A→B→C chaining.
                group["keys"] &= keys
                break
        else:
            clusters.append({"identity": identity, "keys": keys, "cards": [card]})
            continue
        group["cards"].append(card)
    if issue_date >= _FACT_PROOF_FROM:
        # Preserve all existing adjudicated and exact-headline groups. New
        # evidence-based groups may use only ungrouped cards, so a weaker
        # match cannot change or bridge a previously verified cluster.
        merged = []
        by_fact = {}
        for group in clusters:
            if group["identity"] or len(group["cards"]) != 1:
                merged.append(group)
                continue
            card = group["cards"][0]
            keys = bound_fact_reissue_keys(card)
            candidates = {i for key in keys for i in by_fact.get(key, ())}
            if not candidates:
                idx = len(merged)
                merged.append({**group, "keys": keys})
                for key in keys:
                    by_fact.setdefault(key, set()).add(idx)
            else:
                idx = min(candidates)
                match = merged[idx]
                for key in match["keys"] - keys:
                    by_fact[key].discard(idx)
                match["keys"] &= keys
                match["cards"].append(card)
        clusters = merged
    display, audit = [], []
    for group in clusters:
        members = group["cards"]
        if len(members) == 1:
            display.append(members[0])
            continue
        identity = group["identity"]
        representative = min(members, key=lambda card: lead_rank(card, identity, issue_date))
        related = sorted((card for card in members if card is not representative),
                         key=lambda card: card["detail"]["slug"])
        rule = verified_origin(representative, issue_date)
        remark = (rule.kind if rule else next(
            (kind for key, _, _, kind, _, _, _ in EDITORIALLY_CONFIRMED if key == identity), "same_article"
        ))
        priority = min((card.get("priority_class", "standard") for card in members),
                       key=lambda value: _PRIORITY.get(value, 3))
        display.append({**representative, "priority_class": priority,
                        "_reader_related": [card["detail"]["slug"] for card in related],
                        "_reader_event_kind": remark})
        origin_trace = {"verified_origin": rule.origin} if rule and rule.key == identity else {}
        has_exact_title = any(len(key) == 3 for key in group["keys"])
        generic_rule = "same_date_source_and_headline" if has_exact_title else "same_date_source_and_bound_facts"
        if any(key[0] == "syndicated" for key in group["keys"]):
            generic_rule = "same_day_headline_and_lead_claim"
        audit.append({"rule": identity or generic_rule, **origin_trace,
                      "lead": representative["detail"]["slug"],
                      "related": [card["detail"]["slug"] for card in related]})
    return display, audit


def edition_ledger(issue_date, cards, rows, events_by_slug):
    """Bind the rendered groups to retained facts and event IDs. No text duplication."""
    import hashlib
    import json
    by_slug = {c["detail"]["slug"]: c for c in cards}
    if len(by_slug) != len(cards):
        raise ValueError("event ledger: duplicate detail slug")
    seen = set()
    ledger = []
    for row in rows:
        lead = row["detail"]["slug"]
        members = [lead, *row.get("_reader_related", [])]
        refs = []
        for slug in members:
            if slug not in by_slug or slug in seen or not events_by_slug.get(slug):
                raise ValueError("event ledger: reused, unknown or unbound detail")
            seen.add(slug)
            card = by_slug[slug]
            basis = card["detail"]["summary_basis"]
            proof = json.dumps(basis, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            refs.append({"slug": slug, "events": sorted(events_by_slug[slug]),
                         "source_date": card["source_published_date"],
                         "basis_sha256": hashlib.sha256(proof.encode()).hexdigest()})
        ledger.append({"lead": lead, "identity": confirmed_event_identity(row, issue_date) or None,
                       "members": refs})
    if seen != set(by_slug):
        raise ValueError("event ledger: missing details")
    return {"schema": "night-signal-event-ledger-v1", "issue_date": issue_date, "groups": ledger}
