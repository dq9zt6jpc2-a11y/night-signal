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
