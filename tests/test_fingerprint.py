import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import autoscene, fingerprint as F  # noqa: E402


def film(n, seed):
    rnd = random.Random(seed)
    return [rnd.getrandbits(64) for _ in range(n)]


def near(h, rnd, bits=3):
    """The same picture after a different encode: a few bits flipped."""
    for _ in range(bits):
        h ^= 1 << rnd.randrange(64)
    return h


class Align(unittest.TestCase):
    def setUp(self):
        self.ref = {"step": 20.0, "h": film(450, 1)}
        rnd = random.Random(2)
        h = [near(x, rnd) if x is not None else None for x in self.ref["h"]]
        h[40:44] = [None] * 4                                         # a fade to black
        # an extended edition: 7 minutes of new footage after 50 minutes, 2 minutes cut after 100
        self.ext = {"step": 20.0, "h": h[:150] + film(21, 3) + h[150:300] + h[306:]}

    def truth(self, p):
        if p < 3000:
            return p
        if p < 6000:
            return p + 420
        return None if p < 6120 else p + 300

    def test_places_scenes_across_inserts_and_cuts(self):
        for p in range(400, 8600, 400):
            t = self.truth(p)
            if t is None:
                continue
            a = F.align(F.signature(self.ref, p), self.ext)
            self.assertIsNotNone(a, p)
            self.assertLessEqual(abs(a["pos"] - t), 10, p)

    def test_unrelated_film_is_rejected(self):
        other = {"step": 20.0, "h": film(450, 9)}
        for p in range(400, 8600, 800):
            self.assertIsNone(F.align(F.signature(self.ref, p), other))

    def test_pack_round_trip(self):
        sig = F.signature(self.ext, 900)                   # spans the blank frames
        s = F.pack(sig, 20.0)
        self.assertIn("-" * 16, s)
        self.assertEqual(F.unpack(s), sig)
        self.assertIsNone(F.unpack("garbage"))

    def test_map_time(self):
        self.assertAlmostEqual(F.map_time(self.ref, 7000, self.ext), 7300, delta=10)


class ScenebookWithFingerprints(unittest.TestCase):
    def rec(self, dur):
        rel = {"id": "r1", "path": "/x.mkv", "dur": dur}
        return {"id": "t", "kind": "film", "meta": {"tmdb_id": 1}, "releases": [rel]}, rel

    def test_other_cut_is_placed_only_by_fingerprint(self):
        book = {"movie:1": {"dur": 10000, "scenes": [{"name": "A", "pos": 1000, "fp": "x"}, {"name": "B", "pos": 5000}]}}
        rec, rel = self.rec(11500)                                # 15 % longer: too far to stretch
        self.assertIsNone(autoscene.match_scenebook(book, rec, rel=rel))
        out = autoscene.match_scenebook(book, rec, rel=rel, align=lambda fp, est: 1420.0)
        self.assertEqual([(s["name"], s["pos"], s["aligned"], s["needs_refine"]) for s in out], [("A", 1420.0, True, False)])

    def test_same_length_copy_may_only_move_a_little(self):
        book = {"movie:1": {"dur": 10000, "scenes": [{"name": "A", "pos": 1000, "fp": "x"}, {"name": "B", "pos": 5000, "fp": "y"}]}}
        rec, rel = self.rec(10010)
        out = autoscene.match_scenebook(book, rec, rel=rel, align=lambda fp, est: est + (12 if fp == "x" else 900))
        self.assertEqual([s["pos"] for s in out], [1012.0, 5000.0])


if __name__ == "__main__":
    unittest.main()
