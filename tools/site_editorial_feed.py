"""Read the public CRM feed only at site build time. Never use CRM credentials."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import date, datetime
from http.client import HTTPException
from urllib.parse import urlsplit, unquote
from zoneinfo import ZoneInfo

URL = "https://abhazbereg.online/api/public/site-editorial"
STATE = "data/site-editorial-build-v1.json"
PENDING = "data/site-editorial-pending-v1.json"
LIMIT = 16 * 1024 * 1024
CDN = "https://media.xn--80aacbklan7f0b.xn--p1ai/media/"
MEDIA_ROOTS = (CDN, "https://storage.yandexcloud.net/abhazbereg-media/media/",
               "https://abhazbereg-media.storage.yandexcloud.net/media/")
SECTIONS = {"article": "blog", "post": "posts", "collection": "podborki"}
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,199}")
LOCAL = re.compile(r"/(?:[a-z0-9][a-z0-9-]*/){1,4}")
TAGS = {"strong": "strong", "em": "em", "underline": "u", "strike": "s"}


def moscow_day():
    return datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()


def require(value):
    if not value:
        raise ValueError("Invalid public editorial snapshot")


def slug(value):
    require(isinstance(value, str) and SLUG.fullmatch(value))
    return value


def sequence(value):
    require(isinstance(value, list))
    return value


def string(value, limit=500_000):
    require(isinstance(value, str) and len(value) <= limit and "\x00" not in value)
    value.encode("utf-8")
    return value


def media_url(value, kind):
    url = string(value, 2048)
    require(not re.search(r"[\s\\\x00-\x1f]", url))
    base = next((p.removesuffix("media/") for p in MEDIA_ROOTS if url.startswith(p.removesuffix("media/"))), None)
    require(base)
    if not url.startswith(MEDIA_ROOTS):
        asset = url.removeprefix(base)
        if kind == "photo":
            require(re.fullmatch(r"ads/photo/[a-f0-9]{64}/(?:large|post)\.jpg", asset, re.I))
        else:
            require(re.fullmatch(r"ads/video/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\.(?:mp4|mov|webm)", asset, re.I))
    parsed = urlsplit(url)
    # No signed links or credentials in the stored snapshot.
    require(not parsed.fragment and not parsed.query)
    path = unquote(parsed.path)
    require("\\" not in path and "%" not in path and not {".", ".."} & set(path.split("/")))
    require(path.rsplit("/", 1)[-1])
    return url


def validate_doc(doc):
    require(doc["type"] == "doc" and 1 <= len(sequence(doc["content"])) <= 3000)
    for block in doc["content"]:
        require(block["type"] in ("heading", "paragraph"))
        for run in sequence(block.get("content", [])):
            require(run["type"] == "text" and string(run["text"]))
            marks = sequence(run.get("marks", []))
            require(len(marks) <= 5)
            for mark in marks:
                if mark["type"] == "siteLink":
                    require(LOCAL.fullmatch(string(mark["attrs"]["path"], 300)))
                else:
                    require(mark["type"] in TAGS)


def validate(snapshot):
    """Reject the entire response on errors. A successful empty feed is meaningful."""
    require(isinstance(snapshot, dict) and type(snapshot["version"]) is int and snapshot["version"] == 1)
    seen = set()
    for name in ("items", "hidden"):
        for row in sequence(snapshot[name]):
            kind, key = row["kind"], slug(row["slug"])
            require(kind in SECTIONS and (kind, key) not in seen)
            seen.add((kind, key))
            if name == "hidden":
                require(kind != "post")
                continue
            require(string(row["title"], 200).strip())
            for field in ("seo", "badge", "location", "offer_text", "category", "tags", "cover"):
                string(row[field], 4000)
            require(not row["cover"] or re.fullmatch(r"[a-zA-Z0-9_-]+\.(jpg|jpeg|png|webp)", row["cover"], re.I))
            for field in ("from_day", "until_day", "article_day"):
                value = row[field]
                if value is not None:
                    require(date.fromisoformat(value).isoformat() == value)
            require(not row["from_day"] or not row["until_day"] or row["from_day"] <= row["until_day"])
            if kind == "article":
                require(type(row["minutes"]) is int and row["minutes"] >= 1)
            for field in ("in_catalog", "special", "on_hotel"):
                require(type(row[field]) is bool)
            if row["hotel"] is not None:
                slug(row["hotel"])
            for field in ("collections", "related", "cards"):
                for key in sequence(row[field]):
                    slug(key)
            for field in ("intro", "body"):
                validate_doc(row[field])
            require(len(sequence(row["colors"])) == 3)
            for color in row["colors"]:
                require(re.fullmatch(r"#[a-fA-F0-9]{6}", color))
            require(len(sequence(row["media"])) <= 50)
            for media in row["media"]:
                require(media["kind"] in ("photo", "video"))
                media_url(media["url"], media["kind"])
    return snapshot


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def decode(raw):
    require(len(raw) <= LIMIT)
    return validate(json.loads(raw.decode("utf-8")))


def fetch():
    with urllib.request.build_opener(NoRedirect).open(URL, timeout=12) as response:
        require(response.status == 200 and response.geturl() == URL)
        return decode(response.read(LIMIT + 1))


def latest(previous, fetcher=fetch):
    try:
        return validate(fetcher())
    except (OSError, HTTPException, ValueError, TypeError, KeyError, RecursionError, OverflowError) as error:
        if previous is None:
            raise RuntimeError("Нет проверенного снимка CRM. Выкладка остановлена до загрузки файлов.") from error
        print("Выдача CRM недоступна. Использован последний проверенный снимок.", type(error).__name__)
        return validate(previous)


def read_object(client, bucket, key):
    try:
        response = client.get_object(Bucket=bucket, Key=key)
    except client.exceptions.NoSuchKey:
        return None
    stream = response["Body"]
    try:
        raw = stream.read(LIMIT + 1)
        require(len(raw) <= LIMIT)
        return raw
    finally:
        stream.close()


def active(row, day):
    return (not row["from_day"] or row["from_day"] <= day) and (
        not row["until_day"] or day <= row["until_day"]
    )
