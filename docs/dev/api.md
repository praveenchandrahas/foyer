# HTTP API

The page is the API's only intended client, and the API may change between versions. It is documented here so you
can find your way in `server.py`, script a local task, or add an endpoint the same way as the others.

## Rules every request meets

| Rule | Why |
|---|---|
| The `Host` header must be a loopback name (or the `bind` address) on Foyer's port, else **403** `wrong host`. | DNS rebinding: a web page can't reach Foyer through a name it controls. |
| Every `POST` needs `X-Foyer: 1`, else **403** `refused`, and the connection is closed. | A cross-site form can't send a custom header, so other sites can't press Play. |
| Some routes answer only a request from this computer (`self.local()`), whatever `bind` is. | They act on the rig, relay a film through your login, or start local programs. |
| Bodies and answers are JSON. Errors are `{"error": "…"}` with 400, 403, 404 or 500. | |
| Titles and releases are addressed by a 12-hex-digit id (`/api/title/3f2a9c01b7de`). | A hash of the title's name and year (a release's: of its path), so it is stable across scans. |

```bash
# read
curl -s http://127.0.0.1:8686/api/status | python3 -m json.tool
# change something: note the header
curl -s -X POST -H 'X-Foyer: 1' -H 'Content-Type: application/json' \
     -d '{"action":"pause"}' http://127.0.0.1:8686/api/control
```

## Reading (GET)

| Route | Returns |
|---|---|
| `/api/status` | `version` (the page reloads the library when it moves), and each job's progress: scan, metadata, probes, faces, scene search, pictures, lanes, renders. |
| `/api/library` | The whole index the page browses (gzipped, with an ETag of `version`; 304 when unchanged). |
| `/api/title/<id>` | A title's full record: versions, tracks, scenes, cast, similar titles. |
| `/api/chapters/<id>` | A release's chapters. |
| `/api/now` | What the player is doing now. |
| `/api/progress?job=` | The start card's steps for a play request. |
| `/api/lanes/<id>` | The Score section: picture and sound lanes. |
| `/api/booth`, `/api/booth/<id>` | Booth mode, now and for a title. |
| `/api/ask`, `/api/room`, `/api/room/<id>?from=&to=` | Ask the library; the room and a replay. |
| `/api/tour` | The guest tour's stops. |
| `/api/tickets?before=` | A page of the ticket wall and the records. |
| `/api/insights` | What Insights draws beyond the index. |
| `/api/scenesearch?q=`, `?like=<title id>&at=<s>`, `?saved=1` | Find a scene by words, or like the thumbnail at a moment; the kept themes; with none of these, the helper's status. 503 when the helper can't answer. |
| `/api/findsound?q=` | Find a sound. |
| `/api/shelves`, `/api/taste`, `/api/mood?q=` | Places, the taste map, a mood for tonight. |
| `/api/shapes`, `/api/shapes/film/<id>`, `/api/shapes/average`, `/api/shapes/subtitles` | Shapes, a film's arcs, the average film, the story's inputs. |
| `/api/songs/<id>` | Where the subtitles say a song is heard. |
| `/api/follow?name=` / `?pid=` | Follow this actor: the job, or a person's results. |
| `/api/faces` | The face helper's status. |
| `/api/tmdb-search`, `/api/browse`, `/api/browse-list`, `/api/genres`, `/api/find`, `/api/find-seasons`, `/api/find-episodes` | TMDB search and Discover; films you don't have (with addons set). |
| `/api/rig`, `/api/rig/levels` | **Local only.** theater-ctld's status; the level stream. |
| `/api/blind`, `/api/lab`, `/api/where` | **Local only.** Blind tests, Spatial-Lab, the listening game. |
| `/img/<size>/<name>`, `/thumb/<id>[-<n>].jpg` | Images from Foyer's cache only, under fixed names. |
| `/dav/<id>/<name>`, `/stream/<id>/<name>` | **Local only.** A film relayed for the player from WebDAV or an addon's link. |
| `/rd/<id>/<name>` | **Local only.** A film relayed for the renderer's ffmpeg from Real-Debrid's direct link. |

## Changing things (POST, with `X-Foyer: 1`)

| Route | Body | Does |
|---|---|---|
| `/api/play` | `id`, and optionally `release`, `start` (`resume` or `begin`), `at` (seconds: a moment), `mode` (`2d` or `3d`), `aid`, `season`, `episode`, `intro`, `job` | Plays a title, a version, an episode or a moment. |
| `/api/go-on` | `same`, `at`, `job` | Goes on from another copy after a stall (what ++f8++ does). |
| `/api/control` | `action`: `pause`, `seek`, `seekto`, `stop`, `next-chapter`, `prev-chapter`, `volume`, `mute`, `audio`, `subs`, `fullscreen`; `value` | The now-playing bar's buttons. |
| `/api/watchlist`, `/api/watched`, `/api/pin`, `/api/match` | a title `id` and the change | My List, watched, the default version and track, a TMDB match fix. |
| `/api/scene`, `/api/scene/auto` | a scene, or titles to queue | Add, rename or remove a scene; queue automatic scenes (`{"all": true}` is `foyer scenes`). |
| `/api/reel`, `/api/programme`, `/api/tour` | | Edit or play the reel; play a programme; start the tour. |
| `/api/render`, `/api/faces/build`, `/api/faces/now` | `id`, `full` | Render a film's sound lanes next; make a cast ready; ask who's on screen. |
| `/api/scenesearch`, `/api/shelves`, `/api/shapes`, `/api/follow` | `action` | Keep or drop a theme, edit places, the story's commands (local only), follow an actor. |
| `/api/blind`, `/api/lab`, `/api/where`, `/api/rig/action` | | **Local only.** Blind tests, Spatial-Lab, the listening game, a theater-ctld action. |
| `/api/stream` | `key` (a link Foyer gave the page), `play` (false: only add it), `job` | Play or add a film from an addon. 502 when the addon's link fails. |
| `/api/rescan`, `/api/settings` | | Scan now; save settings made on the page. |

## Adding an endpoint

1. Put the work in the module that owns it (or a new one), not in `server.py`. The handler only parses, checks and
   calls.
2. Add the route beside its neighbours in `do_GET` or `do_POST`. Anything that acts on this computer checks
   `self.local()` first.
3. Return `send_json`. Validate input and answer 400 with a sentence, rather than letting an exception become a 500.
4. Add a test in `tests/test_server.py` (or the feature's own test file) that goes through the real handler, including
   the refusal cases: no `X-Foyer`, a foreign Host, not local.
