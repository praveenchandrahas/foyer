"""The web server: the page, the JSON API, images. Standard library only.

Bound to 127.0.0.1 by default. Requests must name this host (no DNS-rebinding), and anything that changes state must be a
POST with the X-Foyer header, which a page on another site cannot send without the browser asking first (and we never
answer that question), so other websites cannot press play or edit your lists. No other site may show Foyer inside a
frame either (a click on a hidden Foyer is still a click), and the page runs no script but its own files.

Some things are for this computer only, however `bind` is set (see local()): the bytes of a film relayed for the player,
which come through your WebDAV or debrid login, and whatever reaches beyond the catalogue into the rest of the theatre."""
import gzip
import json
import mimetypes
import os
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import autoscene, cuefind, faces, insights, lab, playback, room, scenesearch, sources, store, tmdb, tour, webdav

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
LOOPBACK = ("127.0.0.1", "localhost", "::1")
# Only Foyer's own files run or load; pictures come from Foyer (TMDB's are fetched by the server). Styles set in the page's
# own markup stay allowed: they place and colour things, they don't run.
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
          "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def make_handler(cat):
    cfg = cat.cfg
    allowed_hosts = local_hosts = {f"127.0.0.1:{cfg['port']}", f"localhost:{cfg['port']}", f"[::1]:{cfg['port']}"}
    if cfg["bind"] not in LOOPBACK:
        allowed_hosts = None                   # opened to the network on purpose: any Host header is fine from there

    class H(BaseHTTPRequestHandler):
        server_version = "Foyer"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        # ------------------------------------------------------------ helpers
        def _host_ok(self):
            if self.local():                       # the listener on this computer keeps to its own names, whatever `bind` is
                return (self.headers.get("Host") or "") in local_hosts
            return allowed_hosts is None or (self.headers.get("Host") or "") in allowed_hosts

        def local(self):
            """True when the request comes from this computer."""
            a = self.client_address[0]
            return a in ("127.0.0.1", "::1") or a.startswith("::ffff:127.")

        def send_bytes(self, code, body, ctype="application/json", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if code != 304:                        # a 304 has no body, and its length would describe the 200
                self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", POLICY)
            self.send_header("Referrer-Policy", "no-referrer")
            if self.close_connection:
                self.send_header("Connection", "close")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.send_bytes(code, json.dumps(obj, separators=(",", ":")).encode(), extra={"Cache-Control": "no-store"})

        def send_file(self, path, ctype=None, cache="public, max-age=31536000, immutable"):
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except OSError:
                return self.send_json({"error": "not found"}, 404)
            self.send_bytes(200, body, ctype or mimetypes.guess_type(path)[0] or "application/octet-stream",
                            {"Cache-Control": cache})

        def relay(self, src, path, name):
            """A file from `src` (the WebDAV side, or an addon's link), for the player (see webdav.py). The player runs on this
            computer; nobody else on the network is handed a film through your login."""
            if not self.local():
                return self.send_json({"error": "only for the player on this computer"}, 403)
            if not path or not src:
                return self.send_json({"error": "not found"}, 404)
            try:
                size = src.link(path)[1]
            except webdav.Unavailable as e:
                return self.send_json({"error": f"no stream: {e}"}, 502)
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            start, end = 0, size - 1
            if m and m.group(1):
                start, end = int(m.group(1)), min(int(m.group(2) or end), end)
            elif m and m.group(2):
                start = max(0, size - int(m.group(2)))
            if start > end:
                return self.send_bytes(416, b"", extra={"Content-Range": f"bytes */{size}"})
            self.send_response(206 if m else 200)
            self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            if m:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            data = src.read(path, start, end)
            try:
                for b in data:
                    self.wfile.write(b)
            except webdav.Unavailable as e:          # the headers are out: end the connection, and the player asks again
                print(f"foyer: the stream of {name} stopped: {e}", flush=True)
                self.close_connection = True
            except OSError:                          # the player closed it (a seek, or the end)
                self.close_connection = True
            finally:
                data.close()

        def levels(self):
            """The speakers' levels, as theater-ctld streams them, for as long as the page listens."""
            try:
                stream = cat.rig.levels() if cat.rig.on() else None
                first = next(stream) if stream else None
            except (OSError, StopIteration) as e:
                return self.send_json({"error": f"no levels: {e or 'the sound page is off'}"}, 502)
            if first is None:
                return self.send_json({"error": "the sound page is off"}, 404)
            self.close_connection = True
            self.send_response(200)
            for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("Connection", "close"),
                         ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Content-Security-Policy", POLICY)):
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(first)
                self.wfile.flush()
                for b in stream:
                    self.wfile.write(b)
                    self.wfile.flush()
            except OSError:                          # the page went elsewhere, or the daemon stopped
                pass
            finally:
                stream.close()

        def body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= 1_000_000:
                self.close_connection = True       # what follows on this connection can't be told from a request any more
                raise ValueError("too big" if n > 0 else "bad Content-Length")
            raw = self.rfile.read(n) if n else b"{}"
            return json.loads(raw or b"{}")

        # ------------------------------------------------------------ GET
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self._host_ok():
                return self.send_json({"error": "wrong host"}, 403)
            u = urllib.parse.urlsplit(self.path)
            p, q = u.path, dict(urllib.parse.parse_qsl(u.query))
            try:
                if p in ("/", "/index.html"):
                    return self.send_file(os.path.join(WEB, "index.html"), "text/html; charset=utf-8", "no-cache")
                if re.fullmatch(r"/[a-z0-9_-]+\.(js|css|svg|png|webmanifest)", p):
                    return self.send_file(os.path.join(WEB, p[1:]), cache="no-cache")
                if p == "/api/library":
                    with cat.lock:
                        gz, version = cat.index_gz, cat.version
                    if not gz:
                        return self.send_json({"error": "the first scan is still running"}, 503)
                    # the browser keeps its copy and asks each time whether it is still the current one
                    zipped = "gzip" in (self.headers.get("Accept-Encoding") or "")
                    tag = f'"{version}{"-gz" if zipped else ""}"'
                    head = {"Cache-Control": "private, no-cache", "ETag": tag, "Vary": "Accept-Encoding"}
                    if tag in [x.strip().removeprefix("W/") for x in (self.headers.get("If-None-Match") or "").split(",")]:
                        return self.send_bytes(304, b"", extra=head)
                    if zipped:
                        return self.send_bytes(200, gz, extra={**head, "Content-Encoding": "gzip"})
                    return self.send_bytes(200, gzip.decompress(gz), extra=head)
                if p == "/api/status":
                    return self.send_json({"version": cat.version, "meta": cat.meta_status, "probe": cat.prober.status(),
                                           "scan": cat.scan_status, "now": cat.player.now, "tmdb": cat.tmdb.ok(),
                                           "settings": cat.store.s["settings"], "scenes_auto": cat.autoscene_status, "notice": cat.store.notice, "backup": cat.offsite.status(),
                                           "faces": {"installed": cat.faces.installed(), **cat.faces.status, "top": cat.faces.top}, "scenesearch": cat.finder.status(),
                                           "pictures": cat.pictures.status(), "lane": cat.lane.status(),
                                           "render": cat.renderer.status()})
                if p in ("/api/rig", "/api/rig/levels"):
                    if not self.local():
                        return self.send_json({"error": "the theatre's sound is shown and driven from this computer only"}, 403)
                    return self.send_json(cat.rig.status()) if p == "/api/rig" else self.levels()
                if p == "/api/tour":
                    return self.send_json(tour.build(cat))
                if p == "/api/scenesearch":
                    try:
                        if q.get("q"):
                            return self.send_json(cat.finder.search(q["q"]))
                        if q.get("like"):
                            return self.send_json(cat.finder.like(q["like"], float(q.get("at") or 0)))
                    except scenesearch.SearchError as e:
                        return self.send_json({"error": str(e)}, 503)
                    if q.get("saved"):
                        return self.send_json({"saved": cat.finder.rows()})
                    return self.send_json(cat.finder.status())
                if p == "/api/shelves":
                    return self.send_json(cat.finder.shelves())
                if p == "/api/taste":
                    return self.send_json(cat.finder.taste())
                if p == "/api/mood":
                    try:
                        return self.send_json(cat.finder.mood(q.get("q") or "", watched=q.get("watched") in ("1", "true", "yes")))
                    except scenesearch.SearchError as e:
                        return self.send_json({"error": str(e)}, 503)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, 400)
                if p == "/api/shapes/average":
                    return self.send_json(cat.shapes.average())
                if p == "/api/shapes":
                    return self.send_json(cat.shapes.by_shape())
                m = re.fullmatch(r"/api/shapes/film/([0-9a-f]{12})", p)
                if m:
                    d = cat.shapes.for_title(m.group(1))
                    return self.send_json(d) if d else self.send_json({"error": "no arcs for this title"}, 404)
                if p == "/api/shapes/subtitles":
                    return self.send_json(dict(cat.shapes.count(), kept=cat.subs.status(), plots=cat.plots.status(), scripts=cat.scripts.status(), tension=cat.shapes.tension_check(), story=cat.story.status()))
                if p == "/api/follow":
                    if q.get("pid"):
                        return self.send_json(dict(cat.follow.result(int(q["pid"])), installed=cat.faces.installed()))
                    job = cat.follow.view()
                    return self.send_json({"job": job if job and (job.get("name") or "").casefold() == (q.get("name") or "").casefold() else None,
                                           "installed": cat.faces.installed()})
                if p == "/api/booth":
                    return self.send_json(cat.booth.now())
                if p == "/api/findsound":
                    return self.send_json(cuefind.find(cat, (q.get("q") or "")[:200]))
                m = re.fullmatch(r"/api/songs/([0-9a-f]{12})", p)
                if m:
                    t = cat.titles.get(m.group(1))
                    if not t:
                        return self.send_json({"error": "no such title"}, 404)
                    return self.send_json({"songs": cat.subs.songs(cat.score_key(t))})
                m = re.fullmatch(r"/api/booth/([0-9a-f]{12})", p)
                if m:
                    got = cat.booth.for_title(m.group(1))
                    return self.send_json(got) if got else self.send_json({"error": "no such title"}, 404)
                if p == "/api/tickets":
                    try:
                        before = int(q["before"]) if q.get("before") else None
                    except ValueError:
                        return self.send_json({"error": "before must be a time"}, 400)
                    return self.send_json(cat.wall.page(before))
                if p == "/api/insights":
                    with cat.lock:
                        seen = insights.build(cat)
                    return self.send_json(seen)
                if p == "/api/progress":
                    return self.send_json(cat.playback.progress(q.get("job")))
                if p == "/api/now":
                    now = dict(cat.player.now)
                    f = cat.player.failed
                    if f and not now.get("playing") and time.time() - f["at"] < 120:
                        now["failed"] = {"at": f["at"], "msg": f["msg"]}
                    bad = cat.player.trouble
                    if bad and (now.get("playing") or time.time() - bad["at"] < 3600):
                        about = cat.by_path.get(bad["path"]) or {}
                        now["trouble"] = {"at": bad["at"], "msg": bad["msg"], "id": about.get("id"), "title": about.get("title")}
                    if now.get("playing"):
                        now["faces"] = cat.faces.for_now(now)
                    return self.send_json(now)
                if p == "/api/faces":
                    return self.send_json({"installed": cat.faces.installed(), **cat.faces.status, "top": cat.faces.top})
                if p == "/api/blind":
                    if not self.local():
                        return self.send_json({"error": "blind tests switch the rig: from this computer only"}, 403)
                    return self.send_json({"test": cat.blind.view(), "history": cat.blind.history()})
                if p == "/api/ask":
                    return self.send_json(cat.asker.answers())
                if p == "/api/room":
                    return self.send_json(room.build(cat.cfg))
                if p == "/api/lab":
                    if not self.local():
                        return self.send_json({"error": "Spatial-Lab is shown and started from this computer only"}, 403)
                    return self.send_json(cat.lab.status())
                if p == "/api/where":                   # the page's poll is also what keeps a game's sound allowed
                    if not self.local():
                        return self.send_json({"error": "the listening game is played on this computer only"}, 403)
                    cat.game.touch()
                    return self.send_json({**cat.game.view(), **cat.game.history(), "lab_status": cat.lab.status()})
                m = re.fullmatch(r"/api/room/([0-9a-f]{12})", p)
                if m:
                    try:
                        to = q.get("to")
                        d = cat.room_replay(m.group(1), int(float(q.get("from") or 0)), int(float(to)) if to else None)
                    except ValueError:
                        return self.send_json({"error": "from and to are seconds"}, 400)
                    return self.send_json(d) if d else self.send_json({"error": "no such title"}, 404)
                m = re.fullmatch(r"/api/lanes/([0-9a-f]{12})", p)
                if m:
                    d = cat.lanes(m.group(1))
                    return self.send_json(d) if d else self.send_json({"error": "nothing to draw for this title"}, 404)
                m = re.fullmatch(r"/api/title/([0-9a-f]{12})", p)
                if m:
                    d = cat.detail(m.group(1))
                    return self.send_json(d) if d else self.send_json({"error": "no such title"}, 404)
                if p == "/api/tmdb-search":
                    if not cat.tmdb.ok():
                        return self.send_json({"error": "no TMDB key"}, 400)
                    y = q.get("year")
                    return self.send_json(cat.tmdb.find(q.get("q", ""), int(y) if (y or "").isdigit() else None,
                                                        "tv" if q.get("kind") == "tv" else "movie"))
                if p in ("/api/find", "/api/find-seasons", "/api/find-episodes", "/api/copies", "/api/browse", "/api/browse-list", "/api/genres"):
                    if not cat.online.on():
                        return self.send_json({"error": "set sources or sources_from, and a TMDB key, in foyer.ini first"}, 400)
                    try:
                        if p == "/api/browse":
                            return self.send_json(cat.browse.lists())
                        if p == "/api/browse-list":
                            return self.send_json(cat.browse.page(q["l"], q.get("page") or 1, q.get("g")))
                        if p == "/api/genres":
                            return self.send_json(cat.browse.genres(q.get("kind")))
                        if p == "/api/find":
                            return self.send_json(cat.online.find(q["q"]) if q.get("q", "").strip() else [])
                        if p == "/api/find-seasons":
                            return self.send_json(cat.online.seasons(q["tmdb"]))
                        if p == "/api/find-episodes":
                            return self.send_json(cat.online.episodes(q["tmdb"], q["s"]))
                        return self.send_json(cat.online.look(q.get("kind"), q["tmdb"], q.get("title"), q.get("s"), q.get("e")))
                    except (sources.SourceError, tmdb.Offline, PermissionError) as e:
                        return self.send_json({"error": str(e)}, 502)
                    except (KeyError, ValueError, TypeError):
                        return self.send_json({"error": "bad request"}, 400)
                m = re.fullmatch(r"/img/(w185|w300|w342|w500|w780|w1280|original)(/[A-Za-z0-9_\-]+\.(?:jpg|png|svg|webp))", p)
                if m:
                    f = tmdb.image(cfg["cache_dir"], m.group(1), m.group(2))
                    return self.send_file(f) if f else self.send_json({"error": "no image"}, 404)
                m = re.fullmatch(r"/dav/([0-9a-f]{12})/[^/]+", p)
                if m:
                    path = cat.release_path(m.group(1))
                    return self.relay(cat.dav, path, os.path.basename(path or ""))
                m = re.fullmatch(r"/rd/([0-9a-f]{12})/[^/]+", p)
                if m:                                          # Real-Debrid's own link, for the renderer's ffmpeg
                    path = cat.release_path(m.group(1))
                    return self.relay(cat.rd, path, os.path.basename(path or ""))
                m = re.fullmatch(r"/stream/([0-9a-f]{12})/[^/]+", p)
                if m:
                    c = cat.online.get(m.group(1))
                    return self.relay(cat.online.direct, m.group(1) if c else None, c["name"] if c else "")
                m = re.fullmatch(r"/api/chapters/([0-9a-f]{12})", p)
                if m:
                    return self.send_json(cat.chapters(m.group(1)))
                m = re.fullmatch(r"/thumb/([0-9a-f]{12})(?:-(\d+))?\.jpg", p)
                if m:
                    f = cat.thumb(m.group(1), int(m.group(2)) if m.group(2) else None)
                    return self.send_file(f, "image/jpeg") if f else self.send_json({"error": "no thumbnail"}, 404)
                return self.send_json({"error": "not found"}, 404)
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as e:
                return self.send_json({"error": repr(e)}, 500)

        # ------------------------------------------------------------ POST
        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-Foyer") != "1":
                self.close_connection = True       # its body is left unread: nothing more is taken from this connection
                return self.send_json({"error": "refused"}, 403)
            p = urllib.parse.urlsplit(self.path).path
            try:
                b = self.body()
                if p == "/api/play":
                    return self.send_json(cat.playback.play(b["id"], b.get("release"), b.get("start", "resume"), b.get("mode"), b.get("aid"),
                                                   b.get("season"), b.get("episode"), b.get("intro", True), b.get("at"), b.get("job")))
                if p == "/api/go-on":
                    return self.send_json(cat.playback.go_on(bool(b.get("same")), b.get("at"), b.get("job")))
                if p == "/api/faces/build":
                    try:
                        return self.send_json({"ok": True, "state": cat.faces.build(b.get("id"))})
                    except faces.FaceError as e:
                        return self.send_json({"ok": False, "error": str(e)})
                if p == "/api/render":                 # render this film's object track for its sound lanes, next
                    try:
                        return self.send_json({"ok": True, "state": cat.renderer.request(b.get("id"), full=bool(b.get("full")))})
                    except LookupError:
                        return self.send_json({"error": "no such title"}, 404)
                    except ValueError as e:
                        return self.send_json({"ok": False, "error": str(e)})
                if p == "/api/faces/now":
                    try:
                        return self.send_json({"ok": True, **{k: v for k, v in cat.faces.identify().items() if k != "path"}})
                    except faces.FaceError as e:
                        return self.send_json({"ok": False, "error": str(e)})
                if p == "/api/control":
                    ok = cat.player.control(b["action"], b.get("value"))
                    return self.send_json({"ok": ok, "say": cat.player.say(b["action"], b.get("value")) if ok else "Nothing is playing"})
                if p == "/api/watchlist":
                    on = cat.store.toggle_watchlist(b["id"], b.get("on"))
                    cat.dirty.set()
                    return self.send_json({"on": on})
                if p == "/api/watched":
                    paths = watched_paths(cat, b)
                    cat.store.set_watched(paths, b.get("watched", True))
                    cat.assemble()
                    return self.send_json({"ok": True, "n": len(paths)})
                if p == "/api/pin":
                    cat.store.set_pin(b["id"], b.get("release"), b.get("aid"))
                    cat.assemble()
                    return self.send_json({"ok": True})
                if p == "/api/match":
                    if b.get("none"):
                        cat.store.set_match(b["id"], "none")
                        cat.assemble()
                        return self.send_json({"ok": True})
                    return self.send_json({"ok": cat.rematch(b["id"], b.get("kind", "movie"), b.get("tmdb_id"))})
                if p == "/api/scene/auto":
                    if b.get("all"):
                        n = cat.queue_all_autoscenes()
                        return self.send_json({"ok": True, "queued": n, "status": cat.autoscene_status})
                    try:
                        return self.send_json(cat.find_scenes(b["id"], force=True))
                    except (autoscene.AuthError, autoscene.ModelError) as e:
                        return self.send_json({"ok": False, "error": str(e)}, 400)
                    except autoscene.RateLimitError as e:
                        return self.send_json({"ok": False, "error": str(e)}, 429)
                    except autoscene.ApiError as e:
                        return self.send_json({"ok": False, "error": str(e)}, 502)
                if p == "/api/scene":
                    a = b.get("action", "add")
                    if a == "add":
                        sid = cat.store.add_scene(b["id"], b.get("name", ""), b["pos"], b.get("release"), b.get("season"), b.get("episode"),
                                                  b.get("source"), b.get("dur"), b.get("end"))
                    else:
                        sid = b["sid"]
                        cat.store.edit_scene(b["id"], sid, b.get("name"), b.get("pos"), delete=(a == "delete"),
                                             end=b["end"] if "end" in b else store.UNSET)
                    cat.assemble()
                    return self.send_json({"ok": True, "sid": sid})
                if p == "/api/reel":
                    a = b.get("action", "play")
                    if a == "play":
                        return self.send_json(cat.playback.reel(b.get("job")))
                    if a == "clear":
                        cat.store.reel_clear()
                    elif a == "move":
                        cat.store.reel_move(b["id"], b.get("sid"), int(b["by"]))
                    elif a in ("add", "remove", "toggle"):
                        cat.reel_set(b["id"], b.get("sid"), {"add": True, "remove": False}.get(a))
                    elif a == "moments":                 # from Ask the library: stretches that aren't saved scenes
                        for it in list(b["items"])[:50]:
                            cat.reel_moment(it["id"], it["start"], it["end"], it.get("release"), it.get("name"))
                    else:
                        raise ValueError(a)
                    cat.assemble()
                    return self.send_json({"ok": True, "reel": cat.reel_list()})
                if p == "/api/blind":                   # the order of a test stays here until it is over
                    if not self.local():
                        return self.send_json({"error": "blind tests switch the rig: from this computer only"}, 403)
                    a = b.get("action")
                    try:
                        if a == "start":
                            v = cat.blind.start(b["id"], b["sid"], b.get("setting"), b.get("rounds", 6), b.get("length"), b.get("match", True) is not False)
                        elif a == "pick":
                            v = cat.blind.pick(int(b["choice"]))
                        elif a == "again":
                            v = cat.blind.again(int(b["n"]))
                        elif a == "stop":
                            v = cat.blind.stop()
                        else:
                            raise ValueError("start, pick, again or stop")
                    except ValueError as e:
                        return self.send_json({"ok": False, "error": str(e)}, 400)
                    return self.send_json({"ok": True, "test": v})
                if p == "/api/tour":
                    return self.send_json(cat.playback.tour(b.get("job")))
                if p == "/api/shelves":
                    if b.get("action") == "play":
                        return self.send_json(cat.playback.shelf(b.get("name"), b.get("job")))
                    if b.get("action") != "places":
                        return self.send_json({"error": "unknown action"}, 400)
                    try:
                        own = cat.finder.set_places(b.get("places") or [])
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, 400)
                    cat.assemble()
                    cat.finder.wake.set()                   # the shelves are made again in the round this starts
                    return self.send_json({"ok": True, "places": own})
                if p == "/api/shapes":
                    if not self.local():
                        return self.send_json({"error": "only from this computer"}, 403)
                    if b.get("action") == "packets":           # the story's reading packets (shapes/to-read/)
                        return self.send_json(dict(cat.story.packets(), to_read=cat.story.to_read))
                    if b.get("action") == "import":            # the readers' answers (shapes/read/), checked and filed
                        return self.send_json(cat.story.import_())
                    if b.get("action") == "try-gemini":        # Gemini reads one film without filing it
                        try:
                            return self.send_json(cat.reader.try_one(str(b.get("key") or "")))
                        except ValueError as e:
                            return self.send_json({"error": str(e)}, 404)
                        except Exception as e:              # the reader's errors (no key, limits, the network) are said
                            return self.send_json({"error": f"{type(e).__name__}: {e}"}, 502)
                    if b.get("action") == "refuse-subs":       # a film's subtitle file is wrong: another is fetched
                        key = str(b.get("key") or "")
                        if not cat.subs.refuse(key, str(b.get("why") or "wrong file")):
                            return self.send_json({"error": "no file from OpenSubtitles kept for that film"}, 404)
                        return self.send_json({"ok": True})
                    if b.get("action") != "subs-now":
                        return self.send_json({"error": "unknown action"}, 400)
                    cat.subs.wake.set()
                    return self.send_json({"ok": True, "playing": bool(cat.player.now.get("playing"))})
                if p == "/api/scenesearch":
                    if b.get("action") in ("keep", "forget"):      # a search kept as a Showcase row
                        try:
                            saved = cat.finder.keep(b.get("q"), b["action"] == "keep")
                        except ValueError as e:
                            return self.send_json({"error": str(e)}, 400)
                        cat.assemble()
                        return self.send_json({"ok": True, "saved": saved})
                    if not self.local():
                        return self.send_json({"error": "only from this computer"}, 403)
                    if b.get("action") == "now":           # start the background round now rather than at its next turn
                        cat.finder.wake.set()
                        return self.send_json({"ok": True, "installed": cat.finder.installed(), "playing": bool(cat.player.now.get("playing"))})
                    if b.get("action") != "bench":
                        return self.send_json({"error": "unknown action"}, 400)
                    try:
                        return self.send_json(cat.finder.bench(int(b.get("n") or 200)))
                    except scenesearch.SearchError as e:
                        return self.send_json({"error": str(e)}, 503)
                if p == "/api/follow":
                    a = b.get("action")
                    try:
                        if a == "start":
                            return self.send_json(cat.follow.start(int(b["pid"]) if b.get("pid") else None, b.get("name") or None))
                        if a == "stop":
                            return self.send_json(cat.follow.stop() or {})
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, 409)
                    if a == "play":
                        return self.send_json(cat.playback.follow(int(b["pid"]), b.get("job")))
                    return self.send_json({"error": "unknown action"}, 400)
                if p == "/api/programme":
                    if b.get("shape"):                  # an evening by shape: the film of that shape not watched for longest
                        try:
                            b["id"] = cat.shapes.evening(str(b["shape"]))["tid"]
                        except ValueError as e:
                            return self.send_json({"error": str(e)}, 409)
                    return self.send_json(cat.playback.programme(b["id"], b.get("job")))
                if p == "/api/lab":                     # start or stop Spatial-Lab; what it plays is driven from its own page
                    if not self.local():
                        return self.send_json({"error": "Spatial-Lab is shown and started from this computer only"}, 403)
                    if b.get("action") not in ("start", "stop"):
                        return self.send_json({"error": "unknown action"}, 400)
                    try:
                        return self.send_json({"ok": True, **(cat.lab.start() if b["action"] == "start" else cat.lab.stop())})
                    except lab.LabError as e:
                        return self.send_json({"ok": False, "error": str(e)}, 409)
                if p == "/api/where":
                    if not self.local():
                        return self.send_json({"error": "the listening game is played on this computer only"}, 403)
                    cat.game.touch()
                    a, g = b.get("action"), cat.game
                    try:
                        if a == "start":
                            return self.send_json(g.start(b.get("rounds", 8)))
                        if a in ("replay", "next", "stop"):
                            return self.send_json(getattr(g, a)())
                        if a == "answer":
                            return self.send_json(g.answer(b["az"], b["el"]))
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, 409)
                    return self.send_json({"error": "unknown action"}, 400)
                if p == "/api/rig/action":
                    if not self.local():
                        return self.send_json({"error": "the theatre's sound is driven from this computer only"}, 403)
                    code, out = cat.rig.act(b)
                    return self.send_json(out, code)
                if p == "/api/stream":
                    try:
                        return self.send_json(cat.online.open(str(b["key"]), b.get("play") is not False, b.get("job")))
                    except sources.SourceError as e:
                        return self.send_json({"error": str(e)}, 502)
                if p == "/api/rescan":
                    threading.Thread(target=cat.rescan, daemon=True).start()
                    return self.send_json({"ok": True})
                if p == "/api/settings":
                    for k, v in b.items():
                        if k in ("intro",):
                            cat.store.set_setting(k, v)
                    cat.assemble()
                    return self.send_json({"ok": True})
                return self.send_json({"error": "not found"}, 404)
            except playback.CantPlay as e:
                return self.send_json({"error": str(e)}, 409)
            except (BrokenPipeError, ConnectionResetError):
                return
            except (KeyError, ValueError, StopIteration) as e:
                return self.send_json({"error": f"bad request: {e!r}"}, 400)
            except Exception as e:
                return self.send_json({"error": repr(e)}, 500)

    return H


def watched_paths(cat, b):
    t = cat.titles[b["id"]]
    if t["kind"] == "show":
        out = []
        for sn, eps in t["seasons"].items():
            if b.get("season") is not None and int(sn) != int(b["season"]):
                continue
            for en, rels in eps.items():
                if b.get("episode") is not None and int(en) != int(b["episode"]):
                    continue
                out += [r["path"] for r in rels]
        return out
    rels = t.get("releases") or []
    if b.get("release"):
        rels = [r for r in rels if r["id"] == b["release"]]
    return [r["path"] for r in rels]


def listeners(cat):
    """The servers to run: one on `bind`, and one on this computer's own address when `bind` doesn't cover it. The player,
    the `foyer` commands and the relay all reach Foyer at 127.0.0.1, whatever else it is opened to."""
    cfg, handler = cat.cfg, make_handler(cat)
    binds = [cfg["bind"]] + ([] if cfg["bind"] in LOOPBACK + ("0.0.0.0", "::", "") else ["127.0.0.1"])
    out = []
    for b in binds:
        srv = ThreadingHTTPServer((b, cfg["port"]), handler)
        srv.daemon_threads = True
        out.append(srv)
    return out


def serve(cat):
    cfg = cat.cfg
    first, *rest = listeners(cat)
    for srv in rest:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"Foyer: http://{'127.0.0.1' if cfg['bind'] in ('127.0.0.1', '0.0.0.0') else cfg['bind']}:{cfg['port']}/", flush=True)
    first.serve_forever()
