"""Find the same moment in another cut of a film, from the seekthumbs thumbnails alone.

A scene is remembered as a short run of picture fingerprints: a 64-bit difference hash (dHash) of the centre band of each
thumbnail from 40 s before its start to 2 minutes after. To place it in another version, that run is slid along the other
version's thumbnails and the best match is taken, if it is clearly better than anything else in the film. That lines up an
extended edition (whose inserted scenes shift everything after them by a fixed amount, not by a stretch), a release with
an extra studio logo, or an IMAX and a scope framing of the same film, with no read of the film itself.

The centre band (60 % of the width, a height of 22.5 % of the width) holds picture in a 16:9 frame, a 2.39:1 frame with or
without letterbox bars, and an IMAX expanded frame, at the same scale, so the framings hash alike. Thumbnails are decoded
with one ffmpeg run per film; the hashes are kept in memory.
"""
import os
import subprocess
import threading

from . import seekpack

BEFORE, AFTER = 300.0, 300.0     # the run of thumbnails that stands for a scene: five minutes either side of its start
STRONG = 10                       # bits (of 64) that may differ for two thumbnails to count as the same picture
MIN_STRONG = 4                    # strong matches needed to place a scene
RATIO = 2.0                       # ... and how many times more than at the best place elsewhere in the film
MIN_PAIRS = 8
SCAN_STEP = 2.0
FILTER = "crop=iw*0.6:iw*0.225,scale=9:8:flags=area,format=gray"

_cache, _lock = {}, threading.Lock()


def _dhash(px):
    """72 grey bytes (9 x 8) -> 64-bit dHash, or None for a frame with nothing in it (black, a fade, a flat colour)."""
    if max(px) - min(px) < 12:
        return None
    h = 0
    for r in range(8):
        row = px[r * 9:(r + 1) * 9]
        for c in range(8):
            h = (h << 1) | (row[c] > row[c + 1])
    return h


def hashes(store, library, path, ffmpeg="ffmpeg"):
    """{"step": seconds between thumbnails, "h": [hash or None per thumbnail]} for one film, or None (no thumbnails)."""
    ix, pack = seekpack.resolve(os.path.expanduser(store or ""), os.path.expanduser(library or ""), path)
    if not ix:
        return None
    key = (pack, ix.get("made"))
    with _lock:
        if key in _cache:
            return _cache[key]
    try:
        offs, lens, step = ix["offsets"], ix["lengths"], float(ix["interval"])
        with open(pack, "rb") as f:
            blob = f.read()
    except (OSError, KeyError, ValueError, TypeError):
        return None
    jpegs = [blob[o:o + n] for o, n in zip(offs, lens)]
    good = [i for i, j in enumerate(jpegs) if len(j) > 4 and j[:2] == b"\xff\xd8"]
    try:
        out = subprocess.run([ffmpeg, "-v", "error", "-f", "mjpeg", "-i", "pipe:0", "-vf", FILTER, "-fps_mode", "passthrough",
                              "-f", "rawvideo", "pipe:1"], input=b"".join(jpegs[i] for i in good), capture_output=True, timeout=180)
    except (OSError, subprocess.SubprocessError):
        return None
    raw = out.stdout
    if len(raw) != 72 * len(good):              # a frame failed to decode: the order can't be trusted
        return None
    h = [None] * len(jpegs)
    for k, i in enumerate(good):
        h[i] = _dhash(raw[k * 72:(k + 1) * 72])
    res = {"step": step, "h": _drop_generic(h, step)}
    with _lock:
        _cache[key] = res
    return res


def _drop_generic(h, step):
    """Blank out thumbnails that look like several others a minute or more away in the same film: end credits, title
    cards, dark corridors. They say nothing about where in a film they are, and they look alike from film to film."""
    out = list(h)
    gap = max(1, int(60 // step))
    for i, x in enumerate(h):
        if x is None:
            continue
        alike = 0
        for j, y in enumerate(h):
            if y is not None and abs(i - j) >= gap and (x ^ y).bit_count() <= STRONG:
                alike += 1
                if alike >= 2:
                    out[i] = None
                    break
    return out


def _at(fp, t):
    i = int(round(t / fp["step"]))
    return fp["h"][i] if 0 <= i < len(fp["h"]) else None


def signature(fp, pos):
    """The fingerprint run for a scene starting at `pos` in a film with hashes `fp`: {"t": [offsets], "h": [hex]}, or None."""
    if not fp:
        return None
    t, h = [], []
    i0, i1 = int((pos - BEFORE) // fp["step"]) + 1, int((pos + AFTER) // fp["step"])
    for i in range(max(0, i0), min(len(fp["h"]), i1 + 1)):
        if fp["h"][i] is not None:
            t.append(round(i * fp["step"] - pos, 1))
            h.append(f"{fp['h'][i]:016x}")
    return {"t": t, "h": h} if len(h) >= MIN_PAIRS else None


def _score(sig, fp, q):
    """(strong matches, mean bits differing) with the scene placed at `q`."""
    strong = d = n = 0
    for off, hx in sig:
        x = _at(fp, q + off)
        if x is not None:
            b = (hx ^ x).bit_count()
            strong += b <= STRONG
            d += b
            n += 1
    return (strong, d / n) if n >= MIN_PAIRS else (0, 64.0)


def align(sig, fp, dur=None, lo=None, hi=None):
    """Where the scene `sig` starts in the film with hashes `fp`: {"pos", "strong", "margin"}, or None when no place in the
    film has enough thumbnails that are clearly the same pictures, and clearly more of them than anywhere else.

    Thumbnails are 20 or 30 s apart, and two versions' thumbnails can fall up to half that apart in time, often on different
    shots; so instead of how alike the pictures are on average, what counts is how many are unmistakably the same picture.
    Over ten minutes that is a handful even when the sampling is out of step, and almost never anywhere else."""
    if not sig or not fp or not sig.get("h"):
        return None
    pairs = [(float(o), int(h, 16)) for o, h in zip(sig["t"], sig["h"])]
    end = float(dur) if dur else len(fp["h"]) * fp["step"]
    q, stop = max(0.0, lo or 0.0), min(end, hi if hi is not None else end)
    scores = []
    while q <= stop:
        k, m = _score(pairs, fp, q)
        scores.append((k, -m, q))
        q += SCAN_STEP
    if not scores:
        return None
    best = max(scores)
    top = [q for k, m, q in scores if k == best[0] and abs(q - best[2]) <= 30]     # the plateau of equally good places
    pos = (min(top) + max(top)) / 2
    rest = max((k for k, m, q in scores if abs(q - pos) > 60), default=0)
    if best[0] < MIN_STRONG or best[0] < RATIO * rest:
        return None
    return {"pos": round(pos, 1), "strong": best[0], "margin": best[0] - rest}


def pack(sig, step):
    """A scene's fingerprint run as one compact string for the scene book: "<first offset>/<step>/<hex hashes, '-' x16 for a blank>"."""
    if not sig:
        return None
    t0 = sig["t"][0]
    slots = int(round((sig["t"][-1] - t0) / step)) + 1
    cells = ["-" * 16] * slots
    for o, h in zip(sig["t"], sig["h"]):
        cells[int(round((o - t0) / step))] = h
    return f"{t0:g}/{step:g}/" + "".join(cells)


def unpack(s):
    """The inverse of pack(): {"t": [...], "h": [...]}, or None."""
    try:
        t0, step, cells = s.split("/", 2)
        t0, step = float(t0), float(step)
    except (AttributeError, ValueError):
        return None
    t, h = [], []
    for i in range(0, len(cells) - 15, 16):
        c = cells[i:i + 16]
        if c != "-" * 16:
            t.append(round(t0 + (i // 16) * step, 1))
            h.append(c)
    return {"t": t, "h": h} if len(h) >= MIN_PAIRS else None


def map_time(fp_from, at, fp_to, dur_to=None):
    """The time in another version that shows what `at` shows in this one, or None when it can't be told."""
    a = align(signature(fp_from, at), fp_to, dur_to)
    return a["pos"] if a else None
