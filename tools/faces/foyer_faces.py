#!/usr/bin/env python3
"""Foyer's face helper. RESEARCH USE ONLY: it uses InsightFace's buffalo_l models, whose licence allows non-commercial
research use only. It is not for production, and it is not part of Foyer's Apache-2.0 code's promises.

Runs in its own virtual environment (tools/faces/install.sh), started by Foyer when needed, and leaves after IDLE_S
seconds without a request, so its memory (about 700 MB with the models loaded) isn't held. It speaks one JSON object
per line on stdin and stdout:

  {"op": "hello"}                                      -> {"ok": true, "model": "buffalo_l"}
  {"op": "person", "pid": 123, "photos": [paths]}     -> {"ok": true, "faces": n}   (writes people/123.npy)
  {"op": "frame", "image": path, "people": [pids]}    -> {"ok": true, "w", "h", "secs",
                                                          "faces": [{"box", "det", "best": [[pid, score], ...]}]}
  {"op": "frames", "images": [paths], "people": [pids], "min_h": 24}
                                                      -> {"ok": true, "secs", "frames": [{"faces": [...]} or null per image]}
                                                         (small pictures, such as seek thumbnails: faces from min_h pixels)

A person's vectors are one per portrait: the largest face in each. A face in a frame is scored against each person as
the highest cosine similarity to any of their portraits. Deciding what is a name is Foyer's job, not this one's."""
import json
import os
import select
import sys
import time

OUT = os.fdopen(os.dup(1), "w", buffering=1)
os.dup2(2, 1)                       # the libraries' own messages go to stderr; stdout carries answers only

import cv2  # noqa: E402
import numpy as np  # noqa: E402

DIR = sys.argv[1]
IDLE_S = float(sys.argv[2]) if len(sys.argv) > 2 else 300.0
MIN_DET, MIN_H = 0.6, 40
_app = None


def app():
    global _app
    if _app is None:
        from insightface.app import FaceAnalysis
        _app = FaceAnalysis(name="buffalo_l", root=os.path.join(DIR, "models"), allowed_modules=["detection", "recognition"],
                            providers=["CPUExecutionProvider"])
        _app.prepare(ctx_id=-1, det_size=(640, 640))
    return _app


def person(req):
    vecs = []
    for p in req.get("photos") or []:
        img = cv2.imread(p)
        if img is None:
            continue
        fs = [f for f in app().get(img) if f.det_score > 0.5]
        if fs:
            vecs.append(max(fs, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])).normed_embedding)
    os.makedirs(os.path.join(DIR, "people"), exist_ok=True)
    out = os.path.join(DIR, "people", f"{int(req['pid'])}.npy")
    np.save(out + ".tmp.npy", np.array(vecs, dtype=np.float32).reshape(-1, 512))
    os.replace(out + ".tmp.npy", out)
    return {"ok": True, "faces": len(vecs)}


def gallery(people):
    gal = {}
    for pid in people or []:
        try:
            g = np.load(os.path.join(DIR, "people", f"{int(pid)}.npy"))
        except (OSError, ValueError):
            continue
        if len(g):
            gal[int(pid)] = g
    return gal


def faces_in(img, gal, min_h=MIN_H):
    faces = []
    for f in app().get(img):
        h = f.bbox[3] - f.bbox[1]
        if f.det_score < MIN_DET or h < min_h:
            continue
        sc = sorted(((float(np.max(g @ f.normed_embedding)), pid) for pid, g in gal.items()), reverse=True)[:3]
        faces.append({"box": [int(x) for x in f.bbox], "det": round(float(f.det_score), 2), "best": [[pid, round(s, 3)] for s, pid in sc]})
    faces.sort(key=lambda x: x["box"][0])
    return faces


def frame(req):
    img = cv2.imread(req["image"])
    if img is None:
        return {"ok": False, "error": "the frame couldn't be read"}
    gal = gallery(req.get("people"))
    t0 = time.time()
    faces = faces_in(img, gal)
    return {"ok": True, "w": img.shape[1], "h": img.shape[0], "secs": round(time.time() - t0, 2), "faces": faces}


def frames(req):
    gal = gallery(req.get("people"))
    min_h = max(12, int(req.get("min_h") or MIN_H))
    t0, out = time.time(), []
    for p in req.get("images") or []:
        img = cv2.imread(p)
        out.append(None if img is None else {"faces": faces_in(img, gal, min_h)})
    return {"ok": True, "secs": round(time.time() - t0, 2), "frames": out}


def main():
    ops = {"hello": lambda r: (app(), {"ok": True, "model": "buffalo_l"})[1], "person": person, "frame": frame, "frames": frames}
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
