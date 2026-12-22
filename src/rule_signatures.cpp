// Prints what the unit parser does with each special rule name, so rules that the
// simulator plays identically can be grouped (scripts/build_special_rules_buckets.py).
//
// Usage: rule_signatures < names.txt
// Input: one rule name per line, "(X)" standing for a value ("Tough(X)", "Rending").
// Output, one tab-separated line per name:
//   name <TAB> effect as a unit rule <TAB> effect as a weapon rule
// An effect lists what changed against a unit without the rule:
//   Q=<n> / D=<n> / T=<n>      stat changes
//   U<id>:<v>                  unit rule added
//   M<id>:<v> / R<id>:<v>      rule added to the melee / ranged weapon
//   MAP<n> / RAP<n>            AP of the melee / ranged weapon
//   O<id>:<scope>.<near>.<n>   single-use Buff or Mark: grants rule <id> to the unit (0), its melee
//                              weapons (1) or all weapons (2), needs the enemy near (1), used up by event n
//   MCOPY                      ranged weapon also fights in melee (Assault)
//   !<token>                   rejected: the simulator doesn't support it here
// <v> is X when it is the value given in the name, so "Tough(X)" reads U<tough>:X.
// An empty effect means the parser ignores the rule.

#include "parser/unit_parser.hpp"
#include "core/faction_rules.hpp"

#include <algorithm>
#include <iostream>
#include <string>
#include <vector>

using namespace battle;

namespace {

constexpr const char* kValue = "5";  // fits every stat range (Defense 2-6) and is no rule's default

std::string with_value(std::string name) {
    for (size_t p; (p = name.find("(X)")) != std::string::npos;) name.replace(p, 3, std::string("(") + kValue + ")");
    return name;
}

std::string val(u8 v) { return std::to_string(v) == kValue ? "X" : std::to_string(v); }

std::vector<std::string> rules_of(const Weapon& w, char tag) {
    std::vector<std::string> out;
    for (u8 i = 0; i < w.rule_count; ++i)
        out.push_back(tag + std::to_string(int(w.rules[i].id)) + ":" + val(w.rules[i].value));
    return out;
}

std::string effect(const Unit& base, const Unit& u) {
    std::vector<std::string> parts;
    if (!u.input_issue.view().empty()) parts.push_back("!" + std::string(u.input_issue.view()));
    if (u.quality != base.quality) parts.push_back("Q=" + val(u.quality));
    if (u.defense != base.defense) parts.push_back("D=" + val(u.defense));
    if (u.shield_count) parts.push_back("DS=" + val(u.shield_count) + "x" + val(u.shield_defense));
    if (const auto& last = u.models[u.model_count - 1u]; last.tougher) parts.push_back("TS=" + val(last.tough));
    if (u.models[0].tough != base.models[0].tough) parts.push_back("T=" + val(u.models[0].tough));
    for (u8 i = 0; i < u.rule_count; ++i) {
        bool had = false;
        for (u8 j = 0; j < base.rule_count; ++j) had |= base.rules[j] == u.rules[i];
        if (!had) parts.push_back("U" + std::to_string(int(u.rules[i].id)) + ":" + val(u.rules[i].value));
    }
    for (u8 i = 0; i < u.single_use_count; ++i) {
        const auto& r = single_use_rules[u.single_use[i]];
        parts.push_back("O" + std::to_string(int(r.grants)) + ":" + std::to_string(int(r.scope)) +
                        (r.on_enemy ? ".1." : ".0.") + std::to_string(r.used_by));
    }
    // Weapons: base has [ranged gun, melee blade]; Assault adds a melee copy of the gun.
    const Weapon* gun = nullptr;
    const Weapon* blade = nullptr;
    bool copy = false;
    for (u8 i = 0; i < u.weapon_count; ++i) {
        const auto& w = u.weapons[i];
        if (w.range > 0) gun = &w;
        else if (w.name.view() == "Blade") blade = &w;
        else copy = true;
    }
    if (copy) parts.push_back("MCOPY");
    if (gun) {
        for (auto& r : rules_of(*gun, 'R')) parts.push_back(r);
        if (gun->ap) parts.push_back("RAP" + val(gun->ap));
        if (gun->range != 12) parts.push_back("RRANGE" + std::to_string(gun->range));
        if (gun->attacks != 1) parts.push_back("RA" + val(gun->attacks));
    }
    if (blade) {
        for (auto& r : rules_of(*blade, 'M')) parts.push_back(r);
        if (blade->ap) parts.push_back("MAP" + val(blade->ap));
        if (blade->attacks != 1) parts.push_back("MA" + val(blade->attacks));
    }
    std::sort(parts.begin(), parts.end());
    std::string s;
    for (const auto& p : parts) s += (s.empty() ? "" : " ") + p;
    return s;
}

std::optional<Unit> make(const std::string& rules, const std::string& weapon_rule) {
    std::string tail = weapon_rule.empty() ? "" : ", " + weapon_rule;
    return UnitParser::parse_unit("Test [2] Q4+ D4+ | 10pts | " + rules,
                                  "2x 12\" Gun (A1" + tail + "), 2x Blade (A1" + tail + ")", "Test");
}

}  // namespace

int main() {
    initialize_faction_rules();
    auto base = make("-", "");
    if (!base) return 1;
    std::string name;
    while (std::getline(std::cin, name)) {
        if (!name.empty() && name.back() == '\r') name.pop_back();
        if (name.empty()) continue;
        const std::string given = with_value(name);
        auto as_unit = make(given, "");
        auto as_weapon = make("-", given);
        std::cout << name << '\t' << (as_unit ? effect(*base, *as_unit) : "!unparsed") << '\t'
                  << (as_weapon ? effect(*base, *as_weapon) : "!unparsed") << '\n';
    }
    return 0;
}
