"""The addons installed in Stremio's web app, read from its Chrome profile, so their addresses (which can hold account keys)
stay in one place and are never copied. Read-only: a small reader for Chrome's local storage (LevelDB with Snappy)."""
import glob
import json
import os
import struct


def _varint(b, i):
    n = s = 0
    while True:
        c = b[i]
        i += 1
        n |= (c & 127) << s
        s += 7
        if c < 128:
            return n, i


def _unsnap(b):
    size, i = _varint(b, 0)
    o = bytearray()
    while i < len(b):
        t = b[i]
        i += 1
        k = t & 3
        if k == 0:
            n = t >> 2
            if n >= 60:
                x = n - 59
                n = int.from_bytes(b[i:i + x], "little")
                i += x
            o += b[i:i + n + 1]
            i += n + 1
            continue
        if k == 1:
            n, back = ((t >> 2) & 7) + 4, ((t >> 5) << 8) | b[i]
            i += 1
        else:
            w = 2 if k == 2 else 4
            n, back = (t >> 2) + 1, int.from_bytes(b[i:i + w], "little")
            i += w
        for _ in range(n):
            o.append(o[-back])
    if len(o) != size:
        raise ValueError("bad block")
    return bytes(o)


def _block(f, at, size):
    raw = f[at:at + size]
    return _unsnap(raw) if f[at + size] == 1 else raw


def _entries(b):
    end = len(b) - 4 - 4 * struct.unpack("<I", b[-4:])[0]
    i, key = 0, b""
    while i < end:
        shared, i = _varint(b, i)
        new, i = _varint(b, i)
        n, i = _varint(b, i)
        key = key[:shared] + b[i:i + new]
        i += new
        yield key, b[i:i + n]
        i += n


def _table(f):
    """(sequence, key, value) from an .ldb file; a deleted key has value None."""
    foot = f[-48:]
    i = 0
    for _ in range(2):
        _, i = _varint(foot, i)
    at, i = _varint(foot, i)
    size, i = _varint(foot, i)
    for _, h in _entries(_block(f, at, size)):
        a, j = _varint(h, 0)
        n, j = _varint(h, j)
        for k, v in _entries(_block(f, a, n)):
            tag = int.from_bytes(k[-8:], "little")
            yield tag >> 8, k[:-8], v if tag & 255 else None


def _log(f):
    """The same from a .log file: what hasn't been moved into a table yet."""
    i, rec = 0, b""
    while i + 7 <= len(f):
        left = 32768 - i % 32768
        if left < 7:
            i += left
            continue
        n, kind = struct.unpack("<HB", f[i + 4:i + 7])
        if kind == 0:
            break
        rec = (b"" if kind in (1, 2) else rec) + f[i + 7:i + 7 + n]
        i += 7 + n
        if kind in (1, 4) and len(rec) >= 12:
            seq, j = int.from_bytes(rec[:8], "little"), 12
            while j < len(rec):
                put = rec[j]
                n, j = _varint(rec, j + 1)
                k, v = rec[j:j + n], None
                j += n
                if put == 1:
                    n, j = _varint(rec, j)
                    v = rec[j:j + n]
                    j += n
                yield seq, k, v
                seq += 1


def addons(profile):
    """[(name, address)] of the installed addons that offer streams, in Stremio's order."""
    best = {}
    for p in glob.glob(os.path.join(os.path.expanduser(profile), "Local Storage", "leveldb", "*")):
        if not p.endswith((".ldb", ".log")):
            continue
        try:
            with open(p, "rb") as f:
                data = f.read()
            for seq, k, v in (_log if p.endswith(".log") else _table)(data):
                if b"strem" in k and k.endswith(b"\x01profile") and (k not in best or seq > best[k][0]):
                    best[k] = (seq, v)
        except (OSError, ValueError, IndexError, struct.error):
            continue                                         # Chrome was rewriting it, or it isn't a table
    out = {}
    for _, v in sorted((x for x in best.values() if x[1]), reverse=True):
        try:
            got = json.loads(v[1:].decode("latin-1" if v[0] else "utf-16-le")).get("addons") or []
            for a in got:
                m, url = a["manifest"], a["transportUrl"]
                if any((r if isinstance(r, str) else r.get("name")) == "stream" for r in m.get("resources") or []):
                    out.setdefault(url, str(m.get("name") or "addon"))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return [(n, u) for u, n in out.items()]
