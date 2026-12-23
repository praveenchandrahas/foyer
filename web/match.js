// How search compares words: accents, punctuation and spaces don't matter ("spiderman", "darkknight"), initials work ("lotr"),
// and when nothing matches, near spellings do ("interstelar"). Plain functions, so tests/match.test.js can run them in node.
const norm = (x) => String(x || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
const squash = (x) => norm(x).replace(/[^\p{L}\p{N}]+/gu, "");
const tokens = (x) => norm(x).split(/[^\p{L}\p{N}]+/u).filter(Boolean);
// "The Lord of the Rings: The Two Towers" -> ["tlotr", "lotr", "tlotrttt", "lotrttt"]
function initials(name) {
  const out = new Set();
  for (const part of [norm(name).split(/[:(]/)[0], norm(name)]) {
    const t = tokens(part).filter((w) => w !== "collection"), i = t.map((w) => w[0]).join("");
    if (t.length >= 3) { out.add(i); if (t[0] === "the") out.add(i.slice(1)); }
  }
  return [...out].filter((i) => i.length >= 3);
}
// edits between two words (a swap of neighbours counts as one), or `max` + 1 as soon as it is more
function edits(a, b, max) {
  if (Math.abs(a.length - b.length) > max) return max + 1;
  let two = [], one = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const row = [i]; let least = i;
    for (let j = 1; j <= b.length; j++) {
      row[j] = Math.min(one[j] + 1, row[j - 1] + 1, one[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) row[j] = Math.min(row[j], two[j - 2] + 1);
      least = Math.min(least, row[j]);
    }
    if (least > max) return max + 1;
    two = one; one = row;
  }
  return one[b.length];
}
// what a title or a scene can be found by: `text` is everything, `names` its titles and people
function matcher(text, names) {
  names = names.filter(Boolean);
  return { text: norm(text), names: names.map(squash), initials: new Set(names.flatMap(initials)), words: null, list: names };
}
function matches(m, word) {
  if (m.text.includes(word)) return true;
  const w = squash(word);
  return w.length >= 3 && (m.initials.has(w) || (w.length >= 4 && m.names.some((n) => n.includes(w))));
}
function near(m, word) {
  if (matches(m, word)) return true;
  const w = squash(word), max = w.length >= 8 ? 2 : w.length >= 5 ? 1 : 0;
  if (!max) return false;
  m.words ||= [...new Set(m.list.flatMap((n) => { const t = tokens(n); return [...t, ...t.slice(1).map((w, i) => t[i] + w), squash(n)]; }))];
  return m.words.some((t) => t[0] === w[0] && edits(w, t, max) <= max);
}
if (typeof module !== "undefined") module.exports = { norm, squash, initials, edits, matcher, matches, near };
