"""Editorial materiality for a Spanish primary wage bulletin."""
import unittest

import night_signal_core as core


class MexicoWageTest(unittest.TestCase):
    def setUp(self):
        self.issue = '2026-12-08'
        self.category = next(c for c in core.category_contracts() if c['label'] == '北米経済')
        self.title = 'Salario mínimo aumenta 10.5% en 2027'
        self.body = (
            'La Presidenta de México anunció el acuerdo alcanzado por unanimidad. '
            'El salario mínimo general aumenta en 10.5%, a partir del 1º de enero de 2027. '
            'La Zona Libre de la Frontera Norte pasa a 462.91 pesos diarios. '
            'El salario mínimo general pasa a 348.12 pesos diarios.'
        )
        self.record = {
            'title': self.title, 'url': 'https://www.gob.mx/conasami/prensa/boletin',
            'excerpt': self.body, 'evidence': self.body, 'source_class': 'official',
            'observed': True, 'published_date': '2026-12-07', 'label': 'CONASAMI',
            'verification_method': 'direct_fetch',
            'article_body_policy': core.ARTICLE_BODY_POLICY_V2,
            'body_transport_limit_reached': False,
        }

    def test_realized_spanish_policy_enters_the_reader_source_gate(self):
        self.assertTrue(core.publication_evidence_record(self.category, self.issue, self.record))
        self.assertTrue(core.category_identity_ok(
            '北米経済', 'メキシコ、2027年の一般最低賃金を10.5%引き上げへ', ''))
        self.assertFalse(core.category_identity_ok(
            '北米経済', 'チリ、一般最低賃金を引き上げへ', ''))

    def test_previews_and_unverified_origins_stay_out(self):
        variants = [
            {'url': 'https://www.gob.mx/other-agency/prensa/boletin'},
            {'url': 'https://gob.mx.example.org/conasami/prensa/boletin'},
            {'source_class': 'major_media'},
            {'title': self.title + ' (propuesta)'},
            {'excerpt': self.body.replace('anunció el acuerdo alcanzado por unanimidad',
                                          'presentó una propuesta a discusión')},
            {'excerpt': self.body.replace('a partir del 1º de enero de 2027', 'sin fecha de vigencia')},
        ]
        for changes in variants:
            with self.subTest(changes=changes):
                candidate = {**self.record, **changes}
                self.assertFalse(
                    core.official_mexico_minimum_wage_decision(self.category, candidate['title'], candidate))
        self.assertFalse(core.publication_evidence_record(
            self.category, self.issue, {**self.record, 'published_date': '2026-11-28'}))


if __name__ == '__main__':
    unittest.main()
