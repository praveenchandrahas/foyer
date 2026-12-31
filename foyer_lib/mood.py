"""A mood for tonight: films, not moments, for a description ("something cosy and rainy", "big and colourful, under 2
hours"). Scene search's helper gives each film's likeness to the words: the mean of its best 5% of thumbnails, so one
matching scene doesn't decide it. Here, standard library only, that is folded together with what the words ask of the
picture lane (bright, dark, colourful, grey) and of the running time ("under 2 hours", "short"), and the answer is ranked.

Each part is a film's place among the films looked at (0 for the least, 1 for the most), so a likeness of 0.10 and a
brightness of 400 of 1000 can be added: the likeness counts once, and each thing the words ask of the picture half as
much. The score arc ("tense", "warm") joins when the audio pass makes it.

What is heard counts too, for films with SDH subtitles: the words of the description are matched against the sound and
music cues the subtitles carry ("rainy" finds [rain pattering]; "cosy" stands for a few sounds, by the short list
SOUNDS_FOR below), and a film's matching cues per hour are its place among the films, at half weight like a trait of
the picture. A film without cues (no SDH subtitles kept yet) is neither for nor against; a film whose cues hold none of
them counts as having none."""
import re
from collections import Counter

SHARE = 0.05                # a film's best 5% of thumbnails
LEAST = 3                   # and at least this many
WHY = 3                     # thumbnails shown for each answer
TRAIT_W = 0.5               # each thing asked of the picture lane, against the likeness's 1
FLAT = 0.02                 # the best film's likeness this little above the middle one's: the pictures can't tell the films apart
SHORT_MIN = 100             # "short", "quick": at most this long

TRAITS = {"bright": ("bright", 1), "brightly": ("bright", 1), "sunny": ("bright", 1), "sunlit": ("bright", 1), "daylight": ("bright", 1),
          "light": ("bright", 1), "dark": ("bright", -1), "darker": ("bright", -1), "gloomy": ("bright", -1), "murky": ("bright", -1),
          "shadowy": ("bright", -1), "colourful": ("colour", 1), "colorful": ("colour", 1), "vivid": ("colour", 1), "vibrant": ("colour", 1),
          "grey": ("colour", -1), "gray": ("colour", -1), "muted": ("colour", -1), "drab": ("colour", -1), "bleak": ("colour", -1)}
RUNTIME = re.compile(r"\b(under|less than|shorter than|below|at most|no more than|within|over|more than|longer than|at least)\s+"
                     r"(?:an?\s+)?(\d+(?:\.\d+)?)?\s*(and a half\s+)?(hours?|hrs?|h|minutes?|mins?|m)\b", re.I)
SHORT = re.compile(r"\b(short|quick)\b", re.I)
HEARD_EXAMPLES = 3          # matching cues shown with an answer
# Words that say nothing about a sound, left out of the matching.
STOP = {"a", "an", "the", "and", "or", "but", "with", "without", "something", "some", "any", "film", "films", "movie", "movies", "for",
        "of", "in", "on", "at", "to", "me", "i", "we", "us", "want", "mood", "night", "tonight", "evening", "big", "little", "very",
        "really", "lots", "lot", "full", "kind", "sort", "like", "feel", "feeling", "not", "too", "that", "this", "is", "are", "be",
        "good", "great", "nice", "one", "watch", "see", "under", "over", "hours", "hour", "minutes", "short", "quick", "long", "lots", "plenty"}
# A few descriptions of an evening, and the cues that stand for them: kept short, and only what subtitles say. Tried on
# the first 19 films' cues (31 Dec 2026): "fire" is left out (in SDH it is mostly a gun's: "gunshot fires", "weapon
# firing"), and so are "funny" and "scary" (laughter and screams are in 17 and 18 of the 19 films, so they say little).
SOUNDS_FOR = {"cosy": ("fire crackling", "fireplace", "rain", "kettle"), "cozy": ("fire crackling", "fireplace", "rain", "kettle"),
              "rainy": ("rain", "thunder"), "stormy": ("thunder", "rain", "wind", "storm"), "thunderstorm": ("thunder", "rain", "storm"),
              "snowy": ("wind", "snow"), "explosive": ("explosion", "blast", "boom"), "loud": ("explosion", "gunfire", "roar", "crash"),
              "musical": ("music", "sing", "song"), "war": ("gunfire", "explosion", "artillery"), "battle": ("gunfire", "explosion", "clang", "sword")}


def stem(w):
    """A word cut to what its forms share: "rainy", "rains" -> "rain"; "crackling", "crackle" -> "crackl"."""
    w = re.sub(r"[^a-z]", "", w.lower())
    for suf in ("ing", "ed", "es", "s", "ly", "y", "e"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[:-len(suf)]
    return w


def _phrase(p):
    return tuple(sorted({stem(w) for w in p.split()}))


def heard_stems(text):
    """What a description asks to hear, as groups of stems a cue must all have: its words (not the picture's or the
    clock's) one by one, and for a few of them the sounds that stand for them ("cosy": fire crackling, rain, ...)."""
    out, by_stem = set(), {stem(k): v for k, v in SOUNDS_FOR.items()}
    for w in re.findall(r"[a-z]+", (text or "").lower()):
        if w in STOP or w in TRAITS or len(w) < 3:
            continue
        if stem(w) in by_stem:
            out.update(_phrase(x) for x in by_stem[stem(w)])   # "cosy" is listened for by its sounds, not as a word
        else:
            out.add((stem(w),))
    return out


def heard(cues):
    """What a film's subtitles say is heard: {"stems": Counter (each cue counted once per stem), "cues": [(at, text,
    stems)]}, from the sound and music cues; None when the subtitles carry no sound cues (not SDH)."""
    if not any(c["sounds"] for c in cues):
        return None
    n, out = Counter(), []
    for c in cues:
        for text in c["sounds"] + c["music"]:
            st = {stem(w) for w in re.findall(r"[a-z]+", text.lower()) if len(w) >= 3}
            if st:
                n.update(st)
                out.append((c["at"], text, st))
    return {"stems": n, "cues": out}


def hits(h, stems, minutes):
    """(matching cues per hour, a few of them as [at, text]) for a film's heard(), or (None, []) without cues."""
    if h is None:
        return None, []
    got = [(at, text) for at, text, st in h["cues"] if any(st.issuperset(g) for g in stems)]
    seen, examples = set(), []
    for at, text in got:
        if text not in seen and len(examples) < HEARD_EXAMPLES:
            seen.add(text)
            examples.append([round(at), text])
    return round(len(got) / max(minutes or 120, 30) * 60, 2), examples


def parse(text):
    """{"text": the words for the picture model, "max", "min": minutes or None, "traits": {"bright"|"colour": +1|-1}}."""
    text = " ".join((text or "").split())
    lo = hi = None
    m = RUNTIME.search(text)
    if m:
        n = float(m.group(2) or 1) + (0.5 if m.group(3) else 0)
        mins = n * 60 if m.group(4).lower().startswith("h") else n
        if m.group(1).lower() in ("over", "more than", "longer than", "at least"):
            lo = round(mins)
        else:
            hi = round(mins)
        text = (text[:m.start()] + text[m.end():]).strip(" ,;")
    elif SHORT.search(text):
        hi = SHORT_MIN
    traits = {}
    for w in re.findall(r"[a-z]+", text.lower()):
        if w in TRAITS:
            k, sign = TRAITS[w]
            traits[k] = sign
    words = " ".join(text.split()).strip(" ,;-") or "a film"
    return {"text": words, "max": hi, "min": lo, "traits": traits}


def levels(rows, upto=None):
    """(mean brightness 0..1000, mean colourfulness) of a picture lane's rows before the credits, or None."""
    rows = [r for r in (rows or [])[:upto] if r]
    if not rows:
        return None
    return sum(r[3] for r in rows) / len(rows), sum(r[4] for r in rows) / len(rows)


def places(values):
    """Each value's place among them, 0 (the least) to 1 (the most); ties share their place."""
    if len(values) < 2:
        return [1.0] * len(values)
    order = sorted(values)
    n = len(order) - 1

    def at(v):
        lo = order.index(v)
        hi = len(order) - 1 - order[::-1].index(v)
        return (lo + hi) / 2 / n
    return [at(v) for v in values]


def rank(films, asked):
    """films: [{"key", "likeness", "bright", "colour", ...}] (bright and colour None when the film has no picture lane).
    Adds "score" and "parts" ({"picture", and each trait asked}) to each and returns them best first."""
    if not films:
        return []
    pl = places([f["likeness"] for f in films])
    parts = [{"picture": round(p, 3)} for p in pl]
    for k, sign in asked.items():
        have = [i for i, f in enumerate(films) if f.get(k) is not None]
        pk = places([films[i][k] for i in have])
        got = dict(zip(have, pk))
        for i in range(len(films)):
            v = got.get(i, 0.5)                          # no picture lane: neither for nor against
            parts[i][k] = round(v if sign > 0 else 1 - v, 3)
    for f, p in zip(films, parts):
        w = 1 + TRAIT_W * len(asked)
        f["parts"] = p
        f["score"] = round((p["picture"] + TRAIT_W * sum(v for k, v in p.items() if k != "picture")) / w, 3)
    return sorted(films, key=lambda f: (-f["score"], -f["likeness"]))
