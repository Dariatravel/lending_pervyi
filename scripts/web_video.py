"""Background selection for already published CRM videos. Never writes to a source key."""
import hashlib
import json
import logging
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from boto3.exceptions import S3UploadFailedError
from botocore.exceptions import BotoCoreError, ClientError

from video_quality import MIN_VMAF, choose_video
from yandex_storage import _s3_client

BUCKET = "abhazbereg-media"
FORMATS = {"mp4": "video/mp4", "webm": "video/webm"}
UPLOAD = re.compile(r"media/photobank/([a-f0-9-]{36})/video/[a-zA-Z0-9_-]+\.(?:mp4|mov|webm)")
ERRORS = (BotoCoreError, ClientError, S3UploadFailedError, OSError, subprocess.SubprocessError, ValueError, KeyError)


def prefix(hotel, key, info):
    version = hashlib.sha256(f'{key}:{info["ETag"]}'.encode()).hexdigest()
    return f"media/photobank/{hotel}/web-video-v2/{version}"


def choice(client, base, size):
    """Return None for unfinished jobs, '' for the original or the verified copy key."""
    try:
        record = client.head_object(Bucket=BUCKET, Key=base + ".choice")
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return None
        raise
    # Yandex returns S3 user metadata with title-cased keys (Format, Vmaf, Etag).
    meta = {name.lower(): value for name, value in record["Metadata"].items()}
    fmt = meta.get("format")
    if fmt == "original":
        return ""
    if fmt == "retry":
        age = datetime.now(timezone.utc) - record["LastModified"]
        return "" if age.total_seconds() < 86400 else None
    if fmt not in FORMATS or not MIN_VMAF <= float(meta.get("vmaf", "0")) <= 100:
        return None
    target = base + "." + fmt
    try:
        obj = client.head_object(Bucket=BUCKET, Key=target)
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return None
        raise
    if (0 < obj["ContentLength"] < size and obj["ContentType"] == FORMATS[fmt]
            and obj["ETag"] == meta.get("etag")):
        return target
    return None


def prepare(client, hotel, key, info=None):
    info = info or client.head_object(Bucket=BUCKET, Key=key)
    base = prefix(hotel, key, info)
    selected = choice(client, base, info["ContentLength"])
    if selected is not None:
        print(f"{base}: {selected or 'исходник (копия не выбрана или ожидается повтор)'}")
        return False

    def remember(**metadata):
        client.put_object(Bucket=BUCKET, Key=base + ".choice", Body=b"", Metadata=metadata)

    # A runner timeout must not strand every later video behind the same large input.
    remember(format="retry")
    with tempfile.TemporaryDirectory() as work:
        source = Path(work).resolve() / ("source" + Path(key).suffix)
        client.download_file(BUCKET, key, str(source))
        if source.stat().st_size != info["ContentLength"]:
            raise ValueError("Размер исходника изменился")
        winner, score = choose_video(source, Path(work) / "copies")
        if client.head_object(Bucket=BUCKET, Key=key)["ETag"] != info["ETag"]:
            return True  # Never associate a result with a replacement file.
        if winner == source:
            remember(format="original")
        else:
            if not (MIN_VMAF <= score <= 100 and 0 < winner.stat().st_size < info["ContentLength"]):
                raise ValueError("Недопустимая копия")
            fmt = winner.suffix[1:]
            target = base + "." + fmt
            client.upload_file(str(winner), BUCKET, target, ExtraArgs={
                "ContentType": FORMATS[fmt], "CacheControl": "public, max-age=31536000, immutable"})
            obj = client.head_object(Bucket=BUCKET, Key=target)
            if obj["ContentLength"] != winner.stat().st_size:
                raise ValueError("Не совпал размер копии")
            remember(format=fmt, vmaf=str(score), etag=obj["ETag"])
        label = "исходник" if winner == source else winner.name
        print(f"{base}: {label}, {info['ContentLength']} → {winner.stat().st_size} байт, VMAF {score:.4f}", flush=True)
    return True


def sources(client, slug=""):
    from kira_public_export import ROOT, validate
    paths = sorted((ROOT / "data/hotel-public-layout").glob("*.json"))
    if slug:
        paths = [path for path in paths if path.stem == slug]
        if not paths:
            raise ValueError("Нет опубликованной карточки с таким адресом")
    for path in paths:
        data = validate(json.loads(path.read_bytes()), path.stem)
        for row in data["media"]:
            if row["kind"] == "video":
                yield data["hotel_id"], row["key"]
    if slug:
        return
    # The catalog publishes the original until the background copy is ready.
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="media/crm-catalog/v1/"):
        for item in page.get("Contents", []):
            if not re.fullmatch(r"media/crm-catalog/v1/(?:hotels|kvartira)/[a-z0-9-]+\.json", item["Key"]):
                continue
            body = client.get_object(Bucket=BUCKET, Key=item["Key"])["Body"]
            for row in json.loads(body.read()):
                match = UPLOAD.fullmatch(row.get("key", ""))
                if row.get("kind") == "video" and match:
                    yield match[1], row["key"]


def main():
    client = _s3_client()
    # Prioritize fresh uploads even during the first pass through the archive.
    slug = os.getenv("HOTEL_SLUG", "").strip()
    pending = []
    failures = 0
    with ThreadPoolExecutor(max_workers=5) as pool:
        checks = {(hotel, key): pool.submit(client.head_object, Bucket=BUCKET, Key=key)
                  for hotel, key in set(sources(client, slug))}
        if slug and not checks:
            raise ValueError("У выбранной карточки нет опубликованных роликов")
        for (hotel, key), check in checks.items():
            try:
                pending.append((hotel, key, check.result()))
            except ERRORS as error:
                logging.warning("Не удалось прочитать %s: %s", key, error)
                failures += 1
    attempted = 0
    for hotel, key, info in sorted(pending, key=lambda item: item[2]["LastModified"], reverse=True):
        try:
            attempted += int(prepare(client, hotel, key, info))
        except ERRORS as error:
            logging.warning("Не удалось проверить %s: %s", key, error)
            failures += 1
            attempted += 1
        if attempted >= 2:
            break
    if failures:
        raise SystemExit(f"Ошибок обработки видео: {failures}")


if __name__ == "__main__":
    main()
