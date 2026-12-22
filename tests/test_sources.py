"""Finding and adding a film: made-up addon and Real-Debrid servers, no network."""
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import sources as S  # noqa: E402

A, B, C = "a" * 40, "b" * 40, "c" * 40


def serve(test, reply):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def go(self):
            n = int(self.headers.get("Content-Length") or 0)
            form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))
            code, obj = reply(self.command, self.path, form)
            b = b"" if obj is None else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        do_GET = do_POST = do_DELETE = go
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    th = threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True)
    th.start()
    test.addCleanup(lambda: (s.shutdown(), s.server_close(), th.join()))
    return f"http://127.0.0.1:{s.server_address[1]}"


class Addons(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(S.addon_bases("stremio://a.example/x=1/manifest.json; https://b.example/ ; nonsense"),
                         ["https://a.example/x=1", "https://b.example"])

    def test_a_stream_is_read_from_hints_or_text(self):
        x = S.parse_stream({"infoHash": A.upper(), "fileIdx": 2, "name": "Addon\n4k",
                            "title": "Open.Film.2010.2160p.BluRay.REMUX.DV\n👤 12 💾 41.5 GB ⚙️ Somewhere"})
        self.assertEqual((x["hash"], x["idx"], x["size"], x["seeds"], x["res"]), (A, 2, 41_500_000_000, 12, 4))
        self.assertIn("REMUX", x["chips"])
        x = S.parse_stream({"infoHash": A, "description": "One", "behaviorHints": {"filename": "d/F.1080p.mkv", "videoSize": 5}})
        self.assertEqual((x["file"], x["size"], x["res"], x["seeds"]), ("F.1080p.mkv", 5, 3, None))
        for bad in ({"url": "https://x/y.mp4"}, {"infoHash": "zz"}, None, {"infoHash": A[:-1] + "'"}):
            self.assertIsNone(S.parse_stream(bad))

    def test_answers_are_joined_and_a_dead_addon_is_named_without_its_address(self):
        def reply(m, path, form):
            if path == "/one/stream/movie/tt1254207.json":
                return 200, {"streams": [{"infoHash": A, "title": "F 1080p\n1 GB"}, {"infoHash": B, "title": "F 2160p\n9 GB"}]}
            if path == "/two/stream/movie/tt1254207.json":
                return 200, {"streams": [{"infoHash": A, "title": "again"}, {"infoHash": C, "title": "F 1080p\n2 GB"}]}
            return 500, None
        u = serve(self, reply)
        got, errors = S.search([u + "/one", u + "/two", u + "/secret-token"], "tt1254207")
        self.assertEqual([x["hash"] for x in got], [B, C, A])
        self.assertEqual(errors, ["127.0.0.1: HTTP 500"])
        with self.assertRaises(S.SourceError):
            S.search([u], None)

    def test_the_file(self):
        files = [{"id": 1, "path": "/a.txt", "bytes": 9}, {"id": 2, "path": "/x/small.mkv", "bytes": 5}, {"id": 3, "path": "/x/big.mkv", "bytes": 8}]
        self.assertEqual(S.pick_file(files), 3)
        self.assertEqual(S.pick_file(files, "small.mkv"), 2)
        self.assertEqual(S.pick_file(files, "", 1), 2)
        self.assertEqual(S.pick_file(files, "", 0), 3)               # not a video: the largest one instead
        self.assertIsNone(S.pick_file(files[:1]))


class FakeRd:
    """An account: torrents by id. `cached` hashes are ready once a file is chosen; others stay at 5 %."""
    def __init__(self, test, cached=(), have=()):
        self.t = {f"OLD{i}": {"id": f"OLD{i}", "hash": h, "status": "downloaded", "filename": "Old.mkv"} for i, h in enumerate(have)}
        self.cached, self.log, self.infringing = set(cached), [], False
        self.url = serve(test, self.reply)

    def reply(self, m, path, form):
        self.log.append((m, path))
        p = urllib.parse.urlsplit(path).path
        if p == "/torrents":
            return 200, list(self.t.values())
        if p == "/torrents/addMagnet":
            if self.infringing:
                return 451, {"error": "infringing_file"}
            h = re.search(r"btih:(\w+)", form["magnet"]).group(1)
            self.t["NEW"] = {"id": "NEW", "hash": h, "status": "waiting_files_selection", "filename": "Open Film", "original_filename": "Open Film",
                             "files": [{"id": 1, "path": "/Open Film.mkv", "bytes": 7}]}
            return 201, {"id": "NEW"}
        tid = p.rsplit("/", 1)[1]
        if "/info/" in p:
            return (200, self.t[tid]) if tid in self.t else (404, {"error": "unknown_ressource"})
        if "/selectFiles/" in p:
            ok = self.t[tid]["hash"] in self.cached
            self.t[tid].update(status="downloaded" if ok else "downloading", progress=100 if ok else 5, chosen=form["files"])
            return 204, None
        if m == "DELETE":
            del self.t[tid]
            return 204, None
        return 404, None


class Adding(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = tmp.name
        self.cat = mock.Mock(cfg={"library": self.lib}, by_path={})
        for k, v in (("READY_WAIT_S", 0.5), ("MOUNT_WAIT_S", 0.3)):
            p = mock.patch.object(S, k, v)
            p.start()
            self.addCleanup(p.stop)
        real = S.time.sleep
        p = mock.patch.object(S.time, "sleep", lambda s: real(min(s, 0.02)))
        p.start()
        self.addCleanup(p.stop)

    def adder(self, **k):
        self.rd = FakeRd(self, **k)
        return S.Adder(self.cat, [], S.RealDebrid("tok", self.rd.url))

    def settle(self, a, h):
        for _ in range(300):
            j = a.status()[h]
            if j["state"] in ("done", "failed", "not_ready"):
                return j
            threading.Event().wait(0.02)
        self.fail(f"still {j}")

    def test_a_ready_copy_lands_in_the_library(self):
        a = self.adder(cached=[A])
        os.mkdir(os.path.join(self.lib, "Open Film"))
        self.cat.rescan = lambda: self.cat.by_path.update({os.path.join(self.lib, "Open Film", "Open Film.mkv"): {"id": "feed"}})
        a.add(A, "Open Film")
        self.assertEqual(self.settle(a, A)["id"], "feed")
        self.assertEqual(self.rd.t["NEW"]["chosen"], "1")

    def test_a_copy_that_is_not_ready_is_taken_off_again(self):
        a = self.adder(have=[B])
        self.assertEqual(a.add(A)["state"], "not_ready")
        self.assertEqual(list(self.rd.t), ["OLD0"])

    def test_unless_you_choose_to_wait(self):
        a = self.adder()
        self.assertEqual(a.add(A, wait=True)["state"], "downloading")
        self.rd.t["NEW"]["status"] = "downloaded"
        self.assertIn("mount", self.settle(a, A)["error"])           # never appeared there: said, and kept on the account
        self.assertIn("NEW", self.rd.t)

    def test_what_you_already_have_is_never_added_twice_or_removed(self):
        a = self.adder(have=[A])
        a.add(A)
        self.settle(a, A)
        self.assertEqual(list(self.rd.t), ["OLD0"])
        self.assertFalse([x for x in self.rd.log if x[0] != "GET"])

    def test_a_refusal_is_passed_on(self):
        a = self.adder()
        self.rd.infringing = True
        self.assertEqual(a.add(A)["error"], "Real-Debrid: infringing file")
        with self.assertRaises(S.SourceError):
            a.add("magnet:?xt=urn:btih:" + A)

    def test_off_until_both_are_set(self):
        for cfg in ({}, {"sources": "https://a.example"}, {"rd_token": "x"}):
            with mock.patch.dict(os.environ, {"RD_API_TOKEN": ""}):
                self.assertIsNone(S.from_config(mock.Mock(cfg=cfg)))


if __name__ == "__main__":
    unittest.main()
