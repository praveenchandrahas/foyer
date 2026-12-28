"""The size limit on the picture cache: what goes first, what is never touched."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import cachelimit, tmdb  # noqa: E402

DAY = 86400


class Limit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.now = tmp.name, time.time()

    def put(self, rel, size=1000, age_days=0.0):
        p = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"x" * size)
        os.utime(p, (self.now - age_days * DAY,) * 2)
        return p

    def left(self):
        return sorted(os.path.relpath(os.path.join(dp, f), self.dir) for dp, _, fs in os.walk(self.dir) for f in fs)

    def test_the_pictures_served_longest_ago_go_first_down_to_nine_tenths(self):
        for i in range(10):                                         # 10 pictures of 1000 bytes; a.jpg is the oldest
            self.put(f"img/w342/{'abcdefghij'[i]}.jpg", age_days=10 - i)
        self.put("thumb/0123456789ab-60.jpg", age_days=0.5)
        total, removed = cachelimit.prune(self.dir, 8000, self.now)
        self.assertEqual((total, removed), (7000, 4))               # 11000 > 8000: down to at most 7200
        self.assertEqual(self.left(), ["img/w342/e.jpg", "img/w342/f.jpg", "img/w342/g.jpg", "img/w342/h.jpg", "img/w342/i.jpg",
                                       "img/w342/j.jpg", "thumb/0123456789ab-60.jpg"])

    def test_within_the_limit_or_without_one_nothing_is_removed(self):
        for i in range(5):
            self.put(f"img/w342/{i}.jpg", age_days=300)
        self.assertEqual(cachelimit.prune(self.dir, 5000, self.now), (5000, 0))
        self.assertEqual(cachelimit.prune(self.dir, 0, self.now), (5000, 0))
        self.assertEqual(len(self.left()), 5)

    def test_only_pictures_are_touched_and_old_markers_and_leftovers_are_cleared(self):
        keep = [self.put("scan.json", 50_000, 400), self.put("streams.json", 50_000, 400), self.put("foyer.log", 50_000, 400),
                self.put("thumb/aaaaaaaaaaaa.jpg.fail", 0, 0.5),    # this frame failed today: still not to be tried again
                self.put("img/w342/new.jpg.tmp", 10, 0)]            # being written right now
        self.put("thumb/bbbbbbbbbbbb.jpg.fail", 0, 3)               # failed days ago: the marker means nothing now
        self.put("thumb/cccccccccccc.jpg.139872.tmp.jpg", 10, 1)    # left behind by a crash
        self.put("img/w342/x.jpg", 1000, 2)
        self.assertEqual(cachelimit.prune(self.dir, 500, self.now), (0, 1))
        self.assertEqual(self.left(), sorted(os.path.relpath(p, self.dir) for p in keep))

    def test_a_picture_that_is_still_asked_for_is_not_the_one_that_goes(self):
        old = self.put("img/w342/old.jpg", age_days=30)
        self.put("img/w342/older.jpg", age_days=40)
        self.put("img/w342/recent.jpg", age_days=5)
        self.assertEqual(tmdb.image(self.dir, "w342", "/older.jpg"), os.path.join(self.dir, "img/w342/older.jpg"))   # a page shows it
        self.assertLess(time.time() - os.path.getmtime(os.path.join(self.dir, "img/w342/older.jpg")), 60)
        cachelimit.prune(self.dir, 2500)
        self.assertEqual(self.left(), ["img/w342/older.jpg", "img/w342/recent.jpg"])
        self.assertFalse(os.path.exists(old))

    def test_serving_a_picture_again_the_same_day_writes_nothing(self):
        p = self.put("img/w342/a.jpg", age_days=0.5)
        before = os.path.getmtime(p)
        cachelimit.used(p)
        self.assertEqual(os.path.getmtime(p), before)
        cachelimit.used(os.path.join(self.dir, "img/w342/gone.jpg"))            # and a picture that is gone is no error

    def test_the_setting_and_what_settings_shows(self):
        self.put("img/w342/a.jpg", 2_000_000, 9)
        self.put("img/w342/b.jpg", 2_000_000, 1)
        lim = cachelimit.Limit({"cache_dir": self.dir, "cache_mb": 3.0})
        self.assertEqual(lim.status()["mb"], None)                              # not measured yet
        with mock.patch("builtins.print"):
            lim.run()
        self.assertEqual((lim.status()["mb"], lim.status()["limit"]), (2, 3))
        self.assertEqual(self.left(), ["img/w342/b.jpg"])
        off = cachelimit.Limit({"cache_dir": self.dir, "cache_mb": 0})
        off.run()
        self.assertEqual((off.status()["mb"], off.status()["limit"]), (2, 0))


if __name__ == "__main__":
    unittest.main()
