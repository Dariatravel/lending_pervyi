#!/usr/bin/env python3
"""Проверка медиа из блоков «Дополнительные материалы» на живом сайте.

Эти фото и видео приезжают из комментариев к постам Telegram и заливаются
отдельно от основной галереи объекта, поэтому именно здесь чаще всего
попадается битая ссылка: блок на странице есть, а файла в бакете нет
(22.08.2026 так сломалось «Меню 2026 Гастробар 151» у пляжного комплекса).

Источник ссылок — data/supplemental-blocks.json, то есть ровно то, что
генератор вставляет в страницы. У каждого URL проверяются код ответа, тип
содержимого, размер и первые байты тела (сигнатура формата) — заголовок
может быть правильным при пустом или чужом файле. Ключ --slug сужает
проверку до одного объекта.

Запускать можно только оттуда, где открыт доступ к CDN (GitHub Actions).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BLOCKS_PATH = ROOT / "data" / "supplemental-blocks.json"
MEDIA_URL_RE = re.compile(r'(?:src|href)="(https://[^"]+)"')
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
VIDEO_EXT = (".mp4", ".webm", ".mov")


def network_url(url: str) -> str:
    """Кириллический домен → punycode: urlopen не умеет IDN сам."""
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


# Заголовок может прийти правильный, а тело — пустое или чужое, поэтому
# читаем начало файла и сверяем сигнатуру: так «фото не открывается»
# подтверждается или опровергается по-настоящему.
MAGIC = {
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "webp": (b"RIFF",),
    "mp4": (b"ftyp",),
    "mov": (b"ftyp",),
    "webm": (b"\x1a\x45\xdf\xa3",),
}


# Yandex CDN в октябре 2026 отдавал единичные 500/504 на живые файлы
# (3–9 из 795 за прогон, каждый раз разные, через минуту — 200). Такой ответ
# перепрашиваем с паузой; отсутствующий или битый файл по-прежнему краснит.
RETRY_DELAYS = (4, 10)


def is_transient(status: int) -> bool:
    return status == 0 or status >= 500


def probe_bytes(url: str, timeout: int = 25) -> tuple[int, str, int, bytes]:
    """probe_once с повторами для временных ошибок CDN (5xx, обрыв сети)."""
    result = probe_once(url, timeout)
    for delay in RETRY_DELAYS:
        if not is_transient(result[0]):
            break
        time.sleep(delay)
        result = probe_once(url, timeout)
    return result


def probe_once(url: str, timeout: int = 25) -> tuple[int, str, int, bytes]:
    """Загружает первые байты файла: код, тип, размер по заголовку, начало тела."""
    request = Request(
        network_url(url),
        headers={
            "User-Agent": "abhazbereg-supplemental-check/1.0",
            "Cache-Control": "no-cache",
            "Range": "bytes=0-1023",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            head_bytes = response.read(1024)
            length = response.headers.get("Content-Range", "").rsplit("/", 1)[-1]
            if not length.isdigit():
                length = response.headers.get("Content-Length", "0")
            return response.status, response.headers.get("Content-Type", ""), int(length) if length.isdigit() else 0, head_bytes
    except HTTPError as error:
        return error.code, "", 0, b""
    except (URLError, OSError, ValueError) as error:
        return 0, f"{type(error).__name__}: {error}", 0, b""


def sniff_format(head_bytes: bytes) -> str:
    """Что за файл лежит по ссылке на самом деле — по первым байтам."""
    probes = (
        (b"%PDF", "PDF-документ"),
        (b"\xff\xd8\xff", "JPEG"),
        (b"\x89PNG", "PNG"),
        (b"GIF8", "GIF"),
        (b"\x1a\x45\xdf\xa3", "WebM"),
        (b"<!DOCTYPE", "HTML-страница"),
        (b"<html", "HTML-страница"),
        (b"<?xml", "XML/SVG"),
        (b"PK\x03\x04", "ZIP/офисный документ"),
    )
    for signature, name in probes:
        if head_bytes.startswith(signature):
            return name
    if head_bytes[:4] == b"RIFF" and head_bytes[8:12] == b"WEBP":
        return "WebP"
    if b"ftyp" in head_bytes[:16]:
        return "видео MP4/MOV"
    return "неизвестный формат, первые байты " + head_bytes[:12].hex(" ")


IMAGE_FORMATS = {"JPEG", "PNG", "GIF", "WebP", "XML/SVG"}
VIDEO_FORMATS = {"WebM", "видео MP4/MOV"}


def content_problem(kind: str, ext: str, head_bytes: bytes) -> tuple[str, bool] | None:
    """Расхождение расширения и содержимого: текст замечания и «это поломка?».

    JPEG под именем .png браузер покажет как ни в чём не бывало — он смотрит
    на байты, а не на расширение. А вот документ или HTML вместо картинки —
    это сломанное фото у гостя. Разделяем: первое — предупреждение, второе —
    провал.
    """
    signatures = MAGIC.get(ext, ())
    if not head_bytes or not signatures:
        return None
    if any(signature in head_bytes[:16] for signature in signatures):
        return None
    actual = sniff_format(head_bytes)
    family = IMAGE_FORMATS if kind == "image" else VIDEO_FORMATS
    if actual in family:
        return f"внутри {actual}, а имя .{ext} (браузер покажет, но лучше переименовать)", False
    return f"содержимое не похоже на {ext} (на самом деле {actual})", True


def collect_urls(slug_filter: str | None) -> list[tuple[str, str]]:
    try:
        blocks = json.loads(BLOCKS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"Не читается {BLOCKS_PATH.name}: {error}")
        return []

    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for slug, payload in blocks.items():
        if slug_filter and slug_filter not in slug:
            continue
        html = str((payload or {}).get("section_html") or "")
        for url in MEDIA_URL_RE.findall(html):
            lowered = url.lower().split("?", 1)[0]
            if not lowered.endswith(IMAGE_EXT + VIDEO_EXT):
                continue
            if url in seen:
                continue
            seen.add(url)
            pairs.append((slug, url))
    return pairs


def expected_kind(url: str) -> str:
    lowered = url.lower().split("?", 1)[0]
    return "video" if lowered.endswith(VIDEO_EXT) else "image"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", help="проверить только объекты, в слаге которых есть эта подстрока")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    pairs = collect_urls(args.slug)
    if not pairs:
        print("Нечего проверять: подходящих блоков не нашлось.")
        return 1

    print(f"Проверяю {len(pairs)} файлов из блоков «Дополнительные материалы»…\n")

    def probe(pair: tuple[str, str]) -> tuple[str, str, int, str, int, bytes]:
        slug, url = pair
        status, ctype, length, head_bytes = probe_bytes(url)
        return slug, url, status, ctype, length, head_bytes

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        results = []
        # Ограничиваем очередь при массовом ENETUNREACH даже после успешного начала.
        for start in range(0, len(pairs), 16):
            batch = list(pool.map(probe, pairs[start:start + 16]))
            results.extend(batch)
            if len(batch) == 16 and all(
                status == 0 and "[Errno 101]" in detail
                for _, _, status, detail, _, _ in batch
            ):
                print(f"Сеть недоступна после повторов. Не проверено файлов: {len(pairs) - len(results)}")
                break

    failures: list[str] = []
    notes: list[str] = []
    by_slug: dict[str, list[str]] = {}
    for slug, url, status, ctype, length, head_bytes in results:
        name = url.rsplit("/", 1)[-1]
        kind = expected_kind(url)
        ext = name.lower().rsplit(".", 1)[-1]
        reasons: list[str] = []
        # 206 — нормальный ответ на запрос куска файла, 200 — если сервер отдал целиком.
        if status not in (200, 206):
            reasons.append(f"код {status}" if status else "нет HTTP-ответа")
        if not ctype.startswith(kind + "/"):
            reasons.append(f"тип {ctype or '—'}")
        if not length:
            reasons.append("пустой файл")
        warnings: list[str] = []
        mismatch = content_problem(kind, ext, head_bytes)
        if mismatch:
            (reasons if mismatch[1] else warnings).append(mismatch[0])
        size = f"{length // 1024} КБ" if length else "0"
        mark = "ПРОВАЛ" if reasons else ("ВНИМАНИЕ" if warnings else "OK")
        by_slug.setdefault(slug, []).append(f"  {mark:8} {name} ({size}, {ctype or '—'})")
        if reasons:
            failures.append(f"{slug}: {url} — " + ", ".join(reasons))
        elif warnings:
            notes.append(f"{slug}: {url} — " + ", ".join(warnings))

    for slug in sorted(by_slug):
        print(slug)
        for line in by_slug[slug]:
            print(line)
        print()

    print(f"Итог: файлов {len(results)}, провалов {len(failures)}, замечаний {len(notes)}")
    for line in failures:
        print(f"  ! {line}")
    for line in notes:
        print(f"  ~ {line}")
    return 1 if failures or len(results) != len(pairs) else 0


if __name__ == "__main__":
    sys.exit(main())
