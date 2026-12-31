"""The story read by Gemini: the same packets and checks as a Claude reader's, the tier said in foyer.ini, the key never
in a URL or a message."""
import datetime
import io
import json
import os
import sys
import tempfile
import types
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import cues, gemreader, story  # noqa: E402

SRT = "".join(f"{i + 1}\n00:{i // 6:02d}:{(i % 6) * 10:02d},000 --> 00:{i // 6:02d}:{(i % 6) * 10 + 2:02d},000\nLine {i}\n\n" for i in range(120))
KEY = "AIzaTESTKEY0123456789"


def answer(**over):
    a = {"key": "", "inputs": "", "reader": "", "date": "", "main_character": "Cooper",
         "arc": [round(-1 + 2 * i / 99, 3) for i in range(100)],
         "turning_points": {k: {"slice": s, "line": f"{k} happens"} for (k, _, _), s in zip(story.TURNS, (10, 25, 50, 75, 90))}}
    a.update(over)
    return a


class FakeGemini:
    """generateContent as urlopen sees it: answers in turn, then the last again."""
    def __init__(self, *answers, error=None):
        self.answers, self.error, self.calls = list(answers), error, []

    def __call__(self, req, timeout=None):
        self.calls.append((req.full_url, dict(req.header_items()), json.loads(req.data)))
        if self.error:
            raise urllib.error.HTTPError(req.full_url, self.error, "no", {}, io.BytesIO(json.dumps(
                {"error": {"message": f"quota for key {KEY} reached"}}).encode()))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(a)}]}}],
                                      "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 300, "thoughtsTokenCount": 50}}).encode())


class Reader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = self.d = tmp.name
        subdir = os.path.join(d, "shapes", "subs")
        os.makedirs(subdir)
        with open(os.path.join(subdir, "a.srt"), "w") as f:
            f.write(SRT)
        self.titles = [{"id": "a", "kind": "film", "title": "A", "meta": {"title": "Interstellar", "year": 2014}}]
        index = {"films": {"tmdb-movie-1": {"file": "a.srt", "at": 1, "cues": 120}}}
        subs = types.SimpleNamespace(index=index, file=lambda k: os.path.join(subdir, "a.srt") if k == "tmdb-movie-1" else None,
                                     cues=lambda k: cues.parse(SRT))
        sh = types.SimpleNamespace(films=lambda: [(t, {}) for t in self.titles], arcs=lambda t: {"secs": 1000})
        self.now = {"playing": False}
        self.cat = types.SimpleNamespace(shapes=sh, subs=subs, plots=None, scripts=None, score_key=lambda t: "tmdb-movie-1",
                                         player=types.SimpleNamespace(now=self.now))
        self.cat.story = story.Story({"data_dir": d}, self.cat)

    def reader(self, **cfg):
        r = gemreader.GeminiReader(dict({"data_dir": self.d, "gemini_key": KEY, "shapes_gemini_tier": "paid"}, **cfg), self.cat)
        self.cat.reader = r
        return r

    def run_with(self, r, fake):
        with mock.patch("foyer_lib.gemreader.urllib.request.urlopen", fake):
            return r.run()

    def test_off_until_the_tier_is_said_and_a_key_is_set(self):
        fake = FakeGemini(answer())
        self.assertEqual(self.run_with(self.reader(shapes_gemini_tier=""), fake), 0)
        self.assertEqual(self.run_with(self.reader(shapes_gemini_tier="maybe"), fake), 0)
        self.assertEqual(self.run_with(self.reader(gemini_key=""), fake), 0)
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.reader(shapes_gemini_tier="").status()["tier"], "off")

    def test_a_waiting_film_is_read_checked_and_filed(self):
        fake = FakeGemini(answer(key="made-up", inputs="made-up", reader="gemini:who-knows"))
        r = self.reader(shapes_gemini_model="gemini-test")
        self.assertEqual(self.run_with(r, fake), 1)
        url, headers, body = fake.calls[0]
        self.assertTrue(url.endswith("/models/gemini-test:generateContent"))
        self.assertNotIn(KEY, url)                                          # the key goes in a header, never the URL
        self.assertEqual(headers["X-goog-api-key"], KEY)
        self.assertTrue(body["systemInstruction"]["parts"][0]["text"].startswith(story.HOW_TO))   # the same instructions
        pk = json.loads(body["contents"][0]["parts"][0]["text"])
        self.assertEqual((pk["title"], len(pk["slices"])), ("Interstellar", 100))
        got = self.cat.story.get("tmdb-movie-1")
        self.assertEqual((got["reader"], got["date"], got["current"], got["main_character"]),
                         ("gemini:gemini-test", datetime.date.today().isoformat(), True, "Cooper"))
        st = r.status()
        self.assertEqual((st["read"], st["filed"], st["today"], st["tokens"]), (1, 1, 1, {"in": 1000, "out": 300, "thinking": 50}))
        self.assertEqual(self.run_with(r, fake), 0)                         # read: nothing waits
        self.assertEqual(len(fake.calls), 1)

    def test_an_answer_that_fails_the_checks_is_sent_back_once(self):
        fake = FakeGemini(answer(arc=[0.1] * 100), answer())
        self.assertEqual(self.run_with(self.reader(), fake), 1)
        self.assertEqual(len(fake.calls), 2)
        again = fake.calls[1][2]["contents"][0]["parts"][1]["text"]
        self.assertIn("could not be filed", again)
        self.assertIn("hardly moves", again)
        fake = FakeGemini(answer(main_character=""))
        self.cat.story.filed["films"].clear()
        r = self.reader()
        self.assertEqual(self.run_with(r, fake), 0)                         # wrong twice: left for the next round
        self.assertEqual(len(fake.calls), 2)
        self.assertIn("main_character is missing", r.state["error"])

    def test_the_free_tier_reads_a_few_a_day_and_nothing_is_read_while_a_film_plays(self):
        fake = FakeGemini(answer())
        r = self.reader(shapes_gemini_tier="free")
        r.log.update(day=datetime.date.today().isoformat(), today=gemreader.FREE_PER_DAY)
        self.assertEqual(self.run_with(r, fake), 0)
        r.log["day"] = "2000-01-01"
        self.now["playing"] = True
        self.assertEqual(self.run_with(r, fake), 0)
        self.assertEqual(fake.calls, [])
        self.now["playing"] = False
        self.assertEqual(self.run_with(r, fake), 1)

    def test_a_limit_stops_the_round_and_the_key_is_never_in_a_message(self):
        r = self.reader()
        self.assertEqual(self.run_with(r, FakeGemini(error=429)), 0)
        self.assertIn("429", r.state["error"])
        self.assertNotIn(KEY, r.state["error"])
        self.assertIn("[redacted]", r.state["error"])
        self.assertIsNone(self.cat.story.get("tmdb-movie-1"))

    def test_trying_a_film_already_read_files_nothing_and_compares(self):
        self.cat.story.packets()
        with open(os.path.join(self.cat.story.to_read, "tmdb-movie-1.json")) as f:
            pk = json.load(f)
        old = answer(key=pk["key"], inputs=pk["inputs"], reader="claude:claude-opus-5-5", date="2026-12-31")
        os.makedirs(self.cat.story.read)
        with open(os.path.join(self.cat.story.read, "tmdb-movie-1.json"), "w") as f:
            json.dump(old, f)
        self.assertEqual(self.cat.story.import_()["filed"], ["tmdb-movie-1"])
        tp = answer()["turning_points"]
        tp["climax"]["slice"] = 95
        r = self.reader()
        with mock.patch("foyer_lib.gemreader.urllib.request.urlopen", FakeGemini(answer(main_character="cooper", turning_points=tp))):
            got = r.try_one("tmdb-movie-1")
        self.assertEqual((got["r"], got["same_character"], got["turns"]["climax"], got["problems"]), (1.0, True, [95, 90], []))
        self.assertEqual(self.cat.story.get("tmdb-movie-1")["reader"], "claude:claude-opus-5-5")   # nothing filed
        with self.assertRaises(ValueError):
            r.try_one("tmdb-movie-9")

    def test_pearson(self):
        self.assertEqual(gemreader.pearson([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertEqual(gemreader.pearson([1, 2, 3], [3, 2, 1]), -1.0)
        self.assertIsNone(gemreader.pearson([1, 1, 1], [1, 2, 3]))


if __name__ == "__main__":
    unittest.main()
