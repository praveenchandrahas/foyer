# Foyer

[![ci](https://github.com/praveenchandrahas/foyer/actions/workflows/ci.yml/badge.svg)](https://github.com/praveenchandrahas/foyer/actions/workflows/ci.yml)
*The badge means: the unit tests pass on Python 3.10 and 3.12, and the catalogue scans, serves and saves on a made-up demo library on a clean Ubuntu. It does not cover a real library, TMDB or playback.*

**The front of house for a software-defined home theatre.** Foyer runs the film library, puts on the show, and knows
the room it plays in. It started as a catalogue and grew into the theatre's control centre, and into a library that
understands its own films: what is in each scene, who is on screen, where the sound goes, and how each showing
sounded in the room.

- **A library that picks the right copy.** A film often comes in several releases; Foyer reads their tracks, ranks
  them (lossless object audio, the original mix, the full cut) and plays the best in one click, in mpv. If the mount
  fails midway, it offers to carry on from another copy at the same moment.
- **A library that understands its films.** [Find a scene](#find-a-scene) by describing it ("a storm at sea"),
  [ask the library](#ask-the-library-and-the-room) where the most sound overhead or the darkest stretch is,
  [see who's on screen](#whos-on-screen-research-only) when you pause, and [follow one actor](#follow-this-actor-research-only)
  through every film you own. All of it is worked out on this computer from the files and thumbnails already there:
  no frame leaves it.
- **A theatre that knows its room.** The speakers drawn in 3D where they really are, [the rig's sound](#the-theatres-sound)
  and its switches, a [score](#what-the-room-did-scores-and-receipts) of what every speaker was sent during each
  showing (or [rendered from the file](#rendered-sound-lanes) without playing it), [blind tests](#blind-tests) of the
  room's settings, and [Spatial-Lab](#ask-the-library-and-the-room) and [a listening game](#where-was-that) that
  moves sound around the real speakers.
- **Something to show guests.** A [guest tour](#a-guest-tour) of the library's best moments with captions on the
  projector, [booth mode](#booth-mode) for the dark, an [evening's programme](#a-programme-for-the-evening) of reel,
  film and interval, demo reels, and a [ticket wall](#the-ticket-wall-and-the-rooms-records) of every showing and the
  room's records.
- **Your watching, kept.** Continue Watching shared with the player's own shelf, a play log, and
  [Insights](#whats-in-it): a year of evenings, the room's busiest hours, the library by decade, format and language.

Underneath it is still light. The server is one Python process using only the standard library (about 50 MB of
memory), and the page is one HTML file, one stylesheet and one script, with no framework, build step, CDN or web
fonts. The heavier parts (the face models, the scene-search model, the renderer) are optional helpers, each in its own
environment, started when needed and gone when idle. Foyer only reads your films; it never changes them. It's part of
the [software-defined home theatre](https://github.com/praveenchandrahas/Software-Defined-Home-Theatre), alongside
[Roomtone](https://github.com/praveenchandrahas/Roomtone), [mpv-object-audio](https://github.com/praveenchandrahas/mpv-object-audio),
[Spatial-Lab](https://github.com/praveenchandrahas/Spatial-Lab) and [seekthumbs](https://github.com/praveenchandrahas/seekthumbs).

[How Foyer connects to the theatre](docs/architecture.md) lists everything it reads and everything it can
change.

Much of this is new, and much of it has so far been tested only with stand-ins for the rig and the models: the
[Status](#status) section says, feature by feature, what has run in the real theatre and what hasn't.

![Home: a rotating hero, then Continue Watching](docs/screenshots/home.jpg)

<table><tr>
<td><img src="docs/screenshots/films.jpg" alt="Films grid with shelf and format filters"></td>
<td><img src="docs/screenshots/versions.jpg" alt="A film's versions, best first, with the reason it was chosen"></td>
</tr><tr>
<td><img src="docs/screenshots/series.jpg" alt="A series: a saved scene, then seasons and episodes"></td>
<td><img src="docs/screenshots/search.jpg" alt="Search narrowed by director"></td>
</tr><tr>
<td><img src="docs/screenshots/score.jpg" alt="A film's Score: where the sound sat between screen, surrounds and ceiling, the sub below it, then the picture: near black, lit in its colour, its brightness and how colourful, with the values at a saved scene"></td>
<td><img src="docs/screenshots/ask.jpg" alt="Ask the library: the stretches with the most sound overhead and the biggest quiet-to-loud jump"></td>
</tr><tr>
<td><img src="docs/screenshots/room.jpg" alt="The room: the speaker layout in 3D, replaying what each speaker was sent over one stretch of a film"></td>
<td><img src="docs/screenshots/blind.jpg" alt="Blind test: a new test on a saved scene, and an earlier test's rounds and result"></td>
</tr></table>

*The screenshots show a made-up library: every title, person, poster and release is fictional, generated by `tools/demo.py`. So are the measurements: the picture lanes, the recorded scores, the room's speaker layout and size, and the blind test results were invented by the same script, not measured in any room. To try it yourself: `python3 tools/demo.py`, then `FOYER_CONFIG=~/.cache/foyer-demo/foyer.ini ./foyer serve` and open http://127.0.0.1:8687/ (`python3 tools/demo.py --seed` adds a My List and saved scenes). The demo files take no disk space and can't be played.*

## Quick start

1. Copy the example settings and tell Foyer where your films are:
   ```
   mkdir -p ~/.config/foyer
   cp foyer.ini.example ~/.config/foyer/foyer.ini
   # edit it: set `library = /path/to/films`, and a TMDB key for posters and details
   ```
2. Open it:
   ```
   ./foyer open
   ```
   This starts the server if it isn't running and opens http://127.0.0.1:8686/ in your browser.

The first scan takes seconds. Posters and details then arrive from TMDB in the background, and each film's tracks are read once (a few MB per file) to choose the best version. You need Python 3.10 or newer, `ffmpeg`/`ffprobe`, and a player that accepts mpv options and exposes mpv's IPC socket. The default is [mpv-object-audio](https://github.com/praveenchandrahas/mpv-object-audio); plain `mpv` with `--input-ipc-server` works too.

To give Foyer its own window and icon, install it as an app: in Chrome or Edge, use the install button at the right of the address bar (or the menu's "Install Foyer"). The app opens at Home and shows a "Foyer isn't running" message, then connects by itself once the server is up.

To keep Foyer running, run `./foyer service` once. A film keeps playing if Foyer is restarted or stopped: the player runs as a systemd unit of its own. It sets up a systemd user service that starts Foyer at login and restarts it if it stops (`./foyer service off` undoes it). Then, from any terminal:

| Command | What it does |
|---|---|
| `foyer start` | start the server, if it's down |
| `foyer restart` | restart it |
| `foyer stop` | stop it |
| `foyer status` | is it running? |
| `foyer logs` | its last 60 log lines, when something's wrong |

These work without the service too. For `foyer` to work outside the folder, link it onto your PATH: `ln -s "$PWD/foyer" ~/.local/bin/foyer`. `foyer serve` runs the server in the terminal, and `foyer scan` scans once and prints what it found.

## What's in it

| Section | What it holds |
|---|---|
| **Home** | A rotating hero, Continue Watching, Next Up for series, a strip of figures that leads to Insights, My List, Recently Added, and shelves such as genre groups, director spotlights, IMAX expanded, native Atmos and DTS:X, 3D, unwatched and highly rated, and under 100 minutes. At the bottom, after Series, one Showcase row holds your scenes and then your reference picks, apart from the films |
| **Films** | A grid with filters for shelf, decade, picture (4K, Dolby Vision, HDR, IMAX, 3D, remux), sound (native Atmos, DTS:X, DTS-HD MA, TrueHD), language, rating and watched; sorting; three poster sizes; collections and directors |
| **Series** | Seasons and episodes with stills, Next Up, mark an episode or a season watched |
| **Discover** | Trending, new, popular and top-rated films and series from TMDB, with genres; shown when addons are set (see [below](#films-and-series-you-dont-have)) |
| **Showcase** | Demo reels by format and brand, movie scenes grouped by film, reference picks, your reel (scenes and clips played one after another, see [below](#the-reel)), test and calibration signals, music and concerts |
| **3D** | Films with a 3D version (one card, with a "Play in 3D" button) and 3D demos |
| **Intros** | Your own short films, which can play before a feature: none, a chosen one, or a different one each time |
| **My List** | Your watchlist |
| **Sound** | What the rig is doing with the sound, its switches, and [blind tests](#blind-tests); shown when [theater-ctld](#the-theatres-sound) is set (it is by default). **Booth** (in the now-playing bar) is the same room, dimmed for the dark, with the film's score and what's coming up |
| **Ask** | Find a scene by describing it, fixed questions about the library answered from what Foyer measured, and the room drawn in 3D (see [below](#ask-the-library-and-the-room)) |
| **Tickets** | A ticket for every showing (film, date, how long, the barcode of its picture) and the room's records: the longest sitting, the hardest sub hit, the busiest ceiling, the latest start (see [below](#the-ticket-wall-and-the-rooms-records)) |
| **Insights** | Your library and your watching, drawn: a year of days coloured by how long you watched, the hours of the week the room is in use, the library growing, films by decade with how much of each you have seen, by running time, picture, sound, shelf and language, where the room on the disk goes, the largest titles, and what the copies ranked below the best one cost. Every bar leads to the films it counts **The shape of your films:** every film's brightness, colourfulness and (where a sound lane exists) loudness from its first frame to its end credits, each against its own average, all of them averaged over four acts. |
| **Shapes** | Every film with thumbnails and scene search's vectors gets three more arcs: **Feeling** (how its thumbnails look to the scene-search model, between joyful or warm and grim or frightening: the picture, not the story), **Pace** (how much each thumbnail differs from the one before) and **Tension** (louder, darker and faster than the film's own average; without a sound lane, darker and faster only, and the page says so). The Feeling arc is matched by dynamic time warping against the six shapes Reagan and others found in novels (rags to riches, riches to rags, man in a hole, Icarus, Cinderella, Oedipus), and the film is named for the nearest, or "no clear shape" when a second fits within a tenth as well. A film's page has a **Shape** section with the arcs (click to play from that point) and the five films shaped most like it; the Shapes page (from Insights) has the library grouped by shape, each group a shelf, best fit first. |
| **Shelves by place** | Sixteen places (desert, snow and ice, the open sea, underwater, space, jungle, forest, mountains, a big city at night, a small town, rain, a palace or a castle, a battlefield, inside a spaceship, a courtroom, a moving train), each a description or two searched across every film's thumbnails by scene search, in its background round, never while a film plays. A film is on a place's shelf when at least three of its thumbnails (about a minute) score 0.05 or more, and it brings its best moment there. Showcase › **Places** has a row for each place with two films or more (how many films, and about how many minutes are there); **Play as a tour** plays each film's moment one after another in the player, each opening with a card naming the place and the film; **Make these a reel** adds them to your reel. Home shows two places, a different two each day. Add places of your own in Settings (one description a line). |
| **A mood for tonight** | A box on Home: describe the evening ("epic battles", "big and colourful, under 2 hours", "something dark") and get films, not moments, each with three thumbnails a few minutes apart that show why. Each film is scored by how much of it is near the words: the mean of its best 5% of thumbnails, so one matching scene doesn't decide it. Words about the picture (bright, sunny, dark, gloomy, colourful, vivid, grey, muted) also count the film's brightness or colourfulness from its picture lane, at half the weight; a running time ("under 2 hours", "over 150 minutes", "short") leaves out the films outside it. Unwatched films only, unless you tick "include watched". Each answer has Play, My List and Programme. When the pictures hardly tell the films apart on the words (abstract moods: "sad", "romantic"), the answer says it's a weak one. The score arc and the subtitles' sound cues aren't folded in yet. |
| **Subtitles for the story** | For story shapes' next step (reading the story), Foyer collects each film's English dialogue into `shapes/subs/` in the data folder, SDH first: a subtitle file beside the film is copied; otherwise a text track inside it is copied out by ffmpeg, which reads the whole file over the network, so only between the hours of `subs_hours` (1 to 9 by default; `off` on a slow line), only while nothing plays and nothing is rendered, and stopped the moment a film starts; otherwise, for films whose subtitles are only pictures, OpenSubtitles is asked by the film's TMDB id, with your own account (`opensubtitles_from` in `foyer.ini`: a file with `[opensubtitles]` `api_key`, `username`, `password`; keep it to yourself with `chmod 600`). A free account downloads 20 files a day, and Foyer stops when OpenSubtitles says none are left. It picks English files that weren't machine-translated, SDH first, then from trusted uploaders, then the most downloaded. `foyer shapes subtitles` says how many are kept and from where; `foyer shapes fetch` starts a round now. These files stay on this computer: they aren't in the `backup_to` copy. Each kept file is also split into what is said and what is heard, by the usual SDH conventions: speech, speaker labels (`JOHN:`, `[Man on radio]`), sound cues (`[thunder rumbles]`, `(GUNSHOTS)`), music (`[tense music]`, `♪` lyrics, `[♪ "Song" by Artist ♪]`) and how a line is spoken (`[in Spanish]`), each with its times; whatever fits none of those is counted as unknown, never guessed. `foyer shapes subtitles` gives the counts. |

**Search** works across everything as you type. Spaces and punctuation don't matter ("spiderman"), initials work ("lotr"), and when nothing matches, near spellings are shown ("interstelar"). Words match titles, cast, directors, genres, collections and scene names, and you can narrow with `year:2010-2019`, `rating:8`, `dir:nolan`, `actor:"tom hardy"`, `genre:sci`, `lang:te`, `runtime:<100`, `in:"Reference Scenes"`, `is:scene`, or flags such as `atmos dtsx dv imax 4k 3d remux unwatched`.

**Title pages** show the details (cast with photos, crew, collection, where else it sits in your folders), every version with the reason the top one won, each version's audio tracks, the film's scenes and chapters, reference clips from your demo folders, and similar titles. A wrong TMDB match can be fixed from the page. A film's page also has its [Score](#the-score-on-a-films-page), the receipt of its **Last showing** (see [scores and receipts](#what-the-room-did-scores-and-receipts)), **Programme** (your reel, then the film, see [below](#a-programme-for-the-evening)), and, with the face helper installed, **✦ Build in-scene** (see [Who's on screen](#whos-on-screen-research-only)).

**While something starts,** a card at the bottom says what Foyer is doing: checking the file, switching to WebDAV or another copy, starting the player, loading the film at the scene's time, buffering. Films start once 5 seconds are in hand (`buffer` in `foyer.ini`; 0 starts at once). The card says "Playing" only once the player reports it, and says why if it can't. Library scans and scene searches use the same card, and the player's buttons confirm what they did.

**When a film stops arriving midway,** because the mount or a link fails, Foyer says so on the page and in the player, and offers to go on from another copy at the same moment (`F8` in mpv): the same file over WebDAV first, then the copies of the same cut, then the rest. For films started from Foyer it also notices when the player closes long before the end because the file broke off.

**The now-playing bar** follows whatever mpv is playing, even a film started outside Foyer. It has pause, seek, chapters, volume, audio and subtitle switching, stop, and "Mark scene", and, for a film with the face helper installed, **Who's on screen** (research only, see [below](#whos-on-screen-research-only)).

## Which version plays

Size isn't quality. A release with an added Atmos remix can be bigger than the disc it came from, and many "hybrid" releases put a remix first while keeping the original mix as a later track. Foyer reads the tracks and ranks the versions in this order:

1. **Your choice:** a version (and track) you made the default.
2. **Playable:** a release that can't be read sinks to the bottom.
3. **The original sound, in the film's language.** A track labelled original wins first. Otherwise it's the track that matches what the plain disc remuxes of the film agree on. An object mix (Atmos, DTS:X) that only appears in hybrid releases counts as added. So a film whose disc carries DTS-HD MA 5.1 plays that track (Foyer passes the right `--aid`), not the added Atmos, while a film with native Atmos plays its Atmos.
4. **Picture:** resolution, then IMAX expanded aspect (configurable: the taller picture shows on any screen), then remux over encode, Dolby Vision, HDR10+ and HDR. A file under half the film's running time, such as a prologue, never beats the film.
5. **Bitrate**, as the tie-break.

**Resume** goes on with the copy you were watching, even if another ranks higher. If that copy can't be read, or you made another version the default since, it starts that one at the same moment (found by matching thumbnails, or by running time when there are none, which is only near when the cuts differ).

**Watched, and where you stopped, belong to the film, not to the file.** When the copy you watched is replaced by another (a better release, a new debrid link), the film stays watched, a half-watched one stays in Continue Watching, and Resume goes on in the best copy that is there, at the same moment by the same rule. The same holds for each episode of a series. The Versions list says so beside that copy ("in a copy that's gone").

A title none of whose copies can be read is marked "Can't be read" and kept off Home. Foyer tries it again every day. With [addons set](#films-and-series-you-dont-have), its page has "Find another copy", which asks them for one that works.

Each title page says why the top version won (for example "Original audio: DTS-HD MA 5.1 (labelled original) · 4K remux Dolby Vision IMAX"), and flags added mixes on the rest. Films in another language play with their own audio and English subtitles.

### When the mount can't read a file

Foyer checks the file before it starts the player. With `webdav_url` (or `webdav_from`, a seekthumbs config that already holds the address) set to the WebDAV address of the same library folder, a file that gives an error, or nothing within 10 seconds, plays over WebDAV instead: the same release, with the same resume point. The player opens an address on this computer and Foyer passes the bytes on, so your login never reaches the player or its log. If WebDAV doesn't have it either, another readable copy plays. A mount that fails halfway through a film is handled as described [above](#whats-in-it). 3D playback always uses the mount.

## Scenes

A scene is a named moment inside a full film or an episode, for example "the sandstorm" at 1:34:10. Its card shows the actual frame, and play starts right there, in the version it was set on, with the film's chosen audio track. Playing a scene doesn't move your place in the film, unless you watch on for ten minutes. You can add scenes:
- **while watching:** press `M` in mpv (add `M script-message foyer-mark` to the player's `input.conf`), then rename the scene on the title page;
- **on a title page:** with a name and a time, or from the file's chapter list;
- **automatically:** click **✦ Auto-find scenes** on a title page, or **Find scenes for new films** in Settings (`foyer scenes` does the same from a terminal). With `auto_scenes = yes` in `foyer.ini`, new titles are queued by themselves after each scan. Two sources are tried in turn:
  1. **Your scene book:** a JSON file of famous moments, keyed by TMDB id, that `scenebook` in `foyer.ini` points to. Foyer doesn't come with one; `scenebook.example.json` shows the format. A film scene can also carry a picture fingerprint: 64-bit hashes of the seekthumbs thumbnails from five minutes before to five minutes after the scene. When your version has seekthumbs thumbnails, Foyer slides that run along them and places the scene where the pictures match, which works for any cut: an extended edition, an extra studio logo, an IMAX or scope framing. (Stretching the timeline can't do this: an extended edition's inserts shift the scenes after them by a fixed amount.) Without a match, a film's times are used as they are when your version runs within 30 s of the book's, and scaled when it's within 8 %; otherwise the scene is skipped. `tools/fingerprint_scenebook.py` adds fingerprints from a matching version in your library.
  2. **Gemini Vision (optional, off without a key).** Set `gemini_key` (or `GEMINI_API_KEY`, or `gemini_key_from` pointing at a file). Gemini suggests a film's showpiece scenes with a rough time window, then Foyer shows it frames from that window, taken from seekthumbs when it has the film and read from the file only when it doesn't, and it picks where the scene starts. Only medium- and high-confidence answers are kept. Scenes it places are labelled "Gemini Vision", so you can tell them from the scene book's. `tools/eval_gemini.py` measures how close Gemini gets, against scenes you placed yourself.

  **What it sends to Google:** the film's title, year, runtime, genres, synopsis and chapter names, and for each scene 8 to 20 small frames from your copy (seekthumbs thumbnails, or 320-pixel-wide grabs). Nothing is sent without a key. The free tier's limits stop it for a while when they're reached (it waits and retries). Times from either source can be off by a little; press `M` at the right moment to correct one.
- **with an end, for the reel:** the scene's ✎ takes an "ends at" time as well. Played by itself a scene runs on; the end is where it stops in a reel.
- **with the contact-sheet tool:** `python3 -m foyer_lib.scenefind sheet FILE START END STEP out.jpg` grabs frames across a time window into one labelled image, which makes a scene quick to place by eye.

### The reel

A reel is a set of scenes and demo clips that plays one after another, for showing the room off. Press **＋ Reel** on a scene card, or on a demo, movie-scene clip, music video, test clip or intro, and it joins the end of the reel; **Showcase › Your reel** shows them in order, moves them earlier or later, takes them out, and has **Play the reel**.

- Each scene plays from its start to its end, with the film's chosen audio track. A scene without an end plays for three minutes (`reel_scene` in `foyer.ini`, in seconds). A clip plays whole.
- It is one run of the player with every file in its playlist, so the player's own next and previous keys move through it.
- Playing the reel doesn't move your place in any film, however long a scene is.
- Scenes on 3D copies and discs are left out, and so is a file that can't be read just then (one the mount refuses plays over WebDAV when that is set). The card that follows the start says how many were left out.
- With a sound processor that picks its profile by format, as [linux-theater-dsp](https://github.com/praveenchandrahas/linux-theater-dsp) does, a reel that goes from a 5.1 scene to an Atmos one switches profiles on the way, with a short gap. Foyer says how many such changes a reel has when it starts; putting scenes of the same format next to each other avoids them.

### A programme for the evening

**Programme** on a film's page plays your reel, then the film from its start (after your intro, if one is set), as one run of the player.

- **The interval** falls in the film's longest quiet stretch near its middle (between 35 % and 65 % of the way through): seconds among the quietest tenth of the film and at least 10 dB under its median second, 8 s or longer. The player stops there on the picture, paused, says "Interval", and goes on when you press Space.
- It comes from the film's [score](#what-the-room-did-scores-and-receipts), so a film gets one from its second viewing on, once at least 80 % of its middle has been recorded. Until then the film plays straight through, and the card that follows the start says why.
- The film's own scenes are left out of the reel (they would give it away). The reel doesn't move your place in any film; the film itself counts as watching it.
- 3D copies play flat in a programme; a disc can't be in one.

### A guest tour

**Guest tour** (on the Ask and Showcase pages) plays about five minutes of what your library does best in this room, one film per stop, in one run of the player:

- **The stops** are Ask the library's top answers, one per question and never the same film twice: the most sound overhead, the biggest quiet-to-loud jump, the longest deep bass, then the most colourful and the brightest picture. Films come before the demo shelf, recorded showings before rendered sound.
- **Each stop is cut around its moment**: the ceiling's loudest second, the second the jump rises, where the deep bass starts, the middle of a picture stretch. That second comes from the same levels the film page draws.
- **On screen**, each stop opens with a card (its number, the film, the question), and a caption comes up a moment before what it's there for: "Listen above you", "Wait for it…", "Feel the sub". Foyer shows the captions from its watch on the player, which reads the position about once a second, so they can be up to a second late.
- The tour doesn't move your place in any film. `tour_s` in `foyer.ini` sets its length (300 s); a stop that would run past it is left out.

## The theatre's sound

The **Sound** page shows what the rig is doing with what is playing, and has its switches. It talks to `theater-ctld`, the status and control daemon from [Roomtone](https://github.com/praveenchandrahas/Roomtone) (`gui/install-ctld.sh`), at `rig_url` in `foyer.ini` (http://127.0.0.1:8765 by default; empty turns the page off). Without that daemon the page says how to get it.

- **The room:** each speaker on the plan with its level, 20 times a second, after the correction.
- **What is playing:** the source as the router sees it and what it makes of it ("5.1 track: bed upmix"), the profile, whether the sound goes through the room correction, CamillaDSP's load, buffer and clipped samples.
- **Warnings**, when there is something to say: the USB interface is missing, the film is going past the correction, the mode is pinned, samples clipped, gaps in the last minute.
- **Switches:** room correction on and off, the mode (Auto, As mixed, 5.1 upmix, Stereo upmix), the two upmix flavours, the adaptive engine.

Foyer changes nothing about the sound itself. Each switch is one of theater-ctld's own actions, so its rules hold here too: it runs `eq`, the router stays the only thing that changes the audio path, and before anything that brings about a second of silence or makes the sound louder while a film is on, it asks, and Foyer shows the question and does nothing until you answer. Measuring and correcting the room (autocal) and the speaker layout stay on theater-ctld's own pages; Sound links to them.

The daemon's write token is read from its own file (`rig_token_from`, by default `~/.local/state/theater/ctl-token`) by Foyer's server for each action, and never reaches the page. The Sound page and blind tests answer this computer only, whatever `bind` is (see [Security](#security)), and Foyer only ever asks a daemon at 127.0.0.1.

### Booth mode

**Booth** (in the now-playing bar, and on the Sound page) turns the laptop into a projection booth while a film plays: dim and amber, the top bar and the player bar out of the way.

- **The room** drawn in 3D, each speaker lit with what theater-ctld sees CamillaDSP send it, live, and the screen lit with the film's colour at that moment (from its picture lane). Drag to turn it.
- **The Score** of the film across its running time (picture, ceiling, screen, surrounds, sub) with a playhead, and its moments marked under it.
- **Coming up:** the next moments with a countdown. A moment is a stretch that stands out against the rest of the same film: the ceiling or the sub in its loudest 5 % for at least 3 s (and loud enough to matter), a rise of 18 dB or more after 10 s of quiet, or a minute or more near black (the projector's weak spot; the end credits aren't one). They come from the film's recorded score, else its rendered sound, and its picture lane; a film with none of these has no moments, and the booth says so.
- **Since the booth opened:** the highest peak sent to each group of speakers, after EQ and volume.
- Pause and ±10/30 s are at the top; the screen is asked to stay awake while the booth is open (if the browser allows it). The live levels, like the Sound page, are for the computer the rig is on.

### Blind tests

**Sound › Blind test** plays one of your scenes under two settings of the rig, in an order only Foyer knows, and you say which you preferred. It compares room correction on and off, or two flavours of the bed or the stereo upmix.

- **A round** plays the scene twice, once under each setting, in a random order. Then you pick 1, 2 or "can't tell", and can hear either again first. The order stays in Foyer's server until the test is over (or stopped), and only then does the page show it.
- **Switching:** each switch is one of theater-ctld's own actions, made while the player is closed. Then nothing is playing, so the daemon has nothing to ask. Foyer never answers its confirm question; if it asks anyway (another app is playing through the rig), the test stops. Every playing starts the player afresh after the same 4-second gap, switch or not, so a profile change's second of silence gives nothing away.
- **Levels:** EQ off is louder than EQ on. With **Match levels**, Foyer reads theater-ctld's levels during each playing and, from the second round on, plays the louder setting that many dB quieter through mpv's volume (the other at the volume the first playing had). The first round can't be matched, and the result says which rounds were. The levels are what was sent to the speakers, not what reached the seat.
- **Afterwards** the setting you had is put back. The result (date, film, scene, both settings, each round's order and pick, the tally, the chance of so uneven a split from coin flips, the level difference) goes into `blind.jsonl` in the data folder, with a row for the SDHT status page (Claim | Evidence | Level) that the page can copy.
- While a test runs, nothing is written into the film's score: its playings are under settings the score doesn't keep.

## Films and series you don't have

Optional, off until you set `sources` or `sources_from` in `foyer.ini`. Search then also lists films from TMDB that aren't in your library, and series. Pick a film or an episode, and Foyer asks your Stremio addons which copies they know. **Play** starts one straight from the addon's link; **Add** only asks for it. With an addon set up for a debrid account either one puts the file on the account, and it joins the library, with your position, once the mount shows it.

- **Foyer comes with no addons and recommends none.** Use ones you're allowed to use where you live, for things you're allowed to watch.
- `sources_from` reads the addons installed in Stremio's web app from its Chrome profile, each time you search. Nothing in the profile is changed.
- Addon addresses and links can hold account keys. They are never sent to the page or the player, which gets an address on Foyer itself. Links of what you played are kept in `streams.json` in the cache folder, readable only by you, so a film goes on after Foyer restarts.
- **Misspelled titles** are found too: besides TMDB, Foyer asks Cinemeta, the catalogue Stremio itself searches.
- **What is sent:** your search words to TMDB and Cinemeta, and the IMDb id (with season and episode) to your addons.
- Only answers with a link are used, not bare torrents.

## What the room did: scores and receipts

While a title from the library plays, Foyer writes down what the room was sent. It reads theater-ctld's level stream (the same one the Sound page shows) and folds it into one row per second of the film: each speaker's highest peak and mean level, with mpv's volume and mute beside them, because the meters come after the volume control. Paused and buffering time is skipped, and the seconds follow the film's own clock, so a jump or a pause doesn't smear them. This record is the film's **score**.

- **One score per film,** filed under its TMDB id, so it follows the film to a better copy as the watch history does. A later showing fills only the seconds the earlier ones missed; a second already written down is kept.
- **What it is and isn't:** the level each channel left for the amplifier, after EQ and bass management. It is not what reached the seat, and nothing here is in the audio path.
- **It never stops a film.** theater-ctld serves four level streams at once; with the Sound page open in several tabs it can refuse the recorder, which then tries again every few seconds and says so on the receipt.
- `scores = no` in `foyer.ini` turns it off. It also needs `rig_url`.

Each showing also gets a **receipt** in the play log, shown as **Last showing** on the film's page: when and how much was watched, how the file reached the player (the library folder, Foyer's relay for WebDAV or an addon's link, or a disc), the rig's profile, mode and room-correction switch at the start, the loudest peak sent to each speaker, CamillaDSP's clipped samples during the showing, mpv's dropped frames, and the stalls (the picture waiting 2 s or more for the file, other than just after a jump). Anything that wasn't read is shown as "not measured", with the reason, never as a zero. When a showing recorded nothing, the receipt says why: for example, the Sound page is off, theater-ctld refused another level stream, or CamillaDSP gave no levels because it wasn't processing sound. In that last case no clipped-sample count is given, since a count from a DSP that wasn't running isn't a measured zero. The showing also keeps how many level frames were not taken, and why, to find out what went wrong.

### The ticket wall and the room's records

**Tickets** in the top bar is a wall of ticket stubs, one per showing: a film, a concert or an episode played for at least ten minutes (scenes and reels are samples, not showings). Each stub carries what was written down at the time: when it started, how long played and from where to where, the receipt's loudest peak on the sub and the ceiling, and whether it stalled. Its barcode is the film's picture lane over the stretch you watched, a stripe per few minutes. Newest first, by month.

Above the wall are the **room records**: longest sitting, hardest sub hit, loudest ceiling, busiest ceiling (the share of the watched seconds in which the ceiling carried sound, from the film's score), most showings in one evening, latest start, and the longest showing with no stalls and no dropped frames. They are worked out in the order the showings happened, so each ticket shows the records it broke at the time, and a film's **Last showing** says so too. A record's first holder broke nothing: there was nothing to beat. Levels are what was sent to the speakers, after EQ and mpv's volume, as each receipt read them; a showing without a receipt's levels takes no part in those records. Hours before 5 am count as the evening before.

## The score on a film's page

A film's page has a **Score**: where the sound sat across the film, and what the picture did.

- **Where the sound sat:** three bands, screen at the bottom, then surrounds, then ceiling. Each stretch of the film (about 240 across it, at least 10 s each) shows how the power sent to those three groups of speakers was split between them, so a stretch where the mix moves overhead or around you stands out, however loud it is. The groups come from the speaker layout: the front speakers, the side and rear ones, and the heights. The levels come from the film's [score](#what-the-room-did-scores-and-receipts) as sent to the amplifiers, after EQ and after mpv's volume, or from its [rendered](#rendered-sound-lanes) levels. Pointing at a stretch gives the split, the sub's level and the whole mix's level (and mpv's volume when it wasn't 100 %; whether theater-ctld's meters follow it hasn't been checked). A stretch no showing reached stays empty rather than showing silence.
- **Sub:** under the bands, brighter where the sub works harder, measured against its own quietest and loudest stretches in this film.
- **Picture:** under the sound, the same stretches from the preview thumbnails (usually one every 20 s, letterbox bars left out). From the bottom in navy, how much of the picture is near black: the stretches a projector shows worst. Above it, the rest, in the stretch's own colour. The line is how bright the picture is, and the row below it how colourful, each against the rest of this film. These are the thumbnails' coded values, so they are relative, not light measured on the screen. A background job reads them once per film, with one ffmpeg per film, and again when the film's best copy or its thumbnails change; Settings shows how far it has got. The same readings answer Ask's picture questions.
- **Use it:** click anywhere to play from there (like a scene, it doesn't move your place in the film), or focus it and use the arrow keys (Shift for a minute) and Enter. Your marked scenes show as small markers along the top.

### Rendered sound lanes

A film doesn't have to be watched to fill its sound lanes. When its own mix is an object mix (Atmos in TrueHD or DD+, or DTS:X), Foyer can hand the track to **orender**, Omniphony's own renderer, the one the player uses, and have it worked out for the speakers in Omniphony's measured layout, without playing anything:

1. ffmpeg copies the track out of the file as it is. When there's a WebDAV side it reads through Foyer's own relay, so the link with your login never appears on a command line.
2. orender renders it to one channel per speaker of the layout. It writes to a pipe, never to PipeWire, and it is given a temporary copy of `config.yaml`, never the file itself.
3. A second ffmpeg measures each channel's peak and RMS level, once a second.

When its own mix is a channel mix (5.1, 7.1, stereo), there is nothing to render: ffmpeg decodes it, folds it onto the layout's bed speakers by name (a 7.1 track's back pair goes into the side surrounds at -3 dB each, as ffmpeg folds it), and measures them the same way. orender isn't needed for these.

The result is kept per film, shaped like a score, and the film's page, [Ask](#ask-the-library-and-the-room) and the room use it until a recorded showing covers at least half the film. Each says which kind it is showing. It isn't the same thing as a recording:

- **Before the room:** the levels are Omniphony's output before CamillaDSP, so there's no room EQ and no bass management (the Sub lane is the LFE channel alone), and mpv's volume plays no part. They read louder than a showing, and a peak can go over 0 dBFS, because the output is floating point.
- **No ceiling for a 5.1 or 7.1 mix:** the mix has none, so its Ceiling lane stays empty. In the theatre the router's bed upmix adds some, which this doesn't model. The page says so.
- **The film's own mix, of the whole film:** only the track the [ranking](#which-version-plays) counts as the original is rendered, from whichever copy carries it, even one that plays something else. An Atmos track that a hybrid or fan release added to a film mixed in 5.1 is a remix, not the film's sound: such a film is rendered from its 5.1. On the rig, Interstellar had been rendered from such a track before this rule. A copy shorter than 80% of the film's longest copy is taken as one part of a film split across files (DISC1, CD1) and isn't used.
- **Lossless first:** when any copy has the original as TrueHD, DTS-HD MA, PCM or FLAC, that is the one rendered, never a DD+ or other lossy copy of it, which squeezes the dynamic range and the LFE. Then an object mix before a channel one, then the smallest file.
- **The next copy when one can't be read:** when the WebDAV side answers 503 for the chosen copy, or its file can't be read, the next best copy is tried, and so on. Only reading counts: a copy that reads but won't render isn't a reason to try another. A render from a copy of the same grade as the best (lossless or not, objects or not) isn't redone each round. The film's page names the first error and how many other copies were tried.
- **Breaks in a stream (whole-file renders):** at some breaks in a track, such as an interval, the format bridge stops giving sound and orender only swallows the rest of the file. When nothing has come out for 30 s while the file is still being read, Foyer ends that piece and starts another just past where it stopped: 3 s on, then 30 s and 120 s if it stops again at once. It seeks there without reading the file again, and drops the packets before that point, since copying from a seek would otherwise start at the keyframe before. The few seconds skipped at each break stay empty in the lanes. A render that still ends short of the film is refused, not kept as the whole film.
- **Sampled, not the whole file:** the track is spread through the whole file, so reading it all takes as long as reading the film (RRR's 19 GB took 13 minutes). By default Foyer takes a 4-second stretch every 20 s (`render_every`) and keeps its last 3 seconds, since the renderer needs the first to settle on the objects. It reads only the parts of the file that hold those stretches. It reads the film's header and its index (the Matroska Cues: where each keyframe's cluster starts) once, then fetches each stretch's clusters in one ranged read, 8 at a time (`render_fetches`). Each request waits about 1.6 s before data flows, so one read at a time would leave the line mostly idle. Each stretch is rendered on its own, so a break in the stream costs only that stretch. The lanes, Ask and the room hold each measured second until the next one and say the levels were sampled. Ask's quiet-to-loud jump isn't looked for in a sampled film, since its jumps would only be where one sample meets the next. A file that isn't Matroska with an index is read whole, and so is any film whose page asks with **Render it all (reads the whole file)**. `render_every = 0` reads every film whole.
- **Only while nothing plays:** when a film starts, the render is stopped at once and done again later, from the start.

To set it up, run `bash tools/render/install.sh` and restart Foyer. The installer takes the engine version your player already uses (from `~/.local/opt/mpv-object-audio/VERSIONS`), downloads that release from [mgth/Omniphony](https://github.com/mgth/Omniphony), checks it against the SHA-256 digest GitHub keeps for it, and copies out only `orender` and its engine, into `~/.local/share/foyer/orender`. The release's own installer is never run, and the player is left as it is. Omniphony is GPL-3.0; Foyer only runs the program.

The format bridges (harletty-bridge) are the player's, from `~/.local/opt/mpv-object-audio/lib` (`render_bridges`). A background job renders the top `render_top` films (10 by default: in progress, My List, then the most voted), skipping any that a showing has already recorded almost all of. Any other film has a **Render the sound lanes** button on its Score. Settings shows how far the job has got; `render = no` turns the background job off.

## Ask the library, and the room

**Ask** puts a few fixed questions to the library and answers each with the films' best stretches, from what Foyer has measured and nothing else:

| Question | From | How |
|---|---|---|
| Most sound overhead | scores | the loudest 60 s of the ceiling speakers; a film whose ceiling stays silent (a 5.1 or 7.1 mix rendered from the file) isn't listed |
| Biggest quiet-to-loud jump | scores | the loudest 3 s against the 10 s before it, all speakers together |
| Longest deep bass | scores | the longest run of the sub at −35 dBFS RMS or more |
| Brightest stretch | picture lanes | the brightest 2 minutes of the previews |
| Most colourful stretch | picture lanes | the most colourful 2 minutes |
| Longest near-black stretch | picture lanes | the longest run of previews at least half near black: what a projector shows worst |

- A film is answered once per question, at its best stretch; the top eight are listed. A film with no picture lane or no score is left out, and the page says how many films each kind of question could look at. The sound questions stay empty until films are recorded or rendered.
- A film whose sound is [rendered](#rendered-sound-lanes) rather than recorded is listed apart, under **Rendered from the file, not recorded**. Its levels come before EQ, bass management and volume, so they can't be ranked against recorded ones. For deep bass, a rendered film's sub is the LFE channel alone.
- The picture questions leave out the end credits: near-black previews that run to the end of the film (gaps up to 90 s allowed), when they start in its last quarter. Picture lanes are relative (the previews' coded values, not light on the screen), and their times come from the copy that has previews, which can be a different cut from the one that plays. Sound is as recorded: after EQ and after mpv's volume.
- Films and concerts are answered apart from the demo shelf (demos, clips, test signals), which is listed under them when it has recorded scores, so a demo built to show off the ceiling doesn't crowd out the films.
- Each answer plays from its start, opens its film, or replays in the room. **Make these a reel** adds the answers to [your reel](#the-reel), five minutes of each at most. They go in as stretches, not as saved scenes, so **Your scenes** stays yours.

**The room** draws the theatre in 3D (drag to turn it): the screen, the seat, and each speaker. Where the speakers are comes from Omniphony's measured layout (`render.current_layout.speakers` in `~/.config/omniphony/config.yaml`, set by `room_layout`): each speaker's direction from the seat is Omniphony's, and it's drawn where that direction meets a wall or the ceiling. Foyer only reads that file. The room's size and the seat's place in it are settings (`room_ft`, `seat_from_back_ft`, `ear_ft`); until they are set the page says they aren't measured. The sub isn't spatialised and has no direction, so it's drawn on the floor by the screen.

- Opened from an answer or from a film's Score (**See it in the room**), it replays a stretch: each speaker glows with what it was sent in a recorded showing, and the screen takes the colour of the preview at that moment. It is a replay of the score, not the live sound; a stretch no showing reached stays dark, and the page says how much of it was recorded. Where no showing reached but the film has been [rendered](#rendered-sound-lanes), the rendered levels are replayed, and the page says so.
- The live sound field is the player's own: Omniphony's overlay draws it over the film (the `o` key, where your player's `input.conf` binds it). Foyer has no live view and sends Omniphony nothing.
- **Spatial-Lab**, at the foot of the page, is the [3D test bench](https://github.com/praveenchandrahas/Spatial-Lab) that moves a test sound around the real speakers. Foyer starts it (`spatial-lab serve`, or what `lab_cmd` says), shows how it is (running, route, muted, its level ceiling, its own warnings), links to its page, and stops it. It stays its own program: what it plays is driven from its own page, which holds its mute, its panic button and its watchdog, and its level ceiling is in its own config, which Foyer never touches. Foyer doesn't start it while the player is open, since both play through the same speakers, and it stops only a Spatial-Lab it started; one started in a terminal is shown and left alone. Foyer doesn't stop it when a film starts: it is muted once its page is closed, and **Stop it** ends it. Leave `lab_url` empty to take it off the page.

### Where was that?

**Where was that?** (from the room page's Spatial-Lab section) is a listening game: Spatial-Lab plays a short burst of pink noise from somewhere around you, you click on a dome where you heard it, and Foyer shows where it was, on the dome and in the 3D room, and how far off you were. 8, 12 or 16 sounds a game, each can be played twice more. Over many games it becomes **your map**: by where the sound was (eight directions, low and high), how far off the answers were on average, so you can see where this room places sounds well and where it doesn't (both ceiling speakers are ahead of the seat, so a sound behind and up is made from the ceiling pair and the surrounds). A miss that mirrors front and back is counted as a front-back mix-up.

Foyer drives Spatial-Lab's engine over the same socket its own page uses, and adds its own safeguards to the lab's:

- **The level is Spatial-Lab's own**: its master level, capped by the ceiling in its own config. Foyer never sends either.
- Spatial-Lab unmutes only when a game starts, and fades in over its own time with every speaker still muted, so the first thing heard is the first burst. Between sounds every speaker is muted.
- Foyer keeps the lab's heartbeat going only while its page answers: if the page goes quiet for 4 s (a closed tab, a sleeping laptop), Foyer mutes the lab and ends the game; if Foyer stops, the socket closes and the lab's own watchdog mutes it.
- **Stop** or **Esc** mutes at once; so does leaving the page, the player opening, or the lab muting itself (its panic button).
- At the end, what Foyer changed in the lab (the mode, the source, the bursts, the speaker mutes, the position) is put back as it was.

The game needs Spatial-Lab running (start it on the room page) and the player closed; it is played on this computer only (`/api/where`). Each game is written, dated, to `where.jsonl` in the data folder.

### Find a scene

**Find a scene**, at the top of Ask, searches the films' pictures by description: *rocket launch at night*, *a car chase in the rain*, *two people talking in a kitchen*. Each answer is a moment, a film and a second, with its thumbnail: it plays from where its scene begins (see below), opens its film, goes into [your reel](#the-reel) as a stretch from there to 30 s after the moment, or replays in the room. **More like this** on an answer looks for moments in the library that look like it. Under the box, a row of ready-made searches (*a storm at sea*, *fireworks over a city*, *a room lit by candles*…) runs with a click.

- **How:** an image-and-text model turns each seekthumbs thumbnail into a vector, once per film, and turns a description into a vector in the same space; the nearest thumbnails are the answer. The model is [SigLIP 2 Base](https://huggingface.co/google/siglip2-base-patch16-224) (Apache-2.0) by default, or [CLIP ViT-B/32](https://huggingface.co/openai/clip-vit-base-patch32) (MIT, smaller, English only, weaker) with `scenesearch_model = clip`.
- **What it can find** is what seekthumbs has thumbnails for, so the films with a picture lane, and a moment is as precise as the step between thumbnails (20 s by default). The letterbox is cropped off before a thumbnail is looked at, and the end credits and the opening titles are left out of answers (see "Credits" below). Each film gives two answers at most, so one film full of rockets doesn't fill the page. When nothing matches well the page says so and shows the closest.
- **Themes:** a search that found something has two buttons. **＋ Make these a reel** puts its ten best moments at the end of [your reel](#the-reel). **Keep as a Showcase row** keeps the search itself: it becomes a row of twelve moments under Showcase › Themes, searched again whenever the vectors change, so it follows the library as films are added; each row can be made a reel or let go, and 24 can be kept.
- **Where a moment starts:** at the start of its scene, as far as the thumbnails can tell. Two neighbouring thumbnails count as one scene when their vectors are alike once the film's average look is taken off both, and a moment starts just before the first thumbnail of its scene, looking back 60 s at most; when the thumbnail before the answer is already something else, it starts 10 s before the answer (thumbnails 20 s apart). The threshold was set on 25 of the author's films: 39% of neighbouring thumbnails pass it, and 6% of thumbnails over ten minutes apart do. In 14 test searches on 34 films, 50 of 175 answers moved back to an earlier start. Films with thumbnails more than 60 s apart aren't looked back in.
- **Credits:** the model is asked of every thumbnail whether it shows credits (white text on a plain dark ground). The end credits are the run of such thumbnails that reaches the film's end, and the opening titles the run it starts with; both are left out of answers. Where the picture finds no end credits in the last 40% of the film, the picture lane's darkness rule decides as before. On the first 40 of the author's films the picture found the end credits in 38: within two thumbnails of the darkness rule in 25, and elsewhere in 13, of which nine were looked at and the picture was right in all nine. The darkness rule had put the credits 26 minutes early in Alien, 22 in Heat and 16 in Dune: Part Two (dark films), and had found none in The Return of the King (credits over drawings) and A Quiet Place. Ask's own picture questions still use the darkness rule.
- **When:** the vectors are made in the background, three minutes after Foyer starts and then every half hour, one film after another, and never while a film plays: the job stops when one starts. A film is looked at again only when its thumbnails change. No film is read, only the thumbnails already on the disk, and a search never touches the network.
- **Where:** `scenesearch/` in the data folder, one small file per film (half precision, about 1.5 KB a thumbnail), and a full-precision copy of each in `scenesearch/full/`.
- **Off this disk:** with `backup_to` set, the index and the full-precision vectors are copied to a `scenesearch` folder inside it (one file per film; nothing is deleted there) after each round, only while nothing plays and no film is being rendered, and rclone is stopped the moment a film starts. There is no bandwidth ceiling unless you set one (`scenesearch_bwlimit`, rclone's `--bwlimit`, such as `4M`). On Google Drive, the copy stops cleanly at the daily upload limit and goes on the next round. On a new disk, or after a reinstall, Foyer fetches them back before making any vectors, so the films are searchable again without being looked at.

**Install:** `bash tools/scenesearch/install.sh` (Python 3.10 or newer; PyTorch for the CPU, about 1 GB of packages and 1.4 GB for the model under `~/.local/share/foyer/scenesearch`; `bash tools/scenesearch/install.sh "" clip` for CLIP), then `foyer restart`. `foyer scenesearch bench` times the model on your own thumbnails (how many a second, how long a description takes, the memory it uses), `foyer scenesearch` says how many films can be searched and where the Drive copy stands, and `foyer scenesearch now` starts the background round without waiting for it. `scenesearch = no` in `foyer.ini` turns it off.

## Who's on screen (research only)

> **Research use only, not for production.** This feature uses [InsightFace](https://github.com/deepinsight/insightface)'s `buffalo_l` models, whose licence allows non-commercial research use only. They are not part of Foyer and are not covered by its Apache-2.0 licence: `tools/faces/install.sh` fetches them onto your computer. Leave the helper uninstalled and the feature isn't there.

The method has its own package, [CastSpot](https://github.com/praveenchandrahas/CastSpot) (Apache-2.0; the models keep their own licence), for use outside Foyer: from the command line, from Python, or as a JSON-lines service. Foyer still runs its own copy of it (`tools/faces/`).

Pause a film and Foyer names the cast members in the frame: in the player, on the picture for a few seconds, and on the page, in a panel above the now-playing bar with each actor's portrait, name and part (a card leads to the actor's page; the panel goes when the film goes on). **Who's on screen** in the bar asks at any moment, and so does a key in mpv: add `I script-message foyer-faces` to the player's `input.conf`.

It doesn't recognise people in general. The library says which film is on and TMDB says who is in it, so a face only has to be told apart from that film's billed cast, about fifteen people:

- **Once per film**, Foyer fetches the billed cast from TMDB, leaving out voice-only parts (they're never on screen), and up to eight TMDB portraits of each actor. The helper turns the face in each portrait into a vector, once per actor, however many films they're in.
- **On pause**, mpv saves the frame. The helper finds the faces in it and scores each against the cast, and a face that scores 0.35 or more is named. When two actors score within 0.05 of each other, both are given ("A or B"), which happens with twins.
- **In the background**, while nothing is playing, the casts of the top films are made ready: first what you're in the middle of, then My List, then the films most voted on TMDB (`faces_top`, 100 by default). Any other film can be made ready from its page with **✦ Build in-scene**, or by asking on pause; it takes about half a minute. Settings shows how far the background job has got.
- **Everything runs on this computer.** No frame leaves it; only the requests for the portraits go to TMDB. The helper uses about 675 MB with its models loaded. While a ready film plays it is kept loaded, so a pause is answered in about 0.17 s on the CPU rather than after the models load (about 3 s); it leaves five minutes after the film ends.

**Install:** `bash tools/faces/install.sh` (Python 3.10 or newer; about 1 GB of packages and 330 MB of models under `~/.local/share/foyer/faces`), then `foyer restart`. `faces = no` in `foyer.ini` turns it off, and `faces_on_pause = no` keeps it to when you ask.

**How well it works.** An experiment on three films from the author's library (2026-12-29). With each TMDB portrait left out in turn and named among its film's cast, Dune: Part Two scored 108 of 108, Guardians of the Galaxy 108 of 108 and Terminator 2 37 of 39; both misses were Linda Hamilton taken for her twin sister, who is also in Terminator 2's cast. Faces from 119 film frames were never given a name from another film's cast: the highest score against another film's cast was 0.24, under the 0.35 needed. The voice-only actors of Guardians were never named. Of the 126 faces found in those frames, 54 were named; most of the rest were small faces in the background. Whether those 54 names are right has not been checked. A frame takes about 0.17 s on the CPU, and the helper about 675 MB. On the rig, pauses in The Martian named Matt Damon, Chiwetel Ejiofor, Benedict Wong and Nick Mohammed, and the author reported that it works.

### Follow this actor (research only)

Each name in the **On screen** panel has **Follow ›**, and a person's page has **Follow on screen** when two or more of their films are in the library. Foyer finds that actor in the library's other films and makes a reel of the stretches they're in, with a card naming the film as each starts. It uses the same face helper and models as Who's on screen, so the same research-only licence applies.

- **Which films:** those whose TMDB cast lists the actor. The library's details are searched by name first, then TMDB's credits confirm it is the same person (by TMDB's id), so a namesake's films are left out.
- **How:** the film itself isn't read. The helper looks at each film's seekthumbs thumbnails (one every 20 s or so) and scores each face against that film's billed cast. A thumbnail counts when the face's best match is the actor at 0.40 or more, with no one else in the cast within 0.05. Thumbnails less than 45 s apart make one stretch, from 5 s before the first to one thumbnail after the last, 90 s at most. Each film's two strongest stretches can go into the reel, about 10 minutes in all.
- **What it misses:** the thumbnails are small, so faces under 24 pixels tall (most wide shots) are passed over. The reel is close-ups and medium shots, and a film can come back empty; the page names those films.
- It takes about a minute a film. It waits while a film is playing, can be stopped, and doesn't look at a film again unless its thumbnails have changed. **＋ Add to your reel** puts the stretches in your reel; the reel plays them like any other.
- Results are kept in `follow/` in the data folder, one file per actor.

## Your data

Foyer writes in two folders: the data folder, `~/.local/share/foyer/` (`data_dir` in `foyer.ini`), and the cache, `~/.cache/foyer/` (`cache_dir`). Set `backup_to` to an [rclone](https://rclone.org/) folder (such as `gdrive:Foyer backup`) and Foyer copies the files marked "off-disk" below there, soon after it starts and then every hour when something changed. `foyer.ini` and your scene book go along, so use a private folder if they hold keys. Nothing is ever deleted there. Everything else can be made again.

- **Settings:** `~/.config/foyer/foyer.ini`. Off-disk.
- **State:** `state.json` holds watch history (per file, and what was last seen of each film), My List, pins, match fixes, scenes (and which titles were already searched for them), your reel, and the settings made on the page. Off-disk.
- **Daily copies of the state:** `backups/`, one a day, the last 30. If `state.json` is ever damaged, Foyer sets it aside, goes back to the newest good copy and says so. Off-disk.
- **The play log:** `plays.jsonl` gets one line for each sitting with a film (what, when, how long, how far, and the showing's receipt; the file's name, not its path), from the moment you run a version that has it. Insights draws from it. Before it began, Foyer only kept where each film stood, so earlier days show as "watched, how long isn't known". A scene or a reel is logged as such and doesn't count as time watched. Off-disk.
- **Scores:** `scores/`, one compressed file per film (a two-hour film is a few hundred KB). Off-disk, since they can only be made again by watching.
- **Blind tests:** `blind.jsonl`, one line per test. Off-disk.
- **Listening games:** `where.jsonl`, one line per game of Where was that?. Off-disk.
- **Picture lanes:** `pictures/`, one small file per film, made again from the thumbnails when they change. Not copied.
- **Rendered sound:** `rendered/`, one compressed file per film, shaped like a score. Not copied; it can be rendered again. orender itself, if installed, is in `orender/`.
- **Following an actor:** `follow/`, one file per actor (the thumbnails where they were found). Not copied; it can be found again.
- **Scene search (if installed):** `scenesearch/`: the helper and its model, one vector file per film, and a full-precision copy of each in `full/`. The index and the full-precision copies are off-disk, in their own folder, `scenesearch` (see [Find a scene](#find-a-scene)); the rest is made again from them.
- **Faces (if installed):** `faces/`: the helper, its models, the cast portraits and their vectors, and which films are ready. Not copied; it can all be made again.
- **Caches:** `meta.json` (TMDB details) and `probes.json` (the tracks read from each file). Not copied; they are fetched and read again.
- **Images:** `~/.cache/foyer/` holds posters, backdrops and frame grabs, 2 GB of them at most (`cache_mb` in `foyer.ini`; 0 for no limit). Past that, the ones shown longest ago are removed, and fetched or grabbed again when a page asks for them. Settings shows how much is kept. The cache also holds the last scan, the player's log, and `streams.json` (see [above](#films-and-series-you-dont-have)).

Watch history is shared with [mpv-shelf](https://github.com/praveenchandrahas/mpv-shelf) when it's installed: the newest position wins, so Continue Watching agrees with the player's own shelf.

## Security

By default the server listens on 127.0.0.1 only. It refuses requests whose Host header isn't a local address on its port, which stops DNS-rebinding pages from reaching it. Every request that changes something needs an `X-Foyer: 1` header, which a cross-site form can't send. No other site can show Foyer inside a frame (so a click can't be tricked onto a hidden Play or Delete), and the page runs no script but its own files: it is served with `X-Frame-Options: DENY` and a Content-Security-Policy. Images are served only from Foyer's own cache, under fixed names. The Gemini key is sent only to Google's API, in a header, and is blanked out of any error message Foyer shows.

If you set `bind` to a network address, anyone on that network can browse, edit your lists and start playback, and nothing asks for a password. Some things stay with this computer even then, and answer a request from anywhere else with a refusal:

- the bytes of a film relayed for the player (over WebDAV or from an addon's link, which come through your logins);
- the theatre's sound: the Sound page's status, levels and switches (`/api/rig`, `/api/rig/levels`, `/api/rig/action`);
- blind tests (`/api/blind`), which switch the rig and keep the order of a test hidden until it is over;
- Spatial-Lab's status, start and stop (`/api/lab`), and the listening game (`/api/where`).

theater-ctld's write token is read by Foyer's server and never reaches the page, on this computer or any other. Foyer's own address for the player and the `foyer` commands is always 127.0.0.1 (with `bind` set to one network address, Foyer listens there and on 127.0.0.1).

## Status

Written with an AI assistant (Claude, Anthropic) and used by the author on one machine (Ubuntu 24.04, Chrome, a library of a few thousand files on a debrid mount). The parts that decide what a file is, which track plays and how scenes are matched and placed have unit tests, and so does each part listed below (`bash tests/run.sh`; 378 tests, all passing on 2026-12-30; the Gemini calls, theater-ctld, the player and the face and scene search helpers are faked). `tests/smoke.sh` runs the whole catalogue on a made-up library, as CI does on every push. The rest was checked by hand in the browser. Automatic scenes ran on the author's library with Gemini's free tier; how often its placements are right hasn't been measured yet (the measuring tool exists). Fingerprint placement was checked on the author's library. In the version a scene was placed on, it found 743 of 782 scenes on exactly the right thumbnail (the other 39 had too few distinctive pictures nearby). In another copy of the same cut it placed 34 of 50 scenes, all correctly; most of the rest were copies whose thumbnails fall about 10 s out of step with the reference's, often on different shots. In copies with 7 minutes spliced in and 2 cut, every scene it placed was right (96 of 117), where stretching the timeline was off by 74–82 s typically and up to 5 minutes. It placed none of 1,440 scenes in an unrelated film. Its precision is the thumbnail spacing, usually 20 s, so a scene can start up to about 10 s early or late; thumbnails 90 s apart are too coarse for it. Nobody else has run it yet, and it hasn't been tried on Windows or macOS.

What was added on 2026-12-29, and where it has run. "Tested" means with stand-ins; "on the rig" means the author's real theatre.

- **Scores and receipts:** tested with a stand-in theater-ctld and a stand-in player. On the rig, the recorder read the real daemon's level stream with nothing playing (it parsed the layout and reported "CamillaDSP gave no levels"), and followed a real showing of The Martian (2026-12-29) from start to stop. Its receipt said, correctly, that CamillaDSP gave no levels: the USB audio interface was disconnected. So no film has yet been recorded with the sound going through the room correction, and whether theater-ctld's meters follow mpv's volume hasn't been checked.
- **Who's on screen (research only):** an experiment on Dune: Part Two, Guardians of the Galaxy and Terminator 2 (see [How well it works](#whos-on-screen-research-only)). On the rig, pauses in The Martian named Matt Damon, Chiwetel Ejiofor, Benedict Wong and Nick Mohammed, and the author reported that it works. It stays research only because of InsightFace's model licence.
- **The picture lane:** on the rig, the background job finished all 102 films that have seekthumbs thumbnails within three minutes of a restart.
- **Ask the library:** tested with made-up lanes and scores. On the rig, the picture questions ran over those 102 films, and that is where the end-credits rule came from: before it, 61 of the 102 films' longest near-black stretches ended within 10 minutes of the film's end, mostly in the credits. The sound questions have only seen made-up scores, since no film has been recorded yet.
- **The room:** tested with made-up layouts and scores. It reads Omniphony's measured layout; the author decided on 2026-12-29 that this layout is right and theater-ctld's is wrong (theater-ctld puts the ceiling pair behind the seat, at ±135°). The room's size is the author's rough figure, not measured. The replay has only seen made-up scores.
- **Spatial-Lab from the room page:** tested with a stand-in Spatial-Lab, and run against the real program (0.1.1) on a machine with no audio: with its silent backend Foyer started it, showed its state, found it again after a restart of Foyer and stopped it, and with its PipeWire output it passed on the program's own reason for giving up. Not run on the rig, so starting it with real sound, and the installed `spatial-lab` command, are unchecked.
- **The ticket wall and the room's records:** tested with made-up play logs (records in order, the first holder, evenings across midnight, the clean-showing rule, the barcode); drawn in headless Chrome from the demo's made-up showings. Not looked at on the rig's real play log.
- **The guest tour:** tested with made-up answers and levels (the choice of stops, the cuts, the captions' times, the player's command line and its captions shown once); built and started on the demo library, where the player can't open the made-up files. Not played on the rig, so the cards and captions haven't been seen on the screen.
- **Booth mode:** tested with made-up scores and picture lanes (what counts as a moment, missing seconds, sampled levels, the end credits); drawn in headless Chrome on the demo library with a stand-in mpv socket and a stand-in theater-ctld level stream. Not run on the rig, so the live meters against real CamillaDSP levels haven't been seen.
- **Where was that?:** tested with a stand-in Spatial-Lab socket (every message Foyer sends, in order: muted speakers before the unmute, the level never sent, settings put back; the page going quiet, the player opening, the lab muting itself or going away). Run against the real Spatial-Lab 0.1.1 with its silent backend: the fade ran with every speaker muted, each sound opened the speakers only while it played, and the lab ended muted with its settings back. Played from the page in headless Chrome. Not played on the rig, so nobody has heard it.
- **Follow this actor:** tested with the stand-in face helper and made-up thumbnail packs (a namesake left out, each film's own cast asked for, the near-tie rule, nothing scanned twice, waiting for a film, stopping); the page drawn in headless Chrome from made-up results. Not run with the real face models, so how often a thumbnail-sized face is found is unknown.
- **Find a scene:** tested with a stand-in helper (which films are looked at, the letterbox and the credits, the moments' times, stopping when a film plays, More like this), with a stand-in rclone (what is copied, nothing while a film plays or renders, rclone stopped when a film starts, the vectors fetched back onto an empty disk), and with the real helper code running a stand-in model on made-up thumbnail packs; the page drawn in headless Chrome. **On the laptop, 30 Dec 2026** (8 threads, no GPU), with the real models: `foyer scenesearch bench` on 200 thumbnails gave SigLIP 2 Base 4.4 thumbnails a second (a description in 105 ms, loading 6.5 s, 1,526 MB) and CLIP ViT-B/32 29.0 a second (42 ms, 5.3 s, 1,027 MB); the helper needed no change for the real weights. SigLIP 2 was kept: slower, but once per film, and its scores are easier to read. The background round made the vectors for 101 films (40 to 90 seconds each, while a render also ran); the 102nd film with thumbnails is only in a demo folder, which the round leaves out. Searches, judged by eye on the top five thumbnails of each: of the 14 suggested ones, 13 had the scene described in the top five (54 of the 70 thumbnails were right; "a crowd at a concert" found crowds but no concert, there being none in the library, and was replaced by "a crowd in a stadium"); of 16 descriptions of scenes from particular films (the house and its balloons, the spinning top, the T. rex in the rain), the film meant came first in 13 and was in the top five in all 16. The "no scene matched well" line (`WEAK`) was set from these to 0.01: a made-up word and a wedding cake scored 0.002 to 0.004 at best, the weakest right answer (fireworks) 0.022. It catches plain misses only: "a kitchen sink full of bananas" scored 0.19 on a sink, and "a giraffe riding a bicycle" found a giraffe and a bicycle apart. End credits drawn as pictures (an illustrated title sequence) are not seen as credits and can be found. The copy went to the real Google Drive after the round (the index and 101 files, 116 MiB), and was fetched back into an empty folder by the same code in 52 seconds, giving files identical to the originals, byte for byte. Seen in Chrome on 31 Dec 2026: a search kept from Ask ("a snowy forest") became a row of 12 moments under Showcase › Themes, and Let go took it away again. The helper now loads the model kept on the disk without asking the Hub first: on the slow line of 31 Dec 2026 that check took over two minutes each time the helper started (so the first search after it had left, or a background round), and loading went from 138 s to 5.4 s. Not seen yet: the copy stopping when a film starts on the real rig.
- **The average film (Insights):** tested on made-up lanes (the arcs stop at the credits, are kept and remade when the thumbnails change, the average and its spread, the picture's word on the credits taken only when it looked at the same thumbnails); seen in Chrome on 31 Dec 2026: it draws, and a line from fewer than 30 films (loudness, from 13) is drawn smoothed, since a handful of films' own jumps hid its shape; the table's numbers aren't smoothed. On the real library, 30 Dec 2026, as the running Foyer draws it: 101 films (the 102nd picture lane is Terminator 2's, which the library has as a 3D demo and leaves out, as scene search does), each against its own average (in its own standard deviations), credits from the picture for 95 of them: brightness by quarter is +0.07, −0.03, −0.10, +0.06; the middle half sits at −0.07 and the last quarter at +0.06. So brightness does dip through the middle and rise at the end, as Cutting found, but weakly: 56 of the 101 films are darker through the middle half than in their first quarter and 59 brighter in the last quarter than in the middle half, little more than half. Colourfulness does the same (+0.06, 0.00, −0.09, +0.04). Loudness, from the 12 films with a rendered sound lane (too few to say much): −0.18, −0.17, +0.12, +0.23, louder as the film goes on.
- **A mood for tonight:** tested with the real helper's code and its stand-in model (a film with half of it matching above one with a single matching scene, a film with too few thumbnails left out, the three thumbnails a few minutes apart), the ranking on made-up films (the likeness first, a word about the picture one place's worth, a film without a picture lane neither for nor against), the words read for the clock ("under 2 hours", "over 2 and a half hours", "short"), and the stand-in helper on Foyer's side (watched films and films outside the time left out and counted, the flat answer said). On the real library's vectors (101 films, 31 Dec 2026), the scoring gave, first: for "epic battles" 300, Bāhubali, The Hobbit: The Battle of the Five Armies, Gladiator, Troy; "a space adventure" Apollo 11, The Martian, Interstellar, Project Hail Mary, Apollo 13; "dark and gritty crime" John Wick, The Batman, Heat, Tenet, The Bourne Ultimatum; "a fun family adventure" Up, Toy Story, Jurassic World; "big, loud and colourful" the two Spider-Verse films, Up, Pacific Rim, Toy Story. Moods the picture can't see are weak: "quiet and sad" put Dune and The Bourne Ultimatum first, "a romantic evening" A Quiet Place, "a feel-good comedy" Spider-Man 2 and Warrior; for those the best film is barely above the middle one (0.10 against 0.09, where "epic battles" has 0.11 against 0.07), which is what the "weak answer" line is set from (`FLAT`, 0.02).
- **Shelves by place:** tested with the real helper's code and its stand-in model (a film on a shelf only with enough thumbnails of it, its titles left out, a thumbnail's best over a place's descriptions) and with the stand-in helper on Foyer's side (made once in the round, again when a film or the places change, not while a film plays, your own places after the given sixteen and gone when taken away, a place with one film not a shelf), the tour with a stand-in player (a card for each film, in the player's own picture). The cut-off was set on the real library on 31 Dec 2026, from SigLIP 2's scores of all 101 films' thumbnails against the places: 99% of thumbnails score under 0.005 for a place and 99.9% under 0.09; 0.05 with three thumbnails gave shelves that read right. Bare words found nothing for some places ("mountains", "a courtroom", "outer space") where a fuller description did, so a place can have several and a thumbnail takes its best. On those films: 13 shelves (rain 24 films, inside a spaceship 24, a battlefield 12, space 10, a big city at night 10, jungle 9, desert 8, the open sea 8, a moving train 7, a courtroom 5, forest 4, a palace or a castle 4, underwater 3) and three places with one film each, so no shelf (snow and ice and mountains, both Planet Earth II; a small town, Toy Story). Searching every place across the library took 2 s once the model was loaded. Of eight doubtful-looking entries checked by eye, six were right or near (Atlantis's halls in Aquaman under spaceships, a cargo plane's hold in Fallout) and two wrong, both on the courtroom shelf (Apollo 13 and The Bourne Supremacy), which is the weakest. The tour hasn't been played on the rig. Seen in Chrome after it was merged (31 Dec): Showcase › Places with the 13 shelves, and two of them on Home (Forest and A big city at night that day). A film's best moment there isn't always the place itself: Nope's is a room with a bright window, John Wick 3's a bridge.
- **Shapes:** tested with a stand-in model (a "happy" picture is a red one) and made-up lanes: the feeling and pace of each thumbnail, the arcs made once per film in the background round, each of the six shapes named through noise, a curve between two shapes left unnamed, tension with and without a sound lane, the library grouped, the nearest films. Both pages were seen in Chrome on the real library on 31 Dec 2026: the six groups and No clear shape, each film's small arc, and a film's Shape section with its three lines (a link from the Shapes page didn't land on that section until this was fixed). On the real library, 30 Dec 2026, with the real SigLIP 2 vectors of 101 films: 75 got a shape and 26 none; riches to rags 20, Cinderella 18, Oedipus 15, man in a hole 13, Icarus 9, rags to riches 0 (no film's pictures grow steadily happier). The Feeling arc is partly the brightness arc again: their correlation within a film has a median of 0.49 (quartiles 0.36 and 0.59), and 0.39 with colourfulness. Nobody has judged whether the names fit the films: Toy Story comes out as a man in a hole and Up as Cinderella, which read plausibly, but that is two films and one reader. The story as told in the dialogue isn't in any of this yet.
- **Subtitles for the story:** tested with a stand-in ffmpeg and a stand-in OpenSubtitles (which file is chosen, the hours, a track with a handful of lines refused, the copy stopped within seconds when a film starts, the login token and the server it names, no more asking once no downloads are left, the key never in what Foyer shows). Not yet run on the real library: the text tracks will be copied out at night (58 films have one; each copy reads the whole file, tens of gigabytes, so a night does perhaps eight to ten), OpenSubtitles' requests were written from a published client's source (its documentation pages couldn't be read here), then checked once against the real service on 30 Dec 2026 with the author's free account: a search by TMDB id found 30 English files for Aquaman, Foyer's choice was an SDH one, the login and the download worked (1,476 lines; 19 downloads left that day).
- **Sound cues in the subtitles:** the parser (`foyer_lib/cues.py`) is tested on made-up SubRip and ASS files. On the 20 films' files kept by 31 Dec 2026 (all from OpenSubtitles; 19 are SDH, one has dialogue only): 32,980 subtitles, 9,491 cues recognised (6,072 sounds, 2,772 speaker labels, 412 music, 234 manner) and 1 left unknown (a ripper's e-mail address in the file). A sample of 140 cues read by eye had the right kind. Only 1 song is named in those 20 files (Ode to Joy), so a film's song list will be short. The other 82 films wait for their subtitles: the text tracks inside the films are copied out once the author is back on a fast line, and OpenSubtitles gives 20 files a day. A file takes about 20 ms to split.
- **Subtitles to read (the first step of story shapes):** `foyer shapes subtitles` counts, for the films with thumbnails, how many have a subtitle file beside them, a text subtitle track inside, or neither; tested with made-up folders and track lists. On the author's 102 films (2026-12-30, each file's tracks read from the mount): none has a file beside it, 58 have a text track inside (52 English, 37 marked SDH), 37 have picture subtitles only, and 7 files didn't answer in two minutes. Nothing reads the subtitles yet.
- **Rendered sound lanes:** tested with stand-ins for ffmpeg and orender. On the rig (2026-12-29), `tools/render/install.sh` installed orender v0.8.0, and its digest matched GitHub's.
- **Blind tests and the programme:** tested only with a stand-in theater-ctld (which, like the real one, asks before a switch while the player is open) and a stand-in player. mpv 0.37 was checked to stop paused on a second playlist entry, as the interval needs. Neither has been run on the rig: no blind test has switched the real rig, and no film has a score to put an interval in.

Film and series details and images come from [TMDB](https://www.themoviedb.org/). This product uses the TMDB API but is not endorsed or certified by TMDB. Optional scene placement uses Google's Gemini API, under Google's terms, with your own key.

Licensed under the Apache License 2.0. Part of the [software-defined home theatre](https://github.com/praveenchandrahas/Software-Defined-Home-Theatre) project.
