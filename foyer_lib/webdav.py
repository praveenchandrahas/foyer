"""A second way to read a library file: over HTTP from the WebDAV address of the same folder, for when the mount can't.

The player never sees that address. It opens http://127.0.0.1:PORT/dav/<release>/<file name>, and Foyer relays the bytes: the
login stays out of the player's command line and logs, players built without HTTPS work too, and a connection the provider
drops is picked up again where it stopped."""
import base64
import configparser
import http.client
import os
import re
import threading
import time
import urllib.parse

REDIRECTS = (301, 302, 303, 307, 308)
CHUNK = 1 << 18
LINK_WAITS = (0.5, 1, 2, 4)                  # the provider resets connections in bursts of a few seconds
BUSY_WAITS = (1, 2)                          # after a 503: often a brief outage, but a dead file can answer so too
RETRY_WAITS = (0.3, 1, 2, 4, 8, 15)          # between attempts that bring nothing; any progress starts them over


RECONNECT = "--stream-lavf-o=reconnect=1,reconnect_on_network_error=1,reconnect_streamed=1,reconnect_delay_max=30"


class Unavailable(OSError):
    """The WebDAV side doesn't give this file. The message never holds the address (it may carry a login or a signed link).
    `final`: asking again won't change the answer (Real-Debrid refusing a file, say)."""

    def __init__(self, message, final=False):
        super().__init__(message)
        self.final = final


def base_from_ini(path):
    """read_url_base from a seekthumbs config: the same address, set once."""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(os.path.expanduser(path))
    except configparser.Error:
        return ""
    return cp.get("seekthumbs", "read_url_base", fallback="").strip()


class WebDav:
    retry_waits = RETRY_WAITS
    link_waits = LINK_WAITS
    renew_after = 0                              # dropped connections in a row before the link is asked for again (0: never)

    def __init__(self, base, library, timeout=20):
        u = urllib.parse.urlsplit(base)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("webdav_url must be an http(s) address")
        self.origin = (u.scheme, u.hostname, u.port)
        self.root = u.path.rstrip("/") + "/"
        self.auth = None
        if u.username is not None:
            raw = f"{urllib.parse.unquote(u.username)}:{urllib.parse.unquote(u.password or '')}"
            self.auth = "Basic " + base64.b64encode(raw.encode()).decode()
        self.library = library.rstrip("/")
        self.timeout = timeout
        self.links, self.lock = {}, threading.Lock()           # path -> (direct address, size, when)

    def covers(self, path):
        return path.startswith(self.library + "/")

    def _open(self, url, rng):
        """(connection, response) for one request. The login goes only to the WebDAV host, never where it redirects to."""
        u = urllib.parse.urlsplit(url)
        cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        c = cls(u.hostname, u.port, timeout=self.timeout)
        head = {"Range": rng, "User-Agent": "Foyer/0.1"}
        if self.auth and (u.scheme, u.hostname, u.port) == self.origin:
            head["Authorization"] = self.auth
        try:
            c.request("GET", u.path + (f"?{u.query}" if u.query else ""), headers=head)
            return c, c.getresponse()
        except BaseException:
            c.close()
            raise

    def link(self, path, fresh=False):
        """(direct address, size) of a library file, remembered for an hour. Raises Unavailable."""
        with self.lock:
            hit = self.links.get(path)
        if hit and not fresh and time.time() - hit[2] < 3600:
            return hit[:2]
        if not self.covers(path):
            raise Unavailable("not under the library")
        busy = list(BUSY_WAITS)
        for wait in self.link_waits:
            try:
                return self._resolve(path)
            except Unavailable as e:
                if str(e) == "HTTP 503" and busy:
                    wait = busy.pop(0)
                elif e.final or str(e).startswith("HTTP "):   # an answer, not a dropped connection: asking again brings the same
                    raise
                time.sleep(wait)
        return self._resolve(path)

    def _address(self, path):
        scheme, host, port = self.origin
        return f"{scheme}://{host}{f':{port}' if port else ''}{self.root}{urllib.parse.quote(os.path.relpath(path, self.library))}"

    def _resolve(self, path):
        url = self._address(path)
        try:
            for _ in range(6):
                c, r = self._open(url, "bytes=0-0")
                try:
                    if r.status in REDIRECTS and r.getheader("Location"):
                        url = urllib.parse.urljoin(url, r.getheader("Location"))
                        continue
                    m = re.fullmatch(r"bytes 0-0/(\d+)", r.getheader("Content-Range") or "")
                    if r.status != 206 or not m:
                        raise Unavailable(f"HTTP {r.status}")
                    out = (url, int(m.group(1)))
                    with self.lock:
                        self.links[path] = out + (time.time(),)
                    return out
                finally:
                    c.close()
        except (http.client.HTTPException, ValueError) as e:
            raise Unavailable(type(e).__name__) from None
        except Unavailable:
            raise
        except OSError as e:
            raise Unavailable(e.strerror or type(e).__name__) from None
        raise Unavailable("too many redirects")

    def available(self, path):
        try:
            return self.link(path)[1] > 0
        except Unavailable:
            return False

    def read(self, path, start, end):
        """The bytes start..end (inclusive) in pieces. A dropped connection resumes at the next byte; an expired link is renewed."""
        pos, idle = start, 0
        fresh = False
        while pos <= end:
            before = pos
            why = "ended early"
            try:
                url, _ = self.link(path, fresh)
                fresh = False
                c, r = self._open(url, f"bytes={pos}-{end}")
                try:
                    got = re.match(r"bytes (\d+)-", r.getheader("Content-Range") or "")
                    if r.status == 206 and got and int(got.group(1)) == pos:
                        while pos <= end:
                            b = r.read1(min(CHUNK, end - pos + 1))
                            if not b:
                                break
                            pos += len(b)
                            yield b
                    else:
                        why, fresh = f"HTTP {r.status}", True
                finally:
                    c.close()
            except Unavailable as e:
                if e.final:
                    raise
                why, fresh = str(e), True
            except (http.client.HTTPException, OSError) as e:
                why = type(e).__name__
            if pos > end:
                return
            idle = 0 if pos > before else idle + 1
            if self.renew_after and idle == self.renew_after:
                fresh = True                     # this link keeps bringing nothing: ask for another, once a stall
            if idle > len(self.retry_waits):
                raise Unavailable(why)
            time.sleep(self.retry_waits[max(0, idle - 1)])


def from_config(cfg):
    base = cfg.get("webdav_url") or (base_from_ini(cfg["webdav_from"]) if cfg.get("webdav_from") else "")
    if not base:
        return None
    try:
        return WebDav(base, cfg["library"])
    except ValueError as e:
        print("foyer: WebDAV backup off:", e)
        return None
