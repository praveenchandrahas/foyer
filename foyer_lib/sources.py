"""Films and episodes that aren't in the library, played from the Stremio addons you use.

Foyer has no list of sources. It asks your addons by IMDb id, with the open addon protocol (GET <addon>/stream/<kind>/<id>.json),
and plays the link one of them answers with. With an addon set up for a debrid account, that link is the file on the account:
it plays at once, and the file joins the library when the mount shows it.

Links and addon addresses can hold account keys. They stay in this process (and in streams.json, readable only by you, for what
you played): the page gets a made-up key per copy, and the player gets an address on Foyer itself, relayed as in webdav.py.
"""
import concurrent.futures
import difflib
import hashlib
import http.client
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from . import names, stremio, tmdb, webdav

UA = "Foyer/0.1"
UNITS = {"M": 2 ** 20, "G": 2 ** 30, "T": 2 ** 40}          # addons write GB and mean GiB
KEEP_PLAYED = 30
LAND_WAIT_S, LAND_EVERY_S = 900, 15


CINEMETA = "https://v3-cinemeta.strem.io"
CINEMETA_S = 5
NEAR = {"movie": 4, "tv": 2}         # how many of its answers are looked up on TMDB


class SourceError(ValueError):
    """Something the page should show. Never holds a link or an addon's address."""


def addon_bases(text):
    """[(name, address)] from the `sources` setting."""
    out = []
    for u in re.split(r"[;\s]+", text or ""):
        u = re.sub(r"^stremio://", "https://", u.strip())
        if re.match(r"https?://[^/]+", u):
            out.append((urllib.parse.urlsplit(u).hostname, u))
    return out


def parse_stream(s, addon=""):
    """One addon answer that has a link, as {url, name, size, seeds, chips, res, ready, addon}; None for anything else."""
    if not isinstance(s, dict) or not re.match(r"https?://[^/]+/", str(s.get("url") or "")):
        return None
    hints = s.get("behaviorHints") if isinstance(s.get("behaviorHints"), dict) else {}
    tag = str(s.get("name") or "")
    text = "\n".join([tag] + [str(s.get(k) or "") for k in ("title", "description")])
    lines = [x.strip() for x in str(s.get("title") or s.get("description") or "").splitlines() if x.strip()]
    file = os.path.basename(str(hints.get("filename") or ""))
    size = hints.get("videoSize")
    if not isinstance(size, (int, float)) or size <= 0:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*([MGT])i?B\b", text, re.I)
        size = float(m.group(1).replace(",", ".")) * UNITS[m.group(2).upper()] if m else 0
    seeds = re.search(r"(?:👤|seed(?:er)?s?\s*:?)\s*(\d+)", text, re.I)
    top = lines[0] if lines else ""
    chips = max((names.chips_of(re.sub(r"[._]+", " ", x)) for x in (file, top)), key=len) or names.chips_of(text)
    ready = False if re.search(r"download|⬇|⏳|uncached", tag, re.I) else True if re.search(r"\+\]|⚡", text) else None
    return {"url": s["url"], "name": (file or top or tag or "Unnamed")[:240], "size": int(size), "seeds": int(seeds.group(1)) if seeds else None,
            "chips": chips, "res": names.res_rank(chips), "ready": ready, "addon": addon}


def alike(q, title):
    """True when some run of words in `title` is spelled nearly like `q`; spaces, accents and punctuation don't matter."""
    def words(x):
        x = "".join(c for c in unicodedata.normalize("NFD", x.lower()) if not unicodedata.combining(c))
        return re.findall(r"[^\W_]+", re.sub(r"['’]", "", x))
    want, t = "".join(words(q)), words(title)
    runs = ("".join(t[a:b]) for a in range(len(t)) for b in range(a + 1, len(t) + 1))
    if len(want) < 6:                                      # in a short word, one other letter makes another word
        return want in runs
    return any(difflib.SequenceMatcher(None, want, r, autojunk=False).ratio() >= 0.8 for r in runs if abs(len(r) - len(want)) <= 4)


def spelled_like(q, kind):
    """[(title, year, IMDb id)] from Cinemeta, the catalogue Stremio searches, which forgives typos. No answer: an empty list."""
    try:
        rq = urllib.request.Request(f"{CINEMETA}/catalog/{'series' if kind == 'tv' else 'movie'}/top/search={urllib.parse.quote(q, safe='')}.json", headers={"User-Agent": UA})
        with urllib.request.urlopen(rq, timeout=CINEMETA_S) as r:
            metas = json.loads(r.read(4_000_000)).get("metas") or []
        out = []
        for m in metas:
            y = re.match(r"\d{4}", str(m.get("releaseInfo") or ""))
            imdb = str(m.get("imdb_id") or m.get("id") or "")
            if y and re.fullmatch(r"tt\d+", imdb) and alike(q, str(m.get("name") or "")):
                out.append((m["name"], int(y[0]), imdb))
        return out
    except (OSError, ValueError, AttributeError, TypeError, http.client.HTTPException):
        return []


def ask(name, address, kind, vid):
    base = re.sub(r"/manifest\.json$", "", address).rstrip("/")
    try:
        rq = urllib.request.Request(f"{base}/stream/{kind}/{vid}.json", headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(rq, timeout=20) as r:
            streams = json.loads(r.read(8_000_000).decode("utf-8", "replace")).get("streams") or []
        if not isinstance(streams, list):
            raise ValueError("streams is not a list")
    except urllib.error.HTTPError as e:
        e.close()
        raise SourceError(f"{name}: HTTP {e.code}") from None
    except (OSError, ValueError, AttributeError, http.client.HTTPException) as e:    # the last: not HTTP at all, or cut short
        raise SourceError(f"{name}: no usable answer ({type(e).__name__})") from None
    return [x for x in (parse_stream(s, name) for s in streams) if x]


def search(bases, kind, vid):
    """(copies, errors): the addons' answers together, the same file once; ready first, then best picture, then largest."""
    found, errors = [], []
    with concurrent.futures.ThreadPoolExecutor(max(1, len(bases))) as ex:
        for f in [ex.submit(ask, n, u, kind, vid) for n, u in bases]:
            try:
                got = f.result()
            except SourceError as e:
                errors.append(str(e))
                continue
            for x in got:
                same = next((y for y in found if y["name"].lower() == x["name"].lower() and abs(y["size"] - x["size"]) <= 0.02 * max(y["size"], x["size"])), None)
                if not same:
                    found.append(x)
                elif x["ready"] and not same["ready"]:
                    found[found.index(same)] = x
    found.sort(key=lambda x: (x["ready"] is False, -x["res"], "REMUX" not in x["chips"], -x["size"]))
    return found[:120], errors


class Direct(webdav.WebDav):
    """The relay's reader for links: a "path" is a copy's key."""

    def __init__(self, url_of, timeout=40):
        self.url_of, self.timeout = url_of, timeout
        self.origin = self.auth = None
        self.links, self.lock = {}, threading.Lock()

    def covers(self, key):
        return bool(self.url_of(key))

    def _address(self, key):
        return self.url_of(key)


class Online:
    def __init__(self, cat):
        self.by_imdb = {}                       # IMDb id -> TMDB's short details, for search
        self.cat, self.cfg = cat, cat.cfg
        self.copies, self.lock = {}, threading.Lock()        # key -> copy, for this run of Foyer
        self.saved = os.path.join(self.cfg["cache_dir"], "streams.json")
        self.played = {}                                     # key -> copy, kept so a film goes on after Foyer restarts
        try:
            with open(self.saved) as f:
                self.played = json.load(f)
        except (OSError, ValueError):
            pass
        self.direct = Direct(lambda k: (self.get(k) or {}).get("url"))
        self.known = []

    def get(self, key):
        return self.copies.get(key) or self.played.get(key)

    def on(self):
        return bool(self.cfg.get("sources") or self.cfg.get("sources_from")) and self.cat.tmdb.ok()

    def bases(self):
        got = addon_bases(self.cfg.get("sources"))
        if self.cfg.get("sources_from"):
            only = [x.strip().lower() for x in (self.cfg.get("sources_only") or "").split(";") if x.strip()]
            here = [(n, u) for n, u in stremio.addons(self.cfg["sources_from"])
                    if re.match(r"https?://", u) and (not only or any(n.lower().startswith(o) for o in only))]
            self.known = here or self.known                  # Chrome may be rewriting its files this moment
            got += self.known
        if not got:
            raise SourceError("none of your addons were found; check sources_from and sources_only in foyer.ini")
        return got

    # ------------------------------------------------------------ finding
    def find(self, q):
        """Films that aren't in the library, and series (one you have may lack episodes). TMDB wants exact spelling, so Stremio's
        own catalogue is asked as well, and what it finds under a nearly equal name comes first."""
        have = {tmdb.key(t): t["id"] for t in list(self.cat.titles.values())
                if t["kind"] in ("film", "concert", "show") and t.get("meta")}
        kinds = ("movie", "tv")
        with concurrent.futures.ThreadPoolExecutor(9) as ex:
            exact = {k: ex.submit(self.cat.tmdb.find, q, None, k) for k in kinds}
            close = {k: ex.submit(spelled_like, q, k) for k in kinds}
            listed = {k: f.result() for k, f in exact.items()}

            def same(kind, title, year, imdb):
                c = next((x for x in listed[kind] if x["title"] == title and x["year"] == year), None) or self.by_imdb.get(imdb)
                if not c:
                    c = self.by_imdb[imdb] = next(iter(self.cat.tmdb.find(title, year, kind, imdb=imdb)), None)
                return c
            near = {k: [ex.submit(same, k, *m) for m in f.result()[:NEAR[k]]] for k, f in close.items()}
            for k in kinds:
                merged = {c["id"]: c for c in [f.result() for f in near[k]] + listed[k] if c}      # the near ones first, each once
                listed[k] = list(merged.values())
        films = [{**c, "kind": "movie"} for c in listed["movie"] if (False, c["id"]) not in have]
        shows = [{**c, "kind": "tv", "have": (True, c["id"]) in have} for c in listed["tv"]]
        return films + shows

    def seasons(self, tmdb):
        d = self.cat.tmdb.get(f"/tv/{int(tmdb)}") or {}
        return [{"n": s["season_number"], "name": s.get("name") or f"Season {s['season_number']}"}
                for s in sorted(d.get("seasons") or [], key=lambda s: (s["season_number"] == 0, s["season_number"])) if s.get("episode_count")]

    def episodes(self, tmdb, season):
        d = self.cat.tmdb.get(f"/tv/{int(tmdb)}/season/{int(season)}") or {}
        return [{"n": e["episode_number"], "name": e.get("name") or "", "air": e.get("air_date") or ""} for e in d.get("episodes") or []]

    def look(self, kind, tmdb, title, season=None, episode=None):
        """The copies of one film or episode, without their links."""
        if kind not in ("movie", "tv"):
            raise SourceError("films and series only")
        d = self.cat.tmdb.get(f"/{kind}/{int(tmdb)}", append_to_response="external_ids") or {}
        imdb = (d.get("external_ids") or {}).get("imdb_id") or ""
        if not re.fullmatch(r"tt\d{5,10}", imdb):
            raise SourceError("TMDB has no IMDb id for this one, so your addons can't be asked")
        vid, label = imdb, str(d.get("title") or d.get("name") or title or "")
        if kind == "tv":
            vid = f"{imdb}:{int(season)}:{int(episode)}"
            label += f" · S{int(season):02d}E{int(episode):02d}"
        got, errors = search(self.bases(), "movie" if kind == "movie" else "series", vid)
        out = []
        with self.lock:
            if len(self.copies) > 5000:
                self.copies.clear()
            for x in got:
                key = hashlib.sha1(x["url"].encode()).hexdigest()[:12]
                self.copies[key] = {**x, "vid": vid, "title": label, "lang": d.get("original_language"),
                                    "poster": d.get("poster_path"), "backdrop": d.get("backdrop_path")}
                out.append({**{k: v for k, v in x.items() if k != "url"}, "key": key})
        return {"copies": out, "errors": errors, "resume": (self.position(vid) or {}).get("pos") or 0}

    # ------------------------------------------------------------ playing
    @staticmethod
    def path(c):
        """What the watch history calls it. Its last part is the file's name, by which the library copy takes the position over."""
        return f"stream:/{c['vid']}/{c['name']}"

    def position(self, vid):
        hs = [h for p, h in self.cat.store.history().items() if p.startswith(f"stream:/{vid}/")]
        return max(hs, key=lambda h: h.get("updated") or 0, default=None)

    def open(self, key, play=True, job=None):
        with self.cat.playback.job(job):
            return self._open(key, play)

    def _open(self, key, play):
        """Ask for the file, which also puts it on the debrid account, and start it unless `play` is false."""
        c = self.get(key)
        if not c:
            raise SourceError("this list is out of date; open the title again")
        tell = self.cat.playback.tell
        tell(0.2, f"Asking {c['addon']} for the file")
        try:
            size = self.direct.link(key)[1]
        except webdav.Unavailable as e:
            raise SourceError(f"{c['addon']} didn't give the file ({e}); try another copy") from None
        # an addon answers with a short notice clip when the account doesn't have the file
        if size < (min(c["size"] * 0.5, 200e6) if c["size"] else 30e6):
            with self.direct.lock:
                self.direct.links.pop(key, None)
            raise SourceError("this copy isn't ready on your debrid account. The addon may have started fetching it: try again later, or pick another copy")
        with self.lock:
            self.played.pop(key, None)
            self.played[key] = c
            self.played = dict(list(self.played.items())[-KEEP_PLAYED:])
            os.makedirs(os.path.dirname(self.saved), exist_ok=True)
            with open(os.open(self.saved + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(self.played, f)
            os.replace(self.saved + ".tmp", self.saved)
        if play:
            args = ["--force-window=yes", webdav.RECONNECT]
            h = self.position(c["vid"]) or {}
            if h.get("pos") and not h.get("watched"):
                args.append(f"--start={int(h['pos'])}")
            if c.get("lang") and c["lang"] != "en":
                args.append("--slang=eng,en")
            args.append(f"--force-media-title={c['title']}")
            url = f"http://127.0.0.1:{self.cfg['port']}/stream/{key}/{urllib.parse.quote(c['name'], safe='')}"
            tell(0.55, "Starting the player")
            self.cat.player.launch(args + [url], self.path(c), self.info(c))
            self.cat.playback.launched(h["pos"] if h.get("pos") and not h.get("watched") else None)
        threading.Thread(target=self._land, args=(c["name"],), daemon=True).start()
        return {"title": c["title"], "playing": play}

    @staticmethod
    def info(c):
        return {"title": c["title"], "poster": c.get("poster"), "backdrop": c.get("backdrop"), "kind": "stream", "imdb": c.get("vid")}

    def by_path(self, path):
        return next((self.info(c) for c in list(self.played.values()) if self.path(c) == path), None)

    def _land(self, name):
        """Rescan when something new shows up on the mount, until the file is in the library."""
        try:
            before, end = set(os.listdir(self.cfg["library"])), time.time() + LAND_WAIT_S
            while time.time() < end:
                if any(os.path.basename(p) == name for p in list(self.cat.by_path)):
                    return
                time.sleep(LAND_EVERY_S)
                now = set(os.listdir(self.cfg["library"]))
                if now - before:
                    before = now
                    self.cat.rescan()
        except OSError as e:
            print("foyer: waiting for the new file on the mount:", e, flush=True)
