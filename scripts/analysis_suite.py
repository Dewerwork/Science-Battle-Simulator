#!/usr/bin/env python3
"""
Analysis suite for an aggregated (batch_sim -A) all-vs-all run.

Reads the 128-byte-per-unit results file written by `batch_sim -A`, joins it to
the unit traits that `analyze_results unit-traits` exports, and writes a set of
CSV tables plus a short Markdown summary:

  units.csv              every ranked unit: stats, expected win rate for its
                         points, value (pp above expected), fair points, tier,
                         playstyle, rank overall and within faction
  cost_curve.csv         expected win rate by points, with the binned actual mean
  factions.csv           faction leaderboard (mean value with 95% CI, best/worst unit)
  trait_effects.csv      value by class, Quality, Defense, size, wounds, range, cost
  rule_effects.csv       value with vs without each special rule, and its effect
                         when all rules, class and statline are fitted together
  bracket_matrix.csv     win rate by own cost bracket x opponent cost bracket
  price_bands.csv        best and worst value unit in each 50-point band
  variance_explained.csv how much of the win rate each layer of traits explains
  metric_correlations.csv which in-game stats go with value
  playstyles.csv         playstyle groups (damage dealt vs taken for the points)
  summary.json           headline numbers
  summary.md             the findings in plain text

Usage:
  python scripts/analysis_suite.py results.bin units.txt -o analysis_out
  python scripts/analysis_suite.py results.bin units.txt --traits traits.tsv

The script runs analyze_results itself (looked for in build/, build/Release/ and
build/Debug/) unless --traits names an existing traits file. Needs numpy and pandas.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

np = pd = None  # imported in main(), so --help works without them

REPO = Path(__file__).resolve().parent.parent

# Army names; the units file only carries FID = md5("faction:<name>")[:8].
FACTIONS = [
    "Alien Hives", "Battle Brothers", "Blessed Sisters", "Blood Brothers",
    "Blood Prime Brothers", "Change Disciples", "Custodian Brothers", "DAO Union",
    "Daemons of Change", "Daemons of Lust", "Daemons of Plague", "Daemons of War",
    "Dark Brothers", "Dark Elf Raiders", "Dark Prime Brothers", "Dwarf Guilds",
    "Elven Jesters", "Eternal Dynasty", "Goblin Reclaimers", "Havoc Brothers",
    "High Elf Fleets", "Human Defense Force", "Human Inquisition", "Infected Colonies",
    "Jackals", "Knight Brothers", "Knight Prime Brothers", "Lust Disciples",
    "Machine Cults", "Orc Marauders", "Plague Disciples", "Prime Brothers",
    "Ratmen Clans", "Rebel Guerrillas", "Robot Legions", "Saurian Starhosts",
    "Soul-Snatcher Cults", "Titan Lords", "Titan Lords Change Disciples",
    "Titan Lords Lust Disciples", "Titan Lords Plague Disciples",
    "Titan Lords War Disciples", "Voidspace Stalkers", "War Disciples",
    "Watch Brothers", "Watch Prime Brothers", "Wolf Brothers", "Wolf Prime Brothers",
]
FID_TO_FACTION = {hashlib.md5(f"faction:{f}".encode()).hexdigest()[:8].upper(): f
                  for f in FACTIONS}

BRACKETS = ["0-99", "100-199", "200-299", "300-399", "400-499", "500+"]
AGG_FORMAT = "<IHH6IQQIIIHH12H4H8H16s"   # AggregatedUnitResult, 128 bytes
MIN_GROUP = 8                              # smallest group reported in effect tables


# ----------------------------------------------------------------------------- loading

def read_aggregated(path: Path) -> pd.DataFrame:
    data = path.read_bytes()
    magic, version, count, opponents = struct.unpack_from("<4I", data, 0)
    if magic != 0x42415453:
        sys.exit(f"{path}: not a batch_sim results file")
    if version != 5:
        sys.exit(f"{path}: format version {version}; this suite needs the aggregated "
                 "format (batch_sim -A)")
    assert struct.calcsize(AGG_FORMAT) == 128
    rows = []
    for i in range(count):
        t = struct.unpack_from(AGG_FORMAT, data, 16 + 128 * i)
        (uid, pts, _pad, n, wins, losses, draws, gwon, glost,
         wd, wr, mk, ml, obj, _mwo, _mwbo) = t[:16]
        br, dog = t[16:28], t[28:32]
        row = dict(unit_id=uid, points_bin=pts, matchups=n, wins=wins, losses=losses,
                   draws=draws, games_won=gwon, games_lost=glost,
                   wounds_dealt=wd / n, wounds_received=wr / n,
                   models_killed=mk / n, models_lost=ml / n, objective_rounds=obj / n,
                   underdog_wins=dog[0], underdog_matchups=dog[1],
                   overdog_wins=dog[2], overdog_matchups=dog[3])
        for k, name in enumerate(BRACKETS):
            row[f"vs_{name}_matchups"] = br[2 * k]
            row[f"vs_{name}_wins"] = br[2 * k + 1]
        rows.append(row)
    print(f"Results: {count} units, {opponents} opponents each")
    return pd.DataFrame(rows)


def find_analyzer(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    for sub in ("build", "build/Release", "build/RelWithDebInfo", "build/Debug"):
        for name in ("analyze_results", "analyze_results.exe"):
            p = REPO / sub / name
            if p.exists():
                return p
    found = shutil.which("analyze_results")
    if found:
        return Path(found)
    sys.exit("Cannot find analyze_results; build the repo or pass --analyzer / --traits")


def unit_traits(units_file: Path, traits: str | None, analyzer: str | None,
                out_dir: Path) -> pd.DataFrame:
    path = Path(traits) if traits else out_dir / "unit_traits.tsv"
    if not traits or not path.exists():
        exe = find_analyzer(analyzer)
        subprocess.run([str(exe), "unit-traits", str(units_file), str(path)], check=True)
    return pd.read_csv(path, sep="\t", quoting=3, keep_default_na=False,
                       na_values=[], dtype={"faction_id": str, "ranking_issue": str})


def split_rules(text: str) -> list[str]:
    """Split 'A, B(1), C' at top-level commas."""
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def rule_name(rule: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", rule).strip()


def read_unit_text(units_file: Path) -> dict[int, tuple[list[str], list[str]]]:
    """unit_id (position in file) -> (unit rules, weapon rules)."""
    lines = units_file.read_text(encoding="utf-8").splitlines()
    result, uid = {}, 0
    for i, line in enumerate(lines):
        if "[FID:" not in line:
            continue
        parts = line.split("|", 2)
        rules = [rule_name(r) for r in split_rules(parts[2])] if len(parts) > 2 else []
        weapons = lines[i + 1] if i + 1 < len(lines) else ""
        wrules = set()
        for inner in re.findall(r"\(([^()]*(?:\([^()]*\)[^()]*)*)\)", weapons):
            for r in split_rules(inner):
                name = rule_name(r)
                if name and not re.fullmatch(r"A\d+", name):
                    wrules.add(name)
        result[uid] = ([r for r in rules if r], sorted(wrules))
        uid += 1
    return result


def load(results: Path, units_file: Path, traits: str | None, analyzer: str | None,
         out_dir: Path) -> pd.DataFrame:
    res = read_aggregated(results)
    tr = unit_traits(units_file, traits, analyzer, out_dir)
    df = tr.merge(res, on="unit_id", how="inner")
    bad = df[df.points != df.points_bin]
    if not bad.empty:
        sys.exit("Points in results and units file disagree (wrong units file?):\n"
                 + bad[["unit_id", "name", "points", "points_bin"]].head().to_string())
    if len(df) != len(res):
        sys.exit(f"Only {len(df)} of {len(res)} result rows matched a unit in {units_file}")
    text = read_unit_text(units_file)
    df["unit_rules"] = [text.get(u, ([], []))[0] for u in df.unit_id]
    df["weapon_rules"] = [text.get(u, ([], []))[1] for u in df.unit_id]
    df["faction"] = df.faction_id.map(FID_TO_FACTION).fillna(df.faction_id)
    df = df.rename(columns={"ai_type": "sim_class"})
    df["win_rate"] = 100 * df.wins / df.matchups
    df["game_win_rate"] = 100 * df.games_won / (df.games_won + df.games_lost).clip(lower=1)
    df["draw_rate"] = 100 * df.draws / df.matchups
    df["tough"] = (df.wounds / df.models).round(1)
    df["has_weapons"] = (df.shooting_damage + df.melee_damage) > 0
    return df.drop(columns=["points_bin"])


# ----------------------------------------------------------------------------- stats

def logit(p):
    p = np.clip(p, 0.005, 0.995)
    return np.log(p / (1 - p))


def fit_cost_curve(df: pd.DataFrame):
    """logit(win rate) ~ log(points) + log(points)^2, fitted on units with weapons."""
    fit = df[df.has_weapons]
    x = np.log(fit.points.to_numpy(float))
    X = np.c_[np.ones_like(x), x, x * x]
    beta = np.linalg.lstsq(X, logit(fit.win_rate.to_numpy() / 100), rcond=None)[0]

    def expected(points):
        lx = np.log(np.asarray(points, float))
        return 100 / (1 + np.exp(-(beta[0] + beta[1] * lx + beta[2] * lx * lx)))
    return expected, beta


def fair_points(win_rate: np.ndarray, expected, lo: int, hi: int) -> np.ndarray:
    """Points at which the cost curve predicts this win rate (curve made monotone)."""
    grid = np.arange(lo, hi + 1, 1.0)
    curve = np.maximum.accumulate(expected(grid))
    keep = np.r_[True, np.diff(curve) > 1e-9]
    return np.interp(win_rate, curve[keep], grid[keep])


def mean_ci(values: pd.Series) -> tuple[float, float, float]:
    v = values.dropna().to_numpy(float)
    if len(v) == 0:
        return (math.nan, math.nan, math.nan)
    m = v.mean()
    half = 1.96 * v.std(ddof=1) / math.sqrt(len(v)) if len(v) > 1 else math.nan
    return m, m - half, m + half


def r2(y: np.ndarray, X: np.ndarray) -> tuple[float, float]:
    X = np.c_[np.ones(len(y)), X]
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    ss_res = ((y - X @ beta) ** 2).sum()
    ss_tot = ((y - y.mean()) ** 2).sum()
    r = 1 - ss_res / ss_tot
    n, k = X.shape
    return r, 1 - (1 - r) * (n - 1) / max(n - k, 1)


def band(series: pd.Series, edges: list[float], labels: list[str]) -> pd.Series:
    return pd.cut(series, bins=edges, labels=labels, right=True).astype(str)


def group_effects(df: pd.DataFrame, column: str, trait: str, order=None) -> list[dict]:
    rows = []
    groups = df.groupby(column, observed=True)
    keys = order if order is not None else sorted(groups.groups)
    for key in keys:
        if key not in groups.groups:
            continue
        g = groups.get_group(key)
        m, lo, hi = mean_ci(g.value_pp)
        rows.append(dict(trait=trait, level=str(key), units=len(g), mean_value_pp=m,
                         ci_low=lo, ci_high=hi, mean_win_rate=g.win_rate.mean(),
                         mean_points=g.points.mean()))
    return rows


def assign_tiers(value: pd.Series) -> pd.Series:
    pct = value.rank(pct=True)
    return pd.cut(pct, [0, .05, .20, .80, .95, 1.0], labels=["D", "C", "B", "A", "S"],
                  include_lowest=True).astype(str)


# ----------------------------------------------------------------------------- analysis

def analyse(df: pd.DataFrame, out: Path) -> dict:
    expected, beta = fit_cost_curve(df)
    df["expected_win_rate"] = expected(df.points)
    df["value_pp"] = df.win_rate - df.expected_win_rate
    lo, hi = int(df.points.min()), int(df.points.max())
    df["fair_points"] = np.round(fair_points(df.win_rate.to_numpy(), expected, lo, hi))
    df["points_gap"] = df.fair_points - df.points
    df["tier"] = assign_tiers(df.value_pp)
    df["rank_overall"] = df.win_rate.rank(ascending=False, method="min").astype(int)
    df["rank_value"] = df.value_pp.rank(ascending=False, method="min").astype(int)
    df["rank_in_faction"] = df.groupby("faction").value_pp.rank(
        ascending=False, method="min").astype(int)
    df["underdog_win_rate"] = 100 * df.underdog_wins / df.underdog_matchups.where(
        df.underdog_matchups > 0)
    df["overdog_win_rate"] = 100 * df.overdog_wins / df.overdog_matchups.where(
        df.overdog_matchups > 0)
    df["kill_ratio"] = df.wounds_dealt / df.wounds_received.clip(lower=0.01)
    for name in BRACKETS:
        df[f"win_rate_vs_{name}"] = 100 * df[f"vs_{name}_wins"] / df[
            f"vs_{name}_matchups"].where(df[f"vs_{name}_matchups"] > 0)
    df["own_bracket"] = [BRACKETS[min(int(p) // 100, 5)] for p in df.points]

    # Playstyle: wounds dealt / taken relative to what units of that cost do.
    lp = np.log(df.points.to_numpy(float))
    for col in ("wounds_dealt", "wounds_received"):
        y = np.log(df[col].clip(lower=0.05).to_numpy(float))
        b = np.polyfit(lp, y, 2)
        resid = y - np.polyval(b, lp)
        df[f"{col}_vs_cost"] = resid / resid.std()
    deals = df.wounds_dealt_vs_cost > 0
    takes = df.wounds_received_vs_cost > 0
    df["playstyle"] = np.select(
        [deals & ~takes, deals & takes, ~deals & ~takes],
        ["Dominator (deals more, takes less)", "Glass cannon (deals more, takes more)",
         "Anvil (deals less, takes less)"],
        "Liability (deals less, takes more)")

    # ---- units.csv
    rule_text = lambda rs: "; ".join(rs)
    units = df.assign(unit_rules=df.unit_rules.map(rule_text),
                      weapon_rules=df.weapon_rules.map(rule_text))
    unit_cols = [
        "unit_id", "name", "faction", "points", "sim_class", "quality", "defense", "models",
        "wounds", "tough", "max_range", "shooting_damage", "melee_damage", "win_rate",
        "expected_win_rate", "value_pp", "tier", "fair_points", "points_gap",
        "rank_overall", "rank_value", "rank_in_faction", "matchups", "game_win_rate", "draw_rate",
        "wounds_dealt", "wounds_received", "kill_ratio", "models_killed", "models_lost",
        "objective_rounds", "underdog_win_rate", "underdog_matchups", "overdog_win_rate",
        "overdog_matchups"] + [f"win_rate_vs_{b}" for b in BRACKETS] + [
        "wounds_dealt_vs_cost", "wounds_received_vs_cost", "playstyle", "unit_rules",
        "weapon_rules"]
    units[unit_cols].sort_values("value_pp", ascending=False).round(3).to_csv(
        out / "units.csv", index=False)

    # ---- cost_curve.csv
    edges = [0, 60, 80, 100, 125, 150, 175, 200, 250, 300, 350, 400, 500, 600, 800, 2000]
    df["_cbin"] = pd.cut(df.points, edges)
    curve = []
    for interval, g in df.groupby("_cbin", observed=True):
        mid = float(np.exp(np.log(g.points).mean()))
        curve.append(dict(points_band=f"{int(interval.left)+1}-{int(interval.right)}",
                          units=len(g), mean_points=g.points.mean(),
                          mean_win_rate=g.win_rate.mean(), sd_win_rate=g.win_rate.std(),
                          curve_win_rate=float(expected(mid))))
    pd.DataFrame(curve).round(2).to_csv(out / "cost_curve.csv", index=False)
    pts_grid = np.unique(np.r_[np.arange(lo, 200, 5), np.arange(200, hi + 25, 25)])
    pd.DataFrame(dict(points=pts_grid, expected_win_rate=expected(pts_grid))).round(2).to_csv(
        out / "cost_curve_fit.csv", index=False)

    # ---- factions.csv
    fac = []
    for name, g in df.groupby("faction"):
        m, lo_ci, hi_ci = mean_ci(g.value_pp)
        best = g.loc[g.value_pp.idxmax()]
        worst = g.loc[g.value_pp.idxmin()]
        fac.append(dict(
            faction=name, units=len(g), mean_value_pp=m, ci_low=lo_ci, ci_high=hi_ci,
            median_value_pp=g.value_pp.median(), share_above_expected=100 * (g.value_pp > 0).mean(),
            mean_win_rate=g.win_rate.mean(), mean_points=g.points.mean(),
            s_or_a_tier_units=int(g.tier.isin(["S", "A"]).sum()),
            melee_share=100 * (g.sim_class == "Melee").mean(),
            shooting_share=100 * (g.sim_class == "Shooting").mean(),
            best_unit=best["name"], best_value_pp=best.value_pp,
            worst_unit=worst["name"], worst_value_pp=worst.value_pp))
    factions = pd.DataFrame(fac).sort_values("mean_value_pp", ascending=False)
    factions.insert(0, "rank", range(1, len(factions) + 1))
    factions.round(2).to_csv(out / "factions.csv", index=False)

    # ---- trait_effects.csv
    has = lambda rule: df.unit_rules.map(lambda rs: rule in rs)
    df["_models"] = band(df.models, [0, 1, 3, 5, 10, 99], ["1", "2-3", "4-5", "6-10", "11+"])
    df["_tough"] = band(df.tough, [0, 1, 2.9, 3, 5.9, 6, 9, 99],
                        ["1", "2", "3", "4-5", "6", "7-9", "10+"])
    df["_range"] = band(df.max_range, [-1, 0, 12, 18, 24, 99],
                        ["none", "up to 12in", "13-18in", "19-24in", "25in+"])
    df["_cost"] = band(df.points, [0, 100, 200, 300, 500, 5000],
                       ["<=100", "101-200", "201-300", "301-500", "501+"])
    df["_hero"] = np.where(has("Hero") | has("Unique Hero"), "Hero", "Not hero")
    traits = []
    traits += group_effects(df, "sim_class", "Sim class", ["Melee", "Hybrid", "Shooting"])
    traits += group_effects(df, "quality", "Quality")
    traits += group_effects(df, "defense", "Defense")
    traits += group_effects(df, "_models", "Models", ["1", "2-3", "4-5", "6-10", "11+"])
    traits += group_effects(df, "_tough", "Tough per model", ["1", "2", "3", "4-5", "6", "7-9", "10+"])
    traits += group_effects(df, "_range", "Longest gun", ["none", "up to 12in", "13-18in", "19-24in", "25in+"])
    traits += group_effects(df, "_cost", "Points", ["<=100", "101-200", "201-300", "301-500", "501+"])
    traits += group_effects(df, "_hero", "Hero", ["Hero", "Not hero"])
    traits += group_effects(df, "playstyle", "Playstyle")
    pd.DataFrame(traits).round(2).to_csv(out / "trait_effects.csv", index=False)

    # ---- rule_effects.csv
    all_rules = pd.Series([("unit", r) for rs in df.unit_rules for r in set(rs)] +
                          [("weapon", r) for rs in df.weapon_rules for r in set(rs)])
    counts = all_rules.value_counts()
    common = [k for k, n in counts.items() if MIN_GROUP <= n <= len(df) - MIN_GROUP]
    dummies = pd.DataFrame({f"{kind}:{r}": (df.unit_rules if kind == "unit" else df.weapon_rules)
                            .map(lambda rs, r=r: r in rs).astype(float) for kind, r in common})
    controls = pd.get_dummies(df.sim_class, drop_first=True, dtype=float)
    controls["quality"] = df.quality
    controls["defense"] = df.defense
    X = pd.concat([dummies, controls], axis=1).to_numpy(float)
    Xc = X - X.mean(axis=0)
    y = df.value_pp.to_numpy(float) - df.value_pp.mean()
    lam = 5.0
    A = Xc.T @ Xc + lam * np.eye(X.shape[1])
    coef = np.linalg.solve(A, Xc.T @ y)
    sigma2 = ((y - Xc @ coef) ** 2).sum() / max(len(y) - X.shape[1] - 1, 1)
    Ainv = np.linalg.inv(A)
    se = np.sqrt(np.diag(sigma2 * Ainv @ (Xc.T @ Xc) @ Ainv))
    rules = []
    for j, col in enumerate(dummies.columns):
        mask = dummies[col] > 0
        kind, rule = col.split(":", 1)
        m_with, lo_w, hi_w = mean_ci(df.value_pp[mask])
        rules.append(dict(rule=rule, applies_to=kind, units=int(mask.sum()),
                          value_with_pp=m_with, value_without_pp=df.value_pp[~mask].mean(),
                          raw_difference_pp=m_with - df.value_pp[~mask].mean(),
                          ci_low=lo_w, ci_high=hi_w,
                          adjusted_effect_pp=coef[j], adjusted_se=se[j],
                          mean_points_with=df.points[mask].mean(),
                          win_rate_with=df.win_rate[mask].mean()))
    rules_df = pd.DataFrame(rules).sort_values("adjusted_effect_pp", ascending=False)
    rules_df["significant"] = (rules_df.adjusted_effect_pp.abs() > 1.96 * rules_df.adjusted_se)
    rules_df.round(2).to_csv(out / "rule_effects.csv", index=False)

    # ---- bracket_matrix.csv
    matrix = []
    for own in BRACKETS:
        g = df[df.own_bracket == own]
        for opp in BRACKETS:
            n = g[f"vs_{opp}_matchups"].sum()
            w = g[f"vs_{opp}_wins"].sum()
            matrix.append(dict(own_bracket=own, opponent_bracket=opp, units=len(g),
                               matchups=int(n), win_rate=100 * w / n if n else math.nan))
    pd.DataFrame(matrix).round(2).to_csv(out / "bracket_matrix.csv", index=False)

    # ---- price_bands.csv
    df["_band50"] = (df.points - 1) // 50 * 50 + 1
    bands = []
    for start, g in df.groupby("_band50"):
        best, worst = g.loc[g.value_pp.idxmax()], g.loc[g.value_pp.idxmin()]
        top = g.loc[g.win_rate.idxmax()]
        bands.append(dict(points_band=f"{int(start)}-{int(start)+49}", units=len(g),
                          mean_win_rate=g.win_rate.mean(),
                          best_value_unit=f"{best['name']} ({best.faction})",
                          best_value_pp=best.value_pp, best_points=best.points,
                          highest_win_rate_unit=f"{top['name']} ({top.faction})",
                          highest_win_rate=top.win_rate,
                          worst_value_unit=f"{worst['name']} ({worst.faction})",
                          worst_value_pp=worst.value_pp))
    pd.DataFrame(bands).round(2).to_csv(out / "price_bands.csv", index=False)

    # ---- variance_explained.csv (logit win rate, cumulative layers)
    ly = logit(df.win_rate.to_numpy() / 100)
    layers = [("Points (curve)", np.c_[lp, lp * lp])]
    layers.append(("+ sim class", pd.get_dummies(df.sim_class, drop_first=True, dtype=float).to_numpy()))
    layers.append(("+ Quality, Defense", df[["quality", "defense"]].to_numpy(float)))
    per_pt = np.c_[np.log(df.wounds / df.points), np.log1p(df.shooting_damage) - lp,
                   np.log1p(df.melee_damage) - lp, df.max_range, np.log(df.models)]
    layers.append(("+ wounds, damage, range, size", per_pt))
    layers.append(("+ faction", pd.get_dummies(df.faction, drop_first=True, dtype=float).to_numpy()))
    layers.append(("+ special rules", dummies.to_numpy()))
    var_rows, Xacc = [], np.empty((len(df), 0))
    prev = 0.0
    for name, block in layers:
        Xacc = np.c_[Xacc, block]
        r, adj = r2(ly, Xacc)
        var_rows.append(dict(layer=name, r2=r, adjusted_r2=adj, added=r - prev,
                             predictors=Xacc.shape[1]))
        prev = r
    pd.DataFrame(var_rows).round(4).to_csv(out / "variance_explained.csv", index=False)

    # ---- metric_correlations.csv
    metrics = {
        "Wounds dealt per game, vs cost": df.wounds_dealt_vs_cost,
        "Wounds taken per game, vs cost": df.wounds_received_vs_cost,
        "Kill ratio (dealt / taken)": np.log(df.kill_ratio.clip(lower=0.01)),
        "Objective rounds per matchup": df.objective_rounds,
        "Models killed per matchup": df.models_killed,
        "Wounds per 100 pts": 100 * df.wounds / df.points,
        "Shooting damage per 100 pts": 100 * df.shooting_damage / df.points,
        "Melee damage per 100 pts": 100 * df.melee_damage / df.points,
        "Total damage per 100 pts": 100 * (df.shooting_damage + df.melee_damage) / df.points,
        "Longest gun (in)": df.max_range,
        "Quality (lower is better)": df.quality,
        "Defense (lower is better)": df.defense,
        "Models": df.models,
    }
    corr = [dict(metric=k, correlation_with_value=float(np.corrcoef(v, df.value_pp)[0, 1]),
                 correlation_with_win_rate=float(np.corrcoef(v, df.win_rate)[0, 1]))
            for k, v in metrics.items()]
    pd.DataFrame(corr).sort_values("correlation_with_value", ascending=False).round(3).to_csv(
        out / "metric_correlations.csv", index=False)

    # ---- playstyles.csv
    ps = []
    for name, g in df.groupby("playstyle"):
        m, lo_ci, hi_ci = mean_ci(g.value_pp)
        ps.append(dict(playstyle=name, units=len(g), mean_value_pp=m, ci_low=lo_ci,
                       ci_high=hi_ci, mean_points=g.points.mean(),
                       melee_share=100 * (g.sim_class == "Melee").mean(),
                       example_units="; ".join(g.nlargest(3, "value_pp").name)))
    pd.DataFrame(ps).round(2).to_csv(out / "playstyles.csv", index=False)

    # ---- summary
    giant = df[df.underdog_matchups >= 50].nlargest(10, "underdog_win_rate")
    summary = dict(
        units=int(len(df)), factions=int(df.faction.nunique()),
        matchups=int(df.matchups.sum() // 2), points_min=lo, points_max=hi,
        draw_rate=float(df.draws.sum() / df.matchups.sum() * 100),
        cost_curve_beta=[float(b) for b in beta],
        points_r2=float(var_rows[0]["r2"]),
        value_sd_pp=float(df.value_pp.std()),
        top_value=df.nlargest(10, "value_pp")[["name", "faction", "points", "win_rate", "value_pp"]].round(2).to_dict("records"),
        bottom_value=df.nsmallest(10, "value_pp")[["name", "faction", "points", "win_rate", "value_pp"]].round(2).to_dict("records"),
        top_win_rate=df.nlargest(10, "win_rate")[["name", "faction", "points", "win_rate"]].round(2).to_dict("records"),
        giant_killers=giant[["name", "faction", "points", "underdog_win_rate", "underdog_matchups"]].round(2).to_dict("records"),
        best_faction=factions.iloc[0][["faction", "mean_value_pp"]].to_dict(),
        worst_faction=factions.iloc[-1][["faction", "mean_value_pp"]].to_dict(),
        class_value={k: float(v) for k, v in df.groupby("sim_class").value_pp.mean().items()},
        units_without_weapons=df[~df.has_weapons].name.tolist(),
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    write_markdown(out, summary, factions, pd.DataFrame(var_rows), rules_df,
                   pd.DataFrame(traits), pd.DataFrame(corr))
    return summary


def write_markdown(out: Path, s: dict, factions, variance, rules, traits, corr) -> None:
    lines = ["# Default-loadout analysis", "",
             f"{s['units']} units from {s['factions']} factions, every unit against every "
             f"unit ({s['matchups']:,} matchups, best of 3). Draw rate {s['draw_rate']:.2f}%.", "",
             f"Points alone explain {100*s['points_r2']:.0f}% of the spread in win rate. "
             f"'Value' is a unit's win rate minus what the cost curve expects for its points "
             f"(SD {s['value_sd_pp']:.1f} pp).", "", "## Best value", ""]
    lines += [f"- {u['name']} ({u['faction']}, {u['points']} pts): {u['win_rate']:.1f}% wins, "
              f"{u['value_pp']:+.1f} pp" for u in s["top_value"]]
    lines += ["", "## Worst value", ""]
    lines += [f"- {u['name']} ({u['faction']}, {u['points']} pts): {u['win_rate']:.1f}% wins, "
              f"{u['value_pp']:+.1f} pp" for u in s["bottom_value"]]
    lines += ["", "## Factions (mean value, pp)", ""]
    lines += [f"{int(r['rank'])}. {r.faction}: {r.mean_value_pp:+.1f} "
              f"(95% CI {r.ci_low:+.1f} to {r.ci_high:+.1f}, {int(r.units)} units)"
              for _, r in factions.iterrows()]
    lines += ["", "## What explains win rate", ""]
    lines += [f"- {r.layer}: R2 {r.r2:.3f} (+{r.added:.3f})" for _, r in variance.iterrows()]
    lines += ["", "## Traits", ""]
    lines += [f"- {r.trait} {r.level}: {r.mean_value_pp:+.1f} pp ({int(r.units)} units)"
              for _, r in traits.iterrows()]
    sig = rules[rules.significant]
    lines += ["", "## Special rules with a clear effect (adjusted, pp)", ""]
    lines += [f"- {r.rule} ({r.applies_to}, {int(r.units)} units): {r.adjusted_effect_pp:+.1f} "
              f"± {1.96*r.adjusted_se:.1f}" for _, r in sig.iterrows()]
    lines += ["", "## In-game stats vs value (correlation)", ""]
    lines += [f"- {r.metric}: {r.correlation_with_value:+.2f}" for _, r in corr.iterrows()]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("results", help="aggregated results file from batch_sim -A")
    ap.add_argument("units", help="units file the run used")
    ap.add_argument("-o", "--out", default="analysis_out", help="output folder")
    ap.add_argument("--traits", help="unit traits TSV (skips running analyze_results)")
    ap.add_argument("--analyzer", help="path to analyze_results")
    args = ap.parse_args()
    global np, pd
    try:
        import numpy as np
        import pandas as pd
    except ImportError:
        sys.exit("analysis_suite.py needs numpy and pandas: pip install numpy pandas")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    df = load(Path(args.results), Path(args.units), args.traits, args.analyzer, out)
    s = analyse(df, out)
    print(f"Wrote {len(list(out.glob('*.csv')))} tables, summary.md and summary.json to {out}")
    print(f"Points explain {100*s['points_r2']:.0f}% of win rate; best faction "
          f"{s['best_faction']['faction']}, worst {s['worst_faction']['faction']}")


if __name__ == "__main__":
    main()
