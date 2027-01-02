"""The catalogue: scan + TMDB + tracks + ranking + history, turned into what the browser shows.

Background workers fill in TMDB details and read tracks; the page asks for /api/library again when the version changes.
"""
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time

from . import ask, autoscene, blind, booth, browse, cachelimit, faces, follow, gemreader, lab, lanes, names, offsite, picture, playlog, plots, probe, rank, realdebrid, render, rig, scan, scenesearch, score, scripts, seekpack, shapes, sources, story, subs, store, tickets, tmdb, webdav, where
from .playback import Playback
from .store import is_moment
from .player import Player, clock

INDIAN = {"te", "hi", "ta", "ml", "kn", "bn", "mr", "pa", "gu"}
SCAN_FORMAT = 2                 # raise it when scan.build() changes what it returns
OBJECT_CHIPS = ("Atmos", "DTS:X", "Auro-3D")
OPEN_MATTE = re.compile(r"open[ ._-]?matte", re.I)
SHAPE_OSD = 61                  # the id of the film's shape on mpv's picture (osd-overlay)
REEL_WHOLE = ("demo", "clip", "music", "test", "intro")        # what goes into a reel as it is; of a film, only scenes do


def derived_groups(m):
    """Your genre groups, filled from TMDB when no rule names the film."""
    g = set(m.get("genres") or [])
    kw = " ".join(m.get("keywords") or []).lower()
    out = []
    if m.get("lang") in INDIAN:
        out.append("Indian Cinema")
    if "superhero" in kw or "based on comic" in kw or "marvel cinematic universe" in kw or "dc extended universe" in kw:
        out.append("Superheroes & Comic")
    if "Science Fiction" in g:
        out.append("Sci-Fi & Space")
    if g & {"Action", "Thriller", "Crime"}:
        out.append("Action & Thriller")
    if g & {"Fantasy", "Adventure"}:
        out.append("Fantasy & Adventure")
    if g & {"Drama", "History", "War"}:
        out.append("Drama & History")
    if g & {"Horror", "Mystery"}:
        out.append("Horror & Suspense")
    if g & {"Animation", "Family"}:
        out.append("Animation & Family")
    if "Documentary" in g:
        out.append("Documentary")
    return out


class Catalog:
    def __init__(self, cfg):
        self._thumb_locks, self._thumb_locks_lock = {}, threading.Lock()
        self.cfg = cfg
        self.store = store.Store(cfg)
        self.tmdb = tmdb.Tmdb(cfg["tmdb_key"], cfg["region"])
        self.meta_path = os.path.join(cfg["data_dir"], "meta.json")
        try:
            with open(self.meta_path) as f:
                self.meta = json.load(f)
        except (OSError, ValueError):
            self.meta = {}
        self.lock = threading.RLock()
        self.version = 0            # changes only when what the browser shows changes, and survives a restart
        self.scan_path = os.path.join(cfg["cache_dir"], "scan.json")
        self.raw = {"items": []}
        self.titles = {}            # id -> assembled title (full)
        self.by_path = {}           # path -> {"id", "release", ...} for the player
        self.by_release = {}        # release id -> (its title, the release)
        self.index_gz = b""
        self.dirty = threading.Event()
        self.meta_status = {"pending": 0, "done": 0, "error": None}
        self.scan_status = {"at": 0, "files": 0, "running": False}
        self.prober = probe.Prober(cfg["data_dir"], on_change=lambda p: self.dirty.set())
        self.player = Player(cfg, self.store, self.lookup_path)
        self.player.on_mark = self._mark_from_player
        self.playback = Playback(self)
        self.player.on_go_on = self._go_on_from_player
        self.player.on_saved = self.dirty.set          # a film was stopped: its card, and what is remembered of it, follow in a moment
        self.player.on_played = self._log_play
        self.offsite = offsite.Offsite(cfg, self.store)
        self.pictures = cachelimit.Limit(cfg)
        self.rig = rig.Rig(cfg)
        self.lab = lab.Lab(cfg, self.player)
        self.wall = tickets.Wall(self)
        self.booth = booth.Booth(self)
        self.game = where.Game(self)
        self.follow = follow.Follow(self)
        self.finder = scenesearch.SceneSearch(cfg, self)
        self.shapes = shapes.Shapes(cfg, self)
        self.subs = subs.Subs(cfg, self)
        self.plots = plots.Plots(cfg, self)
        self.scripts = scripts.Scripts(cfg, self)
        self.story = story.Story(cfg, self)
        self.reader = gemreader.GeminiReader(cfg, self)
        self.recorder = score.Recorder(cfg, self.rig, self.player)
        self.faces = faces.Faces(cfg, self)
        self.lane = picture.Lane(cfg, self)
        self.renderer = render.Renderer(cfg, self)
        self.asker = ask.Asker(self)
        self.blind = blind.BlindTests(self)
        self.recorder.hold = self.blind.holds
        self.player.on_faces = self._faces_from_player
        self.player.on_shape = self.shape_in_player
        self.player.relayed = self.playback.relayed_path
        self.dav = webdav.from_config(cfg)
        self.rd = realdebrid.from_config(cfg)            # Real-Debrid's own links, for the renderer (see realdebrid.py)
        if self.dav:
            self.prober.other_way = self.dav.available
        self.online = sources.Online(self)
        self.browse = browse.Browse(self)
        self._chapters = {}
        self._disc_durs = {}
        self.bd3d = None
        p3d = shutil.which("mpv-object-audio-3d")
        if p3d:
            cand = os.path.join(os.path.dirname(os.path.realpath(p3d)), "bd3d.py")
            self.bd3d = cand if os.path.exists(cand) else None
        self.meta_queue = []
        self.meta_cv = threading.Condition()
        self.autoscene_status = {
            "enabled": bool(cfg["auto_scenes"]),
            "gemini": bool(cfg["gemini_key"]),
            "pending": 0,
            "done": 0,
            "running": None,
            "error": None,
        }
        self._scene_queue = []
        self._scene_cv = threading.Condition()
        threading.Thread(target=self._meta_worker, daemon=True).start()
        threading.Thread(target=self._scene_worker, daemon=True).start()
        threading.Thread(target=self._assembler, daemon=True).start()

    # ------------------------------------------------------------ scanning
    def _scan_key(self):
        """What a saved scan depends on besides the files: change any of it and the saved one is not used."""
        c = self.cfg
        try:
            rules = os.path.getmtime(c["rules"]) if c["rules"] else None
        except OSError:
            rules = None
        return json.loads(json.dumps([SCAN_FORMAT, c["library"], c["extra"], c["curated"], sorted(c["skip"]), c["rules"], rules,
                                      c["intros"], c["intro_skip"], c["intro_tests"], c["intro_titles"]]))

    def load_saved_scan(self):
        """Show the last scan's catalogue straight away; the rescan that follows corrects it."""
        try:
            with open(self.scan_path, encoding="utf-8") as f:
                saved = json.load(f)
            if saved["key"] != self._scan_key():
                return False
            with self.lock:
                self.raw = saved["raw"]
            self.assemble()
            return True
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            if not isinstance(e, FileNotFoundError):
                print("foyer: saved scan not used:", repr(e))
            with self.lock:
                self.raw = {"items": []}
            return False

    def _save_scan(self, raw):
        try:
            if not os.listdir(self.cfg["library"]):          # the mount is down: keep the last good scan
                return
            tmp = self.scan_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"key": self._scan_key(), "raw": raw}, f, separators=(",", ":"))
            os.replace(tmp, self.scan_path)
        except OSError as e:
            print("foyer: scan not saved:", repr(e))

    def rescan(self):
        if self.scan_status["running"]:
            return
        self.scan_status["running"] = True
        try:
            raw = scan.build(self.cfg)
            with self.lock:
                self.raw = raw
                self.scan_status.update(at=int(time.time()), files=sum(len(i.get("releases") or []) +
                                        sum(len(r) for s in (i.get("seasons") or {}).values() for r in s.values()) for i in raw["items"]))
            self.assemble()
            self._save_scan(raw)
            self._queue_meta()
            self._queue_probes()
        finally:
            self.scan_status["running"] = False

    def _queue_probes(self):
        if not self.cfg["probe"]:
            return
        first, multi, single, eps = [], [], [], []
        for t in self.titles.values():
            rels = t.get("releases") or []
            if t["kind"] in ("intro", "test"):
                first += rels
            elif t["kind"] in ("film", "concert"):
                flat = [r for r in rels if not r.get("disc")]
                (multi if len(flat) > 1 else single).extend(flat)
            elif t["kind"] == "show":
                seen = set()
                for s in t.get("seasons_raw", {}).values():
                    for ep in s.values():
                        for r in ep:
                            folder = os.path.dirname(r["path"])
                            if folder not in seen:
                                seen.add(folder)
                                eps.append(r)
        key = lambda r: -r.get("mtime", 0)
        self.prober.want(first + sorted(multi, key=key) + sorted(single, key=key) + eps)

    # ------------------------------------------------------------ metadata
    def meta_key(self, t):
        m = self.store.s["match"].get(t["id"])
        if m and m.get("id"):
            return f"{m['kind']}:{m['id']}"
        kind = "tv" if t["kind"] == "show" else "movie"
        return f"{kind}|{t['key']}|{t.get('year') or ''}"

    def _queue_meta(self):
        if not self.tmdb.ok():
            self.meta_status["error"] = "No TMDB key"
            return
        jobs = []
        for t in self.titles.values():
            if t["kind"] not in ("film", "show", "concert"):
                continue
            if (self.store.s["match"].get(t["id"]) or {}).get("none"):
                continue
            k = self.meta_key(t)
            m = self.meta.get(k)                   # "lite": only what a demo clip of this film needed; a film gets it all
            need_seasons = []
            if t["kind"] == "show" and m and m.get("tmdb_id"):
                need_seasons = [s for s in t.get("seasons_raw", {}) if s not in (m.get("seasons") or {})]
            if m is None or m.get("lite") or (m.get("miss") and time.time() - m.get("at", 0) > tmdb.RETRY_MISS_S) or need_seasons:
                jobs.append(("title", t["id"]))
        clip_films = {}
        for t in self.titles.values():
            if t["kind"] == "clip" and not t.get("fid"):
                k = f"movie|{t['key']}|{t.get('year') or ''}"
                if k not in self.meta:
                    clip_films[k] = (t.get("film"), t.get("year"))
        for k, (title, year) in clip_films.items():
            jobs.append(("clipfilm", (k, title, year)))
        with self.meta_cv:
            self.meta_queue = jobs
            self.meta_status["pending"] = len(jobs)
            self.meta_cv.notify_all()

    def _meta_worker(self):
        while True:
            with self.meta_cv:
                while not self.meta_queue:
                    self.meta_cv.wait()
                job = self.meta_queue.pop(0)
                self.meta_status["pending"] = len(self.meta_queue)
            try:
                self._meta_job(job)
                if self.meta_status["done"] % 10 == 0 or not self.meta_queue:
                    self._save_meta()
                    self.dirty.set()
            except Exception as e:             # this thread fetches every title's details: nothing may end it
                print("foyer: film details not saved:", repr(e), flush=True)

    def _meta_job(self, job):
        """One title's details. Whatever goes wrong is noted for the page, and the title is asked again at the next scan."""
        name = ""
        try:
            if job[0] == "title":
                t = self.titles.get(job[1])
                if t:
                    name = t.get("title") or ""
                    self._fetch_title(t)
            else:
                k, title, year = job[1]
                name = title or ""
                c = self.tmdb.find(title or "", year, "movie")
                self.meta[k] = ({"tmdb_id": c[0]["id"], "title": c[0]["title"], "year": c[0]["year"], "poster": c[0]["poster"],
                                 "backdrop": c[0]["backdrop"], "lite": True, "at": int(time.time())}
                                if c else {"miss": True, "at": int(time.time())})
            self.meta_status["done"] += 1
            self.meta_status["error"] = None
        except PermissionError as e:
            self.meta_status["error"] = str(e)
            with self.meta_cv:
                self.meta_queue = []
        except tmdb.Offline as e:
            self.meta_status["error"] = str(e)
            time.sleep(30)
        except Exception as e:                 # an answer Foyer didn't expect, for this one title
            self.meta_status["error"] = f"TMDB's details for {name or 'one title'} couldn't be used"
            print(f"foyer: {self.meta_status['error']}: {e!r}", flush=True)

    def _fetch_title(self, t):
        k = self.meta_key(t)
        m = self.store.s["match"].get(t["id"])
        tid = m["id"] if m and m.get("id") else None
        # a single file can be a whole series joined into one: it's matched to the series but still plays as one title
        joined = t["kind"] != "show" and bool(tid) and m.get("kind") == "tv"
        kind = "tv" if t["kind"] == "show" or joined else "movie"
        if not tid:
            old = self.meta.get(k)
            tid = old.get("tmdb_id") if old and not old.get("miss") else None
        if not tid and kind == "movie":
            seed = self._shelf_seed(t)
            tid = seed
        if not tid:
            c = self.tmdb.find(t["title"], t.get("year"), kind, t.get("imdb"))
            if t["kind"] == "concert" and not c:
                c = self.tmdb.find(t["title"], None, kind)
            tid = c[0]["id"] if c else None
        if not tid:
            self.meta[k] = {"miss": True, "at": int(time.time())}
            return
        d = self.tmdb.movie(tid) if kind == "movie" else self.tmdb.tv(tid, sorted(t.get("seasons_raw", {}), key=int))
        if d and joined:
            d["runtime"] = None                    # TMDB gives one episode's length; the file's own is the right one
        self.meta[k] = d or {"miss": True, "at": int(time.time())}

    def _shelf_seed(self, t):
        if not hasattr(self, "_seeds"):
            try:
                with open(os.path.join(os.path.dirname(self.cfg["shelf_history"]), "meta.json")) as f:
                    items = json.load(f).get("items", {})
                self._seeds = {k: v.get("tmdb_id") for k, v in items.items() if isinstance(v, dict) and v.get("tmdb_id")}
            except (OSError, ValueError):
                self._seeds = {}
        return self._seeds.get(f"film|{t['key']}|{t.get('year') or ''}")

    def _save_meta(self):
        with self.lock:
            tmp = self.meta_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.meta, f, separators=(",", ":"))
            os.replace(tmp, self.meta_path)

    def rematch(self, tid, kind, tmdb_id):
        t = self.titles.get(tid)
        if not t:
            return False
        self.store.set_match(tid, kind, tmdb_id)
        self._fetch_title(t)
        self._save_meta()
        self.assemble()
        return True

    # ------------------------------------------------------------ assembling
    def _assembler(self):
        while True:
            self.dirty.wait()
            time.sleep(3)                      # gather a burst of probe/meta results into one rebuild
            self.dirty.clear()
            try:
                self.assemble()
            except Exception as e:             # keep serving the last good catalogue
                print("foyer: assemble failed:", repr(e))

    def assemble(self):
        with self.lock:
            raw = json.loads(json.dumps(self.raw["items"]))       # a private copy to decorate
            probes = {}
            for t in raw:
                for r in self._all_releases(t):
                    p = self.prober.get(r)
                    if p:
                        probes[r["id"]] = p
            hist = self.store.history()
            streamed = {os.path.basename(p): h for p, h in hist.items() if p.startswith("stream:/")}   # watched before it was on the mount
            pins = self.store.s["pins"]
            prefs = {k: self.cfg[k] for k in ("prefer_original_audio", "prefer_imax", "display")}
            titles = {}
            # metadata, then one card per TMDB title (a 3D copy with an odd name joins its film)
            by_tmdb = {}
            for t in raw:
                if t["kind"] == "show":
                    t["seasons_raw"] = t.pop("seasons")
                m = self.meta.get(self.meta_key(t)) if t["kind"] in ("film", "show", "concert") else None
                t["meta"] = m if m and not m.get("miss") else None
                if t["meta"] and t["kind"] != "show":
                    tk = tmdb.key(t)
                    if tk in by_tmdb:
                        host = by_tmdb[tk]
                        host["releases"] += t["releases"]
                        host["curated"] = sorted(set(host["curated"]) | set(t["curated"]))
                        host["added"] = max(host["added"], t["added"])
                        host["groups"] = sorted(set(host["groups"]) | set(t["groups"]))
                        host.setdefault("merged", []).append(t["id"])
                        continue
                    by_tmdb[tk] = t
                titles[t["id"]] = t
            # pins and matches made on a card that was later merged follow it
            film_by_key = {}
            for t in titles.values():
                if t["kind"] == "film":
                    film_by_key.setdefault((t["key"], t.get("year")), t["id"])
                    if t.get("meta"):
                        mk = (names.normalise_key(t["meta"].get("title") or ""), t["meta"].get("year"))
                        film_by_key.setdefault(mk, t["id"])
            by_path, by_release = {}, {}
            for t in titles.values():
                m = t.get("meta") or {}
                lang = m.get("lang")
                pid = t["id"]
                if t.get("merged"):
                    for old in t["merged"]:
                        if old in pins and pid not in pins:
                            pins[pid] = pins[old]
                if t["kind"] in ("film", "concert", "intro"):
                    rank.rank_title(t, probes, pins, prefs, orig_lang=lang, runtime_min=m.get("runtime"))
                elif t["kind"] == "show":
                    t["seasons"] = {}
                    for sn, eps in t["seasons_raw"].items():
                        for en, rels in eps.items():
                            ep = {"id": t["id"] + f"-{sn}-{en}", "kind": "film", "releases": rels}
                            folder_probe = {}
                            for r in rels:
                                if r["id"] not in probes:
                                    sib = next((probes[x["id"]] for x in self._show_siblings(t, r) if x["id"] in probes), None)
                                    if sib:
                                        folder_probe[r["id"]] = sib
                            rank.rank_title(ep, {**probes, **folder_probe}, pins, prefs, orig_lang=lang, runtime_min=m.get("runtime"))
                            t["seasons"].setdefault(sn, {})[en] = ep["releases"]
                elif t["kind"] in ("clip",):
                    t["fid"] = film_by_key.get((t["key"], t.get("year")))
                for r in self._all_releases(t):
                    h = hist.get(r["path"]) or streamed.get(os.path.basename(r["path"]))
                    if h:
                        r["hist"] = h
                    info = {"id": t["id"], "release": r["id"], "kind": t["kind"], "disc": bool(r.get("disc")),
                            "title": (m.get("title") or t.get("title")), "poster": m.get("poster"), "backdrop": m.get("backdrop")}
                    if t["kind"] == "show":
                        info["episode"], info["season"] = r.get("_ep"), r.get("_s")
                    if t["kind"] != "intro":
                        info["score"] = self.score_key(t) + (f"-{r.get('_s')}-{r.get('_ep')}" if t["kind"] == "show" else "")
                    by_path[r["path"]] = info
                    by_release.setdefault(r["id"], (t, r))
                    for c in r.get("copies") or []:
                        by_path[c] = info
                if t["kind"] in ("film", "concert", "show"):
                    self._follow(t)
            self.store.keep_seen()
            # scene clips belong to their film's page too
            for t in titles.values():
                if t["kind"] == "clip" and t.get("fid") and t["fid"] in titles:
                    titles[t["fid"]].setdefault("clips", []).append(t["id"])
            self.titles = titles
            self.by_path, self.by_release = by_path, by_release
            index = {"items": [self.summary(t, hist) for t in titles.values()],
                     "settings": self.store.s["settings"], "scenes": self.scene_list(), "reel": self.reel_list(),
                     "labels": {"intros": self.cfg["intros_title"], "find": self.online.on(), "reel_s": self.cfg.get("reel_scene") or 180,
                                "sound": self.rig.on(), "faces": self.faces.installed(), "scenesearch": self.finder.installed()}}
            # title pages are cached against the version too, so it covers everything they are made from
            state = {k: v for k, v in self.store.s.items() if k != "scene_attempts"}
            seen = json.dumps([index, titles, probes, state], separators=(",", ":"), default=str)
            version = hashlib.sha1(seen.encode()).hexdigest()[:16]
            if version != self.version:
                index = {"version": version, "generated": int(time.time()), **index}
                self.index_gz = gzip.compress(json.dumps(index, separators=(",", ":")).encode(), 6)
                self.version = version
        if self.cfg["auto_scenes"]:
            self._queue_autoscenes()

    # ------------------------------------------------------------ auto scenes
    def _eligible_for_autoscene(self, tid, t, force=False, now=None):
        if t.get("kind") not in ("film", "concert", "show"):
            return False
        if not t.get("meta"):
            return False
        if self.store.s.get("scenes", {}).get(tid):
            return False
        if not force:
            att = self.store.s.get("scene_attempts", {}).get(tid)
            if att:
                if att.get("status") in ("ok", "empty"):
                    return False
                if att.get("status") == "error" and (now or time.time()) - (att.get("at") or 0) < 6 * 3600:
                    return False
        if t["kind"] == "show":
            return True
        rel, _ = autoscene.best_flat_release(t)
        if not rel:
            return False
        dur = rel.get("dur") or (self.prober.get(rel) or {}).get("dur")
        return bool(dur and dur >= 300)

    def _queue_autoscenes(self, force=False):
        now = time.time()
        book = autoscene.load_scenebook(self.cfg.get("scenebook", ""))
        has_gemini = bool(self.cfg.get("gemini_key"))
        store_dir = self.cfg.get("seekthumbs_store", "")
        store_lib = self.cfg.get("seekthumbs_library") or self.cfg.get("library", "")
        cands = []
        with self._scene_cv:
            existing_q = set(self._scene_queue)
            for tid, t in list(self.titles.items()):
                if tid in existing_q:
                    continue
                if not self._eligible_for_autoscene(tid, t, force=force, now=now):
                    continue
                m = t.get("meta") or {}
                in_book = autoscene._tmdb_key(t) in book
                if in_book:
                    wave = 0
                elif not has_gemini or t["kind"] == "show":
                    continue
                else:
                    rel, sibs = autoscene.best_flat_release(t)
                    if not rel:
                        continue
                    dur = rel.get("dur") or (self.prober.get(rel) or {}).get("dur") or 0
                    has_st = bool(store_dir) and autoscene.has_seekthumbs(rel["path"], store_dir, store_lib, sib_paths=[s["path"] for s in sibs])
                    if has_st:
                        wave = 1
                    elif (m.get("votes") or 0) >= 20 and dur >= 2400:
                        wave = 2
                    else:
                        continue
                cands.append((wave, -(m.get("votes") or 0), tid))
            cands.sort()
            for _, _, tid in cands:
                self._scene_queue.append(tid)
            queued = len(cands)
            self.autoscene_status["pending"] = len(self._scene_queue)
            self.autoscene_status["enabled"] = bool(self.cfg["auto_scenes"])
            self.autoscene_status["gemini"] = has_gemini
            if queued:
                self._scene_cv.notify_all()
        return queued

    def queue_all_autoscenes(self):
        return self._queue_autoscenes(force=True)

    def find_scenes(self, tid, force=True):
        return autoscene.discover_for_title(self, tid, force=force, allow_ffmpeg=True)

    def _scene_worker(self):
        while True:
            with self._scene_cv:
                while not self._scene_queue:
                    self.autoscene_status["running"] = None
                    self.autoscene_status["pending"] = 0
                    self._scene_cv.wait()
                tid = self._scene_queue.pop(0)
                self.autoscene_status["pending"] = len(self._scene_queue)
                t = self.titles.get(tid)
                self.autoscene_status["running"] = (t.get("meta") or {}).get("title") or (t or {}).get("title") if t else tid
            try:
                store_dir = self.cfg.get("seekthumbs_store", "")
                store_lib = self.cfg.get("seekthumbs_library") or self.cfg.get("library", "")
                allow_ff = True
                if t and t.get("kind") != "show" and store_dir:
                    rel, sibs = autoscene.best_flat_release(t)
                    if rel and autoscene.has_seekthumbs(rel["path"], store_dir, store_lib, sib_paths=[s["path"] for s in sibs]):
                        allow_ff = False
                res = autoscene.discover_for_title(self, tid, force=False, allow_ffmpeg=allow_ff)
                self.autoscene_status["done"] += 1
                if res.get("ok"):
                    self.autoscene_status["error"] = None
                if res.get("method") == "gemini":
                    time.sleep(5.0)
            except (autoscene.AuthError, autoscene.ModelError) as e:
                self.autoscene_status["error"] = str(e)
                with self._scene_cv:
                    self._scene_queue.clear()
                    self.autoscene_status["pending"] = 0
            except autoscene.RateLimitError as e:
                self.autoscene_status["error"] = str(e)
                with self._scene_cv:
                    self._scene_queue.insert(0, tid)
                    self.autoscene_status["pending"] = len(self._scene_queue)
                time.sleep(65.0)
            except Exception as e:
                self.autoscene_status["error"] = str(e)[:200]
                self.store.record_scene_attempt(tid, "error", method="auto", error=str(e)[:200])

    # ------------------------------------------------------------ watched, and where you stopped, stay with the film
    def _follow(self, t):
        """History is kept per file, and files come and go: a copy is replaced by a better one, a debrid link by another.
        What was last seen of a film (or an episode) is remembered beside it, under Foyer's id for the title and under TMDB's
        (a new copy with an odd name can get another id). When the copy it was seen in is gone, the tick and the place are
        carried to the best copy that is there, of the same kind (flat or 3D) if there is one."""
        m = t.get("meta") or {}
        ids = [t["id"]] + ([f"tmdb-{'tv' if tmdb.key(t)[0] else 'movie'}-{m['tmdb_id']}"] if m.get("tmdb_id") else [])
        units = ([(f"-{sn}-{en}", rels) for sn, eps in t["seasons"].items() for en, rels in eps.items()] if t["kind"] == "show"
                 else [("", t.get("releases") or [])])
        for part, rels in units:
            last = max((r for r in rels if r.get("hist")), key=lambda r: r["hist"].get("updated") or 0, default=None)
            live = last and {**{k: last["hist"].get(k) for k in ("pos", "dur", "watched", "updated")},
                             "path": last["path"], "three": bool(last.get("is3d"))}
            old = self.store.follow([i + part for i in ids], live)
            if not old or not rels:
                continue
            flat = [r for r in rels if not r.get("disc")]
            r = next((x for x in flat if bool(x.get("is3d")) == bool(old.get("three"))), None) or (flat or rels)[0]
            pos, was, now = old.get("pos") or 0, old.get("dur"), r.get("dur")
            if pos and was and now and abs(now - was) > 30:           # another cut: about the same place, by running time
                pos = round(pos * now / was, 1)
            r["hist"] = {"watched": bool(old.get("watched")), "pos": pos, "dur": now or was, "updated": old.get("updated"), "carried": True}
            r["_gone"] = {"path": old.get("path"), "pos": old.get("pos") or 0}

    @staticmethod
    def score_key(t):
        """What a title's score is filed under: TMDB's id when it has one, so it follows the film to a copy with another
        name; Foyer's own id otherwise."""
        m = t.get("meta") or {}
        return f"tmdb-{'tv' if tmdb.key(t)[0] else 'movie'}-{m['tmdb_id']}" if m.get("tmdb_id") else t["id"]

    def last_showing(self, tid):
        """The latest sitting with this title in the play log, with its receipt, and how much of the film has a score."""
        t = self.titles.get(tid)
        if not t or t["kind"] not in ("film", "concert", "demo", "clip", "music", "test"):
            return None
        last = next((r for r in reversed(playlog.read(self.cfg["data_dir"])) if r.get("id") == tid), None)
        secs = len(score.seconds(self.cfg["data_dir"], self.score_key(t)))
        if not last and not secs:
            return None
        broke = self.wall.broken_by(last["at"], tid) if last else []
        return {"sitting": last, "scored": secs, "recording": self.recorder.on and self.rig.on(), "records": broke}

    def _show_siblings(self, t, r):
        folder = os.path.dirname(r["path"])
        for s in t["seasons_raw"].values():
            for rels in s.values():
                for x in rels:
                    if os.path.dirname(x["path"]) == folder:
                        yield x

    @staticmethod
    def _all_releases(t):
        if t.get("releases"):
            yield from t["releases"]
        for sn, s in (t.get("seasons") or t.get("seasons_raw") or {}).items():
            for en, rels in s.items():
                for r in rels:
                    r["_ep"], r["_s"] = en, sn
                    yield r

    def credits_index(self, key, pic):
        """The index of a picture lane's first end-credits thumbnail: where scene search found the credits by the
        picture (white text on a dark ground) when it has looked at these same thumbnails, else the lane's darkness
        rule, which is early on dark films and blind to credits that aren't dark."""
        rows = pic.get("rows") or []
        e = self.finder.index["films"].get(key) if getattr(self, "finder", None) else None
        if e and e.get("credits") == "picture" and e.get("made") == pic.get("made") and e.get("n") == len(rows) \
                and isinstance(e.get("upto"), int) and 0 < e["upto"] <= len(rows):
            return e["upto"]
        return ask.credits_at(rows, float(pic.get("interval") or 20))

    def lookup_path(self, path):
        online = getattr(self, "online", None)          # the player may ask before it is set, when a film is already on at start
        return self.by_path.get(path) or (online.by_path(path) if online else None)

    # ------------------------------------------------------------ what the browser gets
    def quality(self, t):
        """Badges for a card, from its best (rank 1) flat release, and whether a native object mix exists."""
        rels = [r for r in (t.get("releases") or []) if not r.get("is3d")] or (t.get("releases") or [])
        if t["kind"] == "show":
            rels = [rr[0] for s in t.get("seasons", {}).values() for rr in s.values() if rr][:1]
        if not rels:
            return {}
        b = rels[0]
        chips = b.get("chips") or []
        v = b.get("video") or {}
        res = "4K" if (v.get("h") or 0) >= 1600 or (v.get("w") or 0) >= 3000 else ("1080p" if v.get("h") else None)
        res = res or next((c for c in chips if c in ("4K", "1080p", "720p")), None)
        hdr = "DV" if (v.get("dv") or "DV" in chips) else ("HDR10+" if "HDR10+" in chips else ("HDR" if (v.get("hdr") or "HDR" in chips) else None))
        orig = b.get("original") or ""
        native = None
        if "Atmos" in orig:
            native = "Atmos"
        elif "DTS:X" in orig:
            native = "DTS:X"
        elif not orig and t["kind"] in ("demo", "clip", "music", "test"):
            native = next((c for c in chips if c in OBJECT_CHIPS), None)
        elif not orig and b.get("available") is None:
            native = next((c for c in chips if c in OBJECT_CHIPS), None)    # name only, until the tracks are read
        audio = orig or next((c for c in chips if c in ("Atmos", "DTS:X", "Auro-3D", "TrueHD", "DTS-HD MA", "DTS-HD", "DTS", "DD+", "DD")), None)
        open_matte = b.get("edition") == "Open Matte" or bool(OPEN_MATTE.search(f"{b.get('name') or ''} {b.get('file') or ''}"))
        probed_ar = picture.probe_aspect_ratio(v, is3d=bool(b.get("is3d")))
        lane = getattr(self, "lane", None)
        pic = lane.get(self.score_key(t)) if (lane and t.get("kind") in picture.KINDS) else None
        lane_ar = picture.aspect_ratio(pic)
        if pic and pic.get("release") == b.get("id") and lane_ar is not None:
            ar = lane_ar
        elif probed_ar is not None:
            ar = probed_ar
        elif lane_ar is not None and not (b.get("imax") or open_matte):
            ar = lane_ar
        else:
            ar = None
        tall = bool(b.get("imax") or open_matte or (ar is not None and ar <= picture.TALL_AR))
        return {"res": res, "hdr": hdr, "imax": bool(b.get("imax")), "tall": tall, "ar": ar,
                "remux": "REMUX" in chips, "a": audio, "obj": native,
                "up": any(r.get("added") for r in t.get("releases") or []),
                "d3": any(r.get("is3d") for r in t.get("releases") or []), "n": len(t.get("releases") or [])}

    def summary(self, t, hist):
        m = t.get("meta") or {}
        s = {"id": t["id"], "k": t["kind"], "t": m.get("title") or t.get("title") or "", "y": m.get("year") or t.get("year"),
             "add": t.get("added") or 0, "cur": t.get("curated") or []}
        if m:
            s.update(p=m.get("poster"), b=m.get("backdrop"), lg=m.get("logo"), r=m.get("rating"), v=m.get("votes"),
                     rt=m.get("runtime"), g=m.get("genres") or [], c=m.get("collection"), d=m.get("directors") or [],
                     ca=[c["name"] for c in (m.get("cast") or [])[:8]], l=m.get("lang"), ce=m.get("cert"),
                     kw=(m.get("keywords") or [])[:12], ov=(m.get("overview") or "")[:300], tg=m.get("tagline") or "",
                     ot=m.get("original_title") if m.get("original_title") != m.get("title") else None)
        if t["kind"] in ("film", "concert"):
            s["sh"] = t["groups"] if t.get("ruled") and t.get("groups") else derived_groups(m)
            if t["kind"] == "concert" and "Concerts & Documentaries" not in s["sh"]:
                s["sh"] = s["sh"] + ["Concerts & Documentaries"]
            if t.get("groups") and not t.get("ruled"):
                s["sh"] = sorted(set(s["sh"]) | set(t["groups"]))
            if t.get("franchise") and not s.get("c"):
                s["c"] = t["franchise"]
            s["fr"] = t.get("franchise")
        if t["kind"] in ("demo", "clip", "music", "test", "intro"):
            s["br"] = t.get("brand")
            s["fmt"] = t.get("fmt")
            r0 = (t.get("releases") or [{}])[0]
            s["th"] = r0.get("id")
            if t["kind"] == "clip":
                s["fm"] = t.get("film")
                s["fy"] = t.get("year")
                s["fid"] = t.get("fid")
                fm = self.meta.get(f"movie|{t['key']}|{t.get('year') or ''}")
                host = self.titles.get(t.get("fid")) if t.get("fid") else None
                hm = (host or {}).get("meta") or fm or {}
                if hm and not hm.get("miss"):
                    s["b"] = hm.get("backdrop")
                    s["p"] = hm.get("poster")
                s.pop("y", None)
            if t["kind"] == "intro" and r0.get("tag"):
                s["tg"] = r0["tag"]
            if t["kind"] == "test" and r0.get("tag"):
                s["t"] = r0["tag"]
            if r0.get("dur"):
                s["rt"] = max(1, round(r0["dur"] / 60))
                s["sec"] = r0["dur"]
        s["q"] = self.quality(t)
        s["is3d"] = bool(s["q"].get("d3"))
        if self.unreadable_title(t):
            s["dead"] = True
        # watch state: the most recently touched release of this title
        best_h, any_watched = None, False
        for r in self._all_releases(t):
            h = r.get("hist")
            if not h:
                continue
            any_watched = any_watched or h.get("watched")
            if not best_h or (h.get("updated") or 0) > (best_h.get("updated") or 0):
                best_h = dict(h, rel=r["id"])
        if t["kind"] == "show":
            s.update(self.show_progress(t))
        elif best_h:
            if best_h.get("pos") and best_h.get("dur") and not best_h.get("watched"):
                s["pr"] = round(best_h["pos"] / best_h["dur"], 3)
            s["w"] = bool(any_watched)
            s["lp"] = best_h.get("updated")
        if t["id"] in self.store.s["watchlist"]:
            s["wl"] = self.store.s["watchlist"][t["id"]]
        return s

    def unreadable_title(self, t):
        """True when every copy was tried and gave an error, on the mount and over WebDAV. A read that only timed out doesn't count."""
        rels = list(self._all_releases(t))
        if t["kind"] == "show":                   # one file per season folder is tried; it speaks for the folder
            tried = {}
            for r in rels:
                p = self.prober.get(r)
                if p:
                    tried[os.path.dirname(r["path"])] = p
            found = [tried.get(os.path.dirname(r["path"])) for r in rels]
        else:
            found = [self.prober.get(r) for r in rels]
        return bool(found) and all(p and not p.get("ok") and not p.get("elsewhere") and p.get("err") != "timed out" for p in found)

    def show_progress(self, t):
        eps = []
        for sn in sorted(t.get("seasons", {}), key=int):
            for en in sorted(t["seasons"][sn], key=int):
                rels = t["seasons"][sn][en]
                h = [r.get("hist") for r in rels if r.get("hist")]
                watched = any(x.get("watched") for x in h)
                last = max([x.get("updated") or 0 for x in h] or [0])
                pos = max(h, key=lambda x: x.get("updated") or 0) if h else None
                eps.append((int(sn), int(en), watched, last, pos))
        out = {"ns": len(t.get("seasons", {})), "ne": len(eps), "nw": sum(1 for e in eps if e[2])}
        touched = [e for e in eps if e[3]]
        if touched:
            out["lp"] = max(e[3] for e in touched)
            last = max(touched, key=lambda e: e[3])
            if last[4] and not last[2] and last[4].get("pos") and last[4].get("dur"):
                nxt = last
                out["pr"] = round(last[4]["pos"] / last[4]["dur"], 3)
            else:
                later = [e for e in eps if (e[0], e[1]) > (last[0], last[1]) and not e[2]]
                nxt = later[0] if later else None
            if nxt:
                sm = ((t.get("meta") or {}).get("seasons") or {}).get(str(nxt[0]), {})
                name = (sm.get("episodes") or {}).get(str(nxt[1]), {}).get("name")
                out["nx"] = {"s": nxt[0], "e": nxt[1], "n": name}
        out["w"] = bool(eps) and all(e[2] for e in eps)
        return out

    def detail(self, tid):
        t = self.titles.get(tid)
        if not t:
            return None
        m = t.get("meta") or {}
        out = {"summary": self.summary(t, None), "meta": {k: v for k, v in m.items() if k != "seasons"},
               "kind": t["kind"], "pin": self.store.s["pins"].get(tid), "match": self.store.s["match"].get(tid),
               "folder_title": t.get("title"), "year_on_disk": t.get("year")}
        pub = ("id", "name", "file", "size", "chips", "is3d", "layout", "disc", "edition", "imax", "rank", "reasons", "notes",
               "available", "probe_err", "original", "original_how", "added", "tracks", "subs", "play_aid", "hist", "dur",
               "video", "curated", "extras", "tag", "copies")
        clean = lambda r: {k: r[k] for k in pub if k in r}
        if t.get("releases"):
            out["releases"] = [clean(r) for r in t["releases"]]
            for k, mode in (("resume", None), ("resume3d", "3d")):
                r, pos = self.playback.resume_point(tid, t["releases"], mode)
                if r:
                    out[k] = {"release": r["id"], "pos": pos, "is3d": bool(r.get("is3d"))}
        if t["kind"] == "show":
            seasons = []
            sm_all = m.get("seasons") or {}
            for sn in sorted(t.get("seasons", {}), key=int):
                sm = sm_all.get(sn, {})
                eps = []
                for en in sorted(t["seasons"][sn], key=int):
                    em = (sm.get("episodes") or {}).get(en, {})
                    eps.append({"s": int(sn), "e": int(en), "name": em.get("name") or f"Episode {en}", "overview": em.get("overview"),
                                "still": em.get("still"), "air": em.get("air"), "runtime": em.get("runtime"),
                                "releases": [clean(r) for r in t["seasons"][sn][en]]})
                seasons.append({"n": int(sn), "name": sm.get("name") or f"Season {sn}", "poster": sm.get("poster"),
                                "overview": sm.get("overview"), "episodes": eps})
            out["seasons"] = seasons
        if t.get("clips"):
            out["clips"] = [self.summary(self.titles[c], None) for c in t["clips"] if c in self.titles]
        out["scenes"] = [x for x in self.scene_list() if x["tid"] == tid]
        out["showing"] = self.last_showing(tid)
        out["faces"] = self.faces.state(t)
        key = self.score_key(t)
        out["lanes"] = t["kind"] in picture.KINDS and bool(self.lane.get(key) or score.seconds(self.cfg["data_dir"], key)
                                                           or render.load(self.cfg["data_dir"], key) or render.choose(t)[0])
        return out

    def lanes(self, tid):
        t = self.titles.get(tid)
        return lanes.build(self, t) if t and t["kind"] in picture.KINDS else None

    def room_replay(self, tid, start=0, end=None):
        """For the room view: a stretch of the title's score, each speaker's RMS per second, and the picture lane's colour
        over it. Seconds no showing reached are left out; None when the title is unknown."""
        t = self.titles.get(tid)
        if not t:
            return None
        key, m = self.score_key(t), t.get("meta") or {}
        start = max(0, int(start or 0))
        end = int(end) if end is not None else start + 600
        end = max(start + 1, min(end, start + 3600))
        s = score.load(self.cfg["data_dir"], key)
        source = "recorded"
        if not s or not any(start <= int(k) < end for k in s["rows"]):
            s2 = render.filled(render.load(self.cfg["data_dir"], key))      # nothing recorded here: what was rendered from the file
            if s2:
                s, source = s2, "rendered"
        rows = {}
        if s:
            for k, row in s["rows"].items():
                if start <= int(k) < end:
                    rows[k] = row.get("r")
        pic = self.lane.get(key) if t["kind"] in picture.KINDS else None
        colour = None
        if pic:
            iv = float(pic["interval"])
            colour = {"interval": iv, "first": int(start // iv),
                      "rows": [(r[:4] if r else None) for r in pic["rows"][int(start // iv):int(end // iv) + 1]]}
        return {"tid": tid, "title": m.get("title") or t.get("title"), "start": start, "end": end,
                "channels": (s or {}).get("channels") or [], "rows": rows, "secs": len((s or {}).get("rows") or {}),
                "picture": colour, "source": source if s else None, "sampled": (s or {}).get("sampled") if source == "rendered" else None,
                "decoded": bool((s or {}).get("decoded")) if source == "rendered" else None}

    def _log_play(self, sitting):
        """One line in the play log for a sitting the player reports, named as the catalogue knows the file."""
        info = self.lookup_path(sitting["path"]) or {}
        rec = {k: v for k, v in sitting.items() if k != "path" and v not in (None, "", False)}
        rec.update(file=os.path.basename(sitting["path"]), id=info.get("id"), title=info.get("title"), kind=info.get("kind"))
        if info.get("kind") == "stream":                # not in the library (yet): what its ticket needs to name and show it
            rec.update(imdb=info.get("imdb"), poster=info.get("poster"))
        if info.get("season") is not None:
            rec.update(s=info["season"], e=info.get("episode"))
        try:
            room = self.recorder.close(sitting["path"])
        except Exception as e:                      # the receipt is extra: the line is written without it
            room = {"why": f"the recorder failed ({type(e).__name__})"}
        if room is not None:
            rec["receipt"] = {**(rec.get("receipt") or {}), "room": room}
        playlog.append(self.cfg["data_dir"], {k: v for k, v in rec.items() if v is not None})

    def _faces_from_player(self):
        try:
            self.faces.identify()
        except faces.FaceError as e:
            self.player.command(["show-text", f"Who's on screen: {e}", 5000])

    def shape_in_player(self):
        """Draw the playing film's arc on mpv's picture for OSD_S seconds (script-message foyer-shape): its story as read,
        with the turning points, else the feeling of its pictures; a marker for now. The reason in mpv's text when not."""
        pl = self.player
        now = pl.now or {}
        if not now.get("playing"):
            return False
        t = self.titles.get(now.get("id") or "")
        a = self.shapes.arcs(t) if t and t["kind"] == "film" else None
        f = self.shapes.feeling(t, a) if a else None
        if not (f and a.get("secs")):
            pl.command(["show-text", "No shape for this one: " + ("it isn't a film in the library" if not t or t["kind"] != "film"
                                                                   else "its pictures haven't been looked at yet"), 4000])
            return False
        arc, shape, src = f
        st = self.shapes.story(t) if src == "story" else None
        turns = [st["turning_points"][k]["slice"] for k, _, _ in story.TURNS] if st else None
        label = (f"{st['main_character']}'s story" if st else "Feeling of the pictures") + f" · {shape.get('name') or 'no clear shape'}"
        pos = now.get("pos")
        ass = shapes.osd(arc, pos / a["secs"] if isinstance(pos, (int, float)) else None, turns, label)
        w, h = shapes.OSD_RES
        # held on its own connection for OSD_S seconds: mpv takes a client's overlays away when it disconnects
        r = pl.overlay({"name": "osd-overlay", "id": SHAPE_OSD, "format": "ass-events", "data": ass, "res_x": w, "res_y": h, "z": 5},
                       shapes.OSD_S)
        return bool(r and r.get("error") == "success")

    def _go_on_from_player(self):
        try:
            self.playback.go_on()
        except ValueError as e:
            self.player.command(["show-text", str(e), 8000])

    def _mark_from_player(self, path, pos, info):
        if not info.get("id") or info.get("kind") not in ("film", "concert", "show"):
            return "Foyer: this file isn't a film in the library, so the scene wasn't saved"
        if info.get("disc"):
            return "Foyer: scenes can't be marked on a disc (it can't start at a time); save the disc as a file to use them"
        stamp = clock(pos)
        se = {}
        if info.get("kind") == "show" and info.get("season") is not None:
            se = {"season": info["season"], "episode": info["episode"]}
        self.store.add_scene(info["id"], f"Scene at {stamp}", pos, info.get("release"), **se)
        self.assemble()
        return f"Foyer: scene marked at {stamp} — rename it on the film's page"

    def disc_duration(self, path):
        """Cached duration (seconds) of the longest 3D playlist on a Blu-ray disc/ISO."""
        if not path or not self.bd3d:
            return None
        if path in self._disc_durs:
            return self._disc_durs[path]
        dur = None
        try:
            out = subprocess.run(["python3", "-I", self.bd3d, "dur", path],
                                 capture_output=True, text=True, timeout=30)
            if out.returncode == 0 and out.stdout.strip():
                dur = float(out.stdout.strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            dur = None
        self._disc_durs[path] = dur
        return dur

    def chapters(self, rid):
        """The chapter list of one version (read on demand, kept in memory): jump points the disc's authors made."""
        if rid in self._chapters:
            return self._chapters[rid]
        r = self.release(rid)[1]
        if not r or r.get("disc"):
            return []
        try:
            out = subprocess.run([probe.ffprobe_bin(), "-v", "error", "-probesize", "4M", "-show_chapters", "-of", "json", r["path"]],
                                 capture_output=True, text=True, timeout=40)
            ch = json.loads(out.stdout or "{}").get("chapters") or []
        except (OSError, ValueError, subprocess.SubprocessError):
            return []
        res = []
        for i, c in enumerate(ch):
            name = (c.get("tags") or {}).get("title") or ""
            if re.fullmatch(r"(?i)(chapter|chapitre|kapitel|cap[ií]tulo)?\s*0*\d+|\d{2}:\d{2}:\d{2}[.:]\d+", name.strip()):
                name = ""                                     # "Chapter 05" says nothing; the number is shown anyway
            res.append({"n": i + 1, "pos": round(float(c.get("start_time") or 0), 1), "name": name})
        self._chapters[rid] = res
        return res

    def scene_list(self):
        """Every scene bookmark, with the version it was set on (or the title's best version if that one is gone)."""
        out = []
        for tid, lst in self.store.s.get("scenes", {}).items():
            t = self.titles.get(tid)
            if not t:
                continue
            for x in lst:
                if "season" in x:
                    rels = ((t.get("seasons") or {}).get(str(x["season"])) or {}).get(str(x["episode"])) or []
                else:
                    rels = t.get("releases") or []
                if not rels:
                    continue
                ids = {r["id"]: r for r in rels}
                r = ids.get(x.get("release"))
                same = r is not None
                if not r and x.get("dur"):          # the version it was set on is gone: one of the same length keeps the times
                    r = next((y for y in rels if y.get("dur") and abs(y["dur"] - x["dur"]) < 2.5), None)
                    same = r is not None
                if not r:
                    r = next((y for y in rels if not y.get("is3d") and not y.get("disc")), rels[0])
                s = {"tid": tid, "sid": x["sid"], "name": x["name"], "pos": x["pos"], "release": r["id"], "same": same,
                     "relname": r.get("name"), "source": x.get("source", "you")}
                if x.get("end"):
                    s["end"] = x["end"]
                if "season" in x:
                    s["season"], s["episode"] = x["season"], x["episode"]
                    m = ((((t.get("meta") or {}).get("seasons") or {}).get(str(x["season"])) or {}).get("episodes") or {}).get(str(x["episode"])) or {}
                    s["epname"] = m.get("name")
                out.append(s)
        return out

    # ------------------------------------------------------------ the reel
    def reel_list(self):
        """The reel, without what has gone from the library since it was put in."""
        scenes = {(tid, x["sid"]) for tid, lst in self.store.s.get("scenes", {}).items() for x in lst}
        return [i for i in self.store.reel() if i["t"] in self.titles and
                (is_moment(i.get("s")) or ((i["t"], i["s"]) in scenes if i.get("s") else self.titles[i["t"]]["kind"] in REEL_WHOLE))]

    def reel_set(self, tid, sid=None, on=None):
        """Raises ValueError for what can't be in a reel."""
        t = self.titles[tid]
        if is_moment(sid):                       # it can only be taken out here: it goes in with its times, by reel_moment
            if on:
                raise ValueError("a moment goes in with reel_moment")
            return self.store.reel_set(tid, sid, False)
        if sid:
            if not any(x["sid"] == sid for x in self.store.s["scenes"].get(tid, [])):
                raise ValueError("no such scene")
        elif t["kind"] not in REEL_WHOLE:
            raise ValueError("of a film, a reel takes scenes, not the whole of it")
        return self.store.reel_set(tid, sid, on)

    def reel_moment(self, tid, start, end, rid=None, name=""):
        """Put a stretch of a title in the reel without making it a saved scene (from Ask the library). Raises ValueError."""
        t = self.titles[tid]
        start, end = float(start), float(end)
        if not (0 <= start < end) or end - start > 3600:
            raise ValueError("a moment runs from its start to a later end, an hour at most")
        r = self.release(rid)[1] if rid else None
        if r is not None and self.release(rid)[0] is not t:
            raise ValueError("that copy is of another title")
        r = r or next((x for x in t.get("releases") or [] if not x.get("disc") and not x.get("is3d")), None)
        sid = f"m:{int(start)}-{int(end)}"
        extra = {"at": int(start), "to": int(end), "r": r["id"] if r else None, "n": str(name or "")[:80]}
        return self.store.reel_set(tid, sid, True, extra)

    # ------------------------------------------------------------ one copy, by its id
    def release(self, rid):
        """(its title, the copy), or (None, None)."""
        return self.by_release.get(rid) or (None, None)

    def release_path(self, rid):
        r = self.release(rid)[1]
        return r["path"] if r else None

    # ------------------------------------------------------------ thumbnails for things TMDB does not know
    def thumb(self, rid, at=None):
        t, r = self.release(rid)
        if not r or (r.get("disc") and not self.bd3d):
            return None
        sibs = [x for x in self._all_releases(t) if x is not r and not x.get("disc")]
        d = os.path.join(self.cfg["cache_dir"], "thumb")
        dest = os.path.join(d, rid + (f"-{int(at)}" if at is not None else "") + ".jpg")
        if os.path.exists(dest):
            cachelimit.used(dest)
            return dest
        with self._thumb_locks_lock:                   # two requests for the same new frame: the second waits for the first
            lock = self._thumb_locks.setdefault(dest, threading.Lock())
        with lock:
            return self._make_thumb(r, dest, at, sibs)

    def _store_frame(self, r, at, sibs):
        """A picture from the seekthumbs store: this release's, else another release of the same film with the same running time."""
        store = os.path.expanduser(self.cfg["seekthumbs_store"])
        lib = os.path.expanduser(self.cfg.get("seekthumbs_library") or self.cfg["library"])
        data = seekpack.frame(store, lib, r["path"], at)
        if data:
            return data
        dur = (self.prober.get(r) or {}).get("dur")
        if not dur:
            return None
        for x in sibs:
            d = (self.prober.get(x) or {}).get("dur")
            if d and abs(d - dur) <= 2:
                data = seekpack.frame(store, lib, x["path"], at)
                if data:
                    return data
        return None

    def _make_thumb(self, r, dest, at, sibs=()):
        if os.path.exists(dest):
            return dest
        fail = dest + ".fail"
        if os.path.exists(fail) and time.time() - os.path.getmtime(fail) < 86400:
            return None                     # this file couldn't be read lately; don't make the page wait on it again
        if r.get("disc"):
            if not self.bd3d:
                return None
            if at is None:
                dur = self.disc_duration(r["path"]) or 0
                at = min(max(dur * 0.35, 3), 25) if dur else 8
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + f".{threading.get_ident()}.tmp.jpg"
            try:
                subprocess.run(["python3", "-I", self.bd3d, "frame", r["path"], f"{float(at):.1f}", tmp, "640"],
                               timeout=60, capture_output=True)
            except subprocess.TimeoutExpired:
                pass
            if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
                os.replace(tmp, dest)
                return dest
            open(fail, "w").close()
            return None
        if at is not None and self.cfg.get("seekthumbs_store"):
            data = self._store_frame(r, at, sibs)
            if data:
                tmp = dest + f".{threading.get_ident()}.tmp.jpg"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, dest)
                return dest
        p = self.prober.get(r) or {}
        dur = p.get("dur") or 0
        if at is None:
            at = min(max(dur * 0.35, 3), 25) if dur else 8
        hdr = ((p.get("video") or {}).get("hdr")) or "HDR" in (r.get("chips") or []) or "DV" in (r.get("chips") or [])
        vf = "scale=640:-2"
        if hdr:
            vf = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
                  "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,scale=640:-2")
        tmp = dest + f".{threading.get_ident()}.tmp.jpg"
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.1f}", "-i", r["path"], "-frames:v", "1", "-vf", vf,
                            "-q:v", "4", tmp], timeout=150, capture_output=True)
        except subprocess.TimeoutExpired:
            pass
        if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, dest)
            return dest
        open(fail, "w").close()
        return None
