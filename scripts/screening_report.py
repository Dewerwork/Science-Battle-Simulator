#!/usr/bin/env python3
"""
Report on a screen_sim run: every loadout against the same panel of opponents.

Reads the files screen_sim writes next to its input (<prefix> is the input path
without .json):

  <prefix>.screen.bin        wins and draws of every loadout, in input order
  <prefix>.finalists.tsv     the best loadouts of each unit, with points and value
  <prefix>.finalists.json    the same loadouts as a units file
  <prefix>.panel.json        the opponents
  <prefix>.excluded.tsv      units the sim can't rank

The input file itself (millions of loadouts) is not needed: the .screen.bin keeps
input order and each unit's loadouts are consecutive, so the counts in
finalists.tsv split it into units. The split is checked against the finalists'
win rates and the report stops if they don't match.

Writes CSV tables and summary.md to the output folder:

  overview.csv          headline numbers
  winrate_hist.csv      how many loadouts reach each win rate (1-point bins)
  units.csv             per unit, ranked by its best build's win rate: loadout
                        count, price range, spread of win rate across its
                        loadouts, the finalist that wins most, and the best
                        build for the points (supporting)
  finalists.csv         every finalist with traits (class, range, damage, rules)
  factions.csv          per faction: mean win rate of each unit's best build
                        (95% CI), middle builds, best-build value alongside
  trait_effects.csv     best-build value by class, range, Quality, Defense, cost,
                        and where in the unit's price range the best build sits
  rule_effects.csv      best-build value with vs without each rule, and the
                        effect with all common rules fitted together
  cost_curve.csv        screen_sim's expected win rate for each points cost
  excluded.csv          units left out and why

Value is screen_sim's own: win rate minus the win rate its curve expects for the
points. The panel decides what "win rate" means here; publish rankings from the
finals, not from this.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analysis_suite import (faction_label, find_analyzer, mean_ci, rule_name,  # noqa: E402
                            split_rules)

np = pd = None  # imported in main(), so --help works without them

MIN_GROUP = 8
HEADER_RE = re.compile(r"^(?P<name>.+?) \[.*?\] Q(?P<q>\d)\+ D(?P<d>\d)\+ \| (?P<pts>\d+)pts\s*\|?\s*(?P<rules>.*)$")


def files_for(prefix: str) -> dict[str, Path]:
    p = prefix
    for ext in (".screen.bin", ".finalists.tsv", ".finalists.json", ".panel.json"):
        if p.endswith(ext):
            p = p[: -len(ext)]
            break
    else:  # the screened file: screen_sim drops its extension
        p = str(Path(p).with_suffix("")) if Path(p).suffix.lower() in (".json", ".txt") else p
    names = {"bin": ".screen.bin", "finalists": ".finalists.tsv", "finalists_json": ".finalists.json",
             "panel": ".panel.json", "excluded": ".excluded.tsv"}
    return {k: Path(p + v) for k, v in names.items()}


def read_screen(path: Path):
    raw = path.read_bytes()
    if raw[:8] != b"SCREEN01":
        sys.exit(f"{path} is not a screen_sim results file")
    rec = np.frombuffer(raw, dtype="<u4", offset=16).reshape(-1, 2)
    return rec


def read_finalists(path: Path):
    df = pd.read_csv(path, sep="\t", quoting=3, keep_default_na=False, na_values=[])
    df["faction"] = df.faction.map(faction_label)
    return df


def read_panel(path: Path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = []
    for f in data["factions"]:
        lines = [u for u in f["units"] if u.strip()]
        for header in lines[0::2]:
            m = HEADER_RE.match(header)
            if m:
                rows.append(dict(faction=faction_label(f["name"]), unit=m["name"], points=int(m["pts"])))
    panel = pd.DataFrame(rows)
    return panel.groupby(["faction", "unit"]).points.agg(points_min="min", points_max="max").reset_index()


def weapon_rules(weapons: str) -> list[str]:
    out = []
    for w in split_rules(weapons):
        m = re.search(r"\((.*)\)\s*$", w)
        if not m:
            continue
        for r in split_rules(m.group(1)):
            name = rule_name(r)
            if name and not re.fullmatch(r"A\d+", name):
                out.append(name)
    return out


def split_units(rec, fin, per_loadout_hint: int | None):
    """Win rates of each unit's loadouts, by walking the results in input order."""
    played = rec.sum(1) > 0
    wins, draws = rec[played, 0], rec[played, 1]
    units = fin.drop_duplicates(["faction", "unit"], keep="first")[["faction", "unit", "unit_loadouts"]]
    units = units.reset_index(drop=True)
    if int(units.unit_loadouts.sum()) != len(wins):
        sys.exit(f"finalists.tsv counts {int(units.unit_loadouts.sum()):,} loadouts but the results "
                 f"hold {len(wins):,}: are these files from the same run?")
    units["start"] = np.r_[0, np.cumsum(units.unit_loadouts.to_numpy())[:-1]]
    # matches per loadout: the count that reproduces the finalists' win rates
    first = fin[(fin.faction == units.faction[0]) & (fin.unit == units.unit[0])]
    blk = wins[: units.unit_loadouts[0]]
    per = per_loadout_hint
    if per is None:
        top = int(wins.max())
        for cand in range(max(top, 1), top * 1000 + 1):
            if np.all(np.isin(first.win_rate.round(2), np.round(100 * blk / cand, 2))):
                per = cand
                break
    if per is None:
        sys.exit("could not work out the matches per loadout; pass --matches")
    rate = 100 * wins / per
    bad = 0
    for i, u in units.iterrows():
        block = set(np.round(rate[u.start:u.start + u.unit_loadouts], 2))
        f = fin[(fin.faction == u.faction) & (fin.unit == u.unit)].win_rate.round(2)
        bad += not all(w in block for w in f)
    if bad:
        sys.exit(f"{bad} units' finalists are not in their block of results: the files don't match")
    return units, rate, 100 * draws / per, per


def ridge(X, y, lam=5.0):
    Xc, yc = X - X.mean(0), y - y.mean()
    A = Xc.T @ Xc + lam * np.eye(X.shape[1])
    beta = np.linalg.solve(A, Xc.T @ yc)
    res = yc - Xc @ beta
    s2 = (res ** 2).sum() / max(len(y) - X.shape[1] - 1, 1)
    cov = s2 * np.linalg.inv(A) @ (Xc.T @ Xc) @ np.linalg.inv(A)
    return beta, np.sqrt(np.diag(cov))


def main() -> None:
    global np, pd
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("prefix", help="screen_sim input or output prefix, e.g. all_factions_merged.reduced.json")
    ap.add_argument("-o", "--out", default="screening_out", help="output folder")
    ap.add_argument("--analyzer", help="path to analyze_results (for class, range and damage)")
    ap.add_argument("--matches", type=int, help="matches per loadout (default: worked out from the files)")
    args = ap.parse_args()
    import numpy as _np
    import pandas as _pd
    np, pd = _np, _pd
    import analysis_suite
    analysis_suite.np, analysis_suite.pd = _np, _pd   # its helpers use them too

    f = files_for(args.prefix)
    for k in ("bin", "finalists", "panel"):
        if not f[k].exists():
            sys.exit(f"missing {f[k]}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    rec = read_screen(f["bin"])
    fin = read_finalists(f["finalists"])
    units, rate, draw, per = split_units(rec, fin, args.matches)
    panel = read_panel(f["panel"])
    panel_json = json.loads(f["panel"].read_text(encoding="utf-8-sig"))
    panel_size = sum(len([u for u in fac["units"] if u.strip()]) // 2 for fac in panel_json["factions"])
    print(f"Screening: {len(rate):,} loadouts of {len(units):,} units, {per:,} matches each "
          f"against {panel_size:,} panel opponents")

    # ---- finalists with traits
    fin["rank_in_unit"] = fin.rank_in_unit.astype(int)
    parsed = fin.header.str.extract(HEADER_RE)
    fin["quality"] = parsed.q.astype(float)
    fin["defense"] = parsed.d.astype(float)
    fin["unit_rules"] = parsed.rules.fillna("")
    fin["weapon_rules"] = fin.weapons.map(lambda w: "; ".join(sorted(set(weapon_rules(w)))))
    if f["finalists_json"].exists():
        try:
            from analysis_suite import unit_traits
            tr = unit_traits(f["finalists_json"], None, args.analyzer, out)
            if len(tr) == len(fin):
                for c in ("ai_type", "max_range", "shooting_damage", "melee_damage", "models", "wounds"):
                    fin[c] = tr[c].to_numpy()
            else:
                print(f"note: traits cover {len(tr)} loadouts, finalists {len(fin)}; skipping traits")
        except SystemExit as e:
            print(f"note: no class/range/damage columns ({e})")
    has_traits = "ai_type" in fin.columns

    # ---- per unit spread and best build
    rows = []
    for i, u in units.iterrows():
        r = rate[u.start:u.start + u.unit_loadouts]
        q = np.percentile(r, [0, 10, 50, 90, 100])
        rows.append(dict(faction=u.faction, unit=u.unit, loadouts=int(u.unit_loadouts),
                         win_min=q[0], win_p10=q[1], win_median=q[2], win_p90=q[3], win_max=q[4],
                         spread_p10_p90=q[3] - q[1]))
    U = pd.DataFrame(rows).merge(panel, on=["faction", "unit"], how="left")
    best = fin[fin.rank_in_unit == 1].set_index(["faction", "unit"])
    U = U.join(best[["points", "win_rate", "expected_win_rate", "value_pp", "weapons"]]
               .rename(columns=lambda c: "best_" + c), on=["faction", "unit"])
    U["best_gain_over_median_pp"] = U.best_win_rate - U.win_median
    # The finalist that wins most (finalists were picked by screen_sim's own rule)
    topf = (fin.sort_values(["win_rate", "value_pp"], ascending=False)
            .drop_duplicates(["faction", "unit"]).set_index(["faction", "unit"]))
    U = U.join(topf[["points", "win_rate", "value_pp", "weapons"]]
               .rename(columns=lambda c: "top_finalist_" + c), on=["faction", "unit"])
    U["top_win_build_in_finals"] = (U.win_max - U.top_finalist_win_rate).abs() < 0.01
    # screen_sim's curve, read back from the finalists' (points, expected) pairs
    cv = fin.groupby("points").expected_win_rate.mean().sort_index()
    expected = lambda p: np.interp(p, cv.index.to_numpy(float), cv.to_numpy(float))
    U["expected_at_min_points"] = expected(U.points_min)
    U["expected_at_max_points"] = expected(U.points_max)
    U["price_range_effect_pp"] = U.expected_at_max_points - U.expected_at_min_points
    span = (U.points_max - U.points_min).replace(0, np.nan)
    pos = (U.best_points - U.points_min) / span
    U["best_price_position"] = np.select(
        [U.points_max == U.points_min, pos <= 0.001, pos < 0.5, pos < 0.999],
        ["only one price", "cheapest", "lower half", "upper half"], "most expensive")
    U = U.round(2)
    U = U.sort_values(["win_max", "win_median"], ascending=False)
    U.insert(0, "rank_win", range(1, len(U) + 1))
    U.to_csv(out / "units.csv", index=False)

    # ---- histogram
    bins = np.arange(0, 101)
    h, _ = np.histogram(rate, bins=np.r_[bins, 100.0001])
    pd.DataFrame(dict(win_rate=bins, loadouts=h[:101])).to_csv(out / "winrate_hist.csv", index=False)
    grid = np.arange(int(cv.index.min()), int(cv.index.max()) + 1, 5)
    pd.DataFrame(dict(points=grid, expected_win_rate=expected(grid))).round(2).to_csv(
        out / "cost_curve.csv", index=False)

    # ---- finalists table
    fin_out = fin.drop(columns=["header"])
    fin_out.round(3).to_csv(out / "finalists.csv", index=False)

    B = fin[fin.rank_in_unit == 1].merge(U[["faction", "unit", "best_price_position", "spread_p10_p90",
                                             "loadouts"]], on=["faction", "unit"])

    # ---- factions
    frows = []
    for fac, g in B.groupby("faction"):
        m, lo, hi = mean_ci(g.value_pp)
        ug = U[U.faction == fac]
        top = g.loc[g.value_pp.idxmax()]
        low = g.loc[g.value_pp.idxmin()]
        wm, wlo, whi = mean_ci(ug.win_max)
        tw = ug.loc[ug.win_max.idxmax()]
        frows.append(dict(faction=fac, units=len(g), loadouts=int(ug.loadouts.sum()),
                          mean_top_win_rate=wm, win_ci_low=wlo, win_ci_high=whi,
                          mean_median_win_rate=ug.win_median.mean(),
                          top_win_unit=tw.unit, top_win_rate=tw.win_max,
                          mean_best_value_pp=m, ci_low=lo, ci_high=hi,
                          share_best_above_curve=100 * (g.value_pp > 0).mean(),
                          median_spread_pp=ug.spread_p10_p90.median(),
                          mean_best_gain_pp=ug.best_gain_over_median_pp.mean(),
                          best_unit=top.unit, best_unit_points=int(top.points), best_unit_value_pp=top.value_pp,
                          worst_unit=low.unit, worst_unit_value_pp=low.value_pp))
    F = pd.DataFrame(frows).sort_values("mean_top_win_rate", ascending=False)
    F.insert(0, "rank", range(1, len(F) + 1))
    F.round(2).to_csv(out / "factions.csv", index=False)

    # ---- trait effects of best builds
    def groups(col, trait, order=None):
        res = []
        gs = B.groupby(col, observed=True)
        for key in (order or sorted(gs.groups)):
            if key not in gs.groups:
                continue
            g = gs.get_group(key)
            if len(g) < 3:
                continue
            m, lo, hi = mean_ci(g.value_pp)
            res.append(dict(trait=trait, level=str(key), units=len(g), mean_value_pp=m, ci_low=lo,
                            ci_high=hi, mean_win_rate=g.win_rate.mean(), mean_points=g.points.mean()))
        return res
    B["cost_band"] = pd.cut(B.points, [0, 100, 200, 300, 500, 10000],
                            labels=["<=100", "101-200", "201-300", "301-500", "500+"]).astype(str)
    B["quality_l"] = "Q" + B.quality.astype(int).astype(str) + "+"
    B["defense_l"] = "D" + B.defense.astype(int).astype(str) + "+"
    T = []
    if has_traits:
        B["range_band"] = pd.cut(B.max_range.astype(float), [-1, 0, 12, 18, 24, 1000],
                                 labels=["no guns", "<=12in", "13-18in", "19-24in", "25in+"]).astype(str)
        T += groups("ai_type", "Sim class", ["Melee", "Shooting", "Hybrid"])
        T += groups("range_band", "Longest gun", ["no guns", "<=12in", "13-18in", "19-24in", "25in+"])
    T += groups("quality_l", "Quality", ["Q2+", "Q3+", "Q4+", "Q5+", "Q6+"])
    T += groups("defense_l", "Defense", ["D2+", "D3+", "D4+", "D5+", "D6+"])
    T += groups("cost_band", "Cost", ["<=100", "101-200", "201-300", "301-500", "500+"])
    T += groups("best_price_position", "Best build's price",
                ["cheapest", "lower half", "upper half", "most expensive"])
    pd.DataFrame(T).round(2).to_csv(out / "trait_effects.csv", index=False)

    # ---- rule effects among best builds
    urules = B.unit_rules.map(lambda s: sorted({rule_name(r) for r in split_rules(s)} - {""}))
    wrules = B.weapon_rules.map(lambda s: [r for r in s.split("; ") if r])
    feats = {}
    for kind, lists in (("unit", urules), ("weapon", wrules)):
        counts = pd.Series([r for l in lists for r in l]).value_counts()
        for r, n in counts.items():
            if n >= MIN_GROUP and n <= len(B) - MIN_GROUP:
                feats[(kind, r)] = lists.map(lambda l, r=r: r in l).to_numpy()
    R = []
    if feats:
        keys = list(feats)
        X = np.c_[np.stack([feats[k] for k in keys], 1).astype(float), B.quality, B.defense,
                  np.log(B.points.astype(float))]
        beta, se = ridge(X, B.value_pp.to_numpy(float))
        for j, (kind, r) in enumerate(keys):
            w = feats[(kind, r)]
            R.append(dict(rule=r, applies_to=kind, units=int(w.sum()),
                          value_with_pp=B.value_pp[w].mean(), value_without_pp=B.value_pp[~w].mean(),
                          raw_difference_pp=B.value_pp[w].mean() - B.value_pp[~w].mean(),
                          adjusted_effect_pp=beta[j], adjusted_se=se[j],
                          significant=abs(beta[j]) > 1.96 * se[j]))
    pd.DataFrame(R, columns=["rule", "applies_to", "units", "value_with_pp", "value_without_pp",
                             "raw_difference_pp", "adjusted_effect_pp", "adjusted_se",
                             "significant"]).sort_values("adjusted_effect_pp", ascending=False).round(3).to_csv(
        out / "rule_effects.csv", index=False)

    # ---- excluded
    if f["excluded"].exists():
        ex = pd.read_csv(f["excluded"], sep="\t", quoting=3)
        ex["faction"] = ex.faction.map(faction_label)
        ex.to_csv(out / "excluded.csv", index=False)
    else:
        ex = pd.DataFrame(columns=["faction", "unit", "loadouts", "reason"])

    # ---- overview + markdown
    ov = dict(loadouts=len(rate), units=len(units), factions=int(U.faction.nunique()),
              panel_opponents=panel_size, matches_per_loadout=per,
              matches_total=int(len(rate) * per), median_win_rate=float(np.median(rate)),
              draw_rate=float(draw.mean()), finalists=len(fin),
              excluded_units=len(ex), excluded_loadouts=int(ex.loadouts.sum()) if len(ex) else 0,
              median_unit_spread_pp=float(U.spread_p10_p90.median()),
              median_best_gain_pp=float(U.best_gain_over_median_pp.median()),
              best_is_cheapest_pct=float(100 * (U.best_price_position == "cheapest").mean()),
              best_is_most_expensive_pct=float(100 * (U.best_price_position == "most expensive").mean()))
    pd.DataFrame([ov]).round(3).to_csv(out / "overview.csv", index=False)
    (out / "summary.json").write_text(json.dumps(ov, indent=2))

    top = U.sort_values("best_value_pp", ascending=False).head(15)
    topw = U.head(15)
    spread = U[U.loadouts >= 20].sort_values("spread_p10_p90", ascending=False).head(10)
    lines = ["# Screening report", "",
             f"{ov['loadouts']:,} loadouts of {ov['units']:,} units from {ov['factions']} factions, each "
             f"playing {per:,} matches (best of 3) against a panel of {panel_size:,} opponents: "
             f"{ov['matches_total'] / 1e9:.2f} billion matches. {ov['excluded_units']} units left out.", "",
             f"How much the loadout matters: within a unit, the 90th-percentile build beats the 10th by "
             f"{ov['median_unit_spread_pp']:.1f} points of win rate (median unit), partly because options change "
             f"the price. The best build "
             f"for the points is the unit's cheapest loadout for {ov['best_is_cheapest_pct']:.0f}% of units "
             f"and its most expensive for {ov['best_is_most_expensive_pct']:.0f}%.", "",
             "Units are ranked by the win rate of their best build. This results file has no "
             "damage figures; the finals (batch_sim -E) have damage dealt and taken.", "",
             "## Highest win rate (each unit's best build)", ""]
    lines += [f"- {r.unit} ({r.faction}): {r.win_max:.1f}% vs panel; middle build {r.win_median:.1f}%"
              + (f". {r.top_finalist_weapons}" if r.top_win_build_in_finals else
                 " (that build was not a finalist)") for r in topw.itertuples()]
    lines += ["", "## Where the loadout matters most (units with 20+ loadouts)", ""]
    lines += [f"- {r.unit} ({r.faction}, {r.loadouts:,} loadouts): {r.win_p10:.1f}% to {r.win_p90:.1f}%"
              for r in spread.itertuples()]
    lines += ["", "## Factions (mean win rate of each unit's best build)", ""]
    lines += [f"{int(r['rank'])}. {r.faction}: {r.mean_top_win_rate:.1f}% (middle builds "
              f"{r.mean_median_win_rate:.1f}%, {int(r.units)} units)" for _, r in F.iterrows()]
    lines += ["", "## Supporting: best builds for the points", ""]
    lines += [f"- {r.unit} ({r.faction}, {int(r.best_points)} pts): {r.best_win_rate:.1f}% vs panel, "
              f"{r.best_value_pp:+.1f} pp. {r.best_weapons}" for r in top.itertuples()]
    fv = F.sort_values("mean_best_value_pp", ascending=False)
    lines += ["", "### Factions by value of each unit's best build (pp)", ""]
    lines += [f"- {r.faction}: {r.mean_best_value_pp:+.1f} (95% CI {r.ci_low:+.1f} to {r.ci_high:+.1f})"
              for _, r in fv.iterrows()]
    lines += ["", "Results are against the panel. Publish rankings from the finals.", ""]
    (out / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote 9 tables and summary.md to {out}")


if __name__ == "__main__":
    main()
