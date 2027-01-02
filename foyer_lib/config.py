"""Settings: ~/.config/foyer/foyer.ini over these defaults. Only `library` has to be set; see foyer.ini.example."""
import configparser
import os

CONFIG = os.path.expanduser(os.environ.get("FOYER_CONFIG", "~/.config/foyer/foyer.ini"))
TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")   # the helpers' install scripts


def tool(rel):
    """A helper's script by its full path (tools/ in a checkout, /usr/lib/foyer/tools when installed), for messages that say what to run."""
    return os.path.join(TOOLS, rel)

DEFAULTS = {
    # Where films live. The first one is the main library: mpv-shelf's history (Continue Watching) is keyed to it.
    "library": "",
    # More folders to scan. Symlinks in them are followed to the file they point at, so nothing is listed twice.
    "extra": "",
    # Real subfolders of these become collections in Foyer ("Reference Scenes", "IMAX Content", ...).
    "curated": "",
    # Folders never scanned (names, anywhere).
    "skip": "__bad__, lost+found, .Trash-1000",
    # Optional: a sync-library.py whose MOVIE_RULES / TV_RULES give canonical titles, genre groups and franchises.
    "rules": "",
    "data_dir": "~/.local/share/foyer",  # what Foyer keeps: state, play log, scores, lanes, the helpers (see README: Your data)
    "cache_dir": "~/.cache/foyer",       # posters, frame grabs, the last scan, the player's log: all can be made again
    "cache_mb": "2000",                  # the posters, backdrops and frame grabs kept there; the least recently shown go first. 0 = no limit
    "shelf_history": "~/.local/share/mpv-shelf/history.json",   # mpv-shelf's watch history, shared: the newest position wins
    # Optional backup for files the mount can't read: the WebDAV address of the library folder (https://user:password@host/folder/).
    "webdav_url": "",
    "webdav_from": "",                   # or a seekthumbs config holding it as [seekthumbs] read_url_base
    # Optional, for rendered sound lanes: read the library's files with Real-Debrid's own links, asked of its API (see realdebrid.py)
    "rd_token_from": "",                 # a file holding the API token: decypharr's config.json, or the token alone
    # Optional: play what you don't have from Stremio addons (see sources.py)
    "sources": "",                       # their addresses, separated by ;
    "sources_from": "",                  # or the Chrome profile Stremio's web app runs in: its installed addons are used
    "sources_only": "",                  # of those, only the ones whose names start with these (separated by ;)
    "tmdb_key": "",                      # a TMDB API key, for posters, details and cast (or set TMDB_KEY)
    "tmdb_key_from": "",                 # or an ini file holding it as [shelf] tmdb_key (mpv-shelf / seekthumbs)
    "region": "US",                      # for age certificates; falls back to US
    "bind": "127.0.0.1",                 # where the server listens; another address opens it to that network, with no password
    "port": "8686",                      # the server's port (the page is http://127.0.0.1:<port>/)
    "player": "mpv-object-audio",        # the player Foyer starts: any command that takes mpv's options and serves its IPC socket
    "fullscreen": "yes",                 # the player opens full screen (mpv's --fs)
    "buffer": "5",                       # seconds of film to have in hand before the picture moves (also after a stall); 0 = start at once
    "reel_scene": "180",                 # seconds a scene without an end of its own plays in a reel
    "tour_s": "300",                     # the guest tour: about this many seconds in all
    # The theatre's sound: Roomtone's theater-ctld, which Foyer's Sound page shows and drives. Empty turns the page off.
    "rig_url": "http://127.0.0.1:8765",
    "scores": "yes",                     # write down what each speaker was sent while a film plays (needs rig_url)
    "faces": "yes",                      # who's on screen when a film is paused (research only; needs tools/faces/install.sh)
    "scenesearch": "yes",                # find a scene by description (needs tools/scenesearch/install.sh)
    "subs": "yes",                       # collect the films' subtitles for story shapes (files beside, text tracks, OpenSubtitles)
    "subs_hours": "1-9",                 # the hours when a text track may be copied out of a film (ffmpeg reads the whole file); off: never
    "opensubtitles_from": "",            # an ini file with [opensubtitles] api_key, username, password (keep it to yourself: chmod 600)
    "pdftotext": "",                     # for Script Slug's screenplays; empty = found on the PATH; off = that site isn't asked
    "opensubtitles_key": "",             # or set OPENSUBTITLES_API_KEY; the login goes in the file above
    "scenesearch_model": "siglip2",      # siglip2 (SigLIP 2 Base, Apache-2.0) or clip (CLIP ViT-B/32, MIT: faster, English only)
    "scenesearch_python": "",            # the helper's python; empty = ~/.local/share/foyer/scenesearch/venv/bin/python
    "scenesearch_bwlimit": "",           # rclone --bwlimit for the vectors' copy to backup_to (such as 4M); empty = none
    "faces_python": "",                  # the face helper's python; empty = ~/.local/share/foyer/faces/venv/bin/python
    "faces_top": "100",                  # how many top films get their cast ready in the background
    "faces_on_pause": "yes",             # say who's on screen each time a film is paused (otherwise only when asked)
    "room_layout": "~/.config/omniphony/config.yaml",   # the room view's speakers: Omniphony's measured layout (read only)
    "room_ft": "",                       # the room's width, depth and height in feet; empty = 10,10,9 (not measured)
    "lab_url": "http://127.0.0.1:8780",  # Spatial-Lab, the 3D test bench the room page starts and links to. Empty = not offered
    "lab_cmd": "spatial-lab",            # how Spatial-Lab is run here; Foyer adds: serve --port <lab_url's port>
    "seat_from_back_ft": "",             # the seat's distance from the back wall; empty = 1 (not measured)
    "ear_ft": "",                        # ear height when seated; empty = 2
    "render": "yes",                     # render the top films' object tracks with orender for their sound lanes (needs tools/render/install.sh)
    "render_top": "10",                  # how many top films are rendered in the background (sampled unless render_every = 0); others when asked
    "render_every": "20",                # sample a few seconds every this many seconds, reading only those (0 = read the whole file)
    "render_fetches": "8",               # stretches read at once while sampling, to keep the line full
    "orender_dir": "",                   # where install.sh put orender; empty = ~/.local/share/foyer/orender
    "render_bridges": "",                # the player's format bridges; empty = ~/.local/opt/mpv-object-audio/lib
    "rig_token_from": "~/.local/state/theater/ctl-token",   # theater-ctld's write token, read for each switch; never sent to the page
    "ffprobe": "",                       # default: ffprobe on PATH; an MVC-capable build reads 3D discs better
    "backup_to": "",                     # an rclone remote folder ("gdrive:Foyer backup") that also gets the state and its daily copies
    "ipc_socket": "",                    # default: $XDG_RUNTIME_DIR/theater-mpv.sock, as the players use
    "min_film_mb": "300",                # smaller files are not films (samples, extras), unless they are demos
    # How the best version of a film is chosen (see rank.py). yes/no.
    "prefer_original_audio": "yes",      # the disc's own mix in the film's language, over added Atmos/DTS:X remixes
    "prefer_imax": "yes",                # IMAX expanded-aspect editions over the plain ones
    "probe": "yes",                      # read each film release's tracks once (ffprobe, a few MB per file)
    "display": "sdr",                    # your own films (intros) made in an SDR and an HDR10 grade: play the one for this display
    # Your own films: folders whose videos form the Intros section (grouped by the [intros] section, else by their title tag).
    "intros": "",
    "intros_title": "Intros",            # the section's name, e.g. your own studio or project
    "intro_skip": "\\.(cer|csv|zip|md|png|txt|json)$",   # regexes: never listed
    "intro_tests": "rigtest",            # regexes: listed under Showcase > Test and calibrate instead
    # Optional: a seekthumbs store; scene pictures come from it when it has the film, instead of reading the file.
    "seekthumbs_store": "",
    "seekthumbs_library": "",            # the library that store was built from (default: the main library)
    # Hybrid auto-scene engine: your TMDB scene book + optional Gemini Vision auto-placer.
    "auto_scenes": "no",
    "gemini_key": "",                    # or set GEMINI_API_KEY / GOOGLE_API_KEY
    "gemini_key_from": "",               # optional path to an ini ([gemini] api_key) or plain key file
    "gemini_model": "gemini-flash-lite-latest",   # the model that places scenes (auto_scenes with a key)
    "scene_search": "whole",             # whole: Gemini looks over the whole film (needs seekthumbs frames); windows: guessed stretches
    "shapes_gemini_tier": "off",         # the story reader by Gemini: off | free | paid (the key's project's tier, said, not guessed)
    "shapes_gemini_model": "",           # the model it reads with (empty: gemreader.DEFAULT_MODEL)
    "scenebook": "",                     # your scene-book JSON (the format: scenebook.example.json); none ships
}


def _key_from_ini(path):
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(os.path.expanduser(path))
        return cp.get("shelf", "tmdb_key", fallback="").strip()
    except configparser.Error:
        return ""


def _gemini_key_from_file(path):
    if not path:
        return ""
    p = os.path.expanduser(path)
    if not os.path.isfile(p):
        return ""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(p)
        k = cp.get("gemini", "api_key", fallback="").strip()
        if k:
            return k
    except configparser.Error:
        pass
    try:
        with open(p) as f:
            line = f.readline().strip()
        return "" if ("[" in line or "=" in line or " " in line) else line
    except OSError:
        return ""


def load():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(CONFIG)
    s = dict(DEFAULTS)
    if cp.has_section("foyer"):
        s.update({k: v.strip() for k, v in cp.items("foyer")})
    for k in ("library", "data_dir", "cache_dir", "shelf_history", "rules", "tmdb_key_from", "ffprobe", "seekthumbs_store", "seekthumbs_library", "gemini_key_from", "scenebook", "webdav_from", "rd_token_from", "faces_python", "orender_dir", "render_bridges", "scenesearch_python", "opensubtitles_from"):
        s[k] = os.path.expanduser(s[k])
    if s["ffprobe"]:
        from . import probe
        probe.FFPROBE = s["ffprobe"]
    s["extra"] = [os.path.expanduser(p.strip()) for p in s["extra"].split(";") if p.strip()]
    s["curated"] = [os.path.expanduser(p.strip()) for p in s["curated"].split(";") if p.strip()]
    s["skip"] = {p.strip() for p in s["skip"].split(",") if p.strip()}
    s["intros"] = [os.path.expanduser(p.strip()) for p in s["intros"].split(";") if p.strip()]
    s["intro_skip"] = [p.strip() for p in s["intro_skip"].split(",") if p.strip()]
    s["intro_tests"] = [p.strip() for p in s["intro_tests"].split(",") if p.strip()]
    s["intro_titles"] = [(t.strip(), v.strip()) for t, v in cp.items("intros")] if cp.has_section("intros") else []
    s["port"] = int(s["port"])
    s["min_film_mb"] = float(s["min_film_mb"])
    try:
        s["cache_mb"] = max(0.0, float(s["cache_mb"] or 0))
    except ValueError:
        s["cache_mb"] = 2000.0
    try:
        s["buffer"] = max(0.0, float(s["buffer"] or 0))
    except ValueError:
        s["buffer"] = 5.0
    try:
        s["faces_top"] = max(0, int(s["faces_top"] or 0))
    except ValueError:
        s["faces_top"] = 100
    try:
        s["render_top"] = max(0, int(s["render_top"] or 0))
    except ValueError:
        s["render_top"] = 10
    for k, d, lo in (("render_every", 20, 0), ("render_fetches", 8, 1)):
        try:
            s[k] = max(lo, int(s[k]))
        except ValueError:
            s[k] = d
    if 0 < s["render_every"] < 8:
        s["render_every"] = 8                        # a stretch is 4 s: closer than this would read most of the file anyway
    try:
        s["reel_scene"] = max(5.0, float(s["reel_scene"] or 180))
    except ValueError:
        s["reel_scene"] = 180.0
    for k in ("prefer_original_audio", "prefer_imax", "probe", "auto_scenes", "scores", "faces", "faces_on_pause", "render", "scenesearch", "subs", "fullscreen"):
        s[k] = str(s[k]).lower() in ("yes", "true", "1", "on")
    if not s["tmdb_key"]:
        s["tmdb_key"] = os.environ.get("TMDB_KEY") or _key_from_ini(s["tmdb_key_from"])
    if not s["opensubtitles_key"]:
        s["opensubtitles_key"] = os.environ.get("OPENSUBTITLES_API_KEY", "")
    if not s["gemini_key"]:
        s["gemini_key"] = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or _gemini_key_from_file(s["gemini_key_from"])
    s["ipc_socket"] = s["ipc_socket"] or os.environ.get("THEATER_MPV_SOCK") or \
        os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "theater-mpv.sock")
    os.makedirs(s["data_dir"], exist_ok=True)
    os.makedirs(os.path.join(s["cache_dir"], "img"), exist_ok=True)
    os.makedirs(os.path.join(s["cache_dir"], "thumb"), exist_ok=True)
    return s
