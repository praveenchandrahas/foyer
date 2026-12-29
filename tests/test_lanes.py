"""The film's score on its page: the picture lane from the seekthumbs thumbnails (letterbox left out, gaps kept), the
sound lanes from the recorded score (grouped by the layout's roles, binned, gaps left as gaps), and the route that
serves them."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, lanes, picture, score  # noqa: E402

W, H = picture.W, picture.H


def frame(rgb, bar_rows=0, bar=(0, 0, 0)):
    """A W x H raw RGB frame of one colour, with `bar_rows` rows of `bar` at the top and at the bottom."""
    out = bytearray()
    for y in range(H):
        c = bar if y < bar_rows or y >= H - bar_rows else rgb
        out += bytes(c) * W
    return bytes(out)


class Measures(unittest.TestCase):
    def test_letterbox_found_and_left_out(self):
        frames = [frame((200, 120, 40), 3), frame((10, 10, 10), 3), frame((90, 160, 220), 3)]
        self.assertEqual(picture.bars(frames), (3, 3))
        r, g, b, bright, colour, black = picture.measure(frames[0], 3, 3)
        self.assertEqual((r, g, b, black), (200, 120, 40, 0))                 # the bars don't darken the colour
        self.assertEqual(bright, round(1000 * picture._luma(200, 120, 40)))
        self.assertGreater(colour, 0)
        self.assertEqual(picture.measure(frames[1], 3, 3)[5], 100)            # a dark scene is near black, bars or no bars

    def test_a_dark_scene_is_not_a_bar(self):
        frames = [frame((0, 0, 0))] * 3 + [frame((150, 150, 150))] * 7         # full-frame dark shots in a 16:9 film
        self.assertEqual(picture.bars(frames), (0, 0))
        self.assertEqual(picture.bars([frame((0, 0, 0))]), (H // 3, H // 3))   # never more than a third each way


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Decoding(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def store(self, colours):
        """A seekthumbs entry for one film: index.json + thumbs.pack of 400x224 JPEGs, None for a thumbnail seekthumbs lacks."""
        d = os.path.join(self.tmp, "store", "Film.mkv.seekthumbs")
        os.makedirs(d)
        offs, lens, pack = [], [], b""
        for c in colours:
            if c is None:
                offs.append(len(pack))
                lens.append(0)
                continue
            jpg = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x{c}:s=400x224", "-frames:v", "1", "-f", "mjpeg", "-"],
                                 capture_output=True, check=True).stdout
            offs.append(len(pack))
            lens.append(len(jpg))
            pack += jpg
        ix = {"v": 1, "interval": 20.0, "count": len(colours), "offsets": offs, "lengths": lens, "w": 400, "h": 224, "made": 7}
        with open(os.path.join(d, "index.json"), "w") as f:
            json.dump(ix, f)
        with open(os.path.join(d, "thumbs.pack"), "wb") as f:
            f.write(pack)
        return ix, os.path.join(d, "thumbs.pack")

    def test_one_ffmpeg_for_all_the_thumbnails_and_gaps_kept(self):
        ix, pack = self.store(["ff0000", None, "0000ff", "ffffff"])
        res = picture.analyse(ix, pack)
        self.assertIsNone(res["rows"][1])
        red, blue, white = res["rows"][0], res["rows"][2], res["rows"][3]
        self.assertGreater(red[0], 200)
        self.assertGreater(blue[2], 200)
        self.assertGreater(white[3], 900)
        self.assertGreater(red[4], white[4])                                    # red is more colourful than white

    def test_the_lane_job_writes_and_does_not_redo(self):
        self.store(["336699", "996633"])
        cat = mock.Mock()
        cat.score_key = catalog.Catalog.score_key
        t = {"id": "f1", "kind": "film", "title": "Film", "meta": {"tmdb_id": 5},
             "releases": [{"id": "r1", "path": os.path.join(self.tmp, "lib", "Film.mkv"), "size": 1, "name": "Film.mkv"}]}
        cat.titles = {"f1": t}
        lane = picture.Lane({"data_dir": os.path.join(self.tmp, "data"), "seekthumbs_store": os.path.join(self.tmp, "store"),
                             "library": os.path.join(self.tmp, "lib")}, cat)
        self.assertEqual(lane.run(), 1)
        got = lane.get("tmdb-movie-5")
        self.assertEqual((got["release"], got["interval"], len(got["rows"]), got["made"]), ("r1", 20.0, 2, 7))
        self.assertEqual(lane.run(), 0)                                         # unchanged: not done again
        self.assertEqual(lane.status()["done"], 1)


class NoFfmpeg(unittest.TestCase):
    def test_without_ffmpeg_the_job_says_so_and_stops(self):
        with mock.patch.object(picture, "ffmpeg_bin", return_value=None):
            with self.assertRaises(picture.NoFfmpeg):
                picture.decode([b"x"])
            lane = picture.Lane({"data_dir": tempfile.gettempdir()}, mock.Mock())
            lane.todo = lambda: [({"title": "A", "meta": {}}, {"id": "r", "path": "/x"}, {"interval": 20}, "/x.pack")] * 2
            with mock.patch.object(picture, "pack_jpegs", return_value=[b"jpg"]):
                self.assertEqual(lane.run(), 0)
        self.assertEqual(lane.status()["error"], "ffmpeg isn't installed")


class Sound(unittest.TestCase):
    PLAN = [{"name": "FL", "role": "bed", "az": -30}, {"name": "FR", "role": "bed", "az": 30}, {"name": "TFL", "role": "height", "az": -135},
            {"name": "TFR", "role": "height", "az": 135}, {"name": "FC", "role": "bed", "az": 0}, {"name": "LFE", "role": "sub", "az": 0},
            {"name": "SL", "role": "bed", "az": -100}, {"name": "SR", "role": "bed", "az": 100}]

    def test_groups_from_the_layout_or_the_names(self):
        self.assertEqual([lanes.group_of(p["name"], p) for p in self.PLAN],
                         ["screen", "screen", "ceiling", "ceiling", "screen", "sub", "surrounds", "surrounds"])
        self.assertEqual([lanes.group_of(n) for n in ("FL", "C", "TFR", "LFE", "SL", "RL")],
                         ["screen", "screen", "ceiling", "sub", "surrounds", "surrounds"])
        self.assertEqual(lanes.group_of("RL", {"name": "RL", "role": "height", "az": -135}), "ceiling")   # this rig's heights

    def test_binned_loudest_and_gaps_stay_gaps(self):
        rows = {"0": {"p": [-3.0, -6.0], "r": [-20.0, -30.0], "n": 20, "v": 80},
                "1": {"p": [-1.0, -9.0], "r": [-25.0, -10.0], "n": 20},
                "9": {"p": [-40.0, -40.0], "r": [-50.0, -50.0], "n": 20, "m": 1}}
        s = {"channels": ["FL", "SL"], "plan": [{"name": "FL", "role": "bed", "az": -30}, {"name": "SL", "role": "bed", "az": -100}],
             "rows": rows, "showings": [{}]}
        with mock.patch.object(lanes, "MAX_BINS", 5):
            out = lanes.sound(s, dur=10)
        self.assertEqual((out["step"], out["bins"]), (2, 5))
        self.assertEqual(out["rms"]["screen"], [-20.0, None, None, None, -50.0])
        self.assertEqual(out["rms"]["surrounds"], [-10.0, None, None, None, -50.0])
        self.assertEqual(out["peak"]["screen"][0], -1.0)
        self.assertEqual(out["rms"]["ceiling"], [None] * 5)
        self.assertEqual((out["vol"][0], out["vol"][4]), (80, 0))
        self.assertIsNone(lanes.sound({"rows": {}}))

    def test_where_the_sound_sat_each_groups_share_and_the_sub(self):
        s = {"channels": ["FL", "SL", "TFL", "LFE"], "rows": {
            **{str(t): {"p": [0.0] * 4, "r": [-10.0, -10.0, -120.0, -20.0]} for t in range(0, 10)},     # front and sides alike
            **{str(t): {"p": [0.0] * 4, "r": [-20.0, -120.0, -10.0, -120.0]} for t in range(20, 30)}}}  # mostly overhead, no sub
        m = lanes.sound(s, dur=30)["mix"]
        self.assertEqual(m["step"], 10)
        self.assertEqual((m["share"]["screen"][0], m["share"]["surrounds"][0], m["share"]["ceiling"][0]), (0.5, 0.5, 0.0))
        self.assertEqual((m["share"]["screen"][2], m["share"]["ceiling"][2]), (0.091, 0.909))
        self.assertEqual((m["sub"][0], m["sub"][2]), (-20.0, -120.0))
        self.assertEqual(m["total"][0], round(10 * __import__("math").log10(0.1 + 0.1 + 0.01), 1))
        self.assertEqual((m["share"]["screen"][1], m["sub"][1]), (None, None))          # nothing measured there: a gap
        with mock.patch.object(lanes, "MIX_BINS", 2):
            self.assertEqual(lanes.sound(s, dur=30)["mix"]["step"], 20)


class Plan(unittest.TestCase):
    def test_the_recorder_keeps_each_channels_role_and_direction(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rec = score.Recorder({"data_dir": tmp.name}, mock.Mock(), mock.Mock())
        s = score.Showing("k", "/a.mkv", "A", set())
        rec._event(s, b'data: {"layout": ["FL", "TFL"], "channels": [{"name": "FL", "port": 0, "role": "bed", "az": -30}, '
                      b'{"name": "RL", "port": 1, "role": "height", "az": -135}]}')
        self.assertEqual(s.plan, [{"name": "FL", "role": "bed", "az": -30}, {"name": "TFL", "role": "height", "az": -135}])
        score.merge(tmp.name, "k", "A", s.channels, {3: {"p": [-1.0, -2.0], "r": [-9.0, -9.0], "n": 1}}, None, s.plan)
        self.assertEqual(score.load(tmp.name, "k")["plan"], s.plan)


class OnThePage(unittest.TestCase):
    def test_a_film_with_a_picture_lane_and_a_score(self):
        from foyer_lib import config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        name = "Film.One.2001.1080p.BluRay.x264-AAA"
        lib = os.path.join(tmp.name, "lib")
        os.makedirs(os.path.join(lib, name))
        with open(os.path.join(lib, name, name + ".mkv"), "wb") as f:
            f.truncate(400_000_000)
        cfg = dict(config.DEFAULTS)
        cfg.update(library=lib, data_dir=os.path.join(tmp.name, "data"), cache_dir=os.path.join(tmp.name, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=0,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, scores=True, faces=False, faces_top=0,
                   faces_on_pause=False, faces_python="", ipc_socket=os.path.join(tmp.name, "none.sock"))
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        cat = catalog.Catalog(cfg)
        cat.rescan()
        t = next(x for x in cat.titles.values() if x["kind"] == "film")
        self.assertFalse(cat.detail(t["id"])["lanes"])
        self.assertIsNone(cat.lanes(t["id"]))
        key = cat.score_key(t)
        os.makedirs(cat.lane.dir)
        with open(cat.lane.path(key), "w") as f:
            json.dump({"release": t["releases"][0]["id"], "name": "Film.mkv", "interval": 20.0, "rows": [[1, 2, 3, 100, 5, 0], None, [9, 9, 9, 50, 1, 80]]}, f)
        score.merge(cfg["data_dir"], key, "Film One", ["FL", "LFE"], {30: {"p": [-2.0, -4.0], "r": [-12.0, -18.0], "n": 20}}, {"at": 1})
        self.assertTrue(cat.detail(t["id"])["lanes"])
        L = cat.lanes(t["id"])
        self.assertEqual((L["dur"], L["picture"]["release"], L["picture"]["rows"][1]), (60, t["releases"][0]["id"], None))
        self.assertEqual((L["sound"]["rms"]["screen"][30], L["sound"]["rms"]["sub"][30], L["sound"]["showings"]), (-12.0, -18.0, 1))


if __name__ == "__main__":
    unittest.main()
