// army_battles - plays whole armies against each other (see army/army_battle.hpp)
//
// Usage: army_battles <units.txt> <armies.txt> <pairs.txt> <out.tsv> [seed] [options]
//   units.txt   loadouts, two lines each
//   armies.txt  one army per line: loadout numbers, "7>2" for a Hero (loadout 7)
//               in the unit that is the army's entry number 2 (both count from 0)
//   pairs.txt   one line per match-up: army army games
//   --units <file>   also write what each unit did, one row per army and entry
//   --trace <file>   also write the first game of the first match-up move by move
//   --simple a|b     that side plays with the baseline AI, to test the real one
//   --no-terrain     play on an empty table
//   --threads <n>    how many cores to use (default: all); the results are the same
//   --tie-points     one more column: how many more points b lost than a in the games where both
//                    held as many objectives (0 for the other games), average over all games
//   --styles         play every match-up once per play style of side a (see play_styles() in
//                    army/army_ai.hpp) with the same dice, against side b playing to win.
//                    Both outputs get the style's number as last column and one row per style,
//                    and the units are those of side a only
// Output: army army games wins_a wins_b draws objectives_a objectives_b lost_a lost_b
// (objectives and points lost are averages per game)
// Units: army entry hero_entry games wins destroyed left held (averages per game from
// "destroyed" on; hero_entry is the Hero in the unit, -1 for none)

#include "army/army_battle.hpp"
#include "army/loadout_lines.hpp"
#include "core/faction_rules.hpp"

#include <algorithm>
#include <atomic>
#include <fstream>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>

using namespace battle;

namespace {

struct UnitTotals { int hero = -1; u64 games = 0, wins = 0; f64 destroyed = 0, left = 0, held = 0; };

int run(int argc, char** argv) {
    std::vector<std::string> args;
    std::string units_path, trace_path;
    std::array<bool, 2> simple{false, false};
    bool terrain = true, styled = false, tie_points = false;
    unsigned long threads = std::max(1u, std::thread::hardware_concurrency());
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        const auto value = [&]() -> std::string {
            if (++i >= argc) throw std::runtime_error(a + " needs a value");
            return argv[i];
        };
        if (a == "--units") units_path = value();
        else if (a == "--trace") trace_path = value();
        else if (a == "--simple") simple[value() == "b"] = true;
        else if (a == "--no-terrain") terrain = false;
        else if (a == "--styles") styled = true;
        else if (a == "--tie-points") tie_points = true;
        else if (a == "--threads") {
            const auto n = value();
            if (n.empty() || n.size() > 4 || n.find_first_not_of("0123456789") != n.npos || (threads = std::stoul(n)) == 0)
                throw std::runtime_error("--threads needs a whole number from 1 to 9999");
        }
        else if (a.starts_with("--")) throw std::runtime_error("unknown option " + a);
        else args.push_back(a);
    }
    if (args.size() < 4) throw std::runtime_error("not enough files");
    initialize_faction_rules();
    register_movement_rules();
    const u64 seed = args.size() > 4 ? std::stoull(args[4]) : 1;
    const auto lines = read_loadout_lines(args[0], "army");
    std::vector<std::vector<ArmyEntry>> armies;
    {
        std::ifstream in(args[1]);
        if (!in) throw std::runtime_error("cannot open " + args[1]);
        for (std::string line; std::getline(in, line);) {
            std::vector<ArmyEntry> army;
            std::istringstream words(line);
            for (std::string w; words >> w;) {
                const auto at = w.find('>');
                const size_t id = std::stoul(w.substr(0, at));
                if (id >= lines.size()) throw std::runtime_error("no such loadout: " + w);
                army.push_back({&lines[id], at == w.npos ? -1 : std::stoi(w.substr(at + 1))});
            }
            for (const auto& e : army)
                if (e.host >= int(army.size()) || (e.host >= 0 && army[size_t(e.host)].host >= 0))
                    throw std::runtime_error("bad attachment in: " + line);
            armies.push_back(std::move(army));
        }
    }
    struct Pair { size_t a, b; u32 games; };
    std::vector<Pair> pairs;
    {
        std::ifstream in(args[2]);
        if (!in) throw std::runtime_error("cannot open " + args[2]);
        for (Pair p; in >> p.a >> p.b >> p.games;) {
            if (p.a >= armies.size() || p.b >= armies.size()) throw std::runtime_error("no such army in the pairs");
            pairs.push_back(p);
        }
    }
    std::vector<std::string> rows(pairs.size());
    const size_t styles = styled ? play_styles().size() : 1;
    std::vector<std::vector<UnitTotals>> totals(armies.size() * styles);      // army by army, style by style
    for (size_t k = 0; k < totals.size(); ++k) totals[k].resize(armies[k / styles].size());
    std::mutex lock;
    ArmyAI::Memory memory;
    std::string error;
    std::atomic<size_t> next{0};
    std::ofstream trace;
    if (!trace_path.empty()) trace.open(trace_path);
    const auto work = [&] {
        for (size_t i; (i = next++) < pairs.size();) {
            const auto& p = pairs[i];
            const auto a = make_army(armies[p.a]), b = make_army(armies[p.b]);
            DiceRoller dice(seed * 1000003 + i);
            ArmyBattle battle(dice, a, b, simple, &memory);
            battle.terrain = terrain;
            std::ostringstream row;
            for (size_t style = 0; style < styles; ++style) {
                if (styled) {
                    dice = DiceRoller(seed * 1000003 + i);
                    battle.ai(0).weights = play_styles()[style].weights;
                }
                int wins[2] = {0, 0}, draws = 0;
                f64 objectives[2] = {0, 0}, lost[2] = {0, 0}, tied = 0;
                std::vector<UnitTotals> mine[2];
                mine[0].resize(armies[p.a].size());
                mine[1].resize(armies[p.b].size());
                for (u32 g = 0; g < p.games; ++g) {
                    battle.trace = !i && !g && !style && trace.is_open() ? &trace : nullptr;
                    const auto r = battle.play();
                    if (r.winner() < 0) {
                        ++draws;
                        tied += r.points_lost[1] - r.points_lost[0];
                    } else ++wins[r.winner()];
                    for (int k : {0, 1}) {
                        objectives[k] += r.objectives[k];
                        lost[k] += r.points_lost[k];
                    }
                    for (const auto& u : r.units) {
                        auto& t = mine[u.side][size_t(u.entry)];
                        ++t.games;
                        t.wins += r.winner() == u.side;
                        t.destroyed += u.destroyed;
                        t.left += u.left;
                        t.held += u.held;
                    }
                }
                const f64 n = std::max(1u, p.games);
                row << p.a << '\t' << p.b << '\t' << p.games << '\t' << wins[0] << '\t' << wins[1] << '\t' << draws << '\t'
                    << objectives[0] / n << '\t' << objectives[1] / n << '\t' << lost[0] / n << '\t' << lost[1] / n;
                if (tie_points) row << '\t' << tied / n;
                if (styled) row << '\t' << style << (style + 1 < styles ? "\n" : "");
                const std::lock_guard hold(lock);
                for (int k : {0, 1}) {
                    if (k && styled) break;
                    auto& all = totals[(k ? p.b : p.a) * styles + style];
                    for (const auto& u : k ? b : a) all[size_t(u.entry)].hero = u.hero_entry;
                    for (size_t e = 0; e < all.size(); ++e) {
                        const auto& t = mine[k][e];
                        all[e].games += t.games;
                        all[e].wins += t.wins;
                        all[e].destroyed += t.destroyed;
                        all[e].left += t.left;
                        all[e].held += t.held;
                    }
                }
            }
            rows[i] = row.str();
        }
    };
    std::vector<std::thread> pool;
    for (unsigned long t = 0; t < threads; ++t)
        pool.emplace_back([&] {
            try {
                work();
            } catch (const std::exception& e) {
                const std::lock_guard hold(lock);
                error = e.what();
                next = pairs.size();
            }
        });
    for (auto& t : pool) t.join();
    if (!error.empty()) throw std::runtime_error(error);
    std::ofstream out(args[3], std::ios::binary);
    for (const auto& r : rows) out << r << '\n';
    if (!out.flush()) throw std::runtime_error("cannot write " + args[3]);
    if (!units_path.empty()) {
        std::ofstream file(units_path, std::ios::binary);
        for (size_t k = 0; k < totals.size(); ++k)
            for (size_t e = 0; e < totals[k].size(); ++e) {
                const auto& t = totals[k][e];
                if (!t.games) continue;
                const f64 n = f64(t.games);
                file << k / styles << '\t' << e << '\t' << t.hero << '\t' << t.games << '\t' << t.wins << '\t' << t.destroyed / n << '\t'
                     << t.left / n << '\t' << t.held / n;
                if (styled) file << '\t' << k % styles;
                file << '\n';
            }
        if (!file.flush()) throw std::runtime_error("cannot write " + units_path);
    }
    return 0;
}

} // namespace

int main(int argc, char** argv) {
    if (argc < 5) {
        std::cerr << "Usage: " << argv[0] << " <units.txt> <armies.txt> <pairs.txt> <out.tsv> [seed]\n"
                     "       [--units <file>] [--trace <file>] [--simple a|b] [--no-terrain] [--styles] [--threads <n>]\n";
        return 1;
    }
    try {
        return run(argc, argv);
    } catch (const std::exception& e) {
        std::cerr << "army_battles: " << e.what() << '\n';
        return 1;
    }
}
