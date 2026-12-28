"""Keep the pictures Foyer has fetched or grabbed (TMDB's images, frames from the films) within a size. When they outgrow it,
the ones served longest ago are removed first, down to nine tenths of the limit; any of them is fetched or grabbed again when
a page next asks for it. Only cache_dir/img and cache_dir/thumb are touched."""
import os
import threading
import time

FOLDERS = ("img", "thumb")
EVERY_S = 6 * 3600
FIRST_S = 120
TOUCH_S = 24 * 3600                 # a picture's time is moved on at most this often: one stat for most requests
FAIL_S = 24 * 3600                  # how long a "this frame couldn't be read" marker counts (see Catalog._make_thumb)
TMP_S = 3600                        # a half-written file this old was left behind by a crash
LOW = 0.9


def used(path):
    """A cached picture was served: note when, so the ones nobody has asked for can be told apart."""
    try:
        if time.time() - os.path.getmtime(path) > TOUCH_S:
            os.utime(path)
    except OSError:
        pass


def prune(cache_dir, limit_bytes, now=None):
    """Remove stale markers and leftovers, then the pictures served longest ago until the rest fit. limit_bytes 0: no limit.
    Returns (bytes kept, pictures removed)."""
    now = now or time.time()
    kept, total, removed = [], 0, 0
    for folder in FOLDERS:
        for dp, _, fns in os.walk(os.path.join(cache_dir, folder)):
            for fn in fns:
                p = os.path.join(dp, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                age = now - st.st_mtime
                if (fn.endswith(".fail") and age > FAIL_S) or (".tmp" in fn and age > TMP_S):
                    _remove(p)
                elif not fn.endswith(".fail") and ".tmp" not in fn:
                    kept.append((st.st_mtime, st.st_size, p))
                    total += st.st_size
    if limit_bytes and total > limit_bytes:
        for _, size, p in sorted(kept):
            if total <= limit_bytes * LOW:
                break
            if _remove(p):
                total -= size
                removed += 1
    return total, removed


def _remove(path):
    try:
        os.remove(path)
        return True
    except OSError:
        return False


class Limit:
    def __init__(self, cfg):
        self.dir, self.limit = cfg["cache_dir"], int(float(cfg.get("cache_mb") or 0) * 1e6)
        self.bytes, self.at = None, 0

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        time.sleep(FIRST_S)
        while True:
            self.run()
            time.sleep(EVERY_S)

    def run(self):
        try:
            self.bytes, removed = prune(self.dir, self.limit)
            self.at = int(time.time())
            if removed:
                print(f"foyer: removed {removed} pictures nobody had asked for lately; {self.bytes / 1e6:.0f} MB are kept", flush=True)
        except Exception as e:                      # tidying up must never be what stops
            print("foyer: the picture cache wasn't checked:", repr(e), flush=True)

    def status(self):
        return {"mb": None if self.bytes is None else round(self.bytes / 1e6), "limit": round(self.limit / 1e6), "at": self.at}
