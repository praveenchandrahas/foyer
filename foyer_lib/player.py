"""Start the player, and follow whatever mpv is playing through its IPC socket (the theatre's players all use
$XDG_RUNTIME_DIR/theater-mpv.sock): what is on, where it is, pause/seek/stop from the browser, and the position saved
every 15 seconds and when it ends, so Continue Watching is right even for films started outside Foyer."""
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

from .playlog import MIN_S
from .store import WATCHED_PCT

PROPS = ["core-idle", "demuxer-cache-duration", "path", "time-pos", "duration", "pause", "media-title", "current-tracks/audio", "volume", "mute", "chapter",
         "chapters", "current-tracks/sub", "frame-drop-count", "decoder-frame-drop-count"]


DESKTOP_VARS = ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "DBUS_SESSION_BUS_ADDRESS",
                "XAUTHORITY", "PULSE_SERVER", "PIPEWIRE_REMOTE")


def session_env():
    """The environment for the player. When Foyer runs as a systemd user service it may have started before the desktop
    did, without the variables that let a window and sound reach the screen; the user manager has them by now."""
    env = dict(os.environ)
    if env.get("WAYLAND_DISPLAY") or env.get("DISPLAY"):
        return env
    try:
        out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return env
    for line in out.splitlines():
        k, _, v = line.partition("=")
        if k in DESKTOP_VARS and v:
            env.setdefault(k, v)
    return env


SAMPLE_S = 600                      # a scene watched this long has become watching the film
STALL_S = 20                        # the picture waits, and nothing more of the file has come for this long
HICCUP_S = 2.0                      # the picture waited this long, not just after a jump: one stall on the showing's receipt
SLOW_S = 60                         # it waits this long in one go, though something does come
GO_ON_KEY = "F8"
LOOKUP_S = 5                        # a file the catalogue didn't know is asked about again this often


def clock(sec):
    """3725 -> "1:02:05"."""
    h, m, s = int(sec // 3600), int(sec % 3600 // 60), int(sec % 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def alive(pid):
    try:
        with open(f"/proc/{int(pid)}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, TypeError, ValueError, IndexError):
        return False


def own_unit(env):
    """The command prefix that starts the player as a systemd unit of its own, or [] when Foyer isn't a service itself.
    Inside Foyer's service, stopping or restarting Foyer would end the film, and the service's NoNewPrivileges would stop
    the 3D player from switching the projector (it uses sudo). The unit gets this environment by name, so no value (a key,
    say) shows in a command line."""
    try:
        with open("/proc/self/cgroup") as f:
            service = f.read().strip().endswith(".service")
    except OSError:
        return []
    run = shutil.which("systemd-run")
    if not service or not run:
        return []
    base = [run, "--user", "--quiet", "--collect", "--wait"]
    try:
        if subprocess.run(base + ["--expand-environment=no", "true"], capture_output=True, timeout=5, env=env).returncode:
            return []
    except (OSError, subprocess.TimeoutExpired):
        return []
    ours = re.compile(r"INVOCATION_ID|JOURNAL_STREAM|SYSTEMD_\w+|MANAGERPID\w*|NOTIFY_SOCKET|LISTEN_\w+|MEMORY_PRESSURE_\w+|WATCHDOG_\w+|_")
    keep = [f"--setenv={k}" for k in env if re.fullmatch(r"[A-Za-z_]\w*", k) and not ours.fullmatch(k)]
    # KillMode=process: what the player's wrapper leaves running behind it is left alone, as when started from a terminal
    return base + ["--pipe", "--expand-environment=no", "--property=KillMode=process", "--description=Foyer's player",
                   "--working-directory=" + os.path.expanduser("~")] + keep + ["--"]


def count_stall(c, waiting, t):
    """Count the times the picture waited for the file once the film was going, other than just after a jump (a seek
    has to fetch from the new place; that's not a stall)."""
    if not c.get("seen"):
        return
    w = c.get("waiting")
    if waiting and w is None:
        c["waiting"] = {"since": t, "jump": t - c.get("jumped", 0) < 3}
    elif not waiting and w is not None:
        c.pop("waiting")
        if t - w["since"] >= HICCUP_S and not w["jump"]:
            c["stalls"] = c.get("stalls", 0) + 1
            c["stalled_s"] = c.get("stalled_s", 0) + t - w["since"]


def receipt(c):
    """What the player itself can say about a showing, for the play log: how the file reached the player, dropped
    frames and stalls. Only what was read: a count mpv didn't give is left out, not set to 0."""
    if "via" not in c:
        return {}
    count_stall(c, False, time.time())               # a wait still open when the film ended
    out = {"via": c["via"], "stalls": c.get("stalls", 0)}
    if c.get("stalled_s"):
        out["stalled_s"] = round(c["stalled_s"])
    for k in ("drops", "dec_drops"):
        if isinstance(c.get(k), int):
            out[k] = c[k]
    return {"receipt": out}


class Player:
    def __init__(self, cfg, store, lookup):
        self.cfg, self.store, self.lookup = cfg, store, lookup     # lookup(path) -> {"id", "release", "title", ...} or None
        self.sock_path = cfg["ipc_socket"]
        self.log = os.path.join(cfg["cache_dir"], "player.log")
        self.now = {"playing": False}
        self.expect = None                  # what Foyer last started: a disc plays as fd://3, so the path is remembered here
        self.lock = threading.Lock()
        self.cur = None                     # {"path", "pos", "dur", "saved"}
        self.on_mark = None                 # on_mark(path, pos, info): a key pressed in mpv (script-message foyer-mark)
        self.on_faces = None                # on_faces(): who's on screen, asked from mpv (script-message foyer-faces)
        self.on_shape = None                # on_shape(): the film's arc on the picture, asked from mpv (script-message foyer-shape)
        self.relayed = lambda url: None     # relayed(url) -> the library path behind one of Foyer's own /dav/ addresses
        self.proc, self.linked = None, 0    # what launch() started, and when the socket last answered
        self.trouble = None                 # {"at", "path", "pos", "aid", "how", "msg"}: a film that stopped arriving midway
        self.on_go_on = None                # on_go_on(): GO_ON_KEY pressed in mpv while it is stuck
        self.on_saved = None                # on_saved(): a file was left, and where it stood is in the history
        self.reel = []                      # the files of the reel that is on: none of them is watched as a film
        self.cues = {}                      # timed captions for what launch() started: {path: [{"at", "text", "ms"}]}, each shown once
        self.on_played = None               # on_played(sitting): a file was left after at least MIN_S of it had played
        self.log_from = 0
        self.failed = None                  # {"at", "msg", "path"}: the last start that ended without playing anything
        self._held, self._held_lock = None, threading.Lock()    # the connection an overlay on the picture lives on (overlay())
        threading.Thread(target=self._watch, daemon=True).start()

    # ------------------------------------------------------------ talking to mpv
    def _send(self, s, cmd, rid):
        s.sendall((json.dumps({"command": cmd, "request_id": rid}) + "\n").encode())

    def command(self, cmd, timeout=2.0):
        """One command to the running mpv; its reply, or None when nothing is playing."""
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(timeout)
                s.connect(self.sock_path)
                self._send(s, cmd, 99)
                buf = b""
                end = time.time() + timeout
                while time.time() < end:
                    buf += s.recv(65536)
                    for line in buf.split(b"\n"):
                        try:
                            j = json.loads(line)
                        except ValueError:
                            continue
                        if j.get("request_id") == 99:
                            return j
        except OSError:
            return None
        return None

    def overlay(self, cmd, secs, timeout=2.0):
        """An osd-overlay command that shows for `secs` seconds; its reply, or None when nothing is playing. mpv removes
        a client's overlays when that client disconnects, so an overlay sent with command() vanished at once: the
        connection it is made on is held open instead, and closing it after `secs` takes the overlay away. A newer
        overlay ends the older one's hold first."""
        with self._held_lock:
            old, self._held = self._held, None
        if old:
            old.close()
        s = socket.socket(socket.AF_UNIX)
        try:
            s.settimeout(timeout)
            s.connect(self.sock_path)
            self._send(s, cmd, 98)
            buf, end, reply = b"", time.time() + timeout, None
            while reply is None and time.time() < end:
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        continue
                    if j.get("request_id") == 98:
                        reply = j
        except OSError:
            s.close()
            return None
        with self._held_lock:
            self._held = s

        def release():
            time.sleep(secs)
            with self._held_lock:
                mine = self._held is s
                if mine:
                    self._held = None
            if mine:
                s.close()
        threading.Thread(target=release, daemon=True).start()
        return reply

    def running(self):
        return self.command(["get_property", "pid"], timeout=0.5) is not None

    def control(self, action, value=None):
        cmds = {
            "pause": ["cycle", "pause"],
            "seek": ["seek", float(value or 0), "relative"],
            "seekto": ["seek", float(value or 0), "absolute"],
            "stop": ["quit"],
            "next-chapter": ["add", "chapter", 1],
            "prev-chapter": ["add", "chapter", -1],
            "volume": ["add", "volume", float(value or 0)],
            "mute": ["cycle", "mute"],
            "audio": ["set", "aid", value] if value else ["cycle", "audio"],
            "subs": ["set", "sid", value] if value else ["cycle", "sub"],
            "fullscreen": ["cycle", "fullscreen"],
        }
        if action not in cmds:
            raise ValueError(action)
        return self.command(cmds[action]) is not None

    def _get(self, prop):
        r = self.command(["get_property", prop], timeout=1.0) or {}
        return r.get("data") if r.get("error") == "success" else None

    def say(self, action, value=None):
        """What an action just did, for the page to show: read back from the player, not assumed."""
        if action == "pause":
            return "Paused" if self._get("pause") else "Playing"
        if action == "seek":
            n = float(value or 0)
            return f"{'Forward' if n > 0 else 'Back'} {abs(n):g} s"
        if action == "seekto":
            return f"Jumped to {clock(float(value or 0))}"
        if action == "stop":
            return "Stopped"
        if action in ("next-chapter", "prev-chapter"):
            c, n = self._get("chapter"), self._get("chapters")
            return f"Chapter {max(c, 0) + 1} of {n}" if c is not None and n else "This file has no chapters"
        if action == "volume":
            v = self._get("volume")
            return f"Volume {round(v)}%" if v is not None else "Volume changed"
        if action == "mute":
            return "Muted" if self._get("mute") else "Sound on"
        if action in ("audio", "subs"):
            t = self._get("current-tracks/" + ("audio" if action == "audio" else "sub")) or {}
            what = " · ".join(str(x) for x in (t.get("lang"), t.get("title") or t.get("codec")) if x)
            return ("Audio: " if action == "audio" else "Subtitles: ") + (what or (f"track {t['id']}" if t.get("id") else "off"))
        return "Done"

    def started(self):
        """How far the last launch() has come: (state, where it plays). "starting": no answer from the player yet; "loading": it
        is open, without a picture; "buffering": the picture waits for more of the file; "intro"; "playing"; "failed" (see self.failed); "closed": it ended before the film began."""
        want, now = self.expect or {}, self.now
        if self.failed and self.failed["at"] >= want.get("at", 0):
            return "failed", None
        if now.get("playing") and self.linked >= want.get("at", 0):
            if now.get("pos") is None:
                return "loading", None
            if now.get("path") == want.get("path"):
                return ("buffering" if now.get("buffering") else "playing"), now["pos"]
            return ("intro" if now.get("kind") == "intro" else "loading"), None
        if self.proc is not None and self.proc.poll() is not None and time.time() - want.get("at", 0) > 4:
            return "closed", None
        return "starting", None

    # ------------------------------------------------------------ starting
    def launch(self, args, path, info, reel=(), cues=None):
        """Start the player. `path` is the file it is expected to show first; `reel` names every file of a reel; `cues`:
        captions to show when a file reaches a time ({path: [{"at", "text", "ms"}]})."""
        if self.running():
            pid, stuck = (self.command(["get_property", "pid"]) or {}).get("data"), self.trouble
            self.command(["quit"])
            for _ in range(30):
                time.sleep(0.1)
                if not (alive(pid) if stuck else self.running()):
                    break
            else:
                if stuck and pid:                   # blocked in a read that never returns: it can't quit by itself
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
        exe = shutil.which(self.cfg["player"]) or self.cfg["player"]
        wait = self.cfg.get("buffer") or 0
        cmd = [exe] + (["--fs"] if self.cfg.get("fullscreen", True) else []) + \
            ([f"--cache-pause-wait={wait:g}", "--cache-pause-initial=yes"] if wait else []) + args
        with self.lock:
            self.expect = {"path": path, "info": info, "at": time.time()}
        self.trouble = None
        for p in self.reel:                          # a reel that was on: whatever it left open is over
            self.store.end_sample(p)
        self.reel = list(reel)
        self.cues = {p: [dict(c, done=False) for c in cs] for p, cs in (cues or {}).items()}
        for p in self.reel:
            self.store.begin_sample(p)
        if info.get("sample"):
            self.store.begin_sample(path)
        else:
            self.store.end_sample(path)
        logf = open(self.log, "ab")
        logf.write(f"\n--- {time.strftime('%F %T')} {' '.join(cmd)}\n".encode())
        env = session_env()
        start = os.path.getsize(self.log)
        proc = subprocess.Popen(own_unit(env) + cmd, stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, env=env, start_new_session=True,
                                cwd=os.path.expanduser("~"))
        logf.close()
        self.proc, self.failed, self.log_from = proc, None, start
        threading.Thread(target=self._check_start, args=(proc, path, start), daemon=True).start()
        return cmd

    def _check_start(self, proc, path, log_from):
        """A player that ends within a few minutes without having played the file: keep its reason for the page to show."""
        played = False
        end = time.time() + 300
        while time.time() < end:
            if proc.poll() is not None:
                break
            if self.cur and self.cur.get("path") == path and (self.cur.get("pos") or 0) > 0:
                played = True
                break
            time.sleep(0.5)
        if played or proc.poll() is None:
            return
        if self.cur and self.cur.get("path") == path:
            return
        tail = self._log_since(log_from)
        if "Playing:" in tail and "Errors when loading file" not in tail:
            return
        reason = next((ln.strip() for ln in tail.splitlines() if any(k in ln for k in (
            "Failed to recognize file format", "Failed to open", "Input/output error", "No such file", "Cannot open"))), "")
        self.failed = {"at": time.time(), "path": path,
                       "msg": "The player couldn't open this file" + (f" ({reason})" if reason else "") +
                              ". It may be unreadable on the mount right now; try another version."}

    def _log_since(self, start):
        try:
            with open(self.log, "rb") as f:
                f.seek(start)
                return f.read().decode("utf-8", "replace")
        except OSError:
            return ""

    # ------------------------------------------------------------ a film that stops arriving midway
    def _watch_stall(self, path, pos, now):
        """Called every second while a file is on: notice when the picture waits and no more of the file comes."""
        c, t = self.cur, time.time()
        if not now["buffering"] or pos is None or c["intro"]:
            c.pop("wait", None)
            if self.trouble and self.trouble["how"] == "stalled" and self.trouble["path"] == path:
                self.trouble = None                  # it came back by itself
                self.command(["keybind", GO_ON_KEY, "ignore"])
                self.command(["show-text", "", 1])
            return
        have = now.get("buffered") or 0
        w = c.setdefault("wait", {"since": t, "grew": t, "have": have})
        if have > w["have"] + 0.3:
            w.update(grew=t, have=have)
        if t - w["grew"] < STALL_S and t - w["since"] < SLOW_S:
            return
        if not self.trouble:
            self._trouble("stalled", path, pos, (now.get("audio") or {}).get("id"), f"The film stopped at {clock(pos)}: the file " +
                          ("has stopped arriving" if t - w["grew"] >= STALL_S else "is arriving too slowly to play"))
            self.command(["keybind", GO_ON_KEY, "script-message foyer-go-on"])
        if self.trouble and t - w.get("told", 0) > 10:
            w["told"] = t
            self.command(["show-text", f"The film isn't arriving.  {GO_ON_KEY}: continue from another copy", 9500])

    def _trouble(self, how, path, pos, aid, msg):
        self.trouble = {"at": time.time(), "how": how, "path": path, "pos": pos, "aid": aid, "msg": msg}
        print(f"foyer: {msg} ({os.path.basename(path)})", flush=True)

    def _check_end(self, c, aid):
        """The player has closed. mpv takes a read error for the end of the file, so an "end" well before the end is a failure."""
        want, proc = self.expect or {}, self.proc
        if (want.get("info") or {}).get("reel"):     # a reel's files all end before their end: that is what a reel is
            return
        if not proc or c.get("path") != want.get("path") or c.get("intro") or not c.get("dur") or c["pos"] / c["dur"] >= WATCHED_PCT:
            return
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            return
        if self.expect is not want:                  # something newer was started meanwhile
            return
        why = re.findall(r"Exiting\.\.\. \((.*?)\)", self._log_since(self.log_from))
        if why and why[-1] != "Quit":
            self._trouble("ended", c["path"], c["pos"], aid, f"The film broke off at {clock(c['pos'])}: the rest of the file didn't arrive")

    # ------------------------------------------------------------ following
    def _finish(self, ended_hint=False):
        c = self.cur
        self.cur = None
        if not c or not c.get("path") or c.get("intro"):
            return
        if self.on_played and c.get("seen", 0) >= MIN_S:
            try:                                     # `seen` counts what actually played: no pauses, no jumps
                self.on_played({"at": int(c.get("began") or time.time()), "path": c["path"], "secs": round(c["seen"]),
                                "from": round(c.get("first") or 0), "to": round(c.get("pos") or 0), "dur": round(c.get("dur") or 0),
                                "scene": self.store.sampling(c["path"]), "audio": c.get("audio"), **receipt(c)})
            except Exception as e:                   # a log line must never be what stops the watcher
                print("foyer: the play log wasn't written:", repr(e), flush=True)
        if self.store.sampling(c["path"]):
            self.store.end_sample(c["path"])         # only a scene: your place in the film stays where it was
        elif c.get("dur") or c.get("pos"):
            self.store.record(c["path"], c.get("pos") or 0, c.get("dur") or 0, ended=False)
            if self.on_saved:
                self.on_saved()

    def _real_path(self, p):
        if p and p.startswith("fd://") and self.expect and time.time() - self.expect["at"] < 6 * 3600:
            return self.expect["path"]
        if p and p.startswith("http://"):
            return self.relayed(p) or p
        return p

    def _named(self, path):
        """The film behind the file that is on. A film already playing when Foyer starts is seen before the catalogue has
        been read, so a file nobody could name is asked about again every LOOKUP_S seconds until somebody can."""
        c = self.cur
        if not c["info"] and time.time() - c.get("asked", 0) >= LOOKUP_S:
            c["asked"] = time.time()
            info = self.lookup(path) or {}
            if info:
                c["info"], c["intro"] = info, info.get("kind") == "intro"
        return c["info"]

    def _cue(self, path, pos):
        """A caption whose time has come (within the last few seconds: one jumped past long ago stays unsaid)."""
        for c in self.cues.get(path) or ():
            if not c["done"] and c["at"] <= pos < c["at"] + 4:
                c["done"] = True
                try:
                    self.command(["show-text", c["text"], int(c.get("ms") or 3000)], timeout=1.0)
                except Exception:                   # a caption must never stop the watcher
                    pass

    def _mark(self):
        """The 'mark this scene' key in mpv: ask mpv where it is (the poll may be a second old) and hand it on."""
        c = self.cur
        if not c or not self.on_mark:
            return
        r = self.command(["get_property", "time-pos"], timeout=1.0)
        pos = (r or {}).get("data") if (r or {}).get("error") == "success" else c.get("pos")
        try:
            msg = self.on_mark(c["path"], float(pos or 0), c.get("info") or {})
        except Exception as e:          # a failed mark must never stop the watcher
            msg = f"Foyer: couldn't mark this scene ({e})"
        if msg:
            self.command(["show-text", msg, 3000], timeout=1.0)

    def _watch(self):
        while True:
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(2)
                    s.connect(self.sock_path)
                    self.linked = time.time()
                    self._follow(s)
            except OSError:
                pass
            except Exception as e:          # anything else must not end the watch: Booth and the bar go blind until a restart
                print(f"Foyer: following mpv: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                time.sleep(3)
                continue                    # the film is still on: follow it again rather than end it
            if self.cur:
                c, aid = self.cur, (self.now.get("audio") or {}).get("id")
                self._finish()
                self._check_end(c, aid)
            if self.reel and self.linked >= (self.expect or {}).get("at", 0) and not self.running():   # the reel's player was on, and has closed
                for p in self.reel:
                    self.store.end_sample(p)
                self.reel = []
                self.cues = {}
            if self.now.get("playing"):
                self.now = {"playing": False}
            time.sleep(1.5)

    def _follow(self, s):
        buf = b""
        while True:
            for i, p in enumerate(PROPS):
                self._send(s, ["get_property", p], i + 1)
            vals = {}
            deadline = time.time() + 1.5
            while len(vals) < len(PROPS) and time.time() < deadline:
                chunk = s.recv(262144)
                if not chunk:
                    raise OSError("closed")
                buf += chunk
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        continue
                    if j.get("event") == "client-message" and (j.get("args") or [None])[0] == "foyer-mark":
                        self._mark()
                        continue
                    if j.get("event") == "client-message" and (j.get("args") or [None])[0] == "foyer-faces":
                        if self.on_faces:
                            threading.Thread(target=self.on_faces, daemon=True).start()
                        continue
                    if j.get("event") == "client-message" and (j.get("args") or [None])[0] == "foyer-shape":
                        if self.on_shape:
                            threading.Thread(target=self.on_shape, daemon=True).start()
                        continue
                    if j.get("event") == "client-message" and (j.get("args") or [None])[0] == "foyer-go-on":
                        if self.on_go_on and self.trouble:
                            self.command(["show-text", "Looking for another copy…", 15000])
                            threading.Thread(target=self.on_go_on, daemon=True).start()
                        continue
                    rid = j.get("request_id")
                    if rid and 1 <= rid <= len(PROPS):
                        vals[PROPS[rid - 1]] = j.get("data") if j.get("error") == "success" else None
            path = self._real_path(vals.get("path"))
            pos, dur = vals.get("time-pos"), vals.get("duration")
            if path:
                if not self.cur or self.cur["path"] != path:
                    if self.cur:
                        self._finish()
                    info = self.lookup(path) or {}
                    raw = vals.get("path") or ""
                    self.cur = {"path": path, "pos": 0, "dur": 0, "saved": time.time(), "info": info, "asked": time.time(),
                                "intro": info.get("kind") == "intro", "began": time.time(),
                                "via": "disc" if raw.startswith("fd://") else ("relay" if raw.startswith("http://") else "file")}
                if pos is not None:
                    if 0 < pos - self.cur["pos"] < 5:
                        self.cur["seen"] = self.cur.get("seen", 0) + pos - self.cur["pos"]
                    elif self.cur.get("first") is not None and abs(pos - self.cur["pos"]) >= 1:
                        self.cur["jumped"] = time.time()
                    self.cur.setdefault("first", pos)
                    self.cur["pos"] = pos
                    self._cue(path, pos)
                sample = self.store.sampling(path)
                if sample and self.cur.get("seen", 0) >= SAMPLE_S and path not in self.reel:
                    self.store.end_sample(path, keep=True)
                    sample = False
                if dur:
                    self.cur["dur"] = dur
                if time.time() - self.cur["saved"] > 15 and not sample and not self.cur["intro"] and (self.cur["pos"] or 0) > 60:
                    self.store.record(path, self.cur["pos"], self.cur["dur"])
                    self.cur["saved"] = time.time()
                a = vals.get("current-tracks/audio") or {}
                sub = vals.get("current-tracks/sub") or {}
                if a:
                    self.cur["audio"] = " ".join(str(x) for x in (a.get("codec"), a.get("demux-channel-count") or a.get("audio-channels")) if x)
                for k, prop in (("drops", "frame-drop-count"), ("dec_drops", "decoder-frame-drop-count")):
                    if isinstance(vals.get(prop), int):
                        self.cur[k] = vals[prop]
                waiting = bool(vals.get("core-idle")) and not vals.get("pause")
                count_stall(self.cur, waiting, time.time())
                info = self._named(path)
                self.now = {"at": time.time(),
                    "playing": True, "path": path, "pos": pos, "dur": dur, "paused": bool(vals.get("pause")),
                    "title": info.get("title") or vals.get("media-title"), "id": info.get("id"), "release": info.get("release"),
                    "poster": info.get("poster"), "backdrop": info.get("backdrop"), "kind": info.get("kind"),
                    "episode": info.get("episode"),
                    "audio": {"id": a.get("id"), "codec": a.get("codec"), "title": a.get("title"), "lang": a.get("lang"),
                              "ch": a.get("demux-channel-count") or a.get("audio-channels")} if a else None,
                    "sub": {"id": sub.get("id"), "lang": sub.get("lang"), "title": sub.get("title")} if sub else None,
                    "buffering": bool(vals.get("core-idle")) and not vals.get("pause"),      # the picture isn't moving, and nobody paused it
                    "buffered": vals.get("demuxer-cache-duration"),
                    "volume": vals.get("volume"), "mute": vals.get("mute"), "chapter": vals.get("chapter"),
                    "chapters": vals.get("chapters"),
                }
                self._watch_stall(path, pos, self.now)
            time.sleep(1.0)
