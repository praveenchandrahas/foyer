"""Story shapes, part 3, step 2: each film's plot from the English Wikipedia (TMDB -> Wikidata -> the article)."""
import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import plots, tmdb  # noqa: E402

STORY = "Cooper, a widowed former pilot, farms on a dying Earth. " * 12
ARTICLE = f"""Interstellar is a 2014 film.

== Plot ==
{STORY}

=== Ending ===
They return.

== Cast ==
Matthew McConaughey as Cooper
"""


class PlotOf(unittest.TestCase):
    def test_the_plot_section_without_its_subheadings(self):
        got = plots.plot_of(ARTICLE)
        self.assertTrue(got.startswith("Cooper, a widowed"))
        self.assertTrue(got.endswith("They return."))
        self.assertNotIn("Ending", got)
        self.assertNotIn("McConaughey", got)

    def test_other_names_for_it_and_none(self):
        self.assertEqual(plots.plot_of("Intro\n== Plot summary ==\nA B.\n== Reception ==\nGood."), "A B.")
        self.assertEqual(plots.plot_of("Intro\n==  Synopsis  ==\nA B.\n"), "A B.")
        self.assertEqual(plots.plot_of("Intro\n== Production ==\nShot in 2013.\n"), "")


class FakeWeb:
    """Wikidata and Wikipedia as urlopen sees them."""
    def __init__(self, article=ARTICLE, enwiki="Interstellar (film)", items=("Q13417189",), tmdb_ids=("157336",), busy=0):
        self.article, self.enwiki, self.items, self.tmdb_ids, self.calls = article, enwiki, list(items), set(tmdb_ids), []
        self.busy = busy                                  # this many 429s from Wikipedia first

    def __call__(self, req, timeout=None):
        u = urllib.parse.urlsplit(req.full_url)
        q = dict(urllib.parse.parse_qsl(u.query))
        self.calls.append((u.netloc, q, req.get_header("User-agent")))
        if u.netloc == "query.wikidata.org":
            q = dict(urllib.parse.parse_qsl(req.data.decode()))
            self.calls[-1] = (u.netloc, q, req.get_header("User-agent"))
            prop = re.search(r"wdt:(P\d+)", q["query"]).group(1)
            rows = []
            for v in re.findall(r'"([^"]+)"', q["query"].split("}")[0]):
                if prop == "P345" or v in self.tmdb_ids:
                    for i in self.items:
                        row = {"v": {"value": v}, "item": {"value": "http://www.wikidata.org/entity/" + i}}
                        if self.enwiki:
                            row["article"] = {"value": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(self.enwiki.replace(" ", "_"))}
                        rows.append(row)
            return io.BytesIO(json.dumps({"results": {"bindings": rows}}).encode())
        if u.netloc == "www.wikidata.org":
            links = {"enwiki": {"title": self.enwiki}} if self.enwiki else {}
            return io.BytesIO(json.dumps({"entities": {q["ids"]: {"sitelinks": links}}}).encode())
        if u.netloc == "en.wikipedia.org":
            if self.busy:
                self.busy -= 1
                raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "5"}, io.BytesIO(b""))
            if self.article is None:
                raise urllib.error.HTTPError(req.full_url, 503, "busy", {}, io.BytesIO(b""))
            return io.BytesIO(json.dumps({"query": {"pages": [{"title": q["titles"], "extract": self.article,
                                                               "revisions": [{"revid": 42}]}]}}).encode())
        raise AssertionError(req.full_url)


class FakeTmdb:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def ok(self):
        return True

    def get(self, path, **params):
        self.asked.append(path)
        a = self.answers.get(path)
        if isinstance(a, Exception):
            raise a
        return a


class Find(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.titles = [{"id": x, "kind": "film", "title": x.upper()} for x in ("a", "b", "c")]
        self.keys = {"a": "tmdb-movie-157336", "b": "tmdb-movie-22", "c": "local-c"}
        self.now = {"playing": False}
        self.tmdb = FakeTmdb({"/movie/157336/external_ids": AssertionError("Wikidata had it: TMDB isn't asked"),
                              "/movie/22/external_ids": {"wikidata_id": None, "imdb_id": "tt0000022"}})
        self.cat = types.SimpleNamespace(tmdb=self.tmdb, player=types.SimpleNamespace(now=self.now),
                                         shapes=types.SimpleNamespace(films=lambda: [(t, {}) for t in self.titles]),
                                         score_key=lambda t: self.keys[t["id"]])

    def new(self, web):
        return plots.Plots({"data_dir": self.tmp.name}, self.cat, wiki=plots.Wiki(urlopen=web, gap=0))

    def test_the_tmdb_id_on_wikidata_to_the_plot_kept_with_where_it_came_from(self):
        web = FakeWeb()
        p = self.new(web)
        self.assertEqual(p.one(self.titles[0]), "kept")
        got = p.get("tmdb-movie-157336")
        self.assertTrue(got["plot"].startswith("Cooper"))
        self.assertEqual((got["page"], got["revid"]), ("Interstellar (film)", 42))
        self.assertEqual(got["url"], "https://en.wikipedia.org/wiki/Interstellar_%28film%29")
        self.assertTrue(all("Foyer" in ua for _, _, ua in web.calls))
        self.assertEqual([re.search(r"wdt:(P\d+)", c[1]["query"]).group(1) for c in web.calls if "query" in c[1]], ["P4947"])
        self.assertEqual([c[0] for c in web.calls], ["query.wikidata.org", "en.wikipedia.org"])          # the article came with the item
        self.assertEqual(self.tmdb.asked, [])
        self.assertEqual(plots.Plots({"data_dir": self.tmp.name}, self.cat).get("tmdb-movie-157336")["plot"], got["plot"])   # kept on disk
        self.assertEqual(p.one(self.titles[0]), "skipped")                               # and not asked again

    def test_failing_that_tmdb_then_the_imdb_id_find_the_item_but_never_a_guess(self):
        web = FakeWeb()
        p = self.new(web)
        self.assertEqual(p.one(self.titles[1]), "kept")
        self.assertEqual([re.search(r'wdt:(P\d+) ', c[1]["query"]).group(1) + "=" + re.search(r'"([^"]+)"', c[1]["query"]).group(1)
                          for c in web.calls if "query" in c[1]], ["P4947=22", "P345=tt0000022"])
        self.assertEqual(self.tmdb.asked, ["/movie/22/external_ids"])
        web2 = FakeWeb(items=("Q1", "Q2"))
        p2 = plots.Plots({"data_dir": tempfile.mkdtemp(dir=self.tmp.name)}, self.cat, wiki=plots.Wiki(urlopen=web2, gap=0))
        self.assertEqual(p2.one(self.titles[1]), "failed")
        self.assertEqual(p2.status()["without"], {"no Wikidata item": 1})

    def test_what_counts_as_no_plot_and_when_it_is_asked_again(self):
        p = self.new(FakeWeb(article="Intro\n== Plot ==\nToo short.\n"))
        self.assertEqual(p.one(self.titles[0]), "failed")
        self.assertEqual(p.one(self.titles[2]), "failed")                                 # not a TMDB film
        self.assertEqual(p.status()["without"], {"its plot section is a stub": 1, "no TMDB id": 1})
        self.assertEqual(p.one(self.titles[0]), "skipped")                               # tried: a week's wait
        p.index["films"]["tmdb-movie-157336"]["tried"] -= plots.RETRY_S + 1
        p.wiki.urlopen = FakeWeb()
        self.assertEqual(p.one(self.titles[0]), "kept")
        p3 = self.new(FakeWeb(enwiki=None))                                              # an item without an English article
        p3.index["films"].clear()
        self.assertEqual(p3.one(self.titles[0]), "failed")
        self.assertIn("no English Wikipedia article", p3.status()["without"])

    def test_a_network_failure_is_not_a_verdict_and_ends_the_round(self):
        p = self.new(FakeWeb(article=None))
        self.assertEqual(p.one(self.titles[0]), "offline")
        self.assertIn("503", p.state["error"])
        self.assertNotIn("tmdb-movie-157336", p.index["films"])
        self.assertEqual(p.run(), 0)
        self.assertEqual(p.index["films"], {})                                           # it stopped at the first film
        self.tmdb.answers["/movie/22/external_ids"] = tmdb.Offline("TMDB not reachable")    # needed only by b: the round goes on
        p.wiki.urlopen = FakeWeb()
        self.assertEqual(p.run(), 1)
        self.assertNotIn("tmdb-movie-22", p.index["films"])
        self.assertIn("tmdb-movie-157336", p.index["films"])
        self.assertEqual(self.tmdb.asked, ["/movie/22/external_ids"])

    def test_too_many_requests_is_waited_out_then_given_up(self):
        slept = []
        p = plots.Plots({"data_dir": self.tmp.name}, self.cat, wiki=plots.Wiki(urlopen=FakeWeb(busy=2), gap=0, sleep=slept.append))
        self.assertEqual(p.one(self.titles[0]), "kept")
        self.assertEqual(slept, [5.0, 5.0])                                               # as long as it asked
        p.index["films"].clear()
        p.wiki = plots.Wiki(urlopen=FakeWeb(busy=99), gap=0, sleep=slept.append)
        self.assertEqual(p.one(self.titles[0]), "offline")
        self.assertIn("429", p.state["error"])

    def test_the_round_stops_for_a_film(self):
        p = self.new(FakeWeb())
        self.now["playing"] = True
        self.assertEqual(p.run(), 0)
        self.assertEqual(self.tmdb.asked, [])
        self.now["playing"] = False
        self.assertEqual(p.run(), 2)
        st = p.status()
        self.assertEqual((st["have"], st["without"]), (2, {"no TMDB id": 1}))
        self.assertGreater(st["words"], 100)
        self.assertIsNotNone(st["last"])


if __name__ == "__main__":
    unittest.main()
