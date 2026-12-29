"""A stand-in for tools/faces/foyer_faces.py: the same protocol, no models. A frame's faces come from FAKE_FACES (a JSON
file); FAKE_FACES_DIE makes it leave without answering; every request is logged to FAKE_FACES_LOG."""
import json
import os
import select
import sys

idle = float(sys.argv[2])
while True:
    ready, _, _ = select.select([sys.stdin], [], [], idle)
    if not ready:
        sys.exit(0)
    line = sys.stdin.readline()
    if not line:
        sys.exit(0)
    req = json.loads(line)
    with open(os.environ["FAKE_FACES_LOG"], "a") as f:
        f.write(json.dumps(req) + "\n")
    if os.path.exists(os.environ.get("FAKE_FACES_DIE", "/nonexistent")):
        sys.exit(1)
    if req["op"] == "person":
        out = {"ok": True, "faces": len(req["photos"])}
    elif req["op"] == "frame":
        with open(os.environ["FAKE_FACES"]) as f:
            out = {"ok": True, "w": 1920, "h": 1080, "secs": 0.1, "faces": json.load(f)}
    elif req["op"] == "frames":                     # FAKE_FRAMES: {image file's name: [faces]}; an image not listed has none
        with open(os.environ["FAKE_FRAMES"]) as f:
            by = json.load(f)
        out = {"ok": True, "secs": 0.1, "frames": [{"faces": by.get(os.path.basename(p), [])} for p in req["images"]]}
    else:
        out = {"ok": True, "model": "fake"}
    print(json.dumps(out), flush=True)
