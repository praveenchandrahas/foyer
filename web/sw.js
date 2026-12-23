// Foyer's service worker: makes Foyer installable as an app, and keeps the page itself (not your library data) so the
// window still opens with a "Foyer isn't running" message when the server is stopped. Library data, posters, thumbnails
// and playback always go to the server.
const SHELL = "foyer-shell-v2";
const FILES = ["/", "/app.css", "/match.js", "/app.js", "/icon.svg", "/manifest.webmanifest", "/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  const shell = e.request.mode === "navigate" ? "/" : u.pathname;
  if (!FILES.includes(shell)) return;               // the API, images and thumbnails: straight to the server
  // the page itself: always the server's current copy, the saved one only when the server isn't answering
  e.respondWith(fetch(e.request).then((r) => {
    if (r.ok) { const copy = r.clone(); caches.open(SHELL).then((c) => c.put(shell, copy)); }
    return r;
  }).catch(() => caches.match(shell)));
});
