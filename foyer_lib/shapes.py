"""Story shapes (docs/HANDOVER.md, section 8). So far only their first step: what each film has to read. The dialogue
comes from the author's own copies first, a subtitle file beside the film, then a text track inside it, so this counts,
for the films that have thumbnails (the ones every arc can be drawn for): how many have a subtitle file beside them, how
many a text track inside, and how many neither. Picture subtitles (PGS, VobSub) can't be read as text and count as
neither."""
import os
import re

KINDS = ("film", "concert")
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
