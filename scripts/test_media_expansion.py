import datetime
import unittest
import night_signal_core as c
import night_signal_media as m

ROOT="https://www.technologyreview.jp/"
DAY="2026-12-31"
TITLE="研究の自動化システムを公開、検証時間を半減"
class Expansion(unittest.TestCase):
    def test_empty_search_rotation(self):
        reached=set()
        for k,ps in c.configured_depth_publishers().items():
            if not any(p['url']==ROOT for p in ps):
                continue
            cat=c.configured_category_contracts()[k]
            for n in range(7):
                d=str(datetime.date.fromisoformat(DAY)+datetime.timedelta(days=n))
                for s in c.depth_recovery_queries(cat,d,[]):
                    if s.get('target_source_class') not in ('specialist_media','official'):
                        continue
                    f=c.discovery_fallback_spec(s)
                    result=c.diversify_empty_depth(s,f,cat,d)
                    self.assertIsNone(c.discovery_fallback_spec(result))
                    if s['target_source_class']=='official':
                        self.assertEqual(f,result)
                    if 'technologyreview.jp' in result['allowed_hosts']:
                        self.assertTrue(result['query'].startswith('site:technologyreview.jp '))
                        reached.add(k)
        self.assertTrue({'OpenAI','SpaceX','SoftBank','Honda','日本経済','北米経済','アジア経済'} <= reached)

    def test_no_incidental_entity(self):
        for body in ('他社が製品を発表。OpenAIも開発中。','OpenAIとの比較が発表された。','OpenAIは取材に回答していない。'):
            self.assertFalse(m.lead_subject(c,'OpenAI',TITLE,body))

    def test_full_path(self):
        body='OpenAIは研究の自動化システムを公開した。研究者が作成した課題について実験計画の作成から検証、結果の集計までを自動化する。従来は一週間かかっていた検証に必要な時間を半減させたと発表した。比較の対象は同じ計算資源と同じデータを利用した従来の手作業で、実験結果は外部の研究機関で検証する。対象となる研究者は大学と企業の研究開発部門に所属する利用者に限られる。'
        class Snap:
            def request(self,url,timeout):
                if url==m.ROUTES[ROOT]:
                    return f'<rss><item><title>{TITLE}</title><link>{ROOT}s/1</link><pubDate>{DAY}</pubDate></item></rss>'.encode(),'application/xml',url
                return f'<html><title>{TITLE}</title><article><p>{body}</p></article></html>'.encode(),'text/html; charset=utf-8',url
        src=dict(category="OpenAI",label="専門媒体",url=ROOT,source_role="independent_media_or_data",source_class="specialist_media",channel="web")
        rows,audit=m.collect([src],DAY,Snap(),c)
        self.assertEqual(len(rows),1,audit)
        self.assertEqual(audit[0]["signals"][0]["lead_subject_categories"],["OpenAI"])

    def test_missing_date_not_zero(self):
        class Snap:
            def request(self,url,timeout):
                return f'<rss><item><title>{TITLE}</title><link>{ROOT}s/1</link></item></rss>'.encode(),'application/xml',url
        _,audit=m.collect([dict(url=ROOT,category="OpenAI",source_role="independent_media_or_data")],DAY,Snap(),c)
        self.assertEqual(audit[0]["status"],"partial_dates")
        self.assertEqual(audit[0]["missing_date"],1)

if __name__ == '__main__':
    unittest.main()
