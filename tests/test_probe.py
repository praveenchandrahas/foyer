"""The two threads that read every file's tracks: what they do when ffprobe can't be started, or a file brings trouble."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from foyer_lib import probe  # noqa: E402

GOOD = json.dumps({"format": {"duration": "5400.0"}, "streams": [
    {"codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 2160},
    {"codec_type": "audio", "codec_name": "truehd", "channels": 8, "tags": {"language": "eng"}, "disposition": {"default": 1}}]}).encode()


def rel(name):
    return {"path": f"/library/{name}.mkv", "size": 1, "mtime": 1}


class Reader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.run = mock.patch.object(probe.subprocess, "run").start()
        self.addCleanup(mock.patch.stopall)
        self.say = mock.patch("builtins.print").start()
        self.p = probe.Prober(self.dir)

    def settle(self):
        end = time.time() + 10
        while time.time() < end:
            st = self.p.status()
            if not st["queued"] and not st["active"]:
                return st
            time.sleep(0.01)
        self.fail(f"the readers never finished: {self.p.status()}")

    def test_without_ffprobe_no_file_is_called_unreadable_and_reading_starts_again_once_it_is_there(self):
        self.run.side_effect = FileNotFoundError(2, "No such file or directory", "ffprobe")
        films = [rel(n) for n in "abcdef"]
        self.p.want(films)
        st = self.settle()
        self.assertEqual(st["known"], 0)                         # nothing was learnt about the files
        self.assertEqual(self.p.db, {})
        self.assertIn("ffprobe couldn't be started", st["error"])
        self.assertLessEqual(self.run.call_count, 2)             # one try per thread, not one per file
        self.assertEqual(len([c for c in self.say.call_args_list if "ffprobe" in str(c)]), 1)   # and one line in the log
        self.run.side_effect = None                              # ffmpeg gets installed; the next scan asks again
        self.run.return_value = mock.Mock(returncode=0, stdout=GOOD, stderr=b"")
        self.p.want(films)
        st = self.settle()
        self.assertEqual((st["known"], st["error"]), (6, None))
        self.assertEqual(self.p.get(films[0])["dur"], 5400)

    def test_a_file_that_brings_trouble_is_left_out_and_the_rest_are_read(self):
        def run(cmd, **k):
            if cmd[-1].endswith("/b.mkv"):
                raise RuntimeError("something nobody expected")
            return mock.Mock(returncode=0, stdout=GOOD, stderr=b"")
        self.run.side_effect = run
        self.p.want([rel(n) for n in "abc"])
        st = self.settle()
        self.assertEqual(sorted(os.path.basename(p) for p in self.p.db), ["a.mkv", "c.mkv"])
        self.assertEqual((st["active"], st["known"]), (0, 2))

    def test_a_failed_save_is_made_up_for_by_the_next_one(self):
        self.run.return_value = mock.Mock(returncode=0, stdout=GOOD, stderr=b"")
        with mock.patch.object(probe.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.p.want([rel("a")])
            self.settle()
        self.assertFalse(os.path.exists(self.p.path))
        self.p.want([rel("b")])
        self.settle()
        with open(self.p.path) as f:
            self.assertEqual(sorted(json.load(f)), ["/library/a.mkv", "/library/b.mkv"])


if __name__ == "__main__":
    unittest.main()
