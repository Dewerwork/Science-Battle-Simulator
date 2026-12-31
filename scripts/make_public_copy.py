#!/usr/bin/env python3
"""Make the public copy of this repository, without One Page Rules' material.

Clones this repository's main branch into a new folder and rewrites the clone's history:

  * REMOVE: files that hold OPR's book, rule texts or full unit data, or stale results,
    leave every commit.
  * RESTORE: files whose older versions quoted OPR's texts leave every commit too, and the
    cleaned version of today comes back in one last commit. So old commits don't build.
  * Windows user names in paths and links to private Claude sessions are taken out.

This repository is only read. Nothing is uploaded: check the new folder, then push it to
a new, empty repository yourself.

    pip install git-filter-repo
    python scripts/make_public_copy.py ../battle-simulator-public
    python scripts/make_public_copy.py OUT --keep-unit-data    # only if OPR allows it
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REMOVE = [
    # OPR's book and texts
    "docs/GF - Alien Hives 3.5.1.pdf", "Faction Specific Army Rules.xlsx", "Army PDFs", "Army List PDF",
    "docs/special_rules_supergrouping.csv", "docs/special_rules_review_matrix.xlsx",
    "docs/Special_rules_remaining_list_1.10.2026.csv", "docs/Spells_description_Classification.csv",
    # Stale or broken results and run leftovers
    "results", "checkpoint.bin", "p0-batch.bin", "p0-batch.bin.ruleset", "p0-checkpoint.bin",
    "p0-resume.bin", "p0-resume.bin.ruleset", "p0-sampling.bin", "p0-sampling.bin.ruleset",
    # Only makes sense here
    "scripts/make_public_copy.py",
]
# Whole books or long lists of OPR's unit profiles
UNIT_DATA = [
    "web/army-builder/data", "docs/parsed_output", "docs/MERGED_ALL_TXT.txt", "docs/MERGED_ALL_TXT.bucket_reduced.txt",
    "docs/Hive_Lord.raw_loadouts.json", "docs/GF_-_Titan_Lords_3.5.1_units.json",
    "docs/GF_-_Battle_Brothers_3.5.1_units.json", "docs/GF_-_Alien_Hives_3.5.1_units.json",
    "docs/Wolf_Prime_Brothers.final.merged.txt", "docs/Vassal_Micro-Titan.final.txt", "docs/Hive_Burrower.final.txt",
    "docs/Carnivo-Rex.final.txt", "docs/Assault_Grunts.final.txt", "docs/Blessed_Sisters.final.merged.txt",
    "docs/Blessed_Sisters_pipeline.final.merged.txt", "docs/Weapon format validation results.csv",
    "docs/special_rules_match_results.csv",
    "docs/++ Alien Hives (v3.5.1) [GF 27445pt.txt", "docs/++ Alien Hives (v3.5.1) Example Valid Units.txt",
    # Read docs/parsed_output, and no test runs them
    "scripts/test_a0_fix.py", "scripts/test_a0_fix_edge_cases.py", "scripts/test_a0_fix_extended.py",
]
RESTORE = [
    "docs/special_rules_buckets.xlsx", "src/core/spells_361.inc", "tests/rule_scenarios/scenarios.py",
    "tests/p2_inventory.tsv", "tests/data/army_forge",
]


def git(*args: str, cwd: Path, **kw) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True, capture_output=True, **kw).stdout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("output", type=Path, help="New folder for the copy")
    ap.add_argument("--branch", default="main", help="Branch to copy (default: main)")
    ap.add_argument("--keep-unit-data", action="store_true", help="Keep the files with OPR's unit profiles")
    args = ap.parse_args()
    out = args.output.resolve()
    if out.exists():
        sys.exit(f"{out} already exists")
    if not shutil.which("git-filter-repo"):
        sys.exit("git-filter-repo is missing: pip install git-filter-repo")
    if git("rev-parse", "--is-shallow-repository", cwd=ROOT).strip() == "true":
        sys.exit("This clone lacks the older commits. Run: git fetch --unshallow")

    subprocess.run(["git", "clone", "--quiet", "--no-local", "--no-tags", "--single-branch",
                    "--branch", args.branch, str(ROOT), str(out)], check=True)
    keep = out.parent / (out.name + ".restore")
    if keep.exists():
        sys.exit(f"{keep} already exists")
    for p in RESTORE:
        src, dst = out / p, keep / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst) if src.is_dir() else shutil.copy2(src, dst)

    gone = REMOVE + ([] if args.keep_unit_data else UNIT_DATA)
    rules = out.parent / (out.name + ".replace.txt")
    rules.write_text("regex:(?i)(C:[\\\\/]+Users[\\\\/]+)(?!user\\b)[A-Za-z0-9_.-]+==>\\1user\n", encoding="utf-8")
    cmd = ["git-filter-repo", "--force", "--quiet", "--invert-paths", "--replace-text", str(rules),
           "--message-callback",
           r"return re.sub(rb'(?m)^(Claude-Session: |)https://claude\.ai/\S*[ \t]*\n?', b'', message)"]
    for p in gone + RESTORE:
        cmd += ["--path", p]
    subprocess.run(cmd, cwd=out, check=True)

    for p in RESTORE:
        src, dst = keep / p, out / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst) if src.is_dir() else shutil.copy2(src, dst)
    git("add", "-A", cwd=out)
    author = git("log", "-1", "--format=%an <%ae>", args.branch, cwd=ROOT).strip()
    name, mail = re.fullmatch(r"(.*) <(.*)>", author).groups()
    git("-c", f"user.name={name}", "-c", f"user.email={mail}", "commit", "-q", "-m",
        "Add the files whose older versions quoted One Page Rules' texts", cwd=out)
    shutil.rmtree(keep)
    rules.unlink()

    # Check it
    seen = {l.partition(" ")[2] for l in git("rev-list", "--objects", "--all", cwd=out).splitlines()}
    left = [p for p in gone if any(s == p or s.startswith(p + "/") for s in seen)]
    for p in RESTORE:
        if git("log", "--oneline", "--", p, cwd=out).count("\n") != 1:
            left.append(p + " (old versions)")
    if left:
        sys.exit("Still in the copy's history: " + ", ".join(left))
    print(f"{out}: {git('rev-list', '--count', 'HEAD', cwd=out).strip()} commits, "
          f"{len(gone)} files or folders left out. Nothing was uploaded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
