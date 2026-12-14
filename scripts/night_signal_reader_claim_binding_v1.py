"""Check rendered claims against cited records, independently of discovery."""
import re
import unicodedata

START = "2026-12-15"
MARKET = re.compile(r"(?:向け|市場で|国内で|国内の|市場の)")
TOTAL = re.compile(r"累計(?:生産|販売|出荷)(?:台数|数|量)?")
QUANTITY = re.compile(r"\d+(?:\.\d+)?(?:万|億|兆)?(?:台|個|本|基|件|人|社)")
PLACE = re.compile(r"([ァ-ヶー]{2,12}|米国|日本|中国|英国|韓国|欧州)(?:向け|市場で|国内で|国内の|市場の)")

def norm(s):
    return re.sub(r"[\s,・]", "", unicodedata.normalize("NFKC", s or "")).lower()

def claim_defect(card, records):
    title = norm(card.get("title"))
    summary = norm(card.get("summary"))
    if card.get("category") == "Honda":
        # A surname or a partner team's news does not establish corporate involvement.
        subject = re.search(r"本田技研|ホンダ|(?<![a-z])honda(?![a-z])", title+ " "+summary)
        if not subject and (re.search(r"本田[一-龥ぁ-んァ-ヶ]{1,6}(?:選手|氏|さん|監督|と)", title+" "+summary)
                            or re.search(r"f1チーム|f1の|フォーミュラ1", summary)):
            return "corporate_subject_unconfirmed"
    for claim in [title, *map(norm,card.get("detail",{}).get("summary_basis",{}).get("confirmed_facts",[]))]:
        if not TOTAL.search(claim) or not MARKET.search(claim):
            continue
        for link in PLACE.finditer(claim):
            metric = TOTAL.search(claim,link.end(),link.end()+18)
            if not metric:
                continue
            qty = QUANTITY.search(claim,metric.end(),metric.end()+14)
            if not qty:
                continue
            urls = {s.get("url") for s in card["detail"]["sources"]}
            for record in records:
                if record.get("url") not in urls:
                    continue
                # A caption is not a continuation of the headline.
                clauses = re.split(r"[。！？\n【】]| {2,}",record.get("excerpt") or "")
                binding = (re.escape(link[1])+r"(?:向け|市場で|国内で|国内の|市場の|における|での)"
                           +r"[^、。！？]{0,14}?"+re.escape(metric[0][:4])
                           +r"(?:台数|数|量)?(?:が|は|で|の)?"+re.escape(qty[0]))
                if any(re.search(binding,norm(c))
                       and not re.search("世界累計|世界全体|グローバル",c) for c in clauses):
                    break
            else:
                return "regional_total_needs_source_binding"
    return ""

def transaction_key(card):
    """Same pair, date, transaction and completed breakdown. Keep all details."""
    title = norm(card.get("title"))
    day = card.get("source_published_date")
    if not day or card.get("change_class") != "new_event":
        return None
    m = re.match(r"^([a-z][a-z0-9]{1,30}|[ァ-ヶー]{2,20})と([a-z][a-z0-9]{1,30}|[ァ-ヶー]{2,20})の合併(?:交渉|協議)(?:が|、)?(?:発表寸前で)?(決裂|破談|見送られ|打ち切り)", title)
    if not m or re.search("否定|撤回|観測|噂|見通し|報道|か$|可能性が|再開|再合意|せず|ない|[?]",title):
        return None
    if title[m.end():] and not title[m.end():].startswith(("た","て","再協議の可能性")):
        return None
    def entity(x):
        return {"テスラ":"tesla","スペースx":"spacex"}.get(x,x)
    pair = sorted(map(entity,m.group(1,2)))
    lead = norm(card.get("summary")).split("。")[0][:90]
    if pair[0]==pair[1] or not all(x in lead for x in m.group(1,2)) or not re.search(
            r"合併(?:交渉|協議)が(?:発表寸前で)?(?:決裂した|破談になった|見送られた|打ち切られた)",lead):
        return None
    return "merger-talks-ended:"+day+":"+":".join(pair)
