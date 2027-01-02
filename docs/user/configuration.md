# Settings (foyer.ini)

Foyer reads `~/.config/foyer/foyer.ini`, or the file that `FOYER_CONFIG` names. Settings go under `[foyer]`. Only
`library` has to be set; everything else has the default shown here. A value is read as text: paths may start with
`~`, lists are separated by `;` (folders) or `,` (names and patterns), and switches take `yes` or `no`.

```ini
[foyer]
library = /mnt/films
tmdb_key_from = ~/.config/mpv-shelf/shelf.ini
backup_to = gdrive:Foyer backup
```

Change a setting, then `foyer restart`. A commented copy of every setting ships as `foyer.ini.example` (in the
checkout, or `/usr/share/doc/foyer/examples/` from the package).

!!! note "Keys and logins"
    Some settings hold keys or point at files that do (`tmdb_key`, `gemini_key`, `opensubtitles_from`,
    `webdav_url`, `rd_token_from`). Keep those files to yourself (`chmod 600`). With `backup_to` set, `foyer.ini` is copied there too,
    so use a private folder.

## The library

Where your films are and what counts as one.

| Setting | Default | What it does |
|---|---|---|
| `library` | *(empty)* | Where films live. The first one is the main library: mpv-shelf's history (Continue Watching) is keyed to it. |
| `extra` | *(empty)* | More folders to scan. Symlinks in them are followed to the file they point at, so nothing is listed twice. |
| `curated` | *(empty)* | Real subfolders of these become collections in Foyer ("Reference Scenes", "IMAX Content", ...). |
| `skip` | `__bad__, lost+found, .Trash-1000` | Folders never scanned (names, anywhere). |
| `rules` | *(empty)* | Optional: a sync-library.py whose MOVIE_RULES / TV_RULES give canonical titles, genre groups and franchises. |
| `min_film_mb` | `300` | Smaller files are not films (samples, extras), unless they are demos |
| `probe` | `yes` | Read each film release's tracks once (ffprobe, a few MB per file) |
| `ffprobe` | *(empty)* | Default: ffprobe on PATH; an MVC-capable build reads 3D discs better |
| `seekthumbs_store` | *(empty)* | Optional: a seekthumbs store; scene pictures come from it when it has the film, instead of reading the file. |
| `seekthumbs_library` | *(empty)* | The library that store was built from (default: the main library) |

## Which copy plays

How the best version of a film is chosen (see [Finding and playing](playing.md#which-copy-plays)).

| Setting | Default | What it does |
|---|---|---|
| `prefer_original_audio` | `yes` | The disc's own mix in the film's language, over added Atmos/DTS:X remixes |
| `prefer_imax` | `yes` | IMAX expanded-aspect editions over the plain ones |
| `display` | `sdr` | Your own films (intros) made in an SDR and an HDR10 grade: play the one for this display |

## The server and the player

Where Foyer listens, and the player it starts.

| Setting | Default | What it does |
|---|---|---|
| `bind` | `127.0.0.1` | Where the server listens; another address opens it to that network, with no password |
| `port` | `8686` | The server's port (the page is http://127.0.0.1:<port>/) |
| `player` | `mpv-object-audio` | The player Foyer starts: any command that takes mpv's options and serves its IPC socket |
| `fullscreen` | `yes` | The player opens full screen (mpv's --fs) |
| `ipc_socket` | *(empty)* | Default: $XDG_RUNTIME_DIR/theater-mpv.sock, as the players use |
| `buffer` | `5` | Seconds of film to have in hand before the picture moves (also after a stall); 0 = start at once |
| `region` | `US` | For age certificates; falls back to US |

## Details and artwork

TMDB, for posters, details and cast.

| Setting | Default | What it does |
|---|---|---|
| `tmdb_key` | *(empty)* | A TMDB API key, for posters, details and cast (or set TMDB_KEY) |
| `tmdb_key_from` | *(empty)* | Or an ini file holding it as [shelf] tmdb_key (mpv-shelf / seekthumbs) |
| `cache_mb` | `2000` | The posters, backdrops and frame grabs kept there; the least recently shown go first. 0 = no limit |

## Folders and backup

Where Foyer keeps what it writes, and the optional copy off this disk.

| Setting | Default | What it does |
|---|---|---|
| `data_dir` | `~/.local/share/foyer` | What Foyer keeps: state, play log, scores, lanes, the helpers (see README: Your data) |
| `cache_dir` | `~/.cache/foyer` | Posters, frame grabs, the last scan, the player's log: all can be made again |
| `shelf_history` | `~/.local/share/mpv-shelf/history.json` | Mpv-shelf's watch history, shared: the newest position wins |
| `backup_to` | *(empty)* | An rclone remote folder ("gdrive:Foyer backup") that also gets the state and its daily copies |

## When the mount can't read a file

Other ways to read the same library folder.

| Setting | Default | What it does |
|---|---|---|
| `webdav_url` | *(empty)* | Optional backup for files the mount can't read: the WebDAV address of the library folder (https://user:password@host/folder/). |
| `webdav_from` | *(empty)* | Or a seekthumbs config holding it as [seekthumbs] read_url_base |
| `rd_token_from` | *(empty)* | A file holding the API token: decypharr's config.json, or the token alone |

## Films you don't have

Stremio addons, off until set (see [Finding and playing](playing.md#films-you-dont-have)).

| Setting | Default | What it does |
|---|---|---|
| `sources` | *(empty)* | Their addresses, separated by ; |
| `sources_from` | *(empty)* | Or the Chrome profile Stremio's web app runs in: its installed addons are used |
| `sources_only` | *(empty)* | Of those, only the ones whose names start with these (separated by ;) |

## Scenes, reels and shows

Scenes found for you, the reel, the guest tour, and your own films.

| Setting | Default | What it does |
|---|---|---|
| `auto_scenes` | `no` | Hybrid auto-scene engine: your TMDB scene book + optional Gemini Vision auto-placer. |
| `scenebook` | *(empty)* | Your scene-book JSON (the format: scenebook.example.json); none ships |
| `gemini_key` | *(empty)* | Or set GEMINI_API_KEY / GOOGLE_API_KEY |
| `gemini_key_from` | *(empty)* | Optional path to an ini ([gemini] api_key) or plain key file |
| `gemini_model` | `gemini-flash-lite-latest` | The model that places scenes (auto_scenes with a key) |
| `scene_search` | `whole` | Whole: Gemini looks over the whole film (needs seekthumbs frames); windows: guessed stretches |
| `reel_scene` | `180` | Seconds a scene without an end of its own plays in a reel |
| `tour_s` | `300` | The guest tour: about this many seconds in all |
| `intros` | *(empty)* | Your own films: folders whose videos form the Intros section (grouped by the [intros] section, else by their title tag). |
| `intros_title` | `Intros` | The section's name, e.g. your own studio or project |
| `intro_skip` | `\.(cer\|csv\|zip\|md\|png\|txt\|json)$` | Regexes: never listed |
| `intro_tests` | `rigtest` | Regexes: listed under Showcase > Test and calibrate instead |

## The theatre's sound

theater-ctld, scores, the room view and Spatial-Lab.

| Setting | Default | What it does |
|---|---|---|
| `rig_url` | `http://127.0.0.1:8765` | The theatre's sound: Roomtone's theater-ctld, which Foyer's Sound page shows and drives. Empty turns the page off. |
| `rig_token_from` | `~/.local/state/theater/ctl-token` | Theater-ctld's write token, read for each switch; never sent to the page |
| `scores` | `yes` | Write down what each speaker was sent while a film plays (needs rig_url) |
| `room_layout` | `~/.config/omniphony/config.yaml` | The room view's speakers: Omniphony's measured layout (read only) |
| `room_ft` | *(empty)* | The room's width, depth and height in feet; empty = 10,10,9 (not measured) |
| `seat_from_back_ft` | *(empty)* | The seat's distance from the back wall; empty = 1 (not measured) |
| `ear_ft` | *(empty)* | Ear height when seated; empty = 2 |
| `lab_url` | `http://127.0.0.1:8780` | Spatial-Lab, the 3D test bench the room page starts and links to. Empty = not offered |
| `lab_cmd` | `spatial-lab` | How Spatial-Lab is run here; Foyer adds: serve --port <lab_url's port> |

## Rendered sound lanes

orender, for films never shown in the room (see [The room and its sound](sound.md#rendered-sound-lanes)).

| Setting | Default | What it does |
|---|---|---|
| `render` | `yes` | Render the top films' object tracks with orender for their sound lanes (needs tools/render/install.sh) |
| `render_top` | `10` | How many top films are rendered in the background (sampled unless render_every = 0); others when asked |
| `render_every` | `20` | Sample a few seconds every this many seconds, reading only those (0 = read the whole file) |
| `render_fetches` | `8` | Stretches read at once while sampling, to keep the line full |
| `orender_dir` | *(empty)* | Where install.sh put orender; empty = ~/.local/share/foyer/orender |
| `render_bridges` | *(empty)* | The player's format bridges; empty = ~/.local/opt/mpv-object-audio/lib |

## Who's on screen (research only)

The face helper (see [Asking the library](ask.md#whos-on-screen-research-only)).

| Setting | Default | What it does |
|---|---|---|
| `faces` | `yes` | Who's on screen when a film is paused (research only; needs tools/faces/install.sh) |
| `faces_python` | *(empty)* | The face helper's python; empty = ~/.local/share/foyer/faces/venv/bin/python |
| `faces_top` | `100` | How many top films get their cast ready in the background |
| `faces_on_pause` | `yes` | Say who's on screen each time a film is paused (otherwise only when asked) |

## Find a scene

The scene-search helper (see [Asking the library](ask.md#find-a-scene)).

| Setting | Default | What it does |
|---|---|---|
| `scenesearch` | `yes` | Find a scene by description (needs tools/scenesearch/install.sh) |
| `scenesearch_model` | `siglip2` | Siglip2 (SigLIP 2 Base, Apache-2.0) or clip (CLIP ViT-B/32, MIT: faster, English only) |
| `scenesearch_python` | *(empty)* | The helper's python; empty = ~/.local/share/foyer/scenesearch/venv/bin/python |
| `scenesearch_bwlimit` | *(empty)* | Rclone --bwlimit for the vectors' copy to backup_to (such as 4M); empty = none |

## Story shapes and subtitles

Subtitles, plots, screenplays and the story's reader (see [Story shapes](stories.md)).

| Setting | Default | What it does |
|---|---|---|
| `subs` | `yes` | Collect the films' subtitles for story shapes (files beside, text tracks, OpenSubtitles) |
| `subs_hours` | `1-9` | The hours when a text track may be copied out of a film (ffmpeg reads the whole file); off: never |
| `opensubtitles_from` | *(empty)* | An ini file with [opensubtitles] api_key, username, password (keep it to yourself: chmod 600) |
| `opensubtitles_key` | *(empty)* | Or set OPENSUBTITLES_API_KEY; the login goes in the file above |
| `pdftotext` | *(empty)* | For Script Slug's screenplays; empty = found on the PATH; off = that site isn't asked |
| `shapes_gemini_tier` | `off` | The story reader by Gemini: off \| free \| paid (the key's project's tier, said, not guessed) |
| `shapes_gemini_model` | *(empty)* | The model it reads with (empty: gemreader.DEFAULT_MODEL) |


## The [intros] section

Your own short films (the **Intros** section, and what can play before a feature) are grouped into cards by an
optional `[intros]` section: one line per card, `key = Card title | regex`, where the regex picks the files by name.
Files that no line picks are grouped by their title tag.

```ini
[intros]
film1 = SDHT: A File Becomes a Room | film1-intro|sdht-intro
rigtest = SDHT Rig Test | rigtest
```

*This page is generated from `foyer_lib/config.py` by `tools/docs_config.py`.*
