"""Coverage scheduling invariants, independent of model or network."""
import json
import unittest
from night_signal_independent_editor import category_rounds, plan_batches


class CoverageOrder(unittest.TestCase):
    def test_no_starvation_or_loss(self):
        def task(i, category, topic, title="news", depth="body"):
            row = dict(title=title, evidence_depth=depth, watch_topic_ids=[topic],
                       body="fact", required_fact_ids=["e001:f01"])
            return str(i), dict(id=str(i), evidence=[row]), json.dumps(
                dict(policy={}, payload=dict(category=category)))
        tasks = [task(0, "A", "x"), task(1, "A", "x"), task(2, "A", "y"),
                 task(3, "B", "z"), task(4, "A", "w", depth="headline"),
                 task(5, "A", "x", "BIS restricts GPU remote access")]
        order = category_rounds(tasks)
        self.assertEqual(order, [5, 3, 2, 0, 1, 4])
        for enabled in (True, False):
            groups = plan_batches(tasks, order, enabled)
            self.assertEqual(sorted(i for batch in groups for i in batch), list(range(6)))
            self.assertEqual(groups[:2], [[5], [3]])


if __name__ == "__main__":
    unittest.main()
