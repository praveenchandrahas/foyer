"""Find a scene: search the library's thumbnails by description ("rocket launch at night"), or by a picture ("more like
this"). The seekthumbs thumbnails already on the disk are turned into vectors by an image-and-text model (SigLIP 2 Base by
default, Apache-2.0; tools/scenesearch/), once per film, in the background, never while a film plays. A description
becomes a vector in the same space, and the nearest thumbnails are the answer: moments, a film and a second.

No film is read for this, and a search never touches the network: the vectors are in the data folder (scenesearch/, one
half-precision file per film), next to a full-precision copy for the off-disk copy. What a search can find is what
seekthumbs has thumbnails for; the step between them (20 s by default) is how precise a moment can be. The letterbox (from
the picture lane) is cropped off before a thumbnail is embedded, and the end credits are left out of searches."""
import json
import os
import re
import select
import shutil
import subprocess
import tempfile
import threading
import time

from . import ask, picture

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
