# Conventions

## Code

- **Server: Python 3.10+, standard library only.** If a feature needs numpy, torch or a model, it is a
  [helper](jobs.md#helpers) with its own environment.
- **Page: plain JavaScript and CSS**, no framework, no build, no CDN, no web fonts. The Content-Security-Policy forbids
  inline handlers and outside scripts: attach listeners in `app.js`.
- **Every change is a POST with `X-Foyer: 1`.** Anything that acts on this computer (the rig, local programs, relays)
  checks `self.local()`.
- **Docstrings explain why.** Each module opens with what it is for and the reasoning behind its choices, and a
  constant carries a comment saying what it means.
- **Say what wasn't measured.** A value that couldn't be read is shown as *not measured*, with the reason, never as
  zero. A feature that lacks its inputs says which.
- **Never write to the films, never enter the audio path.** The rig changes only through theater-ctld's actions, and
  Foyer never answers its confirmation questions for the user.
- **A film playing comes first**: see the [job rules](jobs.md#the-rules).

## Words

The page, the docs and the messages use plain, short sentences a film lover understands: *the copy*, *the room*,
*what the speakers were sent*. A technical word is explained where it first appears.

## Commits and pull requests

- A title that is a sentence saying what changed, a body saying **why**, and a `Co-Authored-By:` trailer naming the
  model when an AI assistant wrote it.
- One pull request per piece of work. Merge it (rebase merge) when CI is green.
- Each change updates the README's **Status** (what was tested, with which stand-ins, and what ran on the rig) and the
  pages of this site it touches. A change to `config.py` regenerates `docs/user/configuration.md`
  (`python3 tools/docs_config.py`); the tests fail until it does.

## Screenshots

Only from the demo library (`tools/demo.py`, `tools/screenshots.py`), never from a real library: the demo's titles,
people, posters and measurements are fictional.
