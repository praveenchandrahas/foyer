"""The play log (plays.jsonl in the data folder): one line per sitting with a file, written when the player leaves it. The
watch history keeps only where each file stands now; this keeps when, for how long and how far, which is what the Insights
page draws. Append-only, and never needed for playing: a line that can't be written or read is skipped."""
import json
import os
import threading
import time

MIN_S = 30                          # less than this of a file was a glance, not a sitting
_lock = threading.Lock()


def path(data_dir):
    return os.path.join(data_dir, "plays.jsonl")


def append(data_dir, rec):
    try:
        with _lock, open(path(data_dir), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")
    except OSError as e:
        print("foyer: the play log wasn't written:", e, flush=True)


def read(data_dir):
    """Every sitting, oldest first: [{at, secs, id, title, kind, from, to, dur, scene, ...}]."""
    out = []
    try:
        with open(path(data_dir), encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and isinstance(r.get("at"), (int, float)) and isinstance(r.get("secs"), (int, float)):
                    out.append(r)
    except OSError:
        pass
    return out


def day(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))
