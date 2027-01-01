"""Story shapes, part 3, step 1: the films' dialogue, as subtitle files kept in shapes/subs/.

Where each film's comes from, English first, SDH preferred (they also say what is heard):
  1. a subtitle file beside the film (copied);
  2. OpenSubtitles, by the film's TMDB id, with the author's own account: a free one may download 20 files a day, and
     Foyer stops when it is told none are left. Asked first even when the film has a text track inside, since a file
     from there is a small download and copying the track out reads the whole film over the network (the author's
     choice, 1 Jan 2027);
  3. a text track inside it, when OpenSubtitles has no file that fits this copy, or no account is set (copied out by
     ffmpeg, which reads the whole file: only in the hours of `subs_hours`, only while nothing plays, and stopped the
     moment a film starts).
Subtitles drawn as pictures (PGS, DVD) are skipped. Nothing here leaves this computer except the OpenSubtitles requests
(the film's TMDB id, the account's login), and these files are not part of the backup_to copy.

OpenSubtitles' REST API (https://api.opensubtitles.com/api/v1): every request carries `Api-Key` and a `User-Agent`
naming the application; GET /subtitles?tmdb_id=&languages=en lists files; POST /login {username, password} gives a
token (and a `base_url` to send the rest to); POST /download {file_id} with `Authorization: Bearer <token>` gives a
temporary `link` and how many downloads are `remaining` today, until `reset_time_utc`.
"""
import configparser
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import cues as cuelib
from . import mood as moodlib
from . import shapes
from .scenesearch import safe

API = "https://api.opensubtitles.com/api/v1"
UA = "Foyer v1"
FIRST_S = 240                      # the first round, after Foyer starts
EVERY_S = 30 * 60
RETRY_S = 24 * 3600                # a film that found nothing is tried again a day later
EXTRACT_MAX_S = 3 * 3600           # an ffmpeg copy that takes longer than this is given up (and tried again a day later)
MIN_CUES = 50                      # fewer lines than this is not a film's dialogue (a forced track, a sign or two)
CUES_V = 2                         # the cue parser's version: tallies from an older one are made again
PAST_END_S = 30                    # a file from OpenSubtitles with a line starting this long after the copy ends is for a
                                   # longer cut: on 31 Dec Spider-Man 2's was the 2.1 extended cut's (8 min past the end)
COVER_MIN = 0.8                    # a file from OpenSubtitles whose last line comes before this share of the film (up to the
                                   # credits) is another film's or another cut's: on 31 Dec one for TMDB film 840 was a TV episode


class OpenSubtitlesError(Exception):
    pass


def account_from(path):
    """(api_key, username, password) from an ini file ([opensubtitles] api_key, username, password); blanks if absent."""
    if not path:
        return "", "", ""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(os.path.expanduser(path))
    except configparser.Error:
        return "", "", ""
    g = lambda k: cp.get("opensubtitles", k, fallback="").strip()
    return g("api_key"), g("username"), g("password")


def pick(found, tmdb_id=None, refused=()):
    """The best of a /subtitles answer's files for a film's dialogue, or None: of the film itself (not a TV episode or
    another film that shares the number), English, not machine- or AI-translated, not only the foreign parts, not one
    refused before; then SDH first, then from a trusted uploader, then the most downloaded."""
    best, key = None, None
    for item in found:
        a = item.get("attributes") or {}
        fd = a.get("feature_details") or {}
        if (fd.get("feature_type") and str(fd["feature_type"]).lower() != "movie") \
                or (tmdb_id is not None and fd.get("tmdb_id") not in (None, "", tmdb_id, str(tmdb_id))):
            continue
        if (a.get("language") or "").lower() not in ("en", "eng") or a.get("machine_translated") or a.get("ai_translated") \
                or a.get("foreign_parts_only"):
            continue
        files = [f for f in a.get("files") or [] if f.get("file_id") and f["file_id"] not in refused]
        if len(files) != 1:                 # a film split over two CDs' files, or nothing to fetch
            continue
        k = (bool(a.get("hearing_impaired")), bool(a.get("from_trusted")), int(a.get("download_count") or 0))
        if key is None or k > key:
            best, key = {"file_id": files[0]["file_id"], "sdh": k[0], "release": a.get("release") or "",
                         "fps": a.get("fps"), "downloads": k[2]}, k
    return best


class OpenSubtitles:
    def __init__(self, api_key, username, password, urlopen=urllib.request.urlopen):
        self.key, self.user, self.pw, self.urlopen = api_key, username, password, urlopen
        self.token, self.base = None, API

    def _call(self, path, body=None, auth=False, base=None):
        req = urllib.request.Request((base or self.base) + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Api-Key": self.key, "User-Agent": UA, "Accept": "application/json",
                                              "Content-Type": "application/json"}, method="POST" if body is not None else "GET")
        if auth:
            req.add_header("Authorization", "Bearer " + self.token)
        try:
            with self.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                msg = json.load(e).get("message") or e.reason
            except (ValueError, AttributeError):
                msg = e.reason
            raise OpenSubtitlesError(f"OpenSubtitles said {e.code}: {msg}"[:200]) from None
        except (OSError, ValueError) as e:
            raise OpenSubtitlesError(f"OpenSubtitles didn't answer: {type(e).__name__}") from None

    def login(self):
        if not (self.user and self.pw):
            raise OpenSubtitlesError("downloading needs the account's username and password beside the key")
        j = self._call("/login", {"username": self.user, "password": self.pw}, base=API)
        self.token = j.get("token")
        if not self.token:
            raise OpenSubtitlesError("OpenSubtitles gave no token")
        host = (j.get("base_url") or "").strip().rstrip("/")
        if host:
            host = host if host.startswith("http") else "https://" + host
            self.base = host + "/api/v1" if not host.endswith("/api/v1") else host
        return j.get("user") or {}

    def search(self, tmdb_id):
        q = urllib.parse.urlencode({"tmdb_id": int(tmdb_id), "type": "movie", "languages": "en", "order_by": "download_count"})
        return self._call("/subtitles?" + q).get("data") or []

    def download(self, file_id):
        """(the file's text, downloads remaining today, when that resets as epoch seconds or None)."""
        if not self.token:
            self.login()
        j = self._call("/download", {"file_id": int(file_id), "sub_format": "srt"}, auth=True)
        link = j.get("link")
        if not link:
            raise OpenSubtitlesError(j.get("message") or "OpenSubtitles gave no link")
        with self.urlopen(urllib.request.Request(link, headers={"User-Agent": UA}), timeout=60) as r:
            text = r.read().decode("utf-8-sig", errors="replace")
        return text, j.get("remaining"), _epoch(j.get("reset_time_utc"))


def _epoch(s):
    try:
        return int(datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return None


def in_hours(spec, hour):
    """Is `hour` (0-23) within a span like "1-9" (from 1:00 up to 9:00), "22-6" (across midnight), "" or "always"? "off": never."""
    spec = (spec or "").strip().lower()
    if spec in ("off", "never", "no", "none"):
        return False                                    # on a slow line: no whole-file copies at all
    if spec in ("", "always", "any"):
        return True
    try:
        a, b = (int(x) % 24 for x in spec.split("-"))
    except ValueError:
        return True
    return a <= hour < b if a < b else (hour >= a or hour < b)


def cues_in(text):
    """How many timed lines a subtitle file's text has (SRT arrows or ASS dialogue lines)."""
    return text.count("-->") or sum(1 for line in text.splitlines() if line.startswith("Dialogue:"))


class Subs:
    def __init__(self, cfg, cat):
        self.cfg, self.cat = cfg, cat
        self.dir = os.path.join(cfg.get("data_dir") or "", "shapes", "subs")
        key = cfg.get("opensubtitles_key") or ""
        user, pw = cfg.get("opensubtitles_user") or "", cfg.get("opensubtitles_password") or ""
        if cfg.get("opensubtitles_from"):
            k2, u2, p2 = account_from(cfg["opensubtitles_from"])
            key, user, pw = key or k2, user or u2, pw or p2
        self.os = OpenSubtitles(key, user, pw) if key else None
        self.hours = cfg.get("subs_hours", "1-9")
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.state = {"busy": None, "error": None, "last": None}
        self.index = self._load()
        self._parsed = {}
        self._heard = {}                    # key -> (the file it was read from, mood.heard of it)

    # ------------------------------------------------------------ what is kept
    def _path(self):
        return os.path.join(self.dir, "index.json")

    def _load(self):
        try:
            with open(self._path()) as f:
                j = json.load(f)
            if isinstance(j.get("films"), dict):
                j.setdefault("quota", {})
                return j
        except (OSError, ValueError):
            pass
        return {"films": {}, "quota": {}}

    def _save(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self._path() + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.index, f, indent=1)
        os.replace(tmp, self._path())

    def file(self, key):
        """The kept subtitle file of a film, or None."""
        e = self.index["films"].get(key) or {}
        p = os.path.join(self.dir, e["file"]) if e.get("file") else None
        return p if p and os.path.exists(p) else None

    def _keep(self, key, text, ext, **how):
        os.makedirs(self.dir, exist_ok=True)
        name = safe(key) + ext
        tmp = os.path.join(self.dir, name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, os.path.join(self.dir, name))
        self.index["films"][key] = dict(how, file=name, cues=cues_in(text), at=int(time.time()), **self._tally(text))
        self._save()

    @staticmethod
    def _tally(text):
        return {"tally": cuelib.tally(cuelib.parse(text)), "tally_v": CUES_V}

    def cues(self, key):
        """A film's subtitles split into speech, speakers, sounds, music and songs (foyer_lib/cues.py), or None.
        The kept file is the record; this is read from it again when it changes."""
        p = self.file(key)
        if not p:
            return None
        sig = (p, os.path.getmtime(p), os.path.getsize(p))
        hit = self._parsed.get(key)
        if not hit or hit[0] != sig:
            with open(p, encoding="utf-8", errors="replace") as f:
                hit = (sig, cuelib.parse(f.read()))
            self._parsed = {**{k: v for k, v in list(self._parsed.items())[-7:]}, key: hit}       # the last few films
        return hit[1]

    def songs(self, key):
        """Where a film's subtitles say a song is heard (cues.songs), or None without a kept subtitle file."""
        cs = self.cues(key)
        return None if cs is None else cuelib.songs(cs)

    def heard(self, key):
        """What a film's subtitles say is heard (mood.heard: the sound and music cues by stem), or None without SDH
        subtitles. Kept for every film, read again when its file changes."""
        p = self.file(key)
        if not p:
            return None
        sig = (p, os.path.getmtime(p), os.path.getsize(p))
        hit = self._heard.get(key)
        if not hit or hit[0] != sig:
            hit = (sig, moodlib.heard(self.cues(key) or []))
            self._heard[key] = hit
        return hit[1]

    def retally(self):
        """Count the cues of kept files that were counted by an older parser, or not at all. Number counted."""
        n = 0
        for key, e in list(self.index["films"].items()):
            p = self.file(key)
            if p and e.get("tally_v") != CUES_V:
                with open(p, encoding="utf-8", errors="replace") as f:
                    e.update(self._tally(f.read()))
                n += 1
        if n:
            self._save()
        return n

    def _failed(self, key, why, **more):
        e = self.index["films"].setdefault(key, {})
        e.update(more, tried=int(time.time()), error=str(why)[:200])
        e.pop("file", None)
        self._save()

    def refuse(self, key, why):
        """Drop a film's file from OpenSubtitles as wrong (another film's, mis-timed, ...), never to be taken again, and
        ask for another at once. False when the film has no such file."""
        with self.lock:
            e = self.index["films"].get(key) or {}
            if not self.file(key) or e.get("src") != "opensubtitles":
                return False
            self._failed(key, f"refused: {why}"[:200], refused=list(e.get("refused") or []) + [e.get("file_id")])
            e["tried"] = 0
            self._save()
        self.wake.set()
        return True

    def cover(self, t, text):
        """How much of the film (up to the credits) a subtitle file's lines reach, as a share; None if not known."""
        a = self.cat.shapes.arcs(t) if hasattr(self.cat.shapes, "arcs") else None
        lines = cuelib.read(text)
        if not (a and a.get("secs") and lines):
            return None
        return round(max(b for _, b, _ in lines) / a["secs"], 3)

    def _secs(self, r):
        """How long a copy runs, as the catalogue or the prober knows it; None when not known."""
        get = getattr(getattr(self.cat, "prober", None), "get", None)
        return r.get("dur") or ((get(r) or {}).get("dur") if get else None) or None

    def past_end(self, r, text):
        """How long after a copy ends a subtitle file's last line starts, in seconds (negative: before); None if not known.
        A line may be held past the end (a song over the credits), so it is when the line starts that counts."""
        secs, lines = self._secs(r), cuelib.read(text)
        return round(max(a for a, _, _ in lines) - secs) if secs and lines else None

    def recheck(self, films):
        """Files kept from OpenSubtitles before their reach was checked: one that falls short of the film is dropped,
        its file refused, and the film asked about again. Number dropped."""
        n, changed = 0, False
        for t, r in films:
            key = self.cat.score_key(t)
            e = self.index["films"].get(key) or {}
            p = self.file(key)
            if not p or e.get("src") != "opensubtitles":
                continue
            if "past" not in e:                         # kept before the longer-cut check: checked once
                rel = next((x for x in t.get("releases") or [] if x.get("id") == e.get("release")), r)
                with open(p, encoding="utf-8", errors="replace") as f:
                    past = self.past_end(rel, f.read())
                if past is not None:
                    e["past"], changed = past, True
                    if past > PAST_END_S:
                        self._failed(key, f"the file from OpenSubtitles ({e.get('what')}) runs {past} s past the end of this copy: "
                                          "it is for a longer cut", refused=list(e.get("refused") or []) + [e.get("file_id")])
                        e["tried"] = 0
                        n += 1
                        continue
            if e.get("cover") is not None:
                continue
            with open(p, encoding="utf-8", errors="replace") as f:
                c = self.cover(t, f.read())
            if c is None:
                continue
            e["cover"], changed = c, True
            if c < COVER_MIN:
                self._failed(key, f"the file from OpenSubtitles ({e.get('what')}) reached only {round(c * 100)}% of the film",
                             refused=list(e.get("refused") or []) + [e.get("file_id")])
                e["tried"] = 0                          # ask again at once, for another file
                n += 1
        if changed:
            self._save()
        return n

    # ------------------------------------------------------------ the network is the film's
    def _busy(self):
        if self.cat.player.now.get("playing"):
            return True
        r = getattr(self.cat, "renderer", None)
        try:
            return bool(r and r.busy())
        except Exception:
            return False

    def _extract(self, path, sid, out):
        """Copy subtitle track `sid` (1-based, among the subtitle tracks) of `path` to `out` as SRT. (ok, why)"""
        exe = shutil.which(self.cfg.get("ffmpeg") or "ffmpeg") or shutil.which("ffmpeg")
        if not exe:
            return False, "ffmpeg isn't installed"
        with tempfile.TemporaryFile() as err:
            p = subprocess.Popen([exe, "-nostdin", "-v", "error", "-y", "-i", path, "-map", f"0:s:{int(sid) - 1}", "-c:s", "srt", "-f", "srt", out],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err)
            began = time.time()
            while True:
                try:
                    rc = p.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    why = "stopped: a film started" if self._busy() else ("took too long" if time.time() - began > EXTRACT_MAX_S else None)
                    if why:
                        p.terminate()
                        try:
                            p.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            p.kill()
                            p.wait()
                        return False, why
            if rc:
                err.seek(0)
                lines = err.read().decode(errors="replace").strip().splitlines()
                return False, (lines or ["ffmpeg failed"])[-1][-200:]
        return True, None

    # ------------------------------------------------------------ one film
    def plan(self, t, r):
        """Where this film's dialogue would come from now: ("beside", path) | ("inside", track) | ("opensubtitles", tmdb id)
        | (None, why)."""
        sh = self.cat.shapes.subtitles(t, r)
        eng = [f for f in sh["beside"] if shapes.english(None, os.path.basename(f))]
        if eng:
            return "beside", sorted(eng, key=lambda f: ("sdh" not in os.path.basename(f).lower(), f))[0]
        track, tid = self._track(sh), self.tmdb_id(t)
        if track:                                       # OpenSubtitles first, until it has nothing that fits this copy
            os_none = (self.index["films"].get(self.cat.score_key(t)) or {}).get("os_none")
            if self.os and tid is not None and os_none != r["id"]:
                return "opensubtitles", tid
            return "inside", track
        if not sh["read"]:
            return None, "its tracks haven't been read yet"
        if tid is None:
            return None, "no TMDB id"
        return "opensubtitles", tid

    @staticmethod
    def _track(sh):
        """The English text track to copy out of the film (SDH first), or None."""
        inside = [s for s in sh["inside"] if shapes.english(s.get("lang"))]
        return sorted(inside, key=lambda s: (not s.get("sdh"), s["sid"]))[0] if inside else None

    def tmdb_id(self, t):
        k = str(self.cat.score_key(t) or "")
        return int(k.rsplit("-", 1)[1]) if k.startswith("tmdb-movie-") and k.rsplit("-", 1)[1].isdigit() else None

    def one(self, t, r, now=None):
        """Get one film's subtitles if it can be done now. "kept", "skipped" (not now), or "failed"."""
        key = self.cat.score_key(t)
        have = self.index["films"].get(key) or {}
        if self.file(key) and have.get("release") == r["id"]:
            return "skipped"
        if have.get("tried") and time.time() - have["tried"] < RETRY_S:
            return "skipped"
        how, what = self.plan(t, r)
        if how == "beside":
            try:
                with open(what, encoding="utf-8-sig", errors="replace") as f:
                    text = f.read()
            except OSError as e:
                self._failed(key, e, release=r["id"])
                return "failed"
            ext = os.path.splitext(what)[1].lower()
            self._keep(key, text, ext if ext in (".srt", ".ass", ".ssa", ".vtt") else ".srt", src="beside", what=os.path.basename(what),
                       release=r["id"], sdh="sdh" in what.lower())
            return "kept"
        if how == "inside":
            hour = (now or datetime.datetime.now()).hour
            if not in_hours(self.hours, hour) or self._busy():
                return "skipped"
            self.state["busy"] = f"copying out {t.get('title') or key}'s subtitles"
            os.makedirs(self.dir, exist_ok=True)
            out = os.path.join(self.dir, safe(key) + ".part.srt")
            ok, why = self._extract(r["path"], what["sid"], out)
            try:
                if ok:
                    with open(out, encoding="utf-8-sig", errors="replace") as f:
                        text = f.read()
                    if cues_in(text) < MIN_CUES:
                        self._failed(key, f"track {what['sid']} has only {cues_in(text)} lines", release=r["id"])
                        return "failed"
                    self._keep(key, text, ".srt", src="inside", what=f"track {what['sid']}" + (f" ({what['title']})" if what.get("title") else ""),
                               release=r["id"], sdh=bool(what.get("sdh")))
                    return "kept"
                if why == "stopped: a film started":
                    return "skipped"
                self._failed(key, why, release=r["id"])
                return "failed"
            finally:
                if os.path.exists(out):
                    os.remove(out)
        if how == "opensubtitles":
            if not self.os:
                return "skipped"
            q = self.index["quota"]
            if q.get("remaining") == 0 and (q.get("reset") or 0) > time.time():
                return "skipped"
            fallback = self._track(self.cat.shapes.subtitles(t, r))

            def fail(why, **more):
                """A film with a text track of its own goes to that next round, without the day's wait; one without
                tries OpenSubtitles again in a day (another file, when this one was refused)."""
                if not fallback:
                    self._failed(key, why, release=r["id"], **more)
                    return "failed"
                e = self.index["films"].setdefault(key, {})
                e.update(more, release=r["id"], os_none=r["id"], error=f"{why}; its own track is copied out instead"[:200])
                e.pop("file", None)
                self._save()
                return "failed"
            try:
                best = pick(self.os.search(what), what, set(have.get("refused") or ()))
                if not best:
                    return fail("OpenSubtitles has no English file for it")
                text, left, reset = self.os.download(best["file_id"])
            except OpenSubtitlesError as e:
                if "406" in str(e) or "quota" in str(e).lower() or "limit" in str(e).lower():
                    q.update(remaining=0, reset=int(time.time()) + RETRY_S)
                    self._save()
                    return "skipped"
                self.state["error"] = str(e)
                return "skipped"
            q.update(remaining=left, reset=reset)
            if cues_in(text) < MIN_CUES:
                return fail(f"the file from OpenSubtitles has only {cues_in(text)} lines")
            c = self.cover(t, text)
            refused = list(have.get("refused") or [])
            if c is not None and c < COVER_MIN:
                return fail(f"the file from OpenSubtitles ({best['release']}) reached only {round(c * 100)}% of the film",
                            refused=refused + [best["file_id"]])
            past = self.past_end(r, text)
            if past is not None and past > PAST_END_S:
                return fail(f"the file from OpenSubtitles ({best['release']}) runs {past} s past the end of this copy: it is for a longer cut",
                            refused=refused + [best["file_id"]])
            self._keep(key, text, ".srt", src="opensubtitles", what=best["release"], file_id=best["file_id"], release=r["id"],
                       sdh=best["sdh"], fps=best["fps"], cover=c, **({"past": past} if past is not None else {}),
                       **({"refused": refused} if refused else {}))
            return "kept"
        return "skipped"

    # ------------------------------------------------------------ the round
    def run(self):
        """One pass over the films with thumbnails: what can be had now is had. Number of files kept."""
        n = 0
        films = sorted(self.cat.shapes.films(), key=lambda tr: (tr[0].get("title") or ""))
        prober = getattr(self.cat, "prober", None)
        if prober:                                      # films read before subtitle formats were kept: read again, at the back
            prober.want([r for _, r in films], subs=True)
        with self.lock:
            self.retally()
            self.recheck(films)
            # the cheap ones first: files beside the films, then OpenSubtitles, then the long copies out of the files
            order = {"beside": 0, "opensubtitles": 1, "inside": 2}
            todo = []
            for t, r in films:
                how, _ = self.plan(t, r)
                if how:
                    todo.append((order[how], t, r))
            for _, t, r in sorted(todo, key=lambda x: x[0]):
                if self._busy():
                    break
                try:
                    if self.one(t, r) == "kept":
                        n += 1
                finally:
                    self.state["busy"] = None
        self.state["last"] = int(time.time())
        return n

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        self.wake.wait(FIRST_S)
        while True:
            self.wake.clear()
            if not self._busy():
                try:
                    self.run()
                except Exception as e:                  # the job must say why, never die
                    self.state["error"] = f"{type(e).__name__}: {e}"
            for job in (getattr(self.cat, "plots", None), getattr(self.cat, "scripts", None),     # plots, screenplays: small, so on any line
                        getattr(self.cat, "reader", None)):                                    # then Gemini reads what waits
                if job and not self._busy():
                    try:
                        job.run()
                    except Exception as e:
                        job.state["error"] = f"{type(e).__name__}: {e}"
            self.wake.wait(EVERY_S)

    def status(self):
        by = {}
        for e in self.index["films"].values():
            if e.get("file"):
                by[e["src"]] = by.get(e["src"], 0) + 1
        q = self.index["quota"]
        n = {"films": 0, "sdh": 0}
        for e in self.index["films"].values():
            t = e.get("tally") if e.get("file") else None
            if t:
                n["films"] += 1
                n["sdh"] += bool(t.get("sounds") or t.get("speakers"))
                for k, v in t.items():
                    n[k] = n.get(k, 0) + v
        n["recognised"] = sum(n.get(k, 0) for k in ("speakers", "sounds", "music", "manner"))
        return {"have": by, "cues": n, "failed": sum(1 for e in self.index["films"].values() if e.get("error")),
                "opensubtitles": {"set": bool(self.os), "login": bool(self.os and self.os.user and self.os.pw),
                                  "remaining": q.get("remaining"), "reset": q.get("reset")},
                "hours": self.hours, **self.state}
