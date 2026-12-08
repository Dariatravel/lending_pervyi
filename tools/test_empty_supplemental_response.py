from argparse import Namespace
from contextlib import asynccontextmanager
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import apply_telegram_supplemental_comments as sync


class EmptyResponseTest(unittest.IsolatedAsyncioTestCase):
    async def test_force_preserves_page_and_manifest(self):
        target = sync.Target("hotel", "example", "Объект", "channel", 1, None, [])
        with tempfile.TemporaryDirectory() as directory:
            page = Path(directory) / "index.html"
            original = '<section id="supplemental-comments">Сохранённая цена</section>'
            page.write_text(original)
            with patch.object(sync, "page_path", return_value=page), patch.object(
                sync, "fetch_comment_messages", new=AsyncMock(return_value={})
            ), patch.object(sync, "remove_supplemental_section") as remove:
                changed, _ = await sync.apply_target(AsyncMock(), target, dry_run=False, force=True)
            self.assertFalse(changed)
            self.assertEqual(page.read_text(), original)
            remove.assert_not_called()

    async def test_scan_skips_empty_response_and_reports_real_failure(self):
        @asynccontextmanager
        async def connection(*args, **kwargs):
            yield AsyncMock()

        args = Namespace(scan=True, from_watch_targets=False, slug="", limit=None, dry_run=False, force=True)
        targets = [sync.Target("hotel", slug, slug, "channel", 1, None, [])
                   for slug in ("empty", "another")]
        for second, code in [((True, "updated"), 0), (RuntimeError("network failure"), 1)]:
            with self.subTest(second=second), tempfile.TemporaryDirectory() as directory:
                report = Path(directory) / "report.txt"
                with patch.object(sync, "REPORT_PATH", report), patch.object(sync, "load_env_files"), patch.object(
                    sync, "load_targets_from_snapshot", return_value=targets
                ), patch.object(sync, "connected_telegram_client", connection), patch.object(
                    sync, "apply_target", new=AsyncMock(side_effect=[(False, sync.EMPTY_RESPONSE), second])
                ):
                    self.assertEqual(await sync.run(args), code)
                self.assertIn("[SKIP] empty:", report.read_text())
                self.assertIn(("[ERR]" if code else "[OK]") + " another:", report.read_text())
