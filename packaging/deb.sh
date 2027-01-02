# shellcheck shell=bash disable=SC2034  # sourced by build-deb.sh, which uses these variables
# Package definition for kit/build-deb.sh (sourced; see Software-Defined-Home-Theatre/packaging/kit).
PKG=foyer
HOMEPAGE=https://github.com/praveenchandrahas/foyer
SECTION=video
SUMMARY="front of house for a home theatre's film library, in the browser"
DESCRIPTION="A local web page for a film library: posters and details from TMDB,
the best copy of each film chosen and played in mpv, scenes, a reel and a
guest tour with captions in the player's own picture, and, with the rest of
the Software-Defined Home Theatre, the room's sound: live meters, blind tests
and a record of what every speaker was sent during a showing.
.
Foyer listens on 127.0.0.1 only. This package does not enable or start any
service and does not write into any home folder; run foyer service to keep it
running for your user. The face and scene-search helpers are optional and
install into your home folder when you run their install scripts."
DEPENDS="python3 (>= 3.10), ffmpeg"
RECOMMENDS="mpv, poppler-utils"
SUGGESTS="mpv-object-audio, seekthumbs, mpv-shelf, roomtone, linux-theater-dsp, spatial-lab, rclone"
PYDIRS="/usr/lib/foyer"

stage() {
  local L=/usr/lib/foyer
  inst 755 foyer "$L/foyer"; pyshebang "$L/foyer"
  instdir foyer_lib "$L/foyer_lib"
  instdir web "$L/web"
  for h in faces scenesearch render; do instdir "tools/$h" "$L/tools/$h"; done
  link ../lib/foyer/foyer /usr/bin/foyer
  inst 644 foyer.ini.example /usr/share/doc/foyer/examples/foyer.ini.example
  inst 644 scenebook.example.json /usr/share/doc/foyer/examples/scenebook.example.json
  manpage foyer "a film library's front of house, in the browser (open, start, stop, status, service, serve, scan, shapes, scenesearch)" \
    "Settings are read from ~/.config/foyer/foyer.ini (or \$FOYER_CONFIG); only library has to be set. Every setting is listed in /usr/share/doc/foyer/examples/foyer.ini.example."
}
