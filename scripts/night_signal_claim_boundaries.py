"""Deterministic checks for strongly evidenced topic and translation boundaries.

These checks are negative-only. They never suppress candidates for missing
watch tags, certify a translation, or infer what an ambiguous source meant.
"""
import re
import unicodedata

ACTIVATION_DATE = "2026-12-05"

_SPACE_TOPIC = re.compile(
    r"\bSpaceX\b|\bStarlink\b|\bStarship\b|\bFalcon\s*(?:9|Heavy)\b|"
    r"スペース\s*X|スターリンク|スターシップ|ファルコン(?:\s*9|・?ヘビー)", re.I)
_COLLIDING_DOMAIN = re.compile(
    r"\bsoftball\b|\bbaseball\b|\bmusic venue\b|\bconcert venue\b|"
    r"ソフトボール|野球|音楽会場|ライブ会場", re.I)
_TEAM_DEAL = re.compile(
    r"ホークス|プロ野球|野球|(?:育成|自由)契約|\b(?:NPB|MLB)\b|"
    r"左腕|右腕|内野手|外野手|投手|捕手|\b(?:pitcher|baseball)\b|現役引退|選手", re.I)
_SOFTBANK_MATERIAL = re.compile(
    r"\bSoftBank Group\b|ソフトバンクグループ|\bSBG\b|通信事業|基地局|"
    r"データセンター|\b(?:Arm|OpenAI|Stargate)\b|親会社|球団売却|球団買収|"
    r"株式(?:取得|売却)|出資(?:額|比率|を)|資本(?:政策|提携)|連結(?:業績|決算)", re.I)


_PLACE = re.compile(
    r"(?<![a-z])(?:falcon|starlink|starship|dragon)[ .-]+(?:field|drive|street|boulevard|avenue|road|lane|parkway|airport)(?![a-z])|"
    r"(?:ファルコン|スターリンク|スターシップ|ドラゴン)[・ ]?(?:フィールド|ドライブ|通り|空港)", re.I)
_LOCAL_EVENT = re.compile(
    r"landing fees?|city council|shooting|arrested|police|homicide|着陸料|市議会|銃撃|逮捕|警察|殺人", re.I)


def unrelated_place_report(title, points, cited, space_event):
    """Require both a named place and a local event, corroborated in a single source."""
    copy = " ".join((title, *points))
    if not (_LOCAL_EVENT.search(copy) and any(_PLACE.search(s) and _LOCAL_EVENT.search(s) for s in cited)):
        return False
    # A place name is not a product reference. Keep genuine service/launch links.
    return not any(space_event.search(_PLACE.sub(" ", s)) for s in [copy, *cited])


def scoped_entity_collision(category, title, point_texts, cited_titles_and_facts):
    copy = " ".join((title, *point_texts))
    cited = " ".join(cited_titles_and_facts)
    if category == "SpaceX":
        return bool(_COLLIDING_DOMAIN.search(title) and _COLLIDING_DOMAIN.search(cited)
                    and not (_SPACE_TOPIC.search(copy) and _SPACE_TOPIC.search(cited)))
    if category == "SoftBank":
        return bool(_TEAM_DEAL.search(copy) and _TEAM_DEAL.search(cited)
                    and not (_SOFTBANK_MATERIAL.search(copy) and _SOFTBANK_MATERIAL.search(cited)))
    return False


# A narrow, explicitly attributed controlled-use directive in English. In this
# form the named actor is singular, "researchers" are the recipients, and the
# restriction is on tool use for a bounded subject, not all research.
_DIRECTIVE = re.compile(
    r"\b(?P<actor_role>chief research officer|chief technology officer|research director)\s+"
    r"(?P<actor>[A-Z][A-Za-z'’-]+(?:\s+[A-Z][A-Za-z'’-]+){1,3})\s+"
    r"(?:instructed|directed|told)\s+(?:its\s+)?researchers\s+"
    r"to\s+(?:stop using|not (?:to\s+)?use)\s+"
    r"(?:the company['’]s|its)\s+AI models?\s+to\s+"
    r"(?:investigate|study|research|explore)\s+(?:certain|specific|some)\b", re.I)
_ATTRIBUTION = re.compile(
    r"\bAccording to\s+(?:an?\s+)?[^,]{0,65}?\breport\s+(?:from|by|in)\s+"
    r"(?P<publisher>[^,;.]{2,55}),", re.I)
_ROLES = {
    "chief research officer": r"最高研究責任者|研究責任者|\bCRO\b|Chief Research Officer",
    "chief technology officer": r"最高技術責任者|技術責任者|\bCTO\b|Chief Technology Officer",
    "research director": r"研究(?:部門|担当)?(?:責任者|部長|ディレクター)|Research Director",
}
_ALIASES = {"theinformation": ("ジインフォメーション", "インフォメーション")}


def _token(value):
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", value).casefold())


def directive_defects(copy, source_texts):
    """Return only observed defects, with the original summary index handled by the caller."""
    if not re.search(r"指示|命じ|禁止|制限|停止|やめ", copy):
        return []
    findings = set()
    for text in source_texts:
        frame = _DIRECTIVE.search(text)
        if not frame:
            continue
        # Keep proofs separated: unrelated cited sentences cannot excuse the
        # loss of subject, recipient, scope or attribution in this sentence.
        actor = frame["actor"].casefold()
        role = _ROLES[frame["actor_role"].casefold()]
        recipient = r"研究者(?:たち|ら)?(?:に|へ)"
        has_role_actor = re.search(rf"(?:{role}).{{0,45}}(?:は|が)", copy, re.I)
        has_named_actor = re.search(rf"{re.escape(actor)}.{{0,20}}(?:は|が)", copy, re.I)
        # The recipient may come after the object in natural Japanese,
        # but cannot be the grammatical actor of the directive.
        if not ((has_role_actor or has_named_actor) and re.search(recipient, copy)
                and not re.search(rf"(?:{role})(?:に|へ).{{0,16}}(?:指示|命じ)", copy, re.I)):
            findings.add("reported_directive_roles")
        if (not re.search(r"AI\s*(?:モデル|models?)|人工知能モデル", copy, re.I)
                or not re.search(r"(?:一部|特定|限定|一定).{0,34}(?:問題|課題|研究|用途|対象)", copy)
                or not re.search(r"使わない|使うのを(?:やめ|停止)|利用しない|使用しない|"
                                 r"(?:利用|使用).{0,16}(?:控え|中止|停止|禁止)|"
                                 r"用いない|用いることを(?:禁じ|やめ)", copy)):
            findings.add("reported_directive_scope")
        attribution = _ATTRIBUTION.search(text[:frame.start()])
        if attribution:
            publisher = _token(attribution["publisher"])
            if publisher not in _token(copy) and not any(
                alias in _token(copy) for alias in _ALIASES.get(publisher, ())
            ):
                findings.add("reported_directive_attribution")
            elif not re.search(r"によると|によれば|報じ|報道|記事では|が伝え", copy):
                findings.add("reported_directive_attribution")
    return sorted(findings)


def directive_title_overbroad(title, source_texts):
    """A tool-use rule may not be headlined as a ban on the research itself."""
    if not re.search(r"研究.{0,15}(?:禁止|制限|停止|中止)|(?:禁止|制限|停止).{0,15}研究", title):
        return False
    if re.search(r"(?:AI|モデル|ツール)(?:の)?(?:利用|使用)|(?:利用|使用).{0,12}(?:AI|モデル)", title, re.I):
        return False
    return any(_DIRECTIVE.search(text) for text in source_texts)


AUDIENCE_MEASUREMENT_SCOPE_FROM = "2026-12-11"
_SCOPE_REJECTION = "required_reader_scope_missing"
_COUNTRY_IN = re.compile(r"インド(?!ネシア|以外|を除く)|(?<![A-Za-z])India(?:n)?(?![A-Za-z])", re.I)
_GO = re.compile(r"ChatGPT\s*Go", re.I)
_ONSITE = re.compile(
    r"データセンター(?:施設)?(?:の)?(?:内|構内|現地)|"
    r"データセンター(?:で|が)(?:直接)?(?:使|使用|消費)|"
    r"\bonsite\b|water (?:consumed|used) (?:at|inside) the data cent(?:er|re)", re.I)
_ML_002 = re.compile(r"(?<![\d.])0\.002\s*(?:ミリリットル|m[lL])(?![A-Za-z0-9])")
_GO_HELP_PATH = re.compile(
    r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?articles/20001631-chatgpt-go-india-trial-renewals-and-continuation-offers/?",
    re.I,
)
_WATER_ARTICLES = {
    ("openai.com", "/index/how-much-water-and-electricity-does-ai-use"),
    ("cdn.openai.com", "/pdf/inference-energy-and-water-use.pdf"),
    # This exact published report explicitly identifies the same measurement.
    ("hashout.jp", "/ai/15564"),
}


def _scope_url(record):
    from urllib.parse import urlsplit
    try:
        u = urlsplit(str(record.get("url") or ""))
        if u.scheme == "https" and u.hostname == u.netloc.lower():
            return u.hostname, u.path.rstrip("/")
    except ValueError:
        pass
    return "", ""


def required_reader_scope(category, issue_date, title, points, records_by_id):
    """Require explicit audience/metric context only for authenticated source frames.

    Each point is (original zero-based index, reader text, direct evidence IDs).
    A citation in analysis or an unrelated point cannot trigger the metric rule.
    """
    if category != "OpenAI" or issue_date < AUDIENCE_MEASUREMENT_SCOPE_FROM:
        return []
    urls = {key: _scope_url(record) for key, record in records_by_id.items()}
    findings = []
    copy = " ".join([title, *(text for _, text, _ in points)])
    if (_GO.search(title)
            and any(re.search(r"無料(?:期間|トライアル)|有料|継続特典|解約", text) for _, text, _ in points)
            and not _COUNTRY_IN.search(unicodedata.normalize("NFKC", copy))
            and any(urls[key][0] == "help.openai.com" and _GO_HELP_PATH.fullmatch(urls[key][1])
                    for _, _, ids in points for key in ids if key in urls)):
        findings.append({"code": "india_trial_audience", "point_index": None})
    for index, text, ids in points:
        text = unicodedata.normalize("NFKC", text)
        if not (_ML_002.search(text) and re.search(r"水|\bwater\b", text, re.I)) or _ONSITE.search(text):
            continue
        if any(urls.get(key) in _WATER_ARTICLES for key in ids):
            findings.append({"code": "onsite_water_measurement", "point_index": index})
    return findings


def repair_required_reader_scope(response, rejected):
    """One exact, model-free wording repair; the caller must rerun all validation."""
    from copy import deepcopy
    events = response.get("events") or []
    if len(events) != 1 or len(rejected) != 1:
        return None
    items = events[0].get("items") or []
    row = rejected[0]
    if (len(items) != 1 or row.get("event_id") != events[0].get("event_id")
            or set(row.get("reasons") or []) != {_SCOPE_REJECTION}):
        return None
    updated = deepcopy(response)
    item = updated["events"][0]["items"][0]
    points = item.get("summary_points") or []
    findings = row.get("required_scope_diagnostics") or []
    if not findings:
        return None
    for entry in findings:
        idx = entry.get("point_index")
        if entry.get("code") == "india_trial_audience" and idx is None and _GO.match(item["title"]):
            item["title"] = "インドの" + item["title"]
        elif entry.get("code") == "onsite_water_measurement" and type(idx) is int and 0 <= idx < len(points):
            old = points[idx]["text"]
            new, count = re.subn(r"水(?=\s*0\.002\s*ミリリットル)", "データセンター内で直接消費した水", old)
            if count != 1:
                return None
            points[idx]["text"] = new
        else:
            return None
    return updated


def edition_copy_defects(issue_date, copy):
    """Fail only explicit contradictions. A future effective date may be announced today."""
    if issue_date < "2026-12-12":
        return []
    text = unicodedata.normalize("NFKC", copy)
    findings = []
    if re.search(r"(?:^|[。！？\n])\s*(?:もっと見る|続きを読む|関連記事一覧|Read more)(?:\s|$|[、。])", text, re.I):
        findings.append("navigation_text")
    for m in re.finditer(r"(20\d\d)年(\d{1,2})月(?:(\d{1,2})日)?(?:の|に)(?:臨時|定時)?(?:株主総会|取締役会)"
                         r"(?:および取締役会)?で[^。！？]{0,48}(?:決議|選任|任命|承認)した(?:。|$)", text):
        day = f"{m[1]}-{int(m[2]):02d}-{int(m[3] or 1):02d}"
        if day > issue_date:
            findings.append("future_meeting_reported_as_completed")
    if "島間真人" in text and re.search(r"ホンダ|本田汽車|本田技研", text) and re.search(r"社長|CEO", text):
        findings.append("appointment_name_conflict")
    return findings


def clean_navigation_point(issue_date, text):
    """Remove a feed widget, or only its label if followed by a real sentence."""
    if issue_date < "2026-12-12":
        return text
    label = re.compile(r"^(?:もっと見る|続きを読む|関連記事一覧|Read more)\s+", re.I)
    timestamps = re.findall(r"20\d{2}(?:/\d{1,2}/\d{1,2}|年\d{1,2}月\d{1,2}日\s+\d{1,2}:\d{2})", text)
    if len(timestamps) >= 3 and re.search(r"もっと見る|続きを読む|関連記事一覧|\bNEWS\b", text, re.I):
        return ""
    if label.match(text) and len(re.findall(r"(?:^|\s)[A-Za-z][\w. -]{1,28}、", text)) >= 3:
        return ""
    return label.sub("", text, count=1)
