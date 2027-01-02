"""The ticket wall and the room's records: one ticket per showing from the play log, and records worked out in the order
the showings happened, so a ticket knows what it broke at the time."""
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

from foyer_lib import playlog, score, server, tickets  # noqa: E402

CH = ["FL", "FR", "TFL", "TFR", "FC", "LFE", "SL", "SR"]


def at(day, hh, mm=0):
    """A start time, in the time zone the tests run in: 2026-12-<day> hh:mm."""
    return int(time.mktime((2026, 12, day, hh, mm, 0, 0, 0, -1)))


def receipt(sub=None, ceil=None, stalls=0, drops=0):
    room = {"secs": 100}
    if sub is not None:
        room["loudest"] = {n: -20.0 for n in CH}
        room["loudest"].update(LFE=sub, TFL=ceil if ceil is not None else -40.0, TFR=-45.0)
    out = {"via": "file", "stalls": stalls, "room": room}
    if drops is not None:
        out["drops"] = drops
    return out


class Cat:
    def __init__(self, data_dir, titles):
        self.cfg = {"data_dir": data_dir, "port": 0, "bind": "127.0.0.1"}
        self.titles = titles
        self.lanes = {}
        self.lane = mock.Mock(get=lambda key: self.lanes.get(key))

    @staticmethod
    def score_key(t):
        return "k-" + t["id"]


class Wall(unittest.TestCase):
    def setUp(self):
        self.tz = os.environ.get("TZ")
        os.environ["TZ"] = "Asia/Kolkata"
        time.tzset()
        self.addCleanup(self._tz_back)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.titles = {i: {"id": i, "kind": k, "title": n, "meta": {"title": n, "year": y, "imdb_id": f"tt{i}"}} for i, k, n, y in (
            ("a", "film", "Glasswing", 2019), ("b", "film", "Tidewater", 2021), ("c", "film", "Saltwind", 2016),
            ("d", "show", "Lantern Coast", 2022), ("s", "demo", "Atmos demo", 2020))}
        self.cat = Cat(self.dir, self.titles)
        self.wall = tickets.Wall(self.cat)

    def _tz_back(self):
        if self.tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self.tz
        time.tzset()

    def log(self, **rec):
        tid = rec.setdefault("id", "a")
        if tid in self.titles:
            rec.setdefault("kind", self.titles[tid]["kind"])
            rec.setdefault("title", self.titles[tid]["title"])
        rec.setdefault("secs", 7000)
        rec.setdefault("from", 0)
        rec.setdefault("to", rec["secs"])
        playlog.append(self.dir, rec)

    def test_only_showings_get_a_ticket(self):
        self.log(at=at(1, 20), id="a")
        self.log(at=at(1, 23), id="a", secs=400)                # a glance
        self.log(at=at(2, 20), id="a", scene=True, secs=40)     # a scene glanced at
        self.log(at=at(2, 21), id="s")                          # a demo
        self.log(at=at(3, 21), id="d", secs=3300, s=1, e=2)     # an episode is a showing
        w = self.wall.page()
        self.assertEqual([(t["id"], t["no"]) for t in w["tickets"]], [("d", 2), ("a", 1)])
        self.assertEqual((w["total"], w["more"], w["tickets"][0]["s"], w["tickets"][0]["e"]), (2, False, 1, 2))

    def test_records_are_worked_out_in_order_and_the_first_holder_breaks_nothing(self):
        self.log(at=at(1, 20), id="a", secs=6000, receipt=receipt(sub=-6.0, ceil=-18.0))
        self.log(at=at(5, 20), id="b", secs=7200, receipt=receipt(sub=-3.5, ceil=-21.0))
        self.log(at=at(9, 20), id="c", secs=5000, receipt=receipt(sub=-9.0, ceil=-12.0))
        w = self.wall.page()
        by = {t["id"]: t["records"] for t in w["tickets"]}
        self.assertEqual(by["a"], [])
        self.assertEqual(by["b"], ["longest", "sub", "clean"])
        self.assertEqual(by["c"], ["ceiling"])
        rec = {r["id"]: r for r in w["records"]}
        self.assertEqual((rec["sub"]["tid"], rec["sub"]["text"], rec["sub"]["was_text"]), ("b", "-3.5 dBFS", "-6.0 dBFS"))
        self.assertEqual((rec["longest"]["tid"], rec["longest"]["text"]), ("b", "2 h 00 min"))
        self.assertEqual((rec["ceiling"]["tid"], rec["ceiling"]["was"]), ("c", -18.0))

    def test_level_records_need_the_receipts_levels(self):
        self.log(at=at(1, 20), id="a", receipt={"via": "file", "stalls": 0, "drops": 0, "room": {"why": "no levels arrived"}})
        self.log(at=at(2, 20), id="b")                          # from before receipts
        rec = {r["id"]: r for r in self.wall.page()["records"]}
        self.assertIsNone(rec["sub"]["value"])
        self.assertIsNone(rec["ceiling"]["value"])
        self.assertEqual(rec["clean"]["tid"], "a")              # no stalls and no drops, read

    def test_a_clean_showing_needs_mpvs_counts(self):
        self.log(at=at(1, 20), id="a", secs=9000, receipt=receipt(stalls=0, drops=None))     # drops not reported
        self.log(at=at(2, 20), id="b", secs=8000, receipt=receipt(stalls=1, drops=0))
        self.log(at=at(3, 20), id="c", secs=6000, receipt=receipt(stalls=0, drops=0))
        rec = {r["id"]: r for r in self.wall.page()["records"]}
        self.assertEqual(rec["clean"]["tid"], "c")

    def test_evenings_and_late_starts_count_the_small_hours_as_the_night_before(self):
        self.log(at=at(1, 19), id="a", secs=6000)
        self.log(at=at(1, 22), id="b", secs=6000)
        self.log(at=at(2, 1, 30), id="c", secs=5000)            # 1:30 am: still the evening of the 1st
        self.log(at=at(4, 20), id="a", secs=1200)               # too short to count for an evening
        w = self.wall.page()
        rec = {r["id"]: r for r in w["records"]}
        self.assertEqual((rec["evening"]["value"], rec["evening"]["night"]), (3, "2026-12-01"))
        self.assertEqual((rec["late"]["tid"], rec["late"]["text"]), ("c", "1:30 am"))
        self.assertEqual({t["id"]: t["records"] for t in w["tickets"] if t["id"] == "c"}["c"], ["late"])
        self.assertEqual(tickets.night_of(at(2, 4, 59))[0], "2026-12-01")
        self.assertEqual(tickets.night_of(at(2, 5, 0))[0], "2026-12-02")

    def test_a_new_evening_record_is_broken_by_another_evening_only(self):
        self.log(at=at(1, 19), id="a")
        self.log(at=at(1, 22), id="b")
        self.log(at=at(3, 17), id="a")
        self.log(at=at(3, 19), id="b")
        self.log(at=at(3, 21), id="c")
        w = self.wall.page()
        by = {(t["id"], t["at"]): t["records"] for t in w["tickets"]}
        self.assertNotIn("evening", by[("b", at(1, 22))])
        self.assertNotIn("evening", by[("b", at(3, 19))])
        self.assertIn("evening", by[("c", at(3, 21))])
        rec = {r["id"]: r for r in w["records"]}
        self.assertEqual((rec["evening"]["value"], rec["evening"]["was"]), (3, 2))

    def test_busiest_ceiling_comes_from_the_score_over_what_was_watched(self):
        rows = {s: {"p": [-10] * 8, "r": [-30, -30, (-40 if s < 900 else -70), -80, -30, -30, -30, -30], "n": 20} for s in range(0, 1800)}
        score.merge(self.dir, "k-a", "Glasswing", CH, rows)
        self.log(at=at(1, 20), id="a", secs=1200, **{"from": 300, "to": 1500})
        self.log(at=at(2, 20), id="b", secs=1200, **{"from": 0, "to": 1200})        # no score: no value
        self.log(at=at(3, 20), id="a", secs=700, **{"from": 1700, "to": 2400})       # only 100 s recorded there
        rec = {r["id"]: r for r in self.wall.page()["records"]}
        self.assertEqual((rec["busy"]["tid"], rec["busy"]["value"], rec["busy"]["text"]), ("a", 0.5, "50%"))
        self.assertEqual(rec["busy"]["at"], at(1, 20))

    def test_the_barcode_is_the_picture_over_the_watched_stretch(self):
        self.cat.lanes["k-a"] = {"interval": 20.0, "rows": [[200, 10, 10, 500, 40, 0]] * 30 + [None] * 30 + [[10, 10, 200, 300, 30, 0]] * 60}
        self.log(at=at(1, 20), id="a", secs=2400, **{"from": 0, "to": 2400})
        st = self.wall.page()["tickets"][0]["stripes"]
        self.assertEqual(len(st), tickets.STRIPES)
        self.assertEqual((st[0], st[-1]), ("#c80a0a", "#0a0ac8"))
        self.assertIn(None, st)
        self.assertIsNone(tickets.stripes(None, 0, 100))
        self.assertIsNone(tickets.stripes({"interval": 20.0, "rows": [None] * 10}, 0, 200))

    def test_pages_and_a_new_line_is_seen(self):
        for d in range(1, 8):
            self.log(at=at(d, 20), id="abc"[d % 3])
        p1 = self.wall.page(n=3)
        self.assertEqual(([t["no"] for t in p1["tickets"]], p1["more"]), ([7, 6, 5], True))
        p2 = self.wall.page(before=p1["tickets"][-1]["at"], n=3)
        self.assertEqual([t["no"] for t in p2["tickets"]], [4, 3, 2])
        self.log(at=at(9, 20), id="a")
        self.assertEqual(self.wall.page()["total"], 8)

    def test_broken_by_names_a_showings_records(self):
        self.log(at=at(1, 20), id="a", secs=6000)
        self.log(at=at(2, 20), id="b", secs=7000)
        got = self.wall.broken_by(at(2, 20), "b")
        self.assertEqual([(r["id"], r["label"], r["text"]) for r in got], [("longest", "Longest sitting", "1 h 56 min")])
        self.assertEqual(self.wall.broken_by(at(1, 20), "a"), [])
        self.assertEqual(self.wall.broken_by(at(5, 20), "a"), [])

    def test_a_film_played_from_a_scene_gets_a_ticket_but_a_short_one_breaks_no_record(self):
        self.log(at=at(1, 20), id="a", secs=700)
        self.log(at=at(2, 20), id="b", scene=True, secs=90, **{"from": 3000, "to": 3090})
        self.log(at=at(3, 20), id="c", scene=True, secs=5000, **{"from": 2000, "to": 7000})   # on from the scene to the end
        w = self.wall.page()
        by = {t["id"]: t for t in w["tickets"]}
        self.assertEqual([t["id"] for t in w["tickets"]], ["c", "b", "a"])
        self.assertTrue(by["b"]["scene"] and by["c"]["scene"] and not by["a"]["scene"])
        self.assertEqual((by["b"]["records"], by["b"]["showing"]), ([], False))
        self.assertEqual(by["c"]["records"], ["longest"])
        rec = {r["id"]: r for r in w["records"]}
        self.assertEqual((rec["late"]["tid"], rec["longest"]["tid"]), ("a", "c"))   # the 90 s scene holds no record

    def test_a_film_streamed_from_discover_gets_a_ticket_and_its_film_once_it_is_here(self):
        self.log(at=at(1, 20), id=None, kind="stream", title="Far Harbour", imdb="tt999", poster="/p.jpg", secs=1500)
        self.log(at=at(2, 20), id=None, kind="stream", title="Saltwind", imdb="ttc", poster="/q.jpg", secs=1500)
        self.log(at=at(3, 20), id=None, kind="stream", title="Brief", imdb="tt998", secs=180)   # a glance
        self.cat.lanes["k-c"] = {"interval": 20, "rows": [[10, 20, 30, 40]] * 400}
        w = self.wall.page()
        t = {x["title"]: x for x in w["tickets"]}
        self.assertEqual(sorted(t), ["Far Harbour", "Saltwind"])
        self.assertEqual((t["Far Harbour"]["id"], t["Far Harbour"]["streamed"], t["Far Harbour"]["poster"], t["Far Harbour"]["gone"]),
                         (None, True, "/p.jpg", False))
        self.assertEqual((t["Saltwind"]["id"], t["Saltwind"]["kind"], t["Saltwind"]["year"]), ("c", "film", 2016))   # now in the library
        self.assertTrue(t["Saltwind"]["stripes"])
        self.assertEqual({r["id"]: r["tid"] for r in w["records"]}["longest"], None)    # the first holder, not in the library

    def test_a_title_no_longer_in_the_library_keeps_its_ticket(self):
        self.log(at=at(1, 20), id="zz", kind="film", title="Gone Film")
        t = self.wall.page()["tickets"][0]
        self.assertEqual((t["title"], t["gone"]), ("Gone Film", True))


class Route(unittest.TestCase):
    def test_the_page_asks_for_tickets(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cat = mock.Mock(cfg={"port": 0, "bind": "127.0.0.1"})
        cat.wall.page.return_value = {"records": [], "tickets": [], "more": False, "total": 0}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cat))
        cat.cfg["port"] = srv.server_port
        srv.RequestHandlerClass = server.make_handler(cat)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))
        import http.client
        for path, code in (("/api/tickets", 200), ("/api/tickets?before=1765000000", 200), ("/api/tickets?before=soon", 400)):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
            c.request("GET", path)
            r = c.getresponse()
            body = json.loads(r.read())
            c.close()
            self.assertEqual(r.status, code, (path, body))
        self.assertEqual([c.args for c in cat.wall.page.call_args_list], [(None,), (1765000000,)])


if __name__ == "__main__":
    unittest.main()
