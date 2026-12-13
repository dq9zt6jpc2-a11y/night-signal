import hashlib
import unittest
from unittest.mock import patch

from night_signal_independent_coverage import instant
from night_signal_prepublication_recovery import INDEX
from night_signal_recovery_revision import LISTING_DATE_CONTRACT, acquire, publisher_listing_date

URL="https://openai.com/index/release-one/"
DOC=b"official document without machine-readable date"
DIGEST=hashlib.sha256(DOC).hexdigest()
STAMP="2026-12-11T19:00:00.000Z"
NOW=instant("2026-12-12T13:27:00+09:00")
DAY="2026-12-12"
CATEGORY="OpenAI"

def html(title="Introducing Product One", stamp=STAMP, url=URL):
    return (f'<div class="group relative border-b border-primary-12"><time datetime="{stamp}"></time>'
            f'<a href="{url}" aria-label="{title} - Product - Dec 11, 2026">One</a></div>').encode()


class ListingDateTest(unittest.TestCase):
    def setUp(self):
        self.proof={"contract":LISTING_DATE_CONTRACT,"index_url":INDEX,
                    "document_sha256":DIGEST,"published_at":STAMP}
        self.row={"url":URL,"title":"Introducing Product One","published_date":"2026-12-11","watch_topic_ids":["product_release"],
                  "publisher_listing_date_proof":self.proof}
        self.registry={"categories":{CATEGORY:[{"source_class":"official","url":"https://openai.com/news/"}]}}

    @patch("night_signal_independent_coverage.fetch",return_value=html())
    def test_exact_list_timestamp_remains_proven_and_hashed(self,fetch):
        day,proof=publisher_listing_date(CATEGORY,self.row,URL,DIGEST,NOW)
        self.assertEqual(day.isoformat(),"2026-12-11")
        self.assertEqual(proof["index_sha256"],hashlib.sha256(html()).hexdigest())
        self.assertEqual(proof["document_sha256"],DIGEST)
        fetch.assert_called_once_with(INDEX)

    @patch("night_signal_independent_coverage.fetch")
    def test_no_network_on_forged_url_issuer_wrong_body_or_future_time(self,fetch):
        variants=((CATEGORY,{**self.row,"publisher_listing_date_proof":{**self.proof,"index_url":"https://example.com/"}},URL,DIGEST,NOW),
                  ("Honda",self.row,URL,DIGEST,NOW),
                  (CATEGORY,self.row,URL,"a"*64,NOW),
                  (CATEGORY,self.row,"https://openai.com/index/other/",DIGEST,NOW),
                  (CATEGORY,self.row,URL,DIGEST,instant("2026-12-11T18:59:00Z")))
        for args in variants:
            with self.assertRaises(ValueError):
                publisher_listing_date(*args)
        fetch.assert_not_called()

    def test_changed_title_or_timestamp_cannot_validate(self):
        for response in (html(title="Two"),html(stamp="2026-12-11T20:00:00Z"),html(url="/index/another/"),
                         html()+html(stamp="2026-12-11T20:00:00Z")):
            with patch("night_signal_independent_coverage.fetch",return_value=response):
                with self.assertRaisesRegex(ValueError,"does not independently bind"):
                    publisher_listing_date(CATEGORY,self.row,URL,DIGEST,NOW)

    @patch("night_signal_independent_coverage.fetch",return_value=html())
    @patch("night_signal_recovery_revision.direct_source_bytes",return_value=(DOC,"text/html",URL))
    @patch("night_signal_recovery_revision.core.page_text",return_value=("Introducing Product One | OpenAI","body"))
    @patch("night_signal_recovery_revision.core.actual_article_body",return_value=True)
    @patch("night_signal_recovery_revision.core.category_identity_ok",return_value=True)
    def test_actual_intake_accepts_list_only_when_exact_proof_exists(self,*_):
        record=acquire(CATEGORY,self.row,self.registry,DAY,NOW)
        self.assertEqual(record["published_date"],"2026-12-11")
        self.assertIn("late_publisher_listing_date_proof",record)
        with self.assertRaisesRegex(ValueError,"must be extractable"):
            acquire(CATEGORY,{k:v for k,v in self.row.items() if k!="publisher_listing_date_proof"},self.registry,DAY,NOW)

    @patch("night_signal_independent_coverage.fetch",return_value=html())
    @patch("night_signal_recovery_revision.direct_source_bytes",return_value=(DOC,"text/html",URL))
    @patch("night_signal_recovery_revision.core.page_text",return_value=("Introducing Product One | OpenAI","body"))
    def test_conflicting_document_time_is_never_silently_overridden(self,*_):
        with patch("night_signal_recovery_revision.core.embedded_document_date",return_value=instant("2026-12-10T06:00:00Z").date()):
            with self.assertRaisesRegex(ValueError,"dates disagree"):
                acquire(CATEGORY,self.row,self.registry,DAY,NOW)

if __name__=="__main__":
    unittest.main()
