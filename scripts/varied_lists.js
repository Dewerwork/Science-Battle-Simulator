// Good but varied army lists for build_army_data.py: every unit's value is nudged at
// random before each search, so the lists differ.
//   node scripts/varied_lists.js <units.json> <values.json> <points> <lists per faction> <out>
"use strict";
const fs = require("fs"), path = require("path"), os = require("os");
const { Worker, isMainThread, parentPort } = require("worker_threads");
const { limitsFor, optimize } = require(path.join(__dirname, "../web/army-builder/opt.js"));
const [unitsFile, valuesFile, points, count, out] = process.argv.slice(2);
const NUDGE = 0.05;      // of a win share, for a 200 point unit

if (isMainThread) {
  const factions = [...new Set(JSON.parse(fs.readFileSync(unitsFile)).map(u => u.f))], queue = factions.slice(), done = {};
  for (let k = 0; k < Math.min(os.cpus().length, factions.length); k++) {
    const w = new Worker(__filename, { argv: process.argv.slice(2) });
    const next = () => queue.length ? w.postMessage(queue.shift()) : w.terminate();
    w.on("error", e => { console.error(e); process.exit(1); });
    w.on("message", ([f, lists]) => {
      done[f] = lists; next();
      if (Object.keys(done).length === factions.length) fs.writeFileSync(out, factions.flatMap(f => done[f]).join("\n") + "\n");
    });
    next();
  }
} else {
  const units = JSON.parse(fs.readFileSync(unitsFile)), values = JSON.parse(fs.readFileSync(valuesFile)), lim = limitsFor(+points);
  parentPort.on("message", faction => {
    let s = 12345;
    const rnd = () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; };
    const normal = () => Math.sqrt(-2 * Math.log(rnd() + 1e-12)) * Math.cos(2 * Math.PI * rnd());
    const pool = units.map((u, i) => ({ ...u, i })).filter(u => u.f === faction), lists = [];
    for (let k = 0; k < +count; k++) {
      for (const u of pool) u.v = values[u.i] + normal() * NUDGE * Math.sqrt(u.p / 200);
      const r = optimize(pool, lim, { rnd, runs: 1, steps: 2500, temp: 0.06 });
      const order = r.list.map((_, i) => i).sort((a, b) => r.list[a].hero - r.list[b].hero), place = [];
      order.forEach((x, i) => place[x] = i);
      lists.push(order.map(x => r.list[x].i + (r.host[x] >= 0 ? ">" + place[r.host[x]] : "")).join(" "));
    }
    parentPort.postMessage([faction, lists]);
  });
}
