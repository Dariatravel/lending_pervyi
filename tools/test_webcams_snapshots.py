"""Offline checks for the webcam uploader (python -m unittest tools.test_webcams_snapshots)."""
import datetime
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

from tools import webcams_snapshots as snapshots


class FixedDatetime(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 8, 10, tzinfo=datetime.timezone.utc).astimezone(tz)


class SnapshotTests(unittest.TestCase):
    def run_capture(self, *, measured, have_ffmpeg=True):
        s3 = Mock()
        s3.head_object.side_effect = [
            {"LastModified": FixedDatetime.now(datetime.timezone.utc)},
            snapshots.ClientError({"Error": {"Code": "404"}}, "HeadObject"),
        ]
        registry = {
            "sources": {"amobile": {"preview_base": "https://example.test/{channel}"}},
            "blocks": [{"city": "Test", "cams": [
                {"id": cam, "channel": cam, "source": "amobile", "title": cam}
                for cam in ("already-fresh", "still-stale")
            ]}],
        }
        with ExitStack() as stack:
            stack.enter_context(patch("datetime.datetime", FixedDatetime))
            for name, value in {
                "REGISTRY": Mock(read_text=Mock(return_value=snapshots.json.dumps(registry))),
                "load_yandex_env": Mock(),
                "_s3_client": Mock(return_value=s3),
                "fetch_bytes": Mock(return_value=b"\xff\xd8\xff" + b"x" * 6000),
                "brightness": Mock(return_value=measured),
                "rescale_jpeg": Mock(),
                "purge_cdn": Mock(),
            }.items():
                stack.enter_context(patch.object(snapshots, name, value))
            stack.enter_context(patch.object(snapshots.shutil, "which", return_value="/usr/bin/ffmpeg" if have_ffmpeg else None))
            return snapshots.main(), s3, snapshots.fetch_bytes, snapshots.purge_cdn

    def test_partial_run_only_refreshes_stale_camera(self):
        code, s3, fetch, purge = self.run_capture(measured=140)
        self.assertEqual(code, 0)
        fetch.assert_called_once_with("https://example.test/still-stale")
        s3.upload_file.assert_called_once()
        self.assertEqual(s3.upload_file.call_args.args[2], "media/webcams/still-stale.jpg")
        purge.assert_called_once_with(["/media/webcams/still-stale.jpg"])

    def test_unmeasured_and_dark_frames_do_not_upload(self):
        for measured, expected in ((None, 1), (12, 0)):
            with self.subTest(measured=measured):
                code, s3, _, purge = self.run_capture(measured=measured)
                self.assertEqual(code, expected)
                s3.upload_file.assert_not_called()
                purge.assert_not_called()

    def test_missing_ffmpeg_does_not_fetch_or_upload(self):
        code, s3, fetch, _ = self.run_capture(measured=None, have_ffmpeg=False)
        self.assertEqual(code, 1)
        fetch.assert_not_called()
        s3.upload_file.assert_not_called()

    def test_permission_error_is_not_treated_as_missing_object(self):
        s3 = Mock()
        s3.head_object.side_effect = snapshots.ClientError({"Error": {"Code": "403"}}, "HeadObject")
        with self.assertRaises(snapshots.ClientError):
            snapshots.already_updated_today(s3, "media/webcams/test.jpg")
