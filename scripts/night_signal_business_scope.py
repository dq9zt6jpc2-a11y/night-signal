"""Entity/subject boundaries for the SoftBank Group Vision watch."""
import re
import unicodedata

ACTIVATION_DATE = "2026-12-05"
SPORT = "softbank_hawks_sports"
POINT = "softbank_hawks_unrelated_point"

# Maintain separately from general matching aliases: a bare ソフトバンク
# also names the baseball club and is not a suitable search anchor.
GROUP = ('"SoftBank Group" OR ソフトバンクグループ OR ソフトバンクG OR '
         'SBG OR "9984" OR "SoftBank Vision Fund" OR ビジョンファンド OR 孫正義')
PORTFOLIO = ('"SB Energy" OR SBエナジー OR "Arm Holdings" OR アーム・ホールディングス '
             'OR Graphcore OR Ampere OR "ABB Robotics"')
OPERATOR = ('"SoftBank Corp" OR "ソフトバンク株式会社" OR "9434" OR '
            '"LINEヤフー" OR PayPay OR "SB C&S" OR "IDC Frontier"')
_QUERY_IDENTITIES = (GROUP, f'{PORTFOLIO} OR {OPERATOR}')

SPORT_CONTEXT = re.compile(
    r'ホークス|野球|(?:巨人|広島)(?:カープ|FA)|カープ|球団|背番号|戦力外|契約更改|'
    r'投手|捕手|内野手|外野手|右腕|左腕|本塁打|打率|年俸|入団|新人王|阪神|複数選手|投げ切|'
    r'育成契約|人的補償|登板|先発ローテ|\b(?:NPB|MLB|WBSC|baseball|pitcher|Hawks)\b', re.I)
ROSTER = re.compile(
    r'自由契約|任意引退|育成.{0,8}契約|戦力外|現役引退|人的補償|背番号|名簿|更改|倍増|'
    r'倍増更改|(?:万|億)円.{0,30}(?:現状維持|大幅減)|助っ人|選手|投手|右腕|左腕|年俸|入団|森下.{0,12}獲得|'
    r'(?:万|億)円.{0,18}サイン|\bFA(?:移籍|補強)?|'
    r'\b(?:pitcher|roster|player|baseball|Hawks)\b', re.I)
TEAM_BUSINESS = re.compile(
    r'(?:球団|ホークス|Hawks|team).{0,34}(?:株式|持ち株|持分|資本提携|事業譲渡|売却|買収|'
    r'取得|連結|資金調達|議決権|ownership|stake|equity|acquisition|sale|financing)|'
    r'(?:株式|持分|株式取得|買収|事業譲渡|取得|連結|acquires?|sells?).{0,34}'
    r'(?:球団|ホークス|Hawks|team)', re.I)
COMPANY = re.compile(
    r'ソフトバンク(?:グループ|G|株式会社)|\b(?:SoftBank Group|SoftBank Corp|SBG|9984|9434)\b|'
    r'親会社|SB\s*(?:Energy|エナジー)|\b(?:Vision Fund|Arm Holdings|Graphcore|Ampere|PayPay)\b', re.I)
MATERIAL = re.compile(
    r'株[価式]|株が|決算|財務|営業利益|純利益|資本|出資|融資|資金調達|通信事業|基地局|'
    r'データセンター|AIインフラ|許認可|受電|着工|'
    r'\b(?:shares?|stock|earnings|funding|stake|financing|data center|investment|interconnection)\b', re.I)
COLLISION_POINTS = re.compile(
    r'【(?:動画|写真)】\s*(?:.{0,20})ホークス|チームトップ.{0,24}(?:\d+勝|新人王)|'
    r'\d+勝\d+敗|\d+試合の出場|出来高払い.{0,55}サイン|日本一祝うパレード|投げ切|投球|投手|入団', re.I)


def norm(value):
    return unicodedata.normalize("NFKC", str(value or ""))


def query_identities(topic=None):
    if topic in {"market_price_nav", "corporate_ir_financing"}:
        # Both query slots remain useful: the Group first, named investments
        # and the separately identified domestic operator second.
        return _QUERY_IDENTITIES
    if topic == "domestic_services":
        return OPERATOR, GROUP
    return _QUERY_IDENTITIES


def source_reason(title, excerpt=""):
    """Reject clear sports only, not missing tags or ambiguous abbreviated names."""
    title, excerpt = norm(title), norm(excerpt)[:1400]
    if TEAM_BUSINESS.search(title) and (COMPANY.search(title) or COMPANY.search(excerpt)):
        return ""
    if MATERIAL.search(title) and (COMPANY.search(title) or not ROSTER.search(title)):
        return ""
    title_roster = ROSTER.search(title)
    if ((title_roster and (SPORT_CONTEXT.search(title) or SPORT_CONTEXT.search(excerpt)
                           or COLLISION_POINTS.search(excerpt)))
            or (SPORT_CONTEXT.search(title) and SPORT_CONTEXT.search(excerpt)
                and not MATERIAL.search(title))):
        return SPORT
    return ""


def unrelated_point(headline, point, cited_source_titles=()):
    """A sports aside cannot borrow legitimacy from a separate corporate source."""
    headline, point = norm(headline), norm(point)
    if TEAM_BUSINESS.search(headline) and (TEAM_BUSINESS.search(point) or MATERIAL.search(point)):
        return False
    if TEAM_BUSINESS.search(point) and COMPANY.search(point):
        return False
    return bool(
        COLLISION_POINTS.search(point)
        or source_reason(point)
        or ((SPORT_CONTEXT.search(point) or ROSTER.search(point))
            and any(source_reason(title) for title in cited_source_titles)
            and not MATERIAL.search(point))
    )

_GROUP_NAME = re.compile(r'ソフトバンク(?:グループ|G)(?![A-Za-z])|\b(?:SoftBank Group|SBG|9984)\b', re.I)
_OPERATOR_NAME = re.compile(r'ソフトバンク株式会社|\b(?:SoftBank Corp|9434)\b', re.I)


def corporate_entity_mismatch(title, source_titles):
    """Do not let a verified operator-only source become a parent-company claim."""
    title, source_titles = norm(title), [norm(value) for value in source_titles]
    if not source_titles:
        return False
    return bool(
        (_GROUP_NAME.search(title) and all(_OPERATOR_NAME.search(t) and not _GROUP_NAME.search(t)
                                           for t in source_titles))
        or (_OPERATOR_NAME.search(title) and all(_GROUP_NAME.search(t) and not _OPERATOR_NAME.search(t)
                                                for t in source_titles))
    )


def preferred_topic(headline):
    title = norm(headline)
    if re.search(r'(?:株価|株[がは]|上げ幅|下げ幅|株が|\b(?:stock|shares?)\b)', title, re.I):
        return "market_price_nav"
    if re.search(r'SB\s*(?:Energy|エナジー)|データセンター|Stargate|Jalapeño|Jalapeno|受電', title, re.I):
        return "ai_infrastructure"
    return ""
