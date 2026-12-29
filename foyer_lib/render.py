"""Rendered sound lanes: what each speaker would be sent, worked out from a film's object track without playing it.

A recorded score (score.py) needs the film to be watched. For a film whose track is an object mix (Atmos in TrueHD or
DD+, DTS:X), Omniphony's own renderer can do the same work offline: ffmpeg copies the track out of the file as it is,
orender (the renderer the player uses, run as a program: see tools/render/install.sh) renders it to the speakers of the
measured layout in Omniphony's config.yaml, and a second ffmpeg measures each speaker's peak and RMS level per second.
Nothing is played, and the rig's audio path is not touched: orender writes to a pipe, never to PipeWire.

What this gives is not what a showing records. The levels are Omniphony's output before CamillaDSP: no room EQ, no
bass management (the sub lane is the LFE channel alone), no mpv volume, and peaks over 0 dBFS are possible, since the
output is floating point. The film page, Ask the library and the room view say which kind they show. A 5.1 or 7.1
track has no objects: in the theatre its ceiling comes from the live upmixer, which this doesn't run, so such a film
isn't rendered, and the reason is kept.

The whole file is read once (the track is spread through it), over Foyer's own WebDAV relay when there is one, so the
signed link never appears on a command line. Among a film's copies with an object track the smallest is read. The job
runs only while nothing plays: when a film starts, the render is stopped and done again later. One file per film:
rendered/<key>.json.gz in the data folder, shaped like a score."""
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

from . import mkv, room, score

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
UPMIXED = "its track has no objects: in the theatre its ceiling comes from the live upmixer, which rendering doesn't run"
_save_lock = threading.Lock()


class NotInstalled(OSError):
    pass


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


def played_track(r):
    """The track the player takes from this copy: the one Foyer picked, else the default, else the first."""
    tracks = r.get("tracks") or []
    aid = r.get("play_aid")
    t = next((x for x in tracks if x.get("aid") == aid), None) if aid else None
    return t or next((x for x in tracks if x.get("default")), None) or (tracks[0] if tracks else None)


ADDED = "its original mix has no objects: the object tracks in your copies were added (a remix or upmix), not the film's own"
PART = 0.8                          # a copy shorter than this share of the longest is one part of a split film (DISC1, CD1)


def choose(t):
    """(copy, track, (format, bridge)) to render for a title, or (None, None, why). Only the film's original mix: a copy
    whose played track the ranking marks as added (a remix, an upmix, an Atmos track only the hybrids carry) isn't used,
    nor one part of a film split across files. Of the copies left whose played track is an object mix, the smallest."""
    rels = [r for r in t.get("releases") or [] if not r.get("disc") and not r.get("is3d") and r.get("path")]
    longest = max((r.get("dur") or 0 for r in rels), default=0)
    marked = any(x.get("original") for r in rels for x in r.get("tracks") or [])
    cands, seen, added, part = [], False, False, False
    for r in rels:
        tr = played_track(r)
        if not tr:
            continue
        seen = True
        k = object_kind(tr.get("desc"))
        if not k:
            continue
        if marked and not tr.get("original"):
            added = True
            continue
        if longest and r.get("dur") and r["dur"] < PART * longest:      # a copy whose length isn't known yet is kept
            part = True
            continue
        cands.append((r.get("size") or 0, r, tr, k))
    if not cands:
        why = ADDED if added else "its only copies with an object track are parts of a film split across files" if part else UPMIXED
        return None, None, (why if seen else "its copies' tracks haven't been read yet")
    cands.sort(key=lambda c: c[0])
    _, r, tr, k = cands[0]
    return r, tr, k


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
            self.sec, self._cur = int(float(m.group(1)) + 1e-6), {}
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

    def missing(self):
        if not self.exe():
            return "orender isn't installed (bash tools/render/install.sh)"
        if not self.which("ffmpeg"):
            return "ffmpeg isn't installed"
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
            why = self.missing()
        return {"can": bool(r) and not why, "why": why, "state": state, "progress": self.state.get("progress") if state == "busy" else None,
                "have": {"secs": len(have["rows"]), "track": have.get("track"), "name": have.get("name"), "made": have.get("made"),
                         "sampled": have.get("sampled")} if have else None,
                "track": tr.get("desc") if r else None, "error": self.state["skipped"].get(t["id"])}

    def ranked(self):
        """Films worth rendering first: in progress, on My List, then the most voted. Only those with an object track."""
        cat = self.cat
        wl = set((cat.store.s.get("watchlist") or {}).keys())
        films = [t for t in list(cat.titles.values()) if t["kind"] in KINDS and choose(t)[0]]

        def going(t):
            return any((r.get("hist") or {}).get("pos") and not (r.get("hist") or {}).get("watched") for r in t.get("releases") or [])
        films.sort(key=lambda t: (not going(t), t["id"] not in wl, -((t.get("meta") or {}).get("votes") or 0)))
        return films[:self.top] if self.top else []

    def stale(self, t):
        """True when the film has no rendered levels for the copy and track that would be chosen now."""
        r, tr, _ = choose(t)
        if not r:
            return False
        have = load(self.data_dir, self.cat.score_key(t))
        return not have or have.get("release") != r["id"] or have.get("aid") != tr.get("aid")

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
        miss = self.missing()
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
        """Foyer's relay of the copy when there is a WebDAV side (the link with its login never reaches a command line),
        else the file in the library."""
        if self.cat.dav:
            return f"http://127.0.0.1:{self.cfg['port']}/dav/{r['id']}/{urllib.parse.quote(os.path.basename(r['path']))}"
        return r["path"]

    def commands(self, src, index, fmt, cfg_path, start=0):
        """The three programs of one piece. From `start` (seconds), the file is sought to and every packet before it is
        dropped (the output -ss 0): stream copy would otherwise begin at the keyframe before, seconds early."""
        ff = self.which("ffmpeg") or "ffmpeg"
        net = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "30"] if src.startswith("http") else []
        seek, trim = (["-ss", str(start)], ["-ss", "0"]) if start else ([], [])
        extract = [ff, "-nostdin", "-v", "fatal", *net, *seek, "-i", src, "-map", f"0:a:{index}", *trim, "-c", "copy", "-f", fmt, "-"]
        render = [self.exe(), "--config", cfg_path, "--loglevel", "error", "render", "--no-osc", "--no-continuous"]
        for b in self.bridges().values():
            render += ["--bridge-path", b]
        render += ["--output-backend", "file", "--output-file", "-", "--output-file-format", "caf", "-"]
        measure = [ff, "-nostdin", "-v", "error", "-f", "caf", "-i", "-", "-af",
                   "aresample=48000,asetnsamples=n=48000:p=0,astats=metadata=1:reset=1:measure_perchannel=RMS_level+Peak_level"
                   ":measure_overall=none,ametadata=print:file=-", "-f", "null", "-"]
        return extract, render, measure

    def busy(self):
        return bool(self.cat.player.now.get("playing"))

    def piece(self, tmp, src, index, fmt, cfg_copy, start, dur, stop, began):
        """One run of the three programs from `start`: (rows by film second, exit codes, error tails, stalled). Raises
        Stopped when a film starts. `stalled`: orender gave nothing for STALL_S while the file was still being read (the
        bridge stops at some breaks in a stream, such as an interval, and then only swallows the rest)."""
        extract, rend, measure = self.commands(src, index, fmt, cfg_copy, start)
        env = dict(os.environ, LD_LIBRARY_PATH=self.dir)
        errs = [open(os.path.join(tmp, f"err{start}-{i}"), "w+b") for i in range(3)]
        nice = (lambda: os.nice(10))
        procs, tails, why, stalled = [], [], [], []
        lv = Levels()
        seen = [time.time()]                    # when the last second came out
        try:
            a = self.popen(extract, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errs[0], preexec_fn=nice)
            procs.append(a)
            b = self.popen(rend, stdin=a.stdout, stdout=subprocess.PIPE, stderr=errs[1], env=env, preexec_fn=nice)
            procs.append(b)
            a.stdout.close()
            c = self.popen(measure, stdin=b.stdout, stdout=subprocess.PIPE, stderr=errs[2], preexec_fn=nice)
            procs.append(c)
            b.stdout.close()
            threading.Thread(target=self._watch, args=(procs, stop, began, why, seen, stalled), daemon=True).start()
            last = None
            for raw in c.stdout:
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
        return {start + s: row for s, row in rows.items()}, codes, tails, bool(stalled)

    def render_film(self, t, stop=None, full=False):
        """Sampled when it can be (a Matroska file with an index, and render_every set), else the whole file."""
        if not full and self.every:
            try:
                return self.sample_one(t, stop)
            except mkv.NotIndexed:
                pass
        return self.render_one(t, stop)

    def reader(self, r):
        """(read(start, end) -> bytes, size) for a copy: from the WebDAV side in Foyer itself when there is one (no link on
        any command line), else from the file."""
        dav = self.cat.dav
        if dav and dav.covers(r["path"]):
            size = dav.link(r["path"])[1]
            return (lambda a, b: b"".join(dav.read(r["path"], a, b - 1))), size

        def read(a, b):
            with open(r["path"], "rb") as f:
                f.seek(a)
                return f.read(b - a)
        return read, os.path.getsize(r["path"])

    def window(self, idx, blob, t1, at, index, fmt, cfg_copy):
        """Render one sampled stretch from the clusters in `blob`: {film second: row}, its first second left out."""
        ff = self.which("ffmpeg") or "ffmpeg"
        extract = [ff, "-nostdin", "-v", "fatal", "-f", "matroska", "-i", "-", "-map", f"0:a:{index}", "-ss", f"{max(0.0, at - t1):.3f}",
                   "-t", str(WINDOW_S), "-c", "copy", "-f", fmt, "-"]
        _, rend, measure = self.commands("", index, fmt, cfg_copy)
        env = dict(os.environ, LD_LIBRARY_PATH=self.dir)
        nice = (lambda: os.nice(10))
        procs = []
        try:
            a = self.popen(extract, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, preexec_fn=nice)
            procs.append(a)
            b = self.popen(rend, stdin=a.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, preexec_fn=nice)
            procs.append(b)
            a.stdout.close()
            c = self.popen(measure, stdin=b.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, preexec_fn=nice)
            procs.append(c)
            b.stdout.close()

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
            for raw in c.stdout:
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

    def sample_one(self, t, stop=None):
        """Render a stretch every `render_every` seconds, reading only the clusters that hold them, several at once so the
        line stays full. Raises mkv.NotIndexed (the file can only be read whole), Stopped, NotInstalled, ValueError."""
        miss = self.missing()
        if miss:
            raise NotInstalled(miss)
        r, tr, k = choose(t)
        if not r:
            raise ValueError(k)
        fmt, _ = k
        dur = r.get("dur") or 0
        if not dur:
            raise mkv.NotIndexed("the copy's length isn't known")
        names, plan = layout(self.layout_path())
        title = (t.get("meta") or {}).get("title") or t.get("title")
        began = time.time()
        read, size = self.reader(r)
        idx = mkv.Index(read, size)
        every = int(self.every)
        starts = list(range(every // 2, int(dur) - WINDOW_S, every))
        halt, lock, sem = threading.Event(), threading.Lock(), threading.Semaphore(RENDERS)
        rows, failed, done, why = {}, [], [0], []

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
                if halt.is_set():
                    return
                with sem:
                    got = self.window(idx, blob, sp[2], at, int(tr["aid"]) - 1, fmt, cfg_copy)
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
            raise ValueError(f"only {done[0]} of {len(starts)} sampled stretches could be rendered" + (f" ({failed[0]})" if failed else ""))
        width = max((len(x["r"]) for x in rows.values()), default=0)
        if width != len(names):
            raise ValueError(f"orender gave {width} channels, but the layout has {len(names)}")
        rec = {"v": 1, "key": self.cat.score_key(t), "title": title, "source": "rendered", "channels": names, "plan": plan,
               "rows": {str(s): row for s, row in sorted(rows.items())}, "release": r["id"], "name": r.get("name") or os.path.basename(r["path"]),
               "aid": tr.get("aid"), "track": tr.get("desc"), "engine": self.version(), "layout": self.layout_path(),
               "made": int(time.time()), "took": round(time.time() - began, 1), "relayed": bool(self.cat.dav), "breaks": [],
               "sampled": {"every": every, "kept": WINDOW_S - 1, "stretches": done[0]}, "dur": round(dur)}
        save(self.data_dir, rec["key"], rec)
        return rec

    def render_one(self, t, stop=None):
        """Render one film and save it. Raises Stopped, NotInstalled, or ValueError / OSError with what went wrong.

        When the output stops before the film's end (orender stalls, or ends cleanly, at a break in the stream), the
        rest is rendered in another piece, sought to just past where it stopped; the seconds skipped stay empty."""
        miss = self.missing()
        if miss:
            raise NotInstalled(miss)
        r, tr, k = choose(t)
        if not r:
            raise ValueError(k)
        fmt, _ = k
        names, plan = layout(self.layout_path())
        src = self.source(r)
        title = (t.get("meta") or {}).get("title") or t.get("title")
        dur = r.get("dur") or 0
        began = time.time()
        rows, breaks, start, tries = {}, [], 0, 0
        with tempfile.TemporaryDirectory(prefix="foyer-render-") as tmp:
            cfg_copy = os.path.join(tmp, "config.yaml")             # orender is given a copy: the real one is never written
            shutil.copyfile(self.layout_path(), cfg_copy)
            while True:
                got, codes, tails, stalled = self.piece(tmp, src, int(tr["aid"]) - 1, fmt, cfg_copy, start, dur, stop, began)
                bad = [(n, c, e) for n, c, e in zip(("ffmpeg (reading the track)", "orender", "ffmpeg (measuring)"), codes, tails) if c]
                if bad and not stalled:
                    n, c, e = bad[0]
                    raise ValueError(f"{n} stopped (exit {c})" + (f": {e.splitlines()[-1]}" if e else ""))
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
            raise ValueError("nothing came out of orender" + (f": {tails[1].splitlines()[-1]}" if tails[1] else ""))
        end = max(rows) + 1
        if dur and end < 0.97 * dur:                        # cut short: not kept as the whole film
            raise ValueError(f"only {end} s of the film's {round(dur)} s came out")
        width = max(len(x["r"]) for x in rows.values())
        if width != len(names):
            raise ValueError(f"orender gave {width} channels, but the layout has {len(names)}")
        rec = {"v": 1, "key": self.cat.score_key(t), "title": title, "source": "rendered", "channels": names, "plan": plan,
               "rows": {str(s): row for s, row in sorted(rows.items())}, "release": r["id"], "name": r.get("name") or os.path.basename(r["path"]),
               "aid": tr.get("aid"), "track": tr.get("desc"), "engine": self.version(), "layout": self.layout_path(),
               "made": int(time.time()), "took": round(time.time() - began, 1), "relayed": src != r["path"], "breaks": breaks}
        save(self.data_dir, rec["key"], rec)
        return rec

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
