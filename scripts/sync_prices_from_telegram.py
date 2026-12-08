#!/usr/bin/env python3
"""Обновить блок ЦЕНЫ на страницах из постов Telegram (Telethon + render_prices_html)."""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup
from telethon import TelegramClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from kira_public_export import has_crm_snapshot  # noqa: E402

from audit_telegram_site_prices import (  # noqa: E402
    KV_PRICES_AUDIT,
    OUT_REPORT,
    Row,
    audit_all,
    compare_lists,
    compare_ordered,
    fetch_post_texts_batch,
    load_hotel_jobs,
    load_kv_jobs,
    load_supabase_kv_message_ids,
    resolve_hotel_source_id,
    resolve_kv_message_id,
    site_price_lines_ordered,
    telegram_price_lines_ordered,
    write_report,
)
from sync_catalog_from_telegram import (  # noqa: E402
    API_HASH,
    API_ID,
    ENV_FILE,
    SESSION,
    SupabaseClient,
    render_prices_html,
)
from telegram_runtime import connected_telegram_client, run_async_entrypoint  # noqa: E402

SYNC_REPORT = ROOT / "output" / "telegram_prices_sync_report.txt"
KV_SYNC_REPORT = ROOT / "output" / "telegram_kv_prices_sync_report.txt"


def load_env(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()
    return data


def replace_prices_block(html_text: str, prices_html: str, slug: str = '') -> str | None:
    if not prices_html.strip():
        return None
    soup = BeautifulSoup(html_text, "html.parser")
    section = soup.select_one("section.hotel-price-section")
    new_soup = BeautifulSoup(prices_html, "html.parser")
    new_section = new_soup.select_one("section.hotel-price-section")
    if not new_section:
        return None
    if section:
        section.replace_with(new_section)
    else:
        main = soup.select_one("main.hotel-site-concept") or soup.select_one("main")
        if not main:
            return None
        main.append(new_section)
    updated = str(soup)
    if slug in {'gega-otel-s-basseynom-i-zavtrakami-5510', 'shambala-eko-otel-na-beregu-morya-s-basseynom-5520'}:
        from supplemental_store import apply_to_page_html
        updated = apply_to_page_html(updated, slug)
    return updated


async def sync_prices(dry_run: bool = False, kv_only: bool = False, sync_all: bool = False) -> int:
    rows: list[Row] = []
    await audit_all(rows, kv_only=kv_only)
    report_path = KV_PRICES_AUDIT if kv_only else OUT_REPORT
    write_report(rows, report_path, kv_only=kv_only)

    if sync_all:
        to_fix = [
            r
            for r in rows
            if r.status not in {"FETCH_FAIL", "MISSING_FILE", "NO_TG_PRICES"}
            and r.message_id > 0
            and r.channel in {"abhazbooking", "abhkvartira"}
        ]
    else:
        to_fix = [
            r
            for r in rows
            if r.status in {"MISMATCH", "NO_SITE_PRICES"}
            and r.message_id > 0
            and r.channel in {"abhazbooking", "abhkvartira"}
        ]
    to_fix = [row for row in to_fix if not has_crm_snapshot(row.slug)]
    if kv_only:
        to_fix = [r for r in to_fix if r.kind == "kvartira"]

    env = load_env(ENV_FILE)
    supa = SupabaseClient(
        url=env.get("SUPABASE_URL", "").rstrip("/"),
        service_key=env.get("SUPABASE_SERVICE_ROLE_KEY", ""),
    )
    listings = {f'{r.get("source_kind")}:{r.get("slug")}': r for r in supa.fetch_listings()}

    hotel_map = {}
    if not kv_only:
        hotel_map = {
            resolve_hotel_source_id(path.read_text(encoding="utf-8"), sid): (slug, path)
            for slug, path, sid in load_hotel_jobs()
            if path.is_file()
        }
    supabase_kv_ids = load_supabase_kv_message_ids()
    kv_map = {}
    for slug, path, sid in load_kv_jobs():
        if path.is_file():
            html_text = path.read_text(encoding="utf-8")
            mid = resolve_kv_message_id(html_text, slug, sid, supabase_kv_ids)
            if mid:
                kv_map[mid] = (slug, path)

    hotel_ids = sorted({r.message_id for r in to_fix if r.kind == "hotel"})
    kv_ids = sorted({r.message_id for r in to_fix if r.kind == "kvartira"})
    hotel_texts: dict[int, str] = {}
    kv_texts: dict[int, str] = {}
    if hotel_ids or kv_ids:
        async with connected_telegram_client(SESSION, API_ID, API_HASH, receive_updates=False) as client:
            if hotel_ids:
                hotel_texts = await fetch_post_texts_batch(client, "abhazbooking", hotel_ids)
            if kv_ids:
                kv_texts = await fetch_post_texts_batch(client, "abhkvartira", kv_ids)

    updated: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    for row in to_fix:
        raw = hotel_texts.get(row.message_id, "") if row.kind == "hotel" else kv_texts.get(row.message_id, "")
        if not raw:
            failed.append(f'{row.slug}: empty telegram text')
            continue
        from sync_abhazbooking_2026 import parse_post  # noqa: WPS433

        parsed = parse_post(raw)
        prices = parsed.get("prices") or []
        prices_html = render_prices_html(prices)
        if not prices_html.strip():
            skipped.append(f"{row.slug}: no prices in post")
            continue

        if row.kind == "hotel":
            job = hotel_map.get(row.message_id)
            kind = "hotel"
        else:
            job = kv_map.get(row.message_id)
            kind = "kvartira"
        if not job:
            failed.append(f"{row.slug}: page not found")
            continue
        slug, path = job
        html_text = path.read_text(encoding="utf-8")
        tg_ordered = telegram_price_lines_ordered(raw)
        st_ordered = site_price_lines_ordered(html_text)
        missing, extra = compare_lists(tg_ordered, st_ordered)
        if not missing and not extra and compare_ordered(tg_ordered, st_ordered) and row.status != "NO_SITE_PRICES":
            skipped.append(f"{row.slug}: already OK after audit")
            continue

        new_html = replace_prices_block(html_text, prices_html, slug)
        if not new_html:
            failed.append(f"{row.slug}: could not patch HTML")
            continue
        if dry_run:
            updated.append(f"{row.slug}: dry-run")
            continue

        path.write_text(new_html, encoding="utf-8")
        listing = listings.get(f"{kind}:{slug}")
        if listing:
            details = dict(listing.get("details") or {})
            details["prices"] = prices
            supa.patch_listing(int(listing["id"]), {"details": details})
        updated.append(row.slug)

    lines = [
        "Синхронизация блока ЦЕНЫ из Telegram",
        "",
        f"Кандидатов: {len(to_fix)}",
        f"Обновлено: {len(updated)}",
        f"Пропущено: {len(skipped)}",
        f"Ошибок: {len(failed)}",
        "",
    ]
    if updated:
        lines.append("Обновлены:")
        lines.extend(f"- {x}" for x in updated)
    if skipped:
        lines.append("")
        lines.append("Пропущены:")
        lines.extend(f"- {x}" for x in skipped[:40])
    if failed:
        lines.append("")
        lines.append("Ошибки:")
        lines.extend(f"- {x}" for x in failed[:40])

    sync_report = KV_SYNC_REPORT if kv_only else SYNC_REPORT
    sync_report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def main() -> int:
    dry = "--dry-run" in sys.argv
    kv_only = "--kv-only" in sys.argv
    sync_all = "--all" in sys.argv
    return run_async_entrypoint(
        sync_prices(dry_run=dry, kv_only=kv_only, sync_all=sync_all),
        name="sync_prices_from_telegram",
        default_timeout=900,
    )


if __name__ == "__main__":
    raise SystemExit(main())
