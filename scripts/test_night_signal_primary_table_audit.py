import copy
import hashlib
import unittest

from night_signal_primary_table_audit import audit


class TableAuditTests(unittest.TestCase):
    def setUp(self):
        # The same wrong number occurs in a different row and vintage.
        self.raw = ('実質・前期比 前期 企業設備 2.2 1.8 0.3 0.3\n'
                    '総資本形成 2.2 2.2 0.3 0.3\n注記\n名目・前期比 企業設備 1.9 2.2 0.3 0.3').encode()
        self.spec = {
            'issue_date': '2026-12-08', 'category': '日本経済',
            'source_text_sha256': hashlib.sha256(self.raw).hexdigest(),
            'table_start': '実質・前期比', 'table_end': '注記',
            'title_pattern': r'日本.*GDP',
            'cells': [{
                'metric': 'private_equipment', 'period': '2026Q3',
                'basis': 'real_qoq', 'unit': 'pct', 'vintage': 'second',
                'row_pattern': r'企業設備([0-9]+\.[0-9])([0-9]+\.[0-9])([0-9]+\.[0-9])([0-9]+\.[0-9])',
                'column': 1, 'claim_pattern': r'設備投資は前期比(?P<value>[0-9.]+)%(?P<change>[増減])',
            }],
        }
        self.issue = {'issue_date': self.spec['issue_date'], 'cards': [
            {'category': '日本経済', 'title': '日本のGDP', 'summary': '設備投資は前期比1.8%増',
             'detail': {'summary': '設備投資は前期比1.8%増'}},
            {'category': 'F1', 'title': '設備投資', 'summary': '設備投資は前期比2.2%増'},
        ]}

    def test_exact_cell_passes_and_unrelated_card_ignored(self):
        self.assertEqual((1, []), audit(self.issue, self.spec, self.raw))

    def test_adjacent_row_and_prior_vintage_do_not_support_wrong_detail(self):
        self.issue['cards'][0]['detail']['summary'] = '設備投資は前期比2.2%増'
        self.assertIn('draft 2.2, official 1.8', audit(self.issue, self.spec, self.raw)[1][0])

    def test_sign_is_not_ignored(self):
        self.issue['cards'][0]['summary'] = '設備投資は前期比1.8%減'
        self.assertIn('draft -1.8', audit(self.issue, self.spec, self.raw)[1][0])

    def test_bad_capture_hash_and_wrong_issue_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            audit(self.issue, self.spec, self.raw + b' ')
        issue = {**self.issue, 'issue_date': '2026-12-09'}
        with self.assertRaisesRegex(ValueError, 'issue date'):
            audit(issue, self.spec, self.raw)

    def test_missing_claim_and_ambiguous_card_are_not_silent_success(self):
        self.issue['cards'][0]['summary'] = '設備投資が伸びた'
        self.issue['cards'][0]['detail']['summary'] = ''
        self.assertIn('no unambiguous claim', audit(self.issue, self.spec, self.raw)[1][0])
        self.issue['cards'].append(copy.deepcopy(self.issue['cards'][0]))
        with self.assertRaisesRegex(ValueError, 'expected one bound card'):
            audit(self.issue, self.spec, self.raw)


if __name__ == '__main__':
    unittest.main()
