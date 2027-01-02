# How it is built

```
 browser (web/: index.html, app.js, app.css, sw.js)
    │  GET /api/...   POST /api/... (X-Foyer: 1)
    ▼
 server.py ── ThreadingHTTPServer, one handler, the routes
    │
    ▼
 catalog.Catalog ── the hub: owns every part below, assembles what the page shows
    ├─ scan ─ rank ─ probe ─ tmdb ─ store            the library, the best copy, the state
    ├─ player.Player ─ playback.Playback              starting mpv, following it over IPC
    ├─ rig ─ score.Recorder ─ booth ─ blind ─ tickets the theatre's sound (theater-ctld)
    ├─ picture.Lane ─ render.Renderer ─ ask ─ room    measured lanes and their answers
    ├─ scenesearch ─ faces ─ follow ─ shapes ─ mood   helpers, spoken to in JSON lines
    └─ subs ─ plots ─ scripts ─ story ─ gemreader     the story's inputs and readers
```

## One process, many threads

`foyer serve` builds one `Catalog`, loads the last saved scan at once (so the page has something straight away),
starts a rescan, and starts the background jobs (see [jobs](jobs.md)). Then `server.serve(cat)` answers requests on a
`ThreadingHTTPServer`: one thread per request, all sharing the catalogue.

Shared state is guarded by `Catalog.lock` (an `RLock`). Jobs take it briefly to read or to swap in results; they never
hold it while reading a file or waiting on the network.

## How the page learns of changes

1. A job finishes something the page shows (a probe, TMDB details, a scan) and sets `Catalog.dirty`.
2. The `_assembler` thread waits 3 s to gather a burst, then calls `assemble()`: it decorates a private copy of the
   raw scan with TMDB details, probes, history, pins and ranking, and swaps in the result.
3. `Catalog.version` changes only when what the browser shows changes (and survives a restart).
4. The page polls `/api/status`; when `version` moves it asks `/api/library` again, which is served gzipped with an
   ETag of the version, so an unchanged library costs a 304.

## From a click to a picture

1. The page `POST`s `/api/play` with a title, release or scene.
2. `Playback` picks the copy ([ranking](../user/playing.md#which-copy-plays)), checks the file is readable (falling
   back to WebDAV through Foyer's own relay), works out the audio track, the start time and any reel or captions.
3. `Player.launch` starts the player, as its own systemd unit when Foyer is a service, so restarting Foyer doesn't
   end the film.
4. `Player._watch` connects to mpv's IPC socket and polls its properties about once a second. That feeds the
   now-playing bar, resume points (saved every 15 s), the play log, captions, stall detection and the score recorder.

## The page

`web/` is served as is: `index.html`, one `app.js`, one `app.css`, a service worker (`sw.js`) for the installable
app, and `match.js` (search matching, shared with its Node test). No framework and no build. The
Content-Security-Policy allows only Foyer's own scripts, so there are no inline handlers: `app.js` attaches every
listener, mostly through one delegated click handler keyed on `data-` attributes.

## State on disk

`store.Store` keeps `state.json` (history, lists, scenes, reel, settings): written atomically, copied daily into
`backups/`, restored from the newest good copy if damaged. Everything else a job makes lives in its own file or
folder under the data folder; see [Your data](../user/data.md).
