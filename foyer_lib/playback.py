"""Pressing Play: plan() decides what plays (which copy, from where, read how, in 2D or 3D, with which track and intro),
options() turns that plan into the player's command line, and play() does both and starts it. Meanwhile progress() tells the
page what is going on: each stage is reported as it begins, and "playing" only once the player shows the film."""
import concurrent.futures
import contextlib
import dataclasses
import os
import random
import re
import threading
import time
import urllib.parse

from . import fingerprint, programme, score, tour, webdav
from .player import clock
from .store import is_moment

BACK_S = 5                          # how far back a film goes on after it broke off
GIVE_UP_S = 3600                    # how long a copy that failed midway is passed over
REMEMBER_S = 600                    # how long a file counts as readable, or not, before it is tried again


class CantPlay(ValueError):
    """Nothing can be played; the message is for the viewer."""


@dataclasses.dataclass
class Plan:
    title: dict
    release: dict                   # the copy that plays
    source: str                     # what the player opens: the copy's path, or Foyer's own address for it over WebDAV
    begin: float = None             # seconds in, or None for the start
    end: float = None               # where it stops, in a reel; None plays on
    three: bool = False
    flatten: bool = False           # a 3D copy, shown flat
    aid: int = None                 # audio track; None leaves the player's choice
    intro: str = None               # the intro film's path
    note: str = None                # what to tell the viewer


def first(rels, want):
    return next((r for r in rels if want(r)), None)


def film_options(p):
    """What is meant for this file alone: its track and subtitles, where it starts and stops, how a relayed one reconnects."""
    r, lang = p.release, (p.title.get("meta") or {}).get("lang")
    film = []
    if r.get("disc"):
        return film
    if p.aid:
        film.append(f"--aid={int(p.aid)}")
    if lang and lang != "en":
        eng = first(r.get("subs") or [], lambda s: s["lang"] in ("eng", "en") and not s.get("forced"))
        film.append(f"--sid={eng['sid']}" if eng else "--slang=eng,en")
    if p.begin is not None:
        film.append(f"--start={max(0, int(p.begin))}")
    if p.end is not None:
        film.append(f"--end={max(1, int(p.end))}")
    if p.source != r["path"]:                       # if Foyer restarts mid-film, the player waits and reconnects
        film.append(webdav.RECONNECT)
    return film


def options(p):
    """The player's arguments for a plan. With an intro, what is meant for the film alone goes inside --{ --}."""
    r = p.release
    args, film = ["--force-window=yes"], film_options(p)
    if p.three:
        args.append("--3d")
    elif p.flatten:
        args.append("--2d")
    if p.begin is not None and r.get("disc"):
        args += ["--start-sec", str(max(0, int(p.begin)))]       # the 3D player's own option
    if p.intro:
        return args + [p.intro, "--{"] + film + [p.source, "--}"]
    return args + film + [p.source]


def sound_kind(r, aid=None):
    """How a sound processor that picks its profile by format would take this copy's track: "film" (an object mix, or more
    than 5.1: played as it is), "bed" (5.1), "stereo", or None while its tracks haven't been read."""
    tracks = r.get("tracks") or []
    t = first(tracks, lambda t: t["aid"] == aid) if aid else None
    t = t or first(tracks, lambda t: t.get("default")) or (tracks[0] if tracks else None)
    if not t:
        return None
    d = t.get("desc") or ""
    if "Atmos" in d or "DTS:X" in d:
        return "film"
    return "stereo" if d.endswith((" 2.0", " 1.0")) else "bed" if d.endswith(" 5.1") else "film"


class Playback:
    def __init__(self, cat):
        self.cat, self.cfg = cat, cat.cfg
        self._read = {}                             # path -> (unreadable, checked at)
        self._job = None                            # the last thing asked for, as progress() reports it
        self._on = {}                               # what play() started last: the path, over WebDAV or not, 3D or not
        self._gave_up = {}                          # (path, over WebDAV) -> when it failed midway
        self._mine = threading.local()              # and this thread's own, which a newer one may have replaced

    def play(self, tid, release=None, start="resume", mode=None, aid=None, season=None, episode=None, intro=True, at=None, job=None):
        with self.job(job):
            p = self.plan(tid, release, start, mode, aid, season, episode, intro, at)
            self.tell(0.55, "Starting the 3D player; the projector switches to 3D" if p.three else "Starting the player")
            cmd = self.cat.player.launch(options(p), p.release["path"], {"id": tid, "sample": at is not None})
            self._on = {"path": p.release["path"], "relayed": p.source != p.release["path"], "three": p.three, "sample": at is not None}
            self.launched(p.begin, p.note)
        return {"release": p.release["id"], "cmd": cmd[1:], "intro": bool(p.intro), "note": p.note}

    def go_on(self, same=False, at=None, job=None):
        """The film that is on, or was, stopped arriving: go on a few seconds earlier, in 2D over WebDAV if it came from the mount,
        else from the next copy that reads; or, with `same`, try that very copy again. `at` names the trouble the page showed."""
        with self.job(job):
            bad = self.cat.player.trouble
            if not bad or (at is not None and abs(at - bad["at"]) > 0.01):
                raise CantPlay("That film is no longer waiting; press Resume on its page")
            info = self.cat.by_path.get(bad["path"]) or {}
            t, r = self.cat.release(info.get("release"))
            if not r:
                raise CantPlay("This one isn't in the library, so there is no other copy to go on with")
            was = self._on if self._on.get("path") == bad["path"] else {}
            relayed, three, now = was.get("relayed", False), was.get("three", bool(r.get("is3d"))), time.time()
            pos = max(0.0, float(bad["pos"]) - BACK_S)
            if same:
                pick, over, when = r, relayed, pos
            else:
                self._gave_up[(r["path"], relayed)] = now
                pick, over, when = self._next_copy(t, r, pos, three)
            p = Plan(title=t, release=pick, source=self.relay_url(pick) if over else pick["path"], begin=float(when), three=three,
                     flatten=bool(pick.get("is3d")) and not three, aid=bad.get("aid") if pick is r else pick.get("play_aid"),
                     note=None if same else "The same file, over WebDAV" if pick is r else f"Now playing {pick['name']}")
            self.tell(0.55, "Starting the player")
            sample = was.get("sample", False) and self.cat.store.sampling(r["path"])
            cmd = self.cat.player.launch(options(p), pick["path"], {"id": t["id"], "sample": sample})
            self._on = {"path": pick["path"], "relayed": over, "three": three, "sample": sample}
            self.launched(p.begin, p.note)
        return {"release": pick["id"], "cmd": cmd[1:], "note": p.note}

    # ------------------------------------------------------------ a reel
    def reel(self, job=None):
        """The reel's scenes and clips, one after another in one run of the player: each scene from its start to its end.
        Nothing of it is taken for your place in a film."""
        with self.job(job):
            self.tell(0.15, "Checking that the reel's files can be read")
            parts, out = self.reel_parts()
            if not parts:
                raise CantPlay("Nothing in the reel can be played right now" if out else "The reel is empty: add scenes or clips with the ＋ on their cards")
            args = ["--force-window=yes"]
            for p in parts:
                args += ["--{"] + film_options(p) + [p.source, "--}"]
            head, paths = parts[0], list(dict.fromkeys(p.release["path"] for p in parts))
            self.tell(0.55, "Starting the player")
            cmd = self.cat.player.launch(args, head.release["path"], {"id": head.title["id"], "sample": True, "reel": True}, reel=paths)
            self._on = {"path": head.release["path"], "relayed": head.source != head.release["path"], "three": False, "sample": True}
            kinds = [k for k in (sound_kind(p.release, p.aid) for p in parts) if k]       # of the copies whose tracks are known
            turns = sum(a != b for a, b in zip(kinds, kinds[1:]))
            note = "; ".join(x for x in (
                f"{len(parts)} in the reel",
                f"{out} left out (unreadable, or on a 3D copy or a disc)" if out else "",
                f"the sound format changes {'' if len(kinds) == len(parts) else 'at least '}{turns} time{'s' if turns != 1 else ''} on the way, "
                "with a short gap where a sound processor switches" if turns else "") if x)
            self.launched(head.begin, note)
        return {"n": len(parts), "left_out": out, "cmd": cmd[1:], "note": note}

    def tour(self, job=None):
        """The guest tour (tour.py): its stops one after another in one run of the player, each opening with a card, and
        a caption a moment before what it is there for. Nothing of it is taken for your place in a film."""
        with self.job(job):
            self.tell(0.1, "Choosing the stops from what was measured")
            stops = tour.build(self.cat)["stops"]
            if not stops:
                raise CantPlay("There's nothing to tour yet: the stops come from Ask the library, which needs recorded showings or picture lanes")
            return self.stretches(stops, "tour", "stops", "None of the tour's films can be read right now",
                                  lambda done: tour.cues(done, lambda x: x["path"]))

    def shelf(self, name, job=None):
        """A shelf by place (scenesearch.py) as a tour: each film's best moment there, one after another, each opening
        with a card naming the place and the film."""
        with self.job(job):
            self.tell(0.1, "Gathering the shelf's moments")
            sh = next((x for x in self.cat.finder.shelves()["shelves"] if x["name"].casefold() == str(name or "").casefold()), None)
            if not sh:
                raise CantPlay(f"There's no shelf called {name!r} now")
            items = []
            for n, x in enumerate(sh["films"], 1):
                year = f" ({x['year']})" if x.get("year") else ""
                items.append(dict(x, card=f"{sh['name']}  ·  {n} of {len(sh['films'])}  ·  {x['title']}{year}"))
            return self.stretches(items, "shelf", "moments", "None of this shelf's films can be read right now")

    def follow(self, pid, job=None):
        """Follow this actor (follow.py): the reel of their stretches across the library, each with a card naming the film."""
        with self.job(job):
            self.tell(0.1, "Gathering the scenes that were found")
            got = self.cat.follow.result(pid)
            items = []
            for x in got["reel"]:
                year = f" ({x['year']})" if x.get("year") else ""
                items.append(dict(x, card=f"{got['name']}  ·  {x['title']}{year}"))
            if not items:
                raise CantPlay(f"Nothing found for {got['name'] or 'this actor'} yet")
            return self.stretches(items, "follow", "scenes", "None of these films can be read right now")

    def stretches(self, items, kind, unit, none_left, cues=None, job=None):
        """Stretches of films one after another in one run of the player: items [{"tid", "release", "start", "end", "card"}]
        (card: the message shown as each starts, or None). `cues(played)` gives the player's timed captions for the items
        that will play (each with its "path"). Nothing of it is taken for your place in a film. Called inside a job or
        with `job`."""
        with self.job(job) if job is not None else contextlib.nullcontext():
            want, by = [], {}
            for x in items:
                t, r = self.cat.release(x["release"])
                if t is None or t["id"] != x["tid"] or not r or r.get("disc") or r.get("is3d"):
                    continue
                want.append((t, r, x["start"], x["end"]))
                by[(t["id"], x["start"])] = x
            if not want:
                raise CantPlay(none_left)
            self.tell(0.3, "Checking that the films can be read")
            parts, out = self._sources(want)
            if not parts:
                raise CantPlay(none_left)
            args, played = ["--force-window=yes"], []
            for p in parts:
                x = dict(by[(p.title["id"], p.begin)], path=p.release["path"])
                played.append(x)
                card = [f"--osd-playing-msg={x['card']}", f"--osd-playing-msg-duration={tour.CARD_MS}"] if x.get("card") else []
                args += ["--{"] + film_options(p) + card + [p.source, "--}"]
            head = parts[0]
            self.tell(0.55, "Starting the player")
            cmd = self.cat.player.launch(args, head.release["path"], {"id": head.title["id"], "sample": True, "reel": True, kind: True},
                                         reel=list(dict.fromkeys(p.release["path"] for p in parts)), cues=cues(played) if cues else None)
            self._on = {"path": head.release["path"], "relayed": head.source != head.release["path"], "three": False, "sample": True}
            secs = sum(p.end - p.begin for p in parts)
            note = f"{len(parts)} {unit}, about {max(1, round(secs / 60))} minutes" + (f"; {out} left out (unreadable right now)" if out else "")
            self.launched(head.begin, note)
        return {"n": len(parts), "left_out": out, "secs": secs, "cmd": cmd[1:], "note": note}

    def programme(self, tid, job=None):
        """The reel, then the feature from its start (after your intro, if one is set), with an interval in the feature's
        longest quiet stretch near its middle when its score shows one. Scenes of the feature itself are left out of the
        reel: they would give it away. The reel's playings aren't your place in any film; the feature's are."""
        with self.job(job):
            cat = self.cat
            t = cat.titles[tid]
            if t["kind"] not in ("film", "concert"):
                raise CantPlay("A programme ends with a film or a concert")
            self.tell(0.1, "Checking that the reel's files can be read")
            parts, out = self.reel_parts()
            own = [p for p in parts if p.title["id"] == tid]
            parts = [p for p in parts if p.title["id"] != tid]
            f = self.plan(tid, start="begin", mode="2d")
            if f.release.get("disc"):
                raise CantPlay("A programme plays in the main player, and this film's copy is a disc")
            dur = f.release.get("dur") or ((t.get("meta") or {}).get("runtime") or 0) * 60
            at, how = programme.interval_at(score.load(self.cfg["data_dir"], cat.score_key(t)), dur)
            args = ["--force-window=yes"]
            for p in parts:
                args += ["--{"] + film_options(p) + [p.source, "--}"]
            if f.intro:
                args += [f.intro]
            if at:
                one = dataclasses.replace(f, begin=None, end=at)
                two = dataclasses.replace(f, begin=at, end=None)
                args += ["--{"] + film_options(one) + [f.source, "--}"]
                args += ["--{"] + film_options(two) + ["--pause=yes", "--osd-playing-msg=Interval. Press Space to go on",
                                                       "--osd-playing-msg-duration=8000", f.source, "--}"]
            else:
                args += ["--{"] + film_options(f) + [f.source, "--}"]
            head = parts[0] if parts else f
            paths = list(dict.fromkeys(p.release["path"] for p in parts))
            self.tell(0.55, "Starting the player")
            cmd = cat.player.launch(args, head.release["path"], {"id": head.title["id"], "sample": bool(parts), "reel": bool(parts),
                                                                 "programme": tid}, reel=paths)
            self._on = {"path": f.release["path"], "relayed": f.source != f.release["path"], "three": False, "sample": False}
            name = (t.get("meta") or {}).get("title") or t.get("title")
            note = "; ".join(x for x in (
                f"{len(parts)} from your reel, then {name}" if parts else f"{name}, with nothing from your reel before it",
                f"{len(own)} of the film's own scenes left out of the reel" if own else "",
                f"{out} of the reel left out (unreadable, or 3D or a disc)" if out else "",
                f"an interval at {clock(at)}, in a quiet stretch of {how['len']} s" if at else f"no interval: {how}") if x)
            self.launched(parts[0].begin if parts else f.begin, note)
        return {"n": len(parts), "interval": at, "why": None if at else how, "cmd": cmd[1:], "note": note}

    def reel_parts(self):
        """([a Plan per item that can play, in order], how many were left out). A scene plays to its end, or for `reel_scene`
        seconds when it has none; a clip plays whole. 3D copies and discs are left out: they play in a player of their own."""
        cat, default = self.cat, float(self.cfg.get("reel_scene") or 180)
        scenes = {(x["tid"], x["sid"]): x for x in cat.scene_list()}
        want, out = [], 0
        for it in cat.reel_list():
            t, x = cat.titles[it["t"]], scenes.get((it["t"], it.get("s")))
            if is_moment(it.get("s")):
                got = cat.release(it.get("r"))
                r = got[1] if got[0] is t else first(t.get("releases") or [], lambda r: not r.get("disc") and not r.get("is3d"))
                begin, end = it.get("at"), it.get("to")
            elif it.get("s"):
                r = cat.release(x["release"])[1] if x else None
                begin, end = (x["pos"], x.get("end") or x["pos"] + default) if x else (None, None)
            else:
                r, begin, end = first(t.get("releases") or [], lambda r: not r.get("disc") and not r.get("is3d")), None, None
            if not r or r.get("disc") or r.get("is3d"):
                out += 1
                continue
            want.append((t, r, begin, end))
        parts, gone = self._sources(want)
        return parts, out + gone

    def _sources(self, want):
        """([a Plan per (title, copy, begin, end) whose file can be read, as the player should open it], how many can't)."""
        out = 0
        paths = list(dict.fromkeys(r["path"] for _, r, _, _ in want))
        if paths:                                    # each file once, all of them at the same time
            with concurrent.futures.ThreadPoolExecutor(min(8, len(paths))) as ex:
                state = dict(zip(paths, ex.map(lambda p: self.mount_state(p, 8.0), paths)))
        dav, parts = self.cat.dav, []
        for t, r, begin, end in want:
            source = r["path"]
            if state[r["path"]] == "bad":
                if not (dav and dav.available(r["path"])):
                    out += 1
                    continue
                source = self.relay_url(r)
            parts.append(Plan(title=t, release=r, source=source, begin=begin, end=end, aid=r.get("play_aid")))
        return parts, out

    def _next_copy(self, t, r, pos, three):
        """(copy, over WebDAV or not, the time in it): the same file over WebDAV first, then the copies whose cut is known to match,
        then the rest, best first."""
        dav, now = self.cat.dav, time.time()

        def fresh(x, over):
            return now - self._gave_up.get((x["path"], over), 0) > GIVE_UP_S
        self.tell(0.15, "Trying the same file over WebDAV")
        if dav and not three and not r.get("disc") and fresh(r, True) and dav.available(r["path"]):
            return r, True, pos
        self.tell(0.3, "Looking for another copy, and the same moment in it")
        rels = self._episode(t, r["id"], None, None) if t["kind"] == "show" else t["releases"]
        others = [(x, self.map_time(r, pos, x)) for x in rels if x is not r and not x.get("disc") and bool(x.get("is3d")) == bool(r.get("is3d"))]
        same_cut = [m for m in others if m[1] is not None or (m[0].get("dur") and r.get("dur") and abs(float(m[0]["dur"]) - float(r["dur"])) <= 30)]
        for x, when in same_cut + [m for m in others if m not in same_cut]:
            when = when if when is not None else self.carry_time(r, pos, x)
            self._read.pop(x["path"], None)              # the mount has just failed: what it said before doesn't count
            if fresh(x, False) and self.mount_state(x["path"], 8.0) == "ok":
                return x, False, when
            if dav and not three and fresh(x, True) and dav.available(x["path"]):
                return x, True, when
        raise CantPlay("No other copy of this can be read right now")

    # ------------------------------------------------------------ what is going on, for the page
    @contextlib.contextmanager
    def job(self, key):
        """Everything told inside belongs to the request the page calls `key`."""
        j = self._job = self._mine.job = {"id": key, "state": "busy", "part": 0.05, "say": "Finding the best copy"}
        try:
            yield
        except Exception as e:
            j.update(state="failed", say=str(e) if isinstance(e, ValueError) else "Something went wrong in Foyer")
            raise
        finally:
            self._mine.job = None

    def tell(self, part, say):
        """`part` is how far along this stage is, 0 to 1."""
        j = getattr(self._mine, "job", None)
        if j:
            j.update(part=part, say=say)

    def launched(self, begin=None, note=None):
        j = getattr(self._mine, "job", None)
        if j:
            j.update(state="launched", begin=begin, note=note)

    def progress(self, key):
        """{state, part, say, note} of the request `key`; state "other" when it isn't the last one."""
        j = self._job
        if not j or j["id"] != key:
            return {"state": "other"}
        if j["state"] != "launched":
            return {k: j[k] for k in ("state", "part", "say")}
        player, begin = self.cat.player, j.get("begin")
        state, _ = player.started()
        want = self.cfg.get("buffer") or 0
        part, say = {"starting": (0.6, j["say"]),
                     "loading": (0.8, "The player is open; loading the film" + (f" at {clock(begin)}" if begin else "")),
                     "buffering": (0.9, f"Buffering: {min(player.now.get('buffered') or 0, want):.0f} of {want:g} s" if want else "Buffering"),
                     "intro": (1, "Playing the intro; the film follows"),
                     "playing": (1, f"Playing from {clock(begin)}" if begin else "Playing"),
                     "failed": (1, (player.failed or {}).get("msg", "")),
                     "closed": (1, "The player closed before the film began")}[state]
        return {"state": "failed" if state == "closed" else state, "part": part, "say": say, "note": j.get("note")}

    # ------------------------------------------------------------ deciding
    def plan(self, tid, release=None, start="resume", mode=None, aid=None, season=None, episode=None, intro=True, at=None):
        """`at` is a scene's time; without it, `start` "resume" goes on where you stopped. `mode` is "3d", "2d" or None (as the
        copy is). Raises KeyError for an unknown title and ValueError when nothing can be read."""
        t = self.cat.titles[tid]
        rels = self._episode(t, release, season, episode) if t["kind"] == "show" else t["releases"]
        r, pos = self._choose(tid, rels, release, mode, start == "resume" and at is None)
        r, source, when, note = self._reachable(rels, r, at if at is not None else pos, mode,
                                                scene=at is not None, any_kind=mode is None and not release)
        three = mode == "3d" or bool(r.get("is3d") and mode != "2d")
        can_seek = three or not r.get("disc")       # a flat disc only plays from its start
        fresh = pos is None and (at is None or not can_seek)
        return Plan(title=t, release=r, source=source, note=note, three=three, flatten=bool(r.get("is3d")) and not three,
                    begin=float(when) if when is not None and can_seek else None,
                    aid=aid if aid is not None else r.get("play_aid"),
                    intro=self._intro() if intro and fresh and not three and t["kind"] in ("film", "show", "concert") else None)

    def _episode(self, t, release, season, episode):
        """The copies of the episode asked for, by its number or by one of its copies, else of the next one to watch."""
        if season is None and release:
            for r in self.cat._all_releases(t):
                if r["id"] == release:
                    season, episode = r["_s"], r["_ep"]
                    break
        if season is None:
            nx = self.cat.show_progress(t).get("nx") or {}
            season, episode = nx.get("s"), nx.get("e")
        if season is None:
            season = min(t["seasons"], key=int)
            episode = min(t["seasons"][str(season)], key=int)
        return t["seasons"][str(season)][str(episode)]

    def _choose(self, tid, rels, release, mode, resume):
        """(the copy to play, where to go on from or None), before knowing whether it can be read."""
        if release:
            r = next(x for x in rels if x["id"] == release)
            h = r.get("hist") or {}
            return r, h["pos"] if resume and h.get("pos") and not h.get("watched") else None
        if resume:
            r, pos = self.resume_point(tid, rels, mode)
            if r:
                return r, pos
        return first(rels, lambda x: bool(x.get("is3d")) == (mode == "3d")) or rels[0], None

    def _reachable(self, rels, r, when, mode, scene, any_kind):
        """(copy, what to open, the time in it, a note): the copy itself, the same file over WebDAV, or another copy."""
        dav = self.cat.dav
        self.tell(0.15, "Checking that the file can be read")
        state = "ok" if r.get("disc") else self.mount_state(r["path"], 10.0 if dav else 20.0)
        three = mode == "3d" or bool(r.get("is3d") and mode != "2d")
        # the 3D player reads files its own way, so it keeps to the mount
        if state != "ok" and dav and not three:
            self.tell(0.3, "The mount isn't giving this file; trying WebDAV")
        if state != "ok" and dav and not three and dav.available(r["path"]):
            return r, self.relay_url(r), when, "The mount can't read this file right now; playing it over WebDAV instead"
        if state != "bad":
            return r, r["path"], when, None
        self.tell(0.4, "This copy can't be read; looking for another" + ("" if when is None else " and the same moment in it"))
        alt, mapped = self.readable_alternative(rels, r, when)
        if not alt and when is not None and not scene:          # no copy known to be the same cut: the best that reads, at about the same place
            alt = self.readable_alternative(rels, r, None)[0]
            mapped = self.carry_time(r, when, alt) if alt else None
        if not alt and any_kind and r.get("is3d"):              # watched in 3D, and no 3D copy reads: flat, then
            alt = first(rels, lambda x: not x.get("is3d") and not x.get("disc") and not self.unreadable(x["path"]))
            mapped = self.carry_time(r, when, alt) if alt and when is not None else None
        if not alt:
            raise CantPlay("This file can't be read right now, and no other copy can take its place")
        return alt, alt["path"], mapped, f"That copy can't be read right now; playing {alt['name']} instead"

    def _intro(self):
        """The path of the intro set to play before films: a chosen one, or any."""
        pick = self.cat.store.s["settings"].get("intro") or ""
        intros = {t["id"]: t for t in self.cat.titles.values() if t["kind"] == "intro" and t.get("releases")} if pick else {}
        t = random.choice(list(intros.values())) if intros and pick == "random" else intros.get(pick)
        return t["releases"][0]["path"] if t else None

    # ------------------------------------------------------------ where you stopped, and the same moment in another copy
    def resume_point(self, tid, rels, mode=None):
        """(the copy to go on with, the time in it), or (None, None) when there is nothing to resume. It is the copy watched
        last, whatever its rank, as the card's progress bar shows; or a version made the default since, at the same moment."""
        rels = [r for r in rels if mode is None or bool(r.get("is3d")) == (mode == "3d")]
        seen = [r for r in rels if r.get("hist")]
        if not seen:
            return None, None
        r = max(seen, key=lambda x: x["hist"].get("updated") or 0)
        h = r["hist"]
        if not h.get("pos") or h.get("watched"):
            return None, None
        pin = self.cat.store.s.get("pins", {}).get(tid) or {}
        p = first(rels, lambda x: x["id"] == pin.get("release"))
        if p and p is not r and (pin.get("at") or 0) > (h.get("updated") or 0) and not p.get("disc"):
            return p, self.carry_time(r, h["pos"], p)
        gone = r.get("_gone") if h.get("carried") else None
        if gone and gone.get("path"):                   # watched in a copy that is gone: its thumbnails may still be there
            at = self.map_time({"path": gone["path"]}, gone["pos"], r)
            if at is not None:
                return r, at
        return r, h["pos"]

    def carry_time(self, r, at, x):
        """The moment `at` of copy `r`, in copy `x`: by matching thumbnails when both have them, else scaled by running time
        (right for the same cut, near for another)."""
        mapped = self.map_time(r, float(at), x)
        if mapped is not None:
            return mapped
        a, b = r.get("dur") or (r.get("hist") or {}).get("dur"), x.get("dur")
        return float(at) * float(b) / float(a) if a and b else float(at)

    def map_time(self, r, at, x):
        """The same, by thumbnails only; None when that can't tell."""
        store, lib = self.cfg.get("seekthumbs_store"), self.cfg.get("seekthumbs_library") or self.cfg.get("library")
        if not store or not lib:
            return None
        a, b = fingerprint.hashes(store, lib, r["path"]), fingerprint.hashes(store, lib, x["path"])
        if not a or not b or a is b:
            return at if a and a is b else None             # the same thumbnails: the same cut, the same time
        return fingerprint.map_time(a, at, b, x.get("dur"))

    # ------------------------------------------------------------ what can be read
    def readable_alternative(self, rels, r, at):
        """(the best-ranked other copy that reads, of the same picture kind; the time `at` in it), or (None, None).
        The time is found by matching the two copies' seekthumbs thumbnails, which works across cuts; failing that, only a
        copy of the same cut (running time within 30 s) is used, with the time scaled."""
        same_cut = []
        for x in rels:
            if x is r or x.get("disc") or bool(x.get("is3d")) != bool(r.get("is3d")):
                continue
            if at is None:
                if not self.unreadable(x["path"]):
                    return x, None
                continue
            mapped = self.map_time(r, float(at), x)
            if mapped is not None and not self.unreadable(x["path"]):
                return x, mapped
            if x.get("dur") and r.get("dur") and abs(float(x["dur"]) - float(r["dur"])) <= 30:
                same_cut.append(x)
        for x in same_cut:
            if not self.unreadable(x["path"]):
                return x, float(at) * float(x["dur"]) / float(r["dur"])
        return None, None

    def unreadable(self, path, timeout=20.0):
        """True only when reading fails outright. A slow read is not a failure: the file is tried as it is."""
        return self.mount_state(path, timeout) == "bad"

    def mount_state(self, path, timeout=20.0):
        """Read the file's first bytes: "ok", "bad" (an error; a dead debrid link gives EIO) or "slow" (no answer in time).
        "ok" and "bad" are remembered for ten minutes."""
        now = time.time()
        hit = self._read.get(path)
        if hit and now - hit[1] < REMEMBER_S:
            return "bad" if hit[0] else "ok"
        box = {}

        def probe():
            try:
                with open(path, "rb") as f:
                    f.read(65536)
                box["bad"] = False
            except OSError:
                box["bad"] = True
        th = threading.Thread(target=probe, daemon=True)
        th.start()
        th.join(timeout)
        if "bad" not in box:
            return "slow"
        self._read[path] = (box["bad"], now)
        return "bad" if box["bad"] else "ok"

    # ------------------------------------------------------------ Foyer's own addresses, which the player opens
    def relay_url(self, r):
        return f"http://127.0.0.1:{self.cfg['port']}/dav/{r['id']}/{urllib.parse.quote(os.path.basename(r['path']))}"

    def relayed_path(self, url):
        """The library (or online) path behind one of them, for the watch history."""
        m = re.match(rf"http://127\.0\.0\.1:{self.cfg['port']}/(dav|stream)/([0-9a-f]{{12}})/", url)
        if not m:
            return None
        if m.group(1) == "dav":
            return self.cat.release_path(m.group(2))
        c = self.cat.online.get(m.group(2))
        return self.cat.online.path(c) if c else None
