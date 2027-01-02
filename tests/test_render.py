"""Rendered sound lanes: which copy and track are rendered (the film's own mix, lossless first; an object mix through
orender, a channel mix decoded and folded onto the bed), the layout's channels and roles in orender's order, ffmpeg's per-second levels, the three-program pipe (with fakes: no ffmpeg or orender runs here), a
render stopped when a film starts, and the film page, Ask the library and the room view falling back to rendered levels
with what they are said."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import catalog, config, mkv, render, score  # noqa: E402

# the same layout as test_ask_room: four speakers measured, one given as polar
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

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def astats(rows):
    """ffmpeg's ametadata=print lines for {second: [(peak, rms) per channel]}."""
    out = []
    for sec, chans in rows.items():
        out.append(f"frame:{sec}    pts:{sec * 48000}  pts_time:{sec}\n")
        for i, (p, r) in enumerate(chans, 1):
            out += [f"lavfi.astats.{i}.Peak_level={p}\n", f"lavfi.astats.{i}.RMS_level={r}\n"]
    return out


def ebml(eid, payload, size_len=None):
    """One EBML element: its ID's bytes, its size (in size_len bytes, or the fewest), its content."""
    n = size_len or next(k for k in range(1, 9) if len(payload) < (1 << (7 * k)) - 1)
    size = ((1 << (8 - n)) | 0) << (8 * (n - 1)) | len(payload)
    return eid.to_bytes((eid.bit_length() + 7) // 8, "big") + size.to_bytes(n, "big") + payload


def num(eid, v):
    return ebml(eid, v.to_bytes(max(1, (v.bit_length() + 7) // 8), "big"))


def tiny_mkv(secs=120, every=2, pad=0, cues=True, cluster=3000):
    """A Matroska file the shape of a film's: a SeekHead pointing at the Cues, Info, a Void (attached fonts, say) of `pad`
    bytes, a cluster of `cluster` bytes every `every` seconds, then the Cues. Returns (bytes, [(time, cluster start)])."""
    I = mkv.IDS
    info = ebml(I["Info"], num(I["TimecodeScale"], 1_000_000))
    void = ebml(0xEC, bytes(pad)) if pad else b""
    clusters, at = [], []

    def seekhead(pos):
        return ebml(I["SeekHead"], ebml(I["Seek"], num(I["SeekID"], I["Cues"]) + ebml(I["SeekPosition"], pos.to_bytes(8, "big"))))
    pre = len(seekhead(0)) + len(info) + len(void)
    off = pre
    for k in range(0, secs, every):
        c = ebml(I["Cluster"], num(0xE7, k * 1000) + bytes([k % 251]) * cluster)
        at.append((k, off))
        clusters.append(c)
        off += len(c)
    cue = b"".join(ebml(I["CuePoint"], num(I["CueTime"], t * 1000) + ebml(I["CueTrackPositions"], num(0xF7, 1) + num(I["CueClusterPosition"], p)))
                   for t, p in at)
    body = seekhead(off) if cues else ebml(I["SeekHead"], b"")
    body += info + void + b"".join(clusters) + (ebml(I["Cues"], cue) if cues else b"")
    head = ebml(I["EBML"], ebml(0x4282, b"matroska"))
    seg = ebml(I["Segment"], body, size_len=8)
    base = len(head) + len(seg) - len(body)
    return head + seg, [(t, base + p) for t, p in at]


class FakeOut:
    def __init__(self, proc, lines):
        self.proc, self.lines = proc, lines

    def __iter__(self):
        for ln in self.lines:
            if self.proc.killed:
                break
            yield ln.encode()
        while self.proc.hold and not self.proc.killed:          # a long render: goes on until it is killed
            if self.proc.on_hold:
                self.proc.on_hold()
                self.proc.on_hold = None
            time.sleep(0.02)
        self.proc.done = True

    def close(self):
        pass


class FakeIn:
    def __init__(self):
        self.data, self.closed = bytearray(), False

    def write(self, b):
        self.data += b

    def close(self):
        self.closed = True


class FakeProc:
    def __init__(self, lines=(), code=0, hold=False, on_hold=None):
        self.code, self.hold, self.on_hold = code, hold, on_hold
        self.stdin = FakeIn()
        self.killed = False
        self.done = not lines and not hold
        self.stdout = FakeOut(self, list(lines))

    def poll(self):
        return (-9 if self.killed else self.code) if (self.done or self.killed) else None

    def wait(self, timeout=None):
        while not (self.done or self.killed):
            time.sleep(0.01)
        return self.poll()

    def kill(self):
        self.killed = True


class Tracks(unittest.TestCase):
    def test_an_object_mix_goes_through_orender_and_any_other_is_decoded(self):
        self.assertEqual(render.kind("Atmos (TrueHD) 7.1"), ("truehd", "dolby"))
        self.assertEqual(render.kind("Atmos (DD+) 5.1"), ("eac3", "dolby"))
        self.assertEqual(render.kind("DTS:X 7.1"), ("dts", "dts"))
        for d in ("TrueHD 7.1", "DTS-HD MA 5.1", "DD+ 5.1", "", None):
            self.assertIs(render.kind(d), render.CHANNELS)
        self.assertEqual([render.lossless(d) for d in ("Atmos (TrueHD) 7.1", "DTS-HD MA 5.1", "PCM 2.0", "FLAC 1.0", "Atmos (DD+) 5.1",
                                                       "DD+ 5.1", "DTS 5.1", "DTS-HD HRA 7.1", "AAC 2.0")],
                         [True, True, True, True, False, False, False, False, False])

    def test_lossless_first_then_objects_then_the_smallest_copy(self):
        big = {"id": "a", "path": "/a.mkv", "size": 70e9, "tracks": [{"aid": 1, "desc": "Atmos (TrueHD) 7.1", "default": True}]}
        web = {"id": "b", "path": "/b.mkv", "size": 9e9, "play_aid": 2,
               "tracks": [{"aid": 1, "desc": "DD 5.1", "default": True}, {"aid": 2, "desc": "Atmos (DD+) 5.1"}]}
        bed = {"id": "c", "path": "/c.mkv", "size": 1e9, "tracks": [{"aid": 1, "desc": "DTS-HD MA 5.1", "default": True}]}
        disc = {"id": "d", "path": "/d.iso", "size": 1, "disc": True, "tracks": [{"aid": 1, "desc": "Atmos (TrueHD) 7.1"}]}
        r, tr, k = render.choose({"releases": [web, big, bed, disc]})
        self.assertEqual((r["id"], tr["aid"], k), ("a", 1, ("truehd", "dolby")))    # never DD+ while TrueHD is there
        r, tr, k = render.choose({"releases": [web, bed]})
        self.assertEqual((r["id"], k), ("c", render.CHANNELS))                       # lossless 5.1 over DD+ with objects
        self.assertEqual(render.choose({"releases": [web]})[:2], (web, web["tracks"][1]))   # the player's track, when nothing else
        small = dict(big, id="s", size=50e9)
        self.assertEqual(render.choose({"releases": [big, small, bed]})[0]["id"], "s")
        self.assertIn("haven't been read", render.choose({"releases": [{"id": "e", "path": "/e.mkv"}]})[2])
        dtsx = {"id": "f", "path": "/f.mkv", "size": 1, "tracks": [{"aid": 1, "desc": "DTS:X 7.1", "default": True}]}
        self.assertEqual(render.choose({"releases": [dtsx, big]})[2], ("dts", "dts"))

    def test_only_the_original_mix_of_the_whole_film(self):
        orig = {"id": "o", "path": "/o.mkv", "size": 60e9, "dur": 10100, "tracks": [{"aid": 1, "desc": "DTS-HD MA 5.1", "default": True, "original": True}]}
        remix = {"id": "r", "path": "/r.mkv", "size": 50e9, "dur": 10140,       # an Atmos remix of a 5.1 film: not the film's sound
                 "tracks": [{"aid": 1, "desc": "Atmos (TrueHD) 7.1", "default": True, "added": True},
                            {"aid": 2, "desc": "DTS-HD MA 5.1", "original": True}]}
        r, tr, k = render.choose({"releases": [dict(remix, tracks=remix["tracks"][:1]), orig]})
        self.assertEqual((r["id"], tr["aid"], k), ("o", 1, render.CHANNELS))
        r, tr, k = render.choose({"releases": [remix]})                          # the copy's own 5.1, though it plays the remix
        self.assertEqual((r["id"], tr["aid"]), ("r", 2))
        lossy = {"id": "w", "path": "/w.mkv", "size": 5e9, "dur": 10100, "tracks": [{"aid": 1, "desc": "DD+ 5.1", "default": True, "original": True}]}
        self.assertEqual(render.choose({"releases": [lossy, orig]})[0]["id"], "o")
        dub = {"id": "x", "path": "/x.mkv", "size": 5e9, "tracks": [{"aid": 1, "desc": "DD 5.1", "default": True}]}
        self.assertEqual(render.choose({"releases": [dub, dict(lossy, tracks=[])]})[0]["id"], "x")     # nothing marked: as played
        self.assertEqual(render.choose({"releases": [dub, dict(orig, dur=None, size=1)]})[0]["id"], "o")
        r, _, why = render.choose({"releases": [dub, dict(orig, tracks=[dict(orig["tracks"][0], original=False)]), lossy]})
        self.assertEqual(r["id"], "w")
        r, _, why = render.choose({"releases": [dub, {"id": "y", "path": "/y.mkv", "tracks": [{"aid": 1, "desc": "DD 2.0", "original": True}], "dur": 100},
                                                dict(dub, id="z", dur=10100)]})
        self.assertIsNone(r)
        self.assertIn("split", why)                                              # its one original is a part of a split film
        r, _, why = render.choose({"releases": [dict(dub, tracks=[dict(dub["tracks"][0], added=True)]),
                                                {"id": "q", "path": "/q.mkv", "tracks": [{"aid": 1, "desc": "DD 2.0", "original": True}]}]})
        self.assertEqual(r["id"], "q")
        full = {"id": "f", "path": "/f.mkv", "size": 90e9, "dur": 15800, "tracks": [{"aid": 1, "desc": "Atmos (TrueHD) 7.1", "default": True, "original": True}]}
        disc1 = {"id": "d", "path": "/d1.mkv", "size": 40e9, "dur": 7660, "tracks": [{"aid": 1, "desc": "Atmos (TrueHD) 7.1", "default": True, "original": True}]}
        self.assertEqual(render.choose({"releases": [disc1, full]})[0]["id"], "f")   # the smaller file is only its first half
        self.assertIn("split", render.choose({"releases": [disc1, dict(disc1, id="e", dur=15800, tracks=[dict(orig["tracks"][0], original=False)])]})[2])
        self.assertEqual(render.choose({"releases": [dict(disc1, id="n", dur=None), full]})[0]["id"], "n")  # length unknown: kept
        self.assertEqual(render.choose({"releases": [dict(dub, tracks=[dict(dub["tracks"][0])]), dict(full, tracks=[])]})[2:], (render.CHANNELS,))

    def test_a_channel_mix_is_folded_onto_the_beds_speakers_by_name(self):
        names = ["FL", "FR", "FC", "LFE", "SL", "SR", "TFL", "TFR"]
        fold, where = render.bed(names)
        self.assertEqual(fold, "FL+FR+FC+LFE+SL+SR")
        self.assertEqual(where, {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5})
        fold, where = render.bed(["FL", "FC", "LFE", "TFR", "ODD"])
        self.assertEqual((fold, where), ("FL+FC+LFE", {0: 0, 1: 1, 2: 2}))
        rows = render.placed({7: {"p": [-1.0, -2.0, -3.0], "r": [-10.0, -20.0, -30.0]}}, where, 5)
        self.assertEqual(rows[7]["r"], [-10.0, -20.0, -30.0, -120.0, -120.0])     # nothing plays on the ceiling: the floor
        self.assertEqual(render.bed(["TFL", "TFR"]), ("", {}))


class Reading(unittest.TestCase):
    def test_channels_in_the_layouts_order_with_their_roles(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.yaml")
            with open(p, "w") as f:
                f.write(LAYOUT)
            names, plan = render.layout(p)
        self.assertEqual(names, ["FL", "FC", "LFE", "TFR", "ODD"])
        self.assertEqual([x.get("role") for x in plan], ["bed", "bed", "sub", "height", None])
        self.assertGreater(plan[0]["az"], 0)        # left is positive, as the level stream gives it

    def test_ffmpegs_levels_one_row_a_second_silence_at_the_floor(self):
        lines = astats({0: [(-3.0, -20.04), ("-inf", "-inf")], 1: [(1.5, -12.0), (-40.0, "nan")]})
        rows = render.parse(["[Parsed_ametadata_3 @ 0x1] noise\n"] + lines)
        self.assertEqual(rows[0], {"p": [-3.0, -120.0], "r": [-20.0, -120.0]})
        self.assertEqual(rows[1], {"p": [1.5, -40.0], "r": [-12.0, -120.0]})      # over 0 dBFS is kept: the output is float
        cut = render.parse(lines + ["frame:2    pts:96000  pts_time:2\n", "lavfi.astats.1.Peak_level=-3.0\n", "lavfi.astats.1.RMS_level=-9.0\n"])
        self.assertEqual(sorted(cut), [0, 1])                                        # printing stopped part way: not a row
        jit = render.parse([ln for i, t in enumerate(("0", "0.9995", "2.0015", "2.99983"))
                            for ln in (f"frame:{i}    pts:0  pts_time:{t}\n", f"lavfi.astats.1.RMS_level=-{i}.0\n")])
        self.assertEqual(sorted(jit), [0, 1, 2, 3])                                  # a decoded stream's seconds, a little off


class Pipe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        lib = os.path.join(tmp.name, "lib")
        os.makedirs(os.path.join(lib, "Film.One.2001"))
        with open(os.path.join(lib, "Film.One.2001", "Film.One.2001.1080p.BluRay.x264-AAA.mkv"), "wb") as f:
            f.truncate(400_000_000)
        orender = os.path.join(tmp.name, "orender")
        bridges = os.path.join(tmp.name, "bridges")
        os.makedirs(orender)
        os.makedirs(bridges)
        for p in (os.path.join(orender, "orender"), os.path.join(orender, "liborender.so.0"),
                  os.path.join(bridges, "libharletty_dolby_bridge.so"), os.path.join(bridges, "libharletty_dts_bridge.so")):
            open(p, "w").close()
        os.chmod(os.path.join(orender, "orender"), 0o755)
        with open(os.path.join(orender, "VERSION"), "w") as f:
            f.write("v0.8.0\nsha256:00\n")
        self.layout = os.path.join(tmp.name, "omniphony.yaml")
        with open(self.layout, "w") as f:
            f.write(LAYOUT)
        cfg = dict(config.DEFAULTS)
        cfg.update(library=lib, data_dir=os.path.join(tmp.name, "data"), cache_dir=os.path.join(tmp.name, "cache"),
                   extra=[], curated=[], skip=set(), intros=[], intro_skip=[], intro_tests=[], intro_titles=[], rules="",
                   shelf_history="", scenebook="", tmdb_key="", gemini_key="", probe=False, auto_scenes=False, port=8686,
                   prefer_original_audio=True, prefer_imax=True, min_film_mb=300.0, reel_scene=180.0, buffer=5.0, scores=True,
                   faces=False, faces_top=0, faces_on_pause=False, faces_python="", ipc_socket=os.path.join(tmp.name, "none.sock"),
                   render=True, render_top=5, orender_dir=orender, render_bridges=bridges, room_layout=self.layout)
        os.makedirs(cfg["data_dir"])
        os.makedirs(cfg["cache_dir"])
        self.cfg = cfg
        self.cat = cat = catalog.Catalog(cfg)
        cat.rescan()
        self.film = next(t for t in cat.titles.values() if t["kind"] == "film")
        self.rel = self.film["releases"][0]
        self.rel["tracks"] = [{"aid": 1, "desc": "DD 5.1", "default": True}, {"aid": 2, "desc": "Atmos (TrueHD) 7.1"}]
        self.rel["play_aid"] = 2
        self.ren = cat.renderer
        self.ren.which = lambda name: "/usr/bin/" + name
        self.calls = []

    def fakes(self, *measures):
        """One piece (reader, orender, measurer) per measuring fake given; a piece asked for beyond them gives nothing."""
        procs = [p for m in measures for p in (FakeProc(), FakeProc(), m)]

        def popen(cmd, **kw):
            self.calls.append((cmd, kw))
            return procs[len(self.calls) - 1] if len(self.calls) <= len(procs) else FakeProc()
        self.ren.popen = popen
        return procs

    def test_the_track_is_rendered_through_a_copy_of_the_layout_and_saved_like_a_score(self):
        rows = {s: [(-6.0, -20.0), (-8.0, -22.0), (-10.0, -30.0), (-9.0, -25.0), ("-inf", "-inf")] for s in range(3)}
        self.fakes(FakeProc(astats(rows)))
        self.assertEqual(self.ren.run(), 1)
        (ex, ex_kw), (ren, ren_kw), (me, _) = self.calls
        self.assertEqual(ex[ex.index("-map") + 1], "0:a:1")                          # mpv's aid 2 is ffmpeg's second audio
        self.assertEqual(ex[ex.index("-f") + 1], "truehd")
        self.assertEqual(ex[ex.index("-i") + 1], self.rel["path"])                    # no WebDAV side: the library's file
        cfg_copy = ren[ren.index("--config") + 1]
        self.assertNotEqual(cfg_copy, self.layout)
        self.assertFalse(os.path.exists(cfg_copy))                                    # a temporary copy, gone again
        self.assertNotIn("--save-config", ren)
        self.assertIn("--no-osc", ren)
        self.assertEqual(ren[ren.index("--output-backend") + 1], "file")
        self.assertEqual(ren_kw["env"]["LD_LIBRARY_PATH"], self.cfg["orender_dir"])
        self.assertEqual(sum(1 for x in ren if x == "--bridge-path"), 2)
        rec = render.load(self.cfg["data_dir"], self.cat.score_key(self.film))
        self.assertEqual(rec["channels"], ["FL", "FC", "LFE", "TFR", "ODD"])
        self.assertEqual((rec["source"], rec["release"], rec["aid"], rec["track"], rec["engine"]), ("rendered", self.rel["id"], 2, "Atmos (TrueHD) 7.1", "v0.8.0"))
        self.assertEqual(rec["rows"]["2"]["r"], [-20.0, -22.0, -30.0, -25.0, -120.0])
        self.assertFalse(self.ren.stale(self.film))
        self.assertEqual(self.ren.run(), 0)                                           # done: not again

    def test_over_webdav_the_relay_is_read_never_the_link(self):
        class Dav:
            def link(self, path):
                return "https://user:secret@dav.example/x.mkv", 1
        self.cat.dav = Dav()
        src = self.ren.source(self.rel)
        self.assertTrue(src.startswith("http://127.0.0.1:8686/dav/" + self.rel["id"] + "/"))
        ex = self.ren.commands(src, 0, ("truehd", "dolby"), "/tmp/c.yaml")[0][1]
        self.assertNotIn("secret", " ".join(ex))
        self.assertIn("-reconnect", ex)

    def test_a_copy_the_webdav_side_refuses_is_read_through_the_mount(self):
        """2 Jan 2027: Real-Debrid's WebDAV answered 503 for 16 films the mount still read, so they never rendered."""
        from foyer_lib import webdav

        class Dav:
            def covers(self, path):
                return True

            def link(self, path, fresh=False):
                raise webdav.Unavailable("HTTP 503")
        self.cat.dav = Dav()
        with tempfile.NamedTemporaryFile(suffix=".mkv") as f:
            f.write(b"0123456789")
            f.flush()
            rel = dict(self.rel, path=f.name)
            self.assertEqual(self.ren.source(rel), f.name)                  # the whole-file render: the file, not the relay
            read, size = self.ren.reader(rel)                               # the sampled one: the file's bytes
            self.assertEqual((size, read(2, 5)), (10, b"234"))
        gone = dict(self.rel, path="/nowhere/gone.mkv")                     # refused and not on the mount: refused as before
        self.assertTrue(self.ren.source(gone).startswith("http://127.0.0.1:8686/dav/"))
        with self.assertRaises(OSError):
            self.ren.reader(gone)

    def test_real_debrids_own_link_comes_first_then_webdav_then_the_mount(self):
        """2 Jan 2027: Real-Debrid's WebDAV refused most copies of nine films and the mount failed halfway through them;
        the API's direct links read most of them whole."""
        from foyer_lib import webdav
        asked = []

        class Way:
            def __init__(self, name, gives):
                self.name, self.gives = name, gives

            def covers(self, path):
                return True

            def link(self, path, fresh=False):
                asked.append(self.name)
                if not self.gives:
                    raise webdav.Unavailable("HTTP 451: infringing_file", final=True)
                return "https://host.example/d/SIGNED/x.mkv", 10

            def read(self, path, a, b):
                yield b"0123456789"[a:b + 1]
        base = "http://127.0.0.1:8686/"
        self.cat.rd, self.cat.dav = Way("rd", True), Way("dav", True)
        self.assertTrue(self.ren.source(self.rel).startswith(base + "rd/" + self.rel["id"] + "/"))
        read, size = self.ren.reader(self.rel)
        self.assertEqual((size, read(2, 5), self.ren.via), (10, b"234", "rd"))
        self.assertNotIn("SIGNED", " ".join(self.ren.commands(self.ren.source(self.rel), 0, ("truehd", "dolby"), "/tmp/c.yaml")[0][1]))
        self.cat.rd = Way("rd", False)
        asked.clear()
        self.assertTrue(self.ren.source(self.rel).startswith(base + "dav/"))
        self.assertEqual((asked, self.ren.via), (["rd", "dav"], "dav"))
        self.cat.dav = Way("dav", False)
        with tempfile.NamedTemporaryFile(suffix=".mkv") as f:
            self.assertEqual(self.ren.source(dict(self.rel, path=f.name)), f.name)
            self.assertEqual(self.ren.via, "mount")
        self.cat.dav = None
        self.assertTrue(self.ren.source(dict(self.rel, path="/nowhere/gone.mkv")).startswith(base + "rd/"))  # says why, later

    def test_a_film_starting_stops_the_render_and_an_asked_one_stays_first(self):
        cat = self.cat

        def start_film():
            cat.player.now = {"playing": True}
        procs = self.fakes(FakeProc(astats({0: [(-6.0, -20.0)] * 5}), hold=True, on_hold=start_film))
        self.ren.request(self.film["id"])
        self.assertEqual(self.ren.run(), 0)
        self.assertTrue(all(p.killed or p.done for p in procs))
        self.assertTrue(procs[2].killed)
        self.assertIsNone(render.load(self.cfg["data_dir"], cat.score_key(self.film)))
        self.assertEqual(self.ren._asked, [self.film["id"]])                          # done again later, from the start
        self.assertNotIn(self.film["id"], self.ren.state["skipped"])
        self.assertEqual(self.ren.run(), 0)                                           # nothing starts while a film plays
        self.assertEqual(len(self.calls), 3)

    def test_a_layout_that_doesnt_match_the_output_is_an_error_not_a_lane(self):
        self.fakes(FakeProc(astats({0: [(-6.0, -20.0)] * 8})))
        self.assertEqual(self.ren.run(), 0)
        self.assertIn("8 channels, but the layout has 5", self.ren.state["skipped"][self.film["id"]])
        self.assertIsNone(render.load(self.cfg["data_dir"], self.cat.score_key(self.film)))

    def test_past_a_break_in_the_stream_the_rest_is_rendered_from_just_after_it(self):
        self.rel["dur"] = 600.0
        row = [(-6.0, -20.0)] * 5
        self.fakes(FakeProc(astats({s: row for s in range(300)})),        # orender ends cleanly at 300 s (an interval)
                   FakeProc(astats({s: row for s in range(297)})))        # the rest, from 303 s
        self.assertEqual(self.ren.run(), 1)
        ex2 = self.calls[3][0]
        self.assertEqual(ex2[ex2.index("-i") - 2:ex2.index("-i")], ["-ss", "303"])     # sought to past the break ...
        self.assertEqual(ex2[ex2.index("-map") + 2:ex2.index("-map") + 4], ["-ss", "0"])  # ... and nothing before it kept
        rec = render.load(self.cfg["data_dir"], self.cat.score_key(self.film))
        self.assertEqual(rec["breaks"], [300])
        self.assertEqual(len(rec["rows"]), 597)
        self.assertNotIn("301", rec["rows"])                                         # skipped, left empty
        self.assertIn("599", rec["rows"])

    def test_a_stalled_renderer_ends_its_piece_without_reading_the_rest(self):
        self.rel["dur"] = 200.0
        row = [(-6.0, -20.0)] * 5
        old = render.STALL_S, render.WATCH_S
        render.STALL_S, render.WATCH_S = 0.3, 0.05
        self.addCleanup(lambda: setattr(render, "STALL_S", old[0]) or setattr(render, "WATCH_S", old[1]))
        first = FakeProc(astats({s: row for s in range(100)}), hold=True)    # gives 100 s, then nothing, file still read
        self.fakes(first, FakeProc(astats({s: row for s in range(97)})))
        self.assertEqual(self.ren.run(), 1)
        self.assertTrue(first.killed)
        rec = render.load(self.cfg["data_dir"], self.cat.score_key(self.film))
        self.assertEqual((rec["breaks"], len(rec["rows"])), ([100], 197))

    def test_a_render_that_stops_short_isnt_kept_as_the_film(self):
        self.rel["dur"] = 600.0
        self.fakes(FakeProc(astats({s: [(-6.0, -20.0)] * 5 for s in range(300)})))     # and nothing after, however far on
        self.assertEqual(self.ren.run(), 0)
        self.assertIn("only 300 s of the film's 600 s came out", self.ren.state["skipped"][self.film["id"]])
        self.assertIsNone(render.load(self.cfg["data_dir"], self.cat.score_key(self.film)))
        starts = [c[0][c[0].index("-i") - 1] for c in self.calls[::3][1:]]
        self.assertEqual(starts, ["303", "333", "453"])                             # 3, 30 and 120 s past it, then given up

    def second_copy(self, size=900_000_000):
        path = os.path.join(self.tmp, "Film.One.2001.2160p.REMUX.mkv")
        with open(path, "wb") as f:
            f.truncate(1000)
        other = dict(self.rel, id="eeeeeeeeeeee", path=path, name="Film.One.2001.2160p.REMUX.mkv", size=size,
                     tracks=[dict(x) for x in self.rel["tracks"]])
        self.film["releases"].append(other)
        return other

    def test_a_copy_that_cant_be_read_gives_way_to_the_next(self):
        other = self.second_copy()
        rows = {s: [(-6.0, -20.0)] * 5 for s in range(3)}
        procs = [FakeProc(code=1), FakeProc(), FakeProc(),                     # the best copy: the WebDAV side answers 503
                 FakeProc(), FakeProc(), FakeProc(astats(rows))]                # the next one
        self.calls.clear()

        def popen(cmd, **kw):
            self.calls.append((cmd, kw))
            return procs[len(self.calls) - 1] if len(self.calls) <= len(procs) else FakeProc()
        self.ren.popen = popen
        self.assertEqual(self.ren.run(), 1)
        self.assertEqual([c[0][c[0].index("-i") + 1] for c in self.calls[::3]], [self.rel["path"], other["path"]])
        rec = render.load(self.cfg["data_dir"], self.cat.score_key(self.film))
        self.assertEqual(rec["release"], other["id"])
        self.assertFalse(self.ren.stale(self.film))                             # as good as the best: not done again each round
        self.assertEqual(self.ren.run(), 0)
        other["tracks"] = [{"aid": 1, "desc": "DD+ 5.1", "default": True}]       # had it been a lossy copy, the best is asked again
        self.assertTrue(self.ren.stale(self.film))

    def test_when_no_copy_can_be_read_the_error_says_how_many_were_tried(self):
        self.second_copy()
        procs = [FakeProc(code=1), FakeProc(), FakeProc(), FakeProc(code=1), FakeProc(), FakeProc()]

        def popen(cmd, **kw):
            self.calls.append((cmd, kw))
            return procs[len(self.calls) - 1] if len(self.calls) <= len(procs) else FakeProc()
        self.ren.popen = popen
        self.assertEqual(self.ren.run(), 0)
        why = self.ren.state["skipped"][self.film["id"]]
        self.assertIn("ffmpeg (reading the track) stopped (exit 1)", why)
        self.assertIn("none of its other 1 copy could be read either", why)

    def test_a_failing_renderer_is_not_a_reason_to_try_another_copy(self):
        self.second_copy()
        self.fakes(FakeProc(code=1))
        self.assertEqual(self.ren.run(), 0)
        self.assertIn("ffmpeg (measuring) stopped (exit 1)", self.ren.state["skipped"][self.film["id"]])
        self.assertEqual(len(self.calls), 3)                                    # one copy, one piece

    def test_a_failing_program_is_named(self):
        self.fakes(FakeProc(code=1))
        self.assertEqual(self.ren.run(), 0)
        self.assertIn("ffmpeg (measuring) stopped (exit 1)", self.ren.state["error"])

    def test_a_5_1_original_is_decoded_onto_the_bed_without_orender(self):
        self.rel["tracks"] = [{"aid": 1, "desc": "DTS-HD MA 5.1", "default": True, "original": True},
                              {"aid": 2, "desc": "Atmos (TrueHD) 7.1", "added": True}]
        os.remove(os.path.join(self.cfg["orender_dir"], "orender"))                 # not needed for a channel mix
        self.assertTrue(self.ren.for_title(self.film)["can"])
        self.assertTrue(self.ren.for_title(self.film)["decoded"])
        measure = FakeProc(astats({s: [(-6.0, -20.0), (-8.0, -22.0), (-10.0, -30.0)] for s in range(3)}))
        procs = [FakeProc(), measure]

        def popen(cmd, **kw):
            self.calls.append((cmd, kw))
            return procs[len(self.calls) - 1] if len(self.calls) <= len(procs) else FakeProc()
        self.ren.popen = popen
        rec = self.ren.render_one(self.film)
        self.assertEqual(len(self.calls), 2)                                          # the reader and the decoder: no orender
        (ex, _), (me, _) = self.calls
        self.assertEqual((ex[ex.index("-map") + 1], ex[ex.index("-f") + 1]), ("0:a:0", "matroska"))
        self.assertIn("aformat=sample_fmts=flt:channel_layouts=FL+FC+LFE,", me[me.index("-af") + 1])
        self.assertEqual(rec["channels"], ["FL", "FC", "LFE", "TFR", "ODD"])
        self.assertEqual(rec["rows"]["1"]["r"], [-20.0, -22.0, -30.0, -120.0, -120.0])
        self.assertEqual((rec["track"], rec["engine"], rec["decoded"]), ("DTS-HD MA 5.1", "ffmpeg", {"fold": "FL, FC, LFE"}))
        L = self.cat.lanes(self.film["id"])
        self.assertEqual((L["sound"]["source"], L["sound"]["decoded"]), ("rendered", {"fold": "FL, FC, LFE"}))

    def test_asking_for_a_film_without_its_mix_says_why_not(self):
        self.rel["tracks"] = [{"aid": 1, "desc": "DD 5.1", "default": True}, {"aid": 2, "desc": "Atmos (TrueHD) 7.1", "added": True}]
        other = dict(self.rel, id="ffffffffffff", tracks=[{"aid": 1, "desc": "DD 5.1", "original": True}], dur=100)
        self.film["releases"].append(other)
        self.rel["dur"] = 7000
        with self.assertRaises(ValueError) as e:
            self.ren.request(self.film["id"])
        self.assertIn("split", str(e.exception))
        self.film["releases"].remove(other)
        self.rel["dur"] = None
        with self.assertRaises(LookupError):
            self.ren.request("000000000000")
        self.rel["play_aid"] = 2
        self.ren.which = lambda name: None
        with self.assertRaises(ValueError) as e:
            self.ren.request(self.film["id"])
        self.assertIn("ffmpeg isn't installed", str(e.exception))

    def save_rendered(self, secs, ceiling=-15.0):
        names, plan = render.layout(self.layout)
        render.save(self.cfg["data_dir"], self.cat.score_key(self.film),
                    {"v": 1, "source": "rendered", "channels": names, "plan": plan, "release": self.rel["id"], "aid": 2,
                     "track": "Atmos (TrueHD) 7.1", "name": "Film.One.mkv", "engine": "v0.8.0", "made": 1,
                     "rows": {str(s): {"p": [-3.0] * 5, "r": [-30.0, -30.0, -30.0, ceiling, -120.0]} for s in range(secs)}})

    def test_the_lanes_say_whether_they_were_recorded_or_rendered(self):
        cat, t = self.cat, self.film
        L = cat.lanes(t["id"])
        self.assertIsNone(L["sound"])
        self.assertTrue(L["render"]["can"])                                           # the page offers the button
        self.assertTrue(cat.detail(t["id"])["lanes"])
        self.save_rendered(600)
        L = cat.lanes(t["id"])
        self.assertEqual((L["sound"]["source"], L["sound"]["track"]), ("rendered", "Atmos (TrueHD) 7.1"))
        self.assertEqual(L["sound"]["rms"]["ceiling"][0], -15.0)                      # TFR, by its measured elevation
        self.assertEqual(L["sound"]["rms"]["sub"][0], -30.0)
        score.merge(self.cfg["data_dir"], cat.score_key(t), "Film One", ["FL", "LFE"],
                    {s: {"p": [-1.0, -2.0], "r": [-40.0, -50.0], "n": 20} for s in range(100)}, {"at": 1})
        self.assertEqual(cat.lanes(t["id"])["sound"]["source"], "rendered")           # 100 s recorded against 600 rendered
        score.merge(self.cfg["data_dir"], cat.score_key(t), "Film One", ["FL", "LFE"],
                    {s: {"p": [-1.0, -2.0], "r": [-40.0, -50.0], "n": 20} for s in range(100, 300)}, {"at": 2})
        self.assertEqual(cat.lanes(t["id"])["sound"]["source"], "recorded")           # half of it: the showing wins

    def test_ask_lists_rendered_films_apart_and_the_room_says_where_its_levels_came_from(self):
        cat, t = self.cat, self.film
        self.save_rendered(120)
        A = cat.asker.answers()
        q = {x["id"]: x for x in A["questions"]}
        self.assertEqual((A["have"]["sound"], A["have"]["rendered"]), (0, 1))
        self.assertEqual(q["overhead"]["films"], [])
        self.assertEqual([(x["tid"], x["source"], x["release"]) for x in q["overhead"]["rendered"]], [(t["id"], "rendered", self.rel["id"])])
        R = cat.room_replay(t["id"], 0, 60)
        self.assertEqual((R["source"], len(R["rows"]), R["channels"][3]), ("rendered", 60, "TFR"))
        score.merge(self.cfg["data_dir"], cat.score_key(t), "Film One", ["FL"],
                    {s: {"p": [-1.0], "r": [-40.0], "n": 20} for s in range(10)}, {"at": 1})
        self.assertEqual(cat.room_replay(t["id"], 0, 60)["source"], "recorded")
        self.assertEqual(cat.room_replay(t["id"], 30, 60)["source"], "rendered")      # no showing reached this stretch
        self.assertEqual(cat.asker.answers()["have"]["rendered"], 1)                  # 10 s recorded against 120 rendered
        score.merge(self.cfg["data_dir"], cat.score_key(t), "Film One", ["FL"],
                    {s: {"p": [-1.0], "r": [-40.0 if s < 40 else -10.0], "n": 20} for s in range(10, 80)}, {"at": 2})
        A = cat.asker.answers()
        self.assertEqual((A["have"]["sound"], A["have"]["rendered"]), (1, 0))        # half of it recorded: answered from that
        self.assertEqual([x["tid"] for x in {x["id"]: x for x in A["questions"]}["jump"]["films"]], [t["id"]])


class Index(unittest.TestCase):
    def test_the_header_once_and_the_clusters_that_hold_a_stretch(self):
        b, at = tiny_mkv(pad=2_000_000)                 # the first cluster past the first megabyte: the header is read again, larger
        reads = []

        def read(a, e):
            reads.append((a, e))
            return b[a:e]
        idx = mkv.Index(read, len(b))
        self.assertEqual(len(idx.head), at[0][1])                                     # everything before the first cluster
        seg = b.index(b"\x18\x53\x80\x67") + 4
        self.assertEqual(idx.head, b[:seg] + b"\x01" + b"\xff" * 7 + b[seg + 8:at[0][1]])  # the Segment's size made unknown
        self.assertEqual(idx.times[:3], [0.0, 2.0, 4.0])
        self.assertLess(sum(e - a for a, e in reads), len(b) * 2)
        self.assertLessEqual(len(reads), 5)
        start, end, t1 = idx.span(11, 4)                                              # 11..15 s: the clusters at 10, 12 and 14
        self.assertEqual((start, end, t1), (at[5][1], at[8][1], 10.0))
        self.assertEqual(idx.span(10, 4)[:2], (at[5][1], at[7][1]))
        self.assertIsNone(idx.span(117, 4))                                           # past the last cluster that can be bounded

    def test_files_it_cannot_index_say_so(self):
        for b in (bytes(5000), tiny_mkv(cues=False)[0], b"\x1aE\xdf\xa3\x80" + bytes(100)):
            with self.assertRaises(mkv.NotIndexed):
                mkv.Index(lambda a, e: b[a:e], len(b))


class Sampled(unittest.TestCase):
    setUp = Pipe.setUp

    def write_film(self, secs=120):
        self.mkv, self.at = tiny_mkv(secs)
        with open(self.rel["path"], "wb") as f:
            f.write(self.mkv)
        self.rel["dur"] = secs
        self.cfg["render_every"] = self.ren.every = 20
        self.calls, self.fed, self.secs, lock = [], [], 4, threading.Lock()

        def popen(cmd, **kw):
            with lock:
                self.calls.append(cmd)
            if "-f" in cmd and cmd[cmd.index("-f") + 1] == "matroska":
                p = FakeProc()
                self.fed.append((cmd, p.stdin))
                return p
            if cmd[0].endswith("orender") or not isinstance(kw.get("stdin"), FakeOut):   # orender, or reading the whole file
                return FakeProc()
            return FakeProc(astats({s: [(-6.0, -20.0 - s)] * 5 for s in range(self.secs)}))   # a stretch's own seconds 0..3
        self.ren.popen = popen

    def test_a_few_seconds_every_twenty_reading_only_the_clusters_that_hold_them(self):
        self.write_film(120)
        self.assertEqual(self.ren.run(), 1)
        extracts = [c for c, _ in self.fed]
        self.assertEqual(len(extracts), 6)                                            # 10, 30, 50, 70, 90, 110
        for cmd, fed in self.fed:
            self.assertEqual(cmd[cmd.index("-i") + 1], "-")                          # fed on stdin: no path, no link
            self.assertEqual(cmd[cmd.index("-map") + 1], "0:a:1")
            self.assertEqual(cmd[cmd.index("-ss") + 1], "0.000")                     # every stretch starts on a cluster here
            self.assertTrue(fed.closed)
            self.assertLess(len(fed.data), len(self.mkv) / 4)
        one = next(f for c, f in self.fed if bytes(f.data).endswith(self.mkv[self.at[5][1]:self.at[7][1]]))
        self.assertEqual(len(one.data), self.at[0][1] + self.at[7][1] - self.at[5][1])  # the header, then clusters 10 s to 14 s
        rec = render.load(self.cfg["data_dir"], self.cat.score_key(self.film))
        self.assertEqual(sorted(int(k) for k in rec["rows"]), [at + s for at in (10, 30, 50, 70, 90, 110) for s in (1, 2, 3)])
        self.assertEqual(rec["rows"]["11"]["r"], [-21.0] * 5)                       # the stretch's second 1 is the film's 11
        self.assertEqual((rec["sampled"], rec["dur"]), ({"every": 20, "kept": 3, "stretches": 6}, 120))
        full = render.filled(rec)
        self.assertEqual(full["rows"]["14"], rec["rows"]["13"])
        self.assertEqual(full["rows"]["20"], rec["rows"]["13"])                     # held until the next sample
        self.assertEqual(full["rows"]["31"], rec["rows"]["31"])
        self.assertNotIn("5", full["rows"])
        self.assertEqual(sorted(int(k) for k in full["rows"]), list(range(11, 120)))  # nothing before the first, nor past the end
        L = self.cat.lanes(self.film["id"])
        self.assertEqual((L["sound"]["source"], L["sound"]["sampled"]["every"]), ("rendered", 20))
        self.assertEqual(L["render"]["have"]["sampled"]["stretches"], 6)
        self.assertEqual(self.cat.room_replay(self.film["id"], 0, 60)["sampled"]["every"], 20)

    def test_render_it_all_reads_the_whole_file_and_so_do_files_without_an_index(self):
        self.write_film(120)
        self.ren.request(self.film["id"], full=True)
        self.secs = 120
        self.assertEqual(self.ren.run(), 1)
        self.assertEqual(self.fed, [])
        self.assertEqual(self.calls[0][self.calls[0].index("-i") + 1], self.rel["path"])
        self.assertNotIn("sampled", render.load(self.cfg["data_dir"], self.cat.score_key(self.film)))
        self.assertFalse(self.ren._full)
        os.remove(render.path(self.cfg["data_dir"], self.cat.score_key(self.film)))
        with open(self.rel["path"], "wb") as f:
            f.truncate(400_000_000)                                                   # not Matroska that can be indexed
        self.calls.clear()
        self.assertEqual(self.ren.run(), 1)
        self.assertEqual(self.calls[0][self.calls[0].index("-i") + 1], self.rel["path"])

    def test_most_stretches_failing_is_an_error_not_a_lane(self):
        self.write_film(120)
        good = self.ren.popen

        def popen(cmd, **kw):
            if "-f" in cmd and cmd[cmd.index("-f") + 1] == "matroska" and cmd[cmd.index("-ss") + 1] == "0.000" and len(self.fed) % 2:
                raise OSError("no ffmpeg")
            return good(cmd, **kw)
        self.ren.popen = popen
        self.assertEqual(self.ren.run(), 0)
        self.assertIn("sampled stretches could be rendered", self.ren.state["skipped"][self.film["id"]])
        self.assertIsNone(render.load(self.cfg["data_dir"], self.cat.score_key(self.film)))

    def test_ask_doesnt_find_jumps_between_samples(self):
        names, plan = render.layout(self.layout)
        rows = {str(s): {"p": [-3.0] * 5, "r": [-60.0 if s < 400 else -5.0] * 5} for s in range(1, 800, 20)}
        render.save(self.cfg["data_dir"], self.cat.score_key(self.film),
                    {"v": 1, "source": "rendered", "channels": names, "plan": plan, "release": self.rel["id"], "aid": 2,
                     "track": "Atmos (TrueHD) 7.1", "name": "Film.One.mkv", "engine": "v0.8.0", "made": 1, "rows": rows,
                     "sampled": {"every": 20, "kept": 3, "stretches": 40}, "dur": 800})
        q = {x["id"]: x for x in self.cat.asker.answers()["questions"]}
        self.assertEqual(q["jump"]["rendered"], [])
        self.assertTrue(q["overhead"]["rendered"][0]["sampled"])

    def test_the_interval_is_read_from_foyer_ini(self):
        ini = os.path.join(self.tmp, "foyer.ini")
        for given, every in (("render_every = 3", 8), ("render_every = 0", 0), ("render_every = x", 20), ("", 20)):
            with open(ini, "w") as f:
                f.write(f"[foyer]\nlibrary = {self.tmp}\n{given}\n")
            with unittest.mock.patch.object(config, "CONFIG", ini):
                self.assertEqual(config.load()["render_every"], every, given)


class Installer(unittest.TestCase):
    def test_it_takes_the_players_engine_version(self):
        with tempfile.TemporaryDirectory() as d:
            v = os.path.join(d, "VERSIONS")
            with open(v, "w") as f:
                f.write("installed 2026-12-20\nplayer (mgth/Omniphony release) mpv-v0.8.0\nengine (mgth/Omniphony release) v0.8.0\n"
                        "bridge (harletty-bridge release) v0.10.0\n")
            run = lambda *a: subprocess.run(["bash", os.path.join(HERE, "tools", "render", "install.sh"), "--dry-run", *a],
                                            env=dict(os.environ, FOYER_PLAYER_VERSIONS=v), capture_output=True, text=True)
            out = run()
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("orender v0.8.0 (omniphony-v0.8.0-linux-x86_64.tar.gz from mgth/Omniphony)", out.stdout)
            self.assertIn("v0.9.1", run("v0.9.1", d).stdout)
            self.assertEqual(run("latest").returncode, 2)
            os.remove(v)
            self.assertEqual(run().returncode, 2)


if __name__ == "__main__":
    unittest.main()
