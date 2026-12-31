"""Where was that: a listening game through Spatial-Lab. The Spatial-Lab here is a stand-in that speaks WebSocket as the
real one does (its Host and Origin checks, an init message, ticks 25 times a second, mute and unmute), and writes down
every message Foyer sends it, so the tests can say what reached the speakers' engine and in what order."""
import base64
import hashlib
import http.client
import json
import math
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import server, where, wsclient  # noqa: E402

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
NAMES = ["FL", "FR", "C", "SL", "SR", "TFL", "TFR"]


def frame(text, op=0x1):
    data = text.encode() if isinstance(text, str) else text
    n = len(data)
    head = bytes([0x80 | op]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack("!H", n) if n < 65536 else bytes([127]) + struct.pack("!Q", n))
    return head + data


class FakeLab:
    """A Spatial-Lab socket on 127.0.0.1: one client at a time, its messages kept in `got`."""

    def __init__(self, muted=True, params=None):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.got, self.muted, self.reason = [], muted, "the page was closed"
        self.params = params or {"mode": "object", "law": "vbap", "src": "file", "burst_on_ms": 0.0, "burst_off_ms": 300.0, "spread_deg": 10.0,
                                 "master_db": -46.0, "spk": {n: {"mute": n == "SR"} for n in NAMES}}
        self.conn, self.alive, self.headers = None, True, {}
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while self.alive:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        buf = b""
        while b"\r\n\r\n" not in buf:
            got = c.recv(4096)
            if not got:
                return
            buf += got
        head = buf.split(b"\r\n\r\n")[0].decode().split("\r\n")
        h = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in head[1:])}
        self.headers = h
        if h.get("host") != f"127.0.0.1:{self.port}" or h.get("origin") != f"http://127.0.0.1:{self.port}":
            c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            c.close()
            return
        acc = base64.b64encode(hashlib.sha1((h["sec-websocket-key"] + GUID).encode()).digest()).decode()
        c.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n".encode())
        self.conn = c
        init = {"t": "init", "backend": "null", "out": {"route": "through"}, "cfg": {"ceiling_db": -40.0, "fade_in_s": 0.01},
                "layout": {"name": "author-5.1.2", "room": {"x": [-1.5, 1.5], "y": [-0.3, 2.7], "z": [-0.6, 2.1]},
                           "speakers": [{"name": n, "role": "bed", "pos": [0, 1, 0]} for n in NAMES] + [{"name": "LFE", "role": "sub", "pos": None}]},
                "snap": {"params": self.params, "pos": [0.0, 1.5, 0.2], "muted": self.muted, "mute_reason": self.reason}}
        c.sendall(frame(json.dumps(init)))
        threading.Thread(target=self._ticks, args=(c,), daemon=True).start()
        try:
            while True:
                b0, b1 = self._read(c, 2)
                n = b1 & 0x7F
                if n == 126:
                    n = struct.unpack("!H", self._read(c, 2))[0]
                mask = self._read(c, 4)
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(self._read(c, n)))
                if b0 & 0x0F == 0x8:
                    self.got.append({"closed": True})
                    break
                d = json.loads(data)
                self.got.append(d)
                if d.get("t") == "cmd" and d.get("c") == "unmute":
                    self.muted, self.reason = False, ""
                elif d.get("t") == "cmd" and d.get("c") == "mute":
                    self.muted, self.reason = True, "user"
        except (OSError, ValueError):
            pass
        finally:
            c.close()

    @staticmethod
    def _read(c, n):
        out = b""
        while len(out) < n:
            got = c.recv(n - len(out))
            if not got:
                raise OSError("closed")
            out += got
        return out

    def _ticks(self, c):
        while self.alive:
            try:
                c.sendall(frame(json.dumps({"t": "tick", "s": {"muted": self.muted, "mute_reason": self.reason}})))
            except OSError:
                return
            time.sleep(0.02)

    def sent(self, t=None, c=None):
        return [d for d in self.got if (t is None or d.get("t") == t) and (c is None or d.get("c") == c)]

    def close(self):
        self.alive = False
        try:
            self.srv.close()
        except OSError:
            pass
        if self.conn:
            try:
                self.conn.shutdown(socket.SHUT_RDWR)
                self.conn.close()
            except OSError:
                pass


def wait(test, s=3.0):
    end = time.time() + s
    while time.time() < end:
        if test():
            return True
        time.sleep(0.01)
    return False


class Geometry(unittest.TestCase):
    def test_directions_and_how_far_off(self):
        self.assertEqual(where.angle(0, 0, 0, 0), 0.0)
        self.assertEqual(where.angle(0, 0, 90, 0), 90.0)
        self.assertEqual(where.angle(30, 0, 30, 90), 90.0)
        x, y, z = where.unit(90, 0)                   # positive azimuth is to the left
        self.assertLess(x, -0.99)
        self.assertTrue(where.mirrored(30, 150))       # front left heard as back left
        self.assertTrue(where.mirrored(-10, -170))
        self.assertFalse(where.mirrored(30, 40))
        self.assertFalse(where.mirrored(90, 90))       # straight to the side: no front or back to mix up

    def test_a_sound_stays_inside_the_room(self):
        room = {"x": [-1.5, 1.5], "y": [-0.3, 2.7], "z": [-0.6, 2.1]}
        self.assertAlmostEqual(where.reach(where.unit(180, 0), room), 0.3, places=3)    # the back wall is close
        self.assertAlmostEqual(where.reach(where.unit(0, 90), room), 2.1, places=3)

    def test_targets_are_spread_and_never_twice_the_same(self):
        import random
        t = where.targets(16, random.Random(3))
        self.assertEqual(len(set(t)), 16)
        self.assertTrue(all(-180 <= a <= 180 and 0 <= e <= 85 for a, e in t))
        self.assertGreater(len({where.sector(a) for a, _ in t}), 4)

    def test_the_map_groups_answers_by_where_the_sound_was(self):
        h = where.heat([{"rounds": [{"az": 0, "el": 0, "err": 10}, {"az": 5, "el": 10, "err": 30}, {"az": 170, "el": 60, "err": 80},
                                    {"az": 100, "el": 0, "err": None}]}])
        self.assertEqual(h["n"], 3)
        self.assertEqual({(c["sector"], c["high"]): (c["n"], c["mean"]) for c in h["cells"]}, {("front", False): (2, 20.0), ("back", True): (1, 80.0)})


class Client(unittest.TestCase):
    def test_the_handshake_says_who_it_is_and_messages_go_both_ways(self):
        lab = FakeLab()
        self.addCleanup(lab.close)
        ws = wsclient.Ws("127.0.0.1", lab.port, "/ws", origin=f"http://127.0.0.1:{lab.port}")
        self.addCleanup(ws.close)
        self.assertEqual(json.loads(ws.recv())["t"], "init")
        ws.send({"t": "hb"})
        self.assertTrue(wait(lambda: lab.sent("hb")))
        with self.assertRaises(wsclient.WsError):
            wsclient.Ws("127.0.0.1", lab.port, "/ws", origin="http://evil.example")


class Game(unittest.TestCase):
    def setUp(self):
        for k, v in (("PLAY_S", 0.08), ("SETTLE_S", 0.01), ("FADE_WAIT_S", 0.05), ("HB_S", 0.03), ("PAGE_S", 0.4)):
            p = mock.patch.object(where, k, v)
            p.start()
            self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.lab = FakeLab()
        self.addCleanup(self.lab.close)
        cat = self.cat = mock.Mock()
        cat.cfg = {"data_dir": self.dir}
        cat.lab.port = self.lab.port
        cat.lab.status.return_value = {"on": True, "running": True, "playing": False}
        cat.player.running.return_value = False
        self.game = where.Game(cat)
        self.addCleanup(self.game.stop)

    def keep_page(self):
        stop = threading.Event()
        threading.Thread(target=lambda: [self.game.touch() or time.sleep(0.05) for _ in iter(lambda: stop.is_set(), True)], daemon=True).start()
        self.addCleanup(stop.set)

    def listening(self):
        self.assertTrue(wait(lambda: self.game.state == "listening"), self.game.state)

    def test_a_game_from_start_to_end_and_what_reached_the_lab(self):
        self.keep_page()
        v = self.game.start(8)
        self.assertEqual((v["state"], v["round"], v["rounds"], v["shown"]), ("starting", 1, 8, []))
        self.listening()
        first = [d for d in self.lab.got if d.get("t") != "hb"][:4]
        self.assertEqual(first[0], {"t": "set", "patch": {"spk": {n: {"mute": True} for n in NAMES}}})         # every speaker muted first ...
        self.assertEqual((first[1]["patch"]["src"], first[1]["patch"]["burst_on_ms"]), ("pink", where.BURST_ON))
        self.assertEqual([first[2], first[3]], [{"t": "cmd", "c": "stop_motion"}, {"t": "cmd", "c": "unmute"}])  # ... before the lab unmutes
        sound = [d for d in self.lab.got if d.get("t") in ("set", "pos")][2:]
        self.assertEqual([("pos" if d["t"] == "pos" else all(x["mute"] for x in d["patch"]["spk"].values())) for d in sound][:4], [True, "pos", False, True])
        r = self.game.rounds[0]
        p = next(d["p"] for d in sound if d["t"] == "pos")
        self.assertAlmostEqual(math.degrees(math.atan2(-p[0], p[1])), r["az"], delta=0.5)        # where it played is where the round says
        self.assertLessEqual(math.dist(p, (0, 0, 0)), where.SOUND_R + 0.002)                      # rounded to the millimetre
        v = self.game.view()
        self.assertNotIn("az", json.dumps(v["shown"]))                                          # the page doesn't know yet
        v = self.game.answer(r["az"], r["el"])
        self.assertEqual((v["state"], v["shown"][0]["err"]), ("shown", 0.0))
        for k in range(1, 8):
            self.game.next()
            self.listening()
            rr = self.game.rounds[k]
            self.game.answer(((rr["az"] + 200) % 360) - 180, rr["el"])
        v = self.game.next()
        self.assertEqual((v["state"], v["summary"]["n"]), ("over", 8))
        self.assertTrue(wait(lambda: {"closed": True} in self.lab.got))
        tail = [d for d in self.lab.got if d.get("t") != "hb"][-4:]
        self.assertEqual(tail[0], {"t": "cmd", "c": "mute"})
        self.assertEqual(tail[1]["patch"], {"mode": "object", "law": "vbap", "src": "file", "burst_on_ms": 0.0, "burst_off_ms": 300.0, "spread_deg": 10.0,
                                             "spk": {n: {"mute": n == "SR"} for n in NAMES}})       # put back as it was
        self.assertEqual(tail[2], {"t": "pos", "p": [0.0, 1.5, 0.2]})
        with open(os.path.join(self.dir, "where.jsonl")) as f:
            rec = json.loads(f.read())
        self.assertEqual((len(rec["rounds"]), rec["ended"], rec["lab"]["ceiling_db"]), (8, "finished", -40.0))
        self.assertEqual(self.game.history()["map"]["n"], 8)

    def test_foyer_never_sets_the_labs_level_or_ceiling(self):
        self.keep_page()
        self.game.start(8)
        self.listening()
        self.game.replay()
        self.listening()
        self.game.stop()
        sets = json.dumps(self.lab.sent("set"))
        self.assertNotIn("master_db", sets)
        self.assertFalse([d for d in self.lab.got if d.get("t") == "cmd" and d.get("c") not in ("unmute", "mute", "stop_motion")])

    def test_the_page_going_quiet_mutes_the_lab(self):
        self.game.start(8)
        self.assertTrue(wait(lambda: self.game.state == "over", 3))
        self.assertIn("stopped answering", self.game.why)
        self.assertTrue(wait(lambda: self.lab.sent("cmd", "mute")))     # the lab reads it on its own thread
        self.assertTrue(wait(lambda: self.lab.muted))

    def test_the_player_opening_mutes_the_lab(self):
        self.keep_page()
        self.game.start(8)
        self.listening()
        self.cat.player.running.return_value = True
        self.assertTrue(wait(lambda: self.game.state == "over"))
        self.assertIn("player opened", self.game.why)
        self.assertTrue(wait(lambda: self.lab.muted))                   # the lab reads the mute on its own thread

    def test_the_lab_muting_itself_ends_the_game(self):
        self.keep_page()
        self.game.start(8)
        self.listening()
        self.lab.muted, self.lab.reason = True, "panic"
        self.assertTrue(wait(lambda: self.game.state == "over"))
        self.assertIn("panic", self.game.why)

    def test_the_lab_going_away_ends_the_game(self):
        self.keep_page()
        self.game.start(8)
        self.listening()
        self.lab.conn.shutdown(socket.SHUT_RDWR)
        self.assertTrue(wait(lambda: self.game.state == "over"))
        self.assertIn("Spatial-Lab", self.game.why)

    def test_what_is_refused(self):
        self.cat.lab.status.return_value = {"on": True, "running": False}
        with self.assertRaisesRegex(ValueError, "isn't running"):
            self.game.start(8)
        self.cat.lab.status.return_value = {"on": True, "running": True}
        self.cat.player.running.return_value = True
        with self.assertRaisesRegex(ValueError, "player is open"):
            self.game.start(8)
        self.cat.player.running.return_value = False
        with self.assertRaisesRegex(ValueError, "rounds"):
            self.game.start(7)
        for call in (lambda: self.game.answer(0, 0), self.game.replay, self.game.next):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(self.lab.got, [])
        self.keep_page()
        self.game.start(8)
        self.listening()
        with self.assertRaisesRegex(ValueError, "already on"):
            self.game.start(8)
        with self.assertRaisesRegex(ValueError, "azimuth"):
            self.game.answer(0, -10)
        self.game.replay()
        self.listening()
        self.game.replay()
        self.listening()
        with self.assertRaisesRegex(ValueError, "at most"):
            self.game.replay()


class Routes(unittest.TestCase):
    def setUp(self):
        cat = self.cat = mock.Mock(cfg={"port": 0, "bind": "0.0.0.0"})
        cat.game.view.return_value = {"state": "idle"}
        cat.game.history.return_value = {"games": [], "map": {"n": 0, "cells": []}}
        cat.lab.status.return_value = {"on": True, "running": True}
        cat.game.start.side_effect = ValueError("Spatial-Lab isn't running")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cat))
        cat.cfg["port"] = self.me = srv.server_port
        self.handler = srv.RequestHandlerClass = server.make_handler(cat)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.me, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, body=None if body is None else json.dumps(body).encode(), headers=headers)
        r = c.getresponse()
        return r.status, json.loads(r.read() or b"{}")

    def test_the_game_is_for_this_computer_and_its_poll_keeps_it_going(self):
        code, j = self.ask("GET", "/api/where")
        self.assertEqual((code, j["state"], j["lab_status"]["running"]), (200, "idle", True))
        self.assertEqual(self.cat.game.touch.call_count, 1)
        self.assertEqual(self.ask("POST", "/api/where", {"action": "start", "rounds": 8}, **{"X-Foyer": "1"})[0], 409)
        self.assertEqual(self.ask("POST", "/api/where", {"action": "volume"}, **{"X-Foyer": "1"})[0], 400)
        self.assertEqual(self.ask("POST", "/api/where", {"action": "stop"})[0], 403)                  # no X-Foyer
        with mock.patch.object(self.handler, "local", lambda h: False):
            self.assertEqual(self.ask("GET", "/api/where")[0], 403)
            self.assertEqual(self.ask("POST", "/api/where", {"action": "stop"}, **{"X-Foyer": "1"})[0], 403)


if __name__ == "__main__":
    unittest.main()
