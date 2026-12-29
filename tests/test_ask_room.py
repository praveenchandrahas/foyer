"""Ask the library (fixed questions over the picture lanes and the scores, end credits left out, films apart from the
demo shelf), the room view's layout (read from Omniphony's config.yaml, each speaker put where its measured direction
meets the room), the room's replay of a stretch of a score, and moments in the reel that aren't saved scenes."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import ask, catalog, config, room, score  # noqa: E402

LAYOUT = """\
audio:
  output: pipewire
render:
  mode: object
  current_layout:
    radius_m: 1.0
    speakers:
      - name: FL
        coord_mode: cartesian
        x: -0.437
        y: 0.896
        z: 0.085
        spatialize: true
        delay_ms: 0.0
      - name: C
        coord_mode: cartesian
        x: 0.0
        y: 1.0
        z: 0.0
        spatialize: true
      - name: LFE
        coord_mode: cartesian
        x: 0.0
        y: 1.0
        z: -1.0
        spatialize: false
      - name: TFR
        coord_mode: cartesian
        x: 0.374
        y: 0.555
        z: 0.743
        spatialize: true
      - name: Odd
        coord_mode: polar
        azimuth: 30
        spatialize: true
  other_layouts:
    - name: not this one
      speakers:
        - name: XX
osc:
  port: 9000
"""


class Layout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "config.yaml")
        with open(self.path, "w") as f:
            f.write(LAYOUT)

    def test_only_the_current_layouts_speakers_are_read(self):
        spk = room.read_layout(self.path)
        self.assertEqual([s["name"] for s in spk], ["FL", "C", "LFE", "TFR", "Odd"])
        self.assertEqual((spk[0]["x"], spk[0]["y"], spk[0]["z"], spk[0]["spatialize"]), (-0.437, 0.896, 0.085, True))
        self.assertFalse(spk[2]["spatialize"])
        self.assertEqual(spk[4]["mode"], "polar")

    def test_each_speaker_is_where_its_direction_meets_the_room(self):
        out = room.build({"room_layout": self.path, "room_ft": "10,10,9", "seat_from_back_ft": "1", "ear_ft": "2"})
        self.assertIsNone(out["error"])
        self.assertEqual(out["room"]["unset"], [])
        w, d, h = out["room"]["w"], out["room"]["d"], out["room"]["h"]
        by = {s["name"]: s for s in out["speakers"]}
        self.assertEqual(set(by), {"FL", "FC", "LFE", "TFR", "ODD"})           # Omniphony's C is the level stream's FC
        self.assertAlmostEqual(by["FC"]["at"][1], d, places=2)                # straight ahead: on the front wall ...
        self.assertAlmostEqual(by["FC"]["at"][2], out["room"]["seat"][2], places=2)   # ... at ear height
        self.assertEqual((by["FC"]["az"], by["FC"]["el"]), (0.0, 0.0))
        self.assertAlmostEqual(by["FL"]["at"][1], d, places=2)
        self.assertLess(by["FL"]["at"][0], 0)                                 # x is to the right, so FL is at x < 0 ...
        self.assertGreater(by["FL"]["az"], 0)                                 # ... and its azimuth is to the left
        self.assertAlmostEqual(by["TFR"]["at"][2], h, places=2)               # the ceiling pair is on the ceiling, ahead
        self.assertGreater(by["TFR"]["at"][1], out["room"]["seat"][1])
        self.assertTrue(-w / 2 <= by["TFR"]["at"][0] <= w / 2)
        self.assertIn("not measured", by["LFE"]["placed"])                    # the sub has no direction to draw
        self.assertIn("polar", by["ODD"]["why"])
        self.assertNotIn("at", by["ODD"])

    def test_the_rooms_size_is_said_to_be_unset_when_it_is(self):
        out = room.build({"room_layout": self.path})
        self.assertEqual(out["room"]["unset"], ["room_ft", "seat_from_back_ft", "ear_ft"])
        self.assertEqual(out["room"]["w"], round(10 * room.FT, 3))
        bad = room.build({"room_layout": os.path.join(os.path.dirname(self.path), "missing.yaml")})
        self.assertEqual(bad["speakers"], [])
        self.assertIn("couldn't be read", bad["error"])

    def test_a_ray_leaves_by_the_nearest_wall(self):
        box = (3.0, 3.0, 2.5)
        self.assertEqual(room.to_wall([0, 0.3, 0.6], (0, -1, 0), box), [0, 0, 0.6])
        self.assertEqual(room.to_wall([0, 0.3, 0.6], (0, 0, 1), box), [0, 0.3, 2.5])
        self.assertEqual(room.to_wall([0, 0.3, 0.6], (1, 0, 0), box), [1.5, 0.3, 0.6])


class Questions(unittest.TestCase):
    def test_windows_and_runs(self):
        self.assertEqual(ask.best_window([1, 5, 5, None, 9, 1], 2), (1, 5.0))     # a gap breaks a window
        self.assertIsNone(ask.best_window([1, None, 1], 2))
        self.assertEqual(ask.longest_run([True, True, False, True, True, True]), (3, 3))
        self.assertEqual(ask.longest_run([True, True, False, True, True], gap=1), (0, 5))
        self.assertEqual(ask.longest_run([False, True, False, False]), (1, 1))
        self.assertIsNone(ask.longest_run([False, False]))

    def test_picture_answers_leave_the_end_credits_out(self):
        bright, dark, mid = [200, 200, 200, 800, 40, 0], [5, 5, 5, 20, 2, 90], [90, 90, 90, 300, 10, 10]
        rows = [mid] * 20 + [bright] * 6 + [mid] * 4 + [dark] * 4 + [mid] * 46 + [dark] * 20   # 100 previews at 20 s
        a = ask.picture_answers({"interval": 20.0, "rows": rows})
        self.assertEqual(a["bright"][:3], (400.0, 520.0, 800.0))
        self.assertEqual(a["dark"][:3], (600.0, 680.0, 80.0))           # 80 s in the film, not the 400 s of credits
        self.assertEqual(ask.credits_at(rows, 20.0), 80)
        self.assertEqual(ask.credits_at(rows[:80], 20.0), 80)            # no credits: nothing left out
        short = ask.picture_answers({"interval": 20.0, "rows": [mid] * 10 + [dark] * 2 + [mid] * 10})
        self.assertNotIn("dark", short)                                  # 40 s is too short to count

    def test_sound_answers_from_a_score(self):
        chans = ["FL", "FR", "TFL", "TFR", "FC", "LFE", "SL", "SR"]
        rows = {}
        for sec in range(300):
            quiet = sec < 100
            r = [-50.0] * 8 if quiet else [-20.0] * 8
            if 150 <= sec < 210:
                r[2] = r[3] = -8.0                                       # a minute overhead
            r[5] = -30.0 if 220 <= sec < 240 else -50.0                  # 20 s of deep bass
            rows[sec] = {"r": r}
        rows.pop(230)                                                    # a missing second inside the bass is bridged
        a = ask.sound_answers({"channels": chans, "rows": {str(k): v for k, v in rows.items()}})
        self.assertEqual(a["overhead"][:3], (150, 210, -8.0))
        self.assertEqual(a["jump"][0], 100 - ask.JUMP_QUIET_S)
        self.assertGreater(a["jump"][2], 25)
        self.assertEqual(a["bass"][:3], (220, 240, 20))
        self.assertEqual(ask.sound_answers(None), {})
        for r in rows.values():
            r["r"][2] = r["r"][3] = -120.0                               # a 5.1 mix: nothing on the ceiling, ever
        a = ask.sound_answers({"channels": chans, "rows": {str(k): v for k, v in rows.items()}})
        self.assertNotIn("overhead", a)                                  # not an answer, at the bottom of the list
        self.assertEqual(a["bass"][:3], (220, 240, 20))


class OnThePage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lib = os.path.join(tmp.name, "lib")
        for folder, name, mb in (("Film.One.2001.1080p.BluRay.x264-AAA", "Film.One.2001.1080p.BluRay.x264-AAA", 400),
                                 ("Demos", "Dolby.Leaf.Demo", 40)):
            os.makedirs(os.path.join(lib, folder), exist_ok=True)
            with open(os.path.join(lib, folder, name + ".mkv"), "wb") as f:
                f.truncate(mb * 1_000_000)
        cfg = dict(config.DEFAULTS)
        cfg.update(library=lib, data_dir=os.path.join(tmp.name, "data"), cache_dir=os.path.join(tmp.name, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=8686,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, reel_scene=180.0, buffer=5.0, scores=True,
                   faces=False, faces_top=0, faces_on_pause=False, faces_python="", ipc_socket=os.path.join(tmp.name, "none.sock"))
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        self.cfg = cfg
        self.cat = cat = catalog.Catalog(cfg)
        cat.rescan()
        self.film = next(t for t in cat.titles.values() if t["kind"] == "film")
        self.demo = next(t for t in cat.titles.values() if t["kind"] == "demo")
        self.launched = []
        cat.player.launch = lambda args, path, info, reel=(): self.launched.append(args) or ["mpv"] + args
        cat.playback.mount_state = lambda p, timeout=0: "ok"

    def lane(self, t, rows):
        os.makedirs(self.cat.lane.dir, exist_ok=True)
        with open(self.cat.lane.path(self.cat.score_key(t)), "w") as f:
            json.dump({"release": t["releases"][0]["id"], "interval": 20.0, "rows": rows}, f)

    def test_films_and_the_demo_shelf_are_answered_apart_and_counted(self):
        cat = self.cat
        A = cat.asker.answers()
        self.assertEqual(A["have"], {"films": 1, "picture": 0, "sound": 0, "shelf_sound": 0, "rendered": 0})
        self.assertTrue(all(not q["films"] and not q["shelf"] for q in A["questions"]))
        self.lane(self.film, [[200, 200, 200, 700, 30, 0]] * 12)
        chans = ["TFL", "TFR", "LFE"]
        score.merge(self.cfg["data_dir"], cat.score_key(self.demo), "Leaf", chans,
                    {s: {"p": [-1.0] * 3, "r": [-10.0, -10.0, -20.0], "n": 20} for s in range(70)}, {"at": 1})
        A = cat.asker.answers()
        q = {x["id"]: x for x in A["questions"]}
        self.assertEqual((A["have"]["picture"], A["have"]["sound"], A["have"]["shelf_sound"]), (1, 0, 1))
        self.assertEqual([x["tid"] for x in q["bright"]["films"]], [self.film["id"]])
        self.assertEqual(q["bright"]["films"][0]["release"], self.film["releases"][0]["id"])
        self.assertEqual(q["overhead"]["films"], [])                     # the demo is on the shelf, not among the films
        self.assertEqual([x["tid"] for x in q["overhead"]["shelf"]], [self.demo["id"]])

    def test_a_stretch_goes_into_the_reel_without_becoming_a_scene(self):
        cat, tid = self.cat, self.film["id"]
        rid = self.film["releases"][0]["id"]
        self.assertTrue(cat.reel_moment(tid, 600, 680.5, rid, "Longest near-black stretch: Film One"))
        cat.reel_moment(tid, 600, 680, rid)                               # the same stretch again: once is enough
        self.assertEqual(cat.scene_list(), [])
        self.assertEqual([(i["t"], i["s"], i["at"], i["to"]) for i in cat.reel_list()], [(tid, "m:600-680", 600, 680)])
        for bad in ((tid, 700, 600), (tid, -5, 10), (tid, 0, 4000)):
            with self.assertRaises(ValueError):
                cat.reel_moment(*bad)
        with self.assertRaises(ValueError):
            cat.reel_moment(tid, 0, 10, self.demo["releases"][0]["id"])   # a copy of another title
        with self.assertRaises(ValueError):
            cat.reel_set(tid, "m:1-2", True)                              # a moment goes in with its times
        out = cat.playback.reel()
        self.assertEqual(out["n"], 1)
        self.assertEqual(self.launched[0][1:5], ["--{", "--start=600", "--end=680", self.film["releases"][0]["path"]])
        self.assertFalse(cat.reel_set(tid, "m:600-680"))                  # the ✕ takes it out
        self.assertEqual(cat.reel_list(), [])

    def test_the_room_replays_a_stretch_of_the_score_and_the_pictures_colour(self):
        cat, t = self.cat, self.film
        self.assertIsNone(cat.room_replay("000000000000"))
        self.lane(t, [[10, 20, 30, 100, 5, 0], None, [40, 50, 60, 300, 5, 0]])
        score.merge(self.cfg["data_dir"], cat.score_key(t), "Film One", ["FL", "LFE"],
                    {s: {"p": [-1.0, -2.0], "r": [-10.0, -20.0], "n": 20} for s in (5, 25, 45)}, {"at": 1})
        R = cat.room_replay(t["id"], 20, 50)
        self.assertEqual((R["start"], R["end"], R["channels"]), (20, 50, ["FL", "LFE"]))
        self.assertEqual(R["rows"], {"25": [-10.0, -20.0], "45": [-10.0, -20.0]})
        self.assertEqual(R["picture"]["first"], 1)
        self.assertEqual(R["picture"]["rows"], [None, [40, 50, 60, 300]])
        self.assertEqual(cat.room_replay(t["id"], 0, 99999)["end"], 3600)     # an hour at most


if __name__ == "__main__":
    unittest.main()
