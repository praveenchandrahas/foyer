"""Going on where you stopped, the player outliving Foyer, the saved state's safety net, and what is shown as unreadable."""
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import names, offsite, player, rank, scan, store  # noqa: E402
from foyer_lib.catalog import Catalog  # noqa: E402
from foyer_lib.playback import CantPlay, Playback  # noqa: E402
from foyer_lib.player import Player  # noqa: E402


def rel(i, dur=9000, pos=None, updated=5, watched=False, **k):
    r = dict(id=i, path=f"/x/{i}.mkv", name=i, dur=dur, **k)
    if pos is not None:
        r["hist"] = {"pos": pos, "dur": dur, "watched": watched, "updated": updated}
    return r


class Resume(unittest.TestCase):
    def play(self, rels, dead=(), pins=None, intro="", **k):
        intros = {"i": {"id": "i", "kind": "intro", "releases": [{"path": "/intro.mkv"}]}}
        ran = []
        c = types.SimpleNamespace(cfg={"port": 1}, dav=None, titles={"t": {"id": "t", "kind": "film", "releases": rels}, **intros},
                                  store=types.SimpleNamespace(s={"settings": {"intro": intro}, "pins": pins or {}}),
                                  player=types.SimpleNamespace(launch=lambda args, path, info: ran.append(args) or ["mpv"] + args))
        p = Playback(c)
        p.mount_state = lambda p, timeout=0: "bad" if os.path.basename(p)[:-4] in dead else "ok"
        out = p.play("t", **k)
        start = next((int(a.split("=")[1]) for a in ran[0] if a.startswith("--start=")), None)
        self.assertEqual(out["intro"], "/intro.mkv" in ran[0])
        self.intro = out["intro"]
        return out["release"], start, "--3d" in ran[0]

    def test_the_copy_you_were_watching_goes_on_whatever_its_rank(self):
        self.assertEqual(self.play([rel("best"), rel("mine", pos=2548)]), ("mine", 2548, False))

    def test_the_last_one_watched_wins_and_a_finished_film_starts_again(self):
        self.assertEqual(self.play([rel("a", pos=500, updated=1), rel("b", pos=900, updated=2)])[:2], ("b", 900))
        self.assertEqual(self.play([rel("a", pos=500, updated=1), rel("b", pos=0, updated=2, watched=True)])[:2], ("a", None))

    def test_3d_goes_on_in_3d(self):
        rels = [rel("flat"), rel("three", pos=700, is3d=True)]
        self.assertEqual(self.play(rels), ("three", 700, True))
        self.assertEqual(self.play(rels, mode="3d"), ("three", 700, True))
        self.assertEqual(self.play(rels, mode="2d"), ("flat", None, False))
        self.assertEqual(self.play(rels, mode="3d", start="begin"), ("three", None, True))

    def test_a_dead_copy_hands_its_time_to_another(self):
        self.assertEqual(self.play([rel("a", pos=3000), rel("b", dur=9010)], dead=["a"])[:2], ("b", 3003))
        self.assertEqual(self.play([rel("a", pos=3000), rel("longer", dur=10800)], dead=["a"])[:2], ("longer", 3600))
        self.assertEqual(self.play([rel("flat"), rel("three", pos=700, is3d=True)], dead=["three"]), ("flat", 700, False))
        with self.assertRaises(ValueError):
            self.play([rel("a", pos=3000), rel("b")], dead=["a", "b"])

    def test_a_default_chosen_since_takes_over_at_the_same_moment(self):
        rels = [rel("new"), rel("old", pos=1000, updated=50)]
        self.assertEqual(self.play(rels, pins={"t": {"release": "new", "at": 60}})[:2], ("new", 1000))
        self.assertEqual(self.play(rels, pins={"t": {"release": "new", "at": 40}})[:2], ("old", 1000))

    def test_start_over_and_a_named_copy(self):
        rels = [rel("best"), rel("mine", pos=2548)]
        self.assertEqual(self.play(rels, start="begin")[:2], ("best", None))
        self.assertEqual(self.play(rels, release="best")[:2], ("best", None))
        self.assertEqual(self.play(rels, release="mine")[:2], ("mine", 2548))

    def test_a_scene_is_never_replaced_by_where_you_stopped(self):
        rels = [rel("a", pos=5000), rel("same", dur=9010), rel("longer", dur=10800)]
        self.assertEqual(self.play(rels, release="a", at=600)[:2], ("a", 600))
        self.assertEqual(self.play(rels, dead=["a"], release="a", at=600)[:2], ("same", 600))
        with self.assertRaises(ValueError):                    # only another cut is left, and nothing says where the scene is in it
            self.play(rels, dead=["a", "same"], release="a", at=600)

    def test_no_intro_when_resuming(self):
        c = [rel("best"), rel("mine", pos=2548)]
        for intro in ("random", "i"):
            self.assertEqual(self.play(c, intro=intro)[1], 2548)
            self.assertFalse(self.intro)
            self.play(c, intro=intro, start="begin")
            self.assertTrue(self.intro)
        self.play(c, start="begin")
        self.assertFalse(self.intro)


class Progress(unittest.TestCase):
    """What the page is told while something starts."""
    def setUp(self):
        r = rel("a")
        self.player = Player.__new__(Player)
        self.player.now, self.player.expect, self.player.failed, self.player.proc, self.player.linked = {"playing": False}, None, None, None, 0
        self.said = []

        def launch(args, path, info):
            self.said.append(self.p.progress("j"))
            self.player.expect, self.player.failed = {"path": path, "at": time.time()}, None
            self.player.proc = types.SimpleNamespace(poll=lambda: None)
            return ["mpv"] + args
        self.player.launch = launch
        cat = types.SimpleNamespace(cfg={"port": 1, "buffer": 5.0}, dav=None, player=self.player, titles={"t": {"id": "t", "kind": "film", "releases": [r]}},
                                    store=types.SimpleNamespace(s={"settings": {}, "pins": {}}))
        self.p, self.path = Playback(cat), r["path"]
        self.state = "ok"

        def mount(path, timeout=0):
            self.said.append(self.p.progress("j"))
            return self.state
        self.p.mount_state = mount

    def test_each_stage_is_told_as_it_happens(self):
        self.p.play("t", release="a", at=600, job="j")
        self.assertIn("can be read", self.said[0]["say"])
        self.assertIn("Starting the player", self.said[1]["say"])
        parts = [x["part"] for x in self.said]
        for now, state, say in (({"playing": False}, "starting", "Starting the player"),
                                ({"playing": True, "path": self.path, "pos": None}, "loading", "10:00"),
                                ({"playing": True, "path": self.path, "pos": 600, "buffering": True, "buffered": 2.2}, "buffering", "Buffering: 2 of 5 s"),
                                ({"playing": True, "path": self.path, "pos": 600}, "playing", "Playing from 10:00")):
            self.player.now, self.player.linked = now, time.time() + 1
            got = self.p.progress("j")
            self.assertEqual(got["state"], state)
            self.assertIn(say, got["say"])
            parts.append(got["part"])
        self.assertEqual(parts, sorted(parts))                 # the bar never goes back
        self.player.now = {"playing": True, "path": "/i", "pos": 3, "kind": "intro"}
        self.assertEqual(self.p.progress("j")["state"], "intro")
        self.assertEqual(self.p.progress("older")["state"], "other")

    def test_the_film_before_does_not_count_as_playing(self):
        self.player.now, self.player.linked = {"playing": True, "path": self.path, "pos": 50}, time.time() - 60
        self.p.play("t", job="j")
        self.assertEqual(self.p.progress("j")["state"], "starting")

    def test_failures_are_told(self):
        self.state = "bad"
        with self.assertRaises(CantPlay):
            self.p.play("t", job="j")
        self.assertEqual(self.p.progress("j")["state"], "failed")
        self.assertIn("can't be read", self.p.progress("j")["say"])
        self.state = "ok"
        self.p.play("t", job="k")
        self.player.failed = {"at": time.time() + 1, "msg": "no such codec"}
        self.assertEqual((self.p.progress("k")["state"], self.p.progress("k")["say"]), ("failed", "no such codec"))
        self.player.failed, self.player.proc = None, types.SimpleNamespace(poll=lambda: 1)
        self.player.expect["at"] -= 10
        self.assertIn("closed before", self.p.progress("k")["say"])

    def test_what_a_control_did(self):
        have = {"pause": True, "volume": 62.0, "chapter": 2, "chapters": 9, "current-tracks/audio": {"id": 2, "lang": "eng", "codec": "truehd"}}
        self.player._get = have.get
        for a, v, say in (("pause", None, "Paused"), ("volume", 5, "Volume 62%"), ("next-chapter", None, "Chapter 3 of 9"), ("seek", "-10", "Back 10 s"),
                          ("audio", None, "Audio: eng · truehd"), ("subs", None, "Subtitles: off"), ("seekto", 3725, "Jumped to 1:02:05")):
            self.assertEqual(self.player.say(a, v), say)


class OwnUnit(unittest.TestCase):
    def prefix(self, cgroup, rc=0):
        env = {"PATH": "/bin", "WAYLAND_DISPLAY": "w", "GEMINI_API_KEY": "secret", "INVOCATION_ID": "1", "NOTIFY_SOCKET": "x"}
        with mock.patch("builtins.open", mock.mock_open(read_data=cgroup)), \
             mock.patch.object(player.shutil, "which", return_value="/usr/bin/systemd-run"), \
             mock.patch.object(player.subprocess, "run", return_value=types.SimpleNamespace(returncode=rc)):
            return player.own_unit(env)

    def test_only_from_a_service_and_only_when_it_works(self):
        self.assertEqual(self.prefix("0::/user.slice/app.slice/konsole.scope\n"), [])
        self.assertEqual(self.prefix("0::/app.slice/foyer.service\n", rc=1), [])
        p = self.prefix("0::/app.slice/foyer.service\n")
        self.assertIn("--setenv=WAYLAND_DISPLAY", p)
        self.assertNotIn("secret", " ".join(p))
        self.assertFalse([a for a in p if "INVOCATION_ID" in a or "NOTIFY_SOCKET" in a])
        self.assertEqual(p[-1], "--")


class SavedState(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.path = os.path.join(self.d, "state.json")
        p = mock.patch("builtins.print")
        p.start()
        self.addCleanup(p.stop)

    def open(self):
        return store.Store({"data_dir": self.d, "shelf_history": "", "library": "/lib"})

    def aside(self):
        return [n for n in os.listdir(self.d) if ".damaged-" in n]

    def test_a_damaged_file_is_kept_and_the_last_copy_comes_back(self):
        self.open().add_scene("t", "Mine", 100, "r")
        self.open()                                             # a good start keeps today's copy
        with open(self.path, "w") as f:
            f.write('{"scenes": {"t"')
        s = self.open()
        self.assertEqual(s.s["scenes"]["t"][0]["name"], "Mine")
        self.assertIn("went back", s.notice)
        self.assertEqual(len(self.aside()), 1)
        self.assertIsNone(self.open().notice)

    def test_damaged_without_a_copy_is_still_never_overwritten(self):
        with open(self.path, "w") as f:
            f.write("broken")
        s = self.open()
        s.set_setting("intro", "x")
        with open(os.path.join(self.d, self.aside()[0])) as f:
            self.assertEqual(f.read(), "broken")
        self.assertIn("no copy", s.notice)

    def test_a_file_that_cannot_be_opened_stops_foyer(self):
        with mock.patch.object(store.Store, "_read", side_effect=PermissionError(13, "no")), self.assertRaises(PermissionError):
            self.open()

    def test_old_copies_are_dropped(self):
        os.makedirs(os.path.join(self.d, "backups"))
        for i in range(40):
            with open(os.path.join(self.d, "backups", f"state-2020-01-{i:02d}.json"), "w") as f:
                f.write("{}")
        self.open().set_setting("a", 1)
        self.open()
        self.assertEqual(len(os.listdir(os.path.join(self.d, "backups"))), store.KEEP_BACKUPS)


class Picking(unittest.TestCase):
    def best(self, *rels):
        t = {"id": "t", "kind": "film", "releases": [dict(is3d=False, chips=[], res=4, size=60e9, imax=False, name=r["file"], **r) if "imax" not in r
                                                     else dict(is3d=False, chips=[], res=4, size=30e9, name=r["file"], **r) for r in rels]}
        pr = {r["id"]: {"ok": True, "dur": r.pop("len"), "video": {"w": 3840, "h": 2160, "dv": r.pop("dv", False)}, "audio": [], "subs": []} for r in t["releases"]}
        rank.rank_title(t, pr, {}, {"prefer_imax": True, "prefer_original_audio": True}, runtime_min=150)
        return t["releases"][0]["id"]

    def test_imax_beats_dolby_vision_but_a_prologue_does_not_beat_the_film(self):
        film = {"id": "dv", "file": "f", "dv": True, "len": 9000}
        self.assertEqual(self.best(film, {"id": "imax", "file": "i", "imax": True, "len": 9000}), "imax")
        self.assertEqual(self.best(film, {"id": "short", "file": "p", "imax": True, "len": 400}), "dv")


class Library(unittest.TestCase):
    def build(self, top, files):
        recs = {f"/lib/{top}/{f}": {"path": f"/lib/{top}/{f}", "size": size, "mtime": 1, "top": top, "folder": top, "disc": False, "curated": set()}
                for f, size in files.items()}
        cfg = {"library": "/lib", "intros": [], "intro_tests": [], "intro_skip": []}
        return scan.build(cfg, recs=recs, rules={"movie": [], "tv": [], "concert": []})["items"]

    def test_numbers_go_from_a_numbered_pack_but_not_from_a_title(self):
        got = self.build("Pack (2008-2025)", {"01.Iron Man (2008) 1080p.mkv": 5e9, "12.Ant-Man (2015) 1080p.mkv": 5e9, "12.Ant-Man (2015) Extended 1080p.mkv": 5e9})
        self.assertEqual(sorted(i["title"] for i in got), ["Ant Man", "Iron Man"])
        got = self.build("Jungle (2014)", {"1. Hidden City.mkv": 1.5e9, "2. Death.mkv": 1.5e9})
        self.assertEqual(sorted(i["title"] for i in got), ["1 Hidden City", "2 Death"])          # parts, with no year of their own
        self.assertEqual(self.build("12.Angry.Men.1957.1080p", {"12.Angry.Men.1957.1080p.mkv": 5e9})[0]["title"], "12 Angry Men")
        got = self.build("Two", {"12.Angry.Men.1957.mkv": 5e9, "Heat.1995.mkv": 5e9})
        self.assertIn("12 Angry Men", [i["title"] for i in got])

    def test_episodes_written_in_words(self):
        for n, want in (("Cosmos.Possible.Worlds.Series.1.Part.8.The.Sacrifice.of.Cassini.1080p", ("Cosmos Possible Worlds", 1, 8)),
                        ("The Last of Us - Season 1 - Episode 5 Endure and Survive 2023 2160p", ("The Last of Us", 1, 5))):
            p = names.parse_name(n)
            self.assertEqual((p["title"], p["season"], p["episode"], p["kind"]), want + ("episode",))
        self.assertEqual(names.parse_name("Dune.Part.Two.2024.2160p")["kind"], "film")

    def test_a_film_with_a_group_in_front_is_a_film_and_its_extras_are_not(self):
        got = self.build("[Grp] Some Film (2023)", {"[Grp] Some Film (2023) [UHD Remux].mkv": 148e9, "Raising a Hero.mkv": 1.1e9})
        self.assertEqual([(i["kind"], i["title"], i["year"]) for i in got], [("film", "Some Film", 2023)])
        self.assertEqual(self.build("d", {"[Dolby] Leaf {4K}.mkv": 1e9})[0]["kind"], "demo")

    def test_a_film_known_only_from_a_clip_gets_its_full_details(self):
        import threading
        def jobs(meta):
            c = Catalog.__new__(Catalog)
            c.tmdb, c.store = types.SimpleNamespace(ok=lambda: True), types.SimpleNamespace(s={"match": {}})
            c.titles = {"t": {"id": "t", "kind": "film", "key": "iron man", "year": 2008}}
            c.meta, c.meta_cv, c.meta_status = {"movie|iron man|2008": meta}, threading.Condition(), {}
            c._queue_meta()
            return c.meta_queue
        self.assertEqual(jobs({"tmdb_id": 1726, "lite": True}), [("title", "t")])
        self.assertEqual(jobs({"tmdb_id": 1726}), [])

    def test_unreadable_means_tried_everywhere_and_refused(self):
        def dead(*found, kind="film"):
            rels = [{"path": f"/x{i}/f.mkv", "i": i} for i in range(len(found))]
            c = Catalog.__new__(Catalog)
            c.prober = types.SimpleNamespace(get=lambda r: found[r["i"]])
            return c.unreadable_title({"kind": kind, "releases": rels})
        bad = {"ok": False, "err": "Input/output error"}
        self.assertTrue(dead(bad, bad))
        for other in ({"ok": True}, None, {"ok": False, "err": "timed out"}, dict(bad, elsewhere=True)):
            self.assertFalse(dead(bad, other))


class Scenes(unittest.TestCase):
    """Playing a scene leaves your place in the film alone, in Foyer's history and in mpv-shelf's."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.shelf = os.path.join(tmp.name, "shelf.json")
        self.st = store.Store({"data_dir": tmp.name, "library": "/lib", "shelf_history": self.shelf})

    def shelf_says(self, pos, ago=0):
        with open(self.shelf, "w") as f:
            json.dump({"a.mkv": {"pos": pos, "dur": 9000, "updated": int(time.time()) - ago, "watched": False}}, f)
        self.st._shelf_mtime = None

    def pos(self):
        return (self.st.history().get("/lib/a.mkv") or {}).get("pos")

    def test_the_place_survives_scenes(self):
        self.shelf_says(4434, ago=500)                       # known to the shelf only
        for scene in (2720, 8900):
            self.st.begin_sample("/lib/a.mkv")
            self.shelf_says(scene)
            self.assertEqual(self.pos(), 4434)
            self.st.end_sample("/lib/a.mkv")
            self.assertEqual(self.pos(), 4434)
        self.st.s["samples"]["/lib/a.mkv"]["until"] = int(time.time()) - 1
        self.shelf_says(5000)                                  # watched from mpv's own shelf later: that counts
        self.assertEqual(self.pos(), 5000)

    def test_a_film_only_sampled_is_not_in_progress(self):
        self.st.begin_sample("/lib/a.mkv")
        self.shelf_says(2720)
        self.st.end_sample("/lib/a.mkv")
        self.assertIsNone(self.pos())

    def test_a_scene_watched_on_becomes_the_film(self):
        self.st.begin_sample("/lib/a.mkv")
        self.assertTrue(self.st.sampling("/lib/a.mkv"))
        self.st.end_sample("/lib/a.mkv", keep=True)
        self.assertFalse(self.st.sampling("/lib/a.mkv"))
        self.st.record("/lib/a.mkv", 3400, 9000)
        self.assertEqual(self.pos(), 3400)


class BrokeOff(unittest.TestCase):
    """A film that stops arriving midway, and going on from somewhere else."""
    def setUp(self):
        self.rels = [rel("a"), rel("longer", dur=10800), rel("same", dur=9010), rel("three", is3d=True)]
        t = {"id": "t", "kind": "film", "releases": self.rels}
        self.launched, self.ok = [], {"/x/a.mkv", "/x/longer.mkv", "/x/same.mkv"}
        pl = self.player = Player.__new__(Player)
        pl.trouble, pl.expect, pl.failed, pl.command = None, None, None, lambda c, timeout=0: self.sent.append(c)
        self.sent = []
        pl.launch = lambda args, path, info: self.launched.append((args, path, info)) or ["mpv"] + args
        dav = types.SimpleNamespace(available=lambda p: p in self.dav)
        self.dav = set()
        cat = types.SimpleNamespace(cfg={"port": 1}, dav=dav, player=pl, titles={"t": t}, by_path={r["path"]: {"id": "t", "release": r["id"]} for r in self.rels},
                                    release=lambda i: next(((t, r) for r in self.rels if r["id"] == i), (None, None)), store=mock.Mock(s={"settings": {}, "pins": {}}))
        cat.store.sampling.return_value = False
        self.p = Playback(cat)
        self.p.mount_state = lambda path, timeout=0: "ok" if path in self.ok else "slow"

    def breaks(self, i="a", pos=3005):
        self.player.trouble = {"at": time.time(), "how": "ended", "path": f"/x/{i}.mkv", "pos": pos, "aid": 2, "msg": ""}

    def went(self):
        args, path, _ = self.launched[-1]
        return path, next(int(a[8:]) for a in args if a.startswith("--start=")), args[-1].startswith("http")

    def test_webdav_then_the_same_cut_then_the_rest(self):
        self.dav = {"/x/a.mkv"}
        self.breaks()
        self.p.go_on()
        self.assertEqual(self.went(), ("/x/a.mkv", 3000, True))
        self.assertIn("--aid=2", self.launched[-1][0])
        self.breaks()                                          # that broke off too
        self.p.go_on()
        self.assertEqual(self.went(), ("/x/same.mkv", 3003, False))
        self.breaks("same")
        self.p.go_on()
        self.assertEqual(self.went()[0], "/x/longer.mkv")
        self.breaks("longer")
        with self.assertRaises(CantPlay):
            self.p.go_on()

    def test_the_same_copy_again(self):
        self.breaks()
        self.p.go_on(same=True)
        self.assertEqual(self.went(), ("/x/a.mkv", 3000, False))

    def test_an_old_card_does_nothing(self):
        self.breaks()
        with self.assertRaises(CantPlay):
            self.p.go_on(at=5)
        self.assertEqual(self.launched, [])

    def test_a_stall_is_noticed_and_forgotten(self):
        pl = self.player
        pl.cur = {"path": "/x/a.mkv", "intro": False}
        now = {"buffering": True, "buffered": 0}
        with mock.patch.object(player.time, "time") as clock:
            clock.return_value = 1000.0
            pl._watch_stall("/x/a.mkv", 60.0, now)
            clock.return_value = 1015.0
            pl._watch_stall("/x/a.mkv", 60.0, now)
            self.assertIsNone(pl.trouble)
            clock.return_value = 1021.0
            pl._watch_stall("/x/a.mkv", 60.0, now)
            self.assertIn("stopped arriving", pl.trouble["msg"])
            self.assertTrue(any(c[0] == "keybind" for c in self.sent))
            pl._watch_stall("/x/a.mkv", 61.0, {"buffering": False})
            self.assertIsNone(pl.trouble)
            for t in range(1100, 1150, 5):                    # slow, but coming
                clock.return_value = float(t)
                pl._watch_stall("/x/a.mkv", 61.0, {"buffering": True, "buffered": (t - 1100) / 10})
            self.assertIsNone(pl.trouble)

    def test_a_film_already_playing_is_named_once_the_catalogue_knows_it(self):
        pl, known, asked = self.player, {}, []
        pl.lookup = lambda path: asked.append(path) or known.get(path)
        pl.cur = {"path": "/x/a.mkv", "info": {}, "intro": False, "asked": 1000.0}
        with mock.patch.object(player.time, "time") as clock:
            clock.return_value = 1002.0
            self.assertEqual(pl._named("/x/a.mkv"), {})
            self.assertEqual(asked, [])                       # not every second
            clock.return_value = 1006.0
            self.assertEqual(pl._named("/x/a.mkv"), {})       # the catalogue still isn't read
            known["/x/a.mkv"] = {"id": "t", "title": "A", "kind": "film"}
            clock.return_value = 1008.0
            self.assertEqual(pl._named("/x/a.mkv"), {})
            clock.return_value = 1011.5
            self.assertEqual(pl._named("/x/a.mkv")["title"], "A")
            clock.return_value = 1100.0
            pl._named("/x/a.mkv")
        self.assertEqual(len(asked), 2)                       # and once it is named, nobody asks again

    def test_how_the_player_ended(self):
        pl = self.player
        pl.proc, pl.log_from, pl.expect = types.SimpleNamespace(wait=lambda s: 0), 0, {"path": "/x/a.mkv"}
        for end, pos, bad in (("Exiting... (Quit)", 3000, False), ("Exiting... (End of file)", 3000, True), ("Exiting... (End of file)", 8900, False), ("", 3000, False)):
            pl.trouble, pl._log_since = None, lambda start, end=end: end
            pl._check_end({"path": "/x/a.mkv", "pos": pos, "dur": 9000}, 1)
            self.assertEqual(bool(pl.trouble), bad, (end, pos))


class Offsite(unittest.TestCase):
    def test_copies_when_changed_and_tells_when_it_fails_for_days(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "state.json"), "w") as f:
                f.write("{}")
            st = types.SimpleNamespace(notice=None)
            o = offsite.Offsite({"backup_to": "r:x", "data_dir": d, "scenebook": os.path.join(d, "book.json")}, st)
            ini = os.path.join(d, "foyer.ini")
            with open(ini, "w") as f:
                f.write("[foyer]")
            with open(os.path.join(d, "book.json"), "w") as f:
                f.write("{}")
            with mock.patch.object(offsite.config, "CONFIG", ini), mock.patch.object(offsite.shutil, "which", return_value="/bin/rclone"), mock.patch.object(offsite.subprocess, "run") as run:
                run.return_value = types.SimpleNamespace(returncode=0, stderr="")
                self.assertTrue(o.run() and o.run())
                self.assertEqual([c[0][0][1] for c in run.call_args_list], ["copy", "copyto", "copyto"])       # never sync, which deletes
                self.assertEqual([c[0][0][3] for c in run.call_args_list[1:]], ["r:x/foyer.ini", "r:x/scenebook.json"])
                os.utime(os.path.join(d, "state.json"), (1, 1))
                run.return_value = types.SimpleNamespace(returncode=1, stderr="no network")
                self.assertFalse(o.run())
                self.assertIsNone(st.notice)
                o.ok_at -= 4 * 86400
                o.run()
                self.assertIn("no network", st.notice)


if __name__ == "__main__":
    unittest.main()
