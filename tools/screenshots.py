#!/usr/bin/env python3
"""Screenshots of a running Foyer (normally the demo library from tools/demo.py) for the README.

    python3 tools/demo.py /tmp/foyer-demo                  # the room view prints its layout's path: keep it short and neutral
    FOYER_CONFIG=/tmp/foyer-demo/foyer.ini ./foyer serve &
    python3 tools/demo.py --seed                           # a My List and saved scenes
    python3 tools/screenshots.py OUT_DIR [BASE_URL]

Runs its own headless Chrome with a throwaway profile, so your browser and its data are never touched. Needs
google-chrome (or chromium) and the `websockets` Python package; with Pillow the pictures are saved as JPEG, else PNG.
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
        for name, route, wait, *js in shots:
            await call("Page.navigate", url=base + "/" + route)
            await asyncio.sleep(wait)
            if js:                                  # put the page in the state worth showing: a hover, a moment, an open panel
                await call("Runtime.evaluate", expression=js[0])
                await asyncio.sleep(1)
            img = base64.b64decode((await call("Page.captureScreenshot", format="png"))["data"])
            save(img, os.path.join(out, name))
            print(name)


def save(png, path):
    try:
        import io
        from PIL import Image
    except ImportError:
        with open(path + ".png", "wb") as f:
            f.write(png)
        return
    Image.open(io.BytesIO(png)).convert("RGB").save(path + ".jpg", quality=84, optimize=True, progressive=True)


def hover(canvas, frac, top=330):
    """JavaScript: scroll a canvas to `top` px down the window, and put the pointer over it `frac` of the way across."""
    return (f"(() => {{ const c = document.getElementById({json.dumps(canvas)}); if (!c) return;"
            f" window.scrollBy(0, c.getBoundingClientRect().top - {top}); const r = c.getBoundingClientRect();"
            f" c.dispatchEvent(new MouseEvent('mousemove', {{ clientX: r.left + r.width * {frac}, clientY: r.top + 20, bubbles: true }})); }})()")


def loudest(base, tid, start, end):
    """The second, well inside a stretch, where the speakers were sent the most, from the title's recorded score (or its start)."""
    p = json.load(urllib.request.urlopen(f"{base}/api/room/{tid}?from={start}&to={end}"))
    lo, hi = start + (end - start) * .2, end - (end - start) * .2
    power = {int(k): sum(10 ** (v / 10) for v in r if v is not None) for k, r in p["rows"].items() if r and lo <= int(k) <= hi}
    return max(power, key=power.get) if power else start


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
    # the measured pages: the film's score (pointing at a saved scene when it has one), Ask the library, the room replaying
    # the stretch with the most sound overhead at its loudest second, and the blind tests with the latest one open
    try:
        lanes = json.load(urllib.request.urlopen(f"{base}/api/lanes/{film}"))
    except OSError:                                 # nothing measured for this film: no score to show
        lanes = None
    if lanes:
        marks = [x["pos"] for x in json.load(urllib.request.urlopen(f"{base}/api/title/{film}")).get("scenes") or [] if x.get("season") is None]
        at = (marks[-1] if marks else lanes["dur"] * .6) / max(1, lanes["dur"])
        shots.append(("score", f"#/t/{film}?at=score", 3.5, hover("lanes-cv", round(at, 4))))
    shots.append(("ask", "#/ask", 3))
    top = next(iter(q["films"] for q in json.load(urllib.request.urlopen(base + "/api/ask"))["questions"] if q["id"] == "overhead" and q["films"]), None)
    if top:
        x = top[0]
        sec = loudest(base, x["tid"], x["start"], x["end"])
        shots.append(("room", f"#/room?id={x['tid']}&from={x['start']}&to={x['end']}", 3,
                      f"(() => {{ const r = document.getElementById('room-t'); if (r) {{ r.value = {sec}; r.dispatchEvent(new Event('input')); }} }})()"))
    shots.append(("blind", "#/blind", 3, "document.querySelector('#blind-past details')?.setAttribute('open', '')"))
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
