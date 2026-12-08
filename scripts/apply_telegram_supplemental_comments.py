#!/usr/bin/env python3
"""Apply Telegram supplemental comment media (with captions) to object pages."""
from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from telethon.tl.functions.messages import GetRepliesRequest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from kira_public_export import has_crm_snapshot  # noqa: E402

from media_urls import yandex_photo_url, yandex_video_url  # noqa: E402
from telegram_runtime import connected_telegram_client, run_async_entrypoint  # noqa: E402
from supplemental_store import save_section as save_supplemental_section  # noqa: E402
from supplemental_store import remove_section as remove_supplemental_section  # noqa: E402

AUDIT_PATH = ROOT / "output" / "telegram_supplemental_comments_audit.json"
REPORT_PATH = ROOT / "output" / "telegram_supplemental_apply_report.txt"
RETRY_PATH = ROOT / "output" / "telegram-comment-retry.json"
EMPTY_RESPONSE = "empty Telegram response; preserving saved section"


def load_retries() -> set[str]:
    if not RETRY_PATH.exists():
        return set()
    slugs = json.loads(RETRY_PATH.read_text(encoding="utf-8"))
    if not isinstance(slugs, list) or not all(isinstance(slug, str) and slug for slug in slugs):
        raise ValueError("Invalid Telegram comment retry queue")
    return set(slugs)


def save_retries(slugs: set[str]) -> None:
    RETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    RETRY_PATH.write_text(json.dumps(sorted(slugs), ensure_ascii=False) + "\n", encoding="utf-8")

# Ручной чёрный список: медиа, которое НЕЛЬЗЯ переносить на страницу, хотя
# подпись у него нормальная. Появился 06.09.2026: в комментариях «АМОР домики»
# скриншот чужого отзыва был подписан «Домики "АМОР" 💙» — фильтр по слову
# «отзыв» бессилен, когда отзыв на картинке, а не в подписи.
# Формат: {"slug": [id сообщений в комментариях]} либо {"slug": "all"}.
EXCLUDES_PATH = ROOT / "data" / "supplemental-excludes.json"


def load_excludes(slug: str) -> set[int] | str:
    try:
        data = json.loads(EXCLUDES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    value = (data.get("excludes") or {}).get(slug)
    if value == "all":
        return "all"
    if isinstance(value, list):
        return {int(v) for v in value}
    return set()

DEFAULT_API_ID = 32916166
DEFAULT_API_HASH = "eefdec49605521b061de4bdf62ef784e"

REVIEW_RE = re.compile(
    r"(?:^|\b)(?:отзыв(?:ы|а|ов|ами)?|фото\s*отзыв|guest\s*review|reviews?)(?:\b|$)",
    re.I,
)
ROOM_RE = re.compile(
    r"номер|люкс|стандарт|делюкс|полулюкс|домик|коттедж|апарт|комнат|комфорт",
    re.I,
)


@dataclass
class MediaFile:
    rel_path: str
    kind: str  # photo | video
    poster_rel: str = ""  # кадр-обложка для video (относительно media/)


@dataclass
class SupplementalBlock:
    caption: str
    message_ids: list[int]
    media: list[MediaFile] = field(default_factory=list)


@dataclass
class Target:
    kind: str
    slug: str
    title: str
    channel: str
    message_id: int
    topic_id: int | None
    blocks: list[SupplementalBlock]


def load_env_files() -> None:
    for path in (
        ROOT / ".env.site-update-bot",
        ROOT / ".env.supabase.local",
        ROOT / ".env.yandex.local",
    ):
        if not path.exists():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def normalize_text(value: str) -> str:
    value = html.unescape(value or "")
    value = unicodedata.normalize("NFKC", value)
    value = value.replace("\xa0", " ")
    value = re.sub(r"[ \t\r\f\v]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def slugify(value: str, *, max_len: int = 48) -> str:
    value = normalize_text(value).lower()
    value = value.translate(str.maketrans("абвгдеёжзийклмнопрстуфхцчшщъыьэюя", "abvgdeejziyklmnoprstufhcchshshchyyeyu"))
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    return (value or "block")[:max_len]


def has_meaningful_caption(caption: str) -> bool:
    cap = normalize_text(caption)
    return bool(cap) and cap != "(без подписи)" and len(cap) >= 3 and not REVIEW_RE.search(cap) and not COVER_CAPTION_RE.search(cap)


# Фото в комментариях с подписью «заглавное фото» — новая обложка объекта
# (просьба Дарьи 14.10.2026, «Грасс»): в блоки «Дополнительные материалы»
# не идёт, а заливается с WebP-вариантами и записывается в
# data/card-cover-overrides.json. Берётся самое свежее такое фото.
COVER_CAPTION_RE = re.compile(r"заглавн\w*\s+фото|фото\s+на\s+заглавн|обложк", re.I)


def find_cover_message(messages_by_id: dict[int, Any]) -> Any | None:
    candidates = [
        message for message in messages_by_id.values()
        if media_kind(message) == "photo"
        and COVER_CAPTION_RE.search(normalize_text(str(getattr(message, "message", "") or "")))
    ]
    return max(candidates, key=lambda m: int(m.id)) if candidates else None


async def apply_cover_from_comments(client: Any, target: Target, messages_by_id: dict[int, Any], *, dry_run: bool) -> str:
    message = find_cover_message(messages_by_id)
    if message is None:
        return ""
    from card_covers import cover_override, set_override
    from image_variants import build_webp_variants_for_file, variant_key
    from yandex_storage import upload_file, yandex_public_url

    folder = "kvartira" if target.kind == "kvartira" else "hotels"
    storage_path = f"{folder}/{target.slug}/cover-{int(message.id)}.jpg"
    public_url = yandex_public_url(storage_path)
    if cover_override(target.slug) == public_url:
        return "cover unchanged"
    if dry_run:
        return f"cover would be set from comment {int(message.id)}"
    dest = ROOT / "media" / storage_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    await client.download_media(message, file=str(dest))
    if not looks_like("photo", dest):
        dest.unlink(missing_ok=True)
        return "cover skipped: not a photo"
    upload_file(dest, storage_path, "image/jpeg")
    import tempfile
    for width, blob in build_webp_variants_for_file(dest):
        with tempfile.NamedTemporaryFile(suffix=".webp", delete=False) as tmp:
            tmp.write(blob)
            tmp_path = Path(tmp.name)
        try:
            upload_file(tmp_path, variant_key(storage_path, width), "image/webp")
        finally:
            tmp_path.unlink(missing_ok=True)
    set_override(target.slug, public_url, f"Комментарий «заглавное фото» (сообщение {int(message.id)}), автосинк.")
    return f"cover set from comment {int(message.id)}"


def card_title(caption: str, object_title: str) -> str:
    text = normalize_text(caption)
    raw_object_title = normalize_text(object_title)
    object_title_clean = raw_object_title.strip('"«»')
    candidates = [raw_object_title, object_title_clean]
    brand_match = re.search(r'["«]([^"»]+)["»]', raw_object_title)
    if brand_match:
        brand = brand_match.group(1).strip()
        candidates.extend([brand, f'"{brand}"', f"«{brand}»"])
    for candidate in sorted({item for item in candidates if len(item) > 2}, key=len, reverse=True):
        text = re.sub(re.escape(candidate), "", text, flags=re.I)
    text = re.sub(r'["«»]', "", text).strip(" .,-—")
    # Подпись — первая смысловая строка. Раньше длинный текст резался по 80
    # символам и обрывался на полуслове («…квартира 2к 📍Сухум, ул»), поэтому
    # сначала берём первую строку и первое предложение, и только потом длину.
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), text)
    if len(first_line) <= 80:
        return first_line or normalize_text(caption)
    parts = re.split(r"[.:;]\s+", first_line, maxsplit=1)
    head = parts[0]
    if len(head) <= 80:
        return head
    # Обрезаем по границе слова, чтобы не рвать слово посередине.
    return head[:80].rsplit(" ", 1)[0].rstrip(" .,-—")


def card_label(caption: str) -> str:
    if re.search(r"домик|коттедж", caption, re.I):
        return "Обзор домика"
    if ROOM_RE.search(caption):
        return "Обзор номера"
    return "Дополнительно"


def section_title(blocks: list[SupplementalBlock]) -> str:
    roomish = sum(1 for block in blocks if ROOM_RE.search(block.caption))
    if roomish >= max(1, len(blocks) // 2):
        return "Дополнительные обзоры номеров и домиков"
    return "Дополнительные материалы"


def page_path(target: Target) -> Path:
    if target.kind == "kvartira":
        return ROOT / "kvartira" / target.slug / "index.html"
    return ROOT / "hotels" / target.slug / "index.html"


def media_root(target: Target) -> Path:
    if target.kind == "kvartira":
        return ROOT / "media" / "kvartira" / target.slug / "supplemental"
    return ROOT / "media" / "hotels" / target.slug / "supplemental"


def load_targets(limit: int | None = None, only_slugs: set[str] | None = None) -> list[Target]:
    payload = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    targets: list[Target] = []
    for row in payload.get("results") or []:
        slug = str(row.get("slug") or "").strip()
        if only_slugs and slug not in only_slugs:
            continue
        blocks = []
        for block in row.get("supplemental_blocks") or []:
            caption = normalize_text(str(block.get("caption") or ""))
            if not has_meaningful_caption(caption):
                continue
            message_ids = [int(x) for x in block.get("message_ids") or []]
            if not message_ids:
                continue
            blocks.append(SupplementalBlock(caption=caption, message_ids=message_ids))
        if not blocks:
            continue
        targets.append(
            Target(
                kind=str(row.get("kind") or ""),
                slug=slug,
                title=str(row.get("title") or slug),
                channel=str(row.get("channel") or ""),
                message_id=int(row.get("message_id") or 0),
                topic_id=int(row["topic_id"]) if row.get("topic_id") else None,
                blocks=blocks,
            )
        )
    targets.sort(key=lambda item: item.slug)
    return targets[:limit] if limit else targets


SNAPSHOT_PATH = ROOT / "data" / "catalog-snapshot.json"
WATCH_TARGETS_PATH = ROOT / "output" / "telegram-watch-changed-targets.json"


def _snapshot_rows() -> list[dict]:
    try:
        payload = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [row for row in payload.get("listings") or [] if isinstance(row, dict)]


def load_targets_from_snapshot(only_slugs: set[str] | None = None, limit: int | None = None) -> list[Target]:
    """Цели без аудит-файла: объект из снапшота, блоки будут собраны сканом комментариев."""
    targets: list[Target] = []
    for row in _snapshot_rows():
        slug = str(row.get("slug") or "").strip()
        if not slug or row.get("is_active") is False:
            continue
        if only_slugs is not None and slug not in only_slugs:
            continue
        channel = str(row.get("source_channel") or "").strip()
        message_id = int(row.get("source_message_id") or 0)
        if not channel or not message_id:
            continue
        targets.append(
            Target(
                kind=str(row.get("source_kind") or "hotel"),
                slug=slug,
                title=str(row.get("title") or slug),
                channel=channel,
                message_id=message_id,
                topic_id=int(row["source_topic_id"]) if row.get("source_topic_id") else None,
                blocks=[],  # признак: собрать блоки сканированием комментариев
            )
        )
    targets.sort(key=lambda item: item.slug)
    return targets[:limit] if limit else targets


def resolve_slugs_from_watch_targets() -> set[str]:
    """Slug'и изменённых/новых объектов из отчёта watch (+ принудительные из env)."""
    try:
        data = json.loads(WATCH_TARGETS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    slugs = {str(item.get("slug") or "").strip() for item in data.get("items") or [] if isinstance(item, dict)}
    slugs.discard("")
    hotel_ids = {int(x) for x in data.get("hotel_source_ids") or []}
    topic_ids = {int(x) for x in data.get("kv_topic_ids") or []}
    hotel_ids |= {int(x) for x in os.getenv("EXTRA_HOTEL_IDS", "").split(",") if x.strip().isdigit()}
    topic_ids |= {int(x) for x in os.getenv("EXTRA_KV_TOPICS", "").split(",") if x.strip().isdigit()}
    for item in data.get("new_objects") or []:
        if not isinstance(item, dict):
            continue
        if item.get("kind") == "hotel" and item.get("message_id"):
            hotel_ids.add(int(item["message_id"]))
        elif item.get("kind") == "kvartira" and item.get("topic_id"):
            topic_ids.add(int(item["topic_id"]))
    if hotel_ids or topic_ids:
        for row in _snapshot_rows():
            if row.get("is_active") is False:
                continue
            if row.get("source_kind") == "hotel" and int(row.get("source_message_id") or 0) in hotel_ids:
                slugs.add(str(row.get("slug") or ""))
            elif row.get("source_kind") == "kvartira" and int(row.get("source_topic_id") or 0) in topic_ids:
                slugs.add(str(row.get("slug") or ""))
    slugs.discard("")
    return slugs


def build_blocks_from_comments(
    messages_by_id: dict[int, Any],
    excluded: set[int] | str = frozenset(),
) -> list[SupplementalBlock]:
    """Собрать блоки прямо из комментариев: альбом/одиночное медиа + осмысленная подпись."""
    if excluded == "all":
        return []
    groups: dict[Any, list[Any]] = {}
    for message in messages_by_id.values():
        if media_kind(message) not in {"photo", "video"}:
            continue
        key = getattr(message, "grouped_id", None) or f"single-{int(message.id)}"
        groups.setdefault(key, []).append(message)
    blocks: list[SupplementalBlock] = []
    for members in groups.values():
        members.sort(key=lambda row: int(row.id))
        if any(int(m.id) in excluded for m in members):
            continue
        caption = ""
        for member in members:
            text = normalize_text(str(getattr(member, "message", "") or ""))
            if text:
                caption = text
                break
        if not has_meaningful_caption(caption):
            continue
        blocks.append(SupplementalBlock(caption=caption, message_ids=[int(m.id) for m in members]))
    blocks.sort(key=lambda block: block.message_ids[0])
    return blocks


def media_kind(message: Any) -> str:
    file_obj = getattr(message, "file", None)
    mime = str(getattr(file_obj, "mime_type", "") or "")
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("image/") or "Photo" in type(getattr(message, "media", None)).__name__:
        return "photo"
    # Раньше любое вложение считалось фотографией. Из-за этого меню гастробара,
    # выложенное в комментариях документом Word, легло в бакет под именем
    # photo-01.jpg: сервер отдавал его как картинку, а браузер показывал
    # «сломанное фото» (22.08.2026, пляжный комплекс 151). Документы, архивы
    # и прочие вложения на страницу не переносим.
    return "other"


# Подпись формата в первых байтах файла: скачанное вложение может оказаться
# не тем, чем притворяется расширение.
FILE_SIGNATURES = {
    "photo": (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF8", b"RIFF"),
    "video": (b"ftyp", b"\x1a\x45\xdf\xa3"),
}


def looks_like(kind: str, path: Path) -> bool:
    signatures = FILE_SIGNATURES.get(kind)
    if not signatures:
        return True
    try:
        head = path.read_bytes()[:16]
    except OSError:
        return False
    return any(signature in head for signature in signatures)


async def expand_group(client: Any, entity: Any, message: Any) -> list[Any]:
    grouped_id = getattr(message, "grouped_id", None)
    if not grouped_id:
        return [message] if getattr(message, "media", None) else []
    window = 80
    min_id = max(1, int(message.id) - window)
    max_id = int(message.id) + window
    found: list[Any] = []
    async for item in client.iter_messages(entity, min_id=min_id, max_id=max_id):
        if getattr(item, "grouped_id", None) == grouped_id and getattr(item, "media", None):
            found.append(item)
    if not found and getattr(message, "media", None):
        return [message]
    return sorted(found, key=lambda row: int(row.id))


async def fetch_comment_messages(client: Any, target: Target) -> dict[int, Any]:
    entity = await client.get_entity(target.channel)
    messages: dict[int, Any] = {}
    if target.kind == "hotel":
        offset_id = 0
        seen_page_ids: set[int] = set()
        while True:
            result = await client(
                GetRepliesRequest(
                    peer=entity,
                    msg_id=target.message_id,
                    offset_id=offset_id,
                    offset_date=None,
                    add_offset=0,
                    limit=100,
                    max_id=0,
                    min_id=0,
                    hash=0,
                )
            )
            batch = list(getattr(result, "messages", []) or [])
            if not batch:
                break
            batch_ids = {int(message.id) for message in batch if int(getattr(message, "id", 0) or 0)}
            if batch_ids and batch_ids.issubset(seen_page_ids):
                break
            seen_page_ids.update(batch_ids)
            for message in batch:
                messages[int(message.id)] = message
            if len(batch) < 100:
                break
            offset_id = min(batch_ids) if batch_ids else int(batch[-1].id)
            await asyncio.sleep(0.1)
    else:
        topic_id = target.topic_id or target.message_id
        async for message in client.iter_messages(entity, reply_to=topic_id):
            if int(message.id) != target.message_id:
                messages[int(message.id)] = message
    return messages


async def download_block_media(
    client: Any,
    entity: Any,
    target: Target,
    block: SupplementalBlock,
    block_index: int,
    messages_by_id: dict[int, Any],
) -> None:
    out_dir = media_root(target) / f"block-{block_index:02d}"
    out_dir.mkdir(parents=True, exist_ok=True)
    photo_idx = 0
    video_idx = 0
    seen_ids: set[int] = set()
    for message_id in block.message_ids:
        seed = messages_by_id.get(message_id)
        if not seed:
            continue
        grouped_id = getattr(seed, "grouped_id", None)
        if grouped_id:
            group_messages = sorted(
                [
                    message
                    for message in messages_by_id.values()
                    if getattr(message, "grouped_id", None) == grouped_id and getattr(message, "media", None)
                ],
                key=lambda row: int(row.id),
            )
        else:
            group_messages = []
        for message in group_messages or await expand_group(client, entity, seed):
            mid = int(message.id)
            if mid in seen_ids:
                continue
            seen_ids.add(mid)
            kind = media_kind(message)
            if kind not in {"photo", "video"}:
                continue
            if kind == "photo":
                photo_idx += 1
                filename = f"photo-{photo_idx:02d}.jpg"
            else:
                video_idx += 1
                filename = f"video-{video_idx:02d}.mp4"
            dest = out_dir / filename
            if not dest.exists():
                await client.download_media(message, file=str(dest))
            # Второй рубеж: если внутри оказалась не картинка и не видео,
            # на страницу такой файл не пойдёт (и в бакет тоже).
            if not looks_like(kind, dest):
                print(f"  пропускаю {dest.name}: внутри не {kind}", flush=True)
                dest.unlink(missing_ok=True)
                if kind == "photo":
                    photo_idx -= 1
                else:
                    video_idx -= 1
                continue
            rel = dest.relative_to(ROOT / "media").as_posix()
            poster_rel = ""
            if kind == "video":
                # Как у галереи объекта: moov в начало (иначе телефон ждёт хвост
                # файла и показывает 00:00) и кадр-обложка вместо чёрного квадрата.
                faststart_in_place(dest)
                poster = make_video_poster(dest)
                if poster:
                    poster_rel = poster.relative_to(ROOT / "media").as_posix()
            block.media.append(MediaFile(rel_path=rel, kind=kind, poster_rel=poster_rel))


def faststart_in_place(video_path: Path) -> None:
    """Переставляет блок moov в начало без перекодирования (ffmpeg -c copy).

    Без этого телефон докачивает хвост файла через Range-запросы, которые CDN
    не кэширует, и до конца докачки показывает чёрный квадрат и 00:00
    (жалоба Дарьи 25.09.2026). Без ffmpeg файл остаётся как есть.
    """
    import shutil as _shutil

    ffmpeg = _shutil.which("ffmpeg")
    if not ffmpeg:
        return
    tmp = video_path.with_name(video_path.stem + ".faststart.mp4")
    proc = subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(video_path),
         "-c", "copy", "-movflags", "+faststart", str(tmp)],
        capture_output=True, timeout=1800, check=False,
    )
    if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
        tmp.replace(video_path)
    else:
        tmp.unlink(missing_ok=True)


def make_video_poster(video_path: Path) -> Path | None:
    """Кадр-обложка <имя>-poster.jpg рядом с видео (для атрибута poster)."""
    import shutil as _shutil

    ffmpeg = _shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    poster = video_path.with_name(video_path.stem + "-poster.jpg")
    if poster.is_file() and poster.stat().st_size > 0:
        return poster
    for seek in ("1", "0"):
        proc = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", seek, "-i", str(video_path),
             "-frames:v", "1", "-q:v", "4", str(poster)],
            capture_output=True, timeout=240, check=False,
        )
        if proc.returncode == 0 and poster.is_file() and poster.stat().st_size > 0:
            return poster
    poster.unlink(missing_ok=True)
    return None


def upload_media_dirs(dirs: list[Path], *, dry_run: bool) -> None:
    existing = [str(path) for path in dirs if path.exists()]
    if not existing or dry_run:
        return
    cmd = [
        sys.executable,
        str(ROOT / "tools" / "upload_yandex_media.py"),
        "--workers",
        "48",
        *existing,
    ]
    subprocess.run(cmd, cwd=ROOT, check=True)


def render_media_html(block: SupplementalBlock, target: Target, card_heading: str) -> str:
    lines: list[str] = ['<div class="comment-media-grid">']
    object_label = normalize_text(target.title).strip('"')
    for item in block.media:
        url = yandex_photo_url(f"media/{item.rel_path}") if item.kind == "photo" else yandex_video_url(f"media/{item.rel_path}")
        if item.kind == "photo":
            alt = html.escape(f"{object_label} — {card_heading}")
            lines.append(f'                  <img src="{html.escape(url)}" alt="{alt}" loading="lazy" />')
        else:
            # Блок обзоров всегда ниже первого экрана: metadata заставляла бы
            # браузер тянуть заголовки всех видео сразу, а на слабой мобильной
            # сети эти запросы конкурируют с загрузкой самой страницы.
            poster_attr = ""
            if item.poster_rel:
                poster_url = yandex_photo_url(f"media/{item.poster_rel}")
                poster_attr = f' poster="{html.escape(poster_url)}"'
            lines.append(f"                  <video class=\"local-video\" controls preload=\"none\" playsinline{poster_attr}>")
            lines.append(f'                    <source src="{html.escape(url)}" type="video/mp4" />')
            lines.append("                  </video>")
    lines.append("                </div>")
    return "\n".join(lines)


def render_section_html(target: Target, blocks: list[SupplementalBlock]) -> str:
    cards: list[str] = []
    for block in blocks:
        if not block.media:
            continue
        heading = card_title(block.caption, target.title)
        label = card_label(block.caption)
        caption_html = html.escape(normalize_text(block.caption))
        cards.append(
            "\n".join(
                [
                    "              <article class=\"room-overview-card\">",
                    "                <div class=\"room-overview-card__text\">",
                    f"                  <span class=\"room-overview-card__label\">{html.escape(label)}</span>",
                    f"                  <h3>{html.escape(heading)}</h3>",
                    f"                  <p>{caption_html}</p>",
                    "                </div>",
                    render_media_html(block, target, heading),
                    "              </article>",
                ]
            )
        )
    if not cards:
        return ""
    section_h2 = section_title(blocks)
    return "\n".join(
        [
            "          <section class=\"section hotel-room-overviews hotel-site-concept__detail-section\" id=\"supplemental-comments\">",
            "            <article class=\"card\">",
            f"              <h2>{html.escape(section_h2)}</h2>",
            "              <div class=\"room-overview-list\">",
            *cards,
            "              </div>",
            "            </article>",
            "          </section>",
        ]
    )


def insert_section(page_html: str, section_html: str) -> str:
    soup = BeautifulSoup(page_html, "html.parser")
    existing = soup.select_one("#supplemental-comments, #room-overviews")
    if existing:
        existing.replace_with(BeautifulSoup(section_html, "html.parser"))
        return str(soup)
    media_section = soup.select_one("section.hotel-media-section")
    if media_section:
        media_section.insert_after(BeautifulSoup(section_html, "html.parser"))
        return str(soup)
    detail_main = soup.select_one(".hotel-site-concept__detail-main")
    if detail_main:
        detail_main.insert(0, BeautifulSoup(section_html, "html.parser"))
        return str(soup)
    raise RuntimeError("could not find insertion point")


async def apply_target(
    client: Any,
    target: Target,
    *,
    dry_run: bool,
    force: bool,
) -> tuple[bool, str]:
    path = page_path(target)
    if not path.exists():
        return False, f"missing page {path.relative_to(ROOT)}"
    page_html = path.read_text(encoding="utf-8")
    if not force and ("id=\"room-overviews\"" in page_html or "id=\"supplemental-comments\"" in page_html):
        return False, "section already exists (use --force to replace)"

    entity = await client.get_entity(target.channel)
    messages_by_id = await fetch_comment_messages(client, target)
    if not messages_by_id:
        return False, EMPTY_RESPONSE
    cover_note = await apply_cover_from_comments(client, target, messages_by_id, dry_run=dry_run)
    if cover_note:
        print(f"  {target.slug}: {cover_note}", flush=True)
    excluded = load_excludes(target.slug)
    if not target.blocks:
        target.blocks = build_blocks_from_comments(messages_by_id, excluded)
        if not target.blocks:
            # Раньше секция на странице оставалась навсегда: перенесённый по
            # ошибке блок нельзя было убрать пересинком. Теперь при --force
            # и пустом списке блоков секция снимается со страницы и манифеста.
            if force and ("id=\"supplemental-comments\"" in page_html
                          or "id=\"room-overviews\"" in page_html
                          or (target.slug == 'gega-otel-s-basseynom-i-zavtrakami-5510'
                              and 'data-gega-summer-source' in page_html)):
                if not dry_run:
                    soup = BeautifulSoup(page_html, "html.parser")
                    existing = soup.select_one("#supplemental-comments, #room-overviews")
                    if existing:
                        existing.decompose()
                    if target.slug == 'gega-otel-s-basseynom-i-zavtrakami-5510':
                        for stale in soup.select('[data-gega-summer-source], .gega-original-image'):
                            stale.decompose()
                        from gega_prices import apply_to_page_html as apply_gega_prices
                        updated = apply_gega_prices(str(soup),target.slug)
                    else:
                        updated = str(soup)
                    path.write_text(updated, encoding="utf-8")
                    remove_supplemental_section(target.slug)
                return True, "removed section (no eligible media after excludes)"
            return False, "no captioned media in comments"
    for index, block in enumerate(target.blocks, 1):
        await download_block_media(client, entity, target, block, index, messages_by_id)
        if not block.media:
            return False, f"no media downloaded for block: {block.caption[:60]}"

    section_html = render_section_html(target, target.blocks)
    if not section_html:
        return False, "empty section after download"
    if dry_run:
        return True, f"dry-run ok ({len(target.blocks)} blocks)"
    upload_media_dirs([media_root(target)], dry_run=dry_run)
    updated = insert_section(page_html, section_html)
    if target.slug == 'gega-otel-s-basseynom-i-zavtrakami-5510':
        from gega_prices import apply_to_page_html as apply_gega_prices
        updated = apply_gega_prices(updated, target.slug)
    path.write_text(updated, encoding="utf-8")
    # Секция сохраняется в data/supplemental-blocks.json, чтобы переживать
    # любые пересборки страниц (генераторы вставляют её обратно).
    save_supplemental_section(target.slug, target.kind, section_html)
    return True, f"updated ({len(target.blocks)} blocks, {sum(len(b.media) for b in target.blocks)} files)"


async def run(args: argparse.Namespace) -> int:
    load_env_files()
    only_slugs = {part.strip() for part in args.slug.split(",") if part.strip()} if args.slug else None
    auto_mode = bool(args.from_watch_targets or args.scan)
    defer_empty = args.defer_empty_replies
    retries = load_retries() if defer_empty else set()
    if args.from_watch_targets:
        watch_slugs = set() if args.retry_only else resolve_slugs_from_watch_targets()
        only_slugs = (only_slugs or set()) | watch_slugs | retries
        if not only_slugs:
            print("Watch-цели пусты — переносить нечего.")
            return 0
    if args.scan or args.from_watch_targets or not AUDIT_PATH.exists():
        targets = load_targets_from_snapshot(only_slugs=only_slugs, limit=args.limit)
    else:
        targets = load_targets(limit=args.limit, only_slugs=only_slugs)
    targets = [target for target in targets if not has_crm_snapshot(target.slug)]
    if not targets:
        if defer_empty:
            save_retries(set())  # Всех целей уже нет в активном каталоге.
        print("No targets found.")
        return 0 if auto_mode else 1

    api_id = int(os.getenv("TELEGRAM_API_ID", str(DEFAULT_API_ID)))
    api_hash = os.getenv("TELEGRAM_API_HASH", DEFAULT_API_HASH)
    session = os.getenv("TG_SESSION", str(ROOT / "tg_session"))

    results: list[str] = []
    deferred: set[str] = set()
    ok = 0
    async with connected_telegram_client(session, api_id, api_hash, receive_updates=False) as client:
        if not await client.is_user_authorized():
            raise RuntimeError(f"Telegram session is not authorized: {session}")
        for index, target in enumerate(targets, 1):
            try:
                success, message = await apply_target(
                    client,
                    target,
                    dry_run=args.dry_run,
                    force=args.force,
                )
                skip_markers = ("already exists", "no captioned media", "missing page")
                skipped = message == EMPTY_RESPONSE or any(m in message for m in skip_markers)
                status = 'OK' if success else ('SKIP' if skipped else 'ERR')
                if not success and defer_empty and message == EMPTY_RESPONSE:
                    status = "RETRY"
                    deferred.add(target.slug)
                    print(f"::warning title=Повтор чтения комментариев::{target.slug}: {EMPTY_RESPONSE}", flush=True)
                line = f"[{status}] {target.slug}: {message}"
                results.append(line)
                print(f"{index}/{len(targets)} {line}", flush=True)
                if success:
                    ok += 1
                await asyncio.sleep(0.3)
            except Exception as error:  # noqa: BLE001
                # «The message ID used in the peer was invalid» от GetRepliesRequest
                # означает, что у поста нет треда комментариев — это нормальное
                # состояние объекта, а не сбой: пропускаем, не валя весь прогон.
                text = str(error)
                if "message id used in the peer was invalid" in text.lower() or "MSG_ID_INVALID" in text:
                    line = f"[SKIP] {target.slug}: comments thread unavailable ({text})"
                else:
                    line = f"[ERR] {target.slug}: {error}"
                results.append(line)
                print(line, flush=True)
    report = "\n".join(
        [
            "Apply Telegram supplemental comments",
            f"targets={len(targets)} ok={ok}",
            "",
            *results,
            "",
        ]
    )
    REPORT_PATH.write_text(report + "\n", encoding="utf-8")
    print(report)
    errors = sum(1 for line in results if line.startswith("[ERR]"))
    if auto_mode:
        if defer_empty and not errors:
            save_retries(deferred)
        return 1 if errors else 0
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--scan",
        action="store_true",
        help="Собирать блоки сканированием комментариев (без аудит-файла).",
    )
    parser.add_argument(
        "--from-watch-targets",
        action="store_true",
        help="Slug'и из output/telegram-watch-changed-targets.json (для CI после синка).",
    )
    parser.add_argument("--defer-empty-replies", action="store_true", help="Keep saved media and retry empty replies later.")
    parser.add_argument("--retry-only", action="store_true", help="Read only the saved comment retry queue.")
    parser.add_argument("--force", action="store_true", help="Replace existing supplemental section.")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--slug", default="", help="Comma-separated slugs")
    args = parser.parse_args()
    if args.defer_empty_replies and (not args.from_watch_targets or args.dry_run or args.limit or args.slug):
        parser.error("--defer-empty-replies requires --from-watch-targets without --dry-run, --limit or --slug")
    if args.retry_only and not args.defer_empty_replies:
        parser.error("--retry-only requires --defer-empty-replies")
    if args.limit:
        args.limit = args.limit
    else:
        args.limit = None
    return run_async_entrypoint(run(args), name="apply_telegram_supplemental_comments", default_timeout=1800)


if __name__ == "__main__":
    raise SystemExit(main())
