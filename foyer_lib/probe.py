"""Read a release's tracks once (ffprobe, header only) and keep them: audio tracks with their language, format, channels
and title; the video's resolution, HDR and Dolby Vision; the running time. A file that cannot be read is remembered as
unavailable (a dead debrid link) and asked again after a day."""
import json
import os
import subprocess
import threading
import time

RETRY_FAILED_S = 24 * 3600
LOSSLESS = {"truehd", "mlp", "flac", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_bluray", "alac"}
TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}      # subtitles that are text; the rest are pictures


FFPROBE = ""        # set from the ffprobe setting


def ffprobe_bin():
    if FFPROBE and os.access(FFPROBE, os.X_OK):
        return FFPROBE
    return "ffprobe"


def parse(j):
    """ffprobe JSON -> the compact record Foyer keeps."""
    out = {"ok": True, "dur": None, "video": None, "audio": [], "subs": [],
           "tag": ((j.get("format") or {}).get("tags") or {}).get("title") or ((j.get("format") or {}).get("tags") or {}).get("TITLE")}
    try:
        out["dur"] = round(float(j.get("format", {}).get("duration") or 0)) or None
    except (TypeError, ValueError):
        pass
    a_no = s_no = 0
    for st in j.get("streams", []):
        t = st.get("codec_type")
        tags = {k.lower(): v for k, v in (st.get("tags") or {}).items()}
        disp = st.get("disposition") or {}
        if t == "video" and out["video"] is None and not disp.get("attached_pic"):
            side = " ".join(str(sd.get("side_data_type", "")) for sd in st.get("side_data_list", []) or [])
            trc = st.get("color_transfer") or ""
            out["video"] = {"codec": st.get("codec_name"), "w": st.get("width"), "h": st.get("height"),
                            "hdr": "HLG" if trc == "arib-std-b67" else ("HDR10" if trc == "smpte2084" else None),
                            "dv": "DOVI" in side.upper() or "dolby vision" in side.lower()}
        elif t == "audio":
            a_no += 1
            codec = st.get("codec_name") or ""
            prof = st.get("profile") or ""
            title = tags.get("title", "")
            ttl = title.lower()
            out["audio"].append({
                "aid": a_no, "codec": codec, "profile": "" if prof == "unknown" else prof, "ch": st.get("channels") or 0,
                "layout": st.get("channel_layout") or "", "lang": tags.get("language", "und"), "title": title,
                "default": bool(disp.get("default")),
                "atmos": "atmos" in prof.lower() or "atmos" in ttl,
                "dtsx": "dts:x" in prof.lower() or "dts:x" in ttl or "dts-x" in ttl,
                "lossless": codec in LOSSLESS or "MA" in prof.split() or "DTS-HD MA" in prof,
                "commentary": "comment" in ttl or bool(disp.get("comment")),
                "descriptive": "descri" in ttl or bool(disp.get("visual_impaired")),
            })
        elif t == "subtitle":
            s_no += 1
            codec = st.get("codec_name") or ""
            out["subs"].append({"sid": s_no, "lang": tags.get("language", "und"), "title": tags.get("title", ""),
                                "forced": bool(disp.get("forced")), "codec": codec, "text": codec in TEXT_SUBS,
                                "sdh": bool(disp.get("hearing_impaired")) or "sdh" in tags.get("title", "").lower()})
    return out


class NoFfprobe(OSError):
    """ffprobe itself couldn't be started. That says nothing about the file, so nothing is remembered about it."""


def probe_file(path, timeout=45):
    cmd = [ffprobe_bin(), "-v", "error", "-probesize", "8M", "-analyzeduration", "4M", "-print_format", "json",
           "-show_format", "-show_streams", path]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "err": "timed out"}
    except OSError as e:
        raise NoFfprobe(f"ffprobe couldn't be started ({e.strerror or type(e).__name__}); is ffmpeg installed?") from None
    if p.returncode != 0 or not p.stdout.strip():
        err = (p.stderr.decode("utf-8", "replace").strip().splitlines() or ["unreadable"])[-1]
        return {"ok": False, "err": err[-160:]}
    try:
        return parse(json.loads(p.stdout))
    except (ValueError, KeyError) as e:
        return {"ok": False, "err": f"bad ffprobe output: {e}"}


class Prober:
    """Keeps probes.json; probes queued releases on two background threads."""

    def __init__(self, data_dir, on_change=None, workers=2):
        self.path = os.path.join(data_dir, "probes.json")
        self.lock = threading.Lock()
        self.on_change = on_change
        self.other_way = lambda path: False         # can a file the mount refuses still be read another way (WebDAV)?
        try:
            with open(self.path) as f:
                self.db = json.load(f)
        except (OSError, ValueError):
            self.db = {}
        self.queue, self.queued = [], set()
        self.cv = threading.Condition(self.lock)
        self.dirty = 0
        self.active = 0
        self.error = None                           # why no tracks are being read, for the page
        for _ in range(workers):
            threading.Thread(target=self._work, daemon=True).start()

    def get(self, rel):
        r = self.db.get(rel["path"])
        if r and r.get("size") == rel["size"] and r.get("mtime") == rel["mtime"]:
            return r
        return None

    def fresh(self, rel, subs=False):
        r = self.get(rel)
        if r is None:
            return False
        if subs and r.get("ok") and any("codec" not in s for s in r.get("subs") or []):
            return False                            # read before subtitle codecs were kept: once more, for who needs them
        return r.get("ok") or time.time() - r.get("at", 0) < RETRY_FAILED_S

    def want(self, rels, front=False, subs=False):
        """Queue the copies whose tracks aren't known. subs: also those read before subtitle codecs were kept (only the
        films whose subtitles are wanted are read again, not the whole library)."""
        with self.lock:
            add = [r for r in rels if r["path"] not in self.queued and not self.fresh(r, subs)]
            for r in add:
                self.queued.add(r["path"])
            self.queue = add + self.queue if front else self.queue + add
            if add:
                self.cv.notify_all()

    def status(self):
        with self.lock:
            return {"queued": len(self.queue), "active": self.active, "known": len(self.db), "error": self.error}

    def _work(self):
        while True:
            with self.lock:
                while not self.queue:
                    self.cv.wait()
                rel = self.queue.pop(0)
                self.active += 1
            res = None
            try:
                res = self._read(rel)
            except NoFfprobe as e:                  # no file can be read this way: drop what is queued; the next scan asks again
                with self.lock:
                    if self.error != str(e):
                        print("foyer:", e, flush=True)
                    self.error = str(e)
                    self.queued.difference_update(r["path"] for r in self.queue)
                    self.queue = []
            except Exception as e:                  # these two threads read every file's tracks: nothing may end them
                print(f"foyer: reading the tracks of {os.path.basename(rel['path'])} failed: {e!r}", flush=True)
            with self.lock:
                self.queued.discard(rel["path"])
                self.active -= 1
                if res:
                    self.db[rel["path"]] = res
                    self.error = None
                    self.dirty += 1
                    if self.dirty >= 10 or not self.queue:
                        self._save()
            if res and self.on_change:
                self.on_change(rel["path"])

    def _read(self, rel):
        res = probe_file(rel["path"])
        if not res["ok"]:
            try:
                res["elsewhere"] = bool(self.other_way(rel["path"]))
            except Exception as e:                  # a failed check must not end this thread
                print("foyer: checking another way to read a file:", repr(e), flush=True)
        res.update(size=rel["size"], mtime=rel["mtime"], at=int(time.time()))
        return res

    def _save(self):
        """Keep probes.json. A failed write is tried again with the next file read."""
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(self.db, f, separators=(",", ":"))
            os.replace(tmp, self.path)
            self.dirty = 0
        except OSError as e:
            print("foyer: the tracks read so far weren't saved:", e, flush=True)
