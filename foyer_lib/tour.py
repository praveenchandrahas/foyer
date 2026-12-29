"""A guest tour: a few minutes of what this library does best in this room, one stretch per film, played one after another,
with captions that come up when the moment does.

The stops come from Ask the library (ask.py), so from what was measured and nothing else: the most sound overhead, the
biggest quiet-to-loud jump, the longest deep bass, then the most colourful and the brightest picture. One stop per
question, never the same film twice, films before the demo shelf, recorded scores before rendered ones (as Ask ranks
them). Each stop is cut around its moment: the loudest second of the ceiling, the second the jump rises, the start of
the bass. That second comes from the same levels the film page draws (render.levels_for), so a caption ("Listen above
you") is shown a moment before it, not guessed.

Each stop opens with a card (its number, the film, the question), the player's own message for a file that starts; the
timed captions are shown by the player's watcher (Player.cues), which reads the position about once a second."""
from . import ask, lanes, render

ORDER = ("overhead", "jump", "bass", "colour", "bright")
TOUR_S = 300                        # about this long in all (tour_s in foyer.ini); a stop that would run past it is left out
CARD_MS = 6000                      # how long a stop's opening card stays
CUE_MS = 3500
LEAD_S = 3                          # a caption comes this long before its moment

# around its moment, each stop runs from (moment - before) to (moment + after)
CUT = {"overhead": (25, 25), "jump": (20, 25), "bass": (12, 35), "colour": (25, 25), "bright": (25, 25)}
CUES = {"overhead": "Listen above you", "jump": "Wait for it…", "bass": "Feel the sub"}
WHAT = {"overhead": "the most sound overhead", "jump": "the biggest quiet-to-loud jump", "bass": "the longest deep bass",
        "colour": "the most colourful picture", "bright": "the brightest picture"}


def _series(s, group):
    """{second: the group's level} from a score-shaped record: the mean of its speakers' RMS (power), None-free."""
    chans, plans = s.get("channels") or [], s.get("plan") or []
    idx = [i for i, n in enumerate(chans) if lanes.group_of(n, plans[i] if i < len(plans) else None) == group]
    out = {}
    for k, row in (s.get("rows") or {}).items():
        r = row.get("r") or []
        v = ask._db_mean([r[i] for i in idx if i < len(r)])
        if v is not None:
            out[int(k)] = v
    return out


def moment(qid, item, levels):
    """The second a stop is cut around, and where its caption goes (or None): from the answer and the film's levels."""
    start, end = int(item["start"]), int(item["end"])
    if qid == "overhead":
        ceil = _series(levels, "ceiling") if levels else {}
        inside = [(v, s) for s, v in ceil.items() if start <= s < end]
        m = max(inside)[1] if inside else (start + end) // 2
        return m, m - LEAD_S
    if qid == "jump":
        m = start + ask.JUMP_QUIET_S                # the answer starts the quiet stretch before the rise
        return m, max(start, m - ask.JUMP_QUIET_S + 2)
    if qid == "bass":
        return start, start - LEAD_S
    return (start + end) // 2, None


def stops(answers, levels_of, dur_of, total=TOUR_S):
    """The tour from Ask's answers: [{"q", "label", "what", "tid", "title", "year", "release", "start", "end", "cue",
    "text", "source"}]. `levels_of(tid)` gives a film's levels (or None), `dur_of(tid)` its running time (or None)."""
    by = {q["id"]: q for q in answers["questions"]}
    used, out, secs = set(), [], 0
    for qid in ORDER:
        q = by.get(qid)
        if not q:
            continue
        pool = list(q.get("films") or []) + list(q.get("rendered") or []) + list(q.get("shelf") or [])
        item = next((x for x in pool if x["tid"] not in used and x.get("release")), None)
        if not item:
            continue
        m, cue_at = moment(qid, item, levels_of(item["tid"]) if q.get("needs") == "sound" else None)
        before, after = CUT[qid]
        dur = dur_of(item["tid"])
        a = max(0, m - before)
        b = m + after if not dur else min(m + after, int(dur) - 1)
        if b - a < 10:
            continue
        if secs + (b - a) > total and out:
            break
        used.add(item["tid"])
        secs += b - a
        out.append({"q": qid, "label": q["label"], "what": WHAT[qid], "tid": item["tid"], "title": item["title"], "year": item.get("year"),
                    "release": item["release"], "start": a, "end": b, "moment": m, "text": item.get("text"),
                    "source": item.get("source") or ("picture" if q.get("needs") == "picture" else "recorded"),
                    "cue": {"at": cue_at, "text": CUES[qid]} if cue_at is not None and qid in CUES and a <= cue_at < b else None})
    for n, s in enumerate(out, 1):
        year = f" ({s['year']})" if s.get("year") else ""
        s["n"] = n
        s["card"] = f"{n} of {len(out)}  ·  {s['title']}{year}  ·  {s['label']}"
    return out


def build(cat):
    """The tour for this library now: {"stops", "secs", "have"} (have: what Ask could look at)."""
    a = cat.asker.answers()
    data_dir = cat.cfg["data_dir"]

    def levels_of(tid):
        t = cat.titles.get(tid)
        return render.levels_for(data_dir, cat.score_key(t))[0] if t else None

    def dur_of(tid):
        t = cat.titles.get(tid) or {}
        r = next((x for x in t.get("releases") or [] if not x.get("disc") and not x.get("is3d")), None) or {}
        return r.get("dur") or ((t.get("meta") or {}).get("runtime") or 0) * 60 or None
    try:
        total = max(60, int(float(cat.cfg.get("tour_s") or TOUR_S)))
    except (TypeError, ValueError):
        total = TOUR_S
    out = stops(a, levels_of, dur_of, total)
    return {"stops": out, "secs": sum(s["end"] - s["start"] for s in out), "have": a["have"], "cap": total}


def cues(stops_, path_of):
    """The player's timed captions: {file path: [{"at", "text", "ms"}]}, for the stops whose file is known."""
    out = {}
    for s in stops_:
        p = path_of(s)
        if p and s.get("cue"):
            out.setdefault(p, []).append({"at": s["cue"]["at"], "text": s["cue"]["text"], "ms": CUE_MS})
    return out
