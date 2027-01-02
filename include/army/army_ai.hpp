#pragma once

// ArmyAI - plays an army: which unit to activate, where it goes and what it attacks.
//
// For every unit it could activate it lists places to go to and enemies to charge, and
// scores each in army points: enemy points it expects to destroy (measured beforehand by
// trial attacks with the real combat rules), what the spot does for holding objectives at
// the end of the game, and, in the careful styles, the points it expects to lose there. The best one is played.

#include "army/army_state.hpp"
#include "core/single_use.hpp"
#include "engine/registry_combat_resolver.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <mutex>
#include <unordered_map>
#include <vector>

namespace battle {

struct Plan {
    enum Kind { IDLE, HOLD, ADVANCE, RUSH, CHARGE };
    Kind kind = IDLE;
    Point to;
    int foe = -1;                 // enemy to charge
    f64 score = -1e18;
    Way way{};                    // how it gets there; a Hold can have a free move before it
    int board = -1;               // transport it gets into at the end of the move
};

// Up to two targets, each weapon type at one of them.
struct Volley {
    std::array<int, 2> foe{-1, -1};
    std::array<u32, 2> weapons{0, 0};
    f64 value = 0;
};

struct AIWeights {
    f64 objective = 260;          // points an objective is worth
    f64 danger = 0;               // points expected to be lost against points destroyed
    f64 progress = 0.6;           // value kept for each turn an objective is away
    f64 fresh = 0.3;              // extra for hurting a unit that has yet to activate
    f64 urgency = 0.25;           // how much the first guess counts when choosing who goes
    int look = 3;                 // units considered closely each turn
    int directions = 20;          // ways to go besides towards objectives
    int ambush_range = 99;        // units that could Ambush but shoot this far deploy normally
    f64 spread = 1;               // places its objectives far apart when it has more units than the enemy, else close together
    f64 wait = 0.1;               // Ambushers wait when their best spot isn't worth this share of an objective
    f64 again = 0.25;             // gain, as a share of its points, that is worth a unit's second activation
    f64 ride = 0.9;               // how much of the value of where it could go counts for a unit in a transport
};

// The same army played for different aims. Winning is the normal AI. Damaging cares less about
// objectives and not about its losses, surviving weighs losses as much as kills, balanced is between.
struct PlayStyle {
    const char* name;
    AIWeights weights;
};
inline const std::array<PlayStyle, 4>& play_styles() {
    static const std::array<PlayStyle, 4> styles = [] {
        std::array<PlayStyle, 4> s{{{"winning", {}}, {"damaging", {}}, {"surviving", {}}, {"balanced", {}}}};
        s[1].weights.objective = 60;
        s[2].weights.danger = 1;
        s[3].weights.objective = 160;
        s[3].weights.danger = 0.3;
        return s;
    }();
    return styles;
}

class ArmyAI {
public:
    static constexpr int TRIALS = 16;
    AIWeights weights;
    bool simple = false;          // the baseline: nearest objective, nearest enemy

    // What one unit does to another on average, from trial attacks with fresh units.
    struct Odds {
        std::array<float, 16> shot{};     // wounds by weapon index
        float charge = 0, strike = 0;     // wounds in melee when charging and when striking back
    };
    using OddsTable = std::vector<Odds>;  // attacker x defender, armies in the order of ArmyState::units

    // Trial attacks take longer than the games, so pairs that meet again are remembered.
    // Safe to share between threads. Every pair has its own dice: results don't depend on the order.
    class Memory {
    public:
        bool find(u64 key, Odds& out) {
            auto& s = shards_[key % shards_.size()];
            const std::lock_guard hold(s.lock);
            const auto it = s.known.find(key);
            if (it == s.known.end()) return false;
            out = it->second;
            return true;
        }
        void add(u64 key, const Odds& odds) {
            auto& s = shards_[key % shards_.size()];
            const std::lock_guard hold(s.lock);
            if (s.known.size() < 60000) s.known.emplace(key, odds);   // about 400 MB in all
        }
    private:
        struct Shard { std::mutex lock; std::unordered_map<u64, Odds> known; };
        std::array<Shard, 64> shards_;
    };

    static OddsTable measure(const std::vector<const ArmyUnit*>& all, const std::vector<int>& side, Memory* memory) {
        const size_t n = all.size();
        OddsTable odds(n * n);
        DiceRoller dice(1);
        RegistryCombatResolver combat(get_default_registry(), dice, nullptr);
        for (size_t i = 0; i < n; ++i)
            for (size_t j = 0; j < n; ++j) {
                if (side[i] == side[j]) continue;
                const u64 key = all[i]->id * 31 + all[j]->id;
                auto& o = odds[i * n + j];
                if (memory && memory->find(key, o)) continue;
                dice = DiceRoller(key);
                o = measure(combat, *all[i], *all[j]);
                if (memory) memory->add(key, o);
            }
        return odds;
    }

    static Odds measure(RegistryCombatResolver& combat, const ArmyUnit& attacker, const ArmyUnit& target) {
        Odds o;
        for (int p = 0; p < attacker.part_count; ++p) {
            const auto& part = attacker.parts[size_t(p)];
            const Unit& u = *part.unit;
            auto trial = [&](bool in_melee, auto attack) {
                u32 wounds = 0;
                for (int t = 0; t < TRIALS; ++t) {
                    UnitSimState a, d;
                    a.init_from(u);
                    d.init_from(target.body);
                    a.table.on = d.table.on = true;
                    d.table.aircraft = target.aircraft;
                    if (target.part_count > 1) {
                        d.table.heroes = target.parts[1].count;
                        d.table.picked = {target.parts[0].unit, target.parts[1].unit};
                    }
                    a.alive_count = a.table.crew = part.count;
                    a.table.first = part.first;
                    d.activated = d.moved = a.activated = a.moved = true;
                    a.choose_ap = RegistryCombatResolver::prefers_ap(UnitView(&u, &a), UnitView(&target.body, &d), in_melee);
                    wounds += attack(UnitView(&u, &a), UnitView(&target.body, &d));
                }
                return float(wounds) / TRIALS;
            };
            bool melee = u.has_rule(RuleId::Impact) || u.has_rule(RuleId::HeavyImpact);
            for (u8 w = 0; w < u.weapon_count; ++w) {
                const auto& weapon = u.weapons[w];
                if (!weapon.count) continue;
                if (weapon.is_melee()) { melee = true; continue; }
                if (weapon.has_rule(RuleId::CrossingStrike)) continue;
                const i8 inches = i8(target.aircraft ? std::clamp(weapon.range - 12, 1, 12) : std::min<int>(weapon.range, 12));
                o.shot[w] = trial(false, [&](UnitView a, UnitView d) {
                    return combat.resolve_shooting_phased(a, d, inches, true, false, 1u << w).wounds_dealt;
                });
            }
            if (!melee || attacker.aircraft || target.aircraft) continue;      // never in melee
            o.charge += trial(true, [&](UnitView a, UnitView d) { return combat.resolve_melee_phased(a, d, true, 0, WeaponFilter::ALL, 8).wounds_dealt; });
            o.strike += trial(true, [&](UnitView a, UnitView d) { return combat.resolve_melee_phased(a, d, false).wounds_dealt; });
        }
        return o;
    }

    ArmyAI(const ArmyState& state, const OddsTable& odds) : s_(state), odds_(odds) {}

    const Odds& odds(size_t i, size_t j) const { return odds_[i * s_.units.size() + j]; }

    // ---- shooting --------------------------------------------------------------------
    // The part whose weapon it is.
    static int part_of(const Fighter& f, u8 w) { return f.kit->part_count > 1 && !f.part(0).unit->weapons[w].count ? 1 : 0; }
    // Is one of these single-use rules (Fighter::buffs or marks) this one?
    static bool granted(u64 bits, RuleId id) {
        for (size_t k = 0; k < single_use_rules.size(); ++k) if ((bits >> k & 1) && single_use_rules[k].grants == id) return true;
        return false;
    }
    // The weapons of models with Quick Shot, which may shoot after a Rush.
    static u32 quick_weapons(const Fighter& f) {
        if (f.state.modifiers.has_rule(RuleId::QuickShotMark)) return ~0u;
        u32 mask = 0;
        for (u8 w = 0; w < f.kit->body.weapon_count; ++w)
            if (f.part(part_of(f, w)).unit->has_rule(RuleId::QuickShot)) mask |= 1u << w;
        return mask;
    }
    static bool quick_target(const Fighter& g) { return granted(g.marks, RuleId::QuickShotMark) || g.spell_marks.has_rule(RuleId::QuickShotMark); }
    bool can_shoot_after_rush(const Fighter& f) const {
        return quick_weapons(f) || std::any_of(s_.units.begin(), s_.units.end(), [&](const Fighter& g) { return g.side != f.side && g.on_table() && quick_target(g); });
    }

    // Weapon ranges against this target, by weapon index; 0 if it can't be used.
    static int weapon_range(const Fighter& f, u8 w, const Fighter& g) {
        const int p = part_of(f, w);
        const Unit& u = *f.part(p).unit;
        const auto& weapon = u.weapons[w];
        if (!f.alive[size_t(p)] || !weapon.count || !weapon.is_ranged() || weapon.has_rule(RuleId::CrossingStrike)) return 0;
        if (weapon.has_rule(RuleId::Limited) && f.state.is_limited_weapon_used(u.main_profile(w))) return 0;
        const int extra = f.state.range_spell + 4 * u.has_rule(RuleId::VersatileReachAura) + g.spell_range +
            6 * (!u.has_rule(RuleId::IncreasedShootingRange) && granted(f.buffs | g.marks, RuleId::IncreasedShootingRange));
        return GameState::adjusted_range(weapon.range + extra, false, u, g.target_unit(), g.state, &f.state,
            g.kit->aircraft && (weapon.has_rule(RuleId::Unstoppable) || granted(g.marks, RuleId::Unstoppable)));
    }

    // rushed: it shoots after a Rush, with Quick Shot. only: the targets a player chose.
    // guess: quicker, without looking at every model, for comparing places to go.
    Volley best_volley(size_t i, Point from, bool held, bool rushed = false, const std::array<int, 2>* only = nullptr, bool guess = false) const {
        const auto& f = s_.units[i];
        Volley best;
        if (!f.kit->body.max_range) return best;
        const u8 count = f.kit->body.weapon_count;
        struct Target { int j; u32 weapons; f64 total; std::array<f64, 16> value; };
        std::array<Target, 40> targets;
        size_t n = 0;
        const bool instinct = f.has(RuleId::Instinctive);
        u32 lob = held ? ~0u : 0;                  // weapons that may shoot Indirect
        if (!held && f.table_rules().indirect && f.has(RuleId::QuickThrow))
            for (u8 w = 0; w < count; ++w) if (f.part(part_of(f, w)).unit->has_rule(RuleId::QuickThrow)) lob |= 1u << w;
        const u32 quick = rushed ? quick_weapons(f) : ~0u;
        f64 nearest = 1e9;
        for (size_t j = 0; j < s_.units.size() && n < targets.size(); ++j) {
            const auto& g = s_.units[j];
            if (g.side == f.side || !g.on_table()) continue;
            if (only && int(j) != (*only)[0] && int(j) != (*only)[1]) continue;
            const int d = ArmyState::range_to(f, from, g);
            if (d > f.kit->body.max_range + 24) continue;
            const u32 usable = rushed && quick_target(g) ? ~0u : quick;
            if (!usable) continue;
            Target t{int(j), 0, 0, {}};
            int seen = -1;
            bool covered = false, inside = false;
            ArmyState::View view;
            const f64 middle = distance(from, g.at) - f.base - (g.radius - g.grunt) * (g.spots > 1 ? 0.8 : 0) - g.grunt;
            const bool marked = g.spell_marks.has_rule(RuleId::Indirect);      // friends may shoot at it like Indirect weapons
            const auto& o = odds(i, j);
            for (u8 w = 0; w < count; ++w) {
                if (!(usable >> w & 1) || weapon_range(f, w, g) < d) continue;
                if (seen < 0) {
                    if (guess) {
                        seen = s_.visible_spots(f, from, g, g.at);
                        covered = seen < 2;
                        inside = s_.table.inside(g.at, Terrain::COVER);
                    } else {
                        view = s_.view(f, from, g);
                        seen = 1;
                        covered = view.hidden;
                        inside = s_.most_in_cover(g, g.at);
                    }
                }
                const bool over = (lob & f.table_rules().indirect & 1u << w) || (held && marked);
                f64 share;                       // of its weapons that reach
                if (guess) {
                    if (!seen && !over) continue;
                    share = alive_share(f, w);
                    if (f.spots > 1) share *= std::clamp(0.5 + (weapon_range(f, w, g) - middle) / (1.6 * f.radius), 0.0, 1.0);
                } else share = weapons_in_range(f, w, over ? view.blind : view.near, weapon_range(f, w, g));
                if (share <= 0) continue;
                t.weapons |= 1u << w;
                f64 wounds = o.shot[w] * share;
                if ((covered && !over) || inside) wounds *= cover_factor(f, w, g);
                t.value[w] = wounds;
                t.total += wounds;
            }
            if (!t.weapons) continue;
            if (instinct || simple) {       // must take the closest valid target
                const f64 inches = ArmyState::gap(f, from, g, g.at);
                if (inches >= nearest) continue;
                nearest = inches;
                n = 0;
            }
            targets[n++] = t;
        }
        if (!n) return best;
        // One target for everything, then see if a second one is better for some weapons.
        size_t first = 0;
        f64 top = -1;
        for (size_t k = 0; k < n; ++k) {
            const f64 v = hurt_value(size_t(targets[k].j), targets[k].total);
            if (v > top) { top = v; first = k; }
        }
        best = {{targets[first].j, -1}, {targets[first].weapons, 0}, top};
        for (size_t k = 0; k < n; ++k) {
            if (k == first) continue;
            u32 mask = 0;
            f64 moved_away = 0, there = 0;
            for (u8 w = 0; w < count; ++w) {
                // Weapons of one type have one target, also those of the squad and its Hero.
                const u32 type = f.kit->same[w];
                if ((type & ((1u << w) - 1)) || !(targets[k].weapons & type)) continue;
                f64 one = 0, other = 0;
                for (u8 v = w; v < count; ++v) {
                    if (!(type >> v & 1)) continue;
                    one += targets[k].value[v];
                    other += targets[first].value[v];
                }
                if (!(targets[first].weapons & type) || hurt_value(size_t(targets[k].j), one) > 1.25 * hurt_value(size_t(targets[first].j), other)) {
                    mask |= type;
                    there += one;
                    moved_away += other;
                }
            }
            if (!mask) continue;
            const u32 rest = targets[first].weapons & ~mask;
            const f64 v = hurt_value(size_t(targets[k].j), there) +
                (rest ? hurt_value(size_t(targets[first].j), targets[first].total - moved_away) : 0);
            mask &= targets[k].weapons;
            if (v > best.value) best = {{rest ? targets[first].j : targets[k].j, rest ? targets[k].j : -1}, {rest ? rest : mask, rest ? mask : 0}, v};
        }
        return best;
    }

    // ---- values, in points -----------------------------------------------------------
    // What taking this many wounds off a unit is worth.
    f64 hurt_value(size_t j, f64 wounds) const {
        const auto& g = s_.units[j];
        if (wounds <= 0 || g.left <= 0) return 0;
        const f64 share = wounds / g.left;
        const f64 kill = std::clamp((share - 0.6) * 1.25, 0.0, 1.0);    // chance to finish it, roughly
        const f64 shake = std::clamp((share * g.left / g.kit->body.total_wounds()) - 0.1, 0.0, 0.4);
        f64 v = std::min(wounds, f64(g.left)) * g.per_wound() * (1 + (g.done ? 0 : weights.fresh)) + (kill * 0.15 + shake * 0.25) * g.points();
        if (g.can_seize())
            for (size_t o = 0; o < s_.owner.size(); ++o)
                if (ArmyState::at_objective(g, g.at, s_.table.objectives[o])) {
                    v += (kill + 0.5 * shake) * objective_worth() * 0.8;
                    break;
                }
        return v;
    }
    f64 objective_worth() const { return weights.objective * (0.55 + 0.15 * s_.round); }

    // What it is worth to end the move at p. `inside`: still in a transport.
    f64 position_value(size_t i, Point p, bool inside = false) const {
        const auto& f = s_.units[i];
        if (f.kit->aircraft) {             // it holds nothing, but those inside can. Else the safer spot is better
            f64 value = -std::max(weights.danger, 0.15) * expected_loss(i, p);
            for (size_t k = 0; f.kit->transport && k < s_.units.size(); ++k)
                if (s_.units[k].carrier == int(i) && !s_.units[k].out()) value += weights.ride * position_value(k, p, true);
            return value;
        }
        f64 now = 0, later = 0;
        const int turns_left = MAX_ROUNDS - s_.round;
        f64 fade[MAX_ROUNDS + 1] = {1};
        for (int t = 1; t <= turns_left; ++t) fade[t] = fade[t - 1] * weights.progress;
        for (size_t o = 0; o < s_.owner.size(); ++o) {
            const Point at = s_.table.objectives[o];
            f64 friends = 0, enemies = 0, coming = 0;
            for (size_t j = 0; j < s_.units.size(); ++j) {
                const auto& g = s_.units[j];
                if (j == i || !g.can_seize()) continue;
                const f64 d = distance(g.at, at) - g.radius - Table::SEIZE;
                if (d <= 0) (g.side == f.side ? friends : enemies) += g.points();
                else if (g.side != f.side && d <= g.rush && (!g.done || turns_left)) coming += g.points();
            }
            const bool mine = s_.owner[o] == f.side;
            f64 need;                       // how much this objective needs one more unit
            if (enemies > 0) need = friends > 0 ? 0.25 : 0.75;
            else if (friends > 0) need = coming > friends ? 0.3 : 0.08;
            else need = mine ? (coming > 0 ? 0.55 : 0.12) : 1;
            const f64 d = distance(p, at) - f.radius - Table::SEIZE;
            if (d <= 0 && !inside) {
                if (f.arrived && !turns_left) continue;
                now += need;
                continue;
            }
            const f64 pace = std::max(1, f.immobile ? 1 : f.rush);
            const int turns = std::max(1, int(std::ceil(std::max(d, 0.0) / pace)));
            if (turns > turns_left || f.immobile) continue;
            later = std::max(later, need * fade[turns] * (1 - 0.15 * std::max(d, 0.0) / (pace * turns)));
        }
        f64 value = objective_worth() * (now + later);
        if (inside) return value;
        if (!f.flying && s_.table.touches(p, p, f.width, Terrain::DANGEROUS)) value -= f.points() / 6;
        return weights.danger ? value - weights.danger * expected_loss(i, p) : value;
    }

    // Points unit i can expect to lose at p before it acts again.
    f64 expected_loss(size_t i, Point p) const {
        const auto& f = s_.units[i];
        f64 worst = 0, sum = 0;
        const bool covered = s_.table.inside(p, Terrain::COVER);
        for (size_t j = 0; j < s_.units.size(); ++j) {
            const auto& g = s_.units[j];
            if (g.side == f.side || !g.on_table() || (g.done && s_.round == MAX_ROUNDS)) continue;
            if (g.state.is_shaken() && !g.done) continue;           // spends this round recovering
            const auto& o = odds(j, i);
            const f64 centre = distance(p, g.at);
            const f64 d = centre - g.base - f.radius;
            f64 wounds = 0;
            const f64 step = g.immobile ? 0 : g.advance;
            if (d <= g.kit->body.max_range + step) {
                for (u8 w = 0; w < g.kit->body.weapon_count; ++w) {
                    if (o.shot[w] <= 0) continue;
                    const int range = weapon_range(g, w, f);
                    if (range + step < d) continue;
                    wounds += o.shot[w] * alive_share(g, w) * (range >= d ? 1 : 0.8);
                }
                if (wounds > 0) {
                    if (!s_.table.sees(g.at, p) || s_.blocked_by_units(g.at, p, g, f)) wounds *= step > 0 ? 0.35 : 0.05;
                    else if (covered) wounds *= 0.75;
                }
            }
            if (o.charge > 0 && !g.cumbersome && !g.immobile && centre - f.radius - g.radius <= g.charge + 1)
                wounds = std::max(wounds, f64(o.charge) * strength(g) * 0.9);
            const f64 loss = std::min(wounds, f64(f.left)) * f.per_wound();
            worst = std::max(worst, loss);
            sum += loss;
        }
        return std::min(f.points(), worst + 0.35 * (sum - worst));
    }

    f64 charge_value(size_t i, size_t j) const {
        const auto& f = s_.units[i];
        const auto& g = s_.units[j];
        const f64 fighting = f64(ArmyState::room_to_strike(f, g)) / f.spots, answering = f64(ArmyState::room_to_strike(g, f)) / g.spots;
        const f64 dealt = fighting * (f.state.is_fatigued ? odds(i, j).charge * 0.3 : odds(i, j).charge * strength(f));
        const f64 survive = std::clamp(1 - dealt / std::max(1, g.left), 0.0, 1.0);
        const f64 back = odds(j, i).strike * strength(g) * answering * survive * (g.state.is_fatigued || g.state.is_shaken() ? 0.3 : 1);
        f64 v = hurt_value(j, dealt) - 1.1 * std::min(back, f64(f.left)) * f.per_wound();
        // The loser takes a Morale Test: it routs when at half strength, else it is Shaken.
        const f64 edge = std::clamp((dealt - back) / std::max(2.0, dealt + back), -1.0, 1.0);
        const Unit& loser = edge > 0 ? g.target_unit() : f.target_unit();
        const f64 fail = std::clamp((loser.quality - 1) / 6.0 * (loser.has_rule(RuleId::Fearless) ? 0.5 : 1), 0.1, 0.9);
        v += edge * fail * 0.45 * (edge > 0 ? survive * g.points() : f.points());
        return v;
    }

    // Unit i was charged by j, which has struck. Striking back makes i Fatigued, which costs it
    // a better charge of its own later in the round. `behind`: wounds it took more than j.
    bool strikes_back(size_t i, size_t j, int behind) const {
        const auto& f = s_.units[i];
        if (simple || f.done || f.state.is_fatigued || f.state.is_shaken() || f.immobile || f.cumbersome) return true;
        const f64 blow = odds(i, j).strike * strength(f);
        const f64 fail = std::clamp((f.target_unit().quality - 1) / 6.0, 0.1, 0.9) * 0.45 * f.points();
        const f64 now = hurt_value(j, blow) + (behind > 0 ? fail * std::min(1.0, blow / behind) : 0);
        f64 later = 0;
        for (size_t k = 0; k < s_.units.size(); ++k) {
            const auto& g = s_.units[k];
            if (g.side == f.side || !g.on_table() || ArmyState::gap(f, g) > ArmyState::charge_of(f, g)) continue;
            const f64 dealt = odds(i, k).charge * strength(f);
            later = std::max(later, hurt_value(k, dealt) - hurt_value(k, dealt * 0.3));
        }
        return now >= 0.7 * later;
    }

    // ---- choosing --------------------------------------------------------------------
    // `extra`: inches it can be placed or moved besides its action.
    Plan best_plan(size_t i, const std::array<f64, 3>& extra) const {
        const auto& f = s_.units[i];
        if (f.kit->aircraft && f.on_table()) return fly(i, extra);
        if (f.state.is_shaken()) return {Plan::IDLE, f.at, -1, f.points() * 0.05};
        if (f.carrier >= 0) return leave_transport(i);
        if (simple) return simple_plan(i, extra);
        Plan best;
        const f64 risk = f.left * f.per_wound() / 6;      // one die for each wound left
        auto consider = [&](Plan p) {
            if (p.score > best.score && s_.dangerous_way(f, p.way)) p.score -= risk;
            if (p.score > best.score) best = p;
        };
        const Urge urge = must_attack(i, extra[2]);
        if (!urge.any() || urge.shoot >= 0) consider({Plan::HOLD, f.at, -1, best_volley(i, f.at, true).value + position_value(i, f.at), {f.at, {}, f.at}});
        if (f.immobile) return best;

        for (size_t j = 0; !f.cumbersome && j < s_.units.size(); ++j) {
            Way way;
            if (s_.units[j].side == f.side || !s_.units[j].on_table() || (urge.any() && urge.charge != int(j)) ||
                !s_.charge_way(i, j, extra[2], way)) continue;
            consider({Plan::CHARGE, way.to, int(j), charge_value(i, j) + position_value(i, way.to), way});
        }
        if (urge.any()) return best;
        for (size_t t = 0; t < s_.units.size(); ++t) {
            Way way;
            if (s_.round < MAX_ROUNDS && s_.board_way(i, t, extra, way))
                consider({f.cumbersome ? Plan::ADVANCE : Plan::RUSH, way.to, -1, carried_value(i, t), way, int(t)});
        }
        if (extra[0] > 0) {                               // Bounding and the like, then a Hold
            const auto stand = [&](Point to) {
                Way way;
                if (!s_.way_toward(f, to, 0, extra[0], 0, false, way)) return;
                consider({Plan::HOLD, way.to, -1, best_volley(i, way.to, true, false, nullptr, true).value + position_value(i, way.to), way});
            };
            for (const auto& o : s_.table.objectives) stand(o);
            for (int k = 0; k < 8; ++k) stand({f.at.x + 9 * std::cos(k * 3.14159265358979 / 4), f.at.y + 9 * std::sin(k * 3.14159265358979 / 4)});
        }
        const bool snap = f.kit->body.max_range && can_shoot_after_rush(f);
        for (const bool rush : {false, true}) {
            if (rush && f.cumbersome) break;
            const f64 amount = rush ? ArmyState::rush_of(f) : ArmyState::advance_of(f), more = extra[rush];
            const f64 placing = ArmyState::teleport(f, rush);
            auto go = [&](Point to, f64 far, bool bend = false) {
                Way way;
                if (!s_.way_toward(f, to, std::min(amount, far), more, placing, bend, way)) return;
                const Point p = way.to;
                f64 v = position_value(i, p);
                if (!rush && !f.cumbersome) v += best_volley(i, p, false, false, nullptr, true).value;
                if (rush && snap) v += best_volley(i, p, false, true, nullptr, true).value;
                consider({rush ? Plan::RUSH : Plan::ADVANCE, p, -1, v, way});
            };
            for (const auto& o : s_.table.objectives) go(o, 99, true);
            for (int k = 0; k < weights.directions; ++k) {
                const f64 angle = k * 2 * 3.14159265358979 / weights.directions + 0.2;
                const Point to{f.at.x + 40 * std::cos(angle), f.at.y + 40 * std::sin(angle)};
                go(to, 99);
                if (!rush && k % 2) go(to, amount / 2);
            }
        }
        return best;
    }

    // An Aircraft: one straight Advance over everything, to shoot from somewhere, to drop its bombs on
    // the way or to bring its passengers somewhere. Even while Shaken, but then it does nothing else.
    Plan fly(size_t i, const std::array<f64, 3>& extra) const {
        const auto& f = s_.units[i];
        const bool shaken = f.state.is_shaken();
        const f64 amount = ArmyState::advance_of(f), placing = ArmyState::teleport(f, false);
        Plan best;
        const auto go = [&](Point to) {
            Way way;
            if (!s_.way_toward(f, to, amount, extra[0], placing, false, way)) return;
            // It may stop over other units, but there is nothing to gain from it.
            if (!s_.apart(f, way.to) && distance(f.at, way.to) > 1e-6) return;
            f64 near = 1e9;
            for (const auto& g : s_.units) if (g.side != f.side && g.on_table()) near = std::min(near, ArmyState::gap(f, way.to, g, g.at));
            f64 v = position_value(i, way.to) - (near < 1e9 ? 0.1 * std::max(0.0, near - amount) : 0);     // not too far away to come back
            if (!shaken) v += best_volley(i, way.to, false, false, nullptr, true).value + bombs(i, way.start, way.to);
            if (v > best.score) best = {Plan::ADVANCE, way.to, -1, v, way};
        };
        go(f.at);
        const f64 most = amount + extra[0];
        for (int k = 0; k < 16; ++k) {
            const f64 angle = k * 3.14159265358979 / 8 + 0.1;
            for (const f64 inches : {most / 4, most / 2, most}) go({f.at.x + inches * std::cos(angle), f.at.y + inches * std::sin(angle)});
        }
        for (const auto& g : s_.units) {
            if (g.side == f.side || !g.on_table()) continue;
            for (const f64 inches : {1.1, 7.0, 13.0}) {
                const f64 r = f.radius + g.radius + inches;
                for (int k = 0; k < 4; ++k) {          // in front of it, past it and to the sides
                    const f64 angle = std::atan2(f.at.y - g.at.y, f.at.x - g.at.x) + k * 3.14159265358979 / 2;
                    go({g.at.x + r * std::cos(angle), g.at.y + r * std::sin(angle)});
                }
            }
        }
        if (f.kit->transport) for (const auto& o : s_.table.objectives) go(o);
        if (shaken) best.score = f.points() * 0.05;
        return best;
    }
    // What Crossing Strike does on the way from a to b, to the unit that ArmyBattle::travel picks.
    f64 bombs(size_t i, Point a, Point b) const {
        const auto& f = s_.units[i];
        f64 attacks = 0;
        for (u8 w = 0; w < f.kit->body.weapon_count; ++w) {
            const auto& weapon = f.kit->body.weapons[w];
            if (weapon.has_rule(RuleId::CrossingStrike) && !(weapon.has_rule(RuleId::Limited) && f.state.is_limited_weapon_used(w)))
                attacks += weapon.count * weapon.attacks * std::max<int>(1, weapon.get_rule_value(RuleId::Blast)) * (1 + 0.25 * weapon.ap);
        }
        if (attacks <= 0) return 0;
        int foe = -1;
        for (size_t j = 0; j < s_.units.size(); ++j) {
            const auto& g = s_.units[j];
            if (g.side != f.side && g.on_table() && segment_distance(a, b, g.at) < g.radius && (foe < 0 || g.points() > s_.units[size_t(foe)].points())) foe = int(j);
        }
        return foe < 0 ? 0 : hurt_value(size_t(foe), std::min<f64>(attacks / 3, s_.units[size_t(foe)].left));       // a guess
    }

    // Instinctive: a unit that can shoot from where it stands, or charge, has to attack the closest
    // enemy it can do that to. Whom it may shoot and whom it may charge, -1 for nobody.
    struct Urge {
        int shoot = -1, charge = -1;
        bool any() const { return shoot >= 0 || charge >= 0; }
    };
    Urge must_attack(size_t i, f64 extra) const {
        const auto& f = s_.units[i];
        Urge out;
        if (!f.has(RuleId::Instinctive) || f.kit->aircraft) return out;
        const bool inside = f.carrier >= 0;
        const int shot = inside ? -1 : best_volley(i, f.at, true).foe[0];
        const Point from = inside ? s_.units[size_t(f.carrier)].at : f.at;
        int charge = -1;
        f64 near = 1e9;
        for (size_t j = 0; j < s_.units.size(); ++j) {
            const auto& g = s_.units[j];
            Way way;
            if (g.side == f.side || !g.on_table() || ArmyState::gap(f, from, g, g.at) >= near) continue;
            if (!(inside ? s_.charge_from_transport(i, j, way) : s_.charge_way(i, j, extra, way))) continue;
            near = ArmyState::gap(f, from, g, g.at);
            charge = int(j);
        }
        const f64 far = shot < 0 ? 1e9 : ArmyState::gap(f, from, s_.units[size_t(shot)], s_.units[size_t(shot)].at);
        return {far <= near ? shot : -1, near <= far ? charge : -1};
    }

    // What it is worth to be inside transport t.
    f64 carried_value(size_t i, size_t t) const {
        const auto& g = s_.units[t];
        if (s_.round >= MAX_ROUNDS) return 0;
        f64 best = position_value(i, g.at, true);
        if (!g.done && !g.state.is_shaken())                  // it can still drive on this round
            for (const Point o : s_.table.objectives) best = std::max(best, position_value(i, ArmyState::toward(g.at, o, g.rush), true));
        return weights.ride * best;
    }

    // How good it is to place an objective here: many units can hold objectives all over the
    // table, a few strong ones want them close together.
    f64 objective_spot(int side, Point p) const {
        f64 more = 0, apart = 0;
        for (const auto& f : s_.units) if (!(f.unborn && f.kit->by_split)) more += f.side == side ? 1 : -1;
        for (const Point o : s_.table.objectives) apart += distance(o, p);
        return weights.spread * more * apart;
    }
    // Which long edge to deploy at: the one with more objectives close by, and with more to hide behind.
    f64 edge_value(bool high) const {
        f64 value = 0;
        for (const Point o : s_.table.objectives) value -= high ? Table::DEPTH - o.y : o.y;
        for (const auto& t : s_.table.terrain) {
            if (!t.has(Terrain::SIGHT) && !t.has(Terrain::COVER)) continue;
            const f64 y0 = high ? Table::DEPTH - t.y1 : t.y0, y1 = high ? Table::DEPTH - t.y0 : t.y1;
            value += 0.05 * (t.x1 - t.x0) * std::max(0.0, std::min<f64>(y1, Table::ZONE) - y0);
        }
        return value;
    }

    // Cheap guess of who should go first: the most to gain, or to lose by waiting.
    f64 urgency(size_t i) const {
        const auto& f = s_.units[i];
        if (f.state.is_shaken()) return 0;
        if (f.carrier >= 0) return s_.units[size_t(f.carrier)].done ? 0.35 * f.points() : -1;
        f64 gain = 0;
        for (size_t j = 0; j < s_.units.size(); ++j) {
            const auto& g = s_.units[j];
            if (g.side == f.side || !g.on_table()) continue;
            const f64 d = ArmyState::range_to(f, f.at, g);
            f64 wounds = 0;
            if (d <= f.kit->body.max_range + f.advance)
                for (u8 w = 0; w < f.kit->body.weapon_count; ++w)
                    if (odds(i, j).shot[w] > 0 && weapon_range(f, w, g) + f.advance >= d) wounds += odds(i, j).shot[w] * alive_share(f, w);
            f64 v = hurt_value(j, wounds);
            if (!f.cumbersome && ArmyState::gap(f, g) <= f.charge) v = std::max(v, charge_value(i, j));
            gain = std::max(gain, v);
        }
        for (const auto& g : s_.units) if (g.carrier == int(i)) gain += 0.2 * g.points();   // lets its passengers out sooner
        return gain + 0.3 * expected_loss(i, f.at);
    }

    // ---- spots -----------------------------------------------------------------------
    // The best place within `amount` inches, for free moves.
    Point best_shift(size_t i, f64 amount) const {
        const auto& f = s_.units[i];
        Point best = f.at;
        f64 top = position_value(i, f.at);
        const auto look = [&](Point to, f64 inches) {
            const Point p = s_.reach_toward(f, to, inches);
            if (!s_.can_move_to(f, p)) return;
            const f64 v = position_value(i, p) - (s_.dangerous_way(f, p) ? f.points() / 6 : 0);
            if (v > top + 1e-9) { top = v; best = p; }
        };
        for (int k = 0; k < 8; ++k) {
            const f64 angle = k * 3.14159265358979 / 4;
            for (const f64 inches : {amount, amount / 2}) look({f.at.x + 9 * std::cos(angle), f.at.y + 9 * std::sin(angle)}, inches);
        }
        for (const auto& o : s_.table.objectives) {         // just far enough to hold it
            const f64 inches = distance(f.at, o) - f.radius - Table::SEIZE + 0.01;
            if (inches > 0 && inches <= amount) look(o, inches);
        }
        return best;
    }

    // How many of its living models can use it on something `inches` away.
    static int crew_in_range(const Fighter& f, u8 w, const std::array<f64, MAX_MODELS_PER_UNIT>& inches, int range) {
        return ArmyState::in_range(f, part_of(f, w), inches, range);
    }
    static f64 weapons_in_range(const Fighter& f, u8 w, const std::array<f64, MAX_MODELS_PER_UNIT>& inches, int range) {
        const int p = part_of(f, w);
        const Weapon& weapon = f.part(p).unit->weapons[w];
        return weapon.count ? f64(weapon.held(static_cast<u8>(crew_in_range(f, w, inches, range)), f.part(p).count)) / weapon.count : 0;
    }

    // Weapon carriers die last.
    static f64 alive_share(const Fighter& f, u8 w) {
        const int p = part_of(f, w);
        const Weapon& weapon = f.part(p).unit->weapons[w];
        const u8 crew = f.part(p).count;
        return weapon.count ? f64(weapon.held(f.alive[size_t(p)], crew)) / weapon.count : 0;
    }

private:
    const ArmyState& s_;
    const OddsTable& odds_;

    static f64 strength(const Fighter& f) { return f64(f.state.alive_count) / f.kit->body.model_count; }
    static f64 cover_factor(const Fighter& f, u8 w, const Fighter& g) {
        const auto& weapon = f.kit->body.weapons[w];
        if ((f.table_rules().ignores_cover >> w & 1) || weapon.has_rule(RuleId::Blast)) return 1;
        const f64 save = g.defense() + weapon.ap;       // the roll it needs, 7 is never
        return std::clamp(save - 2, 1.0, 5.0) / std::clamp(save - 1, 1.0, 5.0);
    }

    Plan leave_transport(size_t i) const {
        const auto& f = s_.units[i];
        const auto& t = s_.units[size_t(f.carrier)];
        const f64 reach = s_.exit_reach(f);
        const Urge urge = must_attack(i, 0);
        Plan best;
        if (!urge.any()) best = {Plan::IDLE, t.at, -1, carried_value(i, size_t(f.carrier))};
        for (size_t j = 0; j < s_.units.size(); ++j) {
            const auto& g = s_.units[j];
            Way way;
            if (g.side == f.side || !g.on_table() || (urge.any() && urge.charge != int(j)) || !s_.charge_from_transport(i, j, way)) continue;
            const f64 v = charge_value(i, j) + position_value(i, way.to);
            if (v > best.score) best = {Plan::CHARGE, way.to, int(j), v, way};
        }
        for (int k = 0; !urge.any() && k < 16; ++k) {
            const f64 angle = k * 3.14159265358979 / 8;
            const Point p{t.at.x + reach * std::cos(angle), t.at.y + reach * std::sin(angle)};
            if (!s_.free_spot_from_transport(f, p, f.carrier)) continue;
            const f64 v = position_value(i, p) + best_volley(i, p, false, false, nullptr, true).value;
            if (v > best.score) best = {Plan::ADVANCE, p, -1, v, {t.at, {}, p, distance(t.at, p)}};
        }
        return best;
    }

    Plan simple_plan(size_t i, const std::array<f64, 3>& extra) const {
        const auto& f = s_.units[i];
        int foe = -1;
        f64 near = 1e9;
        Way way, best_way;
        for (size_t j = 0; j < s_.units.size(); ++j)
            if (s_.units[j].side != f.side && s_.units[j].on_table() && s_.charge_way(i, j, extra[2], way) &&
                odds(i, j).charge > 0 && ArmyState::gap(f, s_.units[j]) < near) {
                near = ArmyState::gap(f, s_.units[j]);
                foe = int(j);
                best_way = way;
            }
        const auto volley = best_volley(i, f.at, true);
        const Urge urge = must_attack(i, extra[2]);
        if (urge.shoot >= 0) return {Plan::HOLD, f.at, -1, 0, {f.at, {}, f.at}};
        if (urge.charge >= 0 && s_.charge_way(i, size_t(urge.charge), extra[2], way)) return {Plan::CHARGE, way.to, urge.charge, 0, way};
        if (foe >= 0 && odds(i, size_t(foe)).charge * f.per_wound() >= 0 && volley.value < hurt_value(size_t(foe), odds(i, size_t(foe)).charge))
            return {Plan::CHARGE, best_way.to, foe, 0, best_way};
        size_t goal = 0;
        for (size_t o = 0; o < s_.owner.size(); ++o)
            if (distance(f.at, s_.table.objectives[o]) < distance(f.at, s_.table.objectives[goal])) goal = o;
        const Point at = s_.table.objectives[goal];
        if (f.immobile || ArmyState::at_objective(f, f.at, at)) return {Plan::HOLD, f.at, -1, 0};
        const bool rush = volley.foe[0] < 0 && !f.cumbersome;
        if (!s_.way_toward(f, at, rush ? ArmyState::rush_of(f) : ArmyState::advance_of(f), extra[rush], ArmyState::teleport(f, rush), true, way)) return {Plan::HOLD, f.at, -1, 0};
        return {rush ? Plan::RUSH : Plan::ADVANCE, way.to, -1, 0, way};
    }
};

} // namespace battle
