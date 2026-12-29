"""The room, for the room view: where each speaker is, from Omniphony's measured layout, inside a box the size of the room.

Omniphony keeps each speaker as a direction from the seat (x right, y front, z up) in render.current_layout.speakers of
its config.yaml. That direction is the measured part; the room's size and the seat's place in it are settings
(room_ft, seat_from_back_ft, ear_ft), and the drawing puts each speaker where its direction meets a wall or the ceiling.
A speaker that isn't spatialised (the sub) has no direction worth drawing and is put on the floor by the screen.

Python's standard library has no YAML, so only that one block is read, line by line; anything else in the file is left
alone. Foyer only reads the file: Omniphony is never told anything."""
import math
import os
import re

FT = 0.3048
NAMES = {"C": "FC", "CENTER": "FC", "CENTRE": "FC", "SUB": "LFE", "SW": "LFE"}    # Omniphony's names -> the level stream's


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def read_layout(path):
    """[{"name", "x", "y", "z", "spatialize", "mode"}] from Omniphony's config.yaml, in its order, or raises OSError /
    ValueError (no speakers block)."""
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        lines = f.read().splitlines()
    out, cur, in_layout, in_speakers, base = [], None, False, False, None
    for raw in lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        ind = len(raw) - len(raw.lstrip())
        s = raw.strip()
        if s.startswith("current_layout:"):
            in_layout, in_speakers, lay_ind = True, False, ind
            continue
        if in_layout and ind <= lay_ind:
            in_layout = in_speakers = False
        if not in_layout:
            continue
        if s == "speakers:":
            in_speakers, base = True, None
            continue
        if not in_speakers:
            continue
        if s.startswith("- "):
            if base is None:
                base = ind
            if ind != base:
                continue
            cur = {}
            out.append(cur)
            s = s[2:].strip()
        elif base is not None and ind <= base:
            in_speakers = False
            continue
        m = re.match(r"([A-Za-z_]+)\s*:\s*(.*)$", s)
        if cur is not None and m:
            cur[m.group(1)] = m.group(2).strip().strip("'\"")
    if not out:
        raise ValueError("no speakers in its current_layout")
    spk = []
    for d in out:
        name = d.get("name")
        if not name:
            continue
        x, y, z = _num(d.get("x")), _num(d.get("y")), _num(d.get("z"))
        mode = d.get("coord_mode", "cartesian")
        spk.append({"name": name, "x": x, "y": y, "z": z, "mode": mode,
                    "spatialize": str(d.get("spatialize", "true")).lower() not in ("false", "no", "0")})
    return spk


def lane_name(name):
    n = (name or "").upper()
    return NAMES.get(n, n)


def angles(x, y, z):
    """(azimuth, elevation) in degrees: azimuth 0 ahead, positive to the left (as the level stream gives it)."""
    h = math.hypot(x, y)
    return round(math.degrees(math.atan2(-x, y)), 1), round(math.degrees(math.atan2(z, h)), 1)


def to_wall(seat, d, box):
    """Where a ray from `seat` along `d` leaves the box (w, depth, h; x centred, y 0 at the back wall, z 0 at the floor)."""
    w, dep, h = box
    lo, hi = (-w / 2, 0.0, 0.0), (w / 2, dep, h)
    best = None
    for i in range(3):
        if abs(d[i]) < 1e-9:
            continue
        for wall in (lo[i], hi[i]):
            t = (wall - seat[i]) / d[i]
            if t > 1e-6 and (best is None or t < best):
                p = [seat[k] + t * d[k] for k in range(3)]
                if all(lo[k] - 1e-6 <= p[k] <= hi[k] + 1e-6 for k in range(3)):
                    best = t
    if best is None:
        return None
    return [round(seat[k] + best * d[k], 3) for k in range(3)]


def parse_room(cfg):
    """(width, depth, height, seat from the back wall, ear height) in metres, from the settings in feet."""
    dims = [_num(x) for x in str(cfg.get("room_ft") or "").replace("x", ",").split(",")]
    if len(dims) != 3 or any(v is None or v <= 0 for v in dims):
        dims = [10.0, 10.0, 9.0]
    back = _num(cfg.get("seat_from_back_ft"))
    ear = _num(cfg.get("ear_ft"))
    back = back if back is not None and 0 <= back < dims[1] else 1.0
    ear = ear if ear is not None and 0 < ear < dims[2] else 2.0
    return [round(v * FT, 3) for v in dims] + [round(back * FT, 3), round(ear * FT, 3)]


def build(cfg):
    """What the room view draws: {"room": {...}, "speakers": [...], "source", "error"}. Each speaker has its name as the
    level stream gives it, its measured direction, and where it is drawn."""
    w, dep, h, back, ear = parse_room(cfg)
    seat = [0.0, back, ear]
    path = os.path.expanduser(cfg.get("room_layout") or "~/.config/omniphony/config.yaml")
    out = {"room": {"w": w, "d": dep, "h": h, "seat": seat, "ft": cfg.get("room_ft") or "10,10,9",
                    "unset": [k for k in ("room_ft", "seat_from_back_ft", "ear_ft") if not str(cfg.get(k) or "").strip()]},
           "speakers": [], "source": path, "error": None}
    try:
        spk = read_layout(path)
    except (OSError, ValueError, UnicodeDecodeError) as e:
        out["error"] = f"Omniphony's layout couldn't be read: {getattr(e, 'strerror', None) or e}"
        return out
    for s in spk:
        x, y, z = s["x"], s["y"], s["z"]
        item = {"name": lane_name(s["name"]), "omniphony": s["name"], "spatialize": s["spatialize"]}
        if s["mode"] != "cartesian" or None in (x, y, z) or not any((x, y, z)):
            item["why"] = f"its position is given as {s['mode']}, which Foyer doesn't read"
            out["speakers"].append(item)
            continue
        n = math.sqrt(x * x + y * y + z * z)
        d = (x / n, y / n, z / n)
        item["dir"] = [round(v, 3) for v in d]
        if not s["spatialize"]:                         # the sub: on the floor by the screen, a little to one side
            item["at"] = [round(-w / 4, 3), round(dep - 0.25, 3), 0.2]
            item["placed"] = "not measured: drawn by the screen"
        else:
            item["az"], item["el"] = angles(*d)
            item["at"] = to_wall(seat, d, (w, dep, h))
        out["speakers"].append(item)
    return out
