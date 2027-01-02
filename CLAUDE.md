# Working on Foyer

**Start here:** `docs/HANDOVER.md` lists what's left to do, in order, and how to tell each part is done.

## The author's standing instructions

- Open a pull request for each piece of work and **merge it when CI is green** (rebase merge). Don't stop at the PR.
- Make your own design decisions; ask only where a choice can't be undone or the handover says to ask.
- Films play on the projector. Anything viewers should see during playback (captions, cards) goes in mpv's own
  picture (OSD), never only on the laptop screen or Foyer's page.
- The real film library comes first; demos (Movie-as-Code reels) are secondary.
- No phone remote, and the phone layout doesn't matter.
- The rig: BenQ W1070 projector (good with bright, colourful Rec.709 scenes; weak in dark ones), 5.1.2 speakers,
  CamillaDSP, theater-ctld, Omniphony, Spatial-Lab, films streamed from a debrid mount, Google Drive mounted with
  rclone (own API key, plenty of space, shares the 200 Mbps line with the stream).

## How the code is kept

- Server: Python 3.10+, standard library only (`foyer`, `foyer_lib/`). Anything heavy (models, numpy, torch) lives in a
  helper with its own virtual environment under `tools/`, started on demand, spoken to in JSON lines, leaving when idle.
- Page: plain JS and CSS (`web/`). The Content-Security-Policy forbids inline handlers and outside scripts.
- Every request that changes something needs the `X-Foyer: 1` header; things that act on this computer are
  `self.local()` only.
- Tests: `python3 -W error::ResourceWarning -m unittest discover -s tests -p 'test_*.py'` (or `bash tests/run.sh`).
  External programs (theater-ctld, mpv, the helpers, rclone) are stood in for; see `tests/fake_*`. `tests/smoke.sh`
  runs the catalogue on a made-up library. CI (GitHub Actions) runs both on Python 3.10 and 3.12, without numpy.
- The documentation site (`docs/`, MkDocs, published from `main` by `.github/workflows/docs.yml`) has a user part and a
  developer part, written from the code. Update the pages a change touches in the same PR; `mkdocs build --strict` must
  pass. `docs/HANDOVER.md` is not published.
- The README is the manual. Its **Status** section says plainly what was tested, with what stand-ins, and what has run
  on the rig; keep it honest and update it with each change.
- Commits: a sentence as the title, a body saying why, and a `Co-Authored-By:` trailer naming the model.
