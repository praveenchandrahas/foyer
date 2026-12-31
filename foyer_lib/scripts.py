"""Story shapes, part 3, step 3: each film's screenplay, for the story's readers, where one is on the web.

Three sites are asked, in this order: Script Slug (a PDF named by the film's title and year), IMSDb (its list of all
scripts, by title) and Daily Script (its two lists of film scripts, by title, with the year). A screenplay found by
its name is kept only when its dialogue clearly overlaps the film's subtitles (OVERLAP_AT or more of the subtitles'
runs of four words are in it): a script of another film with the same name, or a draft too far from the film, is left
out. So only films with a kept subtitle file are asked about, one request at a time, a few seconds apart, never while
a film plays. Script Slug's PDFs need pdftotext (poppler-utils); without it that site is skipped.

  shapes/scripts/<film>.txt      the screenplay's text, as the site gave it;
  shapes/scripts/index.json      where each came from, how much of the subtitles it holds, and the films without one;
  shapes/scripts/sites/          the sites' lists of scripts, fetched again after a month.

Screenplays belong to their writers and studios: they are kept on this computer for the author's own reading only,
never in the backup_to copy, the repo or the tests. What leaves this computer: a film's title and year in a request to
those sites, with a User-Agent naming Foyer.

`scenes` places a kept screenplay's scenes on the film's time by their dialogue (each run of four words found in one
or two scenes only is a vote from the subtitle it starts in), so the readers' packets carry, slice by slice, the scene
headings and action the subtitles don't have."""
import html
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .scenesearch import safe

UA = "Foyer/1 (local film catalogue; screenplays for its own reading)"
SCRIPTSLUG = "https://assets.scriptslug.com/live/pdf/scripts/{slug}.pdf"
IMSDB = "https://imsdb.com"
DAILYSCRIPT = "https://www.dailyscript.com"
SITES = {"imsdb": [IMSDB + "/all-scripts.html"], "dailyscript": [DAILYSCRIPT + "/movie.html", DAILYSCRIPT + "/movie_n-z.html"]}
NAMES = {"scriptslug": "Script Slug", "imsdb": "IMSDb", "dailyscript": "Daily Script"}
GAP_S = 3.0                         # between requests to the sites
RETRY_S = 30 * 24 * 3600            # a film without a screenplay is asked about again a month later (or with new subtitles)
SITES_S = 30 * 24 * 3600            # the sites' lists are fetched again after this
MAX_BYTES = 8 * 1024 * 1024
N = 4                               # words in a run, for matching dialogue
OVERLAP_AT = 0.05                   # set on the real library (31 Dec 2026): another film's script holds at most 0.008 of a
                                    # film's runs, early drafts 0.017 to 0.043, the screenplays that read as the film 0.08 to 0.56
MIN_SCENES = 40                     # fewer scene headings than this: a scan read badly, or not a screenplay
MIN_GRAMS = 200                     # subtitles with fewer runs than this can't vouch for a screenplay
PER_FILM = 4                        # screenplays tried for one film at most; the one that holds the most of its subtitles is kept
SCENE_CHARS = 1200                  # a scene's action in a packet, at most
SCRIPTS_V = 1


class SiteError(Exception):
    pass


# ------------------------------------------------------------ text
def words(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", (text or "").lower().replace("’", "'"))


def grams(ws, n=N):
    return {" ".join(ws[i:i + n]) for i in range(len(ws) - n + 1)}


def overlap(sub_words, script_text):
    """The share of the subtitles' runs of N words that are in the screenplay, or None when the subtitles are too few."""
    s = grams(sub_words)
    if len(s) < MIN_GRAMS:
        return None
    return round(len(s & grams(words(script_text))) / len(s), 3)


def slug(title, year):
    t = (title or "").lower().replace("'", "").replace("’", "").replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") + (f"-{year}" if year else "")


def key_of(title):
    """A title as the sites' lists are matched: lower case, letters and digits, a leading or trailing article dropped."""
    t = html.unescape(title or "").lower().replace("&", "and").strip()
    t = re.sub(r"^(the|a|an)\s+", "", t)
    t = re.sub(r",\s*(the|a|an)$", "", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def html_text(page):
    """A web page's screenplay as plain text: the longest <pre> when there is one (IMSDb, most of Daily Script), else
    the page with its tags taken out."""
    pres = re.findall(r"<pre[^>]*>(.*?)</pre>", page, re.S | re.I)
    body = max(pres, key=len) if pres and len(max(pres, key=len)) > 2000 else page
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", body, flags=re.S | re.I)
    body = re.sub(r"<br\s*/?>|</p>|</div>", "\n", body, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", body)).replace("\r", "")


def decode(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# ------------------------------------------------------------ scenes
SLUGLINE = re.compile(r"^\s*(?:[0-9]+[A-Z]?\s+)?(?:INT|EXT|I/E|INT\./EXT|EXT\./INT|INT/EXT|EXT/INT|INTERIOR|EXTERIOR)[.\s/\-]")
JUNK = re.compile(r"^\s*(?:\d+\.?|\(?CONTINUED\)?:?|\(MORE\)|CONTINUED:\s*\(\d+\)|.*\bCONT'D\)?\s*\d*|[A-Z][A-Za-z .]+ - [A-Za-z ]+ Draft.*)\s*$")


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def split_scenes(text):
    """[{"heading", "at" (characters into the text), "action", "dialogue"}] by the screenplay's sluglines (INT./EXT.).
    Action is what sits at the scene's least indent; what's indented further is dialogue (names, parentheticals and
    lines). A screenplay without indents (flattened to plain text) gives its lines as action."""
    lines = text.replace("\t", "    ").split("\n")
    heads = [i for i, ln in enumerate(lines) if SLUGLINE.match(ln) and ln.strip().upper() == ln.strip()]
    pos, at = [], 0
    for ln in lines:
        pos.append(at)
        at += len(ln) + 1
    out = []
    for j, i in enumerate(heads):
        body = [ln for ln in lines[i + 1:heads[j + 1] if j + 1 < len(heads) else len(lines)] if ln.strip() and not JUNK.match(ln)]
        col = re.search(r"INT|EXT|I/E", lines[i]).start()               # the heading's margin, after any scene number
        base = min([col] + [_indent(ln) for ln in body])
        action, dialogue = [], []
        for ln in body:
            s = ln.strip()
            if _indent(ln) <= base + 4:
                action.append(s)
            elif not (s.upper() == s and len(s) < 40) and not (s.startswith("(") and s.endswith(")")):
                dialogue.append(s)
        heading = re.sub(r"\s+", " ", re.sub(r"^\s*[0-9]+[A-Z]?\s+|\s+[0-9]+[A-Z]?\s*$", "", lines[i])).strip()
        out.append({"heading": heading, "at": pos[i], "action": " ".join(action), "dialogue": " ".join(dialogue)})
    return out


def place(scenes, cues, secs):
    """Each scene's time in the film (seconds), by its dialogue: a run of N words found in one or two scenes votes, from
    the subtitle it starts in, for those scenes; a scene's time is its votes' median. Scenes out of order with the rest
    (the longest run of scenes whose times rise is kept) and scenes without votes are placed between their neighbours
    by how far into the screenplay they are. [seconds or None (after the credits)], one per scene."""
    where = {}
    for k, sc in enumerate(scenes):
        for g in grams(words(sc["dialogue"] or sc["action"])):          # a flattened screenplay has only "action"
            where.setdefault(g, set()).add(k)
    stream, at = [], []
    for c in cues:
        ws = words(c.get("speech") or "")
        stream += ws
        at += [float(c.get("at") or 0)] * len(ws)
    votes = {}
    for i in range(len(stream) - N + 1):
        hit = where.get(" ".join(stream[i:i + N]))
        if hit and len(hit) <= 2:
            for k in hit:
                votes.setdefault(k, []).append(at[i])
    timed = {}
    for k, v in votes.items():
        if len(v) >= 2 and at:
            v = sorted(v)
            timed[k] = v[len(v) // 2]
    ks = sorted(timed)
    best, prev = [], {}                                        # the longest run of scenes whose times rise (LIS)
    tails = []
    for k in ks:
        lo, hi = 0, len(tails)
        while lo < hi:
            mid = (lo + hi) // 2
            if timed[tails[mid]] < timed[k]:
                lo = mid + 1
            else:
                hi = mid
        prev[k] = tails[lo - 1] if lo else None
        if lo == len(tails):
            tails.append(k)
        else:
            tails[lo] = k
    k = tails[-1] if tails else None
    while k is not None:
        best.append(k)
        k = prev[k]
    anchors = [(-1, 0.0, 0.0)] + [(k, scenes[k]["at"], timed[k]) for k in sorted(best)]
    end = (scenes[-1]["at"] + len(scenes[-1]["action"]) + len(scenes[-1]["dialogue"]) + 1) if scenes else 1
    anchors.append((len(scenes), end, float(secs)))
    out = []
    for k, sc in enumerate(scenes):
        if k in best:
            t = timed[k]
        else:
            a = max((x for x in anchors if x[0] < k), key=lambda x: x[0])
            b = min((x for x in anchors if x[0] > k), key=lambda x: x[0])
            span = (b[1] - a[1]) or 1
            t = a[2] + (sc["at"] - a[1]) / span * (b[2] - a[2])
        out.append(round(t, 1) if 0 <= t < secs else None)
    return out


def scene_lines(scenes, times, secs, points):
    """[[str, ...], ...] for `points` equal slices of `secs`: each placed scene's heading and action, in its slice."""
    out = [[] for _ in range(points)]
    for sc, t in zip(scenes, times):
        if t is None:
            continue
        act = sc["action"] if len(sc["action"]) <= SCENE_CHARS else sc["action"][:SCENE_CHARS].rsplit(" ", 1)[0] + " …"
        out[min(points - 1, int(t / secs * points))].append(sc["heading"] + (": " + act if act else ""))
    return out


# ------------------------------------------------------------ the sites
class Web:
    """The sites, one request at a time, a few seconds apart."""
    def __init__(self, urlopen=urllib.request.urlopen, gap=GAP_S, sleep=time.sleep):
        self.urlopen, self.gap, self.sleep, self.last = urlopen, gap, sleep, 0.0

    def get(self, url):
        """(bytes, content type), or None when the site hasn't it (404). SiteError when it didn't answer."""
        parts = urllib.parse.urlsplit(url)
        url = urllib.parse.urlunsplit(parts._replace(path=urllib.parse.quote(urllib.parse.unquote(parts.path), safe="/,+()'")))
        wait = self.gap - (time.monotonic() - self.last)
        if wait > 0:
            self.sleep(wait)
        self.last = time.monotonic()
        try:
            with self.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
                data = r.read(MAX_BYTES + 1)
                ctype = (r.headers.get("Content-Type") if getattr(r, "headers", None) else "") or ""
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):          # Script Slug says 403 for a script it hasn't
                return None
            raise SiteError(f"{parts.netloc} said {e.code}") from None
        except (OSError, ValueError) as e:
            raise SiteError(f"{parts.netloc} didn't answer: {type(e).__name__}") from None
        if len(data) > MAX_BYTES:
            return None
        return data, ctype.split(";")[0].strip().lower()


class Scripts:
    def __init__(self, cfg, cat, web=None):
        self.cfg, self.cat = cfg, cat
        self.dir = os.path.join(cfg.get("data_dir") or "", "shapes", "scripts")
        self.path = os.path.join(self.dir, "index.json")
        self.web = web or Web()
        p = cfg.get("pdftotext") or ""                               # empty: found on the PATH; off: Script Slug isn't asked
        self.pdftotext = None if p == "off" else (p or shutil.which("pdftotext"))
        self.lock = threading.Lock()
        self.state = {"busy": None, "error": None, "last": None}
        self.index = self._load()
        self._lists = {}
        self._scenes = {}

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
        os.makedirs(self.dir, exist_ok=True)
        with open(self.path + ".tmp", "w") as f:
            json.dump(self.index, f, indent=1)
        os.replace(self.path + ".tmp", self.path)

    # ------------------------------------------------------------ reading
    def file(self, key):
        e = self.index["films"].get(key) or {}
        p = os.path.join(self.dir, e["file"]) if e.get("file") else None
        return p if p and os.path.exists(p) else None

    def get(self, key):
        """{"source", "site", "url", "overlap", "at"} for a film whose screenplay was kept, else None."""
        e = self.index["films"].get(key) or {}
        if not self.file(key):
            return None
        return {"source": e["source"], "site": NAMES.get(e["source"], e["source"]), "url": e["url"], "overlap": e["overlap"], "at": e["at"]}

    def text(self, key):
        p = self.file(key)
        if not p:
            return None
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read()

    def scenes(self, key, cues, secs, points):
        """A kept screenplay's scenes placed on the film, as `scene_lines` gives them, or None."""
        p = self.file(key)
        if not (p and cues and secs):
            return None
        sig = (p, os.path.getmtime(p), len(cues), secs, points)
        hit = self._scenes.get(key)
        if not hit or hit[0] != sig:
            sc = split_scenes(self.text(key))
            hit = (sig, scene_lines(sc, place(sc, cues, secs), secs, points) if sc else None)
            self._scenes = {**{k: v for k, v in list(self._scenes.items())[-3:]}, key: hit}
        return hit[1]

    # ------------------------------------------------------------ finding
    def _busy(self):
        return bool(self.cat.player.now.get("playing"))

    def _list(self, site):
        """{title key: [(url, year or None), ...]} from a site's lists, fetched again after SITES_S."""
        if site in self._lists:
            return self._lists[site]
        os.makedirs(os.path.join(self.dir, "sites"), exist_ok=True)
        pages = []
        for n, url in enumerate(SITES[site]):
            p = os.path.join(self.dir, "sites", f"{site}-{n}.html")
            if not (os.path.exists(p) and time.time() - os.path.getmtime(p) < SITES_S):
                got = self.web.get(url)
                if not got:
                    raise SiteError(f"{NAMES[site]}'s list of scripts is gone")
                with open(p + ".tmp", "wb") as f:
                    f.write(got[0])
                os.replace(p + ".tmp", p)
            with open(p, "rb") as f:
                pages.append(decode(f.read()))
        out = {}
        for page in pages:
            if site == "imsdb":
                for href, title in re.findall(r'<a href="(/Movie Scripts/[^"]+)" title="[^"]*">([^<]+)</a>', page):
                    out.setdefault(key_of(title), []).append((IMSDB + href, None))
            else:
                for href, title, rest in re.findall(r'<a href="(scripts/[^"]+)">([^<]+)</a>([^<\n]*)', page):
                    y = re.findall(r"((?:19|20)\d\d)\s*$", html.unescape(rest).strip())
                    out.setdefault(key_of(title), []).append((DAILYSCRIPT + "/" + href, int(y[0]) if y else None))
        self._lists[site] = out
        return out

    def candidates(self, title, year):
        """[(source, url)] to try for a film, in order. IMSDb's entries are its film pages, which name the script."""
        out = []
        if self.pdftotext:
            out.append(("scriptslug", SCRIPTSLUG.format(slug=slug(title, year))))
        k = key_of(title)
        for site in ("imsdb", "dailyscript"):
            for url, y in self._list(site).get(k, []):
                if site == "dailyscript" and (not y or (year and abs(int(year) - y) > 1)) or re.search(r"\.(doc|docx|rtf)$", url, re.I):
                    continue
                if (site, url) not in out:
                    out.append((site, url))
        return out

    def _text_of(self, source, url, got):
        """The screenplay's text from what a site gave, or None when it holds none."""
        data, ctype = got
        if source == "imsdb" and "/Movie Scripts/" in url:              # IMSDb's film page links its script page
            m = re.search(r'href="(/scripts/[^"]+\.html)"', decode(data))
            if not m:
                return None
            got = self.web.get(IMSDB + m.group(1))
            if not got:
                return None
            data, ctype = got
        if data[:5] == b"%PDF-" or url.lower().endswith(".pdf"):
            if not self.pdftotext or data[:5] != b"%PDF-":
                return None
            try:
                r = subprocess.run([self.pdftotext, "-layout", "-enc", "UTF-8", "-", "-"], input=data, capture_output=True, timeout=120)
            except (OSError, subprocess.TimeoutExpired):
                return None
            return decode(r.stdout) if r.returncode == 0 else None
        text = decode(data)
        return html_text(text) if "html" in ctype or re.search(r"<(html|pre|body)\b", text[:5000], re.I) else text.replace("\r", "")

    def due(self, key):
        e = self.index["films"].get(key) or {}
        sub = (self.cat.subs.index["films"].get(key) or {}).get("at")
        if not self.cat.subs.file(key):
            return False
        if e.get("file"):
            return False
        return not e.get("tried") or e.get("subs_at") != sub or time.time() - e["tried"] >= RETRY_S

    def one(self, t):
        """Find one film's screenplay if it's due: "kept", "skipped", "failed" or "offline" (a site didn't answer)."""
        key = self.cat.score_key(t)
        if not self.due(key):
            return "skipped"
        m = t.get("meta") or {}
        title, year = m.get("title") or t.get("title"), m.get("year") or t.get("year")
        sub_at = (self.cat.subs.index["films"].get(key) or {}).get("at")
        sub_words = []
        for c in self.cat.subs.cues(key) or []:
            sub_words += words(c.get("speech") or "")
        tried, best = [], None
        try:
            for source, url in self.candidates(title, year)[:PER_FILM]:
                if self._busy():
                    return "skipped"
                got = self.web.get(url)
                text = self._text_of(source, url, got) if got else None
                if not text or len(text) < 5000:
                    continue
                ov, n = overlap(sub_words, text), len(split_scenes(text))
                tried.append({"source": source, "url": url, "overlap": ov, "scenes": n})
                if ov is not None and ov >= OVERLAP_AT and n >= MIN_SCENES and (not best or ov > best[0]):
                    best = (ov, source, url, text)
        except SiteError as e:
            self.state["error"] = str(e)
            return "offline"
        if best:
            ov, source, url, text = best
            os.makedirs(self.dir, exist_ok=True)
            name = safe(key) + ".txt"
            with open(os.path.join(self.dir, name + ".tmp"), "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(os.path.join(self.dir, name + ".tmp"), os.path.join(self.dir, name))
            self.index["films"][key] = {"file": name, "source": source, "url": url, "overlap": ov, "at": int(time.time()),
                                        "subs_at": sub_at, "tried_urls": tried, "v": SCRIPTS_V}
            self._save()
            return "kept"
        ok = [x for x in tried if x["overlap"] is not None and x["overlap"] >= OVERLAP_AT]
        why = ("no site has it" if not tried else "its screenplay's scenes couldn't be told apart (a poor scan)" if ok
               else f"none matched its subtitles (best {max(x['overlap'] or 0 for x in tried):.2f})")
        self.index["films"][key] = {"tried": int(time.time()), "subs_at": sub_at, "error": why, "tried_urls": tried, "v": SCRIPTS_V}
        self._save()
        return "failed"

    def run(self):
        """One pass over the films with subtitles. Number of screenplays kept."""
        n = 0
        with self.lock:
            films = sorted(self.cat.shapes.films(), key=lambda tr: tr[0].get("title") or "")
            if self._busy() or not any(self.due(self.cat.score_key(t)) for t, _ in films):
                return 0
            for t, _ in films:
                if self._busy():
                    break
                self.state["busy"] = f"looking for {t.get('title') or 'a film'}'s screenplay"
                try:
                    got = self.one(t)
                    n += got == "kept"
                    if got == "offline":
                        break
                finally:
                    self.state["busy"] = None
            self._lists = {}
        self.state["last"] = int(time.time())
        return n

    def status(self):
        by, why = {}, {}
        for e in self.index["films"].values():
            if e.get("file"):
                by[NAMES.get(e["source"], e["source"])] = by.get(NAMES.get(e["source"], e["source"]), 0) + 1
            elif e.get("error"):
                w = re.sub(r" \(best [0-9.]+\)", "", e["error"])
                why[w] = why.get(w, 0) + 1
        return {"have": sum(by.values()), "by": by, "without": why, "pdftotext": bool(self.pdftotext), **self.state}
