#!/usr/bin/env python3
"""How accurately does Gemini place scenes? Measured against scenes you placed yourself.

Each test takes a scene you placed (source "you") in a film whose seekthumbs thumbnails are local, hides its time, and asks
Gemini to find it with Foyer's own code, in one of two ways:

  refine  the scene-book path: an estimate up to 60 s off, and Gemini picks the start from 8 frames across +-90 s
  wide    Gemini's own path: a 15-25 minute search window, with the scene somewhere inside it, searched in two passes

and records how far Gemini's pick is from your time, and whether Foyer would have kept it (Gemini "high" or "medium" sure).
Gemini is given the scene's name as its visual cue, so this measures placing a known scene, not choosing which scenes.
Your own times are themselves only as precise as the thumbnails you placed them from (often 20 s apart).

Only the local thumbnail store is read, never the films. Results are appended to <cache_dir>/eval/gemini.jsonl, so a run
that stops at the quota can be resumed; --summary prints the results so far.

    python3 tools/eval_gemini.py [--n 40] [--modes refine,wide] [--seed 1] [--wait] [--dry-run] [--summary]
"""
import argparse
import json
import os
import random
import statistics
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import autoscene, config, scan, seekpack  # noqa: E402


class Stub:
    """--dry-run: picks the middle frame, to check the plumbing without calling Gemini."""
    def locate_scene(self, title, year, name, cue, frames):
        t = frames[len(frames) // 2][0]
        return {"found": True, "pos_s": round(t, 1), "confidence": "medium", "reason": "stub"}


def summarise(rows):
    out = {}
    for mode in sorted({r["mode"] for r in rows}):
        R = [r for r in rows if r["mode"] == mode and not r.get("error")]
        kept = [r for r in R if r["pred"] is not None]
        errs = sorted(abs(r["pred"] - r["truth"]) for r in kept)
        out[mode] = {
            "tests": len(R), "kept": len(kept),
            "median_error_s": round(statistics.median(errs), 1) if errs else None,
            "within_15s": sum(e <= 15 for e in errs), "within_30s": sum(e <= 30 for e in errs),
            "within_60s": sum(e <= 60 for e in errs), "over_120s": sum(e > 120 for e in errs),
            "titles": len({r["tid"] for r in R}),
        }
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=40, help="scenes to test (default 40)")
    ap.add_argument("--modes", default="refine,wide")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--wait", action="store_true", help="on Gemini's quota limit, wait (up to 36 h) and carry on")
    ap.add_argument("--dry-run", action="store_true", help="don't call Gemini; check the plumbing")
    ap.add_argument("--summary", action="store_true", help="print the results so far and stop")
    a = ap.parse_args()
    cfg = config.load()
    out_dir = os.path.join(cfg["cache_dir"], "eval")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "gemini-dryrun.jsonl" if a.dry_run else "gemini.jsonl")
    done = []
    if os.path.exists(out_path):
        with open(out_path) as f:
            done = [json.loads(line) for line in f if line.strip()]
    if a.summary:
        print(json.dumps(summarise(done), indent=1))
        return
    if not a.dry_run and not cfg.get("gemini_key"):
        sys.exit("No gemini_key in foyer.ini")
    client = Stub() if a.dry_run else autoscene.GeminiClient(cfg["gemini_key"], cfg.get("gemini_model") or "gemini-flash-lite-latest")
    store = os.path.expanduser(cfg.get("seekthumbs_store") or "")
    lib = os.path.expanduser(cfg.get("seekthumbs_library") or cfg["library"] or "")
    base = f"http://127.0.0.1:{cfg['port']}"
    get = lambda p: json.load(urllib.request.urlopen(base + p, timeout=60))  # noqa: E731
    paths = {r["id"]: r["path"] for it in scan.build(cfg)["items"] for r in it.get("releases") or []}
    libj = get("/api/library")
    items = {i["id"]: i for i in libj["items"]}
    cands = []
    for s in libj["scenes"]:
        it = items.get(s["tid"])
        if s.get("source", "you") != "you" or not it or it["k"] != "film" or s.get("season") is not None:
            continue
        p = paths.get(s["release"])
        if p and seekpack.resolve(store, lib, p)[0]:
            cands.append((s, it, p))
    rnd = random.Random(a.seed)
    rnd.shuffle(cands)
    picked, per = [], {}
    for s, it, p in cands:                                    # at most two scenes per film, for spread
        if per.get(it["id"], 0) < 2:
            picked.append((s, it, p))
            per[it["id"]] = per.get(it["id"], 0) + 1
        if len(picked) >= a.n:
            break
    modes = [m for m in a.modes.split(",") if m in ("refine", "wide")]
    have = {(r["sid"], r["mode"]) for r in done}
    print(f"{len(cands)} scenes you placed have local thumbnails; testing {len(picked)} x {modes}; {len(have)} done before")
    deadline = time.time() + 36 * 3600
    with open(out_path, "a") as out:
        for s, it, p in picked:
            ix, _ = seekpack.resolve(store, lib, p)
            dur = float(ix.get("duration") or 0) or None
            rel = {"id": s["release"], "path": p, "chips": [], "video": {}}
            rec = {"meta": {"title": it["t"], "year": it.get("y")}}
            for mode in modes:
                if (s["sid"], mode) in have:
                    continue
                r = random.Random(f"{a.seed}-{s['sid']}-{mode}")
                truth = float(s["pos"])
                while True:
                    try:
                        if mode == "refine":
                            est = max(10.0, truth + r.uniform(-60, 60))
                            pred = autoscene._refine_scene(client, rec, rel, [], cfg, s["name"], s["name"], est, dur, window=90.0,
                                                           allow_ffmpeg=False)
                            extra = {"est": round(est, 1)}
                        else:
                            width = r.uniform(900, 1500)
                            lo = max(15.0, truth - r.uniform(60, width - 60))
                            hi = min((dur or truth + width) - 30, lo + width)
                            prop = {"name": s["name"], "visual_cue": s["name"], "start_s": lo, "end_s": hi}
                            frames_for = lambda times: autoscene.extract_frames(p, times, store, lib, allow_ffmpeg=False)  # noqa: E731
                            pred = autoscene.locate_in_window(client, it["t"], it.get("y"), prop, dur, frames_for)
                            extra = {"window": [round(lo), round(hi)]}
                        row = {"sid": s["sid"], "tid": it["id"], "mode": mode, "truth": truth, "pred": pred, **extra, "at": int(time.time())}
                        break
                    except autoscene.RateLimitError as e:
                        if a.wait and time.time() < deadline:
                            print(f"  quota: waiting 20 min ({str(e)[:60]})", flush=True)
                            time.sleep(1200)
                            continue
                        out.flush()
                        print("Gemini quota reached; run again later to carry on.")
                        print(json.dumps(summarise(done), indent=1))
                        return
                    except autoscene.ApiError as e:
                        row = {"sid": s["sid"], "tid": it["id"], "mode": mode, "truth": truth, "pred": None, "error": str(e)[:120],
                               "at": int(time.time())}
                        break
                out.write(json.dumps(row) + "\n")
                out.flush()
                done.append(row)
                err = "-" if row["pred"] is None else f"{row['pred'] - truth:+.0f} s"
                print(f"  {mode:6s} {it['t'][:30]:30s} {s['name'][:30]:30s} {err}", flush=True)
    res = summarise(done)
    print(json.dumps(res, indent=1))
    with open(os.path.join(out_dir, "gemini-dryrun-summary.json" if a.dry_run else "gemini-summary.json"), "w") as f:
        json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
