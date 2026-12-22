#!/usr/bin/env python3
"""Ежедневная сверка сайта с Telegram-каналами (только чтение).

Часовой автосинк (watch-telegram) сообщает о том, что он сделал; о том, что
пропустил, он молчит — так «Феникс» и «Римма» месяц жили старыми данными
(06.10.2026). Эта сверка честная: для КАЖДОГО активного объекта берём пост
из канала и сравниваем с сайтом.

Что считается расхождением:
  * исходный пост удалён, а в теме квартиры есть новый — сайт отстал;
  * исходный пост удалён и замены нет — объект на сайте «висит»;
  * локация / пляж / вместимость / краткое описание / цены на сайте не
    совпадают с постом (та же логика, что у сторожа: site_mismatch_parts).

Пишет output/site-vs-telegram-report.txt и число находок в
output/site-vs-telegram-findings.txt (для шага уведомления в workflow).
Ничего на сайте не меняет; код возврата 0 даже при находках — это отчёт.

    python3 tools/audit_site_vs_telegram.py [--limit N]
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import copy
import html
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from telegram_runtime import connected_telegram_client  # noqa: E402
from watch_telegram_updates import (  # noqa: E402
    DEFAULT_API_HASH,
    DEFAULT_API_ID,
    find_topic_replacement,
    load_catalog_payload,
    load_env_files,
    load_watch_items,
    price_texts,
    site_mismatch_parts,
)
from sync_abhazbooking_2026 import parse_post  # noqa: E402

GRACE_SECONDS = 2 * 3600  # автосинк ходит раз в час; дважды по часу — с запасом
REPORT_PATH = ROOT / "output" / "site-vs-telegram-report.txt"
FINDINGS_PATH = ROOT / "output" / "site-vs-telegram-findings.txt"


# Живые цены этих страниц приходят из PMS, а не из прайса Telegram.
LIVE_PRICE_SLUGS = frozenset({
    "gega-otel-s-basseynom-i-zavtrakami-5510",
    "shambala-eko-otel-na-beregu-morya-s-basseynom-5520",
})


def notification_mismatch_parts(row: dict | None, telegram_text: str) -> list[str]:
    parts = site_mismatch_parts(row, telegram_text)
    if row and row.get("source_kind") == "hotel" and row.get("slug") in LIVE_PRICE_SLUGS:
        return [part for part in parts if part != "цены сайта"]
    return parts


def tariff_summary(current: list[str], expected: list[str]) -> str:
    """Сравниваем тарифные строки целиком, не образуя пары по позиции."""
    def groups(lines):
        tariffs, labels = [], []
        for line in lines:
            target = tariffs if re.search(r"\d[\d\s]*(?:₽|руб)|(?<!\d)\d{3,}(?!\d)", re.sub(r"(?i)бронирование\s+20\d{2}", "", line), re.I) else labels
            target.append(line)
        return tariffs, labels

    season_pattern = re.compile(r"(?i)(?:бронирование|сезон)[^0-9]{0,12}(20\d{2})")
    def seasons(lines):
        return sorted({year for line in lines for year in season_pattern.findall(line)})

    old_seasons, new_seasons = seasons(current), seasons(expected)
    if old_seasons != new_seasons:
        old = ", ".join(old_seasons) or "не указан"
        new = ", ".join(new_seasons) or "не указан"
        return f"сезон на сайте: {old}, в Telegram: {new}. Суммы между сезонами не сравнивались"

    before, old_labels = groups(current)
    after, new_labels = groups(expected)
    if not old_labels and not new_labels and sorted(before) == sorted(after):
        month = r"(?:январь|февраль|март|апрель|май|июнь|июль|август|сентябрь|октябрь|ноябрь|декабрь)"
        flat_rate = rf"\d[\d\s]*₽\s*[-–—]\s*{month}"
        if all(re.fullmatch(flat_rate, line, re.I) for line in before):
            return ""
    if before == after and old_labels != new_labels:
        return "изменилось описание в блоке тарифов"
    if sorted(before) == sorted(after):
        return "различается порядок или группировка строк прайса"
    return "различаются тарифные строки сайта и Telegram (проверьте сезон и категорию номера)"


def tariff_report_label(row: dict, telegram_text: str) -> str:
    details = row.get("details")
    current = price_texts(details.get("prices") if isinstance(details, dict) else [])
    expected = price_texts(parse_post(telegram_text).get("prices"))
    if tariff_format_equivalent(row.get("slug", ""), current, expected):
        return ""
    if any(re.search(r"будут (?:известны|доступны)|будут известны", line, re.I) for line in current):
        return "ожидается прайс нового сезона; опубликованные суммы не подтверждены для сравнения с Telegram"
    return tariff_summary(current, expected)


def price_lines_digest(lines: list[str]) -> str:
    return hashlib.sha256(json.dumps(lines, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def tariff_format_equivalent(slug: str, current: list[str], expected: list[str]) -> bool:
    """Только оформление: контекст, суммы и периоды не отбрасываются."""
    def signature(lines):
        result = []
        for line in lines:
            if re.match(r"Я работаю с ценами точь", line, re.I):
                continue
            if line.startswith(("Стоимость номера за одну ночь для выбранного состава гостей.",
                                "Стоимость за одну ночь для двух взрослых без детей.",
                                "Загружаем цены отеля", "Показываем самую низкую цену для выбранного питания.",
                                "Питание указано, когда оно подтверждается названием тарифа.",
                                "Окончательную стоимость поездки и условия бронирования подтвердит менеджер.",
                                "Ранее опубликованный прайс может отличаться от актуальных цен выше.")):
                continue
            line = re.sub(r"\s+", " ", line).strip().casefold().replace("ё", "е")
            line = re.sub(r"^цены\s*", "", line).strip(" ():.")
            if line in {"домик", "домики"}:
                line = "домик"
            if line in {"номер", "номера"}:
                line = "номер"
            if line:
                result.append(line)
        return result
    if signature(current) == signature(expected):
        return True
    path = ROOT / "data" / "reviewed-tariff-formatting.json"
    registry = json.loads(path.read_text()) if path.exists() else {}
    entry = registry.get(slug, {})
    return bool(entry and entry.get("published_sha256") == price_lines_digest(current)
                and entry.get("telegram_sha256") == price_lines_digest(expected))


def published_price_row(row: dict) -> dict:
    """Цены для сверки берём из опубликованной карточки, не из снимка."""
    url = row.get("page_url")
    if not url:
        kind = "hotels" if row.get("source_kind") == "hotel" else "kvartira"
        url = f"https://xn--80aacbklan7f0b.xn--p1ai/{kind}/{row['slug']}/"
    url = url.replace("абхазберег.рф", "xn--80aacbklan7f0b.xn--p1ai")
    with urllib.request.urlopen(url, timeout=30) as response:
        page = response.read().decode("utf-8")
    block = re.search(r'<section\b[^>]*\bid="prices"[^>]*>(.*?)</section>', page, re.S)
    if not block:
        raise ValueError(f"{url}: опубликованный блок цен не найден; сверка цен не выполнена")
    lines = [html.unescape(re.sub(r"<[^>]+>", "", line)).strip()
             for line in re.findall(r"<(?:h3|p|li)\b[^>]*>(.*?)</(?:h3|p|li)>", block.group(1), re.S)]
    result = copy.deepcopy(row)
    result.setdefault("details", {})["prices"] = lines
    return result


def tariff_fingerprint(text: str) -> str:
    prices = price_texts(parse_post(text).get("prices"))
    return hashlib.sha256(json.dumps(prices, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def known_tariff_issue(key: str, text: str, registry: dict) -> bool:
    entry = registry.get(key, {})
    return bool(entry.get("prices_sha256") and entry["prices_sha256"] == tariff_fingerprint(text))


async def run(limit: int) -> int:
    load_env_files()
    registry_path = ROOT / "data" / "known-price-discrepancies.json"
    registry = json.loads(registry_path.read_text()) if registry_path.exists() else {}
    formatting: list[str] = []
    known: list[str] = []
    updates: list[str] = []
    state_path = ROOT / "output" / "known-price-observations.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    api_id = int(os.getenv("TELEGRAM_API_ID", str(DEFAULT_API_ID)))
    api_hash = os.getenv("TELEGRAM_API_HASH", DEFAULT_API_HASH)
    session = os.getenv("TG_SESSION", str(ROOT / "tg_session"))

    source = os.getenv("TELEGRAM_OBSERVATIONS")
    observations = json.loads(Path(source).read_text()) if source else None
    items = load_watch_items(limit=limit or None)
    rows = {
        f"{row.get('source_kind')}:{row.get('slug')}": row
        for row in (load_catalog_payload().get("listings") or [])
        if row.get("is_active") is not False
    }

    replaced: list[str] = []   # пост удалён, в теме есть новый
    orphaned: list[str] = []   # пост удалён, замены нет
    mismatched: list[str] = [] # пост жив, но сайт с ним расходится
    pending: list[str] = []    # пост правлен меньше двух часов назад — автосинк ещё впереди
    errors: list[str] = []

    async with connected_telegram_client(session, api_id, api_hash, receive_updates=False) as client:
        if not await client.is_user_authorized():
            raise RuntimeError(f"Telegram session is not authorized: {session}")
        entities = {}
        by_channel: dict[str, list] = {}
        for item in items:
            by_channel.setdefault(item.channel, []).append(item)
        for channel, channel_items in by_channel.items():
            entity = entities.get(channel) or await client.get_entity(channel)
            entities[channel] = entity
            # Посты берём пачками по 100 — это одна-две команды на канал, а не сотни.
            messages: dict[int, object] = {}
            unread = set()
            ids = sorted({item.message_id for item in channel_items})
            for start in range(0, len(ids), 100):
                chunk = ids[start:start + 100]
                try:
                    fetched = await client.get_messages(entity, ids=chunk)
                except Exception as error:  # noqa: BLE001
                    unread.update(chunk)
                    errors.append(f"{channel}: не удалось получить посты {chunk[0]}–{chunk[-1]}: {error}")
                    continue
                for message in fetched or []:
                    if message is not None:
                        messages[int(message.id)] = message
            for item in channel_items:
                if item.message_id in unread:
                    continue
                message = messages.get(item.message_id)
                label = f"{item.title} — {item.telegram_url}"
                try:
                    if observations is not None:
                        key = f"{item.channel}/{item.message_id}"
                        digest = hashlib.sha256((message.message or "").encode()).hexdigest() if message is not None else None
                        if key not in observations or observations[key] != digest:
                            pending.append(f"{label}: версия поста ещё не прошла синхронизацию")
                            continue
                    if message is None:
                        replacement = None
                        if item.kind == "kvartira" and item.topic_id:
                            replacement = await find_topic_replacement(client, entity, int(item.topic_id), item.message_id)
                        if replacement is not None:
                            replaced.append(
                                f"{item.title} — старый пост удалён, в теме новый "
                                f"https://t.me/{item.channel}/{int(replacement.id)} (сайт отстал)"
                            )
                        else:
                            orphaned.append(f"{label} — пост удалён, замены нет (объект на сайте висит)")
                        continue
                    published = rows[item.key]
                    if item.slug not in LIVE_PRICE_SLUGS:
                        published = await asyncio.to_thread(published_price_row, published)
                    parts = notification_mismatch_parts(published, message.message or "")
                    if item.key in registry:
                        fingerprint = tariff_fingerprint(message.message or "")
                        previous = state.get(item.key, registry[item.key]["prices_sha256"])
                        if fingerprint != previous:
                            verdict = "найдены расхождения" if "цены сайта" in parts else "цены совпадают с опубликованной карточкой"
                            updates.append(f"{label}: тарифы Telegram изменились; повторная сверка: {verdict}")
                        state[item.key] = fingerprint
                    if "цены сайта" in parts and known_tariff_issue(item.key, message.message or "", registry):
                        known.append(f"{label}: известное расхождение цен, тарифы Telegram не изменились")
                        parts = [part for part in parts if part != "цены сайта"]
                    if parts:
                        # Пост правили только что — часовой автосинк ещё не успел.
                        # Такое не расхождение, а очередь: иначе утренний отчёт
                        # шумел бы о том, что само исправится к следующему часу.
                        edited_at = getattr(message, "edit_date", None) or getattr(message, "date", None)
                        if observations is None and edited_at is not None and (datetime.now(timezone.utc) - edited_at).total_seconds() < GRACE_SECONDS:
                            pending.append(f"{item.title} — пост правлен {edited_at.astimezone().strftime('%H:%M')}, ждёт автосинка — {item.telegram_url}")
                        else:
                            if "цены сайта" in parts:
                                price_label = tariff_report_label(published, message.message or "")
                                if not price_label:
                                    formatting.append(f"{label}: проверенное различие оформления, суммы и контекст сохранены")
                                parts = [price_label if part == "цены сайта" else part for part in parts]
                            parts = [part for part in parts if part]
                            if not parts:
                                continue
                            entry = f"{item.title}: {', '.join(parts)} – {item.telegram_url}"
                            mismatched.append(entry)
                except Exception as error:  # noqa: BLE001
                    errors.append(f"{item.slug}: {error}")

    now = datetime.now(timezone.utc).astimezone().strftime("%d.%m.%Y %H:%M")
    lines = [f"Сверка сайта с Telegram — {now}", f"Объектов проверено: {len(items)}", ""]
    for title, bucket in (
        ("Сайт отстал (пост заменён в теме):", replaced),
        ("Пост удалён, объект на сайте остаётся:", orphaned),
        ("Сайт расходится с постом:", mismatched),
        ("Свежие правки, ждут автосинка (не расхождение):", pending),
        ("Известные расхождения цен, ожидают обновления Telegram:", known),
        ("Обновились тарифы ранее известного случая:", updates),
        ("Проверенные различия оформления (без тревоги):", formatting),
        ("Не удалось проверить:", errors),
    ):
        if bucket:
            lines.append(f"{title} {len(bucket)}")
            lines.extend(f"- {entry}" for entry in bucket)
            lines.append("")
    findings = len(replaced) + len(orphaned) + len(mismatched) + len(updates)
    if not findings and not errors and not known:
        lines.append("Расхождений нет: сайт совпадает с каналами.")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    alert = replaced + orphaned + mismatched + updates
    REPORT_PATH.with_name("site-vs-telegram-alert.txt").write_text("\n".join(alert), encoding="utf-8")
    REPORT_PATH.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    FINDINGS_PATH.write_text(str(findings) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if errors and not findings else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Сверка сайта с Telegram.")
    parser.add_argument("--limit", type=int, default=0, help="Проверить только первые N объектов.")
    args = parser.parse_args()
    return asyncio.run(run(args.limit))


if __name__ == "__main__":
    sys.exit(main())
