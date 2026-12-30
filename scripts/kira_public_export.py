"""Собрать гостевые разделы отелей из опубликованных карточек CRM."""
import argparse
import json
import re
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from uuid import UUID

from bs4 import BeautifulSoup
if __package__:
    from .public_guest_layout import PUBLIC_CONDITIONS, media_group
else:
    from public_guest_layout import PUBLIC_CONDITIONS, media_group

ROOT = Path(__file__).resolve().parents[1]
HOTEL = "73976495-c594-4497-b1e8-a84aac611e69"
SLUG = "kira-gostevoy-kompleks-2725"
SNAPSHOT = ROOT / "data" / "hotel-public-layout" / (SLUG + ".json")
PAGE = ROOT / "hotels" / SLUG / "index.html"
API = "https://abhazbereg.online/api/public/kira-layout?version=2"
SAMSHIT_HOTEL = "7c74d505-ef99-438e-92e8-1d5f99d0a771"
SAMSHIT_SLUG = "samshit-domiki-i-nomera-u-zapovednika-2677"
SAMSHIT_API = "https://abhazbereg.online/api/public/samshit-layout"


PROJECTS = {
    "kira": (SLUG, HOTEL, API),
    "samshit": (SAMSHIT_SLUG, SAMSHIT_HOTEL, SAMSHIT_API),
    "sunny-home": ("sanni-houm-domiki-s-basseynom-4731", "565686d4-baa4-439a-807d-42667a97e0be",
                   "https://abhazbereg.online/api/public/sunny-home-layout"),
    "mulberry": ("mulberri-otel-na-plyazhe-s-basseynom-i-kafe-3074", "a46f6ae2-266b-43af-a3c9-2d6bc7f15afd",
                 "https://abhazbereg.online/api/public/mulberry-layout"),
    "beach-151": ("plyazhnyy-kompleks-151-na-beregu-4620", "5998f978-971a-4e65-9d32-b471bba73142",
                  "https://abhazbereg.online/api/public/beach-151-layout"),
    "villa-lyubov": ("villa-lyubov-vyhod-iz-otelya-srazu-na-plyazh-2716", "c247c77f-990e-4248-aeea-752bea7da316",
                   "https://abhazbereg.online/api/public/villa-lyubov-layout"),
    "belaya-dacha": ("belaya-dacha-otel-s-pitaniem-4630", "d62178fc-0966-4bc6-982a-92c513e09d90",
                   "https://abhazbereg.online/api/public/belaya-dacha-layout"),
    "regina-first": ("regina-pervyy-korpus-otel-s-zavtrakami-4957", "7f5b54d3-2832-4efa-8709-99262dc36868",
                  "https://abhazbereg.online/api/public/regina-first-layout"),
    "regina-second": ("regina-otel-vtoroy-korpus-4987", "40141aeb-014c-4e9c-9642-2b8874c1e90a",
                  "https://abhazbereg.online/api/public/regina-second-layout"),
    "arash": ("arash-domiki-u-sosnovogo-plyazha-4857", "e116d998-af69-4ad1-b552-03c3ccf14112",
                  "https://abhazbereg.online/api/public/arash-layout"),
    "heppi-lend": ("heppi-lend-domiki-dvuhetazhnye-3313", "808e3ce6-b4c4-4766-bdd3-f452b160fa86",
                  "https://abhazbereg.online/api/public/heppi-lend-layout"),
    "parus": ("parus-vidovoy-otel-s-basseynom-i-stolovoy-2602", "480cc7b1-153f-4b56-90ec-5bbeb1f29215",
                  "https://abhazbereg.online/api/public/parus-layout"),
    "lazurit": ("lazurit-novyy-otel-s-zavtrakami-2583", "a34b23a3-25a8-41f8-a5e2-8654f5a41b0f",
                  "https://abhazbereg.online/api/public/lazurit-layout"),
    "sirius": ("sirius-otel-u-sosnovogo-plyazha-otkrytye-basseyna-s-1-iyulya-3390", "4458d0bc-134b-4228-8b21-19dfcb17ed44",
                  "https://abhazbereg.online/api/public/sirius-layout"),
    "grant-apartments": ("grant-apartamenty-2801", "b63e10ef-d4f6-4c3a-b8d6-aabd066a6e99",
                  "https://abhazbereg.online/api/public/grant-apartments-layout"),
    "grant-hotel": ("grant-otel-nomera-2820", "f656cddc-43f9-4c3c-aa9f-2c1ecbe5e9a3",
                  "https://abhazbereg.online/api/public/grant-hotel-layout"),
    "grant-cottages": ("grant-kompleks-domikov-s-zavtrakami-2811", "a9be6b0f-59d0-4915-be34-f793f96f56b6",
                  "https://abhazbereg.online/api/public/grant-cottages-layout"),
    "femeli": ("femeli-baza-otdyha-s-basseynom-i-pitaniem-4829", "d895000d-f7d9-428e-8863-59dd5ef06d50",
                  "https://abhazbereg.online/api/public/femeli-layout"),
    "belyy-dom": ("belyy-dom-domiki-i-apartamenty-4081", "48ab7c55-f1cc-4469-853b-66a2aaf8438e",
                  "https://abhazbereg.online/api/public/belyy-dom-layout"),
    "banan-i-funduk": ("banan-i-funduk-gostevoy-dom-2849", "d4d9b43b-557c-4b8f-a822-7200fd6bc81d",
                  "https://abhazbereg.online/api/public/banan-i-funduk-layout"),
    "yuzhnoe-schaste": ("yuzhnoe-schaste-domiki-s-basseynom-i-zavtrakami-5109", "7897ee88-c50f-44d2-b746-a2b0e50d9494",
                  "https://abhazbereg.online/api/public/yuzhnoe-schaste-layout"),
    "aleksandriya": ("aleksandriya-domiki-4743", "521fc7d9-8d43-482f-b9fe-5415388f0a81",
                  "https://abhazbereg.online/api/public/aleksandriya-layout"),
    "royal-riviera": ("royal-rivera-otel-s-basseynom-i-pitaniem-5296", "4e1e5eb5-b96e-47f2-bf8f-c00db25637b4",
                  "https://abhazbereg.online/api/public/royal-riviera-layout"),
    "dzhanat": ("dzhanat-otel-s-basseynom-i-zavtrakom-5436", "7f71e306-fe33-4d1b-a9f1-950bbc158e39",
                  "https://abhazbereg.online/api/public/dzhanat-layout"),
    "villa-leona": ("villa-leona-otel-s-basseynom-pitaniem-i-sobstvennym-plyazhem-2755", "a0e2a6d9-e2b1-44d2-9ae3-268272ec6988",
                  "https://abhazbereg.online/api/public/villa-leona-layout"),
    "laym": ("laym-mini-otel-s-basseynom-u-zapovednika-3554", "56d37565-7f2f-4bf2-b1cb-02af98f2d1e3",
                  "https://abhazbereg.online/api/public/laym-layout"),
    "tis-cottages": ("tis-kottedzhi-u-zapovednika-3372", "873e4c9d-bff6-5a8b-9ea1-a36db9c495e9",
                  "https://abhazbereg.online/api/public/tis-cottages-layout"),
    "tis-mini": ("tis-mini-otel-u-zapovednika-3381", "49df89db-d9fe-410c-a029-e1b166197763",
                  "https://abhazbereg.online/api/public/tis-mini-layout"),
    "pegas": ("pegas-otel-na-pervoy-linii-vid-na-more-2574", "41a8f1bc-92e0-4056-a0b1-cdb540673cca",
                  "https://abhazbereg.online/api/public/pegas-layout"),
}
HOTELS_BY_SLUG = {slug: hotel_id for slug, hotel_id, _ in PROJECTS.values()}


def snapshot_path(slug):
    return SNAPSHOT if slug == SLUG else SNAPSHOT.with_name(slug + ".json")


def is_crm_managed(slug):
    return slug in HOTELS_BY_SLUG


def overlay_saved(page, slug):
    if slug not in HOTELS_BY_SLUG:
        return page
    path = snapshot_path(slug)
    # Если снимок потерян, нельзя выпускать страницу из поста Telegram.
    return apply_snapshot(page, json.loads(path.read_text(encoding="utf-8")), slug)


def schema(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError("Неожиданные поля гостевой выгрузки")


def strings(row, keys):
    schema(row, keys)
    if not all(isinstance(value, str) for value in row.values()):
        raise ValueError("Гостевая строка имеет неверный тип")


def validate(data, slug=SLUG):
    hotel = HOTELS_BY_SLUG[slug]
    extra = ("guest_summary", "guest_highlights")
    # Старые снимки не содержали обе строки под адресом.
    if "beach_text" in data or "capacity_text" in data:
        extra += ("beach_text", "capacity_text")
    schema(data, ("hotel_id", "slug", "guest_title", "guest_address", "guest_description", "guest_nearby", "conditions", "media", "groups", "prices", *extra, *(("web_media",) if "web_media" in data else ())))
    if data["hotel_id"] != hotel or data["slug"] != slug:
        raise ValueError("Неверная привязка карточки")
    for key in ("guest_title", "guest_address", "guest_description", "guest_nearby", *extra):
        if data[key] is not None and not isinstance(data[key], str):
            raise ValueError("Неверное название или адрес")
    # Старые выгрузки содержали внутренние условия. Исключаем их до записи снимка.
    for private_label in ("Правила проживания", "Условия", "Условия предоплаты", "Условия отмены"):
        data["conditions"].pop(private_label, None)
    schema(data["conditions"], (*PUBLIC_CONDITIONS, "Уборка"))
    if any(value is not None and type(value) not in (str, int) for value in data["conditions"].values()):
        raise ValueError("Некорректные условия")
    if not isinstance(data["groups"], list) or not isinstance(data["media"], list):
        raise ValueError("Некорректный состав галереи")
    for group in data["groups"]:
        strings(group, ("title", "badge"))
    if len({g["title"] for g in data["groups"]}) != len(data["groups"]):
        raise ValueError("Повтор группы")
    for row in data["media"]:
        strings(row, ("id", "key", "kind", "group"))
        UUID(row["id"])
        own_bank = bool(re.fullmatch(f"media/photobank/{hotel}/" + ("large" if row["kind"] == "photo" else "video") + r"/[\w-]+\.[A-Za-z0-9]+", row["key"]))
        if row["kind"] not in ("photo", "video") or not (own_bank or re.fullmatch("media/(?:videos/)?hotels/" + re.escape(slug) + r"/(?:supplemental/block-[0-9]+/)?[\w.-]+", row["key"])):
            raise ValueError("Недопустимый ключ медиа")
    if len({m["id"] for m in data["media"]}) != len(data["media"]):
        raise ValueError("Повтор файла")
    if "web_media" in data:
        rows = {row["id"]: row for row in data["media"]}
        variants = data["web_media"]
        if not isinstance(variants, dict):
            raise ValueError("Неверные версии медиа")
        for media_id, key in variants.items():
            row = rows.get(media_id)
            if row and row["kind"] == "photo":
                pattern = r"web-v1/[0-9a-f]{64}\.webp"
            else:
                # Read old snapshots, but never render unmeasured WebM copies.
                pattern = r"(?:web-v1/[0-9a-f]{64}\.webm|web-video-v2/[0-9a-f]{64}\.(?:mp4|webm))"
            if not row or not isinstance(key, str) or not re.fullmatch(
                f"media/photobank/{hotel}/" + pattern, key
            ):
                raise ValueError("Неверный ключ версии медиа")
    prices = data["prices"]
    if prices is not None:
        schema(prices, ("description", "groups"))
        if not isinstance(prices["description"], str) or not isinstance(prices["groups"], list):
            raise ValueError("Некорректный тариф")
        for group in prices["groups"]:
            schema(group, ("title", "note", "mode", "freeText", "rows"))
            if (group["mode"] not in ("text", "rows") or not isinstance(group["rows"], list)
                    or not all(isinstance(group[k], str) for k in ("title", "note", "freeText"))):
                raise ValueError("Некорректный блок цен")
            for row in group["rows"]:
                if not isinstance(row, dict):
                    raise ValueError("Некорректная строка цены")
                if "extra" in row and type(row["extra"]) is not bool:
                    raise ValueError("Некорректный признак допместа")
                strings({k:v for k,v in row.items() if k != "extra"}, ("amount", "period", "note"))
    return data


def media_key(item):
    if item.has_attr("data-crm-original-key"):
        return item["data-crm-original-key"]
    file = item if item.name == "img" else item.find("source") or item
    url = urlsplit((file.get("src") or file.get("data-video-src", "")) if file else "")
    path = url.path.lstrip("/")
    if url.scheme == "https" and url.hostname == "media.xn--80aacbklan7f0b.xn--p1ai":
        return path
    if url.scheme == "https" and url.hostname == "storage.yandexcloud.net" and path.startswith("abhazbereg-media/"):
        return path.split("/", 1)[1]
    return None


def crm_gallery(frame, data):
    existing = {media_key(item): item for item in frame.select("img, video")}
    groups = {g["title"]: [] for g in data["groups"]}
    if "" not in groups:
        groups = {"": [], **groups}
    badges = {g["title"]: g["badge"] for g in data["groups"]}
    for record in data["media"]:
        key = record["key"]
        original = existing.get(key)
        if original is not None:
            original["data-crm-media-id"] = record["id"]
            if original.name == "video":
                original["preload"] = "none"
                original.attrs.pop("data-web-video-src", None)
                original.attrs.pop("controls", None)
                original["role"] = "button"
                original["tabindex"] = "0"
                original["aria-label"] = "Открыть видео"
                for source in original.select("source[src]"):
                    source["data-video-src"] = source.attrs.pop("src")
                if original.has_attr("src"):
                    original["data-video-src"] = original.attrs.pop("src")
            elif original.has_attr("data-crm-original-key"):
                attribute = "data-gallery-src" if original.has_attr("data-gallery-src") else "src"
                original[attribute] = "https://storage.yandexcloud.net/abhazbereg-media/" + key
                original.attrs.pop("data-crm-original-key")
            item = str(original)
        else:
            url = escape("https://storage.yandexcloud.net/abhazbereg-media/" + key, quote=True)
            attrs = f'data-crm-media-id="{escape(record["id"], quote=True)}"'
            if record["kind"] == "photo":
                title = data["guest_title"] or "Гостевой комплекс"
                item = f'<img {attrs} src="{url}" alt="{escape(title, quote=True)}" loading="lazy"/>'
            else:
                item = f'<video {attrs} class="local-video" role="button" tabindex="0" aria-label="Открыть видео" playsinline="" preload="none"><source data-video-src="{url}"/></video>'
            item = str(BeautifulSoup(item, "html.parser"))
        optimized = data.get("web_media", {}).get(record["id"])
        if optimized:
            tag = "img" if record["kind"] == "photo" else "video"
            node = BeautifulSoup(item, "html.parser").find(tag)
            url = "https://storage.yandexcloud.net/abhazbereg-media/" + optimized
            if record["kind"] == "photo":
                node["data-crm-original-key"] = key
                attribute = "data-gallery-src" if node.has_attr("data-gallery-src") else "src"
                node[attribute] = url
                node.attrs.pop("srcset", None)
                node.attrs.pop("data-gallery-srcset", None)
            elif "/web-video-v2/" in optimized:
                node["data-web-video-src"] = url
            item = str(node)
        groups.setdefault(record["group"], []).append(item)
    sections = []
    for title, items in groups.items():
        if items:
            kira = data["slug"] == SLUG
            heading = "Номер" if kira and title == "Номер, цена за троих" else title
            badge = badges.get(title, "").strip() or ("Обзор номера" if kira and heading == "Номер" else "")
            sections.append(media_group(heading, badge, "".join(items)))
    return '<div class="media-group-frame">' + "".join(sections) + "</div>"


class TagEnd(HTMLParser):
    """Граница выбранного блока. Окружающий HTML остаётся побайтно прежним."""
    def __init__(self, text, name):
        super().__init__(convert_charrefs=False)
        self.depth, self.end, self.name = 0, None, name
        self.offsets = [0] + [m.end() for m in re.finditer("\n", text)]
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        if self.end is None and tag == self.name:
            self.depth += 1

    def handle_endtag(self, tag):
        if self.end is None and tag == self.name:
            self.depth -= 1
            if self.depth == 0:
                line, col = self.getpos()
                self.end = self.offsets[line - 1] + col + len(tag) + 3


INLINE = re.compile(
    r"\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|\[([^\]\n]+)\]\((https?://[^\s()<>\\]+)\)"
    r"|\[\[(u|q)\|([^\]\n]+)\]\]|~~([^~\n]+)~~|`([^`\n]+)`|\|\|([^|\n]+)\|\|"
)


def guest_inline(line):
    parts, pos = [], 0
    for match in INLINE.finditer(line):
        parts.append(escape(line[pos:match.start()]))
        strong, italic, label, url, kind, special, deleted, code, hidden = match.groups()
        if url:
            parts.append(f'<a href="{escape(url)}" rel="noopener noreferrer">{escape(label)}</a>')
        elif hidden:
            parts.append(f'<button type="button" class="guest-spoiler" aria-label="Показать скрытый текст">{escape(hidden)}</button>')
        else:
            tag = kind or ("strong" if strong else "em" if italic else "s" if deleted else "code")
            parts.append(f"<{tag}>{escape(strong or italic or special or deleted or code)}</{tag}>")
        pos = match.end()
    return "".join(parts) + escape(line[pos:])


DESCRIPTION_HEADINGS = {
    "номера", "номер", "домики", "домик", "территория", "отель", "рядом",
    "расположение", "пляж", "питание", "кухня", "апартаменты", "коттеджи",
    "проживание", "условия проживания", "инфраструктура", "об объекте",
}


def description_sections(value):
    """Заголовок на отдельной строке открывает блок; остальной текст не теряется."""
    sections, title, lines = [], "Об объекте", []
    for raw in value.splitlines():
        line = raw.strip()
        if not line:
            continue
        heading = re.sub(r"^#{1,6}\s+", "", line)
        markdown_heading = heading != line
        heading = re.sub(r"^[✔✓✅☑]\ufe0f?\s*", "", heading)
        heading = re.sub(r"^\*\*(.*?)\*\*(:?)$", r"\1\2", heading)
        heading = heading.strip()
        heading = re.sub(r"^[✔✓✅☑]\ufe0f?\s*", "", heading)
        candidate = heading.rstrip(":").strip()
        explicit = markdown_heading or heading.endswith(":")
        is_heading = (0 < len(candidate) <= 100 and not re.search(r"[.!?;<>]", candidate)
                      and (explicit or candidate.casefold() in DESCRIPTION_HEADINGS))
        if is_heading:
            if lines:
                sections.append((title, lines))
            title, lines = candidate, []
        else:
            lines.append(line)
    if lines:
        sections.append((title, lines))
    return sections


def render_description(value, nearby):
    blocks = []
    for title, lines in description_sections(value):
        # Отдельное заполненное поле «Рядом» управляет своим блоком.
        if title.casefold() == "рядом" and nearby and nearby.strip():
            continue
        body = "".join("<p>" + guest_inline(line) + "</p>" for line in lines)
        blocks.append('<section class="section hotel-site-concept__detail-section" data-crm-description>'
                      '<article class="card"><h2>✔️ ' + escape(title) + '</h2><div class="paragraph-blocks">' +
                      body + '</div></article></section>')
    return "".join(blocks)


def render_prices(doc):
    lines = ['<h2 class="price-card__heading">ЦЕНЫ:</h2>']
    if doc["description"]:
        lines.append('<p class="price-card__description">' + escape(doc["description"]) + '</p>')
    for group in doc["groups"]:
        rows = [(" - ".join(filter(None, ((r["amount"] + "₽") if r["amount"] else "", r["period"]))),
                 r["note"], r.get("extra", False)) for r in group["rows"]]
        if group["mode"] == "text":
            def price_key(text):
                return re.sub(r"\s+", "", text).replace("–", "-").replace("—", "-")
            original = {price_key(line): (note, extra) for line, note, extra in rows}
            rows = [(line, *original.get(price_key(line), ("", False))) for line in group["freeText"].splitlines()]
        title = '<h3 class="price-card__group">' + escape(group["title"]) + '</h3>' if group["title"].strip() else ""
        note = '<p class="price-card__group-note">' + escape(group["note"]) + '</p>' if group["note"].strip() else ""
        header = '<div class="price-card__group-header">' + title + note + '</div>' if title or note else ""
        lines.append('<div class="price-card__tariff-group">' + header + '<ul class="price-card__seasons">' +
                     "".join('<li class="price-card__season-line' + (' price-card__extra' if extra else '') +
                             '">' + escape(v) + (' · ' + escape(n) if n else '') + '</li>'
                             for v, n, extra in rows if v.strip()) + '</ul></div>')
    return '<section id="prices" class="section hotel-price-section hotel-site-concept__detail-section"><article class="card price-card">' + "".join(lines) + '</article></section>'


def apply_snapshot(page, data, slug=SLUG):
    validate(data, slug)
    general_layout = slug != SLUG
    soup = BeautifulSoup(page, "html.parser")
    gallery_selector = ".media-group-frame, .media-grid" if general_layout else ".media-group-frame"
    gallery_section = soup.select_one(".hotel-media-section")
    frame = gallery_section.select_one(gallery_selector) if gallery_section else None
    if not frame:
        raise ValueError("Нет галереи гостевой страницы")
    # Старый обновитель каталога иногда оставлял незакрытый div галереи.
    # Граница article остаётся надёжной и не захватывает описание под фото.
    owner = frame.find_parent("article")
    if not owner or not owner.h2:
        raise ValueError("Галерея без заголовка")
    # These sections are generated from Telegram replies. CRM media already
    # includes the files selected for publication, including room overview videos.
    replacements = [(section, "") for section in soup.select(
        "section#supplemental-comments, section#room-overviews"
    )]
    replacements.append((owner, '<article class="card">' + str(owner.h2) + crm_gallery(frame, data) + '</article>'))
    preview = soup.select_one(".hotel-card__gallery")
    if preview:
        photos = [row for row in data["media"] if row["kind"] == "photo"][:4]
        main_photo = preview.select_one(".hotel-card__main-photo")
        thumbs = preview.select_one(".hotel-card__thumbs")
        if main_photo is not None and thumbs is not None:
            for image in main_photo.select("picture, img"):
                image.decompose()
            for child in list(main_photo.children):
                if child.name is None and not child.strip():
                    child.extract()
            thumbs.clear()
            for index, row in enumerate(photos):
                image = soup.new_tag("img", src="https://storage.yandexcloud.net/abhazbereg-media/" + row["key"],
                                     alt=f"{data['guest_title'] or 'Фото объекта'} · фото {index + 1}")
                if index == 0:
                    image["fetchpriority"] = "high"
                    main_photo.insert(0, image)
                else:
                    image["loading"] = "lazy"
                    thumbs.append(image)
            replacements.append((preview, str(preview)))
            for index, link in enumerate(soup.select('head link[rel="preload"][as="image"]')):
                preload = ""
                if index == 0 and photos:
                    preload = str(soup.new_tag("link", rel="preload", href=main_photo.img["src"],
                                               attrs={"as": "image", "fetchpriority": "high"}))
                replacements.append((link, preload))
    def condition_value(label):
        value = str(data["conditions"][label]).strip()
        if label in ("Заезд с", "Выезд до") and re.fullmatch(r"(?:[01]?\d|2[0-3])", value):
            return f"{int(value):02d}:00"
        return value
    facts = "".join("<div><dt>" + escape(label) + ":</dt> <dd>" + escape(condition_value(label)) + "</dd></div>"
                    for label in (*PUBLIC_CONDITIONS, "Уборка") if data["conditions"].get(label) not in (None, ""))
    conditions = soup.select_one(".guest-conditions")
    conditions_html = ('<section class="section card guest-conditions"' + ('' if facts else ' hidden') +
                       '><h2>Условия проживания</h2><dl class="study-facts">' + facts + '</dl></section>')
    prices = soup.select_one("#prices")
    if conditions:
        replacements.append((conditions, conditions_html))
    elif not general_layout:
        raise ValueError("Нет блока условий")
    elif not prices:
        raise ValueError("Нет блока цен для размещения условий")

    prices_html = render_prices(data["prices"] or {"description": "", "groups": []})
    if prices:
        replacements.append((prices, prices_html + (conditions_html if not conditions else "")))
    else:
        replacements[-1] = (conditions, prices_html + conditions_html)
    # До обновления выгрузки старые снимки содержали только переопределения.
    # Полная карточка передаёт те же значения, которые видны при редактировании.
    if "beach_text" in data and not (data["guest_title"] or "").strip():
        raise ValueError("Нет названия отеля в полной карточке")
    if data["guest_title"]:
        title = soup.select_one("h1")
        if not title:
            raise ValueError("Не найден заголовок карточки")
        title.string = data["guest_title"]
        replacements.append((title, str(title)))
    if "beach_text" in data or data["guest_address"]:
        location = soup.select_one("p.location")
        if not location:
            raise ValueError("Не найдена строка адреса")
        if "beach_text" in data:
            location.clear()
            for icon, key in (("📍", "guest_address"), ("🏖️", "beach_text"), ("👥", "capacity_text")):
                value = (data[key] or "").strip().removeprefix(icon.rstrip("️")).lstrip("️ ").strip()
                if value:
                    if location.contents:
                        location.append(soup.new_tag("br"))
                    location.append(icon + " " + value)
        else:
            first = location.find(string=lambda value: str(value).strip().startswith("📍"))
            if first:
                first.replace_with("📍 " + data["guest_address"])
            else:
                location.insert(0, soup.new_tag("br"))
                location.insert(0, "📍 " + data["guest_address"])
        replacements.append((location, str(location)))
    line_offsets = [0] + [m.end() for m in re.finditer("\n", page)]
    patches = []
    frame_section = soup.select_one(".hotel-site-concept__detail-main > .hotel-media-section")
    source_summaries = [block for block in frame_section.find_previous_siblings()
                        if block.find("h2") and block.h2.get_text(strip=True).rstrip(":").casefold() == "об объекте"]
    text = "".join("<p>" + guest_inline(line) + "</p>" for line in (data["guest_summary"] or "").splitlines() if line.strip())
    html = '<article class="section card" data-crm-summary><h2>Об объекте</h2>' + text + '</article>' if text else ""
    if source_summaries:
        replacements.extend((block, html if i == 0 else "") for i,block in enumerate(source_summaries))
    elif html:
        offset = line_offsets[frame_section.sourceline - 1] + frame_section.sourcepos
        patches.append((offset, offset, html))
    highlights = next((a for a in soup.select(".benefit-grid article") if a.strong and
                       a.strong.get_text(strip=True).rstrip(":") == "Почему выбирают"), None)
    items = "".join("<li>" + guest_inline(line) + "</li>" for line in (data["guest_highlights"] or "").splitlines() if line.strip())
    html = '<article' + ('' if items else ' hidden') + '><strong>Почему выбирают</strong><ul>' + items + '</ul></article>'
    if highlights:
        replacements.append((highlights, html))
    else:
        target = soup.select_one(".benefit-grid")
        offset = line_offsets[target.sourceline - 1] + target.sourcepos
        offset = page.index(">", offset) + 1
        patches.append((offset, offset, html))
    sections = [section for section in frame_section.parent.select(":scope > section")
                if section is not frame_section and section not in source_summaries
                and section.select_one(".paragraph-blocks") and not section.select_one("[data-static-important]")]
    guest_text = render_description(data["guest_description"] or "", data["guest_nearby"])
    nearby = "".join("<p>" + guest_inline(line) + "</p>"
                     for line in (data["guest_nearby"] or "").splitlines() if line.strip())
    if nearby:
        guest_text += ('<section class="section hotel-site-concept__detail-section"><article class="card">'
                       '<h2>✔️ Рядом</h2><div class="paragraph-blocks">' + nearby + "</div></article></section>")
    if sections:
        replacements.extend((section, guest_text if index == 0 else "") for index, section in enumerate(sections))
    elif guest_text:
        start = line_offsets[frame_section.sourceline - 1] + frame_section.sourcepos
        offset = start + TagEnd(page[start:], frame_section.name).end
        patches.append((offset, offset, guest_text))
    for tag, replacement in replacements:
        offset = line_offsets[tag.sourceline - 1] + tag.sourcepos
        end = page.index(">", offset) + 1 - offset if tag.name == "link" else TagEnd(page[offset:], tag.name).end
        if not end:
            raise ValueError("Незакрытый блок")
        start = offset
        if tag.name == "link" and not replacement:
            line_start = line_offsets[tag.sourceline - 1]
            if not page[line_start:offset].strip():
                start = line_start
        patches.append((start, offset + end, replacement))
    for start, end, replacement in sorted(patches, reverse=True):
        page = page[:start] + replacement + page[end:]
    # Apply to the final description, including blocks added by manual edits.
    final = BeautifulSoup(page, "html.parser")
    offsets = [0] + [m.end() for m in re.finditer("\n", page)]
    def bounds(tag):
        start = offsets[tag.sourceline - 1] + tag.sourcepos
        return start, start + TagEnd(page[start:], tag.name).end
    summary = next((a for a in final.select(".benefit-grid article")
                    if a.strong and a.strong.get_text(strip=True).rstrip(":") == "Важно для гостя"), None)
    if summary:
        items = "".join("<li>" + escape(label) + ": " + escape(condition_value(label)) + "</li>"
                        for label in ("Заезд с", "Выезд до", "Минимум ночей", "С питомцами")
                        if data["conditions"][label] not in (None, ""))
        start, end = bounds(summary)
        summary_html = ('<article class="guest-important"' + ('' if items else ' hidden') +
                        '><strong>Важно для гостя:</strong><ul>' + items + '</ul></article>')
    details = final.select(".hotel-site-concept__detail-main > section:has(.paragraph-blocks)")
    important = next((section for section in details if section.select_one("[data-static-important]")), None)
    if not general_layout and important and important is not details[-1]:
        first, last = bounds(important)
        _, destination = bounds(details[-1])
        indent = page[page.rfind("\n", 0, first) + 1:first]
        moved = "\n" + indent + page[first:last]
        page = page[:first] + page[last:destination].lstrip() + moved + page[destination:]
    if summary:
        # The summary precedes the detail columns.
        page = page[:start] + summary_html + page[end:]
    marker = "data-samshit-guest" if slug == SAMSHIT_SLUG else "data-kira-guest" if slug == SLUG else "data-crm-guest"
    page = page.replace('<main class="hotel-site-concept">', f'<main class="hotel-site-concept" {marker}>')
    page = bind_live_card(page, slug)
    if not general_layout:
        page = re.sub(r'href="../../assets/hotel-guest-layout-v1\.css(?:\?v=[\w-]+)?"',
                      'href="../../assets/hotel-guest-layout-v1.css?v=kira-layout-5"', page)
    if __package__:
        from .shambala_prices import apply_to_page_html
    else:
        from shambala_prices import apply_to_page_html
    return apply_to_page_html(page, slug)


def bind_live_card(page, slug):
    name = next(key for key, entry in PROJECTS.items() if entry[0] == slug)
    marker = f'data-live-api="{name}" data-live-hotel="{HOTELS_BY_SLUG[slug]}"'
    page = re.sub(r'(<main class="hotel-site-concept")(?: data-live-api="[^"]+" data-live-hotel="[^"]+")?',
                  lambda match: match[1] + " " + marker, page, count=1)
    return re.sub(r'(src="[^"]*scripts\.min\.js)(?:\?[^"]*)?"',
                  r'\1?gallery=1&amp;v=crm-live-1"', page)


def filter_bank_uploads(data, previous):
    # Выгрузка не содержит флага «На сайт». Новые загрузки по этой отметке
    # публикует catalog_crm_media, а не импорт карточки. Удалённые не возвращаем.
    published = {(m["id"], m["key"]) for m in previous.get("media", [])}
    return {**data, "media": [
        row for row in data["media"]
        if not row["key"].startswith("media/photobank/") or (row["id"], row["key"]) in published
    ]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--saved", action="store_true", help="Использовать уже проверенный снимок из текущего коммита")
    parser.add_argument("--optimize-media", action="store_true", help="Подготовить облегчённые файлы в Яндекс Облаке")
    parser.add_argument("--hotel", choices=PROJECTS, default="kira")
    args = parser.parse_args()
    slug, _, api = PROJECTS[args.hotel]
    page = ROOT / "hotels" / slug / "index.html"
    snapshot = snapshot_path(slug)
    if args.saved:
        data = previous = validate(json.loads(snapshot.read_text(encoding="utf-8")), slug)
    else:
        with urlopen(api, timeout=20) as result:
            verified = getattr(result, "headers", {}).get("X-Hotel-Media") == "published-v1"
            current = validate(json.loads(result.read(2_000_000)), slug)
        previous = validate(json.loads(snapshot.read_text(encoding="utf-8")), slug) if snapshot.is_file() else {}
        data = current if verified else filter_bank_uploads(current, previous)
    if args.optimize_media:
        from crm_web_media import optimize
        data["web_media"] = optimize(data, previous)
        validate(data, slug)
    html = apply_snapshot(page.read_text(encoding="utf-8"), data, slug)
    if args.apply:
        if not args.saved:
            snapshot.parent.mkdir(exist_ok=True)
            snapshot.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        page.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
