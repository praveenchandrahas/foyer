"""Booth mode's moments: what stands out in a film against the rest of that same film, from what was measured, so the
booth can count down to the next ones while it plays."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import booth, score, server  # noqa: E402

CH = ["FL", "FR", "TFL", "TFR", "FC", "LFE", "SL", "SR"]


def film(n=3000, ceil=(), sub=(), loud=(), quiet=(), hole=()):
    """A score: a steady bed, the ceiling up in `ceil` (a list of (start, end)), the sub up in `sub`, everything loud at the
    seconds in `loud` after the quiet stretches in `quiet`, and seconds in `hole` missing."""
    rows = {}
    for s in range(n):
        if any(a <= s < b for a, b in hole):
            continue
        base = -70.0 if any(a <= s < b for a, b in quiet) else -30.0
        if s in loud:
            base = -8.0
        c = -30.0 if any(a <= s < b for a, b in ceil) else -60.0
        lfe = -20.0 if any(a <= s < b for a, b in sub) else -55.0
        rows[str(s)] = {"p": [base + 10] * 8, "r": [base, base, c, c, base, lfe, base, base]}
    return {"channels": CH, "rows": rows}


class Moments(unittest.TestCase):
    def test_the_ceiling_and_the_sub_stand_out_against_the_rest_of_the_film(self):
        m = booth.moments(film(ceil=[(100, 110), (2000, 2030)], sub=[(500, 506)]), None)
        self.assertEqual([(x["kind"], x["at"], x["len"]) for x in m], [("ceiling", 100, 10), ("sub", 500, 6), ("ceiling", 2000, 30)])
        self.assertIn("the sub up to", m[1]["text"])

    def test_a_short_flicker_is_no_moment_and_one_missing_second_is_bridged(self):
        m = booth.moments(film(ceil=[(100, 102), (400, 410)], hole=[(405, 406)]), None)
        self.assertEqual([(x["at"], x["len"]) for x in m], [(400, 10)])          # the missing second is inside the stretch

    def test_a_ceiling_that_only_whispers_has_no_moments(self):
        s = film(ceil=[(100, 400)])
        for row in s["rows"].values():
            row["r"][2] = row["r"][3] = min(row["r"][2], -58.0)
        self.assertEqual(booth.moments(s, None), [])

    def test_moments_of_a_kind_close_together_keep_the_strongest(self):
        s = film(ceil=[(100, 106), (120, 140)])
        for k in range(100, 106):
            s["rows"][str(k)]["r"][2] = -10.0
        m = booth.moments(s, None)
        self.assertEqual([(x["at"], x["len"]) for x in m], [(100, 6)])

    def test_a_jump_is_a_rise_after_quiet_but_not_in_sampled_levels(self):
        s = film(quiet=[(990, 1000)], loud={1000})
        m = [x for x in booth.moments(s, None) if x["kind"] == "jump"]
        self.assertEqual([(x["at"], x["label"]) for x in m], [(1000, "Jump")])
        s["sampled"] = True
        self.assertEqual([x for x in booth.moments(s, None) if x["kind"] == "jump"], [])

    def test_a_long_near_black_stretch_is_a_moment_but_the_end_credits_are_not(self):
        lit, black = [120, 120, 120, 400, 30, 5], [5, 5, 5, 20, 2, 95]
        rows = [lit] * 30 + [black] * 4 + [lit] * 30 + [None] + [black] * 2 + [lit] * 40 + [black] * 20
        m = booth.moments(None, {"interval": 20.0, "rows": rows})
        self.assertEqual([(x["kind"], x["at"], x["len"]) for x in m], [("dark", 600, 80)])
        self.assertIn("weak spot", m[0]["text"])

    def test_nothing_measured_is_no_moments(self):
        self.assertEqual(booth.moments(None, None), [])
        self.assertEqual(booth.moments({"rows": {}}, {"interval": 20.0, "rows": []}), [])


class ForTitle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.lanes = {}
        cat = self.cat = mock.Mock()
        cat.cfg = {"data_dir": self.dir}
        cat.titles = {"a" * 12: {"id": "a" * 12, "kind": "film", "title": "Glasswing", "meta": {"title": "Glasswing"}}}
        cat.score_key = lambda t: "k-" + t["id"]
        cat.lane.get = lambda key: self.lanes.get(key)
        cat.lane.path = lambda key: os.path.join(self.dir, "pictures", key + ".json")
        cat.player.now = {"playing": True, "id": "a" * 12, "title": "Glasswing", "pos": 95.5, "dur": 3000, "paused": False, "path": "/secret/path.mkv"}
        self.booth = booth.Booth(cat)

    def save(self, s):
        score.merge(self.dir, "k-" + "a" * 12, "Glasswing", CH, {int(k): v for k, v in s["rows"].items()})

    def test_a_films_moments_and_the_player_now(self):
        self.save(film(ceil=[(100, 110)]))
        got = self.booth.now()
        self.assertEqual(got["now"], {"playing": True, "id": "a" * 12, "title": "Glasswing", "pos": 95.5, "dur": 3000, "paused": False,
                                      "volume": None, "mute": None, "buffering": None})
        self.assertEqual((got["film"]["source"], [x["at"] for x in got["film"]["moments"]]), ("recorded", [100]))
        self.assertIsNone(self.booth.for_title("nosuchtitle"))

    def test_worked_out_again_when_the_score_changes(self):
        self.save(film(ceil=[(100, 110)]))
        self.assertEqual(len(self.booth.for_title("a" * 12)["moments"]), 1)
        p = score.path(self.dir, "k-" + "a" * 12)
        os.remove(p)
        time.sleep(0.01)
        self.save(film(ceil=[(100, 110), (900, 920)]))
        os.utime(p, (time.time() + 5, time.time() + 5))
        self.assertEqual(len(self.booth.for_title("a" * 12)["moments"]), 2)

    def test_nothing_playing_has_no_film(self):
        self.cat.player.now = {"playing": False}
        self.assertEqual(self.booth.now(), {"now": {"playing": False, "id": None, "title": None, "pos": None, "dur": None, "paused": None,
                                                    "volume": None, "mute": None, "buffering": None}})


class Routes(unittest.TestCase):
    def test_the_booth_routes(self):
        cat = mock.Mock(cfg={"port": 0, "bind": "127.0.0.1"})
        cat.booth.now.return_value = {"now": {"playing": False}}
        cat.booth.for_title = lambda tid: {"tid": tid, "moments": []} if tid == "b" * 12 else None
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cat))
        cat.cfg["port"] = srv.server_port
        srv.RequestHandlerClass = server.make_handler(cat)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))
        import http.client
        for path, code in (("/api/booth", 200), ("/api/booth/" + "b" * 12, 200), ("/api/booth/" + "c" * 12, 404)):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
            c.request("GET", path)
            r = c.getresponse()
            json.loads(r.read())
            c.close()
            self.assertEqual(r.status, code, path)


if __name__ == "__main__":
    unittest.main()
