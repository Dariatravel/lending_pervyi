#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from listing_visibility import load_hidden_slugs  # noqa: E402
from media_urls import yandex_photo_url  # noqa: E402
PODBORKI_DIR = ROOT / "podborki"
META_PATH = ROOT / "podbori_txt" / "_collection_meta.json"
INDEX_PATH = ROOT / "index.html"
KVARTIRA_INDEX_PATH = ROOT / "kvartira" / "index.html"
SITEMAP_PATH = ROOT / "sitemap.xml"
REPORT_PATH = ROOT / "output" / "podborki_from_filters_report.txt"
ASSET_VERSION_PATH = ROOT / "data" / "asset-version.txt"
SNAPSHOT_PATH = ROOT / "data" / "catalog-snapshot.json"
CANONICAL_ORIGIN = "https://абхазберег.рф"
CDN_MEDIA_BASE = "https://media.xn--80aacbklan7f0b.xn--p1ai/media"
OG_FALLBACK_IMAGE = f"{CDN_MEDIA_BASE}/branding/og-banner.png"

CITY_LABELS = {
    "ldzaa": "ЛДЗАА",
    "pitsunda": "ПИЦУНДА",
    "gagra": "ГАГРА",
    "alakhadzy": "АЛАХАДЗЫ",
    "gudauta": "ГУДАУТА",
    "new-afon": "НОВЫЙ АФОН",
    "sukhum": "СУХУМ",
    "tsandripsh": "ЦАНДРИПШ",
}
CITY_ORDER = list(CITY_LABELS)

MANUAL_SELECTION_SLUGS: dict[str, list[str]] = {
    "gory-oteli-v-gorah": [
        "bungalo-glemping-3623",
        "grass-otel-kottedzhi-v-gorah-abhazii-s-basseynom-2928",
        "dyshi-glubzhe-domiki-v-gorah-3459",
        "radonovyy-istochnik-otel-v-gorah-3064",
        # Новогодний пост «Грасса» — отдельный объект, тоже в горах
        # (Рицинское ущелье; замечание Дарьи 10.10.2026).
        "novyy-god-v-gorah-v-grass-s-podogrevaemym-basseynom-5326",
    ],
}
MOUNTAIN_OTHER_SLUGS = set(MANUAL_SELECTION_SLUGS["gory-oteli-v-gorah"])
# Горные объекты на страницах подборок идут своей группой «В ГОРАХ», а не
# в безликих «Других локациях».
MOUNTAIN_REGION_KEY = "mountains"
MOUNTAIN_REGION_LABEL = "В ГОРАХ"

# Подборка «НОВЫЙ ГОД 2027». Новогодние посты канала приходят отдельными
# объектами с названием вида «НОВЫЙ ГОД В ГОСТЕВОМ КОМПЛЕКСЕ «ФАЗЕНДА»»,
# поэтому подборка наполняется автоматически по названию. Объект с другим
# названием (без слов ниже) добавляется вручную — слаг в NEW_YEAR_EXTRA_SLUGS.
NEW_YEAR_TITLE_MARKERS = ("НОВЫЙ ГОД", "НОВОГОДН", "НГ 2027")
NEW_YEAR_EXTRA_SLUGS: set[str] = set()

# Подборки, состав которых задаёт пост-список в Telegram («Межсезон» —
# t.me/abhazbooking/5348, «Новый год 2027» — t.me/abhazbooking/5346;
# просьба Дарьи 13.10.2026). Состав и города собирает
# tools/sync_telegram_collections.py в этот файл; если поста или файла нет,
# подборка собирается по своему обычному правилу.
TELEGRAM_COLLECTIONS_PATH = ROOT / "data" / "telegram-collections.json"

# Пока ссылка остаётся в посте Telegram, исключаем квартиру только из
# «Межсезона» и его темы «Квартиры», не из каталога.
OFFSEASON_EXCLUDED = {
    "mezhsezon": {"/kvartira/greys-kvartira-1564/"},
    "mezhsezon-5542": {"/kvartira/greys-kvartira-1564/"},
}

# Условные декабрьские цены берём из тех же строк карточки, которые видит
# гость. Если исходный тариф или его условия изменятся, старую подпись
# не показываем. Тарифы и общий минимум каталога здесь не меняются.
OFFSEASON_DECEMBER_OFFERS = {
    "villa-lyubov-vyhod-iz-otelya-srazu-na-plyazh-2716": (
        {"С НОЯБРЯ ПО АПРЕЛЬ, КРОМЕ НОВОГОДНИХ ПРАЗДНИКОВ",
         "При бронировании до 7 дней:", "3500₽ - номер Комфорт"},
        "от 3 500 ₽/сутки в декабре при брони до 7 дней, кроме новогодних дат",
    ),
    "belyy-dom-domiki-i-apartamenty-4081": (
        {"Домики двухкомнатные до 4 человек",
         "3000₽ - октябрь, ноябрь, декабрь до 25",
         "4000₽ - с 25 декабря по 15 января"},
        "от 3 000 ₽/сутки за домик до 4 гостей по 24 декабря",
    ),
}


@lru_cache(maxsize=1)
def offseason_price_rows() -> dict[str, set[str]]:
    payload = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    return {
        row["slug"]: {
            str(item.get("text", "") if isinstance(item, dict) else item).strip()
            for item in (row.get("details") or {}).get("prices", [])
        }
        for row in payload.get("listings", [])
        if row.get("slug") in OFFSEASON_DECEMBER_OFFERS and row.get("is_active", True)
    }


def offseason_members(collection_slug: str, hrefs: list[str], cards_by_href: dict[str, Card]) -> list[Card]:
    excluded = OFFSEASON_EXCLUDED.get(collection_slug, set())
    return [cards_by_href[href] for href in hrefs if href in cards_by_href and href not in excluded]


HOLIDAY_SLUGS = {
    2716: "villa-lyubov-vyhod-iz-otelya-srazu-na-plyazh-2716",
    2755: "villa-leona-otel-s-basseynom-pitaniem-i-sobstvennym-plyazhem-2755",
    4081: "belyy-dom-domiki-i-apartamenty-4081",
    4620: "plyazhnyy-kompleks-151-na-beregu-4620",
    5316: "novyy-god-v-ville-leona-s-trehrazovym-pitaniem-i-basseynom-5316",
    5393: "novyy-god-na-beregu-morya-v-plyazhnom-komplekse-151-5393",
}

# Проверенные блоки цен, без фото и описания. При смене прайса нужна новая сверка.
REVIEWED_PRICES = {
    2755: "c847eca0981cc13ce8789c8e2e23b6aaf153927d3bd7192fd56a5382fbf72fa1",
    4081: "7e0f98d7c38e2cb1c4e9556f5490b4cdff6a908b3e43f196ea9eb23cd45bc61f",
    4620: "6377a02711e2520092ac536c67e0f3b05b622cefeed556260526a0c9350aa87d",
    5316: "24e71899abd4c3e491414fe4624d7332f692c2da104be350b1baee451a2b4dd3",
    5393: "79bc6c540715fa0196ce13bd93bba0ccb0fe5ba94adb6ac388a46b009a099557",
}

UNKNOWN = "Стоимость на выбранную дату уточняется"


def reviewed_prices(number: int) -> bool:
    slug = HOLIDAY_SLUGS[number]
    try:
        if number in (5393, 5316):
            listings = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))["listings"]
            row, = [r for r in listings if r["slug"] == slug and r.get("is_active", True)]
            prices = row["details"]["prices"]
        else:
            path = ROOT / "data" / "hotel-public-layout" / f"{slug}.json"
            layout = json.loads(path.read_text(encoding="utf-8"))
            if layout["slug"] != slug:
                return False
            prices = layout["prices"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    digest = hashlib.sha256(json.dumps(prices, sort_keys=True).encode()).hexdigest()
    return digest == REVIEWED_PRICES[number]


def holiday_label(number: int, today: date) -> str:
    # Праздничные ставки из карточки ещё не подтверждены зимним прайсом.
    if number == 2716:
        return UNKNOWN
    if today > date(2027, 1, 15):
        if number == 4081 and reviewed_prices(number):
            return ("С 16 января · Домик до 4 гостей — 3 000 ₽. Апартаменты на 2-м этаже "
                    "до 2 гостей — 3 000 ₽, на 1-м этаже до 4 гостей — 5 000 ₽.")
        return UNKNOWN
    if number in (2755, 5316) and today < date(2026, 12, 30):
        return "25–29 декабря · Стоимость на эти даты уточняется."
    parent = {5316: 2755, 5393: 4620}.get(number)
    if not reviewed_prices(number) or (parent and not reviewed_prices(parent)):
        return UNKNOWN
    if number == 4081:
        return "25 декабря – 15 января · Домик до 4 гостей — 4 000 ₽. Стоимость апартаментов уточняется."
    if number in (4620, 5393):
        note = " Стоимость номера на двоих уточняется." if number == 4620 else ""
        return "25 декабря – 15 января · Домик до 4 гостей — 10 000 ₽." + note
    room = "Без питания — 3 000 ₽. " if number == 2755 else ""
    return ("30 декабря – 15 января · Эконом на двоих. " + room
            + "С трёхразовым питанием — 8 400 ₽. Банкет отдельно.")


def offseason_offer_html(collection_slug: str, slug: str, today: date | None = None) -> str:
    if collection_slug != "mezhsezon" and not collection_slug.startswith("mezhsezon-"):
        return ""
    today = today or datetime.now(timezone(timedelta(hours=3))).date()
    if date(2026, 12, 25) <= today <= date(2027, 1, 31):
        for number, target in HOLIDAY_SLUGS.items():
            if slug == target:
                if number in (2755, 4620) and today > date(2027, 1, 15):
                    return ""
                if number == 2716 and not date(2026, 12, 30) <= today <= date(2027, 1, 10):
                    return ""
                return f'<p class="catalog-card__price">{html.escape(holiday_label(number, today))}</p>'
    if (today.year, today.month) != (2026, 12):
        return ""
    offer = OFFSEASON_DECEMBER_OFFERS.get(slug)
    if not offer:
        return ""
    required, label = offer
    if not required <= offseason_price_rows().get(slug, set()):
        return ""
    return f'<p class="catalog-card__price">{html.escape(label)}</p>'


def load_telegram_collections() -> dict[str, list[tuple[str, list[str]]]]:
    try:
        payload = json.loads(TELEGRAM_COLLECTIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[tuple[str, list[str]]]] = {}
    for slug, entry in (payload or {}).items():
        groups = [
            (str(group.get("label") or ""), [str(h) for h in group.get("hrefs") or []])
            for group in (entry or {}).get("groups") or []
        ]
        groups = [(label, hrefs) for label, hrefs in groups if hrefs]
        if groups:
            out[str(slug)] = groups
    return out


@dataclass(frozen=True)
class Card:
    href: str
    title: str
    summary: str
    image: str
    alt: str
    filters: dict[str, set[str]]
    price_html: str = ""  # готовая строка «Цена от …» из карточки каталога


@dataclass(frozen=True)
class Selection:
    slug: str
    title: str
    predicate: Callable[[Card], bool]
    group_by_city: bool = True
    # Готовые группы (заголовок, карточки) — порядок и города из поста.
    groups: tuple[tuple[str, tuple[Card, ...]], ...] = ()


def asset_version() -> str:
    return ASSET_VERSION_PATH.read_text(encoding="utf-8").strip()


def page_path_from_url(value: str) -> str:
    match = re.search(r"https?://[^/]+(/[^?#]*)", value or "")
    return match.group(1) if match else (value or "")


def load_manual_selection_hrefs() -> dict[str, list[str]]:
    payload = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    active_by_slug = {
        str(row.get("slug") or ""): row
        for row in payload.get("listings") or []
        if row.get("is_active", True)
    }
    out: dict[str, list[str]] = {}
    for selection_slug, slugs in MANUAL_SELECTION_SLUGS.items():
        hrefs: list[str] = []
        for slug in slugs:
            row = active_by_slug.get(slug)
            if not row:
                raise RuntimeError(f"{selection_slug}: активный объект со slug {slug!r} не найден в catalog-snapshot.json")
            kind = str(row.get("source_kind") or "")
            expected_prefix = "/hotels/" if kind == "hotel" else "/kvartira/" if kind == "kvartira" else ""
            if not expected_prefix:
                raise RuntimeError(f"{selection_slug}: у {slug!r} неизвестный source_kind={kind!r}")
            expected_href = f"{expected_prefix}{slug}/"
            page_url = str(row.get("page_url") or "")
            actual_href = page_path_from_url(page_url)
            if actual_href != expected_href:
                raise RuntimeError(
                    f"{selection_slug}: page_url для {slug!r} = {actual_href!r}, ожидалось {expected_href!r}"
                )
            hrefs.append(expected_href)
        out[selection_slug] = hrefs
    return out


def strip_tags(value: str) -> str:
    return re.sub(r"<[^>]+>", "", value)


def parse_attrs(raw: str) -> dict[str, str]:
    return {m.group(1): html.unescape(m.group(2)) for m in re.finditer(r'([\w:-]+)="([^"]*)"', raw)}


def filter_values(attrs: dict[str, str], group: str) -> set[str]:
    raw = attrs.get(f"data-filter-{group}", "")
    return {part.strip() for part in raw.split("|") if part.strip()}


def normalize_image(src: str) -> str:
    src = html.unescape(src or "").strip()
    if not src:
        return ""
    converted = yandex_photo_url(src)
    if converted.startswith("http://") or converted.startswith("https://"):
        return converted
    if src.startswith("/"):
        return "../.." + src
    if src.startswith("../"):
        return src
    return "../../" + src.lstrip("./")


def normalize_index_image(src: str) -> str:
    src = html.unescape(src or "").strip()
    if not src:
        return ""
    converted = yandex_photo_url(src)
    if converted.startswith("http://") or converted.startswith("https://"):
        return converted
    if src.startswith("/"):
        return src
    if src.startswith("../"):
        return src.lstrip("../")
    return src.lstrip("./")


def parse_catalog_cards(path: Path, prefix: str) -> list[Card]:
    text = path.read_text(encoding="utf-8")
    cards: list[Card] = []
    rx = re.compile(r'<a\s+class="catalog-card"(?P<attrs>[^>]*)>(?P<body>.*?)</a>', re.I | re.S)
    for match in rx.finditer(text):
        attrs = parse_attrs(match.group("attrs"))
        href = attrs.get("href", "")
        if not href.startswith(prefix):
            continue
        body = match.group("body")
        h3m = re.search(r"<h3>(.*?)</h3>", body, re.I | re.S)
        # Блок фактов (📍/🏖/👥) переносим как есть, вместе с <br />;
        # <p class="catalog-card__price"> сюда не попадает.
        pm = re.search(r'<p(?:\s+class="catalog-card__facts")?>(.*?)</p>', body, re.I | re.S)
        im = re.search(r"<img\b([^>]*)>", body, re.I | re.S)
        img_attrs = parse_attrs(im.group(1)) if im else {}
        title = html.unescape(strip_tags(h3m.group(1))).strip() if h3m else ""
        # summary хранит готовый inner-HTML из нашей же карточки (уже экранирован)
        summary = pm.group(1).strip() if pm else ""
        price_m = re.search(r'<p class="catalog-card__price">.*?</p>', body, re.I | re.S)
        price_html = price_m.group(0) if price_m else ""
        image = normalize_image(img_attrs.get("src", ""))
        alt = img_attrs.get("alt", "").strip() or title
        cards.append(
            Card(
                href=href,
                title=title,
                summary=summary,
                image=image,
                alt=alt or title,
                price_html=price_html,
                filters={
                    group: filter_values(attrs, group)
                    for group in ("distance", "food", "price", "city", "beach", "room", "stay")
                },
            )
        )
    return cards


def href_slug(href: str) -> str:
    match = re.match(r"^/(?:hotels|kvartira)/([^/]+)/?", href.strip())
    return match.group(1) if match else ""


def load_cards() -> list[Card]:
    """Карточки подборок строим из catalog-snapshot.json (все активные
    объекты). Раньше читали index.html, но после облегчения главной там
    только первые 24 карточки — подборки деградировали. Вёрстку берём из
    rebuild_from_supabase, чтобы совпадала с каталогом (title/факты/цена)."""
    import rebuild_from_supabase as rb

    hidden = load_hidden_slugs()
    featured = {slug: index for index, slug in enumerate(rb.load_featured_order())}
    snap = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    rows = [row for row in (snap.get("listings") or []) if row.get("is_active", True)]
    # тот же порядок, что и в каталоге: featured первыми, остальные как были
    if featured:
        rows.sort(key=lambda row: featured.get(str(row.get("slug")), len(featured)))

    kvartira_excluded = {"general-1409"}
    facts_wrapper = re.compile(r"^<p[^>]*>|</p>\s*$")
    deduped: dict[str, Card] = {}
    for row in rows:
        kind = str(row.get("source_kind") or "")
        if kind not in ("hotel", "kvartira"):
            continue
        slug = str(row.get("slug") or "")
        if not slug or slug in hidden or slug in kvartira_excluded:
            continue
        base = "hotels" if kind == "hotel" else "kvartira"
        href = f"/{base}/{slug}/"
        title = rb.clean_card_title(row.get("title") or "").strip()
        fallback = row.get("summary") or row.get("excerpt") or ((row.get("details") or {}).get("excerpt") or "")
        facts_html = rb.render_card_facts_html(row, fallback).strip()
        summary = facts_wrapper.sub("", facts_html).strip()
        image = normalize_image(rb.image_src_for_html(rb.pick_cover_url(row)))
        price_html = rb.render_card_price_html(slug)
        filters_raw = (row.get("details") or {}).get("filters") or {}
        filters = {
            group: set(filters_raw.get(group) or [])
            for group in ("distance", "food", "price", "city", "beach", "room", "stay")
        }
        deduped[href] = Card(
            href=href,
            title=title,
            summary=summary,
            image=image,
            alt=title,
            price_html=price_html,
            filters=filters,
        )
    return list(deduped.values())


def has(group: str, *values: str) -> Callable[[Card], bool]:
    expected = set(values)
    return lambda card: bool(card.filters.get(group, set()) & expected)


def any_of(*predicates: Callable[[Card], bool]) -> Callable[[Card], bool]:
    return lambda card: any(predicate(card) for predicate in predicates)


def is_new_year_card(card: Card) -> bool:
    """Новогоднее предложение: пост «НОВЫЙ ГОД В ...» становится отдельным
    объектом каталога, поэтому подборка собирается по названию сама — новые
    посты попадают в неё без правки кода (просьба Дарьи 09.09.2026).
    Если пост назван иначе, слаг объекта дописывается в NEW_YEAR_EXTRA_SLUGS."""
    if href_slug(card.href) in NEW_YEAR_EXTRA_SLUGS:
        return True
    title = card.title.upper().replace("Ё", "Е")
    return any(marker in title for marker in NEW_YEAR_TITLE_MARKERS)


def selections() -> list[Selection]:
    return [
        Selection("novyy-god-2027", "НОВЫЙ ГОД 2027 - варианты размещения", is_new_year_card),
        # Состав — из поста «АБХАЗИЯ КРУГЛЫЙ ГОД»; без него подборка пустая.
        Selection("mezhsezon", "С ОСЕНИ ДО ВЕСНЫ ЖДУТ ВАС", lambda card: False),
        Selection("doma-pod-klyuch-vse-varianty", "ДОМА ПОД КЛЮЧ", has("stay", "turnkey-house")),
        Selection("gagra-vse-varianty", "ГАГРА - варианты размещения", has("city", "gagra"), False),
        Selection("gudauta-vse-varianty", "ГУДАУТА - варианты размещения", has("city", "gudauta"), False),
        Selection("novyy-afon-vse-varianty", "НОВЫЙ АФОН - варианты размещения", has("city", "new-afon"), False),
        Selection("pitsunda-vse-varianty", "ПИЦУНДА - варианты размещения", has("city", "pitsunda"), False),
        Selection("suhum-vse-varianty", "СУХУМ - варианты размещения", has("city", "sukhum"), False),
        Selection("alahadzy-vse-varianty", "АЛАХАДЗЫ - варианты размещения", has("city", "alakhadzy"), False),
        Selection("varianty-do-5-tr-ekonom", "Варианты размещения до 5 тыс.руб в сезон", has("price", "economy")),
        Selection("varianty-5-12-tr-srednyak", "Варианты размещения от 5 до 12 тыс.руб в сезон", has("price", "midrange")),
        Selection("balkony", "С БАЛКОНОМ - варианты размещения", has("room", "balcony")),
        Selection("veranda", "С ВЕРАНДОЙ - варианты размещения", has("room", "terrace")),
        Selection("televizor-v-nomere", "С ТЕЛЕВИЗОРОМ - варианты размещения", has("room", "tv")),
        Selection("dvuhkomnatnye-i-bolee", "ДВЕ-ТРИ КОМНАТЫ - варианты размещения", has("room", "two-room-plus")),
        Selection("sobaki-varianty", "С ЖИВОТНЫМИ - варианты размещения", has("stay", "pets")),
        Selection("svoya-kuhnya-v-nomere", "СВОЯ КУХНЯ - варианты размещения", has("room", "kitchen")),
        Selection("domiki-vse-varianty", "ДОМИКИ - варианты размещения", has("stay", "cottages")),
        Selection("kvartiry-vse-varianty", "ЧАСТНЫЕ КВАРТИРЫ", has("stay", "apartments")),
        # Кнопка «Квартиры и дома под ключ» в быстрых подборках главной
        # (просьба Дарьи 27.08.2026: квартиры терялись в общем каталоге).
        Selection(
            "kvartiry-i-doma-pod-klyuch",
            "Квартиры и дома под ключ",
            any_of(has("stay", "apartments"), has("stay", "turnkey-house")),
        ),
        Selection(
            "gory-oteli-v-gorah",
            "ГОРЫ - отели в горах",
            lambda card: href_slug(card.href) in MOUNTAIN_OTHER_SLUGS,
        ),
        Selection("ldzaa-vse-varianty", "ЛДЗАА - варианты размещения", has("city", "ldzaa"), False),
        Selection("sosnovyy-plyazh", "СОСНОВЫЙ БЕРЕГ - варианты размещения", has("beach", "pine-pebble-ldzaa-pitsunda")),
        Selection("vid-na-more-pryamoy-bokovoy", "ВИД НА МОРЕ (прямой или боковой)", has("room", "sea-view")),
        Selection("basseyn-vse-varianty", "С БАССЕЙНОМ - варианты размещения", has("room", "pool")),
        Selection("pitanie-v-otele-ili-svoe-kafe", "Отели с питанием / собственным кафе", has("food", "cafe", "breakfast", "half-board", "full-board")),
        Selection("bereg-morya-oteli-na-beregu", "ЖИТЬ НА БЕРЕГУ - отели, которые расположены на пляжной линии", any_of(has("distance", "beachfront"), has("room", "beachfront-room"))),
        Selection("peschanyy-plyazh-suhum", "ПЕСЧАНЫЕ ПЛЯЖИ в Сухуме (Мокко, Марнеро, Келасур)", has("beach", "sand-sukhum")),
        Selection("peschanyy-ldzaa", "ЛДЗАА - только песчаный пляж", has("beach", "sand-ldzaa")),
        Selection("varianty-dorozhe-12-tr-premium", "ПРЕМИУМ-варианты размещения в Абхазии", has("price", "premium")),
        Selection("pyatero-gostey-i-bolee", "ПЯТЬ И БОЛЕЕ ГОСТЕЙ - варианты размещения", has("room", "five-plus")),
    ]


def city_key(card: Card) -> str:
    if href_slug(card.href) in MOUNTAIN_OTHER_SLUGS:
        return MOUNTAIN_REGION_KEY
    for city in CITY_ORDER:
        if city in card.filters.get("city", set()):
            return city
    return "other"


def city_label(key: str) -> str:
    if key == "other":
        return "ДРУГИЕ ЛОКАЦИИ"
    if key == MOUNTAIN_REGION_KEY:
        return MOUNTAIN_REGION_LABEL
    return CITY_LABELS.get(key, "ДРУГИЕ ЛОКАЦИИ")


def accommodation_priority(card: Card) -> int:
    """Отели выше; квартиры и дома под ключ — ниже внутри того же города."""
    if card.href.startswith("/kvartira/"):
        return 2
    if "turnkey-house" in card.filters.get("stay", set()):
        return 1
    return 0


def card_sort_key(card: Card) -> tuple[int, int, str]:
    city_rank = CITY_ORDER.index(city_key(card)) if city_key(card) in CITY_ORDER else 99
    return (city_rank, accommodation_priority(card), card.title.lower())


def within_city_sort_key(card: Card) -> tuple[int, str]:
    """Порядок внутри одного города: отели → дома под ключ → квартиры, по алфавиту."""
    return (accommodation_priority(card), card.title.lower())


def cover_image_key(src: str) -> str:
    return normalize_index_image(src) or normalize_image(src) or src.strip()


def responsive_srcset(src: str) -> str:
    if not src.startswith(CDN_MEDIA_BASE):
        return ""
    if "/media/branding/" in src:
        return ""
    if not re.search(r"\.(?:jpe?g|png)$", src, flags=re.I):
        return ""
    stem = re.sub(r"\.(?:jpe?g|png)$", "", src, flags=re.I)
    return f"{stem}-480.webp 480w"


def pick_cover_card(selected: list[Card], used_images: set[str]) -> Card | None:
    """Обложка индекса подборок: первое фото объекта из подборки, ещё не занятое на странице."""
    if not selected:
        return None
    for card in selected:
        key = cover_image_key(card.image)
        if not key or key in used_images:
            continue
        used_images.add(key)
        return card
    for card in selected:
        if card.image:
            return card
    return selected[0]


def render_card(card: Card, rank: int, collection_slug: str = "", today: date | None = None) -> str:
    price_html = card.price_html
    today = today or datetime.now(timezone(timedelta(hours=3))).date()
    offer = offseason_offer_html(collection_slug, href_slug(card.href), today)
    if today < date(2026, 12, 25) and re.search(r"<strong>[\d ]+ ₽</strong>", price_html):
        offer = ""
    if offer:
        badge = re.search(r'<strong class="early-booking-label">[^<]+</strong>', price_html)
        price_html = offer.replace("</p>", "<br>" + badge.group() + "</p>") if badge else offer
    # Для новогодней подборки показываем тариф на праздники, а не минимум месяца.
    if collection_slug == "novyy-god-2027" and href_slug(card.href) == "gega-otel-s-basseynom-i-zavtrakami-5510":
        price_html = '<p class="catalog-card__price">Цена от <strong>6 000 ₽</strong>/сутки с 26 декабря по 10 января</p>'
    if card.image:
        srcset = responsive_srcset(card.image)
        srcset_attr = f' srcset="{html.escape(srcset)}" sizes="(max-width: 520px) 104px, (max-width: 1180px) 45vw, 320px"' if srcset else ""
        media_inner = f'<img src="{html.escape(card.image)}"{srcset_attr} alt="{html.escape(card.alt)}" loading="lazy" decoding="async" />'
    else:
        media_inner = '<div class="catalog-card__media-fallback" role="img" aria-hidden="true">Фото</div>'
    return (
        f'          <a class="catalog-card podborki-catalog-card" href="{html.escape(card.href)}">'
        f'<div class="catalog-card__media-wrap">'
        f'<span class="catalog-card__badge catalog-card__badge--rank" aria-label="Место в подборке — {rank}">{rank}</span>'
        f"{media_inner}</div><h3>{html.escape(card.title)}</h3>"
        f'<p class="catalog-card__facts">{card.summary or " "}</p>{price_html}</a>'
    )


def render_page(selection: Selection, cards: list[Card], meta: dict[str, dict[str, str]], version: str, today: date | None = None) -> str:
    today = today or datetime.now(timezone(timedelta(hours=3))).date()
    page_meta = meta.get(selection.slug, {})
    h1 = page_meta.get("h1") or selection.title
    page_title = page_meta.get("page_title") or f"{h1} — подборка | АБХАЗБЕРЕГ"
    description = page_meta.get("meta_description") or f"{h1}: подборка проверенных вариантов размещения в Абхазии."
    parts: list[str] = []
    rank = 0
    if selection.groups:
        for label, group_cards in selection.groups:
            parts.append(f'        <h2 class="podborki-region">{html.escape(label)}</h2>')
            parts.append('        <div class="catalog-grid podborki-catalog-grid">')
            for card in group_cards:
                rank += 1
                parts.append(render_card(card, rank, selection.slug, today))
            parts.append("        </div>")
    elif selection.group_by_city:
        grouped: dict[str, list[Card]] = {}
        for card in cards:
            grouped.setdefault(city_key(card), []).append(card)
        for key in [*CITY_ORDER, MOUNTAIN_REGION_KEY, "other"]:
            group_cards = sorted(grouped.get(key, []), key=within_city_sort_key)
            if not group_cards:
                continue
            parts.append(f'        <h2 class="podborki-region">{city_label(key)}</h2>')
            parts.append('        <div class="catalog-grid podborki-catalog-grid">')
            for card in group_cards:
                rank += 1
                parts.append(render_card(card, rank, selection.slug, today))
            parts.append("        </div>")
    else:
        parts.append('        <div class="catalog-grid podborki-catalog-grid">')
        for card in cards:
            rank += 1
            parts.append(render_card(card, rank, selection.slug, today))
        parts.append("        </div>")
    body_html = "\n".join(parts)
    # Картинка для превью в поиске и мессенджерах: фото первого объекта
    # подборки, а если карточек нет — брендовый баннер.
    og_image = next((card.image for card in cards if card.image), "") or OG_FALLBACK_IMAGE
    return f"""<!DOCTYPE html>
<html lang="ru" id="top">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(description)}" />
  <meta name="robots" content="index, follow" />
  <link rel="canonical" href="{CANONICAL_ORIGIN}/podborki/{selection.slug}/" />
  <meta property="og:type" content="website" />
  <meta property="og:title" content="{html.escape(h1)}" />
  <meta property="og:description" content="{html.escape(description)}" />
  <meta property="og:url" content="{CANONICAL_ORIGIN}/podborki/{selection.slug}/" />
  <meta property="og:image" content="{html.escape(og_image)}" />
  <link rel="preconnect" href="https://media.xn--80aacbklan7f0b.xn--p1ai" />
  <link rel="preconnect" href="https://media.xn--80aacbklan7f0b.xn--p1ai" crossorigin />
  <link rel="icon" type="image/png" href="{CDN_MEDIA_BASE}/branding/favicon-48.png" />
  <link rel="stylesheet" href="../../styles.min.css?v={version}" />
</head>
<body>
  <div class="grain" aria-hidden="true"></div>
  <main class="page-shell site-concept podborki-page">
    <div class="bg-blur bg-blur--mint" aria-hidden="true"></div>
    <div class="bg-blur bg-blur--sand" aria-hidden="true"></div>

    <header class="site-concept__topbar" role="banner">
      <a class="site-concept__brand" href="/">
        <img class="site-concept__brand-mark" src="{CDN_MEDIA_BASE}/branding/logo-emblem-160.png" width="80" height="80" alt="АБХАЗБЕРЕГ — на главную" decoding="async" />
        <span class="site-concept__brand-copy">
          <strong>АБХАЗБЕРЕГ - жилье напрямую</strong>
        </span>
      </a>
      <nav class="site-concept__topnav" aria-label="Основная навигация">
        <a href="/">Главная</a>
        <a href="/podborki/">Подборки</a>
        <a href="/blog/">Полезно узнать</a>
        <a href="/#contacts">Контакты</a>
      </nav>
    </header>

    <section class="site-concept__hero-card podborki-hero">
      <p class="site-concept__eyebrow"><a href="/podborki/">Подборки</a></p>
      <h1>{html.escape(h1)}</h1>
    </section>

    <section class="site-concept__section-block podborki-body" aria-label="Список объектов">
{body_html}
    </section>
  </main>
  <script src="../../scripts.min.js?v={version}" defer></script>
  <a class="back-to-top" href="#top" aria-label="Наверх"><span class="back-to-top__icon" aria-hidden="true">↑</span></a>
</body>
</html>
"""


PODBORKI_INDEX_VISUALS: dict[str, tuple[str, str]] = {
    "novyy-god-2027": ("new-year", "Новый год"),
    "mezhsezon": ("default", "межсезон"),
    "doma-pod-klyuch-vse-varianty": ("homes", "дом под ключ"),
    "gagra-vse-varianty": ("gagra", "Гагра"),
    "gudauta-vse-varianty": ("gudauta", "Гудаута"),
    "novyy-afon-vse-varianty": ("afon", "Новый Афон"),
    "pitsunda-vse-varianty": ("pitsunda", "Пицунда"),
    "suhum-vse-varianty": ("suhum", "Сухум"),
    "alahadzy-vse-varianty": ("alahadzy", "Алахадзы"),
    "varianty-do-5-tr-ekonom": ("economy", "цены до 5 тысяч"),
    "varianty-5-12-tr-srednyak": ("midrange", "цены от 5 до 12 тысяч"),
    "balkony": ("balcony", "отели с балконом"),
    "veranda": ("veranda", "отели с верандой"),
    "televizor-v-nomere": ("tv", "телевизор в номере"),
    "dvuhkomnatnye-i-bolee": ("rooms", "2-3 комнаты"),
    "sobaki-varianty": ("pets", "можно с животными"),
    "svoya-kuhnya-v-nomere": ("kitchen", "со своей кухней"),
    "domiki-vse-varianty": ("cottages", "домики"),
    "kvartiry-vse-varianty": ("apartments", "квартира"),
    "kvartiry-i-doma-pod-klyuch": ("apartments", "квартиры и дома"),
    "gory-oteli-v-gorah": ("mountains", "отели в горах"),
    "ldzaa-vse-varianty": ("ldzaa", "Лдзаа"),
    "sosnovyy-plyazh": ("pines", "сосновый берег"),
    "vid-na-more-pryamoy-bokovoy": ("sea-view", "вид на море"),
    "basseyn-vse-varianty": ("pool", "отели с бассейном"),
    "pitanie-v-otele-ili-svoe-kafe": ("cafe", "отели со своим кафе/питанием"),
    "bereg-morya-oteli-na-beregu": ("beachfront", "жильё у берега"),
    "peschanyy-plyazh-suhum": ("sand-sukhum", "песчаные пляжи Сухум"),
    "peschanyy-ldzaa": ("sand-ldzaa", "Лдзаа песчаный пляж"),
    "varianty-dorozhe-12-tr-premium": ("premium", "премиум отели"),
    "pyatero-gostey-i-bolee": ("guests", "5+ гостей"),
}

# Ручная обложка на индексе подборок (если авто-выбор неудачен)
PODBORKI_INDEX_COVER_OVERRIDES: dict[str, tuple[str, str]] = {
    # Новогодняя подборка — ёлка, Дед Мороз и бассейн «Бугенвиллеи». Кадр —
    # обрезка новогоднего баннера без надписей (podborki/covers/, выкладывается
    # с сайтом); Дарье не понравилась ёлка на балконе «Грасса» (14.10.2026).
    "novyy-god-2027": (
        "/podborki/covers/novyy-god-2027.jpg",
        "Новый год 2027 в Абхазии — ёлка, Дед Мороз и бассейн, «Бугенвиллея»",
    ),
    # «Вид на море» — кадр с балкона: столик, пляж и море внизу («Сан Амра»),
    # а не фасад домиков (просьба Дарьи 10.10.2026).
    "vid-na-more-pryamoy-bokovoy": (
        f"{CDN_MEDIA_BASE}/hotels/san-amra-lyuks-nomera-s-vidom-na-more-2631/photo-08.jpg",
        "Вид на море с балкона — «Сан Амра», люкс номера с видом на море",
    ),
    # Межсезон — деревянные домики «Терра Ривьеры» у моря на закате
    # (выбор Дарьи 14.10.2026).
    "mezhsezon": (
        f"{CDN_MEDIA_BASE}/hotels/terra-rivera-eko-kompleks-5166/photo-01.jpg",
        "С осени до весны в Абхазии — домики у моря на закате, «Терра Ривьера»",
    ),
    # Обложки «по смыслу» (просьба Дарьи 10.10.2026, кадры выбраны глазами):
    "sosnovyy-plyazh": (
        f"{CDN_MEDIA_BASE}/hotels/pshada-otel-s-pitaniem-u-sosnovogo-plyazha-2889/photo-01.jpg",
        "Сосновый берег — сосна на пляже у моря, «Пшада»",
    ),
    "peschanyy-ldzaa": (
        f"{CDN_MEDIA_BASE}/kvartira/akvamarin-dom-pod-klyuch-ldzaa-1313/photo-08.jpg",
        "Песчаный пляж Лдзаа — море и песок, «Аквамарин»",
    ),
    "bereg-morya-oteli-na-beregu": (
        f"{CDN_MEDIA_BASE}/hotels/villa-lyubov-vyhod-iz-otelya-srazu-na-plyazh-2716/photo-08.jpg",
        "Жить на берегу — двор «Виллы Любовь», выход сразу на пляж",
    ),
    "peschanyy-plyazh-suhum": (
        f"{CDN_MEDIA_BASE}/hotels/peschanyy-bereg-apartamenty-3700/photo-09.jpg",
        "Песчаный пляж в Сухуме — зонтики у моря, «Песчаный берег»",
    ),
    "svoya-kuhnya-v-nomere": (
        f"{CDN_MEDIA_BASE}/kvartira/mira-dom-suhum-1345/photo-02.jpg",
        "Своя кухня — дом «Мира», Сухум",
    ),
    "doma-pod-klyuch-vse-varianty": (
        f"{CDN_MEDIA_BASE}/hotels/vista-mare-pervyy-etazh-doma-pod-klyuch-s-basseynom-5336/photo-01.jpg",
        "Дом под ключ — «Виста Маре», бассейн на закате",
    ),
    # Вторая волна замен по скриншотам Дарьи 10.10.2026:
    "basseyn-vse-varianty": (
        f"{CDN_MEDIA_BASE}/hotels/mulberri-otel-na-plyazhe-s-basseynom-i-kafe-3074/photo-01.jpg",
        "С бассейном — бассейн у моря, «Мулберри»",
    ),
    "ldzaa-vse-varianty": (
        f"{CDN_MEDIA_BASE}/hotels/apra-gostevoy-dom-na-plyazhe-4348/photo-01.jpg",
        "Лдзаа — балкон над морем, «Апра»",
    ),
    "novyy-afon-vse-varianty": (
        f"{CDN_MEDIA_BASE}/hotels/nikopsiya-domiki-3015/photo-01.jpg",
        "Новый Афон — домики «Никопсия» в цветах",
    ),
    "varianty-5-12-tr-srednyak": (
        f"{CDN_MEDIA_BASE}/hotels/rivera-gostinitsa-vidovaya-2706/photo-01.jpg",
        "От 5 до 12 тыс. — балкон с видом на море, «Ривера»",
    ),
    "dvuhkomnatnye-i-bolee": (
        f"{CDN_MEDIA_BASE}/hotels/lazurit-novyy-otel-s-zavtrakami-2583/photo-02.jpg",
        "Две-три комнаты — гостиная номера, «Лазурит»",
    ),
    "pyatero-gostey-i-bolee": (
        f"{CDN_MEDIA_BASE}/hotels/grant-apartamenty-2801/photo-01.jpg",
        "Пять и более гостей — просторная гостиная, «Грант»",
    ),
    "veranda": (
        f"{CDN_MEDIA_BASE}/hotels/villa-lyubov-vyhod-iz-otelya-srazu-na-plyazh-2716/photo-01.jpg",
        "С верандой — веранда с видом на пляж, «Вилла Любовь»",
    ),
    "televizor-v-nomere": (
        f"{CDN_MEDIA_BASE}/hotels/kvarts-domiki-4449/photo-03.jpg",
        "С телевизором — номер с ТВ, «Кварц»",
    ),
    # Домики должны выглядеть домиками: фасады снаружи, а не кровати
    # (просьба Дарьи 27.08.2026).
    "domiki-vse-varianty": (
        f"{CDN_MEDIA_BASE}/cards/sanni-houm-domiki-s-basseynom-4731.jpg",
        '"САННИ ХОУМ" домики с бассейном',
    ),
    "gudauta-vse-varianty": (
        f"{CDN_MEDIA_BASE}/cards/full-haus-domiki-s-basseynom-4092.jpg",
        '"ФУЛЛ ХАУС" домики с бассейном',
    ),
    "gory-oteli-v-gorah": (
        f"{CDN_MEDIA_BASE}/cards/bungalo-glemping-3623.jpg",
        '"БУНГАЛО" глэмпинг',
    ),
}


def render_index_link(slug: str, title: str, cover_image: str = "", cover_alt: str = "") -> str:
    visual_slug = "mezhsezon" if re.fullmatch(r"mezhsezon-\d+", slug) else slug
    visual, label = PODBORKI_INDEX_VISUALS.get(visual_slug, ("default", "Абхазия"))
    if slug in PODBORKI_INDEX_VISUALS and visual_slug not in {"mezhsezon", "novyy-god-2027"}:
        label = f"ЛЕТО - {label}"
    photo_html = ""
    visual_mod = ""
    if cover_image:
        img_src = normalize_index_image(cover_image)
        if img_src:
            photo_html = (
                f'<img class="podborki-index__photo" src="{html.escape(img_src, quote=True)}" '
                f'alt="{html.escape(cover_alt or title)}" loading="lazy" decoding="async" />'
            )
            visual_mod = " podborki-index__visual--photo"
    return (
        f'        <li><a class="podborki-index__link podborki-index__link--{html.escape(visual)}" '
        f'href="/podborki/{html.escape(slug)}/">'
        f'<span class="podborki-index__visual{visual_mod}" aria-hidden="true">{photo_html}'
        f"<span>{html.escape(label)}</span></span>"
        f'<span class="podborki-index__title">{html.escape(title)}</span></a></li>'
    )


# Порядок подборок на странице /podborki/ — задан Дарьей 27.08.2026.
# Не перечисленные здесь идут после, по алфавиту названий.
PODBORKI_DISPLAY_ORDER = [
    # Сезонная подборка идёт первой, пока актуальна (просьба Дарьи 09.09.2026).
    "novyy-god-2027",
    # Межсезонная подборка — сразу за новогодней (13.10.2026).
    "mezhsezon",
    "mezhsezon-5509",
    "mezhsezon-5530",
    "mezhsezon-5541",
    "mezhsezon-5542",
    "mezhsezon-5543",
    "mezhsezon-5554",
    "mezhsezon-5555",
    "sosnovyy-plyazh",
    "peschanyy-ldzaa",
    "basseyn-vse-varianty",
    "varianty-dorozhe-12-tr-premium",
    "bereg-morya-oteli-na-beregu",
    "gory-oteli-v-gorah",
    "vid-na-more-pryamoy-bokovoy",
    "ldzaa-vse-varianty",
    "pitanie-v-otele-ili-svoe-kafe",
    "pitsunda-vse-varianty",
    "peschanyy-plyazh-suhum",
    "balkony",
    "gagra-vse-varianty",
    "novyy-afon-vse-varianty",
    "svoya-kuhnya-v-nomere",
    "suhum-vse-varianty",
]


def render_index(items: list[tuple[str, str, str, str]], version: str) -> str:
    order = {slug: index for index, slug in enumerate(PODBORKI_DISPLAY_ORDER)}
    ordered = sorted(
        items,
        key=lambda row: (order.get(row[0], len(order)), row[1].lower()),
    )
    links = "\n".join(
        render_index_link(slug, title, cover_image, cover_alt)
        for slug, title, cover_image, cover_alt in ordered
    )
    return f"""<!DOCTYPE html>
<html lang="ru" id="top">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Подборки жилья в Абхазии — АБХАЗБЕРЕГ</title>
  <meta name="description" content="Тематические подборки отелей, домов и квартир в Абхазии: море, бюджет, удобства, локации." />
  <link rel="canonical" href="{CANONICAL_ORIGIN}/podborki/" />
  <meta property="og:type" content="website" />
  <meta property="og:title" content="Подборки жилья в Абхазии" />
  <meta property="og:description" content="Тематические подборки отелей, домов и квартир в Абхазии: море, бюджет, удобства, локации." />
  <meta property="og:url" content="{CANONICAL_ORIGIN}/podborki/" />
  <meta property="og:image" content="{OG_FALLBACK_IMAGE}" />
  <link rel="preconnect" href="https://media.xn--80aacbklan7f0b.xn--p1ai" />
  <link rel="preconnect" href="https://media.xn--80aacbklan7f0b.xn--p1ai" crossorigin />
  <link rel="icon" type="image/png" href="{CDN_MEDIA_BASE}/branding/favicon-48.png" />
  <link rel="stylesheet" href="../styles.min.css?v={version}" />
</head>
<body>
  <div class="grain" aria-hidden="true"></div>
  <main class="page-shell site-concept podborki-page">
    <div class="bg-blur bg-blur--mint" aria-hidden="true"></div>
    <div class="bg-blur bg-blur--sand" aria-hidden="true"></div>
    <header class="site-concept__topbar" role="banner">
      <a class="site-concept__brand" href="/">
        <img class="site-concept__brand-mark" src="{CDN_MEDIA_BASE}/branding/logo-emblem-160.png" width="80" height="80" alt="АБХАЗБЕРЕГ — на главную" decoding="async" />
        <span class="site-concept__brand-copy"><strong>АБХАЗБЕРЕГ - жилье напрямую</strong></span>
      </a>
      <nav class="site-concept__topnav" aria-label="Основная навигация">
        <a href="/">Главная</a>
        <a href="/podborki/" aria-current="page">Подборки</a>
        <a href="/blog/">Полезно узнать</a>
        <a href="#contacts">Контакты</a>
      </nav>
    </header>
    <section class="site-concept__section-block podborki-index-panel">
      <div class="podborki-index-head">
        <h1>Подборки жилья</h1>
        <p>Собрали варианты по городам, бюджету, пляжам и удобствам, чтобы не листать весь каталог вручную.</p>
      </div>
      <ul class="podborki-index-list">
{links}
      </ul>
    </section>
    <section class="section site-concept__reviews" id="reviews">
      <article class="card review-shell">
        <div class="section-heading section-heading--compact">
          <p class="eyebrow">Отзывы гостей</p>
        </div>
        <div aria-label="Лента отзывов" class="reviews-scroller" data-random-reviews="" data-review-count="6"></div>
      </article>
    </section>

    <section class="section site-concept__contacts" id="contacts">
      <article class="cta-block contact-shell">
        <div class="contact-shell__intro">
          <p class="eyebrow">Контакты и бронирование</p>
          <p>
            Проверить наличие номеров и задать вопросы можно по номеру<br />
            <strong class="contact-phone">+7 940 900-33-40</strong><br />
            <span class="contact-messengers">(max, whatsapp, telegram - только сообщения, обычный звонок не пройдёт)</span>
          </p>
        </div>
        <div class="contact-channel-panel">
<div class="contact-channel-grid">
<a class="contact-channel-card" href="https://vk.cc/cQQnBn" rel="noopener noreferrer" target="_blank">
<span aria-hidden="true" class="contact-channel-card__icon contact-channel-card__icon--vk"></span>
<span class="contact-channel-card__copy"><strong>ВКонтакте</strong><small>Самый быстрый ответ</small></span>
<span aria-hidden="true" class="contact-channel-card__arrow">→</span>
</a>
<a class="contact-channel-card" href="https://max.ru/id741113115256_bot" rel="noopener noreferrer" target="_blank">
<span aria-hidden="true" class="contact-channel-card__icon contact-channel-card__icon--max"></span>
<span class="contact-channel-card__copy"><strong>MAX</strong><small>Только сообщения</small></span>
<span aria-hidden="true" class="contact-channel-card__arrow">→</span>
</a>
<a class="contact-channel-card" href="https://t.me/abhazbooking_online" rel="noopener noreferrer" target="_blank">
<span aria-hidden="true" class="contact-channel-card__icon contact-channel-card__icon--tg"></span>
<span class="contact-channel-card__copy"><strong>Telegram</strong><small>Только сообщения</small></span>
<span aria-hidden="true" class="contact-channel-card__arrow">→</span>
</a>
<a class="contact-channel-card" href="https://wa.me/79409003340" rel="noopener noreferrer" target="_blank">
<span aria-hidden="true" class="contact-channel-card__icon contact-channel-card__icon--whatsapp">
<svg aria-hidden="true" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M12.04 2a9.84 9.84 0 0 0-8.47 14.83L2 22l5.3-1.53A9.96 9.96 0 0 0 12.04 22C17.53 22 22 17.52 22 12S17.53 2 12.04 2Zm0 18.32a8.2 8.2 0 0 1-4.18-1.14l-.3-.18-3.15.91.93-3.07-.2-.32a8.16 8.16 0 0 1-1.26-4.38 8.18 8.18 0 1 1 8.16 8.18Zm4.5-6.12c-.25-.12-1.46-.72-1.69-.8-.23-.09-.4-.13-.56.12-.17.25-.65.8-.8.97-.14.16-.29.18-.53.06-.25-.13-1.04-.39-1.99-1.23a7.45 7.45 0 0 1-1.38-1.72c-.14-.25-.01-.38.11-.5.11-.1.25-.29.37-.43.12-.15.16-.25.25-.42.08-.16.04-.31-.02-.43-.07-.13-.56-1.36-.77-1.86-.2-.49-.41-.42-.56-.43h-.48c-.17 0-.44.06-.67.31-.23.25-.88.86-.88 2.1 0 1.23.9 2.43 1.02 2.6.13.16 1.77 2.7 4.28 3.78.6.26 1.07.41 1.43.53.6.19 1.15.16 1.58.1.48-.08 1.46-.6 1.67-1.18.2-.57.2-1.06.14-1.17-.06-.1-.23-.16-.48-.29Z"/></svg>
</span>
<span class="contact-channel-card__copy"><strong>WhatsApp</strong><small>Только сообщения</small></span>
<span aria-hidden="true" class="contact-channel-card__arrow">→</span>
</a>
</div>
</div>
</div>
      </article>
    </section>
  </main>
  <script src="../scripts.min.js?v={version}" defer></script>
  <a class="back-to-top" href="#top" aria-label="Наверх"><span class="back-to-top__icon" aria-hidden="true">↑</span></a>
</body>
</html>
"""


def update_sitemap(slugs, changes, excluded):
    ET.register_namespace("", "http://www.sitemaps.org/schemas/sitemap/0.9")
    tree = ET.parse(SITEMAP_PATH)
    root = tree.getroot()
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    existing = {loc.text for loc in root.findall("sm:url/sm:loc", ns) if loc.text}
    urls = [f"{CANONICAL_ORIGIN}/podborki/"] + [f"{CANONICAL_ORIGIN}/podborki/{slug}/" for slug in slugs]
    for url in urls:
        if url in existing:
            continue
        node = ET.SubElement(root, "{http://www.sitemaps.org/schemas/sitemap/0.9}url")
        loc = ET.SubElement(node, "{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
        loc.text = url
    namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    for node in root.findall(namespace + "url"):
        address = node.findtext(namespace + "loc", "")
        if address in excluded:
            root.remove(node)
            continue
        if address in changes:
            stamp = node.find(namespace + "lastmod")
            if stamp is None:
                stamp = ET.SubElement(node, namespace + "lastmod")
            stamp.text = datetime.now(timezone.utc).date().isoformat()
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True).decode()


def main() -> int:
    today = datetime.now(timezone(timedelta(hours=3))).date()
    offseason_price_rows.cache_clear()
    import resort_pages
    pending = {}
    version = asset_version()
    manual_selection_hrefs = load_manual_selection_hrefs()
    meta = json.loads(META_PATH.read_text(encoding="utf-8")) if META_PATH.is_file() else {}
    cards = load_cards()
    report = [
        "Подборки пересобраны по data-filter-* из каталога.",
        "Источник data-filter-* — Google Sheet СОЦСЕТИ через apply_all_filters_from_sheet.py.",
        "",
        f"Карточек в каталоге: {len(cards)}",
        "",
    ]
    index_items: list[tuple[str, str, str, str]] = []
    slugs: list[str] = []
    used_cover_images: set[str] = set()
    cards_by_href = {card.href: card for card in cards}
    telegram_collections = load_telegram_collections()
    theme_titles = {}
    for selection in selections():
        manual_hrefs = manual_selection_hrefs.get(selection.slug)
        post_groups = telegram_collections.get(selection.slug)
        if post_groups:
            groups: list[tuple[str, tuple[Card, ...]]] = []
            for label, hrefs in post_groups:
                found = tuple(offseason_members(selection.slug, hrefs, cards_by_href))
                lost = [h for h in hrefs if h not in cards_by_href]
                if lost:
                    # Объект из поста не в каталоге (снят/ещё не синхронизирован) —
                    # пропускаем, а не роняем сборку всех подборок.
                    report.append(f"! {selection.slug}: нет в каталоге: {', '.join(lost)}")
                if found:
                    groups.append((label, found))
            selected = [card for _, group_cards in groups for card in group_cards]
            page_selection = Selection(selection.slug, selection.title, selection.predicate, groups=tuple(groups))
        elif manual_hrefs:
            missing = [href for href in manual_hrefs if href not in cards_by_href]
            if missing:
                raise RuntimeError(f"{selection.slug}: карточки из ручного списка не найдены в index.html: {', '.join(missing)}")
            selected = [cards_by_href[href] for href in manual_hrefs]
            page_selection = Selection(selection.slug, selection.title, selection.predicate, group_by_city=False)
        else:
            selected = [card for card in cards if selection.predicate(card)]
            selected = sorted(selected, key=card_sort_key)
            page_selection = selection
        if selection.slug == "mezhsezon":
            selected = list({card.href: card for card in selected}.values())
            page_selection = Selection(selection.slug, selection.title, selection.predicate)
            themes = json.loads(TELEGRAM_COLLECTIONS_PATH.read_text())["mezhsezon"]["themes"]
            for theme in themes:
                if theme["id"] == "5346":
                    theme_titles["novyy-god-2027"] = theme["label"]
                    continue  # Новогодняя страница уже входит в общий каталог.
                slug = "mezhsezon-" + theme["id"]
                title = theme["label"]
                members = offseason_members(slug, theme["hrefs"], cards_by_href)
                target = PODBORKI_DIR / slug
                page = Selection(slug, title, selection.predicate, group_by_city=False)
                pending[target / "index.html"] = render_page(page, members, meta, version, today)
                cover = members[0] if members else None
                index_items.append((slug, title, cover.image if cover else "", title))
                slugs.append(slug)
        out_dir = PODBORKI_DIR / selection.slug
        pending[out_dir / "index.html"] = render_page(page_selection, selected, meta, version, today)
        title = meta.get(selection.slug, {}).get("h1") or selection.title
        cover_card = pick_cover_card(selected, used_cover_images)
        override = PODBORKI_INDEX_COVER_OVERRIDES.get(selection.slug)
        if override:
            cover_image, cover_alt = override
            key = cover_image_key(cover_image)
            if key:
                used_cover_images.add(key)
        else:
            cover_image = cover_card.image if cover_card else ""
            cover_alt = cover_card.alt if cover_card else title
        index_items.append((selection.slug, title, cover_image, cover_alt))
        slugs.append(selection.slug)
        report.append(f"- {selection.slug}: {len(selected)}")
    PODBORKI_DIR.mkdir(parents=True, exist_ok=True)
    index_items = [(slug, theme_titles.get(slug, title), cover, alt) for slug, title, cover, alt in index_items]
    pending[PODBORKI_DIR / "index.html"] = render_index(index_items, version)
    resort_pages.build(sys.modules[__name__], cards, pending, slugs, report)
    changes = {CANONICAL_ORIGIN + "/" + path.parent.relative_to(ROOT).as_posix() + "/"
               for path, content in pending.items()
               if not path.exists() or path.read_text(encoding="utf-8") != content}
    excluded = {CANONICAL_ORIGIN + "/" + path.parent.relative_to(ROOT).as_posix() + "/"
                for path, content in pending.items() if 'content="noindex, follow"' in content}
    pending[SITEMAP_PATH] = update_sitemap(slugs, changes, excluded)
    report.append(f"Изменено страниц: {len(changes)}")
    if "--dry-run" not in sys.argv:
        resort_pages.publish(pending)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
