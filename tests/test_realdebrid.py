"""Real-Debrid's own links for the renderer: a stand-in API and download host, no network."""
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, realdebrid, server, webdav  # noqa: E402

DATA = os.urandom(900_000)
TOKEN = "tok3n-s3cret-value"


def serve(handler, test):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.daemon_threads = True
    th = threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True)
    th.start()
    test.addCleanup(lambda: (s.shutdown(), s.server_close(), th.join()))
    return s.server_address[1]


class Account:
    """An API with four torrents: a film in a folder, a single-file torrent, an archive, and a film it refuses (451).
    Its download host serves DATA for a link until the link is made to drop or expire."""

    def __init__(self, test):
        me = self
        self.answers = []                 # statuses the API gives before answering properly (429, 500, 401...)
        self.auth, self.host_auth, self.unrestricted, self.drops, self.expired = [], [], [], {}, set()
        self.n = 0

        class Host(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                me.host_auth.append(self.headers.get("Authorization"))
                key = self.path.split("?")[0]
                if key in me.expired:
                    self.send_error(403)
                    return
                a, b = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATA)}")
                self.send_header("Content-Length", str(b - a + 1))
                self.end_headers()
                if b > 0 and me.drops.get(key):           # the host resets this link's reads
                    me.drops[key] -= 1
                    self.close_connection = True
                    return
                self.wfile.write(DATA[a:b + 1])
        host = serve(Host, test)

        def info(tid):
            one = {"id": tid, "selected": 1}
            return {
                "a": {"id": "a", "files": [dict(one, path="/Good Film/Good Film.mkv", bytes=len(DATA)),
                                           dict(one, path="/Good Film/sample.mkv", bytes=10)],
                      "links": ["https://real-debrid.com/d/A1", "https://real-debrid.com/d/A2"]},
                "b": {"id": "b", "files": [dict(one, path="/Lone.mkv", bytes=len(DATA))], "links": ["https://real-debrid.com/d/B"]},
                "c": {"id": "c", "files": [dict(one, path="/Pack/Packed Film/Packed Film.mkv", bytes=len(DATA)),
                                           dict(one, path="/Pack/Other/Other.mkv", bytes=5)],
                      "links": ["https://real-debrid.com/d/C"]},
                "d": {"id": "d", "files": [dict(one, path="/Refused.mkv", bytes=len(DATA))], "links": ["https://real-debrid.com/d/D"]},
            }[tid]

        class Api(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def handle_one(self):
                me.auth.append(self.headers.get("Authorization"))
                if me.answers:
                    code = me.answers.pop(0)
                    return self.answer(code, {"error": "bad_token" if code == 401 else "too_many_requests" if code == 429 else "internal"})
                p = urllib.parse.urlsplit(self.path).path.removeprefix("/rest/1.0")
                if p == "/torrents":
                    return self.answer(200, [
                        {"id": "a", "filename": "Good Film", "status": "downloaded", "bytes": len(DATA) + 10},
                        {"id": "b", "filename": "Lone.mkv", "original_filename": "Lone.mkv", "status": "downloaded", "bytes": len(DATA)},
                        {"id": "c", "filename": "Pack", "status": "downloaded", "bytes": len(DATA) + 5},
                        {"id": "d", "filename": "Refused.mkv", "status": "downloaded", "bytes": len(DATA)},
                        {"id": "e", "filename": "Half", "status": "downloading", "bytes": 1}])
                if p.startswith("/torrents/info/"):
                    return self.answer(200, info(p.rsplit("/", 1)[1]))
                if p == "/unrestrict/link":
                    n = int(self.headers["Content-Length"])
                    link = urllib.parse.parse_qs(self.rfile.read(n).decode())["link"][0]
                    me.unrestricted.append(link)
                    if link.endswith("/D"):
                        return self.answer(451, {"error": "infringing_file", "error_code": 35})
                    me.n += 1
                    return self.answer(200, {"download": f"http://127.0.0.1:{host}/d/{link.rsplit('/', 1)[1]}{me.n}/f.mkv"})
                self.answer(404, {"error": "unknown"})

            do_GET = do_POST = handle_one
        self.api = f"http://127.0.0.1:{serve(Api, test)}/rest/1.0"


class Links(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = os.path.join(tmp.name, "__all__")
        for rel, size in (("Good Film/Good Film.mkv", len(DATA)), ("Lone/Lone.mkv", len(DATA)), ("Pack/Packed Film.mkv", len(DATA)),
                          ("Refused/Refused.mkv", len(DATA)), ("Good Film/sample.mkv", 11), ("Else/Else.mkv", len(DATA) - 1)):
            p = os.path.join(self.lib, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.truncate(size)
        self.acc = Account(self)
        self.rd = realdebrid.Links(realdebrid.Client(TOKEN, base=self.acc.api, interval=0, sleep=lambda s: None), self.lib)
        self.rd.retry_waits, self.rd.link_waits, self.rd.renew_gap = (0, 0, 0, 0), (0, 0), 0

    def path(self, rel):
        return os.path.join(self.lib, rel)

    def read(self, rel):
        return b"".join(self.rd.read(self.path(rel), 0, len(DATA) - 1))

    def test_a_film_is_read_whole_and_the_token_goes_only_to_the_api(self):
        self.assertEqual(self.read("Good Film/Good Film.mkv"), DATA)
        self.assertEqual(self.read("Lone/Lone.mkv"), DATA)                       # a single-file torrent: matched by size
        self.assertEqual(self.acc.unrestricted, ["https://real-debrid.com/d/A1", "https://real-debrid.com/d/B"])
        self.assertEqual(set(self.acc.auth), {"Bearer " + TOKEN})
        self.assertEqual(set(self.acc.host_auth), {None})

    def test_what_it_cant_give_says_why_once_without_a_link_or_the_token(self):
        for rel, why in (("Pack/Packed Film.mkv", "inside an archive"), ("Refused/Refused.mkv", "infringing_file"),
                         ("Good Film/sample.mkv", "not in the Real-Debrid account"),        # same name, another size
                         ("Else/Else.mkv", "not in the Real-Debrid account")):
            before = len(self.acc.unrestricted)
            with self.assertRaises(webdav.Unavailable) as e:
                self.read(rel)
            self.assertIn(why, str(e.exception))
            self.assertTrue(e.exception.final)
            self.assertNotIn(TOKEN, str(e.exception))
            self.assertNotIn("http", str(e.exception))
            self.assertLessEqual(len(self.acc.unrestricted) - before, 1)          # asked once, not again and again

    def test_a_link_that_keeps_dropping_is_asked_for_again(self):
        self.acc.drops["/d/A11/f.mkv"] = 99
        self.assertEqual(self.read("Good Film/Good Film.mkv"), DATA)
        self.assertEqual(len(self.acc.unrestricted), 2)

    def test_a_host_that_keeps_dropping_costs_one_new_link_a_stall_not_one_a_try(self):
        self.acc.drops = type("All", (dict,), {"get": lambda s, k: 1, "__getitem__": lambda s, k: 1, "__setitem__": lambda s, k, v: None})()
        with self.assertRaises(webdav.Unavailable):
            self.read("Good Film/Good Film.mkv")
        self.assertEqual(len(self.acc.unrestricted), 2)                       # the first link, and one renewal
        self.rd.renew_gap = 60
        self.rd.link(self.path("Good Film/Good Film.mkv"), fresh=True)       # a renewal soon after another: kept
        self.assertEqual(len(self.acc.unrestricted), 2)

    def test_an_expired_link_is_asked_for_again(self):
        url, size = self.rd.link(self.path("Good Film/Good Film.mkv"))
        self.acc.expired.add(urllib.parse.urlsplit(url).path)
        self.assertEqual((size, self.read("Good Film/Good Film.mkv")), (len(DATA), DATA))
        self.assertEqual(len(self.acc.unrestricted), 2)

    def test_throttling_and_server_errors_are_waited_out_and_a_bad_token_is_not(self):
        self.acc.answers = [429, 500]
        self.assertEqual(self.read("Good Film/Good Film.mkv"), DATA)
        rd = realdebrid.Links(realdebrid.Client(TOKEN, base=self.acc.api, interval=0, sleep=lambda s: None), self.lib)
        self.acc.answers = [401]
        with self.assertRaises(webdav.Unavailable) as e:
            rd.link(self.path("Lone/Lone.mkv"))
        self.assertIn("refused the token", str(e.exception))
        self.assertNotIn(TOKEN, str(e.exception))

    def test_the_relay_serves_it_and_only_here(self):
        cfg = dict(config.DEFAULTS)
        cfg.update(library=self.lib, data_dir=self.lib + "-d", cache_dir=self.lib + "-c", extra=[], curated=[], skip=set(), intros=[],
                   intro_skip=[], intro_tests=[], intro_titles=[], rules="", shelf_history="", probe=False, auto_scenes=False, port=0,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=0.0, ipc_socket=os.path.join(self.lib + "-d", "s"))
        os.makedirs(os.path.join(cfg["cache_dir"], "img"))
        cat = catalog.Catalog(cfg)
        self.assertIsNone(cat.rd)                                                # off without rd_token_from
        cat.rd, rid = self.rd, "0123456789ab"
        cat.release_path = lambda i: self.path("Good Film/Good Film.mkv") if i == rid else None
        s = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        cat.cfg["port"] = s.server_address[1]
        s.RequestHandlerClass = server.make_handler(cat)
        th = threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (s.shutdown(), s.server_close(), th.join()))
        rq = urllib.request.Request(f"http://127.0.0.1:{s.server_address[1]}/rd/{rid}/x.mkv", headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(rq, timeout=10) as r:
            self.assertEqual((r.status, r.read()), (206, DATA[10:20]))
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(rq.full_url.replace(rid, "f" * 12), timeout=10)
        self.assertEqual(e.exception.code, 404)
        e.exception.close()


class Token(unittest.TestCase):
    def test_from_decypharrs_config_or_a_file_of_its_own(self):
        with tempfile.TemporaryDirectory() as d:
            def w(name, text):
                p = os.path.join(d, name)
                with open(p, "w") as f:
                    f.write(text)
                return p
            self.assertEqual(realdebrid.token_from(w("c.json", json.dumps(
                {"debrids": [{"provider": "alldebrid", "api_key": "no"}, {"provider": "realdebrid", "api_key": " yes "}]}))), "yes")
            self.assertEqual(realdebrid.token_from(w("t", "abc123\n")), "abc123")
            self.assertEqual(realdebrid.token_from(w("i.ini", "[rd]\ntoken = x\n")), "")
            self.assertEqual(realdebrid.token_from(w("n.json", json.dumps({"debrids": []}))), "")
            self.assertEqual(realdebrid.token_from(os.path.join(d, "missing")), "")
            self.assertIsNone(realdebrid.from_config({"rd_token_from": "", "library": "/lib"}))
            self.assertIsNone(realdebrid.from_config({"rd_token_from": os.path.join(d, "missing"), "library": "/lib"}))
            self.assertIsInstance(realdebrid.from_config({"rd_token_from": w("t2", "abc"), "library": "/lib"}), realdebrid.Links)


if __name__ == "__main__":
    unittest.main()
