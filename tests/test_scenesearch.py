"""Find a scene: thumbnails turned into vectors once per film, a description or a picture searched against them. Two
helpers here: the real one (tools/scenesearch/foyer_scenesearch.py) with its stand-in model, which needs numpy and Pillow
and is skipped without them; and a pure-Python stand-in (tests/fake_scenesearch_helper.py) for Foyer's side."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, mood, scenesearch, server  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REAL = os.path.join(os.path.dirname(HERE), "tools", "scenesearch", "foyer_scenesearch.py")
try:
    import numpy as np
    from PIL import Image
    HAVE = True
except ImportError:
    HAVE = False


def jpeg(colour, bars=0):
    im = Image.new("RGB", (400, 225), colour)
    if bars:
        for y in list(range(bars)) + list(range(225 - bars, 225)):
            for x in range(0, 400, 1):
                im.putpixel((x, y), (0, 0, 0))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return b.getvalue()


def pack(path, frames):
    offs, lens = [], []
    with open(path, "wb") as f:
        for fr in frames:
            offs.append(f.tell())
            lens.append(len(fr) if fr else 0)
            if fr:
                f.write(fr)
    return {"offsets": offs, "lengths": lens, "interval": 20.0, "count": len(frames), "made": 5}


@unittest.skipUnless(HAVE, "needs numpy and Pillow")
class RealHelper(unittest.TestCase):
    """The helper's own logic, with its stand-in model (a picture's vector is its colour, a text's its colour words)."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        env = dict(os.environ, FOYER_SCENESEARCH_FAKE="1")
        self.p = subprocess.Popen([sys.executable, "-I", REAL, self.dir, "30", "siglip2"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env)
        self.addCleanup(self._stop)

    def _stop(self):
        self.p.stdin.close()
        self.p.wait(10)
        self.p.stdout.close()

    def ask(self, req):
        self.p.stdin.write((json.dumps(req) + "\n").encode())
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def film(self, name, colours, bars=0):
        ix = pack(os.path.join(self.dir, name + ".pack"), [jpeg(c, bars) if c else None for c in colours])
        out, full = os.path.join(self.dir, name + ".npy"), os.path.join(self.dir, name + ".f32.npy")
        got = self.ask({"op": "embed", "pack": os.path.join(self.dir, name + ".pack"), "offsets": ix["offsets"], "lengths": ix["lengths"],
                        "crop": [bars / 225, bars / 225], "out": out, "full": full})
        return got, out, full

    def test_vectors_are_written_half_and_full_precision(self):
        got, out, full = self.film("a", [(200, 10, 10), None, (10, 10, 200)])
        self.assertEqual((got["ok"], got["n"], got["missing"], got["dim"]), (True, 3, 1, 3))
        a, f = np.load(out), np.load(full)
        self.assertEqual((a.dtype, f.dtype, a.shape), (np.float16, np.float32, (3, 3)))
        self.assertEqual(float(np.abs(a[1]).sum()), 0.0)                       # a thumbnail that couldn't be read

    def test_a_search_finds_the_moments_best_first_a_few_per_film_and_not_the_credits(self):
        red, blue, grey = (220, 20, 20), (20, 20, 220), (120, 120, 120)
        _, a, _ = self.film("a", [red, red, grey, grey, grey, grey, red, grey, grey, red])
        _, b, _ = self.film("b", [blue, blue, red, blue])
        r = self.ask({"op": "search", "text": "something red", "files": [["A", a, 9], ["B", b, None]], "per_film": 2, "n": 10})
        self.assertTrue(r["ok"])
        keys = [(k, i) for k, i, *_ in r["hits"]]
        self.assertEqual(sorted(k for k, _ in keys), ["A", "A", "B"])          # two of A's (no more), one of B's
        self.assertNotIn(("A", 9), keys)                                       # past `upto`: the end credits
        self.assertEqual({i for k, i in keys if k == "A"}, {0, 6})             # 1 is the same moment as 0
        self.assertTrue(all(0 <= h[2] <= 1 for h in r["hits"]))
        self.assertFalse(r["weak"])

    def test_a_hit_knows_where_its_scene_began(self):
        red, blue, grey, green = (220, 20, 20), (20, 20, 220), (120, 120, 120), (20, 200, 20)
        _, a, _ = self.film("a", [grey, blue, blue, red, red, red, red, red, green, grey, grey, grey, red, grey])
        find = lambda back: {i: first for _, i, _, first in self.ask(
            {"op": "search", "text": "something red", "files": [["A", a, None, back]], "per_film": 3, "n": 10})["hits"]}
        hits = find(3)
        best = max(i for i in hits if 3 <= i <= 7)
        self.assertEqual(hits[best], max(3, best - 3))                         # back to the scene's first thumbnail, 3 at most
        self.assertEqual(hits[12], 12)                                         # the thumbnail before it is something else
        self.assertEqual(find(0), {i: i for i in hits})                        # not asked for: every hit starts at itself
        self.assertEqual(find(9)[best], 3)                                     # never past the cut, however far it may look
        old = self.ask({"op": "search", "text": "something red", "files": [["A", a, None]], "per_film": 1, "n": 1})["hits"][0]
        self.assertEqual(old[1], old[3])                                       # a caller that sends no `back`

    def test_credits_are_found_by_the_picture(self):
        red, blue, black, grey = (220, 20, 20), (20, 20, 220), (0, 0, 0), (120, 120, 120)
        film = [black, black, red, blue, red, black, red, blue, red, black, black, red, black, None, black, None]
        _, a, _ = self.film("a", film)
        c = self.ask({"op": "credits", "path": a})
        self.assertEqual((c["start"], c["opening"], c["n"]), (9, 2, 16))       # one scene among the cards, unread ones don't count
        _, b, _ = self.film("b", [red, blue, black, red, blue, red, blue, red])
        c = self.ask({"op": "credits", "path": b})
        self.assertEqual((c["start"], c["opening"]), (None, 0))                # a dark shot in the middle is not credits
        r = self.ask({"op": "search", "text": "something red", "files": [["A", a, 9, 0, 3]], "per_film": 5, "n": 10})
        reds = {h[1] for h in r["hits"] if h[2] > 0.5}
        self.assertTrue(reds and reds <= {4, 6, 8}, reds)                      # not the red at 2, before `first`, nor past `upto`

    def test_the_pictures_feeling_and_pace(self):
        red, blue, grey = (220, 20, 20), (20, 20, 220), (120, 120, 120)
        _, a, _ = self.film("a", [red, red, blue, None, grey, red])
        r = self.ask({"op": "arcs", "path": a})
        f, p = r["feeling"], r["pace"]
        self.assertEqual((r["n"], len(f), len(p)), (6, 6, 6))
        self.assertGreater(f[0], 0.5)                                          # the stand-in's happy picture is a red one
        self.assertLess(f[2], -0.5)                                            # and its grim one blue
        self.assertLess(abs(f[4]), 0.3)
        self.assertEqual((f[3], p[3], p[4], p[0]), (None, None, None, None))   # an unread thumbnail, and what follows it
        self.assertLess(p[1], 0.05)                                            # the same picture again: no change
        self.assertGreater(p[2], 1.0)                                          # a cut to its opposite

    def test_a_place_shelves_the_films_with_enough_of_it(self):
        red, blue, grey = (220, 20, 20), (20, 20, 220), (120, 120, 120)
        _, a, _ = self.film("a", [red, red, grey, red, red, grey, red, grey])      # five red thumbnails before the credits
        _, b, _ = self.film("b", [red, red, blue, blue, blue, blue])               # only two red ones
        _, c, _ = self.film("c", [red, red, red, red, blue, blue])                 # four, but the first three are its titles
        r = self.ask({"op": "shelves", "places": [["Red", ["something red"]], ["Blue", ["something blue", "something green"]]],
                      "files": [["A", a, 7, 0, 0], ["B", b, None, 0, 0], ["C", c, None, 0, 3]], "at": 0.9, "min": 3})   # grey is 0.68 to the stand-in
        red_, blue_ = r["shelves"]
        self.assertEqual((red_["name"], [f[:2] for f in red_["films"]]), ("Red", [["A", 5]]))
        self.assertIn(red_["films"][0][2], (0, 1, 3, 4, 6))
        self.assertGreater(red_["films"][0][3], 0.9)
        self.assertEqual([f[:2] for f in blue_["films"]], [["B", 4]])             # its best over the two descriptions

    def test_a_mood_scores_each_film_by_its_best_share_of_thumbnails(self):
        red, blue = (220, 20, 20), (20, 20, 220)
        _, a, _ = self.film("a", [red] * 2 + [blue] * 38)                  # two red scenes in forty
        _, b, _ = self.film("b", [red] * 20 + [blue] * 20)                 # half of it red
        _, c, _ = self.film("c", [red, blue])                              # too few thumbnails to say
        r = self.ask({"op": "mood", "text": "something red", "files": [["A", a, None, 0, 0], ["B", b, None, 0, 0], ["C", c, None, 0, 0]],
                      "share": 0.05, "least": 3, "why": 3})
        self.assertEqual([f[0] for f in r["films"]], ["B", "A"])            # one matching scene doesn't decide it
        picks = r["films"][0][2]
        self.assertEqual(len(picks), 3)
        self.assertTrue(all(abs(x - y) >= 9 for x in picks for y in picks if x != y))   # a few minutes apart
        self.assertTrue(all(p < 20 for p in picks))

    def test_the_taste_map_puts_alike_films_together_and_names_their_groups(self):
        red, blue, redder, bluer = (220, 30, 30), (30, 30, 220), (250, 10, 10), (10, 10, 250)
        files = []
        for name, c in (("r1", red), ("r2", redder), ("r3", red), ("b1", blue), ("b2", bluer), ("b3", blue)):
            _, path, _ = self.film(name, [c] * 6)
            files.append([name, path, None, 0, 0])
        r = self.ask({"op": "taste", "files": files, "extra": {"r1": [1, -1, 1]}, "extra_w": 0.5,
                      "vocab": [["reds", "something red"], ["blues", "something blue"]], "seed": 1})
        g = {k: grp for k, x, y, grp in r["films"]}
        self.assertEqual(len({g["r1"], g["r2"], g["r3"]}), 1)
        self.assertEqual(len({g["b1"], g["b2"], g["b3"]}), 1)
        self.assertNotEqual(g["r1"], g["b1"])
        self.assertTrue(all(0 <= x <= 1 and 0 <= y <= 1 for _, x, y, _ in r["films"]))
        self.assertEqual(r["groups"][g["r1"]]["words"], ["reds"])
        self.assertEqual(r["groups"][g["b1"]]["words"], ["blues"])
        self.assertEqual({k for k, _ in r["near"]["r2"][:2]}, {"r1", "r3"})          # its nearest are the other reds
        again = self.ask({"op": "taste", "files": files, "extra": {"r1": [1, -1, 1]}, "extra_w": 0.5, "vocab": [], "seed": 1})
        self.assertEqual(again["films"], r["films"])                                   # the same layout for the same films
        two = self.ask({"op": "taste", "files": files[:2], "vocab": []})
        self.assertEqual(len(two["films"]), 2)

    def test_the_letterbox_is_cropped_off(self):
        _, a, _ = self.film("a", [(220, 20, 20)], bars=60)
        _, b, _ = self.film("b", [(220, 20, 20)], bars=0)
        va, vb = np.load(a).astype(np.float32), np.load(b).astype(np.float32)
        self.assertGreater(float(va[0] @ vb[0]), 0.99)

    def test_more_like_this_leaves_out_the_same_moment(self):
        red, blue = (220, 20, 20), (20, 20, 220)
        _, a, _ = self.film("a", [red, red, blue, blue, blue, blue, blue])
        _, b, _ = self.film("b", [blue, red])
        r = self.ask({"op": "like", "path": a, "index": 0, "files": [["A", a, None], ["B", b, None]], "per_film": 2, "n": 5})
        self.assertEqual(r["hits"][0][:2], ["B", 1])
        self.assertNotIn(["A", 0], [h[:2] for h in r["hits"]])
        self.assertNotIn(["A", 1], [h[:2] for h in r["hits"]])

    def test_a_bad_request_is_answered(self):
        self.assertEqual(self.ask({"op": "embed", "pack": "/nonexistent"})["ok"], False)
        self.assertEqual(self.ask({"op": "hello"})["ok"], True)


class Cat:
    score_key = staticmethod(catalog.Catalog.score_key)

    def __init__(self, tmp):
        self.cfg = {"data_dir": os.path.join(tmp, "data"), "cache_dir": tmp, "port": 0, "bind": "127.0.0.1"}
        os.makedirs(self.cfg["data_dir"])
        self.player = mock.Mock(now={"playing": False})
        self.titles = {f"f{i}": {"id": f"f{i}", "kind": "film", "title": f"Film {i}", "meta": {"tmdb_id": i, "title": f"Film {i}", "year": 2000 + i}}
                       for i in range(1, 4)}
        self.titles["d1"] = {"id": "d1", "kind": "demo", "title": "Demo", "meta": {"tmdb_id": 9}}
        self.lanes, self.sources = {}, {}
        self.lane = mock.Mock(get=lambda key: self.lanes.get(key), source=lambda t: self.sources.get(t["id"]))
        self.store = mock.Mock(s={"settings": {}})
        self.store.set_setting = lambda k, v: self.store.s["settings"].__setitem__(k, v)


class Foyer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.log, self.hits = os.path.join(self.tmp, "log"), os.path.join(self.tmp, "hits.json")
        self.shelf_file, self.mood_file = os.path.join(self.tmp, "shelves.json"), os.path.join(self.tmp, "mood.json")
        env = mock.patch.dict(os.environ, {"FAKE_SS_LOG": self.log, "FAKE_HITS": self.hits, "FAKE_SHELVES": self.shelf_file, "FAKE_MOOD": self.mood_file})
        env.start()
        self.addCleanup(env.stop)
        self.cat = Cat(self.tmp)
        for i, (tid, n) in enumerate((("f1", 300), ("f2", 200), ("d1", 50)), 1):
            key = self.cat.score_key(self.cat.titles[tid])
            self.cat.lanes[key] = {"bars": [3, 3], "rows": [[100, 100, 100, 400, 30, 0]] * (n - 10) + [[2, 2, 2, 5, 1, 99]] * 10}
            self.cat.sources[tid] = ({"id": "r" + tid}, {"offsets": list(range(n)), "lengths": [1] * (n - 1) + [0], "interval": 20.0, "made": 7}, "/x.pack")
        self.ss = self.new()

    def new(self, **over):
        cfg = dict(self.cat.cfg, scenesearch=True, scenesearch_python=sys.executable, scenesearch_helper=os.path.join(HERE, "fake_scenesearch_helper.py"))
        cfg.update(over)
        ss = scenesearch.SceneSearch(cfg, self.cat)
        self.addCleanup(ss.stop)
        return ss

    def requests(self, op=None):
        try:
            with open(self.log) as f:
                return [r for r in map(json.loads, f) if op is None or r["op"] == op]
        except OSError:
            return []

    def test_each_film_with_thumbnails_once_with_its_letterbox_and_credits(self):
        self.assertEqual(self.ss.run(), 2)                                     # the demo is left out
        e = self.ss.index["films"]["tmdb-movie-1"]
        self.assertEqual((e["tid"], e["release"], e["n"], e["missing"], e["upto"], e["model"]), ("f1", "rf1", 300, 1, 290, "siglip2"))
        req = self.requests("embed")[0]
        self.assertAlmostEqual(req["crop"][0], 3 / 27)
        self.assertTrue(req["out"].endswith("tmdb-movie-1.npy") and "/full/" in req["full"])
        self.assertEqual(self.ss.run(), 0)                                     # nothing to do again
        self.cat.sources["f1"][1]["made"] = 8                                  # its thumbnails were rebuilt
        self.assertEqual(self.ss.run(), 1)
        self.assertEqual(self.new(scenesearch_model="clip").run(), 2)          # another model: every film again
        self.assertEqual(self.requests("embed")[-1]["model"], "clip")

    def test_each_films_arcs_are_made_once_from_its_vectors(self):
        self.ss.run()
        self.assertEqual(len(self.requests("arcs")), 2)
        a = self.ss.arcs("tmdb-movie-1")
        self.assertEqual((a["feeling"], a["pace"], a["n"]), ([0.1, -0.1], [None, 0.5], 300))
        self.ss.rearc()
        self.assertEqual(len(self.requests("arcs")), 2)                        # kept: not asked again
        self.cat.sources["f1"][1]["made"] = 8                                  # its thumbnails were rebuilt: these arcs are of the old ones
        self.assertIsNone(self.new().arcs("tmdb-movie-9"))
        self.ss.run()
        self.assertEqual(len(self.requests("arcs")), 3)

    def test_the_pictures_word_on_the_credits_is_taken_near_the_end_only(self):
        with mock.patch.dict(os.environ, {"FAKE_CREDITS": '{"ok": true, "start": 280, "opening": 4}'}):
            self.ss.run()
            e = self.ss.index["films"]["tmdb-movie-1"]
            self.assertEqual((e["upto"], e["dark"], e["first"], e["credits"]), (280, 290, 4, "picture"))
            e2 = self.ss.index["films"]["tmdb-movie-2"]                        # 280 is past this film's 200 thumbnails
            self.assertEqual((e2["upto"], e2["credits"]), (190, "dark"))
            with open(self.hits, "w") as f:
                json.dump([], f)
            self.ss.search("rain")
            self.assertEqual(sorted(f[4] for f in self.requests("search")[0]["files"]), [4, 4])
        for e in self.ss.index["films"].values():                              # as if made before credits were found this way
            e.pop("credits"), e.pop("first"), e.pop("dark")
        self.ss._save()
        before = len(self.requests("embed"))
        with mock.patch.dict(os.environ, {"FAKE_CREDITS": '{"ok": true, "start": 100, "opening": 0}'}):
            fresh = self.new()
            self.assertEqual(fresh.run(), 0)                                   # nothing is embedded again for this
        self.assertEqual(len(self.requests("embed")), before)
        e = fresh.index["films"]["tmdb-movie-1"]
        self.assertEqual((e["upto"], e["credits"]), (280, "dark"))             # 100 of 300 is the middle of the film: not believed
        self.assertEqual(fresh.index["films"]["tmdb-movie-2"]["credits"], "dark")
        self.assertEqual(fresh.recredit(), 0)                                  # and asked once

    def test_a_film_playing_stops_the_round(self):
        self.cat.player.now = {"playing": True}
        self.assertEqual(self.ss.run(), 0)
        self.assertEqual(self.requests("embed"), [])

    def test_a_film_without_its_picture_lane_waits_for_it(self):
        del self.cat.lanes["tmdb-movie-2"]
        self.assertEqual(self.ss.run(), 1)

    def test_a_search_answers_with_moments(self):
        self.ss.run()
        with open(self.hits, "w") as f:
            json.dump([["tmdb-movie-2", 30, 0.41], ["tmdb-movie-1", 0, 0.2], ["gone-film", 3, 0.1]], f)
        r = self.ss.search("rocket launch at night")
        self.assertEqual([(m["tid"], m["at"], m["start"], m["end"], m["score"]) for m in r["moments"]],
                         [("f2", 610, 600, 640, 0.41), ("f1", 10, 0, 40, 0.2)])
        self.assertEqual((r["films"], r["weak"]), (2, False))
        req = self.requests("search")[0]
        self.assertEqual(sorted((k, u, back) for k, _, u, back, _ in req["files"]), [("tmdb-movie-1", 290, 3), ("tmdb-movie-2", 190, 3)])
        with open(self.hits, "w") as f:                                        # the helper says where each hit's scene began
            json.dump([["tmdb-movie-2", 30, 0.41, 28], ["tmdb-movie-1", 5, 0.2, 5], ["tmdb-movie-1", 9, 0.1, 12]], f)
        r = self.ss.search("rocket launch at night")
        self.assertEqual([(m["at"], m["start"], m["scene"]) for m in r["moments"]],
                         [(610, 560, True), (110, 100, False), (190, 180, False)])   # a start after its own hit is not believed
        with self.assertRaises(ValueError):
            self.ss.search("   ")

    def test_more_like_this_asks_for_the_thumbnail_at_that_second(self):
        self.ss.run()
        with open(self.hits, "w") as f:
            json.dump([["tmdb-movie-2", 5, 0.9]], f)
        r = self.ss.like("f1", 1234)
        self.assertEqual((r["of"]["title"], r["moments"][0]["tid"]), ("Film 1", "f2"))
        self.assertEqual(self.requests("like")[0]["index"], 61)
        with self.assertRaisesRegex(ValueError, "no vectors"):
            self.ss.like("f3", 10)

    def test_a_search_kept_as_a_row_follows_the_library(self):
        self.ss.run()
        with open(self.hits, "w") as f:
            json.dump([["tmdb-movie-2", 30, 0.41]], f)
        self.assertEqual(self.ss.keep("  a desert   at sunrise "), ["a desert at sunrise"])
        self.assertEqual(self.ss.keep("Rain"), ["Rain", "a desert at sunrise"])                  # the newest first
        self.assertEqual(self.ss.keep("A Desert at Sunrise"), ["A Desert at Sunrise", "Rain"])   # the same words are one search
        rows = self.ss.rows()
        self.assertEqual([(r["q"], [m["tid"] for m in r["moments"]]) for r in rows], [("A Desert at Sunrise", ["f2"]), ("Rain", ["f2"])])
        self.assertEqual(self.requests("search")[0]["n"], scenesearch.ROW)
        self.ss.rows()
        self.assertEqual(len(self.requests("search")), 2)                                        # not searched again while nothing changed
        self.cat.sources["f1"][1]["made"] = 8                                                    # a film's thumbnails were rebuilt
        self.ss.index["films"]["tmdb-movie-1"]["at"] = 0
        self.ss.run()
        self.ss.index["films"]["tmdb-movie-1"]["at"] += 10**10
        self.ss.rows()
        self.assertEqual(len(self.requests("search")), 4)
        self.assertEqual(self.ss.keep("rain", on=False), ["A Desert at Sunrise"])
        self.assertEqual([r["q"] for r in self.ss.rows()], ["A Desert at Sunrise"])
        with self.assertRaises(ValueError):
            self.ss.keep("  ")
        for i in range(scenesearch.SAVED_MAX - 1):
            self.ss.keep(f"theme {i}")
        with self.assertRaisesRegex(ValueError, "let one go"):
            self.ss.keep("one too many")
        self.ss.keep("theme 3")                                                                  # one already kept is not one more

    def test_shelves_by_place_are_made_in_the_round_and_again_when_something_changes(self):
        with open(self.shelf_file, "w") as f:
            json.dump({"Desert": [["tmdb-movie-1", 9, 40, 0.3, 38], ["tmdb-movie-2", 3, 10, 0.07, 10]],
                       "Rain": [["tmdb-movie-2", 4, 12, 0.2, 12]], "a lighthouse": [["tmdb-movie-1", 3, 5, 0.1, 5], ["tmdb-movie-2", 5, 6, 0.1, 6]]}, f)
        self.assertEqual(self.ss.shelves()["shelves"], [])
        self.ss.run()
        req = self.requests("shelves")[0]
        self.assertEqual((req["at"], req["min"], len(req["places"]), req["places"][0]), (scenesearch.SHELF_AT, scenesearch.SHELF_MIN,
                                                                                           len(scenesearch.PLACES), ["Desert", ["a desert", "a desert with sand dunes"]]))
        self.assertEqual(sorted(f[0] for f in req["files"]), ["tmdb-movie-1", "tmdb-movie-2"])     # the demo isn't on a shelf
        got = self.new().shelves()                                                                # kept on the disk
        self.assertFalse(got["waiting"])
        (desert,) = got["shelves"]
        self.assertEqual((desert["name"], desert["n"], desert["minutes"]), ("Desert", 2, 4))     # 12 thumbnails of 20 s
        m = desert["films"][0]
        self.assertEqual((m["tid"], m["at"], m["thumbs"], m["minutes"], m["scene"]), ("f1", 810, 9, 3.0, True))
        self.assertIn("Rain", got["few"])                                                          # one film is not a shelf
        self.ss.run()
        self.assertEqual(len(self.requests("shelves")), 1)                                         # nothing changed: not asked again
        # a place of your own: asked for in the next round, shown after the given ones
        self.assertEqual(self.ss.set_places(["  a lighthouse ", "A Lighthouse", "Desert", ""]), ["a lighthouse", "Desert"])
        self.assertTrue(self.ss.shelves()["waiting"])
        self.ss.run()
        self.assertEqual(self.requests("shelves")[-1]["places"][-1], ["a lighthouse", ["a lighthouse"]])
        self.assertEqual(len(self.requests("shelves")[-1]["places"]), len(scenesearch.PLACES) + 1)  # "Desert" is one of the given ones
        self.assertEqual([s["name"] for s in self.ss.shelves()["shelves"]], ["Desert", "a lighthouse"])
        self.ss.set_places([])
        self.assertEqual([s["name"] for s in self.ss.shelves()["shelves"]], ["Desert"])          # taken away: not shown
        with self.assertRaisesRegex(ValueError, "at most"):
            self.ss.set_places([f"place {i}" for i in range(scenesearch.PLACES_MAX + 1)])
        # a film playing: the round stops, and the shelves wait
        self.ss.set_places(["a busy market"])
        self.cat.player.now = {"playing": True}
        self.ss.run()
        self.assertEqual(len(self.requests("shelves")), 2)

    def test_a_mood_answers_with_films_unwatched_first_within_the_time_asked(self):
        self.ss.run()
        self.cat.titles["f1"]["meta"]["runtime"] = 150
        self.cat.titles["f2"]["meta"]["runtime"] = 95
        self.cat.titles["f1"]["releases"] = [{"id": "rf1"}]
        self.cat.titles["f2"]["releases"] = [{"id": "rf2", "hist": {"watched": True}}]
        with open(self.mood_file, "w") as f:
            json.dump([["tmdb-movie-1", 0.12, [10, 40, 80]], ["tmdb-movie-2", 0.09, [5]]], f)
        got = self.ss.mood("Epic battles, under 2 hours")
        self.assertEqual(self.requests("mood")[0]["text"], "Epic battles")                  # the clock isn't for the picture model
        self.assertEqual((got["films"], got["left_out"]), ([], {"watched": 1, "runtime": 1}))
        got = self.ss.mood("epic battles", watched=True)
        self.assertEqual([f["tid"] for f in got["films"]], ["f1", "f2"])
        a = got["films"][0]
        self.assertEqual((a["minutes"], a["watched"], [m["at"] for m in a["why"]]), (150, False, [210, 810, 1610]))
        self.assertTrue(got["films"][1]["watched"])
        self.assertFalse(got["flat"])                                                        # 0.12 is well above the middle film's
        with open(self.mood_file, "w") as f:
            json.dump([["tmdb-movie-1", 0.100, [10]], ["tmdb-movie-2", 0.095, [5]]], f)
        self.assertTrue(self.ss.mood("something cosy", watched=True)["flat"])
        # what the words ask of the picture lane: f2's lane is the brighter one
        self.cat.lanes[self.cat.score_key(self.cat.titles["f2"])]["rows"] = [[200, 200, 200, 900, 80, 0]] * 50
        by = {f["tid"]: f for f in self.ss.mood("something bright", watched=True)["films"]}
        self.assertEqual((by["f2"]["parts"], by["f1"]["parts"]), ({"picture": 0.0, "bright": 1.0}, {"picture": 1.0, "bright": 0.0}))
        with self.assertRaises(ValueError):
            self.ss.mood("   ")

    def test_what_the_subtitles_say_is_heard_counts_towards_a_mood(self):
        self.ss.run()
        self.cat.titles["f1"]["meta"]["runtime"] = self.cat.titles["f2"]["meta"]["runtime"] = 120
        with open(self.mood_file, "w") as f:
            json.dump([["tmdb-movie-1", 0.12, [10]], ["tmdb-movie-2", 0.11, [5]]], f)
        cues = {"tmdb-movie-2": [{"at": 60.0, "sounds": ["rain pattering"], "music": []}, {"at": 90.0, "sounds": ["fire crackling"], "music": []},
                                 {"at": 95.0, "sounds": ["rain pattering"], "music": []}],
                "tmdb-movie-1": [{"at": 30.0, "sounds": ["gunfire"], "music": []}]}
        self.cat.subs = types.SimpleNamespace(heard=lambda k: mood.heard(cues[k]) if k in cues else None)
        got = self.ss.mood("something cosy and rainy", watched=True)
        self.assertEqual([f["tid"] for f in got["films"]], ["f1", "f2"])                    # of two, the likeness leads (mood.py)
        f2 = got["films"][1]
        self.assertEqual((f2["heard"], f2["heard_cues"], f2["parts"]["heard"]), (1.5, [[60, "rain pattering"], [90, "fire crackling"]], 1.0))
        self.assertEqual((got["asked"]["heard"], got["heard_films"]), (True, 2))
        self.assertEqual(self.ss.mood("epic battles", watched=True)["films"][0]["heard_cues"], [[30, "gunfire"]])   # battles: gunfire
        got = self.ss.mood("quiet and sad", watched=True)                                   # nothing heard matches: no part
        self.assertNotIn("heard", got["films"][0]["parts"])
        self.assertFalse(got["asked"]["heard"])
        cues.pop("tmdb-movie-1")                                                             # no SDH subtitles: neither for nor against
        got = self.ss.mood("rain", watched=True)
        self.assertEqual({f["tid"]: f["parts"]["heard"] for f in got["films"]}, {"f1": 0.5, "f2": 1.0})

    def test_the_taste_map_is_made_in_the_round_and_suggests_films_near_the_loved_ones(self):
        self.assertEqual(self.ss.taste()["films"], [])
        self.cat.titles["f3"]["releases"] = [{"id": "rf3"}]
        key3 = self.cat.score_key(self.cat.titles["f3"])
        self.cat.lanes[key3] = {"bars": [3, 3], "rows": [[100, 100, 100, 400, 30, 0]] * 50}
        self.cat.sources["f3"] = ({"id": "rf3"}, {"offsets": list(range(60)), "lengths": [1] * 60, "interval": 20.0, "made": 7}, "/x.pack")
        self.ss.run()
        req = self.requests("taste")[0]
        self.assertEqual((len(req["files"]), req["extra_w"], req["vocab"][0][0]), (3, scenesearch.TASTE_EXTRA_W, "action"))
        self.assertEqual(req["extra"], {})                                              # the stand-in's arcs are too short for a shape
        T = self.new().taste()
        self.assertEqual((len(T["films"]), T["loved"], T["foryou"], T["waiting"]), (3, 0, [], False))
        self.ss.run()
        self.assertEqual(len(self.requests("taste")), 1)                               # nothing changed: not laid out again
        # watched to the end, and sat with twice more: loved, and the unwatched films nearest to it are for you
        self.cat.titles["f1"]["releases"] = [{"id": "rf1", "hist": {"watched": True}}]
        from foyer_lib import playlog
        for _ in range(2):
            playlog.append(self.cat.cfg["data_dir"], {"at": 1, "secs": 3000, "id": "f1", "title": "Film 1", "kind": "film"})
        playlog.append(self.cat.cfg["data_dir"], {"at": 2, "secs": 3000, "id": "f2", "title": "Film 2", "kind": "film", "scene": True})
        T = self.ss.taste()
        by = {f["tid"]: f for f in T["films"]}
        self.assertEqual((by["f1"]["watched"], by["f1"]["plays"], by["f2"]["plays"], T["loved"]), (True, 2, 0, 1))
        self.assertEqual([(f["tid"], f["near"]["tid"]) for f in T["foryou"]], [("f2", "f1"), ("f3", "f1")])
        self.assertEqual(T["groups"][0]["words"], ["action"])
        # a film's story shape arriving lays the map out again
        with open(self.ss.arcs_path("tmdb-movie-1"), "w") as f:
            json.dump({"feeling": [0.01 * (i % 7) for i in range(300)], "pace": [], "n": 300, "made": self.ss.index["films"]["tmdb-movie-1"]["made"],
                       "model": "siglip2"}, f)
        self.assertTrue(self.ss.taste()["waiting"])
        self.ss.run()
        self.assertEqual(len(self.requests("taste")[-1]["extra"]["tmdb-movie-1"]), scenesearch.TASTE_POINTS)

    def test_status_bench_and_not_installed(self):
        self.ss.run()
        st = self.ss.status()
        self.assertEqual((st["installed"], st["films"], st["thumbs"]), (True, 2, 2))
        self.assertEqual(self.ss.bench()["per_s"], 25.0)
        off = self.new(scenesearch_python="/nonexistent/python")
        self.assertFalse(off.installed())
        with self.assertRaisesRegex(scenesearch.SearchError, "isn't installed"):
            off.search("rain")


class OffDisk(Foyer):
    """The vectors' copy on backup_to: only while nothing plays, stopped when a film starts, and fetched back onto a new disk."""

    def setUp(self):
        super().setUp()
        self.remote = os.path.join(self.tmp, "remote")
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        os.symlink(os.path.join(HERE, "fake_rclone.py"), os.path.join(bindir, "rclone"))
        self.rlog = os.path.join(self.tmp, "rclone.log")
        env = mock.patch.dict(os.environ, {"PATH": bindir + os.pathsep + os.environ.get("PATH", ""), "FAKE_RCLONE_LOG": self.rlog})
        env.start()
        self.addCleanup(env.stop)
        self.cat.renderer = mock.Mock(busy=lambda: False)
        self.ss = self.new(backup_to=self.remote)

    def calls(self):
        try:
            with open(self.rlog) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def test_the_index_and_full_vectors_go_and_nothing_else(self):
        self.ss.run()
        self.assertTrue(self.ss.copy_off())
        got = sorted(os.path.relpath(os.path.join(r, n), self.remote + "/scenesearch") for r, _, fs in os.walk(self.remote) for n in fs)
        self.assertEqual(got, ["full/tmdb-movie-1.npy", "full/tmdb-movie-2.npy", "index.json"])
        args = self.calls()[0]
        self.assertIn("--drive-stop-on-upload-limit", args)
        self.assertNotIn("--bwlimit", args)                                   # no ceiling unless asked
        self.assertTrue(self.ss.copy_off())                                   # nothing changed: rclone isn't run again
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.ss.status()["copy"]["to"], self.remote + "/scenesearch")

    def test_a_ceiling_when_asked(self):
        self.ss = self.new(backup_to=self.remote, scenesearch_bwlimit="4M")
        self.ss.run()
        self.ss.copy_off()
        a = self.calls()[0]
        self.assertEqual(a[a.index("--bwlimit") + 1], "4M")

    def test_not_while_a_film_plays_or_the_renderer_reads_one(self):
        self.ss.run()
        self.cat.player.now = {"playing": True}
        self.assertFalse(self.ss.copy_off())
        self.cat.player.now = {"playing": False}
        self.cat.renderer = mock.Mock(busy=lambda: True)
        self.assertFalse(self.ss.copy_off())
        self.assertEqual(self.calls(), [])

    def test_a_film_starting_stops_the_copy(self):
        self.ss.run()
        os.environ["FAKE_RCLONE_SLEEP"] = "30"
        self.addCleanup(os.environ.pop, "FAKE_RCLONE_SLEEP", None)
        threading.Timer(0.5, lambda: self.cat.player.now.update(playing=True)).start()
        import time
        t0 = time.time()
        self.assertFalse(self.ss.copy_off())
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(self.ss.copy["error"], "stopped: a film started")
        self.cat.player.now = {"playing": False}
        os.environ.pop("FAKE_RCLONE_SLEEP")
        self.assertTrue(self.ss.copy_off())                                   # tried again, and done

    def test_rclone_failing_is_said(self):
        self.ss.run()
        os.environ["FAKE_RCLONE_FAIL"] = "Fatal error: upload limit exceeded"
        self.addCleanup(os.environ.pop, "FAKE_RCLONE_FAIL", None)
        self.assertFalse(self.ss.copy_off())
        self.assertIn("upload limit", self.ss.status()["copy"]["error"])

    def test_a_new_disk_gets_its_vectors_back(self):
        self.ss.run()
        self.ss.copy_off()
        shutil.rmtree(os.path.join(self.cat.cfg["data_dir"], "scenesearch"))
        fresh = self.new(backup_to=self.remote)
        self.assertEqual(fresh.index["films"], {})
        self.assertEqual(fresh.restore(), 2)
        self.assertEqual(fresh.status()["films"], 2)                          # searchable again, without embedding
        self.assertEqual(fresh.run(), 0)
        self.assertEqual(len(self.requests("half")), 2)
        n = len(self.calls())
        self.assertTrue(fresh.copy_off())                                     # what came back needn't go up again
        self.assertEqual(len(self.calls()), n)
        self.assertEqual(fresh.restore(), 0)                                  # only onto an empty disk

    def test_nothing_there_yet_is_not_a_problem(self):
        self.assertEqual(self.ss.restore(), 0)
        self.assertIsNone(self.ss.copy["error"])

    def test_without_backup_to_nothing_is_copied(self):
        ss = self.new()
        ss.run()
        self.assertFalse(ss.copy_off())
        self.assertEqual((ss.restore(), self.calls(), ss.status()["copy"]), (0, [], None))


class Routes(unittest.TestCase):
    def test_search_like_status_bench_and_now(self):
        cat = mock.Mock(cfg={"port": 0, "bind": "0.0.0.0"})
        cat.finder.search.return_value = {"moments": []}
        cat.finder.like.return_value = {"moments": []}
        cat.finder.status.return_value = {"installed": True}
        cat.finder.bench.side_effect = scenesearch.SearchError("scene search isn't installed")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cat))
        cat.cfg["port"] = srv.server_port
        handler = srv.RequestHandlerClass = server.make_handler(cat)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))
        import http.client

        def ask(method, path, body=None, **h):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
            c.request(method, path, body=None if body is None else json.dumps(body).encode(), headers=h)
            r = c.getresponse()
            out = (r.status, json.loads(r.read() or b"{}"))
            c.close()
            return out
        self.assertEqual(ask("GET", "/api/scenesearch?q=rain%20on%20a%20window")[0], 200)
        cat.finder.search.assert_called_with("rain on a window")
        self.assertEqual(ask("GET", "/api/scenesearch?like=abc&at=61")[0], 200)
        cat.finder.like.assert_called_with("abc", 61.0)
        self.assertEqual(ask("GET", "/api/scenesearch")[1], {"installed": True})
        self.assertEqual(ask("POST", "/api/scenesearch", {"action": "bench"}, **{"X-Foyer": "1"})[0], 503)
        cat.finder.installed.return_value, cat.player.now = True, {"playing": False}
        self.assertEqual(ask("POST", "/api/scenesearch", {"action": "now"}, **{"X-Foyer": "1"})[1], {"ok": True, "installed": True, "playing": False})
        cat.finder.wake.set.assert_called_once()
        self.assertEqual(ask("POST", "/api/scenesearch", {"action": "nope"}, **{"X-Foyer": "1"})[0], 400)
        cat.finder.rows.return_value = [{"q": "rain", "moments": []}]
        self.assertEqual(ask("GET", "/api/scenesearch?saved=1")[1], {"saved": [{"q": "rain", "moments": []}]})
        cat.finder.keep.return_value = ["rain"]
        with mock.patch.object(handler, "local", lambda h: False):
            self.assertEqual(ask("POST", "/api/scenesearch", {"action": "bench"}, **{"X-Foyer": "1"})[0], 403)
            self.assertEqual(ask("POST", "/api/scenesearch", {"action": "keep", "q": "rain"}, **{"X-Foyer": "1"})[1], {"ok": True, "saved": ["rain"]})
        cat.finder.keep.assert_called_with("rain", True)
        ask("POST", "/api/scenesearch", {"action": "forget", "q": "rain"}, **{"X-Foyer": "1"})
        cat.finder.keep.assert_called_with("rain", False)
        cat.finder.taste.return_value = {"films": [], "foryou": []}
        self.assertEqual(ask("GET", "/api/taste")[1], {"films": [], "foryou": []})
        cat.finder.mood.return_value = {"films": []}
        self.assertEqual(ask("GET", "/api/mood?q=quiet%20and%20sad&watched=1")[1], {"films": []})
        cat.finder.mood.assert_called_with("quiet and sad", watched=True)
        cat.finder.mood.side_effect = ValueError("say what you're in the mood for")
        self.assertEqual(ask("GET", "/api/mood?q=")[0], 400)
        cat.finder.mood.side_effect = scenesearch.SearchError("scene search isn't installed")
        self.assertEqual(ask("GET", "/api/mood?q=x")[0], 503)
        cat.finder.shelves.return_value = {"shelves": [], "few": []}
        self.assertEqual(ask("GET", "/api/shelves")[1], {"shelves": [], "few": []})
        cat.finder.set_places.return_value = ["a lighthouse"]
        self.assertEqual(ask("POST", "/api/shelves", {"action": "places", "places": ["a lighthouse"]}, **{"X-Foyer": "1"})[1], {"ok": True, "places": ["a lighthouse"]})
        cat.finder.set_places.side_effect = ValueError("at most 16 places of your own")
        self.assertEqual(ask("POST", "/api/shelves", {"action": "places", "places": []}, **{"X-Foyer": "1"})[0], 400)
        cat.playback.shelf.return_value = {"n": 3}
        self.assertEqual(ask("POST", "/api/shelves", {"action": "play", "name": "Desert", "job": "j1"}, **{"X-Foyer": "1"})[1], {"n": 3})
        cat.playback.shelf.assert_called_with("Desert", "j1")
        self.assertEqual(ask("POST", "/api/shelves", {"action": "nope"}, **{"X-Foyer": "1"})[0], 400)
        self.assertEqual(ask("POST", "/api/shelves", {"action": "play", "name": "Desert"})[0], 403)       # no X-Foyer header
        self.assertEqual(ask("POST", "/api/scenesearch", {"action": "keep", "q": "rain"})[0], 403)      # no header, no change
        cat.finder.keep.side_effect = ValueError("say what to look for")
        self.assertEqual(ask("POST", "/api/scenesearch", {"action": "keep", "q": ""}, **{"X-Foyer": "1"})[0], 400)


if __name__ == "__main__":
    unittest.main()
