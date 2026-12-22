"""Известная проблема относится только к конкретному прайсу и объекту."""
import unittest
from unittest.mock import patch
import audit_site_vs_telegram as audit

class KnownTariffTests(unittest.TestCase):
    def test_exact_tariff_and_object(self):
        with patch.object(audit, 'parse_post', return_value={'prices': ['3500₽', 'декабрь–апрель']}):
            registry = {'villa': {'prices_sha256': audit.tariff_fingerprint('old')}}
            self.assertTrue(audit.known_tariff_issue('villa', 'new description', registry))
            self.assertFalse(audit.known_tariff_issue('another', 'old', registry))
        with patch.object(audit, 'parse_post', return_value={'prices': ['4500₽', 'декабрь–апрель']}):
            self.assertFalse(audit.known_tariff_issue('villa', 'changed amount', registry))
        with patch.object(audit, 'parse_post', return_value={'prices': ['3500₽', 'май–сентябрь']}):
            self.assertFalse(audit.known_tariff_issue('villa', 'changed period', registry))

if __name__ == '__main__':
    unittest.main()
