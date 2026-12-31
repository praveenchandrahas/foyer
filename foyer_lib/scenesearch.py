"""Find a scene: search the library's thumbnails by description ("rocket launch at night"), or by a picture ("more like
this"). The seekthumbs thumbnails already on the disk are turned into vectors by an image-and-text model (SigLIP 2 Base by
default, Apache-2.0; tools/scenesearch/), once per film, in the background, never while a film plays. A description
becomes a vector in the same space, and the nearest thumbnails are the answer: moments, a film and a second.

No film is read for this, and a search never touches the network: the vectors are in the data folder (scenesearch/, one
half-precision file per film), next to a full-precision copy for the off-disk copy. What a search can find is what
seekthumbs has thumbnails for; the step between them (20 s by default) is how precise a moment can be. The letterbox (from
the picture lane) is cropped off before a thumbnail is embedded, and the end credits are left out of searches.

Shelves by place: a set of places (PLACES, and the author's own), each a description or two searched across every film's
thumbnails in the background round. A film is on a place's shelf when at least SHELF_MIN thumbnails (about a minute) score
SHELF_AT or more; each film on it brings its best moment."""
import hashlib
import json
import os
import re
import select
import shutil
import subprocess
import tempfile
import threading
import time

from . import ask, mood as moodlib, picture, playlog, shapes

HELPER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "scenesearch", "foyer_scenesearch.py")
KINDS = ("film", "concert")
IDLE_S = 300
FIRST_S = 180
EVERY_S = 1800
EMBED_TIMEOUT_S = 3600
LEAD_S = 12                         # a moment plays from this long before the first thumbnail of its scene, at most ...
AFTER_S = 30                        # ... to this long after
BACK_S = 60                         # how far before a hit its scene's start is looked for
PER_FILM = 2
TOP = 40
SAVED_MAX = 24                      # searches kept as Showcase rows
ROW = 12                            # moments in one such row
COPY_INCLUDE = ["--include", "/index.json", "--include", "/full/*.npy"]
# Shelves by place. The score is the model's (SigLIP 2's sigmoid), as Find a scene's; on the author's 101 films, 99% of
# thumbnails score under 0.005 for a place and 99.9% under 0.09, and 0.05 with three thumbnails made shelves that read
# right by eye (README, Status). A place may have several descriptions: a thumbnail's score is its best over them, since
# a bare word ("mountains", "a courtroom") found nothing where a fuller one did.
SHELF_AT = 0.05
SHELF_MIN = 3                       # thumbnails, so about a minute at the usual 20 s
SHELF_FILMS = 2                     # a place with fewer films than this isn't shown as a shelf
SHELF_ROW = 12                      # films on a shelf's row (and its tour)
PLACES_MAX = 16                     # the author's own places
# The map of your taste: each film's vector is its pictures (the library's mean taken off) joined with its story shape
# (the Feeling arc, smoothed, in TASTE_POINTS points) at TASTE_EXTRA_W of the weight; groups are named from TASTE_WORDS.
TASTE_POINTS = 20
TASTE_V = 2                         # how the map is made (2: grouped on the map); a map made another way is made again
TASTE_EXTRA_W = 0.5
LOVED_SITTING_S = 1200              # a sitting this long with a film counts towards having watched it again
FOR_YOU = 12
TASTE_WORDS = [
    ["action", "an action scene"],
    ["war", "a scene from a war film"],
    ["science fiction", "a science fiction scene"],
    ["fantasy", "a fantasy scene"],
    ["animation", "an animated cartoon"],
    ["superhero", "a superhero in costume"],
    ["crime", "a crime scene with police"],
    ["horror", "a horror scene"],
    ["comedy", "a funny comedy scene"],
    ["romance", "a romantic scene"],
    ["nature documentary", "a nature documentary"],
    ["historical epic", "a historical epic with ancient armies"],
    ["disaster", "a natural disaster"],
    ["thriller", "a tense thriller scene"],
    ["sport", "a sports match"],
    ["Indian epic", "an Indian epic film"],
    ["space", "outer space"],
    ["desert", "a desert"],
    ["the sea", "the ocean"],
    ["jungle", "a jungle"],
    ["city at night", "a city at night"],
    ["battlefield", "a battlefield"],
    ["spaceships", "inside a spaceship"],
    ["cars", "a car chase"],
    ["offices", "people talking in an office"],
    ["dark", "a dark scene"],
    ["bright", "a bright sunny scene"],
    ["colourful", "a colourful scene"],
    ["eerie", "an eerie scene"],
    ["epic", "an epic scene"],
]
PLACES = [
    ("Desert", ["a desert", "a desert with sand dunes"]),
    ("Snow and ice", ["snow and ice", "a frozen landscape covered in snow and ice", "a snowy landscape"]),
    ("The open sea", ["the ocean", "a ship on the ocean"]),
    ("Underwater", ["underwater"]),
    ("Space", ["a spacecraft in space", "the earth seen from space"]),
    ("Jungle", ["a jungle"]),
    ("Forest", ["a forest"]),
    ("Mountains", ["a mountain range", "snowy mountain peaks"]),
    ("A big city at night", ["a big city at night", "a city skyline at night"]),
    ("A small town", ["a quiet small town with houses"]),
    ("Rain", ["heavy rain", "a rainy street at night"]),
    ("A palace or a castle", ["inside a palace", "a castle"]),
    ("A battlefield", ["a battlefield"]),
    ("Inside a spaceship", ["inside a spaceship"]),
    ("A courtroom or a hearing", ["a courtroom trial", "a witness at a table with a microphone facing a committee"]),
    ("A moving train", ["on a moving train", "inside a train carriage"]),
]


class SearchError(Exception):
    pass


def safe(key):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(key))[:120]


class SceneSearch:
    def __init__(self, cfg, cat):
        self.cfg, self.cat = cfg, cat
        self.dir = os.path.join(cfg["data_dir"], "scenesearch")
        self.python = cfg.get("scenesearch_python") or os.path.join(self.dir, "venv", "bin", "python")
        self.helper = cfg.get("scenesearch_helper") or HELPER
        self.model = cfg.get("scenesearch_model") or "siglip2"
        self.wanted = bool(cfg.get("scenesearch", True))
        self.proc, self.lock, self.index_lock = None, threading.Lock(), threading.Lock()
        self.index = self._load()
        self.state = {"busy": None, "error": None, "last": None}
        self.wake = threading.Event()
        to = (cfg.get("backup_to") or "").rstrip("/")
        self.remote = to + "/scenesearch" if to else ""
        self.bwlimit = cfg.get("scenesearch_bwlimit") or ""
        self.copy = {"at": None, "error": None, "sent": None, "restored": None}
        self._rows = {}                             # a kept search's moments, until the vectors change

    def installed(self):
        return self.wanted and os.access(self.python, os.X_OK) and os.path.exists(self.helper)

    # ------------------------------------------------------------ the index: which films have vectors
    def _path(self):
        return os.path.join(self.dir, "index.json")

    def _load(self):
        try:
            with open(self._path()) as f:
                j = json.load(f)
            return j if isinstance(j.get("films"), dict) else {"films": {}}
        except (OSError, ValueError, AttributeError):
            return {"films": {}}

    def _save(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self._path() + ".tmp"
        with self.index_lock:
            with open(tmp, "w") as f:
                json.dump(self.index, f, separators=(",", ":"))
            os.replace(tmp, self._path())

    def vec_path(self, key):
        return os.path.join(self.dir, safe(key) + ".npy")

    def full_path(self, key):
        return os.path.join(self.dir, "full", safe(key) + ".npy")

    # ------------------------------------------------------------ the helper
    def ask(self, req, timeout=60.0):
        if not self.installed():
            raise SearchError("scene search isn't installed (tools/scenesearch/install.sh)")
        with self.lock:
            for _ in (1, 2):
                fresh = self.proc is None or self.proc.poll() is not None
                if fresh:
                    self._close()
                    os.makedirs(self.dir, exist_ok=True)
                    self.proc = subprocess.Popen([self.python, "-I", self.helper, self.dir, str(IDLE_S), self.model], stdin=subprocess.PIPE,
                                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=self.dir, preexec_fn=lambda: os.nice(10))
                try:
                    self.proc.stdin.write((json.dumps(req) + "\n").encode())
                    self.proc.stdin.flush()
                    ready, _, _ = select.select([self.proc.stdout], [], [], max(timeout, 180) if fresh else timeout)
                    line = self.proc.stdout.readline() if ready else b""
                except (OSError, ValueError):
                    line = b""
                if line:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        j = {"ok": False, "error": "the helper's answer couldn't be read"}
                    if not j.get("ok"):
                        raise SearchError(j.get("error") or "the helper failed")
                    return j
                if self.proc.poll() is None:            # alive but silent: too slow
                    self.proc.kill()
                    self.proc.wait()
                    raise SearchError("the scene search helper didn't answer in time")
                self.proc.wait()                        # it had left (idle) as we asked: once more, fresh
            raise SearchError("the scene search helper couldn't be started; run tools/scenesearch/install.sh again")

    def _close(self):
        if self.proc is not None:
            for s in (self.proc.stdin, self.proc.stdout):
                try:
                    s.close()
                except OSError:
                    pass
            self.proc = None

    def stop(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            self._close()

    # ------------------------------------------------------------ making the vectors
    def todo(self):
        """[(title, copy, seekthumbs index, pack, picture lane)] for films whose vectors are missing or out of date."""
        out = []
        for t in list(self.cat.titles.values()):
            if t["kind"] not in KINDS:
                continue
            key = self.cat.score_key(t)
            lane = self.cat.lane.get(key)               # its letterbox and its end credits come from the picture lane
            src = self.cat.lane.source(t) if lane else None
            if not src:
                continue
            r, ix, pack = src
            have = self.index["films"].get(key)
            if have and have.get("made") == ix.get("made") and have.get("release") == r["id"] and have.get("model") == self.model \
                    and os.path.exists(self.vec_path(key)):
                continue
            out.append((t, r, ix, pack, lane))
        return out

    def run_one(self, t, r, ix, pack, lane):
        key = self.cat.score_key(t)
        bars = lane.get("bars") or [0, 0]
        crop = [bars[0] / picture.H, bars[1] / picture.H]
        iv = float(ix["interval"])
        os.makedirs(os.path.join(self.dir, "full"), exist_ok=True)
        got = self.ask({"op": "embed", "pack": pack, "offsets": ix["offsets"], "lengths": ix["lengths"], "crop": crop,
                        "out": self.vec_path(key), "full": self.full_path(key)}, timeout=EMBED_TIMEOUT_S)
        m = t.get("meta") or {}
        rows = lane.get("rows") or []
        dark = ask.credits_at(rows, iv) if rows else got["n"]
        entry = {"tid": t["id"], "title": m.get("title") or t.get("title"), "year": m.get("year"), "release": r["id"], "made": ix.get("made"),
                 "interval": iv, "n": got["n"], "missing": got.get("missing", 0), "dim": got.get("dim"), "model": self.model,
                 "upto": dark, "dark": dark, "at": int(time.time()), "secs": got.get("secs")}
        self._credits(key, entry)
        with self.index_lock:
            self.index["films"][key] = entry
        self._save()
        return entry

    def _credits(self, key, entry):
        """Where the end credits begin and how long the opening titles are, by the picture: the model knows white text
        on black when it sees it, also where the credits aren't dark enough for the picture lane's rule (credits over
        drawings) and where the film itself is as dark as its credits. The picture's answer is taken when it lies in
        the film's last 40%; otherwise the lane's darkness rule stays."""
        try:
            c = self.ask({"op": "credits", "path": self.vec_path(key)}, timeout=120)
        except SearchError:
            return False                                # an older helper: the darkness rule stays, and it is asked again
        n, start = int(entry["n"]), c.get("start")
        by_picture = isinstance(start, int) and n * 0.6 <= start < n
        entry.update(upto=start if by_picture else entry.get("dark", entry.get("upto", n)), first=int(c.get("opening") or 0),
                     credits="picture" if by_picture else "dark")
        return True

    def arcs_path(self, key):
        return os.path.join(self.dir, "arcs", safe(key) + ".json")

    def arcs(self, key):
        """A film's picture arcs as the helper gave them ({"feeling", "pace", "n", "made"}), or None when it hasn't yet."""
        e = self.index["films"].get(key)
        try:
            with open(self.arcs_path(key)) as f:
                j = json.load(f)
        except (OSError, ValueError):
            return None
        return j if e and j.get("made") == e.get("made") and j.get("model") == e.get("model") and j.get("n") == e.get("n") else None

    def rearc(self):
        """The picture arcs (how each thumbnail feels, how much it differs from the one before) for films that have
        vectors but no arcs from them yet. Made here, in the background round, never when a page asks."""
        n = 0
        for key, e in list(self.index["films"].items()):
            if e.get("model") != self.model or not os.path.exists(self.vec_path(key)) or self.arcs(key):
                continue
            if self._busy():
                break
            try:
                got = self.ask({"op": "arcs", "path": self.vec_path(key)}, timeout=120)
            except SearchError:
                break                                   # an older helper: asked again next round
            os.makedirs(os.path.dirname(self.arcs_path(key)), exist_ok=True)
            tmp = self.arcs_path(key) + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"feeling": got["feeling"], "pace": got["pace"], "n": e.get("n"), "made": e.get("made"), "model": e.get("model")},
                          f, separators=(",", ":"))
            os.replace(tmp, self.arcs_path(key))
            n += 1
        return n

    def recredit(self):
        """Films whose vectors were made before credits were found by the picture: asked now, without making them again."""
        n = 0
        for key, e in list(self.index["films"].items()):
            if "credits" in e or e.get("model") != self.model or not os.path.exists(self.vec_path(key)) or self._busy():
                continue
            e.setdefault("dark", e.get("upto"))
            if not self._credits(key, e):
                break
            n += 1
        if n:
            self._save()
        return n

    def run(self):
        """One round: every film that needs its vectors, one after another, stopping whenever a film plays."""
        done = 0
        for t, r, ix, pack, lane in self.todo():
            if self.cat.player.now.get("playing"):
                break
            self.state["busy"] = (t.get("meta") or {}).get("title") or t.get("title")
            try:
                self.run_one(t, r, ix, pack, lane)
                done += 1
                self.state["error"] = None
            except (SearchError, OSError, ValueError, KeyError) as e:
                self.state["error"] = f"{self.state['busy']}: {e}"
                if isinstance(e, SearchError) and "isn't installed" in str(e):
                    break
            finally:
                self.state["busy"] = None
        try:
            self.recredit()
            self.rearc()
        except (OSError, ValueError, KeyError) as e:
            self.state["error"] = f"credits and arcs: {e}"
        try:
            if not self._busy():
                self.reshelve()
            if not self._busy():
                self.retaste()
        except (SearchError, OSError, ValueError, KeyError) as e:
            self.state["error"] = f"shelves and the taste map: {e}"
        self.state["last"] = int(time.time())
        return done

    def start(self):
        if self.wanted:
            threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        self.wake.wait(FIRST_S)
        first = True
        while True:
            self.wake.clear()
            if self.installed() and not self._busy():
                try:
                    if first:
                        self.restore()
                        first = False
                    self.run()
                    self.copy_off()
                except Exception as e:                  # the job must say why, never die
                    self.state["error"] = f"{type(e).__name__}: {e}"
            self.wake.wait(EVERY_S)

    # ------------------------------------------------------------ the off-disk copy, on backup_to
    def _busy(self):
        """A film playing or the renderer reading one: the network is theirs."""
        if self.cat.player.now.get("playing"):
            return True
        r = getattr(self.cat, "renderer", None)
        try:
            return bool(r and r.busy())
        except Exception:
            return False

    def _rclone(self, args, watch):
        """Run rclone; with watch, stop it as soon as a film starts. (ok, why)"""
        exe = shutil.which("rclone")
        if not exe:
            return False, "rclone isn't installed"
        with tempfile.TemporaryFile() as err:
            p = subprocess.Popen([exe] + args + ["--contimeout", "20s", "--timeout", "60s", "--retries", "2"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=err)
            while True:
                try:
                    rc = p.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    if watch and self._busy():
                        p.terminate()
                        try:
                            p.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            p.kill()
                            p.wait()
                        return False, "stopped: a film started"
            if rc:
                err.seek(0)
                lines = err.read().decode(errors="replace").strip().splitlines()
                return False, (lines or ["rclone failed"])[-1][-300:]
        return True, None

    def _sig(self):
        full = os.path.join(self.dir, "full")
        try:
            return [os.path.getmtime(self._path()), max((e.stat().st_mtime for e in os.scandir(full)), default=0) if os.path.isdir(full) else 0]
        except OSError:
            return None

    def copy_off(self):
        """Copy the index and the full-precision vectors to backup_to, only while nothing plays and the renderer is idle,
        and stop the moment a film starts. One file per film; nothing is deleted there. True when the copy is up to date."""
        if not self.remote:
            return False
        sig = self._sig()
        if sig is None:
            return False
        if sig == self.copy["sent"]:
            return True
        if self._busy():
            return False
        args = ["copy", self.dir, self.remote] + COPY_INCLUDE + ["--drive-stop-on-upload-limit"]
        if self.bwlimit:
            args += ["--bwlimit", str(self.bwlimit)]
        ok, why = self._rclone(args, watch=True)
        if ok:
            self.copy.update(sent=sig, at=int(time.time()), error=None)
        else:
            self.copy["error"] = why
        return ok

    def restore(self):
        """Fetch the vectors back from backup_to when this disk has none (a new disk, a reinstall), and remake the
        half-precision files the searches read from the full ones. Number of films made searchable again."""
        if not self.remote or self.index["films"] or self._busy():
            return 0
        ok, why = self._rclone(["copy", self.remote, self.dir] + COPY_INCLUDE, watch=True)
        if not ok:
            if "directory not found" not in (why or "").lower():
                self.copy["error"] = f"restoring: {why}"
            return 0
        with self.index_lock:
            self.index = self._load()
        n = 0
        for key in list(self.index["films"]):
            full = self.full_path(key)
            if os.path.exists(full) and not os.path.exists(self.vec_path(key)):
                try:
                    self.ask({"op": "half", "full": full, "out": self.vec_path(key)})
                    n += 1
                except SearchError as e:
                    self.copy["error"] = f"restoring: {e}"
                    break
        self.copy["restored"] = n
        self.copy["sent"] = self._sig()               # what came from there needn't go back
        return n

    # ------------------------------------------------------------ searching
    def _files(self):
        out = []
        for key, f in list(self.index["films"].items()):
            if f.get("model") == self.model and self.cat.titles.get(f.get("tid")) and os.path.exists(self.vec_path(key)):
                out.append([key, self.vec_path(key), f.get("upto"), int(BACK_S // float(f.get("interval") or 20)), int(f.get("first") or 0)])
        return out

    def _moments(self, j):
        films = self.index["films"]
        out = []
        for key, i, score, *more in j["hits"]:
            f = films.get(key)
            if not f:
                continue
            iv = float(f["interval"])
            at = int((i + 0.5) * iv)                    # thumbnail i shows the film at about (i + 0.5) x interval
            first = more[0] if more and isinstance(more[0], int) and 0 <= more[0] <= i else i
            # the scene began somewhere in the step before its first thumbnail: start in the middle of that step
            start = max(0, int((first + 0.5) * iv - min(LEAD_S, iv / 2)))
            t = self.cat.titles.get(f["tid"]) or {}
            out.append({"tid": f["tid"], "title": f.get("title"), "year": f.get("year"), "kind": t.get("kind"), "release": f["release"],
                        "at": at, "start": start, "end": at + AFTER_S, "score": score, "index": i, "scene": first < i})
        return out

    def search(self, text, top=TOP):
        text = (text or "").strip()
        if not text:
            raise ValueError("say what to look for")
        files = self._files()
        if not files:
            return {"query": text, "moments": [], "films": 0, "weak": True}
        j = self.ask({"op": "search", "text": text[:300], "files": files, "per_film": PER_FILM, "n": top})
        return {"query": text, "moments": self._moments(j), "films": len(files), "weak": j.get("weak"), "best": j.get("best"), "secs": j.get("secs")}

    def like(self, tid, at, top=TOP):
        """The library's thumbnails nearest to this film's thumbnail at `at` seconds (its own neighbours left out)."""
        key = next((k for k, f in self.index["films"].items() if f.get("tid") == tid), None)
        if not key:
            raise ValueError("this film has no vectors yet")
        f = self.index["films"][key]
        i = max(0, min(int(f["n"]) - 1, int(float(at) // float(f["interval"]))))
        j = self.ask({"op": "like", "path": self.vec_path(key), "index": i, "files": self._files(), "per_film": PER_FILM, "n": top})
        return {"query": None, "of": {"tid": tid, "title": f.get("title"), "at": int(at)}, "moments": self._moments(j), "films": len(self._files())}

    # ------------------------------------------------------------ searches kept as Showcase rows
    def saved(self):
        return [q for q in self.cat.store.s["settings"].get("saved_searches") or [] if isinstance(q, str)]

    def keep(self, text, on=True):
        """Keep a search as a row on Showcase (or let it go). The newest first; the same words twice are one search."""
        text = " ".join((text or "").split())[:120]
        if not text:
            raise ValueError("say what to look for")
        rest = [q for q in self.saved() if q.casefold() != text.casefold()]
        if on and len(rest) >= SAVED_MAX:
            raise ValueError(f"{SAVED_MAX} searches are kept already; let one go first")
        self.cat.store.set_setting("saved_searches", ([text] if on else []) + rest)
        return self.saved()

    def rows(self):
        """Each kept search with its moments now. A row is searched again only when the vectors have changed."""
        films = self.index["films"]
        sig = (self.model, len(films), max((f.get("at") or 0 for f in list(films.values())), default=0), len(self.cat.titles))
        out = []
        for q in self.saved():
            hit = self._rows.get(q)
            if not hit or hit[0] != sig:
                try:
                    r = self.search(q, top=ROW)
                except SearchError as e:
                    out.append({"q": q, "moments": [], "error": str(e)})
                    continue
                hit = self._rows[q] = (sig, {"q": q, "moments": r["moments"], "weak": bool(r.get("weak"))})
            out.append(hit[1])
        for q in [q for q in self._rows if q not in self.saved()]:
            del self._rows[q]
        return out

    # ------------------------------------------------------------ a mood for tonight
    def mood(self, text, watched=False, n=12):
        """Films for a description (mood.py): {"query", "asked", "films": [{"tid", "title", "year", "minutes", "watched", "score",
        "parts", "why": [moments]}], "flat", "left_out": {"watched", "runtime"}, "looked"}. Unwatched films only unless
        `watched`."""
        text = " ".join((text or "").split())[:300]
        if not text:
            raise ValueError("say what you're in the mood for")
        asked = moodlib.parse(text)
        files = self._files()
        if not files:
            return {"query": text, "asked": asked, "films": [], "flat": True, "left_out": {"watched": 0, "runtime": 0}, "looked": 0}
        j = self.ask({"op": "mood", "text": asked["text"], "files": files, "share": moodlib.SHARE, "least": moodlib.LEAST, "why": moodlib.WHY})
        index, films, left = self.index["films"], [], {"watched": 0, "runtime": 0}
        stems = moodlib.heard_stems(asked["text"])
        subs = getattr(self.cat, "subs", None)
        values = sorted(v for _, v, _ in j["films"])
        flat = not values or values[-1] - values[(len(values) - 1) // 2] < moodlib.FLAT
        for key, value, picks in j["films"]:
            f = index.get(key) or {}
            t = self.cat.titles.get(f.get("tid"))
            if not t:
                continue
            rels = t.get("releases") or []
            mins = round(((t.get("meta") or {}).get("runtime") or 0) or max([r.get("dur") or 0 for r in rels] or [0]) / 60) or None
            if mins and ((asked["max"] and mins > asked["max"]) or (asked["min"] and mins < asked["min"])):
                left["runtime"] += 1
                continue
            seen = any((r.get("hist") or {}).get("watched") for r in rels)
            if seen and not watched:
                left["watched"] += 1
                continue
            lv = moodlib.levels((self.cat.lane.get(self.cat.score_key(t)) or {}).get("rows"), f.get("upto"))
            rate, examples = moodlib.hits(subs.heard(key), stems, mins) if subs and stems else (None, [])
            films.append({"key": key, "likeness": value, "picks": picks, "minutes": mins, "watched": seen,
                          "bright": lv[0] if lv else None, "colour": lv[1] if lv else None, "heard": rate, "heard_cues": examples})
        traits = dict(asked["traits"])
        if any(x["heard"] for x in films):                 # some film's subtitles hold what was asked to be heard
            traits["heard"] = 1
        out = []
        for x in moodlib.rank(films, traits)[:n]:
            why = self._moments({"hits": [[x["key"], i, x["likeness"], i] for i in x["picks"]]})
            f = index[x["key"]]
            out.append({"tid": f["tid"], "title": f.get("title"), "year": f.get("year"), "minutes": x["minutes"], "watched": x["watched"],
                        "score": x["score"], "parts": x["parts"], "likeness": x["likeness"], "why": why,
                        "heard": x["heard"], "heard_cues": x["heard_cues"] if "heard" in traits else []})
        return {"query": text, "asked": dict(asked, heard="heard" in traits), "films": out, "flat": flat, "left_out": left,
                "looked": len(j["films"]), "heard_films": sum(1 for x in films if x["heard"] is not None)}

    # ------------------------------------------------------------ a map of your taste
    def taste_path(self):
        return os.path.join(self.dir, "taste.json")

    def _story(self, key):
        """A film's story shape for the map: its Feeling arc before the credits, smoothed, in TASTE_POINTS points, against
        its own average. None without one."""
        a, f = self.arcs(key), self.index["films"].get(key) or {}
        if not a:
            return None
        v = [x for x in (a.get("feeling") or [])[int(f.get("first") or 0): f.get("upto")] if x is not None]
        if len(v) <= TASTE_POINTS:
            return None
        return [round(x, 4) for x in shapes.zscores(shapes.resample(shapes.smooth(v, 5), TASTE_POINTS))]

    def _taste_sig(self):
        films = self.index["films"]
        what = [TASTE_V, self.model, TASTE_EXTRA_W, TASTE_POINTS, TASTE_WORDS,
                sorted([k, films[k].get("made"), films[k].get("first"), self._story(k) is not None] for k, *_ in self._files())]
        return hashlib.sha1(json.dumps(what, sort_keys=True).encode()).hexdigest()

    def _taste_file(self):
        try:
            with open(self.taste_path()) as f:
                j = json.load(f)
            return j if isinstance(j.get("films"), list) else None
        except (OSError, ValueError):
            return None

    def retaste(self):
        """Lay the library out again when its films or their story shapes have changed. In the background round only."""
        sig, j, files = self._taste_sig(), self._taste_file(), self._files()
        if (j and j.get("sig") == sig) or len(files) < 3:
            return False
        extra = {k: v for k, *_ in files if (v := self._story(k))}
        got = self.ask({"op": "taste", "files": files, "extra": extra, "extra_w": TASTE_EXTRA_W, "vocab": TASTE_WORDS, "seed": 1}, timeout=900)
        tmp = self.taste_path() + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"sig": sig, "made": int(time.time()), "shaped": len(extra), "secs": got.get("secs"), "films": got["films"],
                       "groups": got["groups"], "near": got["near"]}, f, separators=(",", ":"))
        os.replace(tmp, self.taste_path())
        return True

    def taste(self):
        """{"films": [{"tid", "title", "year", "x", "y", "group", "watched", "plays"}], "groups", "foryou": [{"tid", "title",
        "year", "near": {"tid", "title"}, "likeness"}], "loved", "made", "waiting"}. Loved: films watched to the end, and
        more for each further long sitting in the play log; for you: unwatched films nearest to them."""
        j = self._taste_file()
        if not j:
            return {"films": [], "groups": [], "foryou": [], "loved": 0, "made": None, "waiting": len(self._files()) >= 3}
        index = self.index["films"]
        sittings = {}
        for r in playlog.read(self.cfg["data_dir"]):
            if not r.get("scene") and r.get("id") and r["secs"] >= LOVED_SITTING_S:
                sittings[r["id"]] = sittings.get(r["id"], 0) + 1
        films, love = [], {}
        for key, x, y, g in j["films"]:
            f = index.get(key) or {}
            t = self.cat.titles.get(f.get("tid"))
            if not t:
                continue
            seen = any((r.get("hist") or {}).get("watched") for r in t.get("releases") or [])
            plays = max(sittings.get(t["id"], 0), int(seen))
            films.append({"key": key, "tid": t["id"], "title": f.get("title"), "year": f.get("year"), "x": x, "y": y, "group": g,
                          "watched": seen, "plays": plays})
            if seen or plays:
                love[key] = plays
        by = {f["key"]: f for f in films}
        best = {}
        for key, w in love.items():
            for other, cos in j["near"].get(key) or []:
                o = by.get(other)
                if o and not o["watched"] and other not in love and cos > best.get(other, (-9, None))[0]:
                    best[other] = (cos, key)
        foryou = [{"tid": by[k]["tid"], "title": by[k]["title"], "year": by[k]["year"], "likeness": round(c, 3),
                   "near": {"tid": by[n]["tid"], "title": by[n]["title"]}} for k, (c, n) in sorted(best.items(), key=lambda kv: -kv[1][0])][:FOR_YOU]
        for f in films:
            del f["key"]
        return {"films": films, "groups": j["groups"], "foryou": foryou, "loved": len(love), "made": j.get("made"),
                "waiting": j.get("sig") != self._taste_sig(), "shaped": j.get("shaped")}

    # ------------------------------------------------------------ shelves by place
    def places(self):
        """[(name, [descriptions])]: PLACES, then the author's own (each its own name and description)."""
        own = [" ".join(p.split())[:120] for p in self.cat.store.s["settings"].get("places") or [] if isinstance(p, str) and p.strip()]
        names = {n.casefold() for n, _ in PLACES}
        return [(n, list(d)) for n, d in PLACES] + [(p, [p]) for p in own if p.casefold() not in names]

    def set_places(self, texts):
        """The author's own places (a list of descriptions); the same words twice are one place."""
        out, seen = [], set()
        for t in texts or []:
            t = " ".join(str(t).split())[:120]
            if t and t.casefold() not in seen:
                seen.add(t.casefold())
                out.append(t)
        if len(out) > PLACES_MAX:
            raise ValueError(f"at most {PLACES_MAX} places of your own")
        self.cat.store.set_setting("places", out)
        return out

    def shelves_path(self):
        return os.path.join(self.dir, "shelves.json")

    def _shelf_sig(self):
        films = self.index["films"]
        what = [self.model, SHELF_AT, SHELF_MIN, self.places(), sorted([k, films[k].get("made"), films[k].get("first")] for k, *_ in self._files())]
        return hashlib.sha1(json.dumps(what, sort_keys=True).encode()).hexdigest()

    def _shelves_file(self):
        try:
            with open(self.shelves_path()) as f:
                j = json.load(f)
            return j if isinstance(j.get("shelves"), list) else None
        except (OSError, ValueError):
            return None

    def reshelve(self):
        """Search every place across the library's thumbnails, when the films or the places have changed since the last
        time. In the background round only. True when the shelves were made again."""
        sig, j = self._shelf_sig(), self._shelves_file()
        files = self._files()
        if (j and j.get("sig") == sig) or not files:
            return False
        got = self.ask({"op": "shelves", "places": self.places(), "files": files, "at": SHELF_AT, "min": SHELF_MIN}, timeout=900)
        tmp = self.shelves_path() + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"sig": sig, "made": int(time.time()), "films": len(files), "secs": got.get("secs"), "shelves": got["shelves"]}, f,
                      separators=(",", ":"))
        os.replace(tmp, self.shelves_path())
        return True

    def shelves(self):
        """{"shelves": [{"name", "films": [moment + "thumbs", "minutes"], "n", "minutes"}], "few": [names], "made", "waiting"}.
        Shelves with fewer than SHELF_FILMS films are named in "few" instead. waiting: the films or the places changed
        since these were made (the next background round makes them again)."""
        j = self._shelves_file()
        if not j:
            return {"shelves": [], "few": [], "made": None, "waiting": bool(self._files()), "at": SHELF_AT, "min": SHELF_MIN}
        films, out, few = self.index["films"], [], []
        order = {n.casefold(): i for i, (n, _) in enumerate(self.places())}
        for sh in sorted(j["shelves"], key=lambda s: order.get(s["name"].casefold(), 99)):
            if sh["name"].casefold() not in order:
                continue                                    # a place of your own that you took away
            items = []
            for key, n, i, score, first in sh["films"]:
                f = films.get(key)
                if not f or not self.cat.titles.get(f.get("tid")):
                    continue
                m = self._moments({"hits": [[key, i, score, first]]})
                if m:
                    items.append(dict(m[0], thumbs=n, minutes=round(n * float(f["interval"]) / 60, 1)))
            if len(items) < SHELF_FILMS:
                few.append(sh["name"])
                continue
            out.append({"name": sh["name"], "films": items[:SHELF_ROW], "n": len(items), "minutes": round(sum(x["minutes"] for x in items))})
        return {"shelves": out, "few": few, "made": j.get("made"), "waiting": j.get("sig") != self._shelf_sig(), "at": SHELF_AT, "min": SHELF_MIN}

    def bench(self, n=200):
        """Time the model on the first film's thumbnails, for choosing between the models."""
        for t in list(self.cat.titles.values()):
            if t["kind"] in KINDS:
                src = self.cat.lane.source(t)
                if src:
                    r, ix, pack = src
                    return dict(self.ask({"op": "bench", "pack": pack, "offsets": ix["offsets"], "lengths": ix["lengths"], "n": n},
                                         timeout=EMBED_TIMEOUT_S), film=(t.get("meta") or {}).get("title") or t.get("title"))
        raise SearchError("no film has thumbnails to time it on")

    def status(self):
        with_thumbs = sum(1 for t in list(self.cat.titles.values()) if t["kind"] in KINDS and self.cat.lane.get(self.cat.score_key(t)))
        return {"installed": self.installed(), "model": self.model, "films": len(self._files()), "thumbs": with_thumbs,
                "busy": self.state["busy"], "error": self.state["error"], "last": self.state["last"],
                "copy": {"to": self.remote, "at": self.copy["at"], "error": self.copy["error"], "restored": self.copy["restored"]} if self.remote else None}
