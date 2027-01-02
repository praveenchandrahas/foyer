# Handover: what's left to do

For a Claude session on the author's laptop (Claude Desktop, with a shell, the internet and the rclone Google Drive). Read
`CLAUDE.md` first for how this repo is worked on. Work through the sections in order; each says how to tell it's done.
Ask the author only where a section says to.

Everything below was written and tested on a machine that couldn't download models or reach Google Drive. Every
feature from 29 Dec is tested with stand-ins only; this laptop is where it meets the real things.

**First thing in the session: remind the author about their Google AI credits** (they asked for this reminder). Their
Google AI plan includes monthly Google Cloud credits from the Google Developer Program, claimable in Google AI Studio;
unclaimed monthly credits go to waste. Section 9 says how to claim them and put them to use. Mention it once, at the
start, before the other work.

## 1 to 3. Scene search on the real library: done 30 Dec, one thing left

The helper is installed with SigLIP 2 Base (kept) and CLIP (benched beside it), the vectors exist for 101 films (the
102nd with thumbnails is only in a demo folder, which the round leaves out), `WEAK` was set from real scores, one
suggested search was replaced, the copy is on Google Drive (`gdrive:SDHT/Foyer backup/scenesearch`) and was fetched back
into an empty folder, identical. The numbers are in the README's Status ("Find a scene").

**Left, with the author at the rig:** start a film while a copy to Drive is running (`foyer scenesearch now` after
deleting one film's `.npy` makes a round, and a copy follows it): the copy must stop within a second or two (Settings
shows "stopped: a film started"), and the film must not stall. Tested only with a stand-in rclone so far.

## 4. Scene search: what comes next (one PR each, merge when CI is green)

From the plan ("Scene search by description: plan", in the author's claude.ai docs):

- Later, not now: thumbnails for the rest of the library (the author said: first the 102 films that have them).

## 5. Seen on the rig: features never tried on the real theatre

Each has a line in the README's Status section saying what was and wasn't checked. Try each with the author present
(they play sound and put things on the projector), and update its Status line with what happened.

- **Guest tour** (Ask › Guest tour): do the cards and captions show on the projector? (1 Jan: Start did nothing; fixed in #90. Reported again that evening; the fixed page's click works in headless Chrome against the running Foyer, so most likely the author's tab predated the fix. Ask them to reload the tab and try once more.) They are mpv OSD messages
  (`--osd-playing-msg` and `show-text` over the IPC socket). If they don't show, check the author's mpv.conf, uosc and
  any script that hides the OSD. Captions on the laptop screen are useless: films play on the projector.
- **Booth mode** against real CamillaDSP levels. 1 Jan: it follows a film (after the watcher fix, #89); levels reach theater-ctld since the afternoon's fixes (below), and the author looked at the meters during a film on the evening of 1 Jan (what they showed wasn't written down). **Next sound** (the heads-up) works during a film (the author, 1 Jan evening). Still open: do the meters follow mpv's volume?
- **The shape on the picture** (`k`): 1 Jan, nothing happened. The key was in `~/.config/mpv/input.conf`, but mpv-object-audio's player reads `~/.config/mpv-object-audio/input.conf` (`--config-dir`). The author added the line there on 1 Jan. Pressing `k` that morning (before the line was in the right file) did nothing; on 2 Jan, with the line in place, it still did nothing: Foyer's overlay went out on a one-off connection, and mpv drops a client's overlays when it disconnects. Fixed (the connection is held while the shape shows) and seen in a real player window on the laptop; the author tries `k` again on the projector. (They have looked at the story shapes elsewhere and will report on them later; don't ask again until they do.)
- **Where was that?** with Spatial-Lab and real sound (start Spatial-Lab from the room page first).
- **Follow this actor** with the real face models on seekthumbs thumbnails: how often a face is found.
- ~~**The ticket wall** on the real play log.~~ Works (the author, 1 Jan).
- **A recorded score:** no film has been recorded through CamillaDSP yet. 29 Dec: the USB interface was unplugged. 1 Jan: it was connected, but films through mpv-object-audio's renderer have unnamed channels (`mpv:output_AUX0..7`). The router left them to WirePlumber, which linked them by position: dialogue came from a ceiling speaker, LFE went to the other one, and nothing reached CamillaDSP. Fixed in linux-theater-dsp's router (place them by the renderer's speaker order); after it is installed, check `eq status` during a film (it names which AUX port feeds which speaker), listen for dialogue in the centre, then record a showing. **Later on 1 Jan:** installed (router #6) and heard: dialogue from the centre, and Dolby's 5.1.2 tones and the rig test each on its own speaker. CamillaDSP had also stalled (since the interface was plugged in that morning: meters moving, speakers nearly silent); a restart cured it, and the router now restarts it itself (router #7). The first real levels: 140 s of The Martian and the test tones. Still to do: record a whole film (The Dark Knight was playing through the whole chain on the afternoon of 1 Jan). The Martian's score also holds 1,521 s recorded during the stall (1:16:12 to 1:45:29), which the speakers never played.

## 6. Small known issue (done, 30 Dec)

A film already playing when Foyer started wasn't named in the now-playing bar. Fixed: a file the catalogue can't name
yet is asked about again every few seconds (`Player._named` in `foyer_lib/player.py`).

## 7. CastSpot (done, 30 Dec, but for one thing)

[CastSpot](https://github.com/praveenchandrahas/CastSpot) is public, with its topics set and CI green. The real-model
tests passed on the laptop, and it was run on The Martian with the live TMDB API (its README's Status has the
numbers; TMDB reset a connection twice, so it now retries). The bundle is gone from Foyer and the README links to it.

Left: make Foyer's face helper use CastSpot instead of its own copy (`tools/faces/`), keeping Foyer's behaviour and
tests the same. Later, not now.

## 8. Story shapes: build it (decided 29 Dec)

The plan is "The shape of every film" in the author's claude.ai docs; its research and reasoning are there. The author's
decisions: **dialogue** from their own copies first (subtitle files beside the films, then text tracks inside them),
OpenSubtitles only where there are none; **fuller story** from Wikipedia plot summaries and screenplays (no audio
description, no thumbnail captions for now); the **reader** is Gemini's free tier first, through the Gemini key Foyer already has (`gemini_key` or `gemini_key_from`; reuse `GeminiClient` in `foyer_lib/autoscene.py`, used by
automatic scenes), and Claude in a Claude Desktop session for whatever Gemini's daily free quota leaves unread (the
author has no Anthropic API key, so Foyer never calls Anthropic's API);
**spoilers**: shapes and turning points are shown on every film, watched or not (but never in the Guest tour);
**scope**: all five parts below, one PR each, merged when CI is green. **Music** (decided the same day): the score
becomes a fourth arc; the score model is CLAP (`laion/clap-htsat-fused`, Apache-2.0) with Essentia's arousal and
valence models as a second opinion (non-commercial licence, personal use; installed in the helper's own environment,
never bundled); Find a sound, the theme map, the composer wall and where the music is; **no** song identification by
fingerprint (AcoustID), but songs named in SDH subtitles, yes (section 12).

Every arc is 100 points from the first frame to the start of the end credits (`ask.credits_at` on the picture lane),
stored as one small JSON file per film under `shapes/` in the data folder. Nothing runs while a film plays, and
anything that reads a film over the network stops when one starts (as `copy_off` in `foyer_lib/scenesearch.py` does).

**Counted (30 Dec):** `foyer shapes subtitles` (`foyer_lib/shapes.py`), and the track reader keeps each subtitle
track's format (`subs[].codec`, `.text`, `.sdh`). Of the 102 films, read straight from the mount that day: **none** has
a subtitle file beside it; **58** have a text track inside (52 of them in English, 37 marked SDH); **37** have
subtitles only as pictures (PGS), which can't be read as text; **7** files didn't answer within two minutes and are
uncounted. So the dialogue for about 40 to 50 films has to come from OpenSubtitles (20 downloads a day on a free
account: three days), or from reading the PGS pictures (OCR), which hasn't been tried. The author hasn't been asked yet
which they'd rather.

### Part 1: your library's average film (done 30 Dec)
`foyer_lib/shapes.py` (`Shapes.arcs`, `.average`), `GET /api/shapes/average`, the card on Insights. Each film's arcs
are kept in `shapes/<key>.json` and remade when its thumbnails, its credits or its sound lane change. The credits come
from scene search's reading of the picture where it has one (`Catalog.credits_index`; Ask and the Booth use it too),
else from the darkness rule. The numbers are in the README's Status: brightness dips through the middle and rises at
the end, weakly. Seen in Chrome on the real library on 31 Dec: it draws; loudness, from 13 films, is drawn smoothed.

### Part 2: picture-and-sound shapes
- **The audio pass.** The renderer (`foyer_lib/render.py`) doesn't read whole films: for an indexed MKV it samples a
  4 s stretch every `render_every` (20) seconds, reading only those clusters, and by default it renders only the top
  10 films (`render_top`). So the music needs its own care, in two depths:
  - **Sampled (score arc, where the music is, Find a sound):** reuse the renderer's sampling. For each of the 102
    films with thumbnails (not only the top 10), decode the sampled stretches' audio, write a temporary 48 kHz mono mix
    of the non-centre channels (where 5.1 and Atmos mixes keep music and effects; for stereo, the whole mix), and hand
    it to a new music helper (own venv under `tools/music/`, JSON lines, idle exit, like the scene-search helper). One
    stretch per 20 s matches the thumbnails' spacing. If the render runs for that film anyway, do it in the same pass so
    the stretches are read once.
  - **Whole (theme map):** recurring themes need continuous music, so the theme map needs the whole audio track, which
    means reading the whole file. Do it in the same overnight read that extracts an embedded text subtitle track for
    Part 3 when the film needs one, so the file is read once for both; otherwise only for films the author picks (a
    "Map its themes" button), never for all 102 unasked.
  - Delete the temporary audio afterwards. Per stretch the helper stores CLAP's audio vector (kept, for Find a sound),
    music / speech / effects / silence from CLAP phrases, and, where music plays, the score's mood from CLAP phrases
    ("tense, ominous music" / "warm, uplifting music") and from Essentia's arousal and valence models. The score arc is
    CLAP's mood with Essentia's beside it; report in the README how often the two agree.
- **Where the music is:** the share of the film with music, the silences, and which speakers carry it (from the
  rendered lanes per speaker during music windows), on the film's page.
- **Done 30 Dec (picture side):** Pace and picture Feeling (the helper's `arcs` op, made in the background round after
  the vectors, kept in `scenesearch/arcs/`), Tension, the six shapes by dynamic time warping (`shapes.name_shape`,
  `SHAPES`, `CLEAR`), the Shape section on a film's page, the Shapes page (`#/shapes`, `GET /api/shapes`) and "shaped
  like this". Numbers from the real library are in the README's Status. Tension uses loudness only where a sound lane
  exists; the score arc joins it when the audio pass is built. Both pages were seen in Chrome on the real library on
  31 Dec (the link from the Shapes page now lands on the film's Shape section); still to do: ask the author whether
  the names fit films they know.
- **Still to build:** the audio pass above (the music helper, the score arc, where the music is), and after Part 3 the
  Feeling arc should become the story's, with the picture's beside it.

### Part 3: the story, read
1. **Subtitles (built 30 Dec, `foyer_lib/subs.py`):** files beside the film, then text tracks copied out at night
   (`subs_hours`), then OpenSubtitles by TMDB id; kept in `shapes/subs/` with `index.json`. The author chose
   OpenSubtitles over OCR for the picture-only films and will put their account in a file named by
   `opensubtitles_from` (`[opensubtitles]` api_key, username, password). Check after the first nights: how many were
   kept from each source (`foyer shapes subtitles`), that the copies stopped when a film started, (OpenSubtitles' answers were checked
   once by hand on 30 Dec and matched what `subs.py` expects). Do not
   build OCR for the PGS films.
2. **Wikipedia plot (built 31 Dec, `foyer_lib/plots.py`; numbers in the README's Status: 98 of 101 kept).** Wikidata
   is asked first, by TMDB id, in one SPARQL query a round (TMDB didn't answer from the author's mobile line); left: No
   Way Home, whose TMDB id two Wikidata items carry, is found through TMDB once it answers. The brief, as given:
   TMDB `external_ids` → Wikidata → the English Wikipedia article → its "Plot" section (the
   MediaWiki API; a User-Agent naming Foyer). Kept with the film's shape file.
3. **Screenplays (built 31 Dec, `foyer_lib/scripts.py`; numbers in the README's Status):** for films that have one on
   IMSDb, Script Slug or Daily Script, found by title and year, and
   accepted only when its dialogue clearly overlaps the film's subtitles (else it's another film or too far a draft).
   For the author's own use: kept on this computer only, never in the `backup_to` copy, never in the repo or tests.
   Their scenes are placed on the packets' slices (`slices[i].script`). Left: the films read before then that now
   have a screenplay wait to be read again.
4. **The readers: Gemini's free tier, then Claude Desktop.** Foyer makes a reading packet per film; Gemini reads what
   its free quota allows each day, and a Claude Desktop session reads the rest.
   **Built 31 Dec (`foyer_lib/story.py`): the packets, HOW-TO-READ.md, `foyer shapes import` and its checks.** The author
   chose Claude as the reader for now (31 Dec); the Gemini job waits for §9. **Read 31 Dec: all 36 films with
   subtitles (all filed, in two rounds; the second had screenplays); the story arc and turning points are on the film's page and in the shapes.** Numbers in the
   README's Status. Not built yet: the score arc in the packets (no audio pass yet), the
   comparison of the two readers (needs Gemini). Ask the author whether the story shapes fit films they know (step 5).
   John Wick's OpenSubtitles file had its opening scenes timed at the end (not a duplicate: no simple check finds
   it); it was refused with `foyer shapes refuse-subs` on 31 Dec, so the film is read again once another file comes.
   Spider-Man 2's and Kalki 2898-AD's files were for longer cuts (lines starting 475 s and 106 s after the copy ends);
   from 31 Dec such files are refused (`PAST_END_S`). Read those two again when their new files come (`foyer shapes
   packets`, then a reader each, in a folder of its own).
   - `foyer shapes packets` writes `shapes/to-read/<key>.json` for every film whose inputs are ready and changed since
     its last reading: the 100 slices, each with its subtitle lines (SDH cues kept) and its score-arc value, the
     Wikipedia plot, and the screenplay's scenes placed on the slices by dialogue matching. Beside them,
     `shapes/to-read/HOW-TO-READ.md` holds the instructions and the exact output format. **Both readers get the same
     instructions and format,** word for word, so a film is scored alike whoever reads it.
   - **Gemini, automatically:** a background job sends waiting packets to Gemini's free tier, one per request, using a
     Flash model available on the free tier (check AI Studio for which, and its limits; they change). It answers in the
     same JSON format (ask for JSON output). On a 429 RESOURCE_EXHAUSTED for the day's quota, it stops until the
     quota resets (midnight Pacific time) and leaves the rest waiting; on a per-minute limit it waits and retries. It
     must leave room for automatic scenes, which use the same key: keep a few requests a day for them (a setting,
     `shapes_gemini_reserve`). Tell the author in the README that free-tier inputs may be used by Google to improve
     its products: the packets hold subtitles, plot summaries and screenplay text, nothing about the author.
   - **Claude Desktop, for the rest:** when asked "read the waiting films" (or in this build session, for whatever
     Gemini hasn't done), read each waiting packet with the same instructions and write `shapes/read/<key>.json`.
   - The answer, from either: a score per slice from -1 to +1 for how things stand for the main character, and the five
     turning points of Papalampidi et al. 2019 (opportunity, change of plans, point of no return, major setback,
     climax) as slice numbers with one line each, plus `reader` (`gemini:<model>` or `claude:<model>`) and the date.
   - `foyer shapes import` (and the Gemini job, for its own answers) checks each against the format (100 numbers in
     range, turning points in order, the packet's inputs unchanged) and files it; anything malformed is reported and
     left waiting.
   - **Do the two readers agree?** Have both read the same 5 films the author knows well, and write in the README how
     close their arcs are (correlation, and whether they name the same shape and turning points). If they disagree
     badly, tell the author before mixing them across the library.
   - Settings shows how many films each reader has read, how many are waiting, and when Gemini's quota resets; the
     film page says which reader read it, or "not read yet" with the picture-only shape. The README explains how to get
     the waiting ones read by Claude Desktop. (A Claude Desktop scheduled task could do it weekly; offer it to the
     author, don't set it up unasked.)
   This becomes the Feeling arc where it exists, and the turning points show as markers on the film's arcs. Where
   the score arc and the dialogue's feeling disagree strongly, mark it on the film's page.
5. Measure and write in the README: how often the story shape and the picture-only shape agree, and a few films the
   author knows well, checked by them.

### Part 4: evenings and the projector
- "An evening by shape" as a programme choice; on Insights, the shapes picked by night of the week. **Built 31 Dec**
  (`Shapes.evening`, `Shapes.nights`; the button on the Shapes page, the card on Insights): the shapes are those of
  the films watched, by night, as the log has little else to go on.
- In mpv, a key (`script-message foyer-shape`, bound in the author's input.conf) that draws the film's arc as an OSD
  overlay on the picture, with a marker for now and the turning points, for about 8 seconds. It must show on the
  projector, in mpv's own picture. **Built 31 Dec** (`shapes.osd`, `Catalog.shape_in_player`); left: the author binds a
  key and sees it on the projector.

### Part 5: the music
- **Find a sound:** a box beside Find a scene that searches the stored CLAP vectors by description ("a choir", "a
  lone trumpet", "heavy rain"); answers are moments, played and added to the reel like Find a scene's. Offer a few
  ready-made searches, as Find a scene has.
- **Theme map:** chroma features (librosa, ISC licence) of each film's music windows, compared with themselves to
  find stretches that recur; the most repeated one is "the main theme". Draw where it returns on the film's page and
  let a click jump there. Call it "the theme returns here", never a named leitmotif. Check it on films the author
  knows well and say in the README how often it found the theme they'd name.
- **Composer wall:** films grouped by TMDB's crew job "Original Music Composer", each with how much of the film is
  scored and its score arc; a composer's page lists their films in the library.

## 9. Google AI credits: claim them and use them for the story reader

The author asked to be reminded to use these, and to do it from this session. Do it with them, step by step; the
claiming and billing steps are theirs to click, in their browser.

**The author's plan is Google AI Pro, not Ultra** (they said so on 31 Dec). By Google's Developer Program pages as of
31 Dec 2026, Pro gives **$10 a month** in Google Cloud credits (Ultra $40 to $100), each month's credits lasting a year
from when they're granted. To draw them down on the Gemini API, a Cloud billing account needs a **$5 prepaid balance**
first; that payment is the author's to make, or not. $10 a month should cover the story reader with a Flash model
(102 films' subtitles are a few million tokens), but measure the first full reading and say what it cost. Set the
budget alert at $10.

1. **Claim:** in Google AI Studio (signed in with the Google account that holds the Google AI plan), claim the
   monthly Google Cloud credits from the Google Developer Program and link them to a Cloud billing account on the
   project the Gemini key belongs to. Check in AI Studio how much the plan gives each month and when the credits
   expire; tell the author. Don't add a card or spend beyond the credits without their say-so: set a budget alert at
   the credit amount on that billing account.
   **Done 31 Dec:** the author joined the Developer Program and claimed the credits (₹924.42, about $10, a month), added the
   prepay, and linked project Foyer SDHT; its spend cap is ₹900 a month. **Built 31 Dec** (`foyer_lib/gemreader.py`,
   `shapes_gemini_tier`, `foyer shapes try-gemini`); the key is in `~/.config/foyer/gemini.key`. Left: the comparison of
   the two readers on all 36, and what a full reading costs.
2. **What changes:** with billing linked, the key's project leaves the free tier: much higher rate limits, and Google
   no longer uses the inputs to improve its products. So the story reader (section 8, Part 3) can read all waiting
   films in one go instead of about 20 a day, and Claude Desktop becomes the fallback only for errors. Update the
   README's note about free-tier data use to say which tier is in use, and make the Gemini job read the tier from a
   setting (`shapes_gemini_tier = free | paid`) rather than guessing, since the limits differ.
3. **Use them, every month:** the credits are monthly. If they'd otherwise go unused, good uses here are: reading the
   whole library's stories again after the instructions improve, Gemini for automatic scenes on more films, and
   the story reader for new films as they arrive. Note in the README, under Status, how much a full reading of the
   102 films cost, so the author knows what the credits cover.
4. Offer the author a monthly reminder (a Claude Desktop scheduled task, or a reminder on their phone) to claim the
   new month's credits; set it up only if they say yes.

## 10. Foyer's GitHub description and topics (done, 30 Dec)

Set with `gh repo edit` on 30 Dec. Keep it true as features land: when story shapes ship, add the topic `story-arcs`
(and mention it in the description if it fits in one line).

## 11. Three more uses of the scene vectors (the author wants all three)

All three use the scene-search vectors (section 1–2), so build them after scene search works on the real films; the
taste map also uses story shapes (section 8). One PR each, merged when CI is green, tested with the stand-in helper
like scene search, then checked on the real library and written up honestly in the README's Status.

### Shelves by place (done 31 Dec)
Built: `SceneSearch.places/reshelve/shelves`, the helper's `shelves` op, `GET/POST /api/shelves`, Showcase › Places,
two rotating rows on Home, your own places in Settings, and a shelf played as a tour (`Playback.shelf`, cards in mpv's
picture). Numbers in the README's Status. Left: play a shelf's tour on the rig; the courtroom shelf (now "A courtroom or a hearing", 31 Dec, which added Contact) is the weakest
(2 of its 7 films wrong, both from the courtroom words).

The brief, as given:
- A set of places, each a short description searched across every film's thumbnails: desert, snow and ice, the open
  sea, underwater, space, jungle, forest, mountains, a big city at night, a small town, rain, a palace or castle, a
  battlefield, a spaceship's interior, a courtroom, a moving train. The author can add their own on Settings.
- A film is on a place's shelf when enough of it is there: at least 3 thumbnails (about a minute) above a threshold
  set from real scores, as with Find a scene's `WEAK`. Each film on the shelf shows its best matching moment; the
  shelf plays as a reel of those moments, and can be a Guest tour theme.
- Rows on Showcase (and a few on Home, rotating), each with how many films and minutes it holds. Worked out in the
  background after each round of vectors, never while a film plays.

### A mood for tonight (done 31 Dec)
Built: the helper's `mood` op, `foyer_lib/mood.py` (the words read for the clock and the picture lane, the ranking),
`SceneSearch.mood`, `GET /api/mood`, the box on Home with Play, My List and Programme. Left: the score arc ("tense",
"warm") when the audio pass makes it, and the subtitles' sound cues (section 12, use 6). Abstract moods are weak, and
the answer says so.

The brief, as given:
- A box on Home: "something cosy and rainy", "big, loud and colourful", "quiet and sad". The description is turned
  into a vector like a Find a scene search, and each **film** is scored by how much of it is near that description
  (the mean of its best 5% of thumbnails, so one matching scene doesn't decide it).
- Where the film has them, the score arc ("tense", "warm") and the picture lane (bright, colourful, dark) are folded
  in for the words that ask about them, and the runtime can be limited ("under 2 hours").
- Answers are films, with three thumbnails each that show why. Unwatched films first, with a switch to include
  watched ones. Play, add to My List, or start a programme from an answer.

### A map of your taste (done 31 Dec)
Built: the helper's `taste` op (t-SNE and k-means in numpy: scikit-learn and UMAP aren't in the helper's venv, and a
few hundred films don't need them), `SceneSearch.retaste/taste`, `GET /api/taste`, the card on Insights with For you.
Numbers in the README's Status. Left: the score arc joins the vector when the audio pass makes it; For you waits for
watched films (one so far); the groups are loose, the neighbours good.

The brief, as given:
- One vector per film: the mean of its thumbnail vectors, minus the library's mean (so what every film shares
  doesn't dominate), joined with its story shape and score arc when they exist. Laid out in 2D in the helper (UMAP if
  it installs cleanly in the helper's venv, else t-SNE from scikit-learn), cached and redone when films change.
- On Insights: every film a dot, coloured watched / unwatched, sized by how often it's been watched; hover for the
  poster; click to open. Clusters labelled by the words from a fixed vocabulary (genres, places, moods) whose text
  vectors sit nearest to the cluster's centre.
- **For you:** unwatched films nearest to the films the author loved, taken from the play log (finished, watched
  again, or stars given if Foyer has them); each suggestion says which loved film it's near.

## 12. SDH subtitles: use their sound cues everywhere

Most of the author's library has SDH subtitles (for the deaf and hard of hearing), and OpenSubtitles has them for most
of the rest. Besides dialogue they are a timed log of what is heard: `[thunder rumbles]`, `[tense music]`,
`[♪ "Song" by Artist ♪]`, `JOHN: ...`. Section 8, Part 3 collects the subtitles; this section puts the cues to use.

**Done 31 Dec: the cue parser** (`foyer_lib/cues.py`; counts in the README's Status: on the first 20 films' files,
9,491 cues recognised, 1 unknown). Kept files are counted as they arrive; `Subs.cues(key)` gives a film's split
subtitles. Count again on all the films once their subtitles are in (the text tracks wait for a fast line).
The brief, as given:
 for each film's subtitle file, split every line into
dialogue, speaker label (`JOHN:`, `[Man on radio]`), sound cue (`[...]` or `(...)` that isn't a speaker), and music
(`♪` lines, `[music playing]`, `[tense music]`), each with its start and end time. Store them with the film's shape
data; keep the raw text. Cues are English; write the parser for the usual SDH conventions and count, on the 102 films,
how many cues it recognised and how many it left as unknown, and say so in the README.

Then, one PR each (merged when CI is green):

1. **Songs in the film.** `♪` lines that name a song and artist, or quote lyrics under a named song, become the film's
   song list with timestamps, on its page; click to jump. Only what the subtitles name: no guessing, no AcoustID.
   **Built 31 Dec** (`cues.songs`, `/api/songs/<id>`, the film page's Songs section). The kept files name no song;
   the list is the stretches they describe or sing (89 in 19 of 36 films). Check a few by ear on the rig.
2. **An answer key for the sound models.** Use the cues as human-written labels to measure CLAP (section 8, Part 2):
   how often it says "music" where the subtitles say music, "rain" where they say rain, and so on, on the 102 films.
   Set CLAP's thresholds from those numbers and put them in the README. (The cues are incomplete: an unlabelled
   moment isn't silence. Measure precision on labelled moments, not misses on unlabelled ones.)
3. **Find a sound gets a text side.** A search also matches the cues ("thunder" finds `[thunder rumbles]`), merged
   with CLAP's answers and marked by where each came from.
   **Text side built 31 Dec** (`cuefind.find`, `GET /api/findsound`, the Find a sound box on Ask; each answer has
   `"source": "subtitles"`). Left: CLAP's side, then merge the two lists (fast line).
4. **Story shapes:** the cues go to the reader with the dialogue (already the plan); keep them in the packets.
5. **Tension and score arcs, cross-checked:** cues such as `[tense music]`, `[ominous music]`, `[screaming]`,
   `[gunshots]` as a second opinion beside loudness and CLAP's mood. Report agreement; don't overwrite one with the
   other. **Built 31 Dec for the tension arc** (`shapes.tense_counts`, `Shapes.tension_cues/tension_check`, the
   dotted line on the film page; numbers in the README's Status). Left: CLAP's mood, once it runs (fast line).
6. **A mood for tonight:** cue words count toward a film's match ("cosy and rainy" matches `[rain pattering]` and
   `[fire crackling]`), alongside the thumbnails.
7. **Who's talking:** speaker labels give character names for lines, including voices off screen. Match the names to
   the film's TMDB cast (character to actor) and show, on the film's page, each character's share of the dialogue.
   Later, together with CastSpot, this can become screen time that includes off-screen voices.
8. **Booth mode's heads-up:** alongside what's coming in the soundtrack, the next cue with a countdown
   (`[helicopter approaching]` in 8 s). Cues only, never dialogue, so it doesn't give lines away.
   **Built 31 Dec** (`booth.heads_up`, "Next sound" on the Booth page): sounds and music only, not people's noises
   (grunts, sighs, "Cooper sighs", "speaking Russian"); a median of 114 cues a film. Drawn with a stand-in player on
   the demo library. **Works on the rig** during a film (the author, 1 Jan evening).

Not wanted: using cues to find intros or the start of the end credits.

## 13. Roomtone: theater-ctld's speaker layout (fixed 30 Dec; installed 31 Dec; listening check waiting)

The author's 5.1.2 preset in `layout.py` (Roomtone and linux-theater-dsp, kept identical) now has the ceiling pair
where Omniphony measured it (−37° and +34°, not ±135°), with a test; SDHT's `docs/status.md` item 14 says so.
Installed on the rig 31 Dec with the author's go-ahead: linux-theater-dsp's `scripts/install-autoroute.sh` (only
`layout.py` had changed) and Roomtone's `gui/install-ctld.sh`, then theater-ctld restarted, since it had held the old
layout in memory since 28 Dec. `/v1/layout` now serves RL −37°/55° and RR +34°/48°, which are Omniphony's TFL and TFR.
Nothing was played and autocal was not run. **Still to do, with the author in the room:** a listening check (the next
autocal run reads the new layout). The bed angles stay the preset's own (±30°, ±100°); Omniphony measured about ±26°
and ±121°, but no one has asked for those to change.
