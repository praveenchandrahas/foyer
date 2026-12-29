"""Spatial-Lab from the room page: Foyer starts it, says how it is, and stops only one it started. The Spatial-Lab here is a
stand-in that keeps the real one's rules: `serve --port N`, an /api/state that answers to its own name only, and a way
to give up at once with a message, as the real one does without its audio output."""
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import lab, server  # noqa: E402
from foyer_lib.player import alive  # noqa: E402

FAKE = r'''
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
assert sys.argv[1] == "serve" and sys.argv[2] == "--port", sys.argv
port = int(sys.argv[3])
if os.environ.get("FAKE_LAB_FAILS"):
    print("Spatial-Lab 0.1.1", file=sys.stderr)
    print("spatial-lab: cannot start audio output: the USB sink is not present", file=sys.stderr)
    sys.exit(1)
STATE = {"t": "init", "backend": "null", "can_route": False, "layout": {"name": "author-5.1.2"}, "cfg": {"ceiling_db": -40.0, "fade_in_s": 3.0},
         "out": {"backend": "null", "route": "through", "alive": True, "warnings": ["mpv is playing; stop it, or both will play together"]},
         "snap": {"muted": True, "ceiling_db": -40.0}}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        ok = self.headers.get("Host") == f"127.0.0.1:{port}" and self.path == "/api/state"
        body = json.dumps(STATE if ok else {"error": "unexpected Host header"}).encode()
        self.send_response(200 if ok else 403)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
HTTPServer(("127.0.0.1", port), H).serve_forever()
'''


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(test, seconds=8):
    until = time.time() + seconds
    while time.time() < until:
        if test():
            return True
        time.sleep(0.05)
    return False


class Bench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.fake = os.path.join(tmp.name, "fake_lab.py")
        with open(self.fake, "w") as f:
            f.write(FAKE)
        self.port = free_port()
        self.player = mock.Mock()
        self.player.running.return_value = False
        self.lab = self.new()
        self.addCleanup(self.sweep)

    def new(self, **over):
        cfg = {"lab_url": f"http://127.0.0.1:{self.port}", "lab_cmd": f"{sys.executable} {self.fake}", "cache_dir": self.dir, **over}
        return lab.Lab(cfg, self.player)

    def sweep(self):
        for it in (self.lab, getattr(self, "again", None)):
            if it is not None and it._pid() is not None:
                it.stop()

    def outside(self):
        """A Spatial-Lab started in a terminal, not from Foyer."""
        p = subprocess.Popen([sys.executable, self.fake, "serve", "--port", str(self.port)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        self.assertTrue(wait(lambda: self.lab._state() is not None))
        return p


class Asking(Bench):
    def test_nothing_running_is_said_not_raised(self):
        s = self.lab.status()
        self.assertEqual((s["on"], s["installed"], s["running"], s["ours"], s["playing"], s["page"]), (True, True, False, False, False, f"http://127.0.0.1:{self.port}/"))

    def test_a_command_that_is_not_there(self):
        gone = self.new(lab_cmd="no-such-spatial-lab")
        self.assertEqual((gone.status()["installed"], gone.status()["command"]), (False, "no-such-spatial-lab"))
        with self.assertRaisesRegex(lab.LabError, "wasn't found"):
            gone.start()

    def test_only_this_computers_lab_is_ever_asked(self):
        for url in ("", "http://192.168.1.9:8780", "https://127.0.0.1:8780", "http://example.com:8780"):
            off = self.new(lab_url=url)
            self.assertEqual(off.status(), {"on": False}, url)
            with self.assertRaisesRegex(lab.LabError, "lab_url"):
                off.start()

    def test_something_else_at_that_address_is_not_spatial_lab(self):
        from http.server import BaseHTTPRequestHandler

        class Other(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        srv = ThreadingHTTPServer(("127.0.0.1", self.port), Other)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))
        self.assertEqual(self.lab.status()["running"], False)


class StartingAndStopping(Bench):
    def test_start_says_how_it_is_and_stop_ends_it(self):
        s = self.lab.start()
        pid = self.lab.proc.pid
        self.assertEqual((s["running"], s["ours"], s["backend"], s["route"], s["muted"], s["ceiling_db"], s["layout"]),
                         (True, True, "null", "through", True, -40.0, "author-5.1.2"))
        self.assertEqual(s["warnings"], ["mpv is playing; stop it, or both will play together"])
        with open(os.path.join(self.dir, "lab.pid")) as f:
            self.assertEqual(int(f.read()), pid)
        with self.assertRaisesRegex(lab.LabError, "already running"):
            self.lab.start()
        s = self.lab.stop()
        self.assertEqual((s["running"], s["ours"]), (False, False))
        self.assertFalse(alive(pid))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "lab.pid")))
        with self.assertRaisesRegex(lab.LabError, "isn't running"):
            self.lab.stop()

    def test_not_started_while_the_player_is_open(self):
        self.player.running.return_value = True
        self.assertEqual(self.lab.status()["playing"], True)
        with self.assertRaisesRegex(lab.LabError, "stop the film first"):
            self.lab.start()
        self.assertIsNone(self.lab.proc)
        self.assertIsNone(self.lab._state())

    def test_one_that_gives_up_says_what_it_said(self):
        with mock.patch.dict(os.environ, {"FAKE_LAB_FAILS": "1"}):
            with self.assertRaisesRegex(lab.LabError, "stopped as it started: spatial-lab: cannot start audio output: the USB sink is not present"):
                self.lab.start()
        self.assertEqual((self.lab.proc, self.lab.status()["running"]), (None, False))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "lab.pid")))

    def test_one_started_elsewhere_is_shown_and_left_alone(self):
        p = self.outside()
        s = self.lab.status()
        self.assertEqual((s["running"], s["ours"]), (True, False))
        with self.assertRaisesRegex(lab.LabError, "wasn't started from Foyer"):
            self.lab.stop()
        self.assertIsNone(p.poll())

    def test_a_restarted_foyer_still_knows_the_one_it_started(self):
        self.lab.start()
        pid = self.lab.proc.pid
        self.again = self.new()                                 # as after `foyer restart`: no handle, only lab.pid
        self.assertEqual((self.again.status()["running"], self.again.status()["ours"]), (True, True))
        self.again.stop()
        self.assertTrue(wait(lambda: self.lab.proc.poll() is not None))
        self.assertFalse(alive(pid))

    def test_a_pid_that_went_to_something_else_is_never_stopped(self):
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        with open(os.path.join(self.dir, "lab.pid"), "w") as f:
            f.write(str(other.pid))
        self.assertEqual(self.lab.status()["ours"], False)
        with self.assertRaisesRegex(lab.LabError, "isn't running"):
            self.lab.stop()
        self.assertIsNone(other.poll())
        self.assertFalse(os.path.exists(os.path.join(self.dir, "lab.pid")))


class Routes(Bench):
    """Foyer's own routes for it: for this computer only, and a start or stop needs the X-Foyer header like any change."""
    def setUp(self):
        super().setUp()
        cat = mock.Mock(cfg={"port": 0, "bind": "0.0.0.0"}, lab=self.lab)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cat))
        cat.cfg["port"] = self.me = srv.server_port
        self.handler = srv.RequestHandlerClass = server.make_handler(cat)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.me, timeout=20)
        self.addCleanup(c.close)
        c.request(method, path, body=None if body is None else json.dumps(body).encode(), headers=headers)
        r = c.getresponse()
        return r.status, json.loads(r.read() or b"{}")

    def test_status_start_and_stop_from_this_computer(self):
        self.assertEqual(self.ask("GET", "/api/lab")[1]["running"], False)
        code, j = self.ask("POST", "/api/lab", {"action": "start"}, **{"X-Foyer": "1"})
        self.assertEqual((code, j["ok"], j["running"], j["ours"]), (200, True, True, True))
        code, j = self.ask("POST", "/api/lab", {"action": "start"}, **{"X-Foyer": "1"})
        self.assertEqual((code, j["ok"]), (409, False))
        self.assertIn("already running", j["error"])
        code, j = self.ask("POST", "/api/lab", {"action": "stop"}, **{"X-Foyer": "1"})
        self.assertEqual((code, j["running"]), (200, False))

    def test_a_start_needs_the_header_and_a_known_action(self):
        self.assertEqual(self.ask("POST", "/api/lab", {"action": "start"})[0], 403)
        self.assertEqual(self.ask("POST", "/api/lab", {"action": "set-ceiling", "db": 0}, **{"X-Foyer": "1"})[0], 400)
        self.assertIsNone(self.lab.proc)

    def test_another_computer_is_refused(self):
        with mock.patch.object(self.handler, "local", lambda h: False):
            self.assertEqual(self.ask("GET", "/api/lab")[0], 403)
            self.assertEqual(self.ask("POST", "/api/lab", {"action": "start"}, **{"X-Foyer": "1"})[0], 403)
        self.assertIsNone(self.lab.proc)


if __name__ == "__main__":
    unittest.main()
