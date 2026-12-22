"""The Discover lists: what TMDB is asked, and what is made of its answer."""
import datetime
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import browse, tmdb  # noqa: E402


class Lists(unittest.TestCase):
    def setUp(self):
        t = {f"t{i}": {"id": f"t{i}", "kind": "film", "meta": {"tmdb_id": 100 + i, "lang": "te"}} for i in range(5)}
        t["s"] = {"id": "s", "kind": "show", "meta": {"tmdb_id": 7, "lang": "ja"}}
        t["n"] = {"id": "n", "kind": "film", "meta": None}
        self.cat = mock.Mock(titles=t)
        self.cat.tmdb._cand = tmdb.Tmdb._cand
        self.get = self.cat.tmdb.get
        self.get.return_value = {"total_pages": 3, "results": [
            {"id": 101, "title": "Mine", "release_date": "2020-01-02", "vote_average": 7.26, "vote_count": 50},
            {"id": 7, "title": "New", "release_date": "", "vote_average": 9, "vote_count": 1}]}
        self.b = browse.Browse(self.cat)

    def test_what_you_have_is_marked_by_kind(self):
        a, b = self.b.page("trending")["items"]
        self.assertEqual((a["have"], a["rating"], a["year"]), ("t1", 7.3, 2020))
        self.assertEqual((b["have"], b["rating"], b["year"]), (None, None, None))      # 7 is a series here, not this film
        self.assertEqual([x["have"] for x in self.b.page("trending-tv")["items"]], [None, "s"])

    def test_dates_genres_and_pages(self):
        self.b.page("home", 2, "28")
        p = self.get.call_args[1]
        self.assertEqual((p["release_date.lte"], p["with_genres"], p["page"]), (str(datetime.date.today()), 28, 2))
        self.assertFalse(self.b.page("home", 3)["more"])
        self.b.page("trending", 1, "28")
        self.assertEqual(self.get.call_args[0][0], "/discover/movie")

    def test_answers_are_kept_and_failures_are_not(self):
        self.get.return_value = None
        self.assertEqual(self.b.page("top")["items"], [])
        self.get.return_value = {"results": []}
        self.b.page("top")
        self.b.page("top")
        self.assertEqual(self.get.call_count, 2)

    def test_a_row_for_a_language_you_have_much_of(self):
        self.assertEqual([x["key"] for x in self.b.lists() if x["key"].startswith("lang-")], ["lang-te"])
        self.b.page("lang-te")
        self.assertEqual(self.get.call_args[1]["with_original_language"], "te")
        with self.assertRaises(KeyError):
            self.b.page("lang-../x")


if __name__ == "__main__":
    unittest.main()
