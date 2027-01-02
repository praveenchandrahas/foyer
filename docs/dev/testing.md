# Testing

```bash
bash tests/run.sh              # every unit test; TAIL=200 shows more of the output
bash tests/smoke.sh            # the whole server on the made-up demo library (needs Pillow and the demo's fonts)
node --check web/app.js && node tests/match.test.js
```

## What is tested, and how

- **Unit tests** (`tests/test_*.py`, `unittest`, about 460 of them) run without network, without a library and
  without numpy. They are run with `-W error::ResourceWarning`, so a socket or file left open fails the test.
- **External programs are stood in for**, never called: theater-ctld and mpv by small socket and HTTP servers inside
  the tests, the helpers by `tests/fake_faces_helper.py` and `tests/fake_scenesearch_helper.py` (same protocol, no
  models), rclone by `tests/fake_rclone.py`, ffmpeg and orender by fakes of their pipes and output.
- **The smoke test** (`tests/smoke.sh`) builds the demo library, serves it on a spare port, and checks the pages, the
  API and the write guard end to end.
- **The settings reference** is checked by `tests/test_docs.py`: every setting is in exactly one group and has a
  comment, and `docs/user/configuration.md` is what `tools/docs_config.py` writes. After changing `config.py`, run
  `python3 tools/docs_config.py`.

## CI

`.github/workflows/ci.yml` runs on every push and pull request:

| Job | Runs |
|---|---|
| `test` (Python 3.10 and 3.12) | compile, unit tests, JavaScript parses, the smoke test |
| `package` | the SDHT packaging kit: shellcheck, the tests on the system Python, the `.deb` built and linted by lintian, then installed in a clean `ubuntu:24.04`, smoke-tested (`scripts/ci-smoke.sh`), removed and purged |

`docs.yml` builds this site with `mkdocs build --strict` and publishes it from `main`.

Green means the code works on a clean Ubuntu with fictional files. It says **nothing** about a real library, TMDB or
playback in a real player. That is why the README's
[Status](https://github.com/praveenchandrahas/foyer#status) says, feature by feature, what ran on the real rig.

## Writing a test

- Put it in the feature's test file, or a new `tests/test_<feature>.py`.
- Use a temporary data folder and a config built in the test; never `~/.local/share/foyer`.
- Stand in for the outside world at its edge (the socket, the HTTP server, the program), so the real parsing and
  protocol code runs.
- For anything the page does, test through the real handler (see `tests/test_server.py`), including the refusals.
- When a bug is fixed, add the test that would have caught it, named for what must hold
  (`test_an_overlay_lives_as_long_as_its_connection`).

## Checking on the real thing

Some things only a person in the room can check: what the projector shows, what the speakers play. Write down what
was checked, when, and what was seen, in the README's Status, and never claim a check that didn't happen.
