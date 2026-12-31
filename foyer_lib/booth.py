"""Booth mode: what the laptop shows while a film plays, dimmed, like a projection booth. The page draws the room with each
speaker lit by theater-ctld's live levels, the film's Score with a playhead, and what is coming up. This is the last part:
the film's notable moments, worked out once from what was measured, so the page can count down to the next ones.

A moment is a stretch of the film that stands out against the rest of that same film: the ceiling well above its usual
level, the sub well above its usual level, a sudden rise after a quiet stretch, a long near-black stretch of picture (the
projector's weak spot). Each is found from the levels the film page draws (render.levels_for: a recorded score, else the
rendered levels) and from the picture lane, never guessed: a film with neither has no moments, and the page says so.

Beside them, the heads-up: the film's next sound or music cue from its kept SDH subtitles ("tires screeching" in 8 s).
Cues only, never what is said or sung, so it gives no lines away; and not the noises people make (grunts, sighs, gasps,
"speaking Russian"), which would bury the sounds the room plays. On the 36 films' kept files that keeps 4,349 of 10,654
sound and music cues, a median of 114 a film."""
import os
import re
import threading

from . import ask, cues as cuelib, lanes, render, score

TOP_PCT = 0.95                      # a stretch is "well above its usual level" in the loudest 5 % of the film's seconds ...
CEIL_MIN_DB = -45.0                 # ... and at least this loud (a ceiling that only whispers has no moments)
SUB_MIN_DB = -40.0
RUN_MIN_S = 3                       # ... for at least this long (one missing second allowed)
APART_S = 45                        # moments of one kind at least this far apart; the stronger is kept
JUMP_DB = 18.0                      # a rise: this much above the loudest of the 10 s before
DARK_MIN_S = 60
MAX_EACH = 40                       # at most this many moments of each kind
CUE_GAP_S = 4                       # cues closer than this to the one before are folded into it
CUE_SAME_S = 30                     # the same cue again within this is left out ("[beeping]" every few seconds)
# The noises people make, by stem: a cue made only of these (and the words around them) is no heads-up.
BODY = re.compile(r"^(grunt|sigh|pant|chuckl|groan|gasp|breath|laugh|exhal|inhal|scoff|whisper|yelp|sniff|throat|clear|sob|cr(y|ie)|chok|"
                  r"think|speak|murmur|mutter|giggl|snicker|snort|hum|whimper|moan|kiss|swallow|gulp|stammer|stutter|cough|sneez|yawn|"
                  r"yell|scream|shout|grumbl|exclaim|whoop|wince|strain|stifl|retch|vomit|spit|smack)")
CROWD = {"people", "crowd", "crowds", "audience", "children", "men", "women", "soldiers", "everyone"}       # a crowd's noise is a sound
FILLER = {"softly", "heavily", "deeply", "loudly", "quietly", "sharply", "nervously", "both", "all", "he", "she", "they", "continues",
          "continuing", "in", "and", "his", "her", "their", "lips", "mouth", "throat", "clears", "clearing", "inaudible", "on", "over", "recording", "radio", "phone", "tv", "intercom"}


def heads_up(cs):
    """A film's split subtitles (foyer_lib/cues.py) -> [{"at", "kind": "sound" | "music", "text"}]: the cues a heads-up
    counts down to. A cue of a name and a noise ("Cooper sighs") is a noise; "all cheering" is not. A one-word cue counts only when it names a sound ("explosions", "beeping"): a capitalised name before
    a line ("[Miles] Okay") is read as a sound by the parser, and single verbs in -s are mostly people's noises."""
    out = []
    for c in cs or []:
        named = [g["title"].lower() for g in c["songs"]]           # a named song stands for the music cue that named it
        found = [("sound", x) for x in c["sounds"]]
        found += [("music", "“%s”%s" % (g["title"], " by " + g["artist"] if g.get("artist") else "")) for g in c["songs"]]
        found += [("music", x) for x in c["music"] if not any(t in x for t in named)]
        for kind, text in found:
            words = re.findall(r"[a-z']+", text.lower())
            if kind == "sound":
                noise = [bool(BODY.match(w)) or w in FILLER or (w.endswith("ly") and len(w) > 4) for w in words]
                # people's noises, also with a name in front ("cooper sighs", "mann grunting"); "how it reaches us" alone
                if not words or words[0] in ("speaking", "speaks") or all(noise) or (len(words) > 1 and all(noise[1:]) and words[0] not in CROWD):
                    continue
                if len(words) == 1 and not (words[0] in cuelib.SOUNDS or words[0].rstrip("s") in cuelib.SOUNDS
                                            or (words[0].endswith("ing") and len(words[0]) > 5)):
                    continue
            if out and c["at"] - out[-1]["at"] < CUE_GAP_S:
                continue
            if any(o["text"] == text and c["at"] - o["at"] < CUE_SAME_S for o in out[-6:]):
                continue
            out.append({"at": c["at"], "kind": kind, "text": text})
    return out


def _pct(vals, p):
    vs = sorted(v for v in vals if v is not None)
    return vs[min(len(vs) - 1, int(p * len(vs)))] if vs else None


def _runs(series, end, at_least):
    """[(start, length, loudest)] where series (second -> dB) is at least `at_least`, a missing second bridged once."""
    out, i = [], 0
    while i < end:
        v = series.get(i)
        if v is None or v < at_least:
            i += 1
            continue
        st, top, gap, j = i, v, 0, i + 1
        while j < end:
            w = series.get(j)
            if w is not None and w >= at_least:
                top, gap = max(top, w), 0
            elif w is None and gap == 0:
                gap = 1
            else:
                break
            j += 1
        k = j - st - gap
        if k >= RUN_MIN_S:
            out.append((st, k, top))
        i = j
    return out


def _apart(items, gap=APART_S, n=MAX_EACH):
    """Keep the strongest of moments closer than `gap` to each other, then put them back in time order."""
    kept = []
    for it in sorted(items, key=lambda x: -x["value"]):
        if all(abs(it["at"] - k["at"]) >= gap for k in kept):
            kept.append(it)
        if len(kept) >= n:
            break
    return sorted(kept, key=lambda x: x["at"])


def _group(s, group):
    chans, plans = s.get("channels") or [], s.get("plan") or []
    idx = [i for i, n in enumerate(chans) if lanes.group_of(n, plans[i] if i < len(plans) else None) == group]
    out = {}
    for k, row in (s.get("rows") or {}).items():
        r = row.get("r") or []
        v = ask._db_sum([r[i] for i in idx if i < len(r)])
        if v is not None:
            out[int(k)] = v
    return out


def moments(levels, pic, upto=None):
    """The film's moments, in time order: [{"at", "len", "kind", "label", "value", "text"}]."""
    out = []
    if levels and levels.get("rows"):
        end = max(int(k) for k in levels["rows"]) + 1
        for kind, label, floor in (("ceiling", "Overhead", CEIL_MIN_DB), ("sub", "Sub", SUB_MIN_DB)):
            series = _group(levels, kind)
            top = _pct(series.values(), TOP_PCT)
            if top is None:
                continue
            found = [{"at": st, "len": k, "kind": kind, "label": label, "value": round(v, 1),
                      "text": f"{'the ceiling' if kind == 'ceiling' else 'the sub'} up to {v:.0f} dBFS RMS for {k} s"}
                     for st, k, v in _runs(series, end, max(top, floor))]
            out += _apart(found)
        every = {}
        for k, row in levels["rows"].items():
            v = ask._db_sum(row.get("r") or [])
            if v is not None:
                every[int(k)] = v
        if not levels.get("sampled"):                # held between samples, a rise would only be where one sample meets the next
            rises = []
            for t in range(ask.JUMP_QUIET_S, end):
                if t not in every:
                    continue
                quiet = [every.get(x) for x in range(t - ask.JUMP_QUIET_S, t)]
                if None in quiet:
                    continue
                j = every[t] - max(quiet)
                if j >= JUMP_DB:
                    rises.append({"at": t, "len": 1, "kind": "jump", "label": "Jump", "value": round(j, 1),
                                  "text": f"+{j:.0f} dB after {ask.JUMP_QUIET_S} s of quiet"})
            out += _apart(rises)
    if pic and pic.get("rows"):
        rows, iv = pic["rows"], float(pic["interval"])
        rows = rows[:ask.credits_at(rows, iv) if upto is None else upto]
        ok = [bool(r) and r[5] >= ask.DARK_SHARE for r in rows]
        i = 0
        dark = []
        while i < len(ok):
            if not ok[i]:
                i += 1
                continue
            j = i
            while j < len(ok) and ok[j]:
                j += 1
            if (j - i) * iv >= DARK_MIN_S:
                dark.append({"at": int(i * iv), "len": int((j - i) * iv), "kind": "dark", "label": "Dark", "value": round((j - i) * iv),
                             "text": f"{int((j - i) * iv // 60)} min {int((j - i) * iv % 60):02d} s near black: the projector's weak spot"})
            i = j
        out += dark[:MAX_EACH]
    return sorted(out, key=lambda x: (x["at"], x["kind"]))


class Booth:
    """Moments per film, worked out again only when its levels or its picture lane have changed."""

    def __init__(self, cat):
        self.cat = cat
        self.lock = threading.Lock()
        self.cache = {}

    def _stamp(self, key):
        d = self.cat.cfg["data_dir"]
        out = []
        subs = getattr(self.cat, "subs", None)
        for p in (score.path(d, key), render.path(d, key), self.cat.lane.path(key), subs.file(key) if subs else None):
            if p is None:
                out.append(None)
                continue
            try:
                out.append(os.stat(p).st_mtime)
            except OSError:
                out.append(None)
        return tuple(out)

    def for_title(self, tid):
        """{"tid", "title", "moments", "source", "picture", "cues"} or None for a title that isn't in the library."""
        t = self.cat.titles.get(tid)
        if not t:
            return None
        key = self.cat.score_key(t)
        stamp = self._stamp(key)
        with self.lock:
            hit = self.cache.get(key)
            if hit and hit[0] == stamp:
                return hit[1]
        levels, source = render.levels_for(self.cat.cfg["data_dir"], key)
        pic = self.cat.lane.get(key) if t["kind"] in ("film", "concert") else None
        m = t.get("meta") or {}
        out = {"tid": tid, "title": m.get("title") or t.get("title"), "moments": moments(levels, pic, self.cat.credits_index(key, pic) if pic else None), "source": source, "picture": bool(pic)}
        subs = getattr(self.cat, "subs", None)
        out["cues"] = heads_up(subs.cues(key)) if subs and t["kind"] in ("film", "concert", "episode") else []
        with self.lock:
            self.cache[key] = (stamp, out)
        return out

    def now(self):
        """What the booth needs about what's playing now: the player's position and the film's moments."""
        n = dict(self.cat.player.now or {"playing": False})
        out = {"now": {k: n.get(k) for k in ("playing", "id", "title", "pos", "dur", "paused", "volume", "mute", "buffering")}}
        if n.get("playing") and n.get("id"):
            out["film"] = self.for_title(n["id"])
        return out
