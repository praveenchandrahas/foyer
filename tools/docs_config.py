#!/usr/bin/env python3
"""Write the documentation site's settings reference (docs/user/configuration.md) from foyer_lib/config.py: every
setting with its default and the comment beside it, grouped. tests/test_docs.py fails when the page is out of date
or a setting is missing from GROUPS, so run this after adding or changing a setting:

    python3 tools/docs_config.py            # rewrite the page
    python3 tools/docs_config.py --check    # exit 1 if the page would change
"""
import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PY = os.path.join(HERE, "foyer_lib", "config.py")
PAGE = os.path.join(HERE, "docs", "user", "configuration.md")

# (heading, what the group is for, [settings]). Every key of config.DEFAULTS must be in exactly one group.
GROUPS = [
    ("The library", "Where your films are and what counts as one.",
     ["library", "extra", "curated", "skip", "rules", "min_film_mb", "probe", "ffprobe", "seekthumbs_store", "seekthumbs_library"]),
    ("Which copy plays", "How the best version of a film is chosen (see [Finding and playing](playing.md#which-copy-plays)).",
     ["prefer_original_audio", "prefer_imax", "display"]),
    ("The server and the player", "Where Foyer listens, and the player it starts.",
     ["bind", "port", "player", "fullscreen", "ipc_socket", "buffer", "region"]),
    ("Details and artwork", "TMDB, for posters, details and cast.",
     ["tmdb_key", "tmdb_key_from", "cache_mb"]),
    ("Folders and backup", "Where Foyer keeps what it writes, and the optional copy off this disk.",
     ["data_dir", "cache_dir", "shelf_history", "backup_to"]),
    ("When the mount can't read a file", "Other ways to read the same library folder.",
     ["webdav_url", "webdav_from", "rd_token_from"]),
    ("Films you don't have", "Stremio addons, off until set (see [Finding and playing](playing.md#films-you-dont-have)).",
     ["sources", "sources_from", "sources_only"]),
    ("Scenes, reels and shows", "Scenes found for you, the reel, the guest tour, and your own films.",
     ["auto_scenes", "scenebook", "gemini_key", "gemini_key_from", "gemini_model", "scene_search", "reel_scene", "tour_s",
      "intros", "intros_title", "intro_skip", "intro_tests"]),
    ("The theatre's sound", "theater-ctld, scores, the room view and Spatial-Lab.",
     ["rig_url", "rig_token_from", "scores", "room_layout", "room_ft", "seat_from_back_ft", "ear_ft", "lab_url", "lab_cmd"]),
    ("Rendered sound lanes", "orender, for films never shown in the room (see [The room and its sound](sound.md#rendered-sound-lanes)).",
     ["render", "render_top", "render_every", "render_fetches", "orender_dir", "render_bridges"]),
    ("Who's on screen (research only)", "The face helper (see [Asking the library](ask.md#whos-on-screen-research-only)).",
     ["faces", "faces_python", "faces_top", "faces_on_pause"]),
    ("Find a scene", "The scene-search helper (see [Asking the library](ask.md#find-a-scene)).",
     ["scenesearch", "scenesearch_model", "scenesearch_python", "scenesearch_bwlimit"]),
    ("Story shapes and subtitles", "Subtitles, plots, screenplays and the story's reader (see [Story shapes](stories.md)).",
     ["subs", "subs_hours", "opensubtitles_from", "opensubtitles_key", "pdftotext", "shapes_gemini_tier", "shapes_gemini_model"]),
]

HEAD = """# Settings (foyer.ini)

Foyer reads `~/.config/foyer/foyer.ini`, or the file that `FOYER_CONFIG` names. Settings go under `[foyer]`. Only
`library` has to be set; everything else has the default shown here. A value is read as text: paths may start with
`~`, lists are separated by `;` (folders) or `,` (names and patterns), and switches take `yes` or `no`.

```ini
[foyer]
library = /mnt/films
tmdb_key_from = ~/.config/mpv-shelf/shelf.ini
backup_to = gdrive:Foyer backup
```

Change a setting, then `foyer restart`. A commented copy of every setting ships as `foyer.ini.example` (in the
checkout, or `/usr/share/doc/foyer/examples/` from the package).

!!! note "Keys and logins"
    Some settings hold keys or point at files that do (`tmdb_key`, `gemini_key`, `opensubtitles_from`,
    `webdav_url`, `rd_token_from`). Keep those files to yourself (`chmod 600`). With `backup_to` set, `foyer.ini` is copied there too,
    so use a private folder.

"""

TAIL = """
## The [intros] section

Your own short films (the **Intros** section, and what can play before a feature) are grouped into cards by an
optional `[intros]` section: one line per card, `key = Card title | regex`, where the regex picks the files by name.
Files that no line picks are grouped by their title tag.

```ini
[intros]
film1 = SDHT: A File Becomes a Room | film1-intro|sdht-intro
rigtest = SDHT Rig Test | rigtest
```

*This page is generated from `foyer_lib/config.py` by `tools/docs_config.py`.*
"""


def settings():
    """[(key, default, comment)] in the order config.py lists them; a comment is the one beside the key, or the block
    comment just above it when there is none."""
    src = open(CONFIG_PY, encoding="utf-8").read()
    tree = ast.parse(src)
    defaults = next(n.value for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULTS")
    lines = src.splitlines()
    out = []
    for k, v in zip(defaults.keys, defaults.values):
        line = lines[k.lineno - 1]
        m = re.search(r"#\s*(.*)$", line[v.end_col_offset:])
        comment = m.group(1).strip() if m else ""
        if not comment:
            above, j = [], k.lineno - 2
            while j >= 0 and lines[j].strip().startswith("#"):
                above.insert(0, lines[j].strip().lstrip("#").strip())
                j -= 1
            comment = " ".join(above)
        out.append((k.value, v.value, comment))
    return out


def cell(s):
    return s.replace("|", "\\|").replace("\n", " ")


def page():
    rows = {k: (d, c) for k, d, c in settings()}
    grouped = [k for _, _, keys in GROUPS for k in keys]
    missing = [k for k in rows if k not in grouped]
    extra = [k for k in grouped if k not in rows]
    twice = sorted({k for k in grouped if grouped.count(k) > 1})
    if missing or extra or twice:
        raise SystemExit(f"GROUPS is out of step with config.DEFAULTS: missing {missing}, unknown {extra}, twice {twice}")
    parts = [HEAD]
    for title, what, keys in GROUPS:
        parts.append(f"## {title}\n\n{what}\n\n| Setting | Default | What it does |\n|---|---|---|\n")
        for k in keys:
            d, c = rows[k]
            c = cell(c)
            parts.append(f"| `{k}` | {f'`{cell(d)}`' if d else '*(empty)*'} | {(c[:1].upper() + c[1:]) or '&nbsp;'} |\n")
        parts.append("\n")
    parts.append(TAIL)
    return "".join(parts)


def main(argv):
    text = page()
    if "--check" in argv:
        try:
            same = open(PAGE, encoding="utf-8").read() == text
        except OSError:
            same = False
        print("docs/user/configuration.md is up to date" if same else "docs/user/configuration.md is out of date: run python3 tools/docs_config.py")
        return 0 if same else 1
    os.makedirs(os.path.dirname(PAGE), exist_ok=True)
    with open(PAGE, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {os.path.relpath(PAGE, HERE)} ({sum(len(g[2]) for g in GROUPS)} settings)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
