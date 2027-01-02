# Your data, and what leaves the computer

Foyer **only reads your films; it never changes them.** It writes in two folders:

- the **data folder**, `~/.local/share/foyer/` (`data_dir`), which is yours;
- the **cache**, `~/.cache/foyer/` (`cache_dir`), which can always be made again.

## What is kept

"Backed up" means copied to `backup_to`, when set (below).

| What | Where | Backed up |
|---|---|---|
| Settings | `~/.config/foyer/foyer.ini` | yes |
| Watch history, My List, pins, match fixes, scenes, your reel, page settings | `state.json` | yes |
| A copy of the state each day, the last 30 | `backups/` | yes |
| The play log: each sitting, with its receipt (file name, not path) | `plays.jsonl` | yes |
| Scores: what the room was sent, per film | `scores/` | yes (only watching can make them again) |
| Blind tests | `blind.jsonl` | yes |
| Listening games | `where.jsonl` | yes |
| Gemini's calls and tokens for each film it placed scenes in (for the cost) | `gemini-scenes.jsonl` | yes |
| Scene-search vectors | `scenesearch/` | yes, in their own `scenesearch` folder |
| Picture lanes | `pictures/` | no, made again from thumbnails |
| Rendered sound lanes (and orender itself) | `rendered/`, `orender/` | no, rendered again |
| Faces: helper, models, portraits, vectors | `faces/` | no |
| Following an actor | `follow/` | no |
| The story's inputs: subtitles, plots, screenplays | `shapes/subs/`, `shapes/plots.json`, `shapes/scripts/` | no, fetched again; kept for your own use only |
| The stories read | `shapes/stories.json`, `shapes/read/` | not yet |
| TMDB details, tracks read from each file | `meta.json`, `probes.json` | no |
| Posters, backdrops, frame grabs (at most `cache_mb`, 2 GB) | `~/.cache/foyer/` | no |
| Addon links of what you played (readable only by you) | `~/.cache/foyer/streams.json` | no |

If `state.json` is ever damaged, Foyer sets it aside, goes back to the newest good daily copy and says so.

With [mpv-shelf](https://github.com/praveenchandrahas/mpv-shelf) installed, watch history is shared with it: the newest
position wins.

## Backing up

Set `backup_to` to an [rclone](https://rclone.org/) folder, such as `gdrive:Foyer backup`. Foyer copies the backed-up
files there soon after it starts, then every hour when something changed, and never deletes anything there.
`foyer.ini` and your scene book go too, so use a private folder if they hold keys.

## What leaves this computer

Your films never do, and neither do frames for face matching or scene search (both run here), theater-ctld's token,
or your logins for WebDAV and addons (the player gets an address on Foyer, never the link). Your Real-Debrid token
goes only to Real-Debrid's API, and its signed links never reach a command line or a log. What does:

| To | What | When |
|---|---|---|
| **TMDB** | Titles and years to match; requests for details, images and cast portraits | With a TMDB key |
| **Wikidata, Wikipedia** | TMDB and IMDb ids; article names | **On by default** (`subs = yes`), for films with thumbnails |
| **Script Slug, IMSDb, Daily Script** | Titles and years | **On by default** (`subs = yes`), for films with subtitles kept; `pdftotext = off` leaves Script Slug out |
| **OpenSubtitles** | The film's TMDB id; your login | With `opensubtitles_from` set |
| **Real-Debrid's API and download hosts** | Your API token (to the API only); asks for your account's torrent list and a direct link for the file being rendered (which adds it to the account's downloads list), then ranged reads of it | With `rd_token_from` set, while a sound lane renders |
| **Cinemeta**, **your Stremio addons** | Your search words (Cinemeta); IMDb ids, with season and episode (addons) | With `sources` / `sources_from` set |
| **Google Gemini** | Scene placement: title, year, running time, genres, synopsis, chapter names and 8–20 small frames per scene. Story reading: title, year, subtitle lines, plot and screenplay text | With a Gemini key (and, for stories, `shapes_gemini_tier`) |
| **Your rclone remote** | The backed-up files above | With `backup_to` set |
| **GitHub, PyPI, PyTorch, Hugging Face** | Downloads of orender, the helpers' packages and their models | Only when you run a helper's `install.sh` |

`subs = no` turns off the story's inputs: subtitles, plots and screenplays.
