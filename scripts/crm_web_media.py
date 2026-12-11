"""Подготовить облегчённые версии опубликованных файлов фотобанка."""

import hashlib
import logging
import subprocess
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from boto3.exceptions import S3UploadFailedError
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps
from yandex_storage import _s3_client

BUCKET = "abhazbereg-media"


def encode(source, output, photo):
    if photo:
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            image.save(output, "WEBP", quality=78)
        return
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(source),
         "-map", "0:v:0", "-map", "0:a:0?",
         "-vf", "scale='min(960,iw)':'min(960,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
         "-c:v", "libvpx-vp9", "-crf", "34", "-b:v", "0",
         "-deadline", "good", "-cpu-used", "4", "-pix_fmt", "yuv420p",
         "-c:a", "libopus", "-b:a", "64k", str(output)],
        check=True, timeout=120,
    )


def optimize(data, previous, *, require_format=False):
    previous_keys = {row["id"]: row["key"] for row in previous.get("media", [])}
    old_variants = previous.get("web_media", {})
    variants = {row["id"]: old_variants[row["id"]] for row in data["media"]
                if row["id"] in old_variants and row["key"] == previous_keys.get(row["id"])}
    try:
        client = _s3_client()
    except (RuntimeError, BotoCoreError) as error:
        logging.warning("Не удалось подключить обработку медиа: %s", error)
        return variants
    attempted = Counter()
    rows = sorted(reversed(data["media"]), key=lambda row: row["kind"] != "video")
    for row in rows:
        key = row["key"]
        if not key.startswith("media/photobank/"):
            continue
        try:
            info = client.head_object(Bucket=BUCKET, Key=key)
        except (ClientError, BotoCoreError) as error:
            logging.warning("Не удалось проверить исходник %s: %s", row["id"], error)
            continue
        photo = row["kind"] == "photo"
        extension, content_type = ("webp", "image/webp") if photo else ("webm", "video/webm")
        version = hashlib.sha256(f'{key}:{info["ETag"]}'.encode()).hexdigest()
        target = f'media/photobank/{data["hotel_id"]}/web-v1/{version}.{extension}'
        if variants.get(row["id"]) != target:
            variants.pop(row["id"], None)
        try:
            result = client.head_object(Bucket=BUCKET, Key=target)
            size = result["ContentLength"]
            if size > 0 and (require_format or size < info["ContentLength"]) and result["ContentType"] == content_type:
                variants[row["id"]] = target
            continue
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                logging.warning("Не удалось проверить версию %s: %s", row["id"], error)
                continue
            variants.pop(row["id"], None)
        except BotoCoreError as error:
            logging.warning("Не удалось проверить версию %s: %s", row["id"], error)
            continue
        limit = 2 if photo else 1
        if attempted[row["kind"]] >= limit:
            continue
        marker = target + ".retry"
        try:
            recent = client.head_object(Bucket=BUCKET, Key=marker)["LastModified"]
            if (datetime.now(timezone.utc) - recent).total_seconds() < 86400:
                continue
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                logging.warning("Не удалось проверить повтор %s: %s", row["id"], error)
                continue
        except BotoCoreError as error:
            logging.warning("Не удалось проверить повтор %s: %s", row["id"], error)
            continue
        attempted[row["kind"]] += 1
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / Path(key).name
            output = Path(work) / ("web." + extension)
            try:
                client.download_file(BUCKET, key, str(source))
                encode(source, output, photo)
                size = output.stat().st_size
                if size == 0:
                    continue
                client.upload_file(str(output), BUCKET, target, ExtraArgs={
                    "ContentType": content_type, "CacheControl": "public, max-age=31536000, immutable"})
            except (ClientError, BotoCoreError, S3UploadFailedError, OSError, subprocess.SubprocessError) as error:
                logging.warning("Не удалось подготовить %s: %s", row["id"], error)
                try:
                    client.put_object(Bucket=BUCKET, Key=marker, Body=b"")
                except (ClientError, BotoCoreError) as marker_error:
                    logging.warning("Не удалось записать повтор %s: %s", row["id"], marker_error)
                continue
            if require_format or size < info["ContentLength"]:
                variants[row["id"]] = target
                print(f"{row['id']}: {info['ContentLength']} → {size} байт")
    return variants
