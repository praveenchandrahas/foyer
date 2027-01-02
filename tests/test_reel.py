"""A reel: scenes (each with a start and an end) and clips, played one after another, leaving no trace in the watch history."""
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, player, store  # noqa: E402
from foyer_lib.playback import CantPlay  # noqa: E402

FILM, THREE, DEMO = "Film.One.2001.1080p.BluRay.x264-AAA", "Film.Two.2002.3D.HSBS.1080p-BBB", "Dolby.Leaf.Demo"


class Reel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        self.lib = os.path.join(root, "lib")
        for folder, name, mb in ((FILM, FILM, 400), (THREE, THREE, 400), ("Demos", DEMO, 40)):
            os.makedirs(os.path.join(self.lib, folder), exist_ok=True)
            with open(os.path.join(self.lib, folder, name + ".mkv"), "wb") as f:
                f.truncate(mb * 1_000_000)                 # sparse: takes no space
        cfg = dict(config.DEFAULTS)
        cfg.update(library=self.lib, data_dir=os.path.join(root, "data"), cache_dir=os.path.join(root, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=8686,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, reel_scene=180.0, buffer=5.0,
                   ipc_socket=os.path.join(root, "none.sock"))
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        self.cat = cat = catalog.Catalog(cfg)
        cat.rescan()
        self.film, self.three, self.demo = (next(t for t in cat.titles.values() if t["kind"] == k and (n is None or t["title"] == n))
                                            for k, n in (("film", "Film One"), ("film", "Film Two"), ("demo", None)))
        self.path = {t["id"]: t["releases"][0]["path"] for t in (self.film, self.three, self.demo)}
        self.launched = []
        cat.player.launch = lambda args, path, info, reel=(): self.launched.append((args, path, info, list(reel))) or ["mpv"] + args
        self.unreadable = set()
        cat.playback.mount_state = lambda p, timeout=0: "bad" if p in self.unreadable else "ok"

    def scene(self, t, name, pos, end=None):
        sid = self.cat.store.add_scene(t["id"], name, pos, t["releases"][0]["id"], end=end)
        self.cat.assemble()
        return sid

    # ------------------------------------------------------------ a scene's end
    def test_a_scene_can_have_an_end_and_lose_it_again(self):
        st, tid = self.cat.store, self.film["id"]
        sid = self.scene(self.film, "The chase", 1830, end=1990)
        get = lambda: next(x for x in self.cat.scene_list() if x["sid"] == sid)
        self.assertEqual(get()["end"], 1990)
        st.edit_scene(tid, sid, name="The long chase")                # an edit that doesn't mention the end keeps it
        self.assertEqual((get()["name"], get()["end"]), ("The long chase", 1990))
        st.edit_scene(tid, sid, pos=2000)                             # the start moved past it: an end before the start means nothing
        self.assertNotIn("end", get())
        st.edit_scene(tid, sid, end=2100.4)
        self.assertEqual(get()["end"], 2100.4)
        st.edit_scene(tid, sid, end=None)
        self.assertNotIn("end", get())
        back = self.scene(self.film, "Backwards", 500, end=400)
        self.assertNotIn("end", next(x for x in self.cat.scene_list() if x["sid"] == back))

    # ------------------------------------------------------------ what is in it
    def test_scenes_and_clips_go_in_but_not_a_whole_film(self):
        cat = self.cat
        a, b = self.scene(self.film, "The chase", 1830, end=1990), self.scene(self.film, "The storm", 5405.5)
        self.assertTrue(cat.reel_set(self.film["id"], b))
        self.assertTrue(cat.reel_set(self.demo["id"]))
        self.assertTrue(cat.reel_set(self.film["id"], a))
        self.assertTrue(cat.reel_set(self.film["id"], a, True))       # already in: once is enough
        for bad in ((self.film["id"], None), (self.film["id"], "nosuchscene")):
            with self.assertRaises(ValueError):
                cat.reel_set(*bad)
        with self.assertRaises(KeyError):
            cat.reel_set("000000000000")
        key = lambda: [(i["t"], i.get("s")) for i in cat.reel_list()]
        self.assertEqual(key(), [(self.film["id"], b), (self.demo["id"], None), (self.film["id"], a)])
        cat.store.reel_move(self.film["id"], a, -5)                   # as far as it goes
        self.assertEqual(key()[0], (self.film["id"], a))
        cat.store.reel_move(self.film["id"], a, 1)
        self.assertEqual(key(), [(self.film["id"], b), (self.film["id"], a), (self.demo["id"], None)])
        self.assertFalse(cat.reel_set(self.demo["id"]))               # the same button takes it out again
        cat.store.edit_scene(self.film["id"], b, delete=True)         # a deleted scene leaves the reel with it
        self.assertEqual(key(), [(self.film["id"], a)])
        cat.assemble()
        self.assertEqual(catalog.json.loads(catalog.gzip.decompress(cat.index_gz))["reel"], [{"t": self.film["id"], "s": a}])
        cat.store.reel_clear()
        self.assertEqual(key(), [])

    def test_what_has_left_the_library_is_not_in_the_reel_any_more(self):
        self.cat.reel_set(self.demo["id"])
        self.cat.reel_set(self.film["id"], self.scene(self.film, "The chase", 1830))
        os.remove(self.path[self.demo["id"]])
        self.cat.rescan()
        self.assertEqual([i["t"] for i in self.cat.reel_list()], [self.film["id"]])

    # ------------------------------------------------------------ playing it
    def test_it_plays_each_scene_from_its_start_to_its_end_and_each_clip_whole(self):
        cat, film, demo = self.cat, self.path[self.film["id"]], self.path[self.demo["id"]]
        cat.reel_set(self.film["id"], self.scene(self.film, "The chase", 1830, end=1990))
        cat.reel_set(self.demo["id"])
        cat.reel_set(self.film["id"], self.scene(self.film, "The storm", 5405.5))       # no end: three minutes of it
        out = cat.playback.reel("job")
        args, first, info, files = self.launched[0]
        self.assertEqual(args, ["--force-window=yes", "--{", "--start=1830", "--end=1990", film, "--}", "--{", demo, "--}",
                                "--{", "--start=5405", "--end=5585", film, "--}"])
        self.assertEqual((first, files, info["reel"], info["sample"]), (film, [film, demo], True, True))
        self.assertEqual((out["n"], out["left_out"], out["note"]), (3, 0, "3 in the reel"))
        self.assertEqual(cat.playback.progress("job")["note"], "3 in the reel")

    def test_what_cannot_play_is_left_out_and_said(self):
        cat = self.cat
        cat.reel_set(self.film["id"], self.scene(self.film, "The chase", 1830))
        cat.reel_set(self.three["id"], self.scene(self.three, "In depth", 600))          # set on a 3D copy
        cat.reel_set(self.demo["id"])
        self.unreadable = {self.path[self.demo["id"]]}
        out = cat.playback.reel()
        self.assertEqual((out["n"], out["left_out"]), (1, 2))
        self.assertIn("2 left out", out["note"])
        self.assertEqual(self.launched[0][3], [self.path[self.film["id"]]])
        cat.dav = types.SimpleNamespace(available=lambda p: True)                         # the mount can't read it, WebDAV can
        cat.playback.reel()
        self.assertEqual(self.launched[1][0][-2], f"http://127.0.0.1:8686/dav/{self.demo['releases'][0]['id']}/{DEMO}.mkv")

    def test_an_empty_reel_and_one_with_nothing_readable_say_so(self):
        with self.assertRaisesRegex(CantPlay, "empty"):
            self.cat.playback.reel()
        self.cat.reel_set(self.demo["id"])
        self.unreadable = set(self.path.values())
        with self.assertRaisesRegex(CantPlay, "Nothing in the reel can be played"):
            self.cat.playback.reel("job")
        self.assertEqual(self.cat.playback.progress("job")["state"], "failed")
        self.assertEqual(self.launched, [])

    def test_a_change_of_sound_format_on_the_way_is_said(self):
        cat, r = self.cat, self.film["releases"][0]
        a, b = self.scene(self.film, "A", 100, end=200), self.scene(self.film, "B", 300, end=400)
        cat.reel_set(self.film["id"], a)
        cat.reel_set(self.demo["id"])
        cat.reel_set(self.film["id"], b)
        cat.titles[self.film["id"]]["releases"][0]["tracks"] = [{"aid": 1, "desc": "DTS-HD MA 5.1", "default": True}]
        cat.titles[self.demo["id"]]["releases"][0]["tracks"] = [{"aid": 1, "desc": "Atmos (TrueHD) 7.1", "default": True}]
        self.assertIn("the sound format changes 2 times on the way", cat.playback.reel()["note"])
        del cat.titles[self.demo["id"]]["releases"][0]["tracks"]                          # not read: nothing is claimed about it
        self.assertNotIn("sound format", cat.playback.reel()["note"])


class Watching(unittest.TestCase):
    """The player's side: a reel's files are no film being watched, and become films again when it is over."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.st = store.Store({"data_dir": tmp.name, "library": "/lib", "shelf_history": ""})
        pl = self.pl = player.Player.__new__(player.Player)
        pl.cfg, pl.store, pl.log = {"player": "mpv", "buffer": 0}, self.st, os.path.join(tmp.name, "player.log")
        pl.lock, pl.reel, pl.cur, pl.trouble, pl.expect, pl.failed, pl.proc = threading.Lock(), [], None, None, None, None, None
        pl.running, pl.on_played, pl.on_saved = (lambda: False), None, None
        for p in (mock.patch.object(player, "session_env", return_value={}), mock.patch.object(player, "own_unit", return_value=[]),
                  mock.patch.object(player.subprocess, "Popen", return_value=mock.Mock(poll=lambda: None)),
                  mock.patch.object(player.threading, "Thread")):
            p.start()
            self.addCleanup(p.stop)

    def test_none_of_its_files_counts_as_watched_and_the_next_start_gives_them_back(self):
        pl, st = self.pl, self.st
        st.record("/lib/a.mkv", 4000, 9000)                           # half-watched before the reel
        pl.launch(["--{", "/lib/a.mkv", "--}", "--{", "/lib/b.mkv", "--}"], "/lib/a.mkv", {"sample": True, "reel": True}, reel=["/lib/a.mkv", "/lib/b.mkv"])
        self.assertTrue(st.sampling("/lib/a.mkv") and st.sampling("/lib/b.mkv"))
        pl.cur = {"path": "/lib/b.mkv", "pos": 700.0, "dur": 9000.0, "intro": False}
        pl._finish()                                                   # the reel moved on from b
        self.assertIsNone(st.history().get("/lib/b.mkv"))
        self.assertEqual(st.history()["/lib/a.mkv"]["pos"], 4000)
        pl.launch(["/lib/c.mkv"], "/lib/c.mkv", {"sample": False})     # a film is started: the reel is over
        self.assertEqual(pl.reel, [])
        self.assertFalse(st.sampling("/lib/a.mkv") or st.sampling("/lib/b.mkv"))

    def test_the_player_opens_full_screen_unless_told_not_to(self):
        self.assertEqual(self.pl.launch(["/lib/c.mkv"], "/lib/c.mkv", {})[1], "--fs")
        self.pl.cfg["fullscreen"] = False
        self.assertNotIn("--fs", self.pl.launch(["/lib/c.mkv"], "/lib/c.mkv", {}))

    def test_a_reel_file_ending_early_is_no_broken_film(self):
        pl = self.pl
        pl.proc, pl.log_from, pl._log_since = types.SimpleNamespace(wait=lambda s: 0), 0, lambda start: "Exiting... (End of file)"
        pl.expect = {"path": "/lib/a.mkv", "info": {"reel": True}, "at": time.time()}
        pl._check_end({"path": "/lib/a.mkv", "pos": 1990.0, "dur": 9000.0}, 1)
        self.assertIsNone(pl.trouble)
        pl.expect = {"path": "/lib/a.mkv", "info": {}, "at": time.time()}                 # the same end of a film is one
        pl._check_end({"path": "/lib/a.mkv", "pos": 1990.0, "dur": 9000.0}, 1)
        self.assertIsNotNone(pl.trouble)


if __name__ == "__main__":
    unittest.main()
