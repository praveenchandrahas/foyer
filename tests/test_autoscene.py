"""Unit tests for the Hybrid Auto-Scene engine (scenebook + seekthumbs + mocked Gemini Vision)."""
import io
import json
import re
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from foyer_lib import autoscene, catalog, playback, server, store  # noqa: E402


class _FakeResp:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeProber:
    def __init__(self, durs):
        self._durs = durs

    def get(self, rel):
        d = self._durs.get(rel["id"])
        return {"dur": d} if d else None


class _FakeCat:
    def __init__(self, tmpdir, titles, durs=None, gemini_key="", store_dir="", store_lib=""):
        self.cfg = {
            "library": store_lib or str(tmpdir),
            "data_dir": str(tmpdir),
            "cache_dir": str(tmpdir),
            "shelf_history": str(tmpdir / "shelf.json"),
            "seekthumbs_store": store_dir,
            "seekthumbs_library": store_lib,
            "gemini_key": gemini_key,
            "gemini_model": "gemini-flash-lite-latest",
            "scenebook": "",
            "auto_scenes": False,
            "bind": "127.0.0.1",
            "port": 0,
        }
        self.store = store.Store(self.cfg)
        self.titles = titles
        self.prober = _FakeProber(durs or {})
        self.assembled = 0
        self.autoscene_status = {"enabled": False, "gemini": bool(gemini_key), "pending": 0, "done": 0, "running": None, "error": None}
        self.meta_status = {}
        self.scan_status = {}
        self.version = 1
        self.player = mock.Mock(now={"playing": False})
        self.tmdb = mock.Mock(ok=lambda: False)

    def chapters(self, rid):
        return [{"n": 1, "pos": 0, "name": "Opening"}, {"n": 2, "pos": 3600, "name": "Sandstorm"}]

    def assemble(self):
        self.assembled += 1


class SceneBookTests(unittest.TestCase):
    BOOK = {"movie:1": {"title": "A Film", "dur": 10000, "scenes": [{"name": "The chase", "pos": 1830}, {"name": "The storm", "pos": 5405.5}]},
            "tv:2": {"title": "A Series", "scenes": [{"name": "The siege", "season": 5, "episode": 8, "pos": 2100},
                                                     {"name": "Not here", "season": 6, "episode": 1, "pos": 60}]}}

    def test_the_book_is_the_file_you_point_to(self):
        self.assertEqual(autoscene.load_scenebook(""), {})
        self.assertEqual(autoscene.load_scenebook("/nowhere.json"), {})
        example = autoscene.load_scenebook(str(Path(__file__).resolve().parent.parent / "scenebook.example.json"))
        self.assertEqual(sorted(example), ["movie:1", "tv:2"])

    def test_film_times_by_length(self):
        rel = {"id": "r1", "path": "/lib/film.mkv", "dur": 10000.0, "is3d": False, "disc": False}
        rec = {"id": "t1", "kind": "film", "meta": {"tmdb_id": 1, "title": "A Film"}, "releases": [rel]}
        exact = autoscene.match_scenebook(self.BOOK, rec, rel=rel, dur=10000.0)
        self.assertEqual([(s["pos"], s["needs_refine"]) for s in exact], [(1830, False), (5405.5, False)])
        scaled = autoscene.match_scenebook(self.BOOK, rec, rel=rel, dur=10400.0)         # a slightly different cut (4 %)
        self.assertTrue(scaled[0]["needs_refine"])
        self.assertAlmostEqual(scaled[0]["pos"], 1903.2, places=1)
        self.assertIsNone(autoscene.match_scenebook(self.BOOK, rec, rel=rel, dur=12500.0))   # a very different one

    def test_series_scenes_only_for_episodes_you_have(self):
        rec = {"id": "s", "kind": "show", "meta": {"tmdb_id": 2, "title": "A Series"},
               "seasons": {"5": {"8": [{"id": "ep58", "path": "/lib/s05e08.mkv", "dur": 3600, "is3d": False, "disc": False}]}}}
        m = autoscene.match_scenebook(self.BOOK, rec)
        self.assertEqual([(x["name"], x["season"], x["episode"], x["release"]) for x in m], [("The siege", 5, 8, "ep58")])


class AlreadySaved(unittest.TestCase):
    def test_a_film_whose_scenes_are_all_saved_is_not_called_missing_from_the_book(self):
        with tempfile.TemporaryDirectory() as td:
            book = Path(td) / "book.json"
            book.write_text(json.dumps(SceneBookTests.BOOK))
            film = {"id": "f", "kind": "film", "title": "A Film", "meta": {"tmdb_id": 1},
                    "releases": [{"id": "r1", "path": "/lib/film.mkv", "dur": 10000.0, "is3d": False, "disc": False}]}
            cat = _FakeCat(Path(td), {"f": film})
            cat.cfg["scenebook"] = str(book)
            self.assertEqual(len(autoscene.discover_for_title(cat, "f", force=True)["added"]), 2)
            again = autoscene.discover_for_title(cat, "f", force=True)
            self.assertEqual((again["added"], again["message"]), ([], "All scene book moments are already saved"))


class ExtractFramesTests(unittest.TestCase):
    def test_reads_from_seekthumbs_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            store_dir, lib_dir = tmp / "store", tmp / "lib"
            rel_path = "Test.2024/Test.2024.mkv"
            full = lib_dir / rel_path
            full.parent.mkdir(parents=True)
            full.write_bytes(b"fake")
            entry = store_dir / (rel_path + ".seekthumbs")
            entry.mkdir(parents=True)
            jpgs = [b"\xff\xd8frame0", b"\xff\xd8frame1", b"\xff\xd8frame2"]
            (entry / "thumbs.pack").write_bytes(b"".join(jpgs))
            offs = [0, len(jpgs[0]), len(jpgs[0]) + len(jpgs[1])]
            (entry / "index.json").write_text(json.dumps({
                "v": 1, "interval": 10, "count": 3, "offsets": offs, "lengths": [len(j) for j in jpgs], "made": "m1",
            }))
            with mock.patch("foyer_lib.autoscene.scenefind.grab") as grab_mock:
                frames = autoscene.extract_frames(str(full), [0, 12, 21], str(store_dir), str(lib_dir))
                grab_mock.assert_not_called()
            self.assertEqual([t for t, _ in frames], [0.0, 12.0, 21.0])
            self.assertEqual([d for _, d in frames], jpgs)

    def test_deferred_without_ffmpeg_when_seekthumbs_missing(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            store_dir, lib_dir = tmp / "store", tmp / "lib"
            store_dir.mkdir()
            lib_dir.mkdir()
            full = lib_dir / "NoThumb.2025.mkv"
            full.write_bytes(b"fake")
            rel = {"id": "r1", "path": str(full), "dur": 5400, "is3d": False, "disc": False, "chips": []}
            trec = {
                "id": "nt1", "kind": "film", "title": "NoThumb",
                "meta": {"tmdb_id": 888888888, "title": "NoThumb", "year": 2025},
                "releases": [rel], "clips": [],
            }
            cat = _FakeCat(tmp, {"nt1": trec}, durs={"r1": 5400}, gemini_key="k",
                           store_dir=str(store_dir), store_lib=str(lib_dir))
            with mock.patch("foyer_lib.autoscene.scenefind.grab") as grab_mock:
                res = autoscene.discover_for_title(cat, "nt1", force=False, allow_ffmpeg=False)
                grab_mock.assert_not_called()
            self.assertEqual(res["method"], "deferred")
            self.assertNotIn("nt1", cat.store.s["scene_attempts"])


class GeminiAutoSceneTests(unittest.TestCase):
    def _make_mock_store(self, tmp, interval=60, count=100):
        store_dir, lib_dir = tmp / "store", tmp / "lib"
        rel_path = "Demo.2025/Demo.2025.mkv"
        full = lib_dir / rel_path
        full.parent.mkdir(parents=True)
        full.write_bytes(b"fake")
        entry = store_dir / (rel_path + ".seekthumbs")
        entry.mkdir(parents=True)
        jpg = b"\xff\xd8testjpeg"
        (entry / "thumbs.pack").write_bytes(jpg * count)
        (entry / "index.json").write_text(json.dumps({
            "v": 1, "interval": interval, "count": count,
            "offsets": [i * len(jpg) for i in range(count)],
            "lengths": [len(jpg)] * count, "made": "m1",
        }))
        return str(store_dir), str(lib_dir), str(full)

    def test_discover_with_gemini_two_pass_and_filters(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            store_dir, lib_dir, full = self._make_mock_store(tmp)
            rel = {"id": "r1", "path": full, "dur": 6000, "is3d": False, "disc": False, "chips": []}
            trec = {
                "id": "film1",
                "kind": "film",
                "title": "Unlisted Film",
                "meta": {"tmdb_id": 999999999, "title": "Unlisted Film", "year": 2025, "overview": "A space storm.", "genres": ["Sci-Fi"]},
                "releases": [rel],
                "clips": [],
            }
            cat = _FakeCat(tmp, {"film1": trec}, durs={"r1": 6000}, gemini_key="secret-test-key",
                           store_dir=store_dir, store_lib=lib_dir)
            cat.cfg["scene_search"] = "windows"

            # Pre-seed an existing scene near 1000s to test dedupe
            cat.store.add_scene("film1", "Existing", 1010.0, "r1", source="you", dur=6000)

            responses = [
                # Stage 1: propose 3 scenes (1 dup near 1000, 1 valid high-conf, 1 low-conf filtered)
                {"candidates": [{"content": {"parts": [{"text": json.dumps({"scenes": [
                    {"name": "Duplicate Moment", "visual_cue": "flare", "start_s": 900, "end_s": 1100},
                    {"name": "Storm Breach", "visual_cue": "red lightning", "start_s": 3000, "end_s": 3900},
                    {"name": "Uncertain Shot", "visual_cue": "blur", "start_s": 4200, "end_s": 4600},
                ]})}]}}]},
                # Stage 2 Pass A for Duplicate Moment -> 1000s (clamped 900s window triggers Pass B)
                {"candidates": [{"content": {"parts": [{"text": json.dumps({"found": True, "pos_s": 1000, "confidence": "high", "reason": "ok"})}]}}]},
                # Stage 2 Pass B for Duplicate Moment -> 1000s (deduped against Existing @ 1010s)
                {"candidates": [{"content": {"parts": [{"text": json.dumps({"found": True, "pos_s": 1000, "confidence": "high", "reason": "ok"})}]}}]},
                # Stage 2 Pass A for Storm Breach -> 3400s (step=100s > 25s triggers Pass B)
                {"candidates": [{"content": {"parts": [{"text": json.dumps({"found": True, "pos_s": 3400, "confidence": "medium", "reason": "rough"})}]}}]},
                # Stage 2 Pass B for Storm Breach -> refined 3385s
                {"candidates": [{"content": {"parts": [{"text": json.dumps({"found": True, "pos_s": 3385, "confidence": "high", "reason": "exact"})}]}}]},
                # Stage 2 Pass A for Uncertain Shot -> low confidence, skipped
                {"candidates": [{"content": {"parts": [{"text": json.dumps({"found": False, "pos_s": 4400, "confidence": "low", "reason": "no match"})}]}}]},
            ]
            seen_headers = []

            def fake_urlopen(req, timeout=60):
                seen_headers.append(req.get_header("X-goog-api-key"))
                return _FakeResp(dict(responses.pop(0), usageMetadata={"promptTokenCount": 100, "candidatesTokenCount": 10},
                                      modelVersion="gemini-test-001"))

            with mock.patch("foyer_lib.autoscene.urllib.request.urlopen", side_effect=fake_urlopen):
                res = autoscene.discover_for_title(cat, "film1", force=True)

            self.assertTrue(res["ok"])
            self.assertEqual(res["method"], "gemini")
            self.assertEqual(len(res["added"]), 1)
            self.assertEqual(res["added"][0]["name"], "Storm Breach")
            self.assertEqual(res["added"][0]["pos"], 3385.0)
            self.assertEqual(cat.assembled, 1)
            self.assertTrue(all(h == "secret-test-key" for h in seen_headers))
            saved = cat.store.s["scenes"]["film1"]
            self.assertEqual(len(saved), 2)
            self.assertTrue(any(x["source"] == "Gemini Vision" and x["name"] == "Storm Breach" for x in saved))
            self.assertEqual(cat.store.s["scene_attempts"]["film1"]["status"], "ok")
            self.assertEqual({k: res["usage"][k] for k in ("calls", "in", "out")}, {"calls": 6, "in": 600, "out": 60})
            with open(os.path.join(cat.cfg["data_dir"], "gemini-scenes.jsonl")) as f:
                line = json.loads(f.read().splitlines()[-1])
            self.assertEqual((line["id"], line["title"], line["calls"], line["in"], line["model"]), ("film1", "Unlisted Film", 6, 600, "gemini-test-001"))
            self.assertNotIn("secret-test-key", json.dumps(line))

    def test_whole_film_search(self):
        """Gemini sees the film 20 minutes a call at low resolution; a stretch it won't answer for is tried in halves;
        the picks are checked, and anything the check doesn't see or that sits within 2 min of a saved scene is left out."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            store_dir, lib_dir, full = self._make_mock_store(tmp, interval=20, count=300)
            rel = {"id": "r1", "path": full, "dur": 6000, "is3d": False, "disc": False, "chips": []}
            trec = {"id": "film1", "kind": "film", "title": "Whole Film",
                    "meta": {"tmdb_id": 999999998, "title": "Whole Film", "year": 2025}, "releases": [rel], "clips": []}
            cat = _FakeCat(tmp, {"film1": trec}, durs={"r1": 6000}, gemini_key="k", store_dir=store_dir, store_lib=lib_dir)
            cat.store.add_scene("film1", "Existing", 1010.0, "r1", source="you", dur=6000)
            answer = lambda obj: {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]}
            stretch_scenes = {"0:20": [("Opening Storm", "5:00"), ("Old Favourite", "16:40")],
                              "20:20": [("Canyon Chase", "30:00")], "30:20": [("Bridge Fall", "35:00")],
                              "40:20": [("Night Raid", "50:00")], "1:00:20": [("Tower Duel", "1:10:00")],
                              "1:20:20": [("Finale", "1:30:00")]}
            bodies = []

            def fake_urlopen(req, timeout=60):
                body = json.loads(req.data)
                bodies.append(body)
                text = body["contents"][0]["parts"][0]["text"]
                u = {"usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 10}}
                if text.startswith("Candidate scenes"):
                    return _FakeResp(dict(answer({"picks": list(range(7))}), **u))
                if "thought to start" in text:
                    names = [p["text"].split(": ", 1)[1] for p in body["contents"][0]["parts"] if p.get("text", "").startswith("Scene ")]
                    starts = {n: st for v in stretch_scenes.values() for n, st in v}
                    starts["Opening Storm"] = "5:20"                      # the closer look moves it a frame on
                    return _FakeResp(dict(answer({"checks": [{"n": i, "here": nm != "Night Raid", "start": starts[nm]}
                                                             for i, nm in enumerate(names, 1)]}), **u))
                start = re.search(r"from (\S+) to", text).group(1)
                pictures = sum(1 for p in body["contents"][0]["parts"] if "inlineData" in p)
                if start == "20:20" and pictures == 60:                  # Gemini won't answer for the whole stretch
                    return _FakeResp(dict({"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}, **u))
                return _FakeResp(dict(answer({"scenes": [{"name": n, "start": st, "why": "big", "strength": 4}
                                                         for n, st in stretch_scenes.get(start, [])]}), **u))

            with mock.patch("foyer_lib.autoscene.urllib.request.urlopen", side_effect=fake_urlopen):
                res = autoscene.discover_for_title(cat, "film1", force=True)

            self.assertEqual(res["search"], "whole film")
            stretches = [b for b in bodies if "frames from" in b["contents"][0]["parts"][0]["text"]]
            self.assertTrue(all(b["generationConfig"]["mediaResolution"] == "MEDIA_RESOLUTION_LOW" for b in stretches))
            self.assertEqual(len(stretches), 7, "five 20-minute stretches, the blocked one again in two halves")
            self.assertEqual(sorted((a["name"], a["pos"]) for a in res["added"]),
                             [("Bridge Fall", 2100.0), ("Canyon Chase", 1800.0), ("Finale", 5400.0),
                              ("Opening Storm", 320.0), ("Tower Duel", 4200.0)])
            why = {tr["name"]: tr["why"] for tr in res["tried"]}
            self.assertEqual(why["Night Raid"], "the closer look didn't find it")
            self.assertEqual(why["Old Favourite"], "within 120 s of a scene it already has")
            self.assertEqual(res["usage"]["blocked"], 1)

    def test_whole_film_search_leaves_out_shorts(self):
        self.assertEqual(autoscene.whole_film_count(1200), 0)
        self.assertEqual(autoscene.whole_film_count(7000), 10)
        self.assertEqual(autoscene._parse_stamp("1:02:03"), 3723.0)
        self.assertIsNone(autoscene._parse_stamp("soon"))

    def test_auth_and_rate_limit_errors_redact_key(self):
        client = autoscene.GeminiClient("super-secret-xyz", "gemini-flash-lite-latest")

        def make_http_err(code, msg):
            return urllib.error.HTTPError("https://example.invalid", code, "err", {}, io.BytesIO(json.dumps({"error": {"message": msg}}).encode()))

        with mock.patch("foyer_lib.autoscene.urllib.request.urlopen", side_effect=make_http_err(401, "bad key super-secret-xyz")):
            with self.assertRaises(autoscene.AuthError) as ctx:
                client.propose_scenes("Test", 2024, 5400)
            self.assertNotIn("super-secret-xyz", str(ctx.exception))

        with mock.patch("foyer_lib.autoscene.urllib.request.urlopen", side_effect=make_http_err(404, "missing model super-secret-xyz")):
            with self.assertRaises(autoscene.ModelError) as ctx:
                client.propose_scenes("Test", 2024, 5400)
            self.assertNotIn("super-secret-xyz", str(ctx.exception))

        with mock.patch("foyer_lib.autoscene.urllib.request.urlopen", side_effect=make_http_err(429, "quota super-secret-xyz")):
            with self.assertRaises(autoscene.RateLimitError) as ctx:
                client.propose_scenes("Test", 2024, 5400)
            self.assertNotIn("super-secret-xyz", str(ctx.exception))

    def test_retries_transient_503(self):
        client = autoscene.GeminiClient("secret-key", "gemini-flash-lite-latest")
        err_503 = urllib.error.HTTPError(
            "https://example.invalid", 503, "unavailable", {},
            io.BytesIO(json.dumps({"error": {"message": "high demand"}}).encode()),
        )
        ok_resp = _FakeResp({"candidates": [{"content": {"parts": [{"text": json.dumps({"scenes": []})}]}}]})
        with mock.patch("foyer_lib.autoscene.time.sleep") as sleep_mock, \
             mock.patch("foyer_lib.autoscene.urllib.request.urlopen", side_effect=[err_503, ok_resp]) as open_mock:
            res = client.propose_scenes("Test", 2024, 5400)
        self.assertEqual(res, [])
        self.assertEqual(open_mock.call_count, 2)
        sleep_mock.assert_called_once_with(2.0)

    def test_epic_prompt_scales_and_avoids_existing_scenes(self):
        client = autoscene.GeminiClient("secret-key", "gemini-flash-lite-latest")
        seen_prompts = []
        raw_scenes = [{"name": f"Epic {i}", "visual_cue": "battle", "start_s": 600 + i * 1500, "end_s": 1600 + i * 1500} for i in range(8)]

        def fake_open(req, timeout=60):
            payload = json.loads(req.data.decode("utf-8"))
            seen_prompts.append(payload["contents"][0]["parts"][0]["text"])
            return _FakeResp({"candidates": [{"content": {"parts": [{"text": json.dumps({"scenes": raw_scenes})}]}}]})

        with mock.patch("foyer_lib.autoscene.urllib.request.urlopen", side_effect=fake_open):
            out = client.propose_scenes(
                "LOTR Epic", 2002, 14138,
                existing_scenes=[{"name": "Helm's Deep", "pos": 10110}],
            )
        self.assertEqual(len(out), 8)
        self.assertIn("10 to 12", seen_prompts[0])
        self.assertEqual([autoscene.scene_count(d) for d in (5400, 8400, 11100)], [(6, 8), (8, 10), (10, 12)])
        self.assertIn("Helm's Deep", seen_prompts[0])
        self.assertIn("DO NOT repeat", seen_prompts[0])

    def test_retries_transient_timeout(self):
        client = autoscene.GeminiClient("secret-key", "gemini-flash-lite-latest")
        ok_resp = _FakeResp({"candidates": [{"content": {"parts": [{"text": json.dumps({"scenes": []})}]}}]})
        with mock.patch("foyer_lib.autoscene.time.sleep") as sleep_mock, \
             mock.patch("foyer_lib.autoscene.urllib.request.urlopen", side_effect=[TimeoutError("read timed out"), ok_resp]) as open_mock:
            res = client.propose_scenes("Test", 2024, 5400)
        self.assertEqual(res, [])
        self.assertEqual(open_mock.call_count, 2)
        sleep_mock.assert_called_once_with(2.0)


class ServerGuardTests(unittest.TestCase):
    def test_best_playable_release_supports_3d_iso(self):
        iso_rel = {"id": "iso1", "path": "/lib/Tron.iso", "is3d": True, "disc": True}
        flat_rel = {"id": "f1", "path": "/lib/Tron.mkv", "is3d": False, "disc": False}
        sbs_rel = {"id": "sbs1", "path": "/lib/Tron.SBS.mkv", "is3d": True, "disc": False}
        self.assertEqual(autoscene.best_playable_release({"releases": [iso_rel]})[0]["id"], "iso1")
        self.assertEqual(autoscene.best_playable_release({"releases": [iso_rel, sbs_rel]})[0]["id"], "sbs1")
        self.assertEqual(autoscene.best_playable_release({"releases": [iso_rel, sbs_rel, flat_rel]})[0]["id"], "f1")

    def test_catalog_play_passes_start_sec_for_3d_disc(self):
        with tempfile.TemporaryDirectory() as td:
            iso_rel = {"id": "iso1", "path": "/lib/Tron.iso", "is3d": True, "disc": True, "hist": {"pos": 1823.7, "dur": 7500.0, "watched": False}}
            cat = object.__new__(catalog.Catalog)
            cat.titles = {"t1": {"id": "t1", "kind": "film", "meta": {"lang": "en"}, "releases": [iso_rel]}}
            cat.store = store.Store({"library": td, "data_dir": td, "cache_dir": td, "shelf_history": os.path.join(td, "shelf.json")})
            launched = []
            cat.cfg, cat.dav = {}, None
            cat.player = mock.Mock(launch=lambda args, path, info: (launched.append(list(args)) or (["cmd"] + list(args))))
            playback.Playback(cat).play("t1", mode="3d", at=1800.4)
            self.assertIn("--3d", launched[0])
            self.assertIn("--start-sec", launched[0])
            self.assertEqual(launched[0][launched[0].index("--start-sec") + 1], "1800")

            playback.Playback(cat).play("t1", mode="3d", start="resume")
            self.assertIn("--3d", launched[1])
            self.assertIn("--start-sec", launched[1])
            self.assertEqual(launched[1][launched[1].index("--start-sec") + 1], "1823")

    def test_scene_auto_requires_x_foyer_header(self):
        with tempfile.TemporaryDirectory() as td:
            cat = _FakeCat(Path(td), {})
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cat))
            port = srv.server_address[1]
            cat.cfg["port"] = port
            srv.RequestHandlerClass = server.make_handler(cat)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scene/auto",
                    data=json.dumps({"all": True}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=5)
                try:
                    self.assertEqual(ctx.exception.code, 403)
                finally:
                    ctx.exception.close()
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
