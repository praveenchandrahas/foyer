"""Story shapes, part 3, step 1: collecting each film's dialogue (subtitle files beside it, text tracks, OpenSubtitles)."""
import datetime
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import subs  # noqa: E402

SRT = "".join(f"{i}\n00:00:{i % 60:02d},000 --> 00:00:{i % 60:02d},900\nLine {i}\n\n" for i in range(1, 121))
FAKE_FFMPEG = """#!/usr/bin/env python3
import sys, time, os
out = sys.argv[-1]
time.sleep(float(os.environ.get("FAKE_FFMPEG_SLEEP", "0")))
n = int(os.environ.get("FAKE_FFMPEG_CUES", "120"))
open(os.environ.get("FAKE_FFMPEG_ARGS", "/dev/null"), "w").write(" ".join(sys.argv[1:]))
open(out, "w").write("".join(f"{i}\\n00:00:01,000 --> 00:00:02,000\\nHi {i}\\n\\n" for i in range(n)))
"""


def item(lang="en", sdh=False, trusted=False, downloads=0, fid=1, mt=False, files=1, foreign=False, feature=None):
    return {"attributes": {"feature_details": feature or {}, "language": lang, "hearing_impaired": sdh, "from_trusted": trusted, "download_count": downloads,
                           "machine_translated": mt, "ai_translated": False, "foreign_parts_only": foreign, "release": f"rel{fid}",
                           "fps": 23.976, "files": [{"file_id": fid + k} for k in range(files)]}}


class Pick(unittest.TestCase):
    def test_english_sdh_trusted_then_most_downloaded(self):
        self.assertIsNone(subs.pick([item(lang="fr"), item(mt=True), item(files=2), item(foreign=True)]))
        got = subs.pick([item(downloads=900, fid=10), item(sdh=True, downloads=5, fid=20), item(sdh=True, trusted=True, downloads=1, fid=30)])
        self.assertEqual((got["file_id"], got["sdh"]), (30, True))
        self.assertEqual(subs.pick([item(downloads=3, fid=1), item(downloads=9, fid=2)])["file_id"], 2)

    def test_only_the_film_itself_and_never_a_refused_file(self):
        ep = item(downloads=900, fid=10, feature={"feature_type": "Episode", "tmdb_id": 840})       # TMDB's TV numbers overlap
        other = item(downloads=800, fid=20, feature={"feature_type": "Movie", "tmdb_id": 841})
        film = item(downloads=1, fid=30, feature={"feature_type": "Movie", "tmdb_id": 840})
        self.assertEqual(subs.pick([ep, other, film], 840)["file_id"], 30)
        self.assertIsNone(subs.pick([ep, other, film], 840, refused={30}))
        self.assertEqual(subs.pick([item(fid=5)], 840)["file_id"], 5)                               # no details: allowed

    def test_the_hours(self):
        self.assertTrue(subs.in_hours("1-9", 1) and subs.in_hours("1-9", 8))
        self.assertFalse(subs.in_hours("1-9", 9) or subs.in_hours("1-9", 0))
        self.assertTrue(subs.in_hours("22-6", 23) and subs.in_hours("22-6", 3))
        self.assertFalse(subs.in_hours("22-6", 12))
        self.assertTrue(subs.in_hours("", 12) and subs.in_hours("always", 12))
        self.assertFalse(any(subs.in_hours("off", h) for h in range(24)))

    def test_the_account_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False) as f:
            f.write("[opensubtitles]\napi_key = K\nusername = u\npassword = p w\n")
        self.addCleanup(os.remove, f.name)
        self.assertEqual(subs.account_from(f.name), ("K", "u", "p w"))
        self.assertEqual(subs.account_from("/nonexistent"), ("", "", ""))


class FakeOS:
    """OpenSubtitles as urlopen sees it."""
    def __init__(self, found, remaining=19):
        self.found, self.remaining, self.calls = found, remaining, []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.calls.append((req.get_method(), url, dict(req.header_items()), req.data and json.loads(req.data)))
        if url.startswith("https://dl.example/"):
            return io.BytesIO(SRT.encode())
        if url.endswith("/login"):
            return io.BytesIO(json.dumps({"token": "T", "base_url": "vip-api.example", "user": {"allowed_downloads": 20}}).encode())
        if "/subtitles?" in url:
            return io.BytesIO(json.dumps({"data": self.found}).encode())
        if url.endswith("/download"):
            if self.remaining <= 0:
                raise urllib.error.HTTPError(url, 406, "Not Acceptable", {}, io.BytesIO(b'{"message": "You have downloaded your allowed 20 subtitles"}'))
            self.remaining -= 1
            return io.BytesIO(json.dumps({"link": "https://dl.example/x.srt", "remaining": self.remaining,
                                          "reset_time_utc": "2026-12-31T00:00:00.000Z"}).encode())
        raise AssertionError(url)


class Collect(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.lib = os.path.join(d, "lib")
        os.makedirs(self.lib)
        exe = os.path.join(d, "ffmpeg")
        with open(exe, "w") as f:
            f.write(FAKE_FFMPEG)
        os.chmod(exe, os.stat(exe).st_mode | stat.S_IEXEC)
        self.args = os.path.join(d, "args")
        os.environ.update(FAKE_FFMPEG_ARGS=self.args, FAKE_FFMPEG_CUES="120", FAKE_FFMPEG_SLEEP="0")
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("FAKE_FFMPEG_ARGS", "FAKE_FFMPEG_CUES", "FAKE_FFMPEG_SLEEP")])
        self.plans = {}                                  # tid -> what shapes.subtitles answers
        self.titles = {}
        for tid in ("a", "b", "c"):
            p = os.path.join(self.lib, f"{tid}.mkv")
            open(p, "w").close()
            self.titles[tid] = {"id": tid, "kind": "film", "title": tid.upper(), "releases": [{"id": "r" + tid, "path": p}]}
            self.plans[tid] = {"beside": [], "inside": [], "pictures": 0, "read": True}
        self.now = {"playing": False}
        self.secs = {}                                   # tid -> the film's length up to the credits, as its arcs say
        sh = types.SimpleNamespace(subtitles=lambda t, r: self.plans[t["id"]],
                                   arcs=lambda t: {"secs": self.secs[t["id"]]} if t["id"] in self.secs else None,
                                   films=lambda: [(t, t["releases"][0]) for t in self.titles.values()])
        self.asked = []
        prober = types.SimpleNamespace(want=lambda rels, front=False, subs=False: self.asked.extend(rels) if subs and not front else None)
        self.cat = types.SimpleNamespace(prober=prober, shapes=sh, player=types.SimpleNamespace(now=self.now), renderer=None,
                                         score_key=lambda t: {"a": "tmdb-movie-11", "b": "tmdb-movie-22", "c": "tmdb-movie-33"}[t["id"]])
        self.cfg = {"data_dir": d, "ffmpeg": exe, "subs_hours": "always"}

    def new(self, **cfg):
        return subs.Subs(dict(self.cfg, **cfg), self.cat)

    def one(self, s, tid, **kw):
        t = self.titles[tid]
        return s.one(t, t["releases"][0], **kw)

    def test_a_file_beside_the_film_english_sdh_first(self):
        for name in ("a.fr.srt", "a.en.srt", "a.en.sdh.srt"):
            with open(os.path.join(self.lib, name), "w") as f:
                f.write(SRT.replace("Line", name))
        self.plans["a"]["beside"] = [os.path.join(self.lib, n) for n in ("a.fr.srt", "a.en.srt", "a.en.sdh.srt")]
        s = self.new()
        self.assertEqual(self.one(s, "a"), "kept")
        with open(s.file("tmdb-movie-11")) as f:
            self.assertIn("a.en.sdh.srt", f.read())
        e = s.index["films"]["tmdb-movie-11"]
        self.assertEqual((e["src"], e["sdh"], e["cues"]), ("beside", True, 120))
        self.assertEqual(self.one(s, "a"), "skipped")                      # kept already
        self.assertEqual(self.new().status()["have"], {"beside": 1})       # and remembered

    def test_the_cues_are_counted_kept_and_read_from_the_kept_file(self):
        with open(os.path.join(self.lib, "a.en.sdh.srt"), "w") as f:
            f.write(SRT + "121\n00:03:00,000 --> 00:03:02,000\n[thunder rumbles]\nJOHN: Inside!\n\n")
        self.plans["a"]["beside"] = [os.path.join(self.lib, "a.en.sdh.srt")]
        s = self.new()
        self.assertEqual(self.one(s, "a"), "kept")
        e = s.index["films"]["tmdb-movie-11"]
        self.assertEqual((e["tally"]["subtitles"], e["tally"]["sounds"], e["tally"]["speakers"], e["tally_v"]), (121, 1, 1, subs.CUES_V))
        c = s.cues("tmdb-movie-11")[-1]
        self.assertEqual((c["at"], c["sounds"], c["speakers"], c["speech"]), (180.0, ["thunder rumbles"], ["John"], "Inside!"))
        self.assertIs(s.cues("tmdb-movie-11"), s.cues("tmdb-movie-11"))      # read once while the file stays the same
        self.assertIsNone(s.cues("tmdb-movie-12"))
        n = self.new().status()["cues"]
        self.assertEqual((n["films"], n["sdh"], n["recognised"], n["unknown"]), (1, 1, 2, 0))
        # a file counted by an older parser (or kept before there was one) is counted again in the next round
        del e["tally"], e["tally_v"]
        s._save()
        s2 = self.new()
        self.assertEqual(s2.status()["cues"]["films"], 0)
        self.assertEqual(s2.retally(), 1)
        self.assertEqual(self.new().status()["cues"]["sounds"], 1)
        self.assertEqual(s2.retally(), 0)

    def test_a_text_track_is_copied_out_in_its_hours_only(self):
        self.plans["b"]["inside"] = [{"sid": 1, "lang": "fre", "title": ""}, {"sid": 3, "lang": "eng", "title": "English"},
                                     {"sid": 4, "lang": "eng", "title": "SDH", "sdh": True}]
        s = self.new(subs_hours="1-9")
        self.assertEqual(self.one(s, "b", now=datetime.datetime(2026, 12, 30, 14)), "skipped")
        self.assertFalse(os.path.exists(self.args))
        self.assertEqual(self.one(s, "b", now=datetime.datetime(2026, 12, 30, 3)), "kept")
        with open(self.args) as f:
            self.assertIn("-map 0:s:3 ", f.read())                          # the SDH track, the fourth subtitle track
        e = s.index["films"]["tmdb-movie-22"]
        self.assertEqual((e["src"], e["sdh"], e["what"]), ("inside", True, "track 4 (SDH)"))
        self.assertEqual([n for n in os.listdir(s.dir) if ".part" in n], [])

    def test_a_track_with_a_few_lines_is_not_the_dialogue(self):
        os.environ["FAKE_FFMPEG_CUES"] = "3"
        self.plans["b"]["inside"] = [{"sid": 1, "lang": "eng", "title": ""}]
        s = self.new()
        self.assertEqual(self.one(s, "b"), "failed")
        self.assertIsNone(s.file("tmdb-movie-22"))
        self.assertEqual(self.one(s, "b"), "skipped")                      # not tried again for a day

    def test_the_copy_stops_when_a_film_starts(self):
        os.environ["FAKE_FFMPEG_SLEEP"] = "20"
        self.plans["b"]["inside"] = [{"sid": 1, "lang": "eng", "title": ""}]
        s = self.new()
        threading.Timer(1.0, lambda: self.now.update(playing=True)).start()
        t0 = time.time()
        self.assertEqual(self.one(s, "b"), "skipped")
        self.assertLess(time.time() - t0, 8)
        self.assertNotIn("tmdb-movie-22", s.index["films"])               # nothing held against it: tried again next round
        self.now["playing"] = False

    def test_opensubtitles_only_for_films_without_text_and_only_with_a_key(self):
        self.plans["c"]["pictures"] = 2
        self.assertEqual(self.one(self.new(), "c"), "skipped")             # no key: nothing asked
        fake = FakeOS([item(downloads=5, fid=7), item(sdh=True, downloads=1, fid=9)])
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = fake
        self.assertEqual(self.one(s, "c"), "kept")
        e = s.index["films"]["tmdb-movie-33"]
        self.assertEqual((e["src"], e["file_id"], e["sdh"]), ("opensubtitles", 9, True))
        search = next(c for c in fake.calls if "/subtitles?" in c[1])
        self.assertIn("tmdb_id=33", search[1])
        self.assertIn("type=movie", search[1])
        self.assertEqual((search[2]["Api-key"], search[2]["User-agent"]), ("K", subs.UA))
        dl = next(c for c in fake.calls if c[1].endswith("/download"))
        self.assertEqual((dl[1], dl[2]["Authorization"], dl[3]["file_id"]), ("https://vip-api.example/api/v1/download", "Bearer T", 9))
        self.assertEqual(s.status()["opensubtitles"]["remaining"], 18)
        self.assertNotIn("K", json.dumps(s.status()).replace("Kept", ""))  # the key is never shown

    def test_opensubtitles_comes_before_copying_a_track_out_of_the_film(self):
        self.plans["b"]["inside"] = [{"sid": 1, "lang": "eng", "title": ""}]
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = FakeOS([item(sdh=True, fid=9)])
        self.assertEqual(s.plan(self.titles["b"], self.titles["b"]["releases"][0])[0], "opensubtitles")
        self.assertEqual(self.one(s, "b"), "kept")
        self.assertFalse(os.path.exists(self.args))                        # the film was not read
        self.assertEqual(s.index["films"]["tmdb-movie-22"]["src"], "opensubtitles")

    def test_when_opensubtitles_has_nothing_the_films_own_track_is_copied_at_once(self):
        self.plans["b"]["inside"] = [{"sid": 1, "lang": "eng", "title": ""}]
        self.plans["c"]["pictures"] = 1
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = FakeOS([])
        self.assertEqual(self.one(s, "b"), "failed")
        self.assertIn("copied out instead", s.index["films"]["tmdb-movie-22"]["error"])
        self.assertEqual(self.one(s, "b"), "kept")                         # no day's wait: its track, straight away
        e = s.index["films"]["tmdb-movie-22"]
        self.assertEqual((e["src"], e["what"]), ("inside", "track 1"))
        self.assertEqual(self.one(s, "c"), "failed")                       # no track of its own: OpenSubtitles again in a day
        self.assertEqual(self.one(s, "c"), "skipped")

    def test_a_longer_cut_from_opensubtitles_sends_a_film_with_a_track_to_its_track(self):
        self.plans["b"]["inside"] = [{"sid": 1, "lang": "eng", "title": ""}]
        self.titles["b"]["releases"][0]["dur"] = 20                         # the file's last line starts 39 s past the end
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = FakeOS([item(fid=7)])
        r = self.titles["b"]["releases"][0]
        self.assertEqual(self.one(s, "b"), "failed")
        self.assertEqual(s.index["films"]["tmdb-movie-22"]["refused"], [7])
        self.assertEqual(s.plan(self.titles["b"], r)[0], "inside")

    def test_a_file_that_stops_short_of_the_film_is_refused_and_another_asked_for(self):
        self.plans["c"]["pictures"] = 1
        self.secs["c"] = 300                                                # the file's lines end at a minute: 20%
        fake = FakeOS([item(sdh=True, fid=7), item(fid=9)])
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = fake
        self.assertEqual(self.one(s, "c"), "failed")
        e = s.index["films"]["tmdb-movie-33"]
        self.assertEqual((e["refused"], s.file("tmdb-movie-33")), ([7], None))
        self.assertIn("reached only 20% of the film", e["error"])
        e["tried"] = 0
        self.secs["c"] = 62
        self.assertEqual(self.one(s, "c"), "kept")
        e = s.index["films"]["tmdb-movie-33"]
        self.assertEqual((e["file_id"], e["refused"], e["cover"]), (9, [7], 0.966))

    def test_a_kept_file_that_stops_short_is_dropped_when_rechecked(self):
        self.plans["c"]["pictures"] = 1
        fake = FakeOS([item(sdh=True, fid=7), item(fid=9)])
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = fake
        self.assertEqual(self.one(s, "c"), "kept")                         # its length wasn't known then
        self.assertIsNone(s.index["films"]["tmdb-movie-33"]["cover"])
        films = [(t, t["releases"][0]) for t in self.titles.values()]
        self.assertEqual(s.recheck(films), 0)                               # still not known: left alone
        self.secs["c"] = 300
        self.assertEqual(s.recheck(films), 1)
        e = s.index["films"]["tmdb-movie-33"]
        self.assertEqual((e["refused"], e["tried"], s.file("tmdb-movie-33")), ([7], 0, None))
        self.assertEqual(s.recheck(films), 0)
        self.secs["c"] = 60
        self.assertEqual(self.one(s, "c"), "kept")                          # asked again at once, for the other file
        self.assertEqual(s.index["films"]["tmdb-movie-33"]["file_id"], 9)

    def test_a_file_for_a_longer_cut_is_refused_and_another_asked_for(self):
        self.plans["c"]["pictures"] = 1
        self.titles["c"]["releases"][0]["dur"] = 20                       # the file's last line starts at 59 s: 39 s past the end
        fake = FakeOS([item(sdh=True, fid=7), item(fid=9)])
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = fake
        self.assertEqual(self.one(s, "c"), "failed")
        e = s.index["films"]["tmdb-movie-33"]
        self.assertEqual((e["refused"], s.file("tmdb-movie-33")), ([7], None))
        self.assertIn("runs 39 s past the end of this copy", e["error"])
        e["tried"] = 0
        self.titles["c"]["releases"][0]["dur"] = 40                       # 19 s past: a line held over the end is fine
        self.assertEqual(self.one(s, "c"), "kept")
        self.assertEqual((s.index["films"]["tmdb-movie-33"]["file_id"], s.index["films"]["tmdb-movie-33"]["past"]), (9, 19))

    def test_a_kept_file_for_a_longer_cut_is_dropped_when_rechecked_once(self):
        self.plans["c"]["pictures"] = 1
        fake = FakeOS([item(sdh=True, fid=7), item(fid=9)])
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = fake
        self.assertEqual(self.one(s, "c"), "kept")                         # the copy's length wasn't known then
        self.assertNotIn("past", s.index["films"]["tmdb-movie-33"])
        films = [(t, t["releases"][0]) for t in self.titles.values()]
        self.assertEqual(s.recheck(films), 0)
        self.titles["c"]["releases"][0]["dur"] = 20
        self.assertEqual(s.recheck(films), 1)
        e = s.index["films"]["tmdb-movie-33"]
        self.assertEqual((e["refused"], e["tried"], e["past"], s.file("tmdb-movie-33")), ([7], 0, 39, None))
        self.titles["c"]["releases"][0]["dur"] = 3600
        self.assertEqual(self.one(s, "c"), "kept")
        self.assertEqual(s.recheck(films), 0)
        self.assertEqual(s.index["films"]["tmdb-movie-33"]["past"], -3541)

    def test_a_file_found_wrong_by_its_reader_is_refused_and_another_fetched(self):
        self.plans["c"]["pictures"] = 1
        fake = FakeOS([item(sdh=True, fid=7), item(fid=9)])
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = fake
        self.assertEqual(self.one(s, "c"), "kept")
        self.assertFalse(s.refuse("tmdb-movie-11", "x"))                    # nothing kept for that one
        self.assertTrue(s.refuse("tmdb-movie-33", "its opening is timed at the end"))
        e = s.index["films"]["tmdb-movie-33"]
        self.assertEqual((e["refused"], e["tried"], s.file("tmdb-movie-33")), ([7], 0, None))
        self.assertIn("refused: its opening", e["error"])
        self.assertTrue(s.wake.is_set())
        self.assertEqual(self.one(s, "c"), "kept")
        self.assertEqual(s.index["films"]["tmdb-movie-33"]["file_id"], 9)

    def test_no_downloads_left_stops_asking_until_the_reset(self):
        self.plans["c"]["pictures"] = 1
        fake = FakeOS([item(fid=7)], remaining=0)
        s = self.new(opensubtitles_key="K", opensubtitles_user="u", opensubtitles_password="p")
        s.os.urlopen = fake
        self.assertEqual(self.one(s, "c"), "skipped")
        n = len(fake.calls)
        self.assertEqual(self.one(s, "c"), "skipped")
        self.assertEqual(len(fake.calls), n)                               # not asked again today
        self.assertNotIn("tmdb-movie-33", s.index["films"])

    def test_the_round_does_the_quick_ones_first_and_waits_for_a_film(self):
        with open(os.path.join(self.lib, "a.srt"), "w") as f:
            f.write(SRT)
        self.plans["a"]["beside"] = [os.path.join(self.lib, "a.srt")]
        self.plans["b"]["inside"] = [{"sid": 1, "lang": "eng", "title": ""}]
        self.plans["c"]["read"] = False                                    # its tracks unread: left for later
        s = self.new()
        self.now["playing"] = True
        self.assertEqual(s.run(), 0)
        self.now["playing"] = False
        self.assertEqual(s.run(), 2)
        self.assertEqual(s.status()["have"], {"beside": 1, "inside": 1})
        self.assertEqual(sorted(r["id"] for r in self.asked), ["ra", "ra", "rb", "rb", "rc", "rc"])   # their tracks asked for, each round


if __name__ == "__main__":
    unittest.main()
