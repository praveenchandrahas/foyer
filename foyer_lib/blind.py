"""Blind tests on real scenes: one of your scenes, played under two settings of the rig in an order only Foyer knows, and
you say which you preferred. The order is kept here and shown only when the test is over; each test goes, dated, into
blind.jsonl in the data folder, with a row for the SDHT status page.

The settings are switched through theater-ctld like any other switch, and Foyer never answers its confirm question. That
question comes when a switch would bring a second of silence or louder sound while something plays, so Foyer makes every
switch with the player closed, when there is nothing to ask about; a test stops if the question comes anyway (another app
is playing). Each playing starts the player afresh at the scene, after the same gap whether a switch happened or not, so
the gap gives nothing away.

The other giveaway is loudness (EQ off is louder than EQ on). Foyer reads theater-ctld's levels during each playing and,
from the second round on, lowers mpv's volume for the louder setting by the difference measured on the same scene. The
first round can't be matched, and the result says which rounds were. While a test runs, nothing is written into the film's
score: its playings are under settings the score doesn't keep."""
import json
import math
import os
import queue
import random
import threading
import time

from . import playback

EQ = ("on", "off")
FLAVOURS = {"bed": ("subtle", "balanced", "wide"), "stereo": ("voice", "balanced", "wide")}
GAP_S = 4.0                    # from closing the player to starting it again, switch or no switch
SETTLE_S = 6.0                 # how long theater-ctld may take to see that the player has gone
MATCH_MIN_DB = 0.3             # a smaller difference is left alone
MATCH_MAX_DB = 12.0            # a larger one isn't believed: something else changed
MIN_FRAMES = 20                # level frames a playing needs before its level counts (one second at 20 a second)
LOAD_S = 90                    # how long a playing may take to start before the test gives up on it
MAX_LEN_S = 300


class Refused(ValueError):
    """The test can't go on; the message is for the owner."""


def setting_of(spec):
    """{"kind": "eq"} or {"kind": "flavour", "which": "bed", "a": ..., "b": ...} -> (key, a, b, labels). Raises ValueError."""
    kind = (spec or {}).get("kind")
    if kind == "eq":
        return "eq", "on", "off", {"a": "EQ on", "b": "EQ off", "what": "EQ on vs EQ off"}
    if kind == "flavour":
        which, a, b = spec.get("which"), spec.get("a"), spec.get("b")
        if which not in FLAVOURS or a not in FLAVOURS[which] or b not in FLAVOURS[which] or a == b:
            raise ValueError("a flavour test compares two different flavours of bed or stereo")
        return f"flavour:{which}", a, b, {"a": f"{which} {a}", "b": f"{which} {b}", "what": f"{which} flavour {a} vs {b}"}
    raise ValueError("a blind test compares EQ on and off, or two flavours")


def request(key, value):
    if key == "eq":
        return {"action": "eq", "value": value}
    return {"action": "flavour", "kind": key.split(":", 1)[1], "value": value}


def current(key, st):
    if key == "eq":
        return (st.get("eq") or {}).get("switch")
    return ((st.get("dsp") or {}).get("flavours") or {}).get(key.split(":", 1)[1])


def two_sided_p(k, n):
    """The chance of a split at least this uneven from coin flips (k of n either way)."""
    if n == 0:
        return 1.0
    m = max(k, n - k)
    tail = sum(math.comb(n, i) for i in range(m, n + 1)) / 2 ** n
    return min(1.0, 2 * tail) if m * 2 != n else 1.0


def vol_for(db_down, base):
    """mpv's volume that lowers the sound by db_down from `base` (mpv's volume is cubic: 60 log10 of the ratio)."""
    return round(base * 10 ** (-db_down / 60), 1)


def _power_db(rms):
    vs = [v for v in rms if isinstance(v, (int, float))]
    return 10 * math.log10(sum(10 ** (v / 10) for v in vs)) if vs else None


class BlindTests:
    def __init__(self, cat):
        self.cat, self.cfg = cat, cat.cfg
        self.log = os.path.join(cat.cfg["data_dir"], "blind.jsonl")
        self.t = None                       # the test on now (or the last one, until another starts)
        self.lock = threading.Lock()
        self.q = queue.Queue()
        self._worker = None
        self.sleep = time.sleep             # tests replace these
        self.clock = time.time
        self.rng = random.SystemRandom()

    # ------------------------------------------------------------ the page's side
    def holds(self):
        """True while a test runs: the recorder writes nothing then."""
        t = self.t
        return bool(t and t["phase"] in ("starting", "playing", "pick", "switching", "stopping"))

    def view(self):
        """What the page may know: never the order until the test is over."""
        t = self.t
        if not t:
            return {"on": False}
        out = {k: t[k] for k in ("id", "tid", "sid", "film", "scene", "start", "end", "rounds", "round", "phase", "playing", "message", "what")}
        out["on"] = t["phase"] not in ("done", "stopped", "failed")
        out["picked"] = len(t["picks"])
        if not out["on"]:
            out["result"] = t.get("result")
        return out

    def start(self, tid, sid, spec, rounds=6, length=None, match=True):
        with self.lock:
            if self.holds():
                raise ValueError("a blind test is already on")
            cat = self.cat
            if not cat.rig.on():
                raise ValueError("blind tests switch the rig through theater-ctld: set rig_url in foyer.ini")
            key, a, b, labels = setting_of(spec)
            rounds = max(2, min(20, int(rounds)))
            x = next((s for s in cat.scene_list() if s["tid"] == tid and s["sid"] == sid), None)
            if not x:
                raise ValueError("no such scene")
            t, r = cat.release(x["release"])
            if not r or r.get("disc") or r.get("is3d"):
                raise ValueError("a blind test plays in the main player: this scene's copy is a disc or 3D")
            end = x.get("end") or x["pos"] + float(self.cfg.get("reel_scene") or 180)
            length = float(length) if length else end - x["pos"]
            end = x["pos"] + max(5.0, min(length, end - x["pos"], MAX_LEN_S))
            st = cat.rig.status()
            if not st.get("ok"):
                raise ValueError(st.get("why") or "theater-ctld isn't answering")
            busy = [p["name"] for p in st.get("apps") or [] if p.get("patched")]
            if busy:
                raise ValueError(f"{', '.join(busy)} is sending sound through the rig, so theater-ctld would ask before every switch: close it first")
            was = current(key, st)
            m = t.get("meta") or {}
            self.t = {"id": int(self.clock() * 1000), "tid": tid, "sid": sid, "release": r["id"], "film": m.get("title") or t.get("title"),
                      "scene": x["name"], "start": int(x["pos"]), "end": int(end), "rounds": rounds, "round": 0, "phase": "starting",
                      "playing": None, "message": "Starting", "what": labels["what"], "key": key, "a": a, "b": b, "labels": labels,
                      "was": was, "match": bool(match), "orders": [self.rng.choice((("a", "b"), ("b", "a"))) for _ in range(rounds)],
                      "picks": [], "plays": [], "level": {"a": [], "b": []}, "base_vol": None}
        self._ensure_worker()
        self.q.put(("round", self.t["id"]))
        return self.view()

    def again(self, n):
        t = self._on("pick")
        if n not in (1, 2):
            raise ValueError("1 or 2")
        self.q.put(("again", t["id"], n))
        return self.view()

    def pick(self, choice):
        """1 or 2 for the playing preferred in this round, 0 for can't tell."""
        t = self._on("pick")
        if choice not in (0, 1, 2):
            raise ValueError("1, 2 or 0")
        with self.lock:
            order = t["orders"][t["round"]]
            t["picks"].append(None if choice == 0 else order[choice - 1])
            t["round"] += 1
            last = t["round"] >= t["rounds"]
            t["phase"] = "switching"
        self.q.put(("finish" if last else "round", t["id"]))
        return self.view()

    def stop(self):
        t = self.t
        if not t or t["phase"] in ("done", "stopped", "failed"):
            return self.view()
        t["phase"] = "stopping"
        self.q.put(("stop", t["id"]))
        return self.view()

    def _on(self, phase):
        t = self.t
        if not t or t["phase"] != phase:
            raise ValueError("there's no blind test waiting for that")
        return t

    # ------------------------------------------------------------ the worker
    def _ensure_worker(self):
        if not self._worker or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._work, daemon=True)
            self._worker.start()

    def _work(self):
        while True:
            job = self.q.get()
            t = self.t
            if not t or job[1] != t["id"]:
                continue
            try:
                if job[0] == "stop":
                    self._end(t, "stopped", "Stopped. The order is shown below")
                elif t["phase"] == "stopping":
                    continue
                elif job[0] == "round":
                    t["phase"] = "playing"
                    for n in (1, 2):
                        if not self._play(t, n):
                            break
                    else:
                        t.update(phase="pick", playing=None, message=f"Round {t['round'] + 1} of {t['rounds']}: which did you prefer?")
                elif job[0] == "again":
                    t["phase"] = "playing"
                    if self._play(t, job[2], again=True):
                        t.update(phase="pick", playing=None, message=f"Round {t['round'] + 1} of {t['rounds']}: which did you prefer?")
                elif job[0] == "finish":
                    self._end(t, "done", "Done")
            except Refused as e:
                self._end(t, "failed", str(e))
            except Exception as e:                # a test must never take Foyer down
                self._end(t, "failed", f"The test stopped: {type(e).__name__}")

    def _play(self, t, n, again=False):
        """One playing: close the player, switch (or not), wait out the gap, play the scene. False when the test was stopped."""
        cat, side = self.cat, t["orders"][t["round"]][n - 1]
        t.update(playing=n, message=f"Round {t['round'] + 1} of {t['rounds']}: playing {n}{' again' if again else ''}")
        began = self.clock()
        self._close_player()
        self._wait_rig_quiet()
        code, body = cat.rig.act(request(t["key"], t[side]))
        if code == 409:
            raise Refused(f"theater-ctld asked first (\"{body.get('message') or 'confirm'}\"). Foyer doesn't answer that for you, so the test stopped")
        if code != 200:
            raise Refused(f"theater-ctld didn't switch: {body.get('error') or code}")
        left = GAP_S - (self.clock() - began)
        if left > 0:
            self.sleep(left)
        if t["phase"] == "stopping":
            return False
        vol = self._volume(t, side)
        t["plays"].append({"round": t["round"], "n": n, "side": side, "vol": vol, "level": None})
        frames = self._run_scene(t, vol)
        db = _mean_db(frames)
        if db is not None and len(frames) >= MIN_FRAMES:
            base = t["base_vol"] or 100.0
            t["level"][side].append(db + (60 * math.log10(base / vol) if vol else 0.0))   # as it would be at the base volume
            t["plays"][-1]["level"] = round(db, 1)
        return t["phase"] != "stopping"

    def _volume(self, t, side):
        """mpv's volume for this playing, or None to leave it as it starts. Once both settings have been measured on the scene
        and differ by more than MATCH_MIN_DB, the louder one is lowered by the difference and the other plays at the volume
        the first playing had, both set explicitly."""
        la, lb = t["level"]["a"], t["level"]["b"]
        if not t["match"] or not la or not lb or not t["base_vol"]:
            return None
        diff = sum(la) / len(la) - sum(lb) / len(lb)
        if not MATCH_MIN_DB <= abs(diff) <= MATCH_MAX_DB:
            return None
        return vol_for(abs(diff), t["base_vol"]) if side == ("a" if diff > 0 else "b") else t["base_vol"]

    def _run_scene(self, t, vol):
        """Start the player at the scene and wait for its end, reading the levels meanwhile. The level frames (power dB)."""
        cat = self.cat
        title, r = cat.release(t["release"])
        p = playback.Plan(title=title, release=r, source=r["path"], begin=t["start"], end=t["end"], aid=r.get("play_aid"))
        args = ["--force-window=yes"] + playback.film_options(p) + ([f"--volume={vol:g}"] if vol else []) + [r["path"]]
        frames, done = [], threading.Event()
        reader = threading.Thread(target=self._levels, args=(t, frames, done), daemon=True)
        cat.player.launch(args, r["path"], {"id": title["id"], "sample": True, "reel": True, "blind": True}, reel=[r["path"]])
        reader.start()
        began, seen = self.clock(), False
        try:
            while self.clock() - began < LOAD_S + (t["end"] - t["start"]):
                if t["phase"] == "stopping":
                    break
                now = cat.player.now or {}
                if now.get("playing") and now.get("path") == r["path"]:
                    seen = True
                    if t["base_vol"] is None and vol is None and isinstance(now.get("volume"), (int, float)):
                        t["base_vol"] = float(now["volume"])
                    if (now.get("pos") or 0) >= t["end"] - 1.0:
                        break
                elif seen and not cat.player.running():
                    break                              # it ended, or the owner closed it
                self.sleep(0.25)
        finally:
            done.set()
        self._close_player()
        return frames

    def _levels(self, t, frames, done):
        """Level frames from theater-ctld while the scene plays (only those taken inside the scene's times)."""
        g = None
        try:
            g = self.cat.rig.levels()
            buf = b""
            for chunk in g:
                if done.is_set():
                    return
                buf += chunk
                *events, buf = buf.split(b"\n\n")
                for ev in events:
                    data = b"".join(ln[5:].strip() for ln in ev.split(b"\n") if ln.startswith(b"data:"))
                    try:
                        j = json.loads(data) if data else None
                    except ValueError:
                        continue
                    now = self.cat.player.now or {}
                    if isinstance(j, dict) and isinstance(j.get("rms"), list) and now.get("playing") and not now.get("paused") \
                            and t["start"] <= (now.get("pos") or -1) <= t["end"]:
                        db = _power_db(j["rms"])
                        if db is not None:
                            frames.append(db)
        except Exception:
            return                                     # no levels: the playing just isn't matched
        finally:
            if g is not None:
                g.close()

    def _close_player(self):
        p = self.cat.player
        if p.running():
            p.command(["quit"])
            for _ in range(40):
                if not p.running():
                    break
                self.sleep(0.1)

    def _wait_rig_quiet(self):
        """Until theater-ctld no longer sees the player (so a switch isn't 'while playing'), for SETTLE_S at most."""
        end = self.clock() + SETTLE_S
        while self.clock() < end:
            st = self.cat.rig.status()
            if st.get("ok") and not (st.get("mpv") or {}).get("playing"):
                return
            self.sleep(0.3)

    def _end(self, t, how, msg):
        """Put the setting back as it was before the test (the player is closed, so nothing is asked), reveal, write it down."""
        self._close_player()
        back = None
        if t.get("was") in (EQ if t["key"] == "eq" else FLAVOURS[t["key"].split(":", 1)[1]]):
            self._wait_rig_quiet()
            code, body = self.cat.rig.act(request(t["key"], t["was"]))
            back = code == 200
        t["result"] = result = summarise(t, how, back)
        t.update(phase=how, playing=None, message=msg if how != "done" else "Done: here's what you picked")
        if t["picks"] or how == "done":
            try:
                os.makedirs(os.path.dirname(self.log), exist_ok=True)
                with open(self.log, "a") as f:
                    f.write(json.dumps(result, separators=(",", ":")) + "\n")
            except OSError as e:
                result["unsaved"] = str(e)

    def history(self, n=30):
        try:
            with open(self.log) as f:
                rows = [json.loads(x) for x in f if x.strip()]
        except (OSError, ValueError):
            return []
        return rows[-n:][::-1]


def _mean_db(frames):
    if not frames:
        return None
    return 10 * math.log10(sum(10 ** (v / 10) for v in frames) / len(frames))


def summarise(t, how, restored):
    """The dated record of a test: what was compared, each round's order and pick, the tally, and a status-page row."""
    lab = t["labels"]
    rounds = []
    for i, order in enumerate(t["orders"][:len(t["picks"])]):
        plays = [p for p in t["plays"] if p["round"] == i]
        rounds.append({"order": [lab[s] for s in order], "pick": lab[t["picks"][i]] if t["picks"][i] else None,
                       "matched": any(p["vol"] for p in plays),
                       "vol": {lab[p["side"]]: p["vol"] for p in plays if p["vol"]}})
    na, nb = t["picks"].count("a"), t["picks"].count("b")
    unsure = sum(1 for p in t["picks"] if p is None)
    p = two_sided_p(na, na + nb)
    matched = [i + 1 for i, r in enumerate(rounds) if r["matched"]]
    la, lb = t["level"]["a"], t["level"]["b"]
    diff = (sum(la) / len(la) - sum(lb) / len(lb)) if la and lb else None
    when = time.strftime("%Y-%m-%d", time.localtime(t["id"] / 1000))
    span = f"{playback_clock(t['start'])}–{playback_clock(t['end'])}"
    if diff is None:
        lv = "levels not matched (theater-ctld gave no levels)" if t["match"] else "levels not matched (turned off)"
    elif not matched:
        lv = f"measured difference {diff:+.1f} dB ({lab['a']} against {lab['b']}), not matched"
    else:
        lv = f"levels matched by mpv volume in round{'s' if len(matched) > 1 else ''} {', '.join(map(str, matched))} ({lab['a']} measured {diff:+.1f} dB against {lab['b']})"
    tally = f"{lab['a']} preferred {na}, {lab['b']} {nb}" + (f", can't tell {unsure}" if unsure else "")
    claim = f"Blind preference: {lab['what']}"
    evidence = (f"{when}, Foyer blind test, {t['film']} \"{t['scene']}\" ({span}), {len(rounds)} round{'s' if len(rounds) != 1 else ''}"
                f"{'' if how == 'done' else ' (stopped early)'}; {lv}: {tally}")
    level = f"Listening, blind ({max(na, nb)} of {na + nb}, p = {p:.2f})" if na + nb else "Listening, blind (no picks)"
    return {"v": 1, "at": when, "time": int(t["id"] / 1000), "status": how, "film": t["film"], "tid": t["tid"], "scene": t["scene"],
            "start": t["start"], "end": t["end"], "what": lab["what"], "a": lab["a"], "b": lab["b"], "rounds": rounds,
            "a_picked": na, "b_picked": nb, "unsure": unsure, "p": round(p, 3), "level_diff_db": None if diff is None else round(diff, 1),
            "restored": restored, "row": f"| {claim} | {evidence} | {level} |"}


def playback_clock(s):
    from .player import clock
    return clock(s)
