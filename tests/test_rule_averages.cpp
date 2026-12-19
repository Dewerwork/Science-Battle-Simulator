// Monte Carlo checks for the special rules fixed in the Dec 2026 v3.6.1 review.
// Each case runs many attacks through the live resolver and compares the
// average wounds with the value implied by the official rule text.
// Setup: Quality 4+, 12 attacks, against Defense 4+ and Tough(60) unless noted.
#include "engine/game_runner.hpp"
#include "parser/unit_parser.hpp"
#include <cmath>
#include <functional>
#include <iostream>
#include <string>
using namespace battle;

namespace battle {
// GameRunner befriends P2Scenarios; this is a separate executable.
struct P2Scenarios {
    DiceRoller dice{20261219};
    GameRunner game{dice, nullptr};
    GameState& s = game.state_;
    int failures = 0;

    static Unit unit(const std::string& header, const std::string& weapons) {
        auto parsed = UnitParser::parse_string(header + "\n" + weapons + "\n", "Alien Hives");
        if (parsed.units.size() != 1) throw std::runtime_error("parse failed: " + header);
        auto u = parsed.units.front();
        if (!u.input_issue.view().empty())
            throw std::runtime_error("unrecognized rule in: " + header + " / " + weapons);
        return u;
    }

    double mean(const std::string& arules, const std::string& weapon, const std::string& drules,
                bool melee, bool charge, int dist, bool moved, std::function<void(GameState&)> prep,
                std::function<double(GameState&)> measure = nullptr, int n = 20000) {
        Unit a = unit("Att [1] Q4+ D4+ | 100pts | " + arules, weapon);
        Unit b = unit("Def [1] Q4+ D4+ | 100pts | " + drules, "Fist (A1)");
        double total = 0;
        for (int i = 0; i < n; ++i) {
            s.init(a, b); s.pos_a = 0; s.pos_b = static_cast<i8>(dist);
            if (prep) prep(s);
            auto r = melee ? game.combat_.resolve_melee_phased(s.view_a(), s.view_b(), charge)
                           : game.combat_.resolve_shooting_phased(s.view_a(), s.view_b(), static_cast<i8>(dist), moved);
            total += measure ? measure(s) : r.wounds_dealt;
        }
        return total / n;
    }

    void expect(const char* name, double got, double want) {
        const bool ok = std::abs(got - want) <= std::max(0.08, 0.04 * want);
        std::cout << (ok ? "ok   " : "FAIL ") << name << ": " << got << " (expected " << want << ")\n";
        failures += !ok;
    }

    int run() {
        const std::string T = "Tough(60)";
        const std::string gun = "24\" Gun (A12";
        const std::string blade = "Blade (A12";
        auto sh = [&](const char* n, std::string ar, std::string w, std::string dr, double want,
                      int dist = 12, bool moved = false, std::function<void(GameState&)> prep = nullptr) {
            expect(n, mean(ar, gun + w + ")", dr, false, false, dist, moved, prep), want);
        };
        auto me = [&](const char* n, std::string ar, std::string w, std::string dr, double want,
                      bool charge = true, std::function<void(GameState&)> prep = nullptr) {
            expect(n, mean(ar, blade + w + ")", dr, true, charge, 1, false, prep), want);
        };
        const double base = 3.0;
        const double six_rr = 6 * (1 - (2 / 6. + 1 / 6. * 3 / 6.));  // re-roll Defense 6s
        auto shaken = [](GameState& g) { g.view_b().become_shaken(); };
        auto moved_target = [](GameState& g) { g.view_b().state->activated = true; g.view_b().state->moved = true; };

        sh("baseline", "Hero", "", T, base);
        me("Thrust charging: +1 to hit and AP(+1)", "Hero", ", Thrust", T, 12 * 4 / 6. * 4 / 6.);
        me("Thrust in Melee Aura", "Thrust in Melee Aura", "", T, 12 * 4 / 6. * 4 / 6.);
        sh("Indirect after moving: no penalty", "Hero", ", Indirect", T, base, 12, true);
        sh("Plaguebound: 6+ ignore", "Hero", "", T + ", Plaguebound", base * 5 / 6.);
        sh("Enhanced Plaguebound: 5+ ignore", "Hero", "", T + ", Plaguebound, Enhanced Plaguebound", base * 4 / 6.);
        me("Impact(3): AP 0 hits", "Impact(3)", "", T, base + 3 * 5 / 6. * 0.5);
        me("Impact(3) while Fatigued: no dice", "Impact(3)", "", T, 12 / 6. * 0.5, true,
           [](GameState& g) { g.view_a().state->is_fatigued = true; });
        me("Heavy Impact(3): AP(1) hits", "Heavy Impact(3)", "", T, base + 3 * 5 / 6. * 4 / 6.);
        sh("Fracture: 6s get AP(+2)", "Hero", ", Fracture", T, 2 * 5 / 6. + 2);
        sh("Shatter: 6s get AP(+3)", "Hero", ", Shatter", T, 2 * 5 / 6. + 2);
        sh("Puncture vs Defense 3+", "Hero", ", Puncture", T + ", Defense(3)", 12 * 0.5 * 4 / 6.);
        sh("Puncture vs Defense 4+: no AP", "Hero", ", Puncture", T, base);
        sh("Puncture ignores Regeneration", "Hero", ", Puncture", T + ", Regeneration", base);
        sh("Destructive vs unit above half", "Hero", ", Destructive", T, 12 * 0.5 * 4 / 6.);
        sh("Reap vs Shaken", "Hero", ", Reap", T, 6 * 0.75, 12, false, shaken);
        sh("Reap vs fresh unit", "Hero", ", Reap", T, base);
        sh("Hazardous: AP(4)", "Hero", ", Hazardous", T, 6 * 5 / 6.);
        expect("Hazardous: attacker takes a wound per 1",
               mean("Tough(60)", gun + ", Hazardous)", T, false, false, 12, false, nullptr,
                    [](GameState& g) { return double(g.view_a().model_wounds_taken(0)); }), 2.0);
        sh("Unstoppable ignores Fortified", "Hero", ", AP(1), Unstoppable", T + ", Fortified", 12 * 0.5 * 4 / 6.);
        sh("Ranged Shrouding Aura: no to-hit penalty", "Hero", "", T + ", Ranged Shrouding Aura", base);
        sh("Grounded Precision Aura: no terrain, no effect", "Grounded Precision Aura", "", T, base);
        sh("Ranged Slayer Aura after moving: no AP", "Ranged Slayer Aura", "", "Tough(9)", base, 12, true);
        sh("Ranged Slayer Aura on Hold: AP(+2)", "Ranged Slayer Aura", "", "Tough(9)", 12 * 0.5 * 5 / 6.);
        me("Ravage Aura grants Ravage(1)", "Ravage Aura", "", T, base + 1 / 6.);
        sh("Quick Shot Aura: no to-hit bonus", "Quick Shot Aura", "", T, base);
        sh("Quick Shot Mark: no bonus to the enemy", "Hero", "", T + ", Quick Shot Mark", base);
        sh("Guarded Buff: bearer gets +1 Defense", "Hero", "", T + ", Guarded Buff", 12 * 0.5 * 2 / 6.);
        sh("Guarded Buff: no bonus to the enemy", "Guarded Buff", "", T, base);
        sh("Entrenched Buff: -1 to hit from over 12\"", "Hero", "", T + ", Entrenched Buff", 12 * 2 / 6. * 0.5, 18);
        sh("Entrenched Buff: not within 12\"", "Hero", "", T + ", Entrenched Buff", base, 12);
        sh("Entrenched Buff: not after the target moved", "Hero", "", T + ", Entrenched Buff", base, 18, false, moved_target);
        sh("Entrenched Buff: no bonus to the enemy", "Entrenched Buff", "", T, base);
        sh("Slayer Mark: bearer gets AP(+2) vs Tough(3)+", "Slayer Mark", "", T, 12 * 0.5 * 5 / 6.);
        sh("Slayer Mark: no bonus to the enemy", "Hero", "", T + ", Slayer Mark", base);
        sh("Precision Shooting Mark: bearer +1 to hit", "Precision Shooting Mark", "", T, 4.0);
        sh("Precision Shooting Mark: no bonus to the enemy", "Hero", "", T + ", Precision Shooting Mark", base);
        sh("Piercing Shooting Mark: bearer AP(+1)", "Piercing Shooting Mark", "", T, 4.0);
        sh("Piercing Shooting Mark: no bonus to the enemy", "Hero", "", T + ", Piercing Shooting Mark", base);
        sh("Defense Debuff: target -1 Defense", "Defense Debuff", "", T, 4.0);
        sh("Defense Debuff: bearer keeps its Defense", "Hero", "", T + ", Defense Debuff", base);
        sh("Casting Buff: no to-hit bonus", "Casting Buff", "", T, base);
        (void)six_rr;

        std::cout << (failures ? "FAILED " : "All rule averages passed ") << failures << "\n";
        return failures ? 1 : 0;
    }
};
}

int main() {
    try { return battle::P2Scenarios{}.run(); }
    catch (const std::exception& e) { std::cerr << e.what() << "\n"; return 1; }
}
