"""What the Insights page draws that the catalogue's index doesn't already carry: how much room things take on the disk,
what the copies ranked below the best one cost, and when and how long films were watched.

Watching comes from two places. The play log (playlog.py) has every sitting since it began. Before that there is only the
watch history, which keeps one date per file, the last time it was touched: enough to mark that day, not to say how long."""
import collections
import time

from . import playlog

DAYS = 371                          # 53 weeks: what the calendar shows
TOP = 10


def build(cat, now=None):
    now = now or time.time()
    titles = list(cat.titles.values())
    w = _watching(cat, titles, now)
    sh = getattr(cat, "shapes", None)
    w["nights"] = sh.nights() if sh else None
    return {"library": _library(cat, titles), "watching": w}


def _name(t):
    return (t.get("meta") or {}).get("title") or t.get("title") or ""


def _picture(r):
    """One class per copy, by what it is on the disk."""
    chips, v = r.get("chips") or [], r.get("video") or {}
    uhd = (v.get("h") or 0) >= 1600 or (v.get("w") or 0) >= 3000 or "4K" in chips
    if r.get("disc"):
        return "Discs"
    if "REMUX" in chips:
        return "4K remux" if uhd else "1080p remux"
    return "4K encode" if uhd else "1080p and below"


def _library(cat, titles):
    by_kind, by_picture, sizes, spare = collections.Counter(), collections.Counter(), [], []
    files = total = secs = 0
    for t in titles:
        rels = list(cat._all_releases(t))
        size = sum(r.get("size") or 0 for r in rels)
        files += len(rels)
        total += size
        by_kind[t["kind"]] += size
        for r in rels:
            by_picture[_picture(r)] += r.get("size") or 0
        if t["kind"] in ("film", "concert", "show"):
            sizes.append({"id": t["id"], "t": _name(t), "bytes": size, "n": len(rels)})
        if t["kind"] in ("film", "concert"):
            flat = [r for r in rels if not r.get("is3d") and not r.get("disc")]
            best = flat[0] if flat else None
            secs += (best or {}).get("dur") or ((t.get("meta") or {}).get("runtime") or 0) * 60
            rest = sum(r.get("size") or 0 for r in flat[1:])       # ranked: the first is the one that plays
            if rest:
                spare.append({"id": t["id"], "t": _name(t), "bytes": rest, "n": len(flat) - 1})
        elif t["kind"] == "show":
            run = ((t.get("meta") or {}).get("runtime") or 0) * 60
            secs += sum((eps[0].get("dur") or run) for s in (t.get("seasons") or {}).values() for eps in s.values() if eps)
    top = lambda rows: sorted(rows, key=lambda x: -x["bytes"])[:TOP]
    return {"files": files, "bytes": total, "secs": round(secs),
            "by_kind": dict(by_kind), "by_picture": dict(by_picture),
            "largest": top(sizes), "spare": top(spare),
            "spare_bytes": sum(x["bytes"] for x in spare), "spare_copies": sum(x["n"] for x in spare)}


def _watching(cat, titles, now):
    log = playlog.read(cat.cfg["data_dir"])
    since = now - DAYS * 86400
    days = collections.defaultdict(lambda: {"secs": 0, "titles": set()})
    grid = [[0] * 24 for _ in range(7)]                              # Monday first; seconds watched in each hour of the week
    per_title = collections.defaultdict(lambda: {"secs": 0, "n": 0, "t": ""})
    total = scenes = 0
    for r in log:
        name = r.get("title") or r.get("file") or ""
        if r.get("scene"):
            scenes += 1
        else:
            total += r["secs"]
            p = per_title[r.get("id") or name]
            p["secs"] += r["secs"]
            p["n"] += 1
            p["t"] = name
            lt = time.localtime(r["at"])
            grid[lt.tm_wday][lt.tm_hour] += r["secs"]
        if r["at"] >= since:
            d = days[playlog.day(r["at"])]
            d["titles"].add(name)
            if not r.get("scene"):
                d["secs"] += r["secs"]
    began = log[0]["at"] if log else None
    # before the log: the day each file was last touched, from the history
    by_path = cat.by_path
    for path, h in cat.store.history().items():
        at = h.get("updated") or 0
        if at < since or (began and at >= began) or not (h.get("watched") or h.get("pos")):
            continue
        info = by_path.get(path) or {}
        days[playlog.day(at)]["titles"].add(info.get("title") or path.rsplit("/", 1)[-1])
    ids = {t["id"] for t in titles}
    top = sorted(({"id": k if k in ids else None, **v} for k, v in per_title.items()), key=lambda x: -x["secs"])[:TOP]
    return {"log_since": began, "secs": round(total), "sittings": sum(p["n"] for p in per_title.values()), "scenes": scenes,
            "days": {d: {"secs": round(v["secs"]), "n": len(v["titles"]), "titles": sorted(v["titles"])[:6]} for d, v in days.items()},
            "hours": grid, "top": top}
