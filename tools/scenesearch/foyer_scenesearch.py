#!/usr/bin/env python3
"""Foyer's scene search helper: turns seekthumbs thumbnails and typed descriptions into vectors with an image-and-text
model, and searches them. Runs in its own virtual environment (tools/scenesearch/install.sh), started by Foyer when needed,
and leaves after IDLE_S seconds without a request so the model's memory isn't held.

Models (argv[3]): "siglip2" = google/siglip2-base-patch16-224 (Apache-2.0, the default), "clip" = openai/clip-vit-base-patch32
(MIT, about a quarter of the compute, English only). Both run on the CPU.

One JSON object per line on stdin and stdout:

  {"op": "hello"}                       -> {"ok", "model", "dim"}
  {"op": "embed", "pack", "offsets", "lengths", "crop": [top, bottom], "out", "full"}
                                        -> {"ok", "n", "missing", "dim", "secs"}   writes out (float16) and full (float32, optional)
  {"op": "search", "text", "files": [[key, path, upto, back]], "per_film", "n"}
                                        -> {"ok", "hits": [[key, index, score, first]], "best", "weak", "secs"}
  {"op": "like", "path", "index", "files", "per_film", "n"}   the same, for the thumbnail at `index` of the file at `path`
  {"op": "credits", "path"}             -> {"ok", "start", "opening", "n"}   where the end credits begin (a thumbnail's index,
                                           or null when none were seen) and how many thumbnails of titles the film opens with
  {"op": "arcs", "path"}                -> {"ok", "feeling": [...], "pace": [...], "n"}   per thumbnail: how the picture feels
                                           (its likeness to the FEEL_UP descriptions minus that to FEEL_DOWN) and how much
                                           it differs from the one before (1 - cosine, the film's average taken off both);
                                           null for a thumbnail that couldn't be read, and for the first one's pace
  {"op": "bench", "pack", "offsets", "lengths", "n"} -> {"ok", "model", "n", "secs", "per_s", "rss_mb"}
  {"op": "mood", "text", "files", "share", "least", "why"}
                                        -> {"ok", "films": [[key, value, [index, ...]]], "secs"}   every film's likeness to
                                           the description: the mean cosine of its best `share` of thumbnails (at least
                                           `least` of them), so one matching scene doesn't decide it; and its `why` best
                                           thumbnails, a few minutes apart
  {"op": "taste", "files", "extra": {key: [float, ...]}, "extra_w", "vocab": [[label, description]], "seed"}
                                        -> {"ok", "films": [[key, x, y, group]], "groups": [{"x", "y", "words"}], "near":
                                           {key: [[key, cosine], ...]}, "secs"}   a map of the library: one vector per film
                                           (the mean of its thumbnails, the library's mean taken off, joined with `extra`,
                                           its story shape, at `extra_w` of the weight), laid out in two dimensions by
                                           t-SNE (numpy's own, below), grouped on the map by k-means, each group named by the
                                           `vocab` words whose text vectors lean most towards its centre; near: each
                                           film's eight nearest
  {"op": "shelves", "places": [[name, [description, ...]]], "files", "at", "min"}
                                        -> {"ok", "shelves": [{"name", "films": [[key, count, index, score, first]]}], "secs"}
                                           per place, the films with at least `min` thumbnails scoring `at` or more (a
                                           thumbnail's score is its best over the place's descriptions): how many, the best
                                           one's index and score, and where its scene began; most first

Credits are found by the picture: a thumbnail is credits when the model gives CREDITS_AT or more to one of the CREDITS
descriptions (white text on a plain dark ground). The end credits are the run of such thumbnails that reaches the film's
end, allowing GAP others in a row inside it (a scene between the cards); the opening is the unbroken run at the start.
files may carry a fifth part, `first`: thumbnails before it are left out of a search (the opening titles).

crop: the share of the picture's height to cut off at the top and the bottom (the letterbox), from 0 to 0.5 each. A
thumbnail that couldn't be read (length 0) gets a vector of zeros, never matched. upto: thumbnails from this index on are
left out of a search (the end credits). back: how many thumbnails before a hit to look for where its scene began; first
is the earliest of them that still shows the hit's scene (the hit itself when the one before it is something else). Two
neighbouring thumbnails show one scene when their vectors, with the film's average vector taken off both, have a cosine
of SAME or more. A score is the model's own: for SigLIP 2 the chance it gives that the text
describes the picture (0 to 1), for CLIP the cosine between the two (about 0.15 to 0.35 for real matches). "weak" says the
best hit is under WEAK for that model. SigLIP 2's was set from 44 searches of 101 real films (30 Dec 2026): descriptions
of nothing (a made-up word, a wedding cake in a library without one) had a best score of 0.002 to 0.004, the weakest
search that still found its scene (fireworks) 0.022. It catches only plain misses: a description of two things scores
well on a thumbnail that has one of them. CLIP's is still a guess."""
import io
import json
import os
import select
import sys
import time

OUT = os.fdopen(os.dup(1), "w", buffering=1)
os.dup2(2, 1)                       # the libraries' own messages go to stderr; stdout carries answers only

import numpy as np  # noqa: E402

DIR = sys.argv[1]
IDLE_S = float(sys.argv[2]) if len(sys.argv) > 2 else 300.0
NAME = sys.argv[3] if len(sys.argv) > 3 else "siglip2"
MODELS = {"siglip2": "google/siglip2-base-patch16-224", "clip": "openai/clip-vit-base-patch32"}
WEAK = {"siglip2": 0.01, "clip": 0.22}
BATCH = 32
CREDITS = ["end credits: rows of small white text scrolling on a black background", "the closing credits of a film",
           "a list of names in small text on a plain dark background"]
CREDITS_AT = {"siglip2": 0.1, "clip": 0.26}        # siglip2's was checked by eye on nine of the author's films; clip's is a guess
OPENING_AT = {"siglip2": 0.3, "clip": 0.28}
GAP = 2
FEEL_UP = ["a joyful, happy scene", "a warm, bright, cheerful scene", "people smiling and celebrating"]
FEEL_DOWN = ["a grim, sad scene", "a frightening, threatening scene", "a dark scene of violence and fear"]
OPENING_MAX = 30
SAME = 0.3                          # see above. On 25 of the author's films (20 s apart): 5.7% of thumbnails over 10 minutes
                                    # apart reach it, and 39% of neighbours do
SUPPRESS = 3                        # a film's hits closer than this many thumbnails to a better one are the same moment
_m = None
_cache = {}


class Model:
    def __init__(self, name):
        import torch
        from transformers import AutoModel, AutoProcessor
        torch.set_num_threads(int(os.environ.get("FOYER_THREADS", "4")))
        self.torch, self.name = torch, name
        repo = MODELS[name]
        cache = os.path.join(DIR, "models")
        # The model kept on the disk first: asked for by name, transformers checks the Hub for a newer copy each time the
        # helper starts, which on a slow or broken line took over two minutes (31 Dec 2026) before giving up and using the
        # one on the disk. Only a model not fetched yet is fetched.
        try:
            self.proc = AutoProcessor.from_pretrained(repo, cache_dir=cache, local_files_only=True)
            self.model = AutoModel.from_pretrained(repo, cache_dir=cache, local_files_only=True).eval()
        except OSError:
            self.proc = AutoProcessor.from_pretrained(repo, cache_dir=cache)
            self.model = AutoModel.from_pretrained(repo, cache_dir=cache).eval()
        self.scale = float(self.model.logit_scale.exp()) if hasattr(self.model, "logit_scale") else 1.0
        self.bias = float(self.model.logit_bias) if getattr(self.model, "logit_bias", None) is not None else 0.0

    def images(self, pics):
        with self.torch.no_grad():
            x = self.proc(images=pics, return_tensors="pt")
            v = self.model.get_image_features(**x)
            v = getattr(v, "pooler_output", v).float().numpy()     # some transformers versions wrap the vectors
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    def text(self, s):
        kw = {"padding": "max_length", "max_length": 64} if self.name == "siglip2" else {"padding": True}
        with self.torch.no_grad():
            x = self.proc(text=[s.lower() if self.name == "siglip2" else s], return_tensors="pt", truncation=True, **kw)
            v = self.model.get_text_features(**x)
            v = getattr(v, "pooler_output", v).float().numpy()[0]
        return v / max(float(np.linalg.norm(v)), 1e-9)

    def score(self, cos):
        """The model's own score for cosines: SigLIP's sigmoid of its scaled logit, CLIP's cosine as it is."""
        if self.name == "siglip2":
            return 1.0 / (1.0 + np.exp(-(cos * self.scale + self.bias)))
        return cos


class FakeModel:
    """FOYER_SCENESEARCH_FAKE=1, for tests where the real model can't be fetched: a picture's vector is its mean colour,
    a text's is the colour words in it. Same files and answers as the real one, no torch, no download."""
    WORDS = {"red": 0, "green": 1, "blue": 2}

    def __init__(self, name):
        self.name, self.scale, self.bias = name, 10.0, -5.0
        self.credits_at = self.opening_at = 0.99        # a grey or black picture is "credits" to it, a coloured one isn't
        self.feel_up, self.feel_down = ["something red"], ["something blue"]

    def images(self, pics):
        v = np.array([np.asarray(p.resize((8, 8)), dtype=np.float32).reshape(-1, 3).mean(0) + 1.0 for p in pics])
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    def text(self, s):
        v = np.full(3, 0.05, dtype=np.float32)
        words = s.lower().replace(",", " ").replace(":", " ").split()
        for w, i in self.WORDS.items():
            if w in words:                              # whole words: "credits" has no red in it
                v[i] += 1.0
        return v / float(np.linalg.norm(v))

    score = Model.score


def model():
    global _m
    if _m is None:
        _m = (FakeModel if os.environ.get("FOYER_SCENESEARCH_FAKE") == "1" else Model)(NAME)
    return _m


def pictures(pack, offsets, lengths, crop):
    from PIL import Image
    top, bottom = (max(0.0, min(0.45, float(c or 0))) for c in (crop or [0, 0]))
    out = []
    with open(pack, "rb") as f:
        for off, n in zip(offsets, lengths):
            if int(n) <= 0:
                out.append(None)
                continue
            f.seek(int(off))
            try:
                im = Image.open(io.BytesIO(f.read(int(n)))).convert("RGB")
            except Exception:
                out.append(None)
                continue
            w, h = im.size
            a, b = int(h * top), h - int(h * bottom)
            out.append(im.crop((0, a, w, b)) if b - a > h // 4 else im)
    return out


def embed(req):
    t0 = time.time()
    pics = pictures(req["pack"], req["offsets"], req["lengths"], req.get("crop"))
    m = model()
    vecs, dim = [None] * len(pics), None
    good = [i for i, p in enumerate(pics) if p is not None]
    for a in range(0, len(good), BATCH):
        idx = good[a:a + BATCH]
        v = m.images([pics[i] for i in idx])
        dim = v.shape[1]
        for i, row in zip(idx, v):
            vecs[i] = row
    dim = dim or 1
    arr = np.zeros((len(pics), dim), dtype=np.float32)
    for i, v in enumerate(vecs):
        if v is not None:
            arr[i] = v
    for path, kind in ((req["out"], np.float16), (req.get("full"), np.float32)):
        if path:
            tmp = path + ".part.npy"
            np.save(tmp, arr.astype(kind))
            os.replace(tmp, path)
    return {"ok": True, "n": len(pics), "missing": len(pics) - len(good), "dim": int(dim), "secs": round(time.time() - t0, 2)}


def half(req):
    """Remake the half-precision file a search reads from the full-precision copy (after a restore)."""
    a = np.load(req["full"]).astype(np.float16)
    tmp = req["out"] + ".part.npy"
    np.save(tmp, a)
    os.replace(tmp, req["out"])
    return {"ok": True, "n": int(a.shape[0])}


def load(path):
    mt = os.path.getmtime(path)
    hit = _cache.get(path)
    if hit and hit[0] == mt:
        return hit[1]
    a = np.load(path).astype(np.float32)
    _cache[path] = (mt, a)
    return a


def scene_start(a, i, back):
    """The earliest thumbnail, at most `back` before i, from which every neighbouring pair up to i shows one scene."""
    if back <= 0 or i <= 0:
        return i
    lo = max(0, i - back)
    seg = a[lo:i + 1] - centre(a)
    seg = seg / np.maximum(np.linalg.norm(seg, axis=1, keepdims=True), 1e-9)
    same = (seg[:-1] * seg[1:]).sum(1) >= SAME          # same[j]: thumbnails lo+j and lo+j+1
    first = i
    while first > lo and same[first - lo - 1]:
        first -= 1
    return first


_centres = {}


def centre(a):
    """A film's average vector (of the thumbnails that could be read), worked out once per loaded file."""
    hit = _centres.get(id(a))
    if hit is None or hit[0] is not a:
        good = a[np.linalg.norm(a, axis=1) >= 0.5]
        hit = _centres[id(a)] = (a, good.mean(0) if len(good) else np.zeros(a.shape[1], dtype=np.float32))
        if len(_centres) > 400:
            _centres.clear()
            _centres[id(a)] = hit
    return hit[1]


def credits(req):
    a = load(req["path"])
    m = model()
    n = len(a)
    seen = np.linalg.norm(a, axis=1) >= 0.5             # a thumbnail that couldn't be read says nothing either way
    best = np.max([m.score(a @ m.text(t)) for t in CREDITS], axis=0)
    start, miss, i = None, 0, n - 1
    while i >= 0:
        if seen[i]:
            if best[i] >= getattr(m, "credits_at", CREDITS_AT[m.name]):
                start, miss = i, 0
            else:
                miss += 1
                if miss > GAP:
                    break
        i -= 1
    opening = 0
    while opening < min(n, OPENING_MAX) and (not seen[opening] or best[opening] >= getattr(m, "opening_at", OPENING_AT[m.name])):
        opening += 1
    if opening and not seen[:opening].any():
        opening = 0
    return {"ok": True, "start": start, "opening": opening if start is None or opening < start else 0, "n": n}


def arcs(req):
    a = load(req["path"])
    m = model()
    seen = np.linalg.norm(a, axis=1) >= 0.5
    up = np.mean([a @ m.text(t) for t in getattr(m, "feel_up", FEEL_UP)], axis=0)
    down = np.mean([a @ m.text(t) for t in getattr(m, "feel_down", FEEL_DOWN)], axis=0)
    c = a - centre(a)
    c = c / np.maximum(np.linalg.norm(c, axis=1, keepdims=True), 1e-9)
    step = 1.0 - (c[:-1] * c[1:]).sum(1)
    feeling = [round(float(v), 4) if ok else None for v, ok in zip(up - down, seen)]
    pace = [None] + [round(float(v), 4) if seen[i] and seen[i + 1] else None for i, v in enumerate(step)]
    return {"ok": True, "feeling": feeling, "pace": pace, "n": int(len(a))}


def ranked(q, files, per_film, n, skip=None):
    """[[key, index, cosine, first]] best first: each film's best few, none within SUPPRESS of a better one of the same
    film. first: where the hit's scene began (see the top of this file)."""
    hits = []
    for key, path, upto, *more in files:
        back = int(more[0]) if more and more[0] else 0
        first = int(more[1]) if len(more) > 1 and more[1] else 0
        try:
            a = load(path)
        except (OSError, ValueError):
            continue
        if a.shape[1] != q.shape[0]:
            continue
        c = a[: int(upto) if upto is not None else len(a)] @ q
        c[np.linalg.norm(a[: len(c)], axis=1) < 0.5] = -9.0          # a thumbnail that couldn't be read
        c[:first] = -9.0                                             # the opening titles
        if skip and skip[0] == key:
            lo, hi = max(0, skip[1] - SUPPRESS), skip[1] + SUPPRESS + 1
            c[lo:hi] = -9.0
        taken = []
        for i in np.argsort(-c):
            if c[i] <= -9.0 or len(taken) >= per_film:
                break
            if all(abs(int(i) - t) > SUPPRESS for t in taken):
                taken.append(int(i))
                hits.append([key, int(i), float(c[i]), scene_start(a, int(i), back)])
    hits.sort(key=lambda h: -h[2])
    return hits[:n]


def finish(hits, t0):
    m = model()
    for h in hits:
        h[2] = round(float(m.score(np.float64(h[2]))), 4)
    best = hits[0][2] if hits else None
    return {"ok": True, "hits": hits, "best": best, "weak": best is None or best < WEAK[m.name], "secs": round(time.time() - t0, 3)}


def search(req):
    t0 = time.time()
    q = model().text(str(req["text"])[:300])
    return finish(ranked(q, req["files"], int(req.get("per_film") or 2), int(req.get("n") or 60)), t0)


def like(req):
    t0 = time.time()
    a = load(req["path"])
    q = a[int(req["index"])]
    key = next((f[0] for f in req["files"] if f[1] == req["path"]), None)
    hits = ranked(q, req["files"], int(req.get("per_film") or 2), int(req.get("n") or 60), skip=(key, int(req["index"])))
    for h in hits:
        h[2] = round(h[2], 4)                       # a picture against pictures: the cosine is the score
    return {"ok": True, "hits": hits, "best": hits[0][2] if hits else None, "weak": False, "secs": round(time.time() - t0, 3)}


APART = 9                           # a mood's thumbnails that show why are at least this many apart (three minutes at 20 s)


def mood(req):
    t0 = time.time()
    q = model().text(str(req["text"])[:300])
    share, least, why = float(req.get("share") or 0.05), int(req.get("least") or 3), int(req.get("why") or 3)
    out = []
    for key, path, upto, *more in req["files"]:
        first = int(more[1]) if len(more) > 1 and more[1] else 0
        try:
            a = load(path)
        except (OSError, ValueError):
            continue
        if a.shape[1] != q.shape[0]:
            continue
        c = a[: int(upto) if upto is not None else len(a)] @ q
        c[np.linalg.norm(a[: len(c)], axis=1) < 0.5] = -9.0
        c[:first] = -9.0
        good = c[c > -9.0]
        if len(good) < least:
            continue
        k = max(least, int(round(len(good) * share)))
        value = float(np.mean(np.sort(good)[::-1][:k]))
        picks = []
        for i in np.argsort(-c):
            if c[i] <= -9.0 or len(picks) >= why:
                break
            if all(abs(int(i) - p) >= APART for p in picks):
                picks.append(int(i))
        out.append([key, round(value, 4), picks])
    out.sort(key=lambda f: -f[1])
    return {"ok": True, "films": out, "secs": round(time.time() - t0, 3)}


def tsne(X, perplexity=15.0, iters=750, seed=1):
    """t-SNE (van der Maaten and Hinton, 2008) in two dimensions, exact, for a few hundred points: numpy only, so the
    helper needs nothing more than it has. Deterministic for a seed."""
    n = len(X)
    rng = np.random.default_rng(seed)
    sq = (X * X).sum(1)
    D = np.maximum(sq[:, None] + sq[None, :] - 2 * X @ X.T, 0.0)
    P = np.zeros((n, n))
    want = np.log(perplexity)
    for i in range(n):
        d = np.delete(D[i], i)
        beta, lo, hi = 1.0, None, None
        for _ in range(64):
            p = np.exp(-(d - d.min()) * beta)
            s = p.sum()
            h = np.log(s) + beta * (d - d.min()) @ p / s
            if abs(h - want) < 1e-5:
                break
            if h > want:
                lo = beta
                beta = beta * 2 if hi is None else (beta + hi) / 2
            else:
                hi = beta
                beta = beta / 2 if lo is None else (beta + lo) / 2
        P[i, np.arange(n) != i] = p / s
    P = np.maximum((P + P.T) / (2 * n), 1e-12)
    Y = rng.normal(0, 1e-4, (n, 2))
    step, gains = np.zeros_like(Y), np.ones_like(Y)
    for it in range(iters):
        s2 = (Y * Y).sum(1)
        num = 1.0 / (1.0 + s2[:, None] + s2[None, :] - 2 * Y @ Y.T)
        np.fill_diagonal(num, 0.0)
        Q = np.maximum(num / num.sum(), 1e-12)
        W = ((P * (4.0 if it < 100 else 1.0)) - Q) * num          # early exaggeration for the first 100 steps
        grad = 4 * (W.sum(1)[:, None] * Y - W @ Y)
        same = (grad > 0) == (step > 0)
        gains = np.maximum(np.where(same, gains * 0.8, gains + 0.2), 0.01)
        step = (0.5 if it < 250 else 0.8) * step - 200.0 * gains * grad
        Y = Y + step
        Y = Y - Y.mean(0)
    return Y


def kmeans(X, k, seed=1, iters=60):
    """Lloyd's k-means with k-means++ seeding; deterministic for a seed. The group of each row."""
    rng = np.random.default_rng(seed)
    C = [X[rng.integers(len(X))]]
    for _ in range(1, k):
        d = np.min([((X - c) ** 2).sum(1) for c in C], axis=0)
        C.append(X[rng.choice(len(X), p=d / d.sum())] if d.sum() > 0 else X[rng.integers(len(X))])
    C = np.array(C)
    g = np.zeros(len(X), dtype=int)
    for _ in range(iters):
        g2 = np.argmin(((X[:, None, :] - C[None, :, :]) ** 2).sum(2), axis=1)
        if (g2 == g).all() and _:
            break
        g = g2
        for j in range(k):
            if (g == j).any():
                C[j] = X[g == j].mean(0)
    return g


def taste(req):
    t0 = time.time()
    keys, means = [], []
    for key, path, upto, *more in req["files"]:
        first = int(more[1]) if len(more) > 1 and more[1] else 0
        try:
            a = load(path)
        except (OSError, ValueError):
            continue
        a = a[first: int(upto) if upto is not None else len(a)]
        a = a[np.linalg.norm(a, axis=1) >= 0.5]
        if len(a):
            m = a.mean(0)
            keys.append(key)
            means.append(m / max(float(np.linalg.norm(m)), 1e-9))
    n = len(keys)
    if n < 3:
        return {"ok": True, "films": [[k, 0.5, 0.5, 0] for k in keys], "groups": [], "near": {}, "secs": round(time.time() - t0, 3)}
    M = np.array(means)
    lib = M.mean(0)
    pic = M - lib                                                     # what every film shares doesn't decide the map
    pic /= np.maximum(np.linalg.norm(pic, axis=1, keepdims=True), 1e-9)
    extra, w = req.get("extra") or {}, float(req.get("extra_w") or 0.5)
    width = max((len(v) for v in extra.values()), default=0)
    if width:
        E = np.zeros((n, width))
        for i, k in enumerate(keys):
            v = np.asarray(extra.get(k) or [], dtype=float)[:width]
            if len(v) and np.linalg.norm(v) > 0:
                E[i, :len(v)] = v / np.linalg.norm(v)
        X = np.hstack([pic, w * E])
    else:
        X = pic
    X = X / np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-9)
    seed = int(req.get("seed") or 1)
    Y = tsne(X, perplexity=min(15.0, (n - 1) / 3.0), seed=seed)
    Y = (Y - Y.min(0)) / np.maximum(Y.max(0) - Y.min(0), 1e-9)
    k = max(2, min(8, int(round(np.sqrt(n / 2)))))
    g = kmeans(Y, k, seed=seed)                 # the groups as the map shows them: grouped in the full vectors, they overlapped there
    vocab = [(str(lbl), model().text(str(d))) for lbl, d in req.get("vocab") or []]
    base = {lbl: float(lib @ v) for lbl, v in vocab}
    groups, used = [], set()
    for j in range(k):
        members = np.where(g == j)[0]
        if not len(members):
            groups.append({"x": None, "y": None, "words": [], "n": 0})
            continue
        c = M[members].mean(0)
        lean = sorted(((float(c @ v) - base[lbl], lbl) for lbl, v in vocab), reverse=True)
        words = [lbl for d, lbl in lean if d > 0 and lbl not in used][:2]
        used.update(words)
        groups.append({"x": round(float(Y[members, 0].mean()), 4), "y": round(float(Y[members, 1].mean()), 4), "words": words, "n": int(len(members))})
    S = X @ X.T
    np.fill_diagonal(S, -9.0)
    near = {keys[i]: [[keys[j], round(float(S[i, j]), 4)] for j in np.argsort(-S[i])[:8]] for i in range(n)}
    films = [[keys[i], round(float(Y[i, 0]), 4), round(float(Y[i, 1]), 4), int(g[i])] for i in range(n)]
    return {"ok": True, "films": films, "groups": groups, "near": near, "secs": round(time.time() - t0, 3)}


def shelves(req):
    t0 = time.time()
    m = model()
    at, least = float(req.get("at") or 0.05), int(req.get("min") or 3)
    places = [(str(name), [m.text(str(d)[:300]) for d in descs][:8]) for name, descs in req["places"]]
    out = [{"name": name, "films": []} for name, _ in places]
    for key, path, upto, *more in req["files"]:
        back = int(more[0]) if more and more[0] else 0
        first = int(more[1]) if len(more) > 1 and more[1] else 0
        try:
            a = load(path)
        except (OSError, ValueError):
            continue
        a = a[: int(upto) if upto is not None else len(a)]
        bad = np.linalg.norm(a, axis=1) < 0.5
        bad[:first] = True                                           # the opening titles
        for k, (_, qs) in enumerate(places):
            if not qs or a.shape[1] != qs[0].shape[0]:
                continue
            sc = np.max([m.score(a @ q) for q in qs], axis=0)
            sc[bad] = 0.0
            n = int((sc >= at).sum())
            if n >= least:
                i = int(np.argmax(sc))
                out[k]["films"].append([key, n, i, round(float(sc[i]), 4), scene_start(load(path), i, back)])
    for sh in out:
        sh["films"].sort(key=lambda f: (-f[1], -f[3]))
    return {"ok": True, "shelves": out, "secs": round(time.time() - t0, 3)}


def bench(req):
    t0 = time.time()
    m = model()
    loaded = time.time() - t0
    n = int(req.get("n") or 200)
    pics = [p for p in pictures(req["pack"], req["offsets"][:n], req["lengths"][:n], req.get("crop")) if p is not None]
    t1 = time.time()
    for a in range(0, len(pics), BATCH):
        m.images(pics[a:a + BATCH])
    secs = time.time() - t1
    t2 = time.time()
    m.text("a rocket launch at night")
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except Exception:
        rss = None
    return {"ok": True, "model": m.name, "n": len(pics), "load_s": round(loaded, 1), "secs": round(secs, 2),
            "per_s": round(len(pics) / secs, 1) if secs else None, "text_ms": round((time.time() - t2) * 1000), "rss_mb": round(rss) if rss else None}


def main():
    ops = {"hello": lambda r: {"ok": True, "model": model().name, "dim": int(model().text("hello").shape[0])},
           "embed": embed, "half": half, "credits": credits, "arcs": arcs, "search": search, "like": like, "bench": bench, "shelves": shelves, "mood": mood, "taste": taste}
    while True:
        ready, _, _ = select.select([sys.stdin], [], [], IDLE_S)
        if not ready:
            return
        line = sys.stdin.readline()
        if not line:
            return
        try:
            req = json.loads(line)
            out = ops[req["op"]](req)
        except Exception as e:      # one bad request is answered, not fatal
            out = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
        OUT.write(json.dumps(out) + "\n")


if __name__ == "__main__":
    main()
