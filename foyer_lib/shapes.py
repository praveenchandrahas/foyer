"""Story shapes (docs/HANDOVER.md, section 8). Two things so far.

The arcs every film has: its look (brightness, colourfulness, from the picture lane) and, where it has a sound lane
(recorded or rendered), its loudness, each as POINTS values from the first frame to the start of the end credits, kept
in shapes/<film>.json in the data folder. And the library's average film: every film's arc made relative to its own
average (z-scores), then averaged over the library, against the four acts of Cutting's "Narrative theory and the dynamics
of popular movies" (2016, doi:10.3758/s13423-016-1051-4): equal quarters, setup, complication, development and climax.

And their first step towards the story: what each film has to read. The dialogue
comes from the author's own copies first, a subtitle file beside the film, then a text track inside it, so this counts,
for the films that have thumbnails (the ones every arc can be drawn for): how many have a subtitle file beside them, how
many a text track inside, and how many neither. Picture subtitles (PGS, VobSub) can't be read as text and count as
neither."""
import json
import math
import os
import re
import statistics

import time

from . import playlog, render, score

KINDS = ("film", "concert")
POINTS = 100
ACTS = ("Setup", "Complication", "Development", "Climax")
QUIET_DB = -70.0                    # a second quieter than this counts as this: silence mustn't swamp the average
MIN_FILMS = 5                       # an average of fewer films than this isn't drawn


def resample(vals, n=POINTS):
    """vals (numbers or None, evenly spaced) as n values: the mean of each of n equal stretches. A stretch nothing was
    measured in takes the value between its neighbours; [] when nothing was measured at all."""
    m = len(vals)
    if not m or all(v is None for v in vals):
        return []
    out = []
    for i in range(n):
        a, b = i * m / n, (i + 1) * m / n
        got = [vals[j] for j in range(int(a), min(m, max(int(a) + 1, math.ceil(b)))) if vals[j] is not None]
        out.append(sum(got) / len(got) if got else None)
    known = [i for i, v in enumerate(out) if v is not None]
    for i, v in enumerate(out):
        if v is None:
            lo = max((k for k in known if k < i), default=None)
            hi = min((k for k in known if k > i), default=None)
            if lo is None or hi is None:
                out[i] = out[hi if lo is None else lo]
            else:
                out[i] = out[lo] + (out[hi] - out[lo]) * (i - lo) / (hi - lo)
    return out


def zscores(vals):
    """Each value as how far it is from the film's own average, in the film's own standard deviations."""
    if not vals:
        return []
    mean = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
    return [0.0 if sd < 1e-9 else (v - mean) / sd for v in vals]


def smooth(vals, w):
    """A moving average over w points each side (fewer at the ends)."""
    n = len(vals)
    return [sum(vals[max(0, i - w):i + w + 1]) / (min(n, i + w + 1) - max(0, i - w)) for i in range(n)]


def _template(fn):
    return zscores([fn((i + 0.5) / POINTS) for i in range(POINTS)])


# The six shapes of Reagan et al., "The emotional arcs of stories are dominated by six basic shapes" (EPJ Data Science
# 2016, doi:10.1140/epjds/s13688-016-0093-1), as curves over the film: one rise or fall, two, or three.
SHAPES = {
    "rags": ("Rags to riches", "a rise", _template(lambda x: -math.cos(math.pi * x))),
    "tragedy": ("Riches to rags", "a fall", _template(lambda x: math.cos(math.pi * x))),
    "hole": ("Man in a hole", "a fall, then a rise", _template(lambda x: math.cos(2 * math.pi * x))),
    "icarus": ("Icarus", "a rise, then a fall", _template(lambda x: -math.cos(2 * math.pi * x))),
    "cinderella": ("Cinderella", "a rise, a fall, a rise", _template(lambda x: -math.cos(3 * math.pi * x))),
    "oedipus": ("Oedipus", "a fall, a rise, a fall", _template(lambda x: math.cos(3 * math.pi * x))),
}
BAND = 8                            # dynamic time warping may shift a point this far (of POINTS)
CLEAR = 0.9                         # a shape is named when it is this much nearer than the next one (ratio of distances)
SMOOTH = 5                          # the feeling arc is smoothed over this many points each side before it is named


def dtw(a, b, band=BAND):
    """The dynamic-time-warping distance of two arcs of equal length: the root of the mean squared difference along the
    best path that never strays more than `band` points from the diagonal."""
    n, inf = len(a), float("inf")
    prev = [inf] * (n + 1)
    prev[0] = 0.0
    for i in range(1, n + 1):
        cur = [inf] * (n + 1)
        for j in range(max(1, i - band), min(n, i + band) + 1):
            d = (a[i - 1] - b[j - 1]) ** 2
            cur[j] = d + min(prev[j], prev[j - 1], cur[j - 1])
        prev = cur
    return math.sqrt(prev[n] / n)


def name_shape(arc):
    """{"id", "name", "how", "clear", "near": [[id, distance] best first]} for an arc of POINTS values: the nearest of
    the six shapes, and whether it is clearly nearer than the next (else the film has "no clear shape")."""
    z = zscores(smooth(arc, SMOOTH))
    near = sorted(([k, round(dtw(z, t[2]), 4)] for k, t in SHAPES.items()), key=lambda x: x[1])
    best, second = near[0], near[1]
    clear = second[1] > 0 and best[1] / second[1] <= CLEAR
    return {"id": best[0] if clear else None, "name": SHAPES[best[0]][0] if clear else "No clear shape",
            "how": SHAPES[best[0]][1] if clear else None, "clear": clear, "near": near}


TENSE = re.compile(r"\b(tense|suspense\w*|ominous|menacing|forebod\w*|eerie|dramatic|scream\w*|shriek\w*|yell\w*|shout\w*|grunt\w*"
                   r"|gunshots?|gunfire|gun (?:cocks|clicks)|explo(?:sion|sions|des|ding)|blasts?|sirens?|alarms?|growl\w*|roar\w*"
                   r"|snarl\w*|screech\w*|crash\w*|panting)\b")
TENSE_MIN = 20                      # fewer tense cues than this in a film's subtitles: too few to draw or compare


def tense_counts(cues, secs, n=POINTS):
    """How many of the subtitles' sound and music cues in each of n equal slices of `secs` are tense ones ([tense music],
    [screaming], [gunfire], [explosion], [sirens wailing], ...): [count, ...]."""
    out = [0] * n
    for c in cues or []:
        at = float(c.get("at") or 0)
        if 0 <= at < secs and any(TENSE.search(s.lower()) for s in (c.get("sounds") or []) + (c.get("music") or [])):
            out[min(n - 1, int(at / secs * n))] += 1
    return out


WATCHED_S = 20 * 60                 # a sitting this long with a film counts as an evening with it
NIGHT_FROM_H = 5                    # a sitting that starts before 5 in the morning belongs to the night before

OSD_RES = (1280, 720)               # the overlay's own coordinates; mpv scales them to the picture
OSD_BOX = (150, 495, 1130, 690)     # left, top, right, bottom: across the lower part of the picture
OSD_S = 8                           # seconds it stays


def _ass(text):
    return str(text).replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def osd(arc, at=None, turns=None, label=""):
    """ASS events (for mpv's osd-overlay, at OSD_RES) drawing a film's arc across the lower part of the picture: a dark
    box, the line, a yellow marker at `at` (the share of the way to the credits, or None), and the turning points
    numbered on the line (turns: [slice, ...] in order)."""
    l, t, r, b = OSD_BOX
    pl, pt, pr, pb = l + 20, t + 40, r - 20, b - 15
    lo, hi = min(arc), max(arc)
    n = len(arc)
    x = lambda i: pl + (pr - pl) * i / max(1, n - 1)
    y = lambda v: (pt + pb) / 2 if hi - lo < 1e-9 else pb - (pb - pt) * (v - lo) / (hi - lo)
    f = lambda v: f"{v:.0f}"
    head = "{\\an7\\pos(0,0)\\bord0\\shad0\\p1"
    ev = [head + f"\\1c&H000000&\\1a&H50&}}m {l} {t} l {r} {t} l {r} {b} l {l} {b}{{\\p0}}",
          f"{{\\an7\\pos({l + 18},{t + 8})\\fs24\\bord1.5\\shad0\\1c&HFFFFFF&\\3c&H000000&}}{_ass(label)}"]
    quads = []                                                  # each step a quad as wide across as along: steep ones too
    for i in range(n - 1):
        x0, y0, x1, y1 = x(i), y(arc[i]), x(i + 1), y(arc[i + 1])
        d = math.hypot(x1 - x0, y1 - y0) or 1
        nx, ny = -(y1 - y0) / d * 2, (x1 - x0) / d * 2
        quads.append(f"m {f(x0 + nx)} {f(y0 + ny)} l {f(x1 + nx)} {f(y1 + ny)} {f(x1 - nx)} {f(y1 - ny)} {f(x0 - nx)} {f(y0 - ny)}")
    ev.append(head + "\\1c&HFFFFFF&\\1a&H00&}" + " ".join(quads) + "{\\p0}")
    for k, s in enumerate(turns or []):
        if 0 <= s < n:
            cx, cy = x(s), y(arc[s])
            ev.append(head + f"\\1c&HFFC040&}}m {f(cx)} {f(cy - 7)} l {f(cx + 7)} {f(cy)} l {f(cx)} {f(cy + 7)} l {f(cx - 7)} {f(cy)}{{\\p0}}")
            ev.append(f"{{\\an2\\pos({f(cx)},{f(cy - 9)})\\fs20\\bord1.5\\shad0\\1c&HFFC040&\\3c&H000000&}}{k + 1}")
    if at is not None:
        mx = pl + (pr - pl) * min(1.0, max(0.0, at))
        ev.append(head + f"\\1c&H00E0FF&}}m {f(mx - 1.5)} {pt - 6} l {f(mx + 1.5)} {pt - 6} l {f(mx + 1.5)} {pb + 4} l {f(mx - 1.5)} {pb + 4}{{\\p0}}")
        ev.append(f"{{\\an2\\pos({f(mx)},{pt - 8})\\fs18\\bord1.5\\shad0\\1c&H00E0FF&\\3c&H000000&}}now")
    return "\n".join(ev)


def loudness(s, end):
    """A score's (or rendered levels') loudness per second up to `end` seconds: dB of the power summed over the
    speakers, None for a second nothing was measured in."""
    out = [None] * int(end)
    for k, row in (s.get("rows") or {}).items():
        sec, vals = int(k), row.get("r")
        if 0 <= sec < len(out) and vals:
            p = sum(10 ** (v / 10) for v in vals if v is not None)
            out[sec] = max(QUIET_DB, 10 * math.log10(p)) if p > 0 else QUIET_DB
    return out
BESIDE = (".srt", ".ass", ".ssa", ".vtt")
ENGLISH = ("en", "eng", "english")
CROWDED = 40                        # a folder with more files than this is shared by many films: go by the name


def beside(path, listdir=os.listdir):
    """The subtitle files beside a film: the same name with any suffix (Film.srt, Film.en.sdh.srt), anything in a
    Subs folder next to it, and, when the film has its folder to itself, any subtitle file there."""
    d, stem = os.path.dirname(path), os.path.splitext(os.path.basename(path))[0]
    try:
        names = sorted(listdir(d))
    except OSError:
        return []
    alone = len(names) <= CROWDED and sum(1 for n in names if n.lower().endswith((".mkv", ".mp4", ".m2ts", ".avi", ".mov"))) <= 1
    out = [os.path.join(d, n) for n in names if n.lower().endswith(BESIDE) and (alone or n.startswith(stem + "."))]
    for sub in (n for n in names if n.lower() in ("subs", "subtitles")):
        try:
            more = sorted(listdir(os.path.join(d, sub)))
        except OSError:
            continue
        out += [os.path.join(d, sub, n) for n in more if n.lower().endswith(BESIDE) and (alone or n.startswith(stem))]
    return out


def english(lang, name=""):
    """Is this track or file English? A file says so in its name (Film.en.srt, Film.eng.sdh.srt); one that names no
    language is taken as English, as a lone Film.srt usually is."""
    if lang:
        return str(lang).lower() in ENGLISH
    words = [w for w in re.split(r"[._ -]+", name.lower())[-4:-1]]
    langs = [w for w in words if w in ENGLISH]
    other = [w for w in words if re.fullmatch(r"[a-z]{2,3}", w) and w not in ENGLISH and w not in ("sdh", "cc", "hi", "srt")]
    return bool(langs) or not other


def usable(sub):
    """A track that holds the film's dialogue: not the forced one (only the foreign lines) and not a commentary's."""
    title = (sub.get("title") or "").lower()
    return not sub.get("forced") and "forced" not in title and "comment" not in title


class Shapes:
    def __init__(self, cfg, cat):
        self.cfg, self.cat = cfg, cat
        self.dir = os.path.join(cfg.get("data_dir") or "", "shapes")
        self._mem = {}                              # key -> (what it was made from, arcs)

    # ------------------------------------------------------------ one film's arcs
    def path(self, key):
        return os.path.join(self.dir, score.safe(key) + ".json")

    def arcs(self, t):
        """{"points", "upto", "secs", "bright", "colour", "loud", "sound"} for a film with a picture lane, or None.
        loud is None without a sound lane; sound says where it came from ("recorded" or "rendered"). Worked out again
        only when the picture lane, the credits or the sound it was made from have changed."""
        cat, key = self.cat, self.cat.score_key(t)
        pic = cat.lane.get(key)
        if not pic or not pic.get("rows"):
            return None
        rows, iv = pic["rows"], float(pic.get("interval") or 20)
        upto = cat.credits_index(key, pic)
        smt = []
        for sp in (score.path(cat.cfg["data_dir"], key), render.path(cat.cfg["data_dir"], key)):
            try:
                smt.append(os.path.getmtime(sp))
            except OSError:
                smt.append(None)
        fa = cat.finder.arcs(key) if getattr(cat, "finder", None) and hasattr(cat.finder, "arcs") else None
        sig = [pic.get("made"), len(rows), upto, smt, bool(fa)]
        hit = self._mem.get(key)
        if hit and hit[0] == sig:
            return hit[1]
        try:
            with open(self.path(key)) as f:
                j = json.load(f)
            if j.get("from") == sig and j.get("points") == POINTS and j.get("v") == 2:
                self._mem[key] = (sig, j)
                return j
        except (OSError, ValueError):
            pass
        body = rows[:upto]
        out = {"v": 2, "from": sig, "points": POINTS, "upto": upto, "secs": round(upto * iv),
               "bright": [round(v, 1) for v in resample([r[3] if r else None for r in body])],
               "colour": [round(v, 1) for v in resample([r[4] if r else None for r in body])], "loud": None, "sound": None}
        if not out["bright"]:
            return None
        if any(smt):
            s, source = render.levels_for(cat.cfg["data_dir"], key)
            loud = loudness(s, upto * iv) if s else []
            if loud and sum(1 for v in loud if v is not None) >= 0.5 * len(loud):      # a film half heard has no arc
                out["loud"], out["sound"] = [round(v, 1) for v in resample(loud)], source
        out.update(pace=None, feeling=None, shape=None)
        if fa and abs(len(fa.get("feeling") or []) - len(rows)) <= 2:        # the same thumbnails, give or take the last one
            out["pace"] = [round(v, 4) for v in resample(fa["pace"][:upto])] or None
            out["feeling"] = [round(v, 4) for v in resample(fa["feeling"][:upto])] or None
            if out["feeling"]:
                out["shape"] = name_shape(out["feeling"])
        # tension: louder, darker and faster-cutting than the film's own average, of whichever of the three it has
        parts = [("loud", out["loud"], 1), ("dark", out["bright"], -1), ("pace", out["pace"], 1)]
        have = [(k, zscores(v), sign) for k, v, sign in parts if v]
        out["tension"] = [round(sum(sign * z[i] for _, z, sign in have) / len(have), 3) for i in range(POINTS)]
        out["tension_of"] = [k for k, _, _ in have]
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(self.path(key) + ".tmp", "w") as f:
                json.dump(out, f, separators=(",", ":"))
            os.replace(self.path(key) + ".tmp", self.path(key))
        except OSError:
            pass                                    # it is worked out again next time
        self._mem[key] = (sig, out)
        return out

    # ------------------------------------------------------------ the library by shape
    def story(self, t):
        """The film's story as read (story.py), when it was read from the inputs it has now: {"arc", "turning_points",
        "main_character", "reader", "date", "shape"}; else None."""
        st = getattr(self.cat, "story", None)
        s = st.get(self.cat.score_key(t)) if st else None
        if not s or not s.get("current") or len(s.get("arc") or []) != POINTS:
            return None
        return {k: s[k] for k in ("arc", "turning_points", "main_character", "reader", "date")} | {"shape": name_shape(s["arc"])}

    def feeling(self, t, a=None):
        """(the film's feeling arc, its shape, where it comes from: "story" or "picture"), or None. The story's, as read
        from the dialogue and plot, where there is one; else the picture's (how the thumbnails look)."""
        s = self.story(t)
        if s:
            return s["arc"], s["shape"], "story"
        a = a or self.arcs(t)
        if a and a.get("feeling"):
            return a["feeling"], a.get("shape") or {}, "picture"
        return None

    def for_title(self, tid):
        """What the film's page draws: its arcs, its shape, and the five films shaped most like it; None without arcs.
        With a story read, "story" holds it, "shape" is the story's and "picture_shape" the picture's."""
        t = self.cat.titles.get(tid)
        a = self.arcs(t) if t and t.get("kind") == "film" else None
        if not a:
            return None
        out = {k: a.get(k) for k in ("points", "secs", "bright", "colour", "loud", "sound", "pace", "feeling", "tension", "tension_of", "shape")}
        out["story"] = self.story(t)
        out["tension_cues"] = self.tension_cues(t, a)
        if out["story"]:
            out["picture_shape"], out["shape"] = out["shape"], out["story"]["shape"]
        out["like"] = self.like(t) if self.feeling(t, a) else []
        return out

    def tension_cues(self, t, a=None):
        """A second opinion on the tension arc from the subtitles' tense cues: {"counts": per point, "n": all of them,
        "r": how closely they move with the tension arc (correlation, both smoothed), or None}; None when the film's
        subtitles have fewer than TENSE_MIN. Reported beside the arc, never mixed into it."""
        subs = getattr(self.cat, "subs", None)
        a = a or self.arcs(t)
        if not (subs and a and a.get("secs") and a.get("tension")):
            return None
        counts = tense_counts(subs.cues(self.cat.score_key(t)), a["secs"])
        if sum(counts) < TENSE_MIN:
            return None
        x, y = smooth(counts, 2), smooth(a["tension"], 2)
        try:
            r = round(statistics.correlation(x, y), 2)
        except statistics.StatisticsError:                      # one of them doesn't move
            r = None
        return {"counts": counts, "n": sum(counts), "r": r}

    def tension_check(self):
        """How the tension arcs and the tense cues agree across the library: {"films", "median", "above_03", "against",
        "loud": the median where the tension arc has loudness in it, "quiet": where it hasn't (darkness and pace only),
        "by": [{"tid", "title", "r", "n", "loud"}] lowest first}."""
        by = []
        for t, _ in self.films():
            a = self.arcs(t)
            c = self.tension_cues(t, a) if a else None
            if c and c["r"] is not None:
                by.append({"tid": t["id"], "title": (t.get("meta") or {}).get("title") or t.get("title"), "r": c["r"], "n": c["n"],
                           "loud": "loud" in (a.get("tension_of") or [])})
        by.sort(key=lambda b: b["r"])
        med = lambda rs: round(statistics.median(rs), 2) if rs else None
        rs = [b["r"] for b in by]
        return {"films": len(by), "median": med(rs), "above_03": sum(r > 0.3 for r in rs), "against": sum(r < 0 for r in rs),
                "loud": med([b["r"] for b in by if b["loud"]]), "quiet": med([b["r"] for b in by if not b["loud"]]), "by": by}

    def _feelings(self):
        """{title id: (title, smoothed z-scored feeling arc, shape, "story" or "picture")} for every film that has one."""
        out = {}
        for t, _ in self.films():
            f = self.feeling(t)
            if f:
                out[t["id"]] = (t, zscores(smooth(f[0], SMOOTH)), f[1], f[2])
        return out

    def like(self, t, n=5):
        """The n films whose feeling arcs are nearest this one's: [{"tid", "title", "year", "distance", "shape"}]."""
        fs = self._feelings()
        me = fs.get(t["id"])
        if not me:
            return []
        near = sorted(((dtw(me[1], z), o) for tid, (o, z, *_) in fs.items() if tid != t["id"]), key=lambda x: x[0])[:n]
        return [{"tid": o["id"], "title": (o.get("meta") or {}).get("title") or o.get("title"), "year": (o.get("meta") or {}).get("year"),
                 "distance": round(d, 3), "shape": (fs[o["id"]][2] or {}).get("name")} for d, o in near]

    def by_shape(self):
        """The library grouped by shape: [{"id", "name", "how", "films": [{"tid", "title", "year", "distance", "arc"}]}],
        the six shapes in Reagan's order, then the films with no clear shape; within a group the best fit first."""
        groups = {k: [] for k in list(SHAPES) + [None]}
        waiting, read = 0, 0
        for t, _ in self.films():
            a = self.arcs(t)
            if not a:
                continue
            f = self.feeling(t, a)
            if not f or not f[1]:
                waiting += 1
                continue
            arc, sh, src = f
            read += src == "story"
            m = t.get("meta") or {}
            groups[sh["id"]].append({"tid": t["id"], "title": m.get("title") or t.get("title"), "year": m.get("year"), "distance": sh["near"][0][1],
                                     "nearest": SHAPES[sh["near"][0][0]][0], "arc": [round(v, 2) for v in zscores(smooth(arc, SMOOTH))], "from": src})
        out = []
        for k, films in groups.items():
            films.sort(key=lambda f: f["distance"])
            out.append({"id": k, "name": SHAPES[k][0] if k else "No clear shape", "how": SHAPES[k][1] if k else "two shapes fit about as well",
                        "template": [round(v, 2) for v in SHAPES[k][2]] if k else None, "films": films})
        return {"points": POINTS, "shapes": out, "waiting": waiting, "read": read}

    # ------------------------------------------------------------ evenings
    def watched(self):
        """[(title id, when)] for each film watched: the play log's sittings of WATCHED_S or more, and before the log
        began, the watch history's films marked watched (the day each was last touched)."""
        log = playlog.read(self.cat.cfg["data_dir"])
        out = [(r["id"], r["at"]) for r in log if r.get("id") and not r.get("scene") and r["secs"] >= WATCHED_S]
        began = log[0]["at"] if log else None
        for path, h in self.cat.store.history().items():
            tid, at = (self.cat.by_path.get(path) or {}).get("id"), h.get("updated") or 0
            if tid and h.get("watched") and at and not (began and at >= began):
                out.append((tid, at))
        return out

    def evening(self, shape):
        """The film for an evening of this shape: of the films that have it, the one not watched for longest (never
        watched first), the best fit among equals. {"tid", "title", "shape", "watched"}; ValueError when there's none."""
        g = next((g for g in self.by_shape()["shapes"] if shape and g["id"] == shape), None)
        if not g or not g["films"]:
            raise ValueError("no film in the library has that shape")
        seen = {}
        for tid, at in self.watched():
            seen[tid] = max(seen.get(tid, 0), at)
        f = min(enumerate(g["films"]), key=lambda kf: (seen.get(kf[1]["tid"], 0), kf[0]))[1]
        return {"tid": f["tid"], "title": f["title"], "shape": g["name"], "watched": seen.get(f["tid"])}

    def nights(self):
        """The shapes of the films watched, by night of the week: {"rows": [{"id", "name", "nights": [Monday ..
        Sunday]}] for the shapes watched, "films": evenings counted, "without": evenings with a film that has no shape
        yet, or is no longer in the library}. A film watched twice in one night counts once; demos and episodes don't count."""
        evenings = {}
        for tid, at in self.watched():
            lt = time.localtime(at - NIGHT_FROM_H * 3600)
            evenings[(tid, time.strftime("%Y-%m-%d", lt))] = lt.tm_wday
        rows = {k: [0] * 7 for k in list(SHAPES) + [None]}
        without = 0
        for (tid, _), wd in evenings.items():
            t = self.cat.titles.get(tid)
            if t and t["kind"] not in KINDS:                    # a demo or an episode: not an evening's film
                continue
            f = self.feeling(t) if t else None
            if not f or not f[1]:
                without += 1
                continue
            rows[f[1]["id"]][wd] += 1
        return {"rows": [{"id": k, "name": SHAPES[k][0] if k else "No clear shape", "nights": v} for k, v in rows.items() if any(v)],
                "films": sum(sum(v) for v in rows.values()), "without": without}

    # ------------------------------------------------------------ the library's average film
    def average(self):
        """The average film: per arc, the mean and the spread (standard deviation) of the films' z-scores at each of
        POINTS points, the mean of each of the four acts, and how many films it is made of."""
        per = {"bright": [], "colour": [], "loud": []}
        for t, _ in self.films():
            a = self.arcs(t)
            if not a:
                continue
            for k in per:
                if a.get(k):
                    per[k].append(zscores(a[k]))
        out = {"points": POINTS, "acts": list(ACTS), "films": len(per["bright"]), "arcs": {}}
        q = POINTS // 4
        for k, zs in per.items():
            n = len(zs)
            if n < MIN_FILMS:
                out["arcs"][k] = {"films": n}
                continue
            mean = [sum(z[i] for z in zs) / n for i in range(POINTS)]
            sd = [math.sqrt(sum((z[i] - mean[i]) ** 2 for z in zs) / n) for i in range(POINTS)]
            acts = [sum(mean[i * q:(i + 1) * q]) / q for i in range(4)]
            middle, last = (acts[1] + acts[2]) / 2, acts[3]
            # how many films, each on its own, do what the average does: lower in the middle half than in the first
            # quarter, and higher in the last quarter than in the middle half
            dips = sum(1 for z in zs if sum(z[q:3 * q]) / (2 * q) < sum(z[:q]) / q)
            rises = sum(1 for z in zs if sum(z[3 * q:]) / q > sum(z[q:3 * q]) / (2 * q))
            out["arcs"][k] = {"films": n, "mean": [round(v, 3) for v in mean], "sd": [round(v, 3) for v in sd],
                              "acts": [round(v, 3) for v in acts], "middle": round(middle, 3), "last": round(last, 3),
                              "dips": dips, "rises": rises}
        return out

    def films(self):
        """[(title, the copy its thumbnails are of)] for every film with a picture lane."""
        out = []
        for t in list(self.cat.titles.values()):
            if t["kind"] not in KINDS or not self.cat.lane.get(self.cat.score_key(t)):
                continue
            src = self.cat.lane.source(t)
            if src:
                out.append((t, src[0]))
        return out

    def subtitles(self, t, r):
        """What this film has to read: {"beside": [paths], "inside": [text tracks], "pictures": n, "read": bool, "from"}.
        "from" is where the dialogue would come from: "beside", "inside", or None."""
        files = beside(r["path"])
        p = self.cat.prober.get(r) or {}
        subs = p.get("subs") or []
        known = bool(p.get("ok")) and all("codec" in s for s in subs)
        inside = [s for s in subs if s.get("text") and usable(s)]
        eng_files = [f for f in files if english(None, os.path.basename(f))]
        eng_inside = [s for s in inside if english(s.get("lang"))]
        return {"beside": files, "inside": inside, "pictures": sum(1 for s in subs if "codec" in s and not s.get("text")), "read": known,
                "from": "beside" if files else ("inside" if inside else None),
                "english": bool(eng_files or (not files and eng_inside)),
                "sdh": any("sdh" in os.path.basename(f).lower() for f in eng_files) or any(s.get("sdh") for s in eng_inside)}

    def count(self):
        """The three numbers, and what stands behind them. Copies read before subtitle codecs were kept are queued to be
        read again (their tracks only); until that is done they are counted as "unread", not as having nothing."""
        films = self.films()
        self.cat.prober.want([r for _, r in films], front=True, subs=True)
        out = {"films": len(films), "beside": 0, "inside": 0, "neither": 0, "unread": 0, "pictures_only": 0, "english": 0, "sdh": 0,
               "codecs": {}, "without": []}
        for t, r in films:
            s = self.subtitles(t, r)
            title = (t.get("meta") or {}).get("title") or t.get("title")
            if s["from"] == "beside":
                out["beside"] += 1
            elif not s["read"]:
                out["unread"] += 1
                continue
            elif s["from"] == "inside":
                out["inside"] += 1
            else:
                out["neither"] += 1
                out["pictures_only"] += bool(s["pictures"])
                out["without"].append(title)
            out["english"] += bool(s["from"] and s["english"])
            out["sdh"] += bool(s["from"] and s["sdh"])
            for sub in (self.cat.prober.get(r) or {}).get("subs") or []:
                if sub.get("codec"):
                    out["codecs"][sub["codec"]] = out["codecs"].get(sub["codec"], 0) + 1
        out["without"].sort()
        return out
