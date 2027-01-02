"""Walk the library and turn files into titles: films (with all their releases), series (seasons, episodes, releases),
demo reels, movie scene clips and music videos. Directory listings and stat only; no file is opened here."""
import hashlib
import importlib.util
import os
import re
import time

from . import names

VIDEO = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".webm", ".wmv", ".iso"}
JUNK = re.compile(r"(^|[\s._-])sample([\s._-]|$)|_sample\.|teaser.trailer|(^|[\s._-])promo([\s._-]|$)|imax_tlr|更多无水印|desktop[-_.]amd64", re.I)
EXTRA = re.compile(r"featurette|behind.the.scenes|deleted.scenes|making.of|interview|bonus|(^|[\s._-])extras?([\s._-]|$)|gag.reel|trailer", re.I)
EDITION = [
    (re.compile(r"director'?s[ ._-]?cut|\bdc\b", re.I), "Director's Cut"),
    (re.compile(r"extended", re.I), "Extended"),
    (re.compile(r"ultimate[ ._-]?(cut|edition)", re.I), "Ultimate Cut"),
    (re.compile(r"theatrical", re.I), "Theatrical"),
    (re.compile(r"unrated", re.I), "Unrated"),
    (re.compile(r"remastered", re.I), "Remastered"),
    (re.compile(r"final[ ._-]?cut", re.I), "Final Cut"),
    (re.compile(r"open[ ._-]?matte", re.I), "Open Matte"),
    (re.compile(r"special[ ._-]?edition", re.I), "Special Edition"),
]
DEMO_HINT = re.compile(r"thedigitaltheater|test[-_ ]?tones?|(^|[\s._-])demo([\s._-]|$)|trinnov|wavefront|atmos quick check|"
                       r"beyond the room|countdown|channel check|calibration", re.I)


def hid(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


# ---------------------------------------------------------------- the owner's rules (optional)
def load_rules(path):
    empty = {"movie": [], "tv": [], "concert": []}
    if not path or not os.path.isfile(path):
        return empty
    try:
        spec = importlib.util.spec_from_file_location("foyer_user_rules", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as e:                                   # a broken rules file must not stop the catalogue
        print(f"foyer: rules file {path} not used: {e}")
        return empty
    out = {"movie": [], "tv": [], "concert": []}
    for r in getattr(mod, "MOVIE_RULES", []):
        try:
            pat, canon, groups, franchise = r
            m = re.match(r"^(.*?)\s*\((\d{4})\)\s*$", canon)
            title, year = (m.group(1), int(m.group(2))) if m else (canon, None)
            out["movie"].append((re.compile(pat, re.I), title, year, list(groups), franchise))
        except (ValueError, re.error):
            continue
    for r in getattr(mod, "TV_RULES", []):
        try:
            out["tv"].append((re.compile(r[0], re.I), r[1]))
        except (IndexError, re.error):
            continue
    for r in getattr(mod, "DEMO_RULES", []):
        try:
            pat, label = r
            if re.search(r"\.\w{3,4}$", label):           # a single concert or documentary file, not a folder of clips
                m = re.match(r"^(.*?)\s*\((\d{4})\)", label)
                out["concert"].append((re.compile(pat, re.I), m.group(1) if m else re.sub(r"\s*\[.*$|\.\w+$", "", label),
                                       int(m.group(2)) if m else None))
        except (ValueError, re.error):
            continue
    return out


# ---------------------------------------------------------------- walking
def canonical(path, lib):
    """The file a path really is, expressed under the main library when another view of the same mount holds it
    (a debrid mount can show the same torrent under several views, e.g. __all__ and torrents)."""
    rp = os.path.realpath(path)
    lib = lib.rstrip("/")
    if rp.startswith(lib + "/"):
        return rp
    parent = os.path.dirname(lib)
    if parent and rp.startswith(parent + "/"):
        rest = rp[len(parent) + 1:].split("/", 1)
        if len(rest) == 2:
            alt = os.path.join(lib, rest[1])
            if os.path.exists(alt):
                return alt
    return rp


def is_raw_disc_dump(files):
    low = [f.lower() for f in files]
    return any(f.endswith((".bdjo", ".clpi", ".bdmv", ".mpls")) for f in low) or sum(f.endswith(".m2ts") for f in low) >= 5


def walk(cfg):
    """{canonical path: record}. A record: path, size, mtime, top (first folder under the library), folder, disc, curated."""
    lib, skip = cfg["library"].rstrip("/"), cfg["skip"]
    recs = {}

    def add(path, top, disc=False, size=None, mtime=None, curated=None):
        if path in recs:
            if curated:
                recs[path]["curated"].add(curated)
            return
        if size is None:
            try:
                st = os.stat(path)
                size, mtime = st.st_size, st.st_mtime
            except OSError:
                return
        if not disc and size < 1_000_000:          # empty or broken renders, stubs
            return
        recs[path] = {"path": path, "size": size, "mtime": int(mtime or 0), "top": top, "disc": disc,
                      "folder": os.path.basename(os.path.dirname(path)), "curated": {curated} if curated else set()}

    def walk_dir(base, top, curated=None):
        for dp, dns, fns in os.walk(base):
            dns[:] = [d for d in dns if d not in skip]
            if "BDMV" in dns and os.path.exists(os.path.join(dp, "BDMV", "index.bdmv")):
                add(dp, top, disc=True, size=0, mtime=os.path.getmtime(dp), curated=curated)
                dns.remove("BDMV")
                dns[:] = [d for d in dns if d.upper() != "CERTIFICATE"]
                continue
            if is_raw_disc_dump(fns):
                fns = [f for f in fns if f.lower().endswith(".iso")]
            for f in fns:
                if os.path.splitext(f)[1].lower() in VIDEO and not JUNK.search(f):
                    add(os.path.join(dp, f), top, curated=curated)

    try:
        tops = sorted(os.listdir(lib))
    except OSError:
        tops = []
    for top in tops:
        if top in skip:
            continue
        p = os.path.join(lib, top)
        if os.path.isdir(p):
            walk_dir(p, top)
        elif os.path.splitext(top)[1].lower() in VIDEO and not JUNK.search(top):
            add(p, top)

    # the extra roots: their own files, plus collection membership for what their symlinks point at
    for root in cfg["extra"]:
        if not os.path.isdir(root):
            continue
        curated_root = root in cfg["curated"]
        for dp, dns, fns in os.walk(root, followlinks=False):
            rel = os.path.relpath(dp, root)
            first = None if rel == "." else rel.split(os.sep)[0]
            keep = []
            for d in dns:
                full = os.path.join(dp, d)
                if d in skip:
                    continue
                if os.path.islink(full):
                    # a link to a folder elsewhere: follow it only when it is not just another view of the library
                    tgt = os.path.realpath(full)
                    if tgt.startswith(os.path.dirname(lib) + "/") or tgt.startswith(lib + "/"):
                        if first is not None and curated_root:
                            for dp2, _, fns2 in os.walk(full, followlinks=True):
                                for f in fns2:
                                    if os.path.splitext(f)[1].lower() in VIDEO:
                                        c = canonical(os.path.join(dp2, f), lib)
                                        if c in recs:
                                            recs[c]["curated"].add(first)
                        continue
                keep.append(d)
            dns[:] = keep
            for f in fns:
                if os.path.splitext(f)[1].lower() not in VIDEO or JUNK.search(f):
                    continue
                full = os.path.join(dp, f)
                c = canonical(full, lib)
                coll = first if (curated_root and first) else None
                if c in recs:
                    if coll:
                        recs[c]["curated"].add(coll)
                elif os.path.exists(c):
                    top = os.path.relpath(c, lib).split(os.sep)[0] if c.startswith(lib + "/") else (first or "")
                    add(c, top, curated=coll)
    # your own films: the intro folders (they may also sit under an extra root; the flag decides what they are)
    for d in cfg.get("intros", []):
        if not os.path.isdir(d):
            continue
        for dp, dns, fns in os.walk(d):
            for f in sorted(fns):
                if os.path.splitext(f)[1].lower() not in VIDEO:
                    continue
                c = canonical(os.path.join(dp, f), lib)
                if c not in recs:
                    add(c, "", curated=None)
                if c in recs:
                    recs[c]["intro"] = True
    return recs


# ---------------------------------------------------------------- what each file is
def kind_of(rec, rules, cfg=None):
    name = os.path.basename(rec["path"])
    stem, ext = os.path.splitext(name)
    top = rec["top"] or ""
    if rec.get("intro"):
        cfg = cfg or {}
        if any(re.search(p, name, re.I) for p in cfg.get("intro_skip", [])):
            return None
        if any(re.search(p, name, re.I) for p in cfg.get("intro_tests", [])):
            return "test"
        return "intro"
    if rec["disc"] or ext.lower() == ".iso":
        return "disc"
    if top == "Music-Videos":
        return "music"
    if top == "Movie-Demos" or (names.parse_clip(stem) and rec["size"] < 4e9):
        return "clip"
    p = names.parse_name(stem, rec["folder"])
    if rec["size"] > 10e9 and p["year"] and names.parse_branded(stem):     # "[Group] Film (2023) [UHD Remux]", not "[Dolby] Leaf"
        return "film"
    if top == "Demos" or names.parse_branded(stem) or DEMO_HINT.search(name) or DEMO_HINT.search(rec["folder"]):
        return "demo"
    for pat, _t, _y in rules["concert"]:
        if pat.search(top) or pat.search(name):
            return "concert"
    if p["kind"] == "episode":
        return "episode"
    for pat, _ in rules["tv"]:
        if pat.search(top) and (names.TV.search(name) or names.SEASON_ONLY.search(top)):
            return "episode"
    if rec["size"] < 1e6 * 300 and not names.is_3d(name):     # too small for a feature, and not a 3D sample
        return "demo"
    return "film"


def stem_of(rec):
    """The file's name without its extension, and without its number when the whole folder is numbered (see build)."""
    stem = os.path.splitext(os.path.basename(rec["path"]))[0]
    return names.NUMBERED.sub("", stem) if rec.get("numbered") else stem


def film_identity(rec, rules):
    """(title, year, groups, franchise, from_rules) for a film file, using the owner's rules first."""
    name = os.path.basename(rec["path"])
    stem = stem_of(rec)
    top = rec["top"] or ""
    pack = rec.get("pack")                    # a folder of several different films: each file names its own film
    for text in ((name,) if pack else (top, name)):
        for pat, title, year, groups, franchise in rules["movie"]:
            if pat.search(text):
                return title, year, groups, franchise, True
    p = names.parse_name(stem, rec["folder"])
    if not pack and not p["year"] and top and top != name:
        q = names.parse_name(os.path.splitext(top)[0])
        if q["year"] and q["key"]:
            p = q
    return p["title"], p["year"], [], None, False


def edition_of(text):
    for pat, label in EDITION:
        if pat.search(text):
            return label
    return None


def release_of(rec, kind="film"):
    name = os.path.basename(rec["path"])
    stem = os.path.splitext(name)[0] if not rec["disc"] else name
    top = rec["top"] or ""
    text = f"{top} {stem}" if top and top != name else stem
    clean = re.sub(r"[._]+", " ", text)
    chips = names.chips_of(clean)
    three = names.is_3d(clean)
    return {
        "id": hid(rec["path"]), "path": rec["path"], "size": rec["size"], "mtime": rec["mtime"],
        "name": top if (top and top != name and kind == "film" and not rec.get("pack")) else stem,
        "file": name, "chips": chips, "res": names.res_rank(chips), "group": names.release_group(stem) or names.release_group(top),
        "is3d": three or (rec["disc"] and False), "layout": names.layout_3d(clean) if three else None,
        "disc": rec["disc"] or name.lower().endswith(".iso"), "edition": edition_of(clean), "imax": "IMAX" in chips,
        "curated": sorted(rec["curated"]),
    }


def build(cfg, recs=None, rules=None):
    rules = rules if rules is not None else load_rules(cfg["rules"])
    recs = recs if recs is not None else walk(cfg)
    films, shows, singles = {}, {}, []
    by_folder = {}
    for rec in recs.values():
        rec["kind"] = kind_of(rec, rules, cfg)
        if rec["kind"] in ("film", "disc"):
            by_folder.setdefault(os.path.dirname(rec["path"]), []).append(rec)

    # inside one release folder: the feature is the big file; small ones are extras of it
    extras_of = {}
    for folder, rs in by_folder.items():
        if len(rs) < 2:
            continue
        biggest = max(r["size"] for r in rs)
        for r in rs:
            if r["size"] < 0.35 * biggest or EXTRA.search(os.path.basename(r["path"])):
                r["kind"] = "extra"
                extras_of.setdefault(folder, []).append(r)
        feats = [r for r in rs if r["kind"] in ("film", "disc")]
        nums = [names.NUMBERED.match(os.path.basename(r["path"])) for r in feats]
        if feats and all(nums) and len({m.group(1) for m in nums}) > 1:          # every file has a number: not "12.Angry.Men"
            for r in feats:
                r["numbered"] = bool(names.parse_name(os.path.splitext(os.path.basename(r["path"]))[0])["year"])   # else it may be a part, not a film
        titles = {names.parse_name(stem_of(r))["key"] for r in feats}
        if len(feats) > 1 and len(titles - {""}) > 1:          # a collection pack (four Matrix films in one folder), not one film's versions
            for r in feats:
                r["pack"] = True

    for rec in recs.values():
        k = rec["kind"]
        if k in ("film", "disc", "concert"):
            if k == "concert":
                name = os.path.basename(rec["path"])
                title = year = None
                for pat, t, y in rules["concert"]:
                    if pat.search(rec["top"] or "") or pat.search(name):
                        title, year = t, y
                        break
                groups, franchise, ruled = ["Concerts & Documentaries"], None, True
            else:
                title, year, groups, franchise, ruled = film_identity(rec, rules)
            key = names.normalise_key(title or "")
            if not key:
                continue
            fk = (key, year) if year else (key, None, rec["path"])
            e = films.setdefault(fk, {"id": hid("film", key, year or rec["path"]), "kind": "concert" if k == "concert" else "film",
                                      "title": title, "year": year, "key": key, "groups": [], "franchise": None,
                                      "ruled": False, "imdb": None, "releases": [], "added": 0, "curated": set()})
            r = release_of(rec)
            if rec["disc"] and not r["is3d"]:
                r["is3d"] = True if re.search(r"3d|bd3d|mvc", rec["path"], re.I) else None   # None: an ISO not yet checked
            r["extras"] = [{"id": hid(x["path"]), "path": x["path"], "file": os.path.basename(x["path"]), "size": x["size"]}
                           for x in extras_of.get(os.path.dirname(rec["path"]), []) if x["size"] > 30e6]
            e["releases"].append(r)
            e["groups"] = sorted(set(e["groups"]) | set(groups))
            e["franchise"] = e["franchise"] or franchise
            e["ruled"] = e["ruled"] or ruled
            m = names.IMDB.search(rec["path"])
            e["imdb"] = e["imdb"] or (m.group(0) if m else None)
            e["added"] = max(e["added"], rec["mtime"])
            e["curated"] |= rec["curated"]
        elif k == "episode":
            name = os.path.basename(rec["path"])
            stem = os.path.splitext(name)[0]
            p = names.parse_name(stem, rec["folder"])
            show = None
            for pat, canon in rules["tv"]:
                if pat.search(rec["top"] or "") or pat.search(name):
                    show = canon
                    break
            title = show or p["title"] or names.tidy_title(re.sub(r"[._]+", " ", rec["top"] or stem))
            key = names.normalise_key(title)
            if p["season"] is None:
                m = names.SEASON_ONLY.search(rec["top"] or "")
                p["season"] = int(m.group(1) or m.group(2)) if m else 1
                em = re.search(r"(?:^|[^0-9])(\d{1,3})(?:[^0-9]|$)", stem)
                p["episode"] = int(em.group(1)) if em else 0
            e = shows.setdefault(key, {"id": hid("show", key), "kind": "show", "title": title, "year": p["year"], "key": key,
                                       "groups": [], "franchise": None, "ruled": bool(show), "imdb": None, "seasons": {},
                                       "added": 0, "curated": set()})
            r = release_of(rec, "episode")
            r["name"] = rec["top"] if rec["top"] and rec["top"] != name else stem
            ep = e["seasons"].setdefault(str(p["season"]), {}).setdefault(str(p["episode"]), [])
            ep.append(r)
            m = names.IMDB.search(rec["path"])
            e["imdb"] = e["imdb"] or (m.group(0) if m else None)
            e["year"] = e["year"] or p["year"]
            e["added"] = max(e["added"], rec["mtime"])
            e["curated"] |= rec["curated"]
        elif k in ("demo", "clip", "music", "test"):
            singles.append(single_of(rec, k))

    seen_tests, keep = set(), []
    for e in singles:                              # the same test clip downloaded twice
        if e["kind"] == "test":
            sig = (e["releases"][0]["size"], _head_hash(e["releases"][0]["path"]))
            if sig in seen_tests:
                continue
            seen_tests.add(sig)
        keep.append(e)
    singles = keep
    items = list(films.values()) + list(shows.values()) + singles + build_intros(cfg, [r for r in recs.values() if r["kind"] == "intro"])
    for e in items:
        if isinstance(e.get("curated"), set):
            e["curated"] = sorted(e["curated"])
    return {"version": 1, "generated": int(time.time()), "library": cfg["library"], "items": items}


def _head_hash(path, n=1 << 20):
    try:
        with open(path, "rb") as f:
            return hashlib.sha1(f.read(n)).hexdigest()
    except OSError:
        return path


def build_intros(cfg, recs):
    """Your own films: one card per film, its renders (SDR/HDR10, 5.1.2/stereo, drafts) as releases. Byte-identical copies
    in two folders are listed once (the first intro folder wins)."""
    order = {d: i for i, d in enumerate(cfg.get("intros", []))}
    def where(r):
        return min((i for d, i in order.items() if r["path"].startswith(d.rstrip("/") + "/")), default=99)
    seen, unique = {}, []
    for r in sorted(recs, key=lambda r: (where(r), r["path"])):
        sig = (r["size"], _head_hash(r["path"]))
        if sig in seen:
            seen[sig]["copies"].append(r["path"])
            continue
        r["copies"] = []
        seen[sig] = r
        unique.append(r)
    titles = []
    for key, val in cfg.get("intro_titles", []):
        title, _, pat = val.partition("|")
        try:
            titles.append((title.strip(), re.compile(pat.strip(), re.I)))
        except re.error:
            continue
    cards = {}
    for r in unique:
        name = os.path.basename(r["path"])
        title = next((t for t, pat in titles if pat.search(name)), None)
        if not title:
            title = names.tidy_title(re.sub(r"[._-]+", " ", re.sub(r"(?i)[-_.](hdr10|sdr|stereo|5\.1(\.2)?|eac3)\b", "", os.path.splitext(name)[0])))
        c = cards.setdefault(title, {"id": hid("intro", title), "kind": "intro", "title": title, "year": None,
                                     "key": names.normalise_key(title), "releases": [], "added": 0, "curated": []})
        rel = release_of(r, "intro")
        rel["name"] = name
        rel["copies"] = r["copies"]
        c["releases"].append(rel)
        c["added"] = max(c["added"], r["mtime"])
    return list(cards.values())


def single_of(rec, kind):
    name = os.path.basename(rec["path"])
    stem = os.path.splitext(name)[0]
    r = release_of(rec, kind)
    e = {"id": hid(kind, rec["path"]), "kind": kind, "added": rec["mtime"], "curated": sorted(rec["curated"]), "releases": [r]}
    c = names.parse_clip(stem) if kind == "clip" else None
    b = names.parse_branded(stem)
    if c:
        e.update(title=c["scene"], film=c["title"], year=c["year"], key=names.normalise_key(c["title"]), fmt=c["fmt"])
        r["chips"] = names.chips_of(c["fmt"]) or r["chips"]
    elif b:
        e.update(title=b["name"], brand=b["brand"], year=None, key=names.normalise_key(b["name"]), fmt=b["fmt"])
        r["chips"] = names.chips_of(b["fmt"]) or r["chips"]
    else:
        t = re.sub(r"[-_]?thedigitaltheater", "", stem, flags=re.I)
        t = names.tidy_title(re.sub(r"[._]+", " ", re.sub(r"^\d+\.\s*", "", t)))
        brand = None
        for pat, label in ((r"dolby", "Dolby"), (r"\bdts\b|dts[-_ ]?x", "DTS"), (r"trinnov", "Trinnov"), (r"wavefront", "WaveFront"),
                           (r"imax", "IMAX"), (r"auro", "Auro-3D"), (r"thx", "THX")):
            if re.search(pat, stem, re.I):
                brand = label
                break
        coll = rec["curated"] and sorted(rec["curated"])[0]
        e.update(title=t, brand=brand or (coll.replace(" Demos", "") if coll else "Other"), year=None, key=names.normalise_key(t), fmt="")
    if kind == "test":
        e["brand"] = "SDHT"
    e["is3d"] = r["is3d"]
    return e
