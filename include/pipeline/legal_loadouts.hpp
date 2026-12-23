#pragma once

// Expands one Army Forge unit into every loadout Army Forge lets you build.
//
// Upgrades are taken one at a time, the way a player clicks them, and each one is
// checked against what the unit carries at that moment: a weapon can only be replaced
// while it is there, and each section's limits ("up to two", "one of each") hold. The
// rules follow Army Forge's own list builder.

#include "pipeline/opr_pipeline.hpp"

#include <cstddef>
#include <map>
#include <string>
#include <vector>

namespace battle::pipeline {

struct LegalLoadout {
    int points = 0;
    // Unit rules plus equipment rules, Tough added up. "1x Tough(3)": only one model has it.
    std::vector<std::string> rules;
    std::map<std::string, int> weapons;   // weapon key -> count
};

// All legal loadouts, the unit as it comes first. Loadouts with the same gear, rules
// and points are listed once. `limit` stops after that many (0 = no limit).
// `unmatched` receives upgrade targets that no equipment of the unit is called.
std::vector<LegalLoadout> expand_legal_loadouts(const UnitData& unit, size_t limit = 0,
                                                std::vector<std::string>* unmatched = nullptr);

} // namespace battle::pipeline
