# Finding and playing films

## The pages

| Page | What it holds |
|---|---|
| **Home** | A rotating hero, Continue Watching, Next Up for series, My List, Recently Added, and shelves (genre groups, directors, IMAX expanded, native Atmos and DTS:X, 3D, unwatched and highly rated, under 100 minutes, two [places](shows.md#shelves-by-place) a day). A box for [a mood for tonight](shows.md#a-mood-for-tonight). |
| **Films**, **Series** | Grids with filters (shelf, decade, picture including **Expanded aspect**, sound, language, rating, watched), sorting and three poster sizes; seasons and episodes with stills. |
| **Showcase** | Demo reels, movie scenes, reference picks, [your reel](shows.md#the-reel), places, themes, test signals, music and concerts. |
| **3D**, **Intros**, **My List** | 3D versions and demos; your own short films; your watchlist. |
| **Sound**, **Ask**, **Tickets**, **Insights** | [The rig](sound.md), [asking the library](ask.md), [every showing](sound.md#the-ticket-wall), and your library and watching drawn. |
| **Discover** | Trending, new, popular and top-rated films and series from TMDB, when [addons](#films-you-dont-have) are set. |

## Search

Search works across everything as you type. Spaces and punctuation don't matter (`spiderman`), initials work (`lotr`),
and near spellings are offered when nothing matches (`interstelar`). Words match titles, cast, directors, genres,
collections and scene names. Narrow with:

| Filter | Example |
|---|---|
| Year or range | `year:2010-2019` |
| Rating at least | `rating:8` |
| Director, actor | `dir:nolan`, `actor:"tom hardy"` |
| Genre, language | `genre:sci`, `lang:te` |
| Running time | `runtime:<100` |
| Collection | `in:"Reference Scenes"` |
| Only scenes | `is:scene` |
| Flags | `atmos`, `dtsx`, `dv`, `imax`, `expanded`, `4k`, `3d`, `remux`, `unwatched` |

Results come in order: your films and series, then ones you don't have (with addons set), then scenes, then intros
and showcase clips.

## A title's page

Details (cast with photos, crew, collection, where else the title sits in your folders), every version with the reason
the top one won, each version's audio tracks, the film's [scenes](shows.md#scenes) and chapters, reference clips from
your demo folders, and similar titles. A wrong TMDB match is fixed from here. A film's page also has its
[Score](sound.md#the-score-on-a-films-page), its **Last showing** [receipt](sound.md#scores-and-receipts),
**Programme** ([an evening](shows.md#a-programme-for-the-evening)), its [Shape](stories.md), and with the face helper
installed, **✦ Build in-scene** ([who's on screen](ask.md#whos-on-screen-research-only)).

## Starting a film

A card at the bottom says what Foyer is doing: checking the file, switching to WebDAV or another copy, starting the
player, loading at the scene's time, buffering. Films start once 5 seconds are in hand (`buffer`; `0` starts at once).
The card says *Playing* only once the player reports it, and says why when it can't. The player opens full screen
(`fullscreen = no` leaves it in a window).

The **now-playing bar** follows whatever mpv plays, even a film started outside Foyer: pause, seek, chapters, volume,
audio and subtitle tracks, stop, **Mark scene**, **Booth** and, with the face helper, **Who's on screen**.

## Which copy plays

Size isn't quality: a release with an added Atmos remix can be bigger than the disc it came from. Foyer reads every
release's tracks once and ranks them:

1. **Your choice.** A version (and track) you made the default on the title page.
2. **Playable.** A release that can't be read sinks to the bottom.
3. **The original sound, in the film's language.** A track labelled original wins. Otherwise, the track the plain
   disc remuxes agree on. An object mix (Atmos, DTS:X) that appears only in "hybrid" releases counts as added. So a
   film whose disc is DTS-HD MA 5.1 plays that track (Foyer passes the right `--aid`), and a film mixed in Atmos plays
   its Atmos.
4. **Picture.** Resolution, then IMAX expanded aspect (`prefer_imax`), then remux over encode, Dolby Vision, HDR10+,
   HDR. A file under half the film's running time (a prologue) never wins.
5. **Bitrate**, as the tie-break.

The title page lists every version, best first, with the reason the top one won (for example *Original audio:
DTS-HD MA 5.1 (labelled original) · 4K remux Dolby Vision IMAX*) and flags the added mixes. Turn the rule about the
original sound off with `prefer_original_audio = no`.

## Resume and watched

- **Resume** goes on in the copy you were watching, even if another now ranks higher. If that copy can't be read, or
  you made another the default, the new one starts at the same moment, found by matching thumbnails (or by running
  time, which is only close when the cuts differ).
- **Watched, and where you stopped, belong to the film, not the file.** Replace a copy with a better one and the film
  stays watched, or stays in Continue Watching at the same moment.
- With [mpv-shelf](https://github.com/praveenchandrahas/mpv-shelf) installed, the two share the history: the newest
  position wins.

## When a file can't be read

**Before the player starts**, Foyer checks the file. With `webdav_url` (or `webdav_from`, a seekthumbs config that
holds the address) set to the WebDAV address of the same folder, a file the mount refuses, or that gives nothing
within 10 seconds, plays over WebDAV instead, with the same resume point. The player opens an address on Foyer, so
your login never reaches the player or its log. If WebDAV doesn't have it either, another readable copy plays.

**When a film stops arriving midway**, Foyer says so on the page and in the player, and offers to go on from another
copy at the same moment: press ++f8++ in the player. It tries the same file over WebDAV first, then copies of the same
cut, then the rest.

A title none of whose copies can be read is marked *Can't be read*, kept off Home, and tried again every day.

## Films you don't have

Off until you set `sources` (addon addresses) or `sources_from` (the Chrome profile Stremio's web app runs in). Search
then also lists films and series from TMDB that aren't in your library. Pick one and Foyer asks your Stremio addons
for copies: **Play** starts one from the addon's link, **Add** only asks for it (with a debrid addon, either puts the
file on your account, and it joins the library once the mount shows it).

- Foyer comes with no addons and recommends none. Use ones you are allowed to use, for what you are allowed to watch.
- Addon addresses and links can hold account keys. They never reach the page or the player.
- What is sent: your search words to TMDB and Cinemeta, and the IMDb id (with season and episode) to your addons.

## 3D and intros

- A film with a 3D version shows one card with **Play in 3D**. 3D always plays from the mount, in
  `mpv-object-audio-3d` when it is installed.
- **Intros** are your own short films, from the folders in `intros`. One can play before a feature: none, a chosen
  one, or a different one each time. With `display = hdr`, an intro made in both an SDR and an HDR10 grade plays the
  HDR one.
