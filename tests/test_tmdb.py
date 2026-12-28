"""TMDB answers that aren't TMDB's, and the worker that fetches every title's details: neither may stop the fetching."""
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, tmdb  # noqa: E402

ANSWERS = {
    "/good": b'HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\n{"id": 1}',
    "/page": b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 29\r\n\r\n<html>Sign in to Wi-Fi</html>",
    "/list": b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n[]",
    "/nothttp": b"SSH-2.0-OpenSSH_9.6\r\n",
    "/cut": b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n400\r\n{"id": ',
}


class Odd(BaseHTTPRequestHandler):
    """Writes one of ANSWERS as it is and hangs up."""
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.wfile.write(ANSWERS[self.path.split("?")[0]])


def serve(test, handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    th = threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True)
    th.start()
    test.addCleanup(lambda: (s.shutdown(), s.server_close(), th.join()))
    return f"http://127.0.0.1:{s.server_address[1]}"


class Answers(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(tmdb, "API", serve(self, Odd)), mock.patch.object(tmdb, "GAP_S", 0)):
            p.start()
            self.addCleanup(p.stop)

    def get(self, path):
        # tmdb's own clock only: with time.sleep itself replaced, every other test's waiting threads would spin, and be counted
        slept = mock.Mock()
        with mock.patch.object(tmdb, "time", types.SimpleNamespace(sleep=slept, monotonic=time.monotonic, time=time.time)):
            try:
                return tmdb.Tmdb("k").get(path), slept.call_count
            except tmdb.Offline as e:
                return e, slept.call_count

    def test_tmdbs_own_answer_is_returned(self):
        self.assertEqual(self.get("/good"), ({"id": 1}, 0))

    def test_another_answer_in_its_place_is_tried_again_and_then_counts_as_offline(self):
        """A sign-in page, a list, something that isn't HTTP, an answer cut short: none of them is an error of Foyer's."""
        for path in ("/page", "/list", "/nothttp", "/cut"):
            with self.subTest(path):
                got, tries = self.get(path)
                self.assertIsInstance(got, tmdb.Offline)
                self.assertEqual(str(got), "TMDB's answer couldn't be read")
                self.assertEqual(tries, 5)

    def test_no_answer_at_all_still_says_not_reachable(self):
        with mock.patch.object(tmdb, "API", "http://127.0.0.1:9"):
            got, _ = self.get("/good")
        self.assertEqual(str(got), "TMDB not reachable")


class Worker(unittest.TestCase):
    """Two films to look up. One brings an answer Foyer can't use; the other, and every later one, is still fetched."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        lib = os.path.join(root, "lib")
        for name in ("Film.One.2001.1080p.BluRay.x264-AAA", "Film.Two.2002.2160p.REMUX-BBB"):
            os.makedirs(os.path.join(lib, name))
            with open(os.path.join(lib, name, name + ".mkv"), "wb") as f:
                f.truncate(400_000_000)                    # sparse: takes no space
        cfg = dict(config.DEFAULTS)
        cfg.update(library=lib, data_dir=os.path.join(root, "data"), cache_dir=os.path.join(root, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="k", gemini_key="", probe=False, auto_scenes=False, port=0,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0,
                   ipc_socket=os.path.join(root, "none.sock"))
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        self.cat = catalog.Catalog(cfg)
        self.asked = []
        self.cat.tmdb.find = self.find

    def find(self, title, *a, **k):
        self.asked.append(title)
        if title == "Film One":
            raise KeyError("id")                           # TMDB's answer lacked what Foyer reads from it
        return []

    def settle(self, n):
        """Wait until `n` lookups were made and the worker has nothing left to do."""
        end = time.time() + 10
        while time.time() < end and (len(self.asked) < n or self.cat.meta_status["pending"] or not self.cat.dirty.is_set()):
            time.sleep(0.02)
        self.assertEqual(len(self.asked), n)
        self.cat.dirty.clear()

    def test_one_titles_trouble_does_not_end_the_fetching(self):
        cat = self.cat
        cat.rescan()
        self.settle(2)
        self.assertEqual(sorted(self.asked), ["Film One", "Film Two"])
        misses = [k for k, m in cat.meta.items() if m.get("miss")]
        self.assertEqual(misses, ["movie|film two|2002"])           # the other film was still looked up, and kept
        cat._queue_meta()                                           # the next scan asks again for the one that failed
        self.settle(3)
        self.assertEqual(self.asked[2], "Film One")
        self.assertEqual(cat.meta_status["error"], "TMDB's details for Film One couldn't be used")

    def test_a_failed_save_does_not_end_it_either(self):
        cat = self.cat
        with mock.patch.object(cat, "_save_meta", side_effect=OSError("disk full")):
            cat.rescan()
            end = time.time() + 10
            while time.time() < end and (len(self.asked) < 2 or cat.meta_status["pending"]):
                time.sleep(0.02)
            time.sleep(0.2)                                         # the save after the last one has failed by now
        cat.dirty.clear()
        cat._queue_meta()
        self.settle(3)


if __name__ == "__main__":
    unittest.main()
