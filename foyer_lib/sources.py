"""Find a copy of a film that isn't in the library, and add it to your Real-Debrid account.

Foyer has no list of sources. It asks the Stremio addons named in foyer.ini (`sources`), by the film's IMDb id, with the
open addon protocol (GET <addon>/stream/movie/<imdb id>.json), and shows what they answer. Adding one gives its hash to
Real-Debrid; once it is ready there it appears on the mount like everything else, and a rescan puts it in the library.
"""
import concurrent.futures
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import names

RD_API = "https://api.real-debrid.com/rest/1.0"
UA = "Foyer/0.1"
HASH = re.compile(r"[0-9a-f]{40}")
VIDEO = (".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".webm", ".wmv", ".iso")
UNITS = {"MB": 1e6, "MIB": 2 ** 20, "GB": 1e9, "GIB": 2 ** 30, "TB": 1e12, "TIB": 2 ** 40}
READY_WAIT_S = 8                    # a copy Real-Debrid already holds is ready within seconds of being added
MOUNT_WAIT_S = 600
DEAD = ("error", "magnet_error", "virus", "dead")


class SourceError(Exception):
    """Something the page should show. Never holds an addon's address or the token: either can be a secret."""


# ---------------------------------------------------------------- asking the addons
def addon_bases(text):
    out = []
    for u in re.split(r"[;\s]+", text or ""):
        u = re.sub(r"^stremio://", "https://", u.strip())
        u = re.sub(r"/manifest\.json$", "", u).rstrip("/")
        if re.match(r"https?://[^/]+", u):
            out.append(u)
    return out


def parse_stream(s, addon=""):
    """One addon answer as {hash, name, size, seeds, chips, res, file, idx, addon}, or None when it isn't a torrent."""
    if not isinstance(s, dict):
        return None
    h = str(s.get("infoHash") or "").lower()
    if not HASH.fullmatch(h):
        return None
    hints = s.get("behaviorHints") if isinstance(s.get("behaviorHints"), dict) else {}
    text = "\n".join(str(s.get(k) or "") for k in ("name", "title", "description"))
    lines = [x.strip() for x in str(s.get("title") or s.get("description") or "").splitlines() if x.strip()]
    file = os.path.basename(str(hints.get("filename") or ""))
    name = lines[0] if lines else (file or str(s.get("name") or "Unnamed"))
    size = hints.get("videoSize")
    if not isinstance(size, (int, float)):
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*([MGT]i?B)\b", text, re.I)
        size = float(m.group(1).replace(",", ".")) * UNITS[m.group(2).upper()] if m else 0
    seeds = re.search(r"(?:👤|seed(?:er)?s?\s*:?)\s*(\d+)", text, re.I)
    chips = names.chips_of(re.sub(r"[._]+", " ", f"{name} {file}")) or names.chips_of(text)
    idx = s.get("fileIdx")
    return {"hash": h, "name": name[:240], "file": file[:240], "idx": idx if isinstance(idx, int) else None, "size": int(size),
            "seeds": int(seeds.group(1)) if seeds else None, "chips": chips, "res": names.res_rank(chips), "addon": addon}


def ask(base, imdb):
    host = urllib.parse.urlsplit(base).hostname or "addon"
    try:
        rq = urllib.request.Request(f"{base}/stream/movie/{imdb}.json", headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(rq, timeout=15) as r:
            streams = json.loads(r.read(5_000_000).decode("utf-8", "replace")).get("streams") or []
    except urllib.error.HTTPError as e:
        e.close()
        raise SourceError(f"{host}: HTTP {e.code}") from None
    except (OSError, ValueError, AttributeError) as e:
        raise SourceError(f"{host}: no usable answer ({type(e).__name__})") from None
    return [x for x in (parse_stream(s, host) for s in streams) if x]


def search(bases, imdb):
    """(copies, errors): the addons' answers together, one per hash, best picture first and then largest."""
    if not re.fullmatch(r"tt\d{5,10}", imdb or ""):
        raise SourceError("TMDB has no IMDb id for this film, so the addons can't be asked")
    found, errors = {}, []
    with concurrent.futures.ThreadPoolExecutor(max(1, len(bases))) as ex:
        for f in [ex.submit(ask, b, imdb) for b in bases]:
            try:
                for x in f.result():
                    found.setdefault(x["hash"], x)
            except SourceError as e:
                errors.append(str(e))
    out = sorted(found.values(), key=lambda x: (-x["res"], "REMUX" not in x["chips"], -x["size"]))
    return out[:100], errors


# ---------------------------------------------------------------- Real-Debrid
class RealDebrid:
    def __init__(self, token, base=RD_API):
        self.token, self.base = token, base
        self.lock, self.last = threading.Lock(), 0.0

    def call(self, method, path, data=None):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        for attempt in range(4):
            with self.lock:                                  # the API allows 250 requests a minute
                time.sleep(max(0.0, 0.26 - (time.monotonic() - self.last)))
                self.last = time.monotonic()
            rq = urllib.request.Request(self.base + path, data=body, method=method,
                                        headers={"Authorization": "Bearer " + self.token, "User-Agent": UA})
            try:
                with urllib.request.urlopen(rq, timeout=30) as r:
                    raw = r.read()
                return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                with e:
                    raw = e.read()
                if e.code == 429 and attempt < 3:
                    time.sleep(2 * (attempt + 1))
                    continue
                try:
                    why = str(json.loads(raw).get("error") or "")
                except (ValueError, AttributeError):
                    why = ""
                if e.code == 401:
                    raise SourceError("Real-Debrid refused the token") from None
                raise SourceError(f"Real-Debrid: {why.replace('_', ' ') or f'HTTP {e.code}'}") from None
            except (OSError, ValueError) as e:
                # only a read is safe to repeat: an add that got no answer may still have been done
                if method == "GET" and attempt < 3:
                    time.sleep(1 + attempt)
                    continue
                raise SourceError(f"Real-Debrid didn't answer ({type(e).__name__})") from None
        raise SourceError("Real-Debrid is asking for fewer requests; try again in a minute")

    def torrents(self):
        out, page = [], 1
        while page < 50:
            got = self.call("GET", f"/torrents?limit=1000&page={page}") or []
            out += got
            if len(got) < 1000:
                break
            page += 1
        return out

    def info(self, tid):
        return self.call("GET", f"/torrents/info/{urllib.parse.quote(tid, safe='')}") or {}


def pick_file(files, name="", idx=None):
    """The id of the film in a torrent: the file the addon named, else the one at its index, else the largest video."""
    vids = [f for f in files if str(f.get("path") or "").lower().endswith(VIDEO)]
    if not vids:
        return None
    for f in vids:
        if name and os.path.basename(f["path"]) == name:
            return f["id"]
    if idx is not None and 0 <= idx < len(files) and files[idx] in vids:
        return files[idx]["id"]
    return max(vids, key=lambda f: f.get("bytes") or 0)["id"]


class Adder:
    """Adds chosen copies and follows each until it is in the library. jobs: hash -> {state, name, progress, id, error}
    with state adding, downloading, mounting, done, not_ready or failed."""

    def __init__(self, cat, bases, rd):
        self.cat, self.bases, self.rd = cat, bases, rd
        self.jobs, self.lock = {}, threading.Lock()

    def _set(self, h, **k):
        with self.lock:
            self.jobs.setdefault(h, {}).update(k)
            return dict(self.jobs[h])

    def status(self):
        with self.lock:
            return {h: dict(j) for h, j in self.jobs.items()}

    def copies(self, imdb):
        out, errors = search(self.bases, imdb)
        try:
            mine = {str(t.get("hash") or "").lower() for t in self.rd.torrents()}
        except SourceError as e:
            mine = set()
            errors.append(str(e))
        return {"copies": [{**x, "mine": x["hash"] in mine} for x in out], "errors": errors}

    def add(self, h, name="", file="", idx=None, wait=False):
        """Add a copy. When Real-Debrid doesn't have it ready it is taken off the account again, unless `wait`."""
        h = (h or "").lower()
        if not HASH.fullmatch(h):
            raise SourceError("not a torrent hash")
        with self.lock:
            if self.jobs.get(h, {}).get("state") in ("adding", "downloading", "mounting"):
                return dict(self.jobs[h])
            self.jobs[h] = {"state": "adding", "name": name[:240], "progress": 0, "id": None, "error": None}
        new = None                                           # the torrent this call added: the only one it may remove
        try:
            old = next((t for t in self.rd.torrents() if str(t.get("hash") or "").lower() == h), None)
            if old:
                tid = old["id"]
            else:
                tid = new = self.rd.call("POST", "/torrents/addMagnet", {"magnet": f"magnet:?xt=urn:btih:{h}"})["id"]
            end, chosen = time.time() + READY_WAIT_S, False
            while True:
                i = self.rd.info(tid)
                st = i.get("status")
                if st == "waiting_files_selection" and not chosen:
                    fid = pick_file(i.get("files") or [], file, idx)
                    if fid is None:
                        raise SourceError("there is no video file in this one")
                    self.rd.call("POST", f"/torrents/selectFiles/{tid}", {"files": str(fid)})
                    chosen = True
                    continue
                if st == "downloaded" or st in DEAD or time.time() > end:
                    break
                time.sleep(0.7)
            if st in DEAD:
                raise SourceError(f"Real-Debrid can't use this one ({st.replace('_', ' ')})")
            if st != "downloaded" and not wait and not old:
                self.rd.call("DELETE", f"/torrents/delete/{new}")
                return self._set(h, state="not_ready")
            job = self._set(h, state="mounting" if st == "downloaded" else "downloading", progress=i.get("progress") or 0)
            threading.Thread(target=self._follow, args=(h, tid, file, idx, chosen), daemon=True).start()
            return job
        except (SourceError, KeyError, TypeError) as e:
            msg = str(e) if isinstance(e, SourceError) else "Real-Debrid's answer made no sense"
            if new:
                try:
                    self.rd.call("DELETE", f"/torrents/delete/{new}")
                except SourceError:
                    msg += "; it may still be listed on your account"
            return self._set(h, state="failed", error=msg)

    def _follow(self, h, tid, file, idx, chosen):
        try:
            misses = 0
            while True:
                try:
                    i, misses = self.rd.info(tid), 0
                except SourceError:
                    misses += 1
                    if misses > 10:
                        raise
                    time.sleep(30)
                    continue
                st = i.get("status")
                if st == "downloaded":
                    break
                if st in DEAD:
                    raise SourceError(f"Real-Debrid gave up on it ({st.replace('_', ' ')})")
                if st == "waiting_files_selection" and not chosen:
                    fid = pick_file(i.get("files") or [], file, idx)
                    if fid is None:
                        raise SourceError("there is no video file in this one")
                    self.rd.call("POST", f"/torrents/selectFiles/{tid}", {"files": str(fid)})
                    chosen = True
                self._set(h, state="downloading", progress=i.get("progress") or 0)
                time.sleep(15)
            self._set(h, state="mounting", progress=100)
            self._set(h, state="done", id=self._wait_mount(i))
        except SourceError as e:
            self._set(h, state="failed", error=str(e))
        except Exception as e:                               # a job must end with something to show
            print("foyer: adding failed:", repr(e), flush=True)
            self._set(h, state="failed", error="something went wrong; see Foyer's log")

    def _wait_mount(self, info):
        """The title's id once the new folder is on the mount and scanned."""
        lib = self.cat.cfg["library"].rstrip("/")
        tops = {str(info.get(k) or "").strip("/") for k in ("filename", "original_filename")} - {""}
        tops |= {os.path.splitext(t)[0] for t in tops}
        end = time.time() + MOUNT_WAIT_S
        while time.time() < end:
            for t in tops:
                if "/" not in t and os.path.exists(os.path.join(lib, t)):
                    self.cat.rescan()
                    at = os.path.join(lib, t)
                    hit = next((v["id"] for p, v in list(self.cat.by_path.items()) if p == at or p.startswith(at + "/")), None)
                    if hit:
                        return hit
            time.sleep(5)
        raise SourceError("it is on Real-Debrid, but hasn't appeared on the mount yet; try Rescan later")


def from_config(cat):
    """The Adder, or None unless both an addon and a token are set."""
    bases = addon_bases(cat.cfg.get("sources"))
    token = (os.environ.get("RD_API_TOKEN") or cat.cfg.get("rd_token") or "").strip()
    return Adder(cat, bases, RealDebrid(token)) if bases and token else None
