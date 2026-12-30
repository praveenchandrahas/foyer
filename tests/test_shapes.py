"""Story shapes, first step: counting what each film has to read (a subtitle file beside it, a text track inside)."""
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import probe, shapes  # noqa: E402


def sub(codec, lang="eng", title="", forced=False, hearing=False):
    return {"codec_type": "subtitle", "codec_name": codec, "tags": {"language": lang, "title": title},
            "disposition": {"forced": int(forced), "hearing_impaired": int(hearing)}}


class Tracks(unittest.TestCase):
    def test_the_track_reader_keeps_each_subtitles_format(self):
        p = probe.parse({"streams": [sub("subrip", title="English SDH"), sub("hdmv_pgs_subtitle", "fre"), sub("ass", hearing=True)]})
        self.assertEqual([(s["codec"], s["text"], s["sdh"]) for s in p["subs"]],
                         [("subrip", True, True), ("hdmv_pgs_subtitle", False, False), ("ass", True, True)])

    def test_only_the_films_asked_about_are_read_again(self):
        with tempfile.TemporaryDirectory() as d:
            pr = probe.Prober(d, workers=0)
            rel = {"path": "/x/a.mkv", "size": 1, "mtime": 2}
            pr.db[rel["path"]] = {"ok": True, "size": 1, "mtime": 2, "subs": [{"sid": 1, "lang": "eng"}]}
            self.assertTrue(pr.fresh(rel))                       # the library isn't read again for this
            self.assertFalse(pr.fresh(rel, subs=True))
            pr.want([rel])
            self.assertEqual(pr.queue, [])
            pr.want([rel], subs=True)
            self.assertEqual(pr.queue, [rel])
            pr.db[rel["path"]]["subs"][0]["codec"] = "subrip"
            self.assertTrue(pr.fresh(rel, subs=True))


class Beside(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def make(self, *names):
        for n in names:
            p = os.path.join(self.tmp.name, n)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()

    def names(self, film):
        return [os.path.relpath(p, self.tmp.name) for p in shapes.beside(os.path.join(self.tmp.name, film))]

    def test_the_same_name_with_any_suffix(self):
        self.make("lib/A.mkv", "lib/A.srt", "lib/A.en.sdh.srt", "lib/A2.srt", "lib/B.mkv", "lib/B.fr.srt", "lib/A.nfo")
        self.assertEqual(self.names("lib/A.mkv"), ["lib/A.en.sdh.srt", "lib/A.srt"])

    def test_a_film_alone_in_its_folder_owns_what_is_there(self):
        self.make("A (2001)/a.2001.remux.mkv", "A (2001)/English.srt", "A (2001)/Subs/French.srt", "A (2001)/poster.jpg")
        self.assertEqual(self.names("A (2001)/a.2001.remux.mkv"), ["A (2001)/English.srt", "A (2001)/Subs/French.srt"])

    def test_a_folder_that_is_gone_has_nothing(self):
        self.assertEqual(shapes.beside("/nowhere/at/all.mkv"), [])

    def test_which_files_are_english(self):
        for name, yes in (("A.srt", True), ("A.en.srt", True), ("A.eng.sdh.srt", True), ("A.fr.srt", False), ("A.2001.de.srt", False),
                          ("English.srt", True)):
            self.assertEqual(shapes.english(None, name), yes, name)
        self.assertTrue(shapes.english("eng"))
        self.assertFalse(shapes.english("fre"))


class Count(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wanted = []
        subs = {"a": None, "b": [("subrip", "eng", "SDH")], "c": [("hdmv_pgs_subtitle", "eng", "")], "d": [], "e": "old",
                "f": [("ass", "fre", ""), ("subrip", "eng", "Forced"), ("subrip", "eng", "Director's commentary")], "g": [("subrip", "eng", "")]}
        self.titles, self.db = {}, {}
        for k, v in subs.items():
            path = os.path.join(self.tmp.name, k, k + ".mkv")
            os.makedirs(os.path.dirname(path))
            open(path, "w").close()
            self.titles[k] = {"id": k, "kind": "film", "title": k.upper(), "releases": [{"id": k, "path": path}]}
            if v == "old":
                self.db[path] = {"ok": True, "subs": [{"sid": 1, "lang": "eng"}]}
            elif v is not None:
                self.db[path] = {"ok": True, "subs": [{"sid": i + 1, "lang": lang, "title": title, "codec": c, "text": c in probe.TEXT_SUBS,
                                                       "sdh": "sdh" in title.lower()} for i, (c, lang, title) in enumerate(v)]}
        open(os.path.join(self.tmp.name, "g", "g.en.srt"), "w").close()
        self.titles["g"]["releases"][0]["forced"] = False
        self.titles["tv"] = {"id": "tv", "kind": "series", "releases": []}
        self.titles["nolane"] = {"id": "nolane", "kind": "film", "releases": [{"id": "n", "path": "/n.mkv"}]}
        lane = types.SimpleNamespace(get=lambda key: None if key == "nolane" else {"rows": []},
                                     source=lambda t: (t["releases"][0], {}, "pack") if t["releases"] else None)
        prober = types.SimpleNamespace(get=lambda r: self.db.get(r["path"]), want=lambda rels, front=False, subs=False: self.wanted.append((len(rels), front, subs)))
        self.cat = types.SimpleNamespace(titles=self.titles, lane=lane, prober=prober, score_key=lambda t: t["id"])

    def test_the_three_numbers(self):
        c = shapes.Shapes({}, self.cat).count()
        self.assertEqual((c["films"], c["beside"], c["inside"], c["neither"], c["unread"]), (7, 1, 2, 2, 2))
        self.assertEqual(c["pictures_only"], 1)                  # C has subtitles, but as pictures
        self.assertEqual(c["without"], ["C", "D"])
        self.assertEqual((c["english"], c["sdh"]), (2, 1))       # B (SDH, inside) and G (beside); F's are French
        self.assertEqual(self.wanted, [(7, True, True)])         # the films whose subtitle formats aren't known are asked for
        self.assertEqual(c["codecs"], {"subrip": 4, "hdmv_pgs_subtitle": 1, "ass": 1})


if __name__ == "__main__":
    unittest.main()
