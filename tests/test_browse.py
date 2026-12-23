"""The Discover lists: what TMDB is asked, and what is made of its answer."""
import datetime
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import autoscene, browse, tmdb  # noqa: E402
from foyer_lib.catalog import Catalog  # noqa: E402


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


class JoinedSeries(unittest.TestCase):
    """A whole series joined into one file: matched to the series on TMDB, still played as one title."""
    def fetch(self, title, match):
        got = []
        cat = types.SimpleNamespace(meta={}, store=types.SimpleNamespace(s={"match": {"t": match} if match else {}}), _shelf_seed=lambda t: 5,
                                    tmdb=types.SimpleNamespace(movie=lambda i: got.append(("movie", i)) or {"tmdb_id": i, "kind": "movie", "runtime": 90},
                                                               tv=lambda i, s: got.append(("tv", i)) or {"tmdb_id": i, "kind": "tv", "runtime": 50}))
        cat.meta_key = lambda t: "k"
        Catalog._fetch_title(cat, title)
        return got, cat.meta["k"]

    def test_the_match_says_whether_to_ask_for_a_film_or_a_series(self):
        film, show = {"id": "t", "kind": "film"}, {"id": "t", "kind": "show"}
        got, meta = self.fetch(film, {"kind": "tv", "id": 68595})
        self.assertEqual(got, [("tv", 68595)])
        self.assertIsNone(meta["runtime"])                       # one episode's length would be wrong for the file
        self.assertEqual(self.fetch(film, {"kind": "movie", "id": 7})[0], [("movie", 7)])
        self.assertEqual(self.fetch(film, None)[0], [("movie", 5)])
        self.assertEqual(self.fetch(show, {"kind": "tv", "id": 9})[0], [("tv", 9)])

    def test_a_film_with_the_same_number_is_another_title(self):
        joined = {"kind": "film", "meta": {"tmdb_id": 68595, "kind": "tv"}}
        film = {"kind": "film", "meta": {"tmdb_id": 68595, "kind": "movie"}}
        self.assertNotEqual(tmdb.key(joined), tmdb.key(film))
        self.assertEqual(tmdb.key({"kind": "film", "meta": {"tmdb_id": 1}}), (False, 1))
        self.assertIsNone(autoscene._tmdb_key(joined))           # the book's series times are per episode
        self.assertEqual(autoscene._tmdb_key(film), "movie:68595")


if __name__ == "__main__":
    unittest.main()
