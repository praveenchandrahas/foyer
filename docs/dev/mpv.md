# Talking to mpv

Films play in mpv (by default [mpv-object-audio](https://praveenchandrahas.github.io/mpv-object-audio/), which is mpv
with object audio). Foyer starts it with ordinary options and then talks to it only over **mpv's JSON IPC socket**.
There is no Lua script on the player side: keys reach Foyer as `script-message`s, and everything Foyer shows on the
projector it sends as OSD commands. All of it is in `foyer_lib/player.py`.

## The socket

`ipc_socket`, by default `$XDG_RUNTIME_DIR/theater-mpv.sock`: the path every player of the theatre opens. Foyer does
**not** pass `--input-ipc-server`; the player must open the socket itself (mpv-object-audio does; for plain mpv, put it
in `mpv.conf`). So Foyer also follows a film started outside Foyer, from the file manager or mpv-shelf.

## Starting the player

`Player.launch(args, path, info, reel=(), cues=None)`:

1. Quits a player that is already on (killing it if it is stuck in a read that never returns).
2. Builds `[player] + [--cache-pause-wait=<buffer>, --cache-pause-initial=yes] + args`. `args` come from
   `playback.options()`: the file or a playlist, `--start`, `--aid`, subtitles, intro, titles.
3. Runs it through `own_unit()`: when Foyer is itself a systemd service, the player is started with
   `systemd-run --user --collect` as **its own unit**, so `foyer restart` doesn't end the film. The unit gets the
   desktop environment variables by name, so no value shows in a command line.
4. Logs the command and the player's output to the player log in the cache folder, and checks in the background that
   it really started (`_check_start`), keeping the reason if it didn't.

## Following it

`Player._watch` runs forever in a thread: connect, then poll `PROPS` (path, position, duration, pause, cache,
tracks, volume, mute, chapters, dropped frames) about once a second on one connection, and read events on it. From
that it:

- keeps `now` for the page's now-playing bar;
- saves the position every 15 s and when a file ends (the watch history);
- writes the play log and the receipt when a sitting ends;
- shows timed captions (`cues`) for reels and the tour;
- notices stalls: the picture waiting for the file 2 s or more. A stuck film gets a message on the picture and a
  temporary ++f8++ binding (`keybind F8 script-message foyer-go-on`).

A bug in following must never stop following: any exception is logged and the watch reconnects.

## Keys from the player

A key bound in the player's `input.conf` to `script-message foyer-…` arrives on every IPC client as a
`client-message` event. `_follow` dispatches them to callbacks the catalogue sets:

| Message | Callback | Does |
|---|---|---|
| `foyer-mark` | `on_mark(path, pos, info)` | Saves a scene. |
| `foyer-faces` | `on_faces()` | Who's on screen. Understood, but no key is suggested for it: the author keeps mpv's `i`/`I`, and the names come up on pause anyway. |
| `foyer-shape` | `on_shape()` | The film's shape on the picture. |
| `foyer-go-on` | `on_go_on` | Go on from another copy (bound by Foyer itself while a film is stuck). |

To add a key: pick a `foyer-<name>` message, add a callback attribute in `Player.__init__`, dispatch it in `_follow`
beside the others, set it in `Catalog.__init__`, and document the line for `input.conf` in
[keys](../user/keys.md).

## Drawing on the projector

Anything viewers should see goes **in mpv's picture**, never only on the laptop.

- **Text**: `Player.command(["show-text", text, ms])`. One connection, one command, closed.
- **Drawings**: `Player.overlay(cmd, secs)` with an `osd-overlay` command (`format: ass-events`). mpv removes a
  client's overlays when that client disconnects, so `overlay()` **holds its connection open** for `secs` and closes
  it to take the drawing away; a newer overlay ends the older one's hold. Sending an overlay with `command()`
  makes it vanish at once (that was the bug behind ++k++ doing nothing before 0.1.0).
- Give each overlay a fixed `id` (the shape uses `SHAPE_OSD = 61`) so a new one replaces the old.

## Testing against mpv

Unit tests stand in a fake socket server for mpv (see `tests/test_player_watch.py`). To see an overlay for real,
start a small window with an IPC socket and take a screenshot with `screenshot-to-file … window`; `vo=image` draws no
OSD, so it can't show one.
