# Keys in the player

Films play in mpv, on the projector, not on the laptop. A few things are asked for from the player itself, with keys
that send a message to Foyer. mpv doesn't know them until you add them to the player's `input.conf`.

## Which input.conf

The one in **the player's own config folder**:

| Player | File |
|---|---|
| [mpv-object-audio](https://praveenchandrahas.github.io/mpv-object-audio/) (the default) | `~/.config/mpv-object-audio/input.conf` |
| plain mpv | `~/.config/mpv/input.conf` |

!!! warning
    mpv-object-audio starts mpv with `--config-dir=~/.config/mpv-object-audio`, so a key added to
    `~/.config/mpv/input.conf` does nothing there. This is the most common reason a key seems dead.

## The lines to add

```
M script-message foyer-mark
k script-message foyer-shape
I script-message foyer-faces
```

| Key | What it does | Needs |
|---|---|---|
| ++shift+m++ | Saves a [scene](shows.md#scenes) at this moment; rename it on the title page. | |
| ++k++ | Shows the film's [shape](stories.md#the-shape-on-the-projector) across the picture for 8 s. | The film's shape (thumbnails and scene search). |
| ++shift+i++ | Names the cast on screen ([research only](ask.md#whos-on-screen-research-only)). | The face helper. |
| ++f8++ | Goes on from another copy when a film stops arriving. | Nothing: Foyer binds it itself while a film is stuck, and the player says so. |
| ++o++ | Omniphony's live sound-field overlay. | mpv-object-audio's own binding; not Foyer's. |

The letters are suggestions. `k` and `M` are free in mpv's defaults; `I` replaces mpv's stats toggle (`i` still shows
the stats), and while a film is stuck Foyer's ++f8++ stands in for mpv's *show the playlist*. Use any key you like with
the same `script-message`.

## During a programme or a tour

- The [interval](shows.md#a-programme-for-the-evening) stops the player paused on the picture; ++space++ goes on.
- mpv's own playlist keys (`<` and `>`) move through a reel, a programme or a tour, since each is one playlist.
