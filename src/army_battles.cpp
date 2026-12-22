// army_battles - plays whole armies against each other (see army/army_battle.hpp)
//
// Usage: army_battles <units.txt> <armies.txt> <pairs.txt> <out.tsv> [seed]
//   units.txt   loadouts, two lines each
//   armies.txt  one army per line: loadout numbers, "7>2" for a Hero (loadout 7)
//               attached to the army's entry number 2 (both count from 0)
//   pairs.txt   one line per match-up: army army games
// Output: army army games wins_a wins_b draws objectives_a objectives_b lost_a lost_b
// (objectives and points lost are averages per game)

#include "army/army_battle.hpp"
#include "army/loadout_lines.hpp"
#include "core/faction_rules.hpp"

#include <algorithm>
#include <atomic>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <thread>

using namespace battle;

namespace {

// The aura rules in a loadout's header line
std::vector<std::string> auras(const std::string& header) {
    std::vector<std::string> out;
    std::istringstream rules(header.substr(header.rfind('|') + 1));
    for (std::string r; std::getline(rules, r, ',');) {
        r.erase(0, r.find_first_not_of(' '));
        if (r.ends_with(" Aura")) out.push_back(r);
    }
    return out;
}

int run(int argc, char** argv) {
    initialize_faction_rules();
    const u64 seed = argc > 5 ? std::stoull(argv[5]) : 1;
    std::vector<Unit> units;
    const auto lines = read_loadout_lines(argv[1], "army");
    for (const auto& l : lines) {
        auto u = l.parse();
        if (!u) throw std::runtime_error("can't parse " + l.header);
        u->unit_id = static_cast<u32>(units.size());
        units.push_back(*u);
    }
    // An aura covers the model's whole unit, so a Hero and the unit it joins share theirs.
    std::map<std::pair<size_t, size_t>, Unit> joined;
    auto with_auras_of = [&](size_t id, size_t other) {
        const auto extra = auras(lines[other].header);
        if (extra.empty()) return &units[id];
        const auto found = joined.find({id, other});
        if (found != joined.end()) return &found->second;
        auto l = lines[id];
        const auto own = auras(l.header);
        for (const auto& a : extra)
            if (std::find(own.begin(), own.end(), a) == own.end()) l.header += ", " + a;
        auto u = l.parse();
        if (!u) throw std::runtime_error("can't parse " + l.header);
        u->unit_id = units[id].unit_id;
        return &joined.emplace(std::pair{id, other}, *u).first->second;
    };

    std::vector<std::vector<ArmyEntry>> armies;
    {
        std::ifstream in(argv[2]);
        for (std::string line; std::getline(in, line);) {
            std::vector<ArmyEntry> army;
            std::vector<size_t> ids;
            std::istringstream words(line);
            for (std::string w; words >> w;) {
                const auto at = w.find('>');
                const size_t id = std::stoul(w.substr(0, at));
                if (id >= units.size()) throw std::runtime_error("no such loadout: " + w);
                ids.push_back(id);
                army.push_back({&units[id], at == w.npos ? -1 : std::stoi(w.substr(at + 1))});
            }
            for (const auto& e : army)
                if (e.host >= int(army.size()) || (e.host >= 0 && army[size_t(e.host)].host >= 0))
                    throw std::runtime_error("bad attachment in: " + line);
            for (size_t i = 0; i < army.size(); ++i) {
                if (army[i].host < 0) continue;
                const auto h = static_cast<size_t>(army[i].host);
                army[i].unit = with_auras_of(ids[i], ids[h]);
                army[h].unit = with_auras_of(ids[h], ids[i]);
            }
            armies.push_back(std::move(army));
        }
    }
    struct Pair { size_t a, b; u32 games; };
    std::vector<Pair> pairs;
    {
        std::ifstream in(argv[3]);
        for (Pair p; in >> p.a >> p.b >> p.games;) {
            if (p.a >= armies.size() || p.b >= armies.size()) throw std::runtime_error("no such army in the pairs");
            pairs.push_back(p);
        }
    }
    std::vector<std::string> rows(pairs.size());
    std::atomic<size_t> next{0};
    std::vector<std::thread> pool;
    for (u32 t = 0; t < std::max(1u, std::thread::hardware_concurrency()); ++t)
        pool.emplace_back([&] {
            for (size_t i; (i = next++) < pairs.size();) {
                const auto& p = pairs[i];
                DiceRoller dice(seed * 1000003 + i);
                ArmyBattle battle(dice);
                int wins[2] = {0, 0}, draws = 0;
                f64 objectives[2] = {0, 0}, lost[2] = {0, 0};
                for (u32 g = 0; g < p.games; ++g) {
                    const bool swap = g % 2;
                    const auto r = swap ? battle.play(armies[p.b], armies[p.a]) : battle.play(armies[p.a], armies[p.b]);
                    if (r.winner() < 0) ++draws;
                    else ++wins[r.winner() ^ int(swap)];
                    for (int k : {0, 1}) {
                        objectives[k] += r.objectives[k ^ int(swap)];
                        lost[k] += r.points_lost[k ^ int(swap)];
                    }
                }
                std::ostringstream row;
                const f64 n = std::max(1u, p.games);
                row << p.a << '\t' << p.b << '\t' << p.games << '\t' << wins[0] << '\t' << wins[1] << '\t' << draws << '\t'
                    << objectives[0] / n << '\t' << objectives[1] / n << '\t' << lost[0] / n << '\t' << lost[1] / n;
                rows[i] = row.str();
            }
        });
    for (auto& t : pool) t.join();
    std::ofstream out(argv[4], std::ios::binary);
    for (const auto& r : rows) out << r << '\n';
    if (!out.flush()) throw std::runtime_error(std::string("cannot write ") + argv[4]);
    return 0;
}

} // namespace

int main(int argc, char** argv) {
    if (argc < 5) {
        std::cerr << "Usage: " << argv[0] << " <units.txt> <armies.txt> <pairs.txt> <out.tsv> [seed]\n";
        return 1;
    }
    try {
        return run(argc, argv);
    } catch (const std::exception& e) {
        std::cerr << "army_battles: " << e.what() << '\n';
        return 1;
    }
}
