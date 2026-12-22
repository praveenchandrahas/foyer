# Foyer

A light, local catalogue for a home theatre's film library, in the browser. Large posters, film details, search, Continue Watching, My List, series with seasons and episodes, demo reels, and one-click playback in mpv. It's built for a library where one film often comes in several releases, and it picks the right one to play.

It's one Python process using only the standard library (about 50 MB of memory), plus one HTML page, one stylesheet and one script, with no framework, build step, CDN or web fonts. It doesn't touch your files: it only reads them.

## Quick start

1. Copy the example settings and tell Foyer where your films are:
   ```
   mkdir -p ~/.config/foyer
   cp foyer.ini.example ~/.config/foyer/foyer.ini
   # edit it: set `library = /path/to/films`, and a TMDB key for posters and details
   ```
2. Open it:
   ```
   ./foyer open
   ```
   This starts the server if it isn't running and opens http://127.0.0.1:8686/ in your browser.

The first scan takes seconds. Posters and details then arrive from TMDB in the background, and each film's tracks are read once (a few MB per file) to choose the best version. You need Python 3.10 or newer, `ffmpeg`/`ffprobe`, and a player that accepts mpv options and exposes mpv's IPC socket. The default is [mpv-object-audio](https://github.com/praveenchandrahas/mpv-object-audio); plain `mpv` with `--input-ipc-server` works too.

Other commands: `./foyer serve` runs the server in the foreground, `./foyer scan` scans once and prints what it found, and `./foyer status` shows what the running server is doing.

## What's in it

| Section | What it holds |
|---|---|
| **Home** | A rotating hero, Continue Watching, Next Up for series, My List, Recently Added, your scenes, reference picks, and shelves such as genre groups, director spotlights, IMAX expanded, native Atmos and DTS:X, 3D, unwatched and highly rated, and under 100 minutes |
| **Films** | A grid with filters for shelf, decade, picture (4K, Dolby Vision, HDR, IMAX, 3D, remux), sound (native Atmos, DTS:X, DTS-HD MA, TrueHD), language, rating and watched; sorting; three poster sizes; collections and directors |
| **Series** | Seasons and episodes with stills, Next Up, mark an episode or a season watched |
| **Showcase** | Demo reels by format and brand, movie scenes grouped by film, reference picks, test and calibration signals, music and concerts |
| **3D** | Films with a 3D version (one card, with a "Play in 3D" button) and 3D demos |
| **Intros** | Your own short films, which can play before a feature: none, a chosen one, or a different one each time |
| **My List** | Your watchlist |

**Search** works across everything as you type. Words match titles, cast, directors, genres, collections and scene names, and you can narrow with `year:2010-2019`, `rating:8`, `dir:nolan`, `actor:"tom hardy"`, `genre:sci`, `lang:te`, `runtime:<100`, `in:"Reference Scenes"`, `is:scene`, or flags such as `atmos dtsx dv imax 4k 3d remux unwatched`.

**Title pages** show the details (cast with photos, crew, collection, where else it sits in your folders), every version with the reason the top one won, each version's audio tracks, the film's scenes and chapters, reference clips from your demo folders, and similar titles. A wrong TMDB match can be fixed from the page.

**The now-playing bar** follows whatever mpv is playing, even a film started outside Foyer. It has pause, seek, chapters, volume, audio and subtitle switching, stop, and "Mark scene".

## Which version plays

Size isn't quality. A release with an added Atmos remix can be bigger than the disc it came from, and many "hybrid" releases put a remix first while keeping the original mix as a later track. Foyer reads the tracks and ranks the versions in this order:

1. **Your choice:** a version (and track) you made the default.
2. **Playable:** a release that can't be read sinks to the bottom.
3. **The original sound, in the film's language.** A track labelled original wins first. Otherwise it's the track that matches what the plain disc remuxes of the film agree on. An object mix (Atmos, DTS:X) that only appears in hybrid releases counts as added. So a film whose disc carries DTS-HD MA 5.1 plays that track (Foyer passes the right `--aid`), not the added Atmos, while a film with native Atmos plays its Atmos.
4. **Picture:** UHD remux, then Dolby Vision, HDR10+, HDR, and IMAX expanded aspect (configurable), then resolution.
5. **Bitrate**, as the tie-break.

Each title page says why the top version won (for example "Original audio: DTS-HD MA 5.1 (labelled original) · 4K remux Dolby Vision IMAX"), and flags added mixes on the rest. Films in another language play with their own audio and English subtitles.

## Scenes

A scene is a named moment inside a full film or an episode, for example "the sandstorm" at 1:34:10. Its card shows the actual frame, and play starts right there, in the version it was set on, with the film's chosen audio track. You can add scenes:
- **while watching:** press `M` in mpv (add `M script-message foyer-mark` to the player's `input.conf`), then rename the scene on the title page;
- **on a title page:** with a name and a time, or from the file's chapter list;
- **with the contact-sheet tool:** `python3 -m foyer_lib.scenefind sheet FILE START END STEP out.jpg` grabs frames across a time window into one labelled image, which makes a scene quick to place by eye.

## Your data

- **Settings:** `~/.config/foyer/foyer.ini`.
- **State:** `~/.local/share/foyer/` holds watch history, My List, pins, match fixes, scenes and the TMDB and track caches.
- **Images:** `~/.cache/foyer/` holds posters, backdrops and frame grabs.

Watch history is shared with [mpv-shelf](https://github.com/praveenchandrahas/mpv-shelf) when it's installed: the newest position wins, so Continue Watching agrees with the player's own shelf.

## Security

By default the server listens on 127.0.0.1 only. It refuses requests whose Host header isn't a local address on its port, which stops DNS-rebinding pages from reaching it. Every request that changes something needs an `X-Foyer: 1` header, which a cross-site form can't send. Images are served only from Foyer's own cache, under fixed names. If you set `bind` to a network address, anyone on that network can browse and start playback, and nothing asks for a password.

## Status

Written with an AI assistant (Claude, Anthropic) and used by the author on one machine (Ubuntu 24.04, Chrome, a library of a few thousand files on a debrid mount). The parts that decide what a file is and which track plays have small unit tests (`python3 -m unittest discover -s tests`). The rest was checked by hand in the browser. Nobody else has run it yet, and it hasn't been tried on Windows or macOS.

Film and series details and images come from [TMDB](https://www.themoviedb.org/). This product uses the TMDB API but is not endorsed or certified by TMDB.

Licensed under the Apache License 2.0. Part of the [software-defined home theatre](https://github.com/praveenchandrahas/Software-Defined-Home-Theatre) project.
