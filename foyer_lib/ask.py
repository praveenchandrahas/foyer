"""Ask the library: a few fixed questions, answered from what Foyer has measured, never guessed.

The picture questions read the picture lane (picture.py: the seekthumbs previews, one every 20 s or so, brightness and
colour of the preview's coded values, not light). The sound questions read the films' scores (score.py: what each
speaker was sent, second by second, as recorded at whatever volume the film was played). A film neither measured is
left out, and the page says how many films each question could look at. A film with no recorded showing but rendered
levels (render.py: its object track rendered by orender, before EQ and volume) is answered in a list of its own, since
those levels are not on the same footing as recorded ones and can't be ranked with them.

Each answer is a stretch of one film: where it starts and ends, and what was measured there. A film appears once per
question, at its best stretch. Films and concerts are answered apart from the demo shelf (demos, clips, test signals),
so a demo disc built to show off a ceiling doesn't crowd out the films."""
import math
import os
import time

from . import lanes, render, score

FILM_KINDS = ("film", "concert")
SHELF_KINDS = ("demo", "clip", "music", "test", "intro")
TOP = 8

BRIGHT_S = 120          # the brightest / most colourful stretch is the best this long
DARK_MIN_S = 60         # a near-black stretch is at least this long ...
DARK_SHARE = 50         # ... with at least this share (%) of each preview near black
OVERHEAD_S = 60         # the most sound overhead: the loudest ceiling over this long ...
OVERHEAD_MIN_DB = -80.0  # ... when it carries any sound at all: a 5.1 mix's empty ceiling isn't an answer
JUMP_QUIET_S = 10       # a jump: this long of quiet ...
JUMP_LOUD_S = 3         # ... then the loudest of this long, compared
CREDITS_GAP_S = 90      # the end credits: near-black previews running to the end, gaps up to this long allowed ...
CREDITS_IN = 0.25       # ... starting in this last share of the film
BASS_DB = -35.0         # deep bass: the sub's RMS at least this (dBFS, as recorded) ...
BASS_MIN_S = 5          # ... for at least this long, one missing second allowed

QUESTIONS = [
    {"id": "overhead", "label": "Most sound overhead", "needs": "sound",
     "how": f"the loudest {OVERHEAD_S} s of the ceiling speakers (mean RMS, as recorded); a film whose ceiling stays silent isn't listed"},
    {"id": "jump", "label": "Biggest quiet-to-loud jump", "needs": "sound",
     "how": f"the loudest {JUMP_LOUD_S} s against the {JUMP_QUIET_S} s before it, all speakers together"},
    {"id": "bass", "label": "Longest deep bass", "needs": "sound",
     "how": f"the longest run of the sub at {BASS_DB:g} dBFS RMS or more, as recorded"},
    {"id": "bright", "label": "Brightest stretch", "needs": "picture",
     "how": f"the brightest {BRIGHT_S // 60} minutes of the previews (their coded values, not light on the screen)"},
    {"id": "colour", "label": "Most colourful stretch", "needs": "picture",
     "how": f"the most colourful {BRIGHT_S // 60} minutes of the previews (Hasler and Süsstrunk's measure)"},
    {"id": "dark", "label": "Longest near-black stretch", "needs": "picture",
     "how": f"the longest run of previews at least {DARK_SHARE}% near black, end credits left out: the projector's weak spot"},
]
BY_ID = {q["id"]: q for q in QUESTIONS}


def _db_sum(vals):
    """Power sum of dB values (None ignored); None when there are none."""
    vs = [v for v in vals if v is not None]
    return 10 * math.log10(sum(10 ** (v / 10) for v in vs)) if vs else None


def _db_mean(vals):
    vs = [v for v in vals if v is not None]
    return 10 * math.log10(sum(10 ** (v / 10) for v in vs) / len(vs)) if vs else None


def best_window(vals, n):
    """(start index, mean) of the best run of n values with none missing, or None."""
    best, run, total = None, 0, 0.0
    for i, v in enumerate(vals):
        if v is None:
            run, total = 0, 0.0
            continue
        run += 1
        total += v
        if run > n:
            total -= vals[i - n]
        if run >= n and (best is None or total / n > best[1]):
            best = (i - n + 1, total / n)
    return best


def longest_run(ok, gap=0):
    """(start, length) of the longest run of True, bridging at most `gap` False in a row (not at its ends), or None."""
    best, start, miss, last = None, None, 0, None
    for i, v in enumerate(ok + [False] * (gap + 1)):
        if v:
            if start is None:
                start = i
            miss, last = 0, i
        elif start is not None:
            miss += 1
            if miss > gap:
                n = last - start + 1
                if best is None or n > best[1]:
                    best = (start, n)
                start, miss = None, 0
    return best


# ------------------------------------------------------------------ the picture questions, over one film's lane
def credits_at(rows, iv):
    """The index of the first preview of the end credits (near black, running to the end with gaps no longer than
    CREDITS_GAP_S), or len(rows) when the film doesn't end that way."""
    n, gap_n = len(rows), max(1, round(CREDITS_GAP_S / iv))
    first, miss = n, 0
    for i in range(n - 1, -1, -1):
        r = rows[i]
        if r is None:
            continue
        if r[5] >= DARK_SHARE:
            first, miss = i, 0
        else:
            miss += 1
            if miss > gap_n:
                break
    return first if first >= n * (1 - CREDITS_IN) else n


def picture_answers(pic, upto=None):
    """{question id: (start s, end s, value, text)} for one picture lane, its end credits left out. upto: where they
    begin when somebody knows better than the darkness rule (scene search, by the picture)."""
    rows, iv = pic.get("rows") or [], float(pic.get("interval") or 20)
    out = {}
    rows = rows[:credits_at(rows, iv) if upto is None else upto]
    if not rows:
        return out
    n = max(1, round(BRIGHT_S / iv))
    for qid, col, unit in (("bright", 3, "brightness {:.0f} of 1000"), ("colour", 4, "colourfulness {:.0f}")):
        b = best_window([r[col] if r else None for r in rows], n)
        if b:
            out[qid] = (b[0] * iv, (b[0] + n) * iv, round(b[1], 1), unit.format(b[1]))
    ok = [bool(r) and r[5] >= DARK_SHARE for r in rows]
    run = longest_run(ok)
    if run and run[1] * iv >= DARK_MIN_S:
        s, k = run
        share = sum(rows[i][5] for i in range(s, s + k)) / k
        out["dark"] = (s * iv, (s + k) * iv, k * iv, f"{_mins(k * iv)} near black ({share:.0f}% of the frame on average)")
    return out


# ------------------------------------------------------------------ the sound questions, over one film's score
def sound_answers(s):
    """{question id: (start s, end s, value, text)} for one score."""
    if not s or not s.get("rows"):
        return {}
    chans, plans = s.get("channels") or [], s.get("plan") or []
    groups = [lanes.group_of(n, plans[i] if i < len(plans) else None) for i, n in enumerate(chans)]
    secs = {int(k): v for k, v in s["rows"].items()}
    end = max(secs) + 1
    ceil, every, sub = [None] * end, [None] * end, [None] * end
    for sec, row in secs.items():
        r = row.get("r") or []
        ceil[sec] = _db_mean([r[i] for i, g in enumerate(groups) if g == "ceiling" and i < len(r)])
        every[sec] = _db_sum(r)
        sub[sec] = _db_sum([r[i] for i, g in enumerate(groups) if g == "sub" and i < len(r)])
    out = {}
    sampled = bool(s.get("sampled"))            # held between samples: a jump would only be where one sample meets the next
    b = best_window(ceil, OVERHEAD_S)
    if b and b[1] > OVERHEAD_MIN_DB:
        out["overhead"] = (b[0], b[0] + OVERHEAD_S, round(b[1], 1), f"ceiling at {b[1]:.1f} dBFS RMS on average")
    best = None
    for t in range(JUMP_QUIET_S, end - JUMP_LOUD_S + 1) if not sampled else ():
        quiet, loud = every[t - JUMP_QUIET_S:t], every[t:t + JUMP_LOUD_S]
        if None in quiet or None in loud:
            continue
        j = max(loud) - max(quiet)
        if best is None or j > best[0]:
            best = (j, t, max(quiet), max(loud))
    if best and best[0] > 0:
        j, t, q, lo = best
        t = next(x for x in range(t, t + JUMP_LOUD_S) if every[x] >= q + j / 2)     # where it rises, in that window
        out["jump"] = (t - JUMP_QUIET_S, t + 20, round(j, 1), f"+{j:.1f} dB: from {q:.0f} to {lo:.0f} dBFS RMS")
    run = longest_run([v is not None and v >= BASS_DB for v in sub], gap=1)
    if run and run[1] >= BASS_MIN_S:
        st, k = run
        out["bass"] = (st, st + k, k, f"{_mins(k)} with the sub at {BASS_DB:g} dBFS RMS or more")
    return out


def _mins(s):
    s = int(round(s))
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


# ------------------------------------------------------------------ over the library
class Asker:
    """Answers, worked out again only when a picture lane or a score has changed."""

    def __init__(self, cat):
        self.cat = cat
        self._cache = {}                    # path -> (mtime, answers)

    def _cached(self, p, fn, also=None):
        try:
            mt = (os.path.getmtime(p), also)
        except OSError:
            return None
        hit = self._cache.get(p)
        if hit and hit[0] == mt:
            return hit[1]
        ans = fn()
        self._cache[p] = (mt, ans)
        return ans

    def _sound(self, p, load):
        """(answers, seconds held, copy) for a score or rendered levels file, or None when there's no such file."""
        if not os.path.exists(p):
            return None
        return self._cached(p, lambda: (lambda s: (sound_answers(s), len(s["rows"]), s.get("release"), bool(s.get("sampled"))) if s else ({}, 0, None, False))(load()))

    def answers(self, top=TOP):
        cat = self.cat
        data_dir = cat.cfg["data_dir"]
        films = [t for t in list(cat.titles.values()) if t["kind"] in FILM_KINDS]
        shelf = [t for t in list(cat.titles.values()) if t["kind"] in SHELF_KINDS]
        per = {q["id"]: {"films": [], "shelf": [], "rendered": []} for q in QUESTIONS}
        have = {"films": len(films), "picture": 0, "sound": 0, "shelf_sound": 0, "rendered": 0}
        for where, ts in (("films", films), ("shelf", shelf)):
            for t in ts:
                key = cat.score_key(t)
                got = {}
                pic = cat.lane.get(key) if where == "films" else None
                if pic:
                    have["picture"] += 1
                    upto = cat.credits_index(key, pic)
                    got.update({q: (a, pic.get("release")) for q, a in
                                (self._cached(cat.lane.path(key), lambda: picture_answers(pic, upto), upto) or {}).items()})
                rec = self._sound(score.path(data_dir, key), lambda: score.load(data_dir, key))
                ren = self._sound(render.path(data_dir, key), lambda: render.filled(render.load(data_dir, key))) if where == "films" else None
                if ren and ren[1] and not (rec and rec[1] and rec[1] * 2 >= ren[1]):     # as the film page chooses (render.levels_for)
                    if ren[0]:
                        have["rendered"] += 1
                    for qid, a in ren[0].items():
                        per[qid]["rendered"].append(dict(self._item(t, a, ren[2]), source="rendered", sampled=ren[3]))
                elif rec and rec[0]:
                    have["sound" if where == "films" else "shelf_sound"] += 1
                    got.update({q: (a, None) for q, a in rec[0].items()})
                for qid, (a, rid) in got.items():
                    per[qid][where].append(self._item(t, a, rid))
        for qid, d in per.items():
            for k in d:
                d[k] = sorted(d[k], key=lambda x: -x["value"])[:top]
        qs = [dict(q, **per[q["id"]]) for q in QUESTIONS]
        return {"questions": qs, "have": have, "at": int(time.time())}

    def _item(self, t, a, rid):
        start, end, value, text = a
        m = t.get("meta") or {}
        r = self.cat.release(rid)[1] if rid else None
        if not r:                                    # the first copy that plays in the main player
            r = next((x for x in t.get("releases") or [] if not x.get("disc") and not x.get("is3d")), None)
        return {"tid": t["id"], "title": m.get("title") or t.get("title"), "year": m.get("year") or t.get("year"),
                "kind": t["kind"], "start": round(start), "end": round(end), "value": value, "text": text,
                "release": r["id"] if r else None}
