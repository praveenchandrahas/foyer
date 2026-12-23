#!/usr/bin/env python3
"""Add picture fingerprints to the scene book, so its scenes can be placed in any cut of a film (see foyer_lib/fingerprint.py).

For each film in the scene book, the running Foyer is asked for the film's versions; one whose length matches the book's
(within 30 s) and that has seekthumbs thumbnails no more than 30 s apart is the reference, and each scene gets the
fingerprint run around its time in that version. Only the local thumbnail store is read, never the films.

    python3 tools/fingerprint_scenebook.py [--book PATH] [--redo] [--dry-run]

Needs Foyer running (for the films' TMDB ids and versions). Writes the book in place unless --dry-run.
"""
import argparse
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import config, fingerprint, scan, seekpack  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--book", help="default: the `scenebook` setting")
    ap.add_argument("--redo", action="store_true", help="replace fingerprints that are already there")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    cfg = config.load()
    a.book = a.book or cfg.get("scenebook")
    if not a.book:
        sys.exit("no scene book: set `scenebook` in foyer.ini or pass --book")
    base = f"http://127.0.0.1:{cfg['port']}"
    get = lambda p: json.load(urllib.request.urlopen(base + p, timeout=60))  # noqa: E731
    store = os.path.expanduser(cfg.get("seekthumbs_store") or "")
    lib = os.path.expanduser(cfg.get("seekthumbs_library") or cfg["library"] or "")
    with open(a.book, encoding="utf-8") as f:
        book = json.load(f)
    paths = {r["id"]: r["path"] for it in scan.build(cfg)["items"] for r in it.get("releases") or []}
    added = films = 0
    for item in get("/api/library")["items"]:
        if item["k"] != "film":
            continue
        d = get(f"/api/title/{item['id']}")
        entry = book.get(f"movie:{(d.get('meta') or {}).get('tmdb_id')}")
        if not entry or not entry.get("dur"):
            continue
        todo = [s for s in entry["scenes"] if a.redo or not s.get("fp")]
        if not todo:
            continue
        best = None
        for r in d["releases"]:
            p = paths.get(r["id"])
            if not p or r.get("disc") or not r.get("dur") or abs(r["dur"] - entry["dur"]) > 30:
                continue
            ix, _ = seekpack.resolve(store, lib, p)
            if ix and float(ix.get("interval") or 999) <= 30 and (not best or ix["interval"] < best[0]):
                best = (float(ix["interval"]), p)
        if not best:
            print(f"  {entry.get('title', item['t'])}: no version of the book's length with fine thumbnails", file=sys.stderr)
            continue
        fp = fingerprint.hashes(store, lib, best[1])
        n = 0
        for s in todo:
            packed = fingerprint.pack(fingerprint.signature(fp, float(s["pos"])), fp["step"]) if fp else None
            if packed:
                s["fp"] = packed
                n += 1
        added += n
        films += n > 0
        print(f"  {entry.get('title', item['t'])}: {n}/{len(todo)} scenes")
    print(f"{added} scenes in {films} films fingerprinted")
    if not a.dry_run and added:
        with open(a.book, "w", encoding="utf-8") as f:
            f.write(json.dumps(book, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
