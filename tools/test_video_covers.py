import hashlib
import sys
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from video_covers import sources, ensure


def test_source_video_and_saved_choice():
    uid = "ccb93ba2-8c53-4632-b26b-9e9d196dbd37"
    html = f'<video class="local-video" data-crm-media-id="{uid}" data-web-video-src="other.webm"><source data-video-src="https://storage.yandexcloud.net/abhazbereg-media/media/photobank/a/video/b.mp4"/></video>'
    jobs = list(sources(html))
    assert jobs == [(f"media/video-covers/v1/{uid}.jpg", "media/photobank/a/video/b.mp4")]
    assert not list(sources(html.replace("<video ", '<video poster="existing.jpg" ')))
    client = Mock()
    ensure(client, *jobs[0])
    client.put_object.assert_not_called()


def test_imported_video_uses_source_key():
    key = "media/videos/hotels/grant/01.mp4"
    jobs = list(sources(f'<video class="local-video" src="/{key}?v=4"></video>'))
    assert jobs == [("media/video-covers/v1/" + hashlib.sha256(key.encode()).hexdigest() + ".jpg", key)]


def test_dynamic_catalog_includes_only_its_videos():
    import json
    from video_covers import catalog_sources
    uid = "ccb93ba2-8c53-4632-b26b-9e9d196dbd37"
    key = f"media/photobank/{uid}/web-v1/" + "f"*64 + ".webm"
    client = Mock()
    client.get_paginator.return_value.paginate.return_value = [{"Contents": [{"Key": "grant.json"}]}]
    body = Mock()
    body.read.return_value = json.dumps([{"id": uid, "key": key, "kind": "video"},
                                         {"id": uid, "key": "other", "kind": "video"}])
    client.get_object.return_value = {"Body": body}
    assert list(catalog_sources(client)) == [(f"media/video-covers/v1/{uid}.jpg", key)]
