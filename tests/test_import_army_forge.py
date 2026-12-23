"""Tests for scripts/import_army_forge.py against pinned Army Forge samples. No network."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import import_army_forge as af  # noqa: E402

DATA = ROOT / "tests" / "data" / "army_forge"


def load(name):
    with open(DATA / name, encoding="utf-8") as f:
        return af.convert_book(json.load(f))


def unit(book, name):
    return next(u for u in book["units"] if u["name"] == name)


def group(u, header):
    return next(g for g in u["upgrade_groups"] if g["header"] == header)


def option(g, prefix):
    return next(o for o in g["options"] if o["text"].startswith(prefix))


class ConvertBookTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hdf = load("human_defense_force_sample.json")
        cls.bb = load("battle_brothers_sample.json")
        cls.ah = load("alien_hives_sample.json")

    def test_book_metadata(self):
        self.assertEqual(self.hdf["faction"], "Human Defense Force")
        self.assertEqual(self.hdf["version"], "3.6.1")
        self.assertEqual(self.hdf["total_units"], 4)
        self.assertEqual(af.output_filename(self.hdf), "GF_-_Human_Defense_Force_3.6.1_units.json")

    def test_hero_stats_and_weapons(self):
        u = unit(self.hdf, "Company Leader")
        self.assertEqual((u["size"], u["quality"], u["defense"], u["base_points"], u["tough"]),
                         (1, 4, 5, 45, 3))
        self.assertEqual(u["special_rules"], ["Hero", "Tough(3)", "Hold the Line"])
        self.assertEqual(u["weapons"], [
            {"name": "Pistol", "count": 1, "range": 12, "attacks": 1, "ap": None,
             "special_rules": ["Assault"]},
            {"name": "Hand Weapon", "count": 1, "range": None, "attacks": 3, "ap": None,
             "special_rules": []},
        ])

    def test_multi_model_weapon_counts(self):
        u = unit(self.hdf, "Infantry Squad")
        self.assertEqual(u["size"], 10)
        self.assertEqual(u["tough"], None)
        self.assertEqual([(w["name"], w["count"]) for w in u["weapons"]],
                         [("Battle Rifle", 10), ("Strike", 10)])

    def test_gear_keeps_items_whole(self):
        for book in (self.hdf, self.bb, self.ah):
            for u in book["units"]:
                self.assertEqual({w["name"] for g in u["gear"] for w in g["weapons"]},
                                 {w["name"] for w in u["weapons"]}, u["name"])
                for o in (o for g in u["upgrade_groups"] for o in g["options"]):
                    self.assertEqual(sum(g["count"] * w["count"] for g in o["gear"] for w in g["weapons"]),
                                     sum(w["count"] for w in o["weapons"]), o["text"])
        bike = [g for u in self.bb["units"] for gr in u["upgrade_groups"] for o in gr["options"]
                for g in o["gear"] if g["name"] == "Combat Bike"][0]
        self.assertEqual(bike["kind"], "item")
        self.assertIn("Tough(3)", bike["rules"])
        self.assertTrue(bike["weapons"])

    def test_ap_is_split_from_rules(self):
        g = group(unit(self.hdf, "Company Leader"), "Replace Pistol and Hand Weapon")
        o = option(g, "Sniper Rifle")
        self.assertEqual(o["weapons"][0], {"name": "Sniper Rifle", "count": 1, "range": 30,
                                           "attacks": 1, "ap": 1,
                                           "special_rules": ["Reliable", "Takedown"]})

    def test_replace_group_keeps_structure(self):
        g = group(unit(self.hdf, "Company Leader"), "Replace Pistol and Hand Weapon")
        self.assertEqual(g["variant"], "replace")
        self.assertEqual(g["targets"], ["Pistol", "Hand Weapon"])
        o = option(g, "Burst Battle Rifle")
        self.assertEqual(o["cost"], 5)
        self.assertEqual([w["name"] for w in o["weapons"]], ["Burst Battle Rifle", "Hand Weapon"])

        g = group(unit(self.hdf, "Infantry Squad"), "Replace up to two Battle Rifles")
        self.assertEqual(g["affects"], {"type": "up to", "value": 2})
        g = group(unit(self.hdf, "Combat Bikers"), "Replace all Battle Rifles and Strikes")
        self.assertEqual(g["affects"], {"type": "all"})
        self.assertEqual(g["targets"], ["Battle Rifles", "Strikes"])

    def test_costs_are_per_unit(self):
        # The Combat Bike option is shared between heroes but priced per unit.
        g = group(unit(self.bb, "Master Brother"), "Upgrade with one")
        self.assertEqual(g["select"], {"type": "exactly", "value": 1})
        self.assertEqual(option(g, "Combat Bike")["cost"], 95)

    def test_item_gains_split_into_weapons_and_rules(self):
        o = option(group(unit(self.bb, "Master Brother"), "Upgrade with one"), "Combat Bike")
        self.assertEqual(o["rules_granted"], ["Fast", "Tough(3)"])
        self.assertEqual(o["weapons"], [{"name": "Heavy Bike-Rifle", "count": 1, "range": 18,
                                         "attacks": 3, "ap": 1, "special_rules": []}])

    def test_rule_only_upgrade(self):
        g = group(unit(self.hdf, "Company Leader"), "Upgrade with one")
        o = option(g, "Camo Gear")
        self.assertEqual(o["text"], "Camo Gear (Stealth)")
        self.assertEqual(o["weapons"], [])
        self.assertEqual(o["rules_granted"], ["Stealth"])
        # An item can also carry a weapon.
        o = option(g, "Demo Charge")
        self.assertEqual(o["rules_granted"], [])
        self.assertEqual(o["weapons"][0]["ap"], 4)

    def test_base_item_rules_are_added(self):
        u = unit(self.hdf, "OGRE Robots")
        self.assertEqual(u["items"], ["Combat Shield"])
        self.assertIn("Defense(3)", u["special_rules"])

    def test_ratings_from_base_items_add_up(self):
        rules = ["Hero", "Tough(3)", "Defense(4)"]
        for r in ("Tough(3)", "Hero", "Caster(1)", "Defense(3)"):
            af.add_rule(rules, r)
        self.assertEqual(rules, ["Hero", "Tough(6)", "Defense(4)", "Caster(1)", "Defense(3)"])

    def test_upgrade_all_models(self):
        g = group(unit(self.ah, "Hive Warriors"), "Upgrade all models with one")
        self.assertEqual(g["variant"], "upgrade")
        self.assertEqual(g["affects"], {"type": "all"})
        self.assertEqual(option(g, "Wings")["rules_granted"], ["Flying"])

    def test_cli_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc = af.main(["--from-file", str(DATA / "human_defense_force_sample.json"), "-o", tmp])
            self.assertEqual(rc, 0)
            out = Path(tmp) / "GF_-_Human_Defense_Force_3.6.1_units.json"
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["total_units"], 4)

    def test_default_loadouts_keep_faction_names(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            for sample in ("human_defense_force_sample.json", "alien_hives_sample.json"):
                self.assertEqual(af.main(["--from-file", str(DATA / sample), "-o", tmp]), 0)
            out = Path(tmp) / "defaults.json"
            subprocess.run([sys.executable, str(ROOT / "scripts" / "extract_base_units.py"),
                            "--input-dir", tmp, "-o", str(out)],
                           check=True, capture_output=True)
            factions = json.loads(out.read_text(encoding="utf-8"))["factions"]
            self.assertEqual([f["name"] for f in factions], ["Alien Hives", "Human Defense Force"])
            hdf = factions[1]["units"]
            headers = [line for line in hdf if "pts |" in line]
            self.assertEqual(len(headers), 4)
            # Two lines per unit plus a blank separator, header then weapons.
            self.assertEqual(len(hdf), 3 * len(headers))


if __name__ == "__main__":
    unittest.main()
