"""Check inventory integrity separately from behavioral scenario results."""
import csv
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parents[1]

def rows(path):
    with (root / path).open(encoding="utf-8", newline="") as data:
        return list(csv.DictReader(data, delimiter="\t"))

legacy = rows("rules/legacy_scope.tsv")
army = rows("rules/army_361.tsv")
if Counter((r["book"], r["name"]) for r in legacy) != Counter(
        (r["book"], r["name"]) for r in army if r["kind"] == "Legacy"):
    raise ValueError("Legacy placement mismatch")
if any(not r["disposition"] for r in legacy):
    raise ValueError("Unclassified legacy rule")
inventory = rows("tests/p2_inventory.tsv")
if Counter(r["item"] for r in inventory) != dict(B47=1,B48=292,B49=50,B50=28,B51=2):
    raise ValueError("Backlog inventory changed")
tests = (root / "src/test_p2.cpp").read_text()
for r in inventory:
    if r["item"] != "B48" and r["source"] not in tests:
        raise ValueError("Missing scenario reference " + r["source"])
print("P2 inventory checked", len(inventory), "rows and", len(legacy), "legacy placements")
