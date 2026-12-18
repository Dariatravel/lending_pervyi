"""Generate only missing previews for published videos. Never replace a CRM choice."""
import hashlib
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup
from botocore.exceptions import ClientError
from yandex_storage import _s3_client

ROOT = Path(__file__).resolve().parents[1]
BUCKET = "abhazbereg-media"


def sources(html):
    for video in BeautifulSoup(html, "html.parser").select("video.local-video"):
        if video.get("poster") or video.get("data-gallery-poster"):
            continue
        source = video.find("source") or video
        url = urlsplit(source.get("src") or source.get("data-video-src", ""))
        path = unquote(url.path).removeprefix("/abhazbereg-media").lstrip("/")
        if not re.fullmatch(r"media/[\w./ -]+\.(?:mp4|mov|webm|m4v)", path, re.I) or ".." in path:
            continue
        name = video.get("data-crm-media-id", "") if path.startswith("media/photobank/") else ""
        if not re.fullmatch("[a-f0-9-]{36}", name):
            name = hashlib.sha256(path.encode()).hexdigest()
        yield "media/video-covers/v1/" + name + ".jpg", path


def ensure(client, target, key):
    try:
        client.head_object(Bucket=BUCKET, Key=target)
        return
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
    url = client.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=300)
    for seek in ("1", "0"):
        result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", seek, "-i", url,
                                 "-frames:v", "1", "-vf", "scale=960:960:force_original_aspect_ratio=decrease",
                                 "-q:v", "4", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                                capture_output=True, timeout=60)
        if result.returncode == 0 and result.stdout.startswith(b"\xff\xd8"):
            try:
                client.put_object(Bucket=BUCKET, Key=target, Body=result.stdout, IfNoneMatch="*",
                                  ContentType="image/jpeg", CacheControl="public, max-age=60")
            except ClientError as error:
                if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                    raise
            return
    raise ValueError("No video frame")


if __name__ == "__main__":
    jobs = {}
    for page in ROOT.glob("hotels/*/index.html"):
        html = page.read_text()
        if "<video" in html:
            jobs.update(sources(html))
    print("Video covers:", len(jobs))
    client = _s3_client()
    failed = []
    for target, key in jobs.items():
        try:
            ensure(client, target, key)
        except Exception as error:
            print("Failed", target, type(error).__name__)
            failed.append(target)
    if failed:
        raise SystemExit(f"Failed: {len(failed)}")
