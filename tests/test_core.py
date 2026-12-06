import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core  # noqa: E402


class LinkRules(unittest.TestCase):
    def test_good(self):
        for u in ("https://www.youtube.com/watch?v=abc", "https://youtu.be/abc",
                  "https://www.instagram.com/reel/x/", "https://pin.it/x", "https://www.pinterest.com/pin/1/"):
            self.assertEqual(core.validate_url(u), u)

    def test_bad(self):
        for u in ("http://youtube.com/watch?v=a", "https://evil.com/youtube.com", "https://youtube.com.evil.com/x",
                  "https://user:pw@youtube.com/x", "https://youtube.com:8080/x", "nonsense", ""):
            with self.assertRaises(ValueError):
                core.validate_url(u)

    def test_items(self):
        self.assertEqual(core.parse_items("1-3,5", 10), [1, 2, 3, 5])
        self.assertEqual(core.parse_items("8-20", 10), [8, 9, 10])
        with self.assertRaises(ValueError):
            core.parse_items("abc", 10)
        with self.assertRaises(ValueError):
            core.parse_items("11-12", 10)


class Transcript(unittest.TestCase):
    VTT = """WEBVTT

00:00:01.000 --> 00:00:03.000
Hello there

00:00:03.000 --> 00:00:05.000
Hello there
this is a test

00:00:12.000 --> 00:00:14.000
<c>New</c> paragraph &amp; more
"""

    def test_plain(self):
        t = core.vtt_to_text(self.VTT)
        self.assertIn("Hello there this is a test", t)
        self.assertEqual(t.count("Hello there"), 1)
        self.assertIn("New paragraph & more", t)
        self.assertNotIn("[", t)

    def test_stamps(self):
        t = core.vtt_to_text(self.VTT, True)
        self.assertTrue(t.startswith("[00:01] Hello there"))
        self.assertIn("[00:12] New paragraph", t)


class Misc(unittest.TestCase):
    def test_error_text(self):
        self.assertEqual(core.clean_error("ERROR: [youtube] abc: Video unavailable"), "Video unavailable")
        self.assertTrue(core.looks_blocked("Sign in to confirm you're not a bot"))
        self.assertFalse(core.looks_blocked("Video unavailable"))

    def test_safe_name(self):
        self.assertEqual(core.safe_name('a/b:c*?"d'), "abcd")


if __name__ == "__main__":
    unittest.main()
