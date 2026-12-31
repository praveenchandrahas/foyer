"""The guest tour: Ask the library's best answers, one stop per question and never the same film twice, each cut around
its moment, played in one run of the player with a card per stop and a caption just before the moment."""
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, player, store, tour  # noqa: E402
from foyer_lib.playback import CantPlay  # noqa: E402

CH = ["FL", "FR", "TFL", "TFR", "FC", "LFE", "SL", "SR"]


def item(tid, start, end, title=None, release="r-" + "x", **kw):
    return dict(tid=tid, title=title or tid.upper(), year=2020, start=start, end=end, value=1, text=f"{tid} measured", release=release, **kw)


def answers(**qs):
    needs = {"overhead": "sound", "jump": "sound", "bass": "sound", "colour": "picture", "bright": "picture", "dark": "picture"}
    labels = {"overhead": "Most sound overhead", "jump": "Biggest quiet-to-loud jump", "bass": "Longest deep bass",
              "colour": "Most colourful stretch", "bright": "Brightest stretch", "dark": "Longest near-black stretch"}
    out = []
    for qid in ("overhead", "jump", "bass", "bright", "colour", "dark"):
        lists = qs.get(qid) or {}
        out.append({"id": qid, "label": labels[qid], "needs": needs[qid], "films": lists.get("films", []),
                    "rendered": lists.get("rendered", []), "shelf": lists.get("shelf", [])})
    return {"questions": out, "have": {}}


def levels(ceiling_at):
    """A score whose ceiling is loudest at one second."""
    rows = {}
    for s in range(0, 4000):
        c = -20.0 if s == ceiling_at else -45.0
        rows[str(s)] = {"p": [-10] * 8, "r": [-30, -30, c, c, -30, -30, -30, -30]}
    return {"channels": CH, "rows": rows}


class Stops(unittest.TestCase):
    def test_one_stop_per_question_never_the_same_film_twice_in_the_tours_order(self):
        a = answers(overhead={"films": [item("a", 1000, 1060)]},
                    jump={"films": [item("a", 2000, 2030), item("b", 500, 530)]},
                    bass={"films": [item("c", 3000, 3040)]},
                    colour={"films": [item("b", 100, 220), item("d", 600, 720)]},
                    bright={"films": [item("e", 1200, 1320)]},
                    dark={"films": [item("f", 10, 200)]})
        got = tour.stops(a, lambda t: levels(1030) if t == "a" else None, lambda t: 9000)
        self.assertEqual([(s["q"], s["tid"]) for s in got], [("overhead", "a"), ("jump", "b"), ("bass", "c"), ("colour", "d"), ("bright", "e")])
        self.assertEqual([s["n"] for s in got], [1, 2, 3, 4, 5])
        self.assertEqual(got[0]["card"], "1 of 5  ·  A (2020)  ·  Most sound overhead")

    def test_each_stop_is_cut_around_its_moment_with_a_caption_just_before(self):
        a = answers(overhead={"films": [item("a", 1000, 1060)]}, jump={"films": [item("b", 500, 530)]},
                    bass={"films": [item("c", 3000, 3040)]}, colour={"films": [item("d", 600, 720)]})
        got = {s["q"]: s for s in tour.stops(a, lambda t: levels(1042) if t == "a" else None, lambda t: 9000)}
        o = got["overhead"]
        self.assertEqual((o["moment"], o["start"], o["end"], o["cue"]), (1042, 1017, 1067, {"at": 1039, "text": "Listen above you"}))
        j = got["jump"]                                          # the answer starts the quiet; the rise is 10 s in
        self.assertEqual((j["moment"], j["start"], j["end"], j["cue"]), (510, 490, 535, {"at": 502, "text": "Wait for it…"}))
        b = got["bass"]
        self.assertEqual((b["start"], b["end"], b["cue"]["at"]), (2988, 3035, 2997))
        c = got["colour"]
        self.assertEqual((c["moment"], c["start"], c["end"], c["cue"], c["source"]), (660, 635, 685, None, "picture"))

    def test_without_levels_the_overhead_stop_sits_in_the_middle_of_its_answer(self):
        got = tour.stops(answers(overhead={"films": [item("a", 1000, 1060)]}), lambda t: None, lambda t: 9000)
        self.assertEqual(got[0]["moment"], 1030)

    def test_films_first_then_rendered_then_the_demo_shelf_and_only_what_can_play(self):
        a = answers(overhead={"films": [item("a", 10, 70, release=None)], "rendered": [item("b", 1000, 1060, source="rendered")],
                              "shelf": [item("c", 10, 70)]},
                    bass={"shelf": [item("c", 100, 130)]})
        got = tour.stops(a, lambda t: None, lambda t: 9000)
        self.assertEqual([(s["q"], s["tid"], s["source"]) for s in got], [("overhead", "b", "rendered"), ("bass", "c", "recorded")])

    def test_a_stop_stays_inside_the_film_and_the_tour_inside_its_length(self):
        a = answers(overhead={"films": [item("a", 0, 60)]}, jump={"films": [item("b", 5970, 6000)]},
                    bass={"films": [item("c", 3000, 3040)]}, colour={"films": [item("d", 600, 720)]})
        got = tour.stops(a, lambda t: levels(5) if t == "a" else None, lambda t: 6000, total=110)
        self.assertEqual((got[0]["start"], got[0]["end"], got[0]["cue"]["at"]), (0, 30, 2))       # cut at the film's start
        self.assertEqual((got[1]["start"], got[1]["end"]), (5960, 5999))                          # ... and at its end
        self.assertEqual(len(got), 2)                                                              # the next would run past 110 s
        self.assertEqual(len(tour.stops(a, lambda t: None, lambda t: None, total=10)), 1)          # always at least one stop

    def test_the_players_captions_go_with_each_stops_file(self):
        s = tour.stops(answers(overhead={"films": [item("a", 1000, 1060)]}, colour={"films": [item("d", 600, 720)]}), lambda t: None, lambda t: 9000)
        self.assertEqual(tour.cues(s, lambda x: f"/lib/{x['tid']}.mkv"), {"/lib/a.mkv": [{"at": 1027, "text": "Listen above you", "ms": tour.CUE_MS}]})


class Captions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.st = store.Store({"data_dir": tmp.name, "library": "/lib", "shelf_history": ""})
        pl = self.pl = player.Player.__new__(player.Player)
        pl.cfg, pl.store, pl.log = {"player": "mpv", "buffer": 0}, self.st, os.path.join(tmp.name, "player.log")
        pl.lock, pl.reel, pl.cur, pl.trouble, pl.expect, pl.failed, pl.proc = threading.Lock(), [], None, None, None, None, None
        pl.running, pl.on_played, pl.on_saved = (lambda: False), None, None
        self.said = []
        pl.command = lambda cmd, timeout=2.0: self.said.append(cmd) or {"error": "success"}
        for p in (mock.patch.object(player, "session_env", return_value={}), mock.patch.object(player, "own_unit", return_value=[]),
                  mock.patch.object(player.subprocess, "Popen", return_value=mock.Mock(poll=lambda: None)),
                  mock.patch.object(player.threading, "Thread")):
            p.start()
            self.addCleanup(p.stop)

    def test_a_caption_is_shown_once_when_its_time_comes(self):
        pl = self.pl
        pl.launch(["--{", "/lib/a.mkv", "--}"], "/lib/a.mkv", {"sample": True, "reel": True}, reel=["/lib/a.mkv"],
                  cues={"/lib/a.mkv": [{"at": 100, "text": "Listen above you", "ms": 3500}, {"at": 300, "text": "Later", "ms": 3500}]})
        for pos in (98.0, 99.5, 100.4, 101.4, 102.4):
            pl._cue("/lib/a.mkv", pos)
        pl._cue("/lib/b.mkv", 100.5)                                   # another file's time means nothing here
        pl._cue("/lib/a.mkv", 360.0)                                   # jumped well past it: left unsaid
        self.assertEqual(self.said, [["show-text", "Listen above you", 3500]])

    def test_a_new_start_or_the_reels_end_drops_them(self):
        pl = self.pl
        pl.launch(["/lib/a.mkv"], "/lib/a.mkv", {"sample": True}, reel=["/lib/a.mkv"], cues={"/lib/a.mkv": [{"at": 5, "text": "x", "ms": 1}]})
        pl.launch(["/lib/c.mkv"], "/lib/c.mkv", {"sample": False})
        self.assertEqual(pl.cues, {})
        pl._cue("/lib/a.mkv", 5.5)
        self.assertEqual(self.said, [])


class Playing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        lib = os.path.join(root, "lib")
        self.names = ("Film.One.2001.1080p.BluRay.x264-AAA", "Film.Three.2003.1080p.BluRay.x264-CCC")
        for n in self.names:
            os.makedirs(os.path.join(lib, n))
            with open(os.path.join(lib, n, n + ".mkv"), "wb") as f:
                f.truncate(400_000_000)
        cfg = dict(config.DEFAULTS)
        cfg.update(library=lib, data_dir=os.path.join(root, "data"), cache_dir=os.path.join(root, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=8686,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, reel_scene=180.0, buffer=5.0,
                   ipc_socket=os.path.join(root, "none.sock"))
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        self.cat = cat = catalog.Catalog(cfg)
        cat.rescan()
        self.one, self.three = (next(t for t in cat.titles.values() if t["title"] == n) for n in ("Film One", "Film Three"))
        self.launched = []
        cat.player.launch = lambda args, path, info, reel=(), cues=None: self.launched.append((args, path, info, list(reel), cues)) or ["mpv"] + args
        cat.playback.mount_state = lambda p, timeout=0: "ok"

    def plan(self, stops):
        return mock.patch.object(tour, "build", return_value={"stops": stops, "secs": 0, "have": {}, "cap": 300})

    def stop(self, t, q, start, end, cue=None, n=1, of=2):
        r = t["releases"][0]
        return {"q": q, "label": q, "tid": t["id"], "title": t["title"], "year": 2001, "release": r["id"], "start": start, "end": end,
                "moment": start + 20, "cue": cue, "card": f"{n} of {of}  ·  {t['title']}  ·  {q}"}

    def test_the_tour_plays_its_stops_with_a_card_each_and_the_captions(self):
        stops = [self.stop(self.one, "overhead", 1000, 1050, {"at": 1017, "text": "Listen above you"}), self.stop(self.three, "colour", 600, 650, n=2)]
        with self.plan(stops):
            out = self.cat.playback.tour()
        args, first, info, reel, cues = self.launched[0]
        p1, p3 = self.one["releases"][0]["path"], self.three["releases"][0]["path"]
        self.assertEqual((first, info["tour"], info["sample"], reel), (p1, True, True, [p1, p3]))
        self.assertIn("--osd-playing-msg=1 of 2  ·  Film One  ·  overhead", args)
        self.assertEqual(args.count("--{"), 2)
        self.assertIn("--start=1000", args)
        self.assertIn("--end=650", args)
        self.assertEqual(cues, {p1: [{"at": 1017, "text": "Listen above you", "ms": tour.CUE_MS}]})
        self.assertEqual((out["n"], out["secs"]), (2, 100))

    def test_an_actors_reel_plays_with_a_card_per_scene(self):
        r1, r3 = self.one["releases"][0], self.three["releases"][0]
        reel = [{"tid": self.three["id"], "title": "Film Three", "year": 2003, "release": r3["id"], "start": 95, "end": 160},
                {"tid": self.one["id"], "title": "Film One", "year": None, "release": r1["id"], "start": 595, "end": 620}]
        self.cat.follow = mock.Mock(**{"result.return_value": {"name": "Ann Lead", "reel": reel}})
        out = self.cat.playback.follow(10)
        args, first, info, files, cues = self.launched[0]
        self.assertEqual((first, info["follow"], cues, out["n"]), (r3["path"], True, None, 2))
        self.assertIn("--osd-playing-msg=Ann Lead  ·  Film Three (2003)", args)
        self.assertIn("--osd-playing-msg=Ann Lead  ·  Film One", args)
        self.cat.follow = mock.Mock(**{"result.return_value": {"name": "Ann Lead", "reel": []}})
        with self.assertRaisesRegex(CantPlay, "Nothing found for Ann Lead"):
            self.cat.playback.follow(10)

    def test_a_shelf_by_place_plays_as_a_tour_with_a_card_per_film(self):
        r1, r3 = self.one["releases"][0], self.three["releases"][0]
        films = [{"tid": self.three["id"], "title": "Film Three", "year": 2003, "release": r3["id"], "start": 400, "at": 410, "end": 440},
                 {"tid": self.one["id"], "title": "Film One", "year": None, "release": r1["id"], "start": 95, "at": 100, "end": 130}]
        self.cat.finder = mock.Mock(**{"shelves.return_value": {"shelves": [{"name": "Desert", "films": films, "n": 2, "minutes": 3}]}})
        out = self.cat.playback.shelf("desert")
        args, first, info, files, cues = self.launched[0]
        self.assertEqual((first, info["shelf"], out["n"]), (r3["path"], True, 2))
        self.assertIn("--osd-playing-msg=Desert  ·  1 of 2  ·  Film Three (2003)", args)
        self.assertIn("--osd-playing-msg=Desert  ·  2 of 2  ·  Film One", args)
        self.assertIn("--start=400", args)
        with self.assertRaisesRegex(CantPlay, "no shelf called 'Rain'"):
            self.cat.playback.shelf("Rain")

    def test_nothing_to_tour_says_why(self):
        with self.plan([]), self.assertRaisesRegex(CantPlay, "nothing to tour"):
            self.cat.playback.tour()
        self.assertEqual(self.launched, [])


if __name__ == "__main__":
    unittest.main()
