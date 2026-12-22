"""Catalogues to browse: TMDB's trending, new, popular and top-rated films and series, marked with what the library has."""
import collections
import datetime
import threading
import time

KEEP_S = 3 * 3600
MAX_PAGE = 25                       # 20 titles each
TALK = "10763,10764,10766,10767"    # news, reality, soap, talk: they fill "popular" by airing daily
LISTS = {                           # key: (title, why, kind, TMDB settings; None is the trending list)
    "trending": ("Trending films", "this week", "movie", None),
    "home": ("New at home", "digital and disc releases of the last three months", "movie",
             {"with_release_type": "4|5", "release_date.gte": -90, "release_date.lte": 0, "vote_count.gte": 10}),
    "trending-tv": ("Trending series", "this week", "tv", None),
    "new-tv": ("New series", "started in the last three months", "tv", {"first_air_date.gte": -90, "first_air_date.lte": 0, "vote_count.gte": 5, "without_genres": TALK}),
    "popular": ("Popular films", "", "movie", {"vote_count.gte": 300}),
    "popular-tv": ("Popular series", "", "tv", {"vote_count.gte": 200, "without_genres": TALK}),
    "top": ("Top-rated films", "", "movie", {"sort_by": "vote_average.desc", "vote_count.gte": 3000}),
    "top-tv": ("Top-rated series", "", "tv", {"sort_by": "vote_average.desc", "vote_count.gte": 1000}),
}


class Browse:
    def __init__(self, cat):
        self.cat, self.kept, self.lock = cat, {}, threading.Lock()

    def _get(self, path, **params):
        """TMDB's answer, kept for three hours. A failure isn't kept."""
        k = (path, tuple(sorted(params.items())))
        with self.lock:
            hit = self.kept.get(k)
            if hit and time.time() - hit[0] < KEEP_S:
                return hit[1]
        j = self.cat.tmdb.get(path, **params)
        if j:
            with self.lock:
                if len(self.kept) > 500:
                    self.kept.clear()
                self.kept[k] = (time.time(), j)
        return j or {}

    def languages(self):
        """Languages besides English with five or more titles here, most first: each gets a row of its own."""
        n = collections.Counter((t.get("meta") or {}).get("lang") for t in list(self.cat.titles.values()))
        return [x for x, c in n.most_common() if x and x != "en" and c >= 5][:3]

    def lists(self):
        out = [{"key": k, "title": v[0], "why": v[1], "kind": v[2]} for k, v in LISTS.items()]
        return out[:4] + [{"key": "lang-" + x, "lang": x, "title": "", "why": "", "kind": "movie"} for x in self.languages()] + out[4:]

    def genres(self, kind):
        return self._get(f"/genre/{'tv' if kind == 'tv' else 'movie'}/list").get("genres") or []

    def page(self, key, n=1, genre=None):
        n = max(1, min(int(n), MAX_PAGE))
        if key.startswith("lang-") and key[5:].isalpha():
            title, why, kind, want = "", "", "movie", {"with_original_language": key[5:], "vote_count.gte": 5, "primary_release_date.lte": 0}
        else:
            title, why, kind, want = LISTS[key]
        genre = int(genre) if genre else None
        if want is None and not genre:
            j = self._get(f"/trending/{kind}/week", page=n)
        else:                                            # TMDB's trending list has no genres: the most popular of the genre instead
            today = datetime.date.today()
            p = {k: str(today + datetime.timedelta(v)) if k.endswith(("date.gte", "date.lte")) else v for k, v in (want or {}).items()}
            if genre:
                p["with_genres"] = genre
            j = self._get(f"/discover/{kind}", **{"sort_by": "popularity.desc", **p, "page": n})
        have = {(t["kind"] == "show", (t.get("meta") or {}).get("tmdb_id")): t["id"] for t in list(self.cat.titles.values())
                if t["kind"] in ("film", "concert", "show") and t.get("meta")}
        items = [{**self.cat.tmdb._cand(x), "kind": kind, "date": x.get("release_date") or x.get("first_air_date") or "",
                  "rating": round(x.get("vote_average") or 0, 1) if (x.get("vote_count") or 0) >= 20 else None,
                  "have": have.get((kind == "tv", x["id"]))} for x in j.get("results") or []]
        return {"key": key, "title": title, "why": why, "kind": kind, "items": items, "more": n < min(j.get("total_pages") or 1, MAX_PAGE)}
