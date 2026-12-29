#!/usr/bin/env python3
"""A stand-in for rclone's copy between two local folders, honouring --include. Each call is logged to FAKE_RCLONE_LOG;
FAKE_RCLONE_SLEEP makes it slow (to be stopped), FAKE_RCLONE_FAIL makes it fail with that message."""
import fnmatch
import json
import os
import shutil
import sys
import time

args = sys.argv[1:]
with open(os.environ["FAKE_RCLONE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
if os.environ.get("FAKE_RCLONE_SLEEP"):
    time.sleep(float(os.environ["FAKE_RCLONE_SLEEP"]))
if os.environ.get("FAKE_RCLONE_FAIL"):
    print("ERROR : " + os.environ["FAKE_RCLONE_FAIL"], file=sys.stderr)
    sys.exit(7)
op, src, dst = args[0], args[1], args[2]
if not os.path.isdir(src):
    print("ERROR : directory not found", file=sys.stderr)
    sys.exit(3)
inc = [args[i + 1].lstrip("/") for i, a in enumerate(args) if a == "--include"]
for root, _, files in os.walk(src):
    for name in files:
        rel = os.path.relpath(os.path.join(root, name), src)
        if any(fnmatch.fnmatch(rel, pat) for pat in inc):
            os.makedirs(os.path.dirname(os.path.join(dst, rel)), exist_ok=True)
            shutil.copy2(os.path.join(root, name), os.path.join(dst, rel))
