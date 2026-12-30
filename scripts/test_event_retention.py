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
