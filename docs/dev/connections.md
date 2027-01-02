# How Foyer connects to the theatre

Foyer sits beside the theatre's audio path, never in it. This page lists everything it reads, everything it can
change, and how. Anything not listed here, Foyer doesn't touch.

## What it reads

| Source | What Foyer reads | Used for |
| --- | --- | --- |
| The library mount (`library` in `foyer.ini`) | File names and sizes; each file's tracks once (`ffprobe`, a few MB); sampled stretches of audio for rendered lanes (Matroska Cues ranged reads) | Versions, best-copy choice, rendered sound lanes |
| WebDAV (optional) | The same files, when the mount fails mid-film | Carrying on from another copy; rendered lanes |
| Real-Debrid's API (internet, optional, your token) | The account's torrents and their files; a direct link for a file (`/unrestrict/link`), read with ranges | Rendered sound lanes only |
| seekthumbs (`~/.cache/seekthumbs`) | `index.json` and `thumbs.pack` per film | Picture lanes, scene placement, Find a scene, Follow this actor |
| mpv's IPC socket | Position, pause, volume, mute, tracks, the playing file | Now-playing bar, scores, receipts, Booth mode |
| theater-ctld (`rig_url`, 127.0.0.1 only) | Status and the per-speaker level stream (20 a second) | Sound page, scores, receipts, Booth mode, blind tests |
| Omniphony's layout (`~/.config/omniphony/config.yaml`) | Speaker positions | The room in 3D, Where was that? |
| mpv-shelf's history | Watched and resume positions | Continue Watching, shared with the player |
| TMDB (internet) | Details, posters, cast, crew | The catalogue, Who's on screen |
| Gemini (internet, optional, your key) | Scene suggestions and frame choices; story readings | Automatic scenes, story shapes |
| OpenSubtitles (internet, optional, your account) | Subtitle files by TMDB id | Story shapes, Find a sound, Booth's next sound |
| Wikidata and Wikipedia (internet, on with `subs`) | Each film's article and its plot section | Story shapes |
| Script Slug, IMSDb, Daily Script (internet, on with `subs`) | Screenplays, kept only when they match the subtitles | Story shapes |
| Cinemeta (internet, with addons set) | Search results for titles not in the library | Films you don't have |
| Stremio addons (optional, your list) | Links for films you don't have | Films you don't have |

## What it can change, and how

| Target | What Foyer can do | The rule |
| --- | --- | --- |
| mpv | Start a film (as its own systemd unit), seek, pause, volume, tracks, stop; show captions on screen (`show-text`) | Only the player Foyer started or the one on the configured socket |
| theater-ctld | Room correction on/off, the mode, the upmix flavour, the adaptive engine | Only through theater-ctld's own actions, with its write token read from its file for each action; never answers its confirm question for you |
| Spatial-Lab | Start or stop `spatial-lab serve` from the room page; in Where was that?, mute and unmute its speakers and move a source | Never while a film plays; stops only the instance it started; restores every setting it changed; never sends master level or ceiling changes |
| Its own folders | `~/.local/share/foyer` (data) and `~/.cache/foyer` (cache) | Your films are never written to |
| `backup_to` (optional, rclone) | Copies the files marked off-disk, and scene-search vectors | Nothing is ever deleted there; copies only while nothing plays |

## Local helpers, started on demand

Each is a separate process with its own Python environment, spoken to in JSON lines, gone when idle:

- `tools/faces/`: InsightFace, for Who's on screen and Follow this actor (models for non-commercial research only).
- `tools/scenesearch/`: SigLIP 2 or CLIP, for Find a scene.
- Omniphony's `orender`, for rendered sound lanes.

None of them sends anything off the computer.

## Who can reach what

Foyer listens on 127.0.0.1 by default. Anything that acts on this computer (the Sound page's switches, blind tests,
the Spatial-Lab controls, Where was that?) answers this computer only, whatever `bind` is. Every request that
changes something needs the `X-Foyer` header. Details are on the [Security](../user/security.md) page; everything sent off the computer is listed in [Your data](../user/data.md#what-leaves-this-computer).
