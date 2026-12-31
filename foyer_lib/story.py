"""Story shapes, part 3, step 4: the story, read. Foyer makes a reading packet per film; a reader (a Claude session now,
Gemini later, with the same instructions word for word) answers how things stand for the main character through the
film, and where its five turning points fall; Foyer checks each answer and files it.

  shapes/to-read/<film>.json   a packet: the film's dialogue and sound cues in POINTS equal slices of the time from the
                               first frame to the start of the end credits, its Wikipedia plot when there is one, and
                               its screenplay's scene headings and action, placed on the slices, when one was kept;
  shapes/to-read/HOW-TO-READ.md   the instructions and the exact answer format;
  shapes/read/<film>.json      the reader's answer, written there by the reader;
  shapes/stories.json          the answers that passed the checks, by film.

A packet is made for a film with arcs and a kept subtitle file whose inputs (the subtitle file, the plot's revision,
the screenplay, the film's length before the credits, the instructions' version) differ from those of its filed answer. An answer
counts only for the inputs it was made from: when they change, the film waits to be read again. The turning points
are those of Papalampidi, Keller, Frermann and Lapata, "Movie Plot Analysis via Turning Point Identification" (EMNLP
2019, doi:10.18653/v1/D19-1180)."""
import datetime
import hashlib
import json
import os
import re
import threading

from . import shapes
from .scenesearch import safe

POINTS = shapes.POINTS
READ_V = 1                          # the instructions' version: answers to older ones are read again. The screenplay's
                                    # paragraph (31 Dec) didn't change it: it is about a part only new packets have, and a
                                    # film's packet changes (its inputs) when its screenplay comes
TURNS = (("opportunity", "Opportunity", "the introductory event after the setup that starts the story moving"),
         ("change_of_plans", "Change of plans", "the main goal is defined; the main character's plans change"),
         ("point_of_no_return", "Point of no return", "the main character commits fully to the goal; there's no going back"),
         ("major_setback", "Major setback", "everything falls apart, for the time being or for good"),
         ("climax", "Climax", "the final event of the main story, the moment of resolution"))
MAX_LINE = 160                      # a turning point's line, in characters

HOW_TO = f"""# How to read a film's packet (instructions version {READ_V})

Each `<film>.json` in this folder is one film: its dialogue and sound cues from its subtitles, cut into {POINTS} equal
slices of the time from the first frame to the start of the end credits (`slices[i].lines`, in order, with each
slice's start and end in seconds), and the plot section of its English Wikipedia article (`plot`) when it has one.
Subtitles may lead or lag the picture by a little, and a subtitle file made for another cut may drift by a few slices
towards the end. Square brackets and parentheses in the lines are sound cues (`[thunder rumbles]`, `(GUNSHOTS)`),
names before a colon are who speaks, and `♪` marks music.

When the film's screenplay was found (`script_from` says where), each slice also has `script`: the scene headings and
action of the screenplay's scenes placed in that slice by matching their dialogue to the subtitles (the dialogue
itself is left out: the subtitles have it). A screenplay is a draft: scenes may have been cut, moved or changed for the
film, and scenes without dialogue are placed between their neighbours, so where the two disagree, trust the subtitles.

Read the whole packet, the plot first, then every slice. Then answer two things.

1. **How things stand for the main character, slice by slice.** Name the main character (the one the story follows).
   For each of the {POINTS} slices, give a number from -1 to +1: +1 when things are as good as they get for them in this
   film (safe, winning, together, hopeful), -1 when they are as bad as they get (in danger, losing, alone, in despair),
   0 when neither. Judge from what happens, using the plot to understand the dialogue, not from the tone of single
   words. A slice with no lines takes its value from what is going on around it. Use the whole range: the best moment
   of the film should be near +1 and the worst near -1, unless the film truly never rises or falls far.

2. **The five turning points**, each as the slice number (0 to {POINTS - 1}) where it happens and one line, under
   {MAX_LINE} characters, saying what happens there, in your own words:
""" + "".join(f"   - `{k}`: {name}, {how}.\n" for k, name, how in TURNS) + f"""   They must come in this order, each in a later slice than the one before.

Write the answer to `../read/<film>.json` (the same name as the packet), as JSON, exactly in this form and nothing
else:

```json
{{
  "key": "<the packet's key>",
  "inputs": "<the packet's inputs, copied>",
  "reader": "<who read it: claude:<model id> or gemini:<model id>>",
  "date": "<YYYY-MM-DD>",
  "main_character": "<name>",
  "arc": [<{POINTS} numbers from -1 to 1, one per slice>],
  "turning_points": {{
""" + ",\n".join(f'    "{k}": {{"slice": <0-{POINTS - 1}>, "line": "<what happens>"}}' for k, _, _ in TURNS) + """
  }
}
```

Then run `foyer shapes import`: it checks every answer and files those that pass; it says what's wrong with the rest.
"""


def line(c):
    """A subtitle as the reader sees it: its text as written, cues and all, on one line."""
    return " / ".join(x.strip() for x in (c.get("raw") or "").split("\n") if x.strip())


def slice_lines(cues, secs, n=POINTS):
    """The subtitles cut into n equal slices of `secs` seconds by their start: [[line, ...], ...]. Lines after the
    start of the credits are left out; nothing is moved between slices."""
    out = [[] for _ in range(n)]
    for c in cues:
        at = float(c.get("at") or 0)
        if 0 <= at < secs:
            t = line(c)
            if t:
                out[min(n - 1, int(at / secs * n))].append(t)
    return out


def check(ans, packet):
    """What is wrong with an answer to this packet, as a list of plain sentences; [] when it can be filed."""
    bad = []
    if not isinstance(ans, dict):
        return ["the answer isn't a JSON object"]
    if ans.get("key") != packet.get("key"):
        bad.append(f"its key is {ans.get('key')!r}, not {packet.get('key')!r}")
    if ans.get("inputs") != packet.get("inputs"):
        bad.append("it was made from other inputs than the packet's (the subtitles, plot or instructions changed): read it again")
    if not re.fullmatch(r"(claude|gemini):[\w.\-]+", str(ans.get("reader") or "")):
        bad.append("reader must be claude:<model id> or gemini:<model id>")
    try:
        datetime.date.fromisoformat(str(ans.get("date")))
    except ValueError:
        bad.append("date must be YYYY-MM-DD")
    if not str(ans.get("main_character") or "").strip():
        bad.append("main_character is missing")
    arc = ans.get("arc")
    if not isinstance(arc, list) or len(arc) != POINTS:
        bad.append(f"arc must be a list of {POINTS} numbers")
    elif not all(isinstance(v, (int, float)) and not isinstance(v, bool) and -1 <= v <= 1 for v in arc):
        bad.append("every arc value must be a number from -1 to 1")
    elif max(arc) - min(arc) < 0.2:
        bad.append("the arc hardly moves (less than 0.2 from its lowest to its highest): use the whole range")
    tp = ans.get("turning_points")
    if not isinstance(tp, dict):
        bad.append("turning_points is missing")
    else:
        last = -1
        for k, name, _ in TURNS:
            p = tp.get(k)
            if not isinstance(p, dict) or not isinstance(p.get("slice"), int) or isinstance(p.get("slice"), bool) \
                    or not 0 <= p["slice"] < POINTS:
                bad.append(f"{name}: slice must be a whole number from 0 to {POINTS - 1}")
                continue
            if not str(p.get("line") or "").strip() or len(str(p["line"])) > MAX_LINE:
                bad.append(f"{name}: line must be said, in under {MAX_LINE} characters")
            if p["slice"] <= last:
                bad.append(f"{name} must come in a later slice than the turning point before it")
            last = p["slice"]
    return bad


class Story:
    def __init__(self, cfg, cat):
        self.cfg, self.cat = cfg, cat
        base = os.path.join(cfg.get("data_dir") or "", "shapes")
        self.to_read, self.read, self.path = os.path.join(base, "to-read"), os.path.join(base, "read"), os.path.join(base, "stories.json")
        self.lock = threading.Lock()
        self.filed = self._load()

    def _load(self):
        try:
            with open(self.path) as f:
                j = json.load(f)
            if isinstance(j.get("films"), dict):
                return j
        except (OSError, ValueError):
            pass
        return {"films": {}}

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".tmp", "w") as f:
            json.dump(self.filed, f, indent=1)
        os.replace(self.path + ".tmp", self.path)

    def get(self, key):
        """A film's filed story ({"arc", "turning_points", "main_character", "reader", "date", "current"}), or None.
        current says whether it was made from the inputs the film has now."""
        e = self.filed["films"].get(key)
        if not e:
            return None
        ins = self.inputs_of(key)
        return dict(e, current=bool(ins and ins[0] == e.get("inputs")))

    # ------------------------------------------------------------ packets
    def inputs_of(self, key, t=None):
        """(inputs fingerprint, secs) for a film that can be read now, or None."""
        t = t or next((x for x, _ in self.cat.shapes.films() if self.cat.score_key(x) == key), None)
        if not t:
            return None
        e = self.cat.subs.index["films"].get(key) or {}
        a = self.cat.shapes.arcs(t)
        if not (self.cat.subs.file(key) and a and a.get("secs")):
            return None
        pl = self.cat.plots.get(key) if getattr(self.cat, "plots", None) else None
        sc = self.cat.scripts.get(key) if getattr(self.cat, "scripts", None) else None
        sig = json.dumps([READ_V, POINTS, e.get("file"), e.get("at"), e.get("cues"), a["secs"], pl and pl.get("revid")]
                         + ([sc["url"], sc["at"]] if sc else []))                # a film without one keeps its fingerprint
        return hashlib.sha1(sig.encode()).hexdigest()[:16], a["secs"]

    def packet(self, t):
        """The reading packet of a film, or None when it can't be read yet."""
        key = self.cat.score_key(t)
        ins = self.inputs_of(key, t)
        cues = self.cat.subs.cues(key) if ins else None
        if not cues:
            return None
        sig, secs = ins
        m = t.get("meta") or {}
        pl = self.cat.plots.get(key) if getattr(self.cat, "plots", None) else None
        step = secs / POINTS
        sc = self.cat.scripts.get(key) if getattr(self.cat, "scripts", None) else None
        scenes = self.cat.scripts.scenes(key, cues, secs, POINTS) if sc else None
        out = {"key": key, "inputs": sig, "instructions": READ_V, "title": m.get("title") or t.get("title"), "year": m.get("year"),
                "secs": secs, "points": POINTS,
                "plot": pl["plot"] if pl else None, "plot_from": f"{pl['url']} (revision {pl['revid']}, CC BY-SA)" if pl else None,
                "script_from": f"{sc['site']}: {sc['url']} (holds {sc['overlap']:.0%} of the subtitles' runs of four words)" if scenes else None,
                "slices": [{"i": i, "from": round(i * step), "to": round((i + 1) * step), "lines": ls}
                           for i, ls in enumerate(slice_lines(cues, secs))]}
        if scenes:
            for s, lines in zip(out["slices"], scenes):
                s["script"] = lines
        return out

    def packets(self):
        """Write a packet for every film waiting to be read (and the instructions); take away packets of films whose
        filed story is current. {"written": n, "waiting": n, "read": n, "not_ready": n}."""
        with self.lock:
            os.makedirs(self.to_read, exist_ok=True)
            with open(os.path.join(self.to_read, "HOW-TO-READ.md"), "w") as f:
                f.write(HOW_TO)
            n = {"written": 0, "waiting": 0, "read": 0, "not_ready": 0}
            keep = set()
            for t, _ in self.cat.shapes.films():
                key = self.cat.score_key(t)
                ins = self.inputs_of(key, t)
                if not ins:
                    n["not_ready"] += 1
                    continue
                if (self.filed["films"].get(key) or {}).get("inputs") == ins[0]:
                    n["read"] += 1
                    continue
                n["waiting"] += 1
                p = os.path.join(self.to_read, safe(key) + ".json")
                keep.add(os.path.basename(p))
                try:
                    with open(p) as f:
                        if json.load(f).get("inputs") == ins[0]:
                            continue
                except (OSError, ValueError):
                    pass
                pk = self.packet(t)
                if pk:
                    with open(p + ".tmp", "w") as f:
                        json.dump(pk, f, ensure_ascii=False, indent=1)
                    os.replace(p + ".tmp", p)
                    n["written"] += 1
            for name in os.listdir(self.to_read):
                if name.endswith(".json") and name not in keep:
                    os.remove(os.path.join(self.to_read, name))
            return n

    # ------------------------------------------------------------ answers
    def import_(self):
        """Check every answer in shapes/read/ against its packet and file those that pass. {"filed": [keys],
        "refused": {file: [what's wrong]}}; a filed film's packet is taken away."""
        out = {"filed": [], "refused": {}}
        if not os.path.isdir(self.read):
            return out
        with self.lock:
            for name in sorted(os.listdir(self.read)):
                if not name.endswith(".json"):
                    continue
                pk_path = os.path.join(self.to_read, name)
                try:
                    with open(os.path.join(self.read, name)) as f:
                        ans = json.load(f)
                except (OSError, ValueError) as e:
                    out["refused"][name] = [f"it isn't readable JSON ({type(e).__name__})"]
                    continue
                try:
                    with open(pk_path) as f:
                        pk = json.load(f)
                except (OSError, ValueError):
                    key = ans.get("key") if isinstance(ans, dict) else None
                    filed = (self.filed["films"].get(key) or {}) if key else {}
                    if filed and filed.get("inputs") == ans.get("inputs") and filed.get("date") == ans.get("date"):
                        continue                                    # filed before
                    out["refused"][name] = ["there's no packet waiting for it (run foyer shapes packets)"]
                    continue
                bad = check(ans, pk)
                if bad:
                    out["refused"][name] = bad
                    continue
                self.filed["films"][pk["key"]] = {
                    "inputs": pk["inputs"], "reader": ans["reader"], "date": ans["date"], "main_character": ans["main_character"].strip(),
                    "arc": [round(float(v), 3) for v in ans["arc"]],
                    "turning_points": {k: {"slice": ans["turning_points"][k]["slice"], "line": ans["turning_points"][k]["line"].strip()}
                                       for k, _, _ in TURNS},
                    "plot": bool(pk.get("plot"))}
                os.remove(pk_path)
                out["filed"].append(pk["key"])
            if out["filed"]:
                self._save()
        return out

    def status(self):
        by = {}
        current = 0
        for key, e in self.filed["films"].items():
            r = e["reader"].split(":")[0]
            by[r] = by.get(r, 0) + 1
            ins = self.inputs_of(key)
            current += bool(ins and ins[0] == e["inputs"])
        try:
            waiting = sum(1 for n in os.listdir(self.to_read) if n.endswith(".json"))
        except OSError:
            waiting = 0
        r = getattr(self.cat, "reader", None)
        return {"read": by, "current": current, "waiting": waiting, "to_read": self.to_read, "gemini": r.status() if r else None}
