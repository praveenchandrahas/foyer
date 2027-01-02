# Your first evening

From an installed Foyer to a film on the screen, in about ten minutes.

## 1. Tell Foyer where your films are

Open `~/.config/foyer/foyer.ini` (copied from the example in the [Install](install.md) step) and set:

```ini
[foyer]
library = /mnt/films
```

That is the only setting Foyer needs. Films can sit in folders of their own or loose; series are recognised from
`S01E02`-style names. Files under 300 MB are taken for samples and extras (`min_film_mb`). More folders go in
`extra`, separated by `;`.

## 2. Add a TMDB key (recommended)

Without one, Foyer shows file names and placeholders. With one, it fetches posters, details, cast and crew. Get a
free API key at [themoviedb.org](https://www.themoviedb.org/settings/api) and set `tmdb_key`, or point
`tmdb_key_from` at an ini file that holds it as `[shelf] tmdb_key` (mpv-shelf's and seekthumbs' settings do).

## 3. Open it

```bash
foyer open
```

This starts the server if it isn't running and opens http://127.0.0.1:8686/. The first scan takes seconds. Then, in
the background, posters and details arrive, and each film's tracks are read once (a few MB per file) so Foyer can
choose the best copy.

## 4. Play something

Pick a film and press **Play**. A card at the bottom says what Foyer is doing (checking the file, starting the
player, buffering) and says *Playing* only when the player reports it. The film starts once 5 seconds are in hand
(`buffer`).

The **now-playing bar** then follows the player: pause, seek, chapters, volume, audio and subtitles, stop. It follows
whatever mpv plays on Foyer's socket, even a film you started outside Foyer.

If nothing happens, see [Troubleshooting](troubleshooting.md#play-does-nothing).

## 5. Add Foyer's keys to the player

A few things are done from the player itself. Add these lines to the player's `input.conf`:

```
M script-message foyer-mark
k script-message foyer-shape
I script-message foyer-faces
```

!!! warning "Which input.conf?"
    mpv-object-audio starts mpv with its own configuration folder, so its `input.conf` is
    `~/.config/mpv-object-audio/input.conf`. A line in `~/.config/mpv/input.conf` does nothing there. Plain mpv reads
    `~/.config/mpv/input.conf`. The player reads the file when it starts, so the keys work from the next film.

What each key does is on [Keys in the player](keys.md).

## 6. Keep it running

```bash
foyer service
```

Foyer then starts at login and restarts if it stops. A film keeps playing when Foyer restarts: the player runs as a
systemd unit of its own.

## Next

- Connect the rest of the theatre: **seekthumbs** (`seekthumbs_store`) for the picture lanes and scene search,
  **theater-ctld** (`rig_url`, on by default) for the Sound page and scores. See [Install](install.md#optional-helpers).
- Back up what can't be made again: set `backup_to` to an rclone folder (see [Your data](data.md)).
- Browse the [settings](configuration.md).
