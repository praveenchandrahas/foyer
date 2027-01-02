# Troubleshooting

Start with `foyer status` (is it running, and what is it doing) and `foyer logs` (its last 60 log lines). The page's
**Settings** shows each background job's progress and last error.

## Foyer itself

??? question "`foyer start` says Foyer didn't come up"
    Run `foyer logs`. The usual causes are a mistake in `foyer.ini` or the port (8686) already taken; change `port` if
    another program has it.

??? question "Foyer doesn't know where your films are"
    Set `library = /path/to/films` under `[foyer]` in `~/.config/foyer/foyer.ini` (or the file `FOYER_CONFIG` names).

??? question "The Foyer app window says Foyer isn't running"
    The installed app (PWA) is only a window onto the server. Start the server (`foyer start`, or `foyer service` to
    keep it running); the window connects by itself.

??? question "A button does nothing after an update"
    A tab opened before the update keeps running the old page. Reload the tab (or close and reopen the app window).

??? question "No posters or details"
    Set a [TMDB key](first-evening.md) (`tmdb_key`, or `tmdb_key_from` pointing at a file). Details arrive in the
    background after a scan; a wrong match is fixed from the title's page.

## Playing

### Play does nothing

- **The player isn't found.** `player` in `foyer.ini` names it (`mpv-object-audio` by default). With plain mpv, set
  `player = mpv`.
- **The player starts but Foyer doesn't see it.** Foyer talks to mpv over its IPC socket (`ipc_socket`,
  `$XDG_RUNTIME_DIR/theater-mpv.sock` by default) and doesn't add `--input-ipc-server` itself. mpv-object-audio opens
  that socket; for plain mpv add `input-ipc-server=…` with the same path to `mpv.conf`. See [install](install.md).
- **The card at the bottom says why.** Read it: it names the step that failed (checking the file, WebDAV, starting
  the player, loading).

??? question "A film plays a different copy than I expected"
    The title page lists every version with the reason the top one won. See
    [which copy plays](playing.md#which-copy-plays). Make another the default from that list.

??? question "A film stops halfway"
    The mount or the link stopped giving bytes. Press ++f8++ in the player to go on from another copy at the same
    moment. Setting `webdav_url` gives Foyer a second way to read the same file.

??? question "A title says Can't be read"
    None of its copies could be read when last tried. Foyer tries again every day. With addons set, **Find another
    copy** on its page asks them for one that works.

### A key in the player does nothing

Almost always the key is in the wrong `input.conf`: mpv-object-audio reads `~/.config/mpv-object-audio/input.conf`,
not `~/.config/mpv/`. See [keys](keys.md).

## Features that need a helper or the rig

| The page says | Do this |
|---|---|
| the face helper isn't installed | `bash tools/faces/install.sh` (package: `/usr/lib/foyer/tools/faces/install.sh`), then `foyer restart` |
| scene search isn't installed | `bash tools/scenesearch/install.sh`, then `foyer restart` |
| orender isn't installed | `bash tools/render/install.sh`, then `foyer restart` |
| the Sound page can't reach theater-ctld | Install and start Roomtone's theater-ctld, or leave `rig_url` empty to hide the page |
| a film has no picture lane, no shape, no scene search | It has no seekthumbs thumbnails yet; run seekthumbs on it |
| CamillaDSP gave no levels | Nothing was going through the DSP (for example, the USB audio interface was unplugged); the receipt says so rather than recording zeros |
| theater-ctld refused another level stream | It serves four at once; close Sound pages open in other tabs |

## Sound lanes and renders

??? question "A render failed with a WebDAV error (503), or the mount failed halfway"
    Real-Debrid's WebDAV can refuse a file, and the mount can fail partway through one, while Real-Debrid's own
    direct link still reads it. Set `rd_token_from` (decypharr's `config.json` holds the token) and `foyer restart`:
    renders then ask Real-Debrid's API for each file's link first, and fall back to WebDAV and the mount (much slower:
    about an hour and a half a film). When nothing works it tries the next copy. The film's page names the first
    error; "inside an archive" or "HTTP 451: infringing_file" means Real-Debrid itself can't give that file.

??? question "The sound lanes look louder than a showing"
    Rendered lanes are before the room EQ, bass management and volume. See
    [rendered sound lanes](sound.md#rendered-sound-lanes).

## Subtitles for the story

??? question "OpenSubtitles stopped downloading"
    The account's daily downloads ran out; Foyer goes on the next day. `foyer shapes subtitles` shows where things
    stand and the last error.

??? question "A film's subtitles are for another cut"
    `foyer shapes refuse-subs <film key>` refuses the file and asks for another.

## Still stuck

Open an [issue](https://github.com/praveenchandrahas/foyer/issues) with what `foyer status` and `foyer logs` say
(check the log for anything private first).
