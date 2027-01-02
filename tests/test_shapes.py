"""Story shapes, first step: counting what each film has to read (a subtitle file beside it, a text track inside)."""
import gzip
import json
import math
import random
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, probe, shapes  # noqa: E402


def sub(codec, lang="eng", title="", forced=False, hearing=False):
    return {"codec_type": "subtitle", "codec_name": codec, "tags": {"language": lang, "title": title},
            "disposition": {"forced": int(forced), "hearing_impaired": int(hearing)}}


class Tracks(unittest.TestCase):
    def test_the_track_reader_keeps_each_subtitles_format(self):
        p = probe.parse({"streams": [sub("subrip", title="English SDH"), sub("hdmv_pgs_subtitle", "fre"), sub("ass", hearing=True)]})
        self.assertEqual([(s["codec"], s["text"], s["sdh"]) for s in p["subs"]],
                         [("subrip", True, True), ("hdmv_pgs_subtitle", False, False), ("ass", True, True)])

    def test_only_the_films_asked_about_are_read_again(self):
        with tempfile.TemporaryDirectory() as d:
            pr = probe.Prober(d, workers=0)
            rel = {"path": "/x/a.mkv", "size": 1, "mtime": 2}
            pr.db[rel["path"]] = {"ok": True, "size": 1, "mtime": 2, "subs": [{"sid": 1, "lang": "eng"}]}
            self.assertTrue(pr.fresh(rel))                       # the library isn't read again for this
            self.assertFalse(pr.fresh(rel, subs=True))
            pr.want([rel])
            self.assertEqual(pr.queue, [])
            pr.want([rel], subs=True)
            self.assertEqual(pr.queue, [rel])
            pr.db[rel["path"]]["subs"][0]["codec"] = "subrip"
            self.assertTrue(pr.fresh(rel, subs=True))


class Beside(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def make(self, *names):
        for n in names:
            p = os.path.join(self.tmp.name, n)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()

    def names(self, film):
        return [os.path.relpath(p, self.tmp.name) for p in shapes.beside(os.path.join(self.tmp.name, film))]

    def test_the_same_name_with_any_suffix(self):
        self.make("lib/A.mkv", "lib/A.srt", "lib/A.en.sdh.srt", "lib/A2.srt", "lib/B.mkv", "lib/B.fr.srt", "lib/A.nfo")
        self.assertEqual(self.names("lib/A.mkv"), ["lib/A.en.sdh.srt", "lib/A.srt"])

    def test_a_film_alone_in_its_folder_owns_what_is_there(self):
        self.make("A (2001)/a.2001.remux.mkv", "A (2001)/English.srt", "A (2001)/Subs/French.srt", "A (2001)/poster.jpg")
        self.assertEqual(self.names("A (2001)/a.2001.remux.mkv"), ["A (2001)/English.srt", "A (2001)/Subs/French.srt"])

    def test_a_folder_that_is_gone_has_nothing(self):
        self.assertEqual(shapes.beside("/nowhere/at/all.mkv"), [])

    def test_which_files_are_english(self):
        for name, yes in (("A.srt", True), ("A.en.srt", True), ("A.eng.sdh.srt", True), ("A.fr.srt", False), ("A.2001.de.srt", False),
                          ("English.srt", True)):
            self.assertEqual(shapes.english(None, name), yes, name)
        self.assertTrue(shapes.english("eng"))
        self.assertFalse(shapes.english("fre"))


class Count(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wanted = []
        subs = {"a": None, "b": [("subrip", "eng", "SDH")], "c": [("hdmv_pgs_subtitle", "eng", "")], "d": [], "e": "old",
                "f": [("ass", "fre", ""), ("subrip", "eng", "Forced"), ("subrip", "eng", "Director's commentary")], "g": [("subrip", "eng", "")]}
        self.titles, self.db = {}, {}
        for k, v in subs.items():
            path = os.path.join(self.tmp.name, k, k + ".mkv")
            os.makedirs(os.path.dirname(path))
            open(path, "w").close()
            self.titles[k] = {"id": k, "kind": "film", "title": k.upper(), "releases": [{"id": k, "path": path}]}
            if v == "old":
                self.db[path] = {"ok": True, "subs": [{"sid": 1, "lang": "eng"}]}
            elif v is not None:
                self.db[path] = {"ok": True, "subs": [{"sid": i + 1, "lang": lang, "title": title, "codec": c, "text": c in probe.TEXT_SUBS,
                                                       "sdh": "sdh" in title.lower()} for i, (c, lang, title) in enumerate(v)]}
        open(os.path.join(self.tmp.name, "g", "g.en.srt"), "w").close()
        self.titles["g"]["releases"][0]["forced"] = False
        self.titles["tv"] = {"id": "tv", "kind": "series", "releases": []}
        self.titles["nolane"] = {"id": "nolane", "kind": "film", "releases": [{"id": "n", "path": "/n.mkv"}]}
        lane = types.SimpleNamespace(get=lambda key: None if key == "nolane" else {"rows": []},
                                     source=lambda t: (t["releases"][0], {}, "pack") if t["releases"] else None)
        prober = types.SimpleNamespace(get=lambda r: self.db.get(r["path"]), want=lambda rels, front=False, subs=False: self.wanted.append((len(rels), front, subs)))
        self.cat = types.SimpleNamespace(titles=self.titles, lane=lane, prober=prober, score_key=lambda t: t["id"])

    def test_the_three_numbers(self):
        c = shapes.Shapes({}, self.cat).count()
        self.assertEqual((c["films"], c["beside"], c["inside"], c["neither"], c["unread"]), (7, 1, 2, 2, 2))
        self.assertEqual(c["pictures_only"], 1)                  # C has subtitles, but as pictures
        self.assertEqual(c["without"], ["C", "D"])
        self.assertEqual((c["english"], c["sdh"]), (2, 1))       # B (SDH, inside) and G (beside); F's are French
        self.assertEqual(self.wanted, [(7, True, True)])         # the films whose subtitle formats aren't known are asked for
        self.assertEqual(c["codecs"], {"subrip": 4, "hdmv_pgs_subtitle": 1, "ass": 1})


class Arcs(unittest.TestCase):
    def test_a_lane_becomes_a_hundred_points_and_gaps_are_bridged(self):
        self.assertEqual(shapes.resample(list(range(200))), [2 * i + 0.5 for i in range(100)])
        self.assertEqual(shapes.resample([1, None, None, 4], 4), [1, 2, 3, 4])
        self.assertEqual(shapes.resample([None, 5, None], 3), [5, 5, 5])
        self.assertEqual(shapes.resample([None, None]), [])
        self.assertEqual(len(shapes.resample([3, 9], 100)), 100)           # fewer measurements than points: each is held
        z = shapes.zscores([1, 2, 3])
        self.assertAlmostEqual(sum(z), 0)
        self.assertAlmostEqual(z[2], 1.2247, 3)
        self.assertEqual(shapes.zscores([7, 7]), [0.0, 0.0])               # a film that never changes has no shape

    def test_loudness_is_the_power_of_all_speakers_and_silence_has_a_floor(self):
        s = {"rows": {"0": {"r": [-20, -20]}, "2": {"r": [-120, None]}, "9": {"r": [-10]}}}
        self.assertEqual([None if v is None else round(v, 1) for v in shapes.loudness(s, 4)], [-17.0, None, -70.0, None])


class Average(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        data = self.tmp.name
        self.lanes, self.titles, self.index = {}, {}, {}
        for i in range(6):                                       # six films, dark in the middle, with 40 thumbnails of credits
            k = f"f{i}"
            rows = [[0, 0, 0, 600 if (j < 50 or j >= 150) else 200 + 10 * i, 30 + (j // 2), 0] for j in range(200)] + [[0, 0, 0, 0, 0, 100]] * 40
            self.lanes[k] = {"rows": rows, "interval": 10.0, "made": "m"}
            self.titles[k] = {"id": k, "kind": "film", "title": k, "releases": [{"id": k, "path": f"/{k}.mkv"}]}
        os.makedirs(os.path.join(data, "rendered"))
        with gzip.open(os.path.join(data, "rendered", "f0.json.gz"), "wt") as f:     # one of them was rendered: loud at the end
            json.dump({"channels": ["FL"], "rows": {str(sec): {"r": [-40 if sec < 1500 else -10]} for sec in range(0, 2000)}}, f)
        lane = types.SimpleNamespace(get=lambda key: self.lanes.get(key), source=lambda t: (t["releases"][0], {}, "pack"))
        self.cat = types.SimpleNamespace(titles=self.titles, lane=lane, cfg={"data_dir": data}, score_key=lambda t: t["id"],
                                         finder=types.SimpleNamespace(index={"films": self.index}))
        self.cat.credits_index = lambda key, pic: catalog.Catalog.credits_index(self.cat, key, pic)
        self.sh = shapes.Shapes(self.cat.cfg, self.cat)

    def test_one_films_arcs_stop_at_the_credits_and_are_kept(self):
        a = self.sh.arcs(self.titles["f0"])
        self.assertEqual((a["upto"], a["secs"], len(a["bright"]), a["bright"][0], a["bright"][50], a["bright"][99]), (200, 2000, 100, 600, 200, 600))
        self.assertEqual((a["sound"], a["loud"][0], a["loud"][99]), ("rendered", -40, -10))
        self.assertIsNone(self.sh.arcs(self.titles["f1"])["loud"])
        with open(self.sh.path("f0")) as f:
            self.assertEqual(json.load(f)["bright"], a["bright"])
        again = shapes.Shapes(self.cat.cfg, self.cat)
        self.lanes["f0"]["rows"][0][3] = 999                     # the same thumbnails (same `made`): the kept arcs are read
        self.assertEqual(again.arcs(self.titles["f0"])["bright"][0], 600)
        self.lanes["f0"]["made"] = "m2"                          # new thumbnails: worked out again
        self.assertGreater(again.arcs(self.titles["f0"])["bright"][0], 600)

    def test_scene_searchs_credits_are_taken_when_it_looked_at_these_thumbnails(self):
        self.index["f1"] = {"credits": "picture", "made": "m", "n": 240, "upto": 180}
        self.assertEqual(self.sh.arcs(self.titles["f1"])["upto"], 180)
        self.index["f2"] = {"credits": "picture", "made": "older", "n": 240, "upto": 180}
        self.assertEqual(self.sh.arcs(self.titles["f2"])["upto"], 200)    # other thumbnails: the darkness rule
        self.index["f3"] = {"credits": "dark", "made": "m", "n": 240, "upto": 100}
        self.assertEqual(self.sh.arcs(self.titles["f3"])["upto"], 200)

    def test_the_average_film(self):
        a = self.sh.average()
        b = a["arcs"]["bright"]
        self.assertEqual((a["films"], b["films"], len(b["mean"]), a["acts"][3]), (6, 6, 100, "Climax"))
        self.assertTrue(b["acts"][0] > 0 > b["acts"][1] and b["acts"][3] > 0 > b["acts"][2])
        self.assertEqual((b["dips"], b["rises"]), (6, 6))
        self.assertLess(b["middle"], b["last"])
        self.assertTrue(all(abs(v) < 1e-6 for v in b["sd"]))     # they all have the same shape, whatever their depth
        c = a["arcs"]["colour"]["acts"]
        self.assertEqual(c, sorted(c))                           # colour rises all the way
        self.assertEqual(a["arcs"]["loud"], {"films": 1})        # one film's loudness is not an average
        del self.lanes["f5"], self.lanes["f4"]
        self.assertEqual(self.sh.average()["arcs"]["bright"], {"films": 4})


class Named(unittest.TestCase):
    def test_warping_forgives_a_shift_in_time_but_not_another_shape(self):
        hole = shapes.SHAPES["hole"][2]
        late = hole[-6:] + hole[:-6]                                     # the same fall and rise, six points later
        self.assertLess(shapes.dtw(hole, late), 0.5 * math.sqrt(sum((a - b) ** 2 for a, b in zip(hole, late)) / 100))
        self.assertEqual(shapes.dtw(hole, hole), 0)
        self.assertGreater(shapes.dtw(hole, shapes.SHAPES["icarus"][2]), 1)

    def test_each_shape_is_named_through_noise_and_a_flat_film_has_none(self):
        rnd = random.Random(4)
        for k, (name, _, t) in shapes.SHAPES.items():
            got = shapes.name_shape([v * 0.02 + 0.3 + rnd.gauss(0, 0.01) for v in t])
            self.assertEqual((got["id"], got["name"], got["clear"]), (k, name, True))
        between = [a + b for a, b in zip(shapes.SHAPES["rags"][2], shapes.SHAPES["hole"][2])]     # as much a rise as a hole
        got = shapes.name_shape(between)
        self.assertEqual((got["id"], got["name"], got["clear"]), (None, "No clear shape", False))
        self.assertEqual({got["near"][0][0], got["near"][1][0]}, {"rags", "hole"})


class Story(Average):
    def setUp(self):
        super().setUp()
        order = ["rags", "tragedy", "hole", "hole", "icarus", "hole"]
        self.feel = {}
        for i, k in enumerate(order):                                    # each film's thumbnails feel like one of the shapes
            t = shapes.SHAPES[k][2]
            self.feel[f"f{i}"] = {"feeling": [t[min(99, j // 2)] * 0.05 + (0.004 * i if j % 2 else 0) for j in range(200)] + [0] * 40,
                                  "pace": [None] + [0.9 if 100 <= j < 150 else 0.2 for j in range(1, 240)], "n": 240}
        self.cat.finder.arcs = lambda key: self.feel.get(key)

    def test_a_films_feeling_pace_tension_and_shape(self):
        a = self.sh.arcs(self.titles["f0"])
        self.assertEqual((len(a["feeling"]), len(a["pace"]), len(a["tension"])), (100, 100, 100))
        self.assertEqual((a["shape"]["id"], a["tension_of"]), ("rags", ["loud", "dark", "pace"]))
        self.assertGreater(a["tension"][90], a["tension"][10])            # loud at the end
        b = self.sh.arcs(self.titles["f1"])
        self.assertEqual(b["tension_of"], ["dark", "pace"])                # no sound lane: said, not guessed
        self.assertGreater(b["tension"][60], b["tension"][10])            # dark and fast in the middle
        del self.feel["f2"]                                               # scene search hasn't read this one
        c = self.sh.arcs(self.titles["f2"])
        self.assertEqual((c["feeling"], c["shape"], c["tension_of"]), (None, None, ["dark"]))

    def test_the_library_by_shape_and_the_films_shaped_alike(self):
        del self.feel["f5"]
        d = self.sh.by_shape()
        got = {g["id"]: [f["tid"] for f in g["films"]] for g in d["shapes"]}
        self.assertEqual((got["rags"], got["tragedy"], got["icarus"], sorted(got["hole"]), got[None]), (["f0"], ["f1"], ["f4"], ["f2", "f3"], []))
        self.assertEqual((d["waiting"], [g["id"] for g in d["shapes"]][-1]), (1, None))
        f = self.sh.for_title("f2")
        self.assertEqual((f["like"][0]["tid"], f["like"][0]["shape"], len(f["like"])), ("f3", "Man in a hole", 4))
        self.assertEqual(self.sh.for_title("f5")["like"], [])
        self.assertIsNone(self.sh.for_title("nope"))

    def test_a_story_read_becomes_the_films_feeling_and_shape(self):
        tragedy = [round(v / 3, 3) for v in shapes.SHAPES["tragedy"][2]]
        tps = {k: {"slice": s, "line": k} for k, s in zip(("opportunity", "change_of_plans", "point_of_no_return", "major_setback", "climax"),
                                                          (10, 25, 50, 75, 90))}
        stories = {"f0": {"arc": tragedy, "turning_points": tps, "main_character": "Ann", "reader": "claude:x", "date": "2026-12-31",
                          "current": True}}
        self.cat.story = types.SimpleNamespace(get=lambda key: stories.get(key))
        f = self.sh.for_title("f0")                                       # its pictures rise; its story falls
        self.assertEqual((f["shape"]["id"], f["picture_shape"]["id"]), ("tragedy", "rags"))
        self.assertEqual((f["story"]["main_character"], f["story"]["turning_points"]["climax"]["slice"]), ("Ann", 90))
        d = self.sh.by_shape()
        got = {g["id"]: [(x["tid"], x["from"]) for x in g["films"]] for g in d["shapes"]}
        self.assertIn(("f0", "story"), got["tragedy"])
        self.assertEqual((got["rags"], d["read"]), ([], 1))
        stories["f0"]["current"] = False                                  # read from other subtitles or plot: not used
        self.assertEqual((self.sh.for_title("f0")["shape"]["id"], self.sh.for_title("f0")["story"]), ("rags", None))

    def test_an_evening_by_shape_and_the_shapes_by_night(self):
        import time
        at = lambda d, h: time.mktime((2026, 12, d, h, 0, 0, 0, 0, -1))           # local time; 28 Dec 2026 is a Monday
        plays = [{"at": at(28, 21), "secs": 3000, "id": "f2"},                     # Monday night
                 {"at": at(29, 1), "secs": 3000, "id": "f3"},                      # after midnight: still Monday night
                 {"at": at(29, 2), "secs": 3000, "id": "f3"},                      # the same film the same night: once
                 {"at": at(30, 21), "secs": 600, "id": "f4"},                      # ten minutes: a glance
                 {"at": at(30, 22), "secs": 3000, "id": "f4", "scene": True},     # a scene isn't an evening
                 {"at": at(31, 21), "secs": 3000, "id": "gone"},                   # not in the library any more
                 {"at": at(31, 23), "secs": 3000, "id": "demo"}]                   # a demo isn't an evening's film
        with open(os.path.join(self.tmp.name, "plays.jsonl"), "w") as f:
            f.write("".join(json.dumps(p) + "\n" for p in plays))
        self.cat.by_path = {"/f1.mkv": {"id": "f1"}, "/f5.mkv": {"id": "f5"}}
        self.titles["demo"] = {"id": "demo", "kind": "demo", "title": "demo"}
        hist = {"/f1.mkv": {"watched": True, "updated": at(26, 20)},            # a Saturday, before the log began
                "/f5.mkv": {"watched": False, "updated": at(27, 20)}}
        self.cat.store = types.SimpleNamespace(history=lambda: hist)
        self.assertEqual(self.sh.evening("hole")["tid"], "f5")                    # of f2, f3, f5: never watched
        hist["/f5.mkv"]["watched"] = True
        e = self.sh.evening("hole")
        self.assertEqual((e["tid"], e["shape"]), ("f5", "Man in a hole"))         # watched before the others were
        hist["/f5.mkv"]["updated"] = at(29, 20)                                   # touched after the log began: the log decides
        self.assertEqual(self.sh.evening("hole")["tid"], "f5")
        plays.append({"at": at(31, 22), "secs": 3000, "id": "f5"})
        with open(os.path.join(self.tmp.name, "plays.jsonl"), "a") as f:
            f.write(json.dumps(plays[-1]) + "\n")
        self.assertEqual(self.sh.evening("hole")["tid"], "f2")                    # now f2 is the longest ago
        for bad in ("nope", "", None):
            with self.assertRaises(ValueError):
                self.sh.evening(bad)
        n = self.sh.nights()
        got = {r["id"]: r["nights"] for r in n["rows"]}
        self.assertEqual(got, {"hole": [2, 0, 0, 1, 0, 0, 0], "tragedy": [0, 0, 0, 0, 0, 1, 0]})
        self.assertEqual((n["films"], n["without"]), (4, 1))


    def test_the_subtitles_tense_cues_as_a_second_opinion_on_tension(self):
        q = lambda at, sounds=(), music=(): {"at": at, "sounds": list(sounds), "music": list(music)}
        got = shapes.tense_counts([q(5, ["gunfire"]), q(6, ["laughs"]), q(7, music=["tense music playing"]), q(15, ["tires screeching"]),
                                   q(25, ["sighs"]), q(95, ["people screaming", "sirens wailing"]), q(150, ["explosion"])], 100, n=10)
        self.assertEqual(got, [2, 1, 0, 0, 0, 0, 0, 0, 0, 1])                 # laughs and sighs aren't; after the end isn't counted
        a = self.sh.arcs(self.titles["f0"])                                   # loud at the end
        sm = shapes.smooth(a["tension"], 2)
        peak = sm.index(max(sm))
        late = [q(a["secs"] * (peak - 3 + i / 10) / 100, ["gunshots"]) for i in range(60)]     # around its tensest moment
        heard = {"f0": late, "f1": late[:5]}
        self.cat.subs = types.SimpleNamespace(cues=lambda key: heard.get(key))
        c = self.sh.tension_cues(self.titles["f0"])
        self.assertEqual((c["n"], len(c["counts"])), (60, 100))
        self.assertGreater(c["r"], 0.3)                                       # the cues come where it is tense
        self.assertIsNone(self.sh.tension_cues(self.titles["f1"]))            # five: too few to say
        self.assertIsNone(self.sh.tension_cues(self.titles["f2"]))            # no subtitles
        self.assertIsNotNone(self.sh.for_title("f0")["tension_cues"])
        chk = self.sh.tension_check()
        self.assertEqual((chk["films"], chk["by"][0]["tid"], chk["by"][0]["loud"], chk["loud"], chk["quiet"]), (1, "f0", True, c["r"], None))


class OnThePicture(unittest.TestCase):
    """The film's arc in mpv's own picture (script-message foyer-shape)."""
    def test_the_drawing(self):
        arc = [math.sin(i / 15) for i in range(100)]
        ass = shapes.osd(arc, 0.5, [10, 30, 50, 70, 90], "Cooper's story · {Man} in a hole")
        lines = ass.split("\n")
        self.assertEqual(len(lines), 2 + 1 + 10 + 2)                # box, label, line, 5 marks and numbers, now and its word
        self.assertIn("Cooper's story · (Man) in a hole", lines[1])  # braces would start an ASS tag
        self.assertTrue(lines[-1].endswith("}now"))
        self.assertIn("\\pos(640,", lines[-1])                    # halfway: the middle of the box
        self.assertTrue(lines[3 + 9].endswith("}5"))
        self.assertIn("\\pos(1110,", shapes.osd(arc, 1.7).split("\n")[-1])   # after the credits: at the end
        self.assertEqual(len(shapes.osd([0.0] * 100).split("\n")), 3)          # flat, no marks, no now: still drawn

    def test_asked_from_mpv(self):
        sent, held = [], []
        pl = types.SimpleNamespace(now={"playing": True, "id": "a", "pos": 500.0},
                                   command=lambda c, timeout=2.0: sent.append(c) or {"error": "success"},
                                   overlay=lambda c, secs: sent.append(c) or held.append(secs) or {"error": "success"})
        film = {"id": "a", "kind": "film"}
        story = {"arc": [i / 99 for i in range(100)], "main_character": "Cooper",
                 "turning_points": {k: {"slice": s} for k, s in zip(("opportunity", "change_of_plans", "point_of_no_return", "major_setback", "climax"), (10, 30, 50, 70, 90))}}
        sh = types.SimpleNamespace(arcs=lambda t: {"secs": 1000}, story=lambda t: story,
                                   feeling=lambda t, a=None: (story["arc"], {"name": "Rags to riches"}, "story"))
        cat = types.SimpleNamespace(player=pl, titles={"a": film}, shapes=sh)
        self.assertTrue(catalog.Catalog.shape_in_player(cat))
        o = sent[0]
        self.assertEqual((o["name"], o["id"], o["format"], o["res_x"], o["res_y"]), ("osd-overlay", catalog.SHAPE_OSD, "ass-events", 1280, 720))
        self.assertEqual(held, [shapes.OSD_S])                                 # on a connection held while it shows
        self.assertIn("Cooper's story · Rags to riches", o["data"])
        self.assertIn("\\pos(640,", o["data"].split("\n")[-1])                  # 500 of 1000 s
        sh.feeling = lambda t, a=None: None
        sent.clear()
        self.assertFalse(catalog.Catalog.shape_in_player(cat))
        self.assertEqual(sent[0][0], "show-text")
        self.assertIn("haven't been looked at", sent[0][1])
        pl.now = {"playing": False}
        sent.clear()
        self.assertFalse(catalog.Catalog.shape_in_player(cat))
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
