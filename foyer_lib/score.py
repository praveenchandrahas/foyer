"""The score: what the room did with each second of a film, written down while it plays.

While a title from the library plays, Foyer reads theater-ctld's level stream (what CamillaDSP sent to each speaker,
after EQ and bass management, 20 times a second) and folds it into one row per second of film time, as mpv reports it:
the highest peak and the mean RMS of each channel, with mpv's volume and mute, since the meters sit after the volume
control. Paused and buffering time is skipped. One file per title (scores/<key>.json.gz in the data folder), keyed by the
film and not by the file, so it follows the film to a new copy as the watch history does. A second already in the score
is kept: a later showing fills only the seconds the earlier ones missed.

The levels are what left for the speakers, not what arrived at the seat. Nothing here is in the audio path, and a
recorder that fails, or is refused by the daemon (it serves four level streams at once), never stops a film: it says
why on the showing's receipt, and nothing it didn't read is filled in."""
import gzip
import json
import math
import os
import re
import threading
import time

FLOOR_DB = -120.0                   # CamillaDSP reports silence as a very large negative number
STALE_S = 2.5                       # the player's position is older than this: the second can't be told
RETRY_S = 5.0                       # after a refused or broken level stream
STATUS_S = 10.0                     # how often the rig's status is read during a showing (for the clipped-sample count)
FLUSH_S = 120.0                     # a showing's rows are saved this often, so a crash loses little
KEEP_DONE_S = 600                   # a closed showing's receipt waits this long for the play log to ask for it
_save_lock = threading.Lock()


def _db(x):
    return max(FLOOR_DB, float(x))


def _power(db):
    return 10.0 ** (db / 10.0)


class Fold:
    """Level samples in, one row per second of film out: {"p": [peak dB per channel], "r": [mean RMS dB], "n": samples,
    "v": volume, "m": 1 when muted}. A second that is already kept (`have`, or earlier in this showing) is not taken again,
    so jumping back and watching a stretch twice doesn't change it."""

    def __init__(self, have=()):
        self.rows, self.have = {}, set(have)
        self.sec, self.acc = None, None

    def add(self, sec, peak, rms, vol=None, mute=None):
        if sec != self.sec:
            self._close()
            self.sec = sec
            if sec in self.rows or sec in self.have:
                return
            self.acc = {"p": [_db(x) for x in peak], "e": [_power(_db(x)) for x in rms], "n": 0, "v": vol, "m": bool(mute)}
        if self.acc is None:
            return
        a = self.acc
        if a["n"]:
            a["p"] = [max(o, _db(x)) for o, x in zip(a["p"], peak)]
            a["e"] = [o + _power(_db(x)) for o, x in zip(a["e"], rms)]
        a["n"] += 1
        if vol is not None:
            a["v"] = vol
        a["m"] = a["m"] or bool(mute)

    def _close(self):
        a = self.acc
        if a:
            row = {"p": [round(x, 1) for x in a["p"]], "r": [round(10 * math.log10(e / a["n"]), 1) if e > 0 else FLOOR_DB for e in a["e"]],
                   "n": a["n"]}
            if a["v"] is not None:
                row["v"] = round(a["v"])
            if a["m"]:
                row["m"] = 1
            self.rows[self.sec] = row
        self.acc = None

    def close(self):
        self._close()
        self.sec = None

    def take(self, upto=None):
        """The finished rows (all, or those before second `upto`), handed over once: they are kept as `have` from then on."""
        out = {s: r for s, r in self.rows.items() if upto is None or s < upto}
        for s in out:
            del self.rows[s]
        self.have.update(out)
        return out


# ------------------------------------------------------------------ the score files
def safe(key):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(key))[:120]


def path(data_dir, key):
    return os.path.join(data_dir, "scores", safe(key) + ".json.gz")


def load(data_dir, key):
    """The score of one title, or None. {"key", "title", "channels": [names], "rows": {"<second>": row}, "showings": [...]}"""
    try:
        with gzip.open(path(data_dir, key), "rt", encoding="utf-8") as f:
            s = json.load(f)
        return s if isinstance(s, dict) and isinstance(s.get("rows"), dict) else None
    except (OSError, ValueError, EOFError):
        return None


def merge(data_dir, key, title, channels, rows, showing=None, plan=None):
    """Add a showing's rows to the title's score: seconds it already holds are kept. Channels are matched by name, so a
    layout that gains a speaker adds a column rather than shifting the others. Written whole and then renamed."""
    with _save_lock:
        s = load(data_dir, key) or {"v": 1, "key": key, "title": title, "channels": [], "rows": {}, "showings": []}
        if title:
            s["title"] = title
        col = {n: i for i, n in enumerate(s["channels"])}
        for n in channels:
            if n not in col:
                col[n] = len(s["channels"])
                s["channels"].append(n)
        width = len(s["channels"])
        if plan:                                    # each channel's role and direction, as the layout gave them
            have = {p.get("name"): p for p in s.get("plan") or [] if isinstance(p, dict)}
            have.update({p["name"]: p for p in plan if isinstance(p, dict) and p.get("name")})
            s["plan"] = [have.get(n) or {"name": n} for n in s["channels"]]
        for sec, row in rows.items():
            k = str(int(sec))
            if k in s["rows"]:
                continue
            out = dict(row)
            for f in ("p", "r"):
                v = [None] * width
                for n, x in zip(channels, row[f]):
                    v[col[n]] = x
                out[f] = v
            s["rows"][k] = out
        if showing:
            s["showings"].append(showing)
        p = path(data_dir, key)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(s, f, separators=(",", ":"))
        os.replace(tmp, p)
        return s


def seconds(data_dir, key):
    s = load(data_dir, key)
    return {int(k) for k in s["rows"]} if s else set()


# ------------------------------------------------------------------ while a film plays
def _rig_summary(st):
    """The rig's setting at the start of a showing, from theater-ctld's status: what the receipt says it was."""
    if not st or not st.get("ok"):
        return None
    dsp, eq, src = st.get("dsp") or {}, st.get("eq") or {}, (st.get("mpv") or {}).get("source") or {}
    out = {"profile": dsp.get("profile"), "mode": dsp.get("pmode"), "eq": eq.get("switch"), "flavours": dsp.get("flavours"),
           "engine": (dsp.get("engine") or {}).get("state"), "source": src.get("why"), "layout": (st.get("layout") or {}).get("name")}
    return {k: v for k, v in out.items() if v not in (None, "", {})}


def _clipped(st):
    v = ((st or {}).get("live") or {}).get("clipped_samples") if (st or {}).get("ok") else None
    return v if isinstance(v, int) else None


class Showing:
    def __init__(self, key, path_, title, have):
        self.key, self.path, self.title = key, path_, title
        self.fold = Fold(have)
        self.channels = None
        self.plan = None                    # [{"name", "role", "az"}] in channel order, from the layout line
        self.loudest = None
        self.frames = 0
        self.skipped = {}                   # level frames not taken, by why: kept with the showing, to find out what went wrong
        self.why = None                     # why no levels were read, as the receipt will say it
        self.rig = None
        self.clip0 = self.clip1 = None
        self.stop = threading.Event()
        self.lock = threading.Lock()        # the reader folds while close() or a flush takes the rows
        self.saved = 0
        self.flushed = time.time()


class Recorder:
    """Follows the player and writes a score for whatever title of the library is on. `player` needs `now` (with "at", the
    time of the reading) and `cur` (with "info"); `rig` needs on(), status() and levels()."""

    def __init__(self, cfg, rig, player):
        self.dir, self.rig, self.player = cfg["data_dir"], rig, player
        self.on = bool(cfg.get("scores", True))
        self.lock = threading.Lock()
        self.cur = None
        self.done = {}                      # path -> (closed at, receipt)
        self._thread = None
        self.hold = None                    # a callable: while it says so (a blind test), nothing is written

    def start(self):
        if self.on and not self._thread:
            self._thread = threading.Thread(target=self._watch, daemon=True)
            self._thread.start()

    def _watch(self):
        while True:
            try:
                self.tick()
            except Exception as e:          # the recorder must never be what stops anything else
                print("foyer: the score recorder:", repr(e), flush=True)
            time.sleep(0.5)

    def tick(self):
        now, cur = self.player.now or {}, self.player.cur or {}
        info = cur.get("info") or {}
        p = now.get("path") if now.get("playing") else None
        if self.hold and self.hold():           # playings under settings the score doesn't keep
            p = None
        s = self.cur
        if s and s.path != p:
            self.close(s.path, keep=True)
            s = None
        if s:
            if time.time() - s.flushed > FLUSH_S:
                self._flush(s)
            return
        if p and cur.get("path") == p and info.get("score") and not cur.get("intro") and now.get("pos") is not None:
            self._open(p, info)

    def _open(self, p, info):
        s = Showing(info["score"], p, info.get("title"), seconds(self.dir, info["score"]))
        with self.lock:
            self.cur = s
        threading.Thread(target=self._read, args=(s,), daemon=True).start()
        threading.Thread(target=self._status, args=(s,), daemon=True).start()

    def _status(self, s):
        first = True
        while not s.stop.is_set():
            try:
                st = self.rig.status() if self.rig.on() else None
            except Exception:
                st = None
            if first:
                s.rig, s.clip0, first = _rig_summary(st), _clipped(st), False
            c = _clipped(st)
            if c is not None:
                s.clip1 = c
            s.stop.wait(STATUS_S)

    def _read(self, s):
        """Read the level stream for as long as the showing lasts; when it's refused or breaks, say why and try again."""
        while not s.stop.is_set():
            if not self.rig.on():
                s.why = "the Sound page is off (rig_url is empty in foyer.ini)"
                return
            g = None
            try:
                g = self.rig.levels()
                buf = b""
                for chunk in g:
                    buf += chunk
                    *events, buf = buf.split(b"\n\n")
                    for ev in events:
                        self._event(s, ev)
                    if s.stop.is_set():
                        break
                else:
                    s.why = s.why or "theater-ctld ended the level stream"
            except Exception as e:
                msg = str(e)
                if "429" in msg:
                    s.why = "theater-ctld refused another level stream (it serves four at once)"
                elif isinstance(e, OSError):
                    s.why = f"theater-ctld's level stream couldn't be read ({msg or type(e).__name__})"
                else:
                    s.why = f"the level stream broke ({type(e).__name__})"
            finally:
                if g is not None:
                    g.close()
            s.stop.wait(RETRY_S)

    def _event(self, s, ev):
        data = b"".join(ln[5:].strip() for ln in ev.split(b"\n") if ln.startswith(b"data:"))
        if not data:
            return
        try:
            j = json.loads(data)
        except ValueError:
            return
        if not isinstance(j, dict):
            return
        if isinstance(j.get("layout"), list):
            names = [str(x) for x in j["layout"]]
            if s.channels and names != s.channels:      # the layout changed mid-film: keep what was read under the old names
                self._flush(s, everything=True)
            s.channels = names
            by_port = {c.get("port"): c for c in j.get("channels") or [] if isinstance(c, dict)}
            s.plan = [{"name": n, **({"role": by_port[i].get("role"), "az": by_port[i].get("az")} if i in by_port else {})}
                      for i, n in enumerate(names)]
            return
        if not j.get("ok"):
            s.why = j.get("reason") or "theater-ctld sent no levels"
            return
        peak, rms = j.get("peak"), j.get("rms")
        if peak is None or rms is None:                 # CamillaDSP answers, but has no levels: it isn't processing
            s.skipped["no levels"] = s.skipped.get("no levels", 0) + 1
            if not s.frames:
                s.why = "CamillaDSP gave no levels (it wasn't processing sound)"
            return
        if not s.channels or not isinstance(peak, list) or not isinstance(rms, list) or not (len(peak) == len(rms) == len(s.channels)):
            return self._skip(s, "shape")
        now = self.player.now or {}
        if now.get("path") != s.path:
            return self._skip(s, "another file")
        if now.get("paused") or now.get("buffering") or now.get("pos") is None:
            return self._skip(s, "paused or waiting")
        t = j.get("t") if isinstance(j.get("t"), (int, float)) else time.time()
        ahead = t - (now.get("at") or 0)
        if not -0.5 <= ahead <= STALE_S:
            return self._skip(s, "position too old" if ahead > 0 else "position ahead of the level")
        sec = int(now["pos"] + max(0.0, ahead))
        with s.lock:
            s.fold.add(sec, peak, rms, now.get("volume"), now.get("mute"))
        s.frames += 1
        s.why = None
        s.loudest = [max(a, _db(b)) for a, b in zip(s.loudest, peak)] if s.loudest and len(s.loudest) == len(peak) else [_db(b) for b in peak]

    @staticmethod
    def _skip(s, why):
        s.skipped[why] = s.skipped.get(why, 0) + 1

    def _flush(self, s, everything=False, showing=None):
        s.flushed = time.time()
        with s.lock:
            if everything:
                s.fold.close()
            rows = s.fold.take(None if everything else s.fold.sec)
            if (rows or showing) and s.channels:
                try:
                    merge(self.dir, s.key, s.title, s.channels, rows, showing, s.plan)
                    s.saved += len(rows)
                except (OSError, ValueError) as e:
                    print("foyer: a score wasn't saved:", e, flush=True)

    def close(self, p, keep=False):
        """The showing of `p` is over: save its rows and give its receipt (for the play log's line), or None. `keep`: it
        ended by itself (the recorder noticed first), so the receipt waits for the play log to ask for it."""
        with self.lock:
            s = self.cur if self.cur and self.cur.path == p else None
            if s:
                self.cur = None
            for k in [k for k, (at, _) in self.done.items() if time.time() - at > KEEP_DONE_S]:
                del self.done[k]
            if not s:
                hit = self.done.pop(p, None)
                return hit[1] if hit else None
        s.stop.set()
        showing = {"at": int(time.time()), "frames": s.frames}
        if s.skipped:
            showing["skipped"] = dict(s.skipped)
        if s.why and not s.frames:
            showing["why"] = s.why
        self._flush(s, everything=True, showing=showing)
        room = {"secs": s.saved}
        if s.rig:
            room["rig"] = s.rig
        if s.loudest and s.channels:
            room["loudest"] = dict(zip(s.channels, [round(x, 1) for x in s.loudest]))
        else:
            room["why"] = s.why or "no levels arrived while the film played"
        if s.frames and s.clip0 is not None and s.clip1 is not None and s.clip1 >= s.clip0:      # a count from a DSP that wasn't processing isn't a zero
            room["clipped"] = s.clip1 - s.clip0
        if keep:
            with self.lock:
                self.done[p] = (time.time(), room)
        return room
