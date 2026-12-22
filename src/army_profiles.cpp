// army_profiles - what each loadout does to each kind of enemy
//
// Plays every loadout against a field of typical units, each tagged with an enemy
// type (hordes, infantry, ...), and writes per type how many enemy points the
// loadout removes, how often it ends up holding the objective, and how much of
// itself it loses. The army list builder combines these into army strength.
//
// Usage: army_profiles <field.txt> <field.types> <games> <out.tsv> <loadouts.txt>...
//   field.txt    opponents, two lines per loadout as everywhere in the simulator
//   field.types  one type number per opponent, in the same order
//   games        games against each opponent, alternating who starts
//
// Output, one row per loadout in input order:
//   file  index  points  issue  then for each type: kill  hold  lost
// kill: enemy points removed per game. Wiping out an opponent early leaves time for
//       the next one, so it counts up to twice.
// hold: share of games that end with the loadout holding the objective.
// lost: share of the loadout's own wounds lost.

#include "army/loadout_lines.hpp"
#include "core/faction_rules.hpp"
#include "engine/dice.hpp"
#include "engine/game_runner.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <string>
#include <thread>
#include <vector>

using namespace battle;

namespace {

u64 mix(u64 x) {
    x += 0x9E3779B97F4A7C15ULL;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
    return x ^ (x >> 31);
}

struct Tally { f64 kill = 0, hold = 0, lost = 0; };

void play(GameRunner& runner, const Unit& unit, const Unit& foe, u32 games, bool foe_starts, Tally& t) {
    const f64 own = unit.total_wounds(), theirs = foe.total_wounds();
    for (u32 g = 0; g < games; ++g) {
        const bool second = (g % 2) != foe_starts;
        const auto r = second ? runner.run_game(foe, unit) : runner.run_game(unit, foe);
        const auto& s = r.stats;
        const u8 foe_out = second ? r.out_round_a : r.out_round_b;
        const u8 own_out = second ? r.out_round_b : r.out_round_a;
        const f64 dealt = second ? s.wounds_dealt_b : s.wounds_dealt_a;
        const f64 taken = second ? s.wounds_dealt_a : s.wounds_dealt_b;
        t.kill += foe.points_cost * (foe_out ? std::min(2.0, f64(MAX_ROUNDS) / foe_out)
                                             : std::min(1.0, dealt / theirs));
        t.lost += own_out ? 1.0 : std::min(1.0, taken / own);
        t.hold += r.winner == (second ? GameWinner::UnitB : GameWinner::UnitA) ? 1.0
                : r.winner == GameWinner::Draw ? 0.5 : 0.0;
    }
}

int run(int argc, char** argv) {
    initialize_faction_rules();
    std::vector<Unit> field;
    for (const auto& l : read_loadout_lines(argv[1], "field")) {
        auto u = l.parse();
        if (!u || !u->ranking_issue().empty()) throw std::runtime_error("field unit can't be simulated: " + l.header);
        field.push_back(*u);
    }
    std::vector<u32> types;
    {
        std::ifstream in(argv[2]);
        for (u32 t; in >> t;) types.push_back(t);
    }
    if (types.size() != field.size() || field.empty()) throw std::runtime_error("field and types differ in length");
    const u32 type_count = *std::max_element(types.begin(), types.end()) + 1;
    std::vector<u32> per_type(type_count);
    for (u32 t : types) ++per_type[t];
    const u32 games = static_cast<u32>(std::stoul(argv[3]));
    if (!games) throw std::runtime_error("games must be at least 1");

    std::ofstream out(argv[4], std::ios::binary);
    const auto start = std::chrono::steady_clock::now();
    u64 total = 0;
    for (int f = 5; f < argc; ++f) {
        std::string name = argv[f];
        name = name.substr(name.find_last_of("/\\") + 1);
        const std::string faction = name.substr(0, name.rfind('.'));
        const auto lines = read_loadout_lines(argv[f], faction);
        std::vector<std::string> rows(lines.size());
        std::atomic<size_t> next{0};
        std::vector<std::thread> pool;
        for (u32 t = 0; t < std::max(1u, std::thread::hardware_concurrency()); ++t)
            pool.emplace_back([&] {
                for (size_t i; (i = next++) < lines.size();) {
                    const auto unit = lines[i].parse();
                    const std::string issue = unit ? std::string(unit->ranking_issue()) : "not parsed";
                    std::string row = faction + '\t' + std::to_string(i) + '\t'
                        + std::to_string(unit ? unit->points_cost : 0) + '\t' + issue;
                    if (issue.empty()) {
                        DiceRoller dice(mix(i + 1));
                        GameRunner runner(dice);
                        std::vector<Tally> tally(type_count);
                        for (size_t o = 0; o < field.size(); ++o) {
                            // With an odd number of games the opponents take turns starting.
                            play(runner, *unit, field[o], games, o % 2, tally[types[o]]);
                        }
                        char buf[64];
                        for (u32 k = 0; k < type_count; ++k) {
                            const f64 n = std::max(1.0, f64(per_type[k]) * games);   // a type may have no opponents
                            std::snprintf(buf, sizeof buf, "\t%.1f\t%.4f\t%.4f", tally[k].kill / n, tally[k].hold / n, tally[k].lost / n);
                            row += buf;
                        }
                    }
                    rows[i] = std::move(row);
                }
            });
        for (auto& t : pool) t.join();
        for (const auto& r : rows) out << r << '\n';
        total += lines.size();
        const f64 s = std::chrono::duration<f64>(std::chrono::steady_clock::now() - start).count();
        std::cerr << faction << ": " << lines.size() << " loadouts, " << static_cast<u64>(f64(total) * f64(field.size()) * games / s) << " games/s\n";
    }
    if (!out.flush()) throw std::runtime_error(std::string("cannot write ") + argv[4]);
    return 0;
}

} // namespace

int main(int argc, char** argv) {
    if (argc < 6) {
        std::cerr << "Usage: " << argv[0] << " <field.txt> <field.types> <games> <out.tsv> <loadouts.txt>...\n";
        return 1;
    }
    try {
        return run(argc, argv);
    } catch (const std::exception& e) {
        std::cerr << "army_profiles: " << e.what() << '\n';
        return 1;
    }
}
