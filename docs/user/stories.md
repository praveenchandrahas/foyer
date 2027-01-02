# Shapes, stories and insights

Foyer reads the shape of each film: how its pictures feel from start to end, how its pace and tension move, and,
where its subtitles, plot and screenplay have been read, how the story goes for its main character.

!!! note "Experimental"
    Shapes are new and partly measured. Whether the story shapes mean much to a viewer is untested; see
    [Status](https://github.com/praveenchandrahas/foyer#status).

## A film's shape

Every film with thumbnails and [scene search](ask.md#find-a-scene) vectors gets three arcs:

| Arc | What it is |
|---|---|
| **Feeling** | How the thumbnails look to the scene-search model, between joyful or warm and grim or frightening: the picture, not the story. |
| **Pace** | How much each thumbnail differs from the one before. |
| **Tension** | Louder, darker and faster than the film's own average (darker and faster only without a sound lane; the page says so). |

The Feeling arc (or the story's line, once read) is matched against the six shapes Reagan and others found in novels:
rags to riches, riches to rags, man in a hole, Icarus, Cinderella, Oedipus. The film is named for the nearest, or
*no clear shape* when a second fits almost as well.

- A film's page has a **Shape** section: the arcs (click to play from that point), the five films shaped most like it,
  and, where the subtitles have at least 20 tense cues, a dotted line counting them beside Tension as a second opinion.
- The **Shapes** page (from Insights) groups the library by shape, best fit first.
- **An evening of this shape** plays a [programme](shows.md#a-programme-for-the-evening) with the film of that shape you
  haven't seen for longest.

### The shape on the projector

During a film, press ++k++ in mpv to see the shape across the lower part of the picture for 8 seconds, with a marker
where you are. It needs `k script-message foyer-shape` in the player's `input.conf` ([keys](keys.md)).

## The story's inputs

For the story to be read, Foyer collects three things per film, all kept on this computer and never in the backup:

**Subtitles** (`shapes/subs/`), English, SDH first:

- A subtitle file beside the film is copied.
- Otherwise OpenSubtitles is asked by TMDB id, with your account: `opensubtitles_from` names an ini file with
  `[opensubtitles]` `api_key`, `username`, `password` (`chmod 600` it). Foyer stops when the daily downloads run out.
- A file that ends before 80 % of your copy, or runs 30 s past its end, is another cut's: refused, and another is
  asked for. Refuse a wrong one by hand with `foyer shapes refuse-subs <film key>`.
- Failing that, a text track inside the film is copied out by ffmpeg. That reads the whole file, so only in
  `subs_hours` (1–9 by default; `off` on a slow line), only while nothing plays.

Each kept file is split into speech, speaker labels, sound cues, music and manner (`[in Spanish]`). These feed
[Find a sound](ask.md#find-a-sound), the booth's [next sound](sound.md#booth-mode), the mood box and the **Songs** list
on a film's page (where the subtitles say a song is heard; nothing is looked up).

**Plots** (`shapes/plots.json`): the Plot section of the film's English Wikipedia article, found through Wikidata by
TMDB id. One request every 2 seconds, never while a film plays.

**Screenplays** (`shapes/scripts/`): from Script Slug (needs `pdftotext`), IMSDb and Daily Script, kept only when at
least 5 % of the subtitles' four-word runs are in it and it has 40 scene headings. For your own reading only.

`foyer shapes subtitles` says how many of each are kept; `foyer shapes fetch` starts a round now.

## Reading the story

1. `foyer shapes packets` writes a reading packet per waiting film into `shapes/to-read/`: the subtitles cut into 100
   slices up to the end credits, the plot, and the screenplay's scene headings and action, with `HOW-TO-READ.md`.
2. A reader answers: how things stand for the main character in each slice (−1 to +1), and the five turning points
   (opportunity, change of plans, point of no return, major setback, climax). Open a Claude session in the data
   folder and ask it to read the waiting films by `HOW-TO-READ.md`, or let Gemini read them (below).
3. `foyer shapes import` checks each answer (100 numbers in range, an arc that moves, turning points in order, made
   from the current packet) and files it in `shapes/stories.json`, or says what is wrong.

When a film's subtitles, plot or screenplay changes, it waits to be read again.

**Gemini as the reader**: set `gemini_key` (or `gemini_key_from`) and `shapes_gemini_tier` to your key's project tier.
`paid` reads every waiting film; `free` at most 20 a day. The tier is said, not guessed, because Google's terms
differ: on the free tier Google may use what is sent to improve its products. What is sent is the packet: title, year,
subtitle lines, plot and screenplay text. `foyer shapes try-gemini <film key>` compares Gemini's reading with the one
filed, without filing it.

Once read, the film's Shape section draws the **Story** line over the picture's feeling, with the turning points
numbered (click one to play from there).

## Insights

**Insights** draws your library and your watching; every bar leads to the films it counts.

- A year of days coloured by how long you watched, the hours of the week the room is in use, and the shapes of the
  films you watched by night of the week.
- The library growing; films by decade (with how much of each you've seen), running time, picture, sound, shelf and
  language; where the disk space goes; what the lower-ranked copies cost.
- **The shape of your films**: every film's brightness, colourfulness and loudness from first frame to end credits,
  each against its own average, averaged over four acts.
- **A map of your taste**: every film as a dot, near the films it is like (by thumbnails and story shape), grouped and
  named by two words each. Watched films are gold. **For you** lists the unwatched films nearest to the ones you've
  watched, each saying which.

The play log started with the version that introduced it; earlier days show as *watched, how long isn't known*.
