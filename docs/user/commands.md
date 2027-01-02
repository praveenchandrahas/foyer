# Commands

`foyer` with no command is `foyer open`. From a checkout, run `./foyer`, or link it onto your PATH:
`ln -s "$PWD/foyer" ~/.local/bin/foyer`. The Debian package installs `/usr/bin/foyer`.

Every command reads `~/.config/foyer/foyer.ini`, or the file in `FOYER_CONFIG`.

## Running it

| Command | What it does |
|---|---|
| `foyer open` | Starts the server if it is down, then opens `http://127.0.0.1:8686/` in the browser. |
| `foyer start` | Starts the server if it is down (through the service, once there is one). |
| `foyer restart` | Restarts it. Needed after installing a helper or changing `foyer.ini`. |
| `foyer stop` | Stops it. A film that is playing keeps playing: the player runs as its own systemd unit. |
| `foyer status` | Is it running, and at which address; `--json` adds what each part is doing. Exit code 1 when it isn't running. |
| `foyer logs` | Its last 60 log lines (the journal under the service, else `foyer.log` in the cache folder). |
| `foyer service` | Sets up a systemd user service: Foyer starts at login and restarts if it stops. |
| `foyer service off` | Removes that service. |
| `foyer serve` | Runs the server in this terminal (what the service runs). |
| `foyer scan` | Scans the library once and prints what it found, without the server. |

`open`, `start`, `restart`, `service`, `serve` and `scan` stop with exit code 2 and a message when `library` isn't set.

## Asking the running server

These need Foyer running and say so when it isn't.

| Command | What it does |
|---|---|
| `foyer scenes` | Queues every title without scenes for [automatic scenes](shows.md#scenes); says whether Gemini Vision is on. |
| `foyer scenesearch` | [Scene search](ask.md#find-a-scene): installed or not, the model, how many films can be searched, the backup copy. |
| `foyer scenesearch now` | Starts the scene-search round now. |
| `foyer scenesearch bench` | Times the model on 200 of your thumbnails. |
| `foyer shapes subtitles` | What is kept for [the story](stories.md#the-storys-inputs): subtitles, cues, plots, screenplays, stories read, the Gemini reader. |
| `foyer shapes fetch` | Collects subtitles, plots and screenplays now. |
| `foyer shapes packets` | Writes reading packets for the films waiting to be read. |
| `foyer shapes import` | Checks the readers' answers and files the good ones; says what is wrong with the rest. |
| `foyer shapes try-gemini <film key>` | Gemini reads one film without filing it, and compares with the story filed. |
| `foyer shapes refuse-subs <film key> [why]` | Refuses a film's subtitle file; another is fetched. |

A **film key** is the one in a film's page address, such as `tmdb-movie-157336`.

## Tools in the checkout

| Command | What it does |
|---|---|
| `python3 tools/demo.py` | (needs Pillow) Builds a made-up demo library in `~/.cache/foyer-demo/` (`--seed` adds a My List and scenes). Run it with `FOYER_CONFIG=~/.cache/foyer-demo/foyer.ini foyer serve`, at port 8687. |
| `python3 -m foyer_lib.scenefind sheet FILE START END STEP out.jpg` | A labelled contact sheet of a time window, to place a scene by eye. |
| `python3 tools/fingerprint_scenebook.py` | Adds picture fingerprints to your scene book from a matching copy. |
| `python3 tools/eval_gemini.py` | Measures Gemini Vision's placements against scenes you placed. |
| `bash tools/faces/install.sh`, `bash tools/scenesearch/install.sh`, `bash tools/render/install.sh` | Install the [helpers](install.md). |
