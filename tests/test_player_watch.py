"""The mpv watcher keeps following when something in it fails, and a film already on at start is looked up safely."""
import os
import socket
import sys
import tempfile
import threading
import time
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from foyer_lib import catalog, player   # noqa: E402


class Watch(unittest.TestCase):
    def test_lookup_before_the_online_sources_are_set(self):
        cat = types.SimpleNamespace(by_path={"/lib/a.mkv": {"id": "a"}})
        self.assertEqual(catalog.Catalog.lookup_path(cat, "/lib/a.mkv"), {"id": "a"})
        self.assertIsNone(catalog.Catalog.lookup_path(cat, "/lib/b.mkv"))     # on 1 Jan this raised, and the watcher died

    def test_the_watcher_survives_an_error_while_following(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sock = os.path.join(tmp.name, "mpv.sock")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(sock)
        srv.listen(8)
        self.addCleanup(srv.close)
        threading.Thread(target=lambda: [srv.accept() for _ in range(8)], daemon=True).start()
        calls = []

        def follow(self_, s):
            calls.append(time.time())
            if len(calls) == 1:
                raise AttributeError("'Catalog' object has no attribute 'online'")
            self_.now = {"playing": True}
            time.sleep(30)

        orig = player.Player._follow
        player.Player._follow = follow
        self.addCleanup(setattr, player.Player, "_follow", orig)
        p = player.Player({"ipc_socket": sock, "cache_dir": tmp.name}, None, lambda path: None)
        deadline = time.time() + 10
        while time.time() < deadline and not p.now.get("playing"):
            time.sleep(0.1)
        self.assertEqual(len(calls), 2)
        self.assertTrue(p.now["playing"])


if __name__ == "__main__":
    unittest.main()
