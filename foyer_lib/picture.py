"""The picture lane: how bright and how colourful each stretch of a film is, read from its seekthumbs thumbnails.

The thumbnails are small previews (usually one every 20 s, already tone-mapped for HDR films), so what is kept is
relative: the brightness of the preview's coded values, 0 to 1, never light in nits. Per film one ffmpeg reads all its
thumbnails at once and scales each to a few pixels; the letterbox bars, which every thumbnail of a scope film carries,
are found per film and left out. For each thumbnail Foyer keeps the mean colour, the brightness, the colourfulness
(Hasler and Süsstrunk's measure) and the share of near-black pixels, in pictures/<film>.json in the data folder.

A background job does the films one after another, and does a film again when its best copy or its thumbnails change.
Without ffmpeg it says so and does nothing, as the track reader does without ffprobe."""
import json
import math
import os
import shutil
import subprocess
import threading
import time

from . import seekpack

W, H = 48, 27
BAR_DARK = 0.06                     # a row this dark (mean luma) ...
BAR_SHARE = 0.97                    # ... in this share of a film's thumbnails is a letterbox bar
TALL_AR = 2.05                      # active width/height at or below this fills (nearly) a 16:9 screen (1.78, 1.85, 1.90, 2.00; excludes 2.20 and 2.39 scope)
NEAR_BLACK = 0.07
FIRST_S = 90
EVERY_S = 3600
TIMEOUT_S = 120
KINDS = ("film", "concert")


class NoFfmpeg(OSError):
    pass


def ffmpeg_bin():
    return shutil.which("ffmpeg")


def pack_jpegs(ix, pack):
    """The thumbnails of a v1 seekthumbs index, in order, as JPEG bytes; None where seekthumbs has none (length 0)."""
    out = []
    with open(pack, "rb") as f:
        for off, n in zip(ix["offsets"], ix["lengths"]):
            if int(n) <= 0:
                out.append(None)
                continue
            f.seek(int(off))
            out.append(f.read(int(n)))
    return out


def decode(jpegs, timeout=TIMEOUT_S):
    """All the thumbnails through one ffmpeg, each scaled to W x H: a list of raw RGB frames. Raises NoFfmpeg, or
    ValueError when ffmpeg fails or gives back a different number of frames (a damaged thumbnail would shift the rest)."""
    exe = ffmpeg_bin()
    if not exe:
        raise NoFfmpeg("ffmpeg isn't installed")
    cmd = [exe, "-v", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-i", "-", "-vf", f"scale={W}:{H}:flags=area",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=lambda: os.nice(10))
    except OSError as e:
        raise NoFfmpeg(f"ffmpeg couldn't be started ({e.strerror or type(e).__name__})") from None
    try:
        out, err = p.communicate(b"".join(jpegs), timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise ValueError("ffmpeg took too long") from None
    size = W * H * 3
    if p.returncode != 0 or len(out) != size * len(jpegs):
        raise ValueError(f"ffmpeg gave {len(out) // size} of {len(jpegs)} frames" + (f" ({err.decode('utf-8', 'replace').strip()[-120:]})" if err else ""))
    return [out[i * size:(i + 1) * size] for i in range(len(jpegs))]


def _luma(r, g, b):
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def row_means(frame):
    """Mean luma of each of the H rows of one frame."""
    out = []
    for y in range(H):
        s = 0.0
        base = y * W * 3
        for x in range(W):
            i = base + x * 3
            s += _luma(frame[i], frame[i + 1], frame[i + 2])
        out.append(s / W)
    return out


def bars(frames):
    """(rows at the top, rows at the bottom) that are dark in nearly every thumbnail: the letterbox, left out of the
    measures. Never more than a third of the picture each."""
    if not frames:
        return 0, 0
    rows = [row_means(f) for f in frames]

    def dark(y):
        return sum(1 for r in rows if r[y] < BAR_DARK) >= BAR_SHARE * len(rows)
    top = 0
    while top < H // 3 and dark(top):
        top += 1
    bottom = 0
    while bottom < H // 3 and dark(H - 1 - bottom):
        bottom += 1
    return top, bottom


def measure(frame, top=0, bottom=0):
    """[r, g, b, brightness (0..1000), colourfulness (rounded), near-black share (0..100)] for one frame, bars left out."""
    rs = gs = bs = lum = 0.0
    rg, yb = [], []
    black = n = 0
    for y in range(top, H - bottom):
        base = y * W * 3
        for x in range(W):
            i = base + x * 3
            r, g, b = frame[i], frame[i + 1], frame[i + 2]
            rs, gs, bs = rs + r, gs + g, bs + b
            v = _luma(r, g, b)
            lum += v
            black += v < NEAR_BLACK
            rg.append(r - g)
            yb.append(0.5 * (r + g) - b)
            n += 1
    if not n:
        return [0, 0, 0, 0, 0, 100]

    def ms(a):
        m = sum(a) / len(a)
        return m, math.sqrt(sum((x - m) ** 2 for x in a) / len(a))
    (mrg, srg), (myb, syb) = ms(rg), ms(yb)
    colour = math.sqrt(srg ** 2 + syb ** 2) + 0.3 * math.sqrt(mrg ** 2 + myb ** 2)
    return [round(rs / n), round(gs / n), round(bs / n), round(1000 * lum / n), round(colour), round(100 * black / n)]


def analyse(ix, pack):
    """{"bars", "rows"}: a row per thumbnail, None where there is no thumbnail (the lane shows a gap, not black)."""
    jpegs = pack_jpegs(ix, pack)
    have = [j for j in jpegs if j]
    frames = iter(decode(have)) if have else iter(())
    got = [next(frames) if j else None for j in jpegs]
    top, bottom = bars([f for f in got if f is not None])
    return {"bars": [top, bottom], "rows": [measure(f, top, bottom) if f is not None else None for f in got]}


def aspect_ratio(pic):
    """Effective picture width/height from a picture lane (thumbnail shape with letterbox bars removed), or None."""
    if not pic:
        return None
    w, h = pic.get("w") or 0, pic.get("h") or 0
    if not (w > 0 and h > 0):
        return None
    b = pic.get("bars") or [0, 0]
    top = b[0] if len(b) > 0 else 0
    bot = b[1] if len(b) > 1 else 0
    kept = H - top - bot
    if kept <= 0:
        return None
    return round((w / h) * (H / kept), 2)


def probe_aspect_ratio(video, is3d=False):
    """Active width/height from a probed HD/4K video stream when already cropped (not a 16:9 container that may carry
    baked-in letterbox bars), or None when unknown."""
    if is3d or not video:
        return None
    w, h = video.get("w") or 0, video.get("h") or 0
    if w < 1280 or h <= 0:                              # SD/DVD frames use non-square pixels
        return None
    ar = w / h
    if abs(ar - 16 / 9) <= 0.04:                        # 16:9 container (e.g. 3840x2160 remux): could be full-frame or letterboxed scope
        return None
    if ar < 1.2 or ar > 3.5:                            # ignore malformed or half-width/half-height shapes
        return None
    return round(ar, 2)


class Lane:
    def __init__(self, cfg, cat):
        self.cfg, self.cat = cfg, cat
        self.dir = os.path.join(cfg["data_dir"], "pictures")
        self.store = os.path.expanduser(cfg.get("seekthumbs_store") or "")
        self.lib = os.path.expanduser(cfg.get("seekthumbs_library") or cfg.get("library") or "")
        self.state = {"done": 0, "pending": 0, "error": None, "busy": None}
        self._cache = {}

    def path(self, key):
        from .score import safe
        return os.path.join(self.dir, safe(key) + ".json")

    def get(self, key):
        p = self.path(key)
        try:
            mt = os.path.getmtime(p)
        except OSError:
            return None
        hit = self._cache.get(p)
        if hit and hit[0] == mt:
            return hit[1]
        try:
            with open(p) as f:
                j = json.load(f)
        except (OSError, ValueError):
            return None
        self._cache[p] = (mt, j)
        return j

    def source(self, t):
        """(the copy, its seekthumbs index, its pack) for the first ranked copy that has thumbnails, or None."""
        for r in t.get("releases") or []:
            if r.get("disc") or not r.get("path"):
                continue
            ix, pack = seekpack.resolve(self.store, self.lib, r["path"])
            if ix and pack and os.path.exists(pack):
                return r, ix, pack
        return None

    def todo(self):
        out = []
        for t in list(self.cat.titles.values()):
            if t["kind"] not in KINDS:
                continue
            src = self.source(t)
            if not src:
                continue
            r, ix, pack = src
            have = self.get(self.cat.score_key(t))
            if have and have.get("path") == r["path"] and have.get("made") == ix.get("made"):
                continue
            out.append((t, r, ix, pack))
        return out

    def run_one(self, t, r, ix, pack):
        res = analyse(ix, pack)
        rec = {"v": 1, "title": (t.get("meta") or {}).get("title") or t.get("title"), "release": r["id"], "name": r.get("name"),
               "path": r["path"], "size": r.get("size"), "made": ix.get("made"), "interval": float(ix["interval"]),
               "w": ix.get("w"), "h": ix.get("h"), **res}
        os.makedirs(self.dir, exist_ok=True)
        p = self.path(self.cat.score_key(t))
        with open(p + ".tmp", "w") as f:
            json.dump(rec, f, separators=(",", ":"))
        os.replace(p + ".tmp", p)
        return rec

    def run(self):
        """One round over the library. Returns how many films were done."""
        jobs = self.todo()
        self.state["pending"] = len(jobs)
        n = 0
        for t, r, ix, pack in jobs:
            self.state["busy"] = (t.get("meta") or {}).get("title") or t.get("title")
            try:
                self.run_one(t, r, ix, pack)
                n += 1
                self.state["error"] = None
            except NoFfmpeg as e:
                self.state["error"] = str(e)
                break
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.state["error"] = f"{self.state['busy']}: {e}"[:200]
            finally:
                self.state["pending"] -= 1
        self.state["busy"] = None
        self.state["done"] = len([f for f in os.listdir(self.dir) if f.endswith(".json")]) if os.path.isdir(self.dir) else 0
        if n > 0:
            dirty = getattr(self.cat, "dirty", None)
            if callable(getattr(dirty, "set", None)):
                dirty.set()
        return n

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        time.sleep(FIRST_S)
        while True:
            try:
                self.run()
            except Exception as e:                      # the job must never take anything else down
                self.state["error"] = f"{type(e).__name__}: {e}"[:200]
            time.sleep(EVERY_S)

    def status(self):
        return dict(self.state)
