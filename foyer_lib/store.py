"""Foyer's own state (state.json): watchlist, pins (your chosen release and track), corrected TMDB matches, settings,
scenes, the reel, and watch history. History is merged with mpv-shelf's history.json, which shelf.lua writes for any library file mpv
plays: per file, the newer entry wins, so Continue Watching agrees whichever way a film was started.

History is kept per file. Beside it, `seen` keeps what was last seen of each film and episode, whichever file that was in,
so a film stays watched, and a half-watched one keeps its place, when its copy is replaced by another (see follow())."""
import hashlib
import json
import os
import shutil
import threading
import time

UNSET = object()                # "leave it as it is", where None means "take it away"
WATCHED_PCT = 0.92
RESUME_MIN_S = 60
SAMPLE_OPEN_S = 12 * 3600       # a scene left open longer than this was cut off by a crash
KEEP_BACKUPS = 30              # one a day


def is_moment(sid):
    """A reel item that is a stretch of a title (from Ask the library), not a saved scene."""
    return isinstance(sid, str) and sid.startswith("m:")


class Store:
    def __init__(self, cfg):
        self.path = os.path.join(cfg["data_dir"], "state.json")
        self.shelf_path = cfg["shelf_history"]
        self.library = cfg["library"].rstrip("/")
        self.lock = threading.RLock()
        self._shelf, self._shelf_mtime = {}, None
        self.backups = os.path.join(cfg["data_dir"], "backups")
        self.notice = None                  # something about the saved state the page should tell once
        self.s = self._load()
        for k in ("watchlist", "pins", "match", "history", "settings", "scenes", "scene_attempts", "samples", "seen", "reel"):
            self.s.setdefault(k, {})
        self.s["settings"].setdefault("intro", "")
        self.changed = 0
        self._seen_changed = False

    # ------------------------------------------------------------ the file, and its daily copies
    @staticmethod
    def _read(path):
        with open(path, encoding="utf-8") as f:
            s = json.load(f)
        if not isinstance(s, dict) or not all(isinstance(v, dict) for v in s.values()):
            raise ValueError("not Foyer's state")
        return s

    def _copies(self):
        """The daily copies, newest first."""
        try:
            return [os.path.join(self.backups, n) for n in sorted(os.listdir(self.backups), reverse=True)
                    if n.startswith("state-") and n.endswith(".json")]
        except FileNotFoundError:
            return []

    def _load(self):
        """The saved state. A damaged file is set aside, never overwritten, and the newest good daily copy takes its place. Any
        other failure to read it (permissions, a disk error) stops Foyer: starting empty would replace it at the next save."""
        aside = None
        try:
            s = self._read(self.path)
            self._backup()
            return s
        except FileNotFoundError:
            pass
        except ValueError as e:
            aside = f"{self.path}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
            os.replace(self.path, aside)
            print(f"foyer: {self.path} is damaged ({e}); kept as {aside}", flush=True)
        for c in self._copies():
            try:
                s = self._read(c)
            except (OSError, ValueError):
                continue
            shutil.copy2(c, self.path)
            self.notice = f"Your lists, history and scenes couldn't be read, so Foyer went back to the copy {os.path.basename(c)}"
            print("foyer:", self.notice, flush=True)
            return s
        if aside:
            self.notice = f"Your lists, history and scenes couldn't be read, and there is no copy to go back to. The damaged file is kept: {aside}"
        return {}

    def _backup(self):
        """Keep today's first good state.json. A failure here must not stop a save."""
        dest = os.path.join(self.backups, f"state-{time.strftime('%Y-%m-%d')}.json")
        if os.path.exists(dest) or not os.path.exists(self.path):
            return
        try:
            os.makedirs(self.backups, exist_ok=True)
            shutil.copy2(self.path, dest + ".tmp")
            os.replace(dest + ".tmp", dest)
            for old in self._copies()[KEEP_BACKUPS:]:
                os.remove(old)
        except OSError as e:
            print("foyer: no daily copy of state.json:", e, flush=True)

    def save(self):
        with self.lock:
            self._backup()
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.s, f, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            self.changed = time.time()

    # ------------------------------------------------------------ history
    def _shelf_history(self):
        try:
            m = os.path.getmtime(self.shelf_path)
        except OSError:
            return {}
        if m != self._shelf_mtime:
            try:
                with open(self.shelf_path) as f:
                    raw = json.load(f)
                self._shelf = {os.path.join(self.library, rel): h for rel, h in raw.items() if isinstance(h, dict)}
            except (OSError, ValueError):
                self._shelf = {}
            self._shelf_mtime = m
        return self._shelf

    def history(self):
        """{absolute path: {pos, dur, watched, updated}}, newest of Foyer's and mpv-shelf's per file."""
        with self.lock:
            samples = self.s["samples"]             # what mpv-shelf noted while only a scene was on doesn't count
            out = {p: h for p, h in self._shelf_history().items() if not (p in samples and self._sampled(samples[p], h))}
            for p, h in self.s["history"].items():
                if p not in out or (h.get("updated") or 0) >= (out[p].get("updated") or 0):
                    out[p] = h
            return out

    @staticmethod
    def _sampled(w, h):
        return w["from"] <= (h.get("updated") or 0) <= (w.get("until") or float("inf"))

    def begin_sample(self, path):
        """A scene or chapter starts: until end_sample(), where the file is doesn't count as your place in the film."""
        with self.lock:
            now, w, real = int(time.time()), self.s["samples"].get(path), self.history().get(path)
            if real:                                # the shelf is about to write over its own note of it
                self.s["history"][path] = real
            old = self._shelf_history().get(path)
            self.s["samples"][path] = {"from": w["from"] if w and old and self._sampled(w, old) else now}
            self.save()

    def sampling(self, path):
        w = self.s["samples"].get(path)
        return bool(w and "until" not in w and time.time() - w["from"] < SAMPLE_OPEN_S)

    def end_sample(self, path, keep=False):
        """The scene is over; or, with `keep`, it turned into watching the film, and the place counts from here on."""
        with self.lock:
            w = self.s["samples"].get(path)
            if not w or "until" in w:
                return
            if keep:
                del self.s["samples"][path]
            else:
                w["until"] = int(time.time()) + 5       # the shelf writes its last note as the player closes
            self.save()

    def record(self, path, pos, dur, ended=False):
        if not path:
            return
        with self.lock:
            h = dict(self.history().get(path) or {})
            if ended or (dur and pos / dur >= WATCHED_PCT):
                h.update(watched=True, pos=0, dur=dur or h.get("dur"))
            elif pos >= RESUME_MIN_S:
                h.update(watched=False, pos=round(pos, 1), dur=dur)
            else:
                h.update(pos=0, dur=dur)
            h["updated"] = int(time.time())
            self.s["history"][path] = h
            self.save()

    def set_watched(self, paths, watched):
        with self.lock:
            now = int(time.time())
            for p in paths:
                h = dict(self.history().get(p) or {})
                h.update(watched=bool(watched), pos=0, updated=now)
                self.s["history"][p] = h
            self.save()

    # ------------------------------------------------------------ what was seen of a film, whichever file it was in
    def follow(self, keys, live):
        """`keys` name one film or episode (it can have more than one name: Foyer's own id, and TMDB's). `live` is the newest
        history among the copies that are there now, as {pos, dur, watched, updated, path, three}, or None. It is remembered
        under every key. Returns what was remembered before when that is newer than `live`: the copy it was watched in is
        gone, and its place and its tick are to be carried to a copy that is there. keep_seen() saves what changed."""
        with self.lock:
            seen = self.s["seen"]
            old = max((seen[k] for k in keys if k in seen), key=lambda h: h.get("updated") or 0, default=None)
            newest = live if live and (not old or (live.get("updated") or 0) >= (old.get("updated") or 0)) else old
            if newest:
                for k in keys:
                    if seen.get(k) != newest:
                        seen[k] = dict(newest)
                        self._seen_changed = True
            return old if newest is old and old is not live else None

    def keep_seen(self):
        with self.lock:
            if self._seen_changed:
                self._seen_changed = False
                self.save()

    # ------------------------------------------------------------ the rest
    def toggle_watchlist(self, tid, on=None):
        with self.lock:
            wl = self.s["watchlist"]
            on = (tid not in wl) if on is None else on
            if on:
                wl[tid] = int(time.time())
            else:
                wl.pop(tid, None)
            self.save()
            return on

    def set_pin(self, tid, release=None, aid=None):
        with self.lock:
            if release:
                self.s["pins"][tid] = {"release": release, "aid": aid, "at": int(time.time())}
            else:
                self.s["pins"].pop(tid, None)
            self.save()

    def set_match(self, tid, kind=None, tmdb_id=None):
        with self.lock:
            if tmdb_id:
                self.s["match"][tid] = {"kind": kind, "id": int(tmdb_id)}
            elif kind == "none":
                self.s["match"][tid] = {"none": True}
            else:
                self.s["match"].pop(tid, None)
            self.save()

    # ------------------------------------------------------------ scenes: named jump points inside a film
    def add_scene(self, tid, name, pos, release, season=None, episode=None, source=None, dur=None, end=None):
        """A named moment. For a series it belongs to one episode; `source` says who placed it ("you", "scene book", "Gemini Vision"),
        `dur` is the length of the version it was placed on, so another version of the same length can reuse the time.
        `end` is where it ends, for a reel; without one the scene only has a start."""
        with self.lock:
            sid = hashlib.sha1(f"{tid}|{name}|{pos}|{time.time()}".encode()).hexdigest()[:10]
            x = {"sid": sid, "name": name.strip()[:80] or "Scene", "pos": round(max(0.0, float(pos)), 1), "release": release,
                 "added": int(time.time())}
            if end is not None and float(end) > x["pos"]:
                x["end"] = round(float(end), 1)
            if season is not None:
                x["season"], x["episode"] = int(season), int(episode)
            if source:
                x["source"] = source
            if dur:
                x["dur"] = round(float(dur), 1)
            self.s["scenes"].setdefault(tid, []).append(x)
            self.s["scenes"][tid].sort(key=lambda x: (x.get("season", 0), x.get("episode", 0), x["pos"]))
            self.save()
            return sid

    def edit_scene(self, tid, sid, name=None, pos=None, delete=False, end=UNSET):
        """`end` None takes the scene's end away. An end that isn't after the start is dropped."""
        with self.lock:
            lst = self.s["scenes"].get(tid, [])
            for x in list(lst):
                if x["sid"] == sid:
                    if delete:
                        lst.remove(x)
                        self.s["reel"]["items"] = [i for i in self.reel() if not (i["t"] == tid and i.get("s") == sid)]
                    else:
                        if name is not None:
                            x["name"] = name.strip()[:80] or x["name"]
                        if pos is not None:
                            x["pos"] = round(max(0.0, float(pos)), 1)
                        if end is not UNSET:
                            x.pop("end", None)
                            if end is not None:
                                x["end"] = round(float(end), 1)
                        if x.get("end") is not None and x["end"] <= x["pos"]:
                            del x["end"]
                    break
            lst.sort(key=lambda x: (x.get("season", 0), x.get("episode", 0), x["pos"]))
            if not lst:
                self.s["scenes"].pop(tid, None)
            self.save()

    def has_scene_near(self, tid, pos, season=None, episode=None, tol=45.0):
        with self.lock:
            for x in self.s["scenes"].get(tid, []):
                if season is not None and (x.get("season") != int(season) or x.get("episode") != int(episode)):
                    continue
                if abs(float(x.get("pos", 0)) - float(pos)) <= tol:
                    return True
            return False

    # ------------------------------------------------------------ the reel: scenes and clips to play one after another
    def reel(self):
        """[{"t": title id, "s": scene id}] in playing order; an item without "s" is a whole clip, and one whose "s" starts
        with "m:" is a moment that isn't a saved scene: {"t", "s", "at", "to", "r": the copy, "n": what it is}."""
        return list(self.s["reel"].get("items") or [])

    def reel_set(self, tid, sid=None, on=None, extra=None):
        """Put it in the reel (at the end) or take it out; `on` None switches. True when it is in afterwards."""
        with self.lock:
            items = self.reel()
            have = [i for i in items if i["t"] == tid and i.get("s") == sid]
            on = (not have) if on is None else on
            if on and not have:
                items.append(dict({"t": tid, "s": sid}, **(extra or {})) if sid else {"t": tid})
            elif not on:
                items = [i for i in items if i not in have]
            self.s["reel"]["items"] = items
            self.save()
            return on

    def reel_move(self, tid, sid, by):
        """Earlier (by < 0) or later in the reel, as far as it goes."""
        with self.lock:
            items = self.reel()
            at = next((n for n, i in enumerate(items) if i["t"] == tid and i.get("s") == sid), None)
            if at is None:
                return
            items.insert(max(0, min(len(items) - 1, at + int(by))), items.pop(at))
            self.s["reel"]["items"] = items
            self.save()

    def reel_clear(self):
        with self.lock:
            self.s["reel"]["items"] = []
            self.save()

    def record_scene_attempt(self, tid, status, method="", count=0, error=None):
        with self.lock:
            self.s["scene_attempts"][tid] = {
                "at": int(time.time()),
                "status": status,
                "method": method,
                "n": int(count),
                "error": error,
            }
            self.save()

    def set_setting(self, k, v):
        with self.lock:
            self.s["settings"][k] = v
            self.save()
