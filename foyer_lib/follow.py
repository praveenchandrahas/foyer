"""Follow this actor: from a face named on screen (or a name on a person's page), find that actor in the other films of the
library and make a reel of their scenes. RESEARCH USE ONLY, like Who's on screen (faces.py), whose helper and models it
uses: InsightFace's models are licensed for non-commercial research.

Which films: those whose TMDB cast lists the actor (the library's details first, by name; TMDB's credits then confirm it
by the person's id). In each, the face helper looks at every seekthumbs thumbnail (one every 20 s or so, already on the
disk: the film itself is never read) and scores each face against the film's billed cast. A thumbnail counts when the
face's best match is the actor, at FOLLOW_AT or more, and no one else in the cast comes within CLOSE of it. Thumbnails a
little apart make one stretch; a film's strongest stretches go into the reel.

The thumbnails are small, so a face in a wide shot is often too small to tell (faces under MIN_H pixels are passed over):
the reel is close-ups and medium shots, and a film can be missed. What was found, and what wasn't, is said."""
import json
import os
import shutil
import tempfile
import threading
import time

from . import config
from . import faces as faces_mod
from . import picture

FOLLOW_AT = 0.40                    # a thumbnail's face counts as the actor from this score (a paused frame needs 0.35) ...
CLOSE = 0.05                        # ... unless someone else in the cast scores within this of it
MIN_H = 24                          # faces smaller than this many pixels in a thumbnail are passed over
BATCH = 40                          # thumbnails per request to the helper
GAP_S = 45                          # hits at most this far apart are one stretch
LEAD_S = 5                          # a stretch starts this long before its first hit ...
MAX_STRETCH_S = 90                  # ... and runs at most this long
PER_FILM = 2
REEL_S = 600                        # the reel: about this long at most
KINDS = ("film",)


def stretches(hits, interval, dur=None):
    """[(start, end, n, mean score)] from a film's hits [(second, score)], strongest first."""
    hits = sorted(hits)
    out, cur = [], []
    for sec, sc in hits:
        if cur and sec - cur[-1][0] > GAP_S:
            out.append(cur)
            cur = []
        cur.append((sec, sc))
    if cur:
        out.append(cur)
    res = []
    for run in out:
        a = max(0, int(run[0][0] - LEAD_S))
        b = int(run[-1][0] + interval)
        if dur:
            b = min(b, int(dur) - 1)
        b = min(b, a + MAX_STRETCH_S)
        if b - a < 8:
            b = a + 8
        mean = sum(s for _, s in run) / len(run)
        res.append((a, b, len(run), round(mean, 3)))
    return sorted(res, key=lambda r: -(r[2] * r[3]))


def counts(frames, pid):
    """(the actor's best score in a thumbnail, or None) for each of the helper's answers."""
    out = []
    for fr in frames:
        best = None
        for f in (fr or {}).get("faces") or []:
            b = f.get("best") or []
            if not b or b[0][0] != pid or b[0][1] < FOLLOW_AT:
                continue
            if len(b) > 1 and b[0][1] - b[1][1] < CLOSE:
                continue
            best = max(best or 0, b[0][1])
        out.append(best)
    return out


def reel(films, total=REEL_S):
    """The reel from every film's stretches: each film's strongest PER_FILM, the strongest overall kept up to `total`,
    then in the films' order (by year) and in time within each."""
    pool = []
    for f in films:
        for a, b, n, mean in (f.get("stretches") or [])[:PER_FILM]:
            pool.append({"tid": f["tid"], "title": f["title"], "year": f.get("year"), "release": f["release"], "start": a, "end": b,
                         "n": n, "score": mean, "strength": n * mean})
    kept, secs = [], 0
    for x in sorted(pool, key=lambda x: -x["strength"]):
        if secs + (x["end"] - x["start"]) > total and kept:
            continue
        kept.append(x)
        secs += x["end"] - x["start"]
    return sorted(kept, key=lambda x: (x.get("year") or 0, x["title"], x["start"]))


class Follow:
    def __init__(self, cat):
        self.cat = cat
        self.dir = os.path.join(cat.cfg["data_dir"], "follow")
        self.lock = threading.Lock()
        self.job = None                     # {"pid", "name", "state", "done", "total", "film", "found", "why", "stop"}

    # ------------------------------------------------------------ who and where
    def _path(self, pid):
        return os.path.join(self.dir, f"{int(pid)}.json")

    def load(self, pid):
        try:
            with open(self._path(pid)) as f:
                j = json.load(f)
            return j if isinstance(j.get("films"), dict) else None
        except (OSError, ValueError, TypeError):
            return None

    def _save(self, rec):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self._path(rec["pid"]) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(rec, f, separators=(",", ":"))
        os.replace(tmp, self._path(rec["pid"]))

    def candidates(self, name):
        """The library's films whose cast, as the library keeps it, has this name: the cheap first sieve."""
        want = (name or "").strip().casefold()
        out = []
        for t in list(self.cat.titles.values()):
            m = t.get("meta") or {}
            if t["kind"] in KINDS and m.get("tmdb_id") and any((c.get("name") or "").casefold() == want for c in m.get("cast") or []):
                out.append(t)
        return out

    def who(self, pid=None, name=None):
        """(pid, name, [films whose TMDB cast confirms the person]) from either; raises ValueError when it can't be told."""
        if not pid and not name:
            raise ValueError("say whom to follow")
        if pid and not name:
            for f in self.cat.faces.index["titles"].values():
                c = next((c for c in f.get("cast") or [] if c.get("pid") == int(pid)), None)
                if c:
                    name = c["name"]
                    break
        if not name:
            raise ValueError("that person isn't in the cast of any film Foyer has looked at")
        films = []
        for t in self.candidates(name):
            cast = self.cat.faces.cast_of(t) or []
            hit = next((c for c in cast if (pid and c["pid"] == int(pid)) or (not pid and (c.get("name") or "").casefold() == name.casefold())), None)
            if hit:
                pid = pid or hit["pid"]
                films.append(t)
        if not pid:
            raise ValueError(f"no film in the library has {name} in its cast, as TMDB lists it")
        return int(pid), name, films

    # ------------------------------------------------------------ the job
    def start(self, pid=None, name=None):
        if not self.cat.faces.installed():
            raise ValueError(f"the face helper isn't installed (bash {config.tool('faces/install.sh')})")
        with self.lock:
            if self.job and self.job["state"] in ("finding", "scanning"):
                raise ValueError(f"already following {self.job['name']}")
            self.job = {"pid": pid, "name": name, "state": "finding", "done": 0, "total": 0, "film": None, "found": 0, "why": None,
                        "stop": threading.Event()}
            job = self.job
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return self.view(job)

    def stop(self):
        with self.lock:
            if self.job:
                self.job["stop"].set()
        return self.view(self.job)

    def _run(self, job):
        try:
            pid, name, films = self.who(job["pid"], job["name"])
            job.update(pid=pid, name=name, total=len(films), state="scanning")
            rec = self.load(pid) or {"pid": pid, "name": name, "films": {}}
            rec["name"] = name
            for t in films:
                if job["stop"].is_set():
                    job.update(state="stopped")
                    break
                while self.cat.player.now.get("playing") and not job["stop"].is_set():
                    job["film"] = "waiting for the film to end"     # the helper's work would compete with the player
                    time.sleep(5)
                m = t.get("meta") or {}
                job["film"] = m.get("title") or t.get("title")
                key = self.cat.score_key(t)
                src = self.cat.lane.source(t)
                if not src:
                    rec["films"][key] = {"tid": t["id"], "title": job["film"], "year": m.get("year"), "why": "no thumbnails"}
                    job["done"] += 1
                    continue
                r, ix, pack = src
                have = rec["films"].get(key)
                if not (have and have.get("made") == ix.get("made") and have.get("release") == r["id"] and "hits" in have):
                    have = self._scan(t, r, ix, pack, pid, job)
                    if have is None:
                        break
                    rec["films"][key] = have
                    self._save(rec)
                job["found"] += 1 if have.get("hits") else 0
                job["done"] += 1
            rec["at"] = int(time.time())
            self._save(rec)
            if job["state"] == "scanning":
                job["state"] = "done"
        except (ValueError, faces_mod.FaceError, OSError) as e:
            job.update(state="failed", why=str(e))
        except Exception as e:                              # a background job must say why it stopped
            job.update(state="failed", why=f"{type(e).__name__}: {e}")
        finally:
            job["film"] = None

    def _scan(self, t, r, ix, pack, pid, job):
        """The actor's hits in one film's thumbnails: {"tid", "title", "year", "release", "made", "interval", "n", "hits"}."""
        fc = self.cat.faces
        if not fc.prepare(t):                               # its cast and their portraits' vectors
            raise faces_mod.FaceError(f"the cast of {t.get('title')} couldn't be got ready")
        cast = fc.index["titles"][self.cat.score_key(t)]["cast"]
        people = [c["pid"] for c in cast]
        jpegs = picture.pack_jpegs(ix, pack)
        iv = float(ix["interval"])
        tmp = tempfile.mkdtemp(prefix="foyer-follow-", dir=self.cat.cfg["cache_dir"])
        hits = []
        try:
            for a in range(0, len(jpegs), BATCH):
                if job["stop"].is_set():
                    job.update(state="stopped")
                    return None
                names, paths = [], []
                for k, b in enumerate(jpegs[a:a + BATCH]):
                    if not b:
                        continue
                    p = os.path.join(tmp, f"{r['id']}-{a + k}.jpg")
                    with open(p, "wb") as f:
                        f.write(b)
                    names.append(a + k)
                    paths.append(p)
                if not paths:
                    continue
                req = {"op": "frames", "images": paths, "people": people, "min_h": MIN_H}
                try:
                    ans = fc.ask(req, timeout=300)
                except faces_mod.FaceError as e:
                    if "frames" not in str(e):
                        raise
                    fc.stop()                               # a helper started before this version: once more, fresh
                    ans = fc.ask(req, timeout=300)
                for i, sc in zip(names, counts(ans.get("frames") or [], pid)):
                    if sc is not None:
                        hits.append([round(i * iv), round(sc, 3)])
                for p in paths:
                    os.remove(p)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        m = t.get("meta") or {}
        return {"tid": t["id"], "title": m.get("title") or t.get("title"), "year": m.get("year"), "release": r["id"], "made": ix.get("made"),
                "interval": iv, "n": sum(1 for j in jpegs if j), "dur": r.get("dur"), "hits": hits}

    # ------------------------------------------------------------ what the page sees
    def view(self, job=None):
        j = job or self.job
        return None if not j else {k: v for k, v in j.items() if k != "stop"}

    def result(self, pid):
        """What was found for one actor: {"pid", "name", "films": [...], "reel": [...], "job"}."""
        rec = self.load(pid)
        job = self.view() if self.job and self.job.get("pid") == int(pid) else None
        if not rec:
            return {"pid": int(pid), "name": (job or {}).get("name"), "films": [], "reel": [], "job": job}
        films = []
        for key, f in rec["films"].items():
            if self.cat.titles.get(f.get("tid")) is None:
                continue
            item = {k: f.get(k) for k in ("tid", "title", "year", "release", "n", "why")}
            item["hits"] = len(f.get("hits") or [])
            item["stretches"] = stretches([tuple(h) for h in f.get("hits") or []], f.get("interval") or 20, f.get("dur")) if f.get("hits") else []
            films.append(item)
        films.sort(key=lambda f: (-(f["hits"]), f.get("year") or 0))
        return {"pid": int(pid), "name": rec.get("name"), "films": films, "reel": reel(films), "job": job, "at": rec.get("at")}
