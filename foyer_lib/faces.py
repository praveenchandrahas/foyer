"""Who's on screen: the faces in the paused frame, named from the film's own cast. RESEARCH USE ONLY (see
tools/faces/foyer_faces.py: InsightFace's models are licensed for non-commercial research).

The library says which film is on, and TMDB says who is in it, so a face only has to be told apart from about fifteen
people, not recognised among everyone. For each film Foyer fetches the billed cast (leaving out voice-only parts, who are
never on screen) and up to eight TMDB portraits of each actor, and the helper turns each portrait's face into a vector,
once per actor. When the film is paused, mpv saves the frame, the helper finds the faces in it and scores each against
the cast, and Foyer names the ones that score high enough. Nothing leaves this computer but the requests for the
portraits.

The helper runs in its own environment, started when needed and gone after five idle minutes. Without it this module
does nothing. A background job prepares the casts of the top films while nothing is playing."""
import json
import os
import select
import subprocess
import threading
import time
import urllib.request

from . import config
from . import tmdb as tmdb_mod

HELPER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "faces", "foyer_faces.py")
NAME_AT = 0.35                      # a face scoring this against an actor is named (no face scored over 0.24 against another film's cast)
CLOSE = 0.05                        # two actors this close: both are given ("A or B"); twins are cast together
PORTRAITS = 8
CAST = 15
IDLE_S = 300
FIRST_S = 120                       # the first request loads the models
WARM_S = 240                        # while a ready film plays, the helper is asked something this often, so it stays loaded
PAUSE_S = 0.8                       # paused this long before the frame is read (not a pause on the way to a seek)
OSD_MS = 7000


class FaceError(Exception):
    pass


def default_python(data_dir):
    return os.path.join(data_dir, "faces", "venv", "bin", "python")


def names(faces, cast):
    """The helper's scores -> what is shown: [{"name", "role", "photo", "pid", "score", "or"}] for faces named, and how
    many faces weren't."""
    by = {c["pid"]: c for c in cast}
    out, unnamed = [], 0
    for f in faces:
        best = [(pid, s) for pid, s in f.get("best") or [] if pid in by]
        if not best or best[0][1] < NAME_AT:
            unnamed += 1
            continue
        pid, s = best[0]
        c = by[pid]
        one = {"pid": pid, "name": c["name"], "role": c.get("role"), "photo": c.get("photo"), "score": s, "box": f.get("box")}
        if len(best) > 1 and best[1][1] >= NAME_AT and s - best[1][1] < CLOSE:
            one["or"] = by[best[1][0]]["name"]
        out.append(one)
    seen, uniq = set(), []
    for o in sorted(out, key=lambda o: -o["score"]):            # one actor once, at their best face
        if o["pid"] not in seen:
            seen.add(o["pid"])
            uniq.append(o)
    uniq.sort(key=lambda o: (o["box"] or [0])[0])
    return uniq, unnamed


def osd(result):
    if not result["faces"]:
        return "On screen: no one from the cast" + (" that Foyer can tell" if result["unnamed"] else "")
    who = [f"{f['name']}{' or ' + f['or'] if f.get('or') else ''}{' (' + f['role'] + ')' if f.get('role') else ''}" for f in result["faces"]]
    return "On screen: " + " · ".join(who)


class Faces:
    def __init__(self, cfg, cat):
        self.cfg, self.cat = cfg, cat
        self.dir = os.path.join(cfg["data_dir"], "faces")
        self.python = cfg.get("faces_python") or default_python(cfg["data_dir"])
        self.helper = cfg.get("faces_helper") or HELPER
        self.wanted = bool(cfg.get("faces", True))
        self.top = int(cfg.get("faces_top") or 0)
        self.on_pause = bool(cfg.get("faces_on_pause", True))
        self.proc, self.lock, self.started, self.used = None, threading.Lock(), 0.0, 0.0
        self.warming = False
        self.index_lock = threading.Lock()
        self.index = self._load()
        self.status = {"done": len(self.index["titles"]), "pending": 0, "error": None, "busy": None}
        self.last = None                    # the latest answer, for the page: {"path", "pos", "faces", "unnamed", "at"}
        self.preparing = set()

    def installed(self):
        return self.wanted and os.access(self.python, os.X_OK) and os.path.exists(self.helper)

    # ------------------------------------------------------------ the index (which films and people are ready)
    def _path(self):
        return os.path.join(self.dir, "index.json")

    def _load(self):
        try:
            with open(self._path()) as f:
                j = json.load(f)
            if isinstance(j.get("titles"), dict) and isinstance(j.get("people"), dict):
                return j
        except (OSError, ValueError, AttributeError):
            pass
        return {"titles": {}, "people": {}}

    def _save(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self._path() + ".tmp"
        with self.index_lock:
            with open(tmp, "w") as f:
                json.dump(self.index, f, separators=(",", ":"))
            os.replace(tmp, self._path())

    def ready(self, key):
        return key in self.index["titles"]

    # ------------------------------------------------------------ the helper
    def _start(self):
        env = dict(os.environ, OMP_NUM_THREADS="4")
        self.proc = subprocess.Popen([self.python, "-I", self.helper, self.dir, str(IDLE_S)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env, cwd=self.dir, preexec_fn=lambda: os.nice(5))
        self.started = time.time()

    def ask(self, req, timeout=30.0):
        """One request to the helper, started if it isn't running (or has left after being idle). Raises FaceError."""
        if not self.installed():
            raise FaceError(f"the face helper isn't installed (bash {config.tool('faces/install.sh')})")
        os.makedirs(self.dir, exist_ok=True)
        with self.lock:
            self.used = time.time()
            for attempt in (1, 2):
                fresh = self.proc is None or self.proc.poll() is not None
                if fresh:
                    if self.proc is not None:
                        self.proc.stdout.close()
                        self.proc.stdin.close()
                    self._start()
                try:
                    self.proc.stdin.write((json.dumps(req) + "\n").encode())
                    self.proc.stdin.flush()
                    ready, _, _ = select.select([self.proc.stdout], [], [], FIRST_S if fresh else timeout)
                    line = self.proc.stdout.readline() if ready else b""
                except (OSError, ValueError):
                    line = b""
                if line:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        j = {"ok": False, "error": "the helper's answer couldn't be read"}
                    if not j.get("ok"):
                        raise FaceError(j.get("error") or "the helper failed")
                    return j
                if self.proc.poll() is None and not ready:      # alive but silent: too slow; don't leave it half way through
                    self.proc.kill()
                    self.proc.wait()
                    raise FaceError("the face helper didn't answer in time")
                self.proc.wait()                                # it had left (idle) just as we asked: once more, fresh
            raise FaceError(f"the face helper couldn't be started; run bash {config.tool('faces/install.sh')} again")

    def stop(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            if self.proc:
                self.proc.stdin.close()
                self.proc.stdout.close()
            self.proc = None

    # ------------------------------------------------------------ preparing a film
    def cast_of(self, t):
        """The billed cast from TMDB, with their TMDB ids: the people who can be on screen (voice-only parts left out)."""
        m = t.get("meta") or {}
        if not m.get("tmdb_id") or tmdb_mod.key(t)[0]:
            return None
        j = self.cat.tmdb.get(f"/movie/{m['tmdb_id']}/credits") or {}
        out = []
        for c in sorted(j.get("cast") or [], key=lambda c: c.get("order", 999)):
            role = c.get("character") or ""
            if "(voice)" in role.lower() or not c.get("id"):
                continue
            out.append({"pid": c["id"], "name": c.get("name"), "role": role.strip(), "photo": c.get("profile_path")})
            if len(out) >= CAST:
                break
        return out

    def _portraits(self, pid):
        j = self.cat.tmdb.get(f"/person/{pid}/images") or {}
        profs = sorted(j.get("profiles") or [], key=lambda p: -(p.get("vote_count") or 0))[:PORTRAITS]
        d = os.path.join(self.dir, "photos", str(int(pid)))
        os.makedirs(d, exist_ok=True)
        got = []
        for p in profs:
            fp = p.get("file_path") or ""
            if not tmdb_mod.SAFE.match(fp):
                continue
            dest = os.path.join(d, fp.lstrip("/"))
            if not os.path.exists(dest):
                try:
                    with urllib.request.urlopen(urllib.request.Request(f"https://image.tmdb.org/t/p/h632{fp}", headers={"User-Agent": tmdb_mod.UA}),
                                                timeout=30) as r, open(dest + ".part", "wb") as f:
                        f.write(r.read(10_000_000))
                    os.replace(dest + ".part", dest)
                except OSError:
                    continue
            got.append(dest)
        return got

    def prepare(self, t, yield_to_film=False):
        """Make a film ready: its cast, and a vector per portrait of each actor not already done. True when ready.
        `yield_to_film`: stop between actors when a film starts (the background job), and go on later."""
        key = self.cat.score_key(t)
        if self.ready(key):
            return True
        cast = self.cast_of(t)
        if cast is None:
            return False
        for c in cast:
            if str(c["pid"]) in self.index["people"]:
                continue
            if yield_to_film and self.cat.player.now.get("playing"):
                return False
            photos = self._portraits(c["pid"])
            n = self.ask({"op": "person", "pid": c["pid"], "photos": photos}, timeout=120)["faces"] if photos else 0
            with self.index_lock:
                self.index["people"][str(c["pid"])] = n
            self._save()
        with self.index_lock:
            self.index["titles"][key] = {"title": (t.get("meta") or {}).get("title") or t.get("title"), "cast": cast, "at": int(time.time())}
        self._save()
        self.status["done"] = len(self.index["titles"])
        return True

    # ------------------------------------------------------------ in the background
    def ranked(self):
        """The top films to prepare first: what's in progress and on My List, then the most voted on TMDB."""
        cat = self.cat
        wl = set((cat.store.s.get("watchlist") or {}).keys())
        films = [t for t in list(cat.titles.values()) if t["kind"] == "film" and (t.get("meta") or {}).get("tmdb_id") and not tmdb_mod.key(t)[0]]

        def going(t):
            return any((r.get("hist") or {}).get("pos") and not (r.get("hist") or {}).get("watched") for r in t.get("releases") or [])
        films.sort(key=lambda t: (not going(t), t["id"] not in wl, -((t.get("meta") or {}).get("votes") or 0)))
        return films[:self.top] if self.top else []

    def start(self):
        if self.installed():
            threading.Thread(target=self._background, daemon=True).start()
            threading.Thread(target=self._watch_pause, daemon=True).start()

    def _background(self):
        time.sleep(60)
        while True:
            try:
                todo = [t for t in self.ranked() if not self.ready(self.cat.score_key(t))]
                self.status["pending"] = len(todo)
                for t in todo:
                    while self.cat.player.now.get("playing"):            # never while a film plays: the CPU is the film's
                        self.status["busy"] = None
                        time.sleep(30)
                    self.status["busy"] = (t.get("meta") or {}).get("title") or t.get("title")
                    if not self.prepare(t, yield_to_film=True):
                        continue
                    self.status["pending"] -= 1
                    self.status["error"] = None
                self.status["busy"] = None
            except tmdb_mod.Offline as e:
                self.status["error"] = str(e)
            except PermissionError as e:
                self.status["error"] = str(e)
            except Exception as e:                                        # a failed film is tried again next round
                self.status["error"] = f"{type(e).__name__}: {e}"[:200]
                print("foyer: preparing faces:", self.status["error"], flush=True)
            self.status["busy"] = None
            time.sleep(3600)

    # ------------------------------------------------------------ who's on screen
    def identify(self, show=True):
        """Name the faces in the frame mpv shows now. {"faces", "unnamed", "pos", ...}; raises FaceError with why not."""
        pl = self.cat.player
        now = pl.now or {}
        if not now.get("playing"):
            raise FaceError("nothing is playing")
        info = (pl.cur or {}).get("info") or {}
        t = self.cat.titles.get(info.get("id") or "")
        if not t or t["kind"] != "film":
            raise FaceError("this isn't a film in the library")
        key = self.cat.score_key(t)
        if not self.ready(key):
            if key not in self.preparing:
                self.preparing.add(key)
                threading.Thread(target=self._prepare_now, args=(t, key), daemon=True).start()
            raise FaceError("getting this film's cast ready; ask again in a minute")
        shot = os.path.join(self.cfg["cache_dir"], "faces-frame.jpg")
        try:
            os.remove(shot)
        except OSError:
            pass
        r = pl.command(["screenshot-to-file", shot, "video"], timeout=10)
        if not r or r.get("error") != "success" or not os.path.exists(shot):
            raise FaceError("mpv couldn't save the frame")
        cast = self.index["titles"][key]["cast"]
        j = self.ask({"op": "frame", "image": shot, "people": [c["pid"] for c in cast]})
        named, unnamed = names(j["faces"], cast)
        res = {"path": now.get("path"), "pos": now.get("pos"), "faces": named, "unnamed": unnamed, "secs": j.get("secs"), "at": time.time()}
        self.last = res
        if show:
            pl.command(["show-text", osd(res), OSD_MS], timeout=2)
        return res

    def _prepare_now(self, t, key):
        try:
            self.prepare(t)
        except Exception as e:
            self.status["error"] = f"{type(e).__name__}: {e}"[:200]
        finally:
            self.preparing.discard(key)

    def for_now(self, now):
        """The latest answer, if it's about what is on screen now (same file, within a few seconds)."""
        x = self.last
        if x and now.get("playing") and x["path"] == now.get("path") and abs((x["pos"] or 0) - (now.get("pos") or 0)) < 3:
            return {"faces": x["faces"], "unnamed": x["unnamed"]}
        return None

    def warm(self):
        """Keep the helper loaded while a ready film plays, so a pause is answered in a fraction of a second rather than
        after the models load. It leaves by itself five minutes after the film ends."""
        if self.warming or (self.proc is not None and self.proc.poll() is None and time.time() - self.used < WARM_S):
            return
        self.warming = True

        def go():
            try:
                self.ask({"op": "hello"}, timeout=FIRST_S)
            except FaceError:
                pass
            finally:
                self.warming = False
        threading.Thread(target=go, daemon=True).start()

    def build(self, tid):
        """The film page's button: make this film ready now. "ready", "building" (in the background), or raises FaceError."""
        t = self.cat.titles.get(tid)
        if not t or t["kind"] != "film" or not (t.get("meta") or {}).get("tmdb_id"):
            raise FaceError("only a film matched on TMDB has a cast to get ready")
        if not self.installed():
            raise FaceError(f"the face helper isn't installed (bash {config.tool('faces/install.sh')})")
        key = self.cat.score_key(t)
        if self.ready(key):
            return "ready"
        if key not in self.preparing:
            self.preparing.add(key)
            threading.Thread(target=self._prepare_now, args=(t, key), daemon=True).start()
        return "building"

    def state(self, t):
        """For the film page: {"ready", "building", "cast"}; None when the feature isn't installed or the title can't have it."""
        if not self.installed() or t["kind"] != "film" or not (t.get("meta") or {}).get("tmdb_id"):
            return None
        key = self.cat.score_key(t)
        x = self.index["titles"].get(key)
        return {"ready": bool(x), "building": key in self.preparing, "cast": len(x["cast"]) if x else None}

    def _watch_pause(self):
        """When a film is paused (and stays paused a moment), say who's on screen, in mpv and on the page."""
        was, since = False, 0.0
        while True:
            try:
                now = self.cat.player.now or {}
                p = bool(now.get("playing") and now.get("paused"))
                if now.get("playing"):
                    info = (self.cat.player.cur or {}).get("info") or {}
                    t = self.cat.titles.get(info.get("id") or "")
                    if t and t["kind"] == "film" and self.ready(self.cat.score_key(t)):
                        self.warm()
                if p and not was:
                    since = time.time()
                if p and since and time.time() - since >= PAUSE_S and self.on_pause:
                    since = 0.0
                    info = (self.cat.player.cur or {}).get("info") or {}
                    t = self.cat.titles.get(info.get("id") or "")
                    if t and t["kind"] == "film" and self.ready(self.cat.score_key(t)) and not self.for_now(now):
                        self.identify()
                was = p
            except FaceError:
                pass
            except Exception as e:
                print("foyer: who's on screen:", repr(e), flush=True)
            time.sleep(0.25)
