# Using Foyer

Foyer is a page in your browser, served by a small program on the same computer. You browse and search your films
there, press Play, and the film opens in the player (mpv) on the screen or projector. Everything viewers need to
see during a film, such as captions and cards, appears in the player's own picture, not on the laptop.

## Where to start

1. **[Install](install.md)** it: the Debian package, or a checkout.
2. **[Your first evening](first-evening.md)**: point it at your films, add a TMDB key, play something, and set up the
   keys in the player.
3. Then read about what you want to do:

| I want to… | Read |
|---|---|
| browse, search and play; understand which copy plays and why | [Finding and playing films](playing.md) |
| save scenes, build a reel, show guests around | [Scenes, reels and shows](shows.md) |
| see and switch what the rig does with the sound, run blind tests, keep a record of each showing | [The room and its sound](sound.md) |
| find a moment by describing it, see who's on screen, ask where the loudest ceiling is | [Asking the library](ask.md) |
| see the shape of a film, read its story, and see your watching drawn | [Shapes, stories and insights](stories.md) |
| use keys in the player (mark a scene, show the shape, go on from another copy) | [Keys in the player](keys.md) |
| fix something that doesn't work | [Troubleshooting](troubleshooting.md) |

## What you need

| | Required | Optional, for more |
|---|---|---|
| **Computer** | Linux with Python 3.10 or newer (Ubuntu 24.04 is what it runs on) | |
| **Films** | A folder of films and series (a local disk, a network share or a debrid mount) | A WebDAV address for the same folder, as a second way to read it |
| **Player** | mpv, or a player that takes mpv's options and opens its IPC socket; the default is [mpv-object-audio](https://github.com/praveenchandrahas/mpv-object-audio) | |
| **Tools** | `ffmpeg` and `ffprobe` | `pdftotext` (poppler-utils), `rclone` for a backup |
| **Online** | | A [TMDB](https://www.themoviedb.org/settings/api) key for posters and details (strongly recommended); an OpenSubtitles account; a Gemini key |
| **The rest of the theatre** | | [seekthumbs](https://github.com/praveenchandrahas/seekthumbs) (thumbnails, which many features read), [Roomtone](https://github.com/praveenchandrahas/Roomtone)'s theater-ctld (the Sound page, scores), [Spatial-Lab](https://github.com/praveenchandrahas/Spatial-Lab), [mpv-shelf](https://github.com/praveenchandrahas/mpv-shelf) |

Foyer works as a plain film catalogue with nothing but the required column. Each optional piece switches on more
of it, and the page says what is missing where a feature needs it.
