#!/usr/bin/env python3
"""
Analysis suite for an all-vs-all batch_sim run.

Reads a batch_sim results file, joins it to the unit traits that
`analyze_results unit-traits` exports, and writes a set of CSV tables plus a
short Markdown summary. Any batch_sim format works:

  -A  (aggregated)        per-unit totals only: the tables below
  default (8 bytes)       every match: the tables below plus head-to-head ones
  -E  (16 bytes) / -e     every match with wounds, kills and objective rounds

Per-unit tables:

  units.csv              every ranked unit, in rank order: win rate first, ties
                         broken by more wounds dealt, then fewer wounds taken,
                         then value; wounds dealt/taken, survival (share of own
                         wounds kept), kill ratio; then the supporting value
                         columns (expected win rate for its points, value, tier,
                         fair points) and playstyle
  cost_curve.csv         expected win rate by points, with the binned actual mean
  factions.csv           faction leaderboard by mean win rate (95% CI), damage
                         dealt and taken, top unit; value columns alongside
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

Head-to-head tables (default, -E or -e results only):

  h2h_units.csv          Bradley-Terry rating, best wins over pricier units, cheapest
                         counters, best/worst matchup and how swingy each unit is
  h2h_factions.csv       faction vs faction edge, after allowing for points
  h2h_classes.csv        sim class vs sim class, class vs Defense, range vs range
  h2h_upsets.csv         biggest wins over much more expensive opponents
  h2h_cycles.csv         rock-paper-scissors loops among similar-cost units
  h2h_traits.csv         which trait differences win matchups (points-adjusted)
  h2h_pairs.csv          every pairing (only with --pairs-csv; large)

Reduced unit files: pass --members <reduced>.members.tsv (written by
docs/reduce_loadouts_by_bucket.py) and the per-unit tables get one row for
every unit, faction and points value a simulated loadout stands for, each with
that loadout's results and its own points (so value, fair points, faction and
rule tables count the merged units too). units.csv then also has bucket,
loadouts (how many original loadouts the row covers) and is_representative.
Head-to-head tables stay one row per simulated loadout; members.csv lists
which units each simulated loadout stands for.

Usage:
  python scripts/analysis_suite.py results.bin units.txt -o analysis_out
  python scripts/analysis_suite.py h2h.bin units.txt --pairs-csv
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

# Ranking order: win rate, then wounds dealt, then fewest wounds taken, then value.
RANK_KEYS = ["win_rate", "wounds_dealt", "wounds_received", "value_pp"]
RANK_ASC = [False, False, True, False]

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
    rows, both_seats, overflow = [], True, False
    for i in range(count):
        t = struct.unpack_from(AGG_FORMAT, data, 16 + 128 * i)
        (uid, pts, seats, n, wins, losses, draws, gwon, glost,
         wd, wr, mk, ml, obj, _mwo, _mwbo) = t[:16]
        if n == 0:
            continue
        both_seats = both_seats and seats == 2
        br, dog = t[16:28], t[28:32]
        if n > 65535:             # these 16-bit counters have started over
            br, dog = (0,) * 12, (0,) * 4
            overflow = True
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
    table = pd.DataFrame(rows)
    if overflow:
        print("Note: some units have over 65,535 matches, more than the file's cost-bracket and underdog "
              "counters can hold, so those figures are left blank for them.")
    if not both_seats:
        print("Note: this file counts every unit in the first seat only, which moves win rates "
              "by up to 4 points. Run batch_sim -A again to count both seats.")
        table.attrs["matches"] = int(table.matchups.sum())
    return table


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
    sys.exit("Cannot find analyze_results in " + str(REPO / "build") + ". Build the simulator "
             "in this folder ('1. Build & test' in the GUI), or pass --analyzer with the "
             "path to analyze_results(.exe).")


def unit_traits(units_file: Path, traits: str | None, analyzer: str | None,
                out_dir: Path) -> pd.DataFrame:
    path = Path(traits) if traits else out_dir / "unit_traits.tsv"
    if not traits or not path.exists():
        exe = find_analyzer(analyzer)
        run = subprocess.run([str(exe), "unit-traits", str(units_file), str(path)],
                             capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.returncode != 0 or not path.exists():
            sys.exit(f"{exe} could not export unit traits. If it was built before "
                     "Dec 20 2026 it has no unit-traits command: rebuild it "
                     "(GUI: '1. Build & test' > 'Build simulator').\n" + run.stderr[-2000:])
        print(run.stdout.strip())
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


def read_unit_lines(units_file: Path) -> list[tuple[str, list[str]]]:
    """(faction name, loadout lines) groups, for .txt files and the JSON layouts
    of merge_all_factions.py and the reducers ({"factions": [{"name", "units"}]})."""
    content = units_file.read_text(encoding="utf-8-sig")
    if content.lstrip().startswith("{"):
        data = json.loads(content)
        if isinstance(data, dict) and isinstance(data.get("factions"), list):
            return [(f.get("name", ""), [str(u) for u in f.get("units", [])])
                    for f in data["factions"]]
        if isinstance(data, dict) and isinstance(data.get("units"), list):
            return [("", [u for u in data["units"] if isinstance(u, str)])]
    return [("", content.splitlines())]


def read_unit_text(units_file: Path) -> dict[int, dict]:
    """unit_id (position in file) -> unit rules, weapon rules, bucket, file faction."""
    result, uid = {}, 0
    for faction, lines in read_unit_lines(units_file):
        for i, line in enumerate(lines):
            if "[FID:" not in line:
                continue
            result[uid] = parse_unit_text(line, lines[i + 1] if i + 1 < len(lines) else "")
            result[uid]["file_faction"] = faction
            uid += 1
    return result


def parse_unit_text(line: str, weapons: str) -> dict:
    if True:
        parts = line.split("|", 2)
        rules = [rule_name(r) for r in split_rules(parts[2])] if len(parts) > 2 else []
        wrules = set()
        for inner in re.findall(r"\(([^()]*(?:\([^()]*\)[^()]*)*)\)", weapons):
            for r in split_rules(inner):
                name = rule_name(r)
                if name and not re.fullmatch(r"A\d+", name):
                    wrules.add(name)
        bkt = re.search(r"\[BKT:([0-9A-Fa-f]+)\]", line)
        return dict(unit_rules=[r for r in rules if r], weapon_rules=sorted(wrules),
                    bucket=bkt.group(1).upper() if bkt else "")


def read_header(path: Path) -> tuple[int, int, int]:
    with open(path, "rb") as f:
        head = f.read(16)
    if len(head) < 16:
        sys.exit(f"{path}: too short to be a batch_sim results file")
    magic, version, count_a, count_b = struct.unpack("<4I", head)
    if magic != 0x42415453:
        sys.exit(f"{path}: not a batch_sim results file")
    return version, count_a, count_b


# Per-match record layouts (little-endian, as batch_sim writes them).
def pair_dtype(version: int):
    if version == 1:      # CompactMatchResult: u32 a; u32 b:20 winner:2 games_a:2 games_b:2
        return np.dtype([("a", "<u4"), ("packed", "<u4")]), False
    if version == 2:      # ExtendedMatchResult, 24 bytes
        return np.dtype([("a", "<u4"), ("b", "<u4"), ("winner", "u1"), ("ga", "u1"),
                         ("gb", "u1"), ("rounds", "u1"), ("wa", "<u2"), ("wb", "<u2"),
                         ("ka", "u1"), ("kb", "u1"), ("ha", "u1"), ("hb", "u1"),
                         ("end", "u1"), ("endh", "u1"), ("pad", "<u2")]), True
    if version == 3:      # CompactExtendedMatchResult, 16 bytes, see wounds_exact
        return np.dtype([("a", "<u4"), ("b", "<u4"), ("outcome", "u1"), ("rounds", "u1"),
                         ("wa", "u1"), ("wb", "u1"), ("ka", "u1"), ("kb", "u1"),
                         ("holding", "u1"), ("extra", "u1")]), True
    sys.exit(f"Unknown results format version {version}")


def wounds_exact(scaled: np.ndarray, extra: np.ndarray) -> np.ndarray:
    """Wounds in a 16-byte record: wounds / 4, with the remainder in bits 0-1 of extra
    and the part above 1023 in bits 2-3 (both 0 in files from before Dec 2026)."""
    extra = extra.astype(np.int64)
    return ((extra >> 2) & 3) * 1024 + scaled.astype(np.int64) * 4 + (extra & 3)


PAIR_FIELDS = ["n", "win_a", "win_b", "draw", "games_a", "games_b",
               "wounds_a", "wounds_b", "kills_a", "kills_b", "hold_a", "hold_b"]


def read_pairs(path: Path, version: int, unit_ids: np.ndarray, chunk: int = 4_000_000):
    """Sum every match into N x N arrays, indexed [first side, second side]."""
    dtype, has_stats = pair_dtype(version)
    n = len(unit_ids)
    lut = np.full(int(unit_ids.max()) + 2, -1, dtype=np.int64)
    lut[unit_ids] = np.arange(n)
    acc = {k: np.zeros(n * n) for k in PAIR_FIELDS}
    records = unknown = 0
    with open(path, "rb") as f:
        f.seek(16)
        while True:
            rec = np.fromfile(f, dtype=dtype, count=chunk)
            if rec.size == 0:
                break
            records += rec.size
            a = rec["a"].astype(np.int64)
            if version == 1:
                packed = rec["packed"].astype(np.int64)
                b = packed & 0xFFFFF
                winner, ga, gb = (packed >> 20) & 3, (packed >> 22) & 3, (packed >> 24) & 3
            else:
                b = rec["b"].astype(np.int64)
                if version == 2:
                    winner, ga, gb = rec["winner"], rec["ga"], rec["gb"]
                else:
                    o = rec["outcome"].astype(np.int64)
                    winner, ga, gb = o & 3, (o >> 2) & 3, (o >> 4) & 3
            a = np.where(a < len(lut), lut[np.minimum(a, len(lut) - 1)], -1)
            b = np.where(b < len(lut), lut[np.minimum(b, len(lut) - 1)], -1)
            ok = (a >= 0) & (b >= 0)
            unknown += int((~ok).sum())
            key = (a * n + b)[ok]
            add = lambda name, w=None: acc.__setitem__(
                name, acc[name] + np.bincount(key, weights=None if w is None else
                                              np.asarray(w, float)[ok], minlength=n * n))
            add("n")
            add("win_a", winner == 0)
            add("win_b", winner == 1)
            add("draw", winner == 2)
            add("games_a", ga)
            add("games_b", gb)
            if has_stats:
                if version == 3:
                    add("wounds_a", wounds_exact(rec["wa"], rec["extra"]))
                    add("wounds_b", wounds_exact(rec["wb"], rec["extra"] >> 4))
                else:
                    add("wounds_a", rec["wa"])
                    add("wounds_b", rec["wb"])
                add("kills_a", rec["ka"])
                add("kills_b", rec["kb"])
                if version == 3:
                    h = rec["holding"].astype(np.int64)
                    add("hold_a", h & 15)
                    add("hold_b", h >> 4)
                else:
                    add("hold_a", rec["ha"])
                    add("hold_b", rec["hb"])
    if unknown:
        print(f"Warning: {unknown:,} matches name units that are not in the units file")
    print(f"Results: {records:,} matches")
    P = {k: v.reshape(n, n) for k, v in acc.items()}
    P["has_stats"] = has_stats
    return P


def combine_pairs(P) -> dict:
    """Both seatings together, from each unit's point of view; self-matches dropped."""
    def both(x, y):
        m = P[x] + P[y].T
        np.fill_diagonal(m, 0)
        return m
    C = dict(M=both("n", "n"), W=both("win_a", "win_b"), D=both("draw", "draw"),
             GW=both("games_a", "games_b"), GL=both("games_b", "games_a"),
             WD=both("wounds_a", "wounds_b"), WR=both("wounds_b", "wounds_a"),
             KD=both("kills_a", "kills_b"), KL=both("kills_b", "kills_a"),
             H=both("hold_a", "hold_b"))
    C["S"] = C["W"] + 0.5 * C["D"]
    return C


def aggregate_pairs(C: dict, unit_ids: np.ndarray, points: np.ndarray,
                    has_stats: bool) -> pd.DataFrame:
    """Per-unit totals in the same columns read_aggregated gives."""
    M = C["M"]
    m = M.sum(1)
    safe = np.where(m > 0, m, 1)
    pricier = points[None, :] > points[:, None]
    cheaper = points[None, :] < points[:, None]
    stat = (lambda k: C[k].sum(1) / safe) if has_stats else (lambda k: np.full(len(m), np.nan))
    df = pd.DataFrame(dict(
        unit_id=unit_ids, points_bin=points, matchups=m, wins=C["W"].sum(1),
        draws=C["D"].sum(1), games_won=C["GW"].sum(1), games_lost=C["GL"].sum(1),
        wounds_dealt=stat("WD"), wounds_received=stat("WR"), models_killed=stat("KD"),
        models_lost=stat("KL"), objective_rounds=stat("H"),
        underdog_wins=(C["W"] * pricier).sum(1), underdog_matchups=(M * pricier).sum(1),
        overdog_wins=(C["W"] * cheaper).sum(1), overdog_matchups=(M * cheaper).sum(1)))
    df["losses"] = df.matchups - df.wins - df.draws
    opp = np.minimum(points // 100, 5)
    for k, name in enumerate(BRACKETS):
        cols = opp == k
        df[f"vs_{name}_matchups"] = M[:, cols].sum(1)
        df[f"vs_{name}_wins"] = C["W"][:, cols].sum(1)
    return df[df.matchups > 0]


def load(results: Path, units_file: Path, traits: str | None, analyzer: str | None,
         out_dir: Path):
    version, count_a, count_b = read_header(results)
    tr = unit_traits(units_file, traits, analyzer, out_dir)
    pairs = None
    if version == 5:
        res = read_aggregated(results)
    else:
        ranked = tr[tr.ranking_issue.fillna("") == ""]
        ids = ranked.unit_id.to_numpy(np.int64)
        pts = ranked.points.to_numpy(float)
        print(f"Head-to-head results: {count_a} x {count_b} units")
        P = read_pairs(results, version, ids)
        C = combine_pairs(P)
        res = aggregate_pairs(C, ids, pts, P["has_stats"])
        keep = np.isin(ids, res.unit_id.to_numpy())
        C = {k: v[np.ix_(keep, keep)] for k, v in C.items()}
        seat = dict(first_side_wins=float(P["win_a"].sum() - np.trace(P["win_a"])),
                    second_side_wins=float(P["win_b"].sum() - np.trace(P["win_b"])),
                    matches=float(P["n"].sum() - np.trace(P["n"])),
                    per_pairing=float(P["n"].sum() / max((P["n"] > 0).sum(), 1)))
        pairs = dict(C=C, seat=seat, has_stats=P["has_stats"],
                     unit_ids=ids[keep])
    df = tr.merge(res, on="unit_id", how="inner")
    bad = df[df.points != df.points_bin]
    if not bad.empty:
        sys.exit("Points in results and units file disagree (wrong units file?):\n"
                 + bad[["unit_id", "name", "points", "points_bin"]].head().to_string())
    if len(df) != len(res):
        sys.exit(f"Only {len(df)} of {len(res)} result rows matched a unit in {units_file}")
    if pairs is not None:   # keep rows in the same order as the pair arrays
        df = df.set_index("unit_id").loc[pairs["unit_ids"]].reset_index()
    text = read_unit_text(units_file)
    if len(text) != len(tr):
        print(f"Warning: found {len(text)} unit headers in {units_file} but the simulator "
              f"read {len(tr)} units; rule and bucket columns may be misaligned.")
    blank = dict(unit_rules=[], weapon_rules=[], bucket="", file_faction="")
    info = [text.get(u, blank) for u in df.unit_id]
    df["unit_rules"] = [t["unit_rules"] for t in info]
    df["weapon_rules"] = [t["weapon_rules"] for t in info]
    df["bucket"] = [t["bucket"] for t in info]
    file_faction = pd.Series([faction_label(t["file_faction"]) for t in info], index=df.index)
    df["faction"] = df.faction_id.map(FID_TO_FACTION).fillna(
        file_faction.where(file_faction != "")).fillna(df.faction_id)
    df = df.rename(columns={"ai_type": "sim_class"})
    df["win_rate"] = 100 * df.wins / df.matchups
    df["game_win_rate"] = 100 * df.games_won / (df.games_won + df.games_lost).clip(lower=1)
    df["draw_rate"] = 100 * df.draws / df.matchups
    df["tough"] = (df.wounds / df.models).round(1)
    df["has_weapons"] = (df.shooting_damage + df.melee_damage) > 0
    df = df.drop(columns=["points_bin"])
    # Every match is in the rows of both units, unless an old -A file counted one seat.
    df.attrs["matches"] = res.attrs.get("matches", int(df.matchups.sum() // 2))
    return df, pairs


def faction_label(name: str) -> str:
    return re.sub(r"^GF\s*-\s*", "", name or "").strip()


def expand_members(df: pd.DataFrame, members_file: Path, out: Path) -> pd.DataFrame:
    """One row per (unit, faction, points) a simulated loadout stands for.

    The members TSV (docs/reduce_loadouts_by_bucket.py) has one row per original
    loadout: bkt, rep, faction, faction_id, unit, uid, points. Every original
    loadout in a bucket played exactly the representative's games, so it gets
    the representative's results; name, faction and points become its own.
    """
    if (df.bucket == "").all():
        sys.exit("The units file has no [BKT:] tags, so --members cannot be matched. "
                 "Use the reduced file the members list was written with.")
    # Read in pieces and keep only the simulated buckets: the full list has over 10M
    # rows, and after a screening round only a few thousand of its buckets played.
    need = ["bkt", "rep", "faction", "faction_id", "unit", "points"]
    simulated, parts, others = set(df.bucket), [], 0
    for part in pd.read_csv(members_file, sep="\t", dtype=str, keep_default_na=False,
                            quoting=3, chunksize=1_000_000):
        if not set(need) <= set(part.columns):
            sys.exit(f"{members_file}: not a members file (needs columns {need})")
        part["bkt"] = part.bkt.str.upper()
        hit = part.bkt.isin(simulated)
        others += int((~hit).sum())
        parts.append(part.loc[hit, need])
    m = pd.concat(parts) if parts else pd.DataFrame(columns=need)
    m["points"] = pd.to_numeric(m.points, errors="coerce").fillna(0).astype(int)
    m["rep"] = m.rep == "1"
    groups = (m.groupby(["bkt", "faction", "faction_id", "unit", "points"], sort=False)
               .agg(loadouts=("rep", "size"), is_representative=("rep", "any"))
               .reset_index())
    known = set(groups.bkt)
    missing = df[~df.bucket.isin(known)]
    if len(missing):
        sys.exit(f"{len(missing)} simulated loadouts have a bucket that is not in "
                 f"{members_file} (e.g. {missing.name.iloc[0]} [BKT:{missing.bucket.iloc[0]}]). "
                 "Was the members file written with this reduced file?")
    keep = df.drop(columns=["name", "faction_id", "faction", "points"])
    x = keep.merge(groups.rename(columns={"bkt": "bucket", "unit": "name",
                                          "faction": "member_faction"}),
                   on="bucket", how="inner")
    x["faction"] = x.faction_id.map(FID_TO_FACTION).fillna(x.member_faction.map(faction_label))
    x.loc[x.faction == "", "faction"] = x.faction_id
    x = x.drop(columns=["member_faction"])
    groups.rename(columns={"bkt": "bucket"}).merge(
        df[["bucket", "unit_id", "name", "faction", "points"]].rename(columns={
            "name": "simulated_as", "faction": "simulated_faction",
            "points": "simulated_points"}), on="bucket", how="left").astype(
        {"unit_id": "Int64", "simulated_points": "Int64"}).to_csv(out / "members.csv", index=False)
    print(f"Members: {len(df)} simulated loadouts stand for {len(x)} unit/points rows "
          f"({int(groups.loadouts.sum())} original loadouts)"
          + (f"; {others} other loadouts have no results (screened out or excluded "
             "from the run)" if others else ""))
    return x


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

def analyse(df: pd.DataFrame, out: Path, matches: int) -> dict:
    expected, beta = fit_cost_curve(df)
    df["expected_win_rate"] = expected(df.points)
    df["value_pp"] = df.win_rate - df.expected_win_rate
    lo, hi = int(df.points.min()), int(df.points.max())
    df["fair_points"] = np.round(fair_points(df.win_rate.to_numpy(), expected, lo, hi))
    df["points_gap"] = df.fair_points - df.points
    df["tier"] = assign_tiers(df.value_pp)
    df["rank_value"] = df.value_pp.rank(ascending=False, method="min").astype(int)
    df["kill_ratio"] = df.wounds_dealt / df.wounds_received.clip(lower=0.01)
    # Share of its own wounds a unit still has at the end of a matchup, on average.
    df["survival_pct"] = 100 * (1 - df.wounds_received / df.wounds.clip(lower=1)).clip(0, 1)
    # Main ranking: win rate; ties go to more damage dealt, then less damage taken,
    # then value for points.
    order = df.sort_values(RANK_KEYS, ascending=RANK_ASC, na_position="last").index
    df.loc[order, "rank_overall"] = np.arange(1, len(df) + 1)
    df["rank_overall"] = df.rank_overall.astype(int)
    df["rank_in_faction"] = df.groupby("faction").rank_overall.rank(method="first").astype(int)
    df["underdog_win_rate"] = 100 * df.underdog_wins / df.underdog_matchups.where(
        df.underdog_matchups > 0)
    df["overdog_win_rate"] = 100 * df.overdog_wins / df.overdog_matchups.where(
        df.overdog_matchups > 0)
    for name in BRACKETS:
        df[f"win_rate_vs_{name}"] = 100 * df[f"vs_{name}_wins"] / df[
            f"vs_{name}_matchups"].where(df[f"vs_{name}_matchups"] > 0)
    df["own_bracket"] = [BRACKETS[min(int(p) // 100, 5)] for p in df.points]

    # Playstyle: wounds dealt / taken relative to what units of that cost do.
    # The default (8-byte) format has no wound counts, so these stay blank.
    lp = np.log(df.points.to_numpy(float))
    has_combat = bool(df.wounds_dealt.notna().all())
    for col in ("wounds_dealt", "wounds_received"):
        if not has_combat:
            df[f"{col}_vs_cost"] = np.nan
            continue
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
        "Liability (deals less, takes more)") if has_combat else "n/a (no wound data)"

    # ---- units.csv
    rule_text = lambda rs: "; ".join(rs)
    units = df.assign(unit_rules=df.unit_rules.map(rule_text),
                      weapon_rules=df.weapon_rules.map(rule_text))
    unit_cols = [
        "unit_id", "name", "faction", "points", "sim_class", "quality", "defense", "models",
        "wounds", "tough", "max_range", "shooting_damage", "melee_damage", "rank_overall",
        "rank_in_faction", "win_rate", "game_win_rate", "wounds_dealt", "wounds_received",
        "survival_pct", "kill_ratio", "models_killed", "models_lost", "expected_win_rate",
        "value_pp", "rank_value", "tier", "fair_points", "points_gap", "matchups", "draw_rate",
        "objective_rounds", "underdog_win_rate", "underdog_matchups", "overdog_win_rate",
        "overdog_matchups"] + [f"win_rate_vs_{b}" for b in BRACKETS] + [
        "wounds_dealt_vs_cost", "wounds_received_vs_cost", "playstyle", "unit_rules",
        "weapon_rules"] + [c for c in ("bucket", "loadouts", "is_representative")
                           if c in df.columns and "loadouts" in df.columns]
    units[unit_cols].sort_values("rank_overall").round(3).to_csv(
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
        wm, wlo, whi = mean_ci(g.win_rate)
        best = g.loc[g.value_pp.idxmax()]
        worst = g.loc[g.value_pp.idxmin()]
        top = g.sort_values(RANK_KEYS, ascending=RANK_ASC).iloc[0]
        fac.append(dict(
            faction=name, units=len(g), mean_win_rate=wm, win_ci_low=wlo, win_ci_high=whi,
            mean_wounds_dealt=g.wounds_dealt.mean(), mean_wounds_received=g.wounds_received.mean(),
            mean_survival_pct=g.survival_pct.mean(), mean_points=g.points.mean(),
            top_unit=top["name"], top_unit_points=int(top.points), top_unit_win_rate=top.win_rate,
            most_damaging_unit=g.loc[g.wounds_dealt.idxmax()]["name"] if g.wounds_dealt.notna().any() else "",
            mean_value_pp=m, ci_low=lo_ci, ci_high=hi_ci,
            median_value_pp=g.value_pp.median(), share_above_expected=100 * (g.value_pp > 0).mean(),
            s_or_a_tier_units=int(g.tier.isin(["S", "A"]).sum()),
            melee_share=100 * (g.sim_class == "Melee").mean(),
            shooting_share=100 * (g.sim_class == "Shooting").mean(),
            best_unit=best["name"], best_value_pp=best.value_pp,
            worst_unit=worst["name"], worst_value_pp=worst.value_pp))
    factions = pd.DataFrame(fac).sort_values("mean_win_rate", ascending=False)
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
    if has_combat:
        traits += group_effects(df, "playstyle", "Playstyle")
    pd.DataFrame(traits).round(2).to_csv(out / "trait_effects.csv", index=False)

    # ---- rule_effects.csv
    all_rules = pd.Series([("unit", r) for rs in df.unit_rules for r in set(rs)] +
                          [("weapon", r) for rs in df.weapon_rules for r in set(rs)])
    counts = all_rules.value_counts()
    common = [k for k, n in counts.items() if MIN_GROUP <= n <= len(df) - MIN_GROUP]
    dummies = pd.DataFrame({f"{kind}:{r}": (df.unit_rules if kind == "unit" else df.weapon_rules)
                            .map(lambda rs, r=r: r in rs).astype(float) for kind, r in common}, index=df.index)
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
    rules_df = pd.DataFrame(rules, columns=[      # none on a small roster
        "rule", "applies_to", "units", "value_with_pp", "value_without_pp", "raw_difference_pp", "ci_low", "ci_high",
        "adjusted_effect_pp", "adjusted_se", "mean_points_with", "win_rate_with"]).sort_values("adjusted_effect_pp", ascending=False)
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
        "Wounds dealt per match, vs cost": df.wounds_dealt_vs_cost,
        "Wounds taken per match, vs cost": df.wounds_received_vs_cost,
        "Kill ratio (dealt / taken)": np.log(df.kill_ratio.clip(lower=0.01)),
        "Objective rounds per match": df.objective_rounds,
        "Models killed per match": df.models_killed,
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
            for k, v in metrics.items() if np.isfinite(np.asarray(v, float)).all()]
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
    one = lambda d: d.drop_duplicates(["name", "faction"])   # one build per unit in top lists
    cols = ["name", "faction", "points", "win_rate", "wounds_dealt", "wounds_received",
            "survival_pct", "value_pp"]
    ranked = one(df.sort_values(RANK_KEYS, ascending=RANK_ASC))
    summary = dict(
        units=int(len(df)), factions=int(df.faction.nunique()),
        matchups=matches, points_min=lo, points_max=hi,
        draw_rate=float(df.draws.sum() / df.matchups.sum() * 100),
        cost_curve_beta=[float(b) for b in beta],
        points_r2=float(var_rows[0]["r2"]),
        value_sd_pp=float(df.value_pp.std()),
        top_win_rate=ranked.head(10)[cols].round(2).to_dict("records"),
        bottom_win_rate=ranked.tail(10)[cols].round(2).to_dict("records")[::-1],
        most_damage=one(df.sort_values("wounds_dealt", ascending=False)).head(10)[cols].round(2).to_dict("records") if has_combat else [],
        least_damage_taken=one(df[df.win_rate >= 50].sort_values(["wounds_received", "win_rate"], ascending=[True, False])).head(10)[cols].round(2).to_dict("records") if has_combat else [],
        best_survival=one(df.sort_values(["survival_pct", "win_rate"], ascending=False)).head(10)[cols].round(2).to_dict("records") if has_combat else [],
        top_value=one(df.sort_values("value_pp", ascending=False)).head(10)[cols].round(2).to_dict("records"),
        bottom_value=one(df.sort_values("value_pp")).head(10)[cols].round(2).to_dict("records"),
        giant_killers=giant[["name", "faction", "points", "underdog_win_rate", "underdog_matchups"]].round(2).to_dict("records"),
        best_faction=factions.iloc[0][["faction", "mean_win_rate", "mean_value_pp"]].to_dict(),
        worst_faction=factions.iloc[-1][["faction", "mean_win_rate", "mean_value_pp"]].to_dict(),
        best_value_faction=factions.loc[factions.mean_value_pp.idxmax()][["faction", "mean_value_pp"]].to_dict(),
        class_value={k: float(v) for k, v in df.groupby("sim_class").value_pp.mean().items()},
        units_without_weapons=df[~df.has_weapons].name.tolist(),
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    write_markdown(out, summary, factions, pd.DataFrame(var_rows), rules_df,
                   pd.DataFrame(traits), pd.DataFrame(corr))
    return summary


# ----------------------------------------------------------------------------- head to head

def bradley_terry(S: np.ndarray, M: np.ndarray, iters: int = 50) -> np.ndarray:
    """Strengths p with P(i beats j) = p_i / (p_i + p_j). Each unit also gets one
    virtual win and one virtual loss against an average unit, so a unit that won
    or lost everything still gets a finite rating. Newton's method on log p: a few
    steps, where the usual fixed-point iteration needs hundreds."""
    wins = S.sum(1) + 1.0
    share = wins / (M.sum(1) + 2.0)
    t = np.log(share / (1 - share))
    diagonal = np.diag_indices(len(S))
    for _ in range(iters):
        q = 1 / (1 + np.exp(t[None, :] - t[:, None]))
        average = 1 / (1 + np.exp(-t))
        gradient = wins - (M * q).sum(1) - 2 * average
        weight = M * q * (1 - q)
        hessian = -weight
        hessian[diagonal] += weight.sum(1) + 2 * average * (1 - average)
        step = np.linalg.solve(hessian, gradient)
        largest = np.abs(step).max()
        t = t + step * min(1.0, 2.0 / max(largest, 1e-300))
        if largest < 1e-9:
            break
    return np.exp(t - t.mean())


def fit_points_model(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Weighted logistic regression of score share on log points ratio (no intercept:
    equal points means 50%). Features x and x^3. Returns coefficients."""
    X = np.c_[x, x ** 3]
    beta = np.zeros(X.shape[1])
    for _ in range(50):
        mu = 1 / (1 + np.exp(-X @ beta))
        Wt = w * mu * (1 - mu) + 1e-12
        grad = X.T @ (w * (y - mu))
        H = (X * Wt[:, None]).T @ X + 1e-9 * np.eye(X.shape[1])
        step = np.linalg.solve(H, grad)
        beta += step
        if np.abs(step).max() < 1e-10:
            break
    return beta


def grid_table(keys_i: pd.Series, keys_j: pd.Series, S, M, E, label_i: str, label_j: str,
               grid: str) -> pd.DataFrame:
    """Score of group A against group B, and its edge over the points expectation."""
    gi = pd.Categorical(keys_i.astype(str))
    gj = pd.Categorical(keys_j.astype(str))
    Fi = np.eye(len(gi.categories))[gi.codes]
    Fj = np.eye(len(gj.categories))[gj.codes]
    Ms, Ss, Es = Fi.T @ M @ Fj, Fi.T @ S @ Fj, Fi.T @ (M * E) @ Fj
    rows = []
    for a, ca in enumerate(gi.categories):
        for b, cb in enumerate(gj.categories):
            if Ms[a, b] <= 0:
                continue
            rows.append({"grid": grid, label_i: ca, label_j: cb, "matches": int(Ms[a, b]),
                         "score_pct": 100 * Ss[a, b] / Ms[a, b],
                         "expected_pct": 100 * Es[a, b] / Ms[a, b],
                         "edge_pp": 100 * (Ss[a, b] - Es[a, b]) / Ms[a, b]})
    return pd.DataFrame(rows)


def analyse_h2h(df: pd.DataFrame, pairs: dict, out: Path, pairs_csv: bool) -> dict:
    C = pairs["C"]
    M, S = C["M"], C["S"]
    n = len(df)
    names = df.name.to_numpy()
    facs = df.faction.to_numpy()
    pts = df.points.to_numpy(float)
    share = np.divide(S, M, out=np.full_like(S, np.nan), where=M > 0)
    off = ~np.eye(n, dtype=bool) & (M > 0)

    # Expected score from points alone (pairwise logistic on log points ratio).
    lr = np.log(pts[:, None] / pts[None, :])
    beta = fit_points_model(lr[off], share[off], M[off])
    X3 = np.stack([lr, lr ** 3], -1)
    E = 1 / (1 + np.exp(-(X3 @ beta)))
    resid = np.where(off, share - E, np.nan)

    # Bradley-Terry ratings, on an Elo-like scale (400 points = 10:1 odds).
    p = bradley_terry(S, M)
    rating = 1500 + 400 * np.log10(p)
    Ebt = p[:, None] / (p[:, None] + p[None, :])
    lp = np.log(pts)
    b = np.polyfit(lp, rating, 2)
    rating_vs_cost = rating - np.polyval(b, lp)
    competitive = off & (Ebt > 0.1) & (Ebt < 0.9)
    swing = np.sqrt(np.nansum(np.where(competitive, M * (share - Ebt) ** 2, 0), 1)
                    / np.maximum(np.where(competitive, M, 0).sum(1), 1))
    upsets_mask = off & (share > 0.5) & (pts[None, :] >= 1.25 * pts[:, None])
    countered = off & (share < 0.5) & (pts[None, :] <= 0.8 * pts[:, None])

    def pick(i, mask, key, largest=True):
        js = np.where(mask[i])[0]
        if len(js) == 0:
            return "", np.nan, np.nan
        j = js[np.argmax(key[js]) if largest else np.argmin(key[js])]
        return f"{names[j]} ({facs[j]}, {int(pts[j])} pts)", 100 * share[i, j], 100 * E[i, j]

    rows = []
    for i in range(n):
        gk, gk_s, _ = pick(i, upsets_mask, pts)
        cc, cc_s, _ = pick(i, countered, pts, largest=False)
        bm, bm_s, bm_e = pick(i, off, np.nan_to_num(resid[i], nan=-9))
        wm, wm_s, wm_e = pick(i, off, np.nan_to_num(resid[i], nan=9), largest=False)
        rows.append(dict(
            unit_id=df.unit_id.iloc[i], name=names[i], faction=facs[i], points=int(pts[i]),
            sim_class=df.sim_class.iloc[i], win_rate=df.win_rate.iloc[i],
            bt_rating=rating[i], rating_vs_cost=rating_vs_cost[i],
            wins_over_pricier=int(upsets_mask[i].sum()), best_giant_kill=gk,
            best_giant_kill_score=gk_s, cheaper_counters=int(countered[i].sum()),
            cheapest_counter=cc, cheapest_counter_score=cc_s,
            best_matchup=bm, best_matchup_score=bm_s, best_matchup_expected=bm_e,
            worst_matchup=wm, worst_matchup_score=wm_s, worst_matchup_expected=wm_e,
            swinginess=100 * swing[i]))
    units = pd.DataFrame(rows)
    units.insert(7, "bt_rank", units.bt_rating.rank(ascending=False, method="min").astype(int))
    units.sort_values("bt_rating", ascending=False).round(2).to_csv(out / "h2h_units.csv", index=False)

    # Group grids.
    fac_grid = grid_table(df.faction, df.faction, S, M, E, "faction", "opponent_faction", "faction")
    fac_grid.round(2).to_csv(out / "h2h_factions.csv", index=False)
    dband = df.defense.map(lambda d: f"Defense {d}+")
    rband = band(df.max_range, [-1, 0, 12, 18, 24, 99], ["no guns", "<=12in", "13-18in", "19-24in", "25in+"])
    grids = pd.concat([
        grid_table(df.sim_class, df.sim_class, S, M, E, "group", "opponent_group", "class vs class"),
        grid_table(df.sim_class, dband, S, M, E, "group", "opponent_group", "class vs Defense"),
        grid_table(rband, rband, S, M, E, "group", "opponent_group", "range vs range"),
        grid_table(df.quality.map(lambda q: f"Quality {q}+"), dband, S, M, E, "group",
                   "opponent_group", "Quality vs Defense"),
    ])
    grids.round(2).to_csv(out / "h2h_classes.csv", index=False)

    # Upsets: wins over opponents at least 1.5x the price.
    ii, jj = np.where(off & (share > 0.5) & (pts[None, :] >= 1.5 * pts[:, None]))
    ups = pd.DataFrame(dict(winner=names[ii], winner_faction=facs[ii], winner_points=pts[ii].astype(int),
                            loser=names[jj], loser_faction=facs[jj], loser_points=pts[jj].astype(int),
                            points_ratio=pts[jj] / pts[ii], winner_score_pct=100 * share[ii, jj],
                            expected_pct=100 * E[ii, jj], matches=M[ii, jj].astype(int)))
    ups = ups.sort_values(["points_ratio", "winner_score_pct"], ascending=False)
    ups.head(500).round(2).to_csv(out / "h2h_upsets.csv", index=False)

    # Rock-paper-scissors: strong wins (75%+) among units within 20% of each other's points.
    close = (pts[None, :] <= 1.2 * pts[:, None]) & (pts[None, :] >= pts[:, None] / 1.2)
    def wins_at(threshold):   # A[i, j]: i beats j; T[i, k]: loops i > j > k > i
        A = off & close & (share >= threshold)
        f = A.astype(np.float32)   # float matmul is hundreds of times faster than integer
        return A, (f @ f) * f.T
    A, T = wins_at(0.75)
    n_cycles = int(T.sum(dtype=np.float64) // 3)
    # Only the 300 strongest loops are listed. Thousands of units have millions of
    # loops, so list them from the highest score that still gives 300.
    if n_cycles > 5000:
        for threshold in (1.0, 0.95, 0.9, 0.85, 0.8):
            A2, T2 = wins_at(threshold)
            if T2.sum(dtype=np.float64) >= 3 * 300:
                A, T = A2, T2
                break
    seen, cyc = set(), []
    starts = np.argwhere(T > 0)
    if len(starts) > 20000:   # spread over all units, not just the first ones
        starts = np.random.default_rng(0).permutation(starts)
    for i, k in starts:
        if len(cyc) >= 20000:
            break
        for j in np.where(A[i] & A[:, k])[0]:
            key = tuple(sorted((int(i), int(j), int(k))))
            if key in seen:
                continue
            seen.add(key)
            margin = min(share[i, j], share[j, k], share[k, i])
            cyc.append(dict(unit_1=f"{names[i]} ({facs[i]}, {int(pts[i])})",
                            unit_2=f"{names[j]} ({facs[j]}, {int(pts[j])})",
                            unit_3=f"{names[k]} ({facs[k]}, {int(pts[k])})",
                            score_1_vs_2=100 * share[i, j], score_2_vs_3=100 * share[j, k],
                            score_3_vs_1=100 * share[k, i], weakest_link=100 * margin))
    cycles = pd.DataFrame(cyc, columns=["unit_1", "unit_2", "unit_3", "score_1_vs_2",
                                        "score_2_vs_3", "score_3_vs_1", "weakest_link"])
    cycles.sort_values("weakest_link", ascending=False).head(300).round(1).to_csv(
        out / "h2h_cycles.csv", index=False)

    # Which trait differences win matchups, after points (pairs within 1.5x of each other).
    sel = np.triu(off, 1) & (np.abs(lr) <= np.log(1.5))
    ii, jj = np.where(sel)
    wts = M[ii, jj]
    y = 100 * resid[ii, jj]
    feats = {
        "Quality better by 1 (lower number)": df.quality.to_numpy(float) * -1,
        "Defense better by 1 (lower number)": df.defense.to_numpy(float) * -1,
        "Wounds x2": np.log2(df.wounds.to_numpy(float)),
        "Shooting damage x2": np.log2(1 + df.shooting_damage.to_numpy(float)),
        "Melee damage x2": np.log2(1 + df.melee_damage.to_numpy(float)),
        "Longest gun +12in": df.max_range.to_numpy(float) / 12,
        "Models x2": np.log2(df.models.to_numpy(float)),
    }
    Xd = np.stack([v[ii] - v[jj] for v in feats.values()], 1)
    sw = np.sqrt(wts)
    coef, *_ = np.linalg.lstsq(Xd * sw[:, None], y * sw, rcond=None)
    res_ = (y - Xd @ coef)
    sigma2 = (wts * res_ ** 2).sum() / max(wts.sum() - len(coef), 1)
    cov = sigma2 * np.linalg.pinv((Xd * wts[:, None]).T @ Xd)
    traits = pd.DataFrame(dict(trait_difference=list(feats), effect_pp=coef,
                               se_pp=np.sqrt(np.diag(cov)), pairs=len(ii)))
    traits.round(3).to_csv(out / "h2h_traits.csv", index=False)

    if pairs_csv:
        ii, jj = np.where(np.triu(off, 1))
        pd.DataFrame(dict(unit=names[ii], unit_points=pts[ii].astype(int), opponent=names[jj],
                          opponent_points=pts[jj].astype(int), matches=M[ii, jj].astype(int),
                          score_pct=100 * share[ii, jj], expected_pct=100 * E[ii, jj])
                     ).round(2).to_csv(out / "h2h_pairs.csv", index=False)

    seat = pairs["seat"]
    fac_edge = (fac_grid[fac_grid.faction != fac_grid.opponent_faction]
                .sort_values("edge_pp"))
    big = fac_edge[fac_edge.matches >= fac_edge.matches.median()]
    summary = dict(
        matches_per_pairing=seat["per_pairing"],
        first_side_win_pct=100 * seat["first_side_wins"] / max(seat["matches"], 1),
        second_side_win_pct=100 * seat["second_side_wins"] / max(seat["matches"], 1),
        points_model=[float(v) for v in beta],
        upset_rate_pct=float(100 * (share[off & (E < 0.5)] > 0.5).mean()),
        rps_cycles=n_cycles,
        top_rated=units.nlargest(10, "bt_rating")[["name", "faction", "points", "bt_rating"]].round(1).to_dict("records"),
        best_for_cost=units.nlargest(10, "rating_vs_cost")[["name", "faction", "points", "rating_vs_cost"]].round(1).to_dict("records"),
        most_swingy=units.nlargest(10, "swinginess")[["name", "faction", "points", "swinginess"]].round(1).to_dict("records"),
        best_faction_matchups=big.tail(10)[["faction", "opponent_faction", "edge_pp"]].round(1).to_dict("records")[::-1],
        worst_faction_matchups=big.head(10)[["faction", "opponent_faction", "edge_pp"]].round(1).to_dict("records"),
        class_grid=grids[grids.grid == "class vs class"][["group", "opponent_group", "edge_pp"]].round(1).to_dict("records"),
        trait_effects=traits[["trait_difference", "effect_pp", "se_pp"]].round(2).to_dict("records"),
    )
    lines = ["", "## Head to head", "",
             f"{summary['matches_per_pairing']:.1f} matches per ordered pairing. First side wins "
             f"{summary['first_side_win_pct']:.1f}%, second side {summary['second_side_win_pct']:.1f}%.",
             f"Cheaper unit beats the pricier one in {summary['upset_rate_pct']:.1f}% of pairings. "
             f"{n_cycles:,} rock-paper-scissors loops among units within 20% of each other's points.",
             "", "### Highest Bradley-Terry rating", ""]
    lines += [f"- {u['name']} ({u['faction']}, {u['points']} pts): {u['bt_rating']:.0f}" for u in summary["top_rated"]]
    lines += ["", "### Highest rating for the points", ""]
    lines += [f"- {u['name']} ({u['faction']}, {u['points']} pts): {u['rating_vs_cost']:+.0f}" for u in summary["best_for_cost"]]
    lines += ["", "### Class vs class (edge over the points expectation, pp)", ""]
    lines += [f"- {r['group']} vs {r['opponent_group']}: {r['edge_pp']:+.1f}" for r in summary["class_grid"]]
    lines += ["", "### Trait differences in a matchup (pp, points-adjusted)", ""]
    lines += [f"- {r['trait_difference']}: {r['effect_pp']:+.2f} (SE {r['se_pp']:.2f})" for r in summary["trait_effects"]]
    with open(out / "summary.md", "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return summary


def write_markdown(out: Path, s: dict, factions, variance, rules, traits, corr) -> None:
    def unit_line(u, extra=""):
        dmg = (f", deals {u['wounds_dealt']:.1f} and takes {u['wounds_received']:.1f} wounds a game"
               if u.get("wounds_dealt") == u.get("wounds_dealt") and u.get("wounds_dealt") is not None else "")
        return f"- {u['name']} ({u['faction']}, {u['points']} pts): {u['win_rate']:.1f}% wins{dmg}{extra}"
    lines = ["# Battle analysis", "",
             f"{s['units']} units from {s['factions']} factions, every unit against every "
             f"unit ({s['matchups']:,} matches, best of 3). Draw rate {s['draw_rate']:.2f}%.", "",
             "Units are ranked by win rate; ties go to the one that deals more damage, then the "
             "one that takes less. Value for points is further down, as supporting analysis.", "",
             "## Highest win rate", ""]
    lines += [unit_line(u) for u in s["top_win_rate"]]
    if s.get("most_damage"):
        lines += ["", "## Most damage dealt (wounds per game)", ""]
        lines += [unit_line(u) for u in s["most_damage"]]
        lines += ["", "## Hardest to hurt (fewest wounds taken per game, units winning at least half)", ""]
        lines += [unit_line(u) for u in s["least_damage_taken"]]
        lines += ["", "## Best survival (share of own wounds left at the end)", ""]
        lines += [unit_line(u, f", keeps {u['survival_pct']:.0f}% of its wounds") for u in s["best_survival"]]
    lines += ["", "## Lowest win rate", ""]
    lines += [unit_line(u) for u in s["bottom_win_rate"]]
    lines += ["", "## Factions (mean win rate)", ""]
    lines += [f"{int(r['rank'])}. {r.faction}: {r.mean_win_rate:.1f}% wins, avg {r.mean_points:.0f} pts"
              + (f", deals {r.mean_wounds_dealt:.1f} / takes {r.mean_wounds_received:.1f} wounds"
                 if r.mean_wounds_dealt == r.mean_wounds_dealt else "")
              + f" (value {r.mean_value_pp:+.1f} pp, {int(r.units)} units)"
              for _, r in factions.iterrows()]
    lines += ["", "Faction win rates depend on how many expensive units a faction has; "
              "value for points below allows for that.", "",
              "## Supporting: value for points", "",
              f"Points alone explain {100*s['points_r2']:.0f}% of the spread in win rate. "
              f"'Value' is a unit's win rate minus what the cost curve expects for its points "
              f"(SD {s['value_sd_pp']:.1f} pp).", "", "### Best value", ""]
    lines += [unit_line(u, f", {u['value_pp']:+.1f} pp") for u in s["top_value"]]
    lines += ["", "### Worst value", ""]
    lines += [unit_line(u, f", {u['value_pp']:+.1f} pp") for u in s["bottom_value"]]
    fv = factions.sort_values("mean_value_pp", ascending=False)
    lines += ["", "### Factions by value (pp)", ""]
    lines += [f"- {r.faction}: {r.mean_value_pp:+.1f} (95% CI {r.ci_low:+.1f} to {r.ci_high:+.1f})"
              for _, r in fv.iterrows()]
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
    ap.add_argument("results", help="results file from batch_sim (-A, default, -E or -e)")
    ap.add_argument("units", help="units file the run used")
    ap.add_argument("-o", "--out", default="analysis_out", help="output folder")
    ap.add_argument("--traits", help="unit traits TSV (skips running analyze_results)")
    ap.add_argument("--analyzer", help="path to analyze_results")
    ap.add_argument("--pairs-csv", action="store_true",
                    help="also write h2h_pairs.csv, one row per pairing (large)")
    ap.add_argument("--members", help="<reduced>.members.tsv from reduce_loadouts_by_bucket.py: "
                    "give every merged unit, faction and points value its loadout's results")
    args = ap.parse_args()
    global np, pd
    try:
        import numpy as np
        import pandas as pd
    except ImportError:
        sys.exit("analysis_suite.py needs numpy and pandas: pip install numpy pandas")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    df, pairs = load(Path(args.results), Path(args.units), args.traits, args.analyzer, out)
    per_unit = expand_members(df, Path(args.members), out) if args.members else df
    s = analyse(per_unit, out, df.attrs["matches"])
    if pairs is not None:
        s["head_to_head"] = analyse_h2h(df, pairs, out, args.pairs_csv)
        (out / "summary.json").write_text(json.dumps(s, indent=2, default=float))
    print(f"Wrote {len(list(out.glob('*.csv')))} tables, summary.md and summary.json to {out}")
    top = s["top_win_rate"][0]
    print(f"Top unit {top['name']} ({top['faction']}, {top['win_rate']:.1f}% wins); highest faction "
          f"win rate {s['best_faction']['faction']}. Points explain {100*s['points_r2']:.0f}% of win rate.")


if __name__ == "__main__":
    main()
