#pragma once

// ArmyUnit - one unit of an army as it stands on the table: a squad, a single model,
// or a squad with a Hero in it.
//
// OPR treats a joined Hero as part of the unit: it moves, shoots and fights with it, dies
// last, and uses the unit's Defense until everyone else is gone. So the two loadouts become
// one body of models and weapons, and each part attacks with its own Quality and rules.

#include "army/loadout_lines.hpp"
#include "army/spawned_units.hpp"
#include "rules/movement_rules.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <memory>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace battle {

struct ArmyUnit {
    struct Part {
        const Unit* unit = nullptr;       // the whole body's models and weapons, but only this part's armed
        u8 first = 0, count = 0;          // its models
        int advance = 6, rush = 12, charge = 12;
        u8 move_buffs = 0;                // Buffs it hands out, a bit per army_detail::move_buffs
    };
    Unit body;                            // what enemies attack
    std::array<std::unique_ptr<Unit>, 5> owned;
    std::array<Part, 2> parts;
    std::array<Part, 2> alone;            // the same once the other part is dead: without its auras
    const Unit* even = nullptr;           // the body when the Hero is half of what is left, see army_detail::most_models
    std::array<u32, MAX_WEAPONS_PER_MODEL * 2> same{};   // weapons of one type, a bit per index: they shoot at one target
    int part_count = 1;
    int entry = 0, hero_entry = -1;       // positions in the army list
    f64 points = 0;
    u64 id = 0;                           // the same for the same loadouts

    // New units that its Spawn and Split can put on the table. Theirs have some themselves.
    std::vector<ArmyUnit> brings;
    bool by_split = false;                // this is such a unit: from Split, or else from Spawn
    u8 brought_by = 0;                    // by the squad (1), its Hero (2), or the same one by both (3)
    std::string header;                   // its first line, which is in no army list

    // Things the duels have no use for, read from the loadout's text.
    int transport = 0;                    // spaces inside
    int size = 0;                         // spaces it takes, 0 if it can't be transported
    bool aircraft = false;
    struct TableRules {
        u32 ignores_cover = 0, indirect = 0;                // bit per weapon index
        bool grounded_defense = false, grounded_evasion = false;
    };
    TableRules together;                  // while the squad and its Hero both live, or for a unit without one
    std::array<TableRules, 2> apart;      // what the squad and the Hero have without the other's auras

    template <class F> bool any_part(F f) const {
        for (int p = 0; p < part_count; ++p) if (f(*parts[size_t(p)].unit)) return true;
        return false;
    }
    bool every_part_has(RuleId id) const { return !any_part([&](const Unit& u) { return !u.has_rule(id); }); }
    // Models with this rule at the start of the game.
    int bearers(RuleId id) const {
        int n = 0;
        for (int p = 0; p < part_count; ++p) {
            const auto& part = parts[size_t(p)];
            if (part.unit->has_rule(id)) n += part.unit->bearers(id, part.count);
        }
        return n;
    }
};

namespace army_detail {

inline std::string rules_of(const std::string& header) { return header.substr(header.rfind('|') + 1); }

// Items of a comma-separated list, leaving commas inside brackets alone.
inline std::vector<std::string> items(const std::string& text) {
    std::vector<std::string> out;
    std::string item;
    int depth = 0;
    auto flush = [&] {
        const auto a = item.find_first_not_of(' '), b = item.find_last_not_of(' ');
        if (a != item.npos) out.push_back(item.substr(a, b - a + 1));
        item.clear();
    };
    for (char c : text) {
        depth += (c == '(') - (c == ')');
        if (c == ',' && !depth) flush();
        else item += c;
    }
    flush();
    return out;
}

// "2x Impact(3)" (two of the models have it) and "Impact(3)" are the same rule.
inline std::string without_count(const std::string& rule) {
    size_t n = 0;
    while (n < rule.size() && std::isdigit(static_cast<unsigned char>(rule[n]))) ++n;
    return n && rule.compare(n, 2, "x ") == 0 ? rule.substr(n + 2) : rule;
}

// Buffs that make a friendly unit move further. A duel gives them to their bearer for good, so
// here they are taken out of the rules and handed out one activation at a time.
enum MoveBuff : u8 { SPEED_BUFF = 1, RAPID_RUSH_BUFF = 2, RAPID_ADVANCE_BUFF = 4, SWIFT_BUFF = 8 };
inline constexpr std::array<const char*, 4> move_buffs{"Speed Buff", "Rapid Rush Buff", "Rapid Advance Buff", "Swift Buff"};
inline u8 take_move_buffs(LoadoutLines& lines) {
    u8 found = 0;
    std::string rest;
    for (const auto& r : items(rules_of(lines.header))) {
        const auto it = std::find(move_buffs.begin(), move_buffs.end(), without_count(r));
        if (it != move_buffs.end()) found = static_cast<u8>(found | 1u << (it - move_buffs.begin()));
        else rest += (rest.empty() ? "" : ", ") + r;
    }
    if (found) lines.header = lines.header.substr(0, lines.header.rfind('|') + 1) + " " + rest;
    return found;
}

// The duels have no place for Aircraft, so the parser refuses it. Here it is a flag of the unit.
inline bool take_aircraft(LoadoutLines& lines) {
    bool found = false;
    std::string rest;
    for (const auto& r : items(rules_of(lines.header))) {
        if (without_count(r) == "Aircraft") found = true;
        else rest += (rest.empty() ? "" : ", ") + r;
    }
    if (found) lines.header = lines.header.substr(0, lines.header.rfind('|') + 1) + " " + rest;
    return found;
}

// Rules that work for units "where most models have this rule".
inline constexpr RuleId most_models[] = {
    RuleId::Artillery, RuleId::Changebound, RuleId::Darkborn, RuleId::Shadowborn, RuleId::DefensiveGrowthAura, RuleId::Dodge,
    RuleId::Evasive, RuleId::MeleeEvasion, RuleId::Fearless, RuleId::Fortified, RuleId::FortifiedGrowth, RuleId::Guardian,
    RuleId::HiveBond, RuleId::HoldTheLine, RuleId::Knightborn, RuleId::NoRetreat, RuleId::Plaguebound, RuleId::Protected,
    RuleId::MeleeShrouding, RuleId::RangedShrouding, RuleId::Regeneration, RuleId::Shielded, RuleId::SpellResistance,
    RuleId::Stealth, RuleId::Sturdy, RuleId::VersatileDefenseAura};

inline void drop_rule(Unit& u, RuleId id) {
    u8 kept = 0;
    u.rule_mask = 0;
    for (u8 i = 0; i < u.rule_count; ++i)
        if (u.rules[i].id != id) { u.rules[kept++] = u.rules[i]; u.rule_mask |= rule_bit(u.rules[kept - 1].id); }
    u.rule_count = kept;
}

inline bool same_type(const Weapon& a, const Weapon& b) {
    if (a.name.view() != b.name.view() || a.range != b.range || a.attacks != b.attacks || a.ap != b.ap || a.rule_count != b.rule_count) return false;
    for (u8 k = 0; k < a.rule_count; ++k)
        if (!b.has_rule(a.rules[k].id) || b.get_rule_value(a.rules[k].id) != a.get_rule_value(a.rules[k].id)) return false;
    return true;
}

inline u64 hash(const LoadoutLines& lines, u64 h) {   // FNV-1a
    for (const std::string* text : {&lines.faction, &lines.header, &lines.weapons}) {
        for (unsigned char c : *text) h = (h ^ c) * 1099511628211ull;
        h = (h ^ 31) * 1099511628211ull;
    }
    return h;
}

inline Unit parse(const LoadoutLines& lines) {
    auto u = lines.parse();
    if (!u) throw std::runtime_error("can't read this unit: " + lines.header);
    if (!u->input_issue.view().empty())
        throw std::runtime_error("can't play this unit (" + std::string(u->input_issue.view()) + "): " + lines.header);
    return *u;
}

// An aura covers the model's whole unit, so a Hero and the squad it joins share theirs while
// both live. So do the Musician and the Banner ("this model and its unit").
inline LoadoutLines with_auras_of(LoadoutLines own, const LoadoutLines& other) {
    const auto mine = items(rules_of(own.header));
    for (const auto& r : items(rules_of(other.header)))
        if ((r.ends_with(" Aura") || without_count(r) == "Musician" || without_count(r) == "Banner") && std::find(mine.begin(), mine.end(), r) == mine.end()) own.header += ", " + r;
    return own;
}

inline void set_moves(ArmyUnit::Part& p) {
    using Move = MovementContext::MoveType;
    // The Teleport rule moves the unit in a step of its own, see ArmyBattle.
    p.advance = MovementCalculator::calculate_move_distance(*p.unit, nullptr, Move::ADVANCE);
    p.rush = MovementCalculator::calculate_move_distance(*p.unit, nullptr, Move::RUSH);
    p.charge = MovementCalculator::calculate_charge_range(*p.unit, nullptr);
}

// `rules`: where they go, for the weapons of `body` from `first_weapon` on.
inline int read_table_rules(ArmyUnit::TableRules& rules, const Unit& body, const LoadoutLines& lines, size_t first_weapon, bool is_body) {
    int transport = 0;
    bool all_ignore_cover = false;
    for (const auto& item : items(rules_of(lines.header))) {
        const std::string r = without_count(item);
        if (r.starts_with("Transport(")) transport = std::max(transport, std::stoi(r.substr(10)));
        all_ignore_cover |= r.starts_with("Ignores Cover");
        if (r == "Grounded Defense" || r == "Grounded Defense Aura") rules.grounded_defense |= is_body;
        if (r == "Grounded Evasion") rules.grounded_evasion |= is_body;
    }
    for (size_t w = first_weapon; w < body.weapon_count; ++w)
        if (body.weapons[w].has_rule(RuleId::Indirect)) rules.indirect |= 1u << w;
    // The parser keeps no trace of Ignores Cover, so find the weapon each item of the list became.
    if (lines.weapons.find("Ignores Cover") != lines.weapons.npos) {
        u32 taken = 0;
        for (const auto& item : items(lines.weapons)) {
            const Unit alone = parse({lines.faction, lines.header, item});
            for (u8 k = 0; k < alone.weapon_count; ++k) {
                const Weapon& mine = alone.weapons[k];
                for (size_t w = first_weapon; w < body.weapon_count; ++w) {
                    const Weapon& other = body.weapons[w];
                    if ((taken >> w & 1) || other.name.view() != mine.name.view() || other.range != mine.range || other.attacks != mine.attacks ||
                        other.ap != mine.ap || other.count != mine.count || other.rule_count != mine.rule_count) continue;
                    taken |= 1u << w;
                    if (item.find("Ignores Cover") != item.npos) rules.ignores_cover |= 1u << w;
                    break;
                }
            }
        }
    }
    if (all_ignore_cover)
        for (size_t w = first_weapon; w < body.weapon_count; ++w) rules.ignores_cover |= 1u << w;
    return transport;
}

} // namespace army_detail

inline ArmyUnit make_army_unit(const LoadoutLines& squad, const LoadoutLines* hero = nullptr);
namespace army_detail { inline void add_brought(ArmyUnit& out, const LoadoutLines& lines, int part); }

// Builds the unit, optionally with a joined Hero.
inline ArmyUnit make_army_unit(const LoadoutLines& squad, const LoadoutLines* hero) {
    using namespace army_detail;
    for (const auto* lines : {&squad, hero}) {
        if (!lines) continue;
        LoadoutLines rest = *lines;
        if (!take_aircraft(rest)) continue;
        if (hero) throw std::runtime_error("Aircraft can't join a unit or be joined: " + lines->header);
        ArmyUnit out = make_army_unit(rest);
        out.aircraft = true;
        out.size = 0;
        out.id = hash(squad, hash(LoadoutLines{}, 14695981039346656037ull));
        return out;
    }
    ArmyUnit out;
    LoadoutLines own = hero ? with_auras_of(squad, *hero) : squad;
    const u8 squad_buffs = take_move_buffs(own);
    out.owned[0] = std::make_unique<Unit>(parse(own));
    out.body = *out.owned[0];
    const u8 squad_models = out.body.model_count, squad_weapons = out.body.weapon_count;
    out.points = out.body.points_cost;
    out.id = hash(hero ? with_auras_of(squad, *hero) : squad, hash(hero ? *hero : LoadoutLines{}, 14695981039346656037ull));
    out.parts[0] = {out.owned[0].get(), 0, squad_models};
    out.parts[0].move_buffs = squad_buffs;
    out.transport = read_table_rules(out.together, out.body, own, 0, true);
    // Room in a transport: 1 for each Tough(1) model or Hero up to Tough(6), 3 up to Tough(3).
    const auto space = [](const Unit& u) {
        int room = 0;
        for (u8 m = 0; m < u.model_count; ++m) {
            const int tough = u.models[m].tough;
            if (tough > (u.has_rule(RuleId::Hero) ? 6 : 3)) return 0;
            room += tough == 1 || u.has_rule(RuleId::Hero) ? 1 : 3;
        }
        return room;
    };
    out.size = space(out.body);
    if (hero) {
        LoadoutLines other = with_auras_of(*hero, squad);
        const u8 hero_buffs = take_move_buffs(other);
        out.owned[1] = std::make_unique<Unit>(parse(other));
        Unit& h = *out.owned[1];
        if (squad_models + h.model_count > int(MAX_MODELS_PER_UNIT) || squad_weapons + h.weapon_count > int(out.body.weapons.size()))
            throw std::runtime_error("too big for a joined Hero: " + squad.header);
        const Unit lone = h;
        for (u8 m = 0; m < lone.model_count; ++m) {
            out.body.models[squad_models + m] = lone.models[m];
            out.body.models[squad_models + m].is_hero = true;
        }
        for (u8 w = 0; w < lone.weapon_count; ++w) out.body.weapons[squad_weapons + w] = lone.weapons[w];
        out.body.model_count = out.body.alive_count = static_cast<u8>(squad_models + lone.model_count);
        out.body.weapon_count = static_cast<u8>(squad_weapons + lone.weapon_count);
        out.body.max_range = std::max(out.body.max_range, lone.max_range);
        out.points += lone.points_cost;
        out.parts[1] = {&h, squad_models, lone.model_count};
        out.parts[1].move_buffs = hero_buffs;
        out.part_count = 2;
        for (int p : {0, 1}) {
            LoadoutLines single = p ? *hero : squad;
            out.alone[size_t(p)] = out.parts[size_t(p)];
            out.alone[size_t(p)].move_buffs = take_move_buffs(single);
            out.owned[size_t(2 + p)] = std::make_unique<Unit>(parse(single));
            out.alone[size_t(p)].unit = out.owned[size_t(2 + p)].get();
        }
        out.owned[4] = std::make_unique<Unit>(out.body);
        for (const RuleId id : most_models) if (!h.has_rule(id)) drop_rule(*out.owned[4], id);
        out.even = out.owned[4].get();
        for (auto& part : out.owned) {        // same models and weapons everywhere, so indexes always agree
            part->models = out.body.models;
            part->model_count = part->alive_count = out.body.model_count;
            part->weapons = out.body.weapons;
            part->weapon_count = out.body.weapon_count;
        }
        for (u8 w = 0; w < out.body.weapon_count; ++w)
            for (size_t of : {0, 2}) out.owned[of + (w < squad_weapons)]->weapons[w].count = 0;
        read_table_rules(out.together, out.body, other, squad_weapons, false);
        // On their own both lose what the other's auras gave their weapons.
        LoadoutLines lone_squad = squad, lone_hero = *hero;
        take_move_buffs(lone_squad);
        take_move_buffs(lone_hero);
        const auto bare = [&](Unit& part, const LoadoutLines& lines, u8 from, u8 count) {
            const Unit own_weapons = parse(lines);
            if (own_weapons.weapon_count != count) return;
            for (u8 w = 0; w < count; ++w) part.weapons[from + w] = own_weapons.weapons[w];
        };
        bare(*out.owned[2], lone_squad, 0, squad_weapons);
        bare(*out.owned[3], lone_hero, squad_weapons, lone.weapon_count);
        read_table_rules(out.apart[0], *out.owned[2], lone_squad, 0, true);
        read_table_rules(out.apart[1], *out.owned[3], lone_hero, squad_weapons, true);
        out.size = out.size && space(lone) ? out.size + space(lone) : 0;
    }
    for (int p = 0; p < out.part_count; ++p) set_moves(out.parts[size_t(p)]);
    for (u8 w = 0; w < out.body.weapon_count; ++w)
        for (u8 v = 0; v < out.body.weapon_count; ++v) out.same[w] |= u32(same_type(out.body.weapons[w], out.body.weapons[v])) << v;
    if (hero) for (auto& part : out.alone) set_moves(part);
    add_brought(out, squad, 0);
    if (hero) add_brought(out, *hero, 1);
    return out;
}

namespace army_detail {

// Adds the units that Spawn(X) and Split(X) of this part (0: the squad, 1: its Hero) bring.
inline void add_brought(ArmyUnit& out, const LoadoutLines& lines, int part) {
    const Unit unit = parse(lines);
    int missing = unit.has_rule(RuleId::Spawn) + unit.has_rule(RuleId::Split);
    for (const auto& item : items(rules_of(lines.header))) {
        const std::string r = without_count(item);
        const bool split = r.starts_with("Split(");
        if ((!split && !r.starts_with("Spawn(")) || !r.ends_with(")")) continue;
        const std::string name = r.substr(6, r.size() - 7);
        const SpawnedUnit* known = find_spawned_unit(name);
        if (!known) throw std::runtime_error("can't play this unit (no profile for " + name + " from " + (split ? "Split" : "Spawn") + "): " + lines.header);
        --missing;
        const auto same = std::find_if(out.brings.begin(), out.brings.end(), [&](const ArmyUnit& u) { return u.by_split == split && u.header == known->header; });
        if (same != out.brings.end()) { same->brought_by |= u8(1 << part); continue; }       // the same rule twice counts once
        ArmyUnit brought = make_army_unit({lines.faction, std::string(known->header), std::string(known->weapons)});
        brought.by_split = split;
        brought.brought_by = u8(1 << part);
        brought.header = known->header;
        out.brings.push_back(std::move(brought));
    }
    if (missing > 0) throw std::runtime_error("can't play this unit (Spawn and Split need the new unit in brackets): " + lines.header);
}

inline void set_entry(ArmyUnit& u, int entry, int hero) {
    u.entry = entry;
    u.hero_entry = hero;
    for (auto& b : u.brings) set_entry(b, entry, -1);
}

} // namespace army_detail

struct ArmyEntry {
    const LoadoutLines* lines = nullptr;
    int host = -1;                        // position in the army of the unit a Hero has joined
};

inline std::vector<ArmyUnit> make_army(const std::vector<ArmyEntry>& entries) {
    std::vector<ArmyUnit> out;
    for (size_t i = 0; i < entries.size(); ++i) {
        if (entries[i].host >= 0) continue;
        int hero = -1;
        for (size_t j = 0; j < entries.size(); ++j)
            if (entries[j].host == int(i)) {
                if (hero >= 0) throw std::runtime_error("two Heroes in one unit: " + entries[i].lines->header);
                hero = int(j);
            }
        out.push_back(make_army_unit(*entries[i].lines, hero >= 0 ? entries[size_t(hero)].lines : nullptr));
        army_detail::set_entry(out.back(), int(i), hero);
    }
    return out;
}

} // namespace battle
