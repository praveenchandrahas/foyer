# Background jobs and helpers

Most of what Foyer knows is worked out in the background, by threads in the server process and by optional helper
processes. All of them follow the same few rules.

## The rules

1. **A film playing comes first.** A job that reads films or uses the network checks `player.now["playing"]` and stops
   (or waits) when a film starts. The renderer kills its ffmpeg and orender at once and starts that film again later;
   rclone is stopped mid-copy.
2. **Wait before the first round.** Each job starts a few minutes after Foyer does, so a restart doesn't compete with
   the scan and the page.
3. **Say how far it has got.** Each job has a `status()` that `/api/status` returns and Settings shows: done, pending,
   what it is doing now, and the last error in words.
4. **Keep what is made; redo only on change.** Results are keyed by what they depend on (the thumbnails' size and
   time, the best copy, the subtitles' hash, a version constant) and made again only when that changes.
5. **Never take the catalogue lock while waiting** on a file, the network or a helper.

## The jobs

Started by `foyer serve` (see the `serve` branch of `foyer`) and by `Catalog.__init__`:

| Job | Module | First round, then every | Does |
|---|---|---|---|
| Rescan | `catalog.rescan` | at start, then 15 min | Walks the library; keeps the last good scan when the mount is down. |
| Metadata | `Catalog._meta_worker` | on demand | TMDB details for new titles. |
| Probes | `probe.Prober` | on demand | Reads each release's tracks once. |
| Assembler | `Catalog._assembler` | on change, gathered over 3 s | Rebuilds what the page shows. |
| Scenes | `Catalog._scene_worker` | on demand | Automatic scenes from the scene book and Gemini. |
| Off-site copy | `offsite.Offsite` | 1 min, then 1 h | Copies the state and records with rclone to `backup_to`. |
| Image cache | `cachelimit.Limit` | 2 min, then 6 h | Keeps the cache under `cache_mb`. |
| Score recorder | `score.Recorder` | while a film plays | Reads theater-ctld's levels into the film's score. |
| Picture lanes | `picture.Lane` | 90 s, then 1 h | Reads brightness and colour from thumbnails (one ffmpeg per film). |
| Faces | `faces.Faces` | a few minutes after start | Makes the top films' casts ready, while nothing plays. |
| Renderer | `render.Renderer` | 5 min, then 1 h | Rendered sound lanes for the top `render_top` films. |
| Subtitles, plots, screenplays, Gemini reader | `subs`, `plots`, `scripts`, `gemreader` | 4 min, then 30 min | The story's inputs, in that order, then reading. |
| Scene search | `scenesearch.SceneSearch` | 3 min, then 30 min | Vectors, credits, places, themes, the taste map; then the Drive copy. |

## Helpers

Anything that needs numpy, torch or a model runs as a **helper**: a separate Python program in its own virtual
environment, so the server stays standard-library only and 50 MB.

| Helper | Lives in | Installed by |
|---|---|---|
| Faces (InsightFace) | `~/.local/share/foyer/faces` | `tools/faces/install.sh` |
| Scene search (SigLIP 2 or CLIP) | `~/.local/share/foyer/scenesearch` | `tools/scenesearch/install.sh` |
| orender (a program, not Python) | `~/.local/share/foyer/orender` | `tools/render/install.sh` |

**The protocol** is JSON lines on stdin and stdout, one request and one answer per line:

```
→ {"op": "hello"}
← {"ok": true, "model": "siglip2", "dim": 768}
→ {"op": "search", "text": "a storm at sea", "files": [...], "per_film": 2, "n": 30}
← {"ok": true, "hits": [...]}
```

Each helper's docstring lists its operations. An error is `{"ok": false, "error": "…"}`, never a traceback on
stdout.

**The lifecycle**: Foyer starts the helper on the first request (`python -I helper.py <dir> <idle seconds>`, at lower
priority), keeps it while it is useful (the face helper is pinged while a ready film plays, so a pause is answered in
0.17 s), and the helper exits by itself after its idle time (5 minutes). If it left just as Foyer asked, Foyer starts
it once more. Without the helper installed, the feature says how to install it and nothing else changes.

**To add a helper**: copy the shape of `tools/scenesearch/` (an `install.sh` that makes a venv and fetches its
packages and model, a `foyer_<name>.py` that answers JSON lines and exits when idle), add a stand-in with the same
protocol in `tests/fake_<name>_helper.py`, and a module in `foyer_lib/` that starts it, asks it, and reports
`installed()` and `status()`.
