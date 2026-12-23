// node tests/match.test.js
const assert = require("assert");
const { initials, edits, matcher, matches, near } = require("../web/match.js");
const film = (t, ...people) => matcher([t, ...people].join(" "), [t, ...people]);
const lotr = film("The Lord of the Rings: The Two Towers", "Peter Jackson"), spider = film("Spider-Man: No Way Home"), dark = film("The Dark Knight", "Christopher Nolan"),
  inter = film("Interstellar", "Christopher Nolan"), baahu = film("Bāhubali: The Epic"), heat = film("Heat");
for (const [m, w] of [[lotr, "lotr"], [spider, "spiderman"], [spider, "spider-man"], [dark, "darkknight"], [baahu, "bahubali"], [dark, "nolan"]]) assert(matches(m, w), w);
for (const [m, w] of [[heat, "lotr"], [inter, "interstelar"], [heat, "heart"], [heat, "tlotr"]]) assert(!matches(m, w), w);
for (const [m, w] of [[inter, "interstelar"], [inter, "intersteller"], [spider, "spidreman"], [dark, "nolen"], [baahu, "baahubali"], [dark, "christoper"]]) assert(near(m, w), w);
for (const [m, w] of [[heat, "hat"], [heat, "meat"], [inter, "internal"], [dark, "bright"]]) assert(!near(m, w), w);
assert(initials("Mission: Impossible").every((i) => i.length >= 3));
assert.strictEqual(edits("knihgt", "knight", 2), 1);
console.log("match.js OK");
