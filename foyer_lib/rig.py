"""The theatre's sound, through theater-ctld (Roomtone's local status and control daemon, http://127.0.0.1:8765).

Foyer changes nothing about the sound itself. It asks theater-ctld, which asks `eq`, which is the router: the one thing that
changes the audio path. So every rule that daemon has still holds when the button is pressed here: its fixed table of
actions, "this is already set", one action at a time, and its question before anything that brings about a second of
silence or makes the sound louder while a film is on. Foyer passes that question on to the page and sends the answer back.

The daemon's write token is read from its own file (0600, the same user) for each action; it stays in this process and
never reaches the page. The daemon answers only to its own name, so every request says Host: 127.0.0.1:<its port>.
None of this is offered to another computer: server.py keeps these routes for this one (see local())."""
import http.client
import json
import os
import time
import urllib.parse

ACTIONS = {"eq": ("value",), "mode": ("value",), "flavour": ("kind", "value"), "engine": ("value",)}     # what may be passed on, and nothing else
TIMEOUT_S = 4
ACTION_TIMEOUT_S = 40               # the daemon gives `eq` 30 s


class Rig:
    def __init__(self, cfg):
        u = urllib.parse.urlsplit(cfg.get("rig_url") or "")
        self.host, self.port = (u.hostname, u.port or 8765) if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost") else (None, None)
        self.token_file = os.path.expanduser(cfg.get("rig_token_from") or "~/.local/state/theater/ctl-token")
        self.seen, self.at = None, 0.0

    def on(self):
        return bool(self.host)

    def address(self):
        return f"http://{self.host}:{self.port}" if self.host else None

    def _ask(self, method, path, body=None, token=None, timeout=TIMEOUT_S):
        c = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        head = {"Host": f"127.0.0.1:{self.port}"}
        if body is not None:
            head["Content-Type"] = "application/json"
        if token:
            head["X-Theater-Token"] = token
        try:
            c.request(method, path, body=None if body is None else json.dumps(body).encode(), headers=head)
            r = c.getresponse()
            j = json.loads(r.read(4_000_000).decode("utf-8", "replace") or "{}")
            return r.status, j if isinstance(j, dict) else {}
        finally:
            c.close()

    def status(self):
        """What the rig is doing, as theater-ctld tells it, with `ok`; or {"ok": False, "why": ...} when it doesn't answer."""
        if not self.on():
            return {"ok": False, "off": True, "why": "rig_url is empty in foyer.ini"}
        if self.seen is not None and time.time() - self.at < 0.8:           # several polls a second ask once
            return self.seen
        try:
            code, j = self._ask("GET", "/v1/status")
            out = {"ok": True, **j} if code == 200 else {"ok": False, "why": f"theater-ctld answered {code}"}
        except (OSError, ValueError, http.client.HTTPException) as e:
            out = {"ok": False, "why": f"theater-ctld isn't answering at {self.address()} ({type(e).__name__})"}
        if out["ok"]:
            out["page"] = self.address()
        self.seen, self.at = out, time.time()
        return out

    def act(self, req):
        """Pass one action on. (http status, body): the daemon's own, so its "confirm" question (409) reaches the page."""
        a = req.get("action")
        if a not in ACTIONS:
            return 400, {"ok": False, "error": "unknown action"}
        body = {"action": a, **{k: req.get(k) for k in ACTIONS[a]}}
        if req.get("confirm") is True:
            body["confirm"] = True
        if not self.on():
            return 503, {"ok": False, "error": "rig_url is empty in foyer.ini"}
        try:
            with open(self.token_file) as f:
                token = f.read().strip()
        except OSError:
            return 503, {"ok": False, "error": "theater-ctld's token file can't be read; is it installed for this user?"}
        try:
            code, j = self._ask("POST", "/v1/action", body, token, ACTION_TIMEOUT_S)
        except (OSError, ValueError, http.client.HTTPException) as e:
            return 502, {"ok": False, "error": f"theater-ctld didn't answer ({type(e).__name__})"}
        self.at = 0.0                                                        # what it shows next is asked afresh
        return code, j

    def levels(self):
        """The per-speaker level stream (server-sent events), passed on as it comes: an iterator of bytes. Raises OSError."""
        c = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            c.request("GET", "/v1/levels", headers={"Host": f"127.0.0.1:{self.port}", "Accept": "text/event-stream"})
            r = c.getresponse()
            if r.status != 200:
                raise OSError(f"theater-ctld answered {r.status}")
            while True:
                b = r.read1(8192)
                if not b:
                    return
                yield b
        finally:
            c.close()
