#!/usr/bin/env python3
"""Screenshots of a running Foyer (normally the demo library from tools/demo.py) for the README.

    python3 tools/screenshots.py OUT_DIR [BASE_URL]

Runs its own headless Chrome with a throwaway profile, so your browser and its data are never touched. Needs
google-chrome (or chromium) and the `websockets` Python package.
"""
import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

W, H = 1600, 1000


def chrome():
    for c in ("google-chrome", "chromium", "chromium-browser"):
        if shutil.which(c):
            return c
    sys.exit("no Chrome or Chromium found")


async def shoot(ws_url, shots, out, base):
    import websockets
    async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            my = n
            await ws.send(json.dumps({"id": my, "method": method, "params": params}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == my:
                    return m.get("result", {})

        await call("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=1, mobile=False)
        for name, route, wait in shots:
            await call("Page.navigate", url=base + "/" + route)
            await asyncio.sleep(wait)
            img = await call("Page.captureScreenshot", format="png")
            with open(os.path.join(out, name + ".png"), "wb") as f:
                f.write(base64.b64decode(img["data"]))
            print(name)


def main():
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots")
    base = (sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8687").rstrip("/")
    os.makedirs(out, exist_ok=True)
    items = json.load(urllib.request.urlopen(base + "/api/library"))["items"]
    by = {i["t"]: i["id"] for i in items}
    film = by.get("Tidewater") or next(i["id"] for i in items if i["k"] == "film")
    show = by.get("The Lantern Coast") or next((i["id"] for i in items if i["k"] == "show"), film)
    shots = [("home", "", 3.5), ("films", "#/films", 3), ("title", f"#/t/{film}", 3), ("versions", f"#/t/{film}?at=versions", 3),
             ("series", f"#/t/{show}?at=scenes", 3), ("search", "#/search?q=dir%3Akovalenko", 2.5), ("showcase", "#/showcase", 2.5)]
    prof = tempfile.mkdtemp(prefix="foyer-shots-")
    port = 9333
    p = subprocess.Popen([chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", f"--user-data-dir={prof}",
                          f"--remote-debugging-port={port}", f"--window-size={W},{H}", "about:blank"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                ws = next(t["webSocketDebuggerUrl"] for t in tabs if t.get("type") == "page")
                break
            except (OSError, StopIteration, ValueError):
                time.sleep(0.2)
        else:
            sys.exit("Chrome didn't start")
        asyncio.run(shoot(ws, shots, out, base))
    finally:
        p.terminate()
        p.wait(10)
        shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    main()
