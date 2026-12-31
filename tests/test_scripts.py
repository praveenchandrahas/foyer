"""Story shapes, part 3, step 3: screenplays, found by title and year, kept only when their dialogue overlaps the
film's subtitles, and their scenes placed on the film's time."""
import io
import os
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import cues, scripts  # noqa: E402

SCENES = 45


def said(k, tag="s"):
    """Scene k's dialogue: words no other scene has."""
    return [" ".join(f"{tag}{k}w{j}" for j in range(i, i + 6)) for i in (0, 6, 12)]


def screenplay(n=SCENES, tag="s", heads=True, quiet=()):
    """A screenplay laid out as they are: headings and action at the margin, names and dialogue indented, page numbers
    and CONTINUED lines between."""
    out = []
    for k in range(n):
        out.append(f"{k + 1:<5}{'INT' if k % 2 else 'EXT'}. PLACE {k} - DAY{'':30}{k + 1}" if heads else f"Place {k}.")
        out.append("")
        out.append(f"     Cooper does thing {k} in the dust, slowly and with care.")
        out.append("")
        if k not in quiet:
            out += ["                         COOPER", "                    (beat)"] + [f"               {line}" for line in said(k, tag)] + [""]
        out += [f"{'':60}{k + 2}.", "     CONTINUED:", ""]
    return "\n".join(out)


def subtitles(n=SCENES, moved=None):
    """SubRip with scene k's lines at 20 k + 5 s (scene `moved` said at 800 s instead)."""
    out, i = [], 1
    for k in range(n):
        for j, line in enumerate(said(k)):
            at = (800 if k == moved else 20 * k + 5) + 2 * j
            out.append(f"{i}\n00:{at // 60:02d}:{at % 60:02d},000 --> 00:{at // 60:02d}:{at % 60:02d},900\n{line}\n")
            i += 1
    return "\n".join(out)


class Text(unittest.TestCase):
    def test_names_as_the_sites_spell_them(self):
        self.assertEqual(scripts.slug("Mission: Impossible - Fallout", 2018), "mission-impossible-fallout-2018")
        self.assertEqual(scripts.slug("Ocean's Eleven", 2001), "oceans-eleven-2001")
        self.assertEqual(scripts.key_of("Dark Knight, The"), scripts.key_of("The Dark Knight"))
        self.assertEqual(scripts.key_of("Fast &amp; Furious"), scripts.key_of("Fast and Furious"))

    def test_overlap_is_the_share_of_the_subtitles_runs_in_the_screenplay(self):
        sub = [w for c in cues.parse(subtitles()) for w in scripts.words(c["speech"])]
        self.assertGreater(scripts.overlap(sub, screenplay()), 0.8)                          # runs across scenes aren't in it
        self.assertEqual(scripts.overlap(sub, screenplay(tag="x")), 0.0)                 # another film
        self.assertIsNone(scripts.overlap(sub[:50], screenplay()))                         # too few lines to vouch

    def test_a_page_s_screenplay_is_its_pre(self):
        page = "<html><head><style>p{}</style></head><body><a>menu</a><pre><b>INT. A - DAY</b>\n" + "x &amp; y\n" * 400 + "</pre></body></html>"
        got = scripts.html_text(page)
        self.assertTrue(got.startswith("INT. A - DAY"))
        self.assertIn("x & y", got)
        self.assertNotIn("menu", got)


class Scenes(unittest.TestCase):
    def test_headings_action_and_dialogue_told_apart(self):
        sc = scripts.split_scenes(screenplay())
        self.assertEqual(len(sc), SCENES)
        self.assertEqual(sc[1]["heading"], "INT. PLACE 1 - DAY")                           # scene numbers off
        self.assertEqual(sc[1]["action"], "Cooper does thing 1 in the dust, slowly and with care.")
        self.assertEqual(sc[1]["dialogue"], " ".join(said(1)))                              # no names, (beat)s or page lines
        self.assertEqual(scripts.split_scenes(screenplay(heads=False)), [])

    def test_scenes_are_placed_by_their_dialogue_in_order(self):
        sc = scripts.split_scenes(screenplay(quiet=(20,)))
        times = scripts.place(sc, cues.parse(subtitles(moved=10)), 1000)
        self.assertAlmostEqual(times[3], 67, delta=3)                                      # 20 * 3 + 5, its lines' median
        self.assertTrue(200 < times[10] < 225)                                              # said out of order: between 9 and 11
        self.assertTrue(times[19] < times[20] < times[21])                                 # no dialogue: between its neighbours
        self.assertEqual(times, sorted(times))
        self.assertIsNone(scripts.place(sc, cues.parse(subtitles()), 600)[40])             # after the credits
        sl = scripts.scene_lines(sc, times, 1000, 100)
        self.assertEqual(len(sl), 100)
        self.assertEqual(sl[6], ["INT. PLACE 3 - DAY: Cooper does thing 3 in the dust, slowly and with care."])


class FakeWeb:
    """The three sites as urlopen sees them: {url path or full url: (status, body, content type)}."""
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, req, timeout=None):
        u = urllib.parse.urlsplit(req.full_url)
        url = u.scheme + "://" + u.netloc + urllib.parse.unquote(u.path)
        self.calls.append((url, req.get_header("User-agent")))
        status, body, ctype = self.pages.get(url, (404, b"", "text/html"))
        if status != 200:
            raise urllib.error.HTTPError(req.full_url, status, "no", {}, io.BytesIO(b""))
        r = io.BytesIO(body if isinstance(body, bytes) else body.encode())
        r.headers = {"Content-Type": ctype}
        return r


def sites(imsdb=None, daily=None, slug=None, imsdb_status=200):
    ss = "https://assets.scriptslug.com/live/pdf/scripts/interstellar-2014.pdf"
    p = {"https://imsdb.com/all-scripts.html": (200, '<a href="/Movie Scripts/Interstellar Script.html" title="Interstellar Script">Interstellar</a>'
                                                     '<a href="/Movie Scripts/Up Script.html" title="Up Script">Up</a>', "text/html"),
         "https://www.dailyscript.com/movie.html": (200, '<a href="scripts/inter.html">Interstellar</a>&nbsp;by J. Nolan&nbsp;2014\n'
                                                         '<a href="scripts/old.html">Interstellar</a>&nbsp;by Someone&nbsp;1990\n'
                                                         '<a href="scripts/inter.doc">Interstellar</a>&nbsp;by J. Nolan&nbsp;2014\n', "text/html"),
         "https://www.dailyscript.com/movie_n-z.html": (200, "", "text/html"),
         ss: (403, b"", "text/html")}
    if imsdb is not None:
        p["https://imsdb.com/Movie Scripts/Interstellar Script.html"] = (imsdb_status, '<a href="/scripts/Interstellar.html">Read</a>', "text/html")
        p["https://imsdb.com/scripts/Interstellar.html"] = (200, "<html><pre>" + imsdb + "</pre></html>", "text/html")
    if daily is not None:
        p["https://www.dailyscript.com/scripts/inter.html"] = (200, "<html><pre>" + daily + "</pre></html>", "text/html")
    if slug is not None:
        p[ss] = (200, b"%PDF-" + slug.encode(), "application/pdf")
    return p


class Find(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.srt = os.path.join(d, "a.srt")
        with open(self.srt, "w") as f:
            f.write(subtitles())
        self.pdf = os.path.join(d, "pdftotext")                 # stands in for poppler's: the "PDF" is the text after its marker
        with open(self.pdf, "w") as f:
            f.write(f"#!{sys.executable}\nimport sys\nsys.stdout.buffer.write(sys.stdin.buffer.read()[5:])\n")
        os.chmod(self.pdf, 0o755)
        self.film = {"id": "a", "kind": "film", "title": "Interstellar", "meta": {"title": "Interstellar", "year": 2014}}
        self.other = {"id": "b", "kind": "film", "title": "Nope", "meta": {"title": "Nope", "year": 2022}}
        self.subs_index = {"films": {"tmdb-movie-1": {"file": "a.srt", "at": 1}}}
        subs = types.SimpleNamespace(index=self.subs_index, file=lambda k: self.srt if k in self.subs_index["films"] else None,
                                     cues=lambda k: cues.parse(open(self.srt).read()))
        self.now = {"playing": False}
        self.cat = types.SimpleNamespace(subs=subs, player=types.SimpleNamespace(now=self.now),
                                         shapes=types.SimpleNamespace(films=lambda: [(self.film, {}), (self.other, {})]),
                                         score_key=lambda t: {"a": "tmdb-movie-1", "b": "tmdb-movie-2"}[t["id"]])

    def new(self, pages, pdftotext=None):
        self.web = FakeWeb(pages)
        return scripts.Scripts({"data_dir": self.tmp.name, "pdftotext": pdftotext or "off"}, self.cat,
                               web=scripts.Web(urlopen=self.web, gap=0))

    def test_the_screenplay_that_holds_most_of_the_subtitles_is_kept_with_where_it_came_from(self):
        draft = screenplay().replace("s7w", "q7w").replace("s8w", "q8w")                  # a draft: two scenes' lines differ
        s = self.new(sites(imsdb=draft, daily=screenplay()))
        self.assertEqual(s.one(self.film), "kept")
        got = s.get("tmdb-movie-1")
        self.assertEqual((got["source"], got["site"], got["url"], got["overlap"]),
                         ("dailyscript", "Daily Script", "https://www.dailyscript.com/scripts/inter.html", scripts.overlap(
                             [w for c in cues.parse(subtitles()) for w in scripts.words(c["speech"])], screenplay())))
        self.assertTrue(s.text("tmdb-movie-1").startswith("1    EXT. PLACE 0"))
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "shapes", "scripts", "tmdb-movie-1.txt")))
        urls = [u for u, _ in self.web.calls]
        self.assertNotIn("https://www.dailyscript.com/scripts/old.html", urls)                # another year
        self.assertNotIn("https://www.dailyscript.com/scripts/inter.doc", urls)               # a Word file
        self.assertFalse(any("scriptslug" in u for u in urls))                                # no pdftotext: not asked
        self.assertTrue(all("Foyer" in ua for _, ua in self.web.calls))
        self.assertEqual(s.one(self.film), "skipped")
        self.assertEqual(s.one(self.other), "skipped")                                       # no subtitles: can't be checked
        self.assertEqual(s.status()["by"], {"Daily Script": 1})

    def test_script_slug_s_pdf_through_pdftotext_and_its_403_is_not_there(self):
        s = self.new(sites(slug=screenplay()), pdftotext=self.pdf)
        self.assertEqual(s.one(self.film), "kept")
        self.assertEqual(s.get("tmdb-movie-1")["source"], "scriptslug")
        s2 = scripts.Scripts({"data_dir": tempfile.mkdtemp(dir=self.tmp.name), "pdftotext": self.pdf}, self.cat,
                             web=scripts.Web(urlopen=FakeWeb(sites(imsdb=screenplay())), gap=0))
        self.assertEqual(s2.one(self.film), "kept")
        self.assertEqual(s2.get("tmdb-movie-1")["source"], "imsdb")

    def test_another_film_or_a_bad_scan_is_not_kept(self):
        s = self.new(sites(imsdb=screenplay(tag="x")))
        self.assertEqual(s.one(self.film), "failed")
        self.assertIsNone(s.get("tmdb-movie-1"))
        self.assertEqual(s.status()["without"], {"none matched its subtitles": 1})
        s = self.new(sites(imsdb=screenplay(heads=False) + "\n" * 3000))
        s.index["films"].clear()
        self.assertEqual(s.one(self.film), "failed")
        self.assertEqual(s.status()["without"], {"its screenplay's scenes couldn't be told apart (a poor scan)": 1})
        s = self.new(sites())
        s.index["films"].clear()
        self.assertEqual(s.one(self.film), "failed")
        self.assertEqual(s.status()["without"], {"no site has it": 1})

    def test_when_it_is_asked_again(self):
        s = self.new(sites())
        self.assertEqual(s.one(self.film), "failed")
        self.assertFalse(s.due("tmdb-movie-1"))                                              # a month's wait
        self.subs_index["films"]["tmdb-movie-1"]["at"] = 2                                   # unless the subtitles change
        self.assertTrue(s.due("tmdb-movie-1"))
        self.now["playing"] = True
        self.assertEqual(s.run(), 0)
        self.now["playing"] = False
        s.web.urlopen = FakeWeb(sites(daily=screenplay()))
        self.assertEqual(s.run(), 1)
        self.assertIsNotNone(s.status()["last"])

    def test_a_site_that_doesn_t_answer_is_not_a_verdict(self):
        s = self.new(sites(imsdb=screenplay(), imsdb_status=500))
        self.assertEqual(s.one(self.film), "offline")
        self.assertIn("500", s.state["error"])
        self.assertEqual(s.index["films"], {})

    def test_the_packet_s_scenes(self):
        s = self.new(sites(imsdb=screenplay()))
        s.one(self.film)
        cs = cues.parse(subtitles())
        sl = s.scenes("tmdb-movie-1", cs, 1000, 100)
        self.assertEqual(sl[2], ["INT. PLACE 1 - DAY: Cooper does thing 1 in the dust, slowly and with care."])
        self.assertIs(s.scenes("tmdb-movie-1", cs, 1000, 100), sl)                          # kept while nothing changed
        self.assertIsNone(s.scenes("tmdb-movie-2", cs, 1000, 100))


if __name__ == "__main__":
    unittest.main()
