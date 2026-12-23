// End-to-end check of Army Forge data through the loadout pipeline and unit parser.
//
// Usage: test_army_forge_pipeline <dir with *_units.json from import_army_forge.py>
//
// Run by tests/check_army_forge_pipeline.py, which converts the pinned samples in
// tests/data/army_forge first. Checks that structured upgrade groups expand into the
// loadouts the army book allows, then that every generated loadout parses cleanly.

#include "pipeline/legal_loadouts.hpp"
#include "pipeline/opr_pipeline.hpp"
#include "parser/unit_parser.hpp"
#include "core/faction_rules.hpp"
#include "core/spell_registry.hpp"

#include <algorithm>
#include <filesystem>
#include <iostream>
#include <map>
#include <set>
#include <string>
#include <vector>

using namespace battle;
using namespace battle::pipeline;
namespace fs = std::filesystem;

static int failures = 0;

#define CHECK(cond, msg)                                                   \
    do {                                                                   \
        if (!(cond)) {                                                     \
            std::cerr << "FAIL: " << msg << " (" #cond ")\n";              \
            ++failures;                                                    \
        }                                                                  \
    } while (0)

// weapon name (lowercase) -> total count, keyed with attacks to tell
// "hand weapon (A3)" from "hand weapon (A1)".
using Gear = std::map<std::string, int>;

static Gear gear_of(const RawLoadout& l) {
    Gear g;
    for (const auto& w : l.weapons) {
        g[w.name + "/A" + std::to_string(w.attacks)] += w.count;
    }
    return g;
}

static bool has_rule(const RawLoadout& l, const std::string& r) {
    return std::find(l.rules.begin(), l.rules.end(), r) != l.rules.end();
}

static const UnitData& find_unit(const std::vector<UnitData>& units, const std::string& name) {
    for (const auto& u : units) {
        if (u.name == name) return u;
    }
    std::cerr << "FATAL: unit not found: " << name << "\n";
    std::exit(2);
}

// The loadout with exactly this gear and these rules (none if absent).
static const RawLoadout* find_loadout(const UnitPipelineResult& r, const Gear& gear,
                                      const std::vector<std::string>& rules) {
    std::vector<std::string> want = rules;
    std::sort(want.begin(), want.end());
    for (const auto& l : r.raw_loadouts) {
        std::vector<std::string> got = l.rules;
        std::sort(got.begin(), got.end());
        if (gear_of(l) == gear && got == want) return &l;
    }
    return nullptr;
}

static void check_points(const UnitPipelineResult& r, const Gear& gear,
                         const std::vector<std::string>& rules, int points, const std::string& what) {
    const RawLoadout* l = find_loadout(r, gear, rules);
    CHECK(l != nullptr, what << ": loadout missing");
    if (l) CHECK(l->points == points, what << ": points " << l->points << " != " << points);
}

// --- Only loadouts a player could build ---------------------------------------

static WeaponData weapon(const std::string& name, int attacks, int count = 1) {
    WeaponData w;
    w.name = name;
    w.range = "-";
    w.attacks = attacks;
    w.count = count;
    return w;
}

static GearData arm(const std::string& name, int attacks, int count = 1) {
    return {"weapon", name, count, {}, {weapon(name, attacks)}};
}

static UpgradeGroup section(const std::string& variant, const std::vector<std::string>& targets,
                            const std::string& affects, int value,
                            const std::vector<std::pair<int, std::vector<GearData>>>& options) {
    UpgradeGroup g;
    g.variant = variant;
    g.targets = targets;
    g.affects_type = affects;
    g.affects_value = value;
    for (const auto& [pts, gear] : options) {
        UpgradeOption o;
        o.pts = pts;
        o.gear = gear;
        g.options.push_back(o);
    }
    return g;
}

// "sword 2, axe 1 @ 110" for every loadout
static std::set<std::string> described(const UnitData& unit) {
    std::set<std::string> out;
    for (const auto& l : expand_legal_loadouts(unit)) {
        std::string text;
        for (const auto& [key, n] : l.weapons) {
            const auto start = key.find("N=") + 2;
            text += (text.empty() ? "" : ", ") + key.substr(start, key.find('|', start) - start) + " " + std::to_string(n);
        }
        for (const auto& r : l.rules) text += ", " + r;
        CHECK(out.insert(text + " @ " + std::to_string(l.points)).second, "listed twice: " << text);
    }
    return out;
}

static void check_exactly(const UnitData& unit, const std::set<std::string>& want, const std::string& what) {
    const auto got = described(unit);
    for (const auto& w : want) CHECK(got.count(w), what << ": missing " << w);
    for (const auto& g : got) CHECK(want.count(g), what << ": should not exist: " << g);
}

static void test_legal_expansion() {
    UnitData base;
    base.name = "Squad";
    base.size = 1;
    base.base_points = 100;
    base.has_gear = true;
    base.gear = {arm("claw", 3)};

    UnitData u = base;   // a gun can only be swapped by someone who bought it, whatever the order
    u.options = {section("replace", {"Big Gun"}, "", 0, {{7, {arm("huge gun", 9)}}}),
                 section("replace", {"Claw"}, "", 0, {{10, {arm("big gun", 5)}}, {5, {arm("sword", 4)}}})};
    check_exactly(u, {"claw 1 @ 100", "big gun 1 @ 110", "sword 1 @ 105", "huge gun 1 @ 117"}, "swap needs the gun");

    u = base;            // two sections can't both use up the same weapon
    u.options = {section("replace", {"Claw"}, "", 0, {{5, {arm("sword", 4)}}}),
                 section("replace", {"Claw"}, "", 0, {{6, {arm("axe", 2)}}})};
    check_exactly(u, {"claw 1 @ 100", "sword 1 @ 105", "axe 1 @ 106"}, "one claw, one swap");

    u = base;            // two out of three models may swap gear that another upgrade gave them
    u.size = 3;
    u.gear = {arm("rifle", 1, 3)};
    u.options = {section("replace", {"Rifles"}, "all", 0, {{30, {arm("pistol", 1)}}}),
                 section("replace", {"Pistol"}, "any", 0, {{5, {arm("blaster", 2)}}})};
    check_exactly(u, {"rifle 3 @ 100", "pistol 3 @ 130", "blaster 1, pistol 2 @ 135",
                      "blaster 2, pistol 1 @ 140", "blaster 3 @ 145"}, "some models swap");

    u = base;            // the sergeant keeps a special weapon when the others change theirs
    u.size = 3;
    u.gear = {arm("rifle", 1, 3)};
    u.options = {section("replace", {"Rifle"}, "exactly", 1, {{10, {arm("cannon", 6)}}}),
                 section("replace", {"Rifles"}, "all", 0, {{15, {arm("pistol", 1)}}})};
    check_exactly(u, {"rifle 3 @ 100", "cannon 1, rifle 2 @ 110", "pistol 3 @ 115", "cannon 1, pistol 2 @ 125"},
                  "replace all takes what is left");

    u = base;            // replacing an item takes its rules away; Tough adds up
    u.own_rules = {"Hero", "Tough(3)"};
    u.gear = {arm("claw", 3), {"item", "Combat Shield", 1, {"Defense(2)"}, {}}};
    u.options = {section("replace", {"Combat Shield"}, "", 0, {{4, {arm("axe", 2)}}}),
                 section("upgrade", {}, "", 0, {{50, {{"item", "Bike", 1, {"Fast", "Tough(3)"}, {arm("bike gun", 2).weapons}}}}})};
    check_exactly(u, {"claw 1, Hero, Defense(2), Tough(3) @ 100", "axe 1, claw 1, Hero, Tough(3) @ 104",
                      "bike gun 1, claw 1, Hero, Defense(2), Fast, Tough(6) @ 150",
                      "axe 1, bike gun 1, claw 1, Hero, Fast, Tough(6) @ 154"}, "items");

    u = base;            // equipment that only some models carry says how many
    u.size = 5;
    u.own_rules = {"Fast"};
    u.gear = {arm("claw", 3, 5), {"item", "Shield", 2, {"Defense(3)"}, {}}, {"item", "Weapon Team", 1, {"Tough(3)"}, {}}};
    check_exactly(u, {"claw 5, Fast, 1x Tough(3), 2x Defense(3) @ 100"}, "equipment on some models");

    u.own_rules = {"Fast", "Vengeance"};
    u.gear = {arm("claw", 3, 5), {"item", "Drone", 2, {"Precision Spotter"}, {}}, {"item", "Spikes", 1, {"Impact(3)"}, {}}};
    check_exactly(u, {"claw 5, Fast, Vengeance, 1x Impact(3), 2x Precision Spotter @ 100"}, "rules on some models");

    u = base;            // ratings add up, also from the same equipment twice
    u.own_rules = {"Caster(1)", "Tough(12)", "Spawn(Spores [5])", "Defense(3)"};
    u.gear = {arm("claw", 3), {"item", "Carriage", 2, {"Tough(6)"}, {}}, {"item", "Staff", 1, {"Caster(2)"}, {}}};
    check_exactly(u, {"claw 1, Spawn(Spores [5]), Defense(3), Caster(3), Tough(24) @ 100"}, "ratings add up");

    u = base;            // an attachment needs its weapon
    u.gear = {arm("claw", 3)};
    u.options = {section("replace", {"Claw"}, "", 0, {{10, {arm("rifle", 1)}}}),
                 section("attachment", {"Rifle"}, "", 0, {{3, {arm("bayonet", 1)}}})};
    u.options[1].select_type = "exactly";
    u.options[1].select_value = 1;
    check_exactly(u, {"claw 1 @ 100", "rifle 1 @ 110", "bayonet 1, rifle 1 @ 113"}, "attachment");

    u = base;            // "up to three models with one each (only one of each option)"
    u.size = 5;
    u.options = {section("upgrade", {}, "up to", 2, {{1, {{"rule", "A", 1, {"A"}, {}}}}, {2, {{"rule", "B", 1, {"B"}, {}}}},
                                                     {4, {{"rule", "C", 1, {"C"}, {}}}}})};
    u.options[0].select_type = "exactly";
    u.options[0].select_value = 1;
    u.options[0].limit = "one";
    CHECK(described(u).size() == 7, "none, three singles, three pairs");

    u.gear = {arm("claw", 3)};
    std::vector<std::string> unmatched;
    u.options = {section("replace", {"No Such Thing"}, "", 0, {{1, {arm("x", 1)}}})};
    CHECK(expand_legal_loadouts(u, 0, &unmatched).size() == 1 && unmatched.size() == 1, "unknown target reported");
}

int main(int argc, char* argv[]) {
    if (argc < 2) {
        std::cerr << "usage: test_army_forge_pipeline <converted json dir>\n";
        return 2;
    }
    const fs::path dir = argv[1];
    initialize_faction_rules();

    PipelineConfig config;
    config.output_dir = (dir / "pipeline_output").string();
    OprPipeline pipeline(config);

    std::map<std::string, std::vector<UnitData>> books;
    for (const auto& entry : fs::directory_iterator(dir)) {
        if (entry.path().extension() == ".json") {
            books[entry.path().filename().string()] = pipeline.load_units(entry.path());
        }
    }
    auto book = [&](const std::string& needle) -> const std::vector<UnitData>& {
        for (const auto& [name, units] : books) {
            if (name.find(needle) != std::string::npos) return units;
        }
        std::cerr << "FATAL: book not found: " << needle << "\n";
        std::exit(2);
    };

    test_legal_expansion();

    // --- A real unit whose upgrades build on each other -----------------------
    {
        const auto& u = find_unit(book("Alien_Hives"), "Hive Lord");
        auto r = pipeline.process_unit(u);
        // Combining the groups freely gave 1,088,640, nearly all with guns nobody bought.
        CHECK(r.raw_loadouts.size() == 5130, "Hive Lord: " << r.raw_loadouts.size() << " loadouts");
        for (const auto& l : r.raw_loadouts) {
            int big = 0;
            const auto gear = gear_of(l);
            for (const auto& [name, n] : gear)
                if (name.find("cannon") != std::string::npos || name.find("bug-spewer") != std::string::npos ||
                    name.find("launcher") != std::string::npos || name.starts_with("great ") ||
                    name.find("ravager gun") != std::string::npos) big += n;
            if (big > 1) { CHECK(big <= 1, "Hive Lord with several main weapons"); break; }
        }
    }

    const auto& hdf = book("Human_Defense_Force");

    // --- Structured fields survive loading ------------------------------------
    {
        const auto& u = find_unit(hdf, "Company Leader");
        const auto& g = u.options.at(0);
        CHECK(g.variant == "replace", "variant loaded");
        CHECK(g.targets.size() == 2 && g.targets[1] == "Hand Weapon", "targets loaded");
        const auto& squad = find_unit(hdf, "Infantry Squad");
        CHECK(squad.options.at(0).affects_type == "up to" && squad.options.at(0).affects_value == 2,
              "affects loaded");
    }

    // --- Replacing two items at once removes both ----------------------------
    {
        auto r = pipeline.process_unit(find_unit(hdf, "Company Leader"));
        Gear base{{"pistol/A1", 1}, {"hand weapon/A3", 1}};
        std::vector<std::string> rules{"Hero", "Hold the Line", "Tough(3)"};
        check_points(r, base, rules, 45, "Company Leader base");
        check_points(r, {{"burst battle rifle/A3", 1}, {"hand weapon/A1", 1}}, rules, 50,
                     "Company Leader: Replace Pistol and Hand Weapon");
        // Rule-only upgrade
        check_points(r, base, {"Hero", "Hold the Line", "Tough(3)", "Stealth"}, 50,
                     "Company Leader: Camo Gear");
    }

    // --- "Replace up to two" on a ten-model squad -----------------------------
    {
        auto r = pipeline.process_unit(find_unit(hdf, "Infantry Squad"));
        std::vector<std::string> rules{"Hold the Line"};
        check_points(r, {{"battle rifle/A1", 10}, {"strike/A1", 10}}, rules, 110, "Infantry Squad base");
        check_points(r, {{"battle rifle/A1", 8}, {"plasma rifle/A2", 2}, {"strike/A1", 10}}, rules, 130,
                     "Infantry Squad: two plasma rifles");
        check_points(r, {{"battle rifle/A1", 8}, {"plasma rifle/A2", 1}, {"flamer/A1", 1}, {"strike/A1", 10}},
                     rules, 130, "Infantry Squad: plasma rifle + flamer");
        int most = 0;
        for (const auto& l : r.raw_loadouts) {
            auto g = gear_of(l);
            int specials = g["grenade launcher/A1"] + g["plasma rifle/A2"] + g["flamer/A1"] +
                           g["shredder drum-rifle/A3"] + g["fusion rifle/A1"] + g["laser rifle/A1"];
            most = std::max(most, specials);
        }
        bool three = most > 2;
        CHECK(!three, "Infantry Squad: never more than two special weapons from 'up to two'");
    }

    // --- "Replace all X and Y" swaps every model's gear -----------------------
    {
        auto r = pipeline.process_unit(find_unit(hdf, "Combat Bikers"));
        std::vector<std::string> rules{"Fast", "Hold the Line"};
        check_points(r, {{"pistol/A1", 5}, {"heavy lance/A1", 5}}, rules, 70,
                     "Combat Bikers: Replace all Battle Rifles and Strikes");
    }

    // --- Item upgrade grants a weapon and rules; cost is per unit -------------
    {
        const auto& bb = book("Battle_Brothers");
        auto r = pipeline.process_unit(find_unit(bb, "Master Brother"));
        bool found = false;
        for (const auto& l : r.raw_loadouts) {
            auto g = gear_of(l);
            if (g.count("heavy bike-rifle/A3") && has_rule(l, "Fast") && l.points == 80 + 95) {
                // nothing else chosen: base gear plus the bike rifle
                if (g.size() == 3) found = true;
            }
        }
        CHECK(found, "Master Brother: Combat Bike adds Heavy Bike-Rifle and Fast for 95pts");
    }

    // --- "Upgrade all models": Army Forge cost is the unit total --------------
    {
        const auto& ah = book("Alien_Hives");
        const auto& u = find_unit(ah, "Hive Warriors");
        auto r = pipeline.process_unit(u);
        bool found = false;
        for (const auto& l : r.raw_loadouts) {
            if (has_rule(l, "Flying") && !has_rule(l, "Ambush") && l.rules.size() == u.special_rules.size() + 1 &&
                gear_of(l) == gear_of(r.raw_loadouts.at(0)) && l.points == u.base_points + 20) {
                found = true;
            }
        }
        CHECK(found, "Hive Warriors: Wings for all three models costs 20pts total");
    }

    // --- Equipment "Defense(X)" sets the defense stat --------------------------
    {
        auto parsed = UnitParser::parse_string(
            "OGRE Robots [3] Q4+ D4+ | 165pts | Defense(3), Fearless, Furious, Hold the Line, Tough(3)\n"
            "3x shock baton (A1, AP(1), Blast(3))\n");
        CHECK(parsed.units.size() == 1, "OGRE Robots parsed");
        if (!parsed.units.empty()) {
            const auto& u = parsed.units[0];
            CHECK(u.defense == 3 && u.models[0].defense == 3, "Combat Shield gives Defense 3+");
            CHECK(u.input_issue.view().empty(), "Defense(3) is not an unsupported token");
        }
    }

    // --- Faction-grouped JSON (extract_base_units.py -o *.json) keeps ranges --
    {
        auto parsed = UnitParser::parse_json_string(
            "{\"factions\": [{\"name\": \"Test Faction\", \"units\": [\n"
            "  \"Rifle Squad [FID:0000ABCD] [3] Q4+ D4+ | 60pts | -\",\n"
            "  \"3x 24\\\" Rifle (A2), 3x Hand Weapon (A1)\",\n"
            "  \"\"]}]}");
        CHECK(parsed.units.size() == 1, "factions JSON unit parsed");
        if (!parsed.units.empty()) {
            const auto& u = parsed.units[0];
            CHECK(u.faction.view() == "Test Faction", "faction name from JSON");
            CHECK(u.max_range == 24, "escaped 24\\\" range survives JSON, got " << int(u.max_range));
            CHECK(u.ai_type == AIType::Shooting, "rifle squad is a shooting unit");
        }
    }

    // --- Every generated loadout parses -------------------------------------
    {
        PipelineConfig cfg;
        cfg.input_path = dir.string();
        cfg.output_dir = (dir / "pipeline_output").string();
        cfg.max_loadouts_per_unit = 2000;  // parsing every combo is slow; a sample is enough
        OprPipeline full(cfg);
        full.run();
        size_t files = 0;
        for (const auto& entry : fs::recursive_directory_iterator(cfg.output_dir)) {
            const auto name = entry.path().filename().string();
            if (!name.ends_with(".final.merged.txt")) continue;
            ++files;
            auto parsed = UnitParser::parse_file(entry.path().string());
            CHECK(parsed.units_parsed > 0, name << ": no units parsed");
            CHECK(parsed.errors.empty(), name << ": " << parsed.errors.size() << " parse errors");
            // Tokens the simulator doesn't implement mark a loadout as unrankable
            // (Unit::input_issue). That's expected for some rules; report them.
            std::map<std::string, size_t> unsupported;
            for (const auto& u : parsed.units) {
                if (!u.input_issue.view().empty()) ++unsupported[std::string(u.input_issue.view())];
            }
            std::cout << name << ": " << parsed.units_parsed << " loadouts parsed";
            if (!unsupported.empty()) {
                std::cout << "; unsupported tokens:";
                for (const auto& [tok, n] : unsupported) std::cout << " '" << tok << "' x" << n;
            }
            std::cout << "\n";
        }
        CHECK(files == books.size(), "one merged file per book");
    }

    // --- Stopped runs resume per faction ----------------------------------------
    {
        PipelineConfig cfg;
        cfg.input_path = dir.string();
        cfg.output_dir = (dir / "pipeline_output").string();
        cfg.max_loadouts_per_unit = 2000;  // same settings as the run above
        auto count_resumed = [](const std::vector<FactionPipelineResult>& rs) {
            size_t n = 0;
            for (const auto& r : rs) n += r.resumed ? 1 : 0;
            return n;
        };
        const auto progress = fs::path(cfg.output_dir) / OprPipeline::kProgressFileName;
        CHECK(fs::exists(progress), "progress file written");

        auto again = OprPipeline(cfg).run();
        CHECK(again.size() == books.size() && count_resumed(again) == books.size(),
              "re-run skips every finished faction, resumed " << count_resumed(again));
        size_t loadouts = 0;
        for (const auto& r : again) loadouts += r.resumed_loadouts;
        CHECK(loadouts > 0, "skipped factions keep their loadout counts");

        // Simulate a stop before the last faction finished: drop its "done" line.
        std::vector<std::string> lines;
        {
            std::ifstream in(progress);
            for (std::string l; std::getline(in, l);) lines.push_back(l);
        }
        size_t last_done = lines.size();
        for (size_t i = 0; i < lines.size(); ++i)
            if (lines[i].rfind("done\t", 0) == 0) last_done = i;
        CHECK(last_done < lines.size(), "progress lists finished factions");
        if (last_done < lines.size()) {
            lines.erase(lines.begin() + static_cast<std::ptrdiff_t>(last_done));
            lines.push_back("done\tpartial");  // half-written line must be ignored
            std::ofstream out(progress, std::ios::trunc);
            for (const auto& l : lines) out << l << "\n";
        }
        auto resumed = OprPipeline(cfg).run();
        CHECK(count_resumed(resumed) == books.size() - 1,
              "only the unfinished faction runs again, resumed " << count_resumed(resumed));
        CHECK(count_resumed(OprPipeline(cfg).run()) == books.size(),
              "unfinished faction recorded once done");

        PipelineConfig other = cfg;
        other.max_loadouts_per_unit = 1000;
        CHECK(count_resumed(OprPipeline(other).run()) == 0, "different settings start over");
        PipelineConfig fresh = cfg;
        fresh.resume = false;
        CHECK(count_resumed(OprPipeline(fresh).run()) == 0, "--fresh ignores progress");
        CHECK(count_resumed(OprPipeline(cfg).run()) == books.size(), "fresh run saved progress again");
    }

    // --- Casters in all_factions_merged.json keep their spells ------------------
    // merge_all_factions.py names factions "GF - <book>"; the spell lookup must match.
    SpellRegistry::instance().initialize();
    CHECK(SpellRegistry::instance().get_faction_spells("GF - Daemons of War") != nullptr,
          "spells found for a merged-file faction name");

    // --- Grouped mode (-g) prints real loadouts ---------------------------------
    // Each supergroup line must play like one of the unit's raw loadouts. It used to
    // print a weapon group's summed attacks next to its "Nx" count, so the simulator
    // multiplied attacks twice ("5x razor claws (A10)" for five A2 models).
    {
        auto weapon_profile = [](const Unit& u) {
            std::map<std::string, int> m;
            for (u8 i = 0; i < u.weapon_count; ++i) {
                const auto& w = u.weapons[i];
                m["r" + std::to_string(w.range) + "a" + std::to_string(w.attacks) + "ap" +
                  std::to_string(w.ap)] += w.count;
            }
            std::string s = std::to_string(u.model_count) + ":";
            for (const auto& [k, c] : m) s += k + "x" + std::to_string(c) + ";";
            return s;
        };
        auto profiles = [&](const std::string& out_dir, bool raw) {
            PipelineConfig cfg;
            cfg.input_path = dir.string();
            cfg.output_dir = out_dir;
            cfg.raw_loadout_mode = raw;
            cfg.max_loadouts_per_unit = 0;
            OprPipeline p(cfg);
            p.run();
            std::map<std::string, std::set<std::string>> by_unit;  // unit name -> profiles
            for (const auto& entry : fs::recursive_directory_iterator(out_dir)) {
                if (!entry.path().filename().string().ends_with(".final.merged.txt")) continue;
                for (const auto& u : UnitParser::parse_file(entry.path().string()).units) {
                    std::string name(u.name.view());
                    name = name.substr(0, name.find(" - SG"));
                    name = name.substr(0, name.find(" [UID:"));
                    by_unit[name].insert(weapon_profile(u));
                }
            }
            return by_unit;
        };
        auto raw = profiles((dir / "raw_output").string(), true);
        auto grouped = profiles((dir / "grouped_output").string(), false);
        CHECK(!grouped.empty(), "grouped mode wrote loadouts");
        size_t lines = 0, bad = 0;
        for (const auto& [unit, ps] : grouped) {
            for (const auto& p : ps) {
                ++lines;
                if (!raw[unit].count(p)) {
                    if (++bad <= 3) std::cerr << "grouped " << unit << " " << p << " is no raw loadout\n";
                }
            }
        }
        CHECK(bad == 0, bad << " of " << lines << " grouped weapon profiles match no raw loadout");
    }

    if (failures) {
        std::cerr << failures << " check(s) failed\n";
        return 1;
    }
    std::cout << "Army Forge pipeline checks passed\n";
    return 0;
}
