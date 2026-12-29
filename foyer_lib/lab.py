"""Spatial-Lab from Foyer: the 3D listening test bench (its own program and page, http://127.0.0.1:8780), started, watched
and stopped from the room page.

Spatial-Lab moves a test sound around the real speakers. It stays what it is: Foyer runs `spatial-lab serve`, asks its
/api/state how it is, and links to its page. Foyer sends it nothing else, so everything that keeps it safe stays with it:
it starts muted, its level ceiling is in its own config and no page can raise it, and its page holds the mute, the panic
button and the watchdog that silences it when the page goes away.

It plays through the same speakers as a film, so Foyer doesn't start it while the player is running. Foyer stops only a
Spatial-Lab it started itself (remembered in lab.pid in the cache folder, so a restarted Foyer still knows it); one
started in a terminal is shown and left alone. Only this computer's Spatial-Lab is ever asked, and server.py keeps
these routes for this computer (see local())."""
import http.client
import json
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import urllib.parse

from .player import alive

TIMEOUT_S = 2
START_WAIT_S = 8                    # how long a start waits for the page to answer
STOP_WAIT_S = 5                     # how long a stop waits before it kills


class LabError(Exception):
    pass


class Lab:
    def __init__(self, cfg, player=None):
        u = urllib.parse.urlsplit(cfg.get("lab_url") or "")
        self.host, self.port = (u.hostname, u.port or 8780) if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost") else (None, None)
        self.cmd = shlex.split(cfg.get("lab_cmd") or "spatial-lab")
        self.player = player
        self.pidfile = os.path.join(os.path.expanduser(cfg.get("cache_dir") or "~/.cache/foyer"), "lab.pid")
        self.proc = None
        self.lock = threading.Lock()

    def on(self):
        return bool(self.host and self.cmd)

    def address(self):
        return f"http://127.0.0.1:{self.port}/" if self.host else None

    def installed(self):
        return bool(self.cmd and shutil.which(self.cmd[0]))

    def _state(self):
        """Spatial-Lab's own account of itself, or None when nothing at that address answers as Spatial-Lab does."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=TIMEOUT_S)
        try:
            c.request("GET", "/api/state", headers={"Host": f"127.0.0.1:{self.port}"})      # it answers to its own name only
            r = c.getresponse()
            j = json.loads(r.read(2_000_000).decode("utf-8", "replace") or "{}")
            return j if r.status == 200 and isinstance(j, dict) and j.get("t") == "init" else None
        except (OSError, ValueError, http.client.HTTPException):
            return None
        finally:
            c.close()

    def _ours(self, pid):
        """Whether that process is a Spatial-Lab as Foyer starts one: a pid in a file can have gone to something else."""
        try:
            with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
                args = f.read().decode("utf-8", "replace").split("\0")
        except (OSError, ValueError, TypeError):
            return False
        return alive(pid) and "serve" in args and str(self.port) in args and any(os.path.basename(self.cmd[0]) in a for a in args[:3])

    def _pid(self):
        """The pid of the Spatial-Lab Foyer started, while it lives; else None."""
        if self.proc is not None:
            if self.proc.poll() is None:
                return self.proc.pid
            self.proc = None
        try:
            with open(self.pidfile) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            return None
        if self._ours(pid):
            return pid
        self._forget()
        return None

    def _forget(self):
        try:
            os.remove(self.pidfile)
        except OSError:
            pass

    def status(self):
        if not self.on():
            return {"on": False}
        out = {"on": True, "installed": self.installed(), "command": self.cmd[0], "page": self.address(), "running": False, "ours": False,
               "playing": bool(self.player and self.player.running())}
        st, pid = self._state(), self._pid()
        if st:
            o, snap = st.get("out") if isinstance(st.get("out"), dict) else {}, st.get("snap") if isinstance(st.get("snap"), dict) else {}
            c, lay = st.get("cfg") if isinstance(st.get("cfg"), dict) else {}, st.get("layout") if isinstance(st.get("layout"), dict) else {}
            ceiling = c.get("ceiling_db", snap.get("ceiling_db"))
            out.update(running=True, ours=pid is not None, backend=str(st.get("backend") or "")[:40], route=str(o.get("route") or "")[:40],
                       muted=bool(snap.get("muted", True)), ceiling_db=ceiling if isinstance(ceiling, (int, float)) else None,
                       layout=str(lay.get("name") or "")[:80],
                       warnings=[str(w)[:200] for w in (o.get("warnings") if isinstance(o.get("warnings"), list) else [])[:6]])
        elif pid is not None:
            out["starting"] = True                  # the process is there and its page doesn't answer yet
        return out

    def start(self):
        with self.lock:
            if not self.on():
                raise LabError("lab_url is empty in foyer.ini")
            if self._state():
                raise LabError("Spatial-Lab is already running")
            if not self.installed():
                raise LabError(f"`{self.cmd[0]}` wasn't found on this computer (lab_cmd in foyer.ini says where Spatial-Lab is)")
            if self.player and self.player.running():
                raise LabError("The player is open. Spatial-Lab plays through the same speakers, so stop the film first")
            with tempfile.TemporaryFile() as err:
                try:
                    self.proc = subprocess.Popen(self.cmd + ["serve", "--port", str(self.port)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                 stderr=err, start_new_session=True)
                except OSError as e:
                    raise LabError(f"Spatial-Lab couldn't be started ({e.strerror or type(e).__name__})")
                try:
                    with open(self.pidfile, "w") as f:
                        f.write(str(self.proc.pid))
                except OSError:
                    pass                            # then only this run of Foyer can stop it
                until = time.time() + START_WAIT_S
                while time.time() < until:
                    if self.proc.poll() is not None:        # it gave up: say what it said (no sink, a port in use, a bad layout)
                        err.seek(0)
                        said = [ln.strip() for ln in err.read(20_000).decode("utf-8", "replace").splitlines() if ln.strip()]
                        self.proc = None
                        self._forget()
                        raise LabError("Spatial-Lab stopped as it started" + (f": {said[-1][:300]}" if said else ""))
                    if self._state():
                        break
                    time.sleep(0.2)
        return self.status()

    def stop(self):
        with self.lock:
            pid = self._pid()
            if pid is None:
                raise LabError("This Spatial-Lab wasn't started from Foyer, so Foyer leaves it alone: stop it where it was started"
                               if self._state() else "Spatial-Lab isn't running")
            try:
                os.kill(pid, signal.SIGTERM)        # it mutes and closes its output on the way out
            except OSError:
                pass
            until = time.time() + STOP_WAIT_S
            while time.time() < until and self._gone(pid) is False:
                time.sleep(0.1)
            if self._gone(pid) is False:
                try:
                    os.killpg(pid, signal.SIGKILL) if os.getpgid(pid) == pid else os.kill(pid, signal.SIGKILL)      # with its pw-cat
                except OSError:
                    pass
                if self.proc is not None:
                    try:
                        self.proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
            self.proc = None
            self._forget()
        return self.status()

    def _gone(self, pid):
        if self.proc is not None and self.proc.pid == pid:
            return self.proc.poll() is not None
        return not alive(pid)
