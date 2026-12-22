"""The saved scan (a catalogue at once on start) and the content-based version behind /api/library's ETag."""
import gzip
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, server  # noqa: E402


class SavedScan(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.lib = os.path.join(self.root, "lib")
        for name in ("Film.One.2001.1080p.BluRay.x264-AAA", "Film.Two.2002.2160p.REMUX-BBB"):
            os.makedirs(os.path.join(self.lib, name))
            with open(os.path.join(self.lib, name, name + ".mkv"), "wb") as f:
                f.truncate(400_000_000)                    # sparse: takes no space
        self.cfg = dict(config.DEFAULTS)
        self.cfg.update(library=self.lib, data_dir=os.path.join(self.root, "data"), cache_dir=os.path.join(self.root, "cache"),
                        extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                        shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=0,
                        prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0,
                        ipc_socket=os.path.join(self.root, "none.sock"))
        os.makedirs(self.cfg["data_dir"])
        os.makedirs(self.cfg["cache_dir"])

    def cat(self):
        return catalog.Catalog(self.cfg)

    def test_a_restart_shows_the_last_catalogue_without_scanning(self):
        a = self.cat()
        self.assertFalse(a.load_saved_scan())
        a.rescan()
        self.assertEqual(len(a.titles), 2)
        b = self.cat()
        with mock.patch.object(catalog.scan, "build", side_effect=AssertionError("scanned")):
            self.assertTrue(b.load_saved_scan())
        self.assertEqual(set(b.titles), set(a.titles))
        self.assertEqual(b.version, a.version)             # so an open page does not reload after a restart

    def test_a_changed_setting_ignores_the_saved_scan(self):
        self.cat().rescan()
        self.cfg["skip"] = {"Film.One.2001.1080p.BluRay.x264-AAA"}
        self.assertFalse(self.cat().load_saved_scan())

    def test_a_broken_file_is_ignored(self):
        a = self.cat()
        for text in ("{", "[]", '{"key": 1}'):
            with open(a.scan_path, "w") as f:
                f.write(text)
            with mock.patch("builtins.print"):
                self.assertFalse(a.load_saved_scan())

    def test_an_empty_mount_does_not_replace_the_saved_scan(self):
        self.cat().rescan()
        os.rename(self.lib, self.lib + ".away")
        os.makedirs(self.lib)
        self.cat().rescan()
        b = self.cat()
        self.assertTrue(b.load_saved_scan())
        self.assertEqual(len(b.titles), 2)

    def test_version_changes_only_with_the_content(self):
        a = self.cat()
        a.rescan()
        v = a.version
        a.assemble()
        self.assertEqual(a.version, v)
        tid = next(iter(a.titles))
        a.store.add_scene(tid, "Opening", 100, a.titles[tid]["releases"][0]["id"])
        a.assemble()
        self.assertNotEqual(a.version, v)

    def test_library_is_sent_once_and_then_confirmed(self):
        a = self.cat()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(a))
        a.cfg["port"] = srv.server_address[1]
        srv.RequestHandlerClass = server.make_handler(a)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))

        def get(**h):
            rq = urllib.request.Request(f"http://127.0.0.1:{a.cfg['port']}/api/library", headers=h)
            try:
                with urllib.request.urlopen(rq, timeout=10) as r:
                    return r.status, r.headers, r.read()
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.headers, e.read()
        self.assertEqual(get()[0], 503)                    # nothing scanned yet
        a.rescan()
        code, head, body = get(**{"Accept-Encoding": "gzip"})
        self.assertEqual((code, len(json.loads(gzip.decompress(body))["items"])), (200, 2))
        code, _, body = get(**{"Accept-Encoding": "gzip", "If-None-Match": head["ETag"]})
        self.assertEqual((code, body), (304, b""))
        self.assertEqual(get(**{"If-None-Match": head["ETag"]})[0], 200)      # the plain form is a different copy
        a.store.toggle_watchlist(next(iter(a.titles)))
        a.assemble()
        self.assertEqual(get(**{"Accept-Encoding": "gzip", "If-None-Match": head["ETag"]})[0], 200)


if __name__ == "__main__":
    unittest.main()
