"""What the film page's Score section draws: the picture lane (from picture.py) and the four sound lanes (from the film's
score), binned so a long film is at most MAX_BINS columns. A sound lane is the loudest of its speakers in each bin, as
recorded (after mpv's volume, which isn't taken out: how the meters follow it hasn't been checked); a bin no showing
reached is null, never zero. A film with no recorded showing covering half of it is drawn from its rendered levels
instead, when it has them (render.py: before EQ, bass management and volume), and says so in "source"."""
import math

from . import render

GROUPS = ("screen", "surrounds", "ceiling", "sub")
MAX_BINS = 1500
MIX_BINS = 240                      # the Score's mix: about this many columns, each at least MIX_MIN_S long
MIX_MIN_S = 10


def group_of(name, plan=None):
    """Which lane a channel belongs to: from the layout's role and direction when the score has them, else its name."""
    if plan:
        role, az = plan.get("role"), plan.get("az")
        if role == "sub":
            return "sub"
        if role == "height":
            return "ceiling"
        if role == "bed" and isinstance(az, (int, float)):
            return "screen" if abs(az) <= 45 else "surrounds"
    n = (name or "").upper()
    if n in ("LFE", "SUB", "SW"):
        return "sub"
    if n.startswith("T"):
        return "ceiling"
    if n in ("FL", "FR", "FC", "C", "L", "R"):
        return "screen"
    return "surrounds"


def sound(s, dur=None):
    """The score file -> {"step", "bins", "rms": {group: [...]}, "peak": {...}, "vol": [...], "secs", "showings"}, or None."""
    if not s or not s.get("rows"):
        return None
    chans = s.get("channels") or []
    plans = s.get("plan") or []
    groups = [group_of(n, plans[i] if i < len(plans) else None) for i, n in enumerate(chans)]
    secs = {int(k): v for k, v in s["rows"].items()}
    end = max(int(dur or 0), max(secs) + 1)
    step = max(1, math.ceil(end / MAX_BINS))
    bins = math.ceil(end / step)
    rms = {g: [None] * bins for g in GROUPS}
    peak = {g: [None] * bins for g in GROUPS}
    vol = [None] * bins
    for sec, row in secs.items():
        b = sec // step
        if b >= bins:
            continue
        for i, g in enumerate(groups):
            for arr, vals in ((rms, row.get("r")), (peak, row.get("p"))):
                v = vals[i] if vals and i < len(vals) else None
                if v is None:
                    continue
                cur = arr[g][b]
                arr[g][b] = round(v, 1) if cur is None else max(cur, round(v, 1))
        if row.get("v") is not None and row.get("v") != 100:
            vol[b] = row["v"]
        if row.get("m"):
            vol[b] = 0
    return {"step": step, "bins": bins, "rms": rms, "peak": peak, "vol": vol, "secs": len(secs),
            "showings": len(s.get("showings") or []), "mix": mix(secs, groups, end)}


def mix(secs, groups, end):
    """Where the sound sat, for the Score: in columns of `step` seconds, each speaker group's share of the power sent to
    the screen, surround and ceiling speakers (0..1), and the sub's and the whole mix's level (dB of the mean power).
    A column no measured second reached is None throughout."""
    step = max(MIX_MIN_S, math.ceil(end / MIX_BINS / MIX_MIN_S) * MIX_MIN_S)
    bins = math.ceil(end / step)
    acc = [None] * bins
    for sec, row in secs.items():
        b = sec // step
        vals = row.get("r")
        if b >= bins or not vals:
            continue
        a = acc[b] = acc[b] or {g: 0.0 for g in GROUPS + ("n",)}
        a["n"] += 1
        for i, g in enumerate(groups):
            v = vals[i] if i < len(vals) else None
            if v is not None and v > -119:
                a[g] += 10 ** (v / 10)
    share = {g: [None] * bins for g in GROUPS[:3]}
    sub, total = [None] * bins, [None] * bins
    for b, a in enumerate(acc):
        if not a:
            continue
        around = sum(a[g] for g in GROUPS[:3])
        for g in GROUPS[:3]:
            share[g][b] = round(a[g] / around, 3) if around else None
        sub[b] = round(10 * math.log10(a["sub"] / a["n"]), 1) if a["sub"] else -120.0
        allp = around + a["sub"]
        total[b] = round(10 * math.log10(allp / a["n"]), 1) if allp else -120.0
    return {"step": step, "share": share, "sub": sub, "total": total}


def build(cat, t):
    """The lanes of one title, or None when there's nothing to draw."""
    key = cat.score_key(t)
    pic = cat.lane.get(key)
    m = t.get("meta") or {}
    dur = None
    if pic:
        dur = pic["interval"] * len(pic["rows"])
    elif m.get("runtime"):
        dur = m["runtime"] * 60
    s, source = render.levels_for(cat.cfg["data_dir"], key)
    snd = sound(s, dur)
    if snd:
        snd["source"] = source
        if source == "rendered":
            snd.update(track=s.get("track"), name=s.get("name"), engine=s.get("engine"), made=s.get("made"), sampled=s.get("sampled"),
                       decoded=s.get("decoded"))
    ren = cat.renderer.for_title(t)
    if not pic and not snd and not ren["can"] and not ren["have"]:
        return None
    if snd:
        dur = max(dur or 0, snd["step"] * snd["bins"])
    out = {"dur": round(dur or 0), "sound": snd, "picture": None, "render": ren}
    if pic:
        out["picture"] = {"release": pic["release"] if cat.release(pic["release"])[1] else None, "name": pic.get("name"),
                          "interval": pic["interval"], "rows": pic["rows"]}
    return out
