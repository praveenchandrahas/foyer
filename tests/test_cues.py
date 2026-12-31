"""Subtitles split into what is said and what is heard (SDH conventions)."""
import json
import os
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import cues, server  # noqa: E402

SRT = """\ufeff1
00:00:01,000 --> 00:00:03,500
[thunder rumbles]

2
00:00:04,000 --> 00:00:06,000
JOHN: We can't stay here.
<i>(GUNSHOTS IN DISTANCE)</i>

3
00:01:10,250 --> 00:01:12,000
[Man on radio] All units, respond.

4
00:01:13,000 --> 00:01:15,000
- [in Spanish] Where is he?
- I don't know. [sighs]

5
00:02:00,000 --> 00:02:04,000
♪ I see a red door
and I want it painted black ♪

6
00:02:05,000 --> 00:02:08,000
[♪ "Paint It Black" by The Rolling Stones playing ♪]

7
00:02:09,000 --> 00:02:10,000
[tense music]

8
00:02:11,000 --> 00:02:12,000
MRS. O'NEIL (O.S.): Come in!

9
00:02:13,000 --> 00:02:14,000
(Qwxz)

not a subtitle at all

10
01:02:03.5 --> 01:02:04.25
3:10 to Yuma is on.
"""

ASS = """[Script Info]
Title: x
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:05.00,0:00:07.50,Default,,0,0,0,,{\\i1}Hello, there.{\\i0}\\N[door slams]
Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\p1}m 0 0 l 10 10{\\p0}
Dialogue: 0,0:00:02.00,0:00:03.00,Default,,0,0,0,,First, with a comma, kept
"""


class Reading(unittest.TestCase):
    def test_subrip_times_and_text(self):
        subs = cues.read(SRT)
        self.assertEqual(len(subs), 10)
        self.assertEqual(subs[0], (1.0, 3.5, "[thunder rumbles]"))
        self.assertEqual(subs[9][:2], (3723.5, 3724.25))

    def test_ass_by_its_format_line_in_time_order_without_drawings(self):
        subs = cues.read(ASS)
        self.assertEqual([(a, b) for a, b, _ in subs], [(2.0, 3.0), (5.0, 7.5)])
        self.assertEqual(subs[0][2], "First, with a comma, kept")
        c = cues.split(*subs[1])
        self.assertEqual((c["speech"], c["sounds"]), ("Hello, there.", ["door slams"]))


class Labels(unittest.TestCase):
    def test_a_name_with_how_it_reaches_us_is_speaker_and_manner(self):
        c = cues.split(0, 1, "[Stilgar over mask] Come.")
        self.assertEqual((c["speakers"], c["manner"], c["speech"]), (["Stilgar"], ["over mask"], "Come."))

    def test_a_label_alone_on_its_line_over_speech(self):
        c = cues.split(0, 1, "[Feyd-Rautha]\nKneel.")
        self.assertEqual((c["speakers"], c["unknown"], c["speech"]), (["Feyd-Rautha"], [], "Kneel."))
        c = cues.split(0, 1, "[James]\n[door slams]")                       # no speech under it: not a speaker
        self.assertEqual((c["speakers"], c["unknown"], c["sounds"]), ([], ["James"], ["door slams"]))

    def test_bare_notes_leave_no_empty_music(self):
        c = cues.split(0, 1, "[♪]\n♪ La la ♪\n[SOFT MUSIC PLAYING]")
        self.assertEqual((c["music"], c["lyrics"]), (["soft music playing"], ["La la"]))


class Splitting(unittest.TestCase):
    def setUp(self):
        self.c = cues.parse(SRT)

    def test_sounds_and_speech(self):
        c = self.c
        self.assertEqual((c[0]["sounds"], c[0]["speech"]), (["thunder rumbles"], ""))
        self.assertEqual((c[1]["speakers"], c[1]["speech"], c[1]["sounds"]), (["John"], "We can't stay here.", ["gunshots in distance"]))
        self.assertEqual(c[1]["raw"], "JOHN: We can't stay here.\n(GUNSHOTS IN DISTANCE)")
        self.assertEqual((c[0]["at"], c[0]["to"]), (1.0, 3.5))

    def test_speakers_and_manner(self):
        c = self.c
        self.assertEqual((c[2]["speakers"], c[2]["manner"], c[2]["speech"]), (["Man"], ["on radio"], "All units, respond."))
        self.assertEqual((c[3]["manner"], c[3]["sounds"], c[3]["speech"]), (["in spanish"], ["sighs"], "Where is he? I don't know."))
        self.assertEqual((c[7]["speakers"], c[7]["speech"]), (["Mrs. O'Neil"], "Come in!"))
        self.assertEqual((c[9]["speakers"], c[9]["speech"]), ([], "3:10 to Yuma is on."))       # a time is not a name

    def test_music_lyrics_and_named_songs(self):
        c = self.c
        self.assertEqual((c[4]["lyrics"], c[4]["speech"]), (["I see a red door", "and I want it painted black"], ""))
        self.assertEqual(c[5]["songs"], [{"title": "Paint It Black", "artist": "The Rolling Stones"}])
        self.assertEqual((c[6]["music"], c[6]["songs"]), (["tense music"], []))
        self.assertEqual(cues.song('"Heroes" plays on the radio'), {"title": "Heroes", "artist": None})
        self.assertIsNone(cues.song("upbeat music"))

    def test_what_it_cannot_place_is_counted_not_guessed(self):
        self.assertEqual(self.c[8]["unknown"], ["Qwxz"])
        n = cues.tally(self.c)
        self.assertEqual((n["subtitles"], n["sounds"], n["speakers"], n["music"], n["songs"], n["lyrics"], n["manner"], n["unknown"]),
                         (10, 3, 3, 2, 1, 2, 2, 1))
        self.assertEqual(n["speech"], 5)

    def test_a_bracket_by_itself(self):
        for text, kind in (("Sirens wailing", "sound"), ("LAUGHTER", "sound"), ("ominous music playing", "music"), ("James", "unknown"),
                           ("over PA", "manner"), ("speaking Japanese", "sound"), ("Darling", "unknown")):
            self.assertEqual(cues.bracket(text, False)[0], kind, text)
        for text, kind in (("all laugh", "sound"), ("both inhale deeply", "sound"), ("Russian", "manner"), ("breathlessly", "manner"),
                           ("Paul over radio", "via"), ("Katia in Russian", "via"), ("thump", "sound")):
            self.assertEqual(cues.bracket(text, False)[0], kind, text)
        self.assertEqual(cues.bracket("James", True)[0], "speaker")
        self.assertEqual(cues.bracket("Woman 2", True)[0], "speaker")


if __name__ == "__main__":
    unittest.main()


def srt(*subs):
    return "\n".join(f"{i + 1}\n00:{a // 60:02d}:{a % 60:02d},000 --> 00:{a // 60:02d}:{a % 60:02d},900\n{t}\n" for i, (a, t) in enumerate(subs))


class Songs(unittest.TestCase):
    def test_a_quote_inside_a_sung_line_is_a_lyric_not_a_song(self):
        c = cues.parse(srt((1, '♪ With a loud "Hurray!" ♪'), (5, '♪ "Heroes" by David Bowie ♪'), (9, '[♪ "Low Tide" playing ♪]')))
        self.assertEqual([x["songs"] for x in c], [[], [{"title": "Heroes", "artist": "David Bowie"}], [{"title": "Low Tide", "artist": None}]])
        self.assertEqual(c[0]["lyrics"], ['With a loud "Hurray!"'])

    def test_stretches_of_song_named_described_or_sung(self):
        got = cues.songs(cues.parse(srt(
            (10, '[♪ "Paint It Black" by The Rolling Stones playing ♪]'), (14, "♪ I see a red door ♪"), (18, "♪ and I want it painted black ♪"),
            (100, "[country song playing]"), (101, "[song ends]"),
            (200, "♪ Ooh, baby ♪"), (215, "♪ I love your way ♪"),
            (400, "♪ only one line ♪"),
            (500, "[bird singing]"), (510, "[in sing-song voice] Hello there."),
            (600, "[tense music playing]"))))
        self.assertEqual([(x["at"], x["song"], x["cue"], x["first"], x["lines"]) for x in got], [
            (10.0, {"title": "Paint It Black", "artist": "The Rolling Stones"}, None, "I see a red door", 2),
            (100.0, None, "country song playing", None, 0),
            (200.0, None, None, "Ooh, baby", 2)])
        self.assertEqual(got[0]["to"], 18.9)

    def test_another_named_song_starts_a_new_stretch(self):
        got = cues.songs(cues.parse(srt((10, '[♪ "One" by A playing ♪]'), (20, '[♪ "Two" by B playing ♪]'))))
        self.assertEqual([x["song"]["title"] for x in got], ["One", "Two"])


class Route(unittest.TestCase):
    def test_a_films_songs(self):
        cat = mock.Mock(cfg={"port": 0, "bind": "127.0.0.1"})
        cat.titles = {"b" * 12: {"id": "b" * 12, "meta": {"runtime": 6000}}}
        cat.score_key = lambda t: "k-" + t["id"]
        cat.subs.songs = lambda key: [{"at": 10.0}] if key == "k-" + "b" * 12 else None
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cat))
        cat.cfg["port"] = srv.server_port
        srv.RequestHandlerClass = server.make_handler(cat)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join()))
        import http.client
        for path, code, want in (("/api/songs/" + "b" * 12, 200, {"songs": [{"at": 10.0}]}), ("/api/songs/" + "c" * 12, 404, None)):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
            c.request("GET", path)
            r = c.getresponse()
            got = json.loads(r.read())
            c.close()
            self.assertEqual(r.status, code, path)
            if want:
                self.assertEqual(got, want)
