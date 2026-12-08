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

        args = Namespace(scan=True, from_watch_targets=False, slug="", limit=None, dry_run=False, force=True, retry_only=False, defer_empty_replies=False)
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


class DeferredReplyTest(unittest.IsolatedAsyncioTestCase):
    async def simulate(self, root, outcomes, *, prior=(), watch=("healthy", "empty"), retry_only=False, defer=True):
        from argparse import Namespace
        from contextlib import asynccontextmanager

        queue_path = root / "queue.json"
        report_path = root / "report.txt"
        client = AsyncMock()
        client.is_user_authorized.return_value = True

        @asynccontextmanager
        async def connected(*args, **kwargs):
            yield client

        def targets(only_slugs, limit):
            return [sync.Target("hotel", slug, slug, "channel", i, None, [])
                    for i, slug in enumerate(sorted(only_slugs), 1)]

        async def apply(client, target, dry_run, force):
            result = outcomes[target.slug]
            if isinstance(result, Exception):
                raise result
            return result

        with (
            patch.object(sync, "RETRY_PATH", queue_path),
            patch.object(sync, "REPORT_PATH", report_path),
            patch.object(sync, "resolve_slugs_from_watch_targets", return_value=set(watch)),
            patch.object(sync, "load_targets_from_snapshot", side_effect=targets),
            patch.object(sync, "has_crm_snapshot", return_value=False),
            patch.object(sync, "load_env_files"),
            patch.object(sync, "connected_telegram_client", connected),
            patch.object(sync, "apply_target", side_effect=apply) as applied,
            patch.object(sync.asyncio, "sleep", new_callable=AsyncMock),
        ):
            if prior:
                sync.save_retries(set(prior))
            result = await sync.run(Namespace(
                slug="", from_watch_targets=True, scan=False, dry_run=False, force=True,
                limit=None, retry_only=retry_only, defer_empty_replies=defer,
            ))
            return result, sync.load_retries(), [c.args[1].slug for c in applied.await_args_list]

    async def test_empty_reply_does_not_block_other_objects(self):
        with tempfile.TemporaryDirectory() as work:
            result = await self.simulate(Path(work), {"healthy": (True, "updated"), "empty": (False, sync.EMPTY_RESPONSE)})
        self.assertEqual(result, (0, {"empty"}, ["empty", "healthy"]))

    async def test_retries_even_without_a_post_change_then_clears_the_queue(self):
        with tempfile.TemporaryDirectory() as work:
            result = await self.simulate(Path(work), {"empty": (True, "updated")}, prior=("empty",), retry_only=True)
        self.assertEqual(result, (0, set(), ["empty"]))

    async def test_missing_media_or_network_exception_is_still_a_failure(self):
        for fault in ((False, "no media downloaded for block"), RuntimeError("network timeout")):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as work:
                result = await self.simulate(Path(work), {
                    "healthy": fault, "empty": (False, sync.EMPTY_RESPONSE), "older": (True, "updated"),
                }, prior=("older",))
                self.assertEqual(result, (1, {"older"}, ["empty", "healthy", "older"]))

    async def test_nonqueue_mode_preserves_existing_skip_behavior(self):
        with tempfile.TemporaryDirectory() as work:
            result = await self.simulate(Path(work), {"healthy": (True, "updated"), "empty": (False, sync.EMPTY_RESPONSE)}, defer=False)
        self.assertEqual(result, (0, set(), ["empty", "healthy"]))
