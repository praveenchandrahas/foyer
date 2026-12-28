"""What the server lets in: other sites can't frame the page or run script in it, a film's bytes go to this computer only,
and a request it refuses can't confuse the one after it."""
import http.client
import os
import re
import socket
import sys
import tempfile
import threading
import types
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, server  # noqa: E402

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


class Served(unittest.TestCase):
    bind = "127.0.0.1"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        lib = os.path.join(root, "lib")
        name = "Film.One.2001.1080p.BluRay.x264-AAA"
        os.makedirs(os.path.join(lib, name))
        with open(os.path.join(lib, name, name + ".mkv"), "wb") as f:
            f.truncate(400_000_000)                        # sparse: takes no space
        cfg = dict(config.DEFAULTS)
        cfg.update(library=lib, data_dir=os.path.join(root, "data"), cache_dir=os.path.join(root, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=0,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, buffer=5.0, bind=self.bind,
                   ipc_socket=os.path.join(root, "none.sock"))
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        self.cat = catalog.Catalog(cfg)
        self.cat.rescan()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cat))
        self.port = cfg["port"] = srv.server_address[1]
        self.handler = srv.RequestHandlerClass = server.make_handler(self.cat)       # now that the port is known
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))

    def ask(self, method, path, body=None, conn=None, **headers):
        c = conn or http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        if not conn:
            self.addCleanup(c.close)
        c.request(method, path, body=body, headers=headers)
        r = c.getresponse()
        return r.status, r, r.read()


class Page(Served):
    def test_no_other_site_can_frame_it_and_only_its_own_files_run(self):
        for path in ("/", "/app.js", "/api/status", "/api/nothing-here"):
            _, r, _ = self.ask("GET", path)
            self.assertEqual(r.getheader("X-Frame-Options"), "DENY", path)
            policy = r.getheader("Content-Security-Policy")
            for part in ("frame-ancestors 'none'", "script-src 'self'", "default-src 'self'", "object-src 'none'", "form-action 'none'"):
                self.assertIn(part, policy, path)
            self.assertNotIn("unsafe-inline'; img", policy.split("script-src")[1][:20])
        self.assertNotIn("'unsafe-inline'", re.search(r"script-src[^;]*", server.POLICY)[0])
        self.assertNotIn("'unsafe-eval'", server.POLICY)

    def test_the_page_keeps_to_that_policy_itself(self):
        """Markup the page builds may carry no script: no on...= attributes, no javascript: links, no script but its files."""
        for name in ("index.html", "app.js", "match.js"):
            with open(os.path.join(WEB, name), encoding="utf-8") as f:
                text = f.read()
            self.assertEqual(re.findall(r"""[\s"'`]on[a-z]+\s*=\s*["'\\$]""", re.sub(r"\.on[a-z]+ =", "", text)), [], name)
            self.assertNotIn("javascript:", text, name)
            self.assertNotRegex(text, r"\beval\(|new Function\(", name)
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html), [])      # every script is a file of its own
        self.assertEqual(re.findall(r"""(?:src|href)=["']https?://""", html), [])   # and nothing comes from another site


class Requests(Served):
    def test_a_refused_request_does_not_leave_its_body_for_the_next_one(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        code, r, _ = self.ask("POST", "/api/watchlist", b'{"id":"x"}', conn=c, **{"Content-Type": "application/json"})    # no X-Foyer
        self.assertEqual((code, r.getheader("Connection")), (403, "close"))
        code, _, body = self.ask("GET", "/api/status", conn=c)          # http.client opens a new connection, as a browser does
        self.assertEqual(code, 200)
        self.assertIn(b'"scan"', body)

    def test_a_length_that_makes_no_sense_is_answered_at_once(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(f"POST /api/rescan HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nX-Foyer: 1\r\nContent-Length: -1\r\n\r\n".encode())
        self.assertTrue(s.recv(200).startswith(b"HTTP/1.1 400"))
        self.assertFalse(self.cat.scan_status["running"])

    def test_insights_are_served(self):
        code, _, body = self.ask("GET", "/api/insights")
        seen = __import__("json").loads(body)
        self.assertEqual((code, seen["library"]["files"], seen["watching"]["log_since"]), (200, 1, None))

    def test_a_page_elsewhere_still_cannot_write(self):
        self.assertEqual(self.ask("POST", "/api/rescan", b"{}", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("GET", "/api/status", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/rescan", b"{}", **{"X-Foyer": "1"})[0], 200)


class OpenedToTheNetwork(Served):
    """`bind` set to the network: browsing is open to it, as the README says. A film's bytes are not."""
    bind = "0.0.0.0"

    def setUp(self):
        super().setUp()
        self.rid = next(iter(self.cat.by_release))
        self.cat.dav = types.SimpleNamespace(link=lambda path, fresh=False: ("x", 11), available=lambda p: True,
                                             read=lambda path, a, b: iter([b"FILM BYTES!"[a:b + 1]]))

    def test_who_counts_as_this_computer(self):
        local = lambda addr: self.handler.local(types.SimpleNamespace(client_address=(addr, 5)))
        self.assertTrue(all(local(a) for a in ("127.0.0.1", "::1", "::ffff:127.0.0.1")))
        self.assertFalse(any(local(a) for a in ("192.168.1.7", "10.0.0.2", "::ffff:192.168.1.7", "fe80::1", "127.0.0.1.evil")))

    def test_the_player_here_gets_the_film_and_nobody_else_does(self):
        code, _, body = self.ask("GET", f"/dav/{self.rid}/film.mkv")
        self.assertEqual((code, body), (200, b"FILM BYTES!"))
        with mock.patch.object(self.handler, "local", lambda h: False):           # the same request from another computer
            code, _, body = self.ask("GET", f"/dav/{self.rid}/film.mkv", Host="192.168.1.5:8686")
            self.assertEqual(code, 403)
            self.assertNotIn(b"FILM", body)
            self.assertEqual(self.ask("GET", "/stream/0123456789ab/x.mkv", Host="192.168.1.5:8686")[0], 403)
            self.assertEqual(self.ask("GET", "/api/status", Host="192.168.1.5:8686")[0], 200)    # browsing is what was opened

    def test_from_this_computer_it_still_answers_to_its_own_names_only(self):
        self.assertEqual(self.ask("GET", "/api/status", Host="evil.example")[0], 403)             # DNS rebinding, as before
        self.assertEqual(self.ask("GET", "/api/status")[0], 200)

    def test_it_also_listens_on_this_computer_when_bind_is_one_network_address(self):
        made = []
        with mock.patch.object(server, "ThreadingHTTPServer", side_effect=lambda addr, h: made.append(addr) or mock.Mock()):
            for bind, want in (("192.168.1.5", ["192.168.1.5", "127.0.0.1"]), ("0.0.0.0", ["0.0.0.0"]), ("127.0.0.1", ["127.0.0.1"])):
                made.clear()
                self.cat.cfg["bind"] = bind
                server.listeners(self.cat)
                self.assertEqual([a for a, _ in made], want)


if __name__ == "__main__":
    unittest.main()
