from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from shixing.adapters.review_html import write_review, resource


class LocalReview(unittest.TestCase):
    def test_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            file = root / "测试 #.PNG"
            file.touch()
            self.assertEqual(resource(root, file.name)["src"], "%E6%B5%8B%E8%AF%95%20%23.PNG")
            try:
                (root / "alias.png").symlink_to(file)
            except OSError as exc:
                if getattr(exc, "winerror", 0) != 1314:
                    raise
                with patch.object(Path, "is_symlink", return_value=True):
                    self.assertIn("reason", resource(root, file.name))
            for path in ("测试 #.png", "../frame.png", "/photo.png", "alias.png", "https://example.invalid",
                         "C:/test.png", "a\\b", "missing.jpg", "a/../b", None):
                self.assertIn("reason", resource(root, path))

    def test_escaping(self):
        with tempfile.TemporaryDirectory() as tmp:
            title = "</script><script>alert(1)</script>"
            path = write_review(tmp, {"title": title, "original": "https://example.invalid/1.jpg"})
            html = path.read_text("utf8")
            self.assertNotIn(title, html)
            self.assertNotIn("example.invalid", html)
            self.assertIn("default-src 'none'", html)
            with self.assertRaises(FileExistsError):
                write_review(tmp, {})
