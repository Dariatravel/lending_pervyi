"""Published resort routes and links between accommodation pages."""
from __future__ import annotations

import html
import json
import os
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from resort_facts import facts
from resort_prices import price_for
from resort_public import published
from resort_ui import controls, assets

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://абхазберег.рф"
RESORTS = {"ldzaa": ("Лдзаа", "в Лдзаа")}
# slug, необходимые признаки, короткая подпись, заголовок, ответ на вопрос
TOPICS = {
    "all": ("{city}-vse-varianty", "", "Всё жильё", "Отдых {in_city} – жильё, цены и фото",
            "С чего начать выбор? Сравните время пешком и покрытие пляжа. Если нужна кухня, откройте описание конкретного номера или квартиры."),
    "shore": ("{city}-pervaya-liniya", "shore", "На первой линии", "Жильё на первой береговой линии {in_city}",
              "Нужно ли переходить дорогу? Первая линия описывает расположение дома. Прямой проход с территории, ступени и переход через улицу проверяйте отдельно по маршруту."),
    "pool": ("{city}-s-basseynom", "pool", "С бассейном", "Жильё {in_city} с бассейном",
             "Работает ли бассейн зимой? Спросите менеджера о датах открытия, подогреве и доплате на время вашей поездки. Расписание может меняться по сезону."),
    "sand": ("peschanyy-{city}", "sand", "У песчаного пляжа", "Жильё {in_city} у песчаного пляжа",
             "Где начинается песок? Уточните, какой пляж ближе всего к дому. Отдельные полосы песка на галечном берегу отличаются от сплошного песчаного пляжа."),
    "kids": ("{city}-s-detmi", "kids", "С детьми", "Семейный отдых {in_city} с детьми",
             "Поместится ли семья в одном номере? При выборе укажите возраст каждого ребёнка на день заезда. Условия бесплатного размещения без места и стоимость отдельной кровати различаются."),
    "meal": ("{city}-s-pitaniem", "meal", "С питанием", "Жильё {in_city} с питанием",
             "Какие блюда входят в цену? Проверьте состав тарифа на выбранные даты, возрастные ограничения и стоимость детской порции. Кафе с оплатой по меню отмечено отдельно."),
    "direct": ("{city}-vyhod-na-plyazh", "direct", "С прямым выходом на пляж", "Прямой выход на пляж {in_city}",
               "Пляж только для гостей? Прямой выход означает, что пройти к воде можно с территории. Условия доступа на сам пляж и аренды шезлонгов уточняйте перед поездкой."),
    "sea": ("{city}-basseyn-u-morya", "pool shore", "Бассейн на берегу", "Жильё у моря с бассейном {in_city}",
            "Как выбрать между морем и бассейном? Сравните выход к воде и сезон работы бассейна. На первой линии тоже может быть обходной путь до пляжа."),
    "board": ("{city}-basseyn-pitanie", "pool meal", "Бассейн и питание", "Бассейн и питание {in_city}",
              "Можно ли выбрать тариф с завтраком? Смотрите состав питания у конкретного номера. Сроки работы кафе и бассейна могут различаться."),
    "family": ("{city}-deti-basseyn", "pool kids", "С детьми и бассейном", "Отдых {in_city} с детьми и бассейном",
               "Есть ли детская зона? Приём детей и наличие бассейна сами по себе её не гарантируют. Узнайте глубину, часы работы и ограничения по возрасту."),
}
PARENTS = {"sea":"pool", "family":"pool", "board":"pool", "direct":"shore"}
PUBLIC = {"all", "sand"}
GENERAL = {
    "basseyn-vse-varianty": ("pool", "Отели и жильё в Абхазии с бассейном"),
    "bereg-morya-oteli-na-beregu": ("shore", "Жильё в Абхазии на первой береговой линии"),
    "pitanie-v-otele-ili-svoe-kafe": ("meal", "Отели Абхазии с питанием и кафе"),
}
MARK = "<!-- resort-selection -->"
BLOCK = re.compile(MARK + ".*?<!-- /resort-selection -->", re.S)
esc = html.escape


def publish(pending):
    """Проверяем все результаты до замены, при ошибке откатываем заменённые."""
    with TemporaryDirectory(dir=ROOT, prefix=".resort-stage-") as directory:
        files = []
        for path, content in pending.items():
            previous = path.read_bytes() if path.exists() else None
            if previous == content.encode():
                continue
            if path.suffix == ".html" and ("</main>" not in content or not content.strip()):
                raise ValueError(path)
            staged = Path(directory) / str(len(files))
            staged.write_text(content, encoding="utf-8")
            files.append((path, staged, previous))
        done = []
        try:
            for path, staged, previous in files:
                if (path.read_bytes() if path.exists() else None) != previous:
                    raise RuntimeError(f"Файл изменён во время сборки: {path}")
                path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged, path)
                done.append((path, previous))
        except BaseException:
            for path, previous in reversed(done):
                if previous is None:
                    path.unlink()
                else:
                    path.write_bytes(previous)
            raise


def plan(city, items):
    groups = {}
    routes = {}
    standalone = {}
    for key, (pattern, required, _, _, _) in TOPICS.items():
        members = [x for x in items if set(required.split()) <= set(x["tags"])]
        groups[key] = members
        slug = pattern.format(city=city)
        prior = ROOT / "podborki" / slug / "index.html"
        if not members:
            if prior.exists() and MARK in prior.read_text():
                standalone[key] = slug
                routes[key] = f"/podborki/{slug}/"
            continue
        ids = frozenset(x.get("parent", x["id"]) for x in members)
        parent = PARENTS.get(key, "all")
        if parent not in standalone:
            parent = "all"
        same = next((k for k in standalone if ids == frozenset(x.get("parent",x["id"]) for x in groups[k])), None)
        if key not in ("all", "sand") and not prior.exists() and (same or len(ids) == 1):
            routes[key] = routes[same or parent] + "#" + key
        else:
            if key not in ("all", "sand") and prior.exists() and MARK not in prior.read_text():
                raise ValueError(f"Занятый адрес {slug}")
            standalone[key] = slug
            routes[key] = f"/podborki/{slug}/"
    return groups, routes, standalone


def nav(links):
    return '<nav aria-label="Подборки жилья" style="display:flex;flex-wrap:wrap;gap:6px;margin:10px 0">' + "".join(
        f'<a style="display:inline-flex;align-items:center;padding:9px 13px;border-radius:20px;background:#e2f2eb;color:#174e42;font-size:15px" href="{esc(url)}">{esc(label)}</a>'
        for label, url in links) + '</nav>'


def add_links(path, links, pending):
    old = path.read_text(encoding="utf-8")
    page = BLOCK.sub("", old)
    if links:
        if "</main>" not in page:
            raise ValueError(path)
        block = MARK + nav(links) + "<!-- /resort-selection -->"
        page = page.replace("</main>", block + "</main>", 1)
    if page != old:
        pending[path] = page


def schema(crumbs, members):
    def listing(kind, pairs):
        return {"@context":"https://schema.org", "@type":kind,
                "itemListElement":[{"@type":"ListItem", "position":i, "name":label,
                                    "item":ORIGIN + url} for i, (label, url) in enumerate(pairs, 1)]}
    data = [listing("BreadcrumbList", crumbs), listing("ItemList", [(x["title"],x["href"]) for x in members])]
    return '<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("<", "\\u003c") + '</script>'


def offer(generator, card, info, index):
    info = info.copy()
    tariff_lines = info.pop("_lines", [])
    image = generator.responsive_srcset(card.image)
    source = f' srcset="{esc(image)}" sizes="(max-width:560px) 96vw, 360px"' if image else ""
    loading = 'fetchpriority="high"' if index == 0 else 'loading="lazy"'
    photo = f'<img src="{esc(card.image)}"{source} width="480" height="320" {loading} alt="{esc(card.title)}">' if card.image else ""
    labels = {"beach":"Пляж", "distance":"До моря", "route":"Путь", "capacity":"Размещение",
              "children":"Дети", "pool":"Бассейн", "food":"Питание"}
    lines = "".join(f'<div>{label} · {esc(str(info.get(field) or "уточняется"))}</div>' for field,label in labels.items())
    data = esc(json.dumps(info, ensure_ascii=False, separators=(",",":")), quote=False).replace("'", "&#39;")
    tariff = "".join(f'<div>{esc(line)}</div>' for line in tariff_lines)
    return f"""<article class="resort-card" data-info='{data}'>
    <a class="resort-photo" href="{card.href}">{photo}<h3>{esc(card.title)}</h3></a>
    <div>{esc(info['type'])} · {esc(info['district'])}</div>
    <div class="resort-facts">{lines}</div>
    <p class="resort-price">{esc(info['priceText'])}</p>
    <details class="resort-tariff"><summary>Цены и условия из карточки</summary>{tariff or 'Прайс пока не опубликован.'}</details>
    <div>Наличие уточняется</div>
    <div class="resort-actions"><a class="resort-open" href="{card.href}">Посмотреть номера</a>
    <a class="resort-contact" href="{card.href}#contacts">Уточнить наличие</a>
    <button class="resort-compare" type="button">Сравнить</button></div></article>"""



STYLE = """<style>
body:has(#resort-ui[hidden]) .resort-compare{display:none!important}
#resort-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:16px}
.resort-card{display:flex;flex-direction:column;gap:8px;min-width:0;background:#fff;border-radius:22px;
 padding:14px;box-shadow:0 6px 22px #26473912;line-height:1.45;color:#294a44;font-size:15px}
.resort-card a{color:#145c50}
.resort-tariff summary{cursor:pointer;color:#145c50;padding:6px 0}
.resort-tariff div{overflow-wrap:anywhere;padding:3px 0}
.resort-card img{width:100%;height:auto;aspect-ratio:3/2;object-fit:cover;border-radius:14px}
.resort-card h3{margin:8px 0 0;font-size:19px;line-height:1.25}
.resort-card .resort-price{font-weight:700;margin:auto 0 0;padding-top:8px}
.resort-actions{display:flex;flex-wrap:wrap;gap:6px}
.resort-actions a{background:#e2f2eb;padding:9px 12px;border-radius:12px}
.resort-actions .resort-contact{background:#185d52;color:white}
.resort-note{margin:14px auto;line-height:1.5;overflow-wrap:anywhere}
.resort-note a{color:#145c50;text-decoration:underline}
.podborki-page .podborki-hero.resort-hero{padding:14px 18px}
.resort-hero h1{font-size:clamp(23px,3vw,34px);line-height:1.16;margin:6px 0}
.resort-hero p{margin:4px 0}
</style>"""


def render(generator, city, key, groups, routes, standalone, by_url, stamp):
    name, location = RESORTS[city]
    slug = standalone[key]
    members = groups[key]
    cards = [by_url[x["href"]] for x in members]
    heading = TOPICS[key][3].format(in_city=location)
    question, answer = TOPICS[key][4].split("? ", 1)
    description = f"{heading}. {question}? {answer}"
    meta = {slug: dict(h1=heading, page_title=heading+" | Абхазберег", meta_description=description)}
    selection = generator.Selection(slug, heading, lambda _: True, False)
    page = generator.render_page(selection, cards, meta, generator.asset_version())
    crumbs = [("Главная", "/"), ("Подборки", "/podborki/")]
    if key != "all":
        crumbs.append((name, routes["all"]))
    trail = ' / '.join(f'<a href="{url}">{label}</a>' for label,url in crumbs)
    crumbs.append((heading, routes[key]))
    intro = f"""<section class="site-concept__hero-card podborki-hero resort-hero">
    <nav aria-label="Хлебные крошки">{trail}</nav>
    <h1>{esc(heading)}</h1>
    <p>Объектов: {len({item["parent"] for item in members})} · Вариантов: {len(members)} · Данные на {stamp}</p>
    </section>"""
    links = [(TOPICS[k][2], url) for k,url in routes.items()
             if k != key and (key not in PUBLIC or k in PUBLIC)]
    extras = []
    for topic, url in routes.items():
        if url.startswith(routes[key] + "#"):
            alternatives = [(x["title"],x["href"]) for x in groups[topic]]
            details = "".join(f'<p>{esc(x["title"])} · {esc(x["distance"])} · {esc(x["pool"])} · {esc(x["food"])}</p>' for x in groups[topic][:1])
            extras.append(f'<section class="resort-note" id="{topic}"><h2>{TOPICS[topic][2]}</h2>'
                          f'{details}<p>{TOPICS[topic][4]}</p>{nav(alternatives)}</section>')
    grid = "".join(offer(generator, card, info, i) for i,(card,info) in enumerate(zip(cards,members)))
    if not grid:
        grid = '<p>Сейчас нет подтверждённых вариантов с этими условиями. Посмотрите другие подборки или уточните даты у менеджера.</p>'
        page = page.replace('content="index, follow"', 'content="noindex, follow"')
    more = '<a href="/answers/ldzaa-ili-pitsunda/">Лдзаа или Пицунда – что выбрать?</a>' if city == "ldzaa" else ""
    related = nav(links)
    content = f"""{MARK}{intro}
    <section class="site-concept__section-block podborki-body">
    <details><summary>Другие подборки · {name}</summary>{related}</details>
    {controls()}
    <div id="resort-grid">{grid}</div>
    {''.join(extras)}
    <section class="resort-note"><h2>{question}?</h2><p>{answer}</p>{more}</section>
    {related}
    </section>
    {schema(crumbs,members)}
    {assets()}
    """
    start = page.index('<section class="site-concept__hero-card')
    result = (page[:start]+content+page[page.index("</main>"):]).replace("</head>", STYLE+"</head>")
    return re.sub(r"[ \t]+$", "", result, flags=re.M)


def build(generator, cards, pending, slugs, report):
    snapshot = json.loads(generator.SNAPSHOT_PATH.read_text())
    rows = {r["slug"]:r for r in snapshot["listings"]}
    if not rows or sum(r.get("is_active", True) for r in rows.values()) != snapshot["listings_total"]:
        raise ValueError("Неполный каталог")
    stamp = date.fromisoformat(snapshot["generated_at"][:10]).strftime("%d.%m.%Y")
    points = json.loads((ROOT / "data/objects-map-points.json").read_text())["points"]
    coords = {p["url"]: (p["lat"],p["lon"]) for p in points if p.get("url") and p.get("lat") and p.get("lon")}
    by_url = {c.href:c for c in cards}
    regional = defaultdict(dict)
    for card in sorted(cards, key=generator.card_sort_key):
        if not card.filters["city"].intersection(RESORTS):
            continue
        data = facts(card)
        if not data or data["city"] not in RESORTS:
            continue
        city = data["city"]
        row = rows[generator.href_slug(card.href)]
        lines, minimum = published(ROOT / card.href.strip("/") / "index.html")
        price = price_for(dict(row,_published=lines,_minimum=minimum))
        if lines and not price["rates"]:
            price["text"] = "Смотрите прайс ниже" if any("₽" in s for s in lines) else lines[-1]
        lat,lon = coords.get(card.href,(None,None))
        public = {field:data.get(field) for field in ("id","type","beach","distance","minutes","food","pool",
                                                     "children","capacity","route")}
        public.update(href=card.href, title=card.title, district=RESORTS[city][0],
                      priceText=price["text"], price=price["amount"], tariffs=price["rates"],
                      lat=lat, lon=lon, tags=sorted(data["tags"]))
        public["parent"] = data["id"]
        public["_lines"] = lines
        public["id"] = data["variant_id"]
        regional[city][public["id"]] = public
    backlinks = defaultdict(list)
    destinations = defaultdict(list)
    for city, (label, location) in RESORTS.items():
        items = list(regional[city].values())
        if not items:
            raise ValueError(f"Нет данных для {label}")
        groups, routes, standalone = plan(city,items)
        for key,slug in standalone.items():
            path = generator.PODBORKI_DIR / slug / "index.html"
            alias = ROOT / slug / "index.html"
            auto = alias.is_file() and f'location.replace("/podborki/{slug}/"+location.search+location.hash)' in alias.read_text()
            if key not in ("all","sand") and (slug in slugs or ((ROOT / slug).exists() and not auto)):
                raise ValueError(f"Конфликт адреса {slug}")
            content = render(generator, city, key, groups, routes, standalone, by_url, stamp)
            if path.exists():
                old = path.read_text()
                if re.sub(r"Данные на \d{2}\.\d{2}\.\d{4}", "Данные на "+stamp, old) == content:
                    content = old
            pending[path] = content
            if slug not in slugs:
                slugs.append(slug)
        for key,url in routes.items():
            count = len({item['parent'] for item in groups[key]})
            report.append(f"{city} {key}: {count} объектов, {len(groups[key])} вариантов {url}")
            if key not in PUBLIC:
                continue
            for item in groups[key]:
                title = TOPICS[key][2] if key != "all" else f"Всё жильё {location}"
                backlinks[item["href"]].append((title,url))
        for slug,(topic,_) in GENERAL.items():
            if topic in routes and topic in PUBLIC:
                destinations[slug].append((label,routes[topic]))
        if city == "ldzaa":
            backlinks["/answers/ldzaa-ili-pitsunda/"] = [(TOPICS[k][2]+" в Лдзаа", routes[k])
                                                       for k in ("all","sand") if k in routes]
    for slug,(topic,title) in GENERAL.items():
        path = generator.PODBORKI_DIR / slug / "index.html"
        page = pending[path]
        old = re.search(r"<h1>(.*?)</h1>",page)[1]
        page = page.replace(old,title)
        page = re.sub(r'(<meta (?:name="description"|property="og:description") content=")[^"]*',
                      lambda m: m[1]+esc(TOPICS[topic][4]), page)
        page = re.sub(r"<title>.*?</title>",f"<title>{title} | Абхазберег</title>",page)
        explanation = TOPICS[topic][4]
        if topic == "meal":
            explanation = "Завтрак, полупансион и полный пансион зависят от тарифа. В собственном кафе можно заказывать блюда отдельно."
        body = f'<p>{explanation}</p>'+ (nav(destinations[slug]) if destinations[slug] else "")
        urls = re.findall(r'<a class="catalog-card podborki-catalog-card" href="([^"]+)">', page)
        if topic == "meal":
            for batch in regional.values():
                for item in batch.values():
                    if "cafe" in item["tags"] and item["href"] in urls:
                        backlinks[item["href"]].append(("С кафе", f"/podborki/{slug}/"))
        crumbs = [("Главная", "/"), ("Подборки", "/podborki/"), (title, f"/podborki/{slug}/")]
        members = [dict(title=by_url[url].title,href=url) for url in urls]
        page = page.replace('<p class="site-concept__eyebrow"><a href="/podborki/">Подборки</a></p>',
                            '<nav aria-label="Хлебные крошки"><a href="/">Главная</a> / <a href="/podborki/">Подборки</a></nav>')
        page = page.replace('<img class="catalog-card__', '<img width="480" height="320" class="catalog-card__')
        page = page.replace('loading="lazy"', 'fetchpriority="high"', 1)
        pending[path] = page.replace("</h1>", "</h1>"+body, 1).replace("</main>", schema(crumbs,members)+"</main>",1)
    for base in ("hotels", "kvartira","answers"):
        for path in (ROOT / base).glob("*/index.html"):
            url = f"/{base}/{path.parent.name}/"
            if url in backlinks or MARK in path.read_text():
                add_links(path, backlinks[url],pending)
