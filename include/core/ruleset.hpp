#pragma once
#include "core/unit.hpp"
#include <algorithm>
#include <fstream>
#include <stdexcept>
#include <vector>
namespace battle {
// Names the ruleset, so unfinished runs don't mix results of two of them: the hash the rule
// catalog had when it was pinned, plus a tag for each later change to how a rule plays.
// Rewriting the spell notes in spells_361.inc changed the files but not how anything plays,
// so the name stayed the same and older results still match. What tests/check_catalog.py
// checks is the hash of army_361.tsv followed by spells_361.inc (LF) as they are now:
// catalog sha256 0558ee9ca19f34e270f2f49daca2ea00ab1942153cf514fefcfb8a25fcdf5c56
inline constexpr char ruleset_revision[] = "GF-3.6.1/c4602f369ab61316bf974b3d48ffaa77f16561f7ed0e6cdcea66254cbd3c9fc2+single-use-buffs+every-weapon+audit-19+second-check-8+third-check+small-items+fourth-check+melee-morale+single-models";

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
