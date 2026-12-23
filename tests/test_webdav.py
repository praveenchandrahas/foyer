"""The WebDAV backup: reading a file the mount can't, through Foyer's own address. A stand-in provider, no network."""
import base64
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, server, webdav  # noqa: E402

DATA = os.urandom(1_500_000)
LOGIN = "Basic " + base64.b64encode(b"me@x:p w").decode()


def serve(handler, test):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.daemon_threads = True
    th = threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True)
    th.start()
    test.addCleanup(lambda: (s.shutdown(), s.server_close(), th.join()))
    return s.server_address[1]


class Provider:
    """A CDN that drops every connection after `cut` bytes, and a WebDAV front (another port) that redirects to it."""
    def __init__(self, test, cut=None):
        me = self
        self.cut, self.cdn_auth, self.dav_auth, self.expired, self.ranges, self.busy = cut, [], [], 0, [], 0

        class Cdn(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                me.cdn_auth.append(self.headers.get("Authorization"))
                a, b = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
                me.ranges.append((a, b))
                if me.expired and b > 0:
                    me.expired -= 1
                    self.send_error(403)
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATA)}")
                self.send_header("Content-Length", str(b - a + 1))
                self.end_headers()
                self.wfile.write(DATA[a:b + 1][:me.cut])
                self.close_connection = True

        cdn = serve(Cdn, test)

        class Dav(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                me.dav_auth.append(self.headers.get("Authorization"))
                if not me.busy and self.path == "/t/Good%20Film%20%282001%29/Good%20Film.mkv":
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{cdn}/d/x?sig=1")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif me.busy or "Busy" in self.path:
                    me.busy = max(0, me.busy - 1)
                    self.send_error(503)
                else:                                      # what Real-Debrid says for a file it lists but has no link for
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
        self.url = f"http://me%40x:p%20w@127.0.0.1:{serve(Dav, test)}/t/"


class Reading(unittest.TestCase):
    P = "/lib/Good Film (2001)/Good Film.mkv"

    def setUp(self):
        for name in ("RETRY_WAITS", "LINK_WAITS", "BUSY_WAITS"):
            p = mock.patch.object(webdav, name, (0, 0))
            p.start()
            self.addCleanup(p.stop)

    def test_drops_are_resumed_and_the_login_stays_with_its_host(self):
        pr = Provider(self, cut=400_000)
        d = webdav.WebDav(pr.url, "/lib")
        self.assertEqual(b"".join(d.read(self.P, 1000, 1_400_000)), DATA[1000:1_400_001])
        self.assertGreater(len(pr.ranges), 3)
        self.assertEqual(set(pr.dav_auth), {LOGIN})
        self.assertEqual(set(pr.cdn_auth), {None})

    def test_an_expired_link_is_renewed(self):
        pr = Provider(self)
        d = webdav.WebDav(pr.url, "/lib")
        d.link(self.P)
        pr.expired = 1
        self.assertEqual(b"".join(d.read(self.P, 5, 99)), DATA[5:100])
        self.assertEqual(len(pr.dav_auth), 2)

    def test_refused_files_and_files_elsewhere(self):
        pr = Provider(self)
        d = webdav.WebDav(pr.url, "/lib")
        self.assertFalse(d.available("/lib/Other/Other.mkv"))
        self.assertFalse(d.available("/elsewhere/Good Film.mkv"))
        with self.assertRaises(webdav.Unavailable) as e:
            list(d.read("/lib/Other/Other.mkv", 0, 9))
        self.assertEqual(str(e.exception), "HTTP 200")
        pr.dav_auth.clear()
        d.available("/lib/Other/Other.mkv")
        self.assertEqual(len(pr.dav_auth), 1)              # a refusal is not asked again, so another copy can start sooner

    def test_a_busy_answer_is_asked_again_twice(self):
        pr = Provider(self)
        d = webdav.WebDav(pr.url, "/lib")
        pr.busy = 2
        self.assertEqual(d.link(self.P)[1], len(DATA))
        pr.dav_auth.clear()
        self.assertFalse(d.available("/lib/Busy/Busy.mkv"))
        self.assertEqual(len(pr.dav_auth), 3)

    def test_a_brief_failure_to_connect_is_tried_again(self):
        pr = Provider(self)
        d = webdav.WebDav(pr.url, "/lib")
        real, calls = d._open, []

        def flaky(url, rng):
            calls.append(url)
            if len(calls) == 1:
                raise ConnectionResetError(104, "Connection reset by peer")
            return real(url, rng)
        with mock.patch.object(d, "_open", flaky):
            self.assertEqual(d.link(self.P)[1], len(DATA))

    def test_it_gives_up_when_nothing_arrives(self):
        pr = Provider(self, cut=0)
        with self.assertRaises(webdav.Unavailable):
            list(webdav.WebDav(pr.url, "/lib").read(self.P, 0, 9))


class Playing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lib = os.path.join(tmp.name, "lib")
        self.path = os.path.join(lib, "Good Film (2001)", "Good Film.mkv")
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "wb") as f:
            f.truncate(400_000_000)
        self.pr = Provider(self, cut=600_000)
        cfg = dict(config.DEFAULTS)
        cfg.update(library=lib, data_dir=tmp.name, cache_dir=tmp.name, extra=[], curated=[], skip=set(), intros=[], intro_skip=[],
                   intro_tests=[], intro_titles=[], rules="", shelf_history="", probe=False, auto_scenes=False, port=0,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, ipc_socket=os.path.join(tmp.name, "s"),
                   webdav_url=self.pr.url, webdav_from="")
        self.cat = catalog.Catalog(cfg)
        self.cat.rescan()
        self.tid, t = next(iter(self.cat.titles.items()))
        self.rel = t["releases"][0]
        self.ran = []
        self.cat.player.launch = lambda args, path, info: self.ran.append((args, path)) or ["mpv"] + args

    def play(self, state, **k):
        with mock.patch.object(self.cat.playback, "mount_state", return_value=state):
            out = self.cat.playback.play(self.tid, **k)
        return out, self.ran[-1]

    def test_a_readable_file_plays_from_the_mount(self):
        out, (args, path) = self.play("ok")
        self.assertEqual((args[-1], path, out["note"]), (self.path, self.path, None))

    def test_a_dead_or_stuck_file_plays_over_webdav_and_keeps_its_history(self):
        for state in ("bad", "slow"):
            out, (args, path) = self.play(state)
            self.assertRegex(args[-1], rf"^http://127\.0\.0\.1:0/dav/{self.rel['id']}/Good%20Film\.mkv$")
            self.assertNotIn("p%20w", " ".join(args))
            self.assertEqual(path, self.path)
            self.assertEqual(self.cat.player._real_path(args[-1]), self.path)
            self.assertIn("WebDAV", out["note"])

    def test_3d_keeps_to_the_mount_and_both_failing_says_so(self):
        with self.assertRaises(ValueError):
            self.play("bad", mode="3d")
        with mock.patch.object(self.cat.dav, "available", return_value=False), self.assertRaises(ValueError):
            self.play("bad")

    def test_the_relay(self):
        s = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        port = self.cat.cfg["port"] = s.server_address[1]
        s.RequestHandlerClass = server.make_handler(self.cat)
        th = threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (s.shutdown(), s.server_close(), th.join()))

        def get(rng=None, rid=self.rel["id"]):
            rq = urllib.request.Request(f"http://127.0.0.1:{port}/dav/{rid}/x.mkv", headers={"Range": rng} if rng else {})
            try:
                with urllib.request.urlopen(rq, timeout=10) as r:
                    return r.status, r.headers.get("Content-Range"), r.read()
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.headers.get("Content-Range"), b""
        n = len(DATA)
        self.assertEqual(get(), (200, None, DATA))
        self.assertEqual(get("bytes=0-"), (206, f"bytes 0-{n - 1}/{n}", DATA))
        self.assertEqual(get("bytes=700000-700009"), (206, f"bytes 700000-700009/{n}", DATA[700000:700010]))
        self.assertEqual(get("bytes=-10"), (206, f"bytes {n - 10}-{n - 1}/{n}", DATA[-10:]))
        self.assertEqual(get(f"bytes={n}-")[:2], (416, f"bytes */{n}"))
        self.assertEqual(get(rid="0" * 12)[0], 404)


class Settings(unittest.TestCase):
    def test_the_address_can_come_from_seekthumbs(self):
        with tempfile.NamedTemporaryFile("w", suffix=".ini") as f:
            f.write("[seekthumbs]\nread_url_base = https://a%40b:c%25@dav.example.com/torrents/\n")
            f.flush()
            d = webdav.from_config({"webdav_url": "", "webdav_from": f.name, "library": "/lib"})
        self.assertEqual((d.origin, d.root), (("https", "dav.example.com", None), "/torrents/"))
        self.assertIsNone(webdav.from_config({"webdav_url": "", "webdav_from": "", "library": "/lib"}))


if __name__ == "__main__":
    unittest.main()
