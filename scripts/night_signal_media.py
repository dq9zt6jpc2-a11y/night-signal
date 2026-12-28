"""Public index discovery: never treat an index, paywall or teaser as article evidence."""
from datetime import datetime
from email.utils import parsedate_to_datetime
import html
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
ROUTES = {
    "https://www.technologyreview.jp/": "https://www.technologyreview.jp/feed/",
    "https://scienceportal.jst.go.jp/": "",
    "https://www.watch.impress.co.jp/": "https://www.watch.impress.co.jp/data/rss/1.0/ipw/feed.rdf",
    "https://newsdig.tbs.co.jp/": "",
    "https://www.jetro.go.jp/biznews/": "https://www.jetro.go.jp/rss2/biznews.xml",
    "https://www.nippon.com/ja/": "https://www.nippon.com/list/feed/rss_ja",
    "https://www.itmedia.co.jp/aiplus/": "",
    "https://www.itmedia.co.jp/aiplus/series/38544/": "",
    "https://www.physicalainews.jp/": "https://www.physicalainews.jp/news/feed.xml",
    "https://monoist.itmedia.co.jp/": "https://rss.itmedia.co.jp/rss/2.0/monoist.xml",
    "https://robotstart.info/": "https://robotstart.info/rss20/index.rdf",
    "https://www.robot-digest.com/": ""
}


def host(url):
    p = urlsplit(url)
    return p.netloc.lower().removeprefix("www.") if p.scheme == "https" else ""


def stamp(value):
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        dt = parsedate_to_datetime(value)
    return dt.astimezone(JST).date().isoformat() if dt.tzinfo else dt.date().isoformat()


def links(index, raw):
    if ROUTES[index]:
        for node in ET.fromstring(raw).iter():
            if node.tag.split("}")[-1] != "item":
                continue
            fields = {c.tag.split("}")[-1]: (c.text or "").strip() for c in node}
            yield fields.get("link",""), fields.get("title",""), fields.get("pubDate") or fields.get("date","")
    else:
        for url, block in re.findall(r'<a\b[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', raw.decode("utf8","replace"), re.S|re.I):
            url = urljoin(index,html.unescape(url))
            path = urlsplit(url).path
            if not re.match(r"/(?:articles/-/\d+|aiplus/article/\d+/|(?:stories|newsflash)/20\d{6}|contents/\?id=)",path+"?"+urlsplit(url).query):
                continue
            when = re.search(r'datetime="([^"]+)"',block)
            date = re.search(r'(20\d\d)[./-](\d\d)[./-](\d\d)',block)
            digits = re.search(r'/((?:20)?\d{4})/?(\d\d)(?:_|/)',path)
            day = when[1] if when else "-".join(date.groups()) if date else ""
            if not day and digits:
                v = (digits[1]+digits[2]).zfill(6)
                if len(v)==6:
                    v="20"+v
                day=f"{v[:4]}-{v[4:6]}-{v[6:]}"
            heading = re.search(r'<(?:h[1-5]|p)\b[^>]*>(.*?)</(?:h[1-5]|p)>',block,re.S)
            yield url, re.sub(r'<[^>]+>',' ',heading[1] if heading else block), day


def discover(index, raw, issue, core):
    found = {}
    for url,title,when in links(index,raw):
        try:
            if host(url)!=host(index) or not urlsplit(url).path.strip("/") or "#" in url:
                continue
            day=stamp(when)
        except (TypeError, ValueError, OverflowError):
            continue
        title=core.compact_text(html.unescape(title),220)
        if len(title)>=6 and core.valid_date(day,issue):
            found.setdefault(url,(day,title))
    return sorted(((d,t,u) for u,(d,t) in found.items()),key=lambda r:r[0],reverse=True)

def extract(raw, content_type, url, title, day, core):
    if len(raw)>=350000:
        return ""
    s=core.decode_http_text(raw,content_type)
    if re.search(r'"isAccessibleForFree"\s*:\s*"?false|続きを読むには|会員限定記事です|この先は有料',s,re.I):
        return ""
    h=re.search(r'<title[^>]*>(.*?)</title>',s,re.I|re.S)
    if not h or not core.article_result_matches(title,html.unescape(h[1])):
        return ""
    dates=re.findall(r'(?:datePublished"\s*:\s*"|article:published_time"\s+content=")([^"]+)',s)
    if dates and stamp(dates[0])!=day:
        return ""
    parser=core.ArticleContainerParser(full=True)
    if host(url)=="jetro.go.jp":
        parser.CONTAINER_RE=re.compile(r'\belem_paragraph wzg\b')
    elif host(url)=="monoist.itmedia.co.jp":
        parser.CONTAINER_RE=re.compile(r'\bcmsBody\b')
    parser.feed(s)
    body=core.clean_extracted_body_v2(parser.text())
    return body if len(body)>=160 else ""


def fits(core, category, title):
    if not core.category_identity_ok(category,title,"") or not core.macro_subject_relevant(category,title):
        return False
    terms=core.category_identity_terms(category)
    return any(re.search((r"(?<![a-zA-Z])"+re.escape(t)+r"(?![a-zA-Z])") if t.isascii() else re.escape(t),title,re.I)
               for t in terms if t!="円")


def collect(sources, issue, snapshots, core, limit=6):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic
    deadline=monotonic()+70
    grouped={}
    for src in sources:
        if src["url"] in ROUTES and src.get("source_role")=="independent_media_or_data":
            grouped.setdefault(src["url"],[]).append(src)

    def read(index):
        rows=[]
        stats={"index":index,"status":"unverified","signals":[]}
        try:
            if monotonic()>=deadline:
                return rows,stats
            target=ROUTES[index] or index
            raw,_,resolved=snapshots.request(target,timeout=9)
            if host(resolved)!=host(target) or len(raw)>=350000:
                return rows,stats
            found=discover(index,raw,issue,core)
            stats["status"]="dated" if found else "no_recent_date_detected"
            stats["found"]=len(found)
            def rank(item):
                title=item[1]
                return (not core.ai_control_material_title(title),
                        not any(fits(core,src["category"],title) for src in grouped[index]),
                        not re.search(r"研究|電力|雇用|資金|規制|生産|実装|供給|投資|開発|実証|中止|延期",title))
            checked=0
            for day,title,url in sorted(found,key=rank):
                item={"date":day,"title":title,"url":url,"state":"deferred"}
                stats["signals"].append(item)
                if checked>=limit or monotonic()>=deadline:
                    continue
                if checked>=2 and not any(fits(core,s["category"],title) for s in grouped[index]):
                    item["state"]="discovery_only"
                    continue
                checked+=1
                item["state"]="unverified"
                try:
                    doc,ct,final=snapshots.request(url,timeout=9)
                    if host(url)!=host(final) or urlsplit(url).path.rstrip("/")!=urlsplit(final).path.rstrip("/"):
                        continue
                    body=extract(doc,ct,url,title,day,core)
                    if not body or "人による確認前" in body[:150]:
                        continue
                    item["state"]="outside_current_scope"
                    for src in grouped[index]:
                        category=src["category"]
                        if not fits(core,category,title) or not core.editor_candidate_boundary(category,title,body):
                            continue
                        record=dict(src,url=url,resolved_url=final,observed=True,title=title,
                                    published_date=day,excerpt=body,verification_method="direct_fetch",
                                    article_body_policy=core.ARTICLE_BODY_POLICY_V2,
                                    body_transport_limit_reached=False,
                                    evidence=f"{src['label']}の日付付き一覧と記事本文を照合。{title}")
                        if core.record_evidence_depth(title,record)=="body" and core.record_document_is_current(record,issue):
                            if not core.publication_evidence_record(core.configured_category_contracts()[category],issue,record):
                                item.setdefault("filtered",[]).append(category)
                                continue
                            rows.append(record)
                            item["state"]="body_candidate"
                            item.setdefault("categories",[]).append(category)
                except (OSError,ValueError,TypeError,OverflowError):
                    continue
        except (OSError,ValueError,ET.ParseError,OverflowError,TypeError,LookupError):
            stats["status"]="unverified"
        return rows,stats

    records=[]
    audit=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for items,stats in pool.map(read,grouped):
            records.extend(items)
            audit.append(stats)
    return records,audit
