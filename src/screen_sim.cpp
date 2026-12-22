// screen_sim - screening round for loadout sets too big for all-vs-all
//
// Every loadout plays a fixed panel of opponents (each unit's cheapest, middle
// and most expensive loadout) instead of every other loadout. The best few
// loadouts of each unit are then written to a small finals file, which
// batch_sim can play all-vs-all.
//
// batch_sim keeps every unit in memory (about 9 KB each, so ~85 GB for 9.4M
// loadouts). This tool streams the input three times instead:
//   1. parse every loadout, note its points and whether it can be ranked, and
//      choose the panel;
//   2. play every loadout against the panel, saving results as it goes so an
//      interrupted run continues where it stopped;
//   3. write the finalists: most wins, ties broken by damage.
// See docs/SCREENING.md.

#include "core/faction_rules.hpp"
#include "core/ruleset.hpp"
#include "engine/dice.hpp"
#include "engine/game_runner.hpp"
#include "parser/unit_parser.hpp"
#include "pipeline/loadout_reader.hpp"

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <chrono>
#include <cmath>
#include <exception>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <map>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <tuple>
#include <unordered_map>
#include <vector>

using namespace battle;
namespace fs = std::filesystem;

namespace {

struct Options {
    std::string input;
    std::string output;      // prefix for every output file
    u32 top = 5;             // finalists per unit
    u32 matches = 1;         // matches against each panel opponent
    u32 threads = 0;
    u64 seed = 1;
    bool fresh = false;
    bool panel_only = false;
};

struct Loadout {
    std::string faction, header, weapons;
};

// Pairs header and weapons lines the way UnitParser does.
class PairSink : public loadouts::LineSink {
public:
    explicit PairSink(std::function<void(Loadout&&)> f) : handler_(std::move(f)) {}
    void begin_group(const std::string& faction) override { faction_ = faction; header_.clear(); }
    void line(std::string_view text) override {
        while (!text.empty() && (text.back() == '\r' || text.back() == ' ')) text.remove_suffix(1);
        if (text.empty()) { header_.clear(); return; }
        if (text.find('[') != text.npos && text.find(']') != text.npos && text.find("pts") != text.npos) {
            header_ = text;
        } else if (!header_.empty()) {
            handler_({faction_, header_, std::string(text)});
            header_.clear();
        }
    }
    void end_group() override { header_.clear(); }
private:
    std::function<void(Loadout&&)> handler_;
    std::string faction_, header_;
};

void read_loadouts(const std::string& path, std::function<void(Loadout&&)> handler) {
    std::ifstream probe(path, std::ios::binary);
    if (!probe) throw std::runtime_error("cannot open " + path);
    char c = 0;
    while (probe.get(c) && (std::isspace(static_cast<unsigned char>(c)) || (c & 0x80))) {}
    PairSink sink(std::move(handler));
    if (c == '{') loadouts::JsonStream(path).run(sink);
    else loadouts::read_text(path, fs::path(path).stem().string(), sink);
}

// Hands the input to `work` in slabs, so only one slab is in memory.
void for_each_slab(const std::string& path, size_t slab_size,
                   const std::function<void(u64 first, std::vector<Loadout>&)>& work) {
    std::vector<Loadout> slab;
    u64 first = 0;
    read_loadouts(path, [&](Loadout&& l) {
        slab.push_back(std::move(l));
        if (slab.size() < slab_size) return;
        work(first, slab);
        first += slab.size();
        slab.clear();
    });
    if (!slab.empty()) work(first, slab);
}

void parallel_for(u32 threads, size_t count, const std::function<void(size_t)>& body) {
    std::atomic<size_t> next{0};
    std::exception_ptr error;
    std::mutex error_mutex;
    std::vector<std::thread> pool;
    for (u32 t = 0; t < std::min<size_t>(threads, count); ++t)
        pool.emplace_back([&] {
            try {
                for (size_t i; (i = next++) < count;) body(i);
            } catch (...) {
                std::lock_guard lock(error_mutex);
                if (!error) error = std::current_exception();
                next = count;
            }
        });
    for (auto& t : pool) t.join();
    if (error) std::rethrow_exception(error);
}

u64 fnv(std::string_view s, u64 h = 14695981039346656037ULL) {
    for (unsigned char c : s) h = (h ^ c) * 1099511628211ULL;
    return h;
}

u64 mix(u64 x) {  // splitmix64
    x += 0x9E3779B97F4A7C15ULL;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
    return x ^ (x >> 31);
}

std::string unit_name(const std::string& header) { return header.substr(0, header.find(" [")); }

struct UnitGroup {
    std::string faction, name;
    std::map<u16, u32> points;       // points -> rankable loadouts at that price
    u64 rankable = 0;
};

struct Info {                        // per loadout, in file order
    u32 unit = 0;
    u16 points = 0;
    bool ranked = false, armed = false;
};

struct Record {                      // one per loadout in the .screen.bin file
    u32 wins = 0, draws = 0;
};
static_assert(sizeof(Record) == 8);

struct Damage {                      // wounds against the whole panel
    u64 dealt = 0, taken = 0, games = 0;
    // Per game: a match runs two or three games, and needing the third is no merit.
    f64 dealt_per_game() const { return f64(dealt) / f64(std::max<u64>(games, 1)); }
    f64 taken_per_game() const { return f64(taken) / f64(std::max<u64>(games, 1)); }
};

struct FileHeader {
    std::array<char, 8> magic{'S', 'C', 'R', 'E', 'E', 'N', '0', '1'};
    u64 fingerprint = 0;             // input, panel, matches, seed and rules
};
static_assert(sizeof(FileHeader) == 16);

std::string duration(f64 s) {
    std::ostringstream o;
    if (s >= 3600) o << static_cast<u64>(s / 3600) << "h " << static_cast<u64>(s / 60) % 60 << "m";
    else if (s >= 60) o << static_cast<u64>(s / 60) << "m " << static_cast<u64>(s) % 60 << "s";
    else o << static_cast<u64>(s) << "s";
    return o.str();
}

void json_string(std::ostream& out, std::string_view s) {
    out << '"';
    for (char c : s) {
        if (c == '"' || c == '\\') out << '\\' << c;
        else if (static_cast<unsigned char>(c) < 0x20)
            out << "\\u" << std::hex << std::setw(4) << std::setfill('0') << int(c) << std::dec << std::setfill(' ');
        else out << c;
    }
    out << '"';
}

// Same {"factions": [{"name", "units": [lines]}]} layout as the reducers.
void write_factions(const std::string& path, const std::vector<Loadout>& list) {
    std::vector<std::string> order;
    std::unordered_map<std::string, std::vector<const Loadout*>> by_faction;
    for (const auto& l : list) {
        auto& v = by_faction[l.faction];
        if (v.empty()) order.push_back(l.faction);
        v.push_back(&l);
    }
    std::ofstream out(path, std::ios::binary);
    out << "{\n  \"factions\": [";
    for (size_t f = 0; f < order.size(); ++f) {
        out << (f ? ",\n" : "\n") << "    {\n      \"name\": ";
        json_string(out, order[f]);
        out << ",\n      \"units\": [";
        bool first = true;
        for (const Loadout* l : by_faction[order[f]]) {
            out << (first ? "\n        " : ",\n        ");
            first = false;
            json_string(out, l->header);
            out << ",\n        ";
            json_string(out, l->weapons);
            out << ",\n        \"\"";
        }
        out << "\n      ]\n    }";
    }
    out << "\n  ]\n}\n";
    if (!out) throw std::runtime_error("cannot write " + path);
}

// logit(win rate) ~ a + b log(points) + c log(points)^2, every unit counting equally.
struct CostCurve {
    std::array<f64, 3> beta{};
    f64 at(u16 points) const {
        const f64 x = std::log(std::max<f64>(points, 1)) - 5;
        return beta[0] + beta[1] * x + beta[2] * x * x;
    }
    void fit(const std::function<void(const std::function<void(u16, f64, f64)>&)>& each) {
        f64 m[3][4] = {};
        each([&](u16 points, f64 y, f64 w) {
            const f64 x = std::log(std::max<f64>(points, 1)) - 5;
            const f64 v[3] = {1, x, x * x};
            for (int i = 0; i < 3; ++i) {
                for (int j = 0; j < 3; ++j) m[i][j] += w * v[i] * v[j];
                m[i][3] += w * v[i] * y;
            }
        });
        for (int i = 0; i < 3; ++i) m[i][i] += 1e-9;   // stays solvable with few price levels
        for (int i = 0; i < 3; ++i)
            for (int r = 0; r < 3; ++r) {
                if (r == i) continue;
                const f64 k = m[r][i] / m[i][i];
                for (int c = i; c < 4; ++c) m[r][c] -= k * m[i][c];
            }
        for (int i = 0; i < 3; ++i) beta[i] = m[i][3] / m[i][i];
    }
};

void usage(const char* prog) {
    std::cout
        << "screen_sim - every loadout against a fixed panel, then the best per unit to a finals file\n\n"
        << "Usage: " << prog << " <loadouts.json|.txt> [options]\n\n"
        << "The panel is each unit's cheapest, middle and most expensive loadout.\n"
        << "The best are the loadouts that win most. Ties go to the one that deals the most\n"
        << "damage, then takes the least, then wins most for its points.\n\n"
        << "Options:\n"
        << "  -o, --output <prefix>  Prefix of the output files (default: the input without extension)\n"
        << "  --top <n>              Finalists per unit (default: 5)\n"
        << "  -n <count>             Matches against each panel opponent (default: 1, best of 3 each)\n"
        << "  -t <threads>           Threads (default: all)\n"
        << "  --seed <n>             Dice seed (default: 1); the same seed gives the same results\n"
        << "  --panel-only           Write the panel and stop\n"
        << "  --fresh                Start over instead of continuing an interrupted run\n"
        << "  -h, --help             Show this help\n\n"
        << "Writes:\n"
        << "  <prefix>.panel.json      the opponents\n"
        << "  <prefix>.screen.bin      wins of every loadout (also the resume point)\n"
        << "  <prefix>.finalists.json  the best loadouts of each unit, input for batch_sim\n"
        << "  <prefix>.finalists.tsv   their screening results\n"
        << "  <prefix>.excluded.tsv    units with loadouts the simulator can't rank, and why\n";
}

bool number(const std::string& s, u64 max, u64& out) {
    if (s.empty() || s.size() > 18 || s.find_first_not_of("0123456789") != s.npos) return false;
    out = std::stoull(s);
    return out <= max;
}

int run(const Options& opt) {
    initialize_faction_rules();
    const auto file = [&](const char* suffix) { return opt.output + suffix; };
    using Clock = std::chrono::steady_clock;
    const auto since = [](Clock::time_point t) { return std::chrono::duration<f64>(Clock::now() - t).count(); };

    // ---- 1. Points and ranking checks for every loadout
    std::cout << "Reading " << opt.input << "\n" << std::flush;
    auto start = Clock::now();
    std::vector<Info> info;
    std::vector<UnitGroup> units;
    std::unordered_map<std::string, u32> unit_index;
    std::map<std::tuple<std::string, std::string, std::string>, u64> excluded;
    u64 fingerprint = fnv(ruleset_revision);
    u64 old_fingerprint = fnv(previous_ruleset_revision);
    for_each_slab(opt.input, 100000, [&](u64, std::vector<Loadout>& slab) {
        struct Parsed { u16 points = 0; bool armed = false; std::string issue; };
        std::vector<Parsed> parsed(slab.size());
        parallel_for(opt.threads, slab.size(), [&](size_t i) {
            auto unit = UnitParser::parse_unit(slab[i].header, slab[i].weapons, slab[i].faction);
            if (!unit) { parsed[i].issue = "could not be parsed"; return; }
            parsed[i] = {unit->points_cost, unit->weapon_count > 0, std::string(unit->ranking_issue())};
        });
        for (size_t i = 0; i < slab.size(); ++i) {
            const auto& l = slab[i];
            const std::string name = unit_name(l.header);
            auto [it, added] = unit_index.try_emplace(l.faction + '\t' + name, static_cast<u32>(units.size()));
            if (added) units.push_back({l.faction, name, {}, 0});
            const bool ranked = parsed[i].issue.empty();
            info.push_back({it->second, parsed[i].points, ranked, parsed[i].armed});
            if (ranked) {
                ++units[it->second].points[parsed[i].points];
                ++units[it->second].rankable;
            } else {
                ++excluded[{l.faction, name, parsed[i].issue}];
            }
            for (u64* f : {&fingerprint, &old_fingerprint}) *f = fnv(l.weapons, fnv(l.header, fnv(l.faction, *f)));
        }
    });
    u64 total = 0;
    size_t playable = 0;
    for (const auto& u : units) { total += u.rankable; playable += u.rankable > 0; }
    std::cout << "  " << info.size() << " loadouts of " << units.size() << " units in "
              << duration(since(start)) << "; " << total << " can be ranked (" << playable << " units)\n";
    {
        std::ofstream out(file(".excluded.tsv"));
        out << "faction\tunit\tloadouts\treason\n";
        for (const auto& [key, n] : excluded)
            out << std::get<0>(key) << '\t' << std::get<1>(key) << '\t' << n << '\t' << std::get<2>(key) << '\n';
        if (!out) throw std::runtime_error("cannot write " + file(".excluded.tsv"));
    }
    if (total == 0) throw std::runtime_error("no loadout in the input can be ranked");

    // ---- Panel: cheapest, middle and most expensive loadout of each unit.
    // When several loadouts share the price, a hash picks one: arbitrary, but the
    // same one every time.
    struct Pick { u64 hash = ~0ULL; Loadout loadout; bool set = false; };
    std::vector<std::array<Pick, 3>> picks(units.size());
    std::vector<std::array<u16, 3>> targets(units.size());
    for (size_t u = 0; u < units.size(); ++u) {
        if (!units[u].rankable) continue;
        u64 seen = 0;
        u16 middle = 0;
        for (auto [points, n] : units[u].points)
            if ((seen += n) * 2 >= units[u].rankable) { middle = points; break; }
        targets[u] = {units[u].points.begin()->first, middle, units[u].points.rbegin()->first};
    }
    for_each_slab(opt.input, 100000, [&](u64 first, std::vector<Loadout>& slab) {
        for (size_t i = 0; i < slab.size(); ++i) {
            const Info& in = info[first + i];
            if (!in.ranked) continue;
            const auto& t = targets[in.unit];
            const int slot = in.points == t[0] ? 0 : in.points == t[1] ? 1 : in.points == t[2] ? 2 : -1;
            if (slot < 0) continue;
            auto& p = picks[in.unit][slot];
            const u64 h = mix(fnv(slab[i].weapons, fnv(slab[i].header)));
            if (!p.set || h < p.hash) p = {h, slab[i], true};
        }
    });
    std::vector<Loadout> panel_lines;
    std::vector<Unit> panel;
    for (auto& unit : picks)
        for (auto& p : unit)
            if (p.set) {
                panel.push_back(*UnitParser::parse_unit(p.loadout.header, p.loadout.weapons, p.loadout.faction));
                panel.back().unit_id = static_cast<u32>(panel.size() - 1);
                for (u64* f : {&fingerprint, &old_fingerprint}) *f = fnv(p.loadout.weapons, fnv(p.loadout.header, *f));
                panel_lines.push_back(std::move(p.loadout));
            }
    picks.clear();
    write_factions(file(".panel.json"), panel_lines);
    const u64 per_loadout = static_cast<u64>(panel.size()) * opt.matches;
    std::cout << "Panel: " << panel.size() << " opponents (" << file(".panel.json") << ")\n"
              << "Screening: " << total << " loadouts x " << per_loadout << " matches = "
              << std::fixed << std::setprecision(2) << f64(total) * f64(per_loadout) / 1e9 << " billion\n";
    if (opt.panel_only) return 0;

    // ---- 2. Screening
    for (u64* f : {&fingerprint, &old_fingerprint}) *f = mix(*f ^ mix(opt.matches) ^ mix(mix(opt.seed)));
    // Loadout i against the whole panel. The dice depend only on i and the seed.
    const auto screen = [&](u64 i, const Unit& unit, Damage* damage = nullptr) {
        DiceRoller dice(mix(opt.seed ^ mix(i + 1)));
        GameRunner runner(dice);
        Record mine;
        for (size_t o = 0; o < panel.size(); ++o)
            for (u32 r = 0; r < opt.matches; ++r) {
                // Alternate seats, so going first or second favours nobody.
                const bool swap = (o + r) % 2;
                const auto m = swap ? runner.run_match(panel[o], unit) : runner.run_match(unit, panel[o]);
                if (m.overall_winner == GameWinner::Draw) ++mine.draws;
                else if ((m.overall_winner == GameWinner::UnitB) == swap) ++mine.wins;
                if (damage) {
                    damage->dealt += swap ? m.total_wounds_dealt_b : m.total_wounds_dealt_a;
                    damage->taken += swap ? m.total_wounds_dealt_a : m.total_wounds_dealt_b;
                    damage->games += m.games_played;
                }
            }
        return mine;
    };
    const std::string bin = file(".screen.bin");
    std::vector<Record> results;
    results.reserve(info.size());
    if (!opt.fresh && fs::exists(bin)) {
        std::ifstream in(bin, std::ios::binary);
        FileHeader h;
        in.read(reinterpret_cast<char*>(&h), sizeof(h));
        const bool update = in && h.magic == FileHeader{}.magic && h.fingerprint == old_fingerprint;
        if (!in || h.magic != FileHeader{}.magic || (h.fingerprint != fingerprint && !update))
            throw std::runtime_error(bin + " is from a run with other loadouts, rules or options. "
                                     "Use --fresh to replace it, or -o for another name.");
        results.resize(std::min<u64>((fs::file_size(bin) - sizeof(h)) / sizeof(Record), info.size()));
        in.read(reinterpret_cast<char*>(results.data()), std::streamsize(results.size() * sizeof(Record)));
        in.close();
        if (update) {
            // Made before Buffs, Marks and Debuffs became single use. Their effect on
            // everyone else (through the few panel opponents that have them) is far below
            // the dice noise, so only the loadouts that have one are played again.
            std::cout << "This screening was made before Buffs, Marks and Debuffs became single use.\n"
                      << "Playing the loadouts that have one again and keeping the other results "
                      << "(--fresh plays all of them again)\n" << std::flush;
            std::atomic<u64> replayed{0};
            start = Clock::now();
            for_each_slab(opt.input, 100000, [&](u64 first, std::vector<Loadout>& slab) {
                parallel_for(opt.threads, slab.size(), [&](size_t i) {
                    if (first + i >= results.size() || !info[first + i].ranked) return;
                    const Unit unit = *UnitParser::parse_unit(slab[i].header, slab[i].weapons, slab[i].faction);
                    if (!changed_since_previous_ruleset(unit)) return;
                    results[first + i] = screen(first + i, unit);
                    ++replayed;
                });
            });
            h.fingerprint = fingerprint;
            const std::string temp = bin + ".new";   // the old file stays valid until this one is complete
            std::ofstream out(temp, std::ios::binary | std::ios::trunc);
            out.write(reinterpret_cast<const char*>(&h), sizeof(h));
            out.write(reinterpret_cast<const char*>(results.data()), std::streamsize(results.size() * sizeof(Record)));
            out.close();
            if (!out) throw std::runtime_error("cannot write " + temp + " (disk full?)");
            fs::rename(temp, bin);
            std::cout << "  " << replayed << " loadouts played again in " << duration(since(start)) << "\n";
        }
        fs::resize_file(bin, sizeof(h) + results.size() * sizeof(Record));   // drop a half-written record
        std::cout << "Continuing: " << results.size() << " of " << info.size() << " loadouts already done\n";
    } else {
        FileHeader h;
        h.fingerprint = fingerprint;
        std::ofstream out(bin, std::ios::binary | std::ios::trunc);
        out.write(reinterpret_cast<const char*>(&h), sizeof(h));
        if (!out) throw std::runtime_error("cannot write " + bin);
    }
    u64 done = 0;   // rankable loadouts done, for the progress line
    for (size_t i = 0; i < results.size(); ++i) done += info[i].ranked;
    const u64 done_at_start = done;
    std::ofstream out(bin, std::ios::binary | std::ios::app);
    start = Clock::now();
    // A slab is about 10M matches: seconds of work, and at most that much is lost
    // when a run is stopped.
    const size_t slab_size = std::clamp<u64>(10'000'000 / per_loadout, 64, 100000);
    if (results.size() < info.size())
        for_each_slab(opt.input, slab_size, [&](u64 first, std::vector<Loadout>& slab) {
            if (first + slab.size() <= results.size()) return;
            const size_t skip = results.size() > first ? results.size() - first : 0;
            std::vector<Record> rec(slab.size());
            parallel_for(opt.threads, slab.size() - skip, [&](size_t k) {
                const size_t i = k + skip;
                if (!info[first + i].ranked) return;
                const Unit unit = *UnitParser::parse_unit(slab[i].header, slab[i].weapons, slab[i].faction);
                rec[i] = screen(first + i, unit);
            });
            out.write(reinterpret_cast<const char*>(rec.data() + skip),
                      std::streamsize((rec.size() - skip) * sizeof(Record)));
            out.flush();
            if (!out) throw std::runtime_error("cannot write " + bin + " (disk full?)");
            results.insert(results.end(), rec.begin() + std::ptrdiff_t(skip), rec.end());
            for (size_t i = skip; i < slab.size(); ++i) done += info[first + i].ranked;
            const f64 rate = f64(done - done_at_start) / std::max(since(start), 1e-9);
            std::cout << "  " << std::setprecision(1) << 100.0 * f64(done) / f64(total) << "%  "
                      << done << "/" << total << " loadouts  " << std::setprecision(0)
                      << rate * f64(per_loadout) << " matches/s";
            if (rate > 0) std::cout << "  " << duration(f64(total - done) / rate) << " left";
            std::cout << "\n" << std::flush;
        });
    out.close();
    if (results.size() != info.size()) throw std::runtime_error("the input changed during the run");

    // ---- 3. Finalists: most wins, then most damage dealt, least damage taken, and
    // last the win rate above what the points buy
    const auto strength = [&](size_t i) {   // log odds of winning, kept finite at 0% and 100%
        const f64 w = results[i].wins + 0.5 * results[i].draws;
        return std::log((w + 0.5) / (f64(per_loadout) - w + 0.5));
    };
    CostCurve curve;
    curve.fit([&](const std::function<void(u16, f64, f64)>& add) {
        for (size_t i = 0; i < info.size(); ++i)
            if (info[i].ranked && info[i].armed)
                add(info[i].points, strength(i), 1.0 / f64(units[info[i].unit].rankable));
    });
    std::vector<std::vector<size_t>> best(units.size());
    for (size_t i = 0; i < info.size(); ++i)
        if (info[i].ranked) best[info[i].unit].push_back(i);
    // The results file has no damage. The dice of a loadout are fixed, so playing the
    // same matches again gives it, and only loadouts that can still make the cut need it.
    std::unordered_map<size_t, Damage> damage;
    for (auto& v : best) {
        if (v.size() > opt.top) {
            const auto more_wins = [&](size_t a, size_t b) { return results[a].wins > results[b].wins; };
            std::nth_element(v.begin(), v.begin() + (opt.top - 1), v.end(), more_wins);
            const u32 cut = results[v[opt.top - 1]].wins;
            std::erase_if(v, [&](size_t i) { return results[i].wins < cut; });
        }
        for (size_t i : v) damage[i];
    }
    std::cout << "Playing " << damage.size() << " loadouts again to measure their damage\n" << std::flush;
    std::atomic<u64> changed{0};
    for_each_slab(opt.input, 100000, [&](u64 first, std::vector<Loadout>& slab) {
        std::vector<size_t> wanted;
        for (size_t i = 0; i < slab.size(); ++i)
            if (damage.contains(first + i)) wanted.push_back(i);
        parallel_for(opt.threads, wanted.size(), [&](size_t k) {
            const size_t i = wanted[k];
            const Unit unit = *UnitParser::parse_unit(slab[i].header, slab[i].weapons, slab[i].faction);
            const Record again = screen(first + i, unit, &damage.at(first + i));
            const Record& saved = results[first + i];
            if (again.wins != saved.wins || again.draws != saved.draws) ++changed;
        });
    });
    if (changed)
        std::cout << "  Note: " << changed << " of them won a different number of matches than in the saved\n"
                  << "  results (made by another build of the simulator). The saved wins are used.\n";
    const auto better = [&](size_t a, size_t b) {
        if (results[a].wins != results[b].wins) return results[a].wins > results[b].wins;
        const Damage &da = damage.at(a), &db = damage.at(b);
        if (da.dealt_per_game() != db.dealt_per_game()) return da.dealt_per_game() > db.dealt_per_game();
        if (da.taken_per_game() != db.taken_per_game()) return da.taken_per_game() < db.taken_per_game();
        const f64 va = strength(a) - curve.at(info[a].points), vb = strength(b) - curve.at(info[b].points);
        return va != vb ? va > vb : a < b;
    };
    for (auto& v : best) {
        std::sort(v.begin(), v.end(), better);
        if (v.size() > opt.top) v.resize(opt.top);
    }
    std::unordered_map<u64, u32> rank;
    for (const auto& v : best)
        for (size_t r = 0; r < v.size(); ++r) rank[v[r]] = static_cast<u32>(r + 1);

    std::vector<Loadout> finalists;
    std::ofstream tsv(file(".finalists.tsv"), std::ios::binary);
    tsv << "faction\tunit\trank_in_unit\tpoints\twin_rate\texpected_win_rate\tvalue_pp\tdamage_dealt\tdamage_taken\tunit_loadouts\theader\tweapons\n";
    for_each_slab(opt.input, 100000, [&](u64 first, std::vector<Loadout>& slab) {
        for (size_t i = 0; i < slab.size(); ++i) {
            auto it = rank.find(first + i);
            if (it == rank.end()) continue;
            const Info& in = info[first + i];
            const Record& r = results[first + i];
            const f64 win = 100.0 * r.wins / f64(per_loadout);
            const f64 expected = 100.0 / (1.0 + std::exp(-curve.at(in.points)));
            tsv << slab[i].faction << '\t' << units[in.unit].name << '\t' << it->second << '\t' << in.points
                << '\t' << std::fixed << std::setprecision(2) << win << '\t' << expected << '\t' << win - expected
                << '\t' << damage.at(first + i).dealt_per_game() << '\t' << damage.at(first + i).taken_per_game()
                << '\t' << units[in.unit].rankable << '\t' << slab[i].header << '\t' << slab[i].weapons << '\n';
            finalists.push_back(std::move(slab[i]));
        }
    });
    if (!tsv) throw std::runtime_error("cannot write " + file(".finalists.tsv"));
    write_factions(file(".finalists.json"), finalists);
    std::cout << "Finalists: " << finalists.size() << " loadouts of " << playable << " units ("
              << file(".finalists.json") << ")\n\nNext, the finals (all-vs-all):\n  batch_sim \""
              << file(".finalists.json") << "\" -n 10 -o finals.bin\n";
    return 0;
}

} // namespace

int main(int argc, char** argv) {
    Options opt;
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        const auto count = [&](u64 min, u64 max, u64& v) {
            if (i + 1 < argc && number(argv[++i], max, v) && v >= min) return true;
            std::cerr << "Error: " << arg << " needs a whole number from " << min << " to " << max << "\n";
            return false;
        };
        u64 v = 0;
        if (arg == "-h" || arg == "--help") { usage(argv[0]); return 0; }
        else if ((arg == "-o" || arg == "--output") && i + 1 < argc) opt.output = argv[++i];
        else if (arg == "--top") { if (!count(1, 10000, v)) return 1; opt.top = u32(v); }
        else if (arg == "-n") { if (!count(1, 100000, v)) return 1; opt.matches = u32(v); }
        else if (arg == "-t") { if (!count(1, 1024, v)) return 1; opt.threads = u32(v); }
        else if (arg == "--seed") { if (!count(0, 999999999999999999ULL, v)) return 1; opt.seed = v; }
        else if (arg == "--fresh") opt.fresh = true;
        else if (arg == "--panel-only") opt.panel_only = true;
        else if (!arg.empty() && arg[0] != '-' && opt.input.empty()) opt.input = arg;
        else { std::cerr << "Error: unknown or incomplete option '" << arg << "' (see --help)\n"; return 1; }
    }
    if (opt.input.empty()) { usage(argv[0]); return 1; }
    if (opt.output.empty()) opt.output = fs::path(opt.input).replace_extension().string();
    if (!opt.threads) opt.threads = std::max(1u, std::thread::hardware_concurrency());
    try {
        return run(opt);
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << "\n";
        return 1;
    }
}
