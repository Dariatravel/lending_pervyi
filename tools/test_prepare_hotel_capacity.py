import unittest
from prepare_hotel_capacity import catalog_page, hotel_page


class PublicCapacityTest(unittest.TestCase):
    def test_unknown_replaces_old_claim_in_header_and_metadata(self):
        page = '<head><meta content="размещение до 6 человек."></head><p class="location">📍 Гагра<br>👥 Размещение до 6 человек</p>'
        result = hotel_page(page, None)
        self.assertNotIn('6 человек', result)
        self.assertEqual(result.count('Вместимость уточняется'), 2)
        self.assertIn('📍 Гагра', result)
        self.assertEqual(hotel_page(result, None), result)

    def test_confirmed_and_missing_line(self):
        self.assertIn('👥 Размещение до 4 человек', hotel_page('<p class="location">Гагра</p>', 4))

    def test_guest_description_and_tariff(self):
        page = '<head></head><p class="location">Гагра</p><li>Номер с возможностью размещения до 6 человек.</li><p>Цена за размещение до 2 человек: 4000₽</p>'
        result = hotel_page(page, None)
        self.assertIn('<li>Номер.</li>', result)
        self.assertIn('до 2 человек: 4000₽', result)

    def test_catalog_uses_slug(self):
        card = '<a class="catalog-card" href="/hotels/test/"><p class="catalog-card__facts">📍 Гагра<br>👥 до 5 человек</p></a>'
        self.assertIn('Вместимость уточняется', catalog_page(card, {'test': None}))
        self.assertEqual(catalog_page(card, {'other': 4}), card)
