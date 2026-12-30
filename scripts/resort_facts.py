"""Факты для подборок. Отсутствие метки не означает отказ в услуге."""
from __future__ import annotations

import json
import re
from functools import lru_cache

if __package__:
    from .listing_visibility import SNAPSHOT_PATH, load_hidden_slugs
else:
    from listing_visibility import SNAPSHOT_PATH, load_hidden_slugs

UNKNOWN = "Уточняется"
CHECKED = "2026-12-16"
SECOND_WAVE = {
    "walk5": "До 5 минут пешком", "pine": "Сосновый пляж",
    "fish": "Рыбзавод", "gorge": "Монашеское ущелье",
    "heated": "Подогреваемый бассейн", "open": "Открытый бассейн",
    "breakfast": "Завтраки", "own_cafe": "Собственное кафе",
    "view": "Вид на море", "four": "На четверых", "five_six": "На 5–6 человек",
    "two_rooms": "Двухкомнатные номера", "guest": "Гостевые дома",
    "cottages": "Домики и коттеджи", "apartments": "Апартаменты",
    "flat_sea": "Квартиры у моря", "new": "Новые отели",
}

# ID каталога, не номер поста (у Мулберри уже 5099 вместо 3074).
# Только проверенные связи. У отдельных вариантов остаются свои variant_id и URL.
PARENT = {1175: 1172, 1169: 1168, 1170: 1168, 1228: 1135}
TYPES = {
    1172: "Отель, первый корпус", 1175: "Отель, второй корпус",
    1002: "Отель, номера люкс", 1188: "Студия", 1200: "Отдельные номера",
    1008: "Отель", 1137: "Вилла с номерами и домиками",
    1135: "Пляжный комплекс", 1228: "Пляжный комплекс, сезон 2027",
    966: "Домики и апартаменты", 983: "Домики и номера",
    146: "Коттеджи и студия", 791: "Отель и домики",
    1080: "Гостевой комплекс", 1193: "Квартиры",
}
# Сверено по описаниям и тарифам карточек. Значения действуют только пока
# в источнике есть подтверждающие фразы. Фильтр heated-pool сам по себе ненадёжен.
POOLS = {
    1038: ("морской водой, детская зона", "Морская вода, детская зона", "child_pool"),
    1137: ("Бассейн подогреваемый с детской зоной", "С подогревом и детской зоной", "heated"),
    791: ("Открытый бассейн с пресной водой", "Открытый, пресная вода", "open"),
    103: ("каркасный бассейн (размером 4,5 × 2,5 м, с подогревом)", "Во дворе, каркасный, с подогревом", "heated"),
    121: ("Каркасный бассейн (4 метра)", "Каркасный, 4 м", ""),
    1054: ("Небольшой каркасный бассейн", "Небольшой каркасный", ""),
    1190: ("Небольшой каркасный бассейн", "Небольшой каркасный", ""),
    1172: ("на 5 этаже, расположен открытый подогреваемый бассейн", "На крыше, открытый, с подогревом", "open heated"),
    1175: ("Два подогреваемых бассейна для взрослых и детей", "Два с подогревом для взрослых и детей", "heated child_pool"),
    1191: ("Каркасный бассейн без подогрева", "Каркасный без подогрева", ""),
    983: ("каркасный бассейн для детишек", "Детский каркасный", "child_pool"),
    793: ("Детский бассейн.", "Детский", "child_pool"),
}
ROUTES = {
    1038: ("выход сразу на пляж", "С территории сразу на пляж"),
    1008: ("выход из двора сразу на пляж", "Из двора прямо на пляж"),
    788: ("Пляж начинается прямо от вашего номера", "От номера без перехода дороги"),
    1188: ("Пляж начинается прямо со ступенек", "По ступенькам на пляж"),
    1002: ("Пляж начинается прямо от отеля", "Пляж начинается у отеля"),
    1171: ("выход сразу к берегу моря", "Выход к берегу, территория без ограды"),
}
PATHS = {
    967: "Пешком через дорогу", 969: "Через сосновую рощу",
    1029: "Через соседние домики", 140: "По лестнице и несколько шагов",
    133: "До моря 50 м", 134: "До моря 50 м", 997: "Пляж напротив отеля",
    1054: "По прямой до галечного пляжа, дальше ещё 5–7 минут до соснового",
    1190: "До рыбзаводского пляжа 200 м", 118: "Прямая дорога, 800 м",
    1064: "Через сосновый заповедник", 1063: "Через сосновый заповедник",
    1023: "По туристической дороге к пляжу", 1200: "Пляж за оградой",
}
MEALS = {
    791: ("В проживание включены завтраки и ужины", "Полупансион, завтрак и ужин включены"),
    969: ("номер с завтраком", "Есть тарифы с завтраком и без питания"),
    983: ("с ноября по май (без завтраков)", "Завтраки по тарифу, с ноября по май без них"),
    1022: ("с включенными завтраками или полный пансион", "Завтрак или полный пансион по тарифу"),
    999: ("проживание с завтраками", "Есть тарифы с завтраком и без питания"),
    998: ("завтраки включены в стоимость", "Тариф с включённым завтраком"),
    1065: ("Возможно заказать комплексный завтрак", "Завтрак на заказ"),
    **{i: ("Завтрак ( с 8:30 до 11)", "Завтрак за доплату") for i in (1014, 1015, 1016)},
}
KIDS = {
    1141: "Дети до 3 лет размещение без доп места бесплатно",
    1137: "Дети до 5 лет без доп места - бесплатно",
    969: "Дети до 5 лет размещаются бесплатно без доп места и питания",
    983: "Дети до 5 лет бесплатно с завтраками без предоставления отдельного места",
    793: "Дети до 4 лет без предоставления места бесплатно",
    785: "Дети до 5 лет размещаются бесплатно без предоставления отдельного места",
    1070: "Дети до 5 лет без предоставления места бесплатно",
    1065: "Дети до 2 лет бесплатно, без питания",
    1057: "Дети до 6 лет без доп места - размещение бесплатно",
    1027: "Дети до 5 лет бесплатно", 999: "Дети до 5 лет бесплатно",
    1022: "Дети до 4 лет размещение бесплатно",
    1176: "Один ребенок до 4 лет размещается бесплатно без предоставления отдельного места",
}
# Не выводим вместимость из суммы мест разных номеров.
UNITS = {
    1038: ("люкс до 5 человек, комфорт до 4 человек без доп мест", "Комфорт до 4, люкс до 5 без допмест", "four five_six two_rooms"),
    1137: ("до 5 человек в домик и до 6 человек в номер", "С допместами до 5 в домике, до 6 в номере", "four five_six"),
    791: ("Семейные 2-комнатные домики, размещение до 5 человек", "Семейный домик до 5 гостей", "four five_six"),
    1172: ("Люксы - просторные двухкомнатные номера площадью 41 м². Размещение до 4 человек", "Люкс до 4 гостей", "four two_rooms"),
    1175: ("Просторный однокомнатный номер площадью 30 м². Размещение до 4 человек", "Номер до 4 гостей", "four"),
    1052: ("Семейные номера люкс двухкомнатные с возможностью размещения до 6 человек", "Семейный люкс до 6 гостей", "four five_six two_rooms"),
    999: ("Проживание в двухкомнатном номере, при наличии предоставляется номер с кухней. Размещение до 4 человек", "Двухкомнатный номер до 4 гостей", "four two_rooms"),
    1002: ("Размещение до 4 человек, изолированные комнаты", "Люкс до 4 гостей", "four two_rooms"),
    997: ("Четвертое место возможно (без доплат)", "Четвёртое место на раскладной кровати", "four"),
    1063: ("Два этажа, размещение до 6 человек", "Дом до 6 гостей", "four five_six"),
    1022: ("Номера с размещением от 2 до 4 человек", "Номера на 2–4 гостей", "four"),
    1008: ("Размещение до 6 человек", "До 6 гостей", "four five_six"),
    1176: ("доп место - кресло-кровать. Размещение до 4 человек", "До 4 с креслом-кроватью", "four"),
}


@lru_cache(maxsize=1)
def _catalog(stamp):
    data = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    return {r["slug"]: r for r in data["listings"]}, data["generated_at"][:10]


def _kind(title, stay):
    label = re.split('[»"]', title.strip('«"'), maxsplit=1)[-1].lower().strip()
    for pattern, kind in (
        (r"гостевой дом", "Гостевой дом"), (r"апартаменты", "Апартаменты"),
        (r"(?:мини-|бутик-|семейный )?отель|гостиница", "Отель"),
        (r"(?:\dк )?квартир", "Квартира"), (r"домики|коттедж|комплекс домиков", "Домики"),
        (r"дом\b", "Дом"), (r"студия", "Студия"), (r"вилла", "Вилла"),
    ):
        if re.match(pattern, label):
            return kind
    if "turnkey-house" in stay:
        return "Дом"
    return "Домики" if "cottages" in stay else "Жильё"


CITY_NAMES = {
    "ldzaa": "лдзаа", "gagra": "гагра", "new-afon": "новый афон",
    "gudauta": "гудаута", "pitsunda": "пицунда", "sukhum": "сухум",
    "alakhadzy": "алахадз[ые]", "tsandripsh": "цандрипш",
}


def _city(value, codes):
    location = re.sub(r"^(?:г|с)\.\s*", "", value.strip().casefold())
    for slug, pattern in CITY_NAMES.items():
        if re.match(pattern + r"\b", location):
            return slug if not codes or set(codes) == {slug} else "other"
    return "other"


def facts(card):
    slug = card.href.strip("/").split("/")[-1]
    if slug in load_hidden_slugs() or slug == "general-1409":
        return None
    rows, date = _catalog(SNAPSHOT_PATH.stat().st_mtime_ns)
    row = rows.get(slug)
    if not row or not row.get("is_active", True) or row.get("id") is None:
        return None
    if re.search(r"новый год|новогодн|\bнг 20\d\d|спецпредложение|рыбалка в абхазии|^акция\b",
                 card.title, re.I) or re.match(r"^\W*(?:акция|спецпредложение)\b", row["title"], re.I):
        return None
    i = row["id"]
    f = card.filters
    city = _city(row.get("city") or "", f.get("city"))
    kind = TYPES.get(i) or _kind(row["title"], f.get("stay", ()))
    tags = set()
    for prefix, tag in (("Отель", "hotel"), ("Гостевой дом", "guest"),
                        ("Квартир", "flat"), ("Апартаменты", "apartments")):
        if kind.startswith(prefix):
            tags.add(tag)
    if kind.startswith(("Домики", "Коттеджи")) or i in {1137, 791, 1135, 1228}:
        tags.add("cottages")
    if i == 966:
        tags.add("apartments")
    details = row["details"]
    text = "\n".join(line for section in details.get("sections", []) for line in section["lines"])
    text += "\n" + "\n".join(p.get("text", "") for p in details.get("prices", []))
    layout = SNAPSHOT_PATH.parent / "hotel-public-layout" / (slug + ".json")
    conditions = {}
    if layout.is_file():
        public = json.loads(layout.read_text(encoding="utf-8"))
        conditions = public.get("conditions") or {}
        if public.get("guest_description"):
            text = "\n".join(public.get(k) or "" for k in (
                "guest_description", "guest_highlights", "guest_nearby"))
            text += "\n" + json.dumps(public.get("prices"), ensure_ascii=False)
    distance = (row.get("distance_text") or "").strip(" ️") or UNKNOWN
    minutes = None
    times = re.findall(r"\b(\d+)\s*мин", distance)
    if len(times) == 1 and not re.search(r"\d\s*[-–]|авто|машин|езд[ыа]|транспорт|трансфер|не менее|более", distance):
        minutes = int(times[0])
    if i in (1054, 1190):
        minutes, distance = 4, "3–4 минуты пешком"
    if i in (1063, 1064):
        minutes = 1
    if i == 146:
        minutes, distance = 14, "14 минут пешком"
    if minutes is not None and minutes <= 5 and (
        ("up-to-5" in f.get("distance", ()) or "пешком" in distance)
        and "over-10" not in f.get("distance", ())
    ):
        tags.add("walk5")
    beach = UNKNOWN
    beaches = set(f.get("beach", ()))
    if i in (1054, 1190, 1057):
        beach = "Галька"
    elif i == 1038:
        beach = "Мелкая галька с песчаными полосами"
    elif i in (966, 1228) or "pitsunda-bay-mixed" in beaches:
        beach = "Песок и галька"
    elif "pine-pebble-ldzaa-pitsunda" in beaches:
        beach = "Галька, сосновый берег"
        tags.add("pine")
    elif beaches == {"pebble"}:
        beach = "Галька"
    elif (beaches in ({"sand-ldzaa"}, {"sand-sukhum"})
          and "sand-" + city in beaches
          and not re.search(r"\bгал[ье]|смешан|не песчан|полос[аы] песка", distance + " " + (row.get("beach_text") or "") + " " + text, re.I)):
        beach = "Песок"
        tags.add("sand")
    address = row.get("location_text") or ""
    if "Монашеское ущелье" in address:
        tags.add("gorge")
    if "районе Рыбзавода" in text:
        tags.add("fish")
    if "sea-view" in f.get("room", ()) and not re.search(r"без вида на море|вида на море нет", text, re.I):
        tags.add("view")
    if ("beachfront" in f.get("distance", ()) and i not in (1183, 1057)) or i in (997, 1228):
        tags.add("shore")
    if {"flat", "shore"} <= tags:
        tags.add("flat_sea")
    route = PATHS.get(i, UNKNOWN)
    if i not in ROUTES and "shore" in tags and re.search(
            r"(?:^|[.!?]\s+)(?:прямой выход с территории на пляж|выход из двора сразу на пляж)[.!]", text, re.I | re.M):
        route = "С территории прямо на пляж"
        tags.add("direct")
    if i in ROUTES and ROUTES[i][0] in text and "shore" in tags:
        route = ROUTES[i][1]
        tags.add("direct")

    if re.search(r"не (?:на )?первой линии|вторая (?:береговая )?линия|второй линии", text, re.I):
        tags.difference_update({"shore", "direct", "flat_sea"})
        route = UNKNOWN
    if re.search(r"через (?:проезжую часть|дорогу)|прямого выхода нет|нет прямого выхода", text, re.I):
        tags.discard("direct")
        if i in ROUTES or route == "С территории прямо на пляж":
            route = UNKNOWN

    pool = children = UNKNOWN
    room = f.get("room", ())
    if i in POOLS:
        evidence, label, extra = POOLS[i]
        if evidence in text and ("pool" in room or i in (793, 983)):
            pool = label
            tags.add("pool")
            tags.update(extra.split())
    elif "pool" in room and not re.search(
            r"бассейн.{0,22}(?:соседн|планируется|строится)|соседн.{0,25}бассейн|бассейн-купель", text, re.I):
        pool = "Есть, условия уточняются"
        tags.add("pool")
        if "heated-pool" in room and re.search(r"подогреваемый бассейн|бассейн с подогревом", text, re.I):
            tags.add("heated")
            pool = "С подогревом"
        if re.search(r"открытый (?:подогреваемый )?бассейн", text, re.I):
            tags.add("open")
            pool = "Открытый" + (", с подогревом" if "heated" in tags else "")
    if i == 1038 and "детской зоной глубиной 50 см" in text and "pool" in tags:
        pool = "Морская вода, глубина детской зоны 50 см"
    if i in KIDS and KIDS[i] in text:
        tags.add("kids")
        children = KIDS[i].replace(" - ", " – ")
    if i not in KIDS:
        match = re.search(r"^Дети до \d{1,2} лет (?:без доп места )?бесплатно\.?$", text, re.I | re.M)
        if match:
            tags.add("kids")
            children = match.group()
    if conditions.get("Дети"):
        children = conditions["Дети"]
        tags.discard("kids")
        if re.fullmatch(r"Дети до \d{1,2} лет (?:без доп места )?бесплатно\.?", children, re.I):
            tags.add("kids")
    capacity = row.get("capacity_text") or UNKNOWN
    if i == 1054:
        capacity = UNKNOWN
    if i not in UNITS and ({"flat", "apartments", "cottages", "hotel"} & tags or kind == "Дом"):
        unit = re.fullmatch(r"(Дом|Квартира|Номер|Апартаменты|Домик) до ([4-6]) (?:человек|гостей)\.?", capacity, re.I)
        if unit:
            tags.add("four")
            if int(unit[2]) >= 5:
                tags.add("five_six")
    if i in UNITS and UNITS[i][0] in text:
        capacity = UNITS[i][1]
        tags.update(UNITS[i][2].split())

    food = []
    codes = set(f.get("food", ()))
    if i in MEALS and MEALS[i][0] in text and codes and "no-food" not in codes:
        food.append(MEALS[i][1])
        tags.update(("meal", "breakfast"))
    elif "no-food" in codes:
        food.append("Без питания")
    elif i not in MEALS:
        for code, label in (("full-board", "Полный пансион"), ("half-board", "Полупансион"),
                            ("breakfast", "Завтрак")):
            if code in codes:
                tags.add("meal")
                food.append(label + " по тарифу")
                if code == "breakfast":
                    tags.add("breakfast")
    if i in {1038, 1064, 1063, 1023, 1022, 1016, 1015, 1014, 999} and "cafe" in codes:
        tags.update(("cafe", "own_cafe"))
        food.append("Своё кафе" + (" с мая по октябрь" if i in (1063, 1064) else ""))
    elif i in (1107, 998, 1052) or ("cafe" in codes and re.search(
            r"^(?:собственное кафе|кафе на территории|на территории есть кафе)\b", text, re.I | re.M)):
        food.append("Кафе в здании" if i == 1052 else "Кафе")
        tags.add("cafe")
    elif i in (1141, 1175):
        food.append("Столовая на территории")
    elif i == 1172:
        food.append("Столовая во втором корпусе, 3 минуты пешком")
    if "cafe" in tags and re.search(r"^собственное кафе\b", text, re.I | re.M):
        tags.add("own_cafe")
    if conditions.get("Питание"):
        if i == 1038 and "Кафе-столовая" in conditions["Питание"] and "cafe" in tags:
            food = ["Своё кафе-столовая, завтраки за доплату"]
            tags.add("breakfast")
        elif i == 1135 and "Гастробар" in conditions["Питание"]:
            food = ["Гастробар на территории"]
        elif i not in (1172, 1175):
            food = [conditions["Питание"]]
            tags.difference_update({"meal", "cafe", "own_cafe", "breakfast"})
            # Наличие кафе не подтверждает его принадлежность отелю или включённое питание.
            if "cafe" in codes and conditions["Питание"].strip().casefold() == "кафе на территории":
                tags.add("cafe")
    if "kitchen" in room and "meal" not in tags and i != 1038:
        food.append("Кухня в отдельных вариантах")
    if re.search(r"питание не (?:предоставляется|предусмотрено)|нет питания|кафе (?:закрыто|не работает)|кафе нет", text, re.I):
        food = []
        tags.difference_update({"meal", "cafe", "own_cafe", "breakfast"})
    if "meal" in tags and re.search(r"^без питания[.!]?$|завтрак(?:и)? не (?:предусмотрен|предоставля)", text, re.I | re.M) and i not in MEALS:
        food = []
        tags.difference_update({"meal", "breakfast", "cafe", "own_cafe"})
    if "heated" in tags and re.search(r"без подогрева|не подогревается|подогрева нет", text, re.I):
        tags.discard("heated")
        pool = "Есть, подогрев уточняется"
    if re.search(r"бассейн (?:не работает|закрыт|недоступен)|без бассейна|бассейна нет|нет бассейна", text, re.I):
        pool = "Недоступен"
        tags.difference_update({"pool", "heated", "open", "child_pool"})
    if "no-small-kids" in f.get("stay", ()):
        tags.discard("kids")
        children = "Есть ограничения по возрасту"
    if re.search(r"детей не принима|с детьми не принима|без детей|только для взрослых", text, re.I):
        children = "Без детей"
        tags.discard("kids")
    # Дата сборки и проверка редактором имеют разный смысл.
    return dict(id=str(PARENT.get(i, i)), variant_id=str(i), city=city, type=kind,
                beach=beach, distance=distance, minutes=minutes, food=". ".join(food) or UNKNOWN,
                pool=pool, children=children, capacity=capacity, route=route, tags=tags,
                source=card.href, date=date,
                checked_on=CHECKED if i in POOLS or i in MEALS or i in KIDS or i in ROUTES else None, address=address)


def second_wave_counts(records):
    """На входе результаты facts по выбранному курорту, включая исключения."""
    groups = {tag: set() for tag in SECOND_WAVE}
    for record in records:
        if record:
            for tag in record["tags"] & groups.keys():
                groups[tag].add(record["id"])
    return {SECOND_WAVE[tag]: len(ids) for tag, ids in groups.items()}
