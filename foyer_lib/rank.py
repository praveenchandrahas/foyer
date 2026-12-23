"""Which release of a title to play, and which of its audio tracks.

The best version is not the biggest file. In order:
  1. your pin (one click on the title page) always wins;
  2. a release that can be read beats one that cannot (a dead debrid link);
  3. one that carries the ORIGINAL sound, in the film's original language, beats one that does not;
  4. then the picture: UHD > 1080p, IMAX expanded aspect (a preference: a taller picture shows on any screen, HDR formats
     don't on an SDR projector), remux > encode, Dolby Vision, HDR10+. Something under half the film's running time (a
     prologue, a preview) never beats the film;
  5. then a lossless original over a lossy one, then bitrate (not size).

What counts as the original track, per release, in order of evidence:
  a. a track whose title says so ("Original IMAX 6 Track DTS-HD", "... Original UHD Bluray Audio");
  b. the format the plain (non-hybrid) remuxes of the same film agree on, when your library has any: if every plain
     disc copy opens with DTS-HD MA 5.1, a TrueHD Atmos track that only the hybrids carry was added;
  c. otherwise the release's default track in the original language (most discs: the default IS the original).
A track whose title says upmix/remix/custom, or an object mix (Atmos, DTS:X) that the plain copies lack, is marked added.
"""
import re

LANG3 = {"en": ("eng",), "te": ("tel",), "hi": ("hin",), "ta": ("tam",), "ml": ("mal",), "kn": ("kan",), "ja": ("jpn",),
         "ko": ("kor",), "fr": ("fre", "fra"), "de": ("ger", "deu"), "es": ("spa",), "it": ("ita",), "zh": ("chi", "zho"),
         "cn": ("chi", "zho"), "ru": ("rus",), "pt": ("por",), "nl": ("dut", "nld"), "sv": ("swe",), "da": ("dan",),
         "no": ("nor",), "fi": ("fin",), "pl": ("pol",), "tr": ("tur",), "th": ("tha",), "id": ("ind",), "fa": ("per", "fas"),
         "he": ("heb",), "ar": ("ara",), "cs": ("cze", "ces"), "hu": ("hun",), "uk": ("ukr",), "bn": ("ben",), "mr": ("mar",)}
ADDED_WORDS = re.compile(r"up-?mix|re-?mix|custom|fan[- ]?made|\bai\b|from 5\.1|from stereo|by [a-z0-9_]+ ?(team|mix)|recreat", re.I)
ORIGINAL_WORDS = re.compile(r"\boriginal\b|theatrical mix|\bimax 6", re.I)


def lang_ok(track_lang, orig):
    if not orig:
        return True
    t = (track_lang or "und").lower()
    return t in LANG3.get(orig, (orig,)) or t == orig


def family(t):
    """A track's format family, for comparing releases."""
    c, p = t["codec"], (t.get("profile") or "")
    if t.get("dtsx"):
        return "DTS:X"
    if t.get("atmos"):
        return "Atmos (TrueHD)" if c == "truehd" else "Atmos (DD+)"
    if c == "truehd":
        return "TrueHD"
    if c == "dts":
        return "DTS-HD MA" if "MA" in p.split() or "DTS-HD MA" in p else ("DTS-HD HRA" if "HRA" in p else "DTS")
    if c.startswith("pcm"):
        return "PCM"
    return {"eac3": "DD+", "ac3": "DD", "aac": "AAC", "flac": "FLAC", "opus": "Opus", "mp3": "MP3"}.get(c, c.upper())


def ch_label(t):
    ch = t.get("ch") or 0
    return {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 7: "6.1", 8: "7.1"}.get(ch, f"{ch}ch") if ch else ""


def describe(t):
    return f"{family(t)} {ch_label(t)}".strip()


def object_mix(t):
    return bool(t.get("atmos") or t.get("dtsx"))


def usable(tracks):
    return [t for t in tracks if not t.get("commentary") and not t.get("descriptive")]


def disc_signature(title, probes, orig_lang=None):
    """The best original-language track of the plain (untouched, non-hybrid) disc copies of this title, as (family,
    channels), when those copies agree. The default flag is not used: foreign-market remuxes often make a dub the default."""
    sigs = []
    for r in title.get("releases", []):
        if r.get("is3d") or "Hybrid" in r.get("chips", []) or "REMUX" not in r.get("chips", []):
            continue
        p = probes.get(r["id"])
        if not p or not p.get("ok") or not p.get("audio"):
            continue
        tr = [t for t in usable(p["audio"]) if lang_ok(t["lang"], orig_lang) and not ADDED_WORDS.search(t.get("title") or "")]
        if tr:
            best = max(tr, key=lambda t: (t["lossless"], object_mix(t), t["ch"]))
            sigs.append((family(best), best.get("ch")))
    if not sigs:
        return None
    top = max(set(sigs), key=sigs.count)
    return top if sigs.count(top) * 3 >= len(sigs) * 2 else None      # two thirds of the plain copies must agree


def audio_plan(probe, orig_lang, disc_sig):
    """(original track or None, how sure, added tracks, all usable tracks) for one probed release."""
    tracks = usable(probe.get("audio") or [])
    if not tracks:
        return None, None, [], []
    in_lang = [t for t in tracks if lang_ok(t["lang"], orig_lang)] or ([t for t in tracks if t["lang"] in ("und", "")] if orig_lang else [])
    added = [t for t in tracks if ADDED_WORDS.search(t.get("title") or "")]
    labelled = [t for t in in_lang if ORIGINAL_WORDS.search(t.get("title") or "") and t not in added]
    if labelled:
        orig = max(labelled, key=lambda t: (t["lossless"], t["ch"]))
        how = "labelled"
    elif disc_sig:
        same = [t for t in in_lang if (family(t), t.get("ch")) == disc_sig and t not in added]
        near = [t for t in in_lang if family(t) == disc_sig[0] and t not in added]
        pool = same or near
        orig = max(pool, key=lambda t: (t["lossless"], t["ch"])) if pool else None
        how = "matches the disc" if orig else "missing"
    else:
        pool = [t for t in in_lang if t not in added]
        orig = next((t for t in pool if t.get("default")), pool[0] if pool else None)
        how = "assumed" if orig else "missing"
    if orig is not None and not object_mix(orig):
        added += [t for t in tracks if object_mix(t) and t not in added and lang_ok(t["lang"], orig_lang)]
    return orig, how, added, tracks


def video_of(rel, probe):
    """(resolution 0-4, remux, dolby vision, hdr10+, hdr, imax) from the probe when there is one, else the name."""
    chips = rel.get("chips", [])
    v = (probe or {}).get("video") or {}
    h = v.get("h") or 0
    w = v.get("w") or 0
    res = 4 if (h >= 1600 or w >= 3000) else 3 if (h >= 800 or w >= 1700) else 2 if h >= 700 else (rel.get("res") or 0)
    if not v:
        res = rel.get("res") or 0
    dv = v.get("dv") or "DV" in chips
    hdr = bool(v.get("hdr")) or any(c in chips for c in ("HDR", "HDR10+", "DV"))
    return res, "REMUX" in chips or rel.get("disc", False), dv, "HDR10+" in chips, hdr, rel.get("imax", False)


def rank_title(title, probes, pins, prefs, orig_lang=None, runtime_min=None):
    """Sorts title['releases'] in place (best first) and fills, per release: rank (1 = best), reasons, notes, play
    (the mpv options to use: aid, and why), original/added tracks. 3D releases are ranked among themselves."""
    rels = title.get("releases") or []
    if not rels:
        return
    disc_sig = disc_signature(title, probes, orig_lang) if prefs.get("prefer_original_audio", True) else None
    pin = pins.get(title["id"]) or {}
    display = prefs.get("display", "sdr")

    def evaluate(r):
        p = probes.get(r["id"])
        r["available"] = None if p is None else bool(p.get("ok"))
        r["probe_err"] = p.get("err") if p and not p.get("ok") else None
        orig, how, added, tracks = (None, None, [], [])
        if p and p.get("ok"):
            orig, how, added, tracks = audio_plan(p, orig_lang, disc_sig)
            r["dur"] = p.get("dur")
            r["tag"] = p.get("tag")
            v = p.get("video") or {}
            r["video"] = {"w": v.get("w"), "h": v.get("h"), "hdr": v.get("hdr"), "dv": v.get("dv"), "codec": v.get("codec")}
            r["tracks"] = [{"aid": t["aid"], "desc": describe(t), "lang": t["lang"], "title": t.get("title") or "",
                            "default": t["default"], "original": orig is not None and t["aid"] == orig["aid"],
                            "added": t in added} for t in (p.get("audio") or [])]
            r["subs"] = p.get("subs") or []
        r["original"] = describe(orig) if orig else None
        r["original_how"] = how
        r["added"] = sorted({describe(t) for t in added})
        has_orig = 1.0 if orig else (0.0 if p and p.get("ok") and how == "missing" else 0.5)
        if not prefs.get("prefer_original_audio", True):
            has_orig = 0.5
        res, remux, dv, hdr10p, hdr, imax = video_of(r, p)
        bitrate = r["size"] / max(r.get("dur") or (runtime_min or 120) * 60, 1)
        grade = 0
        if title["kind"] == "intro":       # your own films: the grade made for this display first, more channels, finals before drafts
            tag = (r.get("tag") or "") + " " + r["file"]
            draft = 2 if re.search(r"animatic|rough cut", tag, re.I) else (1 if re.search(r"draft", tag, re.I) else 0)
            is_hdr = bool((p or {}).get("video", {}) and (p["video"].get("hdr"))) or "hdr10" in r["file"].lower()
            grade = (-draft, int((display == "sdr") != is_hdr), max([t["ch"] for t in usable((p or {}).get("audio") or [])] or [0]),
                     r.get("dur") or 0)
            key = (r["id"] == pin.get("release"), r["available"] is not False, grade, r["size"])
        else:
            whole = not (r.get("dur") and runtime_min and r["dur"] < runtime_min * 30)
            key = (r["id"] == pin.get("release"), r["available"] is not False, whole, has_orig,
                   res, imax if prefs.get("prefer_imax", True) else False, remux, dv, hdr10p, hdr,
                   bool(orig and orig.get("lossless")), bitrate)
        r["_key"] = key
        r["_v"] = (res, remux, dv, hdr10p, hdr, imax)
        aid = None
        if r["id"] == pin.get("release") and pin.get("aid"):
            aid = int(pin["aid"])
        elif orig is not None and prefs.get("prefer_original_audio", True):
            first_default = next((t for t in usable(p.get("audio") or []) if t["default"]), None)
            if not first_default or first_default["aid"] != orig["aid"] or len([t for t in p["audio"] if t["default"]]) > 1:
                aid = orig["aid"]
        r["play_aid"] = aid
        return r

    for r in rels:
        evaluate(r)
    flat = sorted([r for r in rels if not r.get("is3d")], key=lambda r: r["_key"], reverse=True)
    three = sorted([r for r in rels if r.get("is3d")], key=lambda r: (r["id"] == pin.get("release"), r["available"] is not False,
                   r.get("layout") == "MVC" or r.get("disc", False), "FSBS" in r["name"].upper() or "FULL" in r["name"].upper(),
                   r["res"], r["size"]), reverse=True)
    for i, r in enumerate(flat + three):
        r["rank"] = i + 1
    for group in (flat, three):
        if group:
            best = group[0]
            best["reasons"] = reasons_for(best, group, pin, title)
            for r in group[1:]:
                r["notes"] = notes_for(r, best)
    title["releases"] = flat + three
    for r in rels:
        r.pop("_key", None)
        r.pop("_v", None)


def reasons_for(best, group, pin, title):
    out = []
    if best["id"] == pin.get("release"):
        out.append("Your pick")
    if title["kind"] == "intro":
        if best.get("video", {}) and not best["video"].get("hdr"):
            out.append("SDR grade, made for this projector")
        return out or ["Best render"]
    if best.get("original"):
        how = {"labelled": "labelled original", "matches the disc": "the disc's own mix", "assumed": "the default track"}.get(best.get("original_how"), "")
        out.append(f"Original audio: {best['original']}" + (f" ({how})" if how else ""))
    elif best.get("available") is None:
        out.append("Tracks not read yet")
    res, remux, dv, hdr10p, hdr, imax = best["_v"]
    pic = []
    pic.append({4: "4K", 3: "1080p", 2: "720p"}.get(res, ""))
    if remux:
        pic.append("remux")
    if dv:
        pic.append("Dolby Vision")
    elif hdr10p:
        pic.append("HDR10+")
    elif hdr:
        pic.append("HDR")
    if imax:
        pic.append("IMAX")
    pic = " ".join(p for p in pic if p)
    if pic:
        out.append(pic)
    if best.get("play_aid") and best.get("added"):
        out.append(f"Plays the original, not the added {', '.join(best['added'])}")
    return out


def notes_for(r, best):
    n = []
    if r.get("available") is False:
        n.append("Can't be read (dead link?)")
    if r.get("original_how") == "missing":
        n.append("No original-language original mix")
    if r.get("added"):
        n.append("Added mix: " + ", ".join(r["added"]))
    return n
