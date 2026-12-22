"""Find where a scene sits inside a film or episode: grab frames across a time window (in parallel, HDR tone-mapped to
SDR, small) and tile them into one contact sheet, each frame labelled with its time. Looking at a sheet or two is enough
to place a scene to within a few seconds, without reading the whole file.

    python3 -m foyer_lib.scenefind sheet FILE START END STEP OUT.jpg     # START/END as seconds or h:mm:ss
    python3 -m foyer_lib.scenefind dur FILE
"""
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
           "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")


def secs(v):
    v = str(v)
    if ":" in v:
        s = 0.0
        for part in v.split(":"):
            s = s * 60 + float(part)
        return s
    return float(v)


def stamp(t):
    t = int(round(t))
    h, m, s = t // 3600, t % 3600 // 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, timeout=60)
    return float(out.stdout.strip() or 0)


def grab(path, t, dest, width=320, hdr=True, timeout=150, tries=2):
    """One frame at t seconds. A debrid mount can take a minute or more to serve a cold part of a file, so it waits, and
    tries once more before calling the frame unreadable."""
    vf = (TONEMAP if hdr else "") + f"scale={width}:-2"
    for _ in range(tries):
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-vf", vf, "-q:v", "5", dest],
                           capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            continue
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            return True
    return False


def sheet(path, start, end, step, out, cols=6, width=320, hdr=True, workers=6):
    from PIL import Image, ImageDraw, ImageFont
    times = []
    t = start
    while t <= end + 1e-6:
        times.append(t)
        t += step
    tmp = tempfile.mkdtemp(prefix="scenefind-")
    files = [os.path.join(tmp, f"{i:04d}.jpg") for i in range(len(times))]
    with ThreadPoolExecutor(workers) as ex:
        ok = list(ex.map(lambda a: grab(path, a[0], a[1], width, hdr), zip(times, files)))
    imgs = [Image.open(f) if good else None for f, good in zip(files, ok)]
    h = next((im.height for im in imgs if im), int(width * 9 / 16))
    rows = (len(times) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * width, rows * (h + 22)), (12, 12, 14))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 15)
    except OSError:
        font = ImageFont.load_default()
    for i, (t, im) in enumerate(zip(times, imgs)):
        x, y = (i % cols) * width, (i // cols) * (h + 22)
        if im:
            canvas.paste(im.resize((width, h)), (x, y + 22))
        draw.text((x + 6, y + 3), stamp(t) + ("" if im else "  (unreadable)"), fill=(246, 214, 144), font=font)
    canvas.save(out, quality=82)
    for f in files:
        if os.path.exists(f):
            os.remove(f)
    os.rmdir(tmp)
    return sum(ok), len(times)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "dur":
        print(duration(a[1]))
    elif a and a[0] == "sheet":
        n, total = sheet(a[1], secs(a[2]), secs(a[3]), secs(a[4]), a[5], cols=int(a[6]) if len(a) > 6 else 6)
        print(f"{n}/{total} frames -> {a[5]}")
    else:
        print(__doc__)
