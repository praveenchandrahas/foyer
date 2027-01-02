"""Rendered sound lanes: what each speaker would be sent, worked out from a film's own mix without playing it.

A recorded score (score.py) needs the film to be watched. The same levels can be worked out offline from the file:

  an object mix (Atmos in TrueHD or DD+, DTS:X): ffmpeg copies the track out of the file as it is, orender (the renderer
    the player uses, run as a program: see tools/render/install.sh) renders it to the speakers of the measured layout in
    Omniphony's config.yaml, and a second ffmpeg measures each speaker's peak and RMS level per second;
  a channel mix (5.1, 7.1, stereo): ffmpeg decodes it and folds it onto the layout's bed speakers by name (a 7.1 track's
    back pair into the side surrounds, at -3 dB each, as ffmpeg folds it), and measures them. Its ceiling stays empty:
    the mix has none. In the theatre the router's bed upmix adds some, which this doesn't model.

Nothing is played, and the rig's audio path is not touched: everything writes to a pipe, never to PipeWire.

Only the film's own mix is used: the track the ranking marks as the original (an Atmos remix of a 5.1 film is not the
film's sound), from a copy of the whole film (not DISC1 of a split one), and a lossless one (TrueHD, DTS-HD MA, PCM,
FLAC) whenever any copy has it: DD+ and the other lossy formats squeeze the dynamic range and the LFE.

What this gives is not what a showing records. The levels are before CamillaDSP: no room EQ, no bass management (the sub
lane is the LFE channel alone), no mpv volume, and peaks over 0 dBFS are possible, since the output is floating point.
The film page, Ask the library and the room view say which kind they show.

A Matroska file with an index is sampled (a stretch every `render_every` seconds, reading only the clusters that hold
them); anything else is read whole, over Foyer's own WebDAV relay when there is one, so the signed link never appears on
a command line. The job runs only while nothing plays: when a film starts, the render is stopped and done again later.
One file per film: rendered/<key>.json.gz in the data folder, shaped like a score."""
import gzip
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse

from . import config, mkv, room, score

FIRST_S = 300                       # after Foyer starts, before the first round
EVERY_S = 3600
IDLE_S = 30                         # while a film plays, look again this often
TIMEOUT_S = 4 * 3600                # one film, whole file read
STALL_S = 30                        # nothing out of orender for this long while the file is read: the piece has ended
RESUME_S = (3, 30, 120)             # the next piece starts this far past where the last stopped, further if it stops at once
MAX_PIECES = 12
WATCH_S = 1.0
WINDOW_S = 4                        # a sampled stretch; its first second is left out (the renderer settles on the objects)
RENDERS = 4                         # stretches rendered at once, while up to `render_fetches` are being read
KINDS = ("film", "concert")
BRIDGES = {"dolby": "libharletty_dolby_bridge.so", "dts": "libharletty_dts_bridge.so"}
CHANNELS = ("matroska", None)      # a channel mix: copied out in Matroska and decoded by ffmpeg, no renderer
LOSSLESS = ("Atmos (TrueHD)", "TrueHD", "DTS-HD MA", "DTS:X", "PCM", "FLAC")
# Omniphony's speaker names (as room.lane_name gives them) -> the channel of a decoded mix that plays on that speaker
BED = {"FL": "FL", "FR": "FR", "FC": "FC", "LFE": "LFE", "SL": "SL", "SR": "SR", "LS": "SL", "RS": "SR", "BL": "BL", "BR": "BR",
       "RL": "BL", "RR": "BR", "LB": "BL", "RB": "BR", "SBL": "BL", "SBR": "BR", "BC": "BC", "FLC": "FLC", "FRC": "FRC"}
FF_ORDER = ("FL", "FR", "FC", "LFE", "BL", "BR", "FLC", "FRC", "BC", "SL", "SR")       # ffmpeg's own order of those channels
_save_lock = threading.Lock()


class NotInstalled(OSError):
    pass


class Unreadable(OSError):
    """This copy of the film can't be read (the WebDAV side answers 503, the file is gone): the next copy is tried."""


class Stopped(Exception):
    """A film started (or Foyer was asked to stop): the render is given up and done again later."""


# ------------------------------------------------------------------ which track, and how it is read
def object_kind(desc):
    """(ffmpeg's raw format, bridge) for a track's description as rank.describe() writes it, or None: no objects."""
    d = desc or ""
    if d.startswith("Atmos (TrueHD)"):
        return "truehd", "dolby"
    if d.startswith("Atmos (DD+)"):
        return "eac3", "dolby"
    if d.startswith("DTS:X"):
        return "dts", "dts"
    return None


def kind(desc):
    """How a track is read: (format, bridge) for an object mix, CHANNELS for any other."""
    return object_kind(desc) or CHANNELS


def lossless(desc):
    return (desc or "").startswith(LOSSLESS)


def played_track(r):
    """The track the player takes from this copy: the one Foyer picked, else the default, else the first."""
    tracks = r.get("tracks") or []
    aid = r.get("play_aid")
    t = next((x for x in tracks if x.get("aid") == aid), None) if aid else None
    return t or next((x for x in tracks if x.get("default")), None) or (tracks[0] if tracks else None)


PART = 0.8                          # a copy shorter than this share of the longest is one part of a split film (DISC1, CD1)


def choose(t):
    """(copy, track, kind) to render for a title: the first of candidates(), or (None, None, why)."""
    cands, why = candidates(t)
    return cands[0] if cands else (None, None, why)


def candidates(t):
    """([(copy, track, kind)] best first, why there are none). Only the film's original mix: when the ranking
    marks one in any copy, each copy's original track (whatever a pin makes the player take), else the track it plays;
    never one part of a film split across files. Of those, a lossless track before a lossy one (DD+ squeezes the dynamic
    range and the LFE), then an object mix before a channel one, then the smallest file."""
    rels = [r for r in t.get("releases") or [] if not r.get("disc") and not r.get("is3d") and r.get("path")]
    longest = max((r.get("dur") or 0 for r in rels), default=0)
    marked = any(x.get("original") for r in rels for x in r.get("tracks") or [])
    cands, seen, part = [], False, False
    for r in rels:
        if not r.get("tracks"):
            continue
        seen = True
        tr = next((x for x in r["tracks"] if x.get("original")), None) if marked else played_track(r)
        if not tr:                                                      # this copy has only added tracks (a dub, a remix)
            continue
        if longest and r.get("dur") and r["dur"] < PART * longest:      # a copy whose length isn't known yet is kept
            part = True
            continue
        k = kind(tr.get("desc"))
        cands.append(((not lossless(tr.get("desc")), k is CHANNELS, r.get("size") or 0), r, tr, k))
    if not cands:
        return [], ("its only copies with its original mix are parts of a film split across files" if part
                    else "its copies' tracks haven't been read yet" if not seen else "none of its copies has a track to read")
    cands.sort(key=lambda c: c[0])
    return [(r, tr, k) for _, r, tr, k in cands], None


def grade(tr):
    """How good a track is to render from, lower is better: (lossy, a channel mix). Copies of the same grade are as good."""
    return (not lossless(tr.get("desc")), kind(tr.get("desc")) is CHANNELS)


def bed(names):
    """For a channel mix: (ffmpeg's channel layout to fold the decoded mix to, {layout index: index in what comes out}),
    from the layout's speaker names. Speakers with no channel of their own (the ceiling) get none."""
    want = {i: BED[n] for i, n in enumerate(names) if n in BED}
    out = [c for c in FF_ORDER if c in set(want.values())]
    return "+".join(out), {i: out.index(c) for i, c in want.items()}


def placed(rows, where, width):
    """Decoded rows ({sec: {"p", "r"}} in ffmpeg's order) laid out in the layout's order, the floor where nothing plays."""
    f = score.FLOOR_DB
    return {s: {k: [row[k][where[i]] if i in where and where[i] < len(row[k]) else f for i in range(width)] for k in ("p", "r")}
            for s, row in rows.items()}


# ------------------------------------------------------------------ the layout: channel names and roles, in orender's order
HEIGHT_EL = 20.0                    # degrees above the ear: a height speaker


def layout(path):
    """(channel names as the level stream gives them, plan [{"name", "role", "az"}]) from Omniphony's measured layout.
    orender writes one channel per speaker, in the layout's order."""
    names, plan = [], []
    for s in room.read_layout(path):
        n = room.lane_name(s["name"])
        p = {"name": n}
        x, y, z = s["x"], s["y"], s["z"]
        if not s["spatialize"]:
            p["role"] = "sub"
        elif s["mode"] == "cartesian" and None not in (x, y, z) and any((x, y, z)):
            az, el = room.angles(x, y, z)
            p.update(role="height" if el >= HEIGHT_EL else "bed", az=az)
        names.append(n)
        plan.append(p)
    return names, plan


# ------------------------------------------------------------------ ffmpeg's per-second levels
_FRAME = re.compile(r"frame:\s*\d+\s+pts:\s*\S+\s+pts_time:\s*([0-9.]+)")
_STAT = re.compile(r"lavfi\.astats\.(\d+)\.(Peak_level|RMS_level)=(\S+)")


def _level(v):
    try:
        x = float(v)
    except ValueError:
        return score.FLOOR_DB
    return score.FLOOR_DB if x != x or x < score.FLOOR_DB else round(x, 1)      # -inf, nan


class Levels:
    """Lines of ffmpeg's ametadata=print in, {second: {"p": [...], "r": [...]}} out, one frame per second of film."""

    def __init__(self):
        self.rows, self.width, self.sec, self._cur = {}, 0, None, None

    def feed(self, line):
        m = _FRAME.search(line)
        if m:
            self._close()
            self.sec, self._cur = int(float(m.group(1)) + 0.5), {}        # nearest: a decoded stream's seconds come out at 0.9995, 2.0015
            return
        m = _STAT.search(line)
        if m and self._cur is not None:
            ch = int(m.group(1))
            self.width = max(self.width, ch)
            self._cur.setdefault(ch, {})["p" if m.group(2) == "Peak_level" else "r"] = _level(m.group(3))

    def _close(self):
        if self._cur:
            w = max(self._cur)
            self.rows[self.sec] = {"p": [self._cur.get(i, {}).get("p", score.FLOOR_DB) for i in range(1, w + 1)],
                                    "r": [self._cur.get(i, {}).get("r", score.FLOOR_DB) for i in range(1, w + 1)]}
        self._cur = None

    def close(self):
        """The rows; a second with fewer channels than the rest is left out (its lines were cut off when a piece was
        stopped part way through printing it)."""
        self._close()
        return {s: r for s, r in self.rows.items() if len(r["r"]) == self.width}


def parse(lines):
    lv = Levels()
    for ln in lines:
        lv.feed(ln)
    return lv.close()


# ------------------------------------------------------------------ the files
def path(data_dir, key):
    return os.path.join(data_dir, "rendered", score.safe(key) + ".json.gz")


def load(data_dir, key):
    """A film's rendered levels, shaped like a score ({"channels", "plan", "rows", ...} with "source": "rendered"), or None."""
    try:
        with gzip.open(path(data_dir, key), "rt", encoding="utf-8") as f:
            s = json.load(f)
        return s if isinstance(s, dict) and isinstance(s.get("rows"), dict) else None
    except (OSError, ValueError, EOFError):
        return None


def save(data_dir, key, rec):
    p = path(data_dir, key)
    with _save_lock:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with gzip.open(p + ".tmp", "wt", encoding="utf-8") as f:
            json.dump(rec, f, separators=(",", ":"))
        os.replace(p + ".tmp", p)


def filled(s):
    """A sampled record as the lanes, Ask and the room read it: each sampled second held until the next one (never for
    longer than the sampling interval, nor past the film's end). The file keeps only what was measured; anything else is returned as it is."""
    sm = (s or {}).get("sampled")
    if not sm:
        return s
    every = int(sm.get("every") or 20)
    rows = {int(k): v for k, v in s["rows"].items()}
    secs = sorted(rows)
    end = int(s.get("dur") or 0) or None
    out = {}
    for i, sec in enumerate(secs):
        stop = min(secs[i + 1] if i + 1 < len(secs) else sec + every, sec + every, end or sec + every)
        for x in range(sec, stop):
            out[str(x)] = rows[sec]
    return dict(s, rows=out)


def levels_for(data_dir, key):
    """What a film's sound lanes are drawn from: the recorded score, unless it is empty or covers less than half of what
    was rendered, in which case the rendered levels. (score or None, "recorded" | "rendered" | None)"""
    rec, ren = score.load(data_dir, key), filled(load(data_dir, key))
    n_rec = len((rec or {}).get("rows") or {})
    n_ren = len((ren or {}).get("rows") or {})
    if n_rec and n_rec * 2 >= n_ren:
        return rec, "recorded"
    if n_ren:
        return ren, "rendered"
    return None, None


# ------------------------------------------------------------------ the job
class Renderer:
    def __init__(self, cfg, cat):
        self.cfg, self.cat = cfg, cat
        self.data_dir = cfg["data_dir"]
        self.dir = os.path.expanduser(cfg.get("orender_dir") or "~/.local/share/foyer/orender")
        self.bridge_dir = os.path.expanduser(cfg.get("render_bridges") or "~/.local/opt/mpv-object-audio/lib")
        self.top = cfg.get("render_top", 10)
        self.every = int(cfg.get("render_every", 20) or 0)      # sample a stretch every this many seconds; 0 = the whole file
        self.fetches = max(1, int(cfg.get("render_fetches", 8) or 8))
        self._full = set()                  # title ids asked to be rendered whole
        self.on = cfg.get("render", True)
        self.state = {"pending": 0, "busy": None, "progress": None, "error": None, "skipped": {}}
        self._asked = []                    # title ids asked for from the film page, done first
        self._copy = None                   # the copy being rendered, so the next one can be tried when it can't be read
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self.popen = subprocess.Popen        # tests put fakes here
        self.which = shutil.which

    # -------------------------------------------------------- what is there
    def exe(self):
        p = os.path.join(self.dir, "orender")
        return p if os.access(p, os.X_OK) and os.path.exists(os.path.join(self.dir, "liborender.so.0")) else None

    def version(self):
        try:
            with open(os.path.join(self.dir, "VERSION")) as f:
                return f.readline().strip() or None
        except OSError:
            return None

    def bridges(self):
        return {k: os.path.join(self.bridge_dir, f) for k, f in BRIDGES.items() if os.path.exists(os.path.join(self.bridge_dir, f))}

    def installed(self):
        return bool(self.exe() and self.which("ffmpeg") and self.bridges())

    def missing(self, k=None):
        """What is missing to render a track of this kind (any kind: everything), or None."""
        if not self.which("ffmpeg"):
            return "ffmpeg isn't installed"
        if k is CHANNELS:
            return None                             # decoded by ffmpeg alone
        if not self.exe():
            return f"orender isn't installed (bash {config.tool('render/install.sh')})"
        if not self.bridges():
            return f"no format bridges in {self.bridge_dir}"
        return None

    def layout_path(self):
        return os.path.expanduser(self.cfg.get("room_layout") or "~/.config/omniphony/config.yaml")

    def for_title(self, t):
        """For the film page: {"can", "why", "state", "have"}."""
        key = self.cat.score_key(t)
        have = load(self.data_dir, key)
        r, tr, k = choose(t)
        state = "busy" if self.state.get("busy_id") == t["id"] else "queued" if t["id"] in self._asked else None
        why = None if r else k
        if r and not self.on:
            why = "rendering is off in foyer.ini (render = no)"
        elif r:
            why = self.missing(k)
        return {"can": bool(r) and not why, "why": why, "state": state, "progress": self.state.get("progress") if state == "busy" else None,
                "have": {"secs": len(have["rows"]), "track": have.get("track"), "name": have.get("name"), "made": have.get("made"),
                         "sampled": have.get("sampled"), "decoded": have.get("decoded")} if have else None,
                "track": tr.get("desc") if r else None, "decoded": bool(r) and k is CHANNELS, "error": self.state["skipped"].get(t["id"])}

    def ranked(self):
        """Films worth rendering first: in progress, on My List, then the most voted. Only those whose own mix can be read."""
        cat = self.cat
        wl = set((cat.store.s.get("watchlist") or {}).keys())
        films = [t for t in list(cat.titles.values()) if t["kind"] in KINDS and choose(t)[0]]

        def going(t):
            return any((r.get("hist") or {}).get("pos") and not (r.get("hist") or {}).get("watched") for r in t.get("releases") or [])
        films.sort(key=lambda t: (not going(t), t["id"] not in wl, -((t.get("meta") or {}).get("votes") or 0)))
        return films[:self.top] if self.top else []

    def stale(self, t):
        """True when the film has no rendered levels from one of the copies and tracks that would be chosen now, as good as
        the best of them (a copy tried after the best one couldn't be read is as good when its track is of the same grade)."""
        cands, _ = candidates(t)
        if not cands:
            return False
        have = load(self.data_dir, self.cat.score_key(t))
        best = grade(cands[0][1])
        return not have or not any(have.get("release") == r["id"] and have.get("aid") == tr.get("aid") and grade(tr) == best
                                   for r, tr, _ in cands)

    def todo(self):
        out = []
        for t in self.ranked():
            if not self.stale(t):
                continue
            key = self.cat.score_key(t)
            m = t.get("meta") or {}
            if m.get("runtime") and len(score.seconds(self.data_dir, key)) >= 0.9 * m["runtime"] * 60:
                continue                                # watched through already: the recorded score says more
            out.append(t)
        return out

    def request(self, tid, full=False):
        """Render this film next: sampled, or the whole file (`full`). Raises LookupError (unknown), ValueError (nothing
        to render, with why)."""
        t = self.cat.titles.get(tid)
        if not t:
            raise LookupError(tid)
        r, _, why = choose(t)
        if not r:
            raise ValueError(f"This film can't be rendered: {why}.")
        if not self.on:
            raise ValueError("Rendering is off in foyer.ini (render = no).")
        miss = self.missing(choose(t)[2])
        if miss:
            raise ValueError(f"Can't render: {miss}.")
        with self._lock:
            if tid not in self._asked and self.state.get("busy_id") != tid:
                self._asked.append(tid)
            if full:
                self._full.add(tid)
            self.state["skipped"].pop(tid, None)
        self._wake.set()
        return self.for_title(t)

    # -------------------------------------------------------- one film
    def source(self, r):
        """Foyer's relay of the copy when Real-Debrid's API or the WebDAV side gives it (a signed link or a login never
        reaches a command line), else the file in the library."""
        way = self.way(r)
        if way:
            return f"http://127.0.0.1:{self.cfg['port']}/{way}/{r['id']}/{urllib.parse.quote(os.path.basename(r['path']))}"
        return r["path"]

    def way(self, r):
        """How to read this copy: "rd" (Real-Debrid's own link, asked of its API), "dav" (the WebDAV side), or "" (the mount),
        the first that gives it. On 2 Jan 2027 Real-Debrid's WebDAV answered 503 for most copies of nine films and the
        mount failed halfway through them; the API's links read most of them. When nothing gives it, the last way
        configured, unless the file is on the mount."""
        last = ""
        for name in ("rd", "dav"):
            src = getattr(self.cat, name, None)
            if not src or (name == "rd" and not src.covers(r["path"])):
                continue
            try:
                src.link(r["path"])
                self.via = name
                return name
            except OSError as e:                         # webdav.Unavailable is one
                print(f"foyer: render: {name} doesn't give {os.path.basename(r['path'])}: {e}", flush=True)
                last = name
        way = "" if os.path.exists(r["path"]) else last
        self.via = way or "mount"                        # kept in the record: which way this render read the film
        return way

    def commands(self, src, index, k, cfg_path, start=0, fold=None):
        """The programs of one piece, as [(name, command, env)]: the reader, orender (an object mix only) and the measurer.
        From `start` (seconds), the file is sought to and every packet before it is dropped (the output -ss 0): stream copy
        would otherwise begin at the keyframe before, seconds early. A channel mix is decoded by the measurer and folded to
        `fold` (bed()'s channel layout)."""
        ff = self.which("ffmpeg") or "ffmpeg"
        fmt = k[0]
        net = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "30"] if src.startswith("http") else []
        seek, trim = (["-ss", str(start)], ["-ss", "0"]) if start else ([], [])
        extract = [ff, "-nostdin", "-v", "fatal", *net, *seek, "-i", src, "-map", f"0:a:{index}", *trim, "-c", "copy", "-f", fmt, "-"]
        stats = ("aresample=48000,asetnsamples=n=48000:p=0,astats=metadata=1:reset=1:measure_perchannel=RMS_level+Peak_level"
                 ":measure_overall=none,ametadata=print:file=-")
        if k is CHANNELS:
            measure = [ff, "-nostdin", "-v", "error", "-f", "matroska", "-i", "-", "-af",
                       f"aformat=sample_fmts=flt:channel_layouts={fold},{stats}", "-f", "null", "-"]
            return [("ffmpeg (reading the track)", extract, None), ("ffmpeg (decoding and measuring)", measure, None)]
        render = [self.exe(), "--config", cfg_path, "--loglevel", "error", "render", "--no-osc", "--no-continuous"]
        for b in self.bridges().values():
            render += ["--bridge-path", b]
        render += ["--output-backend", "file", "--output-file", "-", "--output-file-format", "caf", "-"]
        measure = [ff, "-nostdin", "-v", "error", "-f", "caf", "-i", "-", "-af", stats, "-f", "null", "-"]
        return [("ffmpeg (reading the track)", extract, None), ("orender", render, dict(os.environ, LD_LIBRARY_PATH=self.dir)),
                ("ffmpeg (measuring)", measure, None)]

    def chain(self, stages, first_in, procs):
        """Start the programs piped one into the next, adding each to `procs` as it starts; the first reads `first_in`
        (DEVNULL, or PIPE to be fed). stages: [(name, command, env, stderr)]."""
        nice = (lambda: os.nice(10))
        for _, cmd, env, err in stages:
            kw = {"env": env} if env else {}
            p = self.popen(cmd, stdin=procs[-1].stdout if procs else first_in, stdout=subprocess.PIPE, stderr=err,
                           preexec_fn=nice, **kw)
            if procs:
                procs[-1].stdout.close()
            procs.append(p)
        return procs

    def busy(self):
        return bool(self.cat.player.now.get("playing"))

    def piece(self, tmp, src, index, k, cfg_copy, start, dur, stop, began, fold=None):
        """One run of the programs from `start`: (rows by film second, [(program, exit code, error tail)], stalled).
        Raises Stopped when a film starts. `stalled`: nothing came out for STALL_S while the file was still being read
        (orender's bridge stops at some breaks in a stream, such as an interval, and then only swallows the rest)."""
        stages = self.commands(src, index, k, cfg_copy, start, fold)
        errs = [open(os.path.join(tmp, f"err{start}-{i}"), "w+b") for i in range(len(stages))]
        procs, tails, why, stalled = [], [], [], []
        lv = Levels()
        seen = [time.time()]                    # when the last second came out
        try:
            self.chain([(n, c, e, f) for (n, c, e), f in zip(stages, errs)], subprocess.DEVNULL, procs)
            threading.Thread(target=self._watch, args=(procs, stop, began, why, seen, stalled), daemon=True).start()
            last = None
            for raw in procs[-1].stdout:
                lv.feed(raw.decode("utf-8", "replace"))
                if lv.sec != last:
                    last, seen[0] = lv.sec, time.time()
                    if dur:
                        self.state["progress"] = min(0.99, (start + lv.sec) / dur)
            rows = lv.close()
            codes = [p.wait() for p in procs]
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait()
            for f in errs:
                f.seek(0)
                tails.append(f.read()[-300:].decode("utf-8", "replace").strip())
                f.close()
        if why:
            raise Stopped(why[0])
        return {start + s: row for s, row in rows.items()}, [(n, c, e) for (n, _, _), c, e in zip(stages, codes, tails)], bool(stalled)

    def render_film(self, t, stop=None, full=False):
        """Sampled when it can be (a Matroska file with an index, and render_every set), else the whole file. When a copy
        can't be read, the next best is tried; when none can, the error names how many were."""
        tried, errors = [], []
        while True:
            try:
                if not full and self.every:
                    try:
                        return self.sample_one(t, stop, skip=tried)
                    except mkv.NotIndexed:
                        pass
                return self.render_one(t, stop, skip=tried)
            except Unreadable as e:
                tried.append(self._copy)
                errors.append(str(e))
                if len(tried) >= len(candidates(t)[0]):
                    more = len(tried) - 1
                    raise ValueError(errors[0] + (f" (and none of its other {more} cop{'y' if more == 1 else 'ies'} could be read either)" if more else "")) from None

    def reader(self, r):
        """(read(start, end) -> bytes, size) for a copy, the way way() picks: Real-Debrid's link or the WebDAV side, read in
        Foyer itself (no link on any command line), else the file."""
        way = self.way(r)
        src = getattr(self.cat, way, None) if way else None
        if src and src.covers(r["path"]):
            size = src.link(r["path"])[1]
            return (lambda a, b: b"".join(src.read(r["path"], a, b - 1))), size

        def read(a, b):
            with open(r["path"], "rb") as f:
                f.seek(a)
                return f.read(b - a)
        return read, os.path.getsize(r["path"])

    def window(self, idx, blob, t1, at, index, k, cfg_copy, fold=None):
        """Render one sampled stretch from the clusters in `blob`: {film second: row}, its first second left out."""
        ff = self.which("ffmpeg") or "ffmpeg"
        extract = [ff, "-nostdin", "-v", "fatal", "-f", "matroska", "-i", "-", "-map", f"0:a:{index}", "-ss", f"{max(0.0, at - t1):.3f}",
                   "-t", str(WINDOW_S), "-c", "copy", "-f", k[0], "-"]
        stages = [("ffmpeg (reading the stretch)", extract, None)] + self.commands("", index, k, cfg_copy, fold=fold)[1:]
        procs = []
        try:
            self.chain([(n, c, e, subprocess.DEVNULL) for n, c, e in stages], subprocess.PIPE, procs)
            a = procs[0]

            def feed():
                try:
                    a.stdin.write(idx.head)
                    a.stdin.write(blob)
                except (BrokenPipeError, OSError):
                    pass
                finally:
                    try:
                        a.stdin.close()
                    except OSError:
                        pass
            th = threading.Thread(target=feed, daemon=True)
            th.start()
            lv = Levels()
            for raw in procs[-1].stdout:
                lv.feed(raw.decode("utf-8", "replace"))
            rows = lv.close()
            for p in procs:
                p.wait()
            th.join(5)
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        return {at + s: row for s, row in rows.items() if 1 <= s < WINDOW_S}

    def prepare(self, t, skip=()):
        """(copy, track, kind, layout names, plan, fold, where) for a film, the best copy not in `skip` (ids), or raises
        ValueError / NotInstalled."""
        cands, why = candidates(t)
        left = [c for c in cands if c[0]["id"] not in skip]
        if not left:
            raise ValueError(why or "none of its copies could be read")
        r, tr, k = left[0]
        self._copy = r["id"]
        miss = self.missing(k)
        if miss:
            raise NotInstalled(miss)
        names, plan = layout(self.layout_path())
        fold, where = bed(names) if k is CHANNELS else (None, None)
        if k is CHANNELS and not fold:
            raise ValueError("the layout has no bed speakers by the names a channel mix plays on (FL, FR, FC, LFE, SL, SR, ...)")
        return r, tr, k, names, plan, fold, where

    def record(self, t, r, tr, k, names, plan, where, rows, began, **extra):
        """Check the rows against the layout, place a decoded mix's channels, save, and return the record."""
        width = max((len(x["r"]) for x in rows.values()), default=0)
        if k is CHANNELS:
            if width != len(set(where.values())):
                raise ValueError(f"ffmpeg gave {width} channels, but the layout's bed has {len(set(where.values()))}")
            rows = placed(rows, where, len(names))
        elif width != len(names):
            raise ValueError(f"orender gave {width} channels, but the layout has {len(names)}")
        rec = {"v": 1, "key": self.cat.score_key(t), "title": (t.get("meta") or {}).get("title") or t.get("title"), "source": "rendered",
               "channels": names, "plan": plan, "rows": {str(s): row for s, row in sorted(rows.items())}, "release": r["id"],
               "name": r.get("name") or os.path.basename(r["path"]), "aid": tr.get("aid"), "track": tr.get("desc"),
               "engine": "ffmpeg" if k is CHANNELS else self.version(), "layout": self.layout_path(), "made": int(time.time()),
               "took": round(time.time() - began, 1), "relayed": bool(self.cat.dav) or bool(getattr(self.cat, "rd", None)), "via": getattr(self, "via", "mount"), **extra}
        if k is CHANNELS:
            rec["decoded"] = {"fold": self.fold_text(where, names)}
        save(self.data_dir, rec["key"], rec)
        return rec

    @staticmethod
    def fold_text(where, names):
        return ", ".join(n for i, n in enumerate(names) if i in where)

    def sample_one(self, t, stop=None, skip=()):
        """Render a stretch every `render_every` seconds, reading only the clusters that hold them, several at once so the
        line stays full. Raises mkv.NotIndexed (the file can only be read whole), Stopped, NotInstalled, ValueError."""
        r, tr, k, names, plan, fold, where = self.prepare(t, skip)
        dur = r.get("dur") or 0
        if not dur:
            raise mkv.NotIndexed("the copy's length isn't known")
        began = time.time()
        try:
            read, size = self.reader(r)
            idx = mkv.Index(read, size)
        except NotInstalled:
            raise
        except OSError as e:
            raise Unreadable(str(e) or type(e).__name__) from None
        every = int(self.every)
        starts = list(range(every // 2, int(dur) - WINDOW_S, every))
        halt, lock, sem = threading.Event(), threading.Lock(), threading.Semaphore(RENDERS)
        rows, failed, done, why, unread = {}, [], [0], [], [0]

        def watch():
            while not halt.is_set():
                reason = ("a film started" if self.busy() else "Foyer was asked to stop" if stop and stop.is_set()
                          else "it took longer than four hours" if time.time() - began > TIMEOUT_S else None)
                if reason:
                    why.append(reason)
                    halt.set()
                    return
                time.sleep(WATCH_S)

        def one(at, cfg_copy):
            if halt.is_set():
                return
            sp = idx.span(at, WINDOW_S)
            if not sp:
                return
            try:
                blob = read(sp[0], sp[1])
            except OSError as e:
                failed.append(f"{at}: {e}")
                unread[0] += 1
                return
            try:
                if halt.is_set():
                    return
                with sem:
                    got = self.window(idx, blob, sp[2], at, int(tr["aid"]) - 1, k, cfg_copy, fold)
            except (OSError, ValueError) as e:
                failed.append(f"{at}: {e}")
                return
            with lock:
                for s, row in got.items():
                    rows.setdefault(s, row)
                done[0] += 1
                self.state["progress"] = min(0.99, done[0] / max(1, len(starts)))

        with tempfile.TemporaryDirectory(prefix="foyer-render-") as tmp:
            cfg_copy = os.path.join(tmp, "config.yaml")             # orender is given a copy: the real one is never written
            shutil.copyfile(self.layout_path(), cfg_copy)
            threading.Thread(target=watch, daemon=True).start()
            import concurrent.futures
            try:
                with concurrent.futures.ThreadPoolExecutor(self.fetches) as pool:
                    for f in [pool.submit(one, at, cfg_copy) for at in starts]:
                        f.result()
            finally:
                stopped = bool(why)
                halt.set()
        if stopped:
            raise Stopped(why[0])
        if len(failed) > 0.1 * len(starts) or done[0] < 0.9 * len(starts):
            raise (Unreadable if unread[0] * 2 >= len(failed) > 0 else ValueError)(f"only {done[0]} of {len(starts)} sampled stretches could be rendered" + (f" ({failed[0]})" if failed else ""))
        return self.record(t, r, tr, k, names, plan, where, rows, began, breaks=[],
                           sampled={"every": every, "kept": WINDOW_S - 1, "stretches": done[0]}, dur=round(dur))

    def render_one(self, t, stop=None, skip=()):
        """Render one film and save it. Raises Stopped, NotInstalled, or ValueError / OSError with what went wrong.

        When the output stops before the film's end (orender stalls, or ends cleanly, at a break in the stream), the
        rest is rendered in another piece, sought to just past where it stopped; the seconds skipped stay empty."""
        r, tr, k, names, plan, fold, where = self.prepare(t, skip)
        src = self.source(r)
        dur = r.get("dur") or 0
        began = time.time()
        rows, breaks, start, tries, last = {}, [], 0, 0, []
        with tempfile.TemporaryDirectory(prefix="foyer-render-") as tmp:
            cfg_copy = os.path.join(tmp, "config.yaml")             # orender is given a copy: the real one is never written
            shutil.copyfile(self.layout_path(), cfg_copy)
            while True:
                got, last, stalled = self.piece(tmp, src, int(tr["aid"]) - 1, k, cfg_copy, start, dur, stop, began, fold)
                bad = [(n, c, e) for n, c, e in last if c]
                if bad and not stalled:
                    n, c, e = bad[0]
                    raise (Unreadable if n.startswith("ffmpeg (reading") else ValueError)(f"{n} stopped (exit {c})" + (f": {e.splitlines()[-1]}" if e else ""))
                for sec, row in got.items():
                    rows.setdefault(sec, row)
                end = max(rows) + 1 if rows else 0
                if not dur or end >= 0.97 * dur or len(breaks) >= MAX_PIECES:
                    break
                moved = got and max(got) + 1 > start + 1
                tries = 0 if moved else tries + 1
                if tries >= len(RESUME_S):
                    break
                if moved:
                    breaks.append(end)
                start = max(end, start) + RESUME_S[tries]          # past the break: further each time it stops again at once
                if start >= dur:
                    break
        if not rows:
            n, _, e = next((x for x in last if x[2]), last[-2] if len(last) > 1 else ("ffmpeg", 0, ""))
            raise ValueError(f"nothing came out of {n}" + (f": {e.splitlines()[-1]}" if e else ""))
        end = max(rows) + 1
        if dur and end < 0.97 * dur:                        # cut short: not kept as the whole film
            raise ValueError(f"only {end} s of the film's {round(dur)} s came out")
        return self.record(t, r, tr, k, names, plan, where, rows, began, breaks=breaks, relayed=src != r["path"])

    def _watch(self, procs, stop, began, why, seen, stalled):
        """Stops the render when a film starts, when asked, or when it has taken too long; ends the piece when orender
        has given nothing for STALL_S."""
        while any(p.poll() is None for p in procs):
            reason = ("a film started" if self.busy() else "Foyer was asked to stop" if stop and stop.is_set()
                      else "it took longer than four hours" if time.time() - began > TIMEOUT_S else None)
            if reason or time.time() - seen[0] > STALL_S:
                (why if reason else stalled).append(reason or "stalled")
                for p in procs:
                    if p.poll() is None:
                        p.kill()
                return
            time.sleep(WATCH_S)

    # -------------------------------------------------------- the background job
    def next_film(self):
        with self._lock:
            while self._asked:
                t = self.cat.titles.get(self._asked[0])
                if t:
                    return t, True
                self._asked.pop(0)
        if not self.on:
            return None, False
        for t in self.todo():
            if t["id"] not in self.state["skipped"]:
                return t, False
        return None, False

    def run(self, stop=None):
        """Render until nothing is left to do or a film starts. Returns how many films were done."""
        n = 0
        while not (stop and stop.is_set()):
            if self.busy():
                break
            t, asked = self.next_film()
            if not t:
                break
            self.state.update(busy=(t.get("meta") or {}).get("title") or t.get("title"), busy_id=t["id"], progress=0.0)
            done = False
            try:
                self.render_film(t, stop, full=t["id"] in self._full)
                n += 1
                done = True
                self.state["error"] = None
                self.state["skipped"].pop(t["id"], None)
            except Stopped:
                break                                   # done again later, from the start (an asked-for film stays first)
            except NotInstalled as e:
                self.state["error"] = str(e)
                break
            except (OSError, ValueError, KeyError, TypeError) as e:
                done = True
                self.state["error"] = f"{self.state['busy']}: {e}"[:300]
                self.state["skipped"][t["id"]] = str(e)[:300]    # not tried again until asked, or until Foyer restarts
            finally:
                if asked and done:
                    with self._lock:
                        if t["id"] in self._asked:
                            self._asked.remove(t["id"])
                        self._full.discard(t["id"])
                self.state.update(busy=None, busy_id=None, progress=None)
        self.state["pending"] = len([t for t in self.todo() if t["id"] not in self.state["skipped"]]) if self.on else 0
        return n

    def done(self):
        d = os.path.join(self.data_dir, "rendered")
        return len([f for f in os.listdir(d) if f.endswith(".json.gz")]) if os.path.isdir(d) else 0

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        self._wake.wait(FIRST_S)
        while True:
            self._wake.clear()
            try:
                if self.installed() and not self.busy():
                    self.run()
                elif not self.installed():
                    self.state["error"] = self.missing()
            except Exception as e:                      # the job must never take anything else down
                self.state["error"] = f"{type(e).__name__}: {e}"[:300]
            self._wake.wait(IDLE_S if self.busy() else EVERY_S)     # a film playing: start again soon after it ends

    def status(self):
        s = {k: v for k, v in self.state.items() if k not in ("skipped", "busy_id")}
        return {**s, "done": self.done(), "installed": self.installed(), "engine": self.version(), "on": self.on, "top": self.top,
                "queued": len(self._asked), "failed": len(self.state["skipped"])}
