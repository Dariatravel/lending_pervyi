"""Локальные сценарии фильтров, без обращения к таблице и записи каталога."""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from apply_all_filters_from_sheet import COL, infer_all_filters, infer_beach, infer_food
from apply_beach_filters_from_sheet import infer_beach_filters


def row(**cells):
    result = [''] * (max(COL.values()) + 1)
    for key, value in cells.items():
        result[COL[key]] = value
    return result


class SheetFiltersTest(unittest.TestCase):
    def test_food(self):
        cases = [
            ('', []), (' ', []), ('—', []), ('n/a', []), ('?', []),
            ('нет информации', []), ('нет информации о питании', []),
            ('Своя кухня', []), ('самостоятельно', []), ('по договоренности', []),
            ('нет', ['no-food']), ('Питания нет', ['no-food']),
            ('питание не предусмотрено', ['no-food']), ('Отсутствует', ['no-food']),
            ('Без питания', ['no-food']), ('нет, рядом кафе', ['no-food', 'cafe']),
            ('без питания, рядом кафе', ['no-food', 'cafe']),
            ('Завтраки', ['breakfast']), ('Завтраки, есть кухня', ['breakfast']),
            ('Завтрак, обед, ужин', ['full-board']),
            ('Завтрак и ужин', ['half-board']), ('Завтрак и обед', ['breakfast']),
            ('Полупансион', ['half-board']), ('Полный пансион', ['full-board']),
            ('Все включено', ['full-board']), ('Трёхразовое', ['full-board']),
            ('Завтраки, обед не предусмотрен', ['breakfast']),
            ('Завтрак, без ужина', ['breakfast']),
            ('Завтрак без ужина', ['breakfast']),
            ('Завтрак, обед и ужин отсутствуют', ['breakfast']),
            ('завтрак (отсутствует ужин)', ['breakfast']),
            ('Завтрак есть, ужина нет', ['breakfast']),
            ('Завтрак, ужин — нет', ['breakfast']),
            ('завтрак без доплаты', ['breakfast']),
            ('без завтрака, кафе', ['cafe']), ('Завтрака нет', []),
            ('кафе — нет', []), ('есть кухня, кафе нет', []),
            ('Столовая', ['cafe']), ('Ресторан', ['cafe']), ('Кофейня', ['cafe']),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(infer_food(row(food_filter=text)), expected)

    def test_independent_review_regressions(self):
        cases = [
            ('Завтрак включен и ужина нет', ['breakfast']),
            ('Завтрак включен без обеда и ужина', ['breakfast']),
            ('Завтрак предусмотрен без обеда и ужина', ['breakfast']),
            ('Завтрак включен по информации отеля', ['breakfast']),
            ('По данным отеля завтрак включен', ['breakfast']),
            ('По данным отеля питания нет', ['no-food']),
            ('Не предусмотрены обед и ужин, завтрак включен', ['breakfast']),
            ('Завтрак включен, без обеда и ужина!', ['breakfast']),
            ('Завтрак включен, без обеда и ужина на территории', ['breakfast']),
            ('Завтрак включен в цену и ужин не предусмотрен', ['breakfast']),
            ('Ужина нет, завтрак включен', ['breakfast']),
            ('Ужина нет и завтрак включен', ['breakfast']),
            ('Информация о питании отсутствует', []),
            ('Сведения о питании отсутствуют', []),
            ('Данных о питании нет', []),
            ('Завтрак включен, без обеда и ужина', ['breakfast']),
            ('Завтрак включен и без обеда и ужина', ['breakfast']),
            ('Завтрак включен и обед и ужин отсутствуют', ['breakfast']),
            ('Завтрак и ужин не предусмотрены', []),
            ('Завтрак включен и сведений об ужине нет', ['breakfast']),
        ]
        for text, expected in cases:
            for source in ('food_filter', 'food_description'):
                with self.subTest(text=text, source=source):
                    self.assertEqual(infer_food(row(**{source: text})), expected)

    def test_description_and_label_priority(self):
        cases = [
            ('', 'Завтрак включен', ['breakfast']),
            ('', 'Без питания, кафе', ['no-food', 'cafe']),
            ('', 'Завтрак, без ужина', ['breakfast']),
            ('Кафе', 'Завтрак включен в стоимость', ['breakfast', 'cafe']),
            ('Кафе', 'Завтраки или обеды', ['breakfast', 'cafe']),
            ('Кафе', 'Завтрак за доплату', ['cafe']),
            ('Кафе', 'Завтрак включен, но завтрака нет', ['cafe']),
            ('без завтрака, кафе', 'Завтрак включен', ['cafe']),
            ('Без питания', 'Завтрак включен', ['no-food']),
            ('Полупансион', 'Завтрак включен', ['half-board']),
            ('Полный пансион', 'Завтрак включен', ['full-board']),
            ('Завтраки', 'Без питания', ['breakfast']),
        ]
        for label, description, expected in cases:
            with self.subTest(label=label, description=description):
                self.assertEqual(infer_food(row(food_filter=label, food_description=description)), expected)

    def test_beach_and_legacy_agree(self):
        cases = [
            ('', '', '', []), ('нет', '', '', []), ('нет', 'нет', '', []),
            ('нет', 'нет', 'нет', ['pebble']), ('Нет', 'false', '0', ['pebble']),
            ('—', '—', '—', []), ('n/a', 'n/a', 'n/a', []), ('?', '–', 'неизвестно', []),
            ('да', '', '', ['pine-pebble-ldzaa-pitsunda']),
            ('да', 'нет', 'нет', ['pine-pebble-ldzaa-pitsunda']),
            ('', 'Лдзаа (песок)', '', ['sand-ldzaa']),
            ('', 'песок/мелкая галька', '', ['pitsunda-bay-mixed']),
            ('', 'мелкая галька/песок', '', ['pitsunda-bay-mixed']),
            ('', '', 'да', ['sand-sukhum']),
            ('да', '', 'да', ['pine-pebble-ldzaa-pitsunda', 'sand-sukhum']),
            ('', 'да', '', []),
        ]
        for ad, ae, af, expected in cases:
            with self.subTest(ad=ad, ae=ae, af=af):
                self.assertEqual(infer_beach(row(beach_ad=ad, beach_ae=ae, beach_af=af)), expected)
                self.assertEqual(infer_beach_filters(ad, ae, af), expected)

    def test_other_filters_and_ldzaa_are_preserved(self):
        original = row(title='Тест', dist_up5='да', price_midrange='да', city_gagra='да',
                       room_pool='бассейн с подогревом', room_kitchen='да', stay_pets='да')
        before = original[:]
        filters = infer_all_filters(original)
        self.assertEqual(original, before)
        self.assertEqual(filters['city'], ['gagra'])
        self.assertEqual(filters['distance'], ['up-to-5'])
        self.assertEqual(filters['price'], ['midrange'])
        self.assertIn('pool', filters['room'])
        self.assertIn('heated-pool', filters['room'])
        self.assertIn('kitchen', filters['room'])
        self.assertEqual(filters['stay'], ['pets'])
        for flag in ('да', 'Лдзаа', 'true', '1'):
            with self.subTest(flag=flag):
                result = infer_all_filters(row(ldzaa_cottages=flag))
                self.assertEqual(result['city'], ['ldzaa'])
                self.assertEqual(result['stay'], ['cottages'])
        result = infer_all_filters(row(ldzaa_cottages='нет', city_pitsunda='да'))
        self.assertEqual(result['city'], ['pitsunda'])
        self.assertEqual(result['stay'], [])
        self.assertTrue(all(not values for values in infer_all_filters(row()).values()))


if __name__ == '__main__':
    unittest.main()
