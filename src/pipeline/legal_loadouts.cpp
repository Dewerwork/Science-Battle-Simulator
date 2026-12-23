#include "pipeline/legal_loadouts.hpp"

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <deque>
#include <set>
#include <stdexcept>
#include <string_view>
#include <unordered_map>
#include <unordered_set>

namespace battle::pipeline {
namespace {

// Spellings that count as the same name, so "Hand Weapons" finds "Hand Weapon".
std::set<std::string> spellings(const std::string& name) {
    const std::string n = OprPipeline::normalize_name(name);
    std::set<std::string> out{n};
    auto swap_end = [&](std::string_view end, std::string_view with) {
        if (n.size() > end.size() && n.ends_with(end))
            out.insert(n.substr(0, n.size() - end.size()) + std::string(with));
    };
    swap_end("s", "");
    swap_end("es", "");
    swap_end("ies", "y");
    swap_end("ves", "f");
    swap_end("ves", "fe");
    swap_end("ves", "ff");
    return out;
}

bool same_name(const std::set<std::string>& a, const std::set<std::string>& b) {
    return std::any_of(a.begin(), a.end(), [&](const std::string& s) { return b.count(s) > 0; });
}

// One kind of equipment. A state holds how many of each the unit has.
struct Column {
    std::set<std::string> names;
    bool is_item = false, is_rule = false;
    std::string weapon_key;                      // set for weapons
    std::vector<std::string> rules;              // set for items and bare rules
    std::vector<std::pair<size_t, int>> content; // weapons inside an item, and how many
    bool inside = false;                         // is a weapon inside an item
};

struct Target {
    std::vector<size_t> columns;                 // in the order Army Forge uses them up
    int each = 1;                                // "4x Claws" -> 4
};

struct Option {
    int points = 0;
    std::vector<std::pair<size_t, int>> gains;
};

struct Section {
    enum class Control { Radio, Check, UpDown };
    const UpgradeGroup* group = nullptr;
    Control control = Control::Radio;
    bool possible = true;                        // false: some target doesn't exist
    std::vector<Target> targets;
    std::vector<Option> options;
    size_t first_pick = 0;                       // where its options start in a state
};

class Expander {
public:
    explicit Expander(const UnitData& unit) : unit_(unit) {
        for (const auto& g : unit.gear) base_.push_back({column(g), std::max(1, g.count)});
        // Create every column before resolving targets, which may be gained later.
        for (const auto& group : unit.options) {
            Section s;
            s.group = &group;
            for (const auto& o : group.options) {
                Option option;
                option.points = o.pts;
                for (const auto& g : scanner_on_guns(o.gear)) option.gains.push_back({column(g), std::max(1, g.count)});
                s.options.push_back(std::move(option));
            }
            sections_.push_back(std::move(s));
        }
        picks_at_ = columns_.size();
        size_t next = picks_at_;
        for (auto& s : sections_) {
            s.control = control(*s.group);
            s.first_pick = next;
            next += s.options.size();
            for (const auto& t : s.group->targets) {
                s.targets.push_back(target(t));
                if (s.targets.back().columns.empty()) {
                    s.possible = false;
                    unmatched.push_back(t);
                }
            }
        }
        width_ = next;
    }

    std::vector<LegalLoadout> run(size_t limit) {
        State start(width_, '\0');
        for (const auto& [col, n] : base_) add(start, col, n);
        seen_.insert(start);
        std::deque<const State*> queue{&*seen_.begin()};
        std::unordered_set<std::string> written;
        std::vector<LegalLoadout> out;
        while (!queue.empty()) {
            const State& state = *queue.front();
            queue.pop_front();
            write(state, written, out);
            if (limit && out.size() >= limit) break;
            for (const auto& s : sections_)
                for (size_t o = 0; o < s.options.size(); ++o) {
                    State next;
                    if (!take(state, s, o, next)) continue;
                    const auto [it, added] = seen_.insert(std::move(next));
                    if (added) queue.push_back(&*it);
                }
        }
        return out;
    }

    std::vector<std::string> unmatched;

private:
    // Counts of every column, then how often each option was taken. One byte each.
    using State = std::string;

    const UnitData& unit_;
    std::vector<Column> columns_;
    std::map<std::string, size_t> index_;
    std::vector<std::pair<size_t, int>> base_;
    std::vector<Section> sections_;
    std::unordered_set<State> seen_;             // node-based: pointers into it stay valid
    size_t picks_at_ = 0, width_ = 0;

    static int at(const State& s, size_t i) { return static_cast<unsigned char>(s[i]); }
    static void set(State& s, size_t i, int n) {
        if (n < 0 || n > 255) throw std::runtime_error("equipment count out of range");
        s[i] = static_cast<char>(n);
    }

    // "Gun, Ore-Scanner (Ignores Cover when Shooting)" for one model helps that model's gun
    // only, so the rule is written on the gun.
    static std::vector<GearData> scanner_on_guns(std::vector<GearData> gear) {
        static const std::string rule = "Ignores Cover when Shooting";
        const auto is_gun = [](const GearData& g) {
            return g.kind == "weapon" && !g.weapons.empty() && g.weapons[0].range.find_first_of("123456789") != std::string::npos;
        };
        if (std::none_of(gear.begin(), gear.end(), is_gun)) return gear;
        bool found = false;
        for (auto& g : gear) if (g.kind != "weapon") found |= std::erase(g.rules, rule) > 0;
        if (found)
            for (auto& g : gear) {
                if (!is_gun(g)) continue;
                auto& rules = g.weapons[0].special_rules;
                if (std::find(rules.begin(), rules.end(), "Ignores Cover") == rules.end()) rules.push_back("Ignores Cover");
            }
        return gear;
    }

    size_t column(const GearData& g) {
        std::string id = g.kind + "|" + g.name + "|";
        if (g.kind == "weapon") id += g.weapons.at(0).to_key();
        for (const auto& r : g.rules) id += r + "|";
        if (g.kind == "item") for (const auto& w : g.weapons) id += std::to_string(w.count) + w.to_key() + "|";
        if (auto it = index_.find(id); it != index_.end()) return it->second;
        Column c;
        c.names = spellings(g.name);
        c.is_item = g.kind == "item";
        c.is_rule = g.kind == "rule";
        c.rules = g.rules;
        if (g.kind == "weapon") c.weapon_key = g.weapons.at(0).to_key();
        const size_t at_column = columns_.size();
        index_[id] = at_column;
        columns_.push_back(std::move(c));
        if (g.kind == "item")
            for (const auto& w : g.weapons) {
                Column inside;
                inside.names = spellings(w.name);
                inside.weapon_key = w.to_key();
                inside.inside = true;
                columns_[at_column].content.push_back({columns_.size(), std::max(1, w.count)});
                columns_.push_back(std::move(inside));
            }
        return at_column;
    }

    Target target(const std::string& text) const {
        Target t;
        std::string name = text;
        size_t digits = 0;
        while (digits < name.size() && std::isdigit(static_cast<unsigned char>(name[digits]))) ++digits;
        if (digits && digits + 1 < name.size() && name[digits] == 'x' && name[digits + 1] == ' ') {
            t.each = std::max(1, std::stoi(name.substr(0, digits)));
            name = name.substr(digits + 2);
        }
        const auto wanted = spellings(name);
        // Items first, then loose weapons, then weapons that are part of an item.
        for (int pass = 0; pass < 3; ++pass)
            for (size_t c = 0; c < columns_.size(); ++c) {
                const auto& col = columns_[c];
                const int kind = col.is_item ? 0 : col.inside ? 2 : 1;
                if (!col.is_rule && kind == pass && same_name(col.names, wanted)) t.columns.push_back(c);
            }
        return t;
    }

    static Section::Control control(const UpgradeGroup& g) {
        using C = Section::Control;
        const bool several = g.affects_type == "up to" || g.affects_type == "any";
        if (g.variant == "replace") return several || g.select_type == "any" ? C::UpDown : C::Radio;
        const bool select_one = g.select_type != "any" && g.select_value == 1;
        if (g.variant == "attachment")
            return g.select_type != "any" && select_one ? C::Radio : C::UpDown;
        if (select_one && g.affects_value <= 1) return g.affects_type == "any" && !g.model ? C::UpDown : C::Radio;
        if (g.limit == "one") return C::Check;
        return several || g.select_type == "up to" ? C::UpDown : C::Check;
    }

    static int available(const State& s, const Target& t) {
        int n = 0;
        for (size_t c : t.columns) n += at(s, c);
        return n;
    }

    void add(State& s, size_t col, int n) const {
        set(s, col, at(s, col) + n);
        for (const auto& [inside, each] : columns_[col].content) set(s, inside, at(s, inside) + n * each);
    }

    // Takes n of a target away. False if that would break up an item already changed.
    bool remove(State& s, const Target& t, int n) const {
        for (size_t c : t.columns) {
            const int k = std::min(n, at(s, c));
            if (!k) continue;
            for (const auto& [inside, each] : columns_[c].content) {
                if (at(s, inside) < k * each) return false;
                set(s, inside, at(s, inside) - k * each);
            }
            set(s, c, at(s, c) - k);
            n -= k;
            if (!n) return true;
        }
        return n == 0;
    }

    int taken(const State& s, const Section& sec) const {
        int n = 0;
        for (size_t o = 0; o < sec.options.size(); ++o) n += at(s, sec.first_pick + o);
        return n;
    }

    // Whether the section's limits allow one more option.
    bool allows(const State& s, const Section& sec, size_t option) const {
        const auto& g = *sec.group;
        const int so_far = taken(s, sec);
        if (sec.control == Section::Control::Radio && so_far) return false;    // would be a swap
        if (sec.control == Section::Control::Check && at(s, sec.first_pick + option)) return false;
        const int size = std::max(1, unit_.size);
        if (g.variant == "replace") {
            const int models = g.affects_type == "exactly" ? std::max(1, g.affects_value) : 1;
            for (const auto& t : sec.targets) if (available(s, t) < models * t.each) return false;
            if (g.select_type == "any") return so_far < size * std::max(1, g.affects_value);
            return g.affects_type != "up to" || so_far < g.affects_value;
        }
        int holders = size;
        if (!sec.targets.empty()) {
            for (const auto& t : sec.targets) holders = available(s, t);
            if (so_far >= holders) return false;
        }
        if (g.affects_type == "any" && g.select_type == "any") return true;
        if (g.select_type == "any" && g.model) return so_far < size * std::max(1, g.affects_value);
        if (g.affects_value) return so_far < g.affects_value;
        if (g.select_type == "up to") return so_far < g.select_value;
        if (g.select_type == "exactly") return so_far < g.select_value * (g.affects_type == "any" ? holders : 1);
        return g.affects_type != "any" || so_far < holders;
    }

    bool take(const State& from, const Section& sec, size_t option, State& to) const {
        if (!sec.possible || !allows(from, sec, option)) return false;
        const auto& g = *sec.group;
        const int size = std::max(1, unit_.size);
        int times = g.affects_type == "exactly" ? std::max(1, g.affects_value) : 1;
        to = from;
        if (g.variant == "replace") {
            if (g.affects_type == "all") {            // whoever still has the gear
                times = size;
                for (const auto& t : sec.targets) times = std::min(times, available(from, t));
            }
            for (const auto& t : sec.targets) {
                const int n = std::min(times * t.each, available(to, t));
                if (!remove(to, t, n)) return false;
            }
            if (g.affects_type != "all") times = 1;
        } else if (g.affects_type == "all") {
            times = size;
        }
        for (const auto& [col, n] : sec.options[option].gains) add(to, col, n * times);
        set(to, sec.first_pick + option, at(to, sec.first_pick + option) + 1);
        // An attachment can't outlive the weapon it is mounted on.
        for (const auto& other : sections_)
            if (other.group->variant == "attachment")
                for (const auto& t : other.targets) if (taken(to, other) > available(to, t)) return false;
        return true;
    }

    void write(const State& state, std::unordered_set<std::string>& written, std::vector<LegalLoadout>& out) const {
        LegalLoadout l;
        l.points = unit_.base_points;
        for (const auto& s : sections_)
            for (size_t o = 0; o < s.options.size(); ++o) l.points += at(state, s.first_pick + o) * s.options[o].points;
        std::string id = std::to_string(l.points) + '|' + state.substr(0, picks_at_);
        if (!written.insert(std::move(id)).second) return;

        // "The same rule from several sources doesn't add up unless it has (X)": ratings are summed.
        std::map<std::string, int> ratings;      // "Caster" -> 3
        // Rules that count model by model, from equipment that only some models have: written
        // with the number of those models, "1x Tough(3)", and applied to them alone.
        static const std::set<std::string> per_model{"Impact", "Heavy Impact", "Vengeance", "Melee Slayer", "Fortified",
                                                     "Precision Spotter", "Piercing Spotter"};
        std::map<int, int> tougher;              // extra Tough -> models
        std::map<std::string, int> some;         // "Defense(3)" -> models
        const int size = std::max(1, unit_.size);
        auto add_rule = [&](const std::string& rule, int holders) {
            const bool whole_unit = holders >= size;
            const size_t open = rule.find('(');
            const std::string name = rule.substr(0, open);
            if (!whole_unit && (name == "Defense" || per_model.count(name))) { some[rule] += holders; return; }
            const size_t digit = open == std::string::npos ? open : rule.find_first_not_of("(+ ", open);
            // Not a rating: "Defense(3)", "Spawn(Spores [5])".
            if (digit >= rule.size() || !std::isdigit(static_cast<unsigned char>(rule[digit])) || name == "Defense") {
                if (name != "Tough") l.rules.push_back(rule);
                return;
            }
            const int value = std::stoi(rule.substr(digit));
            if (!whole_unit && name == "Tough") { tougher[value] += holders; return; }
            ratings[name] += value * (size == 1 ? holders : 1);   // one model may carry it twice
        };
        for (const auto& r : unit_.own_rules) add_rule(r, size);
        for (size_t c = 0; c < columns_.size(); ++c) {
            const int n = at(state, c);
            if (!n) continue;
            const auto& col = columns_[c];
            if (!col.weapon_key.empty()) l.weapons[col.weapon_key] += n;
            for (const auto& r : col.rules) add_rule(r, n);
        }
        for (const auto& [name, value] : ratings) l.rules.push_back(name + "(" + std::to_string(value) + ")");
        const int tough = ratings.count("Tough") ? ratings.at("Tough") : 0;
        for (const auto& [value, models] : tougher)
            l.rules.push_back(std::to_string(models) + "x Tough(" + std::to_string(tough + value) + ")");
        for (const auto& [rule, models] : some) l.rules.push_back(std::to_string(models) + "x " + rule);
        out.push_back(std::move(l));
    }
};

} // namespace

std::vector<LegalLoadout> expand_legal_loadouts(const UnitData& unit, size_t limit,
                                                std::vector<std::string>* unmatched) {
    Expander e(unit);
    if (unmatched) *unmatched = e.unmatched;
    return e.run(limit);
}

} // namespace battle::pipeline
