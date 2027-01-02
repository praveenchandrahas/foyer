# Evenings and guests

Everything on this page plays in **one run of the player**, so mpv's own next and previous keys work, and nothing
here moves your place in a film (except the film itself in a programme).

## Scenes

A scene is a named moment inside a film or an episode: *the sandstorm* at 1:34:10. Its card shows the real frame, and
it plays from there, in the copy it was set on, with the film's chosen audio track. Playing a scene doesn't move your
place in the film unless you watch on for ten minutes.

| Way to add one | How |
|---|---|
| While watching | Press ++m++ in mpv (needs `M script-message foyer-mark` in the player's `input.conf`, see [keys](keys.md)), then rename it on the title page. |
| On a title page | A name and a time, or pick from the file's chapters. |
| With an end, for the reel | The scene's ✎ takes an *ends at* time. Alone a scene runs on; in a reel it stops there. |
| Automatically | **✦ Auto-find scenes** on a title page, **Find scenes for new films** in Settings, or `foyer scenes`. With `auto_scenes = yes`, new titles are queued after each scan. |

**Automatic scenes** try two sources in turn:

1. **Your scene book** (`scenebook`): a JSON file of famous moments keyed by TMDB id. None ships;
   `scenebook.example.json` shows the format. A scene can carry a *picture fingerprint* (hashes of the seekthumbs
   thumbnails around it), which places it in any cut: extended, IMAX, with an extra logo. Without a fingerprint
   match, the book's time is used as is within 30 s of your copy's running time, scaled within 8 %, else skipped.
   `tools/fingerprint_scenebook.py` adds fingerprints from a copy you have.
2. **Gemini Vision** (off without a key). When seekthumbs has the film's frames, Gemini looks over the whole film:
   its frames (one every 20 s, one every 20 s or a little more past 2 h 20 min) go to it 20 minutes at a time, at
   Gemini's low picture resolution, and it names the scenes in each stretch worth jumping to and where they start. A
   text-only call then picks the best of them (6 for a film under 80 min, 10 under 2 h 20 min, 12 under 3 h 05 min,
   14 beyond; nothing for anything under 30 min), spread across the film. Each pick is then shown to it again with the
   frames a minute either side; one it doesn't see there is left out, and so is one within 2 minutes of a scene the
   film already has. When Gemini won't answer for a stretch (it sometimes refuses a stretch of a film as "prohibited
   content"), the stretch is tried in two halves. No frames are read from the file for this. On 2 Jan 2027 a test run
   cost about 3.5 US cents a film with `gemini-flash-lite-latest` and placed 7 of 12 scenes within 90 s of ones the
   author had placed (one film, a dry run).
   Without seekthumbs frames (or with `scene_search = windows`), Gemini instead proposes showpiece scenes with a
   guessed 15-minute window, looks at 8 to 20 small frames from that window and picks the start; a second, closer look
   that doesn't find it drops it. It is sent the title, year, running time, genres, synopsis, chapter names and those
   frames. Scenes it placed are labelled *Gemini Vision*; why each suggestion was kept or left out goes to Foyer's log.

To place one by eye, `python3 -m foyer_lib.scenefind sheet FILE START END STEP out.jpg` makes a labelled contact sheet.

## The reel

Your reel is a running order of scenes and clips for showing the room off. **＋ Reel** on a scene, demo, movie-scene
clip, music video, test clip or intro adds it to the end; **Showcase › Your reel** reorders it and has
**Play the reel**.

- A scene plays from its start to its end; one without an end plays `reel_scene` seconds (180). A clip plays whole.
- 3D copies and discs are left out, and so is a file that can't be read just then. The start card says how many.
- With a sound processor that picks its profile by format (such as
  [linux-theater-dsp](https://praveenchandrahas.github.io/linux-theater-dsp/)), going from a 5.1 scene to an Atmos one
  switches profile with a short gap. Foyer counts these at the start; grouping scenes by format avoids them.

Other pages fill the reel too: Find a scene, Ask's answers and a place's shelf have **Make these a reel**; each
answer of Find a sound has **＋ Reel**; following an actor has **＋ Add to your reel**.

## A programme for the evening

**Programme** on a film's page plays your reel, then the film from its start (after your intro, if one is set).

- **The interval** falls in the film's longest quiet stretch between 35 % and 65 % of the way through (8 s or more,
  at least 10 dB under the film's median). The player stops there, paused, says *Interval*, and goes on at ++space++.
- The interval comes from the film's [score](sound.md#scores-and-receipts), so a film gets one from its second showing,
  once 80 % of its middle has been recorded. Until then the film plays straight through and the card says why.
- The film's own scenes are kept out of the reel: they would give it away.
- 3D copies play flat in a programme; a disc can't be in one.

## A guest tour

**Guest tour** (on Ask and Showcase) plays about five minutes (`tour_s`) of what the library does best in this room,
one film per stop:

- **The stops** are [Ask the library](ask.md#ask-the-library)'s top answers, one per question, never the same film
  twice: most sound overhead, biggest quiet-to-loud jump, longest deep bass, most colourful, brightest. Films come
  before demos, recorded showings before rendered sound.
- **Each stop is cut around its moment**: the ceiling's loudest second, the second the jump rises, where the bass
  starts, the middle of a picture stretch.
- **On the projector**, each stop opens with a card (number, film, question) and a caption comes up just before the
  moment: *Listen above you*, *Wait for it…*, *Feel the sub*. Captions can be up to a second late.

!!! tip "Start the tour does nothing?"
    A Foyer tab opened before an update keeps running the old page. Reload the tab.

## Shelves by place

Sixteen places (desert, snow and ice, the open sea, underwater, space, jungle, forest, mountains, a big city at
night, a small town, rain, a palace or castle, a battlefield, inside a spaceship, a courtroom, a moving train) are
searched across every film's thumbnails by [scene search](ask.md#find-a-scene). A film joins a place's shelf when at
least three of its thumbnails (about a minute) match, and brings its best moment.

- **Showcase › Places** has a row per place with two films or more. **Play as a tour** plays each film's moment with a
  card naming the place and the film; **Make these a reel** adds them to the reel.
- Home shows two places, a different two each day.
- Add your own places in Settings, one description a line. A fuller description works better than a bare word
  (*"snow-capped mountain peaks"* rather than *"mountains"*).

## A mood for tonight

The box on Home takes a description of the evening (*epic battles*, *big and colourful, under 2 hours*,
*something dark*) and answers with **films**, each with three thumbnails that show why.

- A film is scored by how much of it is near the words (its best 5 % of thumbnails), so one matching scene doesn't
  decide it.
- Words about the picture (*bright*, *dark*, *colourful*, *muted*…) also count the film's picture lane, at half weight.
- A running time (*under 2 hours*, *over 150 minutes*, *short*) leaves out films outside it.
- With SDH subtitles kept, what is **heard** counts too: *thunder* finds `[thunder rumbling]`, *battles* stands for
  gunfire and explosions, *cosy* for a crackling fire and rain.
- Unwatched films only, unless you tick *include watched*. Abstract moods (*sad*, *romantic*) hardly separate films by
  their pictures; the answer says when it is a weak one.

## 3D, intros and the Showcase

- **3D** lists films with a 3D version (one card with **Play in 3D**) and 3D demos. 3D always plays from the mount, in
  `mpv-object-audio-3d` when installed.
- **Intros** are your own short films (the folders in `intros`), played before a feature: none, a chosen one, or a
  different one each time. With `display = hdr`, an intro made in both SDR and HDR10 grades plays the HDR one.
- **Showcase** holds demo reels by format and brand, movie-scene clips by film, reference picks, your reel, places,
  themes (saved scene searches), test and calibration signals, and music and concerts.
