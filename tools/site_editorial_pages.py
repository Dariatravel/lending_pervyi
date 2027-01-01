"""A pure overlay over the site's current checkout, after all catalog generators.

No source HTML is changed. Each run starts from the original catalog and blog.
"""
from __future__ import annotations

import json
import re
import warnings
from collections import defaultdict
from datetime import date
from html import escape as esc

from bs4 import BeautifulSoup

from site_editorial_feed import (
    CDN, SECTIONS, STATE, PENDING, LIMIT, active, latest, moscow_day, read_object, decode, require, validate,
)
from site_editorial_ui import (
    SCRIPT, STYLE, cover, gallery, hotel_card, limit, plain, post_card, rich,
)

SITE = "https://абхазберег.рф"
ARTICLE_SAMPLE = "blog/delfinariy-v-abhazii-gagra/index.html"
SET_SAMPLE = "podborki/novyy-god-2027/index.html"
CATALOG = "data/catalog-index.json"
BLOG = "data/blog-posts.json"
INDEX = "podborki/index.html"
SPECIAL = "/posts/"
EMPTY = {"version": 1, "items": [], "hidden": []}


def html(value):
    return BeautifulSoup(value, "html.parser")


def route(row):
    return f'/{SECTIONS[row["kind"]]}/{row["slug"]}/'


def key(path):
    return path.lstrip("/") + "index.html"


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def latest_day(rows):
    if any(not row["until_day"] for row in rows):
        return None
    return max((row["until_day"] for row in rows), default=None)


def earlier(a, b):
    return min(a, b) if a and b else a or b


def russian_date(iso):
    if not iso:
        return ""
    day = date.fromisoformat(iso)
    month = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    return f"{day.day} {month[day.month - 1]} {day.year}"


def metadata(doc, row, path, image=""):
    title = row["title"]
    desc = row["seo"] or plain(row["intro"]) or plain(row["body"])[:200] or title
    doc.title.string = title + " — АБХАЗБЕРЕГ"
    doc.select_one('link[rel="canonical"]')["href"] = SITE + path
    for node in doc.select('script[type="application/ld+json"],meta[name^="twitter:"]'):
        node.decompose()
    for name, value in (("description", desc), ("og:url", SITE + path),
                        ("og:title", title), ("og:description", desc), ("og:image", image),
                        ("og:type", "article" if row["kind"] == "article" else "website")):
        attr = "property" if name.startswith("og:") else "name"
        node = doc.head.find("meta", attrs={attr: name})
        if not value:
            if node:
                node.decompose()
            continue
        if not node:
            node = doc.new_tag("meta", attrs={attr: name})
            doc.head.append(node)
        node["content"] = value
    schema = {"@context": "https://schema.org", "@type": {
        "article": "Article", "collection": "CollectionPage", "post": "WebPage"
    }[row["kind"]], "headline": title, "description": desc, "url": SITE + path}
    if image:
        schema["image"] = image
    if row.get("article_day"):
        schema["datePublished"] = row["article_day"]
    ld = doc.new_tag("script", type="application/ld+json")
    ld.string = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c")
    doc.head.append(ld)


def notice(path):
    parent = "/" + path.strip("/").split("/")[0] + "/"
    if parent == SPECIAL:
        parent = "/podborki/"
    return (f'<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="robots" '
            f'content="noindex,follow"><meta http-equiv="refresh" content="0;url={parent}">'
            f'<title>Материал снят с публикации</title><a href="{parent}">Перейти к разделу</a></html>').encode()


def link_for_hotel(hotel):
    return f'<a href="/hotels/{esc(hotel["slug"])}/">{esc(hotel["title"])}</a>'


def article(doc, row, old, hotels):
    title = esc(row["title"])
    path = route(row)
    excerpt = plain(row["intro"]) or row["seo"] or plain(row["body"])[:180]
    iso = row["article_day"] or old.get("iso_date", "")
    tags = [s.strip() for s in row["tags"].split(",") if s.strip()] or old.get("tags", [])
    category = row["category"] or old.get("card_tag") or "Полезно узнать"
    image = cover(row) or old.get("image", "")
    record = {**old, "slug": row["slug"], "title": row["title"], "excerpt": excerpt,
              "iso_date": iso, "card_tag": category, "tags": tags, "image": image}
    if not old:
        record["editorial"] = True
    if any(m["kind"] == "photo" for m in row["media"]):
        record["direct_image"] = True
    image_url = image
    if image and not image.startswith("https://"):
        image_url = CDN + "blog/" + image
    if old and not row["media"] and (not row["cover"] or row["cover"] == old.get("image")):
        record["image"] = old.get("image", "")
    if iso:
        row = dict(row, article_day=iso)
    metadata(doc, row, path, image_url)
    source = doc.select_one(".blog-source") if old else None
    original = doc.select_one(".blog-article__cover-inline") if old else None
    if row["media"]:
        media = gallery(row)
    elif original and record["image"] == old.get("image"):
        media = str(original)
    elif image_url:
        media = f'<img class="blog-article__cover-inline" src="{esc(image_url)}" alt="{title}">'
    else:
        media = ""
    date_text = f'<time datetime="{iso}">{russian_date(iso)}</time>' if iso else ""
    tag_html = "".join(f"<span>{esc(t)}</span>" for t in tags)
    lead = rich(row["intro"], inline=True) or esc(excerpt)
    related = [link_for_hotel(hotels[k]) for k in dict.fromkeys([row["hotel"], *row["related"]])
               if row["on_hotel"] and k in hotels]
    related_html = ('<section class="blog-note-card"><h2>Где остановиться</h2>'
                    + "".join(f"<p>{x}</p>" for x in related) + "</section>") if related else ""
    main = doc.select_one("article.blog-article")
    main.clear()
    main.append(html(f"""
      <p class="blog-breadcrumbs"><a href="/">Главная</a> / <a href="/blog/">Полезно узнать</a> / {title}</p>
      <p class="site-concept__eyebrow">{esc(category)}</p>
      <h1>{title}</h1><p class="blog-hero__lead">{lead}</p>
      <div class="blog-tags">{tag_html}</div>
      <div class="blog-article__meta-row">{date_text}<span>Чтение: {row['minutes']} мин.</span></div>
      <div class="blog-article__layout"><div class="blog-article__main">
        <div class="blog-article__content blog-article__content--sections">
          {media}{rich(row['body'])}{str(source) if source else ''}
        </div></div>
        <aside class="blog-article__aside">
          <section class="blog-note-card"><h2>О чём материал</h2><p>{esc(excerpt)}</p></section>
          {related_html}
          <section class="blog-note-card"><h2>Нужна помощь с выбором?</h2>
          <p>Напишите мне — подскажу по вашему запросу.</p>
          <a class="btn-book" href="#contacts">Написать мне</a></section>
        </aside></div>"""))
    image_tag = (f'<a class="blog-card__image-link" href="{path}"><img src="{esc(image_url)}" '
                 f'alt="{title}" loading="lazy"></a>') if image_url else ""
    card = f"""<article class="blog-card"{limit(row['until_day'])}>{image_tag}
        <div class="blog-card__body"><p class="blog-card__meta"><span>{esc(category)}</span>{date_text}</p>
        <h3><a href="{path}">{title}</a></h3><p>{esc(excerpt)}</p>
        <a class="blog-card__cta" href="{path}">Читать статью</a></div></article>"""
    return record, card


def listing_page(doc, row, path, body, hotels):
    metadata(doc, row, path, cover(row))
    hero = doc.select_one(".podborki-hero")
    hero.h1.string = row["title"]
    if row["kind"] == "post":
        hero.select_one("a").string = "Все подборки"
        hero["class"].append("ed-post-hero")
        hotel = hotels.get(row["hotel"])
        hotel_link = f"<p>{link_for_hotel(hotel)}</p>" if hotel else ""
        end = f'<p>Действует по {russian_date(row["until_day"])}</p>' if row["until_day"] else ""
        location = f'<p>{esc(row["location"])}</p>' if row["location"] else ""
        offer = f'<p class="ed-offer">{esc(row["offer_text"])}</p>' if row["offer_text"] else ""
        body = (f'<article class="ed-content">{gallery(row)}{location}{rich(row["intro"])}'
                f'{rich(row["body"])}{offer}{end}{hotel_link}'
                '<a class="btn-book" href="/#contacts">Уточнить наличие</a></article>')
    else:
        body = gallery(row) + rich(row["intro"]) + rich(row["body"]) + body
    section = doc.select_one(".podborki-body")
    section.clear()
    section["aria-label"] = row["title"]
    section.append(html(body))


def grouped_cards(rows, cards):
    regions = defaultdict(list)
    for row in rows:
        regions[row["location"]].append(post_card(row))
    if cards:
        regions["Отели" if rows else ""].extend(hotel_card(hotel) for hotel in cards)
    result = []
    for label, region in regions.items():
        name = f'<h2 class="podborki-region">{esc(label)}</h2>' if label else ""
        result.append(f'<div data-ed-group>{name}<div class="catalog-grid podborki-catalog-grid">'
                      f'{"".join(region)}</div></div>')
    return "".join(result)


def set_link(row, path, through, image):
    photo = f'<img class="podborki-index__photo" src="{esc(image)}" alt="" loading="lazy">' if image else ""
    return (f'<li{limit(through)}><a class="podborki-index__link podborki-index__link--default" data-editorial="crm" href="{path}">'
            f'<span class="podborki-index__visual podborki-index__visual--photo" aria-hidden="true">'
            f'{photo}</span><span class="podborki-index__title">{esc(row["title"])}</span></a></li>')


def sitemap(original, add, remove):
    # Preserve the site's existing formatting and lastmod values for unchanged URLs.
    from urllib.parse import urlsplit
    found = set()

    def keep(match):
        path = urlsplit(match[1]).path
        found.add(path)
        return "" if path in remove else match[0]

    text = re.sub(r"<url>\s*<loc>([^<]+)</loc>.*?</url>", keep, original, flags=re.S)
    extra = "".join(f"  <url><loc>{SITE}{path}</loc></url>\n" for path in sorted(add - found))
    require("</urlset>" in text)
    return text.replace("</urlset>", extra + "</urlset>").encode()


def render(root, feed, previous=None, day=None, public_files=(), pending=()):
    """Return {site-relative path: bytes}; never write into the source directory."""
    validate(feed)
    previous = validate(previous or EMPTY)
    day = day or moscow_day()
    rows = [row for row in feed["items"] if active(row, day)]
    hidden = {route(row) for row in feed["hidden"]}
    old_routes = {route(row) for row in previous["items"] + previous["hidden"]} | set(pending)
    prior_collections = {route(row) for row in previous["items"] if row["kind"] == "collection"}
    if any(row.get("special") for row in previous["items"]):
        old_routes.add(SPECIAL)
    if not (old_routes or hidden or feed["items"]):
        return {}

    def text(name):
        return (root / name).read_text(encoding="utf-8")

    def read(name):
        return json.loads(text(name))

    original_blog = {x["slug"]: x for x in read(BLOG)}
    hotels = {x["slug"]: x for x in read(CATALOG)["listings"]
              if x["source_kind"] == "hotel" and x.get("is_active", True)
              and (root / "hotels" / x["slug"] / "index.html").is_file()}
    docs, output, live = {}, {}, {}
    hotel_entries = defaultdict(list)

    def page(name):
        if name not in docs:
            docs[name] = html(text(name))
        return docs[name]

    def generated(row, template, path, through, old=None):
        if (root / key(path)).exists() and old is None:
            raise ValueError(f"Адрес {path} уже занят. Измените адрес в разделе «Адрес страницы и SEO» в CRM.")
        doc = html(text(template))
        if through:
            doc.main["data-ed-through"] = through
            doc.main["data-ed-page"] = "/blog/" if row["kind"] == "article" else "/podborki/"
        docs[key(path)] = doc
        live[path] = through
        return doc

    posts = [row for row in rows if row["kind"] == "post"]
    sets = [row for row in rows if row["kind"] == "collection"]
    groups = []
    for row in sets:
        path = route(row)
        # A later catalog import can reclaim a previously generated URL.
        # Preserve the source page even when CRM is down and we use a cached feed.
        if path in prior_collections and (root / key(path)).exists():
            warnings.warn(f"Пропущена подборка CRM: адрес {path} уже занят на сайте", stacklevel=2)
            continue
        selected = [post for post in posts if row["slug"] in post["collections"]]
        cards = [hotels[k] for k in dict.fromkeys(row["cards"]) if k in hotels]
        if not (cards or selected):
            continue
        until = earlier(row["until_day"], None if cards else latest_day(selected))
        groups.append((row, route(row), until, selected, cards))
    special = [post for post in posts if post["special"]]
    if special:
        shortcut = dict(EMPTY_ROW, title="Спецпредложения")
        groups.append((shortcut, SPECIAL, latest_day(special), special, []))

    for row, path, through, members, cards in groups:
        doc = generated(row, SET_SAMPLE, path, through)
        listing_page(doc, row, path, grouped_cards(members, cards), hotels)
        image = cover(row) or next((cover(p) for p in members if cover(p)), "")
        image = image or next((h["cover_url"] for h in cards if h.get("cover_url")), "")
        item = html(set_link(row, path, through, image))
        page(INDEX).select_one(".podborki-index-list").insert(0, item)

    for post in posts:
        on_hotel = post["on_hotel"] and post["hotel"] in hotels
        through = post["until_day"]
        if not (post["in_catalog"] or post["special"] or on_hotel):
            memberships = [row for row, _, _, members, _ in groups if post in members]
            if not memberships:
                continue
            through = earlier(through, latest_day(memberships))
        path = route(post)
        doc = generated(post, SET_SAMPLE, path, through)
        listing_page(doc, post, path, "", hotels)
        if on_hotel:
            hotel_entries[post["hotel"]].append(post_card(post))

    general = "".join(post_card(p) for p in posts if p["in_catalog"])
    if general:
        page("index.html").select_one("#catalog-grid").insert_before(html(
            f'<div data-ed-group class="catalog-grid ed-general">{general}</div>'))
    if special:
        page("index.html").select_one(".site-concept__filter-pills").append(html(
            f'<a href="{SPECIAL}"{limit(latest_day(special))}>Спецпредложения</a>'))

    blog = dict(original_blog)
    new_cards = []
    for row in rows:
        if row["kind"] != "article":
            continue
        path, slug = route(row), row["slug"]
        old = original_blog.get(slug)
        doc = generated(row, key(path) if old else ARTICLE_SAMPLE, path, row["until_day"], old)
        record, card = article(doc, row, old or {}, hotels)
        blog[slug] = record
        listing = page("blog/index.html")
        matches = listing.select(f'.blog-card:has(a[href="{path}"])')
        if matches:
            matches[0].replace_with(html(card))
            for duplicate in matches[1:]:
                duplicate.decompose()
        else:
            new_cards.append(card)
        if row["on_hotel"]:
            for hotel in set([row["hotel"], *row["related"]]) & hotels.keys():
                hotel_entries[hotel].append(card)

    for name, entries in hotel_entries.items():
        doc = page(f"hotels/{name}/index.html")
        target = doc.select_one(".hotel-site-concept__similar, [data-similar-listings]")
        linked = html('<section class="section ed-hotel" data-ed-group><h2>Ещё об отеле</h2>'
                      '<div class="catalog-grid">' + "".join(entries) + '</div></section>')
        if target:
            target.insert_before(linked)
        else:
            doc.main.append(linked)

    for path in hidden:
        if path.startswith("/blog/"):
            blog.pop(path.split("/")[2], None)
            listing = page("blog/index.html")
            for card in listing.select(f'.blog-card:has(a[href="{path}"])'):
                card.decompose()
        else:
            for a in page(INDEX).select(f'.podborki-index__link[href="{path}"]'):
                a.find_parent("li").decompose()

    if new_cards:
        group = html('<section data-ed-group class="site-concept__section-block blog-listing blog-listing-group" '
                     'id="from-editors"><div class="site-concept__section-head"><h2>Новые статьи</h2></div>'
                     '<div class="blog-grid">' + "".join(new_cards) + '</div></section>')
        listing = page("blog/index.html")
        listing.select_one(".blog-toc").insert_after(group)
        listing.select_one(".blog-toc__nav").insert(0, html('<a href="#from-editors">Новые статьи</a>'))
        listing.select_one(".blog-toc__lead").string = "Выберите интересующий раздел."
    if "blog/index.html" in docs:
        listing = page("blog/index.html")
        listing.select_one("#blog-toc-title").string = f"Все статьи · {len(blog)}"
        for section in listing.select(".blog-listing-group"):
            if not section.select_one(".blog-card"):
                for link in listing.select(f'.blog-toc__nav a[href="#{section["id"]}"]'):
                    link.decompose()
                section.decompose()
        output[BLOG] = encoded(sorted(blog.values(), key=lambda x: x.get("iso_date") or "", reverse=True))

    # A missing original may be a formerly generated route still present in storage.
    # No deletes. Restore any checked-in originals automatically through normal upload.
    candidates = old_routes | {route(r) for r in feed["items"]}
    if any(row["special"] for row in feed["items"]):
        candidates.add(SPECIAL)
    removed = hidden | {p for p in candidates - live.keys() if not (root / key(p)).exists()}
    for path in removed:
        output[key(path)] = notice(path)
    if live or removed:
        output["sitemap.xml"] = sitemap(text("sitemap.xml"), set(live), removed)

    # Keep navigation, cross-links and quick picks consistent with hidden pages.
    if removed:
        paths = tuple(x.encode() for x in removed)
        for file in {root / "index.html", *public_files}:
            if file.name != "index.html":
                continue
            name = file.relative_to(root).as_posix()
            if name in docs or name in output:
                continue
            raw = file.read_bytes()
            if any(path in raw for path in paths):
                page(name)

    for name, doc in docs.items():
        if name in output:
            continue
        for anchor in list(doc.find_all("a", href=True)):
            if not anchor.attrs:
                continue
            dest = anchor["href"].split("#")[0].split("?")[0].removeprefix(SITE)
            if dest in removed:
                if anchor.find_parent("li") and "podborki-index__link" in anchor.get("class", []):
                    anchor.find_parent("li").decompose()
                elif anchor.find_parent("nav") or anchor.find_parent(class_="site-concept__filter-pills"):
                    anchor.decompose()
                else:
                    anchor.unwrap()
            elif live.get(dest):
                anchor["data-ed-through"] = live[dest]
        style = doc.new_tag("style")
        style.string = STYLE
        doc.head.append(style)
        script = doc.new_tag("script")
        script.string = SCRIPT
        doc.body.append(script)
        output[name] = str(doc).encode()
    return output


EMPTY_DOC = {"type": "doc", "content": [{"type": "paragraph"}]}
EMPTY_ROW = dict(kind="collection", title="", cover="", media=[], intro=EMPTY_DOC, body=EMPTY_DOC, seo="")


def private_json(client, bucket, key, payload):
    raw = encoded(payload)
    require(len(raw) <= LIMIT)
    client.put_object(Bucket=bucket, Key=key, Body=raw,
                      ContentType="application/json", CacheControl="no-store")


def publish(root, client, bucket, files, send):
    """Journal only generated routes before uploading. Retry also recovers partial runs."""
    saved = read_object(client, bucket, STATE)
    previous = decode(saved) if saved is not None else None
    raw = read_object(client, bucket, PENDING)
    pending = json.loads(raw) if raw is not None else []
    require(isinstance(pending, list))
    for path in pending:
        require(path == SPECIAL or re.fullmatch(r"/(?:posts|blog|podborki)/[a-z0-9][a-z0-9-]{0,199}/", path))
    feed = latest(previous)
    overlay = render(root, feed, previous, public_files=files, pending=pending)
    require(len(encoded(feed)) <= LIMIT)
    created = {route(row) for row in feed["items"] if not (root / key(route(row))).exists()}
    if key(SPECIAL) in overlay:
        created.add(SPECIAL)
    journal = set(pending) | created
    if journal:
        private_json(client, bucket, PENDING, sorted(journal))
    count = send(overlay)
    if feed != previous:
        private_json(client, bucket, STATE, feed)
    if journal:
        private_json(client, bucket, PENDING, [])
    return count
