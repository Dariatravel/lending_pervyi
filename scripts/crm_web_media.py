"""Подготовить облегчённые версии опубликованных файлов фотобанка."""

import hashlib
import logging
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from boto3.exceptions import S3UploadFailedError
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps
from yandex_storage import _s3_client
from web_video import choice, prefix

BUCKET = "abhazbereg-media"


def encode_photo(source, output):
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image)
        image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        image.save(output, "WEBP", quality=78)


def optimize(data, previous, *, require_format=False):
    previous_keys = {row["id"]: row["key"] for row in previous.get("media", [])}
    old_variants = previous.get("web_media", {})
    variants = {row["id"]: old_variants[row["id"]] for row in data["media"]
                if row["kind"] == "photo" and row["id"] in old_variants and row["key"] == previous_keys.get(row["id"])}
    try:
        client = _s3_client()
    except (RuntimeError, BotoCoreError) as error:
        logging.warning("Не удалось подключить обработку медиа: %s", error)
        return variants
    for row in reversed(data["media"]):
        key = row["key"]
        if row["kind"] == "video":
            # Never block the export on encoding. The worker only sees published originals.
            try:
                info = client.head_object(Bucket=BUCKET, Key=key)
                selected = choice(client, prefix(data["hotel_id"], key, info), info["ContentLength"])
                if selected:
                    variants[row["id"]] = selected
            except (ClientError, BotoCoreError, ValueError, KeyError) as error:
                logging.warning("Используем исходное видео %s: %s", row["id"], error)
            continue
        if not key.startswith("media/photobank/"):
            continue
        try:
            info = client.head_object(Bucket=BUCKET, Key=key)
        except (ClientError, BotoCoreError) as error:
            logging.warning("Не удалось проверить исходник %s: %s", row["id"], error)
            continue
        extension, content_type = "webp", "image/webp"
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
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / Path(key).name
            output = Path(work) / ("web." + extension)
            try:
                client.download_file(BUCKET, key, str(source))
                encode_photo(source, output)
                size = output.stat().st_size
                if size == 0:
                    continue
                client.upload_file(str(output), BUCKET, target, ExtraArgs={
                    "ContentType": content_type, "CacheControl": "public, max-age=31536000, immutable"})
            except (ClientError, BotoCoreError, S3UploadFailedError, OSError) as error:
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
