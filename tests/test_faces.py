"""Who's on screen: the cast made ready once per film, the faces in a paused frame named from it, and a helper that may be
missing, gone idle or broken. The helper here is a stand-in with the real one's protocol; TMDB and the player are fakes."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, faces  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CREDITS = {
    1: {"cast": [{"id": 10, "name": "Ann Lead", "character": "Pilot", "order": 0, "profile_path": "/a.jpg"},
                 {"id": 11, "name": "Ben Voice", "character": "Robot (voice)", "order": 1},
                 {"id": 12, "name": "Cal Twin", "character": "Pilot's double", "order": 2}]},
    2: {"cast": [{"id": 10, "name": "Ann Lead", "character": "Queen", "order": 0},
                 {"id": 13, "name": "Dee New", "character": "Guard", "order": 1}]},
}


class FakeTmdb:
    def __init__(self):
        self.asked = []

    def get(self, path, **kw):
        self.asked.append(path)
        if path.startswith("/movie/"):
            return CREDITS[int(path.split("/")[2])]
        if path.startswith("/person/"):
            return {"profiles": [{"file_path": f"/p{path.split('/')[2]}_{i}.jpg", "vote_count": i} for i in range(3)]}
        return None


class FakePlayer:
    def __init__(self, shot_ok=True):
        self.sent, self.shot_ok = [], shot_ok
        self.now, self.cur = {"playing": False}, None

    def command(self, cmd, timeout=2.0):
        self.sent.append(cmd)
        if cmd[0] == "screenshot-to-file":
            if not self.shot_ok:
                return {"error": "error running command"}
            with open(cmd[1], "wb") as f:
                f.write(b"jpeg")
        return {"error": "success"}


class FakeStore:
    def __init__(self):
        self.s = {"watchlist": {}}


class Cat:
    score_key = staticmethod(catalog.Catalog.score_key)

    def __init__(self):
        self.tmdb, self.player, self.store = FakeTmdb(), FakePlayer(), FakeStore()
        self.titles = {
            "f1": {"id": "f1", "kind": "film", "title": "One", "meta": {"tmdb_id": 1, "title": "One", "votes": 10}, "releases": []},
            "f2": {"id": "f2", "kind": "film", "title": "Two", "meta": {"tmdb_id": 2, "title": "Two", "votes": 900}, "releases": []},
            "f3": {"id": "f3", "kind": "film", "title": "Three", "meta": {"tmdb_id": 3, "title": "Three", "votes": 50},
                   "releases": [{"hist": {"pos": 600, "watched": False}}]},
            "s1": {"id": "s1", "kind": "show", "title": "Series", "meta": {"tmdb_id": 4, "kind": "tv", "votes": 99999}},
        }


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.log = os.path.join(self.tmp, "helper.log")
        self.frame = os.path.join(self.tmp, "frame.json")
        self.die = os.path.join(self.tmp, "die")
        env = mock.patch.dict(os.environ, {"FAKE_FACES_LOG": self.log, "FAKE_FACES": self.frame, "FAKE_FACES_DIE": self.die})
        env.start()
        self.addCleanup(env.stop)
        get = mock.patch.object(faces.urllib.request, "urlopen", side_effect=lambda *a, **k: mock.MagicMock(**{"__enter__.return_value.read.return_value": b"jpg"}))
        get.start()
        self.addCleanup(get.stop)
        self.cat = Cat()
        self.cfg = {"data_dir": os.path.join(self.tmp, "data"), "cache_dir": self.tmp, "faces": True, "faces_top": 2,
                    "faces_python": sys.executable, "faces_helper": os.path.join(HERE, "fake_faces_helper.py")}
        self.f = faces.Faces(self.cfg, self.cat)
        self.addCleanup(self.f.stop)

    def requests(self):
        try:
            with open(self.log) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def play(self, tid):
        self.cat.player.now = {"playing": True, "paused": True, "path": f"/lib/{tid}.mkv", "pos": 1234.5}
        self.cat.player.cur = {"path": f"/lib/{tid}.mkv", "info": {"id": tid, "kind": "film"}}


class Naming(unittest.TestCase):
    CAST = [{"pid": 10, "name": "Ann Lead", "role": "Pilot"}, {"pid": 12, "name": "Cal Twin", "role": "Pilot's double"},
            {"pid": 13, "name": "Dee New", "role": "Guard"}]

    def test_names_above_the_line_and_twins_both_given(self):
        got, unnamed = faces.names([
            {"box": [900, 0, 1, 1], "best": [[13, 0.62], [10, 0.1]]},
            {"box": [100, 0, 1, 1], "best": [[10, 0.71], [12, 0.69]]},         # too close to call: both
            {"box": [500, 0, 1, 1], "best": [[12, 0.30], [10, 0.2]]},          # below the line: not named
            {"box": [700, 0, 1, 1], "best": [[13, 0.40]]},                     # the same actor again: once, at the best face
            {"box": [800, 0, 1, 1], "best": [[99, 0.9]]},                      # someone not in this film's cast
        ], self.CAST)
        self.assertEqual([(g["name"], g.get("or")) for g in got], [("Ann Lead", "Cal Twin"), ("Dee New", None)])
        self.assertEqual(unnamed, 2)
        self.assertEqual(faces.osd({"faces": got, "unnamed": unnamed}), "On screen: Ann Lead or Cal Twin (Pilot) · Dee New (Guard)")
        self.assertEqual(faces.osd({"faces": [], "unnamed": 2}), "On screen: no one from the cast that Foyer can tell")


class Preparing(Base):
    def test_a_film_is_made_ready_once_and_actors_are_shared(self):
        self.assertTrue(self.f.prepare(self.cat.titles["f1"]))
        people = [r["pid"] for r in self.requests() if r["op"] == "person"]
        self.assertEqual(people, [10, 12])                                       # the voice-only part is left out
        self.assertEqual(len(self.requests()[0]["photos"]), 3)
        self.assertTrue(self.f.prepare(self.cat.titles["f2"]))
        self.assertEqual([r["pid"] for r in self.requests() if r["op"] == "person"], [10, 12, 13])   # Ann Lead is done already
        again = faces.Faces(self.cfg, self.cat)                                  # and it's remembered
        self.assertTrue(again.ready("tmdb-movie-1") and again.ready("tmdb-movie-2"))
        self.assertEqual([c["name"] for c in again.index["titles"]["tmdb-movie-1"]["cast"]], ["Ann Lead", "Cal Twin"])

    def test_the_top_films_come_in_progress_first_then_my_list_then_by_votes(self):
        self.cat.store.s["watchlist"] = {"f1": 1}
        self.f.top = 3
        self.assertEqual([t["id"] for t in self.f.ranked()], ["f3", "f1", "f2"])     # series aren't prepared
        self.f.top = 0
        self.assertEqual(self.f.ranked(), [])

    def test_the_background_job_gives_way_to_a_film(self):
        self.cat.player.now = {"playing": True}
        self.assertFalse(self.f.prepare(self.cat.titles["f1"], yield_to_film=True))
        self.assertEqual(self.requests(), [])
        self.assertFalse(self.f.ready("tmdb-movie-1"))


class OnScreen(Base):
    def test_who_is_on_screen_in_mpv_and_for_the_page(self):
        self.f.prepare(self.cat.titles["f1"])
        with open(self.frame, "w") as f:
            json.dump([{"box": [10, 10, 200, 260], "best": [[10, 0.66], [12, 0.2]]}, {"box": [900, 10, 950, 70], "best": [[12, 0.2]]}], f)
        self.play("f1")
        r = self.f.identify()
        self.assertEqual(([x["name"] for x in r["faces"]], r["unnamed"]), (["Ann Lead"], 1))
        shot, osd = self.cat.player.sent
        self.assertEqual(shot[0::2], ["screenshot-to-file", "video"])
        self.assertEqual(osd[:2], ["show-text", "On screen: Ann Lead (Pilot)"])
        frame_req = self.requests()[-1]
        self.assertEqual((frame_req["op"], frame_req["people"]), ("frame", [10, 12]))
        self.assertEqual(self.f.for_now(self.cat.player.now)["faces"][0]["name"], "Ann Lead")
        self.cat.player.now = {**self.cat.player.now, "pos": 1500.0}                # moved on: that answer is old
        self.assertIsNone(self.f.for_now(self.cat.player.now))

    def test_a_film_not_ready_yet_is_made_ready_and_says_so(self):
        self.play("f2")
        with self.assertRaisesRegex(faces.FaceError, "getting this film's cast ready"):
            self.f.identify()
        end = time.time() + 5
        while not self.f.ready("tmdb-movie-2") and time.time() < end:
            time.sleep(0.05)
        self.assertTrue(self.f.ready("tmdb-movie-2"))

    def test_what_isnt_a_film_or_isnt_playing(self):
        with self.assertRaisesRegex(faces.FaceError, "nothing is playing"):
            self.f.identify()
        self.cat.player.now = {"playing": True}
        self.cat.player.cur = {"path": "/x.mkv", "info": {}}
        with self.assertRaisesRegex(faces.FaceError, "isn't a film in the library"):
            self.f.identify()

    def test_mpv_cannot_save_the_frame(self):
        self.f.prepare(self.cat.titles["f1"])
        self.cat.player.shot_ok = False
        self.play("f1")
        with self.assertRaisesRegex(faces.FaceError, "mpv couldn't save the frame"):
            self.f.identify()


class Button(Base):
    def test_build_in_scene_from_the_film_page(self):
        self.assertEqual(self.f.state(self.cat.titles["f1"]), {"ready": False, "building": False, "cast": None})
        self.assertEqual(self.f.build("f1"), "building")
        end = time.time() + 5
        while not self.f.ready("tmdb-movie-1") and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(self.f.state(self.cat.titles["f1"]), {"ready": True, "building": False, "cast": 2})
        self.assertEqual(self.f.build("f1"), "ready")
        with self.assertRaisesRegex(faces.FaceError, "only a film"):
            self.f.build("s1")
        self.assertIsNone(self.f.state(self.cat.titles["s1"]))


class Warm(Base):
    def test_the_helper_is_loaded_while_a_ready_film_plays(self):
        self.f.prepare(self.cat.titles["f1"])
        self.f.stop()
        self.f.warm()
        end = time.time() + 5
        while (self.f.proc is None or self.f.warming) and time.time() < end:
            time.sleep(0.05)
        self.assertIsNone(self.f.proc.poll())                 # started and waiting, before anyone has paused
        n = len(self.requests())
        self.f.warm()                                         # asked recently: nothing more is sent
        time.sleep(0.2)
        self.assertEqual(len(self.requests()), n)


class Helper(Base):
    def test_not_installed(self):
        f = faces.Faces({**self.cfg, "faces_python": os.path.join(self.tmp, "nope")}, self.cat)
        self.assertFalse(f.installed())
        with self.assertRaisesRegex(faces.FaceError, "isn't installed"):
            f.ask({"op": "hello"})
        self.assertFalse(faces.Faces({**self.cfg, "faces": False}, self.cat).installed())

    def test_a_helper_that_left_when_idle_is_started_again(self):
        with mock.patch.object(faces, "IDLE_S", 0.2):
            self.assertTrue(self.f.ask({"op": "hello"})["ok"])
            first = self.f.proc.pid
            time.sleep(0.6)
            self.assertTrue(self.f.ask({"op": "hello"})["ok"])
            self.assertNotEqual(self.f.proc.pid, first)

    def test_a_helper_that_breaks_is_an_error_and_then_works_again(self):
        open(self.die, "w").close()
        with self.assertRaises(faces.FaceError):
            self.f.ask({"op": "hello"})
        os.remove(self.die)
        self.assertTrue(self.f.ask({"op": "hello"})["ok"])


if __name__ == "__main__":
    unittest.main()
