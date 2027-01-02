"""A third way to read a library file: Real-Debrid's own direct link for it, asked of the account's API, as decypharr does.

The library is decypharr's mount of a Real-Debrid account. Under it, `__all__/<torrent name>/<file>` is one selected file of
one torrent. The API lists the torrents and their files, and `/unrestrict/link` turns a file's link into a direct, signed
address on a download host. That address is read with ranges, like the WebDAV side's (this class is a webdav.WebDav with
another way to find the address), and relayed by Foyer, so it never reaches a command line or a log.

Why: on 2 Jan 2027, Real-Debrid's WebDAV (dav.real-debrid.com) answered 503 for most copies of nine films, and the
mount failed halfway through them; the API's links read most of the same files whole. A link that starts dropping
connections is asked for again, as decypharr does: the download hosts reset connections in bursts.

What it can't read: a torrent Real-Debrid keeps as one archive (one link for many files; decypharr reads inside it,
this doesn't), and a file Real-Debrid refuses (HTTP 451, infringing_file). Those stay with the WebDAV side and the mount.

The client is a standard-library subset of seekthumbs' realdebrid.py (its pacing, retries and error kinds, and the pairing
of files with links). The token comes from `rd_token_from`; it is sent only to the API and never written anywhere."""
import json
import os
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from . import webdav

API = "https://api.real-debrid.com/rest/1.0"
LIST_TTL = 900                                   # the account's torrent list is asked again after 15 minutes
LINK_TTL = 3600                                  # a direct link is used for an hour, then asked for again


class RdError(Exception):
    """A Real-Debrid request failed. The message never holds the token or a link."""


class RdAuthError(RdError):
    """401/403: the token is wrong or the account can't be used."""


class RdRefused(RdError):
    """Any other 4xx: the request was understood and refused (451 infringing_file, 404, 503 from a file host...)."""


def _message(raw):
    try:
        d = json.loads(raw.decode("utf-8", "replace") or "{}")
        return str(d.get("error") or d.get("error_code") or "")[:80]
    except (ValueError, AttributeError):
        return ""


class Client:
    """Paced calls to the API (its limit is 250 a minute). Throttling and server errors are waited out, a few times."""

    def __init__(self, token, base=API, timeout=30, interval=0.26, retries=3, sleep=time.sleep):
        self.token, self.base, self.timeout = token, base.rstrip("/"), timeout
        self.interval, self.retries, self.sleep = interval, retries, sleep
        self.last, self.lock = 0.0, threading.Lock()

    def _pace(self):
        with self.lock:
            wait = self.interval - (time.monotonic() - self.last)
            if wait > 0:
                self.sleep(wait)
            self.last = time.monotonic()

    def call(self, method, path, params=None, data=None):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        head = {"Authorization": "Bearer " + self.token, "Accept": "application/json", "User-Agent": "Foyer/0.1"}
        why = "no answer"
        for attempt in range(self.retries + 1):
            if attempt:
                self.sleep(min(30.0, 1.5 * 2 ** (attempt - 1)))
            self._pace()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=head, method=method), timeout=self.timeout) as r:
                    raw = r.read()
                return json.loads(raw.decode("utf-8")) if raw else None
            except urllib.error.HTTPError as e:
                raw, code = e.read(), e.code
                e.close()
                why = f"HTTP {code}" + (f": {_message(raw)}" if _message(raw) else "")
                if code in (401, 403):
                    raise RdAuthError(why) from None
                if code != 429 and code < 500:
                    raise RdRefused(why) from None
            except ValueError:
                raise RdError(f"{method} {path.split('/')[1]}: the answer isn't JSON") from None
            except OSError as e:                                 # URLError and timeouts are OSErrors
                why = type(e).__name__
        raise RdError(f"Real-Debrid didn't answer ({why})")

    def torrents(self):
        out, page = [], 1
        while True:
            got = self.call("GET", "/torrents", {"page": page, "limit": 1000}) or []
            out.extend(got)
            if len(got) < 1000:
                return out
            page += 1

    def info(self, tid):
        return self.call("GET", "/torrents/info/" + urllib.parse.quote(str(tid), safe="")) or {}

    def unrestrict(self, link):
        return (self.call("POST", "/unrestrict/link", data={"link": link}) or {}).get("download") or ""


def files_of(info):
    """[(file name, size, restricted link)] of one torrent's selected files, paired with its links in order (as decypharr
    pairs them). An archive (one link, several selected files) gives nothing: its link is the archive, not a file."""
    chosen = [f for f in info.get("files") or [] if int(f.get("selected") or 0) == 1]
    links = [u for u in info.get("links") or [] if isinstance(u, str) and u]
    if not chosen or not links or (len(links) == 1 and len(chosen) > 1):
        return []
    return [(str(f.get("path") or "").replace("\\", "/").rsplit("/", 1)[-1], int(f.get("bytes") or 0), u)
            for f, u in zip(chosen, links)]


def _nfc(s):
    return unicodedata.normalize("NFC", str(s or ""))


def _names(t):
    """The folder names decypharr may give a torrent (its folder_naming: the name or the original name, with or without
    the extension)."""
    return {_nfc(n) for x in (t.get("filename"), t.get("original_filename")) if x for n in (x, os.path.splitext(x)[0])}


class Links(webdav.WebDav):
    """webdav.WebDav's reading, with the direct address asked of the API. A "path" is the file's path under the library."""

    retry_waits = (0.3, 1, 2, 4, 8, 15, 30, 30)  # the hosts reset in bursts that can last a minute
    link_waits = (1, 2, 4, 8, 15)                # a reset at the first byte is common: wait before giving up on a film
    renew_after = 2                              # empty tries in a row before a new link is asked for
    renew_gap = 20                               # seconds a new link is kept before another may replace it

    def __init__(self, client, library, timeout=30):
        self.client, self.library, self.timeout = client, library.rstrip("/"), timeout
        self.origin = self.auth = None           # the signed link needs no login, and none is sent
        self.links, self.lock = {}, threading.Lock()
        self.listed, self.torrents, self.infos = 0.0, [], {}
        self.find_lock = threading.Lock()
        self.direct, self.renew = {}, set()      # restricted link -> (direct link, when); paths whose link is to be renewed

    def link(self, path, fresh=False):
        """As WebDav.link, but a fresh link is asked of the API once, however many times the check is retried and however
        many reads stall at once (the API's 250 calls a minute are shared with decypharr)."""
        if fresh:
            with self.lock:
                self.renew.add(path)
        return super().link(path, fresh)

    def _list(self, again=False):
        if again or time.time() - self.listed > LIST_TTL:
            self.torrents = [t for t in self.client.torrents() if str(t.get("status") or "") == "downloaded"]
            self.listed = time.time()
        return self.torrents

    def _info(self, t):
        key = (t.get("id"), t.get("ended") or t.get("added"))
        if key not in self.infos:
            self.infos[key] = self.client.info(t["id"])
        return self.infos[key]

    def find(self, path):
        """The restricted link of a library file: the torrent whose folder name decypharr uses, then any torrent of the same
        size (a single-file torrent sits in a folder of its own name), and the file in it with the same name and size."""
        rel = os.path.relpath(path, self.library).split(os.sep)
        name, folder = _nfc(rel[-1]), _nfc(rel[0]) if len(rel) > 1 else _nfc(os.path.splitext(rel[0])[0])
        try:
            size = os.path.getsize(path)
        except OSError:
            size = None
        with self.find_lock:
            for again in (False, True):
                ts = self._list(again)
                first = [t for t in ts if folder in _names(t)]
                if size:
                    first += [t for t in ts if int(t.get("bytes") or 0) == size and t not in first]
                for t in first:
                    info = self._info(t)
                    for n, b, link in files_of(info):
                        if _nfc(n) == name and (size is None or b == size):
                            return link
                    if folder in _names(t) and len(info.get("links") or []) == 1 and len(files_of(info)) == 0 \
                            and any(_nfc(str(f.get("path") or "")).endswith("/" + name) for f in info.get("files") or []):
                        raise webdav.Unavailable("Real-Debrid keeps it inside an archive", final=True)
        raise webdav.Unavailable("not in the Real-Debrid account", final=True)

    def _address(self, path):
        try:
            restricted = self.find(path)
            with self.lock:
                had = self.direct.get(restricted)
                renew = path in self.renew
                self.renew.discard(path)
            if had and time.time() - had[1] < (self.renew_gap if renew else LINK_TTL):
                return had[0]
            url = self.client.unrestrict(restricted)
        except RdAuthError as e:
            raise webdav.Unavailable(f"Real-Debrid refused the token ({e})", final=True) from None
        except RdRefused as e:
            raise webdav.Unavailable(f"Real-Debrid: {e}", final=True) from None
        except RdError as e:
            raise webdav.Unavailable(str(e)) from None
        if urllib.parse.urlsplit(url).scheme not in ("https", "http"):
            raise webdav.Unavailable("Real-Debrid gave no link", final=True)
        with self.lock:
            self.direct[restricted] = (url, time.time())
        if had:                                  # which download host: the resets come from some more than others
            print(f"foyer: Real-Debrid link for {os.path.basename(path)} renewed: {_host(had[0])} -> {_host(url)}", flush=True)
        return url


def _host(url):
    return (urllib.parse.urlsplit(url).hostname or "?").split(".")[0]


def token_from(path):
    """The API token from a file: decypharr's config.json (its realdebrid debrid's api_key), or a file holding only the
    token. Empty when there is none."""
    if not path:
        return ""
    try:
        with open(os.path.expanduser(path)) as f:
            text = f.read()
    except OSError:
        return ""
    try:
        d = json.loads(text)
        for x in d.get("debrids") or []:
            if str(x.get("provider") or x.get("name") or "").lower() == "realdebrid" and x.get("api_key"):
                return str(x["api_key"]).strip()
        return ""
    except (ValueError, AttributeError):
        pass
    line = text.strip()
    return "" if (not line or any(c in line for c in " \n=[{")) else line


def from_config(cfg):
    if not cfg.get("rd_token_from"):
        return None
    token = token_from(cfg["rd_token_from"])
    if not token:
        print("foyer: Real-Debrid links off: no token in rd_token_from", flush=True)
        return None
    return Links(Client(token), cfg["library"])
