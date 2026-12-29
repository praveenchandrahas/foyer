# Handover: what's left to do

For a Claude session on the author's laptop (Claude Desktop, with a shell, the internet and the rclone Google Drive). Read
`CLAUDE.md` first for how this repo is worked on. Work through the sections in order; each says how to tell it's done.
Ask the author only where a section says to.

Everything below was written and tested on a machine that couldn't download models or reach Google Drive. Every
feature from 29 Dec is tested with stand-ins only; this laptop is where it meets the real things.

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

## 6. Small known issue

When Foyer starts while mpv is already playing a film, the now-playing bar doesn't name it: the player looks a file up
once, at first sight. Fix in `foyer_lib/player.py`, with a test.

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

## 8. Story shapes: wait for the author

The plan "The shape of every film" is in the author's claude.ai docs, with open questions. Don't build it until they've
answered them. One thing worth finding out now, since it decides the plan: how many of the 102 films have subtitles as
text. Count the `.srt` files beside the films (same name, any language suffix), and the text subtitle tracks inside
the files (`ffprobe -v error -select_streams s -show_entries stream=codec_name:stream_tags=language,title -of json
FILE`: `subrip`, `ass` and `mov_text` are text; `hdmv_pgs_subtitle` and `dvd_subtitle` are pictures). Also count the
films with an audio description track (Foyer's track reader already marks them `descriptive`). Report the three counts
to the author.
