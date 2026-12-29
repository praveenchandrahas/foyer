"""A programme for the evening: your reel, then the feature, with an interval in the feature's longest quiet stretch near
its middle. The interval comes from the film's score (what the speakers were sent in earlier showings), so a film gets one
from its second viewing on, once the middle of it has been recorded; until then the feature plays straight through, and
Foyer says why. At the interval the player stops on the picture, paused, and goes on when you press Space."""
import math

MIDDLE = (0.35, 0.65)        # the interval is looked for in this part of the film
COVER = 0.8                  # at least this share of that part must have been recorded
QUIET_PCT = 0.10             # a second is quiet when it is among the quietest tenth of the film's recorded seconds ...
QUIET_UNDER_DB = 10.0        # ... and at least this far under the film's median second
MIN_QUIET_S = 8              # a quiet stretch at least this long
INTO_S = 2                   # the interval falls this far into the quiet stretch


def _level(row):
    vs = [v for v in (row.get("r") or []) if isinstance(v, (int, float))]
    return 10 * math.log10(sum(10 ** (v / 10) for v in vs)) if vs else None


def interval_at(s, dur):
    """(the second to stop at, {"len", "level", "quiet"}) or (None, why)."""
    if not dur:
        return None, "the film's length isn't known"
    if not s or not s.get("rows"):
        return None, "this film has no recorded score yet: it gets an interval from the next showing on"
    lv = {}
    for k, row in s["rows"].items():
        v = _level(row)
        if v is not None:
            lv[int(k)] = v
    lo, hi = int(dur * MIDDLE[0]), int(dur * MIDDLE[1])
    have = sum(1 for k in lv if lo <= k < hi)
    if have < COVER * (hi - lo):
        return None, f"only {round(100 * have / max(1, hi - lo))}% of the middle of the film has been recorded"
    ordered = sorted(lv.values())
    quiet = min(ordered[int(QUIET_PCT * (len(ordered) - 1))], ordered[len(ordered) // 2] - QUIET_UNDER_DB)
    best, run = None, 0
    for sec in range(lo, hi + 1):
        v = lv.get(sec)
        if v is not None and v <= quiet and sec < hi:
            run += 1
            continue
        if run >= MIN_QUIET_S:
            # the longest stretch wins; between equals, the one nearer the middle
            start, mid = sec - run, (lo + hi) / 2
            key = (run, -abs(start + run / 2 - mid))
            if best is None or key > best[0]:
                best = (key, start, run)
        run = 0
    if not best:
        return None, f"no quiet stretch of {MIN_QUIET_S} s or more in the middle of the film"
    _, start, n = best
    return start + min(INTO_S, n // 2), {"len": n, "quiet": round(quiet, 1),
                                         "level": round(sum(lv[x] for x in range(start, start + n)) / n, 1)}
