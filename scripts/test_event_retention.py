import json
import unittest
import night_signal_core as core
import night_signal_editor as editor
import night_signal_independent_editor as runner


class Retention(unittest.TestCase):
    def test_filing(self):
        def row(title, date="2026-12-30"):
            return [dict(title=title, published_date=date)]
        a = row("SpaceX asks FCC to approve 605-satellite Lunarlink network")
        b = row("SpaceX、月面通信網「Lunarlink」をFCCに申請", "2026-12-29")
        self.assertEqual(editor.combine_filing_groups([a,b]), [a+b])
        for other in [row("SpaceX asks FCC to approve 700-satellite Lunarlink network"),
                      row("SpaceX asks FAA to approve Lunarlink"),
                      row("SpaceX asks FCC to approve Starlink"),
                      row("SpaceX asks FCC to approve Lunarlink", "2026-12-20"),
                      row("FCC approved Lunarlink for SpaceX")]:
            self.assertEqual(len(editor.combine_filing_groups([a,other])), 2)

    def test_quantity(self):
        facts = [dict(id="x", evidence_id="a", text="Another 317 satellites are planned.")]
        def missing(s):
            return core.missing_measurements(facts, [(s,["a"],["x"],[])], counts=True)
        self.assertEqual(missing("衛星288基を配備する計画。"), {"x"})
        self.assertFalse(missing("衛星317基を配備する計画。"))
        self.assertEqual(core.concrete_counts("2026年に製造する車両１,２００台"), {1200})

    def test_split(self):
        def infer(instruction, payload):
            groups = json.loads(payload)
            if len(groups)>1:
                raise runner.OutputLimitError("limit")
            return {"sentences":groups}
        data = {"a":"one", "b":"two"}
        self.assertEqual(runner.bounded_sentences(infer,"",data,lambda:True)["sentences"], data)
        with self.assertRaises(runner.RecoverableReviewError):
            runner.bounded_sentences(infer,"",data,lambda:False)

    def test_context_preservation(self):
        for source, good, bad in [
            ("The plan still needs the agency's approval.", "当局の承認が必要だ。", "当局が承認した。"),
            ("The application does not say when satellites would launch.",
             "打ち上げ時期は未公表。", "打ち上げ時期は未定。"),
            ("The company says this would reduce the cost of production.",
             "同社は製造コストの削減を見込む。", "製造コストを削減した。"),
            ("The company did not disclose the projected cost or how it would finance the project.",
             "費用と資金調達方法は未公表。", "費用は未公表。"),
            ("It did not disclose the contract value.", "契約額は非公表。", "契約を公表した。"),
        ]:
            facts = [dict(id="f", evidence_id="e", text=source)]
            def missing(copy, ref="f"):
                return core.missing_decision_context(facts, [(copy, ["e"], [ref], [])])
            self.assertEqual(missing(bad), {"f"}, source)
            self.assertEqual(missing(good, "unrelated"), {"f"})
            self.assertFalse(missing(good), source)
        self.assertFalse(core.decision_context("The launch no longer requires approval."))
        self.assertFalse(core.decision_context("The platform still needs to verify the workload."))

class EvidenceQuality(unittest.TestCase):
    def test_keep_fact_ids_and_real_business_claims(self):
        texts=["The subscriber base increased 89% to 13.6 million.",
               "関係者は中国との交渉が… 続きを読む。",
               "SkyDataLayer Helper is present ✅ Clear。",
               "有料会員（無料体験期間を含む）の方は過去30日分の紙面を閲覧いただけます。",
               "[Image 7](https://example.org/?event_id=123)",
               "The company will invest… Copyright ©2026 News",
               "ADVERTISEMENT The central bank increased its benchmark rate to 5%.",
               "有料会員の料金は来月から月額100円引き上げられる。"]
        facts=[dict(id=f"e001:f{i:02d}",text=t) for i,t in enumerate(texts,1)]
        self.assertEqual(core.source_claims(facts,"2026-12-30"),facts)
        clean=core.source_claims(facts,"2026-12-31")
        self.assertEqual([r["id"] for r in clean],["e001:f01","e001:f07","e001:f08"])
        self.assertEqual(clean[1]["text"],texts[6].split(" ",1)[1])
        self.assertEqual(facts[6]["text"],texts[6])

    def test_do_not_generate_missing_text(self):
        event=dict(evidence=[dict(id="e001",title="報道",body="[e001:f01] 取引は… 続きを読む。")])
        with self.assertRaises(runner.RecoverableReviewError):
            runner.repair_missing_facts(event,["e001:f01"],lambda *_:self.fail(),lambda:self.fail())
