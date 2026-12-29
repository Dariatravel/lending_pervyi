"""Подготовить новые файлы CRM и выложить список отмеченных для сайта."""

import argparse
import json
import os
import re
import subprocess
from itertools import groupby
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from crm_web_media import BUCKET, optimize
from hotel_photos import ensure_photos, inventory, web_key
from yandex_storage import _s3_client

MANIFEST_PREFIX = "media/crm-catalog/v1"
BASELINE_SITEMAP = Path(__file__).resolve().parents[1] / "sitemap.xml"
QUERY = """
WITH unique_slugs AS (
  SELECT slug, min(hotel_id::text)::uuid AS hotel_id
  FROM public.hotel_filters
  WHERE hotel_id IS NOT NULL AND slug IS NOT NULL
  GROUP BY slug
  HAVING count(DISTINCT hotel_id) = 1
)
SELECT row_to_json(entry)
FROM (
  SELECT m.id, m.hotel_id, m.storage_key AS key, m.kind, m.content_etag AS etag,
    m.site_publish_requested,
    ARRAY(SELECT s.slug FROM unique_slugs s
      WHERE s.hotel_id = m.hotel_id AND (m.site_slug IS NULL OR m.site_slug = s.slug)
      ORDER BY s.slug) AS slugs
  FROM public.hotel_media m
  WHERE m.source = 'upload' AND m.site_removed_at IS NULL
    AND m.site_publish_requested IS NOT NULL
  ORDER BY m.hotel_id, m.created_at DESC, m.id
) entry
"""


def read_uploads():
    parts = urlsplit(os.environ["SUPABASE_DB_URL"])
    env = {
        **os.environ,
        "PGHOST": parts.hostname,
        "PGPORT": str(parts.port or 5432),
        "PGUSER": unquote(parts.username or ""),
        "PGPASSWORD": unquote(parts.password or ""),
        "PGDATABASE": unquote(parts.path.lstrip("/")),
        "PGSSLMODE": "require",
        "PGOPTIONS": "-c default_transaction_read_only=on -c statement_timeout=20000",
    }
    env.pop("SUPABASE_DB_URL")
    output = subprocess.check_output(
        ["psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-c", QUERY],
        env=env, text=True, timeout=30,
    )
    return [json.loads(line) for line in output.splitlines() if line]


def valid_upload(row):
    hotel = re.escape(row["hotel_id"])
    pattern = {
        "photo": r"large/[0-9a-f]{64}\.jpg",
        "video": r"video/[a-zA-Z0-9_-]+\.(?:mp4|mov|webm)",
    }.get(row["kind"])
    return bool(pattern and re.fullmatch(f"media/photobank/{hotel}/" + pattern, row["key"] or ""))


def build_manifest(rows, local_state, catalog, convert, *, recheck=False):
    cache = {}
    manifest = {}
    rows = (row for row in rows if valid_upload(row))
    for hotel_id, group in groupby(rows, key=lambda row: row["hotel_id"]):
        group = list(group)
        pending = []
        for row in group:
            known = local_state.get(row["id"])
            if row["kind"] == "video" and (not row["site_publish_requested"]
                    or sum(slug in catalog for slug in row["slugs"]) != 1):
                continue
            if (known and (row["kind"] == "photo" or recheck) and (row["etag"] or row["kind"] == "video")
                    and (known["key"], known["etag"]) == (row["key"], row["etag"])):
                cache[row["id"]] = known
            elif not recheck:
                pending.append(row)
        # optimize получает старейшие впереди, чтобы его обратный порядок
        # сначала обрабатывал свежие загрузки.
        assets = convert({"hotel_id": hotel_id, "media": pending[::-1]}, {}, require_format=True) if pending else {}
        for row in group:
            asset = assets.get(row["id"])
            if row["kind"] == "video" and row["site_publish_requested"] and not recheck:
                asset = asset or row["key"]
            if asset:
                cache[row["id"]] = {"key": row["key"], "etag": row["etag"], "asset": asset}
            paths = [catalog[slug] for slug in row["slugs"] if slug in catalog]
            if row["site_publish_requested"] and row["id"] in cache and len(paths) == 1:
                entry = {
                    "id": row["id"], "kind": row["kind"],
                    "key": cache[row["id"]]["asset"],
                }
                if row["kind"] == "video" and entry["key"] != row["key"]:
                    entry["original"] = row["key"]
                manifest.setdefault(paths[0], []).append(entry)
    return cache, manifest


def site_paths(sitemap_path):
    catalog = {}
    ambiguous = set()
    sitemap = ElementTree.parse(sitemap_path)
    if sitemap.getroot().tag != "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset":
        raise ValueError("Карта сайта не содержит списка страниц")
    for location in sitemap.findall(".//{*}loc"):
        path = urlsplit(location.text or "").path
        match = re.fullmatch(r"/(?:hotels|kvartira)/([a-z0-9-]+)/", path)
        if not match:
            continue
        slug = match[1]
        if slug in catalog and catalog[slug] != path:
            ambiguous.add(slug)
        catalog[slug] = path
    return {slug: path for slug, path in catalog.items() if slug not in ambiguous}


def add_photo_sizes(client, manifest, cache):
    # Only for explicitly published attachments. A stale cached WebP must
    # never borrow a different file's responsive copies.
    photos = [item for items in manifest.values() for item in items if item["kind"] == "photo"]
    if not photos:
        return
    try:
        available = inventory(client, {"photobank"})
    except Exception as exc:
        print(f"Размеры отложены ({type(exc).__name__})")
        return
    by_key = {cache[item["id"]]["key"] for item in photos}
    ready = ensure_photos(client, by_key, available, budget=90)
    for item in photos:
        key = cache[item["id"]]["key"]
        if key in ready and item["key"] == web_key(key, available[key]):
            item["responsive"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--sitemap", type=Path, default=BASELINE_SITEMAP)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows = read_uploads()
    valid = [row for row in rows if valid_upload(row)]
    catalog = site_paths(args.sitemap)
    if len(catalog) * 10 < len(site_paths(BASELINE_SITEMAP)) * 9:
        raise ValueError("Карта сайта неполная. Публикация медиа отложена")
    if not args.apply:
        print(f"Загрузок: {len(valid)}; отмечено для сайта: {sum(row['site_publish_requested'] for row in valid)}")
        return
    previous = json.loads(args.state.read_text()) if args.state.exists() else {}
    cache, prepared = build_manifest(valid, previous.get("cache", {}), catalog, optimize)
    client = _s3_client()
    add_photo_sizes(client, prepared, cache)
    ready = {item["key"] for group in prepared.values() for item in group if item.get("responsive")}
    # Re-read publication flags after conversion, including removals during the job.
    _, manifest = build_manifest(read_uploads(), cache, catalog, None, recheck=True)
    for items in manifest.values():
        for item in items:
            if item["key"] in ready:
                item["responsive"] = True
    former = dict(previous.get("manifest", {}))
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=MANIFEST_PREFIX + "/"):
        for item in page.get("Contents", []):
            relative = item["Key"].removeprefix(MANIFEST_PREFIX)
            if re.fullmatch(r"/(?:hotels|kvartira)/[a-z0-9-]+\.json", relative):
                former.setdefault(relative.removesuffix(".json") + "/", None)
    changed = {path for path in former.keys() | manifest.keys()
               if path not in former or former[path] != manifest.get(path, [])}
    for path in sorted(changed):
        client.put_object(
            Bucket=BUCKET, Key=f"{MANIFEST_PREFIX}/{path.strip('/')}.json",
            Body=json.dumps(manifest.get(path, [])).encode(),
            ContentType="application/json", CacheControl="public, max-age=60",
        )
    args.state.parent.mkdir(parents=True, exist_ok=True)
    temp = args.state.with_suffix(".tmp")
    saved_manifests = {path: manifest.get(path, []) for path in former.keys() | manifest.keys()}
    temp.write_text(json.dumps({"cache": cache, "manifest": saved_manifests}), encoding="utf-8")
    temp.replace(args.state)
    print(f"Подготовлено: {len(cache)}; опубликовано: {sum(map(len, manifest.values()))}")


if __name__ == "__main__":
    main()
