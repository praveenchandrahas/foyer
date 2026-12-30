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

## 1. Scene search: install the helper and choose the model

Find a scene (Ask page) searches the seekthumbs thumbnails by description. The code is in `foyer_lib/scenesearch.py`
(Foyer's side) and `tools/scenesearch/foyer_scenesearch.py` (the helper, in its own virtual environment).

1. `bash tools/scenesearch/install.sh` installs PyTorch (CPU), Transformers and SigLIP 2 Base
   (`google/siglip2-base-patch16-224`, Apache-2.0, ~1.4 GB) under `~/.local/share/foyer/scenesearch`. The model is kept
   in `models/` there, not in `~/.cache/huggingface`. No Hugging Face token is needed.
2. `foyer restart`, then `foyer scenesearch bench`. Write down: thumbnails a second, text ms, load s, memory MB.
3. Install CLIP beside it to compare: `bash tools/scenesearch/install.sh "" clip`, set `scenesearch_model = clip` in
   `~/.config/foyer/foyer.ini`, `foyer restart`, `foyer scenesearch bench`. Set it back afterwards unless CLIP wins.
4. **The model code was never run against real weights.** If the helper fails, fix it in
   `tools/scenesearch/foyer_scenesearch.py`: the likely places are `Model.images`/`Model.text` (what
   `get_image_features` returns differs between Transformers versions) and SigLIP 2's processor arguments (text is
   lower-cased and padded to 64 tokens, as its model card says). `python3 -W error::ResourceWarning -m unittest
   tests.test_scenesearch` runs the helper with its stand-in model; keep it passing.

Choose SigLIP 2 unless it is far too slow (the 102 films are about 35,000 thumbnails: at 10 a second that's an hour of
CPU, once). **Done when** both benches have run and the numbers are in the README's Status section.

## 2. Scene search: make the vectors for the 102 films

1. `foyer scenesearch now` starts the background round (it otherwise starts 3 minutes after Foyer does, then every
   30 minutes). It stops when a film plays. `foyer scenesearch` shows how far it is.
2. When it's done, try the suggested searches on Ask (the chips under the box, `FIND_TRY` in `web/app.js`) and a dozen
   of your own about films you know well. For each, note whether the right scene is in the top 5.
3. Calibrate the "no scene matched well" threshold: `WEAK` in the helper (SigLIP 2: 0.02 on its sigmoid score; CLIP:
   0.22 on the cosine) is a guess. Look at the `best` score of good and bad searches and set it between them.
4. Replace any suggested search that finds nothing sensible in this library with one that does.

**Done when** all 102 films are searchable, the threshold is set from real scores, and the README's Status says how
many of the test searches found the right scene in the top 5 (numbers, not impressions).

## 3. Scene search: the copy on Google Drive

The index and the full-precision vectors are copied to `<backup_to>/scenesearch` after each round, only while nothing
plays or renders; rclone is stopped when a film starts (`copy_off` in `foyer_lib/scenesearch.py`).

1. Check `backup_to` in `foyer.ini`. If it's empty, run `rclone listremotes` and **ask the author** which remote and
   folder to use (it also receives `foyer.ini`, which holds keys, so it must be private). Something like
   `gdrive:Foyer backup`.
2. After a round, `rclone lsf "<backup_to>/scenesearch" -R` should list `index.json` and `full/*.npy`, one per film.
3. Start a film while a copy is running: the copy must stop within a second or two (Settings shows "stopped: a film
   started"), and the film must not stall.
4. Restore: stop Foyer, move `~/.local/share/foyer/scenesearch` aside except `venv/` and `models/` (move those back
   in), start Foyer, `foyer scenesearch now`. Settings should say the films were fetched back, and searches work without
   re-embedding. Then delete the moved-aside folder only if the author agrees.

No bandwidth ceiling by default (the author's line is 200 Mbps both ways). **Done when** steps 2–4 have been seen
working and the Status line says so.

## 4. Scene search: what comes next (one PR each, merge when CI is green)

From the plan ("Scene search by description: plan", in the author's claude.ai docs):

- **Themed reels:** a search's moments into the reel in one click (`＋ Reel` exists per moment; add "these as a reel",
  like Ask's questions have), and saved searches as Showcase rows.
- **Scene splitting:** consecutive thumbnails whose vectors are far apart mark a cut; use it to start a moment at the
  shot's start rather than 12 s before the thumbnail.
- **Credits by picture:** the end credits are found from the picture lane's darkness today (`ask.credits_at`); white-on-
  black text is easy for the model to recognise ("end credits text on black"), which could catch credits that aren't
  dark, and opening titles.
- Later, not now: thumbnails for the rest of the library (the author said: first the 102 films that have them).

## 5. Seen on the rig: features never tried on the real theatre

Each has a line in the README's Status section saying what was and wasn't checked. Try each with the author present
(they play sound and put things on the projector), and update its Status line with what happened.

- **Guest tour** (Ask › Guest tour): do the cards and captions show on the projector? They are mpv OSD messages
  (`--osd-playing-msg` and `show-text` over the IPC socket). If they don't show, check the author's mpv.conf, uosc and
  any script that hides the OSD. Captions on the laptop screen are useless: films play on the projector.
- **Booth mode** against real CamillaDSP levels.
- **Where was that?** with Spatial-Lab and real sound (start Spatial-Lab from the room page first).
- **Follow this actor** with the real face models on seekthumbs thumbnails: how often a face is found.
- **The ticket wall** on the real play log.
- **A recorded score:** no film has been recorded through CamillaDSP yet (the USB interface was unplugged last time).

## 6. Small known issue (done, 30 Dec)

A film already playing when Foyer started wasn't named in the now-playing bar. Fixed: a file the catalogue can't name
yet is asked about again every few seconds (`Player._named` in `foyer_lib/player.py`).

## 7. castspot: give the face method its own repository

The "Who's on screen" method was split out into its own package, **castspot** (Apache-2.0 code; InsightFace's models
stay research-only and aren't included). It is finished and tested, but the session that wrote it couldn't create
repositories on the author's account. Its files are here: `docs/handover/castspot.bundle` (git, with its first commit)
and `docs/handover/castspot.zip` (the same files without git).

1. Clone the bundle and push it to a new **public** repository:
   ```
   git clone docs/handover/castspot.bundle ~/src/castspot && cd ~/src/castspot
   gh repo create praveenchandrahas/castspot --public --source . --push \
     --description "Name the actors in a film frame by matching faces only against that film's own cast (TMDB), offline, with InsightFace."
   ```
2. Make it findable:
   ```
   gh repo edit praveenchandrahas/castspot --homepage "" \
     --add-topic face-recognition --add-topic actor-recognition --add-topic celebrity-recognition \
     --add-topic movies --add-topic tv-series --add-topic tmdb --add-topic insightface --add-topic arcface \
     --add-topic computer-vision --add-topic home-theater --add-topic mpv --add-topic x-ray \
     --add-topic media-server --add-topic offline --add-topic python --add-topic onnxruntime
   ```
3. Check CI goes green on its first push (GitHub Actions, Python 3.10 and 3.12). Run the real-model tests once on the
   laptop: `pip install -e ".[insightface]"`, then `CASTSPOT_REAL=1 python -m unittest tests.test_real -v`.
4. With a TMDB key, try it on a film the author knows: `castspot find "The Martian" --year 2015`, `castspot prepare
   movie <id>`, `castspot eval movie <id>`, and `castspot who movie <id> <a paused frame>`. Put what happened in its
   README's Status section (numbers, not impressions).
5. Then remove `docs/handover/castspot.*` from Foyer in a PR, and add a line to Foyer's README under "Who's on screen"
   linking to castspot.
6. Later, not now: make Foyer's face helper use castspot instead of its own copy (`tools/faces/`), keeping Foyer's
   behaviour and tests the same.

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

**First, count.** For the 102 films: `.srt` files beside the film (same name, any language suffix), text subtitle
tracks inside (`ffprobe -v error -select_streams s -show_entries stream=codec_name:stream_tags=language,title -of json
FILE`: `subrip`, `ass`, `mov_text` are text; `hdmv_pgs_subtitle`, `dvd_subtitle` are pictures), and films with
neither. Tell the author the three numbers, and record the subtitle codec in Foyer's track reader
(`foyer_lib/probe.py`, `subs[].codec`) so Foyer knows without asking again.

### Part 1: your library's average film
Look (brightness, colourfulness) from the picture lanes, and Tension where a sound lane exists (rendered or recorded
loudness), for every film, each made relative to its own average (z-scores), then averaged across the library with a
spread. Drawn on Insights over Cutting's four acts (quarters: setup, complication, development, climax). Put the result
in the README as numbers: does brightness dip through the middle half and rise in the last quarter, as Cutting found
in about 180 films (Cognitive Research 2016, doi:10.1186/s41235-016-0029-0)?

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
- **Pace:** cosine distance between neighbouring scene-search vectors. **Picture feeling:** each thumbnail's vector
  scored against a few phrases at each end (joyful, warm / grim, frightening), a new op in the scene-search helper.
  **Tension:** z(loudness) + z(darkness) + z(pace).
- **Shapes:** the six of Reagan et al. 2016 (rags to riches, riches to rags, man in a hole, Icarus, Cinderella,
  Oedipus) as templates; the Feeling arc's nearest template by dynamic time warping names it, or "no clear shape"
  when two are close. Until Part 3, the Feeling arc is the picture feeling.
- **Pages:** a shape glyph and the stacked arcs on each film's page (click to play from that point); a Shapes page
  with the library grouped by shape, each group playable as a shelf; "shaped like this" (five nearest films by DTW).

### Part 3: the story, read
1. **Subtitles**, in this order, English first (prefer SDH: they also note sounds): the `.srt` beside the film; a
   text track inside it (`ffmpeg -map 0:s:N -f srt`, overnight, stopped when a film starts; it reads the whole file);
   OpenSubtitles' REST API by TMDB id (free account, 20 downloads a day: **ask the author for the account and API
   key** when you reach this step; setting in `foyer.ini`). Picture-only subtitle tracks are skipped. Keep them in
   `shapes/subs/`.
2. **Wikipedia plot:** TMDB `external_ids` → Wikidata → the English Wikipedia article → its "Plot" section (the
   MediaWiki API; a User-Agent naming Foyer). Kept with the film's shape file.
3. **Screenplays:** for films that have one on IMSDb, Script Slug or Daily Script, found by title and year, and
   accepted only when its dialogue clearly overlaps the film's subtitles (else it's another film or too far a draft).
   For the author's own use: kept on this computer only, never in the `backup_to` copy, never in the repo or tests.
4. **The readers: Gemini's free tier, then Claude Desktop.** Foyer makes a reading packet per film; Gemini reads what
   its free quota allows each day, and a Claude Desktop session reads the rest.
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
- "An evening by shape" as a programme choice; on Insights, the shapes picked by night of the week.
- In mpv, a key (`script-message foyer-shape`, bound in the author's input.conf) that draws the film's arc as an OSD
  overlay on the picture, with a marker for now and the turning points, for about 8 seconds. It must show on the
  projector, in mpv's own picture.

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

1. **Claim:** in Google AI Studio (signed in with the Google account that holds the Google AI plan), claim the
   monthly Google Cloud credits from the Google Developer Program and link them to a Cloud billing account on the
   project the Gemini key belongs to. Check in AI Studio how much the plan gives each month and when the credits
   expire; tell the author. Don't add a card or spend beyond the credits without their say-so: set a budget alert at
   the credit amount on that billing account.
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

## 10. Foyer's GitHub description and topics

The README now opens with what Foyer has become, but the repository's one-line description still calls it "a light,
local browser catalogue", and its topics start with `catalogue`. The session that rewrote the README couldn't change
repository settings. Run:

```
gh repo edit praveenchandrahas/foyer \
  --description "The front of house for a software-defined home theatre: a local film library that picks the right copy, plays it in mpv, finds scenes by description, names who's on screen, and records what every speaker was sent." \
  --remove-topic catalogue \
  --add-topic home-cinema --add-topic camilladsp --add-topic room-correction --add-topic spatial-audio \
  --add-topic semantic-search --add-topic siglip --add-topic face-recognition --add-topic self-hosted
```

Keep it true as features land: when story shapes ship, add `story-arcs` (and mention it in the description if it
fits in one line).

## 11. Three more uses of the scene vectors (the author wants all three)

All three use the scene-search vectors (section 1–2), so build them after scene search works on the real films; the
taste map also uses story shapes (section 8). One PR each, merged when CI is green, tested with the stand-in helper
like scene search, then checked on the real library and written up honestly in the README's Status.

### Shelves by place
- A set of places, each a short description searched across every film's thumbnails: desert, snow and ice, the open
  sea, underwater, space, jungle, forest, mountains, a big city at night, a small town, rain, a palace or castle, a
  battlefield, a spaceship's interior, a courtroom, a moving train. The author can add their own on Settings.
- A film is on a place's shelf when enough of it is there: at least 3 thumbnails (about a minute) above a threshold
  set from real scores, as with Find a scene's `WEAK`. Each film on the shelf shows its best matching moment; the
  shelf plays as a reel of those moments, and can be a Guest tour theme.
- Rows on Showcase (and a few on Home, rotating), each with how many films and minutes it holds. Worked out in the
  background after each round of vectors, never while a film plays.

### A mood for tonight
- A box on Home: "something cosy and rainy", "big, loud and colourful", "quiet and sad". The description is turned
  into a vector like a Find a scene search, and each **film** is scored by how much of it is near that description
  (the mean of its best 5% of thumbnails, so one matching scene doesn't decide it).
- Where the film has them, the score arc ("tense", "warm") and the picture lane (bright, colourful, dark) are folded
  in for the words that ask about them, and the runtime can be limited ("under 2 hours").
- Answers are films, with three thumbnails each that show why. Unwatched films first, with a switch to include
  watched ones. Play, add to My List, or start a programme from an answer.

### A map of your taste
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

**First, a cue parser** (in Foyer, standard library only): for each film's subtitle file, split every line into
dialogue, speaker label (`JOHN:`, `[Man on radio]`), sound cue (`[...]` or `(...)` that isn't a speaker), and music
(`♪` lines, `[music playing]`, `[tense music]`), each with its start and end time. Store them with the film's shape
data; keep the raw text. Cues are English; write the parser for the usual SDH conventions and count, on the 102 films,
how many cues it recognised and how many it left as unknown, and say so in the README.

Then, one PR each (merged when CI is green):

1. **Songs in the film.** `♪` lines that name a song and artist, or quote lyrics under a named song, become the film's
   song list with timestamps, on its page; click to jump. Only what the subtitles name: no guessing, no AcoustID.
2. **An answer key for the sound models.** Use the cues as human-written labels to measure CLAP (section 8, Part 2):
   how often it says "music" where the subtitles say music, "rain" where they say rain, and so on, on the 102 films.
   Set CLAP's thresholds from those numbers and put them in the README. (The cues are incomplete: an unlabelled
   moment isn't silence. Measure precision on labelled moments, not misses on unlabelled ones.)
3. **Find a sound gets a text side.** A search also matches the cues ("thunder" finds `[thunder rumbles]`), merged
   with CLAP's answers and marked by where each came from.
4. **Story shapes:** the cues go to the reader with the dialogue (already the plan); keep them in the packets.
5. **Tension and score arcs, cross-checked:** cues such as `[tense music]`, `[ominous music]`, `[screaming]`,
   `[gunshots]` as a second opinion beside loudness and CLAP's mood. Report agreement; don't overwrite one with the
   other.
6. **A mood for tonight:** cue words count toward a film's match ("cosy and rainy" matches `[rain pattering]` and
   `[fire crackling]`), alongside the thumbnails.
7. **Who's talking:** speaker labels give character names for lines, including voices off screen. Match the names to
   the film's TMDB cast (character to actor) and show, on the film's page, each character's share of the dialogue.
   Later, together with castspot, this can become screen time that includes off-screen voices.
8. **Booth mode's heads-up:** alongside what's coming in the soundtrack, the next cue with a countdown
   (`[helicopter approaching]` in 8 s). Cues only, never dialogue, so it doesn't give lines away.

Not wanted: using cues to find intros or the start of the end credits.

## 13. Roomtone: theater-ctld's speaker layout is wrong

SDHT's `docs/status.md` (item 14) records that theater-ctld's layout puts the ceiling pair at ±135°, while
Omniphony's measured layout (which the author decided on 2026-12-29 is the right one) doesn't. Foyer already draws the
room from Omniphony's file. Fix theater-ctld's layout in Roomtone to match Omniphony's (the author's 5.1.2 preset in
`autocal/layout.py` and the installed layout file), with a test, then close item 14 in SDHT's status page. This is in
Roomtone, which the session that wrote this could only read. Ask the author before changing the installed file, since
autocal reads it at the start of every run.
