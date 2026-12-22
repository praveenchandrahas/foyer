"""Foyer's own state (state.json): watchlist, pins (your chosen release and track), corrected TMDB matches, settings,
and watch history. History is merged with mpv-shelf's history.json, which shelf.lua writes for any library file mpv
plays: per file, the newer entry wins, so Continue Watching agrees whichever way a film was started."""
import hashlib
import json
import os
import threading
import time

WATCHED_PCT = 0.92
RESUME_MIN_S = 60


class Store:
    def __init__(self, cfg):
        self.path = os.path.join(cfg["data_dir"], "state.json")
        self.shelf_path = cfg["shelf_history"]
        self.library = cfg["library"].rstrip("/")
        self.lock = threading.RLock()
        self._shelf, self._shelf_mtime = {}, None
        try:
            with open(self.path) as f:
                self.s = json.load(f)
        except (OSError, ValueError):
            self.s = {}
        for k in ("watchlist", "pins", "match", "history", "settings", "scenes", "scene_attempts"):
            self.s.setdefault(k, {})
        self.s["settings"].setdefault("intro", "")
        self.changed = 0

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.s, f, separators=(",", ":"))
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
            out = dict(self._shelf_history())
            for p, h in self.s["history"].items():
                if p not in out or (h.get("updated") or 0) >= (out[p].get("updated") or 0):
                    out[p] = h
            return out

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
                self.s["pins"][tid] = {"release": release, "aid": aid}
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
    def add_scene(self, tid, name, pos, release, season=None, episode=None, source=None, dur=None):
        """A named moment. For a series it belongs to one episode; `source` says who placed it ("you", "scene book", "Gemini Vision"),
        `dur` is the length of the version it was placed on, so another version of the same length can reuse the time."""
        with self.lock:
            sid = hashlib.sha1(f"{tid}|{name}|{pos}|{time.time()}".encode()).hexdigest()[:10]
            x = {"sid": sid, "name": name.strip()[:80] or "Scene", "pos": round(max(0.0, float(pos)), 1), "release": release,
                 "added": int(time.time())}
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

    def edit_scene(self, tid, sid, name=None, pos=None, delete=False):
        with self.lock:
            lst = self.s["scenes"].get(tid, [])
            for x in list(lst):
                if x["sid"] == sid:
                    if delete:
                        lst.remove(x)
                    else:
                        if name is not None:
                            x["name"] = name.strip()[:80] or x["name"]
                        if pos is not None:
                            x["pos"] = round(max(0.0, float(pos)), 1)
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
