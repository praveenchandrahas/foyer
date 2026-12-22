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




class SeekPack(unittest.TestCase):
    def test_frame_follows_alias(self):
        import json
        import tempfile
        from pathlib import Path
        from foyer_lib import seekpack
        tmp = Path(tempfile.mkdtemp())
        store, lib = tmp / "store", tmp / "lib"
        a, b = "A.2020.1080p/A.mkv", "A.2020.2160p/A.mkv"
        for rel in (a, b):
            (lib / rel).parent.mkdir(parents=True, exist_ok=True)
            (lib / rel).write_bytes(b"x")
        ea = store / (a + ".seekthumbs")
        ea.mkdir(parents=True)
        jpgs = [b"\xff\xd8one", b"\xff\xd8two", b""]
        (ea / "thumbs.pack").write_bytes(b"".join(jpgs))
        offs = [0, len(jpgs[0]), len(jpgs[0]) + len(jpgs[1])]
        (ea / "index.json").write_text(json.dumps({"v": 1, "interval": 10, "count": 3, "offsets": offs,
                                                    "lengths": [len(j) for j in jpgs], "made": "m1"}))
        eb = store / (b + ".seekthumbs")
        eb.mkdir(parents=True)
        (eb / "index.json").write_text(json.dumps({"v": 2, "alias_of": a, "target_made": "m1", "size": 1}))
        f = lambda rel, t: seekpack.frame(str(store), str(lib), str(lib / rel), t)
        self.assertEqual(f(a, 12), b"\xff\xd8two")
        self.assertEqual(f(b, 4), b"\xff\xd8one")
        self.assertIsNone(f(b, 25))                       # no picture stored there
        (eb / "index.json").write_text(json.dumps({"v": 2, "alias_of": a, "target_made": "old", "size": 1}))
        self.assertIsNone(f(b, 4))                        # the target was rebuilt since: the link isn't trusted
        self.assertIsNone(seekpack.frame(str(store), str(lib), "/elsewhere/x.mkv", 4))

    def test_frame_follows_external_symlink(self):
        import json
        import tempfile
        from pathlib import Path
        from foyer_lib import seekpack
        tmp = Path(tempfile.mkdtemp())
        store, lib, ext = tmp / "store", tmp / "lib", tmp / "ext"
        real_file = ext / "Show.2020" / "Show.mkv"
        real_file.parent.mkdir(parents=True, exist_ok=True)
        real_file.write_bytes(b"x")
        sym = lib / "Movies" / "Show.mkv"
        sym.parent.mkdir(parents=True, exist_ok=True)
        sym.symlink_to(real_file)
        ea = store / "Show.2020" / "Show.mkv.seekthumbs"
        ea.mkdir(parents=True)
        jpg = b"\xff\xd8ext-frame"
        (ea / "thumbs.pack").write_bytes(jpg)
        (ea / "index.json").write_text(json.dumps({"v": 1, "interval": 10, "count": 1, "offsets": [0],
                                                    "lengths": [len(jpg)], "made": "m1"}))
        self.assertEqual(seekpack.frame(str(store), str(lib), str(sym), 4), jpg)
        self.assertIsNone(seekpack.frame(str(store), str(lib), "/elsewhere/x.mkv", 4))


class Packs(unittest.TestCase):
    def test_collection_folder_files_name_their_own_film(self):
        from foyer_lib import scan
        top = "Matrix - The Matrix (1999-2021) KOLEKCJA.2160p"
        recs = {}
        for f in ("The.Matrix.1999.2160p.mkv", "The.Matrix.Reloaded.2003.2160p.mkv", "The.Matrix.Revolutions.2003.2160p.mkv"):
            path = f"/lib/{top}/{f}"
            recs[path] = {"path": path, "size": 60e9, "mtime": 1, "top": top, "folder": top, "disc": False, "curated": set()}
        rules = {"movie": [(__import__("re").compile(r"\bmatrix\b.*1999", 2), "The Matrix", 1999, [], "The Matrix")], "tv": [], "concert": []}
        cfg = {"min_film_mb": "300", "intros": [], "intro_tests": [], "intro_skip": []}
        cfg = dict(cfg, library="/lib")
        items = scan.build(cfg, recs=recs, rules=rules)["items"]
        got = sorted((i.get("title"), i.get("year")) for i in items if i.get("kind") == "film")
        self.assertEqual(got, [("The Matrix", 1999), ("The Matrix Reloaded", 2003), ("The Matrix Revolutions", 2003)])


class ReadableFallback(unittest.TestCase):
    def test_scene_moves_to_a_readable_copy_of_the_same_cut(self):
        import tempfile, types
        from foyer_lib.catalog import Catalog
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "good.mkv"); other_cut = os.path.join(d, "theatrical.mkv")
            for f in (good, other_cut):
                with open(f, "wb") as fh:
                    fh.write(b"x" * 1000)
            dead = os.path.join(d, "dead.mkv")          # a folder stands in for a file that fails to read (EIO)
            os.mkdir(dead)
            fake = types.SimpleNamespace(_readable_cache={}, cfg={})
            fake._unreadable = lambda path, timeout=5.0: Catalog._unreadable(fake, path, timeout)
            fake._mount_state = lambda path, timeout=5.0: Catalog._mount_state(fake, path, timeout)
            fake._map_scene_time = lambda r, at, x: Catalog._map_scene_time(fake, r, at, x)
            r = {"path": dead, "dur": 14125}
            rels = [r, {"path": other_cut, "dur": 10700}, {"path": good, "dur": 14138}, {"path": good, "dur": 14130, "disc": True}]
            self.assertTrue(fake._unreadable(dead))
            self.assertFalse(fake._unreadable(good))
            alt, at = Catalog._readable_alternative(fake, rels, r, at=3420)
            self.assertEqual(alt["path"], good)                      # not the other cut (no thumbnails to match), not the disc
            self.assertAlmostEqual(at, 3420 * 14138 / 14125)
            self.assertEqual(Catalog._readable_alternative(fake, rels, r, at=None)[0]["path"], other_cut)   # no scene: best readable


if __name__ == "__main__":
    unittest.main()
