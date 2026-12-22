#pragma once
#include "core/unit.hpp"
#include <algorithm>
#include <fstream>
#include <stdexcept>
#include <vector>
namespace battle {
// SHA-256 of army_361.tsv followed by spells_361.inc (LF), plus a tag for each later
// change to how a rule plays, so unfinished runs don't mix results of two rulesets.
inline constexpr char ruleset_revision[] = "GF-3.6.1/c4602f369ab61316bf974b3d48ffaa77f16561f7ed0e6cdcea66254cbd3c9fc2+single-use-buffs";
// The revision before that one, and whether a unit's own rules changed since. Lets
// screen_sim update a finished run by replaying only those units.
inline constexpr char previous_ruleset_revision[] = "GF-3.6.1/c4602f369ab61316bf974b3d48ffaa77f16561f7ed0e6cdcea66254cbd3c9fc2";
inline bool changed_since_previous_ruleset(const Unit& u) { return u.single_use_count > 0; }

inline void filter_ranked(std::vector<Unit>& units, std::ostream& report) {
    const auto before = units.size();
    report << "id\tbook\tunit\treason\n";
    units.erase(std::remove_if(units.begin(), units.end(), [&](const Unit& u) {
        auto issue = u.ranking_issue();
        if (issue.empty()) return false;
        report << u.unit_id << '\t' << u.faction.view() << '\t' << u.name.view()
               << '\t' << issue << '\n';
        return true;
    }), units.end());
    report << "# excluded\t" << before - units.size() << '\n';
}

inline bool compatible_ruleset(const std::string& output) {
    std::string previous;
    return std::getline(std::ifstream(output + ".ruleset"), previous) && previous == ruleset_revision;
}

inline void validate_batch(const std::vector<Unit>& a, const std::vector<Unit>& b,
                           const std::string& output, bool resume = false) {
    for (auto list : {&a, &b}) {
        for (const Unit& u : *list) {
            auto issue = u.ranking_issue();
            if (!issue.empty())
                throw std::invalid_argument(std::string(u.faction.view()) + " / " +
                    std::to_string(u.unit_id) + " / " + std::string(issue));
        }
    }
    auto path = output + ".ruleset";
    if (resume && std::ifstream(output).good()) {
        if (!compatible_ruleset(output))
            throw std::runtime_error("Missing or incompatible ruleset for resume");
        return;
    }
    if (!(std::ofstream(path) << ruleset_revision << std::endl))
        throw std::runtime_error("Cannot write ruleset revision");
}
} // namespace battle
