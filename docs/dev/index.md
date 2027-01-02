# Developing Foyer

Foyer is one Python process using only the standard library, a page of plain JavaScript and CSS, and a few optional
helpers that live in their own environments. There is no build step: edit, restart, reload.

## Get it running in five minutes

```bash
git clone https://github.com/praveenchandrahas/foyer && cd foyer
python3 -m pip install --user pillow        # only for the demo library
python3 tools/demo.py                        # a made-up library in ~/.cache/foyer-demo
FOYER_CONFIG=~/.cache/foyer-demo/foyer.ini ./foyer serve
# open http://127.0.0.1:8687/
bash tests/run.sh                            # every unit test, no network
```

The demo's files are fictional and take no disk space, so nothing plays, but every page draws. Work on the demo, not
on a real running instance: screenshots and tests must never show someone's library.

## Where to read next

| To… | Read |
|---|---|
| understand the moving parts and how a request flows | [How it is built](architecture.md) |
| know everything Foyer reads and may change outside itself | [What it reads and changes](connections.md) |
| find the module that does something | [Code map](code-map.md) |
| call or add an endpoint | [HTTP API](api.md) |
| drive the player, add a key, draw on the projector | [Talking to mpv](mpv.md) |
| add a background job or a heavy helper | [Background jobs and helpers](jobs.md) |
| write and run tests | [Testing](testing.md) |
| match the house style | [Conventions](conventions.md) |
| cut a release or change the .deb | [Packaging and releases](releasing.md) |

## Ground rules

- **Standard library only** in the server. Anything heavy (numpy, torch, models) is a [helper](jobs.md#helpers).
- **Never write to the films.** Foyer reads the library; it writes only its data and cache folders.
- **Never in the audio path.** The rig is changed only through theater-ctld's own actions.
- **What viewers see goes on the projector**, in mpv's own picture, not only on the laptop.
- **The README's Status section stays honest**: what was tested, with which stand-ins, and what ran on the real rig.
