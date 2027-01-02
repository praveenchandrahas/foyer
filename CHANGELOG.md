# Changelog

## [0.1.0] - 2027-01-02

First pre-release, and the first as a Debian package. Experimental: built for one theatre (the author's) and run there daily since 22 Dec 2026, but never installed on another machine, with another library or another player set-up. The README's Status section says, feature by feature, what was tested with stand-ins and what has run on the rig.

- The package installs Foyer under `/usr/lib/foyer` with a `foyer` command. It starts nothing and writes nothing into any home folder: `foyer service` sets up the per-user service, and the optional helpers (`tools/faces`, `tools/scenesearch`, `tools/render`) install into `~/.local/share/foyer` when you run them.
- The catalogue: the library scanned into films and series, details from TMDB, the best copy chosen (the original mix first, lossless first), played in mpv-object-audio, with Continue Watching shared with mpv-shelf.
- Scenes, a reel, an evening programme and a guest tour, each played in one run of the player, with cards and captions in mpv's own picture. On the rig: the tour works (2 Jan 2027).
- The theatre's sound through theater-ctld: the Sound page, Booth mode and its Next sound heads-up (both used on the rig), blind tests (not run on the rig).
- Scores: what each speaker was sent during a showing, recorded from theater-ctld's levels; rendered sound lanes from orender for films never shown; Ask the library, Where was that?, Find a scene, Find a sound, Follow this actor (research only).
- Story shapes: the pictures' feeling, the dialogue read by Claude or Gemini, and the shape drawn on the picture with the `k` key (seen on the projector, 2 Jan 2027).
- Fixed just before this release: the shape overlay vanished as soon as it was drawn (mpv drops a client's overlays when it disconnects); films whose WebDAV copy answers 503 are rendered through the library's mount.
- Untested: any machine but the author's laptop, Ubuntu releases other than 24.04, a library not on a debrid mount, a player other than mpv-object-audio, the face and scene-search helpers on a clean install.
