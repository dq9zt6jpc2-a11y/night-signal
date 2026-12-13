"""Trusted routes for issuer-provided publication metadata."""
from datetime import date, datetime
import re
from urllib.parse import urlsplit

LISTING_DATE_CONTRACT="night-signal-publisher-listing-date-v1"
RESEARCH_RELEASE_INDEX="https://openai.com/research/index/release/"
PUBLISHER_LISTINGS={RESEARCH_RELEASE_INDEX:("OpenAI","openai.com","/index/")}
HASH=re.compile(r"[0-9a-f]{64}")

def allowed_listing_record(category,record):
    proof=record.get("late_publisher_listing_date_proof")
    if not isinstance(proof,dict) or proof.get("contract")!=LISTING_DATE_CONTRACT:
        return False
    index=proof.get("index_url")
    route=PUBLISHER_LISTINGS.get(index) if isinstance(index,str) else None
    if not route or route[0]!=category:
        return False
    if not isinstance(record.get("url"),str):
        return False
    try:
        target=urlsplit(record["url"])
    except ValueError:
        return False
    if (target.scheme!="https" or target.netloc!=route[1] or target.query or target.fragment
            or not target.path.startswith(route[2]) or target.path.rstrip("/")==route[2].rstrip("/")):
        return False
    if (any(not isinstance(proof.get(k),str) or not HASH.fullmatch(proof[k])
            for k in ("index_sha256","document_sha256"))
            or proof["document_sha256"]!=record.get("late_document_sha256")
            or proof.get("revalidated_at_jst")!=record.get("late_acquired_at_jst")):
        return False
    try:
        published=datetime.fromisoformat(proof["published_at"].replace("Z","+00:00"))
        checked=datetime.fromisoformat(proof["revalidated_at_jst"])
        return (published.utcoffset() is not None and checked.utcoffset() is not None
                and published<=checked and published.date()==date.fromisoformat(record["published_date"]))
    except (AttributeError,TypeError,KeyError,ValueError,OverflowError):
        return False
