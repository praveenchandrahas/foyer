"""The ticket wall and the room's records, both read from the play log (playlog.py) and nothing else that isn't already kept.

A ticket is one showing: a sitting of a film, a concert or an episode, of at least MIN_TICKET_S of playing, from the library
or streamed from Discover (a film not in the library yet). It carries what was written down at the time (when, for how
long, from where to where, the receipt's loudest per speaker, stalls and dropped frames) and a barcode: the film's picture
lane over the stretch that was watched, a stripe per few minutes. A film played from one of its scenes gets a ticket too,
from SCENE_MIN_S of playing, marked as a scene; it takes part in the records only once it is as long as a showing. Reels
and demos get none.

The records are worked out in the order the showings happened, so each ticket knows which records it broke at the time.
A record held by the first showing that could have one isn't "broken": there was nothing to beat. Levels are what was sent
to the speakers (after EQ, bass management and mpv's volume), as the receipt read them; a showing without a receipt's
levels takes no part in the level records. Nothing is filled in that wasn't read."""
import os
import threading
import time

from . import lanes, playlog, score

KINDS = ("film", "concert", "show", "stream")
MIN_TICKET_S = 600                  # less playing than this isn't a showing
SCENE_MIN_S = 60                    # a scene played for less than this was a glance
STRIPES = 48                        # the barcode's stripes
NIGHT_H = 5                         # a showing started before this hour belongs to the evening before
DAY_MIN_S = 1800                    # "most in one evening" counts showings of at least this long
CEILING_ON_DB = -50.0               # the ceiling "carries sound" in a second when its loudest RMS is at least this ...
BUSY_MIN_S = 600                    # ... and the busiest ceiling needs this much of the watched stretch recorded
PAGE = 60

RECORDS = [
    {"id": "longest", "label": "Longest sitting", "how": "the most playing in one sitting, pauses not counted"},
    {"id": "sub", "label": "Hardest sub hit", "how": "the loudest peak sent to the sub, in dBFS, after EQ and volume, as the receipt read it"},
    {"id": "ceiling", "label": "Loudest ceiling", "how": "the loudest peak sent to a ceiling speaker, in dBFS, as the receipt read it"},
    {"id": "busy", "label": "Busiest ceiling",
     "how": f"the share of the watched seconds in which the ceiling carried sound (RMS of {CEILING_ON_DB:g} dBFS or more), "
            f"from the film's score; needs {BUSY_MIN_S // 60} minutes of it recorded"},
    {"id": "evening", "label": "Most in one evening", "how": f"showings of at least {DAY_MIN_S // 60} minutes started the same evening "
                                                              f"(before {NIGHT_H} am counts as the evening before)"},
    {"id": "late", "label": "Latest start", "how": f"the latest a showing started, counting the hours until {NIGHT_H} am as the same night"},
    {"id": "clean", "label": "Longest clean showing", "how": "the longest sitting with no stalls and no dropped frames, as mpv counted them"},
]
BY_ID = {r["id"]: r for r in RECORDS}


def is_showing(rec):
    """A sitting long enough to count in the records."""
    return gets_ticket(rec) and (rec.get("secs") or 0) >= MIN_TICKET_S


def gets_ticket(rec):
    if rec.get("kind") not in KINDS or not (rec.get("id") or rec.get("kind") == "stream"):
        return False
    return (rec.get("secs") or 0) >= (SCENE_MIN_S if rec.get("scene") else MIN_TICKET_S)


def night_of(at):
    """(the evening's date, minutes since 5 pm of it): a start at 1:30 am is late on the evening before."""
    lt = time.localtime(at - NIGHT_H * 3600)
    return time.strftime("%Y-%m-%d", lt), lt.tm_hour * 60 + lt.tm_min


def peaks(room):
    """{"sub": dB, "ceiling": dB} of a receipt's loudest per speaker, those it has; {} without levels."""
    out = {}
    for name, v in ((room or {}).get("loudest") or {}).items():
        if not isinstance(v, (int, float)):
            continue
        g = lanes.group_of(name)
        if g in ("sub", "ceiling"):
            out[g] = max(out.get(g, -999.0), float(v))
    return out


def ceiling_share(s, frm, to):
    """(share 0..1, seconds recorded) of the seconds from..to in which the ceiling carried sound, from a score; (None, n)."""
    if not s or not s.get("rows"):
        return None, 0
    chans, plans = s.get("channels") or [], s.get("plan") or []
    ceil = [i for i, n in enumerate(chans) if lanes.group_of(n, plans[i] if i < len(plans) else None) == "ceiling"]
    if not ceil:
        return None, 0
    on = n = 0
    for k, row in s["rows"].items():
        if not frm <= int(k) < to:
            continue
        vals = [row["r"][i] for i in ceil if i < len(row.get("r") or []) and row["r"][i] is not None]
        if not vals:
            continue
        n += 1
        on += max(vals) >= CEILING_ON_DB
    return (on / n if n else None), n


def stripes(lane, frm, to, n=STRIPES):
    """The barcode: the picture lane's mean colour over frm..to in n stripes, as "#rrggbb", None where there's no preview."""
    if not lane or not lane.get("rows") or to <= frm:
        return None
    iv, rows = float(lane["interval"]), lane["rows"]
    out = []
    for k in range(n):
        a, b = frm + (to - frm) * k / n, frm + (to - frm) * (k + 1) / n
        got = [r for r in rows[int(a // iv):max(int(a // iv) + 1, int(b // iv))] if r]
        if not got:
            out.append(None)
            continue
        c = [round(sum(r[i] for r in got) / len(got)) for i in range(3)]
        out.append("#%02x%02x%02x" % tuple(max(0, min(255, v)) for v in c))
    return out if any(out) else None


def _value(rid, sh):
    """This showing's value for a record, or None when it has none (larger is better for every record)."""
    if rid == "longest":
        return sh["secs"]
    if rid in ("sub", "ceiling"):
        return sh["peaks"].get(rid)
    if rid == "busy":
        return sh["busy"]
    if rid == "late":
        return sh["night"][1]
    if rid == "clean":
        rc = sh.get("receipt") or {}
        ok = rc.get("stalls") == 0 and rc.get("drops") == 0 and rc.get("dec_drops", 0) == 0
        return sh["secs"] if ok else None
    return None


def text(rid, v):
    if v is None:
        return ""
    if rid in ("longest", "clean"):
        h, m = int(v // 3600), int(v % 3600 // 60)
        return f"{h} h {m:02d} min" if h else f"{m} min"
    if rid in ("sub", "ceiling"):
        return f"{v:.1f} dBFS"
    if rid == "busy":
        return f"{round(v * 100)}%"
    if rid == "evening":
        return f"{v} showing{'s' if v != 1 else ''}"
    if rid == "late":
        mins = (int(v) + NIGHT_H * 60) % (24 * 60)
        h, m = divmod(mins, 60)
        return f"{(h % 12) or 12}:{m:02d} {'am' if h < 12 else 'pm'}"
    return str(v)


def work_out(shows):
    """Walk the showings oldest first: (the records as they stand, {showing index: [record ids it broke]}). Each record:
    {"id", "label", "how", "value", "text", "at", "tid", "title", "was"}: "was" is what it beat, None for the first holder."""
    best, broke = {}, {}
    nights = {}
    for i, sh in enumerate(shows):
        for rid in [r["id"] for r in RECORDS if r["id"] != "evening"]:
            v = _value(rid, sh)
            if v is None:
                continue
            cur = best.get(rid)
            if cur is None or v > cur["value"]:
                if cur is not None:
                    broke.setdefault(i, []).append(rid)
                best[rid] = {"value": v, "i": i, "was": cur["value"] if cur else None}
        if sh["secs"] >= DAY_MIN_S:
            night = sh["night"][0]
            nights[night] = nights.get(night, 0) + 1
            cur = best.get("evening")
            if cur is None or nights[night] > cur["value"]:
                if cur is not None and cur["night"] != night:
                    broke.setdefault(i, []).append("evening")
                best["evening"] = {"value": nights[night], "i": i, "night": night,
                                   "was": cur["value"] if cur and cur["night"] != night else (cur or {}).get("was")}
    out = []
    for r in RECORDS:
        b = best.get(r["id"])
        if not b:
            out.append(dict(r, value=None, text="", at=None, tid=None, title=None, was=None))
            continue
        sh = shows[b["i"]]
        out.append(dict(r, value=b["value"], text=text(r["id"], b["value"]), was=b["was"], was_text=text(r["id"], b["was"]),
                        at=sh["at"], tid=sh["id"], title=sh["title"], night=b.get("night")))
    return out, broke


class Wall:
    """The showings, worked out again only when the play log has changed."""

    def __init__(self, cat):
        self.cat = cat
        self.lock = threading.Lock()
        self.seen = None
        self.made = None
        self._scores = {}

    def _score(self, key):
        p = score.path(self.cat.cfg["data_dir"], key)
        try:
            m = os.stat(p).st_mtime
        except OSError:
            return None
        hit = self._scores.get(key)
        if hit and hit[0] == m:
            return hit[1]
        s = score.load(self.cat.cfg["data_dir"], key)
        self._scores[key] = (m, s)
        return s

    def build(self):
        p = playlog.path(self.cat.cfg["data_dir"])
        try:
            st = os.stat(p)
            sig = (st.st_mtime, st.st_size, len(self.cat.titles))
        except OSError:
            sig = None
        with self.lock:
            if self.made is not None and sig == self.seen:
                return self.made
            shows, imdb = [], None
            for rec in playlog.read(self.cat.cfg["data_dir"]):
                if not gets_ticket(rec):
                    continue
                tid = rec.get("id")
                if not tid and rec.get("imdb"):         # streamed: the film it became once it reached the library, if it has
                    if imdb is None:
                        imdb = {(x.get("meta") or {}).get("imdb_id"): i for i, x in self.cat.titles.items() if (x.get("meta") or {}).get("imdb_id")}
                    tid = imdb.get(rec["imdb"])
                t = self.cat.titles.get(tid) if tid else None
                m = (t or {}).get("meta") or {}
                frm, to = int(rec.get("from") or 0), int(rec.get("to") or 0)
                frm, to = min(frm, to), max(frm, to)
                room = (rec.get("receipt") or {}).get("room") or {}
                sh = {"at": int(rec["at"]), "id": tid, "title": rec.get("title") or m.get("title") or (t or {}).get("title") or rec.get("file"),
                      "year": m.get("year") or (t or {}).get("year"), "kind": rec.get("kind"), "s": rec.get("s"), "e": rec.get("e"),
                      "secs": int(rec["secs"]), "from": frm, "to": to, "dur": rec.get("dur"), "audio": rec.get("audio"),
                      "receipt": {k: v for k, v in (rec.get("receipt") or {}).items() if k != "room"}, "peaks": peaks(room),
                      "night": night_of(rec["at"]), "busy": None, "gone": t is None and rec.get("kind") != "stream",
                      "scene": bool(rec.get("scene")), "streamed": rec.get("kind") == "stream", "poster": rec.get("poster"),
                      "showing": is_showing(rec)}
                if sh["streamed"] and t is not None:
                    sh["kind"] = t.get("kind")
                if t is not None and t.get("kind") in ("film", "concert"):
                    key = self.cat.score_key(t)
                    share, n = ceiling_share(self._score(key), frm, to)
                    if share is not None and n >= BUSY_MIN_S:
                        sh["busy"] = round(share, 3)
                    sh["stripes"] = stripes(self.cat.lane.get(key), frm, to)
                shows.append(sh)
            counted = [i for i, sh in enumerate(shows) if sh["showing"]]       # a short scene takes part in no record
            records, some = work_out([shows[i] for i in counted])
            broke = {counted[j]: v for j, v in some.items()}
            for i, sh in enumerate(shows):
                sh["no"] = i + 1
                sh["records"] = broke.get(i, [])
                sh["peaks"] = {k: round(v, 1) for k, v in sh["peaks"].items()}
            self.made = {"shows": shows, "records": records, "at": int(time.time())}
            self.seen = sig
            return self.made

    def page(self, before=None, n=PAGE):
        """The records, and a page of tickets newest first: those that started before `before` (a time), at most n."""
        w = self.build()
        shows = [s for s in reversed(w["shows"]) if before is None or s["at"] < before]
        return {"records": w["records"], "tickets": shows[:n], "more": len(shows) > n, "total": len(w["shows"]),
                "since": w["shows"][0]["at"] if w["shows"] else None}

    def broken_by(self, at, tid):
        """The records a showing broke, by its start and title; [] when it broke none or isn't a showing."""
        for s in self.build()["shows"]:
            if s["at"] == int(at) and s["id"] == tid:
                return [dict(BY_ID[r], text=self._record_text(r, s)) for r in s["records"]]
        return []

    @staticmethod
    def _record_text(rid, s):
        if rid == "evening":
            return ""
        return text(rid, _value(rid, s))
