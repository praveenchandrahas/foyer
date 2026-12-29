"""Where was that: a listening game through Spatial-Lab. Spatial-Lab plays a burst of pink noise from somewhere in the
room; you click on a dome where you heard it; Foyer shows where it was and how far you were off. Over many rounds that
becomes a map of where this room places sounds well and where it doesn't (both ceiling speakers are ahead of the seat, so
a sound overhead or behind is made from the ceiling pair and the surrounds).

Foyer drives Spatial-Lab's engine over the same socket its own page uses, as a page would, and keeps every safeguard the
lab has, adding its own on top:

- the level is Spatial-Lab's own (its master level, capped by the ceiling in its own config): Foyer never sends either;
- Spatial-Lab unmutes only when a game starts, and fades in over its own time while every speaker is still muted, so the
  first sound is the first burst; between bursts every speaker is muted (Spatial-Lab ramps the gain over a block);
- Foyer sends Spatial-Lab's heartbeat only while Foyer's page is answering: if the page goes quiet for PAGE_S, Foyer mutes
  the lab and ends the game, and if Foyer itself stops, the socket closes and the lab's own watchdog and "last page
  closed" rule mute it;
- Stop or Esc on the page mutes at once; so does the player opening (both play through the same speakers), and the lab
  saying it muted (its panic button or its own watchdog) ends the game;
- at the end, what Foyer changed (the mode, the source, the bursts, the speaker mutes, the position) is put back as it was.

Results go, dated, into where.jsonl in the data folder."""
import json
import math
import os
import random
import threading
import time

from .wsclient import Ws, WsError

PAGE_S = 4.0                        # the page's polls stop for this long: the game ends, muted
HB_S = 1.0
PLAY_S = 2.4                        # how long a sound plays: bursts of BURST_ON / BURST_OFF ms
BURST_ON, BURST_OFF = 250, 150
SETTLE_S = 0.25                     # muted while the position moves (the lab glides over 30 ms)
FADE_WAIT_S = 3.3                   # the lab's own fade-in, while every speaker is still muted
SOUND_R = 1.6                       # metres from the seat, or less where a wall is closer
REPLAYS = 2
ROUNDS = (8, 12, 16)
EL_GRID = (0, 25, 50, 75)
AZ_STEP = 30


def unit(az, el):
    """Spatial-Lab's frame (x right, y front, z up) for a direction: azimuth positive to the left, elevation up, degrees."""
    a, e = math.radians(az), math.radians(el)
    return (-math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e))


def angle(az1, el1, az2, el2):
    """Degrees between two directions."""
    u, v = unit(az1, el1), unit(az2, el2)
    return round(math.degrees(math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(u, v)))))), 1)


def mirrored(az1, az2, tol=30):
    """A front-back confusion: one azimuth is the other reflected across the left-right line."""
    d = ((180 - az1) - az2 + 540) % 360 - 180
    return abs(d) <= tol and abs(((az1 - az2 + 540) % 360) - 180) >= 60


def reach(d, room):
    """How far from the seat along d before Spatial-Lab's room box (its x/y/z bounds, seat at 0)."""
    best = None
    for i, k in enumerate(("x", "y", "z")):
        lo, hi = (room.get(k) or [-1.5, 1.5])[:2]
        if abs(d[i]) < 1e-9:
            continue
        t = (hi if d[i] > 0 else lo) / d[i]
        if t > 0 and (best is None or t < best):
            best = t
    return best or SOUND_R


def targets(n, rnd):
    """n directions spread over the hemisphere, each jittered a little: no two the same."""
    grid = [(az, el) for el in EL_GRID for az in range(-180 + AZ_STEP, 181, AZ_STEP) if not (el == 75 and az % 90)]
    rnd.shuffle(grid)
    out = []
    for az, el in grid[:n]:
        az = ((az + rnd.uniform(-10, 10) + 180) % 360) - 180
        el = max(0.0, min(85.0, el + rnd.uniform(-6, 6)))
        out.append((round(az, 1), round(el, 1)))
    return out


SECTORS = [("front", -30, 30), ("front left", 30, 75), ("left", 75, 120), ("back left", 120, 165), ("back", 165, -165),
           ("back right", -165, -120), ("right", -120, -75), ("front right", -75, -30)]


def sector(az):
    for name, a, b in SECTORS:
        if (a <= az < b) if a < b else (az >= a or az < b):
            return name
    return "front"


def summary(rounds):
    errs = [r["err"] for r in rounds if r.get("err") is not None]
    if not errs:
        return None
    return {"n": len(errs), "mean": round(sum(errs) / len(errs), 1), "median": sorted(errs)[len(errs) // 2],
            "front_back": sum(1 for r in rounds if r.get("flip")), "within_20": sum(1 for e in errs if e <= 20)}


def heat(sessions):
    """Every answer so far, by where the sound was: {"cells": [{"sector", "high", "n", "mean"}], "n"}; high = 40° up or more."""
    cells = {}
    n = 0
    for s in sessions:
        for r in s.get("rounds") or []:
            if r.get("err") is None:
                continue
            k = (sector(r["az"]), r["el"] >= 40)
            c = cells.setdefault(k, [0, 0.0])
            c[0] += 1
            c[1] += r["err"]
            n += 1
    return {"n": n, "cells": [{"sector": k[0], "high": k[1], "n": c[0], "mean": round(c[1] / c[0], 1)} for k, c in sorted(cells.items())]}


class Game:
    def __init__(self, cat):
        self.cat = cat
        self.lock = threading.RLock()
        self.ws = None
        self.state = "idle"                 # idle, starting, playing, listening (waiting for the answer), shown, over
        self.why = None
        self.rounds, self.n, self.goal = [], 0, 0
        self.seen = 0.0
        self.saved = None                   # what Foyer changed in the lab, as it was
        self.room = None
        self.snap = {}
        self.rnd = random.Random()
        self.gen = 0
        self.names, self.lab, self.live = [], None, False

    # ------------------------------------------------------------ the lab
    def _lab_names(self, layout):
        return [s["name"] for s in (layout.get("speakers") or []) if s.get("role") != "sub" and s.get("pos") is not None]

    def _connect(self):
        lab = self.cat.lab
        ws = Ws("127.0.0.1", lab.port, "/ws", origin=f"http://127.0.0.1:{lab.port}")
        try:
            init = json.loads(ws.recv())
        except (WsError, ValueError):
            ws.close()
            raise WsError("Spatial-Lab didn't say hello")
        if init.get("t") != "init":
            ws.close()
            raise WsError("that isn't Spatial-Lab answering")
        return ws, init

    def _mute_all(self, on):
        self.ws.send({"t": "set", "patch": {"spk": {n: {"mute": bool(on)} for n in self.names}}})

    def _reader(self, ws, gen):
        """Reads the lab's messages (25 a second) so it never waits on Foyer, and ends the game if the lab mutes itself."""
        while True:
            try:
                d = json.loads(ws.recv())
            except (WsError, OSError, ValueError):
                with self.lock:
                    if self.gen == gen and self.state not in ("idle", "over"):
                        self._end("Spatial-Lab closed the connection", restore=False)
                return
            if d.get("t") == "tick":
                s = d.get("s") or {}
                self.snap = s
                with self.lock:
                    if self.gen != gen:
                        return
                    if not s.get("muted"):
                        self.live = True            # the lab has taken the unmute: from now on, a mute is someone else's
                    elif self.live and self.state in ("playing", "listening", "shown"):
                        self._end(f"Spatial-Lab muted itself ({s.get('mute_reason') or 'muted'})")

    def _beat(self, gen):
        while True:
            time.sleep(HB_S)
            with self.lock:
                if self.gen != gen or self.state in ("idle", "over"):
                    return
                if time.time() - self.seen > PAGE_S:
                    self._end("Foyer's page stopped answering, so the lab was muted")
                    return
                if self.cat.player.running():
                    self._end("the player opened, so the lab was muted")
                    return
                try:
                    self.ws.send({"t": "hb"})
                except (WsError, OSError):
                    self._end("Spatial-Lab stopped answering", restore=False)
                    return

    # ------------------------------------------------------------ the game
    def touch(self):
        self.seen = time.time()

    def start(self, n):
        n = int(n)
        if n not in ROUNDS:
            raise ValueError(f"rounds must be one of {', '.join(map(str, ROUNDS))}")
        with self.lock:
            if self.state in ("starting", "playing", "listening", "shown"):
                raise ValueError("a game is already on")
            st = self.cat.lab.status()
            if not st.get("on"):
                raise ValueError("Spatial-Lab isn't set up (lab_url in foyer.ini)")
            if not st.get("running"):
                raise ValueError("Spatial-Lab isn't running: start it from the room page first")
            if self.cat.player.running():
                raise ValueError("The player is open. The game plays through the same speakers, so stop the film first")
            self.touch()
            try:
                ws, init = self._connect()
            except (WsError, OSError) as e:
                raise ValueError(f"Spatial-Lab couldn't be reached ({e})")
            self.gen += 1
            gen = self.gen
            self.ws, self.state, self.why, self.live = ws, "starting", None, False
            lay = init.get("layout") or {}
            self.room = lay.get("room") or {}
            self.names = self._lab_names(lay)
            p = ((init.get("snap") or {}).get("params")) or {}
            self.saved = {"patch": {k: p[k] for k in ("mode", "law", "src", "burst_on_ms", "burst_off_ms", "spread_deg") if k in p},
                          "spk": {n: {"mute": bool((p.get("spk") or {}).get(n, {}).get("mute"))} for n in self.names},
                          "pos": (init.get("snap") or {}).get("pos"), "muted": bool((init.get("snap") or {}).get("muted", True))}
            self.lab = {"layout": lay.get("name"), "backend": init.get("backend"), "route": ((init.get("out") or {}).get("route")),
                        "ceiling_db": ((init.get("cfg") or {}).get("ceiling_db")), "level_db": p.get("master_db")}
            self.rounds = [{"az": az, "el": el, "replays": 0} for az, el in targets(n, self.rnd)]
            self.n, self.goal = 0, n
            threading.Thread(target=self._reader, args=(ws, gen), daemon=True).start()
            threading.Thread(target=self._beat, args=(gen,), daemon=True).start()
            try:
                self._mute_all(True)
                ws.send({"t": "set", "patch": {"mode": "object", "law": "vbap", "src": "pink", "burst_on_ms": BURST_ON, "burst_off_ms": BURST_OFF,
                                               "spread_deg": 0}})
                ws.send({"t": "cmd", "c": "stop_motion"})
                ws.send({"t": "cmd", "c": "unmute"})
            except (WsError, OSError) as e:
                self._end(f"Spatial-Lab stopped answering ({e})", restore=False)
                raise ValueError(self.why)
        fade = (init.get("cfg") or {}).get("fade_in_s")
        wait = max(FADE_WAIT_S, float(fade) + 0.3) if isinstance(fade, (int, float)) else FADE_WAIT_S
        out = self.view()
        threading.Thread(target=self._sound, args=(gen, wait), daemon=True).start()
        return out

    def _sound(self, gen, wait=0.0):
        """Play the current round's sound: muted while it moves there, then PLAY_S of bursts, then muted again."""
        with self.lock:
            if self.gen != gen or self.state in ("idle", "over"):
                return
            self.state = "playing"
            r = self.rounds[self.n]
            d = unit(r["az"], r["el"])
            dist = min(SOUND_R, 0.92 * reach(d, self.room))
            pos = [round(v * dist, 3) for v in d]
            try:
                self._mute_all(True)
                self.ws.send({"t": "pos", "p": pos})
            except (WsError, OSError):
                self._end("Spatial-Lab stopped answering", restore=False)
                return
        time.sleep(wait + SETTLE_S)
        with self.lock:
            if self.gen != gen or self.state != "playing":
                return
            try:
                self._mute_all(False)
            except (WsError, OSError):
                self._end("Spatial-Lab stopped answering", restore=False)
                return
        time.sleep(PLAY_S)
        with self.lock:
            if self.gen != gen or self.state != "playing":
                return
            try:
                self._mute_all(True)
            except (WsError, OSError):
                self._end("Spatial-Lab stopped answering", restore=False)
                return
            self.state = "listening"

    def replay(self):
        with self.lock:
            if self.state != "listening":
                raise ValueError("there's no sound to play again right now")
            r = self.rounds[self.n]
            if r["replays"] >= REPLAYS:
                raise ValueError(f"each sound plays again {REPLAYS} times at most")
            r["replays"] += 1
            gen = self.gen
            self.state = "playing"                  # at once, so a second press can't land before the sound has started
            out = self.view()
        threading.Thread(target=self._sound, args=(gen,), daemon=True).start()
        return out

    def answer(self, az, el):
        az, el = float(az), float(el)
        if not (-180 <= az <= 180 and 0 <= el <= 90):
            raise ValueError("an answer is an azimuth from -180 to 180 and an elevation from 0 to 90")
        with self.lock:
            if self.state != "listening":
                raise ValueError("there's nothing to answer right now")
            r = self.rounds[self.n]
            r.update(gaz=round(az, 1), gel=round(el, 1), err=angle(r["az"], r["el"], az, el), flip=mirrored(r["az"], az))
            self.state = "shown"
        return self.view()

    def next(self):
        with self.lock:
            if self.state != "shown":
                raise ValueError("answer this one first")
            if self.n + 1 >= self.goal:
                self._end(None)
                return self.view()
            self.n += 1
            gen = self.gen
            self.state = "playing"
            out = self.view()
        threading.Thread(target=self._sound, args=(gen,), daemon=True).start()
        return out

    def stop(self):
        with self.lock:
            if self.state in ("idle", "over"):
                return self.view()
            self._end("stopped")
        return self.view()

    def _end(self, why, restore=True):
        """Mute the lab, put back what Foyer changed, close the socket, and write the game down. Holds the lock."""
        self.gen += 1
        ws, self.ws = self.ws, None
        if ws is not None:
            try:
                ws.send({"t": "cmd", "c": "mute"})
                if restore and self.saved:
                    ws.send({"t": "set", "patch": dict(self.saved["patch"], spk=self.saved["spk"])})
                    if self.saved.get("pos"):
                        ws.send({"t": "pos", "p": self.saved["pos"]})
            except (WsError, OSError):
                pass
            ws.close()
        self.state, self.why = "over", why
        done = [r for r in self.rounds if r.get("err") is not None]
        if done:
            rec = {"at": int(time.time()), "rounds": done, "summary": summary(done), "lab": self.lab, "ended": why or "finished"}
            try:
                with open(os.path.join(self.cat.cfg["data_dir"], "where.jsonl"), "a") as f:
                    f.write(json.dumps(rec, separators=(",", ":")) + "\n")
            except OSError as e:
                print("foyer: a listening game wasn't saved:", e, flush=True)

    # ------------------------------------------------------------ what the page may know
    def view(self):
        """Never where the current sound is until it has been answered."""
        with self.lock:
            out = {"state": self.state, "why": self.why, "round": self.n + 1 if self.rounds else 0, "rounds": self.goal,
                   "choices": ROUNDS, "replays_left": None, "lab": self.lab}
            shown = [dict(r) for i, r in enumerate(self.rounds) if r.get("err") is not None]
            out["shown"] = shown
            if self.state in ("playing", "listening") and self.rounds:
                out["replays_left"] = REPLAYS - self.rounds[self.n]["replays"]
            out["summary"] = summary(shown)
            return out

    def history(self, n=12):
        out = []
        try:
            with open(os.path.join(self.cat.cfg["data_dir"], "where.jsonl")) as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            pass
        return {"games": [{k: g.get(k) for k in ("at", "summary", "ended")} for g in out[-n:]][::-1], "map": heat(out)}
