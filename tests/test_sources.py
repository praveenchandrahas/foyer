"""Playing from addons: made-up addon, link and Stremio profile, no network."""
import json
import os
import struct
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib.playback import Playback  # noqa: E402
from foyer_lib import server, sources as S, stremio  # noqa: E402

FILM = bytes(range(256)) * 400


def serve(test, handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    th = threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True)
    th.start()
    test.addCleanup(lambda: (s.shutdown(), s.server_close(), th.join()))
    return f"http://127.0.0.1:{s.server_address[1]}"


class Addon(BaseHTTPRequestHandler):
    """/<addon>/stream/... answers; /go/<x> redirects to /file/<x>, as a debrid addon's links do."""
    def log_message(self, *a):
        pass

    def do_GET(self):
        me = f"http://127.0.0.1:{self.server.server_address[1]}"
        code, body, head = 404, b"", {}
        if self.path == "/one/stream/movie/tt1254207.json":
            code, body = 200, json.dumps({"streams": [
                {"url": me + "/go/film?key=SECRET", "name": "[RD+] One\n4k", "title": "Open.Film.2160p.REMUX\n👤 3 💾 1 GB",
                 "behaviorHints": {"filename": "Open.Film.2160p.REMUX.mkv", "videoSize": len(FILM)}},
                {"url": me + "/go/notice", "name": "[RD download] One", "title": "Open.Film.1080p\n💾 8 GB"},
                {"infoHash": "a" * 40, "title": "no link"}]}).encode()
        elif self.path == "/one/stream/series/tt0000001:1:2.json":
            code, body = 200, b'{"streams": []}'
        elif self.path == "/two/stream/movie/tt1254207.json":
            code, body = 200, json.dumps({"streams": [{"url": me + "/go/other", "name": "⚡ Two", "description": "x",
                                          "behaviorHints": {"filename": "open.film.2160p.remux.mkv", "videoSize": len(FILM)}}]}).encode()
        elif self.path.startswith("/go/"):
            code, head = 302, {"Location": me + "/file/" + self.path[4:].split("?")[0]}
        elif self.path.startswith("/file/"):
            data = FILM if self.path == "/file/film" else b"notice"
            a, _, b = self.headers["Range"][6:].partition("-")
            a, b = int(a), min(int(b or len(data)), len(data) - 1)
            code, body, head = 206, data[a:b + 1], {"Content-Range": f"bytes {a}-{b}/{len(data)}"}
        self.send_response(code)
        for k, v in head.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Odd(BaseHTTPRequestHandler):
    """Addons that answer, but not as an addon does: each answer is written as it is, and the connection closed."""
    ANSWERS = {"nothttp": b"SSH-2.0-OpenSSH_9.6\r\n",
               "cut": b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n400\r\n{"streams": [',
               "number": b'HTTP/1.1 200 OK\r\nContent-Length: 14\r\n\r\n{"streams": 5}'}

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.wfile.write(self.ANSWERS[self.path.split("/")[1]])


class Reading(unittest.TestCase):
    def test_a_stream(self):
        x = S.parse_stream({"url": "https://a.example/x", "name": "[RD+] A\n4k", "title": "Open.Film.2010.2160p.BluRay.REMUX.DV\n👤 12 💾 41.5 GB ⚙️ X"})
        self.assertEqual((x["size"], x["seeds"], x["res"], x["ready"]), (int(41.5 * 2 ** 30), 12, 4, True))
        self.assertIn("REMUX", x["chips"])
        for bad in ({"infoHash": "a" * 40}, {"url": "file:///etc/passwd"}, {"externalUrl": "https://x/y"}, None):
            self.assertIsNone(S.parse_stream(bad))

    def test_the_same_file_from_two_addons_is_one_copy_and_errors_hide_the_address(self):
        u = serve(self, Addon)
        got, errors = S.search([("One", u + "/one/manifest.json"), ("Two", u + "/two"), ("Bad", u + "/SECRET")], "movie", "tt1254207")
        self.assertEqual([(x["name"], x["ready"]) for x in got], [("Open.Film.2160p.REMUX.mkv", True), ("Open.Film.1080p", False)])
        self.assertEqual(errors, ["Bad: HTTP 404"])

    def test_an_addon_that_answers_badly_is_named_and_the_others_copies_are_kept(self):
        u, odd = serve(self, Addon), serve(self, Odd)
        got, errors = S.search([("One", u + "/one"), ("Ssh", odd + "/nothttp"), ("Cut", odd + "/cut"), ("Number", odd + "/number/SECRET")],
                               "movie", "tt1254207")
        self.assertEqual(len(got), 2)
        self.assertEqual([e.split(" (")[0] for e in errors], [f"{n}: no usable answer" for n in ("Ssh", "Cut", "Number")])
        self.assertNotIn("SECRET", " ".join(errors))


class Profile(unittest.TestCase):
    def write(self, *values):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = os.path.join(tmp.name, "Local Storage", "leveldb")
        os.makedirs(d)

        def var(n):
            o = b""
            while n > 127:
                o, n = o + bytes([n & 127 | 128]), n >> 7
            return o + bytes([n])
        out = b""
        for i, v in enumerate(values):
            k = b"_https://web.stremio.com\0\x01profile"
            rec = struct.pack("<QI", i + 1, 1) + b"\x01" + var(len(k)) + k + var(len(v)) + v
            while rec is not None:                         # split over 32 KB blocks as LevelDB does
                room = 32768 - len(out) % 32768 - 7
                part, rest = rec[:room], rec[room:] or None
                first = rec is not None and not getattr(self, "_mid", False)
                kind = (1 if rest is None else 2) if first else (4 if rest is None else 3)
                self._mid = rest is not None
                out += b"\0" * 4 + struct.pack("<HB", len(part), kind) + part
                rec = rest
        with open(os.path.join(d, "000003.log"), "wb") as f:
            f.write(out)
        with open(os.path.join(d, "000004.ldb"), "wb") as f:
            f.write(b"not a table")
        return tmp.name

    def test_the_newest_list_of_stream_addons(self):
        def prof(*a):
            return {"addons": [{"transportUrl": u, "manifest": {"name": n, "resources": r}} for n, u, r in a], "pad": "é" * 40000}
        old = b"\x01" + json.dumps(prof(("Old", "https://old", ["stream"]))).encode()
        new = b"\x00" + json.dumps(prof(("A", "https://a", ["stream"]), ("B", "https://b", [{"name": "stream"}]), ("C", "https://c", ["catalog"])),
                                   ensure_ascii=False).encode("utf-16-le")
        self.assertEqual(stremio.addons(self.write(old, new)), [("A", "https://a"), ("B", "https://b")])
        self.assertEqual(stremio.addons("/nowhere"), [])


class Misspelled(unittest.TestCase):
    def test_alike(self):
        for q, t in (("interstelar", "Interstellar"), ("darkknight", "The Dark Knight"), ("shawshank redemtion", "The Shawshank Redemption"),
                     ("spidreman", "Spider-Man: No Way Home"), ("schindlers list", "Schindler's List"), ("bahubli", "Bāhubali: The Epic"), ("heat", "Red Heat")):
            self.assertTrue(S.alike(q, t), q)
        for q, t in (("darkknight", "Highlander"), ("lotr", "Skarb trzech łotrów"), ("heat", "Heart"), ("lotr", "Meet the Parents"), ("parasit", "Slither"), ("", "Heat")):
            self.assertFalse(S.alike(q, t), q)

    def test_near_spellings_come_first_and_only_once(self):
        def film(i, t, y):
            return {"id": i, "title": t, "year": y}
        by_id = {"tt1": film(1, "Interstellar", 2014), "tt3": film(3, "Mine Already", 2000)}
        tmdb = mock.Mock(find=lambda q, y, k, imdb=None: [] if k == "tv" else [by_id[imdb]] if imdb else [film(2, "Interstelar", 2014), film(4, "Interstelar Wars", 2016)])
        o = S.Online.__new__(S.Online)
        o.by_imdb = {}
        o.cat = mock.Mock(tmdb=tmdb, titles={"x": {"id": "x", "kind": "film", "meta": {"tmdb_id": 3}}})
        near = [("Interstellar", 2014, "tt1"), ("Interstelar", 2014, "tt2"), ("Mine Already", 2000, "tt3")]
        with mock.patch.object(S, "spelled_like", lambda q, k: near if k == "movie" else []):
            self.assertEqual([c["id"] for c in o.find("interstelar")], [1, 2, 4])


class Playing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.up = serve(self, Addon)
        self.cat = mock.Mock(by_path={"/lib/x/Open.Film.2160p.REMUX.mkv": {}}, titles={}, cfg={
            "cache_dir": self.tmp, "library": self.tmp, "port": 0, "bind": "127.0.0.1", "sources": self.up + "/one/manifest.json"})
        self.cat.store.history.return_value = {}
        self.cat.tmdb.get.return_value = {"title": "Open Film", "original_language": "en", "external_ids": {"imdb_id": "tt1254207"}}
        self.cat.playback = Playback(self.cat)
        self.cat.online = self.o = S.Online(self.cat)

    def test_nothing_secret_reaches_the_page_or_the_player(self):
        r = self.o.look("movie", 5, "")
        self.assertNotIn("SECRET", json.dumps(r))
        self.assertNotIn("url", r["copies"][0])
        self.o.open(r["copies"][0]["key"])
        args, path, info = self.cat.player.launch.call_args[0]
        self.assertNotIn("SECRET", " ".join(args))
        self.assertEqual((path, info["title"]), ("stream:/tt1254207/Open.Film.2160p.REMUX.mkv", "Open Film"))
        self.assertEqual(os.stat(self.o.saved).st_mode & 0o777, 0o600)

    def test_it_streams_through_foyer_also_after_a_restart(self):
        key = self.o.look("movie", 5, "")["copies"][0]["key"]
        self.o.open(key)
        self.cat.online = S.Online(self.cat)
        s = ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.cat.cfg["port"] = s.server_address[1]
        s.RequestHandlerClass = server.make_handler(self.cat)
        th = threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (s.shutdown(), s.server_close(), th.join()))
        u = f"http://127.0.0.1:{s.server_address[1]}/stream/"
        with urllib.request.urlopen(urllib.request.Request(u + key + "/f.mkv", headers={"Range": "bytes=1000-70000"})) as r:
            self.assertEqual((r.status, r.read()), (206, FILM[1000:70001]))
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(u + "0" * 12 + "/f.mkv")
        e.exception.close()

    def test_a_notice_clip_is_not_played(self):
        key = self.o.look("movie", 5, "")["copies"][1]["key"]
        with self.assertRaisesRegex(S.SourceError, "isn't ready"):
            self.o.open(key)
        self.cat.player.launch.assert_not_called()

    def test_resume_is_per_film_whichever_copy(self):
        self.cat.store.history.return_value = {"stream:/tt1254207/Another.mkv": {"pos": 700, "updated": 2}, "stream:/tt12542070/N.mkv": {"pos": 9, "updated": 3}}
        r = self.o.look("movie", 5, "")
        self.assertEqual(r["resume"], 700)
        self.o.open(r["copies"][0]["key"])
        self.assertIn("--start=700", self.cat.player.launch.call_args[0][0])

    def test_an_episode_is_asked_for_by_number(self):
        self.cat.tmdb.get.return_value = {"name": "Show", "external_ids": {"imdb_id": "tt0000001"}}
        self.assertEqual(self.o.look("tv", 5, "", "1", "2"), {"copies": [], "errors": [], "resume": 0})
        self.cat.tmdb.get.return_value = {"external_ids": {}}
        with self.assertRaises(S.SourceError):
            self.o.look("movie", 5, "")


if __name__ == "__main__":
    unittest.main()
