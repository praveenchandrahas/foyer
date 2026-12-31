"""Story shapes, part 3, step 4: reading packets, the readers' answers checked and filed."""
import json
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import cues, story  # noqa: E402

SRT = "".join(f"{i + 1}\n00:{i // 6:02d}:{(i % 6) * 10:02d},000 --> 00:{i // 6:02d}:{(i % 6) * 10 + 2:02d},000\n"
              + ("[thunder rumbles]\nCOOPER: Line %d\n\n" % i if i % 7 == 0 else "Line %d\n\n" % i) for i in range(120))


def answer(pk, **over):
    a = {"key": pk["key"], "inputs": pk["inputs"], "reader": "claude:claude-opus-5-5", "date": "2026-12-31", "main_character": "Cooper",
         "arc": [round(-1 + 2 * i / 99, 3) for i in range(100)],
         "turning_points": {k: {"slice": s, "line": f"{k} happens"} for (k, _, _), s in zip(story.TURNS, (10, 25, 50, 75, 90))}}
    a.update(over)
    return a


class Slices(unittest.TestCase):
    def test_lines_go_to_their_slice_and_nothing_after_the_credits(self):
        cs = cues.parse(SRT)                                  # a line every 10 s for 20 minutes
        got = story.slice_lines(cs, 1000)                     # credits at 1000 s: 10 s slices
        self.assertEqual(len(got), 100)
        self.assertEqual(got[0], ["[thunder rumbles] / COOPER: Line 0"])     # cues kept, as written
        self.assertEqual(got[99], ["Line 99"])
        self.assertEqual(sum(len(x) for x in got), 100)       # the 20 lines after 1000 s are left out

    def test_the_instructions_name_the_format(self):
        for k, _, _ in story.TURNS:
            self.assertIn(f'"{k}"', story.HOW_TO)
        self.assertIn('"arc"', story.HOW_TO)
        self.assertIn("version 1", story.HOW_TO)


class Check(unittest.TestCase):
    pk = {"key": "tmdb-movie-1", "inputs": "abc"}

    def test_a_good_answer(self):
        self.assertEqual(story.check(answer(self.pk), self.pk), [])

    def test_what_is_refused(self):
        bad = lambda **o: story.check(answer(self.pk, **o), self.pk)
        self.assertIn("other inputs", " ".join(bad(inputs="old")))
        self.assertTrue(bad(reader="me"))
        self.assertTrue(bad(date="31/12/2026"))
        self.assertTrue(bad(main_character=" "))
        self.assertTrue(bad(arc=[0.5] * 99))
        self.assertTrue(bad(arc=[0.5] * 99 + [2]))
        self.assertTrue(bad(arc=[True] * 100))
        self.assertIn("hardly moves", " ".join(bad(arc=[0.1] * 100)))
        tp = answer(self.pk)["turning_points"]
        tp["major_setback"]["slice"] = 40                     # before the point of no return
        self.assertIn("later slice", " ".join(bad(turning_points=tp)))
        tp = answer(self.pk)["turning_points"]
        tp["climax"] = {"slice": 100, "line": "x"}
        self.assertTrue(bad(turning_points=tp))
        tp = answer(self.pk)["turning_points"]
        tp["opportunity"]["line"] = "x" * 200
        self.assertTrue(bad(turning_points=tp))
        self.assertEqual(story.check([], self.pk), ["the answer isn't a JSON object"])


class Packets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        subdir = os.path.join(d, "shapes", "subs")
        os.makedirs(subdir)
        with open(os.path.join(subdir, "a.srt"), "w") as f:
            f.write(SRT)
        self.titles = [{"id": "a", "kind": "film", "title": "A", "meta": {"title": "Interstellar", "year": 2014}},
                       {"id": "b", "kind": "film", "title": "B"}]
        keys = {"a": "tmdb-movie-1", "b": "tmdb-movie-2"}
        self.index = {"films": {"tmdb-movie-1": {"file": "a.srt", "at": 1, "cues": 120}}}
        self.plot = {"plot": "Cooper leaves.", "page": "Interstellar (film)", "revid": 7, "url": "https://en.wikipedia.org/wiki/Interstellar_(film)"}
        self.secs = 1000
        subs = types.SimpleNamespace(index=self.index, file=lambda k: os.path.join(subdir, "a.srt") if k == "tmdb-movie-1" and self.index["films"].get(k) else None,
                                     cues=lambda k: cues.parse(SRT))
        sh = types.SimpleNamespace(films=lambda: [(t, {}) for t in self.titles], arcs=lambda t: {"secs": self.secs})
        self.cat = types.SimpleNamespace(shapes=sh, subs=subs, plots=types.SimpleNamespace(get=lambda k: self.plot),
                                         score_key=lambda t: keys[t["id"]])
        self.s = story.Story({"data_dir": d}, self.cat)

    def read(self, name):
        with open(os.path.join(self.s.to_read, name)) as f:
            return json.load(f)

    def write_answer(self, a):
        os.makedirs(self.s.read, exist_ok=True)
        with open(os.path.join(self.s.read, "tmdb-movie-1.json"), "w") as f:
            json.dump(a, f)

    def test_a_packet_for_each_film_that_can_be_read(self):
        self.assertEqual(self.s.packets(), {"written": 1, "waiting": 1, "read": 0, "not_ready": 1})
        self.assertTrue(os.path.exists(os.path.join(self.s.to_read, "HOW-TO-READ.md")))
        pk = self.read("tmdb-movie-1.json")
        self.assertEqual((pk["title"], pk["year"], pk["secs"], len(pk["slices"])), ("Interstellar", 2014, 1000, 100))
        self.assertEqual(pk["slices"][1], {"i": 1, "from": 10, "to": 20, "lines": ["Line 1"]})
        self.assertEqual(pk["plot"], "Cooper leaves.")
        self.assertIn("revision 7", pk["plot_from"])
        self.assertEqual(self.s.packets()["written"], 0)                  # unchanged: not written again

    def test_a_screenplay_s_scenes_go_in_the_packet_and_only_its_film_is_read_again(self):
        before = self.s.inputs_of("tmdb-movie-1")[0]
        self.cat.scripts = types.SimpleNamespace(get=lambda k: None, scenes=lambda *a: None)
        self.assertEqual(self.s.inputs_of("tmdb-movie-1")[0], before)                  # none found: the filed reading stands
        got = {"source": "imsdb", "site": "IMSDb", "url": "https://imsdb.com/scripts/Interstellar.html", "overlap": 0.3, "at": 5}
        self.cat.scripts = types.SimpleNamespace(get=lambda k: got, scenes=lambda k, cs, secs, n: [["EXT. FARM - DAY: Dust."] if i == 3 else [] for i in range(n)])
        self.assertNotEqual(self.s.inputs_of("tmdb-movie-1")[0], before)
        self.s.packets()
        pk = self.read("tmdb-movie-1.json")
        self.assertEqual(pk["slices"][3]["script"], ["EXT. FARM - DAY: Dust."])
        self.assertEqual(pk["slices"][4]["script"], [])
        self.assertIn("IMSDb: https://imsdb.com/scripts/Interstellar.html (holds 30%", pk["script_from"])
        self.assertIn("`script`", story.HOW_TO)

    def test_an_answer_is_filed_and_the_packet_taken_away_until_the_inputs_change(self):
        self.s.packets()
        pk = self.read("tmdb-movie-1.json")
        self.write_answer(answer(pk, arc=[0.0] * 100))
        got = self.s.import_()
        self.assertEqual(got["filed"], [])
        self.assertIn("hardly moves", " ".join(got["refused"]["tmdb-movie-1.json"]))
        self.write_answer(answer(pk))
        self.assertEqual(self.s.import_(), {"filed": ["tmdb-movie-1"], "refused": {}})
        self.assertFalse(os.path.exists(os.path.join(self.s.to_read, "tmdb-movie-1.json")))
        st = story.Story({"data_dir": self.tmp.name}, self.cat).get("tmdb-movie-1")         # kept on disk
        self.assertEqual((st["main_character"], st["reader"], st["current"], st["turning_points"]["climax"]["slice"]),
                         ("Cooper", "claude:claude-opus-5-5", True, 90))
        self.assertEqual(self.s.import_(), {"filed": [], "refused": {}})                     # the answer left there isn't a problem
        self.assertEqual(self.s.packets(), {"written": 0, "waiting": 0, "read": 1, "not_ready": 1})
        self.assertEqual(self.s.status(), {"read": {"claude": 1}, "current": 1, "waiting": 0, "to_read": self.s.to_read, "gemini": None})
        self.plot = dict(self.plot, revid=8)                              # the article was edited: read again
        self.assertFalse(self.s.get("tmdb-movie-1")["current"])
        self.assertEqual(self.s.packets()["written"], 1)
        self.assertTrue(self.s.import_()["refused"]["tmdb-movie-1.json"][0].startswith("it was made from other inputs"))

    def test_a_packet_whose_film_is_gone_is_taken_away(self):
        self.s.packets()
        self.index["films"].clear()
        self.assertEqual(self.s.packets()["not_ready"], 2)
        self.assertFalse(os.path.exists(os.path.join(self.s.to_read, "tmdb-movie-1.json")))


if __name__ == "__main__":
    unittest.main()
