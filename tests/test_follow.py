"""Watched, and where you stopped, stay with the film when the copy it was watched in is replaced by another."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config  # noqa: E402

ONE, ONE_UHD = "Film.One.2001.1080p.BluRay.x264-AAA", "Film.One.2001.2160p.UHD.BluRay.REMUX-CCC"


class Follow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.lib = os.path.join(self.root, "lib")
        self.cfg = dict(config.DEFAULTS)
        self.cfg.update(library=self.lib, data_dir=os.path.join(self.root, "data"), cache_dir=os.path.join(self.root, "cache"),
                        extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                        shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=0,
                        prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0,
                        ipc_socket=os.path.join(self.root, "none.sock"))
        os.makedirs(self.cfg["data_dir"])
        os.makedirs(self.cfg["cache_dir"])
        self.put(ONE)
        self.cat = catalog.Catalog(self.cfg)
        self.cat.rescan()

    def put(self, name, folder=None):
        """A copy on the mount: <folder or name>/<name>.mkv. Its path."""
        d = os.path.join(self.lib, folder or name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".mkv"), "wb") as f:
            f.truncate(400_000_000)                        # sparse: takes no space
        return os.path.join(d, name + ".mkv")

    def gone(self, name, folder=None):
        shutil.rmtree(os.path.join(self.lib, folder or name)) if not folder else os.remove(os.path.join(self.lib, folder, name + ".mkv"))

    def title(self, name):
        return next(t for t in self.cat.titles.values() if t["title"] == name)

    def card(self, name):
        return self.cat.summary(self.title(name), None)

    def path(self, name):
        return os.path.join(self.lib, name, name + ".mkv")

    def knows_length(self, name, dur):
        """As if the tracks of this copy had been read: its running time is known."""
        p = self.path(name)
        st = os.stat(p)
        self.cat.prober.db[p] = {"ok": True, "dur": dur, "audio": [], "subs": [], "video": None, "size": st.st_size, "mtime": int(st.st_mtime)}

    # ------------------------------------------------------------ films
    def test_a_watched_film_stays_watched_when_its_copy_is_replaced(self):
        self.cat.store.set_watched([self.path(ONE)], True)
        self.cat.assemble()
        self.assertTrue(self.card("Film One")["w"])
        self.gone(ONE)
        self.put(ONE_UHD)
        self.cat.rescan()
        self.assertTrue(self.card("Film One")["w"])
        h = self.cat.detail(self.title("Film One")["id"])["releases"][0]["hist"]
        self.assertEqual((h["watched"], h["carried"]), (True, True))
        self.assertNotIn(self.lib, str(self.cat.detail(self.title("Film One")["id"])))       # no path of the gone copy reaches the page

    def test_a_half_watched_film_keeps_its_place(self):
        self.cat.store.record(self.path(ONE), 3000, 7000)
        self.cat.assemble()
        self.gone(ONE)
        self.put(ONE_UHD)
        self.cat.rescan()
        t = self.title("Film One")
        r, pos = self.cat.playback.resume_point(t["id"], t["releases"])
        self.assertEqual((r["name"], pos), (ONE_UHD, 3000))
        self.assertEqual(self.card("Film One")["pr"], round(3000 / 7000, 3))                 # and it is still in Continue Watching
        self.assertEqual(self.cat.detail(t["id"])["resume"]["pos"], 3000)

    def test_in_another_cut_the_place_goes_by_running_time_and_in_the_same_cut_it_is_kept(self):
        self.cat.store.record(self.path(ONE), 3000, 7000)
        self.cat.assemble()
        self.gone(ONE)
        self.put(ONE_UHD)
        for dur, want in ((7020, 3000), (7700, 3300.0)):
            with self.subTest(dur):
                self.knows_length(ONE_UHD, dur)
                self.cat.rescan()
                t = self.title("Film One")
                self.assertEqual(self.cat.playback.resume_point(t["id"], t["releases"])[1], want)

    def test_the_gone_copys_thumbnails_place_it_exactly_when_they_are_still_there(self):
        self.cat.store.record(self.path(ONE), 3000, 7000)
        self.cat.assemble()
        old = self.path(ONE)
        self.gone(ONE)
        self.put(ONE_UHD)
        self.cat.rescan()
        t = self.title("Film One")
        with mock.patch.object(self.cat.playback, "map_time", return_value=3111.0) as by_pictures:
            self.assertEqual(self.cat.playback.resume_point(t["id"], t["releases"])[1], 3111.0)
        self.assertEqual(by_pictures.call_args[0][:2], ({"path": old}, 3000))

    def test_what_you_do_with_the_new_copy_counts_from_then_on(self):
        self.cat.store.set_watched([self.path(ONE)], True)
        self.cat.assemble()
        self.gone(ONE)
        new = self.put(ONE_UHD)
        self.cat.rescan()
        time.sleep(1.1)                                    # history is timed to the second
        self.cat.store.set_watched([new], False)           # "Mark unwatched" on the page
        self.cat.assemble()
        self.assertFalse(self.card("Film One").get("w"))
        self.assertNotIn("carried", self.title("Film One")["releases"][0]["hist"])
        self.cat.store.record(new, 1200, 7000)
        self.cat.assemble()
        t = self.title("Film One")
        self.assertEqual(self.cat.playback.resume_point(t["id"], t["releases"])[1], 1200)

    def test_the_copy_watched_last_is_gone_and_another_with_older_history_is_left(self):
        other = self.put(ONE_UHD)
        self.cat.rescan()
        self.cat.store.record(other, 900, 7000)            # started in this one
        time.sleep(1.1)
        self.cat.store.set_watched([self.path(ONE)], True)  # then watched it to the end in the other
        self.cat.assemble()
        self.gone(ONE)
        self.cat.rescan()
        self.assertTrue(self.card("Film One")["w"])
        t = self.title("Film One")
        self.assertEqual(self.cat.playback.resume_point(t["id"], t["releases"]), (None, None))   # nothing to resume: it was watched

    def test_a_copy_that_comes_back_speaks_for_itself_again(self):
        self.cat.store.record(self.path(ONE), 3000, 7000)
        self.cat.assemble()
        self.put(ONE_UHD)
        os.rename(os.path.join(self.lib, ONE), os.path.join(self.root, "away"))      # the mount drops it for a while
        self.cat.rescan()
        self.assertTrue(self.title("Film One")["releases"][0]["hist"]["carried"])
        os.rename(os.path.join(self.root, "away"), os.path.join(self.lib, ONE))
        self.cat.rescan()
        t = self.title("Film One")
        r, pos = self.cat.playback.resume_point(t["id"], t["releases"])
        self.assertEqual((r["name"], pos), (ONE, 3000))
        self.assertFalse(any(x.get("hist", {}).get("carried") for x in t["releases"]))

    def test_a_new_copy_with_another_name_is_known_by_its_tmdb_id(self):
        about = {"tmdb_id": 11, "kind": "movie", "title": "Film One", "year": 2001}
        self.cat.meta["movie|film one|2001"] = dict(about)
        self.cat.store.set_watched([self.path(ONE)], True)
        self.cat.assemble()
        self.gone(ONE)
        self.put("Film.One.Restored.2001.2160p.REMUX-DDD")                           # the scan takes this for another title
        self.cat.meta["movie|film one restored|2001"] = dict(about)                 # until TMDB says which film it is
        self.cat.rescan()
        (t,) = [t for t in self.cat.titles.values() if t["kind"] == "film"]
        self.assertEqual(t["title"], "Film One Restored")
        self.assertTrue(self.cat.summary(t, None)["w"])

    def test_it_is_kept_in_the_saved_state(self):
        self.cat.store.set_watched([self.path(ONE)], True)
        self.cat.assemble()
        self.gone(ONE)
        self.put(ONE_UHD)
        again = catalog.Catalog(self.cfg)                  # Foyer restarts
        again.rescan()
        self.assertTrue(again.summary(next(iter(again.titles.values())), None)["w"])

    def test_nothing_is_saved_when_nothing_changed(self):
        self.cat.store.set_watched([self.path(ONE)], True)
        self.cat.assemble()
        with mock.patch.object(self.cat.store, "save") as save:
            self.cat.assemble()
            self.cat.assemble()
        save.assert_not_called()

    # ------------------------------------------------------------ series
    def test_an_episode_stays_watched_and_the_next_one_is_still_up_next(self):
        for e in (1, 2, 3):
            self.put(f"Some.Show.S01E0{e}.1080p.WEB-DL-AAA", "Some.Show.S01.1080p.WEB-DL-AAA")
        self.cat.rescan()
        ep = lambda e: os.path.join(self.lib, "Some.Show.S01.1080p.WEB-DL-AAA", f"Some.Show.S01E0{e}.1080p.WEB-DL-AAA.mkv")
        self.cat.store.set_watched([ep(1)], True)
        time.sleep(1.1)
        self.cat.store.set_watched([ep(2)], True)
        self.cat.assemble()
        shutil.rmtree(os.path.join(self.lib, "Some.Show.S01.1080p.WEB-DL-AAA"))
        for e in (1, 2, 3):
            self.put(f"Some.Show.S01E0{e}.2160p.WEB-DL-BBB", "Some.Show.S01.2160p.WEB-DL-BBB")
        self.cat.rescan()
        s = self.card("Some Show")
        self.assertEqual((s["nw"], s["ne"], s["nx"]["e"]), (2, 3, 3))


if __name__ == "__main__":
    unittest.main()
