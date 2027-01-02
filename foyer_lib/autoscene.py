"""Hybrid auto-scene engine for Foyer.

Layer 1: your own TMDB-keyed scene book (`scenebook = ...`; none ships with Foyer),
matching movies by exact/near runtime and TV series by (season, episode).
Layer 2: optional Gemini Vision auto-placer using stdlib HTTP (`urllib.request`) and frames read from the
local seekthumbs store (zero debrid reads) or `scenefind.grab` as a fallback.

Standard library only — no Pillow required.
"""
import base64
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import fingerprint, scenefind, seekpack

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
LOW_RES = "MEDIA_RESOLUTION_LOW"      # the whole-film search's pictures: a quarter of the tokens, enough for 400 px frames
STRETCH_S = 1200                      # the whole-film search shows Gemini 20 minutes of the film a call
MAX_FRAMES = 420                      # at most this many frames of one film (every 20 s up to 2 h 20 min, sparser beyond)
NEAR_S = 120.0                        # a scene this close to one already saved is taken to be the same scene


class AuthError(Exception):
    """HTTP 401/403 from Gemini API."""


class RateLimitError(Exception):
    """HTTP 429 from Gemini API."""


class ApiError(Exception):
    """Other HTTP or response parsing error from Gemini API."""


class Blocked(ApiError):
    """Gemini gave no answer for this request (promptFeedback.blockReason, e.g. PROHIBITED_CONTENT on a stretch of
    frames). The request is still billed; a smaller piece of it usually goes through."""


class ModelError(ApiError):
    """HTTP 404 (configured model unavailable) from Gemini API."""


def load_scenebook(path):
    """The scene book at `path` (the `scenebook` setting), or {} without one. scenebook.example.json shows the format."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _tmdb_key(title_rec):
    m = title_rec.get("meta") or {}
    tid = m.get("tmdb_id")
    if not tid:
        return None
    show = title_rec.get("kind") == "show"
    if m.get("kind") == "tv" and not show:
        return None                                # a series joined into one file: the book's times are per episode
    return f"{'tv' if show else 'movie'}:{tid}"


def best_flat_release(title_rec):
    rels = title_rec.get("releases") or []
    flat = [r for r in rels if not r.get("is3d") and not r.get("disc")]
    if flat:
        return flat[0], [r for r in flat[1:]]
    non_disc = [r for r in rels if not r.get("disc")]
    if non_disc:
        return non_disc[0], [r for r in non_disc[1:]]
    return None, []


def best_playable_release(title_rec):
    """Best playable release: flat 2D file -> 3D non-disc file -> 3D/2D disc/ISO."""
    rel, sibs = best_flat_release(title_rec)
    if rel:
        return rel, sibs
    discs = [r for r in (title_rec.get("releases") or []) if r.get("disc")]
    if discs:
        return discs[0], discs[1:]
    return None, []


def match_scenebook(book, title_rec, rel=None, dur=None, align=None):
    """Return a list of scene dicts from `book` matching `title_rec`, or None if no usable match.

    For movies, `align(fp_string, estimate)` (when given) places a scene that carries a picture fingerprint in this
    version from its thumbnails, which handles any cut: an extended edition shifts the scenes after its inserts by a
    fixed amount, which no stretch of the timeline gets right. Without a fingerprint match:
      - `abs(dur - book_dur) <= 30` -> exact cut match (`needs_refine=False`)
      - `abs(dur - book_dur) / book_dur <= 0.08` -> scaled timestamps (`needs_refine=True`)
      - `> 0.08` -> the scene is skipped (different cut); `None` when nothing is left
    For TV series:
      - Returns scenes whose `(season, episode)` exist in `title_rec["seasons"]`.
    """
    key = _tmdb_key(title_rec)
    if not key or key not in book:
        return None
    entry = book[key]
    raw_scenes = entry.get("scenes") or []
    if not raw_scenes:
        return None

    if title_rec.get("kind") == "show":
        seasons = title_rec.get("seasons") or {}
        out = []
        for sc in raw_scenes:
            sn, en = sc.get("season"), sc.get("episode")
            if sn is None or en is None:
                continue
            ep_rels = (seasons.get(str(sn)) or {}).get(str(en)) or []
            pick = next((r for r in ep_rels if not r.get("is3d") and not r.get("disc")), None)
            if not pick:
                continue
            out.append({
                "name": sc.get("name") or "Scene",
                "pos": round(float(sc.get("pos") or 0), 1),
                "season": int(sn),
                "episode": int(en),
                "release": pick["id"],
                "dur": pick.get("dur"),
                "needs_refine": False,
                "diff_frac": 0.0,
            })
        return out or None

    if rel is None:
        rel, _ = best_flat_release(title_rec)
    if rel is None:
        return None
    if dur is None:
        dur = rel.get("dur")
    book_dur = entry.get("dur")
    scale = 1.0
    needs_refine = False
    diff_frac = 0.0
    usable = True                                  # can the book's times be used as they are, or stretched?
    exact = True
    if book_dur and dur:
        diff = abs(float(dur) - float(book_dur))
        diff_frac = diff / float(book_dur)
        if diff <= 30.0:
            pass
        elif diff_frac <= 0.08:
            scale = float(dur) / float(book_dur)
            needs_refine = True
            exact = False
        else:
            usable = False
            exact = False

    out = []
    for sc in raw_scenes:
        est = max(0.0, float(sc.get("pos") or 0) * scale)
        pos, refine, aligned = est, needs_refine, False
        if align and sc.get("fp"):
            a = align(sc["fp"], est)
            if a is not None and (not exact or abs(a - est) <= 45.0):    # a same-length copy may only move a little
                pos, refine, aligned = a, False, True
        if not aligned and not usable:
            continue
        pos = round(pos, 1)
        if dur and pos >= float(dur) - 5.0:
            continue
        out.append({
            "name": sc.get("name") or "Scene",
            "pos": pos,
            "release": rel["id"],
            "dur": dur,
            "needs_refine": refine,
            "diff_frac": 0.0 if aligned else diff_frac,
            "aligned": aligned,
        })
    return out or None


def make_aligner(cfg, rel, dur):
    """align(fp_string, estimate) -> time in `rel`, from its seekthumbs thumbnails; None when it has none (or is a disc)."""
    if not rel or rel.get("disc"):
        return None
    store, lib = cfg.get("seekthumbs_store", ""), cfg.get("seekthumbs_library") or cfg.get("library", "")
    target = fingerprint.hashes(store, lib, rel["path"]) if store and lib else None
    if not target:
        return None

    def align(fp_string, estimate):
        a = fingerprint.align(fingerprint.unpack(fp_string), target, dur)
        return a["pos"] if a else None
    return align


def has_seekthumbs(path, seekthumbs_store="", seekthumbs_lib="", sib_paths=()):
    """Fast local check (<1ms): whether any release of this film has a readable seekthumbs frame."""
    store = os.path.expanduser(seekthumbs_store) if seekthumbs_store else ""
    lib = os.path.expanduser(seekthumbs_lib) if seekthumbs_lib else ""
    if not store or not lib:
        return False
    for p in [path] + [x for x in sib_paths if x and x != path]:
        if seekpack.frame(store, lib, p, 60):
            return True
    return False


def _is_disc_path(path):
    return bool(path) and (path.lower().endswith(".iso") or os.path.isdir(os.path.join(path, "BDMV")))


def _grab_disc_frame(bd3d_path, disc_path, t, dest, width=320, timeout=60):
    try:
        r = subprocess.run(["python3", "-I", bd3d_path, "frame", disc_path, f"{float(t):.1f}", dest, str(int(width))],
                           capture_output=True, timeout=timeout)
        return r.returncode == 0 and os.path.isfile(dest) and os.path.getsize(dest) > 0
    except (OSError, subprocess.SubprocessError):
        return False


def extract_frames(path, times, seekthumbs_store="", seekthumbs_lib="", sib_paths=(), hdr=True, workers=4,
                   allow_ffmpeg=True, ffmpeg_timeout=60, ffmpeg_tries=1, bd3d_path=""):
    """Return sorted `[(t, jpeg_bytes), ...]` using seekthumbs first and `scenefind.grab` (or `bd3d.py frame` for discs) as fallback."""
    store = os.path.expanduser(seekthumbs_store) if seekthumbs_store else ""
    lib = os.path.expanduser(seekthumbs_lib) if seekthumbs_lib else ""
    candidates = [path] + [p for p in sib_paths if p and p != path]
    found = {}
    missing = []

    is_disc = _is_disc_path(path)
    for raw_t in times:
        t = round(float(raw_t), 1)
        data = None
        if not is_disc and store and lib:
            for p in candidates:
                data = seekpack.frame(store, lib, p, t)
                if data:
                    break
        if data:
            found[t] = data
        else:
            missing.append(t)

    if missing and path and allow_ffmpeg and (not is_disc or bd3d_path):
        tmp = tempfile.mkdtemp(prefix="foyer-scene-")
        try:
            def _grab_one(item):
                idx, t = item
                dest = os.path.join(tmp, f"{idx:04d}.jpg")
                if is_disc:
                    ok = _grab_disc_frame(bd3d_path, path, t, dest, width=320, timeout=ffmpeg_timeout)
                else:
                    ok = scenefind.grab(path, t, dest, width=320, hdr=hdr, timeout=ffmpeg_timeout, tries=ffmpeg_tries)
                if not ok:
                    return t, None
                try:
                    with open(dest, "rb") as f:
                        return t, f.read()
                except OSError:
                    return t, None
                finally:
                    if os.path.exists(dest):
                        try:
                            os.remove(dest)
                        except OSError:
                            pass

            with ThreadPoolExecutor(max_workers=max(1, min(workers, len(missing)))) as ex:
                for t, data in ex.map(_grab_one, enumerate(missing)):
                    if data and data[:2] == b"\xff\xd8":
                        found[t] = data
        finally:
            try:
                os.rmdir(tmp)
            except OSError:
                pass

    return sorted(found.items(), key=lambda kv: kv[0])


def scene_count(dur):
    """(fewest, most) scenes to ask Gemini for, by runtime. Not every suggestion is placed (about one in three was on
    2 Jan 2027), so it is asked for more than a film should end up with: 2-3 left most films with one or two."""
    dur = float(dur or 0)
    if dur >= 11100:                             # 3 h 05 min and more
        return 10, 12
    if dur >= 8400:                              # 2 h 20 min and more
        return 8, 10
    return 6, 8


def _extract_json(text):
    """Parse JSON from a Gemini text response (stripping accidental code fences)."""
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    return json.loads(s)


def _fmt_stamp(sec):
    t = int(round(sec))
    h, m, s = t // 3600, (t % 3600) // 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _sample_times(start_s, end_s, n):
    if n <= 1 or end_s <= start_s:
        return [round(float(start_s), 1)]
    step = (float(end_s) - float(start_s)) / (n - 1)
    return [round(float(start_s) + i * step, 1) for i in range(n)]


class GeminiClient:
    """Minimal stdlib HTTP client for the Gemini generateContent API."""

    def __init__(self, api_key, model="gemini-flash-lite-latest", timeout=60):
        self.api_key = (api_key or "").strip()
        self.model = (model or "gemini-flash-lite-latest").strip()
        self.timeout = timeout
        self.usage = {"calls": 0, "in": 0, "out": 0, "thinking": 0, "model": None}    # what this client has asked, for the cost

    def _call(self, parts, temperature=0.2, media_resolution=None):
        if not self.api_key:
            raise AuthError("Gemini API key is not configured")
        url = f"{GEMINI_BASE}/{self.model}:generateContent"
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }
        if media_resolution:                      # MEDIA_RESOLUTION_LOW: 264 tokens a picture instead of about 1,100
            payload["generationConfig"]["mediaResolution"] = media_resolution
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.api_key,
            },
            method="POST",
        )
        body = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8", "replace"))
                break
            except urllib.error.HTTPError as e:
                code = e.code
                detail = ""
                try:
                    raw = e.read().decode("utf-8", "replace")
                    msg = json.loads(raw).get("error", {}).get("message", "")
                    detail = msg[:200] if msg else ""
                except Exception:
                    detail = ""
                finally:
                    e.close()
                if self.api_key:
                    detail = detail.replace(self.api_key, "[redacted]")
                if code in (500, 502, 503, 504) and attempt < 2:
                    time.sleep(2.0 * (2 ** attempt))
                    continue
                if code in (401, 403):
                    raise AuthError(f"Gemini HTTP {code}: {detail or 'authentication failed'}")
                if code == 404:
                    raise ModelError(f"Gemini HTTP 404: {detail or 'model not found'}")
                if code == 429:
                    raise RateLimitError(f"Gemini HTTP 429: {detail or 'rate limit reached'}")
                raise ApiError(f"Gemini HTTP {code}: {detail or e.reason}")
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                msg = str(e)
                if self.api_key:
                    msg = msg.replace(self.api_key, "[redacted]")
                if isinstance(e, (TimeoutError, OSError)) and ("timed out" in msg.lower() or isinstance(e, TimeoutError)) and attempt < 2:
                    time.sleep(2.0 * (2 ** attempt))
                    continue
                raise ApiError(f"Gemini request failed: {msg}")

        u = body.get("usageMetadata") or {}
        self.usage["calls"] += 1
        self.usage["in"] += u.get("promptTokenCount") or 0
        self.usage["out"] += u.get("candidatesTokenCount") or 0
        self.usage["thinking"] += u.get("thoughtsTokenCount") or 0
        self.usage["model"] = body.get("modelVersion") or self.usage["model"]
        candidates = body.get("candidates") or []
        block = (body.get("promptFeedback") or {}).get("blockReason")
        if block or (candidates and not candidates[0].get("content") and candidates[0].get("finishReason") in
                     ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY", "OTHER")):
            self.usage["blocked"] = self.usage.get("blocked", 0) + 1
            raise Blocked(f"Gemini gave no answer ({block or candidates[0].get('finishReason')})")
        if not candidates:
            raise ApiError("Gemini returned no candidates")
        c_parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in c_parts if isinstance(p, dict))
        if not text.strip():
            raise ApiError("Gemini returned an empty response")
        try:
            return _extract_json(text)
        except ValueError as e:
            raise ApiError(f"Gemini returned invalid JSON: {e}")

    def propose_scenes(self, title, year, dur, overview="", genres=(), chapters=(), clip_names=(), existing_scenes=()):
        """Stage 1: ask Gemini for iconic home-theater reference scenes and search windows.

        How many depends on the runtime (scene_count).
        """
        dur = float(dur or 0)
        min_n, max_n = scene_count(dur)
        chap_lines = []
        for c in (chapters or [])[:40]:
            pos = int(round(float(c.get("pos") or 0)))
            nm = (c.get("name") or "").strip()
            chap_lines.append(f"  - {pos}s ({_fmt_stamp(pos)})" + (f": {nm}" if nm else ""))
        prompt = (
            f"Identify {min_n} to {max_n} iconic home-theater reference scenes (audio/visual showcase moments, Dolby Atmos / LFE demos, "
            f"or unforgettable set-pieces) for the film:\n"
            f"Title: {title} ({year or 'unknown'})\n"
            f"Runtime: {int(round(dur))} seconds ({_fmt_stamp(dur)})\n"
            f"Genres: {', '.join(genres) if genres else 'unknown'}\n"
            f"Overview: {(overview or '')[:400]}\n"
        )
        if existing_scenes:
            ex_lines = [f"  - {sc.get('name', 'Scene')} @ {_fmt_stamp(sc.get('pos', 0))}" for sc in existing_scenes[:20]]
            prompt += "Already bookmarked (DO NOT repeat these; propose DIFFERENT iconic moments):\n" + "\n".join(ex_lines) + "\n"
        if clip_names:
            prompt += f"Known demo clip names: {', '.join(clip_names[:8])}\n"
        if chap_lines:
            prompt += "Chapters:\n" + "\n".join(chap_lines) + "\n"
        prompt += (
            "\nReturn ONLY a JSON object with this exact schema:\n"
            '{"scenes": [{"name": "Short evocative title", "visual_cue": "Broad recognizable setting, characters, or action visible throughout the scene start", '
            '"start_s": 3600, "end_s": 4800}]}\n'
            "Rules:\n"
            "- Pick well-spaced, genuinely showcase-worthy moments across the whole film.\n"
            "- Give generous 15 to 25 minute search windows [start_s, end_s] (at least 900 seconds wide where runtime permits) to absorb Theatrical vs Extended cut offsets.\n"
            "- Use broad, unmistakable visual cues (e.g., 'massive battle in snowy forest' or 'freeway car chase with black SUVs'), not hyper-specific single-frame props.\n"
            "- Never propose credits or opening studio logos."
        )
        data = self._call([{"text": prompt}], temperature=0.2)
        raw = data.get("scenes") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        out = []
        max_end = max(60.0, dur - 60.0) if dur > 120 else max(30.0, dur)
        min_width = 900.0 if dur > 1800 else 0.0
        for item in (raw or [])[:max_n]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()[:80]
            cue = str(item.get("visual_cue") or "").strip()[:240]
            if not name:
                continue
            try:
                s = float(item.get("start_s"))
                e = float(item.get("end_s"))
            except (TypeError, ValueError):
                continue
            s = max(15.0, min(s, max_end - 30.0))
            e = max(s + 30.0, min(e, max_end))
            if min_width and (e - s) < min_width:
                mid = (s + e) / 2.0
                s = max(15.0, mid - min_width / 2.0)
                e = min(max_end, mid + min_width / 2.0)
                if (e - s) < min_width:
                    if s <= 15.0:
                        e = min(max_end, 15.0 + min_width)
                    else:
                        s = max(15.0, max_end - min_width)
            if e - s > 1800.0:
                mid = (s + e) / 2.0
                s = max(15.0, mid - 900.0)
                e = min(max_end, mid + 900.0)
            out.append({"name": name, "visual_cue": cue, "start_s": round(s, 1), "end_s": round(e, 1)})
        return out

    def locate_scene(self, title, year, scene_name, visual_cue, frames):
        """Stage 2: show Gemini timestamp-labeled frames and pinpoint the scene start."""
        if not frames:
            return {"found": False, "pos_s": 0.0, "confidence": "low", "reason": "no frames available"}
        parts = [{
            "text": (
                f"You are placing a chapter bookmark at the START of a specific scene in {title} ({year or ''}).\n"
                f"Scene: {scene_name}\n"
                f"Visual cue for the start: {visual_cue or scene_name}\n"
                f"Below are {len(frames)} frames in chronological order, each preceded by its timestamp.\n"
                "Return ONLY a JSON object:\n"
                '{"found": true/false, "pos_s": 1234, "confidence": "high"|"medium"|"low", "reason": "brief explanation"}\n'
                "Pick the earliest frame showing the scene's recognizable setting, action, or immediate build-up "
                "(do not reject just because a hyper-specific single-frame prop falls between two sampled frames). "
                "If none of the frames belong to this scene or its setting, return found=false and confidence=\"low\"."
            )
        }]
        for t, jpg in frames:
            parts.append({"text": f"Frame at {int(round(t))}s ({_fmt_stamp(t)}):"})
            parts.append({
                "inlineData": {
                    "mimeType": "image/jpeg",
                    "data": base64.b64encode(jpg).decode("ascii"),
                }
            })
        data = self._call(parts, temperature=0.1)
        if not isinstance(data, dict):
            return {"found": False, "pos_s": 0.0, "confidence": "low", "reason": "unexpected response"}
        found = bool(data.get("found"))
        conf = str(data.get("confidence") or "low").lower()
        if conf not in ("high", "medium", "low"):
            conf = "low"
        try:
            pos = float(data.get("pos_s") or 0.0)
        except (TypeError, ValueError):
            pos = 0.0
        min_t, max_t = frames[0][0], frames[-1][0]
        if pos < min_t - 30.0 or pos > max_t + 30.0:
            found = False
            conf = "low"
        pos = max(min_t, min(pos, max_t))
        return {
            "found": found,
            "pos_s": round(pos, 1),
            "confidence": conf,
            "reason": str(data.get("reason") or "")[:200],
        }

    # ---------------- whole-film search: Gemini sees the film as a strip of frames and picks what is there

    def _frame_parts(self, frames):
        parts = []
        for t, jpg in frames:
            parts.append({"text": _fmt_stamp(t)})
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(jpg).decode("ascii")}})
        return parts

    def stretch_scenes(self, title, year, frames, existing=()):
        """Scenes that start inside one stretch of the film, from its frames: [{"name", "pos_s", "why", "strength"}]."""
        if not frames:
            return []
        step = frames[1][0] - frames[0][0] if len(frames) > 1 else 20
        ex = ""
        if existing:
            ex = ("\nThe viewer already has these scenes; don't give them again:\n" +
                  "\n".join(f"  - {sc.get('name', 'Scene')} @ {_fmt_stamp(sc.get('pos', 0))}" for sc in existing[:30]))
        prompt = (f"These are frames from {title} ({year or ''}), about one every {int(round(step))} seconds, from "
                  f"{_fmt_stamp(frames[0][0])} to {_fmt_stamp(frames[-1][0])}; each frame is preceded by its time in the film.\n"
                  "Using the frames and what you know of the film, list the scenes in this stretch worth jumping to in a home "
                  "theatre: spectacle, action, big sound or music, famous or emotional moments. Give the 3 best in this "
                  "stretch, even if they are quieter ones (a later step picks across the whole film), and rate each. For "
                  "each, give the time label of the frame where it starts."
                  + ex + "\nNever give opening logos or end credits.\n"
                  'Return ONLY JSON: {"scenes": [{"name": "Short evocative title", "start": "H:MM:SS", '
                  '"why": "a few words", "strength": 1-5}]}')
        data = self._call([{"text": prompt}] + self._frame_parts(frames), temperature=0.2, media_resolution=LOW_RES)
        out = []
        for item in (data.get("scenes") if isinstance(data, dict) else None) or []:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            pos = _parse_stamp(item.get("start"))
            if pos is None or pos < frames[0][0] - step or pos > frames[-1][0] + step:
                continue
            try:
                strength = int(item.get("strength") or 3)
            except (TypeError, ValueError):
                strength = 3
            out.append({"name": str(item["name"]).strip()[:80], "pos_s": float(pos),
                        "why": str(item.get("why") or "")[:120], "strength": max(1, min(5, strength))})
        return out

    def pick_scenes(self, title, year, dur, candidates, existing, n):
        """Text only: the best `n` of the candidates, spread across the film. Returns indexes into `candidates`."""
        lines = [f"  {i}: {c['name']} @ {_fmt_stamp(c['pos_s'])} (strength {c['strength']}; {c['why']})" for i, c in enumerate(candidates)]
        ex = ""
        if existing:
            ex = "\nThe viewer already has:\n" + "\n".join(f"  - {sc.get('name', 'Scene')} @ {_fmt_stamp(sc.get('pos', 0))}" for sc in existing[:30])
        prompt = (f"Candidate scenes found in {title} ({year or ''}), runtime {_fmt_stamp(dur)}:\n" + "\n".join(lines) + ex +
                  f"\nChoose the best {n} for a home theatre: the most memorable, spread across the film, no two the same "
                  "scene, none repeating what the viewer already has. Fewer is fine if the rest are weak.\n"
                  'Return ONLY JSON: {"picks": [0, 3, 5]}')
        data = self._call([{"text": prompt}], temperature=0.1)
        out = []
        for i in (data.get("picks") if isinstance(data, dict) else None) or []:
            try:
                i = int(i)
            except (TypeError, ValueError):
                continue
            if 0 <= i < len(candidates) and i not in out:
                out.append(i)
        return out[:n]

    def check_scenes(self, title, year, groups):
        """A closer look: `groups` is [(name, frames around the picked time)]. For each, whether the scene is in its frames
        and where it starts: [{"here": bool, "pos_s": float or None}] in the same order."""
        parts = [{"text": (f"Below are {len(groups)} scenes of {title} ({year or ''}). For each, frames around where it was "
                           "thought to start, each preceded by its time. Say whether the scene is really in its frames and, "
                           "if so, the time label of the frame where it starts.\n"
                           'Return ONLY JSON: {"checks": [{"n": 1, "here": true, "start": "H:MM:SS"}]}')}]
        for i, (name, frames) in enumerate(groups, 1):
            parts.append({"text": f"Scene {i}: {name}"})
            parts += self._frame_parts(frames)
        data = self._call(parts, temperature=0.1, media_resolution=LOW_RES)
        got = {}
        for c in (data.get("checks") if isinstance(data, dict) else None) or []:
            try:
                got[int(c.get("n"))] = c
            except (TypeError, ValueError, AttributeError):
                continue
        out = []
        for i, (name, frames) in enumerate(groups, 1):
            c = got.get(i) or {}
            pos = _parse_stamp(c.get("start")) if c.get("here") else None
            if pos is not None and frames and not (frames[0][0] - 30 <= pos <= frames[-1][0] + 30):
                pos = None
            out.append({"here": bool(c.get("here")) and pos is not None, "pos_s": pos})
        return out


def _parse_stamp(text):
    """'1:02:03' or '2:03' as seconds, or None."""
    try:
        bits = [int(float(x)) for x in str(text or "").strip().split(":")]
    except ValueError:
        return None
    if not bits or len(bits) > 3 or any(b < 0 for b in bits):
        return None
    sec = 0
    for b in bits:
        sec = sec * 60 + b
    return float(sec)


def whole_film_count(dur):
    """How many new scenes the whole-film search aims for, by runtime."""
    dur = float(dur or 0)
    if dur < 1800:
        return 0                                  # demo clips and shorts: nothing to search
    if dur < 4800:
        return 6
    if dur < 8400:
        return 10
    if dur < 11100:
        return 12
    return 14


def _blocked_halves(fn, items, min_len, log):
    """fn(items) -> list; when Gemini won't answer for a piece, try its halves, down to min_len items."""
    try:
        return fn(items)
    except Blocked as e:
        if len(items) < 2 * min_len:
            log(f"{e}; left out")
            return []
        mid = len(items) // 2
        log(f"{e}; trying it in two halves")
        return _blocked_halves(fn, items[:mid], min_len, log) + _blocked_halves(fn, items[mid:], min_len, log)


def whole_film_scenes(client, t_name, year, dur, frames_for, existing, n, stretch_s=STRETCH_S, max_frames=MAX_FRAMES,
                      trace=None, log=lambda m: None):
    """Gemini looks at the whole film as frames (a stretch of `stretch_s` a call, low picture resolution), lists what it
    sees worth jumping to, picks the best `n`, then checks each pick on the frames around it. Returns the placed scenes
    [{"name", "pos"}]; `trace` (a list) gets every candidate and what became of it."""
    trace = [] if trace is None else trace
    step = max(20.0, float(dur) / max_frames)
    times = [round(step * k, 1) for k in range(1, int((float(dur) - 30) // step) + 1)]
    frames = frames_for(times)
    if len(frames) < 10:
        return []
    per = max(1, int(stretch_s // step))
    pieces = [frames[i:i + per] for i in range(0, len(frames), per)]
    if len(pieces) > 1 and len(pieces[-1]) < per // 3:      # a few minutes left over: part of the stretch before
        pieces[-2:] = [pieces[-2] + pieces[-1]]
    cands = []
    for piece in pieces:
        cands += _blocked_halves(lambda fr: client.stretch_scenes(t_name, year, fr, existing), piece, 6, log)
    if not cands:
        return []
    cands.sort(key=lambda c: c["pos_s"])
    picked = client.pick_scenes(t_name, year, dur, cands, existing, n) if len(cands) > n else list(range(len(cands)))
    for i, c in enumerate(cands):
        trace.append(dict(c, why=None if i in picked else "not picked"))
    picks = [cands[i] for i in sorted(picked, key=lambda i: cands[i]["pos_s"])]
    # a closer look: the frames a minute either side of each pick, shown on their own, as a second opinion
    groups = []
    for c in picks:
        near = [x for x in frames if abs(x[0] - c["pos_s"]) <= max(60.0, 3 * step)]
        groups.append((c["name"], near))
    pairs = list(zip(picks, groups))
    checked = _blocked_halves(lambda ps: list(zip(ps, client.check_scenes(t_name, year, [g for _, g in ps]))), pairs, 1, log)
    out = []
    for (c, _), res in checked:
        tr = next(x for x in trace if x["name"] == c["name"] and x["pos_s"] == c["pos_s"])
        if not res["here"]:
            tr["why"] = "the closer look didn't find it"
            continue
        pos = res["pos_s"]
        if any(abs(pos - o["pos"]) < NEAR_S for o in out):
            tr["why"] = "the same scene as another pick"
            continue
        tr["why"], tr["pos"] = "placed", pos
        out.append({"name": c["name"], "pos": pos, "trace": tr})
    for (c, _) in pairs:
        tr = next(x for x in trace if x["name"] == c["name"] and x["pos_s"] == c["pos_s"])
        if tr["why"] is None:
            tr["why"] = "Gemini gave no answer for its frames"
    return out


def _refine_scene(client, title_rec, rel, sib_paths, cfg, scene_name, cue, approx_pos, dur, window=90.0, allow_ffmpeg=True, bd3d_path=""):
    m = title_rec.get("meta") or {}
    t_name = m.get("title") or title_rec.get("title") or ""
    year = m.get("year") or title_rec.get("year")
    start = max(10.0, float(approx_pos) - window)
    end = min(max(30.0, float(dur) - 15.0), float(approx_pos) + window) if dur else float(approx_pos) + window
    times = _sample_times(start, end, 8)
    hdr = "HDR" in (rel.get("chips") or []) or "DV" in (rel.get("chips") or []) or bool((rel.get("video") or {}).get("hdr"))
    frames = extract_frames(
        rel["path"],
        times,
        seekthumbs_store=cfg.get("seekthumbs_store", ""),
        seekthumbs_lib=cfg.get("seekthumbs_library") or cfg.get("library", ""),
        sib_paths=sib_paths,
        hdr=hdr,
        allow_ffmpeg=allow_ffmpeg,
        bd3d_path=bd3d_path,
    )
    if not frames:
        return None
    res = client.locate_scene(t_name, year, scene_name, cue, frames)
    if res["found"] and res["confidence"] in ("high", "medium"):
        return res["pos_s"]
    return None


def locate_in_window(client, t_name, year, prop, dur, frames_for, n_pass_a=12, n_pass_b=8, trace=None):
    """Gemini's two-pass placement of one proposed scene inside its search window: frames across the window, then frames
    around the first pick. The start time, or None when Gemini isn't at least moderately sure. `trace` (a dict), when
    given, gets what each pass answered, so a dropped suggestion says why."""
    trace = {} if trace is None else trace
    s, e = prop["start_s"], prop["end_s"]
    step_a = (e - s) / max(1, n_pass_a - 1) if e > s else 0.0
    trace.update(window=[round(s), round(e)], step_s=round(step_a))
    frames_a = frames_for(_sample_times(s, e, n_pass_a))
    trace["frames_a"] = len(frames_a or [])
    if not frames_a:
        trace["why"] = "no frames"
        return None
    res_a = client.locate_scene(t_name, year, prop["name"], prop["visual_cue"], frames_a)
    trace["a"] = {k: res_a.get(k) for k in ("found", "pos_s", "confidence", "reason")}
    if not res_a["found"] or res_a["confidence"] not in ("high", "medium"):
        trace["why"] = "not found" if not res_a["found"] else f"{res_a['confidence']} confidence"
        return None
    pos = res_a["pos_s"]
    if step_a > 25.0:
        rb_start = max(10.0, pos - step_a)
        rb_end = min(max(30.0, float(dur) - 15.0), pos + step_a)
        frames_b = frames_for(_sample_times(rb_start, rb_end, n_pass_b))
        if frames_b:
            res_b = client.locate_scene(t_name, year, prop["name"], prop["visual_cue"], frames_b)
            trace["b"] = {k: res_b.get(k) for k in ("found", "pos_s", "confidence", "reason")}
            if not res_b["found"]:                 # the closer look didn't see it: pass A's answer isn't kept
                trace["why"] = "the closer look didn't find it"
                return None
            if res_b["confidence"] in ("high", "medium"):
                pos = res_b["pos_s"]
    return pos


def discover_for_title(cat, tid, force=False, client=None, allow_ffmpeg=True):
    """Discover and save reference scenes for one title.

    Returns dict: `{"ok": bool, "added": [...], "method": "scenebook"|"gemini"|"none"|"skipped", "message": ...}`, with
    `usage` (Gemini's calls and tokens) when Gemini was asked. Each title's usage is also added to gemini-scenes.jsonl in
    the data folder, so the cost of scene placement can be read back."""
    if client is None and cat.cfg.get("gemini_key"):
        client = GeminiClient(cat.cfg["gemini_key"], cat.cfg.get("gemini_model") or "gemini-flash-lite-latest")
    try:
        res = _discover(cat, tid, force, client, allow_ffmpeg)
    finally:
        if client is not None and getattr(client, "usage", {}).get("calls"):
            _log_usage(cat, tid, client.usage)
    if client is not None and getattr(client, "usage", {}).get("calls"):
        res = dict(res, usage=dict(client.usage))
    return res


def _log_usage(cat, tid, usage):
    t = cat.titles.get(tid) or {}
    line = {"at": int(time.time()), "id": tid, "title": (t.get("meta") or {}).get("title") or t.get("title"), **usage}
    try:
        with open(os.path.join(cat.cfg["data_dir"], "gemini-scenes.jsonl"), "a") as f:
            f.write(json.dumps(line) + "\n")
    except OSError:
        pass


def _discover(cat, tid, force, client, allow_ffmpeg):
    t = cat.titles.get(tid)
    if not t:
        return {"ok": False, "added": [], "method": "none", "message": "Title not found"}
    if t.get("kind") not in ("film", "concert", "show"):
        return {"ok": True, "added": [], "method": "skipped", "message": "Scenes apply only to films, concerts and series"}

    existing = cat.store.s.get("scenes", {}).get(tid) or []
    if existing and not force:
        return {"ok": True, "added": [], "method": "skipped", "message": "Already has scenes"}

    cfg = cat.cfg
    book = load_scenebook(cfg.get("scenebook", ""))
    rel, sibs = (None, [])
    dur = None
    bd3d_path = getattr(cat, "bd3d", "") or ""
    if t["kind"] != "show":
        rel, sibs = best_playable_release(t)
        if not rel:
            return {"ok": True, "added": [], "method": "none", "message": "No playable file found"}
        p = cat.prober.get(rel) or {}
        dur = rel.get("dur") or p.get("dur")
        if not dur and rel.get("disc") and hasattr(cat, "disc_duration"):
            dur = cat.disc_duration(rel["path"])
    sib_paths = [s["path"] for s in sibs]

    if client is None and cfg.get("gemini_key"):
        client = GeminiClient(cfg["gemini_key"], cfg.get("gemini_model") or "gemini-flash-lite-latest")

    # ---------------- Layer 1: TMDB scene book
    matched = match_scenebook(book, t, rel=rel, dur=dur, align=make_aligner(cfg, rel, dur) if t["kind"] != "show" else None)
    if matched:
        added = []
        for sc in matched:
            pos = sc["pos"]
            if sc.get("needs_refine"):
                if client and rel:
                    refined = _refine_scene(client, t, rel, sib_paths, cfg, sc["name"], sc["name"], pos, dur, window=90.0, allow_ffmpeg=allow_ffmpeg, bd3d_path=bd3d_path)
                    if refined is not None:
                        pos = refined
                elif sc.get("diff_frac", 1.0) > 0.03:
                    continue
            se = {}
            if "season" in sc:
                se = {"season": sc["season"], "episode": sc["episode"]}
            if cat.store.has_scene_near(tid, pos, season=se.get("season"), episode=se.get("episode"), tol=45.0):
                continue
            sid = cat.store.add_scene(
                tid,
                sc["name"],
                pos,
                sc["release"],
                source="scene book",
                dur=sc.get("dur"),
                **se,
            )
            added.append({"sid": sid, "name": sc["name"], "pos": pos, **se})
        if added:
            cat.store.record_scene_attempt(tid, "ok", method="scenebook", count=len(added))
            cat.assemble()
            return {"ok": True, "added": added, "method": "scenebook",
                    "message": f"Added {len(added)} scene{'s' if len(added) != 1 else ''} from scene book"}
        if existing and (not client or t["kind"] == "show"):    # nothing more to ask
            cat.store.record_scene_attempt(tid, "ok", method="scenebook", count=0)
            return {"ok": True, "added": [], "method": "scenebook",
                    "message": "All scene book moments are already saved"}

    # ---------------- Layer 2: Gemini Vision auto-placer (films & concerts)
    if t["kind"] == "show":
        cat.store.record_scene_attempt(tid, "empty", method="scenebook", count=0)
        return {"ok": True, "added": [], "method": "none", "message": "Series not in the scene book"}

    if not client:
        return {
            "ok": True,
            "added": [],
            "method": "none",
            "message": "Not in the scene book; set gemini_key in foyer.ini to auto-find with Gemini Vision.",
        }

    if not dur or dur < 300:
        return {"ok": True, "added": [], "method": "none", "message": "Runtime not probed yet — try again in a moment"}

    store_dir = cfg.get("seekthumbs_store", "")
    store_lib = cfg.get("seekthumbs_library") or cfg.get("library", "")
    has_st = bool(store_dir) and has_seekthumbs(rel["path"], store_dir, store_lib, sib_paths=sib_paths)
    if not allow_ffmpeg and store_dir and not has_st:
        return {"ok": True, "added": [], "method": "deferred", "message": "Waiting for seekthumbs"}

    m = t.get("meta") or {}
    t_name = m.get("title") or t.get("title") or ""
    year = m.get("year") or t.get("year")
    hdr = "HDR" in (rel.get("chips") or []) or "DV" in (rel.get("chips") or []) or bool((rel.get("video") or {}).get("hdr"))

    # ---------------- the whole-film search, when seekthumbs has the film's frames (no stream reads at all)
    if has_st and (cfg.get("scene_search") or "whole") == "whole":
        n = whole_film_count(dur)
        if not n:
            return {"ok": True, "added": [], "method": "none", "message": "Too short for a scene search"}

        def pack_frames(times):
            return extract_frames(rel["path"], times, store_dir, store_lib, sib_paths=sib_paths, allow_ffmpeg=False)

        trace = []
        placed = whole_film_scenes(client, t_name, year, dur, pack_frames, existing, n, trace=trace,
                                   log=lambda msg: print(f"foyer: scenes in {t_name}: {msg}", flush=True))
        added = []
        for sc in placed:
            if cat.store.has_scene_near(tid, sc["pos"], tol=NEAR_S):
                sc["trace"]["why"] = f"within {int(NEAR_S)} s of a scene it already has"
                continue
            sid = cat.store.add_scene(tid, sc["name"], sc["pos"], rel["id"], source="Gemini Vision", dur=dur)
            added.append({"sid": sid, "name": sc["name"], "pos": sc["pos"]})
        for tr in trace:
            print(f"foyer: scenes in {t_name}: {tr['name']!r} @ {_fmt_stamp(tr['pos_s'])}: {tr.get('why')}", flush=True)
        cat.store.record_scene_attempt(tid, "ok" if added else "empty", method="gemini", count=len(added))
        if added:
            cat.assemble()
        return {"ok": True, "added": added, "method": "gemini", "search": "whole film", "tried": trace,
                "message": (f"Added {len(added)} scene{'s' if len(added) != 1 else ''} with Gemini Vision" if added
                            else "No scenes found")}

    if allow_ffmpeg:
        chapters = cat.chapters(rel["id"]) if hasattr(cat, "chapters") else []
    else:
        chapters = (getattr(cat, "_chapters", None) or {}).get(rel["id"], [])
    clip_names = [cat.titles[cid]["title"] for cid in (t.get("clips") or []) if cid in cat.titles]
    proposals = client.propose_scenes(
        t_name, year, dur,
        overview=m.get("overview") or "",
        genres=m.get("genres") or (),
        chapters=chapters,
        clip_names=clip_names,
        existing_scenes=existing,
    )
    n_pass_a = 12 if has_st else 8
    n_pass_b = 8 if has_st else 5
    ff_workers = 6 if not has_st else 4
    ff_timeout = 45 if not has_st else 60
    max_n = scene_count(dur)[1]

    def frames_for(times):
        return extract_frames(rel["path"], times, store_dir, store_lib, sib_paths=sib_paths, hdr=hdr, workers=ff_workers,
                              allow_ffmpeg=allow_ffmpeg, ffmpeg_timeout=ff_timeout, ffmpeg_tries=1, bd3d_path=bd3d_path)

    added, tried = [], []
    for prop in proposals[:max_n]:
        tr = {"name": prop["name"], "cue": prop.get("visual_cue")}
        tried.append(tr)
        pos = locate_in_window(client, t_name, year, prop, dur, frames_for, n_pass_a, n_pass_b, trace=tr)
        if pos is None:
            continue
        tr["pos"] = round(pos, 1)
        if cat.store.has_scene_near(tid, pos, tol=NEAR_S):
            tr["why"] = f"within {int(NEAR_S)} s of a scene it already has"
            continue
        sid = cat.store.add_scene(tid, prop["name"], pos, rel["id"], source="Gemini Vision", dur=dur)
        added.append({"sid": sid, "name": prop["name"], "pos": pos})
        tr["why"] = "added"
    for tr in tried:
        print(f"foyer: scenes in {t_name}: {tr['name']!r}: {tr.get('why')} (window {tr.get('window')}, "
              f"pass A {tr.get('a')}, pass B {tr.get('b')})", flush=True)

    cat.store.record_scene_attempt(tid, "ok" if added else "empty", method="gemini", count=len(added))
    if added:
        cat.assemble()
        return {"ok": True, "added": added, "method": "gemini", "tried": tried,
                "message": f"Added {len(added)} scene{'s' if len(added) != 1 else ''} with Gemini Vision"}
    return {"ok": True, "added": [], "method": "gemini", "tried": tried, "message": "No high-confidence scenes found"}
