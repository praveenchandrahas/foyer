"""Story shapes, part 3, step 2: each film's plot, from the English Wikipedia, for the story's readers.

The way there: one Wikidata query per round (SPARQL, at query.wikidata.org) gives, for every film due, the item that
carries its TMDB id and that item's English Wikipedia article (failing that, TMDB's own external_ids name the item, or
the film's IMDb id finds it); an id carried by two items finds nothing, as Foyer doesn't guess. The article's and the article's "Plot" section (or "Synopsis", "Plot
summary", ...) is kept as plain text, with the article's name and revision so the text can be traced, in
shapes/plots.json. Only films with thumbnails are asked about, one request at a time, and nothing is asked while a film
plays. What leaves this computer: TMDB ids to Wikidata (and TMDB), a Wikidata id or IMDb id to Wikidata, an article name to Wikipedia,
with a User-Agent naming Foyer. Wikipedia's text is CC BY-SA; it stays on this computer (not in the backup_to copy)."""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import tmdb as tmdb_mod

WIKIDATA = "https://www.wikidata.org/w/api.php"
SPARQL = "https://query.wikidata.org/sparql"
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
UA = "Foyer/1 (local film catalogue; plot sections for its own reading)"
RETRY_S = 7 * 24 * 3600            # a film without a plot is asked about again a week later
GAP_S = 2.0                        # between Wikimedia requests: well inside what its API asks of a client
BUSY_TRIES = 4                     # a 429 ("too many requests") is waited out this many times before the round gives up
BUSY_WAIT_S = 30                   # when Wikimedia doesn't say how long to wait (Retry-After); at most twice that
MIN_CHARS = 300                    # a plot section shorter than this is a stub, not the story
HEADINGS = ("plot", "plot summary", "synopsis", "story", "storyline", "summary", "premise", "plot synopsis")
PLOTS_V = 1


class WikiError(Exception):
    pass


def plot_of(text):
    """The plot section of an article's plain text (as Wikipedia's extracts give it, with "== Heading ==" lines), its
    sub-headings dropped, or "" if it has none."""
    out, inside = [], False
    for line in text.splitlines():
        m = re.fullmatch(r"(=+)\s*(.*?)\s*\1", line.strip())
        if m and len(m.group(1)) == 2:
            if inside:
                break
            inside = re.sub(r"\s+", " ", m.group(2)).strip().lower() in HEADINGS
            continue
        if inside and not m:
            out.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


class Wiki:
    """The Wikidata and Wikipedia questions, one at a time, a second apart."""
    def __init__(self, urlopen=urllib.request.urlopen, gap=GAP_S, sleep=time.sleep):
        self.urlopen, self.gap, self.sleep, self.last = urlopen, gap, sleep, 0.0

    def _get(self, base, post=False, **params):
        if base != SPARQL:
            params.update(format="json", formatversion=2)
        q = urllib.parse.urlencode(params)
        req = urllib.request.Request(base if post else base + "?" + q, data=q.encode() if post else None,
                                     headers={"User-Agent": UA, "Accept": "application/sparql-results+json" if base == SPARQL else "application/json"})
        for attempt in range(BUSY_TRIES + 1):
            wait = self.gap - (time.monotonic() - self.last)
            if wait > 0:
                self.sleep(wait)
            self.last = time.monotonic()
            try:
                with self.urlopen(req, timeout=30) as r:
                    j = json.load(r)
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < BUSY_TRIES:
                    try:
                        after = float((e.headers or {}).get("Retry-After") or BUSY_WAIT_S)
                    except ValueError:
                        after = BUSY_WAIT_S
                    self.sleep(min(2 * BUSY_WAIT_S, max(1.0, after)))
                    continue
                raise WikiError(f"{base.split('/')[2]} said {e.code}") from None
            except (OSError, ValueError) as e:
                raise WikiError(f"{base.split('/')[2]} didn't answer: {type(e).__name__}") from None
        if isinstance(j, dict) and j.get("error"):
            raise WikiError(f"{base.split('/')[2]}: {(j['error'].get('info') or j['error'].get('code') or 'error')}"[:200])
        return j

    def items(self, prop, values):
        """{value: (Wikidata item, English Wikipedia article's name or None)} for the items whose `prop` (P4947 a TMDB
        film id, P345 an IMDb id) is one of `values`, in one query. A value two items carry is left out: no guessing."""
        values = sorted({str(v) for v in values if re.fullmatch(r"[A-Za-z0-9]+", str(v or ""))})
        if not values:
            return {}
        q = ("SELECT ?v ?item ?article WHERE { VALUES ?v { %s } ?item wdt:%s ?v . OPTIONAL { ?article schema:about ?item ; "
             "schema:isPartOf <https://en.wikipedia.org/> . } }") % (" ".join(json.dumps(v) for v in values), prop)
        seen = {}
        for b in (self._get(SPARQL, post=True, query=q, format="json").get("results") or {}).get("bindings") or []:
            v, item = b["v"]["value"], b["item"]["value"].rsplit("/", 1)[-1]
            art = b.get("article", {}).get("value")
            title = urllib.parse.unquote(art.rsplit("/wiki/", 1)[-1]).replace("_", " ") if art else None
            seen.setdefault(v, {})[item] = seen.get(v, {}).get(item) or title
        return {v: next(iter(its.items())) for v, its in seen.items() if len(its) == 1}

    def article(self, qid):
        """The English Wikipedia article's name for a Wikidata item, or None."""
        e = (self._get(WIKIDATA, action="wbgetentities", ids=qid, props="sitelinks", sitefilter="enwiki").get("entities") or {}).get(qid) or {}
        return ((e.get("sitelinks") or {}).get("enwiki") or {}).get("title")

    def text(self, title):
        """(the article's plain text, its name after redirects, its revision id)."""
        q = self._get(WIKIPEDIA, action="query", prop="extracts|revisions", rvprop="ids", explaintext=1, exsectionformat="wiki",
                      redirects=1, titles=title).get("query") or {}
        pages = q.get("pages") or []
        if not pages or pages[0].get("missing"):
            raise WikiError(f"Wikipedia has no article named {title!r}")
        p = pages[0]
        return p.get("extract") or "", p.get("title") or title, ((p.get("revisions") or [{}])[0]).get("revid")


class Plots:
    def __init__(self, cfg, cat, wiki=None):
        self.cfg, self.cat = cfg, cat
        self.path = os.path.join(cfg.get("data_dir") or "", "shapes", "plots.json")
        self.wiki = wiki or Wiki()
        self.lock = threading.Lock()
        self.state = {"busy": None, "error": None, "last": None}
        self.index = self._load()
        self.no_tmdb = False                # TMDB didn't answer this round: not asked again until the next

    def _load(self):
        try:
            with open(self.path) as f:
                j = json.load(f)
            if isinstance(j.get("films"), dict):
                return j
        except (OSError, ValueError):
            pass
        return {"films": {}}

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.index, f, indent=1)
        os.replace(tmp, self.path)

    def get(self, key):
        """{"plot", "page", "revid", "url", "at"} for a film whose plot was found, else None."""
        e = self.index["films"].get(key) or {}
        if not e.get("plot"):
            return None
        return {"plot": e["plot"], "page": e["page"], "revid": e.get("revid"), "at": e.get("at"),
                "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(e["page"].replace(" ", "_"))}

    @staticmethod
    def tmdb_id(key):
        k = str(key or "")
        return int(k.rsplit("-", 1)[1]) if k.startswith("tmdb-movie-") and k.rsplit("-", 1)[1].isdigit() else None

    def _busy(self):
        return bool(self.cat.player.now.get("playing"))

    def _failed(self, key, why, **more):
        self.index["films"][key] = dict(more, tried=int(time.time()), error=str(why)[:200], v=PLOTS_V)
        self._save()
        return "failed"

    def due(self, key):
        have = self.index["films"].get(key) or {}
        return not (have.get("plot") or (have.get("tried") and time.time() - have["tried"] < RETRY_S))

    def one(self, t, found=None):
        """Find one film's plot if it's due. "kept", "skipped", "failed", or "offline" (Wikipedia didn't answer: the
        round stops, as the next film would wait as long; when TMDB doesn't, only the films that need it wait). `found` is the round's Wikidata answer (`Wiki.items`)."""
        key = self.cat.score_key(t)
        if not self.due(key):
            return "skipped"
        tid = self.tmdb_id(key)
        if tid is None:
            return self._failed(key, "no TMDB id")
        try:
            if found is None:
                found = self.wiki.items("P4947", [tid])
            qid, title = found.get(str(tid)) or (None, None)
            if not qid and self.cat.tmdb.ok():                  # Wikidata hasn't the TMDB id: TMDB may know the item
                if self.no_tmdb:
                    return "skipped"
                try:
                    ids = self.cat.tmdb.get(f"/movie/{tid}/external_ids") or {}
                except (tmdb_mod.Offline, PermissionError) as e:
                    self.state["error"], self.no_tmdb = str(e), True
                    return "skipped"
                qid = ids.get("wikidata_id")
                if not qid and ids.get("imdb_id"):
                    qid, title = self.wiki.items("P345", [ids["imdb_id"]]).get(ids["imdb_id"]) or (None, None)
            if not qid:
                return self._failed(key, "no Wikidata item")
            title = title or self.wiki.article(qid)
            if not title:
                return self._failed(key, "no English Wikipedia article", wikidata=qid)
            text, page, revid = self.wiki.text(title)
        except WikiError as e:
            self.state["error"] = str(e)
            return "offline"
        plot = plot_of(text)
        if len(plot) < MIN_CHARS:
            return self._failed(key, "its article has no plot section" if not plot else f"its plot section is a stub ({len(plot)} characters)",
                                wikidata=qid, page=page)
        self.index["films"][key] = {"plot": plot, "page": page, "revid": revid, "wikidata": qid, "at": int(time.time()), "v": PLOTS_V}
        self._save()
        return "kept"

    def run(self):
        """One pass over the films with thumbnails. Number of plots kept."""
        n = 0
        with self.lock:
            self.no_tmdb = False
            films = sorted(self.cat.shapes.films(), key=lambda tr: tr[0].get("title") or "")
            tids = [self.tmdb_id(self.cat.score_key(t)) for t, _ in films if self.due(self.cat.score_key(t))]
            if self._busy() or not tids:
                return 0
            try:
                found = self.wiki.items("P4947", [x for x in tids if x is not None])
            except WikiError as e:
                self.state["error"] = str(e)
                return 0
            for t, _ in films:
                if self._busy():
                    break
                self.state["busy"] = f"finding {t.get('title') or 'a film'}'s plot"
                try:
                    got = self.one(t, found)
                    n += got == "kept"
                    if got == "offline":
                        break
                finally:
                    self.state["busy"] = None
        self.state["last"] = int(time.time())
        return n

    def status(self):
        films = self.index["films"].values()
        why = {}
        for e in films:
            if not e.get("plot") and e.get("error"):
                w = re.sub(r" \(\d+ characters\)", "", e["error"])
                why[w] = why.get(w, 0) + 1
        have = [e for e in films if e.get("plot")]
        return {"have": len(have), "words": sum(len(e["plot"].split()) for e in have), "without": why, **self.state}
