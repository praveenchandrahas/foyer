/* Foyer — the page. Plain JavaScript, no build step. Everything the library holds arrives once (/api/library, ~100 KB
   gzipped); browsing, filtering and search happen here, instantly. Title pages ask the server for the full record. */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const view = $("#view");

const S = { items: [], byId: new Map(), version: -1, settings: {}, heroTimer: null, heroOrder: null, posterSize: localStorage.foyerSize || "m",
            detailCache: new Map(), now: { playing: false } };
const SIZES = { s: "160px", m: "200px", l: "250px" };
document.documentElement.style.setProperty("--poster", SIZES[S.posterSize] || SIZES.m);

const SHELVES = ["Sci-Fi & Space", "Action & Thriller", "Superheroes & Comic", "Fantasy & Adventure", "Drama & History", "Horror & Suspense",
                 "Animation & Family", "Indian Cinema", "Documentary", "Concerts & Documentaries"];
const LANGS = { en: "English", te: "Telugu", hi: "Hindi", ta: "Tamil", ml: "Malayalam", kn: "Kannada", ja: "Japanese", ko: "Korean", fr: "French",
                de: "German", es: "Spanish", it: "Italian", zh: "Chinese", cn: "Cantonese", ru: "Russian", sv: "Swedish", da: "Danish", no: "Norwegian" };

// ---------------------------------------------------------------- server
async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Foyer": "1" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
async function loadLibrary() {
  const j = await api("/api/library");
  S.items = j.items; S.version = j.version; S.settings = j.settings || {}; S.labels = j.labels || {};
  $("#nav-discover").hidden = !S.labels.find;
  $("#nav-sound").hidden = !S.labels.sound;
  S.byId = new Map(S.items.map((s) => [s.id, s]));
  S.scenes = (j.scenes || []).filter((x) => S.byId.has(x.tid));
  S.reel = j.reel || [];                               // scenes and clips to play one after another, in order
  S.inReel = new Set(S.reel.map((i) => `${i.t}:${i.s || ""}`));
  S.scenesBy = new Map();
  for (const x of S.scenes) { if (!S.scenesBy.has(x.tid)) S.scenesBy.set(x.tid, []); S.scenesBy.get(x.tid).push(x); }
  S.hay = new Map();
}
function toast(msg, ms = 2600) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("on");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("on"), ms);
}

// a longer job: its name, the stage it is at, how far along, and the seconds so far. One at a time; a newer one takes the card
let act = null;
function activity(title, say = "") {
  if (act) act.end();
  const box = $("#act"), t0 = Date.now(), me = { key: null };
  const secs = () => { const n = Math.floor((Date.now() - t0) / 1000); $("#act-time").textContent = n >= 2 ? `${n} s` : ""; };
  const mine = () => act === me;
  me.busy = true;
  me.say = (text, part, note) => { if (!mine()) return; $("#act-say").textContent = text; $("#act-note").textContent = note || "";
    if (part != null) $("#act-fill").style.width = `${Math.round(part * 100)}%`; };
  me.end = () => { if (!mine()) return; clearInterval(me.tick); clearTimeout(me.gone); box.hidden = true; document.body.classList.remove("acting"); act = null; };
  const finish = (cls, text, note, ms) => { if (!mine()) return; me.busy = false; clearInterval(me.tick); box.className = `act ${cls}`; me.say(text, 1, note); me.gone = setTimeout(me.end, ms); };
  me.done = (text, note) => finish("good", text, note, note ? 9000 : 4500);
  me.fail = (text) => { if (act) finish("bad", text, "", 15000); else toast(`${title}: ${text}`, 9000); };      // hidden meanwhile: a failure still shows
  act = me; box.className = "act busy"; box.hidden = false; document.body.classList.add("acting");
  $("#act-title").textContent = title; $("#act-fill").style.width = "0"; secs(); me.tick = setInterval(secs, 500); me.say(say, 0.03);
  return me;
}
$("#act-x").addEventListener("click", () => act?.end());
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
// ask the server to play something (`send` makes the request), and show each stage until the film is on
async function follow(title, first, key, send) {
  if (act?.busy && act.key === key) { act.say("Already on it: this one is starting"); return; }
  const a = activity(title, first), job = `${Date.now()}-${Math.random()}`; a.key = key;
  let failed = null, seen = false;
  send(job).catch((e) => { failed = e.message; });
  for (const end = Date.now() + 5 * 60e3; Date.now() < end; await sleep(350)) {
    if (failed) { a.fail(failed); return; }
    if (act !== a && act) return;                       // something newer took the card (hiding it doesn't stop the start)
    const p = await api(`/api/progress?job=${encodeURIComponent(job)}`).catch(() => null);
    if (!p) continue;
    if (p.state === "other") { if (seen) { a.end(); return; } continue; }
    seen = true;
    if (p.state === "failed") { a.fail(p.say || "It couldn't be played"); return; }
    if (p.state === "playing" || p.state === "intro") { a.done(p.say, p.note); pollNow(); return; }
    a.say(p.say, p.part, p.note);
  }
  a.fail("The film still hasn't started. Try another version, or see: foyer logs");
}
// anything that fails without its own message still says so
window.addEventListener("unhandledrejection", (e) => toast(`That didn't work: ${e.reason?.message || e.reason}`, 6000));

// ---------------------------------------------------------------- images and small helpers
const img = (p, size = "w342") => (p ? `/img/${size}${p}` : null);
const thumb = (s) => (s.th ? `/thumb/${s.th}.jpg` : null);
function hueOf(str) { let h = 0; for (const c of str || "") h = (h * 31 + c.charCodeAt(0)) >>> 0; return h % 360; }
function ph(s, label) {
  const h = hueOf(s.t); const sub = s.y || s.br || s.fm || "";
  return `<div class="ph" style="--ph1:hsl(${h} 32% 22%);--ph2:hsl(${(h + 40) % 360} 30% 8%)">${esc(label || s.t)}${sub ? `<small>${esc(sub)}</small>` : ""}</div>`;
}
// a frame grabbed from the file can fail (an unreadable link); then fall back to the artwork TMDB has, else to the placeholder
// (the page allows no script inside its markup, so the two listeners below do what onload/onerror attributes would)
const imgTag = (src, alt = "", fb = null) => (src ? `<img data-art loading="lazy" decoding="async" src="${esc(src)}" alt="${esc(alt)}"${fb && fb !== src ? ` data-fb="${esc(fb)}"` : ""}>` : (fb ? imgTag(fb, alt) : ""));
document.addEventListener("load", (e) => { if (e.target.matches?.("img[data-art]")) e.target.classList.add("ok"); }, true);
document.addEventListener("error", (e) => { const i = e.target; if (!i.matches?.("img[data-art]")) return;
  if (i.dataset.fb) { i.src = i.dataset.fb; i.removeAttribute("data-fb"); } else i.remove(); }, true);
function fmtTime(sec) {
  sec = Math.max(0, Math.round(sec || 0)); const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
const fmtRun = (m) => (m ? (m >= 60 ? `${Math.floor(m / 60)}h ${m % 60 ? (m % 60) + "m" : ""}`.trim() : `${m}m`) : "");
const fmtSize = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : Math.round(b / 1e6) + " MB");
const PLAY = `<svg viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z"/></svg>`;
const PLUS = `<svg viewBox="0 0 24 24"><path d="M11 5h2v6h6v2h-6v6h-2v-6H5v-2h6z"/></svg>`;
const CHECK = `<svg viewBox="0 0 24 24"><path d="M9.5 16.2 5.3 12l-1.4 1.4 5.6 5.6L20.1 8.4 18.7 7z"/></svg>`;
const INFO = `<svg viewBox="0 0 24 24"><path d="M11 10h2v7h-2zm0-3h2v2h-2zm1-5a10 10 0 1 1 0 20 10 10 0 0 1 0-20Zm0 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Z"/></svg>`;

function badgesOf(s, max = 6) {
  const q = s.q || {}; const out = [];
  if (q.res === "4K") out.push(`<span class="badge">4K</span>`);
  if (q.hdr === "DV") out.push(`<span class="badge dv">DOLBY VISION</span>`); else if (q.hdr) out.push(`<span class="badge">${esc(q.hdr)}</span>`);
  if (q.imax) out.push(`<span class="badge gold">IMAX</span>`);
  else if (q.tall) out.push(`<span class="badge gold" title="Taller than scope — fills most or all of a 16:9 screen">EXPANDED</span>`);
  if (q.obj) out.push(`<span class="badge obj">${esc(q.obj.toUpperCase())}</span>`);
  if (q.a && !q.obj) out.push(`<span class="badge gold" title="Original audio">${esc(q.a)}</span>`);
  if (q.d3) out.push(`<span class="badge d3">3D</span>`);
  return out.slice(0, max).join("");
}
const DEAD = `<span class="badge warn" title="No copy could be read. Foyer tries again every day.">CAN'T BE READ</span>`;
function cardTags(s) {
  const q = s.q || {}; const t = [];
  if (q.res === "4K") t.push("4K");
  if (q.hdr === "DV") t.push("DV");
  if (q.obj) t.push(q.obj);
  if (q.imax) t.push("IMAX");
  if (q.d3) t.push("3D");
  return t.slice(0, 3).map((x) => `<span class="badge">${esc(x)}</span>`).join("");
}
function subLine(s) {
  if (s.k === "show") return [s.y, s.ns ? `${s.ns} season${s.ns > 1 ? "s" : ""}` : "", s.r ? `★ ${s.r}` : ""].filter(Boolean).join(" · ");
  if (s.k === "clip") return s.fm ? `${s.fm}${s.fy ? " (" + s.fy + ")" : ""}` : "";
  if (["demo", "music", "test"].includes(s.k)) return [s.br, s.rt ? fmtRun(s.rt) : ""].filter(Boolean).join(" · ");
  if (s.k === "intro") return s.tg || S.labels.intros || "Intro";
  return [s.y, s.rt ? fmtRun(s.rt) : "", s.r ? `★ ${s.r}` : ""].filter(Boolean).join(" · ");
}

// ---------------------------------------------------------------- cards
const REEL_KINDS = ["demo", "clip", "music", "test", "intro"];          // what goes into a reel whole; of a film, its scenes do
function reelBtn(tid, sid) {
  const on = S.inReel.has(`${tid}:${sid || ""}`);
  return `<button class="reel-add${on ? " on" : ""}" data-reel="${tid}"${sid ? ` data-sid="${sid}"` : ""} title="${on ? "In your reel. Press to take it out" : "Add to your reel"}">${on ? "✓ Reel" : "＋ Reel"}</button>`;
}
function posterCard(s) {
  const src = img(s.p) || thumb(s);
  const prog = s.pr ? `<div class="prog"><i style="width:${Math.round(s.pr * 100)}%"></i></div>` : "";
  const corner = s.dead ? "" : s.w ? `<div class="corner w" title="Watched">✓</div>` : s.wl ? `<div class="corner" title="In My List">＋</div>` : "";
  return `<div class="card${s.dead ? " dead" : ""}" data-id="${s.id}" tabindex="0">
    <div class="art">${ph(s)}${imgTag(src, s.t)}<div class="tags">${s.dead ? DEAD : cardTags(s)}</div>${corner}${prog}
      <div class="hover-play"><span class="play-orb" data-play="${s.id}" title="Play">${PLAY}</span></div></div>
    <div class="cap"><div class="t">${esc(s.t)}</div><div class="s">${esc(subLine(s))}</div></div></div>`;
}
function wideCard(s, opt = {}) {
  const src = opt.poster ? null : (s.k === "clip" ? (thumb(s) || img(s.b, "w780")) : (img(s.b, "w780") || thumb(s) || img(s.p, "w780")));
  const fb = s.k === "clip" ? img(s.b, "w780") : null;
  const pr = opt.progress ?? s.pr;
  const prog = pr ? `<div class="prog"><i style="width:${Math.round(pr * 100)}%"></i></div>` : "";
  const title = opt.title || s.t;
  const sub = opt.sub ?? subLine(s);
  const fmt = opt.fmt ?? s.fmt ?? "";
  const big = opt.feature ? " feature" : "";
  return `<div class="card wide${big}${s.dead ? " dead" : ""}" data-id="${s.id}" tabindex="0">
    <div class="art">${ph(s, title)}${imgTag(src, title, fb)}<div class="tags">${s.dead ? DEAD : opt.tags ?? cardTags(s)}</div>${s.w ? `<div class="corner w">✓</div>` : ""}${REEL_KINDS.includes(s.k) ? reelBtn(s.id) : ""}
      ${fmt ? `<div class="fmt">${esc(fmt)}</div>` : ""}${prog}
      <div class="hover-play"><span class="play-orb" data-play="${s.id}"${opt.playArgs ? ` data-args='${esc(JSON.stringify(opt.playArgs))}'` : ""}>${PLAY}</span></div></div>
    <div class="cap"><div class="t">${esc(title)}</div><div class="s">${esc(sub)}</div></div></div>`;
}
function sceneCard(x, opt = {}) {
  const s = S.byId.get(x.tid) || { t: "", id: x.tid };
  const args = { release: x.release, at: x.pos, label: x.name };
  const go = `data-play="${s.id}" data-args='${esc(JSON.stringify(args))}'`;      // the picture plays the scene; its caption opens the film, or plays too on the film's own page
  const p3d = s.is3d ? `<button class="play-3d-pill" data-play="${s.id}" data-args='${esc(JSON.stringify({ mode: "3d", at: x.pos, label: x.name }))}' title="Jump to this scene in 3D">▶ 3D</button>` : "";
  return `<div class="card wide scene" data-id="${s.id}"${opt.film === false ? " " + go : ""} tabindex="0">
    <div class="art" ${go} title="Play this scene">${ph(s, x.name)}${imgTag(`/thumb/${x.release}-${Math.floor(x.pos)}.jpg`, x.name, img(s.b, "w780"))}
      <div class="tags"><span class="badge gold">${fmtTime(x.pos)}</span>${x.same ? "" : `<span class="badge warn" title="Set on a version that's gone; times can differ between versions">OTHER VERSION</span>`}</div>
      ${p3d}
      ${opt.edit ? `<button class="scene-edit" data-scene="${x.sid}" data-tid="${x.tid}" title="Rename, move or delete">✎</button>` : ""}${reelBtn(x.tid, x.sid)}
      <div class="hover-play"><span class="play-orb">${PLAY}</span></div></div>
    <div class="cap"><div class="t">${esc(x.name)}</div><div class="s">${esc(sceneWhere(x, s, opt.film === false))}</div></div></div>`;
}
function sceneWhere(x, s, short) {
  const ep = x.season != null ? `S${x.season} E${x.episode}${x.epname ? " · " + x.epname : ""}` : "";
  if (short) return ep ? `${ep} · ${fmtTime(x.pos)}` : fmtTime(x.pos);
  return ep ? `${s.t} · ${ep}` : `${s.t}${s.y ? " (" + s.y + ")" : ""}`;
}
function parseTime(str) {
  const p = String(str).trim().split(":").map(Number);
  if (!p.length || p.some((n) => isNaN(n))) return null;
  return p.reduce((a, n) => a * 60 + n, 0);
}
function collCard(name, members, href) {
  const posters = members.filter((m) => m.p).slice(0, 4).map((m) => `<img loading="lazy" src="${esc(img(m.p))}" alt="">`).join("");
  return `<a class="coll" href="${href}"><div class="stack">${posters}</div><div class="ct"><b>${esc(name)}</b><span>${members.length} title${members.length > 1 ? "s" : ""}</span></div></a>`;
}
function row(title, items, render = posterCard, opt = {}) {
  if (!items.length) return "";
  return `<section class="row"><div class="row-head"><h2>${esc(title)}</h2>${opt.why ? `<span class="why">${esc(opt.why)}</span>` : ""}
    ${opt.more ? `<a class="more" href="${opt.more}">See all ›</a>` : ""}</div>
    <div class="rail-wrap"><button class="rail-btn l" aria-label="Scroll left">‹</button><div class="rail">${items.map(render).join("")}</div>
    <button class="rail-btn r" aria-label="Scroll right">›</button></div></section>`;
}

// ---------------------------------------------------------------- library queries
const films = () => S.items.filter((s) => s.k === "film" || s.k === "concert");
const shows = () => S.items.filter((s) => s.k === "show");
const byRating = (a, b) => (b.r || 0) * Math.log10((b.v || 1) + 9) - (a.r || 0) * Math.log10((a.v || 1) + 9);
const byAdded = (a, b) => (b.add || 0) - (a.add || 0);
const hasDir = (s, n) => (s.d || []).includes(n);
function continueWatching() {
  return S.items.filter((s) => ["film", "concert", "show", "intro"].includes(s.k) && s.pr && s.pr > 0.005 && s.pr < 0.97)
    .sort((a, b) => (b.lp || 0) - (a.lp || 0));
}
function nextUp() {
  return shows().filter((s) => s.nx && !s.pr && s.lp).sort((a, b) => (b.lp || 0) - (a.lp || 0));
}
function directors(minN = 3) {
  const m = new Map();
  for (const s of films()) for (const d of s.d || []) m.set(d, (m.get(d) || 0) + 1);
  return [...m].filter(([, n]) => n >= minN).sort((a, b) => b[1] - a[1]);
}
function collections(minN = 2) {
  const m = new Map();
  for (const s of films()) if (s.c) { if (!m.has(s.c)) m.set(s.c, []); m.get(s.c).push(s); }
  return [...m].filter(([, v]) => v.length >= minN).map(([k, v]) => [k, v.sort((a, b) => (a.y || 0) - (b.y || 0))]).sort((a, b) => b[1].length - a[1].length);
}
const isTest = (s) => s.k === "test" || /test|tone|calibrat|channel check|quick check|sweep|pink noise|lfe/i.test(`${s.t} ${s.br}`);

// ---------------------------------------------------------------- search
function hay(s) {
  let h = S.hay.get(s.id);
  if (!h) {
    const q = s.q || {}, names = [s.t, s.ot, s.c, s.fm, ...(s.ca || []), ...(s.d || [])];
    h = matcher([...names, s.y, ...(s.g || []), ...(s.sh || []), ...(s.kw || []), s.br, s.fmt, s.tg,
         q.res, q.hdr, q.a, q.obj, q.imax ? "imax" : "", q.tall ? "expanded" : "", q.d3 ? "3d" : "", LANGS[s.l], ...(S.scenesBy.get(s.id) || []).map((x) => x.name)].filter(Boolean).join(" "), names);
    S.hay.set(s.id, h);
  }
  return h;
}
function parseQuery(q) {
  const filters = [], words = [];
  const re = /(\w+):("[^"]+"|\S+)|"([^"]+)"|(\S+)/g; let m;
  const range = (v, f) => { const r = v.match(/^([<>]=?)?(\d+(?:\.\d+)?)(?:-(\d+(?:\.\d+)?))?$/); if (!r) return null;
    const a = +r[2], b = r[3] ? +r[3] : null, op = r[1];
    return (s) => { const x = f(s); if (x == null) return false; if (b != null) return x >= a && x <= b; if (op === ">") return x > a; if (op === ">=") return x >= a;
      if (op === "<") return x < a; if (op === "<=") return x <= a; return x === a; }; };
  while ((m = re.exec(q))) {
    if (m[1]) {
      const k = m[1].toLowerCase(), v = m[2].replace(/"/g, ""), lv = norm(v);
      const has = (arr) => (s) => (arr(s) || []).some((x) => norm(x).includes(lv));
      if (["year", "y"].includes(k)) { const f = range(v, (s) => s.y); if (f) filters.push(f); }
      else if (["rating", "r"].includes(k)) { const f = range(v.match(/^\d/) ? ">=" + v : v, (s) => s.r); if (f) filters.push(f); }
      else if (["runtime", "rt", "min"].includes(k)) { const f = range(v, (s) => s.rt); if (f) filters.push(f); }
      else if (["genre", "g"].includes(k)) filters.push(has((s) => [...(s.g || []), ...(s.sh || [])]));
      else if (["actor", "cast", "a"].includes(k)) filters.push(has((s) => s.ca));
      else if (["dir", "director", "d", "by"].includes(k)) filters.push(has((s) => s.d));
      else if (["lang", "l"].includes(k)) filters.push((s) => s.l === lv || norm(LANGS[s.l]).startsWith(lv));
      else if (["in", "coll", "collection"].includes(k)) filters.push(has((s) => [s.c, ...(s.cur || [])]));
      else if (["kind", "is", "type"].includes(k)) filters.push((s) => kindMatch(s, lv));
      else words.push(norm(`${k} ${v}`));
    } else {
      const w = norm(m[3] || m[4]);
      const flag = FLAGS[w];
      if (flag) filters.push(flag); else words.push(w);
    }
  }
  return { filters, words };
}
function kindMatch(s, v) {
  return ({ film: ["film", "concert"], movie: ["film", "concert"], series: ["show"], show: ["show"], tv: ["show"], demo: ["demo", "test"], scene: ["clip"],
            clip: ["clip"], music: ["music"], intro: ["intro"], concert: ["concert"] }[v] || []).includes(s.k);
}
const FLAGS = {
  "4k": (s) => s.q?.res === "4K", uhd: (s) => s.q?.res === "4K", dv: (s) => s.q?.hdr === "DV", "dolby-vision": (s) => s.q?.hdr === "DV",
  hdr: (s) => !!s.q?.hdr, imax: (s) => !!s.q?.imax, expanded: (s) => !!s.q?.tall, fullframe: (s) => !!s.q?.tall, tall: (s) => !!s.q?.tall, atmos: (s) => s.q?.obj === "Atmos", "dts:x": (s) => s.q?.obj === "DTS:X", dtsx: (s) => s.q?.obj === "DTS:X",
  auro: (s) => s.q?.obj === "Auro-3D", "auro-3d": (s) => s.q?.obj === "Auro-3D", "3d": (s) => !!s.q?.d3, remux: (s) => !!s.q?.remux,
  "dts-hd": (s) => /DTS-HD/.test(s.q?.a || ""), truehd: (s) => /TrueHD/.test(s.q?.a || ""), unwatched: (s) => !s.w, watched: (s) => !!s.w,
  "in-progress": (s) => !!s.pr, mylist: (s) => !!s.wl, upmix: (s) => !!s.q?.up,
};
// how = matches: as typed; near: spelled nearly like it, for when that finds nothing
function search(q, how = matches) {
  const { filters, words } = parseQuery(q);
  const whole = norm(q.trim());
  const out = [];
  for (const s of S.items) {
    if (!filters.every((f) => f(s))) continue;
    const h = hay(s);
    if (!words.every((w) => how(h, w))) continue;
    const t = norm(s.t);
    let score = 0;
    if (words.length) {
      if (t === whole) score += 200; else if (t.startsWith(whole)) score += 120; else if (t.includes(whole)) score += 70;
      else if (squash(whole).length >= 3 && (h.names[0].includes(squash(whole)) || h.initials.has(squash(whole)))) score += 60;
      for (const w of words) { if (t.includes(w)) score += 12; if ((s.ca || []).some((c) => norm(c).includes(w)) || (s.d || []).some((c) => norm(c).includes(w))) score += 25; }
    }
    score += (s.r || 0) + ({ film: 6, show: 6, concert: 4, intro: 5, demo: 1, music: 0, clip: 0, test: 0 }[s.k] || 0);
    out.push([score, s]);
  }
  return out.sort((a, b) => b[0] - a[0]).map((x) => x[1]);
}
function people(q, how = matches) {
  const w = norm(q.trim()); if (w.length < 3 || w.includes(":")) return [];
  const m = new Map();
  for (const s of films().concat(shows())) for (const p of [...(s.ca || []), ...(s.d || [])]) if (norm(p).includes(w) || (how === near && near(matcher(p, [p]), w))) m.set(p, (m.get(p) || 0) + 1);
  return [...m].sort((a, b) => b[1] - a[1]).slice(0, 12);
}

// ---------------------------------------------------------------- routing
function route() {
  const h = location.hash.slice(1) || "/";
  const [path, qs] = h.split("?");
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
  return { path, parts, q: Object.fromEntries(new URLSearchParams(qs || "")) };
}
function setQuery(q) {
  const r = route(); const p = new URLSearchParams();
  for (const [k, v] of Object.entries({ ...r.q, ...q })) if (v !== "" && v != null) p.set(k, v);
  const s = p.toString();
  history.replaceState(null, "", "#" + r.path + (s ? "?" + s : ""));
  render(true);
}
let lastPath = null;
async function render(keepScroll = false) {
  const r = route();
  const top = r.parts[0] || "home";
  $$("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.r === top || (top === "home" && a.dataset.r === "home")));
  clearInterval(S.heroTimer);
  const y = window.scrollY;
  const pages = { home: vHome, films: vFilms, series: vSeries, showcase: vShowcase, "3d": v3D, intros: vIntros, list: vList, search: vSearch, discover: vDiscover,
                  t: vTitle, p: vPerson, c: vCollection, s: vShelf, scenes: vScenes, insights: vInsights, shapes: vShapes, sound: vSound,
                  ask: vAsk, room: vRoom, blind: vBlind, tickets: vTickets, tour: vTour, booth: vBooth, where: vWhere, follow: vFollow };
  if (S.leave) { S.leave(); S.leave = null; }          // the page being left stops what it had running
  const fn = pages[top] || vHome;
  await fn(r);
  if (keepScroll || lastPath === r.path) window.scrollTo(0, y); else window.scrollTo(0, 0);
  lastPath = r.path;
  if (top !== "search" && document.activeElement !== $("#q")) $("#q").value = r.q.q && top === "search" ? r.q.q : $("#q").value && top === "search" ? $("#q").value : "";
  wireRails();
}
window.addEventListener("hashchange", () => render());

// ---------------------------------------------------------------- views
function vHome() {
  const cw = continueWatching();
  const nu = nextUp();
  const list = S.items.filter((s) => s.wl).sort((a, b) => b.wl - a.wl);
  const recent = S.items.filter((s) => ["film", "show", "concert"].includes(s.k) && !s.dead).sort(byAdded).slice(0, 24);
  const f = films().filter((s) => !s.dead);          // Home only suggests what can play
  const reference = S.items.filter((s) => (s.cur || []).includes("Reference Scenes"));
  // the demo shelf, kept apart from the films and at the bottom: saved scenes, then the hand-picked clips and demos
  const showcase = [...S.scenes.slice().sort((a, b) => (S.byId.get(a.tid)?.t || "").localeCompare(S.byId.get(b.tid)?.t || "") || a.pos - b.pos).map((x) => ({ x })),
    ...reference.map((s) => ({ s }))];
  const native = f.filter((s) => s.q?.obj && s.q?.res === "4K").sort(byRating).slice(0, 30);
  const imax = f.filter((s) => s.q?.imax).sort(byRating).slice(0, 30);
  const three = f.filter((s) => s.q?.d3).sort(byRating);
  const gems = f.filter((s) => !s.w && (s.r || 0) >= 7.6 && (s.v || 0) > 500).sort(byRating).slice(0, 30);
  const short = f.filter((s) => s.rt && s.rt <= 100 && !s.w && s.k === "film").sort(byRating).slice(0, 24);
  const dirs = directors();
  const colls = collections();
  const intros = S.items.filter((s) => s.k === "intro");
  // a stable, varied order for the day
  const seed = new Date().toDateString();
  const pick = (arr, n) => arr.map((x) => [hueOf(seed + x[0]), x]).sort((a, b) => a[0] - b[0]).slice(0, n).map((x) => x[1]);
  const shelfRows = pick(SHELVES.map((g) => [g, f.filter((s) => (s.sh || []).includes(g))]).filter(([, v]) => v.length >= 5), 4);
  const dirRows = pick(dirs, 2);
  const collRows = pick(colls.filter(([, v]) => v.length >= 3), 2);

  const heroItems = heroPick(cw);
  view.innerHTML = `${hero(heroItems)}<div class="rows">
    ${row("Continue watching", cw, (s) => wideCard(s, { sub: s.k === "show" && s.nx ? `S${s.nx.s} · E${s.nx.e}${s.nx.n ? " — " + s.nx.n : ""}` : subLine(s) }))}
    ${row("Next up", nu, (s) => wideCard(s, { sub: `S${s.nx.s} · E${s.nx.e}${s.nx.n ? " — " + s.nx.n : ""}` }), { why: "the next episode of what you're watching" })}
    ${S.labels.scenesearch ? `<section class="row mood" id="mood"><div class="row-head"><h2>A mood for tonight</h2><span class="why">films whose pictures fit the words, unwatched first</span></div>
      <form class="find" id="mood-f" role="search"><input id="mood-q" type="search" placeholder="Something cosy and rainy · big and colourful · epic battles, under 2 hours…" autocomplete="off" aria-label="Describe a mood">
        <label class="mood-w"><input type="checkbox" id="mood-w"${S.moodWatched ? " checked" : ""}> include watched</label><button class="btn gold">Find films</button></form>
      <p class="lanes-note" id="mood-sub"></p><div id="mood-out"></div></section>` : ""}
    ${S.items.length ? `<section class="glance"><div class="vtiles">${glanceTiles()}</div><a class="more" href="#/insights">Your library and your watching, drawn ›</a></section>` : ""}
    ${row("My List", list, posterCard, { more: "#/list" })}
    ${row("Recently added", recent, posterCard, { more: "#/films?sort=added" })}
    <div id="home-places"></div>
    ${row("Native Atmos & DTS:X in 4K", native, posterCard, { why: "the original mix is object-based", more: "#/s/native" })}
    ${shelfRows.slice(0, 2).map(([g, v]) => row(g, v.sort(byRating).slice(0, 30), posterCard, { more: `#/films?g=${encodeURIComponent(g)}` })).join("")}
    ${dirRows.slice(0, 1).map(([d, n]) => row(`Directed by ${d}`, f.filter((s) => hasDir(s, d)).sort((a, b) => (a.y || 0) - (b.y || 0)), posterCard, { why: `${n} films`, more: `#/p/${encodeURIComponent(d)}` })).join("")}
    ${row("IMAX expanded", imax, posterCard, { why: "the taller IMAX frame", more: "#/s/imax" })}
    ${collRows.slice(0, 1).map(([c, v]) => row(c, v, posterCard, { more: `#/c/${encodeURIComponent(c)}` })).join("")}
    ${row("In 3D", three, posterCard, { more: "#/3d" })}
    ${row(S.labels.intros || "Intros", intros, (s) => wideCard(s), { more: "#/intros" })}
    ${shelfRows.slice(2).map(([g, v]) => row(g, v.sort(byRating).slice(0, 30), posterCard, { more: `#/films?g=${encodeURIComponent(g)}` })).join("")}
    ${row("Unwatched and highly rated", gems, posterCard)}
    ${dirRows.slice(1).map(([d, n]) => row(`Directed by ${d}`, f.filter((s) => hasDir(s, d)).sort((a, b) => (a.y || 0) - (b.y || 0)), posterCard, { why: `${n} films`, more: `#/p/${encodeURIComponent(d)}` })).join("")}
    ${row("Under 100 minutes", short, posterCard)}
    ${collRows.slice(1).map(([c, v]) => row(c, v, posterCard, { more: `#/c/${encodeURIComponent(c)}` })).join("")}
    ${row("Series", shows().filter((s) => !s.dead).sort(byAdded), posterCard, { more: "#/series" })}
    ${row("Showcase", showcase, (a) => (a.x ? sceneCard(a.x) : wideCard(a.s)), { why: "your scenes, then your reference picks · the reel is on the Showcase page", more: "#/showcase" })}
  </div>`;
  startHero();
  homePlaces();
  wireMood();
}

function heroPick(cw) {
  if (!S.heroOrder) {
    const withArt = (s) => s.b && (s.lg || s.ov) && !s.dead;
    const a = cw.filter(withArt).slice(0, 2);
    const pool = films().concat(shows()).filter((s) => withArt(s) && s.lg && (s.r || 0) >= 7 && !s.w && !a.includes(s));
    const seed = Math.floor(Date.now() / 3.6e6);
    pool.sort((x, y) => hueOf(seed + x.id) - hueOf(seed + y.id));
    S.heroOrder = a.concat(pool.slice(0, 7 - a.length)).map((s) => s.id);
  }
  return S.heroOrder.map((id) => S.byId.get(id)).filter(Boolean);
}
function hero(items) {
  if (!items.length) return `<div style="height:110px"></div>`;
  const slides = items.map((s, i) => {
    const resume = s.pr ? `Resume${s.k === "show" && s.nx ? ` S${s.nx.s} E${s.nx.e}` : ""}` : (s.k === "show" ? (s.nx ? `Play S${s.nx.s} E${s.nx.e}` : "Play") : "Play");
    const kicker = s.pr ? "Continue watching" : (s.k === "show" ? "Series" : (s.q?.obj ? `Native ${s.q.obj}` : (s.q?.imax ? "IMAX expanded" : "From your library")));
    return `<div class="hero-slide${i === 0 ? " on" : ""}">
      <div class="hero-bg" style="background-image:url('${esc(img(s.b, "w1280"))}')"></div>
      <div class="hero-body">
        <div class="hero-kicker">${esc(kicker)}</div>
        ${s.lg ? `<img class="hero-logo" src="${esc(img(s.lg, "w500"))}" alt="${esc(s.t)}">` : `<h1 class="hero-title">${esc(s.t)}</h1>`}
        <div class="meta-line">${heroMeta(s)}</div>
        <div class="badges">${badgesOf(s)}</div>
        <p class="hero-ov">${esc(s.ov || s.tg || "")}</p>
        <div class="btns"><button class="btn primary" data-play="${s.id}">${PLAY}${esc(resume)}</button>
          <button class="btn" data-wl="${s.id}">${s.wl ? CHECK : PLUS}My List</button>
          <a class="btn" href="#/t/${s.id}">${INFO}More info</a></div>
      </div></div>`;
  }).join("");
  const dots = items.length > 1 ? `<div class="hero-dots">${items.map((_, i) => `<button data-hero="${i}" class="${i === 0 ? "on" : ""}" aria-label="Slide ${i + 1}"></button>`).join("")}</div>` : "";
  const nav = items.length > 1 ? `<div class="hero-nav"><button class="hero-arrow l" data-hero-step="-1" aria-label="Previous" title="Previous (←)"><svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true"><path d="M15 5l-7 7 7 7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg></button>${dots}<button class="hero-arrow r" data-hero-step="1" aria-label="Next" title="Next (→)"><svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true"><path d="M9 5l7 7-7 7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg></button></div>` : "";
  return `<section class="hero" id="hero">${slides}${nav}</section>`;
}
function heroMeta(s) {
  const bits = [];
  if (s.r) bits.push(`<span class="star">★ ${s.r}</span>`);
  if (s.y) bits.push(`<span>${s.y}</span>`);
  if (s.ce) bits.push(`<span class="cert">${esc(s.ce)}</span>`);
  if (s.rt && s.k !== "show") bits.push(`<span>${fmtRun(s.rt)}</span>`);
  if (s.k === "show" && s.ns) bits.push(`<span>${s.ns} season${s.ns > 1 ? "s" : ""}</span>`);
  if (s.g?.length) bits.push(`<span>${esc(s.g.slice(0, 3).join(" · "))}</span>`);
  return bits.join("");
}
function startHero() {
  const slides = $$(".hero-slide"); if (slides.length < 2) return;
  let i = 0;
  const go = (n) => { slides[i].classList.remove("on"); $$(".hero-dots button")[i]?.classList.remove("on"); i = (n + slides.length) % slides.length;
    slides[i].classList.add("on"); $$(".hero-dots button")[i]?.classList.add("on"); };
  S.heroGo = go;
  S.heroStep = (d) => go(i + d);
  const auto = () => { clearInterval(S.heroTimer); S.heroTimer = setInterval(() => { if (!document.hidden) go(i + 1); }, 9000); };
  S.heroAuto = auto; auto();
  let swiped = 0;                                    // a sideways two-finger swipe on a trackpad turns the slide too
  $("#hero").addEventListener("wheel", (e) => {
    if (Math.abs(e.deltaX) < 30 || Math.abs(e.deltaX) < Math.abs(e.deltaY) * 1.5) return;
    e.preventDefault();
    if (Date.now() - swiped < 700) return;
    swiped = Date.now(); go(i + (e.deltaX > 0 ? 1 : -1)); auto();
  }, { passive: false });
}

// ---- films
const FILM_SORTS = { added: ["Recently added", byAdded], rating: ["Rating", byRating], title: ["Title", (a, b) => a.t.localeCompare(b.t)],
  year: ["Newest", (a, b) => (b.y || 0) - (a.y || 0)], old: ["Oldest", (a, b) => (a.y || 9999) - (b.y || 9999)],
  runtime: ["Shortest", (a, b) => (a.rt || 999) - (b.rt || 999)], random: ["Shuffle", () => Math.random() - 0.5] };
const PICTURE = { "4k": ["4K", (s) => s.q?.res === "4K"], dv: ["Dolby Vision", (s) => s.q?.hdr === "DV"], hdr: ["HDR", (s) => !!s.q?.hdr],
  imax: ["IMAX", (s) => !!s.q?.imax], tall: ["Expanded aspect", (s) => !!s.q?.tall], "3d": ["3D", (s) => !!s.q?.d3], remux: ["Remux", (s) => !!s.q?.remux] };
const SOUND = { atmos: ["Native Atmos", (s) => s.q?.obj === "Atmos"], dtsx: ["Native DTS:X", (s) => s.q?.obj === "DTS:X"],
  dtshd: ["DTS-HD MA", (s) => /DTS-HD MA/.test(s.q?.a || "")], truehd: ["TrueHD", (s) => /TrueHD/.test(s.q?.a || "")],
  upmix: ["Has an added mix", (s) => !!s.q?.up] };
const WATCH = { unwatched: ["Unwatched", (s) => !s.w], watched: ["Watched", (s) => !!s.w], progress: ["In progress", (s) => !!s.pr], dead: ["Can't be read", (s) => !!s.dead], list: ["My List", (s) => !!s.wl] };

function filterBar(r, base, opts = {}) {
  const q = r.q;
  const counts = (fn) => base.filter(fn).length;
  const shelfChips = opts.shelves === false ? "" : SHELVES.filter((g) => base.some((s) => (s.sh || []).includes(g))).map((g) =>
    `<button class="chip${q.g === g ? " on" : ""}" data-q="g" data-v="${esc(g)}">${esc(g)}<span class="n">${counts((s) => (s.sh || []).includes(g))}</span></button>`).join("");
  const sel = (key, label, map) => `<select class="sel" data-sel="${key}"><option value="">${label}</option>${Object.entries(map).map(([k, [l, f]]) =>
    `<option value="${k}"${q[key] === k ? " selected" : ""}>${esc(l)} (${counts(f)})</option>`).join("")}</select>`;
  const decades = [...new Set(base.map((s) => s.y && Math.floor(s.y / 10) * 10).filter(Boolean))].sort((a, b) => b - a);
  const langs = [...new Set(base.map((s) => s.l).filter(Boolean))].sort((a, b) => counts((s) => s.l === b) - counts((s) => s.l === a));
  return `<div class="filters">${shelfChips}${shelfChips ? '<span class="sep"></span>' : ""}
    <select class="sel" data-sel="sort">${Object.entries(FILM_SORTS).map(([k, [l]]) => `<option value="${k}"${(q.sort || opts.sort || "added") === k ? " selected" : ""}>${l}</option>`).join("")}</select>
    <select class="sel" data-sel="dec"><option value="">Any decade</option>${decades.map((d) => `<option value="${d}"${q.dec == d ? " selected" : ""}>${d}s</option>`).join("")}</select>
    ${sel("pic", "Any picture", PICTURE)}${sel("snd", "Any sound", SOUND)}
    <select class="sel" data-sel="lang"><option value="">Any language</option>${langs.map((l) => `<option value="${l}"${q.lang === l ? " selected" : ""}>${esc(LANGS[l] || l)}</option>`).join("")}</select>
    <select class="sel" data-sel="min"><option value="">Any rating</option>${[6, 7, 7.5, 8].map((x) => `<option value="${x}"${q.min == x ? " selected" : ""}>★ ${x}+</option>`).join("")}</select>
    ${sel("w", "Watched or not", WATCH)}
    <span class="grow" style="flex:1"></span>
    <span class="size-ctl">${["s", "m", "l"].map((k) => `<button data-size="${k}" class="${S.posterSize === k ? "on" : ""}" title="Poster size">${k.toUpperCase()}</button>`).join("")}</span>
  </div>`;
}
function applyFilters(r, list, opts = {}) {
  const q = r.q;
  let out = list;
  if (q.g) out = out.filter((s) => (s.sh || []).includes(q.g));
  if (q.dec) out = out.filter((s) => s.y && Math.floor(s.y / 10) * 10 === +q.dec);
  if (q.pic && PICTURE[q.pic]) out = out.filter(PICTURE[q.pic][1]);
  if (q.snd && SOUND[q.snd]) out = out.filter(SOUND[q.snd][1]);
  if (q.lang) out = out.filter((s) => s.l === q.lang);
  if (q.min) out = out.filter((s) => (s.r || 0) >= +q.min);
  if (q.w && WATCH[q.w]) out = out.filter(WATCH[q.w][1]);
  const sorter = (FILM_SORTS[q.sort || opts.sort || "added"] || FILM_SORTS.added)[1];
  return out.slice().sort(sorter);
}
function vFilms(r) {
  const tab = r.q.tab || "all";
  const base = films();
  const tabs = `<div class="tabs">${[["all", "All films", base.length], ["collections", "Collections", collections().length], ["directors", "Directors", directors(2).length]]
    .map(([k, l, n]) => `<button data-q="tab" data-v="${k}" class="${tab === k ? "on" : ""}">${l}<span class="n">${n}</span></button>`).join("")}</div>`;
  if (tab === "collections") {
    view.innerHTML = `<div class="page"><div class="page-head"><h1>Films</h1></div>${tabs}<div class="grid colls">${collections().map(([c, v]) => collCard(c, v, `#/c/${encodeURIComponent(c)}`)).join("")}</div></div>`;
    return;
  }
  if (tab === "directors") {
    view.innerHTML = `<div class="page"><div class="page-head"><h1>Films</h1></div>${tabs}<div class="grid colls">${directors(2).map(([d]) => collCard(d, base.filter((s) => hasDir(s, d)), `#/p/${encodeURIComponent(d)}`)).join("")}</div></div>`;
    return;
  }
  const list = applyFilters(r, base);
  view.innerHTML = `<div class="page"><div class="page-head"><h1>Films</h1><span class="count">${list.length} of ${base.length}</span></div>${tabs}
    ${filterBar(r, base)}<div class="grid" id="grid"></div><div class="sentinel" id="sentinel"></div>${list.length ? "" : `<div class="empty">Nothing matches these filters.</div>`}</div>`;
  lazyGrid(list, posterCard);
}
function lazyGrid(list, render, el = $("#grid"), step = 96) {
  let n = 0;
  const more = () => { el.insertAdjacentHTML("beforeend", list.slice(n, n + step).map(render).join("")); n += step; if (n >= list.length) io.disconnect(); };
  const io = new IntersectionObserver((e) => { if (e[0].isIntersecting) more(); }, { rootMargin: "1200px" });
  more(); const s = $("#sentinel"); if (s && n < list.length) io.observe(s);
}

// ---- series
function vSeries(r) {
  const base = shows();
  const list = applyFilters(r, base);
  view.innerHTML = `<div class="page"><div class="page-head"><h1>Series</h1><span class="count">${list.length}</span></div>
    ${row("Next up", nextUp(), (s) => wideCard(s, { sub: `S${s.nx.s} · E${s.nx.e}${s.nx.n ? " — " + s.nx.n : ""}` }))}
    ${filterBar(r, base, { shelves: false })}<div class="grid" id="grid"></div><div class="sentinel" id="sentinel"></div></div>`;
  lazyGrid(list, posterCard);
}

// ---- showcase
function vShowcase(r) {
  const tab = r.q.tab || "show";
  const demos = S.items.filter((s) => (s.k === "demo" || s.k === "test"));
  const show = demos.filter((s) => !isTest(s));
  const tests = demos.filter(isTest);
  const clips = S.items.filter((s) => s.k === "clip");
  const music = S.items.filter((s) => s.k === "music" || s.k === "concert");
  const reference = S.items.filter((s) => (s.cur || []).includes("Reference Scenes"));
  const tabs = [["show", "Show off the system", show.length], ["scenes", "Movie scenes", clips.length], ["reference", "Reference picks", reference.length + S.scenes.length],
                ["reel", "Your reel", S.reel.length], ["themes", "Themes", savedSearches().length], ["places", "Places", ""], ["tests", "Test & calibrate", tests.length], ["music", "Music & concerts", music.length]];
  const head = `<div class="page"><div class="page-head"><h1>Showcase</h1><span class="sub">Demo reels, reference scenes and test signals</span><span class="grow"></span><a class="btn small" href="#/tour">Guest tour ›</a></div>
    <div class="tabs">${tabs.map(([k, l, n]) => `<button data-q="tab" data-v="${k}" class="${tab === k ? "on" : ""}">${l}<span class="n">${n}</span></button>`).join("")}</div>`;
  const fmtChips = (base) => {
    const F = [["Atmos", (s) => s.q?.obj === "Atmos"], ["DTS:X", (s) => s.q?.obj === "DTS:X"], ["Auro-3D", (s) => s.q?.obj === "Auro-3D"],
      ["Dolby Vision", (s) => s.q?.hdr === "DV"], ["HDR", (s) => !!s.q?.hdr], ["4K", (s) => s.q?.res === "4K"], ["3D", (s) => !!s.is3d]];
    return [F, `<div class="filters">${F.map(([l, f]) => { const n = base.filter(f).length; return n ? `<button class="chip${r.q.f === l ? " on" : ""}" data-q="f" data-v="${esc(l)}">${esc(l)}<span class="n">${n}</span></button>` : ""; }).join("")}</div>`];
  };
  if (tab === "reel") { view.innerHTML = `${head}${reelHtml()}</div>`; return; }
  if (tab === "themes") {
    view.innerHTML = `${head}</div><div id="themes" style="margin-top:6px"><div class="empty small">Looking…</div></div>`;
    themesHtml().then((h) => { const box = $("#themes"); if (!box) return; box.innerHTML = h;
      box.addEventListener("click", async (e) => {
        const rl = e.target.closest("[data-theme-reel]"), fg = e.target.closest("[data-theme-forget]");
        if (rl) { const t = S.themes[+rl.dataset.themeReel]; await findAll(t.moments, t.q); }
        if (fg) await findKeep(fg.dataset.themeForget, false);
      }); }).catch((err) => { const box = $("#themes"); if (box) box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; });
    return;
  }
  if (tab === "places") {
    view.innerHTML = `${head}</div><div id="places" style="margin-top:6px"><div class="empty small">Looking…</div></div>`;
    placesHtml().then((h) => { const box = $("#places"); if (!box) return; box.innerHTML = h;
      box.addEventListener("click", async (e) => {
        const pl = e.target.closest("[data-shelf-play]"), rl = e.target.closest("[data-shelf-reel]");
        if (pl) { const name = pl.dataset.shelfPlay; follow(name, "Gathering the shelf's moments", "shelf", (job) => api("/api/shelves", { action: "play", name, job })); }
        if (rl) { const sh = S.shelves[+rl.dataset.shelfReel]; await findAll(sh.films, sh.name); }
      }); }).catch((err) => { const box = $("#places"); if (box) box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; });
    return;
  }
  if (tab === "show") {
    const [F, chips] = fmtChips(show);
    let list = show; const f = F.find(([l]) => l === r.q.f); if (f) list = list.filter(f[1]);
    const brands = new Map(); for (const s of list) { const b = s.br || "Other"; if (!brands.has(b)) brands.set(b, []); brands.get(b).push(s); }
    const rows = [...brands].sort((a, b) => b[1].length - a[1].length).map(([b, v]) => row(b, v, (s) => wideCard(s), { why: `${v.length}` })).join("");
    view.innerHTML = `${head}${chips}</div><div style="margin-top:6px">${rows}</div>`;
    return;
  }
  if (tab === "scenes") {
    const [F, chips] = fmtChips(clips);
    let list = clips; const f = F.find(([l]) => l === r.q.f); if (f) list = list.filter(f[1]);
    const byFilm = new Map(); for (const s of list) { const k = `${s.fm} (${s.fy})`; if (!byFilm.has(k)) byFilm.set(k, []); byFilm.get(k).push(s); }
    const groups = [...byFilm].sort((a, b) => a[0].localeCompare(b[0]));
    view.innerHTML = `${head}${chips}<div class="page-head" style="margin-top:0"><span class="count">${list.length} scenes from ${groups.length} films</span></div>
      <div class="grid wide" id="grid"></div><div class="sentinel" id="sentinel"></div></div>`;
    lazyGrid(groups, ([k, v]) => {
      const s = v[0]; const lib = s.fid && S.byId.get(s.fid);
      return `<a class="card wide" href="#/scenes/${encodeURIComponent(s.fm)}/${s.fy}${r.q.f ? "?f=" + encodeURIComponent(r.q.f) : ""}">
        <div class="art">${ph(s, s.fm)}${imgTag(img(s.b, "w780") || thumb(s), s.fm)}<div class="tags">${lib ? `<span class="badge gold">IN LIBRARY</span>` : ""}</div>
        <div class="fmt">${v.length} scene${v.length > 1 ? "s" : ""}</div></div>
        <div class="cap"><div class="t">${esc(s.fm)}</div><div class="s">${s.fy} · ${esc(v.map((x) => x.t).slice(0, 3).join(", "))}${v.length > 3 ? "…" : ""}</div></div></a>`;
    }, $("#grid"), 60);
    return;
  }
  const lists = { reference, tests, music };
  const list = lists[tab] || [];
  const sc = tab === "reference" && S.scenes.length ? `<h2 class="group-title">Your scenes in full films · ${S.scenes.length}</h2>
    <div class="grid wide">${S.scenes.map((x) => sceneCard(x, { edit: true })).join("")}</div><h2 class="group-title">Reference clips · ${list.length}</h2>` : "";
  view.innerHTML = `${head}${sc}<div class="grid wide" id="grid"></div><div class="sentinel" id="sentinel"></div></div>`;
  lazyGrid(list.slice().sort((a, b) => (a.br || "").localeCompare(b.br || "") || a.t.localeCompare(b.t)), (s) => s.k === "concert" ? wideCard(s, { sub: subLine(s) }) : wideCard(s));
}
// ---- the reel: scenes and clips played one after another
const reelLen = (x) => (x.end ? x.end - x.pos : S.labels.reel_s || 180);
// a moment (from Ask the library) is a stretch of a title that isn't a saved scene: it's drawn as one
const momentOf = (i) => ({ tid: i.t, sid: i.s, name: i.n || `${fmtTime(i.at)} to ${fmtTime(i.to)}`, pos: i.at, end: i.to, release: i.r, same: true, moment: true });
const reelItems = () => S.reel.map((i) => ({ i, s: S.byId.get(i.t), x: !i.s ? null : i.s.startsWith("m:") ? momentOf(i) : S.scenes.find((y) => y.sid === i.s && y.tid === i.t) }))
  .filter((a) => a.s && (!a.i.s || a.x));
function reelHtml() {
  const items = reelItems();
  if (!items.length) return `<div class="empty">Your reel is empty. Press <b>＋ Reel</b> on a scene or a demo clip to put it in. The reel plays them one after another: each scene from its start to its end.</div>`;
  const secs = items.reduce((n, a) => n + (a.x ? reelLen(a.x) : a.s.sec || 0), 0), unknown = items.some((a) => !a.x && !a.s.sec);
  const long = secs ? ` · ${unknown ? "more than" : "about"} ${fmtRun(Math.max(1, Math.round(secs / 60)))}` : "";
  return `<div class="reel-head"><button class="btn primary" id="reel-play">${PLAY}Play the reel</button>
      <span class="count">${items.length} in it${long}</span><span class="grow"></span><button class="btn small ghost" id="reel-clear">Empty the reel</button></div>
    <div class="grid wide">${items.map((a, n) => reelCard(a, n, items.length)).join("")}</div>
    <p class="reel-note">Playing the reel doesn't move your place in any film. A scene without an end plays for ${fmtRun(Math.max(1, Math.round((S.labels.reel_s || 180) / 60)))}; give it one with ✎ on its card. Scenes on 3D copies and discs are left out.</p>`;
}
function reelCard(a, n, count) {
  const { s, x, i } = a, name = x ? x.name : s.t;
  const pic = x ? `/thumb/${x.release}-${Math.floor(x.pos)}.jpg` : (thumb(s) || img(s.b, "w780"));
  const sub = x ? `${s.t} · ${fmtTime(x.pos)} to ${fmtTime(x.pos + reelLen(x))}${x.end ? "" : ", no end set"}` : subLine(s);
  const key = `data-reel-id="${i.t}"${i.s ? ` data-sid="${i.s}"` : ""}`;
  return `<div class="card wide reel-item" data-id="${s.id}" tabindex="0">
    <div class="art">${ph(s, name)}${imgTag(pic, name, img(s.b, "w780"))}<div class="tags"><span class="badge gold">${n + 1}</span></div>
      <div class="reel-tools"><button data-reel-move="-1" ${key} title="Earlier"${n ? "" : " disabled"}>‹</button><button data-reel-move="1" ${key} title="Later"${n === count - 1 ? " disabled" : ""}>›</button>
        <button data-reel="${i.t}"${i.s ? ` data-sid="${i.s}"` : ""} title="Take it out of the reel">✕</button></div></div>
    <div class="cap"><div class="t">${esc(name)}</div><div class="s">${esc(sub)}</div></div></div>`;
}
function vScenes(r) {
  const [, film, year] = r.parts;
  const list = S.items.filter((s) => s.k === "clip" && s.fm === film && String(s.fy) === year);
  const lib = list[0]?.fid && S.byId.get(list[0].fid);
  view.innerHTML = `<div class="page"><div class="page-head"><h1>${esc(film)}</h1><span class="sub">${esc(year)} · ${list.length} reference scene${list.length > 1 ? "s" : ""}</span>
    <span class="grow"></span>${lib ? `<a class="btn small" href="#/t/${lib.id}">Open the film ›</a>` : ""}</div>
    <div class="grid wide">${list.map((s) => wideCard(s, { sub: s.fmt })).join("")}</div></div>`;
}

// ---- 3D, intros, list, shelf, person, collection
function v3D(r) {
  const f = films().filter((s) => s.q?.d3).sort(byRating);
  const demos = S.items.filter((s) => s.is3d && s.k !== "film" && s.k !== "concert");
  view.innerHTML = `<div class="page"><div class="page-head"><h1>3D</h1><span class="sub">Frame-packed to the projector by mpv-object-audio-3d</span></div>
    <h2 class="group-title">Films with a 3D version · ${f.length}</h2><div class="grid">${f.map(posterCard).join("")}</div>
    ${demos.length ? `<h2 class="group-title">3D demos and documentaries · ${demos.length}</h2><div class="grid wide">${demos.map((s) => wideCard(s)).join("")}</div>` : ""}</div>`;
}
function vIntros() {
  const list = S.items.filter((s) => s.k === "intro").sort((a, b) => a.t.localeCompare(b.t));
  const cur = S.settings.intro || "";
  const opts = [["", "No intro"], ["random", "A different intro each time"], ...list.map((s) => [s.id, s.t])];
  view.innerHTML = `<div class="page"><div class="page-head"><h1>Intros</h1><span class="sub">${esc(S.labels.intros && S.labels.intros !== "Intros" ? S.labels.intros + " — " : "")}short films that can play before a feature</span></div>
    <div class="filters"><span style="color:var(--muted);font-size:14px;margin-right:6px">Before each film, play:</span>
      ${opts.map(([k, l]) => `<button class="chip${cur === k ? " on" : ""}" data-intro="${esc(k)}">${esc(l)}</button>`).join("")}</div>
    <div class="grid wide" style="--poster:230px">${list.map((s) => wideCard(s, { sub: [s.tg, s.sec ? fmtTime(s.sec) : ""].filter(Boolean).join(" · ") })).join("")}</div>
    <p style="color:var(--dim);font-size:13.5px;margin-top:28px">An intro plays before a film started from the beginning, not when resuming, and not before 3D.</p></div>`;
}
function vList() {
  const list = S.items.filter((s) => s.wl).sort((a, b) => b.wl - a.wl);
  view.innerHTML = `<div class="page"><div class="page-head"><h1>My List</h1><span class="count">${list.length}</span></div>
    ${list.length ? `<div class="grid">${list.map(posterCard).join("")}</div>` : `<div class="empty">Nothing here yet. Press “My List” on anything you want to watch later.</div>`}</div>`;
}
function vShelf(r) {
  const key = r.parts[1];
  const defs = { native: ["Native Atmos & DTS:X", (s) => !!s.q?.obj], imax: ["IMAX expanded", (s) => !!s.q?.imax], expanded: ["Expanded aspect", (s) => !!s.q?.tall], dv: ["Dolby Vision", (s) => s.q?.hdr === "DV"] };
  const [title, fn] = defs[key] || ["", () => false];
  const base = films().filter(fn);
  const list = applyFilters(r, base, { sort: "rating" });
  view.innerHTML = `<div class="page"><div class="page-head"><h1>${esc(title)}</h1><span class="count">${list.length}</span></div>${filterBar(r, base, { sort: "rating" })}
    <div class="grid" id="grid"></div><div class="sentinel" id="sentinel"></div></div>`;
  lazyGrid(list, posterCard);
}
function vPerson(r) {
  const name = r.parts[1];
  const asDir = S.items.filter((s) => hasDir(s, name)).sort((a, b) => (a.y || 0) - (b.y || 0));
  const asCast = S.items.filter((s) => (s.ca || []).includes(name) && !asDir.includes(s)).sort((a, b) => (a.y || 0) - (b.y || 0));
  const follow = S.labels.faces && asCast.filter((s) => s.k === "film").length >= 2
    ? `<span class="grow"></span><a class="btn small" href="#/follow?name=${encodeURIComponent(name)}" title="Find ${esc(name)} on screen in these films and make a reel (research only)">Follow on screen ›</a>` : "";
  view.innerHTML = `<div class="page"><div class="page-head"><h1>${esc(name)}</h1><span class="count">${asDir.length + asCast.length} titles</span>${follow}</div>
    ${asDir.length ? `<h2 class="group-title">Directed · ${asDir.length}</h2><div class="grid">${asDir.map(posterCard).join("")}</div>` : ""}
    ${asCast.length ? `<h2 class="group-title">Appears in · ${asCast.length}</h2><div class="grid">${asCast.map(posterCard).join("")}</div>` : ""}</div>`;
}
function vCollection(r) {
  const name = r.parts[1];
  const list = S.items.filter((s) => s.c === name || (s.cur || []).includes(name)).sort((a, b) => (a.y || 0) - (b.y || 0));
  const wide = list.some((s) => !["film", "show", "concert"].includes(s.k));
  view.innerHTML = `<div class="page"><div class="page-head"><h1>${esc(name)}</h1><span class="count">${list.length}</span></div>
    <div class="grid${wide ? " wide" : ""}">${list.map((s) => (wide ? wideCard(s) : posterCard(s))).join("")}</div></div>`;
}

// ---- search
function vSearch(r) {
  const q = r.q.q || "";
  if ($("#q").value !== q && document.activeElement !== $("#q")) $("#q").value = q;
  const words = parseQuery(q).words;
  const find = (how) => [q.trim() ? search(q, how) : [], people(q, how),
    words.length ? S.scenes.filter((x) => { const t = S.byId.get(x.tid)?.t || "", m = matcher(`${x.name} ${t} ${x.epname || ""}`, [x.name, t, x.epname]); return words.every((w) => how(m, w)); }) : []];
  let [res, ppl, scenes] = find(matches), close = false;
  if (words.length && !res.length && !ppl.length && !scenes.length) { [res, ppl, scenes] = find(near); close = !!(res.length || ppl.length || scenes.length); }
  // films and series you have, then those you don't (filled in by findNew), then scenes, then the rest
  const group = ([title, fn, render, cls]) => { const g = res.filter(fn); return g.length ? `<h2 class="group-title">${title} · ${g.length}</h2><div class="grid${cls}">${g.slice(0, 120).map(render).join("")}</div>` : ""; };
  const yours = [["Films", (s) => s.k === "film" || s.k === "concert", posterCard, ""], ["Series", (s) => s.k === "show", posterCard, ""]];
  const later = [["Intros", (s) => s.k === "intro", (s) => wideCard(s), " wide"], ["Showcase", (s) => ["demo", "test", "music"].includes(s.k), (s) => wideCard(s), " wide"]];
  const help = `<div class="search-help">Type words, or narrow with
    ${["year:2010-2019", "rating:8", "dir:nolan", "actor:\"tom hardy\"", "genre:sci", "lang:te", "runtime:<100", "atmos", "dtsx", "dv", "imax", "expanded", "4k", "3d", "unwatched", "is:scene", "in:\"Reference Scenes\""].map((x) => `<code data-ins="${esc(x)}">${esc(x)}</code>`).join(" ")}</div>`;
  view.innerHTML = `<div class="page"><div class="page-head"><h1>${q.trim() ? `Results for “${esc(q)}”` : "Search"}</h1>${q.trim() ? `<span class="count">${res.length}</span>` : ""}</div>${help}
    ${close ? `<p class="near">Nothing matches “${esc(q)}” exactly. These are spelled nearly like it.</p>` : ""}
    ${ppl.length ? `<div class="filters">${ppl.map(([p, n]) => `<a class="chip" href="#/p/${encodeURIComponent(p)}">${esc(p)}<span class="n">${n}</span></a>`).join("")}</div>` : ""}
    ${yours.map(group).join("")}<div id="findnew"></div>
    ${scenes.length ? `<h2 class="group-title">Scenes · ${scenes.length}</h2><div class="grid wide">${scenes.map((x) => sceneCard(x)).join("")}</div>` : ""}
    ${group(["Movie scenes", (s) => s.k === "clip", (s) => wideCard(s), " wide"])}${later.map(group).join("")}
    ${q.trim() && !res.length && !scenes.length ? `<div class="empty">Nothing found for “${esc(q)}”.</div>` : ""}</div>`;
  findNew(words.join(" "), new Set(res.map((s) => s.id)));
}

// ---- what you don't have: TMDB finds it, your addons know copies, Foyer relays the one you pick
let findT, findSeq = 0;
const FOUND = new Map();
const today = () => new Date().toLocaleDateString("en-CA");
// a film you have opens its own page; a series opens the episode list, since some may be missing here
function onlineCard(c) {
  const mine = c.have && c.kind === "movie";
  const sub = [c.date > today() ? `out ${c.date}` : c.year, c.rating ? `★ ${c.rating}` : "", c.have && !mine ? "some in your library" : ""];
  return `<div class="card" ${mine ? `data-id="${esc(c.have)}"` : `data-find="${c.kind}-${c.id}"`} tabindex="0"><div class="art">${ph({ t: c.title, y: c.year })}${imgTag(img(c.poster), c.title)}${
    mine ? `<div class="tags"><span class="badge">In your library</span></div>` : ""}</div>
    <div class="cap"><div class="t">${esc(c.title)}</div><div class="s">${esc(sub.filter(Boolean).join(" · "))}</div></div></div>`;
}
const browseTitle = (l) => l.title || `Popular in ${LANGS[l.key.slice(5)] || l.key.slice(5)}`;
async function browseList(key, page = 1, g = "") {
  const j = await api(`/api/browse-list?l=${encodeURIComponent(key)}&page=${page}${g ? `&g=${encodeURIComponent(g)}` : ""}`);
  j.items.forEach((c) => FOUND.set(`${c.kind}-${c.id}`, c));
  return j;
}
async function vDiscover(r) {
  if (!S.labels.find) { view.innerHTML = `<div class="page"><div class="empty">Set your addons in foyer.ini to browse films you don't have.</div></div>`; return; }
  if (r.parts[1]) return vDiscoverList(r, r.parts[1]);
  if (lastPath !== r.path) view.innerHTML = `<div class="page"><div class="page-head"><h1>Discover</h1><span class="sub">Asking TMDB…</span></div></div>`;
  let ls; try { ls = await api("/api/browse"); } catch (e) { view.innerHTML = `<div class="page"><div class="empty">${esc(e.message)}</div></div>`; return; }
  const got = await Promise.all(ls.map((l) => browseList(l.key).catch(() => null)));
  if (route().path !== r.path) return;
  view.innerHTML = `<div class="page" style="padding-bottom:0"><div class="page-head"><h1>Discover</h1><span class="sub">Popular and new, from TMDB</span></div></div>
    ${got.map((j) => j ? row(browseTitle(j), j.items, onlineCard, { why: j.why, more: `#/discover/${j.key}` }) : "").join("") || `<div class="empty">TMDB isn't answering right now.</div>`}`;
}
async function vDiscoverList(r, key) {
  const g = r.q.g || "", here = location.hash;
  let j; try { j = await browseList(key, 1, g); } catch (e) { view.innerHTML = `<div class="page"><div class="empty">${esc(e.message)}</div></div>`; return; }
  const gs = await api(`/api/genres?kind=${j.kind}`).catch(() => []);
  if (location.hash !== here) return;
  view.innerHTML = `<div class="page"><div class="page-head"><h1>${esc(browseTitle(j))}</h1><span class="sub">${esc(j.why)}</span></div>
    <div class="seasons-tabs">${[{ id: "", name: "All" }, ...gs].map((x) => `<button class="chip${String(x.id) === g ? " on" : ""}" data-q="g" data-v="${x.id}">${esc(x.name)}</button>`).join("")}</div>
    <div class="grid" id="grid"></div>${j.items.length ? "" : `<div class="empty">Nothing here.</div>`}<div class="sentinel" id="sentinel"></div></div>`;
  const grid = $("#grid"), end = $("#sentinel"), seen = new Set();
  const add = (l) => grid.insertAdjacentHTML("beforeend", l.filter((c) => !seen.has(c.id) && seen.add(c.id)).map(onlineCard).join(""));   // TMDB's pages can overlap
  add(j.items);
  let page = 1, more = j.more, busy = false;
  const io = new IntersectionObserver(async (e) => {
    if (!e[0].isIntersecting || busy) return;
    if (!more || !end.isConnected) { io.disconnect(); return; }
    busy = true;
    try { const n = await browseList(key, page + 1, g); page++; more = n.more; add(n.items); } catch { more = false; }
    busy = false; io.unobserve(end); if (more && end.isConnected) io.observe(end);      // asks again if the end is still in view
  }, { rootMargin: "1200px" });
  if (more) io.observe(end);
}
// shown: ids of the library titles already in the results, so TMDB's copy of one isn't listed twice
function findNew(q, shown = new Set()) {
  clearTimeout(findT); const seq = ++findSeq;
  if (!S.labels.find || q.length < 2) return;
  const row = (name, l) => l.length ? `<h2 class="group-title">${name} · ${l.length}</h2><div class="grid">${l.map(onlineCard).join("")}</div>` : "";
  const show = (l) => { const box = $("#findnew"); if (!box || seq !== findSeq) return;
    l = l.filter((c) => !shown.has(c.have));
    box.innerHTML = row("Films not in your library", l.filter((c) => c.kind === "movie")) + row("Series not in your library", l.filter((c) => c.kind === "tv")); };
  if (FOUND.has(q)) { show(FOUND.get(q)); return; }
  findT = setTimeout(async () => {
    try { const l = await api(`/api/find?q=${encodeURIComponent(q)}`); l.forEach((c) => FOUND.set(`${c.kind}-${c.id}`, c)); FOUND.set(q, l); show(l); } catch {}
  }, 450);
}
async function onlineModal(key) {
  const c = FOUND.get(key); if (!c) return;
  openModal(`<h3>${esc(c.title)}${c.year ? ` <span style="color:var(--dim)">(${c.year})</span>` : ""}</h3><p>${esc(c.overview)}</p>
    <div id="on-seasons"></div><div id="on-list"></div><div style="margin-top:16px"><button class="btn small ghost" id="onclose">Close</button></div>`);
  $("#onclose").onclick = closeModal;
  const list = $("#on-list"), tabs = $("#on-seasons");
  let seq = 0;                                             // an answer to an earlier click must not replace a later one
  const load = async (msg, url, draw) => { const n = ++seq; list.innerHTML = `<p>${msg}</p>`;
    try { const r = await api(url); if (n === seq) draw(r); } catch (e) { if (n === seq) list.innerHTML = `<p>${esc(e.message)}</p>`; } };
  if (c.kind === "movie") { load("Asking your addons…", `/api/copies?kind=movie&tmdb=${c.id}`, (r) => drawCopies(list, r)); return; }
  const season = (n) => load("Loading episodes…", `/api/find-episodes?tmdb=${c.id}&s=${n}`, (eps) => {
    list.innerHTML = eps.map((e) => `<button class="on-ep" data-e="${e.n}"><b>${e.n}</b><span>${esc(e.name)}</span><i>${esc(e.air)}</i></button>`).join("") || "<p>TMDB lists no episodes.</p>";
    list.onclick = (ev) => { const b = ev.target.closest("[data-e]"); if (!b) return; list.onclick = null;
      load(`Asking your addons for season ${n}, episode ${+b.dataset.e}…`, `/api/copies?kind=tv&tmdb=${c.id}&s=${n}&e=${b.dataset.e}`,
        (r) => drawCopies(list, r, `Season ${n}, episode ${+b.dataset.e}`)); };
  });
  load("Loading seasons…", `/api/find-seasons?tmdb=${c.id}`, (ss) => {
    if (!ss.length) { list.innerHTML = "<p>TMDB lists no seasons.</p>"; return; }
    tabs.innerHTML = `<div class="seasons-tabs">${ss.map((s) => `<button class="chip" data-n="${s.n}">${esc(s.name)}</button>`).join("")}</div>`;
    tabs.onclick = (e) => { const b = e.target.closest("[data-n]"); if (!b) return;
      tabs.querySelectorAll(".chip").forEach((x) => x.classList.toggle("on", x === b)); season(+b.dataset.n); };
    tabs.querySelector(".chip").click();
  });
}
function drawCopies(box, r, head) {
  box.innerHTML = (head ? `<h4>${esc(head)}</h4>` : "") + (r.resume ? `<p>Play continues from ${fmtTime(r.resume)}.</p>` : "") + r.errors.map((e) => `<p>${esc(e)}</p>`).join("") +
    (r.copies.length ? r.copies.map((x) => `<div class="copy"><div class="cp-main"><div class="cp-name">${esc(x.name)}</div>
      <div class="cp-sub">${x.chips.slice(0, 7).map((b) => `<span class="badge">${esc(b)}</span>`).join("")}<span>${[x.size ? fmtSize(x.size) : "", x.seeds ? `${x.seeds} seeders` : "", x.addon, x.ready === false ? "not ready yet" : ""].filter(Boolean).map(esc).join(" · ")}</span></div>
      <div class="cp-state"></div></div><button class="btn small ghost" data-copy="${x.key}">Add</button><button class="btn small gold" data-copy="${x.key}" data-go="1">Play</button></div>`).join("")
    : r.errors.length ? "" : `<p>Your addons don't know a copy.</p>`);
  box.onclick = async (e) => {
    const b = e.target.closest("[data-copy]"); if (!b) return;
    const row = b.closest(".copy"), say = row.querySelector(".cp-state"), all = box.querySelectorAll("[data-copy]"), go = !!b.dataset.go;
    all.forEach((x) => x.disabled = true); say.textContent = "Getting the file…";
    try {
      if (go) {                                          // the card at the bottom tells the stages; the answer is noted on the row too
        const name = row.querySelector(".cp-name").textContent;
        await follow(name, "Asking your addon for the file", b.dataset.copy, (job) => api("/api/stream", { key: b.dataset.copy, play: true, job })
          .then((j) => { say.textContent = "It joins your library when the mount shows it."; return j; }, (err) => { say.textContent = err.message; throw err; }));
        all.forEach((x) => x.disabled = false); return;
      }
      const j = await api("/api/stream", { key: b.dataset.copy, play: false });
      say.textContent = "Asked for. It joins your library when the mount shows it."; toast(`Asked for ${j.title}`);
    } catch (err) { say.textContent = err.message; }
    all.forEach((x) => x.disabled = false);
  };
}

// ---- a title
// The latest showing's receipt: only what was read from the chain; anything else says it wasn't measured, and why
const fmtSecs = (n) => n < 90 ? `${Math.round(n)} s` : fmtLong(n);
const NOT = (why) => `<span class="not-measured">not measured${why ? `: ${esc(why)}` : ""}</span>`;
const VIA = { file: "Read from the library folder", relay: "Relayed by Foyer (over WebDAV or an addon's link)", disc: "From the disc" };
function showingHtml(sh, runtimeMin) {
  const x = sh.sitting; const rc = x?.receipt; const room = rc?.room;
  const f = [];
  if (x) {
    const when = new Date(x.at * 1000).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
    f.push(["When", `${esc(when)} · ${fmtLong(x.secs)} watched${x.scene ? " (a scene or a reel)" : ""}, ${fmtTime(x.from || 0)} to ${fmtTime(x.to || 0)}`]);
    f.push(["File", `${esc(x.file || "")}${rc?.via ? `<br><span class="why">${esc(VIA[rc.via] || rc.via)}</span>` : ""}`]);
    if (!rc) f.push(["Receipt", NOT("this showing came before Foyer kept receipts")]);
    else {
      const r = room?.rig;
      f.push(["The rig", r ? esc([r.profile && `profile ${r.profile}`, r.mode && `mode ${r.mode}`, r.eq && `room correction ${r.eq}`, r.source].filter(Boolean).join(" · "))
        : NOT(room ? "theater-ctld's status couldn't be read" : "no recorder")]);
      f.push(["Loudest sent to each speaker", room?.loudest ? Object.entries(room.loudest).map(([k, v]) => `${esc(k)} ${v.toFixed(1)}`).join(" · ") + ` dBFS<br><span class="why">peak after EQ and bass management, as it left for the amplifier; not what reached the seat</span>`
        : NOT(room?.why || "no recorder")]);
      f.push(["Clipped samples", room && typeof room.clipped === "number" ? num(room.clipped) : NOT(room ? "CamillaDSP's count couldn't be read at both ends" : "no recorder")]);
      f.push(["Dropped frames", typeof rc.drops === "number" ? `${num(rc.drops)}${typeof rc.dec_drops === "number" ? ` · ${num(rc.dec_drops)} by the decoder` : ""}` : NOT("mpv didn't report it")]);
      f.push(["Stalls", typeof rc.stalls === "number" ? `${num(rc.stalls)}${rc.stalled_s ? ` · ${fmtSecs(rc.stalled_s)} waiting` : ""}<br><span class="why">the picture waited for the file for 2 s or more, other than just after a jump</span>` : NOT("")]);
    }
  }
  const total = (runtimeMin || 0) * 60;
  const scored = sh.scored ? `${fmtSecs(sh.scored)}${total ? ` of ${fmtLong(total)}` : ""} written down` : "nothing yet";
  f.push(["Score", sh.recording ? scored + `<br><span class="why">what each speaker was sent, second by second, from the showings so far</span>` : `${scored} · ${NOT("recording is off (scores or rig_url in foyer.ini)")}`]);
  if (sh.records?.length) f.unshift(["New record", sh.records.map((r) => `<b class="rec-badge">${esc(r.label)}</b>${r.text ? ` ${esc(r.text)}` : ""}`).join("<br>")
    + `<br><span class="why">beaten by this showing; all of them on the <a href="#/tickets">ticket wall</a></span>`]);
  return `<div class="section" id="showing"><h2>Last showing<span class="why">what the room was sent, read from the chain</span></h2>
    <div class="facts">${f.map(([k, v]) => `<div class="fact"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("")}</div></div>`;
}

// who's on screen (research only): get this film's cast ready, so a pause names them
function inSceneHtml(d) {
  const f = d.faces; const id = d.summary.id;
  const why = f.ready ? `ready · ${f.cast} of the cast can be named when you pause` : f.building ? "getting the cast ready…" : "pause the film to see who's on screen";
  return `<div class="section" id="in-scene"><h2>In-scene<span class="why">${why} · research only</span></h2>
    <div class="btns"><button class="btn small ghost" data-faces-build="${id}"${f.ready || f.building ? " disabled" : ""}>${f.ready ? "✓ In-scene ready" : f.building ? "Building in-scene…" : "✦ Build in-scene"}</button></div></div>`;
}

// ---------------------------------------------------------------- the score: picture and sound lanes across the film
const LANE = { mix: 150, sub: 18, pic: 96, colour: 14, gap: 6, axis: 18 };
const MIXC = { screen: "#e8a33d", surrounds: "#3fb8af", ceiling: "#a08cff", sub: "#f0605a", dark: "#1a2147", line: "#fff6e5" };
// a picture's colour made legible on the page: its hue, more saturated, and as light as `v` (0..1) at the least
function vividRGB(r, g, b, v, sat) {
  r /= 255; g /= 255; b /= 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  let h = 0; if (d) h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  const s2 = Math.min(1, (mx ? d / mx : 0) * sat), v2 = Math.max(v, Math.min(1, mx * 1.6));
  const f = (n) => { const k = (n + h) % 6; return v2 - v2 * s2 * Math.max(0, Math.min(k, 4 - k, 1)); };
  return `rgb(${Math.round(f(5) * 255)},${Math.round(f(3) * 255)},${Math.round(f(1) * 255)})`;
}
async function initLanes(id, d) {
  let L; try { L = await api(`/api/lanes/${id}`); } catch { $("#score")?.remove(); return; }
  const cv = $("#lanes-cv"); if (!cv) return;
  const pic = L.picture, snd = L.sound, dur = L.dur || 1;
  const notes = [];
  notes.push("The coloured bands are where the sound sat: in each stretch, how the sound sent to the screen, surround and ceiling speakers was split between them. Below, the sub's level against the rest of this film.");
  if (pic) notes.push(`Picture: in each stretch, how much of the preview thumbnails (one every ${pic.interval} s) is near black (navy, from the bottom: the stretches a projector shows worst) and how much is lit, in its colour; the line is how bright it is, and the row below how colourful, each against the rest of this film. From the thumbnails' coded values, not light measured on the screen, from ${esc(pic.name || "the best copy")}.`);
  else notes.push("Picture: no seekthumbs thumbnails for this film yet.");
  const ren = L.render || {};
  if (snd?.source === "rendered") {
    const how = snd.decoded
      ? `ffmpeg decoded the film's own ${esc(snd.track || "mix")} from ${esc(snd.name || "a copy")} onto the speakers it plays on (${esc(snd.decoded.fold)}), without playing it. The mix has no ceiling, so Ceiling stays empty: in the theatre the bed upmix adds some, which isn't modelled here`
      : `Omniphony's renderer${snd.engine ? ` ${esc(snd.engine)}` : ""} worked the film's own ${esc(snd.track || "object track")} of ${esc(snd.name || "a copy")} out for the measured layout, without playing it`;
    notes.push(`Sound: rendered from the file, not recorded${snd.sampled ? `, and sampled: ${snd.sampled.kept} s of every ${snd.sampled.every} s were rendered, and each is held until the next, so short moments between them are missed` : ""}. ${how}. Levels are before room EQ, bass management (Sub is the LFE channel alone) and mpv's volume${snd.sampled ? "" : ", so they read louder than a showing"}. A recorded showing takes its place once it covers half the film.`);
  }
  else notes.push(snd ? `Sound: as sent to the amplifiers (after EQ, and after mpv's volume), from ${snd.showings} showing${snd.showings === 1 ? "" : "s"} covering ${fmtSecsLong(snd.secs)}. Gaps weren't recorded.`
    : "Sound: no showing recorded yet. The Score fills in as you watch, when the sound goes through CamillaDSP.");
  const renLine = () => ren.state === "busy" ? `Rendering the ${esc(ren.track || "track")} now${ren.progress != null ? ` (${Math.round(ren.progress * 100)}%)` : ""}, while nothing plays.`
    : ren.state === "queued" ? "Waiting to render: it starts when nothing is playing."
    : ren.error ? `The last render failed: ${esc(ren.error)}` : "";
  const whole = !!ren.have?.sampled;           // sampled already: offer the whole file
  const renBtn = ren.can && !ren.state && (!ren.have || whole) && snd?.source !== "recorded"
    ? ` <button class="btn small ghost" id="lanes-render" data-full="${whole ? 1 : ""}" title="${whole ? "Read the whole file and render every second" : `${ren.decoded ? "Decode" : "Render"} its ${esc(ren.track || "track")} ${ren.decoded ? "with ffmpeg" : "with orender"}, without playing it`}">${whole ? "Render it all (reads the whole file)" : "Render the sound lanes"}</button>` : "";
  if (!snd && ren.why && !ren.can) notes.push(`Rendering: ${esc(ren.why)}.`);
  if (renLine() || renBtn) notes.push(renLine() + renBtn);
  $("#lanes-note").innerHTML = notes.join("<br>");
  $("#lanes-render")?.addEventListener("click", async (e) => {
    e.target.disabled = true;
    let r; try { r = await api("/api/render", { id, full: !!e.target.dataset.full }); } catch { toast("Foyer didn't answer"); e.target.disabled = false; return; }
    if (!r.ok) { toast(r.error, 6000); e.target.disabled = false; return; }
    toast("Queued: the sound lanes are rendered when nothing is playing. Come back to this page later.", 5000);
    e.target.replaceWith(document.createTextNode("Waiting to render: it starts when nothing is playing."));
  });
  const scenes = (d.scenes || []).filter((x) => x.season == null);
  const H = LANE.mix + LANE.gap + LANE.sub + LANE.gap + LANE.pic + LANE.gap + LANE.colour + LANE.gap + LANE.axis;
  const ySub = LANE.mix + LANE.gap, yPic = ySub + LANE.sub + LANE.gap, yCol = yPic + LANE.pic + LANE.gap;
  const mx = snd?.mix || null;
  // the sub against its own range in this film: its quietest twentieth up to its loudest
  const subs = mx ? mx.sub.filter((v) => v != null && v > -119).sort((a, b) => a - b) : [];
  const subLo = subs.length ? subs[Math.floor(subs.length * 0.05)] : 0, subHi = subs.length ? subs[subs.length - 1] : 1;
  const subRel = (v) => (v == null || v <= -119 || subHi <= subLo) ? 0 : Math.max(0, Math.min(1, (v - subLo) / (subHi - subLo)));
  // the picture per column, from the thumbnails in it: mean colour, brightness, colourfulness, near-black share
  const picAt = (s0, s1) => {
    if (!pic) return null;
    const rs = []; for (let i = Math.floor(s0 / pic.interval); i < Math.min(pic.rows.length, Math.ceil(s1 / pic.interval)); i++) if (pic.rows[i]) rs.push(pic.rows[i]);
    if (!rs.length) return null;
    const m = (j) => rs.reduce((a, r) => a + r[j], 0) / rs.length;
    return { rgb: [m(0), m(1), m(2)], bright: m(3), colour: m(4), black: m(5) / 100 };
  };
  const dstep = mx ? mx.step : pic ? Math.max(pic.interval, Math.ceil(dur / 240)) : 60;
  const cols = []; for (let s0 = 0; s0 < dur; s0 += dstep) cols.push(picAt(s0, s0 + dstep));
  const range = (k, lo, hi) => { const v = cols.filter(Boolean).map((c) => c[k]).sort((a, b) => a - b); return v.length ? [v[Math.floor(v.length * lo)], v[Math.min(v.length - 1, Math.floor(v.length * hi))]] : [0, 1]; };
  const [bLo, bHi] = range("bright", 0, 0.99), [cLo, cHi] = range("colour", 0.05, 0.99);
  const rel = (v, lo, hi) => hi > lo ? Math.max(0, Math.min(1, (v - lo) / (hi - lo))) : 0;
  let cur = null;
  const secAt = (x, w) => Math.max(0, Math.min(dur - 1, Math.round((x / w) * dur)));
  function draw() {
    const w = cv.clientWidth, dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(w * dpr); cv.height = Math.round(H * dpr); cv.style.height = H + "px";
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, H);
    const X = (s) => (s / dur) * w;
    g.fillStyle = "rgba(255,255,255,.045)"; g.fillRect(0, 0, w, LANE.mix); g.fillRect(0, ySub, w, LANE.sub);
    if (mx) {
      // the mix: screen from the bottom, then surrounds, then ceiling, each a stretch's share; gaps stay empty
      const runs = []; let run = [];
      mx.share.screen.forEach((v, i) => { if (v == null) { if (run.length) runs.push(run); run = []; } else run.push(i); });
      if (run.length) runs.push(run);
      const yOf = (f) => LANE.mix * (1 - f);
      runs.forEach((ix) => {
        const xs = ix.map((i) => [X(i * mx.step), X(Math.min(dur, (i + 1) * mx.step))]);
        [["screen", 0], ["surrounds", 1], ["ceiling", 2]].forEach(([k, n]) => {
          const lo = ix.map((i) => ["screen", "surrounds", "ceiling"].slice(0, n).reduce((a, q) => a + mx.share[q][i], 0));
          const hi = ix.map((i, j) => lo[j] + mx.share[k][i]);
          // through each column's middle, squared off where a run starts and ends
          const pts = (ys) => [[xs[0][0], ys[0]], ...ix.map((_, j) => [(xs[j][0] + xs[j][1]) / 2, ys[j]]), [xs[ix.length - 1][1], ys[ix.length - 1]]];
          const top = pts(hi), bot = pts(lo).reverse();
          g.beginPath();
          top.forEach(([a, f], j) => (j ? g.lineTo(a, yOf(f)) : g.moveTo(a, yOf(f))));
          bot.forEach(([a, f]) => g.lineTo(a, yOf(f)));
          g.closePath(); g.fillStyle = MIXC[k]; g.globalAlpha = 0.92; g.fill(); g.globalAlpha = 1;
        });
      });
      // the sub: brighter where it works harder, against the rest of this film
      g.fillStyle = MIXC.sub;
      mx.sub.forEach((v, i) => { if (v == null) return; g.globalAlpha = Math.max(0.05, Math.pow(subRel(v), 1.6)); g.fillRect(X(i * mx.step), ySub, Math.max(1, X(mx.step) + 0.4), LANE.sub); });
      g.globalAlpha = 1;
    } else if (!snd) {
      g.fillStyle = "#77736c"; g.font = "12px system-ui, sans-serif"; g.fillText("No sound measured yet", 10, LANE.mix / 2 + 4);
    }
    // the picture: lit from the top in its colour, near black from the bottom in navy, and its brightness as a line
    g.fillStyle = "rgba(255,255,255,.045)"; g.fillRect(0, yPic, w, LANE.pic); g.fillRect(0, yCol, w, LANE.colour);
    const line = [];
    cols.forEach((c, i) => {
      if (!c) return;
      const x0 = X(i * dstep), bw = Math.max(1, X(dstep) + 0.4), yb = yPic + LANE.pic * (1 - c.black);
      const fb = rel(c.bright, bLo, bHi);
      g.fillStyle = vividRGB(...c.rgb, 0.2 + 0.7 * fb, 1.2); g.fillRect(x0, yPic, bw, yb - yPic);
      g.fillStyle = MIXC.dark; g.fillRect(x0, yb, bw, yPic + LANE.pic - yb);
      line.push([X((i + 0.5) * dstep), yPic + LANE.pic * (1 - fb)]);
      const fc = rel(c.colour, cLo, cHi);
      g.globalAlpha = Math.max(0.05, Math.pow(fc, 1.4)); g.fillStyle = vividRGB(...c.rgb, 0.7, 1.8); g.fillRect(x0, yCol, bw, LANE.colour); g.globalAlpha = 1;
    });
    if (line.length) { g.beginPath(); line.forEach(([a, b], j) => (j ? g.lineTo(a, b) : g.moveTo(a, b))); g.strokeStyle = MIXC.line; g.globalAlpha = 0.85; g.lineWidth = 1.2; g.stroke(); g.globalAlpha = 1; }
    // scenes, and the time axis
    scenes.forEach((x) => { const sx = X(x.pos); g.fillStyle = "rgba(244,241,234,.35)"; g.fillRect(Math.round(sx), 0, 1, yCol + LANE.colour); g.fillStyle = "#f6d690"; g.beginPath(); g.moveTo(sx - 4, 0); g.lineTo(sx + 4, 0); g.lineTo(sx, 6); g.fill(); });
    const yA = H - LANE.axis + 12; g.fillStyle = "#77736c"; g.font = "11px system-ui, sans-serif";
    const every = dur > 7200 ? 1800 : dur > 2400 ? 900 : 300;
    for (let s = 0; s < dur; s += every) { const sx = X(s); g.fillRect(sx, H - LANE.axis, 1, 4); if (sx < w - 40) g.fillText(fmtTime(s), sx + 3, yA); }
    if (cur != null) { g.fillStyle = "rgba(244,241,234,.85)"; g.fillRect(Math.round(X(cur)), 0, 1, H - LANE.axis); }
  }
  const pct = (v) => `${Math.round(v * 100)}%`;
  function tip(sec, px) {
    const t = $("#lanes-tip"); if (sec == null) { t.hidden = true; return; }
    const lines = [`<b>${fmtTime(sec)}</b>`];
    const m = mx ? Math.floor(sec / mx.step) : null;
    if (mx && mx.share.screen[m] != null) {
      lines.push(`<span style="color:${MIXC.screen}">Screen ${pct(mx.share.screen[m])}</span> · <span style="color:${MIXC.surrounds}">Surrounds ${pct(mx.share.surrounds[m])}</span> · <span style="color:${MIXC.ceiling}">Ceiling ${pct(mx.share.ceiling[m])}</span>`);
      lines.push(`<span style="color:${MIXC.sub}">Sub</span> ${mx.sub[m] <= -119 ? "silent" : `${mx.sub[m].toFixed(1)} dB`} · all ${mx.total[m] <= -119 ? "silent" : `${mx.total[m].toFixed(1)} dB`}`);
    } else lines.push(snd ? (snd.source === "rendered" ? "Sound: nothing rendered here" : "Sound: not recorded here") : "Sound: not measured yet");
    const r = pic && pic.rows[Math.min(pic.rows.length - 1, Math.floor(sec / pic.interval))];
    lines.push(pic ? (r ? `Picture: brightness ${Math.round(r[3] / 10)}% · colourful ${r[4]} · ${r[5]}% near black` : "Picture: no thumbnail here") : "Picture: no thumbnails");
    const b = snd ? Math.floor(sec / snd.step) : null;
    if (snd && snd.vol[b] != null) lines.push(snd.vol[b] === 0 ? "mpv was muted here" : `mpv's volume was ${snd.vol[b]}% here`);
    const sc = scenes.find((x) => Math.abs(x.pos - sec) <= Math.max(10, dur / 300)); if (sc) lines.push(`Scene: ${esc(sc.name)}`);
    lines.push(`<span class="why">click or Enter: play from here</span>`);
    t.innerHTML = lines.join("<br>"); t.hidden = false;
    const w = cv.clientWidth; t.style.left = Math.min(Math.max(0, px - 130), w - 270) + "px";
  }
  const go = (sec) => play(id, { release: pic?.release || undefined, at: sec, label: `From ${fmtTime(sec)}` });
  cv.addEventListener("mousemove", (e) => { const r = cv.getBoundingClientRect(); cur = secAt(e.clientX - r.left, r.width); draw(); tip(cur, e.clientX - r.left); });
  cv.addEventListener("mouseleave", () => { if (document.activeElement !== cv) { cur = null; draw(); tip(null); } });
  cv.addEventListener("click", (e) => { const r = cv.getBoundingClientRect(); go(secAt(e.clientX - r.left, r.width)); });
  cv.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 60 : (mx ? mx.step : pic ? pic.interval : 10);
    const k = { ArrowRight: step, ArrowLeft: -step, Home: -dur, End: dur }[e.key];
    if (k != null) { e.preventDefault(); cur = Math.max(0, Math.min(dur - 1, (cur ?? 0) + k)); draw(); tip(cur, (cur / dur) * cv.clientWidth); }
    else if (e.key === "Enter" && cur != null) { e.preventDefault(); go(cur); }
  });
  cv.addEventListener("blur", () => { cur = null; draw(); tip(null); });
  let rt; window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { if (document.body.contains(cv)) draw(); }, 120); });
  draw();
}
const fmtSecsLong = (n) => (n < 90 ? `${Math.round(n)} s` : fmtLong(n));

async function vTitle(r) {
  const id = r.parts[1];
  const s = S.byId.get(id);
  if (s && !S.detailCache.has(id)) view.innerHTML = `<div class="detail-hero"><div class="bg" style="background-image:url('${esc(img(s.b, "w1280") || thumb(s) || "")}')"></div></div>`;
  let d;
  try { d = await api(`/api/title/${id}`); } catch (e) { view.innerHTML = `<div class="page"><div class="empty">This title is gone from the library.</div></div>`; return; }
  S.detailCache.set(id, d);
  const sm = d.summary; const m = d.meta || {};
  const bg = img(m.backdrop || sm.b, "w1280") || thumb(sm) || "";
  const poster = img(m.poster || sm.p, "w500") || thumb(sm);
  const rels = d.releases || [];
  const flat = rels.filter((x) => !x.is3d); const three = rels.filter((x) => x.is3d);
  const best = flat[0] || rels[0];
  let primary = "", secondary = "";
  if (d.kind === "show") {
    const nx = sm.nx; const label = nx ? `${sm.pr ? "Resume" : "Play"} S${nx.s} E${nx.e}` : "Play S1 E1";
    primary = `<button class="btn primary" data-play="${id}">${PLAY}${label}</button>`;
  } else if (best) {
    const go = d.resume;                             // the copy watched last, which may be neither the best one nor flat
    if (go) {
      primary = `<button class="btn primary" data-play="${id}">${PLAY}Resume${go.is3d && flat.length ? " in 3D" : ""} <span class="sub">${fmtTime(go.pos)}</span></button>`;
      secondary = `<button class="btn" data-play="${id}" data-args='${esc(JSON.stringify({ start: "begin", mode: go.is3d ? "3d" : undefined }))}'>Start over</button>`;
    } else primary = `<button class="btn primary" data-play="${id}" data-args='${esc(JSON.stringify({ start: "begin" }))}'>${PLAY}Play</button>`;
  }
  const in3d = d.resume?.is3d;                       // then the main button is the 3D one, and this one offers the flat film
  const other = three.length && flat.length ? `<button class="btn" data-play="${id}" data-args='${esc(JSON.stringify({ mode: in3d ? "2d" : "3d" }))}'>${in3d ? "Play in 2D"
    : `<span class="badge d3">3D</span>${d.resume3d ? `Resume in 3D <span class="sub">${fmtTime(d.resume3d.pos)}</span>` : "Play in 3D"}`}</button>` : "";
  const trailer = m.trailer ? `<a class="btn" href="https://www.youtube.com/watch?v=${esc(m.trailer)}" target="_blank" rel="noopener noreferrer">Trailer ↗</a>` : "";
  const wl = `<button class="btn${sm.wl ? " on" : ""}" data-wl="${id}">${sm.wl ? CHECK : PLUS}My List</button>`;
  const prog = ["film", "concert"].includes(d.kind) && best && !sm.dead ? `<button class="btn" data-programme="${id}" title="Your reel, then this film from the start, with an interval in a quiet stretch near the middle once the film has a recorded score">Programme</button>` : "";
  const watched = d.kind !== "show" ? `<button class="btn${sm.w ? " on" : ""}" data-watched="${id}" data-on="${sm.w ? 0 : 1}">${CHECK}${sm.w ? "Watched" : "Mark watched"}</button>` : "";
  const fix = ["film", "show", "concert"].includes(d.kind) ? `<button class="btn ghost small" data-fix="${id}">Wrong film? Fix match</button>` : "";
  const playsAs = best && !sm.dead && d.kind !== "show" && best.reasons?.length ? `<p class="plays-as">Plays: <b>${esc(best.reasons.join(" · "))}</b></p>` : "";
  const going = d.resume && best && d.resume.release !== best.id && rels.find((x) => x.id === d.resume.release);
  const resumes = going ? `<p class="plays-as">Resume goes on with the copy you were watching: <b>${esc(going.name)}</b></p>` : "";
  // unreadable here: your addons may know a copy that works. It joins this page once the mount shows it
  const seek = sm.dead && S.labels.find && m.tmdb_id ? `${m.kind === "tv" ? "tv" : "movie"}-${m.tmdb_id}` : "";
  if (seek) FOUND.set(seek, { id: m.tmdb_id, kind: m.kind === "tv" ? "tv" : "movie", title: sm.t, year: sm.y, overview: m.overview || "" });
  const again = seek ? `<div class="btns" style="margin-top:12px"><button class="btn small gold" data-find="${seek}">Find another copy</button></div>` : "";
  const gone = sm.dead ? `<p class="plays-as">None of the copies here can be read right now. Foyer tries them again every day.</p>${again}` : "";
  const info = `<div class="detail-info">
      ${m.logo ? `<img class="hero-logo" src="${esc(img(m.logo, "w500"))}" alt="${esc(sm.t)}">` : `<h1>${esc(sm.t)}</h1>`}
      ${m.original_title && m.original_title !== sm.t ? `<div class="ot">${esc(m.original_title)}</div>` : ""}
      <div class="meta-line">${heroMeta({ ...sm, rt: m.runtime || sm.rt })}${m.lang && m.lang !== "en" ? `<span>${esc(LANGS[m.lang] || m.lang)}</span>` : ""}</div>
      <div class="badges">${badgesOf(sm, 8)}${sm.q?.up ? `<span class="badge warn" title="Some versions carry an added Atmos/DTS:X remix">ADDED MIX IN SOME VERSIONS</span>` : ""}</div>
      ${m.tagline ? `<p class="tagline">${esc(m.tagline)}</p>` : ""}
      <p class="overview">${esc(m.overview || sm.tg || "")}</p>
      <div class="btns">${primary}${secondary}${other}${prog}${wl}${watched}${trailer}</div>${gone}${resumes}${going ? playsAs.replace("Plays:", "Best version:") : playsAs}
      <div style="margin-top:14px">${fix}</div></div>`;
  // the score, its story shape and songs come under the scenes
  let score = "";
  if (d.lanes) score += `<div class="section" id="score"><h2>Score<span class="why" id="lanes-why">where the sound sat across the film, and what the picture did</span><a class="h2-link" href="#/room?id=${id}">See it in the room ›</a></h2>
    <div class="lanes" id="lanes"><div class="lanes-names" aria-hidden="true"><div class="ln-mix"><span style="color:#a08cff">Ceiling</span><span style="color:#3fb8af">Surrounds</span><span style="color:#e8a33d">Screen</span></div><span class="ln-sub" style="color:#f0605a">Sub</span><div class="ln-pic"><span style="color:#f3c77e">Lit</span><span style="color:#fff6e5">Brightness</span><span style="color:#8ea0ff">Near black</span></div><span class="ln-colour" style="color:#e9b8ff">Colourful</span></div>
    <div class="lanes-plot"><canvas id="lanes-cv" tabindex="0" role="img" aria-label="The film's score: where the sound sat, between screen, surrounds and ceiling, the sub, and the picture: how much is near black, its colour, brightness and colourfulness. Arrow keys move along it, Enter plays from there."></canvas><div class="lanes-tip" id="lanes-tip" hidden></div></div></div>
    <p class="lanes-note" id="lanes-note"></p></div>`;
  if (d.lanes && !d.seasons) score += `<div class="section" id="shape" hidden></div>`;
  if (["film", "concert"].includes(d.kind)) score += `<div class="section" id="songs" hidden></div>`;
  let html = `<div class="detail-hero"><div class="bg" style="background-image:url('${esc(bg)}')"></div>
    <div class="detail-body">${poster ? `<div class="detail-poster"><img src="${esc(poster)}" alt=""></div>` : ""}${info}</div></div>`;
  if (d.seasons && d.scenes?.length) html += `<div class="section" id="scenes"><h2>Scenes<span class="why">the episodes' showpiece moments — play starts right there</span></h2>
    <div class="rail-wrap"><div class="rail" style="padding-left:0">${d.scenes.map((x) => sceneCard(x, { edit: true, film: false })).join("")}</div></div>
    <div class="btns" style="margin-top:12px"><button class="btn small ghost" data-scene-auto="${d.summary.id}">✦ Auto-find scenes</button></div></div>`;
  else if (d.seasons) html += `<div class="section" id="scenes"><h2>Scenes<span class="why">check your scene book for this series</span></h2>
    <div class="btns"><button class="btn small ghost" data-scene-auto="${d.summary.id}">✦ Auto-find scenes</button></div></div>`;
  if (d.seasons) html += score + seasonsHtml(d, r.q.s);
  if (["film", "concert"].includes(d.kind) && rels.length) html += scenesHtml(d, best || rels[0]);
  if (!d.seasons) html += score;
  if (d.faces) html += inSceneHtml(d);
  if (d.clips?.length) html += `<div class="section"><h2>Reference clips<span class="why">from your Movie-Demos</span></h2><div class="rail-wrap"><div class="rail" style="padding-left:0">${d.clips.map((c) => wideCard(c, { sub: c.fmt })).join("")}</div></div></div>`;
  if (d.showing) html += showingHtml(d.showing, sm.rt || m.runtime);
  if (rels.length) html += versionsHtml(d, flat, three);
  if (m.cast?.length) html += `<div class="section"><h2>Cast</h2><div class="cast">${m.cast.map((c) => `<a class="person" href="#/p/${encodeURIComponent(c.name)}">
      <div class="face">${c.photo ? `<img loading="lazy" src="${esc(img(c.photo, "w185"))}" alt="">` : ph({ t: c.name })}</div><div class="nm">${esc(c.name)}</div><div class="rl">${esc(c.role || "")}</div></a>`).join("")}</div></div>`;
  html += factsHtml(d);
  const sim = similar(sm);
  if (sim.length) html += `<div class="section"><h2>More like this</h2><div class="grid">${sim.map(posterCard).join("")}</div></div>`;
  view.innerHTML = html;
  if (d.lanes) initLanes(id, d);
  if (d.lanes && !d.seasons) initShape(id);
  if (["film", "concert"].includes(d.kind)) initSongs(id);
  if (r.q.at) requestAnimationFrame(() => document.getElementById(r.q.at)?.scrollIntoView({ block: "start" }));   // #/t/<id>?at=versions
}
function scenesHtml(d, base) {
  const list = d.scenes || [];
  return `<div class="section" id="scenes"><h2>Scenes<span class="why">${list.length ? "jump straight to the moment" : "mark the moments you show off — Dune's sandworm, a race, a battle"}</span></h2>
    ${list.length ? `<div class="grid wide" style="margin-bottom:16px">${list.map((x) => sceneCard(x, { edit: true, film: false })).join("")}</div>` : ""}
    <div class="btns"><button class="btn small" data-scene-add="${d.summary.id}" data-rel="${base.id}">＋ Add a scene</button>
      <button class="btn small ghost" data-scene-auto="${d.summary.id}">✦ Auto-find scenes</button>
      ${base.disc ? "" : `<button class="btn small ghost" data-chapters="${base.id}" data-tid="${d.summary.id}">Chapters in this version</button>`}</div>
    <div id="chapters"></div>
    <p style="color:var(--dim);font-size:13px;margin-top:12px">While watching, press <b style="color:var(--muted)">M</b> in the player to mark the moment; it lands here as “Scene at …” for you to rename.</p></div>`;
}
function sceneModal(tid, x, rel) {
  const d = S.detailCache.get(tid) || {};
  const sugg = (d.clips || []).map((c) => c.t).filter((n) => !(d.scenes || []).some((y) => y.name === n));
  openModal(`<h3>${x ? "Edit scene" : "Add a scene"}</h3>
    <p>${x ? "" : "Name the moment and where it starts. The time is for the version shown first on this page."}</p>
    <div class="row-in"><input type="text" id="scn" placeholder="e.g. Sandworm attack" value="${esc(x ? x.name : "")}" style="min-width:0">
      <input type="text" id="sct" placeholder="h:mm:ss" title="Where it starts" value="${esc(x ? fmtTime(x.pos) : (S.now.playing && S.now.id === tid ? fmtTime(S.now.pos) : ""))}" style="flex:0 0 110px;min-width:0">
      <input type="text" id="sce" placeholder="ends at" title="Where it ends, for your reel. You can leave this empty" value="${esc(x?.end ? fmtTime(x.end) : "")}" style="flex:0 0 110px;min-width:0"></div>
    <p style="margin:0;font-size:12.5px">The end is where the scene stops in your reel. Played by itself, a scene runs on.</p>
    ${sugg.length ? `<p style="margin:4px 0 0">From your clips: ${sugg.map((n) => `<button class="chip" data-sugg="${esc(n)}" style="height:28px;margin:3px 2px">${esc(n)}</button>`).join("")}</p>` : ""}
    <div style="margin-top:18px;display:flex;gap:8px"><button class="btn small gold" id="scsave">Save</button>
      ${x ? `<button class="btn small" id="sctry">${PLAY}Try it</button><button class="btn small ghost" id="scdel" style="color:var(--red)">Delete</button>` : ""}
      <button class="btn small ghost" id="scclose">Cancel</button></div><p id="scerr" style="color:var(--red)"></p>`);
  $("#scn").focus();
  $("#modal-card").onclick = (e) => { const b = e.target.closest("[data-sugg]"); if (b) $("#scn").value = b.dataset.sugg; };
  $("#scclose").onclick = closeModal;
  const save = () => {
    const pos = parseTime($("#sct").value);
    if (pos == null || !$("#sct").value.trim()) { $("#scerr").textContent = "Give the time as h:mm:ss or m:ss, e.g. 1:52:10"; return; }
    const endText = $("#sce").value.trim(), end = endText ? parseTime(endText) : null;
    if (endText && (end == null || end <= pos)) { $("#scerr").textContent = "The end has to be a time after the start, or left empty"; return; }
    const body = x ? { action: "edit", id: tid, sid: x.sid, name: $("#scn").value, pos, end } : { action: "add", id: tid, release: rel, name: $("#scn").value, pos, end };
    refreshAfter(async () => { await api("/api/scene", body); closeModal(); toast(x ? "Scene saved" : "Scene added"); });
  };
  $("#scsave").onclick = save;
  $("#sct").onkeydown = $("#scn").onkeydown = $("#sce").onkeydown = (e) => { if (e.key === "Enter") save(); };
  if (x) {
    $("#sctry").onclick = () => { const pos = parseTime($("#sct").value); if (pos != null) play(tid, { release: x.release, at: pos, label: x.name }); };
    $("#scdel").onclick = () => refreshAfter(async () => { await api("/api/scene", { action: "delete", id: tid, sid: x.sid }); closeModal(); toast("Scene deleted"); });
  }
}
async function showChapters(rid, tid, btn) {
  const box = $("#chapters");
  if (box.innerHTML) { box.innerHTML = ""; return; }
  btn.disabled = true; box.innerHTML = `<p style="color:var(--dim)">Reading chapters…</p>`;
  const ch = await api(`/api/chapters/${rid}`).catch(() => []);
  btn.disabled = false;
  box.innerHTML = ch.length ? `<div class="chapters">${ch.map((c) => `<div class="chap"><span class="ct">${fmtTime(c.pos)}</span><span class="cn">${c.name ? esc(c.name) : `Chapter ${c.n}`}</span>
      <button data-play="${tid}" data-args='${esc(JSON.stringify({ release: rid, at: c.pos }))}'>${PLAY}</button>
      <button data-chap-save="${tid}" data-rel="${rid}" data-pos="${c.pos}" data-name="${esc(c.name)}" title="Keep as a scene">＋</button></div>`).join("")}</div>`
    : `<p style="color:var(--dim)">This version has no chapters.</p>`;
}
function versionsHtml(d, flat, three) {
  const one = (x) => {
    const h = x.hist || {};
    const sub = [fmtSize(x.size), x.dur ? fmtTime(x.dur) : "", x.video?.h ? `${x.video.w}×${x.video.h}` : "", x.edition, x.group ? `by ${x.group}` : "",
      (h.watched ? "watched" : h.pos ? `stopped at ${fmtTime(h.pos)}` : "") + ((h.watched || h.pos) && h.carried ? ", in a copy that's gone" : ""), (x.copies || []).length ? `also in ${x.copies.length} other folder` : ""].filter(Boolean);
    const tracks = (x.tracks || []).map((t) => `<div class="trk"><span class="n">${t.aid}</span><span class="d">${esc(t.desc)}</span><span class="l">${esc(t.lang)}</span>
      <span class="tt">${esc(t.title)}</span>${t.original ? `<span class="badge gold">ORIGINAL</span>` : ""}${t.added ? `<span class="badge warn">ADDED</span>` : ""}${t.default ? `<span class="badge">DEFAULT</span>` : ""}
      <button data-play="${d.summary.id}" data-args='${esc(JSON.stringify({ release: x.id, aid: t.aid, start: "begin" }))}'>Play with this</button>
      <button data-pin="${d.summary.id}" data-rel="${x.id}" data-aid="${t.aid}">Always</button></div>`).join("");
    const pinned = d.pin && d.pin.release === x.id;
    return `<div class="ver${x.rank === 1 || (x.is3d && x === three[0]) ? " best" : ""}${x.available === false ? " dead" : ""}">
      <div class="ver-head"><div class="ver-rank">${x.is3d ? "3D" : x.rank}</div>
        <div><div class="ver-name">${esc(x.name)}</div>
          <div class="ver-sub">${(x.chips || []).map((c) => `<span>${esc(c)}</span>`).join("")}${sub.map((c) => `<span>${esc(c)}</span>`).join("")}</div>
          ${x.reasons ? `<div class="ver-why">★ ${esc(x.reasons.join(" · "))}</div>` : ""}
          ${x.original && !x.reasons ? `<div class="ver-sub" style="margin-top:6px">Original audio: ${esc(x.original)}</div>` : ""}
          ${(x.notes || []).length ? `<div class="ver-note">${esc(x.notes.join(" · "))}</div>` : ""}
          ${x.available === false && x.probe_err ? `<div class="ver-note">${esc(x.probe_err)}</div>` : ""}</div>
        <div class="ver-actions">${tracks ? `<button class="btn small ghost" data-toggle>Tracks</button>` : ""}
          <button class="btn small${pinned ? " on" : ""}" data-pin="${d.summary.id}" data-rel="${pinned ? "" : x.id}">${pinned ? "Default ✓" : "Make default"}</button>
          <button class="btn small" data-play="${d.summary.id}" data-args='${esc(JSON.stringify({ release: x.id, start: "resume", mode: x.is3d ? "3d" : undefined }))}'>${PLAY}Play</button></div></div>
      ${tracks ? `<div class="ver-tracks">${tracks}</div>` : ""}</div>`;
  };
  const why = d.kind === "intro" ? "the grade made for this projector first" : "best first: playable, original sound, then picture";
  return `<div class="section" id="versions"><h2>Versions<span class="why">${flat.length + three.length} · ${why}</span></h2><div class="versions">${flat.map(one).join("")}</div>
    ${three.length ? `<h2 style="font-size:17px;margin:26px 0 12px">3D versions</h2><div class="versions">${three.map(one).join("")}</div>` : ""}</div>`;
}
function seasonsHtml(d, want) {
  const ss = d.seasons; if (!ss.length) return "";
  const cur = ss.find((s) => String(s.n) === want) || ss.find((s) => s.episodes.some((e) => !(e.releases[0]?.hist?.watched))) || ss[0];
  const tabs = `<div class="seasons-tabs">${ss.map((s) => `<button class="chip${s === cur ? " on" : ""}" data-q="s" data-v="${s.n}">${esc(s.name)}</button>`).join("")}</div>`;
  const eps = cur.episodes.map((e) => {
    const r0 = e.releases[0] || {}; const h = r0.hist || {};
    const pr = h.pos && h.dur && !h.watched ? h.pos / h.dur : 0;
    return `<div class="ep" data-play="${d.summary.id}" data-args='${esc(JSON.stringify({ season: e.s, episode: e.e }))}'>
      <div class="still">${e.still ? `<img loading="lazy" src="${esc(img(e.still, "w300"))}" alt="">` : ph({ t: `Episode ${e.e}` })}${pr ? `<div class="prog"><i style="width:${Math.round(pr * 100)}%"></i></div>` : ""}</div>
      <div><div class="et"><span class="no">${e.e}</span>${esc(e.name)}</div><div class="eo">${esc(e.overview || "")}</div>
        ${(d.scenes || []).filter((x) => x.season === e.s && x.episode === e.e).map((x) => `<button class="ep-scene" data-play="${d.summary.id}" data-args='${esc(JSON.stringify({ release: x.release, at: x.pos, label: x.name }))}'>▶ ${esc(x.name)} <span>${fmtTime(x.pos)}</span></button>`).join("")}
        <div class="em">${[e.runtime ? fmtRun(e.runtime) : "", e.air || "", (r0.chips || []).slice(0, 4).join(" · "), e.releases.length > 1 ? `${e.releases.length} versions` : ""].filter(Boolean).join("  ·  ")}</div></div>
      <div class="ea"><button class="chk${h.watched ? " on" : ""}" data-watched="${d.summary.id}" data-on="${h.watched ? 0 : 1}" data-s="${e.s}" data-e="${e.e}" title="Watched">✓</button></div></div>`;
  }).join("");
  return `<div class="section"><h2>Episodes<span class="why">${esc(cur.name)} · ${cur.episodes.length} episodes</span></h2>${tabs}
    <div style="margin:-4px 0 16px"><button class="btn small ghost" data-watched="${d.summary.id}" data-on="1" data-s="${cur.n}">Mark season watched</button></div>
    <div class="episodes">${eps}</div></div>`;
}
function factsHtml(d) {
  const m = d.meta || {}; const sm = d.summary;
  const link = (arr, base) => (arr || []).map((x) => `<a href="${base}${encodeURIComponent(x)}">${esc(x)}</a>`).join(", ");
  const f = [];
  if (m.directors?.length) f.push([d.kind === "show" ? "Created by" : "Director", link(m.directors, "#/p/")]);
  if (m.writers?.length) f.push(["Writers", esc(m.writers.join(", "))]);
  if (m.composer) f.push(["Music", esc(m.composer)]);
  if (m.dop) f.push(["Cinematography", esc(m.dop)]);
  if (m.collection) f.push(["Collection", `<a href="#/c/${encodeURIComponent(m.collection)}">${esc(m.collection)}</a>`]);
  if (sm.sh?.length) f.push(["Shelves", sm.sh.map((g) => `<a href="#/films?g=${encodeURIComponent(g)}">${esc(g)}</a>`).join(", ")]);
  if (sm.cur?.length) f.push(["In your folders", sm.cur.map((c) => `<a href="#/c/${encodeURIComponent(c)}">${esc(c)}</a>`).join(", ")]);
  if (m.studios?.length) f.push(["Studios", esc(m.studios.join(", "))]);
  if (m.networks?.length) f.push(["Network", esc(m.networks.join(", "))]);
  if (m.release_date) f.push([d.kind === "show" ? "First aired" : "Released", esc(m.release_date)]);
  if (m.status) f.push(["Status", esc(m.status)]);
  if (m.budget) f.push(["Budget", "$" + (m.budget / 1e6).toFixed(0) + "M"]);
  if (m.revenue) f.push(["Box office", "$" + (m.revenue / 1e6).toFixed(0) + "M"]);
  if (m.imdb_id) f.push(["Elsewhere", `<a href="https://www.imdb.com/title/${esc(m.imdb_id)}/" target="_blank" rel="noopener noreferrer">IMDb ↗</a> · <a href="https://www.themoviedb.org/${m.kind === "tv" ? "tv" : "movie"}/${m.tmdb_id}" target="_blank" rel="noopener noreferrer">TMDB ↗</a>`]);
  if (!f.length) return "";
  return `<div class="section"><h2>Details</h2><div class="facts">${f.map(([k, v]) => `<div class="fact"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("")}</div></div>`;
}
function similar(s) {
  if (!["film", "concert", "show"].includes(s.k)) return [];
  const pool = S.items.filter((x) => x.id !== s.id && x.k === s.k && !x.dead);
  const score = (x) => (s.c && x.c === s.c ? 50 : 0) + (s.d || []).filter((d) => (x.d || []).includes(d)).length * 25 +
    (s.sh || []).filter((g) => (x.sh || []).includes(g)).length * 6 + (s.g || []).filter((g) => (x.g || []).includes(g)).length * 3 +
    (s.ca || []).slice(0, 5).filter((c) => (x.ca || []).includes(c)).length * 4 + (x.r || 0) * 0.5;
  return pool.map((x) => [score(x), x]).filter((a) => a[0] > 12).sort((a, b) => b[0] - a[0]).slice(0, 12).map((a) => a[1]);
}

// ---------------------------------------------------------------- insights: the library and the watching, drawn
// One colour for what is counted and a grey for what it is counted against; text keeps the text colours. Every mark says
// its figure on hover and on keyboard focus, and the charts that have no figure on each mark come with a table.
const fmtBytes = (b) => (b >= 1e12 ? `${(b / 1e12).toFixed(b >= 1e13 ? 1 : 2)} TB` : b >= 1e9 ? `${(b / 1e9).toFixed(b >= 1e11 ? 0 : 1)} GB` : `${Math.round(b / 1e6)} MB`);
const fmtLong = (sec) => { const m = Math.round(sec / 60); return m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`; };
const num = (n) => Math.round(n).toLocaleString();
const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const tipAttrs = (value, label) => `data-tv="${esc(value)}" data-tl="${esc(label || "")}"`;
const vizTip = document.createElement("div"); vizTip.id = "viz-tip"; vizTip.hidden = true; document.body.append(vizTip);
function showTip(el, x, y) {
  const v = document.createElement("b"), l = document.createElement("span");
  v.textContent = el.dataset.tv; l.textContent = el.dataset.tl;
  if (el.dataset.ti) { const im = document.createElement("img"); im.src = el.dataset.ti; im.alt = ""; im.className = "tip-img"; vizTip.replaceChildren(im, v, l); }
  else vizTip.replaceChildren(v, l);
  vizTip.hidden = false;
  const w = vizTip.offsetWidth, h = vizTip.offsetHeight;
  vizTip.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, x - w / 2))}px`;
  vizTip.style.top = `${y - h - 14 < 8 ? y + 18 : y - h - 14}px`;
}
document.addEventListener("pointermove", (e) => { const t = e.target.closest?.("[data-tv]"); if (t) showTip(t, e.clientX, e.clientY); else vizTip.hidden = true; });
document.addEventListener("focusin", (e) => { const t = e.target.closest?.("[data-tv]"); if (!t) return; const r = t.getBoundingClientRect(); showTip(t, r.left + r.width / 2, r.top); });
document.addEventListener("focusout", () => { vizTip.hidden = true; });
window.addEventListener("scroll", () => { vizTip.hidden = true; }, { passive: true });

function vizCard(title, why, body, opt = {}) {
  return `<section class="viz${opt.wide ? " wide" : ""}"><h2>${esc(title)}${why ? `<span class="why">${esc(why)}</span>` : ""}</h2>${body}</section>`;
}
function vizTable(head, rows) {
  return `<details class="vtable"><summary>As a table</summary><table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></details>`;
}
// ranked bars: one row per thing, longest first unless the things have an order of their own; the figure sits at the bar's end
function rankedBars(rows, fmt = num) {
  rows = rows.filter((r) => r.value > 0);
  if (!rows.length) return `<p class="viz-none">Nothing to show yet.</p>`;
  const max = Math.max(...rows.map((r) => r.value));
  return `<div class="vbars">${rows.map((r) => `<${r.href ? `a href="${esc(r.href)}"` : `div tabindex="0"`} class="vbar" ${tipAttrs(fmt(r.value), r.tip || r.label)}>
    <span class="vb-l">${esc(r.label)}</span><span class="vb-b"><i style="width:${Math.max(0.6, (r.value / max) * 100).toFixed(1)}%"></i><em>${esc(fmt(r.value))}</em></span></${r.href ? "a" : "div"}>`).join("")}</div>`;
}
// columns on one baseline; with `part` each column is split into what is counted (below) and the rest (above)
function columns(cols, opt = {}) {
  const max = Math.max(1, ...cols.map((c) => c.value)), H = 150;
  const px = (v) => (v ? Math.max(2, Math.round((v / max) * H)) : 0);
  return `<div class="vcols">${cols.map((c) => {
    const seen = opt.part ? px(c.part) : 0, rest = px(c.value) - seen;
    return `<${c.href ? `a href="${esc(c.href)}"` : `div tabindex="0"`} class="vcol" ${tipAttrs(c.tipValue || num(c.value), c.tip || c.label)}>
      <span class="vc-n">${c.value ? num(c.value) : ""}</span>
      <span class="vc-stack" style="height:${H}px">${rest > 0 ? `<i class="${opt.part ? "rest" : ""}" style="height:${rest}px"></i>` : ""}${seen ? `<i style="height:${seen}px"></i>` : ""}</span>
      <span class="vc-x">${esc(c.label)}</span></${c.href ? "a" : "div"}>`; }).join("")}</div>
    ${opt.part ? `<div class="vlegend"><span><i></i>${esc(opt.partName)}</span><span><i class="rest"></i>${esc(opt.restName)}</span></div>` : ""}`;
}
// a running total over time: one line, a wash under it, its last figure named at its end. Drawn at the width it is shown
// at (drawGrowth), so its lettering is the page's size on a wide screen and on a narrow one
function growthChart(points, W) {
  if (points.length < 2) return `<p class="viz-none">This fills in as the library grows.</p>`;
  const H = 220, L = 44, R = 58, T = 14, B = 26, max = points[points.length - 1].v;
  const step = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000].find((s) => max / s <= 4) || 10000;
  const top = Math.ceil(max / step) * step;
  const x = (i) => L + (i / (points.length - 1)) * (W - L - R), y = (v) => T + (1 - v / top) * (H - T - B);
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join("");
  const grid = []; for (let v = 0; v <= top; v += step) grid.push(`<line class="g" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text class="t" x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${num(v)}</text>`);
  const fit = Math.max(2, Math.floor((W - L - R) / 70));
  const years = points.map((p, i) => [p, i]).filter(([p, i]) => p.m === 0 || i === 0).filter(([, i], n, a) => !(n === 0 && a[1] && x(a[1][1]) - x(i) < 44))
    .filter((_, n, a) => a.length <= fit || n % Math.ceil(a.length / fit) === 0);
  const bw = (W - L - R) / (points.length - 1), last = points.length - 1;
  return `<svg class="vline" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Titles in the library over time, ${num(max)} now">
    ${grid.join("")}${years.map(([p, i]) => `<text class="t" x="${x(i)}" y="${H - 6}" text-anchor="${i ? "middle" : "start"}">${p.y}</text>`).join("")}
    <path class="a" d="${line}L${x(last)},${y(0)}L${x(0)},${y(0)}Z"/><path class="l" d="${line}"/>
    ${points.map((p, i) => `<g class="vx" ${tipAttrs(`${num(p.v)} titles`, `${p.name}${p.add ? ` · ${p.add} added` : ""}`)} tabindex="0">
      <rect x="${x(i) - bw / 2}" y="${T}" width="${bw}" height="${H - T - B}"/><line x1="${x(i)}" x2="${x(i)}" y1="${T}" y2="${H - B}"/><circle cx="${x(i)}" cy="${y(p.v)}" r="4"/></g>`).join("")}
    <circle class="end" cx="${x(last)}" cy="${y(max)}" r="4.5"/><text class="v" x="${x(last) + 10}" y="${y(max) + 4}">${num(max)}</text></svg>`;
}
const HEAT = ["", "h1", "h2", "h3", "h4"];
// a year of days, a column per week; how long was watched is how bright the day is
function calendar(days, logSince) {
  const today = new Date(); today.setHours(12, 0, 0, 0);
  const start = new Date(today); start.setDate(start.getDate() - 52 * 7 - ((today.getDay() + 6) % 7));      // a Monday, 52 weeks back
  const cells = [], months = []; let lastMonth = -1;
  for (let d = new Date(start), i = 0; d <= today; d.setDate(d.getDate() + 1), i++) {
    const k = dayKey(d), v = days[k], col = Math.floor(i / 7) + 1;
    if (d.getMonth() !== lastMonth && d.getDate() <= 7) { lastMonth = d.getMonth(); months.push(`<span style="grid-column:${col}">${d.toLocaleString(undefined, { month: "short" })}</span>`); }
    const mins = v ? v.secs / 60 : 0, level = mins >= 180 ? 4 : mins >= 90 ? 3 : mins >= 30 ? 2 : mins > 0 ? 1 : 0;
    const when = d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
    const what = v ? (v.secs ? fmtLong(v.secs) : `${v.n} watched`) : "Nothing watched";
    const names = v ? ` · ${v.titles.join(", ")}${v.n > v.titles.length ? "…" : ""}` : "";
    cells.push(`<i class="${v && !v.secs ? "hx" : HEAT[level]}" style="grid-column:${col};grid-row:${((d.getDay() + 6) % 7) + 1}" ${tipAttrs(what, when + names)}${v ? ' tabindex="0"' : ""}></i>`);
  }
  const hollow = Object.values(days).some((v) => !v.secs);
  return `<div class="vcal-wrap"><div class="vcal-months">${months.join("")}</div>
    <div class="vcal-body"><div class="vcal-days"><span>Mon</span><span></span><span>Wed</span><span></span><span>Fri</span><span></span><span></span></div><div class="vcal">${cells.join("")}</div></div></div>
    <div class="vlegend"><span>Less</span><span class="ramp"><i></i><i class="h1"></i><i class="h2"></i><i class="h3"></i><i class="h4"></i></span><span>More time watched</span>
      ${hollow ? `<span><i class="hx"></i>Watched, before Foyer kept a play log: how long isn't known</span>` : ""}</div>`;
}
function weekHours(grid) {
  const max = Math.max(...grid.flat());
  if (!max) return "";
  const names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  return `<div class="vweek"><span></span>${Array.from({ length: 24 }, (_, h) => `<span class="x">${h % 3 ? "" : h}</span>`).join("")}
    ${grid.map((row, d) => `<span class="y">${names[d]}</span>${row.map((s, h) => `<i class="${HEAT[s ? Math.max(1, Math.ceil((s / max) * 4)) : 0]}" ${tipAttrs(s ? fmtLong(s) : "Nothing", `${names[d]}, ${h}:00 to ${h + 1}:00`)}${s ? ' tabindex="0"' : ""}></i>`).join("")}`).join("")}</div>`;
}
function tile(label, value, sub, href) {
  return `<${href ? `a href="${esc(href)}"` : "div"} class="vtile"><span class="k">${esc(label)}</span><b>${esc(value)}</b><span class="s">${esc(sub || "")}</span></${href ? "a" : "div"}>`;
}
// the same few figures Home shows; `lib` and `w` are /api/insights' two halves, absent on Home
function glanceTiles(lib, w) {
  const f = films(), sh = shows(), seen = f.filter((s) => s.w).length;
  const out = [tile("Films", num(f.length), sh.length ? `and ${num(sh.length)} series` : "", "#/films"),
    tile("Watched", f.length ? `${Math.round((seen / f.length) * 100)}%` : "0%", `${num(seen)} of ${num(f.length)} films`, "#/films?w=unwatched")];
  if (lib) out.push(tile("On the disk", fmtBytes(lib.bytes), `${num(lib.files)} files`), tile("Running time", `${num(lib.secs / 3600)} h`, `${(lib.secs / 86400).toFixed(0)} days end to end`));
  if (w) out.push(tile("Time watched", w.secs ? fmtLong(w.secs) : "0 min", w.log_since ? `in ${num(w.sittings)} sitting${w.sittings === 1 ? "" : "s"} since ${new Date(w.log_since * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}` : "the play log starts with the next film"));
  else out.push(S.scenes.length ? tile("Scenes", num(S.scenes.length), S.reel.length ? `${S.reel.length} in your reel` : "to jump straight to", "#/showcase?tab=reference")
      : tile("Started", num(f.filter((s) => s.pr).length), "films you are part-way through", "#/films?w=progress"),
    tile("Unwatched", num(f.length - seen), "films still to see", "#/films?w=unwatched&sort=rating"));
  return out.join("");
}
function drawGrowth() {
  const box = $("#growth");
  if (box && S.growth) box.innerHTML = growthChart(S.growth, Math.max(280, box.clientWidth));
}
let growthT; window.addEventListener("resize", () => { clearTimeout(growthT); growthT = setTimeout(drawGrowth, 150); });
const NIGHTS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
function nightShapes(n) {
  if (!n || !n.films) return `<p class="viz-none">This fills in as you watch films that have a shape${n && n.without ? ` (${n.without} evening${n.without === 1 ? "" : "s"} so far with films whose shape isn't known yet)` : ""}. A sitting of 20 minutes or more counts; after midnight counts for the night before.</p>`;
  const max = Math.max(...n.rows.flatMap((r) => r.nights));
  const grid = `<div class="vweek vnights"><span></span>${NIGHTS.map((d) => `<span class="x">${d}</span>`).join("")}
    ${n.rows.map((r) => `<span class="y">${esc(r.name)}</span>${r.nights.map((v, i) => `<i class="${HEAT[v ? Math.max(1, Math.ceil((v / max) * 4)) : 0]}" ${tipAttrs(v ? `${v} film${v === 1 ? "" : "s"}` : "None", `${r.name} on a ${NIGHTS[i]}`)}${v ? ' tabindex="0"' : ""}></i>`).join("")}`).join("")}</div>`;
  return grid + vizTable(["Shape", ...NIGHTS], n.rows.map((r) => [r.name, ...r.nights.map(String)]))
    + `<p class="viz-none">${n.films} evening${n.films === 1 ? "" : "s"} with a film${n.without ? `; ${n.without} more with films whose shape isn't known yet` : ""}. The shape is the story's where it has been read, else the pictures'.</p>`;
}
async function vInsights() {
  if (lastPath !== "/insights") view.innerHTML = `<div class="page"><div class="page-head"><h1>Insights</h1><span class="sub">Counting…</span></div></div>`;
  let d; try { d = await api("/api/insights"); } catch (e) { view.innerHTML = `<div class="page"><div class="empty">${esc(e.message)}</div></div>`; return; }
  const lib = d.library, w = d.watching, f = films();
  const count = (list, fn) => list.filter(fn).length;
  // watching
  const dayRows = Object.entries(w.days).sort();
  const byMonth = new Map();
  for (const [k, v] of dayRows) { const m = k.slice(0, 7), a = byMonth.get(m) || [0, 0]; a[0] += 1; a[1] += v.secs; byMonth.set(m, a); }
  const calTable = vizTable(["Month", "Days with a film", "Time watched"], [...byMonth].map(([m, [n, s]]) => [m, String(n), s ? fmtLong(s) : "not known"]));
  const hours = weekHours(w.hours);
  const watching = vizCard("When you watch", "the last year, a column per week", calendar(w.days, w.log_since) + calTable, { wide: true })
    + vizCard("Hours of the week", "when the room is in use", hours || `<p class="viz-none">This fills in as you watch. Foyer ${w.log_since ? "began its play log" : "begins its play log with the next film you play"}; before that it only kept where each film stood.</p>`)
    + vizCard("Shapes by night of the week", "the shape of each film you watched, by the night you watched it", nightShapes(w.nights))
    + vizCard("Most time spent with", "since the play log began", rankedBars(w.top.map((x) => ({ label: x.t, value: x.secs, href: x.id ? `#/t/${x.id}` : "", tip: `${x.t} · ${x.n} sitting${x.n === 1 ? "" : "s"}` })), fmtLong));
  // the library
  const added = S.items.filter((s) => ["film", "concert", "show"].includes(s.k) && s.add).map((s) => new Date(s.add * 1000)).sort((a, b) => a - b);
  const points = [];
  if (added.length) {
    let n = 0, i = 0;
    for (let c = new Date(added[0].getFullYear(), added[0].getMonth(), 1), end = new Date(); c <= end; c.setMonth(c.getMonth() + 1)) {
      const next = new Date(c.getFullYear(), c.getMonth() + 1, 1), before = n;
      while (i < added.length && added[i] < next) { n++; i++; }
      points.push({ v: n, add: n - before, y: c.getFullYear(), m: c.getMonth(), name: c.toLocaleString(undefined, { month: "long", year: "numeric" }) });
    }
  }
  const perYear = new Map(); for (const p of points) perYear.set(p.y, p.v);
  const decs = [...new Set(f.map((s) => s.y && Math.floor(s.y / 10) * 10).filter(Boolean))].sort((a, b) => a - b);
  const decCols = decs.map((dec) => { const inDec = f.filter((s) => s.y && Math.floor(s.y / 10) * 10 === dec), seen = count(inDec, (s) => s.w);
    return { label: `${dec}s`, value: inDec.length, part: seen, href: `#/films?dec=${dec}`, tipValue: `${num(inDec.length)} films`, tip: `${dec}s · ${num(seen)} watched, ${num(inDec.length - seen)} not yet` }; });
  const runs = [["Under 90 min", 0, 90], ["90 to 120", 90, 120], ["120 to 150", 120, 150], ["150 to 180", 150, 180], ["Over 3 hours", 180, 1e9]]
    .map(([label, a, b]) => ({ label, value: count(f, (s) => s.rt && s.rt >= a && s.rt < b), tip: `${label}${b < 1e9 && a ? " minutes" : ""}` }));
  const fromMap = (map, key) => Object.entries(map).map(([k, [label, fn]]) => { const n = count(f, fn);
    return { label, value: n, href: `#/films?${key}=${k}`, tip: `${label} · ${num(count(f, (s) => fn(s) && s.w))} of them watched` }; }).sort((a, b) => b.value - a.value);
  const shelves = SHELVES.map((g) => ({ label: g, value: count(f, (s) => (s.sh || []).includes(g)), href: `#/films?g=${encodeURIComponent(g)}`,
    tip: `${g} · ${num(count(f, (s) => (s.sh || []).includes(g) && s.w))} watched` })).sort((a, b) => b.value - a.value);
  const langs = [...new Set(f.map((s) => s.l).filter(Boolean))].map((l) => ({ label: LANGS[l] || l, value: count(f, (s) => s.l === l), href: `#/films?lang=${l}` })).sort((a, b) => b.value - a.value);
  const library = vizCard("The library, growing", "films and series, by the date of their files", `<div id="growth"></div>` + (points.length > 1 ? vizTable(["Year", "Titles by its end"], [...perYear].map(([y, v]) => [String(y), num(v)])) : ""), { wide: true })
    + vizCard("By decade", "and how much of each you have seen", columns(decCols, { part: true, partName: "Watched", restName: "Not yet" })
        + vizTable(["Decade", "Films", "Watched"], decCols.map((c) => [c.label, num(c.value), num(c.part)])))
    + vizCard("How long they run", "films, by running time", columns(runs))
    + vizCard("Picture", "films whose best copy has it; one film can be in several", rankedBars(fromMap(PICTURE, "pic")))
    + vizCard("Sound", "the mix that plays; one film can be in several", rankedBars(fromMap(SOUND, "snd")))
    + vizCard("Shelves", "one film can sit on several", rankedBars(shelves))
    + (langs.length > 1 ? vizCard("Languages", "the film's own", rankedBars(langs.slice(0, 10))) : "");
  // the disk
  const order = ["4K remux", "4K encode", "1080p remux", "1080p and below", "Discs"];
  const disk = vizCard("Where the room on the disk goes", "every file, by what kind of copy it is", rankedBars(order.map((k) => ({ label: k, value: lib.by_picture[k] || 0 })), fmtBytes))
    + vizCard("Largest titles", "all their copies together", rankedBars(lib.largest.map((x) => ({ label: x.t, value: x.bytes, href: `#/t/${x.id}?at=versions`, tip: `${x.t} · ${x.n} file${x.n === 1 ? "" : "s"}` })), fmtBytes))
    + vizCard("Copies below the best one", lib.spare_copies ? `${num(lib.spare_copies)} of them take ${fmtBytes(lib.spare_bytes)}. Foyer never deletes anything; this is what they cost` : "",
        lib.spare.length ? rankedBars(lib.spare.map((x) => ({ label: x.t, value: x.bytes, href: `#/t/${x.id}?at=versions`, tip: `${x.t} · ${x.n} cop${x.n === 1 ? "y" : "ies"} ranked below the one that plays` })), fmtBytes)
          : `<p class="viz-none">Every film has one flat copy: nothing is doubled.</p>`);
  view.innerHTML = `<div class="page insights"><div class="page-head"><h1>Insights</h1><span class="sub">Your library and your watching, drawn</span></div>
    <div class="vtiles">${glanceTiles(lib, w)}</div>
    <h2 class="group-title">Watching</h2><div class="vgrid">${watching}</div>
    <div id="avg-film"></div><div id="taste-map"></div>
    <h2 class="group-title">The library</h2><div class="vgrid">${library}</div>
    <h2 class="group-title">The disk</h2><div class="vgrid">${disk}</div></div>`;
  S.growth = points; drawGrowth();
  if (S.labels.scenesearch) api("/api/taste").then((T) => { const box = $("#taste-map"); if (box && T.films.length) box.innerHTML = `<div class="vgrid">${tasteMap(T)}</div>`; }).catch(() => {});
  api("/api/shapes/average").then((a) => { const box = $("#avg-film"); if (box && a.films) box.innerHTML = `<h2 class="group-title">The shape of your films</h2><div class="vgrid">${averageFilm(a)}</div><a class="more" href="#/shapes">Your films by the shape of their story ›</a>`; }).catch(() => {});
}
// ---- the library's average film: each film's arc against its own average, averaged over the library, on Cutting's four acts
const ARCS = [["bright", "Brightness", "var(--gold)"], ["colour", "Colourfulness", "var(--blue)"], ["loud", "Loudness", "var(--green)"]];
const AVG_FEW = 30;
function averageFilm(a) {
  const have = ARCS.filter(([k]) => a.arcs[k]?.mean);
  // A line averaged from only a few films is mostly those films' own jumps: drawn smoothed, and the key says so.
  const few = (k) => a.arcs[k].films < AVG_FEW, line = (k) => few(k) ? smoothed(a.arcs[k].mean, 3) : a.arcs[k].mean;
  if (!have.length) return vizCard("Your library's average film", "", `<p class="viz-none">This needs at least five films with a picture lane; ${a.films} have one so far.</p>`, { wide: true });
  const W = 960, H = 300, L = 44, R = 12, T = 26, B = 34, n = a.points;
  const lim = Math.max(0.5, ...have.flatMap(([k]) => line(k).map(Math.abs))) * 1.15;
  const x = (i) => L + (i + 0.5) / n * (W - L - R), y = (v) => T + (1 - (v + lim) / (2 * lim)) * (H - T - B);
  const acts = a.acts.map((name, i) => `<rect x="${L + i / 4 * (W - L - R)}" y="${T}" width="${(W - L - R) / 4}" height="${H - T - B}" fill="${i % 2 ? "rgba(255,255,255,.035)" : "none"}"/>
    <text x="${L + (i + 0.5) / 4 * (W - L - R)}" y="${T - 9}" text-anchor="middle" class="avg-act">${esc(name)}</text>`).join("");
  const ticks = [-lim / 1.15, 0, lim / 1.15].map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="${v ? "avg-grid" : "avg-zero"}"/>
    <text x="${L - 8}" y="${y(v) + 4}" text-anchor="end" class="avg-tick">${v > 0 ? "+" : ""}${v.toFixed(1)}</text>`).join("");
  const lines = have.map(([k, name, col]) => `<path d="${line(k).map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("")}" fill="none" stroke="${col}" stroke-width="2.2" stroke-linejoin="round"><title>${name}</title></path>`).join("");
  const xl = [0, 25, 50, 75, 100].map((p) => `<text x="${L + p / 100 * (W - L - R)}" y="${H - 12}" text-anchor="middle" class="avg-tick">${p}%</text>`).join("");
  const key = `<div class="avg-key">${have.map(([k, name, col]) => `<span><i style="background:${col}"></i>${name} · ${a.arcs[k].films} films${few(k) ? ", smoothed" : ""}</span>`).join("")}</div>`;
  const b = a.arcs.bright;
  const say = b?.mean ? `<p class="avg-say">Brightness: the middle half sits ${fmtZ(b.middle)} and the last quarter ${fmtZ(b.last)} against each film's own average.
    ${b.dips} of ${b.films} films are darker through the middle half than in their first quarter; ${b.rises} of ${b.films} are brighter in the last quarter than in the middle half.</p>` : "";
  const table = vizTable(["Arc", "Films", ...a.acts], have.map(([k, name]) => [name, String(a.arcs[k].films), ...a.arcs[k].acts.map(fmtZ)]));
  return vizCard("Your library's average film", "each film against its own average, then all of them together, from the first frame to the end credits",
    `${key}<svg class="avg" viewBox="0 0 ${W} ${H}" role="img" aria-label="The average film's brightness, colourfulness and loudness over its running time, in four acts">${acts}${ticks}${lines}${xl}</svg>${say}
     <p class="viz-none">A line above zero means films are, at that point, brighter (or more colourful, or louder) than they are on average; the scale is each film's own standard deviations. The four acts are equal quarters, as in Cutting's study of about 180 films (2016), which found brightness dipping through the middle and rising towards the end. Loudness is only of films with a recorded or rendered sound lane.${have.some(([k]) => few(k)) ? ` A line from fewer than ${AVG_FEW} films is drawn smoothed (each point with the three either side), since so few films' own jumps would hide the shape; the table's numbers aren't smoothed.` : ""}</p>${table}`, { wide: true });
}
// ---- a map of your taste: every film a dot, near the films its pictures and story shape are like (scenesearch.py)
function tasteMap(T) {
  const W = 960, H = 560, P = 26, x = (v) => P + v * (W - 2 * P), y = (v) => P + v * (H - 2 * P);
  const dots = T.films.map((f) => { const s = S.byId.get(f.tid) || {};
    const r = f.plays ? 5 + 2 * Math.min(f.plays, 4) : 4.5;
    return `<a href="#/t/${f.tid}"><circle cx="${x(f.x).toFixed(1)}" cy="${y(f.y).toFixed(1)}" r="${r}" class="taste-dot${f.watched ? " w" : ""}" tabindex="0" ${tipAttrs(`${f.title}${f.year ? ` (${f.year})` : ""}`, f.watched ? `watched${f.plays > 1 ? `, ${f.plays} long sittings` : ""}` : "not watched")} data-ti="${esc(img(s.p, "w154") || "")}"/></a>`; }).join("");
  const labels = T.groups.filter((g) => g.words?.length && g.x != null).map((g) => `<text x="${x(g.x).toFixed(1)}" y="${(y(g.y) - 14).toFixed(1)}" text-anchor="middle" class="taste-label">${esc(g.words.join(" · "))}</text>`).join("");
  const fy = T.foryou.length ? `<div class="taste-foryou"><h3>For you</h3><div class="taste-fy">${T.foryou.map((f) => { const s = S.byId.get(f.tid) || { id: f.tid, t: f.title };
      return `<a class="taste-fy-item" href="#/t/${f.tid}">${imgTag(img(s.p, "w154") || "", f.title)}<span><b>${esc(f.title)}</b>${f.year || ""}<br>near ${esc(f.near.title)}</span></a>`; }).join("")}</div></div>`
    : `<p class="viz-none">For you: ${T.loved ? "every film near the ones you've watched is watched already." : "nothing yet. Suggestions come from the films you've watched to the end (and watched again), and none has been yet."}</p>`;
  return vizCard("A map of your taste", `${T.films.length} films, each near the ones its pictures and story shape are like`,
    `<div class="avg-key"><span><i style="background:var(--gold)"></i>watched (bigger: watched more)</span><span><i style="background:#7f8aa3"></i>not watched</span></div>
     <svg class="avg taste" viewBox="0 0 ${W} ${H}" role="img" aria-label="Every film with thumbnails as a dot, placed near the films it is like">${labels}${dots}</svg>
     <p class="viz-none">Each film is the average of its thumbnails as the scene-search model sees them (with what all films share taken off), joined with the shape of its Feeling arc where it has one (${T.shaped || 0} of them), laid out in two dimensions by t-SNE: near means alike, but the distance between far groups means little. The groups are found by k-means and named by the words, from a fixed list, that lean most towards each. Hover for the film; click to open it.${T.waiting ? " The films have changed since this was drawn: it is drawn again in the next background round." : ""}</p>${fy}`, { wide: true });
}
// ---- story shapes: a film's arcs and its shape (on its page), and the library grouped by shape
const STORY = [["tension", "Tension", "var(--red, #f0605a)"], ["cues", "Tense cues heard", "var(--red, #f0605a)"], ["story", "Story", "var(--gold)"], ["feeling", "Feeling", "var(--gold)"], ["pace", "Pace", "var(--blue)"]];
const TURNS = [["opportunity", "Opportunity"], ["change_of_plans", "Change of plans"], ["point_of_no_return", "Point of no return"], ["major_setback", "Major setback"], ["climax", "Climax"]];
const zs = (a) => { const m = a.reduce((x, y) => x + y, 0) / a.length, sd = Math.sqrt(a.reduce((x, y) => x + (y - m) ** 2, 0) / a.length) || 1; return a.map((v) => (v - m) / sd); };
const smoothed = (a, w) => a.map((_, i) => { const p = a.slice(Math.max(0, i - w), i + w + 1); return p.reduce((x, y) => x + y, 0) / p.length; });
// a small drawing of one arc: the shape's own curve faint behind it when given
function shapeGlyph(arc, template, w = 120, h = 40) {
  const lim = 2.4, x = (i, n) => 2 + i / (n - 1) * (w - 4), y = (v) => 3 + (1 - (Math.max(-lim, Math.min(lim, v)) + lim) / (2 * lim)) * (h - 6);
  const path = (a) => a.map((v, i) => `${i ? "L" : "M"}${x(i, a.length).toFixed(1)},${y(v).toFixed(1)}`).join("");
  return `<svg class="glyph" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">${template ? `<path d="${path(template)}" class="g-t"/>` : ""}${arc ? `<path d="${path(arc)}" class="g-a"/>` : ""}</svg>`;
}
async function initShape(id) {
  let a; try { a = await api(`/api/shapes/film/${id}`); } catch { return; }
  const box = $("#shape"); if (!box || a.error) return;
  const st = a.story;
  if (st) a = { ...a, story: st.arc };
  const tc = a.tension_cues;
  if (tc) a = { ...a, cues: tc.counts };
  const have = STORY.filter(([k]) => a[k]);
  if (!have.length) return;
  const arcs = Object.fromEntries(have.map(([k]) => [k, k === "tension" ? smoothed(a[k], 2) : smoothed(zs(a[k]), k === "feeling" ? 5 : k === "story" ? 1 : 2)]));
  const label = (k, nm) => (k === "feeling" && st ? "Feeling of the pictures" : nm);
  const W = 960, H = 240, L = 44, R = 12, T = 12, B = 30, n = a.points, lim = 2.6;
  const x = (i) => L + (i + 0.5) / n * (W - L - R), y = (v) => T + (1 - (Math.max(-lim, Math.min(lim, v)) + lim) / (2 * lim)) * (H - T - B);
  const grid = [-2, 0, 2].map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="${v ? "avg-grid" : "avg-zero"}"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end" class="avg-tick">${v > 0 ? "+" : ""}${v}</text>`).join("");
  const faint = (k) => k === "pace" || k === "cues" || (k === "feeling" && st);
  const lines = have.map(([k, name, col]) => `<path d="${arcs[k].map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("")}" fill="none" stroke="${col}" stroke-width="${faint(k) ? 1.4 : k === "story" ? 2.8 : 2.2}" stroke-linejoin="round" opacity="${faint(k) ? .6 : 1}"${k === "feeling" && st ? ' stroke-dasharray="4 4"' : k === "cues" ? ' stroke-dasharray="1.5 3.5"' : ""}><title>${label(k, name)}</title></path>`).join("");
  const tsec = (s) => Math.round((s + 0.5) / n * a.secs);
  const marks = st ? TURNS.map(([k, nm], j) => { const p = st.turning_points[k]; const xx = x(p.slice).toFixed(1);
    return `<g class="turn"><line x1="${xx}" x2="${xx}" y1="${T}" y2="${H - B}" class="turn-line"/><circle cx="${xx}" cy="${T + 8}" r="8" class="turn-dot"/><text x="${xx}" y="${T + 12}" text-anchor="middle" class="turn-n">${j + 1}</text><title>${nm} (${fmtTime(tsec(p.slice))}): ${p.line}</title></g>`; }).join("") : "";
  const turns = st ? `<ol class="turns">${TURNS.map(([k, nm]) => { const p = st.turning_points[k];
    return `<li><button class="turn-go" data-at="${tsec(p.slice)}" title="Play from here"><b>${nm}</b> <span class="dim">${fmtTime(tsec(p.slice))}</span></button> ${esc(p.line)}</li>`; }).join("")}</ol>
    <p class="lanes-note">The story was read from the film's subtitles and its Wikipedia plot by ${esc(st.reader)} on ${esc(st.date)}: the Story line is how things stand for ${esc(st.main_character)}, from the worst to the best they get in this film; the turning points are those of Papalampidi and others (2019).${a.picture_shape && a.picture_shape.name !== a.shape.name ? ` By the feeling of its pictures alone the shape would be ${esc(a.picture_shape.name)}.` : ""}</p>` : "";
  const xl = [0, 25, 50, 75, 100].map((p) => `<text x="${L + p / 100 * (W - L - R)}" y="${H - 9}" text-anchor="middle" class="avg-tick">${fmtTime(a.secs * p / 100)}</text>`).join("");
  const sh = a.shape, of = { loud: "loudness", dark: "darkness", pace: "pace" };
  const by = st ? "by the story, as read" : "by the feeling of its pictures";
  const name = sh ? `<div class="shape-name">${shapeGlyph(st ? arcs.story : arcs.feeling, null)}<div><b>${esc(sh.name)}</b><span>${sh.clear ? `${esc(sh.how)}, ${by}` : `nearest: ${esc(SHAPE_NAMES[sh.near[0][0]] || "")} and ${esc(SHAPE_NAMES[sh.near[1][0]] || "")}, about equally`}</span></div><a class="h2-link" href="#/shapes">All shapes ›</a></div>` : "";
  const like = (a.like || []).length ? `<p class="shape-like">Shaped like this: ${a.like.map((f) => `<a href="#/t/${f.tid}">${esc(f.title)}${f.year ? ` (${f.year})` : ""}</a>`).join(" · ")}</p>` : "";
  box.hidden = false;
  box.innerHTML = `<h2>Shape<span class="why">how the film rises and falls, from its first frame to the end credits</span></h2>${name}
    <div class="avg-key">${have.map(([k, nm, col]) => `<span><i class="${k === "cues" ? "key-dots" : ""}" style="background:${col}${faint(k) ? ";opacity:.6" : ""}"></i>${label(k, nm)}</span>`).join("")}${st ? `<span><i class="turn-key"></i>turning points</span>` : ""}</div>
    <svg class="avg shape-arcs" id="shape-svg" viewBox="0 0 ${W} ${H}" tabindex="0" role="img" aria-label="The film's ${st ? "story, " : ""}tension, feeling and pace over its running time. Click to play from that point.">${grid}${marks}${lines}${xl}</svg>${turns}${like}
    <p class="lanes-note">Each line is against the film's own average (in its standard deviations). Tension is ${a.tension_of.map((k) => of[k]).join(" + ")}${a.tension_of.includes("loud") ? "" : " (no sound lane for this film yet, so loudness isn't in it)"}.${tc ? ` The dotted line counts the subtitles' tense cues ([tense music], [screaming], [gunfire], [sirens wailing]…; ${tc.n} of them), a second opinion beside Tension, not mixed into it${tc.r !== null ? `: here the two move together by ${tc.r.toFixed(2)} (1 is in step, 0 unrelated, below 0 opposed)` : ""}.` : ""} ${st ? "Feeling of the pictures" : "Feeling"} is how the preview thumbnails look to the scene-search model, between joyful or warm and grim or frightening: the picture only, not the story. Pace is how much each thumbnail differs from the one before. Click the drawing to play from that point.</p>`;
  // The Shapes page links here with ?at=shape; the film page's own jump to it came before this section was filled.
  if (new URLSearchParams(location.hash.split("?")[1] || "").get("at") === "shape") box.scrollIntoView({ block: "start" });
  box.querySelectorAll(".turn-go").forEach((b) => b.addEventListener("click", () => { const sec = +b.dataset.at; play(id, { at: sec, label: `From ${fmtTime(sec)}` }); }));
  $("#shape-svg").addEventListener("click", (e) => {
    const r = e.currentTarget.getBoundingClientRect(), f = ((e.clientX - r.left) / r.width * W - L) / (W - L - R);
    if (f < 0 || f > 1) return;
    const sec = Math.floor(f * a.secs);
    play(id, { at: sec, label: `From ${fmtTime(sec)}` });
  });
}
// Songs: where the film's SDH subtitles say a song is heard. Only what they say: a song they don't name stays unnamed.
async function initSongs(id) {
  let a; try { a = await api(`/api/songs/${id}`); } catch { return; }
  const box = $("#songs"); if (!box || !a.songs?.length) return;
  const named = a.songs.filter((x) => x.song).length;
  const what = (x) => x.song ? `<b>${esc(x.song.title)}</b>${x.song.artist ? ` <span class="dim">${esc(x.song.artist)}</span>` : ""}`
    : x.first ? `<b>“${esc(x.first)}…”</b>${x.cue ? ` <span class="dim">${esc(x.cue)}</span>` : ""}` : `<b>${esc(x.cue)}</b>`;
  box.hidden = false;
  box.innerHTML = `<h2>Songs<span class="why">where the subtitles say a song is heard — click to play from there</span></h2>
    <ol class="songs">${a.songs.map((x) => `<li><button class="song-go" data-at="${Math.floor(x.at)}" title="Play from here"><span class="t">${fmtTime(x.at)}</span>${what(x)}
      <span class="dim">${x.to - x.at >= 60 ? fmtTime(x.to - x.at) : `${Math.max(1, Math.round(x.to - x.at))} s`}</span></button></li>`).join("")}</ol>
    <p class="lanes-note">From the film's subtitles for the deaf and hard of hearing: ${named ? `${named} named, the rest` : "none of them named; each is"} shown by its first sung line or by how the subtitles describe it. Nothing is looked up or guessed.</p>`;
  if (new URLSearchParams(location.hash.split("?")[1] || "").get("at") === "songs") box.scrollIntoView({ block: "start" });
  box.querySelectorAll(".song-go").forEach((b) => b.addEventListener("click", () => { const sec = +b.dataset.at; play(id, { at: sec, label: `From ${fmtTime(sec)}` }); }));
}
const SHAPE_NAMES = { rags: "Rags to riches", tragedy: "Riches to rags", hole: "Man in a hole", icarus: "Icarus", cinderella: "Cinderella", oedipus: "Oedipus" };
async function vShapes() {
  view.innerHTML = `<div class="page"><div class="page-head"><h1>Shapes</h1><span class="sub">Reading the arcs…</span></div></div>`;
  let d; try { d = await api("/api/shapes"); } catch (e) { view.innerHTML = `<div class="page"><div class="empty">${esc(e.message)}</div></div>`; return; }
  const n = d.shapes.reduce((x, g) => x + g.films.length, 0);
  const groups = d.shapes.filter((g) => g.films.length).map((g) => `<section class="shape-group"><h2 class="group-title">${shapeGlyph(null, g.template, 72, 28)}${esc(g.name)}<span class="why">${esc(g.how)} · ${g.films.length} film${g.films.length === 1 ? "" : "s"}</span>${g.id ? `<button class="btn small ghost evening-btn" data-evening="${g.id}" title="A programme: your reel, then the film of this shape you haven't watched for longest">An evening of this shape</button>` : ""}</h2>
    <div class="rail-wrap"><div class="rail" style="padding-left:0">${g.films.map((f) => { const s = S.byId.get(f.tid); return s ? `<div class="shape-film">${posterCard(s)}<a href="#/t/${f.tid}?at=shape" title="${esc(g.id ? `Distance ${f.distance} from the shape` : `Nearest: ${f.nearest}`)}">${shapeGlyph(f.arc, g.template)}</a></div>` : ""; }).join("")}</div></div></section>`).join("");
  view.innerHTML = `<div class="page shapes"><div class="page-head"><h1>Shapes</h1><span class="sub">${n ? `${n} films by how the feeling of their pictures rises and falls` : "Nothing to group yet"}</span></div>
    ${n ? groups : `<div class="empty">A film's shape comes from scene search's reading of its thumbnails${d.waiting ? `; ${d.waiting} film${d.waiting === 1 ? " is" : "s are"} waiting for the next background round` : ""}.</div>`}
    <p class="lanes-note">The six shapes are those Reagan and others found in about 1,300 novels (2016): one rise or fall, two, or three. A film is put with the shape its feeling arc is nearest to after stretching it a little in time (dynamic time warping), and under "No clear shape" when two shapes fit about as well. ${d.read ? `For ${d.read} film${d.read === 1 ? "" : "s"} the feeling is the story's, read from the subtitles and the Wikipedia plot (how things stand for the main character); for the rest it is the picture's only (how the thumbnails look, between joyful or warm and grim or frightening), so a bright tragedy can land in the wrong group.` : "The feeling here is the picture's only (how the thumbnails look, between joyful or warm and grim or frightening), so a bright tragedy can land in the wrong group; the story as read from the dialogue isn't in it yet."} In each group the best fit comes first; the faint line is the shape, the bright one the film.${d.waiting ? ` ${d.waiting} film${d.waiting === 1 ? " has" : "s have"} no feeling arc yet.` : ""}</p></div>`;
}
const fmtZ = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(2)}`;

// ---------------------------------------------------------------- sound: what the rig is doing, and its switches
// Everything here comes from theater-ctld through Foyer's server, and every switch is that daemon's own action: when it
// asks before acting (a second of silence, or louder), the question is shown and nothing happens until it is answered.
const SPK_512 = { FL: [.20, .22, "bed"], FC: [.50, .15, "bed"], FR: [.80, .22, "bed"], SL: [.07, .64, "bed"], SR: [.93, .64, "bed"],
                  TFL: [.33, .45, "height"], TFR: [.67, .45, "height"], LFE: [.075, .30, "sub"] };
const SPK_NAMES = { FL: "Front left", FC: "Centre", FR: "Front right", SL: "Surround left", SR: "Surround right", TFL: "Ceiling left", TFR: "Ceiling right", LFE: "Sub" };
const MODES = [["auto", "Auto", "by what is playing"], ["film", "As mixed", "no upmix"], ["bed", "5.1 upmix", "5.1 to 5.1.2"], ["stereo", "Stereo upmix", "2.0 to 5.1.2"]];
function speakerPlan(names, channels) {
  const out = {}; let subs = 0;
  if (names.join() === "FL,FR,TFL,TFR,FC,LFE,SL,SR") channels = null;        // the 5.1.2 this was built for: its own drawing
  for (const [i, n] of names.entries()) {
    const c = (channels || []).find((x) => x.name === n), a = ((c && Number(c.az)) || 0) * Math.PI / 180;
    if (!channels && SPK_512[n]) out[n] = SPK_512[n];
    else if (c && c.role === "sub") out[n] = [.075 + .85 * subs++, .30, "sub"];
    else if (c && c.role === "height") out[n] = [.5 + Math.sin(a) * .17, .72 - Math.cos(a) * .30, "height"];
    else if (c) out[n] = [.5 + Math.sin(a) * .43, .72 - Math.cos(a) * .57, "bed"];
    else out[n] = SPK_512[n] || [.1 + .8 * (i / Math.max(1, names.length - 1)), .5, "bed"];
  }
  return out;
}
function buildMeters(names, channels) {
  const plan = speakerPlan(names, channels), box = $("#room");
  if (!box) return;
  box.innerHTML = `<div class="screen">Screen</div><div class="seat" style="left:50%;top:72%" title="Where you sit"></div>` + names.map((n, i) => {
    const [x, y, kind] = plan[n];
    return `<div class="spk ${kind}" data-ch="${i}" style="left:${(Math.max(.06, Math.min(.94, x)) * 100).toFixed(1)}%;top:${(Math.max(.1, Math.min(.9, y)) * 100).toFixed(1)}%" tabindex="0" ${tipAttrs("no signal", SPK_NAMES[n] || n)}>
      <span class="m"><i></i><b></b></span><span class="n">${esc(n)}</span></div>`; }).join("");
}
function onLevels(d) {
  if (d.layout) { S.sound.names = d.layout; buildMeters(d.layout, d.channels); return; }
  const note = $("#room-note");
  if (note) note.textContent = d.ok === false ? (d.reason || "No levels from CamillaDSP") : "";
  if (!d.ok) return;
  for (const el of $$("#room .spk")) {
    const i = +el.dataset.ch, rms = d.rms?.[i] ?? -120, peak = d.peak?.[i] ?? -120, f = (db) => `${(Math.max(0, Math.min(1, (db + 60) / 60)) * 100).toFixed(1)}%`;
    el.querySelector("i").style.height = f(rms); el.querySelector("b").style.bottom = f(peak);
    el.classList.toggle("hot", peak > -1);
    el.dataset.tv = peak > -100 ? `${peak.toFixed(0)} dB peak` : "no signal";
  }
}
function soundFacts(st) {
  const eq = st.eq || {}, dsp = st.dsp || {}, m = st.mpv || {}, live = st.live || {}, src = m.source, en = dsp.engine || {};
  const verdict = !m.playing ? ["Nothing is playing through the player", ""] : { cam: ["Through the room correction", "good"], direct: ["Direct to the interface: no room correction", "warn"],
    mixed: ["The routing isn't finished yet", "warn"], "usb-missing": ["The USB interface isn't connected: the sound is on this computer's own output", "bad"] }[m.verdict] || ["Playing", ""];
  const warn = [];
  if (st.pipewire === false) warn.push(["bad", "PipeWire can't be reached, so nothing can be said about the routing."]);
  if (m.playing && m.verdict === "usb-missing") warn.push(["bad", verdict[0] + "."]);
  if (m.playing && m.verdict === "direct" && eq.switch === "on") warn.push(["warn", "The film is going straight to the interface although the room correction is on. The router normally fixes this within a second."]);
  if (dsp.pmode && dsp.pmode !== "auto") warn.push(["warn", `The mode is pinned to "${(MODES.find((x) => x[0] === dsp.pmode) || [0, dsp.pmode])[1]}": every source is played that way until you set Auto again.`]);
  if (live.ok && live.clipped_samples > 0) warn.push(["bad", `CamillaDSP has clipped ${num(live.clipped_samples)} samples since it started: something is too loud going in.`]);
  if (st.underruns_60s > 0) warn.push(["warn", `${num(st.underruns_60s)} gaps in the sound in the last minute (the buffer ran empty).`]);
  if (en.state === "failed") warn.push(["warn", "The adaptive engine didn't come up; the fixed upmix is used."]);
  const rows = [
    ["Source", src ? `${[src.codec, src.profile].filter(Boolean).join(" ")} · ${src.channels ?? "?"} channels` : m.playing ? "Not identified yet" : "Nothing playing", src ? src.why : ""],
    ["Profile", dsp.profile || "not known", dsp.pmode === "auto" ? "chosen by what is playing" : dsp.pmode ? "pinned by you" : ""],
    ["Route", verdict[0], m.route ? `${m.route.via} of ${m.route.channels} channels through CamillaDSP` : ""],
    ["Room correction", eq.switch === "on" ? "On" : eq.switch === "off" ? "Off: bass EQ, delays and trims bypassed" : "not known", eq.camilla_summary || ""],
    ["CamillaDSP", live.ok ? `${live.state || "?"} · ${live.load_percent != null ? Number(live.load_percent).toFixed(0) + "% load" : "load not known"}` : (eq.camilla || "not known"),
      live.ok ? `${num(live.capture_rate || 0)} Hz · buffer ${num(live.buffer_level || 0)} · ${num(live.clipped_samples || 0)} clipped` : (live.reason || "")],
    ["Services", `router ${eq.router || "?"} · CamillaDSP ${eq.camilla || "?"}`, st.usb_up === false ? "USB interface missing" : st.usb_up ? "USB interface connected" : ""]];
  return { verdict, warn, rows };
}
function soundControls(st) {
  const eq = st.eq || {}, dsp = st.dsp || {}, fl = dsp.flavours || {}, en = dsp.engine || {};
  const btn = (req, label, on, sub) => `<button class="seg${on ? " on" : ""}" data-rig='${esc(JSON.stringify(req))}'${on ? ' aria-pressed="true"' : ""}>${esc(label)}${sub ? `<small>${esc(sub)}</small>` : ""}</button>`;
  const group = (name, why, buttons) => `<div class="ctl"><div class="ctl-n"><b>${esc(name)}</b><span>${esc(why)}</span></div><div class="segs">${buttons.join("")}</div></div>`;
  return group("Room correction", "bass EQ, delays and level trims. Off is louder", [btn({ action: "eq", value: "on" }, "On", eq.switch === "on"), btn({ action: "eq", value: "off" }, "Off", eq.switch === "off")])
    + group("Mode", "Auto picks by the source; the others stay until you set Auto again", MODES.map(([v, l, s]) => btn({ action: "mode", value: v }, l, dsp.pmode === v, s)))
    + group("5.1 upmix", "how much the ceiling speakers get from a 5.1 track", ["subtle", "balanced", "wide"].map((v) => btn({ action: "flavour", kind: "bed", value: v }, v[0].toUpperCase() + v.slice(1), fl.bed === v)))
    + group("Stereo upmix", "how a stereo track is spread over the room", ["voice", "balanced", "wide"].map((v) => btn({ action: "flavour", kind: "stereo", value: v }, v[0].toUpperCase() + v.slice(1), fl.stereo === v)))
    + group("Adaptive engine", "the ambience engine for stereo sources", [btn({ action: "engine", value: "on" }, "On", en.state === "on"), btn({ action: "engine", value: "off" }, "Off", en.state === "off")]);
}
function paintSound(st) {
  const body = $("#sound-body"); if (!body) return;
  if (!st.ok) {
    $("#sound-sub").textContent = "The rig isn't answering";
    body.innerHTML = `<div class="empty">${esc(st.why || "theater-ctld isn't answering")}.<br><br>The Sound page needs Roomtone's status and control daemon on this computer:
      run <code>gui/install-ctld.sh</code> in the Roomtone folder, or set <code>rig_url</code> in foyer.ini.</div>`;
    S.sound.shown = false; return;
  }
  const f = soundFacts(st);
  $("#sound-sub").textContent = f.verdict[0];
  if (!S.sound.shown) {                          // the frame once; after that only what changed, so the meters keep running
    body.innerHTML = `<div id="sound-warn"></div><div class="vgrid">
      <section class="viz"><h2>The room<span class="why">what each speaker is getting, after the correction</span></h2><div class="room" id="room"></div><p class="viz-none" id="room-note"></p></section>
      <section class="viz"><h2>What is playing<span class="why">from the file to the speakers</span></h2><div class="facts2" id="sound-facts"></div></section>
      <section class="viz wide"><h2>Switches<span class="why">each one is theater-ctld's own; it asks first when a film would go silent for a moment</span></h2><div id="sound-ctl"></div></section></div>
      <p class="reel-note">Measuring and correcting the room, and the speaker layout, stay on their own pages:
        <a class="lnk" href="${esc(st.page)}/autocal" target="_blank" rel="noopener noreferrer">Calibration ↗</a> · <a class="lnk" href="${esc(st.page)}/layout" target="_blank" rel="noopener noreferrer">Speaker layout ↗</a> ·
        <a class="lnk" href="${esc(st.page)}/" target="_blank" rel="noopener noreferrer">theater-ctld's own page ↗</a></p>`;
    S.sound.shown = true;
    buildMeters(S.sound.names || Object.keys(SPK_512), null);
    try { S.sound.es = new EventSource("/api/rig/levels"); S.sound.es.onmessage = (e) => { try { onLevels(JSON.parse(e.data)); } catch {} }; } catch {}
  }
  $("#sound-warn").innerHTML = f.warn.map(([k, t]) => `<div class="note ${k}">${esc(t)}</div>`).join("");
  $("#sound-facts").innerHTML = f.rows.map(([k, v, s]) => `<div><span class="k">${esc(k)}</span><b>${esc(v)}</b><span class="s">${esc(s || "")}</span></div>`).join("");
  const key = JSON.stringify([st.eq?.switch, st.dsp?.pmode, st.dsp?.flavours, st.dsp?.engine?.state]);
  if (key !== S.sound.key) { S.sound.key = key; $("#sound-ctl").innerHTML = soundControls(st); }
}
async function pollSound() {
  const st = await api("/api/rig").catch((e) => ({ ok: false, why: e.message }));
  if (route().parts[0] === "sound") paintSound(st);
}
function vSound() {
  S.sound = {};
  view.innerHTML = `<div class="page sound insights"><div class="page-head"><h1>Sound</h1><span class="sub" id="sound-sub">Asking the rig…</span><span class="grow"></span><a class="btn small ghost" href="#/booth">Booth ›</a><a class="btn small ghost" href="#/blind">Blind test ›</a></div><div id="sound-body"></div></div>`;
  pollSound();
  const t = setInterval(() => { if (!document.hidden) pollSound(); }, 2000);
  S.leave = () => { clearInterval(t); S.sound?.es?.close(); S.sound = null; };
}
// a switch: do it; if the daemon asks first, show its question, and only a yes sends it again
async function rigAct(req) {
  const send = async (body) => { const r = await fetch("/api/rig/action", { method: "POST", headers: { "Content-Type": "application/json", "X-Foyer": "1" }, body: JSON.stringify(body) });
    return [r.status, await r.json().catch(() => ({}))]; };
  let [code, j] = await send(req);
  if (code === 409 && j.error === "confirm") {
    const yes = await new Promise((ok) => {
      openModal(`<h3>Do this while something is playing?</h3><p id="rig-q"></p>
        <div style="margin-top:18px;display:flex;gap:8px"><button class="btn small gold" id="rig-yes">Yes, do it</button><button class="btn small ghost" id="rig-no">Leave it</button></div>`);
      $("#rig-q").textContent = `${j.message || "The sound will be affected for a moment"}.`;
      $("#rig-yes").onclick = () => { closeModal(); ok(true); }; $("#rig-no").onclick = () => { closeModal(); ok(false); };
    });
    if (!yes) return;
    [code, j] = await send({ ...req, confirm: true });
  }
  toast(code === 200 ? (j.noop ? "Already set" : "Done") : `That didn't work: ${j.message || j.error || code}`, code === 200 ? 2200 : 7000);
  pollSound();
}

// ---------------------------------------------------------------- actions
async function play(id, args = {}) {
  const { label, ...what } = args, s = S.byId.get(id);
  const ep = what.episode != null ? `S${what.season} E${what.episode}` : "";
  return follow([s?.t, ep, label].filter(Boolean).join(" · ") || "Playing", what.at != null ? `Jumping to ${fmtTime(what.at)}` : "Asking Foyer to play it",
    JSON.stringify([id, what]), (job) => api("/api/play", { id, ...what, job }));
}
// the player's buttons: do it, then say what the player reports back
async function control(action, value) {
  const j = await api("/api/control", { action, value });
  toast(j.say, 1800);
  setTimeout(pollNow, 250);
}
async function refreshAfter(fn) {
  await fn();
  await loadLibrary();
  S.detailCache.clear();
  render(true);
}
function openModal(html) { $("#modal-card").innerHTML = html; $("#modal").hidden = false; }
function closeModal() { $("#modal").hidden = true; $("#modal-card").innerHTML = ""; }
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });

async function fixMatch(id) {
  const s = S.byId.get(id); const d = S.detailCache.get(id) || {};
  const kind = s.k === "show" ? "tv" : "movie";
  openModal(`<h3>Which ${kind === "tv" ? "series" : "film"} is this?</h3>
    <p>On disk: <b>${esc(d.folder_title || s.t)}</b>${d.year_on_disk ? ` (${d.year_on_disk})` : ""}. Search TMDB and pick the right one; Foyer remembers it.</p>
    <div class="row-in"><input type="search" id="mq" value="${esc(d.folder_title || s.t)}" placeholder="Title"><input type="text" id="my" value="${esc(d.year_on_disk || "")}" placeholder="Year" style="flex:0 0 90px">
    <button class="btn small gold" id="mgo">Search</button></div><div class="match-list" id="mres"></div>
    <div style="margin-top:16px;display:flex;gap:8px"><button class="btn small ghost" id="mnone">It isn't on TMDB</button><button class="btn small ghost" id="mclose">Close</button></div>`);
  const go = async () => {
    $("#mres").innerHTML = `<p>Searching…</p>`;
    try {
      const res = await api(`/api/tmdb-search?kind=${kind}&q=${encodeURIComponent($("#mq").value)}&year=${encodeURIComponent($("#my").value)}`);
      $("#mres").innerHTML = res.length ? res.map((c) => `<div class="match" data-tid="${c.id}">${c.poster ? `<img src="${esc(img(c.poster, "w185"))}" alt="">` : `<img alt="">`}
        <div><div class="mt">${esc(c.title)} ${c.year ? `<span style="color:var(--dim)">(${c.year})</span>` : ""}</div><div class="mo">${esc(c.overview)}</div></div></div>`).join("") : `<p>No matches.</p>`;
    } catch (e) { $("#mres").innerHTML = `<p>${esc(e.message)}</p>`; }
  };
  $("#mgo").onclick = go; $("#mq").onkeydown = (e) => { if (e.key === "Enter") go(); };
  $("#mclose").onclick = closeModal;
  $("#mnone").onclick = () => refreshAfter(async () => { await api("/api/match", { id, none: true }); closeModal(); toast("Marked as not on TMDB"); });
  $("#mres").onclick = (e) => { const m = e.target.closest(".match"); if (!m) return;
    refreshAfter(async () => { $("#mres").innerHTML = "<p>Fetching details…</p>"; toast("Fetching the right details from TMDB…", 8000); await api("/api/match", { id, kind, tmdb_id: +m.dataset.tid }); closeModal(); toast("Match fixed"); }); };
  go();
}
async function rescan() {
  const a = activity("Library scan", "Going through the folders on the mount"), had = new Set(S.byId.keys());
  const before = (await api("/api/status")).scan.at;
  await api("/api/rescan", {});
  for (const end = Date.now() + 5 * 60e3; Date.now() < end;) {
    await sleep(700);
    const st = await api("/api/status").catch(() => null);
    if (!st) continue;
    if (st.scan.at === before || st.scan.running) { a.say("Going through the folders on the mount", 0.4); continue; }
    a.say("Updating the pages", 0.9);
    await loadLibrary(); S.detailCache.clear(); render(true);
    const fresh = S.items.filter((s) => !had.has(s.id)).map((s) => s.t);
    a.done(fresh.length ? `${fresh.length} new: ${fresh.slice(0, 3).join(", ")}${fresh.length > 3 ? "…" : ""}` : `Nothing new. ${S.items.length} titles, ${st.scan.files} files`,
      st.meta.pending ? `Details for ${st.meta.pending} still arriving from TMDB` : "");
    return;
  }
  a.fail("The scan hasn't finished. Is the mount up?");
}
async function settings() {
  const st = await api("/api/status").catch(() => ({}));
  const intros = S.items.filter((s) => s.k === "intro");
  const cur = S.settings.intro || "";
  const opt = (k, l) => `<div class="opt${cur === k ? " on" : ""}" data-intro="${esc(k)}"><span>${cur === k ? "●" : "○"}</span>${esc(l)}</div>`;
  openModal(`<h3>Settings</h3>
    <p style="margin-top:14px"><b style="color:var(--text)">Before each film, play an intro</b></p>
    ${opt("", "No intro")}${opt("random", "A different intro each time")}${intros.map((s) => opt(s.id, s.t)).join("")}
    <p style="margin-top:20px"><b style="color:var(--text)">Library</b></p>
    <div class="status-grid">
      <span>Titles</span><b>${S.items.length}</b>
      <span>Last scan</span><b>${st.scan?.at ? new Date(st.scan.at * 1000).toLocaleString() : "—"}${st.scan?.running ? " (scanning…)" : ""}</b>
      <span>Film details</span><b>${st.meta?.pending ? `${st.meta.pending} still to fetch` : "up to date"}${st.meta?.error ? ` · ${esc(st.meta.error)}` : ""}</b>
      <span>Track reading</span><b>${st.probe ? `${st.probe.known} read, ${st.probe.queued + st.probe.active} to go${st.probe.error ? ` · ${esc(st.probe.error)}` : ""}` : "—"}</b>
      <span>Backup</span><b>${st.backup ? `${st.backup.at ? `copied to ${esc(st.backup.to)}, ${new Date(st.backup.at * 1000).toLocaleString()}` : `to ${esc(st.backup.to)}, not yet`}${st.backup.error ? ` · failed: ${esc(st.backup.error)}` : ""}` : "on this disk only"}</b>
      <span>Pictures kept</span><b>${st.pictures?.mb != null ? `${st.pictures.mb.toLocaleString()} MB${st.pictures.limit ? ` of ${st.pictures.limit.toLocaleString()} MB at most` : ", no limit"}` : "not measured yet"}</b>
      <span>Picture lane</span><b>${st.lane ? `${st.lane.done} film${st.lane.done === 1 ? "" : "s"}${st.lane.pending ? `, ${st.lane.pending} to go` : ""}${st.lane.busy ? ` (now: ${esc(st.lane.busy)})` : ""}${st.lane.error ? ` · ${esc(st.lane.error)}` : ""}` : "—"}</b>
      <span>Rendered sound</span><b>${st.render?.installed ? `orender ${esc(st.render.engine || "")} · ${st.render.done} film${st.render.done === 1 ? "" : "s"}${st.render.on ? (st.render.pending ? `, ${st.render.pending} of the top ${st.render.top} to go` : "") : " · background job off (render = no)"}${st.render.busy ? ` (now: ${esc(st.render.busy)}${st.render.progress != null ? `, ${Math.round(st.render.progress * 100)}%` : ""})` : ""}${st.render.failed ? ` · ${st.render.failed} failed` : ""}${st.render.error ? ` · ${esc(st.render.error)}` : ""}` : "not installed (tools/render/install.sh)"}</b>
      <span>Find a scene</span><b>${st.scenesearch?.installed ? `${st.scenesearch.films} of ${st.scenesearch.thumbs} films with thumbnails searchable${st.scenesearch.busy ? ` (now: ${esc(st.scenesearch.busy)})` : ""}${st.scenesearch.error ? ` · ${esc(st.scenesearch.error)}` : ""}${st.scenesearch.copy ? ` · copy on ${esc(st.scenesearch.copy.to)}: ${st.scenesearch.copy.at ? new Date(st.scenesearch.copy.at * 1000).toLocaleString() : "not yet"}${st.scenesearch.copy.restored ? `, ${st.scenesearch.copy.restored} films fetched back` : ""}${st.scenesearch.copy.error ? ` (${esc(st.scenesearch.copy.error)})` : ""}` : ""}` : "not installed (tools/scenesearch/install.sh)"}</b>
      <span>Who's on screen</span><b>${st.faces?.installed ? `research only · ${st.faces.done} film${st.faces.done === 1 ? "" : "s"} ready${st.faces.pending ? `, ${st.faces.pending} of the top ${st.faces.top} to go` : ""}${st.faces.busy ? ` (now: ${esc(st.faces.busy)})` : ""}${st.faces.error ? ` · ${esc(st.faces.error)}` : ""}` : "not installed (tools/faces/install.sh)"}</b>
      <span>Auto scenes</span><b>${st.scenes_auto ? `${st.scenes_auto.enabled ? "on" : "off"} · ${st.scenes_auto.gemini ? "scene book + Gemini" : "scene book only"}${st.scenes_auto.pending ? ` · ${st.scenes_auto.pending} queued` : ""}${st.scenes_auto.running ? ` (${esc(st.scenes_auto.running)})` : ""}${st.scenes_auto.error ? ` · ${esc(st.scenes_auto.error)}` : ""}` : "—"}</b>
    </div>
    ${S.labels.scenesearch ? `<p style="margin-top:20px"><b style="color:var(--text)">Places of your own</b> <span style="font-size:12.5px">one per line, described as you would to Find a scene ("a lighthouse", "a busy market"); each becomes a shelf on Showcase › Places when enough films have it</span></p>
    <textarea id="own-places" rows="3" style="width:100%;margin-top:6px" placeholder="a lighthouse">${esc((S.settings.places || []).join("\n"))}</textarea>
    <div style="margin-top:6px"><button class="btn small ghost" id="own-places-save">Save places</button></div>` : ""}
    <div style="margin-top:20px;display:flex;gap:8px;flex-wrap:wrap"><button class="btn small gold" id="rescan">Scan for new files now</button><button class="btn small ghost" id="auto-scenes-all">Find scenes for new films</button><button class="btn small ghost" id="sclose">Close</button></div>
    <p style="margin-top:18px;font-size:12.5px">Foyer scans by itself every 15 minutes. Versions are ranked: your pick, then playable, then the original sound in the film's language, then picture. Settings file: ~/.config/foyer/foyer.ini</p>`);
  $("#sclose").onclick = closeModal;
  if ($("#own-places-save")) $("#own-places-save").onclick = async () => {
    try {
      const r = await api("/api/shelves", { action: "places", places: $("#own-places").value.split("\n") });
      S.settings.places = r.places; toast(r.places.length ? `${r.places.length} place${r.places.length === 1 ? "" : "s"} of your own; the shelves are made again in a minute or two` : "No places of your own");
    } catch (e) { toast("Couldn't save: " + e.message); }
  };
  $("#rescan").onclick = () => { closeModal(); rescan(); };
  $("#auto-scenes-all").onclick = async () => {
    try {
      const r = await api("/api/scene/auto", { all: true });
      toast(r.queued ? `Queued ${r.queued} title${r.queued === 1 ? "" : "s"} for auto-scenes` : "No new titles need auto-scenes");
      closeModal();
    } catch (e) { toast("Couldn't queue: " + e.message); }
  };
}

// one listener for every click
document.addEventListener("click", async (e) => {
  const t = e.target.closest("[data-evening],[data-programme],[data-faces-build],#np-faces,#np-mark,#reel-play,#reel-clear,#tour-play,[data-rig],[data-reel-move],[data-reel],[data-find],[data-scene-add],[data-scene-auto],[data-scene],[data-chapters],[data-chap-save],[data-play],[data-wl],[data-watched],[data-pin],[data-fix],[data-q],[data-size],[data-hero],[data-hero-step],[data-intro],[data-toggle],[data-ins],.card[data-id],.rail-btn,.np button[data-a],.bt-ctl button[data-a]");
  if (!t) return;
  if (t.matches(".np button[data-a], .bt-ctl button[data-a]")) { e.preventDefault(); await control(t.dataset.a, t.dataset.v); return; }
  if (t.dataset.rig) { rigAct(JSON.parse(t.dataset.rig)); return; }
  if (t.dataset.reelMove) { e.preventDefault(); e.stopPropagation();
    refreshAfter(() => api("/api/reel", { action: "move", id: t.dataset.reelId, sid: t.dataset.sid || null, by: +t.dataset.reelMove })); return; }
  if (t.dataset.reel) { e.preventDefault(); e.stopPropagation(); const id = t.dataset.reel, sid = t.dataset.sid || null;
    refreshAfter(async () => { const j = await api("/api/reel", { action: "toggle", id, sid });
      toast(j.reel.some((i) => i.t === id && (i.s || null) === sid) ? "Added to your reel (Showcase › Your reel)" : "Taken out of your reel"); }); return; }
  if (t.dataset.evening) { const shape = t.dataset.evening;
    follow("An evening by shape", "Picking the film of this shape you haven't watched for longest", "programme", (job) => api("/api/programme", { shape, job })); return; }
  if (t.dataset.programme) { const id = t.dataset.programme;
    follow("Programme", "Checking that the reel's files can be read", "programme", (job) => api("/api/programme", { id, job })); return; }
  if (t.id === "tour-play") { follow("Guest tour", "Choosing the stops from what was measured", "tour", (job) => api("/api/tour", { job })); return; }
  if (t.id === "reel-play") { follow("Your reel", "Checking that its files can be read", "reel", (job) => api("/api/reel", { action: "play", job })); return; }
  if (t.id === "reel-clear") { refreshAfter(async () => { await api("/api/reel", { action: "clear" }); toast("The reel is empty"); }); return; }
  if (t.dataset.play) { e.preventDefault(); e.stopPropagation(); play(t.dataset.play, t.dataset.args ? JSON.parse(t.dataset.args) : {}); return; }
  if (t.dataset.wl) { e.preventDefault(); refreshAfter(async () => { const j = await api("/api/watchlist", { id: t.dataset.wl }); toast(j.on ? "Added to My List" : "Removed from My List"); }); return; }
  if (t.dataset.watched) { e.preventDefault(); e.stopPropagation(); const b = { id: t.dataset.watched, watched: t.dataset.on === "1" };
    if (t.dataset.s) b.season = +t.dataset.s; if (t.dataset.e) b.episode = +t.dataset.e;
    refreshAfter(async () => { await api("/api/watched", b); toast(b.watched ? "Marked watched" : "Marked unwatched"); }); return; }
  if (t.dataset.pin) { e.preventDefault(); refreshAfter(async () => { await api("/api/pin", { id: t.dataset.pin, release: t.dataset.rel || null, aid: t.dataset.aid ? +t.dataset.aid : null });
    toast(t.dataset.rel ? "This version is now the default" : "Back to the automatic choice"); }); return; }
  if (t.dataset.fix) { fixMatch(t.dataset.fix); return; }
  if (t.dataset.sceneAdd) { sceneModal(t.dataset.sceneAdd, null, t.dataset.rel); return; }
  if (t.dataset.sceneAuto) {
    const id = t.dataset.sceneAuto, prev = t.textContent;
    t.disabled = true; t.textContent = "Finding scenes…";
    const a = activity(`Scenes in ${S.byId.get(id)?.t || "this title"}`, "Checking the scene book, then asking Gemini if it's on");
    a.say("Checking the scene book, then asking Gemini if it's on", 0.3);
    try {
      const res = await api("/api/scene/auto", { id });
      await loadLibrary(); S.detailCache.clear(); render(true);
      a.done(res.message || (res.added?.length ? `Added ${res.added.length} scene${res.added.length === 1 ? "" : "s"}` : "No new scenes found"));
    } catch (err) {
      t.disabled = false; t.textContent = prev;
      a.fail(err.message);
    }
    return;
  }
  if (t.dataset.scene) { e.preventDefault(); e.stopPropagation(); const x = S.scenes.find((y) => y.sid === t.dataset.scene); if (x) sceneModal(t.dataset.tid, x); return; }
  if (t.dataset.chapters) { showChapters(t.dataset.chapters, t.dataset.tid, t); return; }
  if (t.dataset.chapSave) { const pos = +t.dataset.pos; const h = fmtTime(pos);
    refreshAfter(async () => { await api("/api/scene", { action: "add", id: t.dataset.chapSave, release: t.dataset.rel, pos, name: t.dataset.name || `Scene at ${h}` }); toast("Kept as a scene"); }); return; }
  if (t.id === "np-mark") { markNow(); return; }
  if (t.id === "np-faces") { whoNow(); return; }
  if (t.dataset.facesBuild) { buildInScene(t.dataset.facesBuild, t); return; }
  if (t.dataset.q) { setQuery({ [t.dataset.q]: route().q[t.dataset.q] === t.dataset.v && t.dataset.q !== "tab" && t.dataset.q !== "s" ? "" : t.dataset.v }); return; }
  if (t.dataset.size) { S.posterSize = t.dataset.size; localStorage.foyerSize = S.posterSize; document.documentElement.style.setProperty("--poster", SIZES[S.posterSize]); render(true); return; }
  if (t.dataset.hero) { S.heroGo?.(+t.dataset.hero); S.heroAuto?.(); return; }
  if (t.dataset.heroStep) { S.heroStep?.(+t.dataset.heroStep); S.heroAuto?.(); return; }
  if (t.dataset.intro !== undefined) { await api("/api/settings", { intro: t.dataset.intro }); S.settings.intro = t.dataset.intro;
    toast(t.dataset.intro ? "Intro set" : "No intro before films"); if ($("#modal").hidden) render(true); else settings(); return; }
  if (t.dataset.toggle !== undefined) { t.closest(".ver").classList.toggle("open"); return; }
  if (t.dataset.ins) { const q = $("#q"); q.value = (q.value.trim() + " " + t.dataset.ins).trim(); q.focus(); onSearch(); return; }
  if (t.classList.contains("rail-btn")) { const rail = t.parentElement.querySelector(".rail"); rail.scrollBy({ left: (t.classList.contains("r") ? 1 : -1) * rail.clientWidth * 0.85, behavior: "smooth" }); return; }
  if (t.dataset.find) { onlineModal(t.dataset.find); return; }
  if (t.matches(".card[data-id]")) { location.hash = `#/t/${t.dataset.id}`; }
});
document.addEventListener("change", (e) => { const s = e.target.closest("[data-sel]"); if (s) setQuery({ [s.dataset.sel]: s.value }); });
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && document.activeElement !== $("#q") && !e.target.matches("input,textarea,select")) { e.preventDefault(); $("#q").focus(); }
  else if (e.key === "Escape") { if (!$("#modal").hidden) closeModal(); else if (document.activeElement === $("#q")) { $("#q").blur(); } else history.back(); }
  else if (e.key === "Enter" && e.target.matches(".card.scene")) e.target.querySelector(".art").click();
  else if (e.key === "Enter" && e.target.matches(".card[data-find]")) onlineModal(e.target.dataset.find);
  else if (e.key === "Enter" && e.target.matches(".card[data-id]")) location.hash = `#/t/${e.target.dataset.id}`;
  else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && $("#hero") && S.heroStep && !e.target.matches("input,textarea,select,.card")
           && $("#hero").getBoundingClientRect().bottom > innerHeight * 0.4) { e.preventDefault(); S.heroStep(e.key === "ArrowLeft" ? -1 : 1); S.heroAuto?.(); }
  else if (e.key === " " && S.now.playing && !e.target.matches("input,textarea,select,button")) { e.preventDefault(); control("pause"); }
});
let searchT;
function onSearch() {
  clearTimeout(searchT);
  searchT = setTimeout(() => {
    const q = $("#q").value;
    if (route().parts[0] !== "search") location.hash = `#/search?q=${encodeURIComponent(q)}`;
    else { history.replaceState(null, "", `#/search?q=${encodeURIComponent(q)}`); vSearch(route()); }
  }, 140);
}
$("#q").addEventListener("input", onSearch);
$("#q").addEventListener("keydown", (e) => { if (e.key === "Enter") onSearch(); });
window.addEventListener("scroll", () => $("#top").classList.toggle("solid", window.scrollY > 40), { passive: true });
function wireRails() {
  $$(".rail").forEach((r) => { r.addEventListener("wheel", (e) => { if (Math.abs(e.deltaX) < Math.abs(e.deltaY) && e.shiftKey) { r.scrollLeft += e.deltaY; e.preventDefault(); } }, { passive: false }); });
}

// ---------------------------------------------------------------- now playing
async function pollNow() {
  let n; try { n = await api("/api/now"); } catch { return; }
  S.now = n;
  if (n.failed && n.failed.at !== S.failShown) { S.failShown = n.failed.at; if (!act) toast(n.failed.msg, 8000); }
  showTrouble(n.trouble);
  const bar = $("#np");
  if (!n.playing) { bar.hidden = true; $("#who-panel").hidden = true; document.body.classList.remove("playing"); return; }
  bar.hidden = false; document.body.classList.add("playing");
  const s = n.id && S.byId.get(n.id);
  $("#np-title").textContent = n.title || "Playing";
  $("#np-title").href = n.id ? `#/t/${n.id}` : "#/";
  const a = n.audio || {};
  const ep = n.episode && s?.k === "show" ? "" : "";
  $("#np-sub").textContent = [a.title || a.codec ? `Audio: ${a.title || a.codec}${a.lang ? " (" + a.lang + ")" : ""}` : "", n.sub ? `Subs: ${n.sub.lang || n.sub.title || "on"}` : "",
    n.chapters ? `Chapter ${(n.chapter ?? 0) + 1}/${n.chapters}` : "", ep].filter(Boolean).join("  ·  ");
  const art = img(n.backdrop || s?.b, "w300") || (s ? img(s.p, "w185") || thumb(s) : null);
  if (art && $("#np-art").getAttribute("src") !== art) $("#np-art").src = art;
  $("#np-fill").style.width = n.dur ? `${Math.min(100, (n.pos / n.dur) * 100)}%` : "0";
  $("#np-time").textContent = n.dur ? `${fmtTime(n.pos)} / ${fmtTime(n.dur)}` : fmtTime(n.pos);
  $("#np-pp").textContent = n.paused ? "▶" : "❚❚";
  $("#np-faces").hidden = !S.labels.faces || s?.k !== "film";
  showWho(n.faces);
}
// who's on screen (research only): while paused, the frame's faces named from the film's own cast, as large cards
function showWho(f) {
  const box = $("#who-panel");
  const k = f ? JSON.stringify(f) : "";
  const on = !!f && k !== S.whoGone && (S.now.paused || Date.now() < (S.whoUntil || 0));
  box.hidden = !on;
  if (!on || box.dataset.k === k) return;
  box.dataset.k = k;
  const card = (x) => `<div class="who-card"><a class="who-link" href="#/p/${encodeURIComponent(x.name)}" title="${esc(`${x.name} · score ${x.score.toFixed(2)}`)}">
      <div class="who-face">${x.photo ? `<img src="${esc(img(x.photo, "w185"))}" alt="">` : ph({ t: x.name })}</div>
      <b>${esc(x.name)}</b>${x.role ? `<i>as ${esc(x.role)}</i>` : ""}${x.or ? `<small>or ${esc(x.or)}</small>` : ""}</a>
      <a class="who-follow" href="#/follow?pid=${x.pid}&name=${encodeURIComponent(x.name)}" title="Find ${esc(x.name)} in your other films and make a reel">Follow ›</a></div>`;
  const more = f.unnamed ? `${f.unnamed} more face${f.unnamed === 1 ? "" : "s"} not named` : "";
  box.innerHTML = `<div class="who-head"><b>On screen</b><span class="why">named from the film's cast · research only</span><button class="who-x" id="who-x" title="Hide" aria-label="Hide">×</button></div>
    ${f.faces.length ? `<div class="who-cards">${f.faces.map(card).join("")}</div>` : `<p class="who-none">No one from the cast that Foyer can tell.</p>`}
    ${more && f.faces.length ? `<p class="who-more">${more}</p>` : ""}`;
}
$("#who-panel").addEventListener("click", (e) => { if (e.target.closest("#who-x")) { S.whoGone = $("#who-panel").dataset.k; $("#who-panel").hidden = true; } });
async function buildInScene(id, btn) {
  let r; try { r = await api("/api/faces/build", { id }); } catch { toast("Foyer didn't answer"); return; }
  if (!r.ok) { toast(`In-scene: ${r.error}`, 6000); return; }
  btn.disabled = true; btn.textContent = r.state === "ready" ? "✓ In-scene ready" : "Building in-scene…";
  if (r.state === "ready") return;
  toast("Getting the cast ready: about half a minute", 4000);
  for (let i = 0; i < 60; i++) {                      // follow it until it's ready, while this page is open
    await new Promise((ok) => setTimeout(ok, 3000));
    if (!document.body.contains(btn)) return;
    const d = await api(`/api/title/${id}`).catch(() => null);
    if (d?.faces?.ready) { S.detailCache.set(id, d); btn.textContent = "✓ In-scene ready"; toast(`In-scene ready: ${d.faces.cast} of the cast`, 4000); return; }
    if (d?.faces && !d.faces.building) { btn.disabled = false; btn.textContent = "✦ Build in-scene"; toast("In-scene couldn't be built; see Settings", 6000); return; }
  }
}
async function whoNow() {
  let r; try { r = await api("/api/faces/now", {}); } catch { toast("Foyer didn't answer"); return; }
  if (!r.ok) { toast(`Who's on screen: ${r.error}`, 6000); return; }
  S.whoUntil = Date.now() + 10000; S.whoGone = null;
  showWho({ faces: r.faces, unnamed: r.unnamed });
}
// a film that stopped arriving midway: say so, and offer to go on from another copy
function showTrouble(t) {
  const box = $("#trouble"), on = !!t && t.at !== S.troubleGone && !act;
  box.hidden = !on;
  if (!on) return;
  S.trouble = t; $("#tr-title").textContent = t.title || "The film"; $("#tr-say").textContent = t.msg;
  $("#tr-go").hidden = $("#tr-same").hidden = !t.id;
}
function goOn(same) {
  const t = S.trouble; S.troubleGone = t.at; $("#trouble").hidden = true;
  return follow(t.title || "The film", same ? "Trying this copy again" : "Looking for another copy", `go-on ${t.at} ${same}`, (job) => api("/api/go-on", { at: t.at, same, job }));
}
$("#tr-go").addEventListener("click", () => goOn(false));
$("#tr-same").addEventListener("click", () => goOn(true));
$("#tr-x").addEventListener("click", () => { S.troubleGone = S.trouble.at; $("#trouble").hidden = true; });
function markNow() {
  const n = S.now; if (!n.playing || !n.id) { toast("This file isn't a film in the library"); return; }
  const s = S.byId.get(n.id);
  if (!s || !["film", "concert"].includes(s.k)) { toast("Scenes are for films"); return; }
  S.detailCache.has(n.id) ? sceneModal(n.id, null, n.release) : api(`/api/title/${n.id}`).then((d) => { S.detailCache.set(n.id, d); sceneModal(n.id, null, n.release); });
}
$("#np-bar").addEventListener("click", (e) => {
  if (!S.now.dur) return; const r = e.currentTarget.getBoundingClientRect();
  control("seekto", ((e.clientX - r.left) / r.width) * S.now.dur);
});
$("#settings-btn").addEventListener("click", settings);

// ---------------------------------------------------------------- Ask the library: fixed questions, answered from what was measured
async function vAsk() {
  view.innerHTML = `<div class="page ask"><div class="page-head"><h1>Ask the library</h1><span class="sub" id="ask-sub">Reading the films' measurements…</span>
    <span class="grow"></span><a class="btn small" href="#/tour">Guest tour ›</a><a class="btn small ghost" href="#/room">The room ›</a></div>
    ${findBox()}${soundBox()}<div id="ask-body"></div></div>`;
  wireFind(); wireSound();
  let A; try { A = await api("/api/ask"); } catch (e) { $("#ask-body").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!$("#ask-body")) return;
  S.ask = A;
  const h = A.have;
  $("#ask-sub").textContent = `${h.picture} of ${h.films} films have a picture lane · ${h.sound} have a recorded score` + (h.rendered ? ` · ${h.rendered} more have rendered sound` : "");
  $("#ask-body").innerHTML = A.questions.map((q, n) => askSection(q, n, h)).join("") +
    `<p class="lanes-note">Answers come only from what Foyer measured: the picture from the seekthumbs previews (their coded brightness and colour, not light on the screen), the sound from showings recorded through CamillaDSP, at the volume they were played. Films with no recorded showing but rendered sound (their own mix worked out from the file: an Atmos or DTS:X track by Omniphony's renderer, a 5.1 or 7.1 one decoded as it is, with no ceiling; before EQ, bass management and volume) are listed apart under each sound question, since those levels can't be ranked against recorded ones. A film without either is left out, not guessed at. Each film is answered once per question, at its best stretch. The picture's times come from the copy that has previews, which can be a different cut from the one that plays.</p>`;
  $$("[data-ask-reel]").forEach((b) => b.addEventListener("click", () => askReel(+b.dataset.askReel)));
}
// ---- find a scene: the thumbnails searched by description, or by a picture ("more like this")
// Ready-made searches: scenes that show what the room and the projector can do, and a few that are simply fun to find.
const FIND_TRY = ["a rocket launch at night", "an explosion", "a car chase in the rain", "a spaceship in space", "fireworks over a city",
  "a storm at sea", "lightning in a dark sky", "a desert at sunrise", "a city at night from above", "underwater, fish all around",
  "a snowy forest", "a battle with many soldiers", "a room lit by candles", "a crowd in a stadium"];
function findBox() {
  if (!S.labels.scenesearch) return `<p class="lanes-note find-off">Find a scene by description ("a rocket launch at night") once scene search is installed: <code>bash tools/scenesearch/install.sh</code>, then <code>foyer restart</code>.</p>`;
  return `<form class="find" id="find" role="search"><input id="find-q" type="search" placeholder="Find a scene: a rocket launch at night, rain on a window, a desert at sunrise…" autocomplete="off" aria-label="Describe a scene">
    <button class="btn small" type="submit">Find</button></form>
    <div class="find-try" aria-label="Try one">${FIND_TRY.map((t) => `<button class="chip" type="button" data-find-try="${esc(t)}">${esc(t)}</button>`).join("")}</div>
    <p class="lanes-note" id="find-sub"></p><div id="find-out"></div>`;
}
function findItem(x, i) {
  const s = S.byId.get(x.tid) || { id: x.tid, t: x.title };
  const args = esc(JSON.stringify({ release: x.release, at: x.start, label: `${x.title}: ${fmtTime(x.at)}` }));
  const reel = esc(JSON.stringify([{ id: x.tid, start: x.start, end: x.end, release: x.release, name: `${x.title}: ${fmtTime(x.at)}` }]));
  return `<div class="ask-item"><div class="ask-n">${i + 1}</div>
    <div class="ask-art" data-play="${x.tid}" data-args='${args}' title="Play from ${fmtTime(x.start)}">${imgTag(`/thumb/${x.release}-${x.at}.jpg`, x.title, img(s.b, "w780"))}<span class="play-orb">${PLAY}</span></div>
    <div class="ask-txt"><a class="t" href="#/t/${x.tid}">${esc(x.title)}${x.year ? ` <span class="y">${x.year}</span>` : ""}</a>
      <div class="w">at ${fmtTime(x.at)} · match ${x.score.toFixed(x.score < 1 ? 3 : 2)}</div></div>
    <button class="btn small ghost" data-find-like="${x.tid}" data-at="${x.at}" title="Moments in the library that look like this one">More like this</button>
    <button class="btn small ghost" data-find-reel='${reel}' title="Put this moment in your reel">＋ Reel</button>
    <a class="btn small ghost" href="#/room?id=${x.tid}&from=${x.start}&to=${x.end}">Room</a></div>`;
}
function showFind(R, what) {
  const out = $("#find-out"); if (!out) return;
  const ms = R.moments || [];
  $("#find-sub").textContent = `${what} · searched ${R.films} film${R.films === 1 ? "" : "s"} with thumbnails${R.secs != null ? ` in ${R.secs < 1 ? Math.round(R.secs * 1000) + " ms" : R.secs.toFixed(1) + " s"}` : ""}`;
  out.innerHTML = !ms.length ? `<div class="empty small">${R.films ? "Nothing found." : "No film has been looked at yet: the thumbnails are turned into vectors in the background, while nothing plays."}</div>`
    : `${R.weak ? `<p class="lanes-note">No scene matched well; these are the closest.</p>` : ""}${findBtns(R)}<div class="ask-list">${ms.map(findItem).join("")}</div>`;
  S.found = R; S.foundWhat = what;        // kept, so the answers are still there after the page is drawn again (a moment added to the reel, a way back)
}
const FIND_REEL = 10;                       // "these as a reel" takes this many of a search's moments, the best first
const savedSearches = () => S.settings.saved_searches || [];
const isSaved = (q) => savedSearches().some((x) => x.toLowerCase() === q.toLowerCase());
const findMoment = (x, name) => ({ id: x.tid, start: x.start, end: x.end, release: x.release, name: name || `${x.title}: ${fmtTime(x.at)}` });
function findBtns(R) {
  if (!R.query || R.weak) return "";        // a picture's look-alikes and a search that found nothing good aren't a theme
  const n = Math.min(FIND_REEL, R.moments.length);
  return `<div class="btns find-btns"><button class="btn small ghost" data-find-all title="Put the best ${n} of these moments at the end of your reel, 42 seconds each">＋ Make these a reel</button>
    <button class="btn small ghost" data-find-keep="${esc(R.query)}" title="A row of these moments on Showcase, under Themes; it follows the library as films are added">${isSaved(R.query) ? "✓ Kept on Showcase (let go)" : "Keep as a Showcase row"}</button></div>`;
}
async function findAll(ms, q) {
  const items = ms.slice(0, FIND_REEL).map((x) => findMoment(x, `${q}: ${x.title}`));
  await refreshAfter(async () => { await api("/api/reel", { action: "moments", items }); toast(`${items.length} moments added to your reel (Showcase › Your reel)`, 4000); });
}
async function findKeep(q, on) {
  await refreshAfter(async () => { await api("/api/scenesearch", { action: on ? "keep" : "forget", q }); toast(on ? "Kept: Showcase › Themes" : "Let go", 3000); });
}
function themeCard(x) {
  const s = S.byId.get(x.tid) || { id: x.tid, t: x.title };
  const args = esc(JSON.stringify({ release: x.release, at: x.start, label: `${x.title}: ${fmtTime(x.at)}` }));
  return `<div class="card wide scene" data-id="${s.id}" tabindex="0"><div class="art" data-play="${x.tid}" data-args='${args}' title="Play from ${fmtTime(x.start)}">${ph(s, x.title)}${imgTag(`/thumb/${x.release}-${x.at}.jpg`, x.title, img(s.b, "w780"))}
      <div class="tags"><span class="badge gold">${fmtTime(x.at)}</span></div><div class="hover-play"><span class="play-orb">${PLAY}</span></div></div>
    <div class="cap"><div class="t">${esc(x.title)}</div><div class="s">${x.year || ""}</div></div></div>`;
}
async function themesHtml() {
  if (!S.labels.scenesearch) return `<div class="empty">Themes are searches kept from Ask › Find a scene, once scene search is installed (<code>bash tools/scenesearch/install.sh</code>).</div>`;
  if (!savedSearches().length) return `<div class="empty">No themes yet. On <a href="#/ask">Ask</a>, find a scene by description and press <b>Keep as a Showcase row</b>: the row stays here and follows the library as films are added.</div>`;
  const R = await api("/api/scenesearch?saved=1");
  S.themes = R.saved;
  return R.saved.map((t, n) => `<section class="row theme"><div class="row-head"><h2>${esc(t.q)}</h2><span class="why">${t.error ? esc(t.error) : `${t.moments.length} moments${t.weak ? " · no scene matches well now" : ""}`}</span>
      <span class="grow"></span>${t.moments.length ? `<button class="btn small ghost" data-theme-reel="${n}">＋ Make these a reel</button>` : ""}<button class="btn small ghost" data-theme-forget="${esc(t.q)}">Let go</button></div>
    <div class="rail-wrap"><button class="rail-btn l" aria-label="Scroll left">‹</button><div class="rail">${t.moments.map(themeCard).join("")}</div><button class="rail-btn r" aria-label="Scroll right">›</button></div></section>`).join("");
}
// ---- a mood for tonight: films, each with three thumbnails that show why (scenesearch.py, mood.py)
function moodCard(f) {
  const s = S.byId.get(f.tid) || { id: f.tid, t: f.title };
  const len = f.minutes ? ` · ${Math.floor(f.minutes / 60)}h ${f.minutes % 60}m` : "";
  const why = f.why.map((x) => { const args = esc(JSON.stringify({ release: x.release, at: x.start, label: `${x.title}: ${fmtTime(x.at)}` }));
    return `<div class="art" data-play="${x.tid}" data-args='${args}' title="Play from ${fmtTime(x.start)}">${imgTag(`/thumb/${x.release}-${x.at}.jpg`, x.title)}<div class="tags"><span class="badge gold">${fmtTime(x.at)}</span></div></div>`; }).join("");
  const asked = Object.keys(f.parts).filter((k) => k !== "picture" && k !== "heard");
  const heard = f.heard_cues && f.heard_cues.length ? `<div class="mood-heard">Heard: ${f.heard_cues.map(([at, t]) => `<span title="at ${fmtTime(at)}">[${esc(t)}]</span>`).join(" ")}${f.heard > 0 ? ` <span class="dim">· ${f.heard} an hour</span>` : ""}</div>` : "";
  return `<div class="mood-film"><a class="mood-poster" href="#/t/${f.tid}">${ph(s, f.title)}${imgTag(img(s.p) || "", f.title)}</a>
    <div class="mood-body"><a class="t" href="#/t/${f.tid}">${esc(f.title)}</a><div class="s">${f.year || ""}${len}${f.watched ? " · watched" : ""}${asked.length ? ` · ${asked.map((k) => `${k === "bright" ? "brightness" : "colour"} ${Math.round(f.parts[k] * 100)}%`).join(", ")}` : ""}</div>
      ${heard}<div class="mood-why">${why}</div>
      <div class="mood-act"><button class="btn small" data-play="${f.tid}">${PLAY}Play</button><button class="btn small ghost" data-wl="${f.tid}">${s.wl ? CHECK : PLUS}My List</button><button class="btn small ghost" data-programme="${f.tid}">Programme</button></div></div></div>`;
}
function showMood(R) {
  const out = $("#mood-out"), sub = $("#mood-sub"); if (!out) return;
  const a = R.asked, said = [a.max ? `under ${a.max} min` : "", a.min ? `over ${a.min} min` : "",
    ...Object.entries(a.traits).map(([k, v]) => (k === "bright" ? (v > 0 ? "bright" : "dark") : (v > 0 ? "colourful" : "muted")))].filter(Boolean);
  const left = [R.left_out.watched ? `${R.left_out.watched} watched left out` : "", R.left_out.runtime ? `${R.left_out.runtime} too long or short` : ""].filter(Boolean);
  if (a.heard) said.push(`listened for in the subtitles' sound cues (${R.heard_films} films have them)`);
  sub.textContent = `${R.films.length ? `${R.films.length} of ${R.looked} films` : "Nothing fits"}${said.length ? ` · asked of the picture, the clock and the sound: ${said.join(", ")}` : ""}${left.length ? ` · ${left.join(", ")}` : ""}${R.flat ? " · the pictures hardly tell the films apart on this: a weak answer" : ""}`;
  out.innerHTML = `<div class="mood-grid">${R.films.map(moodCard).join("")}</div>`;
}
function wireMood() {
  const f = $("#mood-f"); if (!f) return;
  if (S.mood) { $("#mood-q").value = S.mood.query; showMood(S.mood); }
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("#mood-q").value.trim(); if (!q) return;
    S.moodWatched = $("#mood-w").checked;
    $("#mood-sub").textContent = "Looking…";
    try { S.mood = await api(`/api/mood?q=${encodeURIComponent(q)}${S.moodWatched ? "&watched=1" : ""}`); showMood(S.mood); } catch (err) { $("#mood-sub").textContent = err.message; }
  });
}
// ---- shelves by place: each place searched across every film's thumbnails in the background (scenesearch.py)
const shelfWhy = (sh) => `${sh.n} film${sh.n === 1 ? "" : "s"} · about ${sh.minutes} min there`;
function shelfRow(sh, n, buttons = true) {
  return `<section class="row theme"><div class="row-head"><h2>${esc(sh.name)}</h2><span class="why">${shelfWhy(sh)}</span><span class="grow"></span>
      ${buttons ? `<button class="btn small" data-shelf-play="${esc(sh.name)}" title="Each film's moment here, one after another, with a card naming the film">▶ Play as a tour</button>
      <button class="btn small ghost" data-shelf-reel="${n}">＋ Make these a reel</button>` : `<a class="more" href="#/showcase?tab=places">All places ›</a>`}</div>
    <div class="rail-wrap"><button class="rail-btn l" aria-label="Scroll left">‹</button><div class="rail">${sh.films.map(themeCard).join("")}</div><button class="rail-btn r" aria-label="Scroll right">›</button></div></section>`;
}
async function placesHtml() {
  if (!S.labels.scenesearch) return `<div class="empty">Places come from scene search's vectors, once it is installed (<code>bash tools/scenesearch/install.sh</code>).</div>`;
  const R = await api("/api/shelves");
  S.shelves = R.shelves;
  if (!R.shelves.length) return `<div class="empty">${R.waiting ? "The shelves are made in scene search's next background round." : "No place has enough films yet."}</div>`;
  return R.shelves.map((sh, n) => shelfRow(sh, n)).join("") + `<p class="lanes-note">A film is on a place's shelf when at least ${R.min} of its thumbnails (about a minute) look like the place to the scene-search model, and it brings its best moment there. ${R.few.length ? `Too few films for a shelf: ${R.few.map(esc).join(", ")}. ` : ""}Add places of your own in Settings.${R.waiting ? " The films or the places have changed: these shelves are made again in the next background round." : ""}</p>`;
}
async function homePlaces() {
  const box = $("#home-places"); if (!box || !S.labels.scenesearch) return;
  let R; try { R = await api("/api/shelves"); } catch { return; }
  if (!$("#home-places") || !R.shelves.length) return;
  const day = Math.floor(Date.now() / 86400000), k = R.shelves.length;            // two places, a different two each day
  const pick = [...new Set([day % k, (day + 1) % k])].map((i) => R.shelves[i]);
  box.innerHTML = pick.map((sh) => shelfRow(sh, 0, false)).join("");
}
function wireFind() {
  const f = $("#find"); if (!f) return;
  if (S.found) { showFind(S.found, S.foundWhat); if (S.found.query) $("#find-q").value = S.found.query; }
  api("/api/scenesearch").then((st) => { if ($("#find-sub") && !$("#find-out").innerHTML) $("#find-sub").textContent =
    `${st.films} of ${st.thumbs} films with thumbnails can be searched${st.busy ? ` · now looking at ${st.busy}` : ""}${st.error ? ` · last problem: ${st.error}` : ""}`; }).catch(() => {});
  const find = async (q) => {
    $("#find-sub").textContent = "Looking…";
    for (const c of document.querySelectorAll("[data-find-try]")) c.classList.toggle("on", c.dataset.findTry === q);
    try { showFind(await api(`/api/scenesearch?q=${encodeURIComponent(q)}`), `“${q}”`); } catch (err) { $("#find-sub").textContent = err.message; }
  };
  f.addEventListener("submit", (e) => { e.preventDefault(); const q = $("#find-q").value.trim(); if (q) find(q); });
  $(".find-try")?.addEventListener("click", (e) => { const c = e.target.closest("[data-find-try]"); if (!c) return; $("#find-q").value = c.dataset.findTry; find(c.dataset.findTry); });
  $(".ask").addEventListener("click", async (e) => {
    const lk = e.target.closest("[data-find-like]"), rl = e.target.closest("[data-find-reel]");
    if (lk) { $("#find-sub").textContent = "Looking…";
      try { const R = await api(`/api/scenesearch?like=${lk.dataset.findLike}&at=${lk.dataset.at}`); showFind(R, `Like ${R.of.title} at ${fmtTime(R.of.at)}`); $("#find").scrollIntoView({ block: "start" }); }
      catch (err) { $("#find-sub").textContent = err.message; } }
    const all = e.target.closest("[data-find-all]"), kp = e.target.closest("[data-find-keep]");
    if (all && S.found?.query) await findAll(S.found.moments, S.found.query);
    if (kp) { const q = kp.dataset.findKeep; await findKeep(q, !isSaved(q)); }
    if (rl) { const items = JSON.parse(rl.dataset.findReel);
      await refreshAfter(async () => { await api("/api/reel", { action: "moments", items }); toast("Added to your reel (Showcase › Your reel)", 3500); }); }
  });
}
// ---- find a sound, the text side: the films' subtitle cues searched by description (cuefind.py); CLAP's side joins later
const SOUND_TRY = ["thunder", "a helicopter", "explosions", "sirens", "crowd cheering", "tense music", "a choir", "dogs barking", "applause", "rain"];
function soundBox() {
  return `<form class="find" id="sfind" role="search"><input id="sfind-q" type="search" placeholder="Find a sound: thunder, a helicopter, a choir, crowd cheering…" autocomplete="off" aria-label="Describe a sound">
    <button class="btn small" type="submit">Find</button></form>
    <div class="find-try" id="sfind-try" aria-label="Try one">${SOUND_TRY.map((t) => `<button class="chip" type="button" data-sound-try="${esc(t)}">${esc(t)}</button>`).join("")}</div>
    <p class="lanes-note" id="sfind-sub"></p><div id="sfind-out"></div>`;
}
function soundItem(x, i) {
  const s = S.byId.get(x.tid) || { id: x.tid, t: x.title };
  const args = esc(JSON.stringify({ release: x.release || undefined, at: x.start, label: `${x.title}: ${fmtTime(x.at)}` }));
  const reel = esc(JSON.stringify([findMoment(x)]));
  const more = x.n > 1 ? ` · ${x.n} cues` : "";
  return `<div class="ask-item"><div class="ask-n">${i + 1}</div>
    <div class="ask-art" data-play="${x.tid}" data-args='${args}' title="Play from ${fmtTime(x.start)}">${x.release ? imgTag(`/thumb/${x.release}-${x.at}.jpg`, x.title, img(s.b, "w780")) : imgTag(img(s.b, "w780") || "", x.title)}<span class="play-orb">${PLAY}</span></div>
    <div class="ask-txt"><a class="t" href="#/t/${x.tid}">${esc(x.title)}${x.year ? ` <span class="y">${x.year}</span>` : ""}</a>
      <div class="w">at ${fmtTime(x.at)}${more}</div><div class="w" title="${esc(x.cues.map((c) => `[${c}]`).join(" "))}">[${esc(x.cue)}]</div></div>
    <button class="btn small ghost" data-sound-reel='${reel}' title="Put this moment in your reel">＋ Reel</button>
    <a class="btn small ghost" href="#/room?id=${x.tid}&from=${x.start}&to=${x.end}">Room</a></div>`;
}
function showSound(R) {
  const out = $("#sfind-out"); if (!out) return;
  const ms = R.moments || [];
  $("#sfind-sub").textContent = `“${R.query}” · searched the sound and music cues of ${R.films} film${R.films === 1 ? "" : "s"} with subtitles for the deaf and hard of hearing`;
  out.innerHTML = !ms.length ? `<div class="empty small">${R.films ? "No cue says that." : "No film has such subtitles kept yet (Shapes collects them)."}</div>`
    : `${R.weak ? `<p class="lanes-note">No cue has every word; these have the rarest of them.</p>` : ""}<div class="ask-list">${ms.map(soundItem).join("")}</div>`;
  S.sfound = R;
}
function wireSound() {
  const f = $("#sfind"); if (!f) return;
  if (S.sfound) { showSound(S.sfound); $("#sfind-q").value = S.sfound.query; }
  const find = async (q) => {
    $("#sfind-sub").textContent = "Listening through the subtitles…";
    for (const c of document.querySelectorAll("[data-sound-try]")) c.classList.toggle("on", c.dataset.soundTry === q);
    try { showSound(await api(`/api/findsound?q=${encodeURIComponent(q)}`)); } catch (err) { $("#sfind-sub").textContent = err.message; }
  };
  f.addEventListener("submit", (e) => { e.preventDefault(); const q = $("#sfind-q").value.trim(); if (q) find(q); });
  $("#sfind-try").addEventListener("click", (e) => { const c = e.target.closest("[data-sound-try]"); if (!c) return; $("#sfind-q").value = c.dataset.soundTry; find(c.dataset.soundTry); });
  $("#sfind-out").addEventListener("click", async (e) => {
    const rl = e.target.closest("[data-sound-reel]"); if (!rl) return;
    const items = JSON.parse(rl.dataset.soundReel);
    await refreshAfter(async () => { await api("/api/reel", { action: "moments", items }); toast("Added to your reel (Showcase › Your reel)", 3500); });
  });
}
function askSection(q, n, have) {
  const none = q.needs === "sound" && !have.sound && !have.shelf_sound && !have.rendered
    ? "No showing has been recorded yet. The answers come as you watch, with the sound going through CamillaDSP."
    : q.needs === "picture" && !have.picture ? "No picture lanes yet: they're made in the background from the seekthumbs previews." : "";
  const list = (xs, shelf) => `<div class="ask-list">${xs.map((x, i) => askItem(x, i, shelf)).join("")}</div>`;
  const reel = q.films.length ? `<button class="btn small ghost" data-ask-reel="${n}" title="Put these stretches at the end of your reel, five minutes of each at most. They don't become saved scenes">＋ Make these a reel</button>` : "";
  return `<div class="section ask-q"><h2>${esc(q.label)}<span class="why">${esc(q.how)}</span></h2>
    ${none ? `<div class="empty small">${none}</div>` : q.films.length ? list(q.films, false) : q.rendered?.length ? "" : `<div class="empty small">No film has a stretch like this in what was measured.</div>`}
    ${q.rendered?.length ? `<h3 class="ask-shelf">Rendered from the file, not recorded<span class="why"> · levels before EQ${q.id === "bass" ? ", bass management (the sub is the LFE channel alone)" : ""} and volume, so listed apart</span></h3>${list(q.rendered, false)}` : ""}
    ${q.shelf?.length ? `<h3 class="ask-shelf">On the demo shelf</h3>${list(q.shelf, true)}` : ""}
    <div class="btns">${reel}</div></div>`;
}
function askItem(x, i, shelf) {
  const s = S.byId.get(x.tid) || { id: x.tid, t: x.title };
  const label = `${x.title}: ${fmtTime(x.start)}`;
  const args = esc(JSON.stringify({ release: x.release || undefined, at: x.start, label }));
  const pic = x.release ? `/thumb/${x.release}-${Math.floor(x.start + Math.min(30, (x.end - x.start) / 2))}.jpg` : thumb(s) || img(s.b, "w780");
  return `<div class="ask-item">
    <div class="ask-n">${i + 1}</div>
    <div class="ask-art" data-play="${x.tid}" data-args='${args}' title="Play from ${fmtTime(x.start)}">${imgTag(pic, x.title, img(s.b, "w780"))}<span class="play-orb">${PLAY}</span></div>
    <div class="ask-txt"><a class="t" href="#/t/${x.tid}">${esc(x.title)}${x.year ? ` <span class="y">${x.year}</span>` : ""}</a>
      <div class="m">${esc(x.text)}</div><div class="w">${fmtTime(x.start)} to ${fmtTime(x.end)}${shelf ? " · demo shelf" : ""}${x.source === "rendered" ? (x.sampled ? " · rendered, sampled" : " · rendered") : ""}</div></div>
    <a class="btn small ghost" href="#/room?id=${x.tid}&from=${x.start}&to=${x.end}" title="Replay it in the room view">Room</a></div>`;
}
const REEL_MOMENT_S = 300;                  // a reel takes this much of a long stretch, from its start
async function askReel(n) {
  const q = S.ask?.questions[n]; if (!q) return;
  const items = q.films.map((x) => ({ id: x.tid, start: x.start, end: Math.min(x.end, x.start + REEL_MOMENT_S), release: x.release, name: `${q.label}: ${x.title}` }));
  await refreshAfter(async () => { await api("/api/reel", { action: "moments", items }); toast(`${items.length} stretches added to your reel, ${REEL_MOMENT_S / 60} minutes of each at most (Showcase › Your reel)`, 4500); });
}

// ---------------------------------------------------------------- the room: the measured layout, and a film's score replayed in it
async function vRoom(r) {
  view.innerHTML = `<div class="page room"><div class="page-head"><h1>The room</h1><span class="sub" id="room-sub">Reading Omniphony's layout…</span></div>
    <div class="room-stage"><canvas id="room-cv" role="img" aria-label="The room drawn in 3D: the screen, the seat and each speaker. Drag to turn it."></canvas>
      <div class="room-hint">drag to turn · double-click to reset</div></div>
    <div class="room-bar" id="room-bar" hidden><button class="btn small" id="room-go">${PLAY}Replay</button>
      <input type="range" id="room-t" min="0" max="1" step="0.1" value="0" aria-label="Where in the stretch"><span class="room-time" id="room-time"></span>
      <button class="btn small ghost" id="room-play-film">Play it in the theatre</button></div>
    <p class="lanes-note" id="room-note"></p><div id="room-pick"></div><div id="room-lab"></div></div>`;
  let R; try { R = await api("/api/room"); } catch (e) { $("#room-sub").textContent = e.message; return; }
  if (!$("#room-cv")) return;
  const rm = R.room, unset = rm.unset || [];
  $("#room-sub").textContent = R.error ? R.error : `${R.speakers.length} speakers, from Omniphony's measured layout`;
  const notes = [`Each speaker's direction from the seat is Omniphony's measurement (${esc(R.source)}); it's drawn where that direction meets a wall or the ceiling.`,
    unset.length ? `The room's size (${esc(rm.ft)} ft) and the seat's place in it ${unset.includes("room_ft") ? "are" : "partly are"} not measured: set ${unset.map((k) => `<code>${k}</code>`).join(", ")} in foyer.ini.` : `Room ${esc(rm.ft)} ft, from foyer.ini.`];
  R.speakers.filter((s) => s.why || s.placed).forEach((s) => notes.push(`${esc(s.name)}: ${esc(s.why || s.placed)}.`));
  $("#room-note").innerHTML = notes.join("<br>");
  const room = roomScene($("#room-cv"), R);
  S.leave = () => room.stop();
  roomLab();
  if (r.q.id) roomReplay(room, r.q.id, +r.q.from || 0, r.q.to ? +r.q.to : null);
  else roomPick();
}
// Spatial-Lab, the test bench that moves a sound around these speakers: Foyer starts it, says how it is and links to its page.
// What it plays is driven from that page alone, which holds its mute, its panic button and its watchdog.
async function roomLab(said) {
  let L; try { L = await api("/api/lab"); } catch { return; }      // another computer: not offered there
  const el = $("#room-lab"); if (!el || !L.on) return;
  let say, btn = "";
  if (L.running) {
    const facts = [L.backend === "null" ? "silent (its null backend)" : L.route ? `route: ${esc(L.route)}` : "", L.muted ? "muted" : "making sound",
      L.ceiling_db != null ? `level ceiling ${esc(L.ceiling_db)} dBFS` : ""].filter(Boolean).join(" · ");
    say = `Running${facts ? `: ${facts}` : ""}. It makes sound only from its own page, which holds its mute and its panic button.`;
    btn = `<a class="btn small" href="${esc(L.page)}" target="_blank" rel="noopener">Open Spatial-Lab ↗</a><a class="btn small" href="#/where">Where was that? ›</a>` +
      (L.ours ? `<button class="btn small ghost" id="lab-stop">Stop it</button>` : `<span class="q">Started outside Foyer, so it's stopped there.</span>`);
  } else if (L.starting) {
    say = "Starting…"; btn = `<button class="btn small ghost" id="lab-stop">Stop it</button>`;
  } else if (!L.installed) {
    say = `Spatial-Lab isn't installed on this computer: the <code>${esc(L.command)}</code> command wasn't found. If it lives elsewhere, set <code>lab_cmd</code> in foyer.ini.`;
  } else {
    say = "A 3D test bench: drag a test sound around the room, or play a path, and hear it on the real speakers. It starts muted, and its level ceiling is set in its own config, not here.";
    btn = L.playing ? `<span class="q">The player is open. Both play through the same speakers, so stop the film first.</span>` : `<button class="btn small" id="lab-start">Start Spatial-Lab</button>`;
  }
  const warn = (L.warnings || []).map((w) => `<br>Spatial-Lab says: ${esc(w)}`).join("");
  el.innerHTML = `<div class="section"><h2>Spatial-Lab<span class="why">move a test sound around these speakers</span></h2>
    <p class="lab-note">${said ? `${esc(said)}<br>` : ""}${say}${warn}</p><div class="room-pick">${btn}</div></div>`;
  const act = (action, busy) => async (ev) => {
    ev.target.disabled = true; ev.target.textContent = busy;
    let err = ""; try { const j = await api("/api/lab", { action }); if (j.ok === false) err = j.error; } catch (e) { err = e.message; }
    roomLab(err);
  };
  $("#lab-start")?.addEventListener("click", act("start", "Starting…"));
  $("#lab-stop")?.addEventListener("click", act("stop", "Stopping…"));
  if (L.starting) setTimeout(() => { if ($("#room-lab") === el) roomLab(); }, 1500);
}
// the room page with no film: offer the stretches Ask the library found
async function roomPick() {
  let A = S.ask; if (!A) try { A = S.ask = await api("/api/ask"); } catch { return; }
  const el = $("#room-pick"); if (!el) return;
  const picks = A.questions.filter((q) => q.films.length || q.rendered?.length).map((q) => [q, (q.films.length ? q.films : q.rendered).slice(0, 3)]);
  el.innerHTML = picks.length ? `<div class="section"><h2>Replay a stretch<span class="why">from Ask the library</span></h2>${picks.map(([q, xs]) =>
    `<div class="room-pick"><span class="q">${esc(q.label)}</span>${xs.map((x) => `<a class="chip" href="#/room?id=${x.tid}&from=${x.start}&to=${x.end}">${esc(x.title)} · ${fmtTime(x.start)}</a>`).join("")}</div>`).join("")}</div>` : "";
}
async function roomReplay(room, tid, from, to) {
  let P; try { P = await api(`/api/room/${tid}?from=${from}${to ? `&to=${to}` : ""}`); } catch (e) { toast(e.message, 5000); return; }
  if (!$("#room-bar")) return;
  const bar = $("#room-bar"), rng = $("#room-t"), tm = $("#room-time"), go = $("#room-go");
  bar.hidden = false; rng.min = P.start; rng.max = P.end; rng.value = P.start;
  const col = (P.channels || []).reduce((m, n, i) => (m[n] = i, m), {});
  const have = Object.keys(P.rows).length;
  $("#room-sub").textContent = `${P.title}, ${fmtTime(P.start)} to ${fmtTime(P.end)}`;
  const line = have && P.source === "rendered" ? `Replaying what ${P.decoded ? "the film's 5.1 or 7.1 mix, decoded from the file, sends each speaker (no ceiling: the bed upmix isn't modelled;" : "Omniphony's renderer worked out for each speaker from the file ("} RMS per second, before room EQ, bass management and mpv's volume)${P.sampled ? `, sampled: ${P.sampled.kept} s of every ${P.sampled.every} s, each held until the next` : ""}. No showing of this stretch was recorded. This is a replay, not the live sound.`
    : have ? `Replaying what each speaker was sent in a recorded showing (RMS per second, after EQ and mpv's volume): ${have} of ${P.end - P.start} seconds here were recorded. This is a replay, not the live sound.`
    : "No showing of this stretch was recorded, so the speakers stay dark. The screen follows the preview thumbnails.";
  $("#room-note").innerHTML = line + "<br>" + $("#room-note").innerHTML;
  const level = (sec) => {                   // speaker name -> 0..1, from -60..0 dBFS; null where the second wasn't recorded
    const a = P.rows[String(Math.floor(sec))], out = {};
    if (!a) return null;
    for (const [n, i] of Object.entries(col)) { const v = a[i]; out[n] = v == null ? null : Math.max(0, Math.min(1, (v + 60) / 60)); }
    return out;
  };
  const screen = (sec) => { const p = P.picture; if (!p) return null; const r = p.rows[Math.floor(sec / p.interval) - p.first]; return r ? r : null; };
  let t = P.start, on = false, last = 0;
  const show = () => { rng.value = t; tm.textContent = `${fmtTime(t)} / ${fmtTime(P.end)}`; room.set(level(t), screen(t), have > 0); };
  const tick = (now) => { if (!on) return; t += Math.min(0.25, (now - (last || now)) / 1000); last = now;
    if (t >= P.end) { t = P.end; on = false; go.innerHTML = `${PLAY}Replay`; } show(); if (on) requestAnimationFrame(tick); };
  go.addEventListener("click", () => { on = !on; last = 0; if (on && t >= P.end) t = P.start; go.innerHTML = on ? "❚❚ Pause" : `${PLAY}Replay`; if (on) requestAnimationFrame(tick); });
  rng.addEventListener("input", () => { t = +rng.value; show(); });
  $("#room-play-film").addEventListener("click", () => play(tid, { at: Math.floor(t), label: `${P.title}: ${fmtTime(Math.floor(t))}` }));
  const prev = S.leave; S.leave = () => { on = false; prev && prev(); };
  show();
}
// a plain canvas drawing: x right, y toward the screen, z up, in metres; the camera turns around the room's middle
function roomScene(cv, R) {
  const rm = R.room, W = rm.w, D = rm.d, H = rm.h, seat = rm.seat;
  const C = [0, D / 2, H / 2];
  let az = -0.5, el = 0.42, lv = null, scr = null, rec = false, alive = true, drag = null, marks = [];
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const unit = (a) => { const n = Math.hypot(...a) || 1; return a.map((v) => v / n); };
  function draw() {
    if (!alive || !document.body.contains(cv)) return;
    const w = cv.clientWidth, h = Math.round(Math.min(560, Math.max(320, w * 0.56))), dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); cv.style.height = h + "px";
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    const dist = Math.max(W, D, H) * 2.4;
    const cam = [C[0] + dist * Math.sin(az) * Math.cos(el), C[1] - dist * Math.cos(az) * Math.cos(el), C[2] + dist * Math.sin(el)];
    const f = unit(sub(C, cam)), rt = unit(cross(f, [0, 0, 1])), up = cross(rt, f);
    const fov = Math.min(w, h * 1.6) * 0.9;
    const P = (p) => { const v = sub(p, cam), z = dot(v, f); return [w / 2 + fov * dot(v, rt) / z, h / 2 - fov * dot(v, up) / z, z]; };
    const poly = (pts, fill, stroke) => { g.beginPath(); pts.map(P).forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath();
      if (fill) { g.fillStyle = fill; g.fill(); } if (stroke) { g.strokeStyle = stroke; g.lineWidth = 1; g.stroke(); } };
    const x0 = -W / 2, x1 = W / 2;
    poly([[x0, 0, 0], [x1, 0, 0], [x1, D, 0], [x0, D, 0]], "rgba(255,255,255,.035)", "rgba(255,255,255,.16)");
    g.strokeStyle = "rgba(255,255,255,.05)";                       // a floor grid, a foot apart
    for (let x = x0 + 0.3048; x < x1; x += 0.3048) { const a = P([x, 0, 0]), b = P([x, D, 0]); g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke(); }
    for (let y = 0.3048; y < D; y += 0.3048) { const a = P([x0, y, 0]), b = P([x1, y, 0]); g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke(); }
    poly([[x0, D, 0], [x1, D, 0], [x1, D, H], [x0, D, H]], "rgba(255,255,255,.02)", "rgba(255,255,255,.14)");
    for (const p of [[x0, 0], [x1, 0]]) poly([[p[0], p[1], 0], [p[0], p[1], H], [p[0], D, H], [p[0], D, 0]], null, "rgba(255,255,255,.10)");
    poly([[x0, 0, H], [x1, 0, H], [x1, D, H], [x0, D, H]], null, "rgba(255,255,255,.08)");
    // the screen on the front wall, lit with the frame's colour when there is one
    const sw = Math.min(W * 0.78, 2.6), sh = Math.min(sw * 9 / 16, H * 0.6), sz = Math.max(0.35, Math.min(0.9, H - sh - 0.2));
    const sc = scr ? `rgb(${scr[0]},${scr[1]},${scr[2]})` : "rgba(205,200,190,.16)";
    if (scr) { const m = P([0, D, sz + sh / 2]); const gl = g.createRadialGradient(m[0], m[1], 0, m[0], m[1], fov * sw / Math.max(1, m[2]));
      gl.addColorStop(0, `rgba(${scr[0]},${scr[1]},${scr[2]},.35)`); gl.addColorStop(1, "rgba(0,0,0,0)"); g.fillStyle = gl; g.fillRect(0, 0, w, h); }
    poly([[-sw / 2, D - 0.01, sz], [sw / 2, D - 0.01, sz], [sw / 2, D - 0.01, sz + sh], [-sw / 2, D - 0.01, sz + sh]], sc, "rgba(255,255,255,.35)");
    // the seat, and a faint line to each speaker along its measured direction
    const sp = P(seat), seatFloor = P([seat[0], seat[1], 0]);
    g.strokeStyle = "rgba(255,255,255,.18)"; g.beginPath(); g.moveTo(seatFloor[0], seatFloor[1]); g.lineTo(sp[0], sp[1]); g.stroke();
    const spk = R.speakers.filter((s) => s.at).map((s) => ({ s, p: P(s.at) })).sort((a, b) => b.p[2] - a.p[2]);
    for (const { s, p } of spk) { if (!s.dir) continue; g.strokeStyle = "rgba(232,182,90,.16)"; g.setLineDash([3, 4]); g.beginPath(); g.moveTo(sp[0], sp[1]); g.lineTo(p[0], p[1]); g.stroke(); g.setLineDash([]); }
    const sr = Math.max(3, 0.07 * fov / sp[2]);
    g.fillStyle = "#f4f1ea"; g.beginPath(); g.arc(sp[0], sp[1], sr, 0, Math.PI * 2); g.fill();
    g.font = "12px system-ui, sans-serif"; g.fillStyle = "#b3aea4"; g.fillText("Seat", sp[0] + sr + 5, sp[1] + 4);
    // the speakers: each glows with what it was sent
    for (const { s, p } of spk) {
      const r = Math.max(4, 0.08 * fov / p[2]), v = lv ? lv[s.name] : null;
      if (v != null && v > 0) { const gl = g.createRadialGradient(p[0], p[1], 0, p[0], p[1], r * (2 + 6 * v));
        gl.addColorStop(0, `rgba(246,214,144,${0.25 + 0.7 * v})`); gl.addColorStop(1, "rgba(232,182,90,0)"); g.fillStyle = gl;
        g.beginPath(); g.arc(p[0], p[1], r * (2 + 6 * v), 0, Math.PI * 2); g.fill(); }
      g.fillStyle = v != null ? `rgba(232,182,90,${0.45 + 0.55 * v})` : rec && lv ? "#3a3630" : "#5c574e";
      g.strokeStyle = "rgba(255,255,255,.5)"; g.beginPath(); g.arc(p[0], p[1], r, 0, Math.PI * 2); g.fill(); g.stroke();
      g.fillStyle = "#f4f1ea"; g.fillText(s.name, p[0] + r + 4, p[1] + 4);
    }
    for (const m of marks) {                        // directions asked for: a line from the seat to where it meets the room
      const at = wallAt(m.dir); if (!at) continue;
      const p = P(at), r = Math.max(5, 0.1 * fov / p[2]);
      g.strokeStyle = m.colour; g.lineWidth = 2; g.setLineDash(m.dash ? [5, 5] : []); g.beginPath(); g.moveTo(sp[0], sp[1]); g.lineTo(p[0], p[1]); g.stroke(); g.setLineDash([]);
      g.fillStyle = m.colour; g.beginPath(); g.arc(p[0], p[1], r, 0, Math.PI * 2); g.fill();
      g.font = "600 12px system-ui, sans-serif"; g.fillText(m.label, p[0] + r + 5, p[1] - 6); g.font = "12px system-ui, sans-serif";
    }
  }
  // a direction from the seat (x right, y toward the screen, z up) -> where it meets a wall, the floor or the ceiling
  const wallAt = (d) => { let best = null; const lo = [-W / 2, 0, 0], hi = [W / 2, D, H];
    for (let i = 0; i < 3; i++) { if (Math.abs(d[i]) < 1e-9) continue;
      const t = ((d[i] > 0 ? hi[i] : lo[i]) - seat[i]) / d[i]; if (t > 0 && (best == null || t < best)) best = t; }
    return best == null ? null : seat.map((v, i) => v + best * d[i]); };
  const press = (e) => { drag = [e.clientX, e.clientY, az, el]; cv.setPointerCapture(e.pointerId); };
  const move = (e) => { if (!drag) return; az = drag[2] + (e.clientX - drag[0]) / 220; el = Math.max(0.05, Math.min(1.45, drag[3] + (e.clientY - drag[1]) / 220)); draw(); };
  cv.addEventListener("pointerdown", press); cv.addEventListener("pointermove", move);
  cv.addEventListener("pointerup", () => { drag = null; }); cv.addEventListener("dblclick", () => { az = -0.5; el = 0.42; draw(); });
  let rt; const onResize = () => { clearTimeout(rt); rt = setTimeout(draw, 120); }; window.addEventListener("resize", onResize);
  draw();
  return { set(l, s, recorded) { lv = l; scr = s; rec = recorded; draw(); }, mark(m) { marks = m || []; draw(); },
    stop() { alive = false; window.removeEventListener("resize", onResize); } };
}

// ---------------------------------------------------------------- follow this actor (research only): their scenes across the library
async function vFollow(r) {
  const name = r.q.name || "", pid = r.q.pid ? +r.q.pid : null;
  view.innerHTML = `<div class="page follow"><div class="page-head"><h1>${esc(name || "Follow")}</h1><span class="sub" id="fo-sub">on screen across your films</span>
    <span class="badge-research">research only</span><span class="grow"></span>${name ? `<a class="btn small ghost" href="#/p/${encodeURIComponent(name)}">All their titles ›</a>` : ""}</div>
    <div id="fo-run"></div><div id="fo-body"></div></div>`;
  let started = false, timer = null;
  async function poll() {
    let F; try { F = await api(pid ? `/api/follow?pid=${pid}` : `/api/follow?name=${encodeURIComponent(name)}`); } catch (e) { $("#fo-sub").textContent = e.message; return; }
    if (!$("#fo-body")) return;
    if (!F.installed && !(F.films || []).length) { $("#fo-body").innerHTML = `<div class="empty">Following an actor uses the face helper of Who's on screen, which isn't installed here (tools/faces/install.sh). It's for research use only.</div>`; return; }
    const j = F.job;
    if (!pid && j?.pid) { history.replaceState(null, "", `#/follow?pid=${j.pid}&name=${encodeURIComponent(j.name || name)}`); return render(true); }
    const running = j && ["finding", "scanning"].includes(j.state);
    $("#fo-run").innerHTML = running ? `<div class="fo-progress"><b>${j.state === "finding" ? "Finding their films…" : `Looking at ${esc(j.film || "")}`}</b>
        <span>${j.total ? `${j.done} of ${j.total} films` : ""}${j.found ? ` · found in ${j.found}` : ""}</span><div class="fo-bar"><i style="width:${j.total ? (j.done / j.total * 100).toFixed(1) : 4}%"></i></div>
        <button class="btn small ghost" id="fo-stop">Stop</button></div>`
      : j?.state === "failed" ? `<div class="empty small">It stopped: ${esc(j.why || "")}</div>` : "";
    const films = F.films || [], reel = F.reel || [];
    if (!films.length && !running) {
      $("#fo-body").innerHTML = started ? "" : `<div class="fo-intro"><p>Foyer looks at the thumbnails of each film whose cast lists ${esc(name || "them")} (the film itself isn't read), finds their face with the help of the film's own cast, and makes a reel of the stretches they're in. It takes about a minute a film.</p>
        <button class="btn primary" id="fo-go">Find ${esc(name || "them")}</button></div>`;
      return;
    }
    const secs = reel.reduce((n, x) => n + x.end - x.start, 0);
    const card = (x) => `<div class="fo-item"><div class="ask-art" data-play="${x.tid}" data-args='${esc(JSON.stringify({ release: x.release, at: x.start, label: `${x.title}: ${fmtTime(x.start)}` }))}' title="Play from ${fmtTime(x.start)}">
        ${imgTag(`/thumb/${x.release}-${x.start + 5}.jpg`, x.title, img(S.byId.get(x.tid)?.b, "w780"))}<span class="play-orb">${PLAY}</span></div>
      <div class="ask-txt"><a class="t" href="#/t/${x.tid}">${esc(x.title)}${x.year ? ` <span class="y">${x.year}</span>` : ""}</a>
        <div class="w">${fmtTime(x.start)} to ${fmtTime(x.end)} · seen in ${x.n} thumbnail${x.n === 1 ? "" : "s"} · score ${x.score.toFixed(2)}</div></div></div>`;
    const missed = films.filter((f) => !f.hits);
    $("#fo-body").innerHTML = `${reel.length ? `<div class="reel-head"><button class="btn primary" id="fo-play">${PLAY}Play the reel</button><button class="btn small" id="fo-add">＋ Add to your reel</button>
        <span class="count">${reel.length} scene${reel.length === 1 ? "" : "s"} from ${new Set(reel.map((x) => x.tid)).size} films · about ${Math.max(1, Math.round(secs / 60))} minutes</span>
        <span class="grow"></span>${running || !F.installed ? "" : `<button class="btn small ghost" id="fo-go">Look again</button>`}</div>
      <div class="fo-list">${reel.map(card).join("")}</div>` : running ? "" : `<div class="empty small">Not found in any film's thumbnails yet.</div>`}
      ${missed.length ? `<p class="lanes-note">Not found in: ${missed.map((f) => `${esc(f.title)}${f.why ? ` (${esc(f.why)})` : ""}`).join(", ")}. The thumbnails are small, so a face in a wide shot is often too small to tell.</p>` : ""}
      <p class="lanes-note">Research use only: the face models are licensed for non-commercial research. A thumbnail counts when the face's best match among the film's billed cast is this actor, clearly ahead of everyone else. Stretches are built around those thumbnails, a few seconds before the first to one thumbnail after the last.</p>`;
  }
  view.querySelector(".follow").addEventListener("click", async (e) => {
    const t = e.target.closest("#fo-go,#fo-stop,#fo-play,#fo-add"); if (!t) return;
    if (t.id === "fo-go") { started = true; try { await api("/api/follow", { action: "start", pid: pid || undefined, name }); } catch (err) { toast(err.message, 6000); } poll(); }
    else if (t.id === "fo-stop") { await api("/api/follow", { action: "stop" }).catch(() => {}); poll(); }
    else if (t.id === "fo-play") follow(`${name}: on screen`, "Gathering the scenes that were found", "follow", (job) => api("/api/follow", { action: "play", pid, job }));
    else if (t.id === "fo-add") {
      const F = await api(`/api/follow?pid=${pid}`);
      const items = F.reel.map((x) => ({ id: x.tid, start: x.start, end: x.end, release: x.release, name: `${name}: ${x.title}` }));
      await refreshAfter(async () => { await api("/api/reel", { action: "moments", items }); toast(`${items.length} scenes added to your reel (Showcase › Your reel)`, 4500); });
    }
  });
  await poll();
  timer = setInterval(() => { if (!document.hidden) poll(); }, 2000);
  S.leave = () => clearInterval(timer);
}

// ---------------------------------------------------------------- where was that: a listening game through Spatial-Lab
// directions: azimuth positive to the left, elevation up, in degrees; x right, y toward the screen, z up
const dirOf = (az, el) => { const a = az * Math.PI / 180, e = el * Math.PI / 180; return [-Math.sin(a) * Math.cos(e), Math.cos(a) * Math.cos(e), Math.sin(e)]; };
function sayWhere(az, el) {
  const s = Math.abs(az) <= 22 ? "in front" : Math.abs(az) >= 158 ? "behind" : `${Math.abs(az) < 68 ? "front " : Math.abs(az) > 112 ? "back " : ""}${az > 0 ? "left" : "right"}`;
  return `${s}${el >= 70 ? ", overhead" : el >= 40 ? ", high up" : el >= 15 ? ", a little up" : ", at ear level"}`;
}
const WHERE_SECTORS = { front: [-30, 30], "front left": [30, 75], left: [75, 120], "back left": [120, 165], back: [165, 195], "back right": [-165, -120], right: [-120, -75], "front right": [-75, -30] };
// the dome, seen from above: the middle is straight up, the rim is ear level, the screen is at the top
function drawDome(cv, D) {
  const w = cv.clientWidth, h = Math.min(w, 460), dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); cv.style.height = h + "px";
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
  const cx = w / 2, cy = h / 2, R = Math.min(w, h) / 2 - 34;
  D.geo = { cx, cy, R };
  const XY = (az, el) => { const d = R * (1 - el / 90), a = az * Math.PI / 180; return [cx - Math.sin(a) * d, cy - Math.cos(a) * d]; };
  if (D.map) for (const c of D.map.cells) {                     // the map: each sector's mean miss, darker for further off
    const [a0, a1] = WHERE_SECTORS[c.sector] || [0, 0], f = Math.min(1, c.mean / 60);
    const r0 = c.high ? 0 : R * (1 - 40 / 90), r1 = c.high ? R * (1 - 40 / 90) : R;
    g.fillStyle = `rgba(${Math.round(240 - 120 * f)},${Math.round(200 - 130 * f)},${Math.round(120 - 80 * f)},${0.18 + 0.5 * f})`;
    g.beginPath(); const s0 = -Math.PI / 2 - a1 * Math.PI / 180, s1 = -Math.PI / 2 - a0 * Math.PI / 180;
    g.arc(cx, cy, r1, s0, s1); g.arc(cx, cy, r0, s1, s0, true); g.closePath(); g.fill();
  }
  g.strokeStyle = "rgba(255,255,255,.16)"; g.lineWidth = 1;
  for (const e of [0, 30, 60]) { g.beginPath(); g.arc(cx, cy, R * (1 - e / 90), 0, Math.PI * 2); g.stroke(); }
  for (let a = 0; a < 360; a += 45) { const [x, y] = XY(a, 0); g.beginPath(); g.moveTo(cx, cy); g.lineTo(x, y); g.stroke(); }
  g.font = "12px system-ui, sans-serif"; g.fillStyle = "#b3aea4"; g.textAlign = "center";
  g.fillText("Screen", cx, cy - R - 18); g.fillText("Behind you", cx, cy + R + 20); g.textAlign = "right"; g.fillText("Left", cx - R - 6, cy + 4);
  g.textAlign = "left"; g.fillText("Right", cx + R + 6, cy + 4); g.textAlign = "center";
  g.fillStyle = "#77736c"; g.fillText("30°", cx + 4, cy - R * (1 - 30 / 90) + 13); g.fillText("60°", cx + 4, cy - R * (1 - 60 / 90) + 13); g.fillText("up", cx, cy + 14);
  for (const s of D.speakers || []) { if (s.az == null) continue; const [x, y] = XY(s.az, Math.max(0, s.el || 0));
    g.fillStyle = "rgba(232,182,90,.55)"; g.beginPath(); g.arc(x, y, 4, 0, Math.PI * 2); g.fill(); g.fillStyle = "#8a8378"; g.fillText(s.name, x, y - 8); }
  for (const r of D.shown || []) {
    const t = XY(r.az, r.el), q = XY(r.gaz, r.gel), now = r === D.last;
    g.strokeStyle = now ? "rgba(246,214,144,.8)" : "rgba(246,214,144,.22)"; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(...t); g.lineTo(...q); g.stroke(); g.setLineDash([]);
    g.fillStyle = now ? "#f6d690" : "rgba(246,214,144,.35)"; g.beginPath(); g.arc(t[0], t[1], now ? 8 : 4, 0, Math.PI * 2); g.fill();
    g.strokeStyle = now ? "#fff" : "rgba(255,255,255,.35)"; g.lineWidth = 2; g.beginPath(); g.arc(q[0], q[1], now ? 7 : 3.5, 0, Math.PI * 2); g.stroke(); g.lineWidth = 1;
  }
  if (D.hover && D.state === "listening") { const [x, y] = XY(D.hover.az, D.hover.el); g.strokeStyle = "#fff"; g.beginPath(); g.arc(x, y, 9, 0, Math.PI * 2); g.stroke(); }
}
function domeAt(D, e) {
  const b = e.target.getBoundingClientRect(), { cx, cy, R } = D.geo, dx = e.clientX - b.left - cx, dy = e.clientY - b.top - cy;
  const d = Math.min(1, Math.hypot(dx, dy) / R);
  return { az: Math.round(Math.atan2(-dx, -dy) * 180 / Math.PI), el: Math.round(90 * (1 - d)) };
}
async function vWhere() {
  view.innerHTML = `<div class="page where"><div class="page-head"><h1>Where was that?</h1><span class="sub" id="wh-sub">Asking Spatial-Lab…</span>
    <span class="grow"></span><a class="btn small ghost" href="#/room">The room ›</a></div>
    <div class="wh-grid"><div class="wh-play"><div class="wh-say" id="wh-say" aria-live="polite"></div><canvas id="wh-dome" aria-label="A dome seen from above: the middle is straight up, the rim is ear level, the screen at the top. Click where you heard the sound."></canvas>
      <div class="wh-btns" id="wh-btns"></div></div>
      <div class="wh-side"><div class="wh-room"><canvas id="wh-room" aria-label="The room, with where the sound was and where you said"></canvas></div><div id="wh-sum"></div></div></div>
    <div id="wh-past"></div></div>`;
  let R; try { R = await api("/api/room"); } catch { R = null; }
  if (!$("#wh-dome")) return;
  const room = R && !R.error ? roomScene($("#wh-room"), R) : null;
  const D = { speakers: (R?.speakers || []).filter((s) => s.az != null), shown: [], state: "idle", map: null };
  const dome = $("#wh-dome");
  let busy = false, lastKey = "";
  const act = async (body) => { if (busy) return; busy = true;
    try { const j = await api("/api/where", body); if (j.error) toast(j.error, 5000); } catch (e) { toast(e.message, 6000); } busy = false; poll(); };
  async function poll() {
    let W; try { W = await api("/api/where"); } catch (e) { $("#wh-sub").textContent = e.message; return; }
    if (!$("#wh-dome")) return;
    const L = W.lab_status || {};
    D.state = W.state; D.shown = W.shown || []; D.last = W.state === "shown" ? D.shown[D.shown.length - 1] : null; D.map = ["idle", "over"].includes(W.state) && W.map?.n ? W.map : null;
    $("#wh-sub").textContent = !L.on ? "Spatial-Lab isn't set up (lab_url in foyer.ini)" : !L.running ? "Spatial-Lab isn't running"
      : W.state === "idle" || W.state === "over" ? `Spatial-Lab is running${L.backend === "null" ? " silently (its null backend)" : L.route ? ` (route: ${L.route})` : ""}, muted until a game starts`
      : `Round ${W.round} of ${W.rounds}`;
    const key = JSON.stringify([W.state, W.round, D.shown.length, L.running, L.playing, W.map?.n]);
    drawDome(dome, D);
    if (room) room.mark(D.last ? [{ dir: dirOf(D.last.az, D.last.el), colour: "#f6d690", label: "the sound" },
      { dir: dirOf(D.last.gaz, D.last.gel), colour: "#ffffff", label: "you", dash: true }] : []);
    if (key === lastKey) return;
    lastKey = key;
    const say = $("#wh-say"), btns = $("#wh-btns");
    if (W.state === "starting" || W.state === "playing") { say.innerHTML = `<b class="wh-listen">Listen…</b>`; btns.innerHTML = `<button class="btn small ghost" id="wh-stop">Stop (Esc)</button>`; }
    else if (W.state === "listening") { say.innerHTML = `<b>Where was that?</b> Click on the dome.`;
      btns.innerHTML = `${W.replays_left ? `<button class="btn small" id="wh-again">Play it again (R) · ${W.replays_left} left</button>` : ""}<button class="btn small ghost" id="wh-stop">Stop (Esc)</button>`; }
    else if (W.state === "shown") { const r = D.last;
      say.innerHTML = `<b>${r.err <= 15 ? "Spot on" : r.err <= 35 ? "Close" : "Off"}: ${r.err}°</b> The sound was ${esc(sayWhere(r.az, r.el))}; you said ${esc(sayWhere(r.gaz, r.gel))}.${r.flip ? " That's a front-back mix-up: the commonest miss there is." : ""}`;
      btns.innerHTML = `<button class="btn primary" id="wh-next">${W.round >= W.rounds ? "See how you did" : "Next sound"} (Enter)</button><button class="btn small ghost" id="wh-stop">Stop (Esc)</button>`; }
    else {
      const go = L.running && !L.playing;
      say.innerHTML = W.state === "over" && W.summary ? `<b>${W.summary.n} sound${W.summary.n === 1 ? "" : "s"}: ${W.summary.mean}° off on average.</b> ${W.summary.within_20} within 20°${W.summary.front_back ? `, ${W.summary.front_back} front-back mix-up${W.summary.front_back === 1 ? "" : "s"}` : ""}.${W.why && W.why !== "stopped" ? ` Ended: ${esc(W.why)}.` : ""}`
        : W.state === "over" && W.why ? `Ended: ${esc(W.why)}.` : `Spatial-Lab plays a short burst of noise from somewhere around you. Click on the dome where you heard it.`;
      btns.innerHTML = !L.on ? "" : !L.running ? `<a class="btn small" href="#/room">Start Spatial-Lab on the room page ›</a>`
        : L.playing ? `<span class="q">The player is open: stop the film first, both play through the same speakers.</span>`
        : (W.choices || [8, 12, 16]).map((n) => `<button class="btn${n === 8 ? " primary" : " small"}" data-where-start="${n}">${n} sounds</button>`).join("");
      $("#wh-past").innerHTML = pastWhere(W);
    }
    $("#wh-sum").innerHTML = W.lab ? `<p class="lab-note">At Spatial-Lab's own level${W.lab.level_db != null ? ` (${esc(W.lab.level_db)} dBFS` : ""}${W.lab.ceiling_db != null ? `, its ceiling ${esc(W.lab.ceiling_db)} dBFS)` : W.lab.level_db != null ? ")" : ""}: Foyer never sets either.</p>` : "";
  }
  dome.addEventListener("pointermove", (e) => { if (D.state !== "listening" || !D.geo) return; D.hover = domeAt(D, e); drawDome(dome, D); });
  dome.addEventListener("click", (e) => { if (D.state !== "listening" || !D.geo) return; const a = domeAt(D, e); act({ action: "answer", az: a.az, el: a.el }); });
  $(".where").addEventListener("click", (e) => {
    const t = e.target.closest("#wh-stop,#wh-again,#wh-next,[data-where-start]"); if (!t) return;
    if (t.id === "wh-stop") act({ action: "stop" }); else if (t.id === "wh-again") act({ action: "replay" }); else if (t.id === "wh-next") act({ action: "next" });
    else act({ action: "start", rounds: +t.dataset.whereStart });
  });
  // on this page Esc stops the sound and stays (elsewhere it goes back): caught before the app's own key handling
  const keys = (e) => { if (!$("#wh-dome") || e.target.matches?.("input, textarea")) return;
    const k = e.key === "Escape" ? "stop" : (e.key === "r" || e.key === "R") && D.state === "listening" ? "replay" : e.key === "Enter" && D.state === "shown" ? "next" : null;
    if (!k) return;
    e.preventDefault(); e.stopImmediatePropagation(); act({ action: k }); };
  window.addEventListener("keydown", keys, true);
  poll();
  const t = setInterval(poll, 700);
  S.leave = () => { clearInterval(t); window.removeEventListener("keydown", keys, true); room?.stop(); api("/api/where", { action: "stop" }).catch(() => {}); };
}
function pastWhere(W) {
  if (!W.games?.length) return "";
  const cells = (W.map?.cells || []).slice().sort((a, b) => b.mean - a.mean);
  const worst = cells.filter((c) => c.n >= 2).slice(0, 3), best = cells.filter((c) => c.n >= 2).slice(-2).reverse();
  return `<div class="section ask-q"><h2>Your map<span class="why">every answer so far (${W.map.n}), by where the sound was: on the dome, darker is further off</span></h2>
    ${worst.length ? `<p class="lab-note">Hardest: ${worst.map((c) => `${esc(c.sector)}${c.high ? " and high" : ""} (${c.mean}° off, ${c.n} sounds)`).join(" · ")}<br>
      Easiest: ${best.map((c) => `${esc(c.sector)}${c.high ? " and high" : ""} (${c.mean}° off)`).join(" · ")}</p>` : `<p class="lab-note">A few more games and the map says where this room is hardest to place.</p>`}
    <table class="wh-table"><thead><tr><th>When</th><th>Sounds</th><th>Off on average</th><th>Within 20°</th><th>Front-back mix-ups</th></tr></thead><tbody>
    ${W.games.filter((g) => g.summary).map((g) => `<tr><td>${esc(new Date(g.at * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }))}</td>
      <td>${g.summary.n}</td><td>${g.summary.mean}°</td><td>${g.summary.within_20}</td><td>${g.summary.front_back}</td></tr>`).join("")}</tbody></table></div>`;
}

// ---------------------------------------------------------------- booth mode: the room live, the score with a playhead, what's coming up
// a channel's lane, as lanes.group_of decides it: from the layout's role and direction when the level stream gives them
function groupOf(name, plan) {
  if (plan) {
    if (plan.role === "sub") return "sub";
    if (plan.role === "height") return "ceiling";
    if (plan.role === "bed" && typeof plan.az === "number") return Math.abs(plan.az) <= 45 ? "screen" : "surrounds";
  }
  const n = (name || "").toUpperCase();
  if (["LFE", "SUB", "SW"].includes(n)) return "sub";
  if (n.startsWith("T")) return "ceiling";
  return ["FL", "FR", "FC", "C", "L", "R"].includes(n) ? "screen" : "surrounds";
}
const BOOTH_LANES = [["ceiling", "Ceiling"], ["screen", "Screen"], ["surrounds", "Surrounds"], ["sub", "Sub"]];
const MOMENT_ICON = { ceiling: "↑", sub: "◉", jump: "⚡", dark: "◑" };
async function vBooth() {
  document.body.classList.add("booth-on");
  view.innerHTML = `<div class="booth"><div class="bt-top"><span class="bt-mark">BOOTH</span><div class="bt-title" id="bt-title">Nothing is playing</div>
      <div class="bt-time" id="bt-time"></div><span class="grow"></span>
      <div class="bt-ctl"><button data-a="seek" data-v="-10" title="Back 10 s">−10</button><button data-a="pause" id="bt-pp" title="Play / pause">❚❚</button><button data-a="seek" data-v="30" title="Forward 30 s">+30</button></div>
      <a class="bt-leave" href="#/">Leave the booth</a></div>
    <div class="bt-grid"><div class="bt-room"><canvas id="bt-cv" role="img" aria-label="The room, each speaker lit with what it is being sent now. Drag to turn it."></canvas>
        <p class="bt-note" id="bt-note"></p></div>
      <div class="bt-side"><h2>Coming up</h2><ol class="bt-next" id="bt-next"></ol>
        <h2>Next sound</h2><div class="bt-cue" id="bt-cue"></div>
        <h2>Since the booth opened</h2><div class="bt-peaks" id="bt-peaks"></div></div></div>
    <div class="bt-score"><canvas id="bt-score" aria-label="The film's score: picture and speakers across the running time, with where it is now"></canvas></div></div>`;
  const B = { tid: null, film: null, lanes: null, pos: 0, dur: 0, paused: true, at: performance.now(), names: null, plan: null, peaks: {}, opened: Date.now(), live: false };
  let R; try { R = await api("/api/room"); } catch { R = null; }
  if (!$("#bt-cv")) return;
  const room = R && !R.error ? roomScene($("#bt-cv"), R) : null;
  const roomNames = new Set((R?.speakers || []).map((s) => s.name));
  if (!room) $("#bt-note").textContent = R?.error || "The room view needs Omniphony's layout (room_layout in foyer.ini).";
  let wake = null; try { wake = await navigator.wakeLock?.request("screen"); } catch { wake = null; }
  // the live levels: what theater-ctld sees CamillaDSP send each speaker, 20 times a second; the room is redrawn at most 10 times a second
  let es = null, lv = null, drawn = 0;
  if (S.labels.sound) {
    try {
      es = new EventSource("/api/rig/levels");
      es.onmessage = (e) => {
        let d; try { d = JSON.parse(e.data); } catch { return; }
        if (d.layout) { B.names = d.layout; B.plan = d.channels; const miss = d.layout.filter((n) => !roomNames.has(n));
          if (room) $("#bt-note").textContent = miss.length ? `Not in Omniphony's layout, so not drawn: ${miss.join(", ")}` : ""; return; }
        if (!d.ok || !B.names) { if (d.ok === false) $("#bt-note").textContent = d.reason || "No levels from CamillaDSP"; lv = null; return; }
        B.live = true; lv = {};
        B.names.forEach((n, i) => {
          const rms = d.rms?.[i] ?? -120, peak = d.peak?.[i] ?? -120;
          lv[n] = Math.max(0, Math.min(1, (rms + 60) / 60));
          const g = groupOf(n, (B.plan || []).find((c) => c.name === n));
          if (peak > -100 && (B.peaks[g] == null || peak > B.peaks[g])) B.peaks[g] = peak;
        });
        const now = performance.now();
        if (room && now - drawn > 100) { drawn = now; room.set(lv, screenColour(), true); }
      };
    } catch { es = null; }
  } else $("#bt-note").textContent = "No live levels: the Sound page is off (rig_url in foyer.ini), or this isn't the computer the rig is on.";
  const screenColour = () => {
    const p = B.lanes?.picture; if (!p) return null;
    const r = p.rows[Math.floor(posNow() / p.interval)]; return r ? r.slice(0, 3) : null;
  };
  const posNow = () => B.paused ? B.pos : Math.min(B.dur || Infinity, B.pos + (performance.now() - B.at) / 1000);
  async function poll() {
    let n; try { n = await api("/api/now"); } catch { return; }
    if (!$("#bt-score")) return;
    B.pos = n.pos || 0; B.dur = n.dur || 0; B.paused = !n.playing || !!n.paused || !!n.buffering; B.at = performance.now();
    $("#bt-title").textContent = n.playing ? (n.title || "Playing") : "Nothing is playing";
    $("#bt-pp").textContent = n.paused ? "▶" : "❚❚";
    if (n.playing && n.id && n.id !== B.tid) {
      B.tid = n.id; B.film = null; B.lanes = null;
      const [f, l] = await Promise.all([api(`/api/booth/${n.id}`).catch(() => null), api(`/api/lanes/${n.id}`).catch(() => null)]);
      if (B.tid === n.id) { B.film = f; B.lanes = l; }
    } else if (!n.playing) { B.tid = null; B.film = null; B.lanes = null; }
  }
  function tick() {
    if (!$("#bt-score")) return;
    const pos = posNow();
    $("#bt-time").textContent = B.tid ? `${fmtTime(pos)} / ${fmtTime(B.dur)} · ${fmtTime(Math.max(0, B.dur - pos))} left` : "";
    const ms = B.film?.moments || [];
    const on = ms.filter((m) => m.at <= pos && pos < m.at + Math.max(m.len, 4));
    const next = ms.filter((m) => m.at > pos).slice(0, 5);
    $("#bt-next").innerHTML = !B.tid ? `<li class="none">Start a film and its moments count down here.</li>`
      : !ms.length ? `<li class="none">${B.film ? "No moments: this film has no recorded showing, rendered sound or picture lane yet." : "Reading the film's measurements…"}</li>`
      : [...on.map((m) => [m, true]), ...next.map((m) => [m, false])].slice(0, 5).map(([m, now]) => {
        const left = m.at - pos;
        return `<li class="${now ? "now" : left < 30 ? "soon" : ""}"><span class="ic" aria-hidden="true">${MOMENT_ICON[m.kind] || "•"}</span>
          <span class="l">${esc(m.label)}</span><span class="c">${now ? "now" : fmtTime(left)}</span><span class="tx">${esc(m.text)} · at ${fmtTime(m.at)}</span></li>`; }).join("")
        + (B.film?.source === "rendered" ? `<li class="src">from the sound rendered from the file, before EQ and volume</li>` : "");
    // the heads-up: the next sound or music cue from the film's SDH subtitles, never what is said or sung
    const cs = B.film?.cues || [], ci = cs.findIndex((c) => c.at > pos - 2);
    const cueLeft = (c) => c.at <= pos ? "now" : c.at - pos < 60 ? `in ${Math.ceil(c.at - pos)} s` : `in ${fmtTime(c.at - pos)}`;
    $("#bt-cue").innerHTML = !B.tid ? "" : !B.film ? `<p class="none">Reading the film's subtitles…</p>`
      : !cs.length ? `<p class="none">No sound cues: no subtitles for the deaf and hard of hearing are kept for this film.</p>`
      : ci < 0 ? `<p class="none">No more sound cues in the subtitles.</p>`
      : `<div class="cue-now ${cs[ci].at - pos < 10 ? "soon" : ""} ${cs[ci].kind}"><b>[${esc(cs[ci].text)}]</b><span>${cueLeft(cs[ci])}</span></div>`
        + cs.slice(ci + 1, ci + 3).map((c) => `<div class="cue-then ${c.kind}"><span>[${esc(c.text)}]</span><span>${cueLeft(c)}</span></div>`).join("")
        + `<p class="src">from the film's subtitles: sounds and music only, never what is said</p>`;
    const pk = B.peaks, row = (k, l) => `<div><span>${l}</span><b>${pk[k] != null ? `${pk[k].toFixed(1)} dBFS` : "—"}</b></div>`;
    const mins = Math.floor((Date.now() - B.opened) / 60000);
    $("#bt-peaks").innerHTML = B.live ? row("sub", "Sub peak") + row("ceiling", "Ceiling peak") + row("screen", "Screen peak") + row("surrounds", "Surrounds peak")
      + `<p>peaks sent to each group in the last ${mins ? `${mins} min` : "minute"}, after EQ and volume</p>` : `<p>No live levels.</p>`;
    drawBoothScore($("#bt-score"), B, pos);
    if (room && !B.live) room.set(null, screenColour(), false);
  }
  poll(); tick();
  const tp = setInterval(() => { if (!document.hidden) poll(); }, 1000), tt = setInterval(() => { if (!document.hidden) tick(); }, 250);
  S.leave = () => { clearInterval(tp); clearInterval(tt); es?.close(); room?.stop(); try { wake?.release(); } catch {} document.body.classList.remove("booth-on"); };
}
// the score as a strip: the picture's colour, then a lane per speaker group, the film's moments as ticks, and a playhead
function drawBoothScore(cv, B, pos) {
  const w = cv.clientWidth, h = 150, dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); cv.style.height = h + "px"; }
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
  const L = B.lanes, dur = B.dur || L?.dur || 0, x0 = 86, W = w - x0 - 8;
  g.font = "11px system-ui, sans-serif"; g.textBaseline = "middle";
  if (!dur || !L) { g.fillStyle = "#6b5332"; g.fillText(B.tid ? "No score for this film yet" : "", x0, h / 2); return; }
  const X = (sec) => x0 + W * Math.max(0, Math.min(1, sec / dur));
  g.fillStyle = "#8a6a3c"; g.fillText("Picture", 6, 12);
  if (L.picture) { const p = L.picture; p.rows.forEach((r, i) => { if (!r) return; g.fillStyle = `rgb(${r[0] * .7 | 0},${r[1] * .7 | 0},${r[2] * .7 | 0})`;
    g.fillRect(X(i * p.interval), 4, Math.max(1, X((i + 1) * p.interval) - X(i * p.interval)), 16); }); }
  const s = L.sound;
  BOOTH_LANES.forEach(([k, l], j) => {
    const y = 30 + j * 26, hh = 20;
    g.fillStyle = "#8a6a3c"; g.fillText(l, 6, y + hh / 2);
    g.fillStyle = "rgba(217,163,90,.06)"; g.fillRect(x0, y, W, hh);
    if (!s) return;
    const arr = s.rms[k] || [];
    g.fillStyle = "rgba(217,163,90,.75)";
    arr.forEach((v, i) => { if (v == null) return; const f = Math.max(0, Math.min(1, (v + 60) / 60)); const bh = Math.max(1, f * hh);
      g.fillRect(X(i * s.step), y + (hh - bh) / 2, Math.max(1, X((i + 1) * s.step) - X(i * s.step)), bh); });
  });
  for (const m of B.film?.moments || []) { g.fillStyle = m.kind === "dark" ? "#6f7fb0" : "#f2c27a"; g.fillRect(X(m.at), 136, Math.max(2, X(m.at + m.len) - X(m.at)), 6); }
  const px = X(pos); g.fillStyle = "#ffe3b0"; g.fillRect(px - 1, 0, 2, h);
  g.beginPath(); g.moveTo(px - 5, 0); g.lineTo(px + 5, 0); g.lineTo(px, 7); g.fill();
}

// ---------------------------------------------------------------- the guest tour: the library's best moments here, one after another
const TOUR_ICON = { overhead: "↑", jump: "⚡", bass: "◉", colour: "◐", bright: "☀" };
async function vTour() {
  view.innerHTML = `<div class="page tour"><div class="page-head"><h1>Guest tour</h1><span class="sub" id="tour-sub">Choosing the stops…</span>
    <span class="grow"></span><a class="btn small ghost" href="#/ask">Ask the library ›</a></div><div id="tour-body"></div></div>`;
  let T; try { T = await api("/api/tour"); } catch (e) { $("#tour-sub").textContent = e.message; return; }
  if (!$("#tour-body")) return;
  const n = T.stops.length;
  $("#tour-sub").textContent = n ? `${n} stop${n === 1 ? "" : "s"} · about ${Math.max(1, Math.round(T.secs / 60))} minutes · one film each, from what was measured here` : "Nothing to tour yet";
  if (!n) { $("#tour-body").innerHTML = `<div class="empty">The tour's stops come from Ask the library: recorded showings (or rendered sound) for the sound stops, picture lanes for the picture ones. As soon as there are some, the tour builds itself.</div>`; return; }
  const stop = (x) => {
    const s = S.byId.get(x.tid) || { id: x.tid, t: x.title };
    const pic = `/thumb/${x.release}-${Math.floor(x.moment)}.jpg`;
    const src = x.source === "rendered" ? "rendered from the file" : x.source === "picture" ? "from the previews" : "recorded here";
    return `<li class="tour-stop"><div class="tour-n">${x.n}</div>
      <div class="tour-art">${imgTag(pic, x.title, img(s.b, "w780"))}<span class="tour-icon" aria-hidden="true">${TOUR_ICON[x.q] || "•"}</span></div>
      <div class="tour-txt"><div class="k">${esc(x.label)}</div><a class="t" href="#/t/${x.tid}">${esc(x.title)}${x.year ? ` <span class="y">${x.year}</span>` : ""}</a>
        <div class="m">${esc(x.text || "")} · ${esc(src)}</div>
        <div class="w">${fmtTime(x.start)} to ${fmtTime(x.end)} · ${fmtSecs(x.end - x.start)}${x.cue ? ` · “${esc(x.cue.text)}” on screen at ${fmtTime(x.cue.at)}` : ""}</div></div>
      <a class="btn small ghost" href="#/room?id=${x.tid}&from=${x.start}&to=${x.end}" title="Replay it in the room view">Room</a></li>`;
  };
  $("#tour-body").innerHTML = `<div class="reel-head"><button class="btn primary" id="tour-play">${PLAY}Start the tour</button>
      <span class="count">each stop opens with a card on screen; a caption comes up a moment before what it's there for</span></div>
    <ol class="tour-list">${T.stops.map(stop).join("")}</ol>
    <p class="lanes-note">The stops are Ask the library's top answers, one per question and never the same film twice: films first, recorded showings before rendered sound. The moment a stop is cut around (the ceiling's loudest second, the second the jump rises, where the deep bass starts) comes from the same levels the film page draws. The tour plays in one run of the player and doesn't move your place in any film. Its length is set by <code>tour_s</code> in foyer.ini.</p>`;
}

// ---------------------------------------------------------------- the ticket wall: a stub per showing, and the room's records
const monthOf = (at) => new Date(at * 1000).toLocaleDateString(undefined, { month: "long", year: "numeric" });
function recordTile(r) {
  if (r.value == null) return `<div class="rec-tile none"><div class="k">${esc(r.label)}</div><div class="v">—</div><div class="s">nothing read yet</div></div>`;
  const when = new Date(r.at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  return `<a class="rec-tile" href="${r.tid ? `#/t/${esc(r.tid)}` : "#/tickets"}" ${tipAttrs(r.label, r.how)}><div class="k">${esc(r.label)}</div><div class="v">${esc(r.text)}</div>
    <div class="s">${esc(r.title || "")} · ${esc(when)}</div><div class="s">${r.was != null ? `beat ${esc(r.was_text)}` : "the first, so far unbeaten"}</div></a>`;
}
function ticketHtml(x, labels) {
  const s = S.byId.get(x.id), when = new Date(x.at * 1000);
  const date = when.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  const clock = when.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  const name = x.kind === "show" && x.s != null ? `${x.title} · S${x.s} E${x.e}` : x.title;
  const bar = x.stripes ? `<div class="tk-bar" aria-hidden="true" style="background:linear-gradient(90deg,${x.stripes.map((c, i, a) =>
    `${c || "#111"} ${(i / a.length * 100).toFixed(2)}% ${((i + 1) / a.length * 100).toFixed(2)}%`).join(",")})"></div>`
    : `<div class="tk-bar none" aria-hidden="true"></div>`;
  const pk = [x.peaks.sub != null ? `sub ${x.peaks.sub.toFixed(1)}` : "", x.peaks.ceiling != null ? `ceiling ${x.peaks.ceiling.toFixed(1)}` : ""].filter(Boolean);
  const rc = x.receipt || {};
  const line2 = [`${fmtLong(x.secs)} played`, x.to ? `${fmtTime(x.from)} to ${fmtTime(x.to)}` : "", pk.length ? `peaks ${pk.join(" · ")} dBFS` : "",
    typeof rc.stalls === "number" ? (rc.stalls ? `${rc.stalls} stall${rc.stalls === 1 ? "" : "s"}` : "no stalls") : ""].filter(Boolean).join(" · ");
  const recs = x.records.map((id) => `<span class="rec-badge">${esc(labels[id] || id)}</span>`).join("");
  const how = [x.scene ? "From a scene" : "", x.streamed ? "Streamed" : ""].filter(Boolean)
    .map((w) => `<span class="tk-how">${esc(w)}</span>`).join("");
  const art = s ? (img(s.p, "w185") || thumb(s)) : img(x.poster, "w185");
  return `<a class="ticket${x.records.length ? " rec" : ""}" href="${s ? `#/t/${esc(x.id)}` : "#/tickets"}">
    <div class="tk-stub"><span>Admit one</span><b>No. ${String(x.no).padStart(4, "0")}</b></div>
    <div class="tk-main"><div class="tk-art">${s ? ph(s, s.t) : ""}${imgTag(art, x.title)}</div>
      <div class="tk-body"><div class="tk-when">${esc(date)} · ${esc(clock)}</div><div class="tk-t">${esc(name)}${x.year ? ` <span>(${esc(x.year)})</span>` : ""}${how}</div>
        ${bar}<div class="tk-s">${esc(line2)}</div>${recs ? `<div class="tk-recs">${recs}</div>` : ""}</div></div></a>`;
}
async function vTickets() {
  view.innerHTML = `<div class="page tickets"><div class="page-head"><h1>Ticket wall</h1><span class="sub" id="tk-sub">Reading the play log…</span></div>
    <div id="tk-records"></div><div id="tk-wall"></div><div class="sentinel" id="tk-more"></div></div>`;
  let W; try { W = await api("/api/tickets"); } catch (e) { $("#tk-sub").textContent = e.message; return; }
  if (!$("#tk-wall")) return;
  const labels = Object.fromEntries(W.records.map((r) => [r.id, r.label]));
  $("#tk-sub").textContent = W.total ? `${W.total} showing${W.total === 1 ? "" : "s"} since ${new Date(W.since * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}` : "No showings yet";
  $("#tk-records").innerHTML = `<div class="section rec-board"><h2>Room records<span class="why">from the receipts, in the order the showings happened · hover a record for how it's measured</span></h2>
    <div class="rec-tiles">${W.records.map(recordTile).join("")}</div>
    <p class="lab-note">Levels are what was sent to the speakers, after EQ and mpv's volume, as each showing's receipt read them: not what reached the seat. A showing without a receipt's levels takes no part in those records.</p></div>`;
  if (!W.total) { $("#tk-wall").innerHTML = `<div class="empty">Every film, concert or episode you play for at least ten minutes gets a ticket here. Scenes and reels don't.</div>`; return; }
  let month = null, last = null;
  const add = (list) => {                    // a month that runs on from the page before goes on in a grid of its own, under no new heading
    let html = "", open = false;
    for (const x of list) {
      const m = monthOf(x.at);
      if (m !== month) { html += `${open ? "</div>" : ""}<h2 class="group-title">${esc(m)}</h2><div class="tk-grid">`; month = m; open = true; }
      else if (!open) { html += `<div class="tk-grid">`; open = true; }
      html += ticketHtml(x, labels); last = x.at;
    }
    $("#tk-wall").insertAdjacentHTML("beforeend", html + (open ? "</div>" : ""));
  };
  add(W.tickets);
  let more = W.more, busy = false;
  const io = new IntersectionObserver(async (es) => {
    if (!es.some((e) => e.isIntersecting) || !more || busy) return;
    busy = true;
    try { const N = await api(`/api/tickets?before=${last}`); more = N.more; add(N.tickets); } catch { more = false; }
    busy = false;
  }, { rootMargin: "800px" });
  io.observe($("#tk-more"));
  S.leave = () => io.disconnect();
}

// ---------------------------------------------------------------- blind tests: one scene, two settings, the order kept by Foyer
const FLAVS = { bed: ["subtle", "balanced", "wide"], stereo: ["voice", "balanced", "wide"] };
async function vBlind() {
  view.innerHTML = `<div class="page blind"><div class="page-head"><h1>Blind test</h1><span class="sub">one of your scenes, two settings of the rig, and you say which you preferred</span>
    <span class="grow"></span><a class="btn small ghost" href="#/sound">Sound ›</a></div><div id="blind-run"></div><div id="blind-setup"></div><div id="blind-past"></div></div>`;
  let B; try { B = await api("/api/blind"); } catch (e) { $("#blind-setup").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!$("#blind-setup")) return;
  blindSetup(); blindShow(B.test); blindPast(B.history);
  const t = setInterval(async () => { if (document.hidden) return; try { const j = await api("/api/blind"); blindShow(j.test); if (S.blindDone !== j.test?.id && j.test && !j.test.on && j.test.result) { S.blindDone = j.test.id; blindPast(j.history); } } catch {} }, 1000);
  S.leave = () => clearInterval(t);
}
function blindSetup() {
  const scenes = S.scenes.filter((x) => x.season == null && S.byId.get(x.tid)?.k !== "show");
  const opt = (v, l) => `<option value="${esc(v)}">${esc(l)}</option>`;
  const byFilm = new Map(); scenes.forEach((x) => { const f = S.byId.get(x.tid)?.t || "?"; if (!byFilm.has(f)) byFilm.set(f, []); byFilm.get(f).push(x); });
  const sel = [...byFilm].sort((a, b) => a[0].localeCompare(b[0])).map(([f, xs]) => `<optgroup label="${esc(f)}">${xs.map((x) =>
    opt(`${x.tid}|${x.sid}`, `${x.name} · ${fmtTime(x.pos)}${x.end ? ` to ${fmtTime(x.end)}` : ""}`)).join("")}</optgroup>`).join("");
  $("#blind-setup").innerHTML = scenes.length ? `<div class="section"><h2>A new test</h2><div class="blind-form">
      <label>Scene<select id="bt-scene">${sel}</select></label>
      <label>Compare<select id="bt-kind">${opt("eq", "EQ on vs EQ off")}${opt("bed", "Bed flavour (5.1 and 7.1 films)")}${opt("stereo", "Stereo flavour (stereo sources)")}</select></label>
      <span id="bt-flav" hidden><label>A<select id="bt-a"></select></label><label>B<select id="bt-b"></select></label></span>
      <label>Rounds<input type="number" id="bt-rounds" min="2" max="20" value="6"></label>
      <label>Seconds of the scene<input type="number" id="bt-len" min="5" max="300" value="45"></label>
      <label class="check"><input type="checkbox" id="bt-match" checked> Match levels</label>
      <button class="btn primary" id="bt-start">Start the test</button></div>
    <p class="lanes-note">Each round plays the scene twice, once under each setting, in an order only Foyer knows; you say which you preferred. The player is closed for every switch, so theater-ctld never has to ask, and Foyer never answers its question for you. Every playing starts after the same 4-second gap, switch or not. With <b>Match levels</b>, the louder setting is turned down in mpv by the difference theater-ctld measured on this scene, from the second round on (the first can't be matched). The setting you have now is put back at the end. Nothing from the test goes into the film's score.</p></div>`
    : `<div class="empty">Blind tests play one of your scenes. Mark one on a film's page first (✎ to give it an end).</div>`;
  if (!scenes.length) return;
  const flav = () => { const k = $("#bt-kind").value, on = k !== "eq"; $("#bt-flav").hidden = !on;
    if (on) { const vs = FLAVS[k]; $("#bt-a").innerHTML = vs.map((v) => opt(v, v)).join(""); $("#bt-b").innerHTML = vs.map((v) => opt(v, v)).join(""); $("#bt-b").value = vs[2]; } };
  $("#bt-kind").addEventListener("change", flav);
  $("#bt-start").addEventListener("click", async () => {
    const [id, sid] = $("#bt-scene").value.split("|"), k = $("#bt-kind").value;
    const setting = k === "eq" ? { kind: "eq" } : { kind: "flavour", which: k, a: $("#bt-a").value, b: $("#bt-b").value };
    try { const j = await api("/api/blind", { action: "start", id, sid, setting, rounds: +$("#bt-rounds").value, length: +$("#bt-len").value, match: $("#bt-match").checked });
      blindShow(j.test); } catch (e) { toast(e.message, 6000); }
  });
}
function blindShow(t) {
  const el = $("#blind-run"); if (!el) return;
  if (!t || (!t.on && !t.result)) { el.innerHTML = ""; return; }
  const key = JSON.stringify([t.id, t.phase, t.round, t.playing, t.message]);
  if (el.dataset.key === key) return; el.dataset.key = key;
  $("#blind-setup").hidden = !!t.on;
  const head = `<h2>${esc(t.film)} · ${esc(t.scene)}<span class="why">${fmtTime(t.start)} to ${fmtTime(t.end)} · ${esc(t.what)}</span></h2>`;
  if (t.on) {
    const pick = t.phase === "pick";
    el.innerHTML = `<div class="section blind-on">${head}
      <div class="blind-step"><div class="blind-round">Round ${Math.min(t.round + 1, t.rounds)} of ${t.rounds}</div><div class="blind-msg">${esc(t.message || "")}</div>
        <div class="blind-ab"><span class="${t.playing === 1 ? "on" : ""}">1</span><span class="${t.playing === 2 ? "on" : ""}">2</span></div></div>
      <div class="btns">${pick ? `<button class="btn primary" data-bt-pick="1">I preferred 1</button><button class="btn primary" data-bt-pick="2">I preferred 2</button>
        <button class="btn" data-bt-pick="0">Can't tell</button><button class="btn ghost small" data-bt-again="1">Hear 1 again</button><button class="btn ghost small" data-bt-again="2">Hear 2 again</button>` : ""}
        <span class="grow"></span><button class="btn ghost small" id="bt-stop">Stop the test</button></div></div>`;
    $$("[data-bt-pick]").forEach((b) => b.addEventListener("click", () => blindAct({ action: "pick", choice: +b.dataset.btPick })));
    $$("[data-bt-again]").forEach((b) => b.addEventListener("click", () => blindAct({ action: "again", n: +b.dataset.btAgain })));
    $("#bt-stop").addEventListener("click", () => blindAct({ action: "stop" }));
    return;
  }
  el.innerHTML = `<div class="section blind-on">${head}${t.phase === "failed" ? `<div class="empty small">${esc(t.message)}</div>` : ""}${blindResult(t.result)}</div>`;
  wireCopy(el);
}
async function blindAct(body) { try { const j = await api("/api/blind", body); blindShow(j.test); } catch (e) { toast(e.message, 5000); } }
function blindResult(r) {
  if (!r) return "";
  const rows = r.rounds.map((x, i) => `<tr><td>${i + 1}</td><td>${esc(x.order[0])}</td><td>${esc(x.order[1])}</td><td>${x.pick ? `<b>${esc(x.pick)}</b>` : "can't tell"}</td><td>${x.matched ? "matched" : "—"}</td></tr>`).join("");
  return `<div class="blind-result"><p class="blind-tally"><b>${esc(r.a)}</b> preferred ${r.a_picked} · <b>${esc(r.b)}</b> ${r.b_picked}${r.unsure ? ` · can't tell ${r.unsure}` : ""}
      <span class="why">${r.a_picked + r.b_picked ? `a split at least this uneven comes from coin flips ${Math.round(r.p * 100)}% of the time` : "no picks"}</span></p>
    ${rows ? `<table class="blind-table"><tr><th>Round</th><th>1 was</th><th>2 was</th><th>You preferred</th><th>Levels</th></tr>${rows}</table>` : ""}
    ${r.level_diff_db != null ? `<p class="lanes-note">theater-ctld measured ${esc(r.a)} ${r.level_diff_db > 0 ? "+" : ""}${r.level_diff_db} dB against ${esc(r.b)} on this scene (what was sent to the speakers, not what reached the seat).</p>` : `<p class="lanes-note">No levels were read, so the playings weren't level-matched.</p>`}
    ${r.restored === false ? `<p class="lanes-note">The setting couldn't be put back: check the Sound page.</p>` : ""}
    <div class="blind-row"><code>${esc(r.row)}</code><button class="btn small ghost" data-copy="${esc(r.row)}">Copy row</button></div>
    <p class="lanes-note">The row is for the SDHT status page (Claim | Evidence | Level). Saved with the date in blind.jsonl in Foyer's data folder.</p></div>`;
}
function blindPast(hist) {
  const el = $("#blind-past"); if (!el) return;
  el.innerHTML = hist?.length ? `<div class="section"><h2>Earlier tests</h2><div class="blind-past">${hist.map((r) => `<details><summary>${esc(r.at)} · ${esc(r.film)} · ${esc(r.what)}
    <span class="why">${esc(r.a)} ${r.a_picked}, ${esc(r.b)} ${r.b_picked}${r.status !== "done" ? " (stopped early)" : ""}</span></summary>${blindResult(r)}</details>`).join("")}</div></div>` : "";
  wireCopy(el);
}
function wireCopy(el) {
  el.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); toast("Copied"); } catch { toast("Couldn't copy: select the row and copy it", 4000); } }));
}

// ---------------------------------------------------------------- keep fresh
async function pollStatus() {
  try {
    const st = await api("/api/status");
    if (st.notice && st.notice !== S.notice) { S.notice = st.notice; toast(st.notice, 15000); }
    if (st.version !== S.version) {
      const typing = document.activeElement === $("#q");
      await loadLibrary(); S.detailCache.clear();
      const top = route().parts[0];
      if (!typing && top !== "t") render(true);           // a title page keeps its state; it refreshes on the next visit
    }
  } catch {}
}
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});   // installable as an app
(async function start() {
  // the app window can open while the server is stopped: say so, and carry on by itself once it's back
  for (;;) {
    try { await loadLibrary(); break; } catch (e) {
      view.innerHTML = `<div class="page"><div class="empty">Foyer's server isn't running. Start it from a terminal with <code>foyer start</code>; this window connects by itself when it's back.</div></div>`;
      await new Promise((ok) => setTimeout(ok, 3000));
    }
  }
  render();
  pollNow();
  setInterval(() => { if (!document.hidden) pollNow(); }, 2000);
  setInterval(() => { if (!document.hidden) pollStatus(); }, 8000);
})();
