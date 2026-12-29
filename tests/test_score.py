"""The score: levels folded into one row per second of film, kept per film, and the receipt of each showing. theater-ctld
here is a stand-in that streams levels as the real one does (a layout line, then frames), or refuses as it does when it
already serves four streams; the player is a stand-in whose position the test moves."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, player, playlog, rig, score  # noqa: E402

STATUS = {"eq": {"switch": "on"}, "dsp": {"profile": "film", "pmode": "auto", "flavours": {"bed": "balanced"}},
          "mpv": {"source": {"why": "5.1 track: bed upmix"}}, "layout": {"name": "5.1.2"}, "live": {"ok": True, "clipped_samples": 7}}


class Ctld(BaseHTTPRequestHandler):
    refuse = False
    idle = False
    peak = [-6.0, -9.0]

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/v1/status":
            body = json.dumps(STATUS).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if Ctld.refuse:
            body = b'{"error": "too many level streams"}'
            self.send_response(429)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            self.wfile.write(b'data: {"layout": ["FL", "FR"], "hz": 20}\n\n')
            for _ in range(400):
                msg = {"ok": True, "t": round(time.time(), 3), "peak": None if Ctld.idle else Ctld.peak, "rms": None if Ctld.idle else [-20.0, -1000.0]}
                self.wfile.write(("data: " + json.dumps(msg) + "\n\n").encode())
                self.wfile.flush()
                time.sleep(0.02)
        except OSError:
            pass


class FakePlayer:
    def __init__(self, path, info):
        self.cur = {"path": path, "info": info}
        self.now = {"playing": False}

    def at(self, pos, **kw):
        self.now = {"playing": True, "path": self.cur["path"], "pos": pos, "at": time.time(), "paused": False,
                    "buffering": False, "volume": 80, "mute": False, **kw}


def wait_for(cond, secs=3.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Folding(unittest.TestCase):
    def test_one_row_per_second_of_film(self):
        f = score.Fold()
        f.add(10, [-6.0, -30.0], [-20.0, -40.0], 80, False)
        f.add(10, [-3.0, -32.0], [-20.0, -40.0], 80, False)
        f.add(10, [-9.0, -1000.0], [-10.0, -1000.0], 75, True)
        f.add(11, [-1.0, -1.0], [-1.0, -1.0])
        f.close()
        r = f.rows[10]
        self.assertEqual((r["p"], r["n"], r["v"], r["m"]), ([-3.0, -30.0], 3, 75, 1))
        self.assertEqual(r["r"][0], -14.0)                           # the mean of the power (-16.7 as a mean of decibels)
        self.assertEqual(sorted(f.rows), [10, 11])

    def test_a_second_already_kept_is_not_taken_again(self):
        f = score.Fold(have={5})
        f.add(5, [-1.0], [-1.0])
        f.add(6, [-10.0], [-10.0])
        f.add(7, [-10.0], [-10.0])
        f.add(6, [0.0], [0.0])                                       # jumped back: the second is kept as it was first heard
        f.close()
        self.assertEqual({s: r["p"] for s, r in f.rows.items()}, {6: [-10.0], 7: [-10.0]})

    def test_rows_are_handed_over_once(self):
        f = score.Fold()
        for s in (1, 2, 3):
            f.add(s, [-1.0], [-1.0])
        self.assertEqual(sorted(f.take(upto=3)), [1, 2])             # the second still being heard stays
        f.close()
        self.assertEqual(sorted(f.take()), [3])
        f.add(1, [0.0], [0.0])
        f.close()
        self.assertEqual(f.take(), {})


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def test_a_later_showing_fills_only_what_is_missing(self):
        score.merge(self.dir, "tmdb-movie-1", "A", ["FL", "FR"], {1: {"p": [-1.0, -2.0], "r": [-9.0, -9.0], "n": 20}})
        score.merge(self.dir, "tmdb-movie-1", "A", ["FL", "FR"], {1: {"p": [0.0, 0.0], "r": [0.0, 0.0], "n": 20},
                                                                   2: {"p": [-3.0, -4.0], "r": [-9.0, -9.0], "n": 20}})
        s = score.load(self.dir, "tmdb-movie-1")
        self.assertEqual((s["rows"]["1"]["p"], s["rows"]["2"]["p"]), ([-1.0, -2.0], [-3.0, -4.0]))
        self.assertEqual(score.seconds(self.dir, "tmdb-movie-1"), {1, 2})

    def test_channels_are_matched_by_name(self):
        score.merge(self.dir, "k", "A", ["FL", "FR"], {1: {"p": [-1.0, -2.0], "r": [-9.0, -8.0], "n": 1}})
        score.merge(self.dir, "k", "A", ["FR", "FL", "FC"], {2: {"p": [-5.0, -6.0, -7.0], "r": [-1.0, -2.0, -3.0], "n": 1}})
        s = score.load(self.dir, "k")
        self.assertEqual((s["channels"], s["rows"]["2"]["p"]), (["FL", "FR", "FC"], [-6.0, -5.0, -7.0]))

    def test_a_damaged_file_is_no_score(self):
        os.makedirs(os.path.join(self.dir, "scores"))
        with open(score.path(self.dir, "k"), "wb") as f:
            f.write(b"not gzip")
        self.assertIsNone(score.load(self.dir, "k"))
        self.assertEqual(score.path(self.dir, "../x/y"), os.path.join(self.dir, "scores", ".._x_y.json.gz"))


class Recording(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Ctld)
        srv.daemon_threads = True
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))
        Ctld.refuse, Ctld.idle, Ctld.peak = False, False, [-6.0, -9.0]
        self.rig = rig.Rig({"rig_url": f"http://127.0.0.1:{srv.server_port}"})
        self.pl = FakePlayer("/lib/a.mkv", {"id": "f1", "kind": "film", "title": "A", "score": "tmdb-movie-1"})
        self.rec = score.Recorder({"data_dir": self.dir}, self.rig, self.pl)

    def play(self, pos):
        self.pl.at(pos)
        self.rec.tick()

    def test_a_showing_is_written_down_by_film_second_and_has_a_receipt(self):
        self.play(100.0)
        self.assertTrue(wait_for(lambda: self.rec.cur and self.rec.cur.frames > 10))
        self.play(200.0)                                             # a jump: the seconds follow the film, not the clock
        self.assertTrue(wait_for(lambda: self.rec.cur.frames > 25))
        self.pl.at(200.5, paused=True)
        time.sleep(0.15)
        n = self.rec.cur.frames
        time.sleep(0.2)
        self.assertEqual(self.rec.cur.frames, n)                     # paused: nothing is taken
        room = self.rec.close("/lib/a.mkv")
        self.assertEqual(room["loudest"], {"FL": -6.0, "FR": -9.0})
        self.assertEqual(room["rig"], {"profile": "film", "mode": "auto", "eq": "on", "flavours": {"bed": "balanced"},
                                       "source": "5.1 track: bed upmix", "layout": "5.1.2"})
        self.assertEqual(room["clipped"], 0)
        s = score.load(self.dir, "tmdb-movie-1")
        secs = sorted(int(k) for k in s["rows"])
        self.assertTrue(set(secs) <= {100, 101, 102, 200, 201, 202}, secs)
        self.assertIn(100, secs)
        self.assertIn(200, secs)
        self.assertEqual(room["secs"], len(secs))
        row = s["rows"][str(secs[0])]
        self.assertEqual((row["p"], row["r"][1], row["v"], s["channels"]), ([-6.0, -9.0], score.FLOOR_DB, 80, ["FL", "FR"]))
        self.assertEqual(len(s["showings"]), 1)
        self.assertIsNone(self.rec.close("/lib/a.mkv"))              # once only

    def test_refused_by_the_daemon_the_receipt_says_so_and_claims_nothing(self):
        Ctld.refuse = True
        self.play(10.0)
        self.assertTrue(wait_for(lambda: self.rec.cur and self.rec.cur.why))
        room = self.rec.close("/lib/a.mkv")
        self.assertEqual(room["why"], "theater-ctld refused another level stream (it serves four at once)")
        self.assertNotIn("loudest", room)
        self.assertEqual(room["secs"], 0)
        self.assertIsNone(score.load(self.dir, "tmdb-movie-1"))

    def test_camilladsp_with_no_levels(self):
        Ctld.idle = True                                             # as the real daemon streams when nothing is being processed
        self.play(10.0)
        self.assertTrue(wait_for(lambda: self.rec.cur and self.rec.cur.why))
        room = self.rec.close("/lib/a.mkv")
        self.assertEqual(room["why"], "CamillaDSP gave no levels (it wasn't processing sound)")
        self.assertNotIn("clipped", room)                            # a count from a DSP that wasn't processing isn't a zero
        s = score.load(self.dir, "tmdb-movie-1")                     # no rows, but the showing says why, for finding out later
        self.assertEqual((s["rows"], s["showings"][0]["frames"], s["showings"][0]["why"]), ({}, 0, room["why"]))
        self.assertGreater(s["showings"][0]["skipped"]["no levels"], 0)

    def test_no_daemon_at_all(self):
        self.rec.rig = rig.Rig({"rig_url": "http://127.0.0.1:9"})
        self.play(10.0)
        self.assertTrue(wait_for(lambda: self.rec.cur and self.rec.cur.why))
        self.assertIn("couldn't be read", self.rec.close("/lib/a.mkv")["why"])
        self.rec.rig = rig.Rig({"rig_url": ""})
        self.play(10.0)
        self.assertTrue(wait_for(lambda: self.rec.cur and self.rec.cur.why))
        self.assertEqual(self.rec.close("/lib/a.mkv")["why"], "the Sound page is off (rig_url is empty in foyer.ini)")

    def test_a_film_that_ends_by_itself_keeps_its_receipt_for_the_play_log(self):
        self.play(50.0)
        self.assertTrue(wait_for(lambda: self.rec.cur and self.rec.cur.frames > 5))
        self.pl.now = {"playing": False}
        self.rec.tick()                                              # the recorder notices first
        self.assertIsNone(self.rec.cur)
        self.assertIn("loudest", self.rec.close("/lib/a.mkv"))       # then the play log asks
        self.assertIsNone(self.rec.close("/lib/a.mkv"))

    def test_intros_and_files_outside_the_library_are_not_recorded(self):
        self.pl.cur["info"] = {"kind": "intro"}
        self.play(5.0)
        self.assertIsNone(self.rec.cur)
        self.pl.cur = {"path": "/elsewhere.mkv", "info": {}}
        self.play(5.0)
        self.assertIsNone(self.rec.cur)


class PlayerReceipt(unittest.TestCase):
    def test_a_wait_after_a_jump_is_not_a_stall(self):
        c = {"seen": 100, "via": "file", "drops": 3}
        player.count_stall(c, True, 1000.0)
        player.count_stall(c, False, 1005.0)                         # five seconds' wait, no jump: a stall
        c["jumped"] = 1010.0
        player.count_stall(c, True, 1010.5)
        player.count_stall(c, False, 1020.0)                         # waiting for the new place after a seek
        player.count_stall(c, True, 1030.0)
        player.count_stall(c, False, 1030.5)                         # half a second: not worth a line
        self.assertEqual(player.receipt(c), {"receipt": {"via": "file", "stalls": 1, "stalled_s": 5, "drops": 3}})

    def test_counts_mpv_did_not_give_are_left_out(self):
        self.assertEqual(player.receipt({"via": "relay"}), {"receipt": {"via": "relay", "stalls": 0}})
        self.assertEqual(player.receipt({}), {})
        c = {"via": "file"}
        player.count_stall(c, True, 1.0)                             # waiting before the film began is starting, not stalling
        self.assertNotIn("waiting", c)


class PlayLog(unittest.TestCase):
    def test_the_receipt_goes_into_the_play_log_line_and_onto_the_film_page(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        name = "Film.One.2001.1080p.BluRay.x264-AAA"
        lib = os.path.join(tmp.name, "lib")
        os.makedirs(os.path.join(lib, name))
        with open(os.path.join(lib, name, name + ".mkv"), "wb") as f:
            f.truncate(400_000_000)
        cfg = dict(config.DEFAULTS)
        cfg.update(library=lib, data_dir=os.path.join(tmp.name, "data"), cache_dir=os.path.join(tmp.name, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=0,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, scores=True,
                   ipc_socket=os.path.join(tmp.name, "none.sock"))
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        cat = catalog.Catalog(cfg)
        cat.rescan()
        p = os.path.join(lib, name, name + ".mkv")
        tid = cat.lookup_path(p)["id"]
        self.assertEqual(cat.lookup_path(p)["score"], tid)          # no TMDB match here: Foyer's own id
        self.assertIsNone(cat.detail(tid)["showing"])
        room = {"secs": 0, "why": "theater-ctld refused another level stream (it serves four at once)"}
        with mock.patch.object(cat.recorder, "close", return_value=room):
            cat.player.on_played({"at": 1_800_000_000, "path": p, "secs": 600, "from": 0, "to": 600, "dur": 9000, "scene": False,
                                  "audio": None, "receipt": {"via": "file", "stalls": 0}})
        (line,) = playlog.read(cfg["data_dir"])
        self.assertEqual(line["receipt"], {"via": "file", "stalls": 0, "room": room})
        shown = cat.detail(tid)["showing"]
        self.assertEqual((shown["sitting"]["receipt"]["room"]["why"], shown["scored"]), (room["why"], 0))


if __name__ == "__main__":
    unittest.main()
