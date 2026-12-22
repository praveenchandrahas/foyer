"""Small checks for the parts that decide what a file is and which version plays."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from foyer_lib import names, rank  # noqa: E402


class Names(unittest.TestCase):
    def test_resolution_is_not_a_year(self):
        p = names.parse_name("Some.Film.3D.OU.1920x2160.90fps.10bit.HEVC")
        self.assertNotEqual(p.get("year"), 1920)

    def test_title_and_year(self):
        p = names.parse_name("Some.Film.2014.2160p.UHD.BluRay.REMUX.HDR.HEVC.DTS-HD.MA.5.1")
        self.assertEqual(p["year"], 2014)
        self.assertEqual(p["title"].lower(), "some film")

    def test_leading_imax_word_is_not_the_title(self):
        p = names.parse_name("IMAX Some Documentary 2010 1080p BluRay")
        self.assertEqual(p["year"], 2010)
        self.assertFalse(p["title"].lower().startswith("imax"))


class Original(unittest.TestCase):
    def test_core_in_a_technical_description_is_not_original(self):
        t = "Compatibility Track / Dolby Digital Plus Audio / 7.1 (Core: AC-3 / 5.1-EX / 48 kHz / 640 kbps)"
        self.assertIsNone(rank.ORIGINAL_WORDS.search(t))

    def test_labelled_original(self):
        self.assertTrue(rank.ORIGINAL_WORDS.search("DTS-HD Master Audio 5.1 Original UHD Bluray Audio"))
        self.assertTrue(rank.ORIGINAL_WORDS.search("Original IMAX 6 Track DTS-HD 5.1"))

    def test_upmix_is_added(self):
        self.assertTrue(rank.ADDED_WORDS.search("Dolby Atmos 7.1.4 upmix"))


if __name__ == "__main__":
    unittest.main()
