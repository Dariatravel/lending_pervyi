import re
from typing import Any

SLUG = "royal-rivera-otel-s-basseynom-i-pitaniem-5296"
BUILDING = (
    ("1–31 мая и 20 сентября–19 октября", "Полупансион", (7500, 6000, 9000, 10000, 2000, 1600)),
    ("1–30 июня и 26 августа–19 сентября", "Полный пансион", (12500, 10000, 13500, 14000, 3000, 2400)),
    ("1 июля–25 августа", "Полный пансион", (15900, 12720, 16200, 16900, 3500, 2800)),
)
CABINS = (
    ("1–31 мая", "Полупансион", (6500, 2100, 1470)),
    ("1–30 июня", "Полный пансион", (10000, 2600, 2080)),
    ("1 июля–28 августа", "Полный пансион", (12500, 2900, 2320)),
    ("29 августа–19 сентября", "Полный пансион", (10000, 2600, 2080)),
    ("20 сентября–19 октября", "Полупансион", (6500, 2100, 1470)),
    ("21–31 октября", "Полупансион", (5500, 1600, 1120)),
)
BUILDING_LABELS = ("Стандарт на двоих", "Стандарт на одного", "Семейный на двоих",
                   "Люкс на двоих", "доп. место взрослому", "доп. место ребёнку 5–12 лет")
CABIN_LABELS = ("Домик на одного или двоих", "доп. место взрослому",
                "доп. место ребёнку 5–12 лет")
OVERVIEWS = ("Основной корпус · сезон 2027", "Домики · сезон 2027")


def site_rate(gross: int) -> int:
    """Брутто × 0,95, до ближайших 10 рублей; ровно 5 округляем вверх."""
    return ((gross * 95 + 500) // 1000) * 10


def season_rows() -> list[dict[str, str]]:
    rows = []
    for heading, periods, labels in zip(OVERVIEWS, (BUILDING, CABINS),
                                        (BUILDING_LABELS, CABIN_LABELS)):
        rows.append({"kind": "heading", "text": heading})
        for dates, meals, rates in periods:
            rows.append({"kind": "price", "text": f"{dates} · {meals}"})
            rows.extend({"kind": "price", "text": f"{site_rate(gross)}₽ {label}"}
                        for label, gross in zip(labels, rates))
        if periods is CABINS:
            rows.append({"kind": "note", "text": "На 20 октября и даты с 1 ноября тариф домиков уточняйте у менеджера."})
    return rows


def royal_prices(prices: Any) -> list:
    """Заменить только сезон 2027 у Royal, сохранив межсезонный блок и депозит."""
    current = list(prices or [])

    def line(row: Any) -> str:
        return str((row.get("text") or row.get("label") or "") if isinstance(row, dict) else row).strip()

    begin = next((i for i, row in enumerate(current)
                  if line(row) == OVERVIEWS[0] or re.match(r"^1\s*[–—-]\s*31\s+мая\b", line(row), re.I)), None)
    if begin is None:
        return current + season_rows()
    end = next((i for i in range(begin + 1, len(current))
                if re.match(r"^Возвратный депозит\b", line(current[i]), re.I)), len(current))
    return current[:begin] + season_rows() + current[end:]
