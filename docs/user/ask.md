# Asking the library

Everything here is worked out **on this computer**, from files and thumbnails already on the disk. No frame leaves it.

## Find a scene

At the top of **Ask**, describe a picture (*rocket launch at night*, *a car chase in the rain*, *two people talking
in a kitchen*) and get moments: a film, a second and its thumbnail. Each plays from where its scene begins, opens its
film, goes into [your reel](shows.md#the-reel) (a 30 s stretch), or replays in [the room](#the-room).
**More like this** finds moments that look like an answer.

- **How**: an image-and-text model ([SigLIP 2 Base](https://huggingface.co/google/siglip2-base-patch16-224) by
  default, or [CLIP ViT-B/32](https://huggingface.co/openai/clip-vit-base-patch32) with `scenesearch_model = clip`)
  turns each seekthumbs thumbnail into a vector once per film, and your words into one in the same space.
- **What it can find** is what seekthumbs has thumbnails for, about one every 20 s. Letterbox is cropped, opening
  titles and end credits are left out, and each film gives two answers at most.
- **Where a moment starts**: at the start of its scene as far as the thumbnails tell, looking back up to 60 s.
- **Themes**: **Keep as a Showcase row** keeps a search as a row of twelve moments under Showcase › Themes, searched
  again as the library grows (24 can be kept).
- **When**: vectors are made in the background, 3 minutes after start and then every half hour, one film at a time,
  never while a film plays.

**Install**: `bash tools/scenesearch/install.sh` (about 1 GB of packages plus 1.4 GB for the model, under
`~/.local/share/foyer/scenesearch`; add `"" clip` for CLIP), then `foyer restart`.

| Command | Does |
|---|---|
| `foyer scenesearch` | How many films can be searched, and where the backup stands. |
| `foyer scenesearch now` | Start the background round now. |
| `foyer scenesearch bench` | Time the model on your thumbnails (speed, memory). |

With `backup_to` set, the vectors are copied to a `scenesearch` folder there (only while nothing plays), and fetched
back on a new disk so nothing has to be looked at again. `scenesearch_bwlimit` caps rclone's upload.

## Find a sound

Under Find a scene: search what the films' **SDH subtitles say is heard** (*thunder*, *a helicopter*,
*crowd cheering*, *tense music*). Only sound and music cues are searched, never dialogue or lyrics. Stems match
(*explosions* finds `[explosion]`); when no cue has every word, the rarest words decide and the page says so. Cues less
than a minute apart are one moment, starting 4 s before the first. Needs [subtitles kept](stories.md#the-storys-inputs).

## Ask the library

Fixed questions, answered from what Foyer measured and nothing else:

| Question | From |
|---|---|
| Most sound overhead | the loudest 60 s of the ceiling speakers |
| Biggest quiet-to-loud jump | the loudest 3 s against the 10 s before |
| Longest deep bass | the longest run of the sub at −35 dBFS RMS or more |
| Brightest / most colourful stretch | 2 minutes of the picture lane |
| Longest near-black stretch | previews at least half near black: what a projector shows worst |

- The top eight films per question, each at its best stretch. The page says how many films each question could look
  at; sound questions stay empty until films are [recorded or rendered](sound.md#rendered-sound-lanes).
- Rendered films are listed apart (*Rendered from the file, not recorded*): their levels can't be ranked against
  recorded ones.
- Demos are answered below the films, so a demo built to show off the ceiling doesn't crowd them out.
- **Make these a reel** puts the answers in your reel, five minutes each at most. The same answers make the
  [guest tour](shows.md#a-guest-tour).

## The room

The theatre drawn in 3D (drag to turn): screen, seat and speakers. Speaker directions come from Omniphony's measured
layout (`room_layout`, read only); the room's size and the seat come from `room_ft`, `seat_from_back_ft` and `ear_ft`
(until set, the page says they aren't measured). The sub is drawn on the floor by the screen.

Opened from an answer or a Score, it **replays** a stretch: each speaker glows with what it was sent, the screen takes
the preview's colour. It is the score replayed, not live sound; Omniphony's own overlay (`o` in the player) shows the
live field.

**Spatial-Lab**, at the foot of the page, is the [3D test bench](https://praveenchandrahas.github.io/Spatial-Lab/). Foyer
starts it (`lab_cmd`), shows its state and stops it; what it plays is driven from its own page, which keeps its mute,
panic button and level ceiling. Foyer won't start it while the player is open, and only stops one it started.

### Where was that?

A listening game from the room page: Spatial-Lab plays a burst of pink noise from somewhere around you, you click where
you heard it on a dome, and Foyer shows where it was and how far off you were. 8, 12 or 16 sounds a game. Over many
games it becomes **your map**: how well this room places sound in eight directions, low and high, with front-back
mix-ups counted.

Safeguards on top of the lab's own: the level is always the lab's (Foyer never sends one), every speaker is muted
between sounds, and if the page goes quiet for 4 s, the player opens or you press ++esc++, the lab is muted at once.
Whatever Foyer changed in the lab is put back at the end. Games go to `where.jsonl`.

## Who's on screen (research only)

!!! warning "Research use only"
    This uses [InsightFace](https://github.com/deepinsight/insightface)'s `buffalo_l` models, licensed for
    non-commercial research only. They are not part of Foyer: `tools/faces/install.sh` fetches them. Without the helper
    the feature isn't there.

Pause a film and Foyer names the cast members in the frame, on the picture for a few seconds and in a panel on the page
(portrait, name, part). **Who's on screen** in Foyer's now-playing bar asks at any moment. No key in the player is
needed, and none is suggested: mpv's ++i++ keeps showing its own information.

It doesn't recognise people in general: the library knows the film, TMDB knows its billed cast, so each face only has
to be told apart from about fifteen people. Portraits come from TMDB; faces are matched on this computer (about 0.17 s
a pause on the CPU, 675 MB while loaded). A face scoring 0.35 or more is named; two within 0.05 are both given
(*A or B*), which happens with twins.

The casts of the top `faces_top` films (100) are made ready in the background; any other film from its page
(**✦ Build in-scene**, about half a minute). **Install**: `bash tools/faces/install.sh`, then `foyer restart`.
`faces = no` turns it off; `faces_on_pause = no` keeps it to when you ask. The method is also packaged on its own as
[CastSpot](https://github.com/praveenchandrahas/CastSpot).

## Follow this actor (research only)

**Follow ›** beside a name in the On screen panel, or **Follow on screen** on a person's page, finds that actor in the
library's other films and makes a reel of the stretches they're in, with a card naming each film. Same models, same
licence.

- Films come from the TMDB cast lists, confirmed by TMDB id so a namesake is left out.
- Only thumbnails are looked at, so faces under 24 pixels tall (most wide shots) are missed: the reel is close-ups and
  medium shots, and some films come back empty (the page names them).
- About a minute a film; it waits while a film plays. Results are kept in `follow/`.
