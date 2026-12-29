#!/usr/bin/env python3
"""A fictional library for trying Foyer and for its screenshots: no real films, no real artwork, no network.

    python3 tools/demo.py [DIR]           # build it (default ~/.cache/foyer-demo), then:
    FOYER_CONFIG=DIR/foyer.ini ./foyer serve
    python3 tools/demo.py --seed          # with it running: a My List, a few scenes, a random intro

Film files are sparse (they take no disk space; they can't be played). Titles, people, posters, backdrops, logos, track
lists, watch history and scenes are all made up here, and so are the measurements: the picture lanes, the recorded scores,
the room's speaker layout and the blind tests. Needs Pillow for the artwork.
"""
import json
import math
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from foyer_lib import names  # noqa: E402

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont  # noqa: E402

FONTS = {
    "sans": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "cond": "/usr/share/fonts/truetype/roboto/unhinted/RobotoCondensed-Bold.ttf",
    "serif": "/usr/share/fonts/truetype/ibm-plex/IBMPlexSerif-Bold.ttf",
    "serif2": "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
}

# title, year, genres, director, runtime, rating, hue, motif, font, picture/sound, overview, tagline, extra
FILMS = [
    ("The Glass Meridian", 2019, ["Science Fiction", "Drama"], "Ines Kovalenko", 152, 8.3, 200, "planet", "serif",
     "4k-dv-atmos", "When a ring of glass satellites begins to sing, a disgraced engineer must decide whether the signal is a warning or an invitation.",
     "Every orbit ends somewhere.", {"collection": "The Meridian Saga"}),
    ("Meridian: Afterlight", 2023, ["Science Fiction", "Adventure"], "Ines Kovalenko", 166, 8.1, 215, "rings", "serif",
     "4k-dv-atmos", "Years after the Meridian fell silent, its last keeper follows a fading light to the edge of the system.",
     "The light remembers.", {"collection": "The Meridian Saga"}),
    ("Glasswing", 2026, ["Science Fiction", "Thriller"], "Ines Kovalenko", 138, 7.9, 185, "wing", "cond",
     "4k-dv-atmos", "A test pilot wakes inside an aircraft that flies itself, and it has already chosen its destination.",
     "Built to fly. Not to land.", {}),
    ("Tidewater", 2017, ["War", "Drama", "History"], "Halden Brooks", 107, 7.8, 32, "sea", "serif2",
     "imax-hybrid", "Three soldiers, one beach and the tide that decides who goes home — told over a single week, a single day and a single hour.",
     "The tide waits for no one.", {}),
    ("The Long Orbit", 2016, ["Science Fiction", "Adventure"], "Halden Brooks", 169, 8.6, 230, "orbit", "serif2",
     "imax-dtshd", "A crew of four leaves a dying Earth for a wormhole beyond Saturn, and time itself becomes the enemy.",
     "Home is a direction.", {}),
    ("Northbound Static", 2021, ["Thriller", "Mystery"], "Mara Ekwueme", 118, 7.4, 350, "lines", "cond",
     "4k-dtsx", "A night-shift radio operator hears her own voice on a frequency nobody uses.", "Someone is listening.", {}),
    ("Saltwind", 2015, ["Adventure", "Drama"], "Tomas Vierra", 131, 7.6, 25, "dunes", "serif",
     "4k-hdr-truehd", "A caravan crosses a salt desert to reach a city that may no longer exist.", "Follow the wind.", {}),
    ("The Quiet Engine", 2020, ["Science Fiction"], "Mara Ekwueme", 124, 7.2, 160, "grid", "cond",
     "4k-dv-atmos", "In a city powered by silence, a sound engineer discovers what the hum was hiding.", "Listen closer.", {}),
    ("Ember Protocol", 2022, ["Action", "Thriller"], "Dax Okafor", 128, 7.0, 12, "sparks", "cond",
     "4k-dv-atmos", "An extraction goes wrong over a burning refinery, and the only way out is through the fire.", "No retreat.", {}),
    ("Paper Lanterns", 2018, ["Animation", "Family"], "Yuki Arden", 96, 8.0, 40, "lanterns", "serif",
     "4k-hdr-atmos", "A girl made of folded paper floats down a river of lights to find the hands that made her.", "Every fold tells a story.", {}),
    ("Fathom", 2024, ["Documentary"], "Lena Marsh", 94, 8.4, 195, "deep", "sans",
     "4k-dv-atmos", "Eleven kilometres down, cameras built for this film meet creatures no one has filmed before.", "The last unknown place.", {}),
    ("Halcyon Road", 2013, ["Drama"], "Tomas Vierra", 112, 7.3, 45, "road", "serif2",
     "1080-dtshd", "Two estranged brothers drive their father's ashes across the country in his old car.", "Some roads lead back.", {}),
    ("Cinder & Ash", 2019, ["Fantasy", "Adventure"], "Yuki Arden", 141, 7.5, 5, "moon", "serif",
     "4k-dv-atmos", "A blacksmith's daughter forges a blade from a fallen star and wakes the dragon it was meant to slay.", "Forged in starfire.", {}),
    ("Monsoon Kings", 2022, ["Action", "Drama"], "R. Venkatesh", 182, 8.0, 28, "rain", "cond",
     "4k-dv-atmos-te", "Two rebels, one river and a monsoon that will not end until the old king falls.", "Rise with the rain.", {"lang": "te"}),
    ("Iron Choir", 2012, ["Action", "Science Fiction"], "Dax Okafor", 133, 6.9, 210, "mech", "cond",
     "1080-dtshd", "When the city's machines start singing in unison, a mechanic is the only one who can hear the wrong note.", "Sing or break.", {}),
    ("Wildlight", 2025, ["Adventure", "Family"], "Lena Marsh", 104, 7.7, 120, "forest", "serif",
     "4k-dv-atmos-3d", "A boy and a firefly the size of a lantern cross an enchanted forest before the last light goes out.", "Follow the glow.", {}),
    ("Beneath the Signal", 2021, ["Horror", "Mystery"], "Mara Ekwueme", 101, 6.8, 280, "static", "sans",
     "4k-hdr-atmos", "A research station loses contact with the surface, and something below starts answering.", "Don't answer.", {}),
    ("Velvet Hour", 2014, ["Drama", "Romance"], "Celine Hart", 119, 7.4, 330, "sunset", "serif2",
     "1080-truehd", "A jazz pianist gets one evening to play the song she never finished.", "One last song.", {}),
    ("Atlas of Small Things", 2023, ["Animation", "Adventure"], "Yuki Arden", 99, 8.2, 90, "islands", "serif",
     "4k-hdr-atmos", "A mapmaker the size of a thimble charts the wild country under the kitchen floor.", "Big world. Small hero.", {}),
    ("Red Harbour", 2010, ["Thriller", "Crime"], "Celine Hart", 116, 7.1, 355, "harbour", "serif2",
     "1080-dtshd", "A harbour pilot finds a ship that left port forty years ago, its cargo still warm.", "Some ships come back.", {}),
    ("Skyward Lines", 2024, ["Documentary"], "Lena Marsh", 88, 8.1, 205, "peaks", "sans",
     "imax-atmos", "Climbers, pilots and birds follow the invisible lines the wind draws over the highest mountains.", "Ride the air.", {}),
    ("The Cartographer", 2011, ["Mystery", "Drama"], "Tomas Vierra", 125, 7.2, 60, "map", "serif",
     "1080-dtshd", "A forger of antique maps finds an island on one of his fakes that turns out to be real.", "Some places find you.", {}),
]
CAST = ["Ada Lindqvist", "Marcus Hale", "Priya Raman", "Jonah Reyes", "Noor Haddad", "Ellis Tanaka", "Sofia Marin", "Kofi Mensah",
        "Ivy Laurent", "Theo Castellan", "Mina Park", "Ravi Anand", "Clara Voss", "Felix Moreau", "Asha Nair", "Leo Brandt"]

SHOW = ("The Lantern Coast", 2022, ["Drama", "Mystery"], "Ines Kovalenko", 8.5, 200, "lighthouse",
        "On a stormy coast where the lighthouses went dark one night, a returning keeper uncovers why every ship since has steered by a light that isn't there.",
        {1: ["The Keeper Returns", "Salt in the Glass", "The Drowned Bell", "The Storm"], 2: ["Low Tide", "Lamplighters", "The Wreck at Gull Point", "First Light"]})

DEMOS = [("Northlight", "Rainfall", "4K DoVi HDR10 & Dolby Atmos TrueHD"), ("Northlight", "Canyon Flight", "4K HDR10 & Dolby Atmos TrueHD"),
         ("Northlight", "Thunder Run", "FHD SDR & Dolby Atmos TrueHD"), ("Aurora Labs", "Spatial Sweep", "4K SDR & DTS-X"),
         ("Aurora Labs", "Glass Forest", "4K HDR10 & DTS-X"), ("Hollow Peak", "Choir in the Round", "FHD SDR & Auro-3D 9.1"),
         ("Hollow Peak", "Cathedral Bells", "FHD SDR & Auro-3D 13.1"), ("Aurora Labs", "Overhead Rain", "4K DoVi HDR10 & Dolby Atmos TrueHD")]
INTROS = [("first-light-ident", "Demo Studio: First Light", 260), ("countdown-ident", "Demo Studio: Countdown", 30)]

SCENES = [("Tidewater", "The beach crossing", 2710), ("Tidewater", "Spitfires over the mole", 5130),
          ("The Glass Meridian", "The ring-gate launch", 4380), ("The Long Orbit", "Docking spin", 6640)]

# Made-up measurements, so the Score, Ask the library, the room and Blind test have something to show. Nothing here was
# measured: title -> (scored: has a recorded score, brightness, colour, ceiling, bass, a long near-black stretch at this
# share of the film or None).
MEASURED = {
    "Tidewater": (True, .9, .7, .8, 1.0, None),
    "The Glass Meridian": (True, 1.0, 1.1, 1.15, .85, .58),
    "The Long Orbit": (True, .8, .8, 1.05, 1.1, .47),
    "Ember Protocol": (True, 1.1, 1.0, .9, 1.15, None),
    "Monsoon Kings": (True, 1.05, 1.25, 1.0, 1.05, None),
    "Cinder & Ash": (True, .95, 1.15, .95, .95, .7),
    "Paper Lanterns": (False, 1.25, 1.4, 0, 0, None),
    "Fathom": (False, .55, .9, 0, 0, .33),
    "Wildlight": (False, 1.1, 1.3, 0, 0, None),
    "Saltwind": (False, 1.35, .8, 0, 0, None),
}
# A textbook 7.1.4 (azimuth: positive to the left; elevation), as the level stream names its channels and the room layout
# names its speakers. Not anyone's measured room.
SPEAKERS = [("FL", "FL", "bed", 30, 0), ("FR", "FR", "bed", -30, 0), ("FC", "C", "bed", 0, 0), ("LFE", "SUB", "sub", None, None),
            ("BL", "BL", "bed", 145, 0), ("BR", "BR", "bed", -145, 0), ("SL", "SL", "bed", 95, 0), ("SR", "SR", "bed", -95, 0),
            ("TFL", "TFL", "height", 45, 45), ("TFR", "TFR", "height", -45, 45), ("TBL", "TBL", "height", 135, 45), ("TBR", "TBR", "height", -135, 45)]


# ------------------------------------------------------------------------------------------------ artwork
def hsl(h, s, l):
    import colorsys
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360, l, s)
    return int(r * 255), int(g * 255), int(b * 255)


def gradient(w, h, top, bottom):
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return im


def scene(w, h, hue, motif, seed):
    """A painted-looking scene: sky gradient, a motif, silhouettes, a soft glow."""
    rnd = random.Random(seed)
    im = gradient(w, h, hsl(hue, .45, .10), hsl(hue + 25, .55, .38))
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    g = ImageDraw.Draw(glow)
    d = ImageDraw.Draw(im, "RGBA")
    cx, cy, R = w * rnd.uniform(.55, .72), h * rnd.uniform(.28, .42), min(w, h) * rnd.uniform(.16, .26)
    light = hsl(hue + 40, .8, .72)
    if motif in ("planet", "orbit", "moon", "rings", "sunset", "deep", "lighthouse", "lanterns", "forest", "sparks"):
        g.ellipse([cx - R * 1.8, cy - R * 1.8, cx + R * 1.8, cy + R * 1.8], fill=tuple(int(c * .55) for c in light))
    glow = glow.filter(ImageFilter.GaussianBlur(min(w, h) * .08))
    im = ImageChops.add(im, glow)
    d = ImageDraw.Draw(im, "RGBA")
    if motif in ("planet", "moon", "sunset", "deep"):
        d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=light + (235,))
        if motif == "planet":
            d.ellipse([cx - R * .92, cy - R * .92, cx + R * .7, cy + R * .7], fill=hsl(hue + 10, .5, .45) + (120,))
    if motif in ("orbit", "rings", "planet"):
        for k in range(3 if motif != "planet" else 1):
            rr = R * (1.6 + k * .45)
            d.ellipse([cx - rr * 1.6, cy - rr * .35, cx + rr * 1.6, cy + rr * .35], outline=light + (150 - k * 35,), width=max(2, w // 260))
        d.ellipse([cx - R * .55, cy - R * .55, cx + R * .55, cy + R * .55], fill=hsl(hue, .3, .12) + (255,), outline=light + (220,), width=3)
    if motif in ("lines", "grid", "static", "map", "mech"):
        for k in range(26):
            y = rnd.uniform(.05, .95) * h
            d.line([(0, y), (w, y + rnd.uniform(-.1, .1) * h)], fill=light + (rnd.randint(20, 70),), width=max(1, w // 400))
        if motif in ("grid", "map", "mech"):
            for k in range(14):
                x = k / 13 * w
                d.line([(x, 0), (x + rnd.uniform(-.05, .05) * w, h)], fill=light + (28,), width=1)
    if motif in ("lanterns", "sparks", "forest", "rain"):
        for k in range(60 if motif != "rain" else 260):
            x, y = rnd.uniform(0, w), rnd.uniform(0, h * .85)
            if motif == "rain":
                d.line([(x, y), (x - w * .01, y + h * .05)], fill=(210, 225, 255, 70), width=1)
            else:
                r = rnd.uniform(.003, .012) * w
                d.ellipse([x - r, y - r, x + r, y + r], fill=hsl(hue + 40 + rnd.uniform(-15, 15), .9, .7) + (rnd.randint(120, 230),))
    if motif == "wing":
        d.polygon([(w * .15, h * .55), (w * .62, h * .38), (w * .9, h * .42), (w * .62, h * .46)], fill=light + (200,))
    if motif == "lighthouse":
        bx = w * .3
        d.polygon([(bx - w * .03, h * .82), (bx - w * .018, h * .4), (bx + w * .018, h * .4), (bx + w * .03, h * .82)], fill=(14, 14, 20, 255))
        d.polygon([(bx, h * .38), (w * 1.1, h * .2), (w * 1.1, h * .5)], fill=light + (60,))
        d.ellipse([bx - w * .02, h * .36, bx + w * .02, h * .42], fill=light + (255,))
    # silhouettes: hills, dunes, sea, peaks, city
    base = {"sea": .72, "dunes": .7, "peaks": .62, "road": .74, "harbour": .7, "islands": .76, "forest": .66, "rain": .7}.get(motif, .78)
    for layer in range(3):
        pts = [(0, h)]
        amp = h * (.05 + layer * .03) * (2.2 if motif == "peaks" else 1)
        off = rnd.uniform(0, 10)
        for i in range(41):
            x = i / 40 * w
            if motif == "peaks":
                y = base * h + layer * h * .06 - abs(math.sin(i * .5 + off)) * amp * 1.4
            elif motif in ("sea", "harbour"):
                y = base * h + layer * h * .05 + math.sin(i * .9 + off) * h * .006
            else:
                y = base * h + layer * h * .06 + math.sin(i * .35 + off) * amp + math.sin(i * 1.3 + off) * amp * .3
            pts.append((x, y))
        pts.append((w, h))
        shade = hsl(hue + 200, .25, .06 + .05 * (2 - layer))
        d.polygon(pts, fill=shade + (255,))
    if motif == "road":
        d.polygon([(w * .47, h * .74), (w * .53, h * .74), (w * .8, h), (w * .2, h)], fill=(20, 20, 24, 255))
        d.line([(w * .5, h * .75), (w * .5, h)], fill=(240, 200, 90, 160), width=max(2, w // 300))
    vign = Image.new("L", (w, h), 0)
    ImageDraw.Draw(vign).ellipse([-w * .25, -h * .2, w * 1.25, h * 1.2], fill=255)
    vign = vign.filter(ImageFilter.GaussianBlur(min(w, h) * .12))
    return Image.composite(im, Image.new("RGB", (w, h), (4, 4, 6)), vign)


def fit_font(draw, text, path, max_w, start):
    size = start
    while size > 12:
        f = ImageFont.truetype(path, size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 2
    return ImageFont.truetype(path, 12)


def poster(title, year, hue, motif, font, seed, tagline=""):
    w, h = 500, 750
    im = scene(w, h, hue, motif, seed)
    d = ImageDraw.Draw(im, "RGBA")
    d.rectangle([0, h * .62, w, h], fill=(0, 0, 0, 0))
    shade = gradient(w, int(h * .45), (0, 0, 0), (0, 0, 0))
    mask = Image.linear_gradient("L").resize((w, int(h * .45)))
    im.paste(shade, (0, h - int(h * .45)), mask)
    d = ImageDraw.Draw(im, "RGBA")
    words = title.upper() if font in ("cond", "sans") else title
    f = fit_font(d, words, FONTS[font], w * .86, 64)
    tw = d.textlength(words, font=f)
    d.text(((w - tw) / 2, h * .78), words, font=f, fill=(250, 244, 230))
    if tagline:
        ft = ImageFont.truetype(FONTS["sans"], 15)
        d.text(((w - d.textlength(tagline.upper(), font=ft)) / 2, h * .08), tagline.upper(), font=ft, fill=(235, 225, 205, 210))
    fy = ImageFont.truetype(FONTS["sans"], 14)
    s = f"IN CINEMAS {year}"
    d.text(((w - d.textlength(s, font=fy)) / 2, h * .92), s, font=fy, fill=(220, 210, 190, 170))
    return im


def logo(title, font):
    f = ImageFont.truetype(FONTS[font], 120)
    words = title.upper() if font in ("cond", "sans") else title
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    tw = int(tmp.textlength(words, font=f)) + 40
    im = Image.new("RGBA", (tw, 170), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.text((20, 10), words, font=f, fill=(248, 236, 210, 255))
    return im


def save_all(img, cache, name, sizes):
    for s in sizes:
        d = os.path.join(cache, "img", s)
        os.makedirs(d, exist_ok=True)
        out = img
        if s in ("w185", "w300", "w342"):
            out = img.copy()
            out.thumbnail((int(s[1:]) * (1 if img.width < img.height else 2), 10000))
        out.save(os.path.join(d, name), quality=88) if name.endswith(".jpg") else out.save(os.path.join(d, name))


# ------------------------------------------------------------------------------------------------ library
TRACKS = {
    "atmos": {"codec": "truehd", "profile": "Dolby TrueHD + Dolby Atmos", "ch": 8, "layout": "7.1", "atmos": True, "dtsx": False, "lossless": True},
    "dtshd": {"codec": "dts", "profile": "DTS-HD MA", "ch": 6, "layout": "5.1(side)", "atmos": False, "dtsx": False, "lossless": True},
    "dtsx": {"codec": "dts", "profile": "DTS-HD MA + DTS:X", "ch": 8, "layout": "7.1", "atmos": False, "dtsx": True, "lossless": True},
    "truehd": {"codec": "truehd", "profile": "", "ch": 8, "layout": "7.1", "atmos": False, "dtsx": False, "lossless": True},
    "ddp": {"codec": "eac3", "profile": "", "ch": 6, "layout": "5.1(side)", "atmos": False, "dtsx": False, "lossless": False},
    "auro": {"codec": "pcm_s24le", "profile": "", "ch": 10, "layout": "", "atmos": False, "dtsx": False, "lossless": True},
}


def track(aid, kind, lang="eng", title="", default=False):
    t = dict(TRACKS[kind], aid=aid, lang=lang, title=title, default=default, commentary=False, descriptive=False)
    return t


def releases_for(title, year, prof):
    """[(file name, size GB, probe)] for one film, by its picture/sound profile."""
    dot = title.replace("&", "and").replace(":", "").replace("'", "").replace(" ", ".")
    v4 = {"codec": "hevc", "w": 3840, "h": 2160, "hdr": "HDR10", "dv": True}
    v4h = dict(v4, dv=False)
    v1 = {"codec": "h264", "w": 1920, "h": 1080, "hdr": None, "dv": False}
    eng_subs = [{"sid": 1, "lang": "eng", "title": "English", "forced": False}]
    out = []
    lang = "tel" if prof.endswith("-te") else "eng"
    if prof.startswith("4k-dv-atmos"):
        out.append((f"{dot}.{year}.2160p.UHD.BluRay.REMUX.DV.HDR.HEVC.TrueHD.7.1.Atmos-NORTHLIGHT.mkv", 68,
                    {"video": v4, "audio": [track(1, "atmos", lang, default=True), track(2, "ddp", lang, "Compatibility Track")], "subs": eng_subs}))
        out.append((f"{dot}.{year}.1080p.BluRay.x264.DDP.5.1-NORTHLIGHT.mkv", 11,
                    {"video": v1, "audio": [track(1, "ddp", lang, default=True)], "subs": eng_subs}))
        if prof.endswith("-3d"):
            out.append((f"{dot}.{year}.1080p.3D.BluRay.Half-SBS.x264.DTS-NORTHLIGHT.mkv", 9,
                        {"video": v1, "audio": [track(1, "dtshd", "eng", default=True)], "subs": eng_subs}))
    elif prof == "imax-hybrid":
        out.append((f"{dot}.{year}.IMAX.Hybrid.2160p.UHD.BluRay.REMUX.DV.HDR.HEVC.TrueHD.7.1.Atmos-NORTHLIGHT.mkv", 61,
                    {"video": v4, "audio": [track(1, "atmos", "eng", "Dolby Atmos 7.1.4 upmix", default=True),
                                            track(2, "dtshd", "eng", "Original theatrical mix DTS-HD MA 5.1")], "subs": eng_subs}))
        out.append((f"{dot}.{year}.2160p.UHD.BluRay.REMUX.HDR.HEVC.DTS-HD.MA.5.1-NORTHLIGHT.mkv", 58,
                    {"video": v4h, "audio": [track(1, "dtshd", "eng", default=True)], "subs": eng_subs}))
        out.append((f"{dot}.{year}.Atmos.Upmix.2160p.WEB-DL.DDP.Atmos-NORTHLIGHT.mkv", 24,
                    {"video": v4h, "audio": [track(1, "ddp", "eng", "DD+ Atmos remix", default=True)], "subs": eng_subs}))
    elif prof.startswith("imax"):
        kind = "atmos" if prof.endswith("atmos") else "dtshd"
        out.append((f"{dot}.{year}.IMAX.2160p.UHD.BluRay.REMUX.DV.HDR.HEVC.{'TrueHD.Atmos' if kind == 'atmos' else 'DTS-HD.MA.5.1'}-NORTHLIGHT.mkv", 72,
                    {"video": v4, "audio": [track(1, kind, "eng", default=True)], "subs": eng_subs}))
        out.append((f"{dot}.{year}.2160p.UHD.BluRay.REMUX.HDR.HEVC.{'TrueHD.Atmos' if kind == 'atmos' else 'DTS-HD.MA.5.1'}-NORTHLIGHT.mkv", 66,
                    {"video": v4h, "audio": [track(1, kind, "eng", default=True)], "subs": eng_subs}))
    elif prof == "4k-dtsx":
        out.append((f"{dot}.{year}.2160p.UHD.BluRay.REMUX.DV.HDR.HEVC.DTS-X.7.1-NORTHLIGHT.mkv", 59,
                    {"video": v4, "audio": [track(1, "dtsx", "eng", default=True)], "subs": eng_subs}))
    elif prof.startswith("4k-hdr"):
        kind = "atmos" if prof.endswith("atmos") else "truehd"
        out.append((f"{dot}.{year}.2160p.UHD.BluRay.REMUX.HDR.HEVC.TrueHD.7.1{'.Atmos' if kind == 'atmos' else ''}-NORTHLIGHT.mkv", 54,
                    {"video": v4h, "audio": [track(1, kind, "eng", default=True)], "subs": eng_subs}))
    else:
        kind = "truehd" if prof.endswith("truehd") else "dtshd"
        out.append((f"{dot}.{year}.1080p.BluRay.REMUX.AVC.{'TrueHD.7.1' if kind == 'truehd' else 'DTS-HD.MA.5.1'}-NORTHLIGHT.mkv", 29,
                    {"video": v1, "audio": [track(1, kind, "eng", default=True)], "subs": eng_subs}))
    return out


def sparse(path, gb, mtime):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.path.basename(path).encode())        # so no two demo files look like copies of each other
        f.truncate(int(gb * 1e9))
    os.utime(path, (mtime, mtime))


# ------------------------------------------------------------------------------------------------ made-up measurements
def picture_lane(dur, hue, bright, colour, dark_at, seed):
    """Rows in picture.py's form, one per 20 s preview: [r, g, b, brightness 0..1000, colourfulness, near-black %]."""
    rnd = random.Random(seed)
    n = math.ceil(dur / 20)
    credits = n - rnd.randint(12, 18)
    dark = (int(n * dark_at), int(n * dark_at) + rnd.randint(12, 20)) if dark_at else (-1, -1)
    rows, seg, left = [], None, 0
    for i in range(n):
        if left <= 0:
            left = rnd.randint(3, 16)
            look = rnd.choices(["day", "night", "inside", "blaze", "dim"], [3, 2, 3, 1, 2])[0]
            light = {"day": .42, "night": .13, "inside": .26, "blaze": .5, "dim": .1}[look] * bright
            seg = (hue + rnd.choice([0, 0, 12, -18, 35, 180, 200]), min(.95, rnd.uniform(.25, .65) * colour), light)
        left -= 1
        h, s, light = seg
        if i < 3 or i >= credits:                              # the studio logos, and the end credits
            h, s, light = hue, .1, .035
        elif dark[0] <= i < dark[1]:                           # a long night scene: the projector's weak spot
            h, s, light = hue + 200, .3, .05
        light = max(.02, min(.8, light * rnd.uniform(.8, 1.2)))
        r, g, b = hsl(h + rnd.uniform(-6, 6), s, light)
        luma = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
        rows.append([r, g, b, round(1000 * luma), round(s * 95 * min(1, light * 3) + rnd.uniform(0, 6)),
                     max(0, min(100, round(110 - light * 620 + rnd.uniform(-6, 6))))])
    return rows


def score_rows(dur, ceiling, bass, seed, loud=()):
    """{second: row} in score.py's form for SPEAKERS: peak and mean RMS (dBFS) per channel, as if recorded at volume 100.
    The film's saved scenes (`loud`, in seconds) are set pieces."""
    rnd = random.Random(seed)
    rows, sec, loud = {}, 0, sorted(loud)
    while sec < dur:
        kind = rnd.choices(["quiet", "talk", "tension", "action"], [2, 5, 3, 2])[0]
        n = rnd.randint(20, 70) if kind == "quiet" else rnd.randint(40, 240)
        if loud and sec >= loud[0] - 40:                       # a saved scene: it hits a few seconds in
            kind, n = "action", rnd.randint(100, 160)
            loud.pop(0)
        elif loud and sec + n > loud[0] - 40:
            n = loud[0] - 40 - sec
        lo, hi = {"quiet": (.05, .14), "talk": (.2, .34), "tension": (.3, .45), "action": (.66, .95)}[kind]
        level, sur, top = rnd.uniform(lo, hi), rnd.uniform(.7, 1.05), rnd.uniform(.5, 1.1) * ceiling
        if kind == "action":
            for k in range(rnd.randint(8, 16)):                # the hush before it hits
                rows[sec + k] = level_row(.05, 1, top, bass, rnd, talk=False)
            sec += k + 1
        drift = 1.0
        for k in range(n):
            if sec >= dur:
                break
            drift = max(.6, min(1.35, drift + rnd.uniform(-.07, .07)))          # a scene rises and falls ...
            hit = rnd.uniform(.15, .35) if rnd.random() < .03 else 0             # ... with the odd slammed door
            rows[sec] = level_row(min(.98, level * drift * rnd.uniform(.85, 1.12) + hit), sur, top, bass, rnd, talk=kind == "talk")
            sec += 1
    return rows


def level_row(i, sur, top, bass, rnd, talk):
    """One second: how loud each of SPEAKERS was, for an intensity i from 0 (silence) to 1 (the loudest scene)."""
    def db(base, span, f=1.0):
        return round(max(-90.0, min(-3.0, base + span * i * f + rnd.uniform(-1.5, 1.5))), 1)
    side = 4 if talk else 0                                    # dialogue sits in the centre
    r = [db(-56, 40) - side, db(-56, 40) - side, db(-50, 36) + (6 if talk else 0), db(-84, 62, (i ** .6) * bass),
         db(-62, 42, sur), db(-62, 42, sur), db(-60, 42, sur), db(-60, 42, sur),
         db(-72, 48, top), db(-72, 48, top), db(-74, 48, top), db(-74, 48, top)]
    r = [round(max(-90.0, min(-3.0, x)), 1) for x in r]
    return {"p": [round(min(-0.1, x + rnd.uniform(6, 14)), 1) for x in r], "r": r, "n": 20, "v": 100}


def measurements(root, data, cache, paths, probes, now):
    """Picture lanes and scores for the films in MEASURED, frames for Ask the library's answers, an Omniphony-style room
    layout, and two finished blind tests: all invented, in the files and formats Foyer reads."""
    from foyer_lib import ask, blind, scan, score
    plan = [{"name": n, "role": role, **({"az": az} if az is not None else {})} for n, _, role, az, _ in SPEAKERS]
    chans = [s[0] for s in SPEAKERS]
    films = {f[0]: (i, f) for i, f in enumerate(FILMS)}
    os.makedirs(os.path.join(data, "pictures"), exist_ok=True)
    for title, (scored, bright, colour, ceiling, bass, dark_at) in MEASURED.items():
        i, f = films[title]
        hue, motif = f[6], f[7]
        key = f"tmdb-movie-{900000 + i}"                       # what Foyer files a film's measurements under: its TMDB id
        p = paths[title][0]
        dur = probes[p]["dur"]
        rid = scan.hid(p)
        lane = {"v": 1, "title": title, "release": rid, "name": os.path.basename(os.path.dirname(p)), "path": p, "size": probes[p]["size"],
                "made": now, "interval": 20.0, "w": 320, "h": 180, "bars": [3, 3] if "IMAX" not in p else [0, 0],
                "rows": picture_lane(dur, hue, bright, colour, dark_at, i)}
        with open(os.path.join(data, "pictures", score.safe(key) + ".json"), "w") as fh:
            json.dump(lane, fh, separators=(",", ":"))
        answers = ask.picture_answers(lane)
        if scored:
            rows = score_rows(dur, ceiling, bass, 100 + i, [pos for t, _, pos in SCENES if t == title])
            hole = (int(dur * .3), int(dur * .3) + 140)       # a stretch the showing didn't reach, and the end credits
            kept = {s: r for s, r in rows.items() if s < dur - 90 and not hole[0] <= s < hole[1]}
            sc = score.merge(data, key, title, chans, kept, {"at": now - 86400 * (6 + i), "frames": len(kept) * 20}, plan)
            answers.update(ask.sound_answers(sc))
        # a frame for each answer, where Ask the library looks for one (any copy of the film may be asked for)
        os.makedirs(os.path.join(cache, "thumb"), exist_ok=True)
        for k, (start, end, _, _) in enumerate(answers.values()):
            at = math.floor(start + min(30, (end - start) / 2))
            frame = scene(480, 270, hue + 15 * k, motif, i * 100 + k)
            for q in paths[title]:
                frame.save(os.path.join(cache, "thumb", f"{scan.hid(q)}-{at}.jpg"), quality=85)

    # the room: a made-up Omniphony config.yaml; only its render.current_layout block is read
    lines = ["# A made-up Omniphony layout for Foyer's demo: a textbook 7.1.4, not a measured room", "render:", "  current_layout:",
             "    name: Demo 7.1.4", "    speakers:"]
    for _, name, role, az, el in SPEAKERS:
        if role == "sub":
            x, y, z = 0.0, 1.0, -0.3
        else:
            a, e = math.radians(az), math.radians(el)
            x, y, z = -math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)
        lines += [f"      - name: {name}", f"        x: {x:.3f}", f"        y: {y:.3f}", f"        z: {z:.3f}",
                  f"        spatialize: {'false' if role == 'sub' else 'true'}"]
    with open(os.path.join(root, "omniphony.yaml"), "w") as fh:
        fh.write("\n".join(lines) + "\n")

    # showings for the ticket wall: a play log as the player and the recorder write it, every value made up
    log, rnd2 = [], random.Random(29)
    plan_days = [(41, 21, "Saltwind", 1.0), (37, 20, "Fathom", .9), (33, 22, "Wildlight", 1.0), (30, 19, "Paper Lanterns", 1.0),
                 (26, 21, "Tidewater", 1.0), (22, 20, "Monsoon Kings", 1.0), (22, 23, "Cinder & Ash", .55), (18, 21, "The Long Orbit", 1.0),
                 (14, 20, "Ember Protocol", 1.0), (9, 19, "The Glass Meridian", 1.0), (9, 22, "Monsoon Kings", .4), (5, 25, "The Long Orbit", .42),
                 (2, 21, "Tidewater", .18), (1, 20, "Fathom", .3)]
    for days, hour, title, frac in plan_days:
        i, f = films[title]
        p = paths[title][0]
        dur = probes[p]["dur"]
        start = (now - days * 86400) // 86400 * 86400 + hour * 3600 - 19800 + rnd2.randint(0, 1500)     # local evening in India
        secs = int(dur * frac)
        ceiling, bass = (MEASURED.get(title) or (0, 0, 0, 0, 0, 0))[3:5]
        room = {"secs": secs if MEASURED.get(title, (False,))[0] else 0, "rig": {"profile": "film", "mode": "auto", "eq": "on"}}
        if MEASURED.get(title, (False,))[0]:
            room["loudest"] = {n: round(-14 + rnd2.uniform(-4, 6), 1) for n in chans}
            room["loudest"]["LFE"] = round(-11 + 8 * bass + rnd2.uniform(-1.5, 1.5), 1)
            for n in ("TFL", "TFR", "TBL", "TBR"):
                room["loudest"][n] = round(-30 + 18 * ceiling + rnd2.uniform(-2, 2), 1)
            room["clipped"] = 0
        else:
            room["why"] = "theater-ctld wasn't running"
        stalls = rnd2.choice([0, 0, 0, 1, 2])
        log.append({"at": int(start), "secs": secs, "from": 0, "to": secs, "dur": dur, "audio": "truehd 8", "file": os.path.basename(p),
                    "id": scan.hid("film", names.normalise_key(title), f[1]), "title": title, "kind": "film",
                    "receipt": {"via": "file", "stalls": stalls, "drops": 0 if not stalls else rnd2.randint(0, 40), "room": room}})
    with open(os.path.join(data, "plays.jsonl"), "w") as fh:
        for rec in sorted(log, key=lambda r: r["at"]):
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")

    # two finished blind tests, written as Foyer writes them
    with open(os.path.join(data, "blind.jsonl"), "w") as fh:
        for title, scene_name, start, spec, picks, diff, days in (
                ("The Glass Meridian", "The ring-gate launch", 4380, {"kind": "flavour", "which": "bed", "a": "balanced", "b": "wide"},
                 ["b", "a", "b", None, "b", "b"], 0.4, 9),
                ("Tidewater", "The beach crossing", 2710, {"kind": "eq"}, ["a", "a", "b", "a", "a", "a"], -2.3, 2)):
            i, f = films[title]
            _, _, _, labels = blind.setting_of(spec)
            rnd = random.Random(days)
            orders = [rnd.sample(["a", "b"], 2) for _ in picks]
            louder = "b" if diff < 0 else "a"
            t = {"id": (now - days * 86400) * 1000, "tid": scan.hid("film", names.normalise_key(title), f[1]), "film": title,
                 "scene": scene_name, "start": start, "end": start + 45, "labels": labels, "orders": orders, "picks": picks, "match": True,
                 "plays": [{"round": r, "side": s, "vol": round(100 * 10 ** (-abs(diff) / 60), 1) if r and s == louder else None}
                           for r in range(len(picks)) for s in "ab"],
                 "level": {"a": [-24.0 + diff, -24.2 + diff], "b": [-24.0, -24.2]}}
            fh.write(json.dumps(blind.summarise(t, "done", True), separators=(",", ":")) + "\n")


def main():
    root = os.path.abspath(os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/.cache/foyer-demo"))
    lib, data, cache, intros = (os.path.join(root, x) for x in ("library", "data", "cache", "intros"))
    for d in (lib, data, cache, intros):
        os.makedirs(d, exist_ok=True)
    now = int(time.time())
    probes, meta, paths = {}, {}, {}
    rnd = random.Random(7)
    for i, (title, year, genres, director, runtime, rating, hue, motif, font, prof, ov, tag, extra) in enumerate(FILMS):
        mt = now - (len(FILMS) - i) * 86400 * 3
        for name, gb, pr in releases_for(title, year, prof):
            p = os.path.join(lib, name[:-4], name)            # one folder per release, as a debrid mount shows them
            sparse(p, gb, mt)
            probes[p] = dict(pr, ok=True, dur=runtime * 60 + 37, tag=None, size=int(gb * 1e9), mtime=mt, at=now)
            paths.setdefault(title, []).append(p)
        key = names.normalise_key(names.parse_name(name)["title"])
        pid = f"/demo-{i:02d}"
        meta[f"movie|{key}|{year}"] = {
            "kind": "movie", "tmdb_id": 900000 + i, "title": title, "original_title": title, "year": year, "release_date": f"{year}-0{1 + i % 9}-1{i % 9}",
            "runtime": runtime, "cert": ["PG-13", "12A", "U/A 13+", "PG", "R"][i % 5], "overview": ov, "tagline": tag,
            "genres": genres, "rating": rating, "votes": 2000 + rnd.randint(0, 20000), "lang": extra.get("lang", "en"),
            "poster": pid + "-p.jpg", "backdrop": pid + "-b.jpg", "logo": pid + "-l.png", "backdrops": [pid + "-b.jpg"],
            "directors": [director], "writers": [director, CAST[(i + 5) % len(CAST)]], "composer": "Oren Vale", "dop": "Sasha Kowal",
            "collection": extra.get("collection"), "keywords": [g.lower() for g in genres],
            "cast": [{"name": CAST[(i * 3 + k) % len(CAST)], "role": ["the engineer", "the captain", "the stranger", "the pilot", "the keeper", "the mapmaker"][(i + k) % 6], "photo": None} for k in range(6)],
            "studios": ["Northlight Pictures"], "trailer": None, "imdb_id": None, "at": now}
        save_all(poster(title, year, hue, motif, font, i, tag), cache, pid.strip("/") + "-p.jpg", ["w185", "w342", "w500"])
        save_all(scene(1280, 720, hue, motif, i), cache, pid.strip("/") + "-b.jpg", ["w300", "w780", "w1280"])
        save_all(logo(title, font), cache, pid.strip("/") + "-l.png", ["w500"])

    # a series
    st, sy, sg, sd, sr, sh, sm, sov, seasons = SHOW
    smeta = {"kind": "tv", "tmdb_id": 990001, "title": st, "original_title": st, "year": sy, "release_date": f"{sy}-04-02", "runtime": 58, "cert": "TV-MA",
             "overview": sov, "tagline": "Steer by the light that isn't there.", "genres": sg, "rating": sr, "votes": 8400, "lang": "en",
             "poster": "/demo-show-p.jpg", "backdrop": "/demo-show-b.jpg", "logo": "/demo-show-l.png", "backdrops": ["/demo-show-b.jpg"],
             "directors": [sd], "status": "Returning Series", "networks": ["Harbour Network"], "n_seasons": len(seasons), "keywords": ["coast"],
             "cast": [{"name": CAST[k], "role": "", "photo": None} for k in range(6)], "seasons": {}, "at": now}
    save_all(poster(st, sy, sh, sm, "serif", 99, "A limited mystery"), cache, "demo-show-p.jpg", ["w185", "w342", "w500"])
    save_all(scene(1280, 720, sh, sm, 99), cache, "demo-show-b.jpg", ["w300", "w780", "w1280"])
    save_all(logo(st, "serif"), cache, "demo-show-l.png", ["w500"])
    for sn, eps in seasons.items():
        smeta["seasons"][str(sn)] = {"name": f"Season {sn}", "overview": "", "poster": "/demo-show-p.jpg", "episodes": {}}
        for en, ename in enumerate(eps, 1):
            f = f"The.Lantern.Coast.S{sn:02d}E{en:02d}.2160p.WEB-DL.DV.HDR.DDP5.1.Atmos-NORTHLIGHT.mkv"
            p = os.path.join(lib, f"The.Lantern.Coast.S{sn:02d}.2160p.WEB-DL.DV.HDR.DDP5.1.Atmos-NORTHLIGHT", f)
            mt = now - (8 - en) * 86400 - (2 - sn) * 86400 * 30
            sparse(p, 6.5, mt)
            probes[p] = {"ok": True, "dur": 3480, "tag": None, "video": {"codec": "hevc", "w": 3840, "h": 2160, "hdr": "HDR10", "dv": True},
                         "audio": [track(1, "ddp", "eng", "DD+ Atmos", default=True) | {"atmos": True}], "subs": [], "size": int(6.5e9), "mtime": mt, "at": now}
            still = f"demo-ep-{sn}-{en}.jpg"
            save_all(scene(640, 360, sh + en * 9 + sn * 30, ["lighthouse", "sea", "rain", "harbour"][(en + sn) % 4], sn * 10 + en), cache, still, ["w300", "w780"])
            smeta["seasons"][str(sn)]["episodes"][str(en)] = {"name": ename, "overview": f"Episode {en} of the {['first', 'second'][sn - 1]} season: the coast keeps its secrets a little less well.",
                                                              "still": "/" + still, "air": f"{sy + sn - 1}-0{en + 2}-0{en}", "runtime": 58, "rating": round(8 + en * .1, 1)}
            paths.setdefault(st, []).append(p)
    meta[f"tv|{names.normalise_key(st)}|{sy}"] = smeta
    meta[f"tv|{names.normalise_key(st)}|"] = smeta

    # demo reels and intros
    for k, (brand, name, fmt) in enumerate(DEMOS):
        p = os.path.join(lib, "Demos", f"[{brand}] {name} {{{fmt}}}.mkv")
        sparse(p, .4 + k * .1, now - k * 3600)
    for k, (fname, title, secs) in enumerate(INTROS):
        p = os.path.join(intros, f"{fname}.mkv")
        sparse(p, .05 + k * .01, now - k * 60)
        probes[p] = {"ok": True, "dur": secs, "tag": title, "video": {"codec": "hevc", "w": 3840, "h": 2160, "hdr": None, "dv": False},
                     "audio": [track(1, "atmos", "und", default=True)], "subs": [], "size": int((.05 + k * .01) * 1e9), "mtime": now - k * 60, "at": now}

    with open(os.path.join(data, "probes.json"), "w") as f:
        json.dump(probes, f)
    with open(os.path.join(data, "meta.json"), "w") as f:
        json.dump(meta, f)

    # watch history: a few in progress, a few watched, a series half-way
    hist = {}
    for title, frac in (("The Long Orbit", .42), ("Tidewater", .18), ("Cinder & Ash", .66), ("Fathom", .3)):
        p = paths[title][0]
        hist[p] = {"pos": round(probes[p]["dur"] * frac, 1), "dur": probes[p]["dur"], "watched": False, "updated": now - len(hist) * 7200}
    for title in ("Halcyon Road", "Velvet Hour", "Red Harbour", "Paper Lanterns"):
        p = paths[title][0]
        hist[p] = {"pos": 0, "dur": probes[p]["dur"], "watched": True, "updated": now - 86400 * 9}
    for p in paths[st][:2]:
        hist[p] = {"pos": 0, "dur": 3480, "watched": True, "updated": now - 3600 * 30}
    hist[paths[st][2]] = {"pos": 1210, "dur": 3480, "watched": False, "updated": now - 3600 * 5}
    measurements(root, data, cache, paths, probes, now)
    state = {"watchlist": {}, "pins": {}, "match": {}, "history": hist, "settings": {"intro": ""}, "scenes": {}}
    with open(os.path.join(data, "state.json"), "w") as f:
        json.dump(state, f)
    with open(os.path.join(root, "foyer.ini"), "w") as f:
        f.write(f"""# Foyer demo: a fictional library (tools/demo.py)
[foyer]
library = {lib}
data_dir = {data}
cache_dir = {cache}
shelf_history = {data}/no-shelf.json
intros = {intros}
intros_title = Demo Studio
tmdb_key =
port = 8687
# the track lists are made up here, so nothing is probed; and the files can't play, so Play runs `true`, which does nothing
probe = no
player = true
# no sound rig, no face helper and a player socket of its own: the demo talks to nothing outside its folder
rig_url =
faces = no
render = no
orender_dir = {root}/orender
ipc_socket = {root}/mpv.sock
# the room view's speakers, from a made-up Omniphony layout, in a made-up room
room_layout = {root}/omniphony.yaml
room_ft = 13,17,9
seat_from_back_ft = 5
ear_ft = 3.3
""")
    print(f"Demo library in {root}\n  FOYER_CONFIG={root}/foyer.ini ./foyer serve     # then open http://127.0.0.1:8687/")
    return root, paths


def seed(base="http://127.0.0.1:8687"):
    import urllib.request

    def get(path):
        return json.load(urllib.request.urlopen(base + path))

    def post(path, body):
        r = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"X-Foyer": "1", "Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(r))
    by = {i["t"]: i for i in get("/api/library")["items"]}
    for t in ("Glasswing", "Monsoon Kings", "Saltwind", "Atlas of Small Things", "The Lantern Coast"):
        post("/api/watchlist", {"id": by[t]["id"]})
    for t, name, pos in SCENES:
        rel = get(f"/api/title/{by[t]['id']}")["releases"][0]["id"]
        post("/api/scene", {"action": "add", "id": by[t]["id"], "release": rel, "name": name, "pos": pos})
    show = by["The Lantern Coast"]["id"]
    ep = get(f"/api/title/{show}")["seasons"][0]["episodes"][3]
    post("/api/scene", {"action": "add", "id": show, "release": ep["releases"][0]["id"], "name": "The storm hits the light", "pos": 2290,
                        "season": 1, "episode": 4})
    post("/api/settings", {"intro": "random"})
    print("seeded")


if __name__ == "__main__":
    if "--seed" in sys.argv:
        seed()
    else:
        main()
