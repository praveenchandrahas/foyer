# Install

=== "Debian package (Ubuntu 24.04)"

    Download `foyer_<version>_all.deb` from [Releases](https://github.com/praveenchandrahas/foyer/releases) (each
    release has a `SHA256SUMS` file to check it against), then:

    ```bash
    sha256sum -c --ignore-missing SHA256SUMS
    sudo apt install ./foyer_*_all.deb
    ```

    This installs:

    | Where | What |
    |---|---|
    | `/usr/bin/foyer` | the command |
    | `/usr/lib/foyer/` | the server, the page, and the helpers' install scripts (`tools/faces`, `tools/scenesearch`, `tools/render`) |
    | `/usr/share/doc/foyer/examples/` | `foyer.ini.example` (every setting, commented) and `scenebook.example.json` |
    | `man foyer` | a short manual page |

    It pulls in `python3` and `ffmpeg`, and recommends `mpv` and `poppler-utils`. The package starts nothing, enables
    no service and writes nothing into your home folder: that happens when you run `foyer` as yourself.

    Releases are **pre-releases** until the author has tried them on a spare machine; try one there first too.

=== "From a checkout"

    ```bash
    git clone https://github.com/praveenchandrahas/foyer.git
    cd foyer
    ln -s "$PWD/foyer" ~/.local/bin/foyer      # so `foyer` works from anywhere
    ```

    You need Python 3.10 or newer and `ffmpeg`. Nothing is installed with pip: the server uses only Python's
    standard library. Update with `git pull`, then `foyer restart`.

## Then

1. **Settings.** Copy the example and set `library` (see [Your first evening](first-evening.md)):

    ```bash
    mkdir -p ~/.config/foyer
    cp /usr/share/doc/foyer/examples/foyer.ini.example ~/.config/foyer/foyer.ini   # or foyer.ini.example from the checkout
    ```

2. **The player.** Foyer starts `mpv-object-audio` by default (`player` in `foyer.ini`). With plain mpv, set
   `player = mpv` and have mpv open the IPC socket Foyer watches. In `~/.config/mpv/mpv.conf`:

    ```ini
    input-ipc-server=/run/user/1000/theater-mpv.sock
    ```

    (Use your own user id, from `id -u`. Or set `ipc_socket` in `foyer.ini` to whatever socket your player already
    opens.) Foyer doesn't add this option itself: it follows *whatever* mpv is on that socket, including a film you
    started yourself.

3. **Keep it running** (optional):

    ```bash
    foyer service        # a systemd user service: starts at login, restarts if it stops
    ```

    `foyer service off` undoes it. Without it, `foyer open` starts the server when needed.

4. **As an app** (optional): in Chrome or Edge, open http://127.0.0.1:8686/ and use the install button at the right of
   the address bar. The app gets its own window and icon, and says "Foyer isn't running" until the server is up.

## Optional helpers

Each is a separate program with its own Python environment under `~/.local/share/foyer`, started when needed and gone
when idle. Install only what you want; the rest of Foyer works without them. With the package, the scripts are under
`/usr/lib/foyer/tools/`; in a checkout, under `tools/`.

| Helper | For | Install | Size |
|---|---|---|---|
| Scene search | [Find a scene](ask.md#find-a-scene), places, moods, the map of your taste, story shapes' feeling | `bash tools/scenesearch/install.sh` (add `"" clip` for the smaller CLIP model) | about 1 GB of packages and 1.4 GB of model |
| Faces (research only) | [Who's on screen](ask.md#whos-on-screen-research-only), [Follow this actor](ask.md#follow-this-actor-research-only) | `bash tools/faces/install.sh` | about 1 GB of packages and 330 MB of models |
| orender | [Rendered sound lanes](sound.md#rendered-sound-lanes) | `bash tools/render/install.sh` | the engine your player already uses, copied out of its release |

Restart Foyer after installing one (`foyer restart`). Faces uses InsightFace's models, which are licensed for
non-commercial research only; leave it uninstalled and the feature isn't there.

**seekthumbs** is a separate project, but many of Foyer's features read the thumbnails it makes: the picture lane,
scene placement, Find a scene, places, Follow this actor. Point Foyer at its store with `seekthumbs_store` (and
`seekthumbs_library`, if the store was built from a different path to the same films); until it is set, those
features have nothing to read.

## Remove it

```bash
foyer service off          # if you set up the service
sudo apt remove foyer      # the package; or delete the checkout
```

Your settings, history and everything Foyer worked out stay in `~/.config/foyer`, `~/.local/share/foyer` and
`~/.cache/foyer`; delete those folders to remove them too. See [Your data](data.md) for what is in each.
