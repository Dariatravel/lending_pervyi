"""Responsive copies for publicly rendered hotel images, including CRM and Telegram."""
import hashlib
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from image_variants import RESPONSIVE_WIDTHS, build_webp_variants, variant_key
from media_urls import LEGACY_MEDIA_BASE, YANDEX_MEDIA_BASE

BUCKET = "abhazbereg-media"
BANK = re.compile(r"media/photobank/([0-9a-f-]{36})/large/[0-9a-f]{64}\.jpg")
LEGACY = re.compile(r"media/(?:hotels|kvartira|cards|kvartira-cards)/[\w./-]+\.jpe?g", re.I)


def photo_key(url):
    for base in (LEGACY_MEDIA_BASE, YANDEX_MEDIA_BASE):
        if url.startswith(base + "/"):
            key = url[len(base)+1:].split("?")[0]
            if ".." not in key and (BANK.fullmatch(key) or LEGACY.fullmatch(key)):
                return key
    return None


def web_key(key, etag):
    """Match the version of the published large JPEG, never the clean original."""
    hotel = BANK.fullmatch(key)[1]
    version = hashlib.sha256(f"{key}:{etag}".encode()).hexdigest()
    return f"media/photobank/{hotel}/web-v1/{version}.webp"


def candidates(key, etag):
    base = web_key(key, etag) if BANK.fullmatch(key) else key
    return [variant_key(base, w) for w in RESPONSIVE_WIDTHS]


def inventory(client, folders):
    result = {}
    for folder in sorted(folders):
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=f"media/{folder}/"):
            for obj in page.get("Contents", []):
                if obj["Size"] and obj["Key"].lower().endswith((".jpg", ".jpeg", ".webp")):
                    result[obj["Key"]] = obj["ETag"]
    return result


def fill_one(client, key, etag, missing):
    response = client.get_object(Bucket=BUCKET, Key=key, IfMatch=etag)
    blob = response["Body"].read()
    for width, data in build_webp_variants(blob, widths=tuple(missing)):
        client.put_object(Bucket=BUCKET, Key=missing[width], Body=data, ContentType="image/webp",
                          CacheControl="public, max-age=31536000, immutable")


def ensure_photos(client, keys, available, budget=900):
    """The difference between published and ready objects is the retry queue."""
    deadline = time.monotonic() + budget

    def ensure(key):
        if not available.get(key):
            return key, None
        variants = candidates(key, available[key])
        missing = {w: v for w, v in zip(RESPONSIVE_WIDTHS, variants) if v not in available}
        if missing:
            if time.monotonic() >= deadline:
                return key, None
            try:
                fill_one(client, key, available[key], missing)
            except Exception as exc:
                # A partially written set will be picked up on the next run.
                print(f"::warning::Фото отложено {Path(key).name} ({type(exc).__name__})", flush=True)
                return key, None
        return key, variants

    ready = {}
    queue = sorted(set(keys), key=lambda k: (not BANK.fullmatch(k), k))
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i, (key, variants) in enumerate(pool.map(ensure, queue), 1):
            if variants:
                ready[key] = variants
            if i % 200 == 0:
                print(f"Проверено {i}, готовы {len(ready)}", flush=True)
    return ready


def srcset(variants):
    return ", ".join(f"{LEGACY_MEDIA_BASE}/{key} {width}w"
                     for width, key in zip(RESPONSIVE_WIDTHS, variants))
