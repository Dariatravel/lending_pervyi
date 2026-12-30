import json
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from botocore.exceptions import ClientError
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import crm_web_media
import kira_public_export as export
import video_quality as quality
import web_video as worker
from catalog_crm_media import build_manifest


HOTEL = export.HOTEL
KEY = f"media/photobank/{HOTEL}/video/test.mov"
INFO = {"ETag": '"abc"', "ContentLength": 100}
BASE = worker.prefix(HOTEL, KEY, INFO)
MISSING = ClientError({"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject")


def test_smallest_qualifying_candidate_and_original_tie(tmp_path):
    original, small, medium, large = (tmp_path / name for name in ("source", "a", "b", "c"))
    for path, size in zip((original, small, medium, large), (100, 25, 45, 100)):
        path.write_bytes(b"a" * size)
    score = Mock(side_effect=[94.99999, 95])
    assert quality.select(original, [large, medium, small], score) == (medium, 95)
    assert [call.args[0] for call in score.call_args_list] == [small, medium]
    assert quality.select(original, [large, small], lambda _: 94) == (original, 100)
    assert quality.select(original, [large], lambda _: pytest.fail("unnecessary check"))[0] == original


def test_sizes_do_not_enlarge_or_rotate():
    assert list(quality.sizes((1280, 720))) == [(1280, 720), (960, 540)]
    assert list(quality.sizes((720, 1280))) == [(720, 1280), (540, 960)]
    assert list(quality.sizes((480, 640))) == [(480, 640)]


@pytest.mark.parametrize("fmt", ["webm", "mp4", "original"])
def test_worker_stores_only_winner_and_reuses_result(fmt):
    s3 = Mock()
    objects = {KEY: INFO}
    def head(Bucket, Key):
        if Key not in objects:
            raise MISSING
        return objects[Key]
    def upload(path, bucket, key, ExtraArgs):
        assert key == BASE + "." + fmt
        objects[key] = {"ContentLength": Path(path).stat().st_size, "ContentType": ExtraArgs["ContentType"], "ETag": '"efg"'}
    def choose(source, work):
        if fmt == "original":
            return source, 100
        work.mkdir()
        out = work / ("winner." + fmt)
        out.write_bytes(b"x" * 75)
        return out, 95.05
    s3.head_object.side_effect = head
    s3.put_object.side_effect = lambda **kwargs: objects.update({kwargs["Key"]: kwargs})
    s3.download_file.side_effect = lambda bucket, key, path: Path(path).write_bytes(b"x" * 100)
    s3.upload_file.side_effect = upload
    with patch.object(worker, "choose_video", choose):
        assert worker.prepare(s3, HOTEL, KEY)
        assert not worker.prepare(s3, HOTEL, KEY)
    assert s3.download_file.call_count == 1
    assert s3.upload_file.call_count == int(fmt != "original")
    assert set(objects) - {KEY} <= {BASE + ".choice", BASE + "." + fmt}
    assert objects[KEY] is INFO
    assert worker.prefix(HOTEL, KEY, {"ETag": '"changed"'}) != BASE
    with patch.object(crm_web_media, "_s3_client", return_value=s3):
        data = {"hotel_id": HOTEL, "media": [{"id": "v", "kind": "video", "key": KEY}]}
        assert crm_web_media.optimize(data, {}, require_format=True) == (
            {} if fmt == "original" else {"v": BASE + "." + fmt}
        )


@pytest.mark.parametrize("score,size,etag", [("94.999", 80, "x"), ("nan", 80, "x"), ("96", 100, "x"),
                                            ("96", 105, "x"), ("97", 50, "changed")])
def test_unqualified_or_replaced_copy_is_not_served(score, size, etag):
    s3 = Mock()
    s3.head_object.side_effect = [
        {"Metadata": {"format": "webm", "vmaf": score, "etag": "x"}},
        {"ContentType": "video/webm", "ContentLength": size, "ETag": etag},
    ]
    assert worker.choice(s3, BASE, 100) is None


def test_no_stale_copy_on_failure_or_source_replacement():
    s3 = Mock()
    s3.head_object.side_effect = [INFO, MISSING, {"ETag": '"updated"'}]
    s3.download_file.side_effect = lambda bucket, key, path: Path(path).write_bytes(b"x" * 100)
    with patch.object(worker, "choose_video", side_effect=lambda src, work: (src, 100)):
        assert worker.prepare(s3, HOTEL, KEY)
    s3.upload_file.assert_not_called()
    assert s3.put_object.call_args.kwargs["Metadata"] == {"format": "retry"}
    data = {"hotel_id": HOTEL, "media": [{"id": "v", "kind": "video", "key": KEY}]}
    with patch.object(crm_web_media, "_s3_client", side_effect=RuntimeError):
        assert not crm_web_media.optimize(data, {**data, "web_media": {"v": "old.webm"}})


def test_published_catalog_rechecks_without_reusing_unmeasured_video():
    row = dict(id="v", hotel_id=HOTEL, key=KEY, etag="v1", kind="video",
               site_publish_requested=True, slugs=["hotel"])
    catalog = {"hotel": "/hotels/hotel/"}
    old = {"v": {"key": KEY, "etag": "v1", "asset": "old.webm"}}
    cache, manifest = build_manifest([row], old, catalog, lambda *a, **k: {})
    assert manifest["/hotels/hotel/"][0]["key"] == KEY
    cache, manifest = build_manifest([row], cache, catalog, lambda *a, **k: {"v": BASE + ".mp4"})
    assert manifest["/hotels/hotel/"][0] == dict(id="v", kind="video", key=BASE + ".mp4", original=KEY)
    assert build_manifest([row], cache, catalog, None, recheck=True)[1] == manifest
    for changes in ({"site_publish_requested": False}, {"etag": "new"}):
        assert not build_manifest([{**row, **changes}], cache, catalog, None, recheck=True)[1]


@pytest.mark.parametrize("fmt", ["mp4", "webm"])
def test_live_card_uses_verified_copy_and_keeps_source(fmt):
    data = json.loads(export.SNAPSHOT.read_bytes())
    row = {"id": HOTEL, "key": KEY, "kind": "video", "group": ""}
    data.update(media=[row], groups=[], web_media={HOTEL: BASE + "." + fmt})
    export.validate(data)
    html = export.crm_gallery(BeautifulSoup("", "html.parser"), data)
    video = BeautifulSoup(html, "html.parser").video
    assert video["data-web-video-src"].endswith(BASE + "." + fmt)
    assert video.source["data-video-src"].endswith(KEY)
    data["web_media"][HOTEL] = BASE.replace(HOTEL, "wrong") + "." + fmt
    with pytest.raises(ValueError):
        export.validate(data)


def test_encode_and_reject_truncated_clip(tmp_path):
    pytest.importorskip("imageio_ffmpeg")
    src = tmp_path / "source.mp4"
    quality.ffmpeg("-format_whitelist", "lavfi", "-f", "lavfi", "-i", "testsrc2=s=240x320:r=24:d=1",
                   "-c:v", "libx264", "-crf", "0", src, work=tmp_path)
    original = src.read_bytes()
    path, score = quality.choose_video(src, tmp_path / "encodes")
    assert score >= 95 and path.stat().st_size < len(original)
    assert src.read_bytes() == original
    truncated = tmp_path / "incomplete.mp4"
    quality.ffmpeg("-i", src, "-t", "0.5", "-c", "copy", truncated, work=tmp_path)
    with pytest.raises(ValueError, match="Неполная"):
        quality.measure(src, truncated, (240, 320))


def test_six_variants_with_audio_and_unchanged_source(tmp_path):
    pytest.importorskip("imageio_ffmpeg")
    src = tmp_path / "input.mp4"
    quality.ffmpeg("-format_whitelist", "lavfi", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=25:d=0.5",
                   "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.5",
                   "-c:v", "libx264", "-crf", "0", "-c:a", "aac", src, work=tmp_path)
    original = src.read_bytes()
    out = tmp_path / "encodes"
    winner, score = quality.choose_video(src, out)
    assert src.read_bytes() == original
    assert (winner == src or winner.stat().st_size < len(original)) and score >= 95
    for extension in ("mp4", "webm"):
        for name in ("web-1280x720", "web-960x540", "light"):
            quality.ffmpeg("-i", out / f"{name}.{extension}", "-map", "0:a:0", "-f", "null", "-", work=out)


def test_failed_measurement_leaves_only_retry_marker():
    s3 = Mock()
    s3.head_object.side_effect = [INFO, MISSING]
    s3.download_file.side_effect = lambda bucket, key, path: Path(path).write_bytes(b"x" * 100)
    with patch.object(worker, "choose_video", side_effect=ValueError("incomplete")), pytest.raises(ValueError):
        worker.prepare(s3, HOTEL, KEY)
    s3.upload_file.assert_not_called()
    s3.put_object.assert_called_once_with(Bucket=worker.BUCKET, Key=BASE + ".choice", Body=b"", Metadata={"format": "retry"})


def test_worker_only_uses_public_sources():
    s3 = Mock()
    s3.get_paginator.return_value.paginate.return_value = [
        {"Contents": [{"Key": "media/crm-catalog/v1/kvartira/example.json"}]}
    ]
    body = Mock()
    body.read.return_value = json.dumps([
        {"kind": "video", "key": KEY},
        {"kind": "photo", "key": KEY},
        {"kind": "video", "key": KEY.replace("test.mov", "../secret.mov")},
        {"kind": "video", "key": BASE + ".mp4"},
    ])
    s3.get_object.return_value = {"Body": body}
    jobs = list(worker.sources(s3))
    assert jobs.count((HOTEL, KEY)) == 1
    assert not any(".." in key or "web-video-v2" in key for _, key in jobs)
    assert any("aleksandriya-domiki-4743/" in key for _, key in jobs)


def test_recent_uploads_take_priority_over_backfill():
    s3 = Mock()
    dates = {"first": 1, "second": 2, "third": 3, "cached": 4}
    s3.head_object.side_effect = lambda Bucket, Key: {"LastModified": dates[Key]}
    jobs = [(HOTEL, name) for name in dates] + [(HOTEL, "third")]
    with patch.object(worker, "_s3_client", return_value=s3), patch.object(worker, "sources", return_value=jobs), \
            patch.object(worker, "prepare", side_effect=[False, True, True]) as run:
        worker.main()
    assert [call.args[2] for call in run.call_args_list] == ["cached", "third", "second"]


def test_targeted_run_reads_only_selected_card():
    client = Mock()
    slug = "aleksandriya-domiki-4743"
    selected = list(worker.sources(client, slug))
    assert selected and all(f"/{slug}/" in key for _, key in selected)
    with pytest.raises(ValueError):
        list(worker.sources(client, "../missing"))
    client.get_paginator.assert_not_called()


def test_yandex_title_case_metadata_and_multipart_etag():
    s3 = Mock()
    etag = '"abcdef-4"'
    s3.head_object.side_effect = [
        {"Metadata": {"Format": "mp4", "Vmaf": "95.184196", "Etag": etag}},
        {"ContentType": "video/mp4", "ContentLength": 75, "ETag": etag},
        {"Metadata": {"Format": "original"}},
        {"Metadata": {"Format": "retry"}, "LastModified": worker.datetime.now(worker.timezone.utc)},
        {"Metadata": {"Format": "webm", "Vmaf": "94.99999", "Etag": etag}},
    ]
    assert worker.choice(s3, BASE, 100) == BASE + ".mp4"
    assert worker.choice(s3, BASE, 100) == ""
    assert worker.choice(s3, BASE, 100) == ""
    assert worker.choice(s3, BASE, 100) is None
