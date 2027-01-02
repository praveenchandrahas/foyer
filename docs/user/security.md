# Security

Foyer is made for one person on one computer. Out of the box nothing on the network can reach it.

## By default

- **It listens on 127.0.0.1 only** (`bind`).
- **A foreign Host header is refused**: a request whose Host isn't a local address on Foyer's port gets 403. That stops
  a web page from reaching Foyer by DNS rebinding.
- **Every change needs `X-Foyer: 1`**: a header a cross-site form can't send. Reading is open; playing, editing
  lists and every other change is refused without it.
- **No framing, no outside scripts**: pages are served with `X-Frame-Options: DENY` and a Content-Security-Policy, so
  another site can't overlay a hidden Play button and the page runs only its own script.
- **Images** are served only from Foyer's own cache, under fixed names.
- **Keys stay on the server**: the Gemini key goes only to Google's API, in a header, and is blanked out of errors;
  theater-ctld's write token is read per action and never sent to the page; the Real-Debrid token is read from its
  file and sent only to Real-Debrid's API; addon links, WebDAV logins and Real-Debrid's signed links never reach the
  page, the player or a command line.

## If you open it to your network

Setting `bind` to a network address lets **anyone on that network** browse, edit your lists and start playback, with
no password. Foyer then listens there and on 127.0.0.1, and its own commands and the player still use 127.0.0.1.

Some things stay with this computer even then, and answer a request from anywhere else with a refusal:

- the bytes of a film relayed for the player (over WebDAV, or an addon's link) or for the renderer (Real-Debrid's link);
- the theatre's sound: the Sound page's status, levels and switches;
- blind tests, which switch the rig and keep a test's order hidden;
- Spatial-Lab's status, start and stop, and the listening game;
- the story's commands (packets, import, a trial reading by Gemini, refusing a subtitle file) and starting the
  scene-search round or its benchmark.

Only open it on a network you trust.

## Files with secrets

Keep the files that hold keys readable only by you (`chmod 600`): `foyer.ini` if it holds keys, the
`opensubtitles_from` file, a `gemini_key_from` file. Foyer writes `streams.json` readable only by you.

## Reporting a problem

Please report a security problem to the author privately rather than in a public issue: open an issue asking for a
private channel, without the details.
