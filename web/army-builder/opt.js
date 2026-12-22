// List optimizer, shared by the page and the offline tests.
"use strict";
function limitsFor(points) {
  return { points, heroes: Math.floor(points / 500), copies: 1 + Math.floor(points / 1000), units: Math.floor(points / 200),
           maxUnit: Math.floor(points * 0.35 / 5) * 5, tough: Math.floor(points / 20) };
}
// Heroes that may join: Tough(6) or less. Hosts: units of several models.
const canJoin = u => u.hero && u.t <= 6;
const canHost = u => !u.hero && u.n > 1;
/** Give each Hero the host it fits best. Returns host index per entry (-1: on its own). */
function attach(list, lim, bonus) {
  const host = list.map(() => -1), used = new Set();
  const heroes = list.map((u, i) => i).filter(i => canJoin(list[i]));
  const pairs = [];
  for (const i of heroes) for (let j = 0; j < list.length; j++)
    if (canHost(list[j]) && list[i].p + list[j].p <= lim.maxUnit) pairs.push([bonus ? bonus(list[i], list[j]) : 0, i, j]);
  pairs.sort((a, b) => b[0] - a[0] || a[1] - b[1] || list[b[2]].p - list[a[2]].p);
  let total = 0;
  for (const [v, i, j] of pairs) if (host[i] < 0 && !used.has(j)) { host[i] = j; used.add(j); total += v; }
  return { host, bonus: total, free: host.filter(h => h < 0).length };
}
function check(list, lim) {
  let p = 0, w = 0, heroes = 0; const n = new Map();
  for (const u of list) {
    p += u.p; w += u.w; heroes += u.hero ? 1 : 0;
    const c = (n.get(u.u) || 0) + 1; n.set(u.u, c);
    if (c > (u.uniq ? 1 : lim.copies) || u.p > lim.maxUnit) return false;
  }
  return p <= lim.points && w <= lim.tough && heroes <= lim.heroes;
}
/**
 * pool: units of the faction. value(list) -> number, bigger is better (additive part in u.v is enough).
 * must: units that have to stay. Simulated annealing over legal lists.
 */
function optimize(pool, lim, opts) {
  const { must = [], rnd = Math.random, runs = 6, steps = 6 * lim.points, extra = null, bonus = null, temp = 0.12 } = opts;
  const usable = pool.filter(u => u.p <= lim.maxUnit && u.w <= lim.tough);
  const score = list => {
    let s = 0; for (const u of list) s += u.v;
    const a = attach(list, lim, bonus);
    if (a.free > lim.units) return -Infinity;
    return s + a.bonus + (extra ? extra(list) : 0);
  };
  let best = null, bestScore = -Infinity; const tops = [];
  for (let r = 0; r < runs; r++) {
    let cur = must.slice(), cs = score(cur), top = cur, ts = cs;
    for (let i = 0; i < steps; i++) {
      const next = cur.slice(), t = temp * (1 - i / steps) + 0.002;
      const drop = Math.floor(rnd() * 3);
      for (let k = 0; k < drop && next.length > must.length; k++) next.splice(must.length + Math.floor(rnd() * (next.length - must.length)), 1);
      const add = 1 + Math.floor(rnd() * 2);
      for (let k = 0; k < add; k++) next.push(usable[Math.floor(rnd() * usable.length)]);
      if (!check(next, lim)) continue;
      const s = score(next);
      if (s >= cs || rnd() < Math.exp((s - cs) / t)) { cur = next; cs = s; if (s > ts) { top = next; ts = s; } }
    }
    tops.push(top);
    if (ts > bestScore) { best = top; bestScore = ts; }
  }
  return best && { list: best, score: bestScore, tops, ...attach(best, lim, bonus) };
}
const AURA = /(?:^|, )([^,]*? Aura)(?=,|$)/g;
/** Wounds added by single tougher models, such as a Weapon Team listed as "1x Tough(3)". */
const tougher = (rules, tough) => [...rules.matchAll(/(?:^|, )(\d+)x Tough\((\d+)\)/g)].reduce((s, m) => s + m[1] * (m[2] - tough), 0);
/** Units of one faction, valued for a slider position from 0 (surviving) over 0.5 (winning) to 1 (damaging). */
function valuedPool(data, faction, points, slider, leaveOut = []) {
  const S = data.sizes[points], pool = [];
  const out = new Set(leaveOut);
  data.units.forEach((a, i) => {
    if (a[0] !== faction || out.has(a[1])) return;
    const s = slider * 2, v = s < 1 ? (1 - s) * S.surv[i] + s * S.win[i] : (2 - s) * S.win[i] + (s - 1) * S.kill[i];
    const rules = a[2].split("|")[2].trim();
    pool.push({ i, u: a[1], head: a[2], rules, weapons: a[3], p: a[4], n: a[5], t: a[6], w: a[5] * a[6] + tougher(rules, a[6]), hero: !!a[7], uniq: !!a[8],
      double: !!a[9], kind: a[10], kills: a[11], hold: a[12], left: a[13], v, win: S.win[i], surv: S.surv[i], kill: S.kill[i],
      auras: a[7] ? [...rules.matchAll(AURA)].map(m => m[1]) : [] });
  });
  return pool;
}
/** Share of what an average legal list destroys, per enemy type. */
const coverage = (list, S) => S.typ.map((t, k) => t ? list.reduce((s, u) => s + u.kills[k], 0) / t : 1);
const COVER_WEIGHT = 0.1;
function buildList(data, faction, points, slider, opts = {}) {
  const S = data.sizes[points], lim = limitsFor(points), pool = valuedPool(data, faction, points, slider, opts.leaveOut);
  const byId = new Map(pool.map(u => [u.i, u]));
  const must = (opts.must || []).map(i => byId.get(i)).filter(Boolean);
  if (!check(must, lim)) return null;
  // Auras that suit the unit they join; Heroes left without a unit do a little worse.
  const bonus = (h, host) => h.auras.reduce((s, a) => s + (S.syn[a] ? S.syn[a][host.kind] : 0), 0) - S.alone;
  const weight = opts.cover ?? COVER_WEIGHT;
  // A list well below average against some enemy type gets marked down.
  const extra = weight ? list => { let s = 0; for (const c of coverage(list, S)) if (c < 1) s -= (1 - c) * (1 - c); return weight * s; } : null;
  const r = optimize(pool, lim, { must, bonus, extra, rnd: opts.rnd, runs: opts.runs, steps: opts.steps, temp: 0.06 });
  if (r) { r.lim = lim; r.coverage = coverage(r.list, S); r.pool = pool; r.bonusOf = bonus; }
  return r;
}
if (typeof module !== "undefined") module.exports = { limitsFor, attach, check, optimize, canJoin, canHost, valuedPool, buildList, coverage };
