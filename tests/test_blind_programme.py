"""Blind tests (the order kept on the server until the end, every switch made with the player closed so theater-ctld never
has to ask, the same gap before every playing, levels matched from the second round, the setting put back, a dated record
and a status-page row; nothing written into the film's score meanwhile) and the evening programme (the reel, then the
feature, with an interval in a quiet stretch near its middle when the score shows one)."""
import json
import math
import os
import random
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import blind, catalog, config, programme, score  # noqa: E402

FILM, OTHER, DEMO = "Film.One.2001.1080p.BluRay.x264-AAA", "Film.Two.2002.1080p.BluRay.x264-BBB", "Dolby.Leaf.Demo"


class FakePlayer:
    """Stands in for Foyer's player: launch() starts a playing at the scene; the stand-in rig moves it to the end."""

    def __init__(self):
        self.launches, self.now, self.cur, self.on = [], {}, {}, False

    def launch(self, args, path, info, reel=()):
        start = next((float(a.split("=")[1]) for a in args if a.startswith("--start=")), 0.0)
        vol = next((float(a.split("=")[1]) for a in args if a.startswith("--volume=")), None)
        self.launches.append({"args": args, "path": path, "info": info, "reel": list(reel), "vol": vol})
        self.on = True
        self.now = {"playing": True, "path": path, "pos": start, "volume": vol or 100.0, "paused": False}
        return ["mpv"] + args

    def running(self):
        return self.on

    def command(self, cmd, timeout=2.0):
        if cmd == ["quit"]:
            self.on, self.now = False, {}
        return {"data": None}


class FakeRig:
    """Stands in for theater-ctld: like the daemon, it asks first ("confirm", 409) for a switch while the player is open,
    except EQ on. Its levels: EQ off is 3 dB louder than EQ on, and mpv's volume lowers them as a cubic volume does."""

    def __init__(self, player, end, always_ask=False, levels=True):
        self.player, self.end, self.always_ask, self.give_levels = player, end, always_ask, levels
        self.eq, self.flav = "on", {"bed": "balanced", "stereo": "balanced"}
        self.acts, self.apps = [], []

    def on(self):
        return True

    def status(self):
        return {"ok": True, "eq": {"switch": self.eq}, "dsp": {"flavours": dict(self.flav)}, "apps": self.apps,
                "mpv": {"playing": self.player.on}}

    def act(self, req):
        self.acts.append((dict(req), self.player.on))
        if self.always_ask or (self.player.on and not (req["action"] == "eq" and req["value"] == "on")):
            return 409, {"ok": False, "error": "confirm", "message": "a profile switch can cause about 1 second of silence"}
        if req["action"] == "eq":
            self.eq = req["value"]
        else:
            self.flav[req["kind"]] = req["value"]
        return 200, {"ok": True}

    def levels(self):
        if not self.give_levels:
            raise OSError("theater-ctld answered 429")
        now = self.player.now
        base = -20.0 + (3.0 if self.eq == "off" else 0.0) + 60 * math.log10((now.get("volume") or 100) / 100)
        yield b'data: {"layout": ["FL", "FR"]}\n\n'
        for _ in range(30):
            yield ('data: ' + json.dumps({"ok": True, "rms": [base, base], "peak": [base + 6, base + 6]}) + "\n\n").encode()
        now["pos"] = 10 ** 6                        # the scene has played to its end


def library(root):
    lib = os.path.join(root, "lib")
    for folder, name, mb in ((FILM, FILM, 400), (OTHER, OTHER, 400), ("Demos", DEMO, 40)):
        os.makedirs(os.path.join(lib, folder), exist_ok=True)
        with open(os.path.join(lib, folder, name + ".mkv"), "wb") as f:
            f.truncate(mb * 1_000_000)
    cfg = dict(config.DEFAULTS)
    cfg.update(library=lib, data_dir=os.path.join(root, "data"), cache_dir=os.path.join(root, "cache"),
               extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
               shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=8686,
               prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, reel_scene=180.0, buffer=5.0, scores=True,
               faces=False, faces_top=0, faces_on_pause=False, faces_python="", ipc_socket=os.path.join(root, "none.sock"))
    os.makedirs(cfg["data_dir"])
    os.makedirs(cfg["cache_dir"])
    cat = catalog.Catalog(cfg)
    cat.rescan()
    return cat


class Blind(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cat = cat = library(tmp.name)
        self.film = next(t for t in cat.titles.values() if t["title"] == "Film One")
        self.sid = cat.store.add_scene(self.film["id"], "The storm", 600, self.film["releases"][0]["id"], end=660)
        cat.assemble()
        self.player = cat.player = FakePlayer()
        self.rig = cat.rig = FakeRig(self.player, end=640)
        bt = cat.blind
        bt.sleep = lambda s: time.sleep(min(s, 0.002))
        bt.rng = random.Random(7)

    def wait(self, phase, limit=5.0):
        end = time.time() + limit
        while time.time() < end:
            if self.cat.blind.t and self.cat.blind.t["phase"] == phase:
                return self.cat.blind.view()
            time.sleep(0.005)
        self.fail(f"the test never reached {phase}: {self.cat.blind.view()}")

    def test_a_whole_test_switches_only_with_the_player_closed_and_reveals_at_the_end(self):
        bt, rig = self.cat.blind, self.rig
        v = bt.start(self.film["id"], self.sid, {"kind": "eq"}, rounds=3, length=40)
        self.assertEqual((v["start"], v["end"]), (600, 640))                    # the first 40 s of the scene
        self.assertTrue(bt.holds())                                             # the score recorder writes nothing now
        picks = []
        for r in range(3):
            v = self.wait("pick")
            self.assertEqual(v["round"], r)
            self.assertNotIn("orders", v)
            self.assertNotIn("result", v)
            self.assertNotIn("a", json.dumps(v.get("playing")))
            bt.pick(1 if r < 2 else 0)
            picks.append(bt.t["orders"][r][0] if r < 2 else None)
        v = self.wait("done")
        self.assertFalse(bt.holds())
        self.assertTrue(all(not was_open for _, was_open in rig.acts))          # every switch with the player closed
        self.assertTrue(all("confirm" not in req for req, _ in rig.acts))       # and never a confirm
        self.assertEqual(rig.eq, "on")                                          # put back as it was
        res = v["result"]
        self.assertEqual([x["pick"] for x in res["rounds"]], [{"a": "EQ on", "b": "EQ off"}[p] if p else None for p in picks])
        self.assertEqual(res["unsure"], 1)
        self.assertEqual(res["a_picked"] + res["b_picked"], 2)
        self.assertAlmostEqual(res["level_diff_db"], -3.0, places=1)            # EQ on 3 dB quieter, as measured
        self.assertEqual([x["matched"] for x in res["rounds"]], [False, True, True])
        later = [L for L in self.player.launches[2:]]
        off = [L["vol"] for L, act in zip(later, rig.acts[2:6]) if act[0]["value"] == "off"]
        on = [L["vol"] for L, act in zip(later, rig.acts[2:6]) if act[0]["value"] == "on"]
        self.assertEqual(set(off), {blind.vol_for(3.0, 100.0)})                # the louder one turned down by 3 dB
        self.assertEqual(set(on), {100.0})
        self.assertTrue(all(L["info"].get("blind") and L["reel"] == [L["path"]] for L in self.player.launches))
        self.assertTrue(res["row"].startswith("| Blind preference: EQ on vs EQ off | "))
        self.assertIn('Film One "The storm" (10:00–10:40), 3 rounds', res["row"])
        self.assertIn("levels matched by mpv volume in rounds 2, 3", res["row"])
        with open(bt.log) as f:
            self.assertEqual(json.loads(f.readline())["row"], res["row"])
        self.assertEqual(bt.history()[0]["what"], "EQ on vs EQ off")

    def test_a_question_from_theater_ctld_stops_the_test_unanswered(self):
        self.rig.always_ask = True
        self.cat.blind.start(self.film["id"], self.sid, {"kind": "flavour", "which": "bed", "a": "subtle", "b": "wide"}, rounds=2)
        v = self.wait("failed")
        self.assertIn("doesn't answer that for you", v["message"])
        self.assertTrue(all("confirm" not in req for req, _ in self.rig.acts))
        self.assertEqual(self.player.launches, [])

    def test_without_levels_nothing_is_matched_and_it_says_so(self):
        self.rig.give_levels = False
        self.player.launch = (lambda f: lambda *a, **k: (f(*a, **k), self.player.now.update(pos=10 ** 6))[0])(self.player.launch)
        bt = self.cat.blind
        bt.start(self.film["id"], self.sid, {"kind": "eq"}, rounds=2)
        for _ in range(2):
            self.wait("pick")
            bt.pick(2)
        res = self.wait("done")["result"]
        self.assertIsNone(res["level_diff_db"])
        self.assertTrue(all(L["vol"] is None for L in self.player.launches))
        self.assertIn("levels not matched (theater-ctld gave no levels)", res["row"])

    def test_it_can_be_stopped_and_what_was_picked_is_kept(self):
        bt = self.cat.blind
        bt.start(self.film["id"], self.sid, {"kind": "eq"}, rounds=4)
        self.wait("pick")
        bt.pick(1)
        self.wait("pick")
        bt.stop()
        v = self.wait("stopped")
        self.assertEqual(len(v["result"]["rounds"]), 1)
        self.assertIn("(stopped early)", v["result"]["row"])
        self.assertEqual(self.rig.eq, "on")

    def test_what_cannot_start(self):
        bt = self.cat.blind
        with self.assertRaises(ValueError):
            bt.start(self.film["id"], "nosuchscene", {"kind": "eq"})
        with self.assertRaises(ValueError):
            bt.start(self.film["id"], self.sid, {"kind": "flavour", "which": "bed", "a": "wide", "b": "wide"})
        with self.assertRaises(ValueError):
            bt.start(self.film["id"], self.sid, {"kind": "mode"})
        self.rig.apps = [{"name": "Firefox", "patched": 2, "total": 2}]
        with self.assertRaisesRegex(ValueError, "Firefox"):
            bt.start(self.film["id"], self.sid, {"kind": "eq"})

    def test_the_recorder_writes_nothing_while_a_test_holds_it(self):
        rec = self.cat.recorder
        rec.player = self.player
        self.player.on, self.player.now = True, {"playing": True, "path": self.film["releases"][0]["path"], "pos": 5}
        self.player.cur = {"path": self.film["releases"][0]["path"], "info": {"score": "x"}}
        rec.hold = lambda: True
        rec.tick()
        self.assertIsNone(rec.cur)

    def test_the_odds(self):
        self.assertAlmostEqual(blind.two_sided_p(8, 8), 2 / 256)
        self.assertAlmostEqual(blind.two_sided_p(6, 8), 2 * 37 / 256)
        self.assertEqual(blind.two_sided_p(4, 8), 1.0)
        self.assertEqual(blind.two_sided_p(0, 0), 1.0)
        self.assertEqual(blind.vol_for(0, 80), 80)
        self.assertAlmostEqual(60 * math.log10(blind.vol_for(6, 100) / 100), -6, places=1)


class Interval(unittest.TestCase):
    def score(self, dur, quiet=(), missing=()):
        rows = {}
        for s in range(dur):
            if s in missing:
                continue
            v = -50.0 if s in quiet else -20.0 + (s % 7)
            rows[str(s)] = {"r": [v, v]}
        return {"rows": rows}

    def test_the_longest_quiet_stretch_near_the_middle(self):
        q = set(range(380, 392)) | set(range(520, 545)) | set(range(100, 200))     # the long one at 100 s is too early
        at, how = programme.interval_at(self.score(1000, q), 1000)
        self.assertEqual((at, how["len"]), (522, 25))

    def test_no_interval_and_why(self):
        self.assertIn("no recorded score", programme.interval_at(None, 1000)[1])
        self.assertIn("of the middle of the film has been recorded", programme.interval_at(self.score(1000, missing=range(300, 700)), 1000)[1])
        self.assertIn("no quiet stretch", programme.interval_at(self.score(1000), 1000)[1])
        self.assertIn("length isn't known", programme.interval_at(self.score(10), 0)[1])


class Programme(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cat = cat = library(tmp.name)
        self.film = next(t for t in cat.titles.values() if t["title"] == "Film One")
        self.other = next(t for t in cat.titles.values() if t["title"] == "Film Two")
        self.launched = []
        cat.player.launch = lambda args, path, info, reel=(): self.launched.append((args, path, info, list(reel))) or ["mpv"] + args
        cat.playback.mount_state = lambda p, timeout=0: "ok"
        for t, name, pos in ((self.other, "A chase", 300), (self.film, "Its own ending", 5000)):
            sid = cat.store.add_scene(t["id"], name, pos, t["releases"][0]["id"], end=pos + 60)
            cat.assemble()
            cat.reel_set(t["id"], sid)
        self.film = cat.titles[self.film["id"]]
        self.film["releases"][0]["dur"] = 1000

    def test_the_reel_then_the_film_with_an_interval(self):
        cat, path = self.cat, self.film["releases"][0]["path"]
        rows = {str(s): {"r": [-50.0 if 520 <= s < 545 else -20.0 + s % 7]} for s in range(1000)}
        score.merge(cat.cfg["data_dir"], cat.score_key(self.film), "Film One", ["FL"],
                    {int(k): {"p": v["r"], "r": v["r"], "n": 20} for k, v in rows.items()}, {"at": 1})
        out = cat.playback.programme(self.film["id"], "job")
        args, head, info, reel = self.launched[0]
        other = self.other["releases"][0]["path"]
        self.assertEqual(args, ["--force-window=yes", "--{", "--start=300", "--end=360", other, "--}",
                                "--{", "--end=522", path, "--}",
                                "--{", "--start=522", "--pause=yes", "--osd-playing-msg=Interval. Press Space to go on",
                                "--osd-playing-msg-duration=8000", path, "--}"])
        self.assertEqual((head, reel, info["sample"]), (other, [other], True))      # the reel is sampled; the film is watched
        self.assertNotIn(path, reel)
        self.assertEqual(out["interval"], 522)
        self.assertIn("1 of the film's own scenes left out of the reel", out["note"])
        self.assertIn("an interval at 8:42, in a quiet stretch of 25 s", out["note"])

    def test_without_a_score_it_plays_straight_through_and_says_why(self):
        cat, path = self.cat, self.film["releases"][0]["path"]
        cat.store.reel_clear()
        out = cat.playback.programme(self.film["id"])
        args, head, info, reel = self.launched[0]
        self.assertEqual(args, ["--force-window=yes", "--{", path, "--}"])
        self.assertEqual((head, reel, info["sample"]), (path, [], False))
        self.assertIn("no interval: this film has no recorded score yet", out["note"])
        self.assertIn("with nothing from your reel before it", out["note"])


if __name__ == "__main__":
    unittest.main()
