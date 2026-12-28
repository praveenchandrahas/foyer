"""TMDB: who a title is (search, or an IMDb id from the release name), and what to show about it. Results are kept in
meta.json; a title TMDB does not know is asked again after a week. Images are fetched on first view and kept."""
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import cachelimit, names

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p"
GAP_S = 0.26                       # about four requests a second
RETRY_MISS_S = 7 * 24 * 3600
IMG_SIZES = {"w185", "w300", "w342", "w500", "w780", "w1280", "original"}
UA = "Foyer (local film catalogue)"


def key(t):
    """(is a series, TMDB id) for a catalogue title. Film and series ids overlap, so the id alone isn't enough; a series
    joined into one file is a film to play but carries the series' details."""
    m = t.get("meta") or {}
    return t["kind"] == "show" or m.get("kind") == "tv", m.get("tmdb_id")


class Offline(Exception):
    pass


class Tmdb:
    def __init__(self, key, region="IN"):
        self.key = (key or "").strip()
        self.region = region
        self.last = 0.0
        self.lock = threading.Lock()

    def ok(self):
        return bool(self.key)

    def get(self, path, **params):
        headers = {"User-Agent": UA, "Accept": "application/json"}
        if self.key.startswith("eyJ"):
            headers["Authorization"] = "Bearer " + self.key
        else:
            params["api_key"] = self.key
        url = f"{API}{path}?{urllib.parse.urlencode(params)}"
        why = "TMDB not reachable"
        for attempt in range(5):
            with self.lock:
                wait = GAP_S - (time.monotonic() - self.last)
                if wait > 0:
                    time.sleep(wait)
                self.last = time.monotonic()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
                    j = json.loads(r.read().decode("utf-8", "replace"))
                if isinstance(j, dict):
                    return j
                why = "TMDB's answer couldn't be read"
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(min(10, float(e.headers.get("Retry-After") or 2)))
                    continue
                if e.code in (401, 403):
                    raise PermissionError("TMDB refused the key")
                return None
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
                why = "TMDB not reachable"
            except (http.client.HTTPException, ValueError):
                # something else answered in TMDB's place (a sign-in page, a proxy's error), or the answer was cut short
                why = "TMDB's answer couldn't be read"
            time.sleep(1.5 * (attempt + 1))
        raise Offline(why)

    # ------------------------------------------------------------ finding a title
    def find(self, title, year, kind="movie", imdb=None):
        """[(id, title, year, poster, overview)] candidates, best first."""
        if imdb:
            j = self.get(f"/find/{imdb}", external_source="imdb_id") or {}
            rs = j.get("movie_results" if kind == "movie" else "tv_results") or []
            if rs:
                return [self._cand(x) for x in rs]
        q = re.sub(r"\s+", " ", re.sub(r"[:\-–]+", " ", title)).strip()
        rs = []
        if year:
            p = {"query": q, ("year" if kind == "movie" else "first_air_date_year"): year}
            rs = (self.get(f"/search/{kind}", **p) or {}).get("results") or []
            if not rs and kind == "movie":                       # release year on the file can be a year off
                for y in (year - 1, year + 1):
                    rs = (self.get(f"/search/{kind}", query=q, year=y) or {}).get("results") or []
                    if rs:
                        break
        if not rs:
            rs = (self.get(f"/search/{kind}", query=q) or {}).get("results") or []
        want = names.normalise_key(title)
        def score(x):
            t = names.normalise_key(x.get("title") or x.get("name") or "")
            ot = names.normalise_key(x.get("original_title") or x.get("original_name") or "")
            d = (x.get("release_date") or x.get("first_air_date") or "")[:4]
            exact = t == want or ot == want
            yr = year and d.isdigit() and abs(int(d) - year) <= 1
            return (exact and bool(yr), exact, bool(yr), x.get("vote_count") or 0)
        return [self._cand(x) for x in sorted(rs, key=score, reverse=True)[:8]]

    @staticmethod
    def _cand(x):
        d = (x.get("release_date") or x.get("first_air_date") or "")[:4]
        return {"id": x["id"], "title": x.get("title") or x.get("name"), "year": int(d) if d.isdigit() else None,
                "poster": x.get("poster_path"), "backdrop": x.get("backdrop_path"), "overview": x.get("overview") or ""}

    # ------------------------------------------------------------ details
    def movie(self, tid):
        d = self.get(f"/movie/{tid}", append_to_response="credits,release_dates,videos,images,keywords",
                     include_image_language="en,null") or {}
        if not d:
            return None
        cert = ""
        for want in (self.region, "US"):
            for c in (d.get("release_dates") or {}).get("results", []):
                if c.get("iso_3166_1") == want:
                    cert = next((x.get("certification") for x in c.get("release_dates", []) if x.get("certification")), "")
                if cert:
                    break
            if cert:
                break
        crew = (d.get("credits") or {}).get("crew", [])
        out = self._common(d, "movie")
        out.update({
            "title": d.get("title"), "original_title": d.get("original_title"),
            "year": int(d["release_date"][:4]) if (d.get("release_date") or "")[:4].isdigit() else None,
            "release_date": d.get("release_date"), "runtime": d.get("runtime"), "cert": cert,
            "directors": [c["name"] for c in crew if c.get("job") == "Director"],
            "writers": list(dict.fromkeys(c["name"] for c in crew if c.get("department") == "Writing"))[:4],
            "composer": next((c["name"] for c in crew if c.get("job") == "Original Music Composer"), None),
            "dop": next((c["name"] for c in crew if c.get("job") == "Director of Photography"), None),
            "collection": (d.get("belongs_to_collection") or {}).get("name"),
            "collection_id": (d.get("belongs_to_collection") or {}).get("id"),
            "budget": d.get("budget") or None, "revenue": d.get("revenue") or None,
            "keywords": [k["name"] for k in (d.get("keywords") or {}).get("keywords", [])][:25],
        })
        return out

    def tv(self, tid, seasons=()):
        d = self.get(f"/tv/{tid}", append_to_response="aggregate_credits,content_ratings,videos,images,keywords,external_ids",
                     include_image_language="en,null") or {}
        if not d:
            return None
        cert = ""
        for want in (self.region, "US"):
            cert = next((c.get("rating") for c in (d.get("content_ratings") or {}).get("results", []) if c.get("iso_3166_1") == want), "")
            if cert:
                break
        out = self._common(d, "tv", credits_key="aggregate_credits")
        out.update({
            "title": d.get("name"), "original_title": d.get("original_name"),
            "year": int(d["first_air_date"][:4]) if (d.get("first_air_date") or "")[:4].isdigit() else None,
            "release_date": d.get("first_air_date"), "runtime": (d.get("episode_run_time") or [None])[0], "cert": cert,
            "directors": [c["name"] for c in d.get("created_by", [])], "status": d.get("status"),
            "networks": [n["name"] for n in d.get("networks", [])][:3], "n_seasons": d.get("number_of_seasons"),
            "keywords": [k["name"] for k in (d.get("keywords") or {}).get("results", [])][:25],
            "imdb_id": (d.get("external_ids") or {}).get("imdb_id"), "seasons": {},
        })
        for n in seasons:
            s = self.get(f"/tv/{tid}/season/{n}") or {}
            out["seasons"][str(n)] = {
                "name": s.get("name"), "overview": s.get("overview") or "", "poster": s.get("poster_path"),
                "episodes": {str(e["episode_number"]): {"name": e.get("name"), "overview": e.get("overview") or "",
                             "still": e.get("still_path"), "air": e.get("air_date"), "runtime": e.get("runtime"),
                             "rating": round(e.get("vote_average") or 0, 1) or None} for e in s.get("episodes", [])}}
        return out

    @staticmethod
    def _common(d, kind, credits_key="credits"):
        imgs = d.get("images") or {}
        logos = sorted(imgs.get("logos") or [], key=lambda x: (x.get("iso_639_1") != "en", -(x.get("vote_average") or 0)))
        backs = sorted(imgs.get("backdrops") or [], key=lambda x: (x.get("iso_639_1") is not None, -(x.get("vote_average") or 0)))
        vids = [v for v in (d.get("videos") or {}).get("results", []) if v.get("site") == "YouTube"]
        trailer = next((v["key"] for t in ("Trailer", "Teaser") for v in sorted(vids, key=lambda v: not v.get("official"))
                        if v.get("type") == t), None)
        cast = []
        for c in (d.get(credits_key) or {}).get("cast", [])[:15]:
            role = c.get("character") or ", ".join(r.get("character", "") for r in c.get("roles", [])[:1])
            cast.append({"name": c.get("name"), "role": role, "photo": c.get("profile_path")})
        return {
            "tmdb_id": d["id"], "kind": kind, "imdb_id": d.get("imdb_id"),
            "rating": round(float(d.get("vote_average") or 0), 1) or None, "votes": d.get("vote_count") or 0,
            "genres": [g["name"] for g in d.get("genres", [])], "overview": d.get("overview") or "",
            "tagline": d.get("tagline") or "", "lang": d.get("original_language"),
            "countries": [c.get("iso_3166_1") for c in d.get("production_countries", [])][:3],
            "studios": [c["name"] for c in d.get("production_companies", [])][:3],
            "poster": d.get("poster_path"), "backdrop": d.get("backdrop_path") or (backs[0]["file_path"] if backs else None),
            "backdrops": [b["file_path"] for b in backs[:6]],
            "logo": logos[0]["file_path"] if logos else None, "trailer": trailer, "cast": cast,
            "fetched": int(time.time()),
        }


# ---------------------------------------------------------------- image cache
SAFE = re.compile(r"^/[A-Za-z0-9_\-]+\.(jpg|png|svg|webp)$")


def image(cache_dir, size, path):
    """Local path of a TMDB image, fetched once. None for an invalid request or when offline."""
    if size not in IMG_SIZES or not SAFE.match(path or ""):
        return None
    d = os.path.join(cache_dir, "img", size)
    dest = os.path.join(d, path.lstrip("/"))
    if os.path.exists(dest):
        cachelimit.used(dest)
        return dest
    os.makedirs(d, exist_ok=True)
    try:
        req = urllib.request.Request(f"{IMG}/{size}{path}", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    tmp = dest + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    return dest
