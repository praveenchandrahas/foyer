"""The Sound page's server side: Foyer asks theater-ctld and passes its answers on, question and all. The daemon here is a
stand-in that keeps the real one's rules: it answers to its own name only, writes need its token, and an action that would
silence a film asks first."""
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import rig, server  # noqa: E402

TOKEN = "t" * 43
STATUS = {"schema": 1, "eq": {"switch": "on"}, "dsp": {"profile": "bed-balanced", "pmode": "auto", "flavours": {"stereo": "balanced", "bed": "balanced"}},
          "mpv": {"playing": True, "verdict": "cam", "source": {"codec": "dts", "profile": "DTS-HD MA", "channels": 6, "kind": "bed", "why": "5.1 track: bed upmix"}},
          "live": {"ok": True, "clipped_samples": 0}}


class Ctld(BaseHTTPRequestHandler):
    got = []

    def log_message(self, *a):
        pass

    def answer(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return self.answer(421, {"error": "bad Host header"})
        if self.path == "/v1/status":
            return self.answer(200, STATUS)
        if self.path == "/v1/levels":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b'data: {"layout": ["FL", "FR"], "hz": 20}\n\n')
            self.wfile.write(b'data: {"ok": true, "peak": [-12.0, -14.5], "rms": [-24.0, -26.0]}\n\n')
            return
        self.answer(404, {})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Ctld.got.append((self.headers.get("Host"), self.headers.get("X-Theater-Token"), req))
        if self.headers.get("X-Theater-Token") != TOKEN:
            return self.answer(401, {"error": "token missing or wrong"})
        if req.get("action") == "mode" and req.get("confirm") is not True:
            return self.answer(409, {"ok": False, "error": "confirm", "message": "a profile switch can cause about 1 second of silence"})
        self.answer(200, {"ok": True, "output": "done"})


class Daemon(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Ctld)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))
        self.port, Ctld.got = srv.server_port, []
        self.token_file = os.path.join(tmp.name, "ctl-token")
        with open(self.token_file, "w") as f:
            f.write(TOKEN + "\n")
        self.rig = rig.Rig({"rig_url": f"http://127.0.0.1:{self.port}", "rig_token_from": self.token_file})


class Asking(Daemon):
    def test_what_the_rig_is_doing(self):
        s = self.rig.status()
        self.assertEqual((s["ok"], s["dsp"]["profile"], s["mpv"]["source"]["why"], s["page"]), (True, "bed-balanced", "5.1 track: bed upmix", f"http://127.0.0.1:{self.port}"))

    def test_a_daemon_that_is_not_there_is_said_not_raised(self):
        gone = rig.Rig({"rig_url": "http://127.0.0.1:9", "rig_token_from": self.token_file})
        s = gone.status()
        self.assertEqual(s["ok"], False)
        self.assertIn("isn't answering", s["why"])
        self.assertEqual(gone.act({"action": "eq", "value": "off"})[0], 502)

    def test_only_this_computers_daemon_is_ever_asked(self):
        for url in ("", "http://192.168.1.9:8765", "https://127.0.0.1:8765", "http://example.com:8765"):
            off = rig.Rig({"rig_url": url, "rig_token_from": self.token_file})
            self.assertFalse(off.on(), url)
            self.assertEqual((off.status()["ok"], off.act({"action": "eq", "value": "on"})[0]), (False, 503))
        self.assertEqual(Ctld.got, [])

    def test_an_action_goes_with_the_token_and_nothing_but_its_own_fields(self):
        code, out = self.rig.act({"action": "flavour", "kind": "bed", "value": "wide", "argv": ["rm", "-rf"], "path": "/etc", "job": "x"})
        self.assertEqual((code, out["ok"]), (200, True))
        self.assertEqual(Ctld.got, [(f"127.0.0.1:{self.port}", TOKEN, {"action": "flavour", "kind": "bed", "value": "wide"})])

    def test_the_daemons_question_comes_back_and_the_answer_goes_on(self):
        code, out = self.rig.act({"action": "mode", "value": "film"})
        self.assertEqual((code, out["error"], out["message"]), (409, "confirm", "a profile switch can cause about 1 second of silence"))
        self.assertEqual(self.rig.act({"action": "mode", "value": "film", "confirm": True})[0], 200)
        self.assertEqual(self.rig.act({"action": "mode", "value": "film", "confirm": "yes"})[0], 409)       # only a real yes is one
        self.assertEqual([r.get("confirm") for _, _, r in Ctld.got], [None, True, None])

    def test_what_is_not_in_the_table_never_reaches_the_daemon(self):
        for req in ({"action": "run", "value": "x"}, {"action": "autocal_start"}, {"value": "on"}, {}):
            self.assertEqual(self.rig.act(req)[0], 400)
        self.assertEqual(Ctld.got, [])

    def test_without_the_token_file_nothing_is_sent(self):
        os.remove(self.token_file)
        code, out = self.rig.act({"action": "eq", "value": "off"})
        self.assertEqual(code, 503)
        self.assertIn("token", out["error"])
        self.assertEqual(Ctld.got, [])


class Routes(Daemon):
    """Foyer's own routes for it: for this computer only, and a change needs the X-Foyer header like any other."""
    def setUp(self):
        super().setUp()
        cat = mock.Mock(cfg={"port": 0, "bind": "0.0.0.0"}, rig=self.rig)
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
        return r.status, r.read()

    def test_status_action_and_levels_from_this_computer(self):
        code, body = self.ask("GET", "/api/rig")
        self.assertEqual((code, json.loads(body)["eq"]["switch"]), (200, "on"))
        self.assertNotIn(TOKEN.encode(), body)
        code, body = self.ask("POST", "/api/rig/action", {"action": "mode", "value": "film"}, **{"X-Foyer": "1"})
        self.assertEqual((code, json.loads(body)["error"]), (409, "confirm"))
        code, body = self.ask("POST", "/api/rig/action", {"action": "mode", "value": "film", "confirm": True}, **{"X-Foyer": "1"})
        self.assertEqual(code, 200)
        code, body = self.ask("GET", "/api/rig/levels")
        self.assertEqual(code, 200)
        self.assertEqual([json.loads(x[6:]) for x in body.decode().split("\n\n") if x][1]["peak"], [-12.0, -14.5])

    def test_not_from_another_site_and_not_from_another_computer(self):
        self.assertEqual(self.ask("POST", "/api/rig/action", {"action": "eq", "value": "off"})[0], 403)                    # no X-Foyer
        self.assertEqual(self.ask("GET", "/api/rig", Host="evil.example")[0], 403)
        with mock.patch.object(self.handler, "local", lambda h: False):
            self.assertEqual(self.ask("GET", "/api/rig", Host="192.168.1.5:8686")[0], 403)
            self.assertEqual(self.ask("GET", "/api/rig/levels", Host="192.168.1.5:8686")[0], 403)
            self.assertEqual(self.ask("POST", "/api/rig/action", {"action": "eq", "value": "off"}, Host="192.168.1.5:8686", **{"X-Foyer": "1"})[0], 403)
        self.assertEqual(Ctld.got, [])


if __name__ == "__main__":
    unittest.main()
