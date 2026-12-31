"""Story shapes, part 3, step 4 by Gemini: the reading packets (story.py) read by Google's Gemini API with the same
instructions the Claude readers had, word for word, so new films are read without anyone starting a reader.

Off unless `shapes_gemini_tier` says which tier the key's project is on: `free` reads at most FREE_PER_DAY films a day
(the free tier's limits, and Google may use free-tier inputs to improve its products); `paid` (a billing account linked
to the key's project, as with the Google AI Pro plan's monthly credits) reads every film waiting, one after another.
The tier is said, not guessed: the two differ in limits and in what Google may do with the text.

What is sent: each packet, that is the film's title, year, subtitle lines (dialogue and sound cues), its Wikipedia plot,
and its screenplay's scene headings and action when one was kept. Nothing else. The answer goes through the same checks
as a Claude reader's (story.check); one that fails is sent back once with what was wrong, then left for the next round.
Foyer fills in the bookkeeping (key, inputs, reader, date) itself; the reading is Gemini's. Nothing is read while a film
plays. `try_one` reads a film already read, without filing it, to compare the two readers."""
import datetime
import json
import os
import threading
import time
import urllib.error
import urllib.request

from . import story as storylib
from .autoscene import GEMINI_BASE, ApiError, AuthError, ModelError, RateLimitError, _extract_json
from .scenesearch import safe

FREE_PER_DAY = 20
PAID_PER_ROUND = 60                 # a round reads at most this many films (a guard, not a limit anyone should meet)
TIMEOUT_S = 600                     # a whole packet, read with thinking, can take minutes on a slow line
DEFAULT_MODEL = "gemini-flash-latest"
ADDENDUM = """

---

You are reading one packet, given below as JSON, instead of a folder of files. Do not write a file or run a command:
reply with the answer JSON only, in exactly the form above. Foyer fills in "key", "inputs", "reader" and "date" itself,
so copy them as given or leave them empty."""


def pearson(a, b):
    n = min(len(a), len(b))
    if n < 3:
        return None
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    if not va or not vb:
        return None
    return round(sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (va * vb) ** 0.5, 2)


class GeminiReader:
    def __init__(self, cfg, cat):
        self.cfg, self.cat = cfg, cat
        self.key = (cfg.get("gemini_key") or "").strip()
        self.tier = (cfg.get("shapes_gemini_tier") or "off").strip().lower()
        if self.tier not in ("free", "paid"):
            self.tier = "off"
        self.model = (cfg.get("shapes_gemini_model") or DEFAULT_MODEL).strip()
        self.path = os.path.join(cfg.get("data_dir") or "", "shapes", "gemini.json")
        self.lock = threading.Lock()
        self.state = {"busy": None, "error": None}
        self.log = self._load()

    # ------------------------------------------------------------ what is kept: films read today, tokens used
    def _load(self):
        try:
            with open(self.path) as f:
                j = json.load(f)
            if isinstance(j, dict):
                return j
        except (OSError, ValueError):
            pass
        return {}

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".tmp", "w") as f:
            json.dump(self.log, f, indent=1)
        os.replace(self.path + ".tmp", self.path)

    def _count(self, usage, filed):
        today = datetime.date.today().isoformat()
        if self.log.get("day") != today:
            self.log.update(day=today, today=0)
        self.log["today"] = self.log.get("today", 0) + 1
        tok = self.log.setdefault("tokens", {"in": 0, "out": 0, "thinking": 0})
        tok["in"] += usage.get("promptTokenCount") or 0
        tok["out"] += usage.get("candidatesTokenCount") or 0
        tok["thinking"] += usage.get("thoughtsTokenCount") or 0
        self.log["read"] = self.log.get("read", 0) + 1
        self.log["filed"] = self.log.get("filed", 0) + bool(filed)
        self._save()

    def read_today(self):
        return self.log.get("today", 0) if self.log.get("day") == datetime.date.today().isoformat() else 0

    # ------------------------------------------------------------ one call
    def ask(self, packet, problems=None):
        """Gemini's answer to one packet, as a dict, and the call's token counts. Raises autoscene's errors."""
        if not self.key:
            raise AuthError("no Gemini key (gemini_key or gemini_key_from in foyer.ini)")
        text = json.dumps(packet, ensure_ascii=False)
        parts = [{"text": text}]
        if problems:
            parts.append({"text": "Your previous answer to this packet could not be filed: " + "; ".join(problems)
                                  + ". Read it again and answer in exactly the form asked."})
        payload = {"systemInstruction": {"parts": [{"text": storylib.HOW_TO + ADDENDUM}]},
                   "contents": [{"role": "user", "parts": parts}],
                   "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}}
        req = urllib.request.Request(f"{GEMINI_BASE}/{self.model}:generateContent", data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", "x-goog-api-key": self.key}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                body = json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            try:
                detail = (json.loads(e.read().decode("utf-8", "replace")).get("error") or {}).get("message", "")[:200]
            except (ValueError, OSError):
                detail = ""
            finally:
                e.close()
            detail = detail.replace(self.key, "[redacted]")
            err = {401: AuthError, 403: AuthError, 404: ModelError, 429: RateLimitError}.get(e.code, ApiError)
            raise err(f"Gemini HTTP {e.code}: {detail or e.reason}")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise ApiError(f"Gemini request failed: {str(e).replace(self.key, '[redacted]')}")
        cands = body.get("candidates") or []
        out = "".join(p.get("text", "") for p in ((cands[0].get("content") or {}).get("parts") or []) if isinstance(p, dict)) if cands else ""
        if not out.strip():
            raise ApiError("Gemini returned no answer" + (f" ({cands[0].get('finishReason')})" if cands else ""))
        try:
            ans = _extract_json(out)
        except ValueError as e:
            raise ApiError(f"Gemini's answer isn't JSON: {e}")
        return ans, body.get("usageMetadata") or {}

    def read_packet(self, packet):
        """(answer with Foyer's bookkeeping filled in, what is still wrong with it, token counts summed). Asks once more
        with the problems when the first answer fails the checks."""
        used, problems, ans = {}, None, None
        for _ in range(2):
            ans, usage = self.ask(packet, problems)
            for k, v in usage.items():
                if isinstance(v, int):
                    used[k] = used.get(k, 0) + v
            if isinstance(ans, dict):
                ans.update(key=packet["key"], inputs=packet["inputs"], reader=f"gemini:{self.model}",
                           date=datetime.date.today().isoformat())
            problems = storylib.check(ans, packet)
            if not problems:
                break
        return ans, problems, used

    # ------------------------------------------------------------ the round
    def busy(self):
        return bool((self.cat.player.now or {}).get("playing"))

    def run(self):
        """Read the films waiting (story.packets) and file what passes. Number filed."""
        if self.tier == "off" or not self.key:
            return 0
        st = self.cat.story
        st.packets()
        names = sorted(n for n in os.listdir(st.to_read) if n.endswith(".json")) if os.path.isdir(st.to_read) else []
        filed = 0
        with self.lock:
            for n, name in enumerate(names):
                if self.busy() or n >= PAID_PER_ROUND or (self.tier == "free" and self.read_today() >= FREE_PER_DAY):
                    break
                try:
                    with open(os.path.join(st.to_read, name)) as f:
                        pk = json.load(f)
                except (OSError, ValueError):
                    continue
                self.state["busy"] = f"reading {pk.get('title') or pk.get('key')}"
                try:
                    ans, problems, used = self.read_packet(pk)
                except (RateLimitError, AuthError, ModelError) as e:
                    self.state.update(busy=None, error=str(e))
                    break                                   # the next round tries again
                except ApiError as e:
                    self.state["error"] = f"{pk.get('title')}: {e}"
                    continue
                if not problems:
                    os.makedirs(st.read, exist_ok=True)
                    with open(os.path.join(st.read, safe(pk["key"]) + ".json"), "w") as f:
                        json.dump(ans, f, ensure_ascii=False, indent=1)
                    got = st.import_()
                    filed += pk["key"] in got["filed"]
                else:
                    self.state["error"] = f"{pk.get('title')}: " + "; ".join(problems)
                self._count(used, not problems)
            self.state["busy"] = None
        return filed

    def try_one(self, key):
        """Read one film's packet without filing it, beside the story filed for it: {"title", "answer", "problems",
        "tokens", "filed", "r", "same_character", "turns": {name: [gemini slice, filed slice]}}."""
        t = next((x for x, _ in self.cat.shapes.films() if self.cat.score_key(x) == key), None)
        pk = self.cat.story.packet(t) if t else None
        if not pk:
            raise ValueError("that film can't be read now (no subtitles or arcs)")
        with self.lock:
            self.state["busy"] = f"trying {pk.get('title')}"
            try:
                ans, problems, used = self.read_packet(pk)
            finally:
                self.state["busy"] = None
            self._count(used, False)
        old = self.cat.story.filed["films"].get(key)
        out = {"title": pk.get("title"), "answer": ans, "problems": problems, "tokens": used, "filed": old}
        if old and not problems:
            out["r"] = pearson(ans["arc"], old["arc"])
            out["same_character"] = ans["main_character"].strip().lower() == old["main_character"].strip().lower()
            out["turns"] = {k: [ans["turning_points"][k]["slice"], old["turning_points"][k]["slice"]] for k, _, _ in storylib.TURNS}
        return out

    def status(self):
        return {"tier": self.tier, "model": self.model, "key": bool(self.key), "today": self.read_today(),
                "per_day": FREE_PER_DAY if self.tier == "free" else None, "read": self.log.get("read", 0),
                "filed": self.log.get("filed", 0), "tokens": self.log.get("tokens"), **self.state}
