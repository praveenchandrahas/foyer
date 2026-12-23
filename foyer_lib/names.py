"""What a release name says: title, year, season/episode, quality chips, group.

Adapted from mpv-shelf's shelf-index (same author, Apache-2.0), with one fix: a resolution such as 1920x2160 is no
longer read as the year 1920.
"""
import re

SITE_TAG = re.compile(r"^\s*(?:www\.)?[\w-]+\.(?:org|com|net|to|me|cc|ru|io|tv|info|pw)\s*[-–—]+\s*", re.I)
LEAD_BRACKET = re.compile(r"^\s*(?:\[[^\]]*\]\s*)+")
YEAR = re.compile(r"(?<![\w])\(?((?:19|20)\d{2})(?![\d]|[x×]\d)", re.I)
TV = re.compile(r"(?<![a-z0-9])s(\d{1,2})[ ._-]?e(\d{1,3})(?:[ ._-]?e?(\d{1,3}))?(?![a-z0-9])|(?<![a-z0-9])(\d{1,2})x(\d{2,3})(?![a-z0-9])", re.I)
TV_WORDS = re.compile(r"(?<![a-z0-9])(?:season|series)[ ._-]*(\d{1,2})[ ._-]+(?:episode|part|ep)[ ._-]*(\d{1,3})(?![a-z0-9])", re.I)
SEASON_ONLY = re.compile(r"(?<![a-z0-9])(?:s(\d{1,2})(?![a-z0-9e])|season[ ._-]?(\d{1,2}))", re.I)
QUALITY_START = re.compile(
    r"(?<![a-z0-9])(2160p|4k|uhd|1080[pi]|720p|576p|480[pi]|blu[- ]?ray|bdrip|brrip|web[- ]?dl|web[- ]?rip|webrip|remux|hdtv|dvdrip|dvd|"
    r"hdr10\+?|hdr|dovi|x26[45]|h[ .]?26[45]|hevc|multi|repack|proper|imax|hybrid|internal|3d|hsbs|sbs|hou|mvc)(?![a-z0-9])", re.I)
NUMBERED = re.compile(r"^\s*(\d{1,2})(?:\.\s*|\)\s*|\s+-\s+)(?=\S)")          # "06.The Avengers": its place in a pack
IMDB = re.compile(r"tt\d{7,10}")
BAD_GROUPS = {"dl", "hd", "ray", "rip", "ma", "x", "264", "265", "5", "1", "0", "3", "7", "10", "hdr", "dv", "atmos", "mkv"}
B = r"(?<![a-z0-9])"
E = r"(?![a-z0-9])"


def strip_tags(s):
    s = SITE_TAG.sub("", s)
    return LEAD_BRACKET.sub("", s)


def normalise_key(title):
    t = title.lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", t)).strip()


def tidy_title(t):
    t = re.sub(r"\[[^\]]*\]|\{[^}]*\}", " ", t)
    t = re.sub(r"[(\[{]+\s*$", "", t)
    t = re.sub(r"\s*[-–—]+\s*", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" .-_")
    if t and (t == t.upper() or t == t.lower()) and len(t) > 3:
        t = t.title()
    return t


def chips_of(text):
    """Quality labels found in a name, in display order."""
    s = text.lower()
    out = []
    if re.search(B + r"(2160p|4k|uhd)" + E, s):
        out.append("4K")
    elif re.search(B + r"1080[pi]" + E, s) or re.search(r"\bfhd\b", s):
        out.append("1080p")
    elif re.search(B + r"720p" + E, s):
        out.append("720p")
    elif re.search(B + r"(576p|480[pi])" + E, s):
        out.append("480p")
    if re.search(B + r"(remux|bdremux)" + E, s):
        out.append("REMUX")
    elif re.search(r"web[- ]?dl", s):
        out.append("WEB-DL")
    elif re.search(B + r"web[- ]?rip" + E, s):
        out.append("WEBRip")
    elif re.search(r"blu[- ]?ray|bdrip|brrip", s):
        out.append("Blu-ray")
    elif re.search(B + r"(dvd|dvdrip)" + E, s):
        out.append("DVD")
    if re.search(B + r"imax" + E, s):
        out.append("IMAX")
    if re.search(B + r"(dv|dovi)" + E + r"|dolby[ .]?vision", s):
        out.append("DV")
    if re.search(r"hdr10\+|hdr10plus", s):
        out.append("HDR10+")
    elif re.search(B + r"(hdr10|hdr|hlg)" + E, s):
        out.append("HDR")
    if "atmos" in s:
        out.append("Atmos")
    if re.search(r"dts[: .-]?x" + E, s):
        out.append("DTS:X")
    if re.search(r"auro[ .-]?3d", s):
        out.append("Auro-3D")
    if "truehd" in s and "Atmos" not in out:
        out.append("TrueHD")
    if re.search(r"dts[- .]?hd[ .-]?(ma|master)", s):
        out.append("DTS-HD MA")
    elif re.search(r"dts[- .]?hd", s) and "DTS:X" not in out:
        out.append("DTS-HD")
    elif re.search(B + r"dts" + E, s) and "DTS:X" not in out:
        out.append("DTS")
    if re.search(B + r"(ddp|dd\+|eac3|e-ac-3)", s):
        out.append("DD+")
    elif re.search(B + r"(dd[ .]?[25]|dd5|ac3|dolby digital)", s):
        out.append("DD")
    if re.search(B + r"hybrid" + E, s):
        out.append("Hybrid")
    return out


def res_rank(chips):
    return {"4K": 4, "1080p": 3, "720p": 2, "480p": 1}.get(next((c for c in chips if c in ("4K", "1080p", "720p", "480p")), ""), 0)


def release_group(stem):
    m = re.search(r"-([A-Za-z0-9][A-Za-z0-9_.]{1,20})$", stem.strip())
    if not m:
        return None
    g = m.group(1)
    return None if g.lower() in BAD_GROUPS or len(g) < 3 else g


THREE_D = re.compile(r"(?:^|[^a-z0-9])(3d|bd3d|mvc|mv-?hevc|hsbs|h-?sbs|fsbs|sbs|hou|h-?ou|half-?ou|half-?sbs|htab|tab|over.?under|side.?by.?side)(?:[^a-z0-9]|$)", re.I)


def is_3d(text):
    low = text.lower()
    if re.search(r"auro.?3d|tekno3d|ayo3d|3d audio", low):
        low = re.sub(r"auro.?3d|tekno3d|ayo3d|3d audio", " ", low)
    return bool(THREE_D.search(low))


def layout_3d(text):
    low = text.lower()
    if re.search(r"(?:^|[^a-z])(h|half-?|f|full-?)?sbs(?:[^a-z]|$)|side.?by.?side", low):
        return "SBS"
    if re.search(r"(?:^|[^a-z])(h|half-?|f|full-?)?(ou|tab|hou)(?:[^a-z]|$)|over.?under", low):
        return "OU"
    if re.search(r"mv-?hevc", low):
        return "MV-HEVC"
    if re.search(r"(?:^|[^a-z])(mvc|bd3d)(?:[^a-z]|$)", low):
        return "MVC"
    return None


def parse_name(stem, folder=""):
    """kind (film/episode), title, year, key, season, episode, chips, group, imdb."""
    found = IMDB.search(stem) or IMDB.search(folder or "")
    s = re.sub(r"[._]+", " ", strip_tags(stem))
    out = {"kind": "film", "title": "", "year": None, "key": "", "season": None, "episode": None, "chips": chips_of(s),
           "group": release_group(stem), "imdb": found.group(0) if found else None}
    m = TV.search(s) or TV_WORDS.search(s)
    if m and m.start() > 0:
        before = s[:m.start()]
        ym = list(YEAR.finditer(before))
        year = None
        if ym and ym[-1].start() > 0:
            year = int(ym[-1].group(1))
            before = before[:ym[-1].start()]
        out.update(kind="episode", season=int(m.group(1) or m.group(4)), episode=int(m.group(2) or m.group(5)), year=year)
        out["title"] = tidy_title(before)
        out["key"] = normalise_key(out["title"])
        return out
    q = next((x for x in QUALITY_START.finditer(s) if x.start() > 0 and s[:x.start()].strip()), None)   # "IMAX Hubble 2010 ..." keeps its title
    qpos = q.start() if q else len(s)
    cands = [y for y in YEAR.finditer(s) if y.start() > 0 and (y.start() < qpos or not q)]
    if cands:
        y = cands[-1]
        out["year"] = int(y.group(1))
        title = s[:y.start()]
    else:
        title = s[:qpos] if qpos > 0 else s
    title = re.sub(r"^\s*imax\s+", "", title, flags=re.I) if re.match(r"^\s*imax\s+\S", title, re.I) else title
    out["title"] = tidy_title(title) or tidy_title(s)
    out["key"] = normalise_key(out["title"])
    return out


# "Film (Year) [Scene] {4K HDR10 & Dolby Atmos TrueHD}"  and  "[Brand] Name {FHD SDR & Auro-3D 11.1}"
CLIP = re.compile(r"^(?P<title>.+?)\s*\((?P<year>(?:19|20)\d{2})\)\s*\[(?P<scene>[^\]]+)\]\s*(?:\{(?P<fmt>[^}]*)\})?")
BRANDED = re.compile(r"^\[(?P<brand>[^\]]+)\]\s*(?P<name>.+?)\s*(?:\{(?P<fmt>[^}]*)\})?\s*$")


def parse_clip(stem):
    m = CLIP.match(stem)
    if not m:
        return None
    return {"title": tidy_title(m.group("title")), "year": int(m.group("year")), "scene": m.group("scene").strip(),
            "fmt": (m.group("fmt") or "").strip(), "chips": chips_of(m.group("fmt") or stem)}


def parse_branded(stem):
    m = BRANDED.match(stem)
    if not m:
        return None
    return {"brand": m.group("brand").strip(), "name": m.group("name").strip(), "fmt": (m.group("fmt") or "").strip(),
            "chips": chips_of(m.group("fmt") or stem)}
