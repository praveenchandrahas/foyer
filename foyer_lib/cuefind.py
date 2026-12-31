"""Find a sound, the text side: a description searched in the films' subtitle cues. SDH subtitles say what is heard
([thunder rumbles], [choir singing], [helicopter approaching]); a search for "thunder" finds those moments. Only sound
and music cues are searched, never what is said or sung. Standard library only.

A cue matches when it has every word of the description (by stem: "explosions" finds "explosion"). When no cue has all
of them, the answer is the cues with the rarest of them, and it says so (weak), as Find a scene does for a poor match:
"heavy rain" with no heavy rain in the library finds the rain (1 cue in the 36 films' files), not "heavy footsteps".
Cues of one film less than FOLD_S apart are one moment, which starts LEAD_S before its first cue. Moments with more
matching cues come first, at most PER_FILM from one film. CLAP's answers (handover §8, Part 5) join these once CLAP
runs; each answer says where it came from."""
import re
import time

from . import mood as moodlib

FOLD_S = 60                 # matching cues of one film this close together are one moment
LEAD_S = 4                  # a moment starts this long before its first cue
LEN_S = 30                  # and lasts at least this long
MAX_S = 90                  # at most this long
PER_FILM = 3
LIMIT = 30


def words_of(text):
    """The stems a description asks for, without the little words (mood.STOP)."""
    return [moodlib.stem(w) for w in re.findall(r"[a-z]+", (text or "").lower()) if w not in moodlib.STOP and len(w) >= 3]


def matches(heard, want, weight=None):
    """[(at, text, score)] for one film's mood.heard(): cues with at least one word of want, scored by the weight of the
    words they have (1 each without weights)."""
    out = []
    for at, text, st in (heard or {}).get("cues", []):
        n = sum((weight or {}).get(w, 1) for w in want if w in st)
        if n:
            out.append((at, text, n))
    return out


def fold(hits):
    """One film's matching cues, in time order, as moments: [{"at", "to", "cues": [distinct texts], "n"}]."""
    out = []
    for at, text, _ in sorted(hits):
        if out and at - out[-1]["to"] < FOLD_S:
            m = out[-1]
            m["to"], m["n"] = at, m["n"] + 1
            if text not in m["cues"]:
                m["cues"].append(text)
        else:
            out.append({"at": at, "to": at, "cues": [text], "n": 1})
    return out


def find(cat, text, limit=LIMIT):
    """{"query", "moments", "films", "weak", "secs", "source": "subtitles"}. A moment: {"tid", "title", "year", "release",
    "at", "start", "end", "cue", "cues", "n", "source": "subtitles"}."""
    t0 = time.monotonic()
    want = list(dict.fromkeys(words_of(text)))
    out = {"query": text, "moments": [], "films": 0, "weak": False, "source": "subtitles"}
    if not want:
        out["secs"] = 0
        return out
    films = []
    for t in list(cat.titles.values()):
        if t.get("kind") in ("film", "concert"):
            key = cat.score_key(t)
            h = cat.subs.heard(key)
            if h is not None:
                films.append((t, key, h))
    out["films"] = len(films)
    full = [(t, key, [x for x in matches(h, want) if x[2] == len(want)]) for t, key, h in films]
    found = [f for f in full if f[2]]
    if not found:                   # nothing has every word: the rarest words decide
        df = {w: sum(h["stems"].get(w, 0) for _, _, h in films) for w in want}
        weight = {w: 1 / (1 + df[w]) for w in want}
        part = [(t, key, matches(h, want, weight)) for t, key, h in films]
        best = max((n for _, _, hits in part for _, _, n in hits), default=0)
        found = [(t, key, [x for x in hits if x[2] >= best * 0.999]) for t, key, hits in part]
        found = [f for f in found if f[2]]
        out["weak"] = bool(found)
    moments = []
    for t, key, hits in found:
        m = t.get("meta") or {}
        e = cat.finder.index["films"].get(key) if getattr(cat, "finder", None) else None
        rel = (e or {}).get("release") or next((r["id"] for r in t.get("releases") or [] if not r.get("disc") and not r.get("is3d")), None)
        for x in fold(hits):
            start = max(0, int(x["at"]) - LEAD_S)
            moments.append({"tid": t["id"], "title": m.get("title") or t.get("title"), "year": m.get("year"), "release": rel,
                            "at": int(x["at"]), "start": start, "end": start + min(MAX_S, max(LEN_S, int(x["to"] - x["at"]) + 2 * LEAD_S)),
                            "cue": x["cues"][0], "cues": x["cues"][:3], "n": x["n"], "source": "subtitles"})
    moments.sort(key=lambda x: (-x["n"], x["title"] or "", x["at"]))
    per, kept = {}, []
    for x in moments:
        if per.get(x["tid"], 0) < PER_FILM:
            per[x["tid"]] = per.get(x["tid"], 0) + 1
            kept.append(x)
    out["moments"] = kept[:limit]
    out["secs"] = round(time.monotonic() - t0, 3)
    return out
