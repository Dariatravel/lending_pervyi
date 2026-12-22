"""Все 28 случаев и защита от потери значимых изменений."""
import json
import unittest
from pathlib import Path
import audit_site_vs_telegram as audit

class TariffFormattingTests(unittest.TestCase):
    def test_all_28_reviewed_cases(self):
        rows = json.loads((Path(__file__).parent / 'fixtures/tariff-audit-28.json').read_text())
        self.assertEqual(len(rows), 28)
        for row in rows:
            with self.subTest(url=row['url']):
                self.assertEqual(audit.tariff_format_equivalent(row['slug'], row['current'], row['expected']), row['classification'] == 'formatting')

    def test_context_is_not_lost(self):
        base = ['Раннее бронирование 2027', 'Домик', '4000₽ - июнь']
        for changed in [['Раннее бронирование 2026', 'Домик', '4000₽ - июнь'],
                        ['Раннее бронирование 2027', 'Номер', '4000₽ - июнь'],
                        ['Раннее бронирование 2027', 'Домик', '5000₽ - июнь'],
                        ['Раннее бронирование 2027', 'Домик', '4000₽ - июль']]:
            self.assertFalse(audit.tariff_format_equivalent('other', base, changed))

    def test_reviewed_pair_expires_on_change(self):
        rows = json.loads((Path(__file__).parent / 'fixtures/tariff-audit-28.json').read_text())
        row = next(r for r in rows if r['url'].endswith('/4630'))
        self.assertTrue(audit.tariff_format_equivalent(row['slug'], row['current'], row['expected']))
        for field in ['current', 'expected']:
            changed = dict(row)
            changed[field] = row[field] + ['5000₽ - новый период']
            self.assertFalse(audit.tariff_format_equivalent(row['slug'], changed['current'], changed['expected']))

if __name__ == '__main__':
    unittest.main()
