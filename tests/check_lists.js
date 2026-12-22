// Prints the lists the page would give, for tests/check_army_builder.py.
//   node check_lists.js <data folder>
"use strict";
const fs = require("fs"), path = require("path");
const { buildList } = require("../web/army-builder/opt.js");
const dir = process.argv[2], out = [];
for (const [faction, file] of JSON.parse(fs.readFileSync(path.join(dir, "index.json")))) {
  const data = JSON.parse(fs.readFileSync(path.join(dir, file + ".json")));
  for (const points of Object.keys(data.sizes).map(Number)) for (const lean of [0, 0.5, 1]) for (const extra of [false, true]) {
    let s = 7;
    const rnd = () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; };
    const fits = data.units.map((_, i) => i).filter(i => data.units[i][4] <= points * 0.35 && data.units[i][5] * data.units[i][6] <= points / 20);
    const must = extra ? [fits[Math.floor(fits.length / 3)]] : [];
    const other = data.units.map(u => u[1]).find(n => !must.some(i => data.units[i][1] === n));
    const leaveOut = extra ? [other] : [];
    const r = buildList(data, faction, points, lean, { must, leaveOut, rnd, runs: 2 });
    out.push({ faction, points, lean, leaveOut, must: must.map(i => data.units[i][2]), units: r.list.map(u => [u.head, u.weapons]), host: r.host });
  }
}
console.log(JSON.stringify(out));
