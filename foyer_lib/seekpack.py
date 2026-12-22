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


def _rel_candidates(library, path):
    """Candidate relative keys in the seekthumbs store (deduplicated, ordered most-specific first)."""
    out = []
    seen = set()

    def _add(rel):
        if rel and not rel.startswith("..") and rel != "." and rel not in seen:
            seen.add(rel)
            out.append(rel)

    real_p = os.path.realpath(path)
    real_lib = os.path.realpath(library)
    _add(os.path.relpath(real_p, real_lib))

    abs_p = os.path.abspath(path)
    abs_lib = os.path.abspath(library)
    _add(os.path.relpath(abs_p, abs_lib))

    # Fallback for symlinks pointing outside the library (e.g. a curated folder of links into a debrid mount)
    parent = os.path.basename(os.path.dirname(real_p))
    base = os.path.basename(real_p)
    if parent and base:
        _add(os.path.join(parent, base))
    return out


def resolve(store, library, path, hops=4):
    """The v1 index and the pack file holding this film's thumbnails (following aliases), or (None, None)."""
    if not store or not library or not path:
        return None, None
    for rel in _rel_candidates(library, path):
        expect = None
        for _ in range(hops + 1):
            ix = _index(store, rel)
            if not isinstance(ix, dict):
                break
            if expect and ix.get("made") != expect:
                break
            if ix.get("v") == 2 and isinstance(ix.get("alias_of"), str):
                rel, expect = ix["alias_of"], ix.get("target_made")
                continue
            if ix.get("v") == 1:
                return ix, os.path.join(store, rel + ".seekthumbs", "thumbs.pack")
            break
    return None, None


def frame(store, library, path, at, hops=4):
    """The JPEG bytes nearest to `at` seconds of the film at `path`, or None (not under the library, no entry, or no picture there)."""
    if not store or not library or not path:
        return None
    for rel in _rel_candidates(library, path):
        expect = None
        for _ in range(hops + 1):
            ix = _index(store, rel)
            if not isinstance(ix, dict):
                break
            if expect and ix.get("made") != expect:          # the target was rebuilt after the alias was written: don't trust the link
                break
            if ix.get("v") == 2 and isinstance(ix.get("alias_of"), str):
                rel, expect = ix["alias_of"], ix.get("target_made")
                continue
            if ix.get("v") != 1:
                break
            try:
                step, count = float(ix["interval"]), int(ix["count"])
                i = min(max(int(round(at / step)), 0), count - 1)
                off, n = int(ix["offsets"][i]), int(ix["lengths"][i])
            except (KeyError, ValueError, TypeError, IndexError, ZeroDivisionError):
                break
            if n <= 0:
                break
            try:
                with open(os.path.join(store, rel + ".seekthumbs", "thumbs.pack"), "rb") as f:
                    f.seek(off)
                    data = f.read(n)
            except OSError:
                break
            if len(data) == n and data[:2] == b"\xff\xd8":
                return data
            break
    return None
