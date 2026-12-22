"""Frames from a seekthumbs store (https://github.com/praveenchandrahas/seekthumbs), so scene pictures need no read of the film itself.

The store keeps, per film, <store>/<path relative to its library>.seekthumbs/ with index.json and thumbs.pack. An index either lists
JPEG offsets and lengths (v1) or points at another release of the same film (v2, alias_of). Only the local store is read."""
import json
import os


def _index(store, rel):
    try:
        with open(os.path.join(store, rel + ".seekthumbs", "index.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def frame(store, library, path, at, hops=4):
    """The JPEG bytes nearest to `at` seconds of the film at `path`, or None (not under the library, no entry, or no picture there)."""
    if not store or not library or not path:
        return None
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(library))
    if rel.startswith(".."):
        return None
    expect = None
    for _ in range(hops + 1):
        ix = _index(store, rel)
        if not isinstance(ix, dict):
            return None
        if expect and ix.get("made") != expect:          # the target was rebuilt after the alias was written: don't trust the link
            return None
        if ix.get("v") == 2 and isinstance(ix.get("alias_of"), str):
            rel, expect = ix["alias_of"], ix.get("target_made")
            continue
        if ix.get("v") != 1:
            return None
        try:
            step, count = float(ix["interval"]), int(ix["count"])
            i = min(max(int(round(at / step)), 0), count - 1)
            off, n = int(ix["offsets"][i]), int(ix["lengths"][i])
        except (KeyError, ValueError, TypeError, IndexError, ZeroDivisionError):
            return None
        if n <= 0:
            return None
        try:
            with open(os.path.join(store, rel + ".seekthumbs", "thumbs.pack"), "rb") as f:
                f.seek(off)
                data = f.read(n)
        except OSError:
            return None
        return data if len(data) == n and data[:2] == b"\xff\xd8" else None
    return None
