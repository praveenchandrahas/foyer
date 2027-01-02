"""The mpv watcher keeps following when something in it fails, and a film already on at start is looked up safely."""
import json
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


    def test_an_overlay_lives_as_long_as_its_connection(self):
        """mpv takes a client's overlays away when it disconnects: the shape sent on a one-off connection vanished at once
        on the rig (2 Jan). Here a stand-in mpv does the same, so the overlay shows only while its connection is open."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sock = os.path.join(tmp.name, "mpv.sock")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(sock)
        srv.listen(8)
        self.addCleanup(srv.close)
        shown = {}                                  # overlay id -> the connection it lives on, as in mpv

        def client(c):
            with c:
                buf = b""
                while True:
                    try:
                        chunk = c.recv(65536)
                    except OSError:
                        chunk = b""
                    if not chunk:
                        for k in [k for k, v in shown.items() if v is c]:
                            del shown[k]            # the client is gone: so are its overlays
                        return
                    buf += chunk
                    *lines, buf = buf.split(b"\n")
                    for line in lines:
                        j = json.loads(line)
                        cmd = j["command"]
                        if isinstance(cmd, dict) and cmd.get("name") == "osd-overlay":
                            shown[cmd["id"]] = c
                        c.sendall((json.dumps({"request_id": j.get("request_id"), "error": "success", "data": {}}) + "\n").encode())

        def serve():
            while True:
                try:
                    c, _ = srv.accept()
                except OSError:
                    return
                threading.Thread(target=client, args=(c,), daemon=True).start()
        threading.Thread(target=serve, daemon=True).start()
        p = player.Player.__new__(player.Player)
        p.sock_path = sock
        p._held, p._held_lock = None, threading.Lock()
        self.addCleanup(lambda: p._held and p._held.close())
        r = p.overlay({"name": "osd-overlay", "id": 61, "format": "ass-events", "data": "x"}, 0.6)
        self.assertEqual(r["error"], "success")
        time.sleep(0.3)
        self.assertIn(61, shown)                    # still there after the command's reply
        first = p._held
        p.overlay({"name": "osd-overlay", "id": 61, "format": "ass-events", "data": "y"}, 0.6)
        self.assertEqual(first.fileno(), -1)        # a newer one ends the older hold
        time.sleep(0.2)
        self.assertIn(61, shown)
        deadline = time.time() + 3
        while time.time() < deadline and 61 in shown:
            time.sleep(0.05)
        self.assertNotIn(61, shown)                 # gone once its time is up
        self.assertIsNone(p._held)
        os.unlink(sock)
        self.assertIsNone(p.overlay({"name": "osd-overlay", "id": 61}, 1))    # nothing playing: no player to ask

if __name__ == "__main__":
    unittest.main()
