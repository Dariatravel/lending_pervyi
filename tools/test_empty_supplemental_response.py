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
