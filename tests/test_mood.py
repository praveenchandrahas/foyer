"""A mood for tonight: the words read for the clock and the picture lane, and the films ranked (mood.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import mood  # noqa: E402


class Words(unittest.TestCase):
    def test_the_running_time_is_taken_out_of_the_words(self):
        a = mood.parse("epic battles, under 2 hours")
        self.assertEqual((a["text"], a["max"], a["min"]), ("epic battles", 120, None))
        self.assertEqual(mood.parse("something quiet less than 90 minutes")["max"], 90)
        self.assertEqual(mood.parse("a long space adventure over two and a half hours")["min"], None)     # numbers in words aren't read
        self.assertEqual(mood.parse("a space adventure over 2 and a half hours")["min"], 150)
        self.assertEqual(mood.parse("under an hour")["max"], 60)
        self.assertEqual(mood.parse("something short and fun")["max"], mood.SHORT_MIN)
        self.assertEqual(mood.parse("  ")["text"], "a film")

    def test_what_the_words_ask_of_the_picture(self):
        self.assertEqual(mood.parse("big, loud and colourful")["traits"], {"colour": 1})
        self.assertEqual(mood.parse("dark and gritty, grey")["traits"], {"bright": -1, "colour": -1})
        self.assertEqual(mood.parse("a sunny beach")["traits"], {"bright": 1})
        self.assertEqual(mood.parse("quiet and sad")["traits"], {})


class Heard(unittest.TestCase):
    def test_the_words_to_listen_for(self):
        self.assertEqual(mood.stem("rainy"), mood.stem("rains"))
        self.assertEqual(mood.stem("crackling"), mood.stem("crackle"))
        got = mood.heard_stems("something cosy and rainy")
        self.assertTrue({("rain",), ("fireplac",), ("crackl", "fir"), ("thunder",)} <= got)
        self.assertFalse({("someth",), ("something",), ("and",), ("cos",), ("fir",)} & got)    # a gun "fires" in SDH: not cosy
        self.assertIn(("thunder",), mood.heard_stems("a thunderstorm"))
        self.assertIn(("gunfir",), mood.heard_stems("epic battles"))                        # "battles" is "battle"
        self.assertNotIn("dark", mood.heard_stems("dark and sad"))                          # a word for the picture, not the sound

    def test_cues_per_hour_and_a_few_shown(self):
        cs = [{"at": 10.4, "sounds": ["thunder rumbles"], "music": []}, {"at": 20, "sounds": ["rain pattering", "thunder rumbles"], "music": []},
              {"at": 30, "sounds": [], "music": ["soft piano music"]}, {"at": 40, "sounds": ["thunder rumbles"], "music": []}]
        h = mood.heard(cs)
        self.assertEqual(h["stems"]["thunder"], 3)
        self.assertEqual(mood.hits(h, {("thunder",)}, 60), (3.0, [[10, "thunder rumbles"]]))   # the same cue shown once
        self.assertEqual(mood.hits(h, {("piano",), ("rain",)}, 120), (1.0, [[20, "rain pattering"], [30, "soft piano music"]]))
        self.assertEqual(mood.hits(h, {("rain", "thunder")}, 60)[0], 0.0)                   # a phrase's words in one cue only
        self.assertIsNone(mood.heard([{"at": 1, "sounds": [], "music": ["♪"]}]))           # no sound cues: not SDH
        self.assertEqual(mood.hits(None, {("rain",)}, 90), (None, []))


class Ranking(unittest.TestCase):
    def test_places_and_levels(self):
        self.assertEqual(mood.places([3, 1, 2]), [1.0, 0.0, 0.5])
        self.assertEqual(mood.places([1, 1, 2]), [0.25, 0.25, 1.0])
        self.assertEqual(mood.places([7]), [1.0])
        rows = [[0, 0, 0, 400, 30, 0], None, [0, 0, 0, 600, 50, 0], [0, 0, 0, 0, 0, 100]]
        self.assertEqual(mood.levels(rows, upto=3), (500.0, 40.0))         # the credits after `upto` left out, a gap skipped
        self.assertIsNone(mood.levels([None]))

    def test_the_likeness_counts_once_and_each_thing_asked_half_as_much(self):
        films = [{"key": "a", "likeness": 0.12, "bright": 200, "colour": 10}, {"key": "b", "likeness": 0.11, "bright": 800, "colour": 60},
                 {"key": "c", "likeness": 0.10, "bright": 500, "colour": 50}, {"key": "d", "likeness": 0.05, "bright": None, "colour": None}]
        self.assertEqual([f["key"] for f in mood.rank([dict(f) for f in films], {})], ["a", "b", "c", "d"])
        got = mood.rank([dict(f) for f in films], {"colour": 1})
        self.assertEqual([f["key"] for f in got], ["b", "a", "c", "d"])      # one place up for the most colourful
        b = got[0]
        self.assertEqual(b["parts"], {"picture": 0.667, "colour": 1.0})
        self.assertEqual(b["score"], round((0.667 + 0.5 * 1.0) / 1.5, 3))
        self.assertEqual(got[3]["parts"]["colour"], 0.5)                     # no picture lane: neither for nor against
        dark = mood.rank([dict(f) for f in films], {"bright": -1})
        self.assertEqual(dark[0]["key"], "a")
        two = mood.rank([dict(f) for f in films[:2]], {"colour": 1})         # the likeness leads: the words only fold in
        self.assertEqual([f["key"] for f in two], ["a", "b"])
        self.assertEqual(mood.rank([], {"bright": 1}), [])

    def test_what_is_heard_folds_in_like_a_trait_and_no_cues_is_neutral(self):
        films = [{"key": "a", "likeness": 0.12, "heard": 0.0}, {"key": "b", "likeness": 0.11, "heard": 4.0},
                 {"key": "c", "likeness": 0.10, "heard": None}, {"key": "d", "likeness": 0.05, "heard": 0.0}]
        got = mood.rank([dict(f) for f in films], {"heard": 1})
        self.assertEqual([f["key"] for f in got], ["b", "a", "c", "d"])                    # one place up for the rain
        self.assertEqual(got[2]["parts"]["heard"], 0.5)


if __name__ == "__main__":
    unittest.main()
