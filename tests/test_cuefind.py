"""Find a sound, the text side: a description searched in the films' subtitle sound and music cues."""
import json
import os
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import cuefind, cues, mood, server  # noqa: E402


def srt(*subs):
    return "\n".join(f"{i + 1}\n{a // 3600:02d}:{a // 60 % 60:02d}:{a % 60:02d},000 --> {a // 3600:02d}:{a // 60 % 60:02d}:{a % 60:02d},900\n{t}\n"
                     for i, (a, t) in enumerate(subs))


FILMS = {
    "a" * 12: ("Glasswing", srt((100, "[thunder rumbling]"), (130, "[thunder rumbles]"), (400, "[thunder rumbling]"), (500, "[heavy footsteps]"), (800, "[heavy breathing]"),
                                (600, "Thunder? I said thunder."), (700, "[sighs]"))),
    "b" * 12: ("Harbour Lights", srt((50, "[distant thunder]"), (900, "[rain pattering]"), (950, "[helicopter approaching]"))),
    "c" * 12: ("Quiet Film", srt((10, "Just talking."))),          # no sound cues: not SDH, not searched
}


def catalog():
    cat = mock.Mock()
    cat.titles = {tid: {"id": tid, "kind": "film", "title": name, "meta": {"title": name, "year": 2001},
                        "releases": [{"id": "d" * 12, "disc": True}, {"id": tid[:6] + "r" * 6}]} for tid, (name, _) in FILMS.items()}
    cat.titles["e" * 12] = {"id": "e" * 12, "kind": "show", "title": "A Series"}
    cat.score_key = lambda t: "k-" + t["id"]
    cat.subs.heard = lambda key: mood.heard(cues.parse(FILMS[key[2:]][1])) if key[2:] in FILMS else None
    cat.finder.index = {"films": {"k-" + "b" * 12: {"release": "f" * 12}}}
    return cat


class Find(unittest.TestCase):
    def test_cues_with_every_word_folded_into_moments_most_cues_first(self):
        r = cuefind.find(catalog(), "thunder")
        self.assertEqual((r["films"], r["weak"], r["source"]), (2, False, "subtitles"))
        self.assertEqual([(m["title"], m["at"], m["n"], m["cues"]) for m in r["moments"]],
                         [("Glasswing", 100, 2, ["thunder rumbling", "thunder rumbles"]), ("Glasswing", 400, 1, ["thunder rumbling"]),
                          ("Harbour Lights", 50, 1, ["distant thunder"])])
        m = r["moments"][0]
        self.assertEqual((m["start"], m["end"], m["release"]), (96, 96 + 38, "aaaaaarrrrrr"))   # not the disc
        self.assertEqual(r["moments"][2]["release"], "f" * 12)                                  # the copy scene search looked at
        self.assertNotIn("I said thunder", json.dumps(r))                                       # never what is said

    def test_no_cue_with_every_word_the_rarest_word_decides(self):
        r = cuefind.find(catalog(), "heavy rain")
        self.assertTrue(r["weak"])
        self.assertEqual([m["cue"] for m in r["moments"]], ["rain pattering"])
        r = cuefind.find(catalog(), "a helicopter")
        self.assertEqual(([m["cue"] for m in r["moments"]], r["weak"]), (["helicopter approaching"], False))

    def test_nothing_asked_or_nothing_found(self):
        self.assertEqual(cuefind.find(catalog(), "the a of")["moments"], [])
        r = cuefind.find(catalog(), "bagpipes")
        self.assertEqual((r["moments"], r["weak"], r["films"]), ([], False, 2))

    def test_at_most_a_few_moments_from_one_film(self):
        cat = catalog()
        FILMS["z" * 12] = ("Siren City", srt(*[(i * 200, "[sirens wailing]") for i in range(1, 8)]))
        self.addCleanup(FILMS.pop, "z" * 12)
        cat.titles["z" * 12] = {"id": "z" * 12, "kind": "film", "title": "Siren City"}
        self.assertEqual(len(cuefind.find(cat, "sirens")["moments"]), cuefind.PER_FILM)


class Route(unittest.TestCase):
    def test_the_route(self):
        cat = catalog()
        cat.cfg = {"port": 0, "bind": "127.0.0.1"}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cat))
        cat.cfg["port"] = srv.server_port
        srv.RequestHandlerClass = server.make_handler(cat)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
        c.request("GET", "/api/findsound?q=helicopter")
        r = c.getresponse()
        got = json.loads(r.read())
        c.close()
        self.assertEqual((r.status, [m["title"] for m in got["moments"]]), (200, ["Harbour Lights"]))


if __name__ == "__main__":
    unittest.main()
