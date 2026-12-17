"""Публичные цены карточек. Неизвестные условия исключают расчёт всего блока."""
from __future__ import annotations

import re
import json
import sys
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_min_prices import extract_price

MONTHS = "январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь".split()
YEAR = re.compile(r"\((?:(?:раннее )?бронирование )?(20\d\d)\)")
PRICE = re.compile(r"(\d{1,3}(?: \d{3})|\d+) *₽(?:/сутки)? *[-–\u2014] *(.+)")
ROOMS = {"двухместный": 2, "трехместный": 3, "четырехместный": 4}
DAY = timedelta(days=1)


def _period(year, part):
    match = re.fullmatch(r"([а-я]+)(?: (до|с) (\d{1,2})(?:го)?)?", part.strip())
    if not match:
        raise ValueError
    name, side, number = match.groups()
    month = MONTHS.index(name) + 1
    last = monthrange(year, month)[1]
    first = int(number) if side == "с" else 1
    end = int(number) if side == "до" else last
    return date(year, month, first), date(year, month, end) + DAY


def _block(year, lines, slug, today):
    room = None
    minimum, free = 1, {}
    rates = []
    for line in lines:
        category = re.fullmatch(r"(двухместный|трехместный|четырехместный)(?: номер(?: \((\d)-местное размещение\))?)?", line)
        capacity = re.fullmatch(r"\(за (домик, )?размещение до (\d+) человек\)", line)
        stay = re.fullmatch(r"(?:брони|бронирование) от ([1-9]\d*) (?:дней|ночей)\.?", line)
        child = re.fullmatch(r"дети до (\d+) лет без предоставления места бесплатно\.", line)
        price = PRICE.fullmatch(line)
        if category:
            low = high = ROOMS[category[1]]
            if category[2] and int(category[2]) != high:
                raise ValueError
            unit, room = "номер", line
        elif line == "четырехместный номер," and "домик (за трехместное размещение)" in lines:
            low = high = 4
            unit, room = "номер", "четырехместный номер"
        elif line == "домик (за трехместное размещение)" and room == "четырехместный номер":
            unit, room = "дом", "домик"
            low = high = 3
            # Общий прайс для двух категорий, см. обработку ниже.
        elif capacity:
            low, high = 1, int(capacity[2])
            if capacity[1] or "kottedzhi" in slug or "domiki" in slug:
                unit = "дом"
            elif "otel" in slug:
                unit = "номер"
            else:
                raise ValueError
            room = unit + " до " + str(high)
        elif stay:
            minimum = max(minimum, int(stay[1]))
        elif child:
            if not room or room in free or not 1 <= int(child[1]) <= 18:
                raise ValueError
            free[room] = int(child[1])
        elif line in ("дополнительное место - 1 500 ₽.", "доп. место возможно - 500₽/сутки",
                      "завтраки можно заказать на месте - 500 ₽ с человека. а также ужин по меню."):
            continue  # Только основные места, без дополнительных услуг.
        elif price and room:
            amount = extract_price(line)
            if not amount or amount != int(price[1].replace(" ", "")):
                raise ValueError
            for part in price[2].split(","):
                start, end = _period(year, part)
                if end > today:
                    rates.append(dict(start=max(start, today).isoformat(), end=end.isoformat(),
                                      amount=amount, room=room, unit=unit,
                                      min_guests=low, max_guests=high))
        else:
            raise ValueError
    rates.extend([dict(r, room="четырехместный номер", unit="номер", min_guests=4, max_guests=4)
                  for r in rates if r["room"] == "домик"])
    return [dict(r, min_nights=minimum, free_under=free.get(r["room"], 0)) for r in rates]


def layout_rates(layout, today):
    groups = layout["prices"]["groups"]
    header = groups[0]
    year = re.fullmatch(r"ЦЕНЫ (20\d\d):", header["title"].strip())
    caps = re.fullmatch(r"\(стоимость указана за номер: люкс до (\d+) человек, комфорт до (\d+) человек без доп мест\)", header["note"].lower())
    minimum = layout["conditions"]["Минимум ночей"]
    if not year or not caps or type(minimum) != int or not 1 <= minimum <= 366:
        return []
    periods = {"апрель":(401,501), "май":(501,601), "июнь":(601,701),
               "июнь (до 15 числа)":(601,615), "июнь с 15":(615,701),
               "с 15 июня / июль / август / сентябрь":(615,1001),
               "июль / август / сентябрь":(701,1001)}
    def day(code):
        return date(int(year[1]),code//100,code%100)
    rates = []
    for group in groups[1:]:
        room = group["title"].strip()
        kind = room.split()[0].lower()
        capacity = int(caps[{"люкс":1,"комфорт":2}[kind]])
        if group["mode"] == "text":
            rows = []
            for line in group["freeText"].splitlines():
                match = PRICE.fullmatch(line.strip())
                if not match:
                    return []
                rows.append(dict(amount=match[1],period=match[2]))
        elif group["mode"] == "rows":
            rows = group["rows"]
        else:
            return []
        for row in rows:
            if row.get("note") or row.get("extra"):
                return []
            if row["period"] == "апрель, май (кроме праздничных дней)":
                continue
            start,end = map(day, periods[row["period"]])
            amount = int(row["amount"].replace(" ",""))
            if amount <= 0:
                return []
            if end > today:
                rates.append(dict(room=room,unit="номер",min_guests=1,max_guests=capacity,
                                  free_under=0,min_nights=minimum,amount=amount,
                                  start=max(today,start).isoformat(),end=end.isoformat()))
    return rates


def public_rates(listing, today):
    if listing.get("is_active") is False:
        return []
    slug = listing.get("slug","")
    lines = listing.get("_published")
    if lines is not None:
        if not lines:
            return []
        from resort_public import structured
        if slug.startswith(("regina-otel-vtoroy-korpus-", "regina-pervyy-korpus-",
                            "heppi-lend-domiki-", "sizon-gostevoy-", "klassika-kvartira-", "sanset-kvartira-")):
            return structured(lines, listing["_minimum"], today, slug)
    layout = Path(__file__).resolve().parents[1]/"data"/"hotel-public-layout"/(slug+".json")
    if slug == "mulberri-otel-na-plyazhe-s-basseynom-i-kafe-3074":
        if not layout.is_file():
            return []
        try:
            return layout_rates(json.loads(layout.read_text()), today)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            return []
    details = listing.get("details") or {}
    context = str([details.get("lead"), details.get("sections")]).lower()
    if listing.get("is_active") is False or re.search(
            r"обязательн|сбор\b|минимальн|от \d+ (?:ноч|сут|дн)|с питанием|включен[ыа]? завтрак", context):
        return []
    blocks = {}
    year = None
    for row in (lines if lines is not None else details.get("prices") or []):
        raw = row.get("text") if isinstance(row, dict) else row
        if not isinstance(raw, str):
            return []
        line = " ".join(raw.lower().replace("ё", "е").split())
        marker = YEAR.fullmatch(line)
        if marker:
            year = int(marker[1])
            blocks.setdefault(year, [])
        elif year:
            blocks[year].append(line)
        elif line:
            return []
    rates = []
    for year, lines in blocks.items():
        if year >= today.year:
            try:
                rates.extend(_block(year, lines, listing.get("slug", ""), today))
            except ValueError:
                continue
    # Убираем спорные дни до передачи на фронт, сохраняя остальную часть сезона.
    clean = []
    for room in sorted({r["room"] for r in rates}):
        rows = [r for r in rates if r["room"] == room]
        bounds = sorted({r[k] for r in rows for k in ("start", "end")})
        for left, right in zip(bounds, bounds[1:]):
            active = [r for r in rows if r["start"] <= left < r["end"]]
            if len(active) == 1:
                clean.append(dict(active[0], start=left, end=right))
    return clean


def price_for(listing, check_in=None, check_out=None, adults=2, child_ages=(), month=None, *, today=None):
    """Без дат – ближайший доступный месяц. С датами – итог за один номер."""
    today = today or datetime.now(timezone(timedelta(hours=3))).date()
    rates = public_rates(listing, today)
    result = dict(text="Стоимость уточняется", amount=None, availability="Наличие уточняется", rates=rates)
    if (type(adults) is not int or adults < 1 or not isinstance(child_ages, (list, tuple))
            or any(type(a) is not int or not 0 <= a < 18 for a in child_ages)):
        return result
    dated = check_in is not None or check_out is not None
    try:
        if dated:
            start, end = date.fromisoformat(check_in), date.fromisoformat(check_out)
            if start < today or end <= start or (end-start).days > 366:
                return result
        elif month is not None:
            start = date.fromisoformat(month + "-01")
            end = start + DAY * monthrange(start.year, start.month)[1]
    except (ValueError, TypeError, OverflowError):
        return result

    rooms = {}
    for rate in rates:
        if not rate["min_guests"] <= adults <= rate["max_guests"]:
            continue
        if child_ages and (len(child_ages) > 1 or max(child_ages) >= rate["free_under"]):
            continue
        nights = rooms.setdefault(rate["room"], {})
        day = date.fromisoformat(rate["start"])
        until = date.fromisoformat(rate["end"])
        while day < until:
            nights[day] = rate
            day += DAY

    choices = []
    for nights in rooms.values():
        for day, rate in nights.items():
            if not rate:
                continue
            if dated:
                if day != start:
                    continue
                count = (end-start).days
                stay = [nights.get(day + DAY*i) for i in range(count)]
                if any(not r or r["min_nights"] > count for r in stay):
                    continue
                amount = sum(r["amount"] for r in stay)
            else:
                if month is not None and not start <= day < end:
                    continue
                count = rate["min_nights"]
                if count > 366 or any(not nights.get(day + DAY*i) or
                                      nights[day + DAY*i]["min_nights"] > count for i in range(count)):
                    continue
                amount = rate["amount"]
            choices.append((day.strftime("%Y-%m"), amount, rate["room"], rate))
    if not choices:
        return result
    period, amount, room, rate = min(choices, key=lambda x: x[:3])
    money = f"{amount:,}".replace(",", " ") + " ₽"
    unit = rate["unit"]
    guests = f"гостей – {adults + len(child_ages)}"
    if child_ages:
        guests += ", ребёнок без места"
    if dated:
        text = f"{money} за {unit} за весь срок, {guests}"
    else:
        label = MONTHS[int(period[-2:])-1] + " " + period[:4]
        text = f"от {money} за {unit} в сутки, {guests}, {label}"
        if rate["min_nights"] > 1:
            text += f", минимум ночей – {rate['min_nights']}"
    return dict(result, amount=amount, text=text, room=room, unit=unit, month=period)
