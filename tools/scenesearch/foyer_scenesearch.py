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
  {"op": "search", "text", "files": [[key, path, upto]], "per_film", "n"}
                                        -> {"ok", "hits": [[key, index, score]], "best", "weak", "secs"}
  {"op": "like", "path", "index", "files", "per_film", "n"}   the same, for the thumbnail at `index` of the file at `path`
  {"op": "bench", "pack", "offsets", "lengths", "n"} -> {"ok", "model", "n", "secs", "per_s", "rss_mb"}

crop: the share of the picture's height to cut off at the top and the bottom (the letterbox), from 0 to 0.5 each. A
thumbnail that couldn't be read (length 0) gets a vector of zeros, never matched. upto: thumbnails from this index on are
left out of a search (the end credits). A score is the model's own: for SigLIP 2 the chance it gives that the text
describes the picture (0 to 1), for CLIP the cosine between the two (about 0.15 to 0.35 for real matches). "weak" says the
best hit is under WEAK for that model: values to be checked against real searches."""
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
WEAK = {"siglip2": 0.02, "clip": 0.22}
BATCH = 32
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

    def images(self, pics):
        v = np.array([np.asarray(p.resize((8, 8)), dtype=np.float32).reshape(-1, 3).mean(0) + 1.0 for p in pics])
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    def text(self, s):
        v = np.full(3, 0.05, dtype=np.float32)
        for w, i in self.WORDS.items():
            if w in s.lower():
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


def ranked(q, files, per_film, n, skip=None):
    """[[key, index, cosine]] best first: each film's best few, none within SUPPRESS of a better one of the same film."""
    hits = []
    for key, path, upto in files:
        try:
            a = load(path)
        except (OSError, ValueError):
            continue
        if a.shape[1] != q.shape[0]:
            continue
        c = a[: int(upto) if upto is not None else len(a)] @ q
        c[np.linalg.norm(a[: len(c)], axis=1) < 0.5] = -9.0          # a thumbnail that couldn't be read
        if skip and skip[0] == key:
            lo, hi = max(0, skip[1] - SUPPRESS), skip[1] + SUPPRESS + 1
            c[lo:hi] = -9.0
        taken = []
        for i in np.argsort(-c):
            if c[i] <= -9.0 or len(taken) >= per_film:
                break
            if all(abs(int(i) - t) > SUPPRESS for t in taken):
                taken.append(int(i))
                hits.append([key, int(i), float(c[i])])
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
    key = next((k for k, p, _ in req["files"] if p == req["path"]), None)
    hits = ranked(q, req["files"], int(req.get("per_film") or 2), int(req.get("n") or 60), skip=(key, int(req["index"])))
    for h in hits:
        h[2] = round(h[2], 4)                       # a picture against pictures: the cosine is the score
    return {"ok": True, "hits": hits, "best": hits[0][2] if hits else None, "weak": False, "secs": round(time.time() - t0, 3)}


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
           "embed": embed, "half": half, "search": search, "like": like, "bench": bench}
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
