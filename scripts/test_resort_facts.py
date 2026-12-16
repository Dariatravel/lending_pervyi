"""Проверки без запуска генератора и записи в каталог."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

if __package__:
    from . import resort_facts as m
else:
    import resort_facts as m


def card(row):
    directory = "hotels" if row["source_kind"] == "hotel" else "kvartira"
    return SimpleNamespace(
        href=f'/{directory}/{row["slug"]}/', title=row["title"],
        filters={k: set(v) for k, v in row["details"]["filters"].items()},
    )


def sample(text="", title='"Пример" отель', active=True, **filters):
    row = dict(id=80000, slug="example-80000", title=title, is_active=active,
               source_kind="hotel", city="Лдзаа", distance_text="2 минуты пешком",
               details=dict(filters={"city": ["ldzaa"], **filters},
                            sections=[dict(lines=[text])]))
    with patch.object(m, "_catalog", return_value=({row["slug"]: row}, "2026-12-16")):
        return m.facts(card(row))


class Selection(unittest.TestCase):
    def test_visibility(self):
        with patch.object(m, "load_hidden_slugs", return_value={"example-80000"}):
            self.assertIsNone(sample())
        self.assertIsNone(sample(active=False))
        self.assertIsNotNone(sample())
        for title in ("Спецпредложение на межсезон", "Новый год в отеле", "Акция на май"):
            self.assertIsNone(sample(title=title))

    def test_new(self):
        tags = sample("Прямой выход с территории на пляж. Открытый бассейн с подогревом.",
                      distance=["beachfront"], room=["pool", "heated-pool"],
                      food=["half-board"])["tags"]
        self.assertTrue({"hotel", "shore", "direct", "pool", "open", "heated", "meal"} <= tags)
        self.assertNotIn("new", tags)
        self.assertEqual(sample("Кафе у соседей. Пицунда рядом.")["tags"], {"hotel", "walk5"})
        self.assertIn("kids", sample("Дети до 5 лет бесплатно.")["tags"])
        self.assertEqual(sample(city=["pitsunda"])["city"], "other")

    def test_conflicts(self):
        result = sample("Бассейна нет. Вторая линия. Пляж песчано-галечный. Без детей.",
                        room=["pool", "heated-pool", "five-plus"], food=["breakfast", "no-food"],
                        distance=["beachfront"], beach=["sand-ldzaa"])
        self.assertFalse({"shore", "direct", "pool", "heated", "meal", "sand", "kids",
                          "five_six"} & result["tags"])
        self.assertNotEqual(result["pool"], sample()["pool"])
        self.assertNotIn("pool", sample("Бассейн у соседнего отеля.", room=["pool"])["tags"])
        self.assertNotIn("sand", sample(beach=["sand-ldzaa", "pebble"])["tags"])
        self.assertNotIn("meal", sample("Кафе на территории.", food=["cafe"])["tags"])
        self.assertNotIn("direct", sample(distance=["beachfront"])["tags"])

    def test_types(self):
        for kind in ("Квартира", "Дом под ключ", "Апартаменты", "Гостевой дом"):
            self.assertNotIn("hotel", sample(title=f'"Пример" {kind}')["tags"])


class Catalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows, _ = m._catalog(m.SNAPSHOT_PATH.stat().st_mtime_ns)
        cls.rows = {r["id"]: r for r in rows.values()}

    def get(self, i):
        return m.facts(card(self.rows[i]))

    def test_city_prefix(self):
        for i in (793, 999):
            self.assertEqual(self.get(i)["city"], "ldzaa")
        self.assertIn("child_pool", self.get(793)["tags"])
        self.assertIn("sand", self.get(999)["tags"])
        self.assertNotIn("pool", self.get(999)["tags"])

    def test_mulberry(self):
        item = self.get(1038)
        self.assertTrue({"hotel", "pool", "shore", "direct", "cafe"} <= item["tags"])
        self.assertFalse({"sand", "heated", "meal"} & item["tags"])
        self.assertEqual(item["minutes"], 0)
        self.assertIn("морская", item["pool"].lower())
        self.assertIn("полосами", item["beach"])
        changed = card(self.rows[1038])
        changed.filters["room"].discard("pool")
        self.assertNotIn("pool", m.facts(changed)["tags"])

    def test_variants(self):
        a, b = self.get(1172), self.get(1175)
        self.assertEqual(a["id"], b["id"])
        self.assertNotEqual(a["variant_id"], b["variant_id"])
        self.assertNotEqual(a["pool"], b["pool"])
        self.assertEqual(self.get(1135)["id"], self.get(1228)["id"])
        self.assertNotEqual(self.get(1188)["id"], self.get(1002)["id"])
        self.assertEqual(m.second_wave_counts([a, b, None, a])[m.SECOND_WAVE["heated"]], 1)
        self.assertEqual(len(m.SECOND_WAVE), 17)

    def test_counterexamples(self):
        self.assertNotIn("heated", self.get(1191)["tags"])
        self.assertNotIn("direct", self.get(1029)["tags"])
        self.assertNotIn("shore", self.get(791)["tags"])
        self.assertIn("meal", self.get(791)["tags"])
        self.assertIn("sand", self.get(118)["tags"])
        for i in (1221, 1223, 1232, 1236):
            self.assertIsNone(self.get(i))


if __name__ == "__main__":
    unittest.main()
