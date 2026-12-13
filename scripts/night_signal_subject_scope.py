"""Subject checks independent of the discovery query and publisher locale."""
import re
import unicodedata

START = "2026-12-14"  # frozen packets must replay unchanged
LEGAL = r"(?:株式会社|合同会社|有限会社|一般社団法人|一般財団法人)"
MUSIC = re.compile(r"歌手|楽曲|音楽|歌唱|ボーカル|ヴォーカル|ライブ出演|アーティスト|シンガー|ミュージック")
REGIONS = {"米国":"北米経済","カナダ":"北米経済","メキシコ":"北米経済","日本":"日本経済",
           "中国":"アジア経済","インド":"アジア経済","ベトナム":"アジア経済"}
STAT = re.compile(r"^("+ "|".join(REGIONS) +r")(?:の)?(?:実質|名目)?(?:GDP|国内総生産|消費者物価指数|失業率|雇用統計|貿易収支)",re.I)

def corporate_only(terms, title, body):
    text = unicodedata.normalize("NFKC", title + " " + body).casefold()
    aliases = {t.casefold() for t in terms if t}
    hits = {t for t in aliases if t in text}
    if not hits or MUSIC.search(text):
        return False
    return all(re.search(LEGAL+r"\s*"+re.escape(t)+r"(?![a-z0-9])|"+re.escape(t)+r"\s*"+LEGAL,text)
               for t in hits)

def routed_records(categories, contracts, issue_date):
    from night_signal_core import article_source_window, record_public_title
    result = {c["label"]:[] for c in contracts}
    additions = []
    for c in contracts:
        label = c["label"]
        for r in categories[label]["records"]:
            if not isinstance(r,dict):
                continue
            title = record_public_title(r)
            if "music_social_first" in c.get("risk_classes",[]) and corporate_only(
                    c.get("identity_terms",[]),title,article_source_window(r)):
                print("Excluded corporate homonym from artist review")
                continue
            if label in REGIONS.values():
                m = STAT.search(unicodedata.normalize("NFKC",title).strip())
                if m and REGIONS[m[1]] != label and not re.search(
                        r"への影響|波及|比較|日本経済|日本株|日銀|米国株|為替への",title):
                    dest = REGIONS[m[1]]
                    if dest in result:
                        additions.append((dest,r))
                        continue
            result[label].append(r)
    for dest,r in additions:
        if not any(x.get("url")==r.get("url") and x.get("observed") for x in result[dest]):
            # Keep original discovery metadata in sealed Evidence. A search
            # from another category cannot establish destination coverage.
            result[dest].append(dict(r,watch_topic_ids=[],discovery_query_ids=[]))
    return result

def agreement_key(card):
    day = card.get("source_published_date")
    if not day or not re.fullmatch(r"20\d\d-\d\d-\d\d",day):
        return None
    head = unicodedata.normalize("NFKC",card.get("title",""))
    pair = re.match(r"^([ァ-ヶー]{2,12}|[一-龥]{2,5})(?:と|・|、)([ァ-ヶー]{2,12}|[一-龥]{2,5})(?:、|が|は)",head)
    if not re.search("貿易|関税|FTA",head) or not pair or pair[1]==pair[2] or not re.search(r"合意|妥結",head):
        return None
    if re.search("発効|署名|見通し|目指|未合意|合意せず|合意できず|合意に至らず|不合意|合意か|合意へ|可能性|大筋|暫定|撤回|再交渉|改定|批准|反対|否定|破棄",head):
        return None
    text = unicodedata.normalize("NFKC", card.get("summary",""))
    if not ("貿易" in head+text and "関税" in text and re.search("合意|妥結",text)):
        return None
    shares = set(re.findall(r"貿易(品目|額)?の(\d+(?:\.\d+)?%(?:以上|超|未満)?)(?:について|で)関税",text))
    if any(v != share for v in re.findall(r"\d+(?:\.\d+)?%(?:以上|超|未満)?",head)
           for _,share in shares):
        return None
    if len(shares)!=1:
        return None
    return "trade-agreement:"+day+":"+":".join(sorted(pair.groups()))+":"+"".join(next(iter(shares)))
