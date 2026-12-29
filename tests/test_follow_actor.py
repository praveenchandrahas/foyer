"""Follow this actor (research only): the films whose cast lists them, their face found in each film's thumbnails against
that film's own cast, and a reel of the stretches they're in. The face helper is the stand-in with the real one's
protocol (tests/fake_faces_helper.py); TMDB is a fake; the thumbnails are a made-up seekthumbs pack."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, faces, follow  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CREDITS = {
    1: {"cast": [{"id": 10, "name": "Ann Lead", "character": "Pilot", "order": 0}, {"id": 12, "name": "Cal Twin", "character": "Double", "order": 1}]},
    2: {"cast": [{"id": 10, "name": "Ann Lead", "character": "Queen", "order": 0}, {"id": 13, "name": "Dee New", "character": "Guard", "order": 1}]},
    3: {"cast": [{"id": 99, "name": "Ann Lead", "character": "Someone else of that name", "order": 0}]},
    4: {"cast": [{"id": 10, "name": "Ann Lead", "character": "Cameo", "order": 0}]},
}


class Tmdb:
    def get(self, path, **kw):
        if path.startswith("/movie/"):
            return CREDITS[int(path.split("/")[2])]
        if path.startswith("/person/"):
            return {"profiles": [{"file_path": f"/p{path.split('/')[2]}.jpg", "vote_count": 1}]}
        return None


class Lanes:
    def __init__(self, packs):
        self.packs = packs

    def source(self, t):
        return self.packs.get(t["id"])


class Cat:
    score_key = staticmethod(catalog.Catalog.score_key)

    def __init__(self, tmp):
        self.cfg = {"data_dir": os.path.join(tmp, "data"), "cache_dir": tmp}
        os.makedirs(self.cfg["data_dir"])
        self.tmdb = Tmdb()
        self.player = mock.Mock(now={"playing": False})
        cast = lambda *names: [{"name": n} for n in names]
        self.titles = {
            "f1": {"id": "f1", "kind": "film", "title": "One", "meta": {"tmdb_id": 1, "title": "One", "year": 2001, "cast": cast("Ann Lead", "Cal Twin")}},
            "f2": {"id": "f2", "kind": "film", "title": "Two", "meta": {"tmdb_id": 2, "title": "Two", "year": 1999, "cast": cast("Ann Lead")}},
            "f3": {"id": "f3", "kind": "film", "title": "Three", "meta": {"tmdb_id": 3, "title": "Three", "year": 2010, "cast": cast("Ann Lead")}},
            "f4": {"id": "f4", "kind": "film", "title": "Four", "meta": {"tmdb_id": 4, "title": "Four", "year": 2015, "cast": cast("Ann Lead")}},
            "f5": {"id": "f5", "kind": "film", "title": "Five", "meta": {"tmdb_id": 5, "title": "Five", "year": 2016, "cast": cast("Bo Other")}},
            "s1": {"id": "s1", "kind": "show", "title": "Series", "meta": {"tmdb_id": 6, "title": "Series", "cast": cast("Ann Lead")}},
        }
        self.lane = None


def pack(tmp, name, n):
    """A seekthumbs pack of n tiny 'thumbnails' (their bytes don't matter to the stand-in helper), one every 20 s."""
    p = os.path.join(tmp, name + ".pack")
    offs, lens = [], []
    with open(p, "wb") as f:
        for i in range(n):
            b = f"thumb {i}".encode()
            offs.append(f.tell())
            lens.append(len(b))
            f.write(b)
    return {"offsets": offs, "lengths": lens, "interval": 20.0, "count": n, "made": 111}, p


def face(pid, score, second=None):
    best = [[pid, score]] + ([[second[0], second[1]]] if second else [])
    return {"box": [0, 0, 40, 40], "det": 0.9, "best": best}


class Pieces(unittest.TestCase):
    def test_hits_close_together_make_one_stretch_strongest_first(self):
        hits = [(100, .5), (120, .5), (140, .6), (600, .45), (2000, .7)]
        got = follow.stretches(hits, 20.0)
        self.assertEqual(got[0], (95, 160, 3, 0.533))
        self.assertEqual(sorted(got[1:]), [(595, 620, 1, 0.45), (1995, 2020, 1, 0.7)])
        long = follow.stretches([(s, .5) for s in range(0, 400, 20)], 20.0)
        self.assertEqual((long[0][0], long[0][1]), (0, follow.MAX_STRETCH_S))
        self.assertEqual(follow.stretches([(5990, .5)], 20.0, dur=6000)[0][:2], (5985, 5999))

    def test_a_thumbnail_counts_only_when_the_actor_is_clearly_the_best_match(self):
        frames = [{"faces": [face(10, .52)]}, {"faces": [face(10, .39)]}, {"faces": [face(10, .52, (12, .49))]},
                  {"faces": [face(12, .7), face(10, .45)]}, None, {"faces": []}, {"faces": [face(13, .8)]}]
        self.assertEqual(follow.counts(frames, 10), [.52, None, None, .45, None, None, None])

    def test_the_reel_keeps_each_films_best_up_to_its_length_in_the_films_order(self):
        films = [{"tid": "a", "title": "A", "year": 2010, "release": "ra", "stretches": [(100, 160, 3, .5), (900, 950, 2, .5), (1500, 1530, 1, .4)]},
                 {"tid": "b", "title": "B", "year": 2001, "release": "rb", "stretches": [(10, 70, 4, .6)]}]
        got = follow.reel(films, total=130)
        self.assertEqual([(x["tid"], x["start"]) for x in got], [("b", 10), ("a", 100)])
        self.assertEqual(len(follow.reel(films)), 3)                      # a film's third stretch is never taken


class Job(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.log = os.path.join(self.tmp, "helper.log")
        self.frames = os.path.join(self.tmp, "frames.json")
        env = mock.patch.dict(os.environ, {"FAKE_FACES_LOG": self.log, "FAKE_FACES": "/nonexistent", "FAKE_FRAMES": self.frames,
                                           "FAKE_FACES_DIE": os.path.join(self.tmp, "die")})
        env.start()
        self.addCleanup(env.stop)
        get = mock.patch.object(faces.urllib.request, "urlopen", side_effect=lambda *a, **k: mock.MagicMock(**{"__enter__.return_value.read.return_value": b"jpg"}))
        get.start()
        self.addCleanup(get.stop)
        cat = self.cat = Cat(self.tmp)
        cat.faces = faces.Faces({"data_dir": cat.cfg["data_dir"], "cache_dir": self.tmp, "faces": True, "faces_top": 0,
                                 "faces_python": sys.executable, "faces_helper": os.path.join(HERE, "fake_faces_helper.py")}, cat)
        self.addCleanup(cat.faces.stop)
        packs = {}
        for tid, n in (("f1", 30), ("f2", 50), ("f4", 10)):
            ix, p = pack(self.tmp, tid, n)
            packs[tid] = ({"id": "r" + tid, "dur": n * 20}, ix, p)
        cat.lane = Lanes(packs)
        self.fo = follow.Follow(cat)
        # the helper's answers, by copy and thumbnail: Ann in f1 at 3, 4, 5 and 20; in f2 at 10 (and a near-tie at 11); never in f4
        self.answers = {"rf1-3.jpg": [face(10, .55)], "rf1-4.jpg": [face(10, .6)], "rf1-5.jpg": [face(10, .5)], "rf1-20.jpg": [face(10, .45)],
                        "rf2-10.jpg": [face(10, .7)], "rf2-11.jpg": [face(10, .5, (13, .48))], "rf4-3.jpg": [face(13, .8)]}
        with open(self.frames, "w") as f:
            json.dump(self.answers, f)

    def run_job(self, **who):
        self.fo.start(**who)
        end = time.time() + 20
        while time.time() < end and self.fo.job["state"] in ("finding", "scanning"):
            time.sleep(0.05)
        return self.fo.job

    def requests(self):
        with open(self.log) as f:
            return [json.loads(x) for x in f]

    def test_from_a_name_the_films_are_confirmed_by_tmdb_and_searched(self):
        j = self.run_job(name="Ann Lead")
        self.assertEqual((j["state"], j["pid"], j["total"], j["done"]), ("done", 10, 3, 3))      # Three's "Ann Lead" is another person
        got = self.fo.result(10)
        by = {f["tid"]: f for f in got["films"]}
        self.assertEqual((by["f1"]["hits"], by["f2"]["hits"], by["f4"]["hits"]), (4, 1, 0))
        self.assertEqual(by["f1"]["stretches"][0][:3], (55, 120, 3))
        self.assertEqual([(x["tid"], x["start"]) for x in got["reel"]], [("f2", 195), ("f1", 55), ("f1", 395)])
        frames = [r for r in self.requests() if r["op"] == "frames"]
        self.assertTrue(all(r["min_h"] == follow.MIN_H for r in frames))
        self.assertEqual(sorted(set(tuple(sorted(r["people"])) for r in frames)), [(10,), (10, 12), (10, 13)])   # each film's own cast
        self.assertFalse(os.listdir(self.tmp + "/data/follow") == [])
        self.assertFalse([d for d in os.listdir(self.tmp) if d.startswith("foyer-follow-")])                     # no thumbnails left behind

    def test_from_a_face_the_pid_is_enough_and_a_second_run_reads_nothing_again(self):
        self.cat.faces.index["titles"]["tmdb-movie-1"] = {"title": "One", "cast": [{"pid": 10, "name": "Ann Lead"}]}
        self.run_job(pid=10)
        n = len([r for r in self.requests() if r["op"] == "frames"])
        j = self.run_job(pid=10, name="Ann Lead")
        self.assertEqual(j["state"], "done")
        self.assertEqual(len([r for r in self.requests() if r["op"] == "frames"]), n)

    def test_a_film_without_thumbnails_is_said(self):
        del self.cat.lane.packs["f4"]
        self.run_job(name="Ann Lead")
        f4 = next(f for f in self.fo.result(10)["films"] if f["tid"] == "f4")
        self.assertEqual((f4["hits"], f4["why"]), (0, "no thumbnails"))

    def test_who_cant_be_told(self):
        for who, msg in (({}, "whom"), ({"name": "Nobody Atall"}, "no film"), ({"pid": 4242}, "isn't in the cast")):
            with self.assertRaisesRegex(ValueError, msg):
                self.fo.who(**who)

    def test_it_waits_for_a_film_and_can_be_stopped(self):
        self.cat.player.now = {"playing": True}
        self.fo.start(name="Ann Lead")
        time.sleep(0.4)
        self.assertEqual(self.fo.job["film"], "waiting for the film to end")
        self.fo.stop()
        self.cat.player.now = {"playing": False}
        end = time.time() + 15
        while time.time() < end and self.fo.job["state"] in ("finding", "scanning"):
            time.sleep(0.05)
        self.assertEqual(self.fo.job["state"], "stopped")

    def test_not_installed_is_refused(self):
        self.cat.faces.python = "/nonexistent/python"
        with self.assertRaisesRegex(ValueError, "isn't installed"):
            self.fo.start(name="Ann Lead")


if __name__ == "__main__":
    unittest.main()
