"""Группировка Алахадзе без импорта таблицы или Telegram."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import catalog_snapshot
from derived_filters import apply_derived_filters


class AlakhadzyLocationTest(unittest.TestCase):
    def test_both_spellings_and_address_prefix(self):
        for address in ("Алахадзе", "АЛАХАДЗЫ", "Алахадзе, улица Абовяна, 25А",
                        "Алахадзы ул Шаумяна 20", "с. Алахадзе, Абовяна 25А",
                        "посёлок Алахадзы, Туманяна 1"):
            with self.subTest(address=address):
                actual = apply_derived_filters({"city": []}, {"location_text": address}, None)
                self.assertEqual(actual["city"], ["alakhadzy"])

    def test_explicit_city_is_not_replaced(self):
        for cities in (["gagra"], ["alakhadzy", "pitsunda"], "gagra"):
            with self.subTest(cities=cities):
                actual = apply_derived_filters({"city": cities}, {"city": "Алахадзе"}, None)
                self.assertEqual(actual["city"], cities)

    def test_no_city_from_nearby_places_or_marketing(self):
        cases = [
            {"title": "Отдых в Алахадзе", "location_text": ""},
            {"summary": "Рядом Алахадзе", "location_text": "Гагра, ул. Абовяна"},
            {"location_text": "В 10 км от Алахадзе"},
            {"location_text": "ул. Алахадзе, Сухум"},
            {"location_text": "Алахадзевская улица"},
            {"location_text": "Не Алахадзе"},
            {"city": "Гагра", "location_text": "Алахадзе, Абовяна 25А"},
            {"lat": 43.223441, "lon": 40.275597},
        ]
        for row in cases:
            with self.subTest(row=row):
                self.assertEqual(apply_derived_filters({"city": []}, row, None)["city"], [])

    def test_flora_regeneration_is_deterministic_without_mutation(self):
        snapshot = json.loads((ROOT / "data/catalog-snapshot.json").read_text())
        flora = copy.deepcopy(next(r for r in snapshot["listings"] if r["slug"] == "flora-dom-4763"))
        flora["details"]["filters"]["city"] = []  # старый снимок / повторный синк
        original = copy.deepcopy(flora)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "index.json"
            with patch.object(catalog_snapshot, "CATALOG_INDEX_PATH", path):
                catalog_snapshot.write_catalog_index([flora], generated_at="fixed")
                first = path.read_bytes()
                catalog_snapshot.write_catalog_index([flora], generated_at="fixed")
                self.assertEqual(first, path.read_bytes())
            result = json.loads(first)["listings"][0]
        self.assertEqual(result["details"]["filters"]["city"], ["alakhadzy"])
        self.assertEqual(result["location_text"], flora["location_text"])
        self.assertEqual(flora, original)

    def test_scope_and_all_other_facts_unchanged(self):
        rows = json.loads((ROOT / "data/catalog-snapshot.json").read_text())["listings"]
        next(r for r in rows if r["slug"] == "flora-dom-4763")["details"]["filters"]["city"] = []
        before = copy.deepcopy(rows)
        changed = []
        for row in rows:
            if not row.get("is_active", True):
                continue
            filters = copy.deepcopy((row.get("details") or {}).get("filters") or {})
            old = apply_derived_filters(filters, row, None)
            if old.get("city") != filters.get("city"):
                changed.append(row["slug"])
        self.assertEqual(changed, ["flora-dom-4763"])
        self.assertEqual(rows, before)

    def test_sheet_understands_both_spellings(self):
        from apply_all_filters_from_sheet import city_code_from_text
        for name in ("Алахадзе", "Алахадзы", "Алахадзе, улица Абовяна 25А"):
            with self.subTest(name=name):
                self.assertEqual(city_code_from_text(name), "alakhadzy")
        self.assertEqual(city_code_from_text("Лдзаа"), "ldzaa")
        for address, expected in (
            ("Алахадзевская улица, Сухум", "sukhum"),
            ("Гагра, ул. Алахадзе", "gagra"),
            ("В 10 км от Алахадзе", None),
            ("Рядом с Алахадзы", None),
        ):
            with self.subTest(address=address):
                self.assertEqual(city_code_from_text(address), expected)


if __name__ == "__main__":
    unittest.main()
