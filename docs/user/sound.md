# The room's sound

Foyer **never touches the audio path**. It reads what the rig reports, writes it down per film, and offers the
rig's own switches. This page covers all of that.

!!! note "What the levels are"
    Every level on these pages is what left for the amplifier: after room EQ, bass management and mpv's volume, before
    the amplifier's own knob. Not what reached your seat.

## The Sound page

The **Sound** page talks to `theater-ctld` (from [Roomtone](https://praveenchandrahas.github.io/Roomtone/)) at
`rig_url`, `http://127.0.0.1:8765` by default. Empty turns the page off. It shows:

- **The room**: each speaker on the plan with its level, 20 times a second.
- **What is playing** as the router sees it (*5.1 track: bed upmix*), the profile, whether the room correction is in
  the path, CamillaDSP's load, buffer and clipped samples.
- **Warnings**: the USB interface is missing, the film is bypassing the correction, the mode is pinned, samples
  clipped, gaps in the last minute.
- **Switches**: room correction, the mode (Auto, As mixed, 5.1 upmix, Stereo upmix), the two upmix flavours, the
  adaptive engine.

Each switch is one of theater-ctld's own actions, so its rules hold: before anything that causes a second of silence
or makes the sound louder while a film plays, it asks, and Foyer shows the question and waits for you. Measuring the
room and the speaker layout stay on theater-ctld's own pages; Sound links there.

The daemon's write token is read by Foyer's server from `rig_token_from` for each action and never reaches the page.
The Sound page answers this computer only, whatever `bind` says.

## Booth mode

**Booth** (in the now-playing bar and on Sound) turns the laptop into a projection booth while a film plays: dim,
amber, the bars out of the way.

| Part | What it shows |
|---|---|
| **The room** | Each speaker lit with what CamillaDSP sends it, live; the screen lit with the film's colour at that moment. Drag to turn. |
| **The Score** | The film's lanes with a playhead, and its moments marked. |
| **Coming up** | The next moments with a countdown: the ceiling or sub in its loudest 5 % for 3 s, an 18 dB rise after 10 s of quiet, a minute near black. |
| **Next sound** | The next sound or music cue from the film's SDH subtitles (`[helicopter approaching]` in 8 s), and two after. Never dialogue, never lyrics, never people's noises. |
| **Since the booth opened** | The highest peak sent to each group of speakers. |

A film with no score, rendered lanes or picture lane has no moments; one without SDH subtitles has no next sound. The
booth says which.

## Scores and receipts

While a library title plays, Foyer reads theater-ctld's level stream and folds it into **one row per second of the
film**: each speaker's peak and mean, with mpv's volume and mute beside them. Paused and buffering time is skipped;
seconds follow the film's clock, so jumps don't smear them. That record is the film's **score**.

- One score per film, filed by TMDB id, so it follows the film to a better copy. A later showing only fills seconds
  the earlier ones missed.
- It never stops a film. If theater-ctld refuses another stream (it serves four), the recorder retries every few
  seconds and the receipt says so.
- `scores = no` turns it off. It needs `rig_url`.

Each showing also gets a **receipt** in the play log, shown as **Last showing** on the film's page: when and how much
was watched, how the file reached the player, the rig's profile, mode and correction at the start, the loudest peak per
speaker, CamillaDSP's clipped samples, mpv's dropped frames, and stalls of 2 s or more. Anything not read says
*not measured* and why, never zero.

## The Score on a film's page

- **Where the sound sat**: three bands (screen, surrounds, ceiling) showing how each stretch's power was split between
  them, so a passage that moves overhead stands out however loud it is. Groups come from the speaker layout.
- **Sub**: brighter where the sub works harder, against its own range in this film.
- **Picture**: from the seekthumbs thumbnails, letterbox removed: how much is near black (navy, the projector's weak
  spot), the rest in its own colour, with lines for brightness and colourfulness against the film's average. Coded
  values, not light on the screen.
- **Use it**: click to play from there (like a scene: your place is kept), or focus it and use the arrow keys
  (++shift++ for a minute) and ++enter++. **See it in the room** replays a stretch in [the room](ask.md#the-room).

A stretch no showing reached stays empty rather than showing silence.

## Rendered sound lanes

A film needn't be watched to get sound lanes. Foyer can have **orender** (Omniphony's renderer, the one the player
uses) work out the film's own mix for your speaker layout, without playing anything.

1. ffmpeg copies the audio track out (through Foyer's relay when it reads with a Real-Debrid link or over WebDAV, so
   no signed link or login ever appears on a command line).
2. orender renders it to one channel per speaker, into a pipe (never PipeWire), from a temporary copy of Omniphony's
   config.
3. ffmpeg measures each channel's peak and RMS once a second.

A 5.1 or 7.1 mix needs no orender: ffmpeg decodes and folds it onto the layout's bed speakers.

**What is rendered**: only the film's [original mix](playing.md#which-copy-plays), lossless first (TrueHD, DTS-HD MA,
PCM, FLAC before any lossy copy), objects before channels. An Atmos track a hybrid release added to a 5.1 film is
not the film's sound.

**How it differs from a recording**: before CamillaDSP, so no room EQ or bass management (the sub lane is LFE alone)
and no mpv volume. Levels read louder, and a peak can pass 0 dBFS. A 5.1 or 7.1 mix has an empty ceiling lane. The
page says which kind it shows, and a recorded showing that covers half the film takes over.

**Sampled, by default**: a 4-second stretch every `render_every` seconds (20), fetching only those parts of the file
(using Matroska's index), 8 at a time (`render_fetches`). About 9 minutes a film on the author's line. **Render it all**
on a film's page reads the whole file; `render_every = 0` does so for every film.

**Which films**: a background job renders the top `render_top` (10): in progress, My List, then most voted on TMDB,
skipping films already recorded. Any film has **Render the sound lanes** on its Score. Rendering stops the moment a film
starts and begins again later.

**How the file is read**: with `rd_token_from` set, through Real-Debrid's own direct link for the file, asked of its
API (as decypharr does); then over WebDAV, when that is set; then through the mount (slower). A link whose host keeps
dropping the connection is asked for again. Real-Debrid can't give a link for a file it keeps inside an archive (one
link for a whole pack) or one it refuses (HTTP 451); those go on to WebDAV and the mount. When nothing can read a copy,
the next best copy is tried. The film's page names the first error.

**Set up**: `bash tools/render/install.sh`, then `foyer restart`. It takes the engine version your player already uses,
downloads that release of [Omniphony](https://github.com/mgth/Omniphony), checks its SHA-256 against GitHub's, and
copies out only `orender` and its engine into `~/.local/share/foyer/orender`. `render = no` stops the background job.

## Blind tests

**Sound › Blind test** plays one of your scenes under two settings of the rig, in an order only Foyer knows, and you
say which you preferred: room correction on/off, or two flavours of an upmix.

- **A round** plays the scene twice, once per setting, in random order. Pick 1, 2 or *can't tell*. The order stays on
  the server until the test ends.
- **Switching** happens with the player closed, so theater-ctld has nothing to ask. Every playing restarts the player
  after the same 4 s gap, so a profile change's silence gives nothing away. If the daemon asks anyway (another app is
  playing), the test stops.
- **Match levels** plays the louder setting quieter through mpv's volume from round two on, by what theater-ctld
  measured. The result says which rounds were matched.
- **Afterwards** your setting is put back, and the result (both settings, each round, the tally, the chance of so
  uneven a split by coin flips, the level difference) goes to `blind.jsonl`, with a row ready for the SDHT status page.

## The ticket wall

**Tickets** in the top bar has a stub for each showing (a film, concert or episode played 10 minutes or more, also one
streamed from Discover before it is in your library): when, how long, from where to where, the loudest sub and ceiling
peaks, any stalls. The barcode is the film's picture lane over the stretch you watched. A film played from one of its
scenes gets a stub marked **From a scene** after a minute; it counts towards the records only from 10 minutes. A streamed
film's stub says **Streamed** and shows TMDB's poster until the film reaches the library.

Above the wall are the **room's records**: longest sitting, hardest sub hit, loudest ceiling, busiest ceiling, most
showings in an evening, latest start, longest clean showing. Each ticket shows the records it broke at the time.
Hours before 5 am count as the evening before.
