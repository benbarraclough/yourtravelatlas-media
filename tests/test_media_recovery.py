import hashlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from PIL import Image, ImageDraw

from scripts import media_source, render, render_reel
from scripts.render_output import staged_output


class MediaRecovery(unittest.TestCase):
    def test_failed_staging_preserves_complete_output(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "post"
            output.mkdir()
            (output / "01.jpg").write_bytes(b"approved")
            with self.assertRaises(ValueError):
                with staged_output(output) as staged:
                    (staged / "01.jpg").write_bytes(b"partial")
                    raise ValueError("Second slide failed")
            self.assertEqual((output / "01.jpg").read_bytes(), b"approved")
            with staged_output(output) as staged:
                (staged / "02.jpg").write_bytes(b"replacement")
            self.assertEqual([p.name for p in output.iterdir()], ["02.jpg"])

    def test_transient_download_and_corrupt_cache_recover(self):
        with tempfile.TemporaryDirectory() as folder:
            url = "https://images.pexels.com/story.jpg"
            args = (url, {"images.pexels.com"}, "image", 100, Path.read_bytes)

            def retry(url, path, hosts, kind, limit):
                if stream.call_count == 1:
                    raise requests.Timeout()
                path.write_bytes(b"original")

            with patch.object(media_source, "CACHE", Path(folder)), patch.object(media_source.time, "sleep"):
                with patch.object(media_source, "stream", side_effect=retry) as stream:
                    path, sha, data = media_source.acquire(*args)
                    self.assertEqual(stream.call_count, 2)
                    self.assertEqual(data, b"original")
                    self.assertEqual(sha, hashlib.sha256(data).hexdigest())
                    self.assertEqual(media_source.acquire(*args)[0], path)
                    self.assertEqual(stream.call_count, 2)
                    path.write_bytes(b"corrupted")
                    with patch.dict("os.environ", {"ATLAS_OFFLINE": "1"}):
                        with self.assertRaisesRegex(requests.ConnectionError, "offline cache"):
                            media_source.acquire(*args)
                    self.assertEqual(media_source.acquire(*args)[2], b"original")
                    self.assertEqual(stream.call_count, 3)

    def test_redirect_checked_before_following(self):
        response = requests.Response()
        response.raw = io.BytesIO()
        response.status_code = 302
        response.headers["Location"] = "https://unexpected.example/photo.jpg"
        with patch.object(media_source.SESSION, "get", return_value=response) as get:
            with self.assertRaisesRegex(ValueError, "Unsupported HTTPS"):
                media_source.stream("https://images.pexels.com/photo.jpg", Path("unused"),
                                    {"images.pexels.com"}, "image", 100)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            self.assertEqual(get.call_count, 1)

    def test_carousel_checks_actual_dimensions_and_completeness(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            image = output / "01.jpg"
            Image.new("RGB", (1080, 1080)).save(image)
            evidence = [{"file": image.name, "size": [1080, 1350], "output_sha256": media_source.digest(image)}]
            with self.assertRaisesRegex(ValueError, "1080×1350"):
                render.validate_jpegs(output, evidence, 1)
            image.unlink()
            with self.assertRaisesRegex(ValueError, "Missing"):
                render.validate_jpegs(output, evidence, 1)

    def test_unbroken_overlay_is_rejected(self):
        draw = ImageDraw.Draw(Image.new("RGB", (200, 200)))
        with self.assertRaisesRegex(ValueError, "Unbroken text"):
            render.lines_to_fit(draw, "W" * 90, render.font(30), 200)

    def test_static_video_rejected_before_overlay(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "static.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=128x128:r=30",
                            "-t", "3", "-c:v", "libx264", str(path)], check=True)
            with self.assertRaisesRegex(ValueError, "no usable frame motion"):
                render_reel.verify_motion(path, 0, 3)
