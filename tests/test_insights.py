"""The play log (one line per sitting) and what the Insights page is told about the disk and about watching."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, insights, player, playlog, store  # noqa: E402

ONE, ONE_UHD, TWO = "Film.One.2001.1080p.BluRay.x264-AAA", "Film.One.2001.2160p.UHD.BluRay.REMUX-CCC", "Film.Two.2002.2160p.WEB-DL-BBB"


class Sittings(unittest.TestCase):
    """The player's side: when a file is left, what is reported of the sitting."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.st = store.Store({"data_dir": tmp.name, "library": "/lib", "shelf_history": ""})
        pl = self.pl = player.Player.__new__(player.Player)
        pl.store, pl.lock, pl.reel, pl.on_saved = self.st, threading.Lock(), [], None
        self.told = []
        pl.on_played = self.told.append

    def leave(self, **cur):
        self.pl.cur = {"path": "/lib/a.mkv", "intro": False, "began": 1_800_000_000.4, **cur}
        self.pl._finish()

    def test_a_sitting_is_reported_with_what_actually_played(self):
        self.leave(seen=3725.6, first=1200.0, pos=4990.2, dur=9000.0, audio="truehd 8")
        self.assertEqual(self.told, [{"at": 1_800_000_000, "path": "/lib/a.mkv", "secs": 3726, "from": 1200, "to": 4990, "dur": 9000,
                                      "scene": False, "audio": "truehd 8"}])

    def test_a_glance_an_intro_and_a_scene(self):
        self.leave(seen=12.0, pos=12.0, dur=9000.0)                    # under half a minute: not a sitting
        self.leave(seen=90.0, pos=90.0, dur=95.0, intro=True)          # the intro before a film isn't one either
        self.assertEqual(self.told, [])
        self.st.begin_sample("/lib/a.mkv")                             # a scene, or a reel: logged, and marked as such
        self.leave(seen=160.0, first=1830.0, pos=1990.0, dur=9000.0)
        self.assertEqual((self.told[0]["scene"], self.told[0]["secs"]), (True, 160))
        self.assertEqual(self.st.history()["/lib/a.mkv"]["pos"], 0)    # and still no place in the film

    def test_a_log_that_cannot_be_written_does_not_stop_the_history(self):
        self.pl.on_played = mock.Mock(side_effect=OSError("disk full"))
        with mock.patch("builtins.print"):
            self.leave(seen=600.0, pos=600.0, dur=9000.0)
        self.assertEqual(self.st.history()["/lib/a.mkv"]["pos"], 600)


class Library(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        self.lib = os.path.join(root, "lib")
        for name, mb in ((ONE, 400), (ONE_UHD, 900), (TWO, 500)):
            os.makedirs(os.path.join(self.lib, name))
            with open(os.path.join(self.lib, name, name + ".mkv"), "wb") as f:
                f.truncate(mb * 1_000_000)                 # sparse: takes no space
        cfg = dict(config.DEFAULTS)
        cfg.update(library=self.lib, data_dir=os.path.join(root, "data"), cache_dir=os.path.join(root, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=0,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0,
                   ipc_socket=os.path.join(root, "none.sock"))
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        self.cat = catalog.Catalog(cfg)
        self.cat.rescan()
        self.one = next(t for t in self.cat.titles.values() if t["title"] == "Film One")
        self.data = cfg["data_dir"]

    def p(self, name):
        return os.path.join(self.lib, name, name + ".mkv")

    def test_a_sitting_is_logged_by_the_films_name_not_its_path(self):
        self.cat.player.on_played({"at": 1_800_000_000, "path": self.p(ONE), "secs": 3726, "from": 0, "to": 3726, "dur": 9000,
                                   "scene": False, "audio": None})
        (line,) = playlog.read(self.data)
        self.assertEqual(line, {"at": 1_800_000_000, "secs": 3726, "to": 3726, "dur": 9000, "file": ONE + ".mkv",
                                "id": self.one["id"], "title": "Film One", "kind": "film"})
        with open(playlog.path(self.data)) as f:
            self.assertNotIn(self.lib, f.read())

    def test_a_damaged_line_is_skipped(self):
        with open(playlog.path(self.data), "w") as f:
            f.write('{"at": 5, "secs": 60, "title": "A"}\nnot json\n[1, 2]\n{"at": "x", "secs": 1}\n{"at": 9, "secs": 30, "title": "B"}\n')
        self.assertEqual([r["title"] for r in playlog.read(self.data)], ["A", "B"])

    def test_the_disk_what_is_largest_and_what_the_copies_below_the_best_one_cost(self):
        lib = insights.build(self.cat)["library"]
        self.assertEqual((lib["files"], lib["bytes"]), (3, 1_800_000_000))
        self.assertEqual(lib["by_picture"], {"1080p and below": 400_000_000, "4K remux": 900_000_000, "4K encode": 500_000_000})
        self.assertEqual([(x["t"], x["bytes"], x["n"]) for x in lib["largest"]], [("Film One", 1_300_000_000, 2), ("Film Two", 500_000_000, 1)])
        self.assertEqual(self.one["releases"][0]["name"], ONE_UHD)                 # the remux is the copy that plays
        self.assertEqual((lib["spare"], lib["spare_bytes"], lib["spare_copies"]),
                         ([{"id": self.one["id"], "t": "Film One", "bytes": 400_000_000, "n": 1}], 400_000_000, 1))

    def test_watching_from_the_log_and_before_it_from_the_history(self):
        now = time.mktime((2026, 12, 28, 22, 0, 0, 0, 0, -1))
        day = lambda ago: playlog.day(now - ago * 86400)
        st = self.cat.store
        # before the log existed: only that each file was last touched on some day
        st.s["history"][self.p(ONE)] = {"pos": 0, "dur": 9000, "watched": True, "updated": int(now - 40 * 86400)}
        st.s["history"][self.p(TWO)] = {"pos": 0, "dur": 0, "watched": False, "updated": int(now - 39 * 86400)}       # opened, never played
        st.s["history"]["/gone/Old.Film.1999.mkv"] = {"pos": 500, "dur": 6000, "watched": False, "updated": int(now - 400 * 86400)}  # over a year ago
        for ago, secs, extra in ((9, 3600, {}), (9, 1800, {}), (3, 7000, {}), (3, 150, {"scene": True}), (0, 60, {"id": "000000000000", "title": "Gone Since"})):
            playlog.append(self.data, {"at": int(now - ago * 86400), "secs": secs, "id": self.one["id"], "title": "Film One", "kind": "film", **extra})
        st.s["history"][self.p(TWO)] = {"pos": 900, "dur": 7000, "watched": False, "updated": int(now - 3 * 86400)}   # after the log began: the log speaks
        w = insights.build(self.cat, now)["watching"]
        self.assertEqual(w["log_since"], int(now - 9 * 86400))
        self.assertEqual((w["secs"], w["sittings"], w["scenes"]), (3600 + 1800 + 7000 + 60, 4, 1))
        self.assertEqual(w["days"], {day(40): {"secs": 0, "n": 1, "titles": ["Film One"]},
                                     day(9): {"secs": 5400, "n": 1, "titles": ["Film One"]},
                                     day(3): {"secs": 7000, "n": 1, "titles": ["Film One"]},
                                     day(0): {"secs": 60, "n": 1, "titles": ["Gone Since"]}})
        wd, hr = time.localtime(now - 9 * 86400)[6], time.localtime(now - 9 * 86400)[3]
        self.assertEqual(w["hours"][wd][hr], 5400)
        self.assertEqual(sum(map(sum, w["hours"])), w["secs"])
        self.assertEqual([(x["t"], x["secs"], x["n"], x["id"]) for x in w["top"]],
                         [("Film One", 12400, 3, self.one["id"]), ("Gone Since", 60, 1, None)])
        json.dumps(insights.build(self.cat, now))                       # and all of it can be sent to the page


if __name__ == "__main__":
    unittest.main()
