"""Check the pinned Army Forge data and C++ parser dispositions. No network required."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
def read(path):
    return (root / path).read_text(encoding="utf-8")

def require(condition, message):
    if not condition:
        raise ValueError(message)

army = read("rules/army_361.tsv")
spells = read("src/core/spells_361.inc")
digest = hashlib.sha256((army + spells).encode()).hexdigest()
require("catalog sha256 " + digest in read("include/core/ruleset.hpp"), "Stale catalog revision")
parser = read("include/parser/unit_parser.hpp")
keys = set(re.findall(r'\{"([^"]+)",\s*RuleId::\w+', parser))
rows = list(csv.DictReader(army.splitlines(), delimiter="\t"))
current = [r for r in rows if r['kind'] != 'Legacy']
require(len(rows)-len(current) == 284 and len(current) == 1270, "Inventory size changed")
require(len({r["id"] for r in current}) == 515, "Definition coverage changed")
require(len({r["book"] for r in current}) == 48, "Book coverage changed")
expected = Counter()
for r in rows:
    name = r["name"]
    key = re.sub(r'\s*\((x|\d+)\)$', '', name.lower())
    if r["kind"] == "Legacy":
        disposition = "reference-only"
    elif r["kind"] == "Spell":
        disposition = "spell"
        expected[r["book"], name] += 1
    elif key in ("spawn","split"):
        disposition = "excluded-multi-unit"
    elif key in keys:
        disposition = "parser-key"
    else:
        disposition = "excluded-unmapped"
    require(r["disposition"] == disposition, str(r))

actual = Counter()
for line in spells.splitlines():
    # Each line is an aggregate initializer. Decode escaped strings as JSON.
    raw = re.sub(r', RuleId::(\w+),', r', "\1",', line.strip()[1:-2])
    book, name, cost, distance, hits, ap, blast, deadly, grant, text = json.loads('[' + raw + ']')
    actual[book, f"{name} ({cost})"] += 1
    for pattern, value in [(r'(\d+)"', distance), (r'(\d+) hits?\b', hits),
                           (r'AP\((\d+)\)', ap), (r'Blast\((\d+)\)', blast),
                           (r'Deadly\((\d+)\)', deadly)]:
        match = re.search(pattern, text)
        require(value == (int(match[1]) if match else 0), f"{book} / {name} / {pattern}")
    require("enemy" in text or "friendly" in text, f"Missing target for {name}")
require(expected == actual and sum(actual.values()) == 288, "Spell placements differ")
print("Catalog verified", Counter(r["disposition"] for r in rows))
