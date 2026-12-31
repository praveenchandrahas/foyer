"""A stand-in for tools/scenesearch/foyer_scenesearch.py with no model and no numpy: the same protocol. embed writes a small
file where the vectors would go; search and like answer with FAKE_HITS (a JSON file of [[key, index, score]]); every
request is logged to FAKE_SS_LOG."""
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
    with open(os.environ["FAKE_SS_LOG"], "a") as f:
        f.write(json.dumps(dict(req, model=sys.argv[3])) + "\n")
    if req["op"] == "embed":
        for p in (req["out"], req.get("full")):
            if p:
                with open(p, "w") as f:
                    f.write("vectors")
        n = len(req["offsets"])
        out = {"ok": True, "n": n, "missing": sum(1 for x in req["lengths"] if not x), "dim": 768, "secs": 0.1}
    elif req["op"] in ("search", "like"):
        with open(os.environ["FAKE_HITS"]) as f:
            hits = json.load(f)
        out = {"ok": True, "hits": hits, "best": hits[0][2] if hits else None, "weak": not hits or hits[0][2] < 0.02, "secs": 0.05}
    elif req["op"] == "half":
        with open(req["full"]) as f, open(req["out"], "w") as g:
            g.write(f.read())
        out = {"ok": True, "n": 1}
    elif req["op"] == "credits":
        out = json.loads(os.environ.get("FAKE_CREDITS") or '{"ok": true, "start": null, "opening": 0}')
    elif req["op"] == "arcs":
        out = json.loads(os.environ.get("FAKE_ARCS") or '{"ok": true, "feeling": [0.1, -0.1], "pace": [null, 0.5], "n": 2}')
    elif req["op"] == "taste":
        keys = [f[0] for f in req["files"]]
        out = {"ok": True, "films": [[k, i / max(1, len(keys) - 1), 0.5, i % 2] for i, k in enumerate(keys)],
               "groups": [{"x": 0.2, "y": 0.5, "words": [req["vocab"][0][0]], "n": 1}, {"x": 0.8, "y": 0.5, "words": [], "n": 1}],
               "near": {k: [[o, 0.9 - 0.1 * j] for j, o in enumerate(x for x in keys if x != k)] for k in keys}, "secs": 0.3}
    elif req["op"] == "mood":
        with open(os.environ["FAKE_MOOD"]) as f:
            films = json.load(f)                        # [[key, value, [index, ...]]]
        out = {"ok": True, "films": films, "secs": 0.1}
    elif req["op"] == "shelves":
        try:
            with open(os.environ["FAKE_SHELVES"]) as f:
                found = json.load(f)                    # {place name: [[key, count, index, score, first]]}
        except (KeyError, OSError):
            found = {}
        out = {"ok": True, "shelves": [{"name": n, "films": found.get(n, [])} for n, _ in req["places"]], "secs": 0.2}
    elif req["op"] == "bench":
        out = {"ok": True, "model": sys.argv[3], "n": 200, "load_s": 1.0, "secs": 8.0, "per_s": 25.0, "text_ms": 40, "rss_mb": 900}
    else:
        out = {"ok": True, "model": sys.argv[3], "dim": 768}
    print(json.dumps(out), flush=True)
