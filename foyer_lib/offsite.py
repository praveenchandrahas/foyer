"""Copy the saved state (lists, history, scenes), the play log, the blind tests' results, the films' scores and the state's daily copies off this disk with rclone: soon after a start, then every
hour if something changed; foyer.ini and the scene book go along, so the other end should be private if it holds keys. Nothing is ever deleted there."""
import os
import shutil
import subprocess
import threading
import time

from . import config

EVERY_S = 3600
FIRST_S = 60
LATE_S = 3 * 24 * 3600              # no copy for this long: the page says so


class Offsite:
    def __init__(self, cfg, store):
        self.to, self.src, self.store = cfg.get("backup_to") or "", cfg["data_dir"], store
        self.book = cfg.get("scenebook") or ""
        self.ok_at, self.error, self.sent, self.since = 0, None, None, time.time()

    def start(self):
        if self.to:
            threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        time.sleep(FIRST_S)
        while True:
            self.run()
            time.sleep(EVERY_S)

    def run(self):
        """One copy, if the state changed since the last one. True when the other end is up to date."""
        try:
            ini = config.CONFIG
            log = os.path.join(self.src, "plays.jsonl")
            tests = os.path.join(self.src, "blind.jsonl")
            games = os.path.join(self.src, "where.jsonl")
            scores = os.path.join(self.src, "scores")
            mtime = (os.path.getmtime(os.path.join(self.src, "state.json")), os.path.getmtime(ini) if os.path.exists(ini) else 0,
                     os.path.getmtime(self.book) if self.book and os.path.exists(self.book) else 0,
                     os.path.getmtime(log) if os.path.exists(log) else 0,
                     os.path.getmtime(tests) if os.path.exists(tests) else 0,
                     os.path.getmtime(games) if os.path.exists(games) else 0,
                     max((e.stat().st_mtime for e in os.scandir(scores)), default=0) if os.path.isdir(scores) else 0)
        except OSError:
            return False
        if mtime == self.sent:
            self.ok_at = time.time()
            return True
        exe = shutil.which("rclone")
        try:
            if not exe:
                raise OSError("rclone isn't installed")
            jobs = [["copy", self.src, self.to, "--include", "/state.json", "--include", "/plays.jsonl", "--include", "/blind.jsonl", "--include", "/where.jsonl", "--include", "/backups/state-*.json",
                     "--include", "/scores/*.json.gz"]]
            if mtime[1]:
                jobs.append(["copyto", os.path.realpath(ini), self.to.rstrip("/") + "/foyer.ini"])
            if mtime[2]:
                jobs.append(["copyto", os.path.realpath(self.book), self.to.rstrip("/") + "/scenebook.json"])
            for job in jobs:
                r = subprocess.run([exe] + job + ["--contimeout", "20s", "--timeout", "60s", "--retries", "2"], capture_output=True, text=True, timeout=600,
                                   stdin=subprocess.DEVNULL)
                if r.returncode:
                    raise OSError((r.stderr.strip().splitlines() or ["rclone failed"])[-1][-300:])
        except (OSError, subprocess.TimeoutExpired) as e:
            self.error = str(e)
            print("foyer: the backup copy failed:", self.error, flush=True)
            if time.time() - (self.ok_at or self.since) > LATE_S and not self.store.notice:
                self.store.notice = f"Your lists and history haven't been copied to {self.to} for days: {self.error}"
            return False
        self.sent, self.ok_at, self.error = mtime, time.time(), None
        return True

    def status(self):
        return {"to": self.to, "at": self.ok_at, "error": self.error} if self.to else None
