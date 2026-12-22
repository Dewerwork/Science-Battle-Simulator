#pragma once

// ArmyBattle - a simplified full game between two armies.
//
// Every activation is played by the duel engine: the acting unit and the enemy it
// picks are put on the duel's line, with the unit's objective in the middle, so all
// combat, morale and special rules are the ones the duels use. This file only adds
// what a duel does not have: a 72" x 48" table, D3+2 objectives, alternating
// activations, and choosing targets and objectives.
//
// Left out: terrain, transports, and rules that affect other friendly units (auras
// shared by a Hero and its unit are in, see army_battles.cpp). An attached Hero moves
// with its unit as a second activation that can't seize.

#include "engine/dice.hpp"
#include "engine/game_runner.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace battle {

struct ArmyEntry {
    const Unit* unit = nullptr;
    int host = -1;               // index in the same army of the unit a Hero is attached to
};

struct ArmyResult {
    int objectives[2] = {0, 0};
    f64 points_lost[2] = {0, 0};
    int winner() const { return objectives[0] > objectives[1] ? 0 : objectives[1] > objectives[0] ? 1 : -1; }
};

class ArmyBattle {
public:
    static constexpr f64 WIDTH = 72, DEPTH = 48, ZONE = 12;

    explicit ArmyBattle(DiceRoller& dice) : dice_(dice), runner_(dice) {}

    ArmyResult play(const std::vector<ArmyEntry>& a, const std::vector<ArmyEntry>& b) {
        setup(a, b);
        int first = dice_.roll_d6() > 3;
        for (round_ = 1; round_ <= MAX_ROUNDS; ++round_) {
            arrive();
            for (size_t i = 0; i < fighters_.size(); ++i) begin_round(i);
            // Whoever finishes activating first starts the next round.
            int side = first, finished = -1;
            for (;;) {
                int pick = next_unit(side);
                if (pick < 0) {
                    if (finished < 0) finished = side;
                    pick = next_unit(side = !side);
                    if (pick < 0) break;
                }
                activate(static_cast<size_t>(pick));
                side = !side;
            }
            first = finished < 0 ? !first : finished;
            score_objectives();
            for (auto& f : fighters_) f.state.reset_round_state();
        }
        ArmyResult r;
        for (int o : owner_) if (o >= 0) ++r.objectives[o];
        for (const auto& f : fighters_) {
            u32 left = 0;
            if (!f.state.is_out_of_action())
                for (u8 m = 0; m < f.unit->model_count; ++m)
                    if (f.state.models[m].is_alive()) left += f.unit->models[m].tough - f.state.models[m].wounds_taken;
            r.points_lost[f.side] += f.unit->points_cost * (1.0 - f64(left) / f.unit->total_wounds());
        }
        return r;
    }

private:
    struct Fighter {
        const Unit* unit;
        int side, host;
        UnitSimState state;
        u8 single_use_active = 0;
        f64 x = 0, y = 0;
        int goal = 0;            // objective it is heading for
        bool reserve = false, done = false, just_arrived = false;
    };

    DiceRoller& dice_;
    GameRunner runner_;
    std::vector<Fighter> fighters_;
    std::vector<std::array<f64, 2>> objectives_;
    std::vector<int> owner_;
    std::vector<f64> shoot_, fight_;   // expected share of the target removed, attacker x defender
    int round_ = 1;

    f64 uniform(f64 lo, f64 hi) {      // from dice, so one seed drives the whole battle
        int n = 0;
        for (int i = 0; i < 4; ++i) n = n * 6 + dice_.roll_d6() - 1;
        return lo + (hi - lo) * n / 1296.0;
    }
    bool on_table(const Fighter& f) const { return !f.reserve && !f.state.is_out_of_action(); }
    static f64 dist(const Fighter& a, const Fighter& b) { return std::max(1.0, std::hypot(a.x - b.x, a.y - b.y)); }
    f64 to_goal(const Fighter& f, size_t o) const { return std::hypot(f.x - objectives_[o][0], f.y - objectives_[o][1]); }

    // Average share of `foe` that one attack by `u` removes. Only used to pick targets.
    static f64 estimate(const Unit& u, const Unit& foe, bool ranged) {
        f64 sum = 0;
        const f64 tough = std::max<f64>(1, f64(foe.total_wounds()) / foe.model_count);
        for (u8 i = 0; i < u.weapon_count; ++i) {
            const auto& w = u.weapons[i];
            if (w.is_ranged() != ranged) continue;
            const f64 hit = w.has_rule(RuleId::Reliable) ? 5. / 6 : std::clamp(7 - int(u.quality), 1, 5) / 6.;
            const f64 fail = std::clamp(int(foe.defense) + int(w.ap) - 1, 1, 5) / 6.;
            const f64 blast = std::clamp<f64>(w.get_rule_value(RuleId::Blast), 1, foe.model_count);
            const f64 deadly = std::clamp<f64>(w.get_rule_value(RuleId::Deadly), 1, tough);
            sum += w.count * w.attacks * hit * fail * blast * deadly;
        }
        return sum / foe.total_wounds();
    }

    void setup(const std::vector<ArmyEntry>& a, const std::vector<ArmyEntry>& b) {
        fighters_.clear();
        objectives_.clear();
        // D3+2 objectives outside the deployment zones, over 9" apart.
        const int count = (dice_.roll_d6() + 1) / 2 + 2;
        for (int tries = 0; int(objectives_.size()) < count && tries < 1000; ++tries) {
            const std::array<f64, 2> p{uniform(6, WIDTH - 6), uniform(ZONE + 1, DEPTH - ZONE - 1)};
            bool clear = true;
            for (const auto& o : objectives_) clear &= std::hypot(o[0] - p[0], o[1] - p[1]) > 9;
            if (clear) objectives_.push_back(p);
        }
        owner_.assign(objectives_.size(), -1);
        for (int side : {0, 1}) {
            const auto& army = side ? b : a;
            const int base = static_cast<int>(fighters_.size());
            for (const auto& e : army) {
                Fighter f{e.unit, side, e.host < 0 ? -1 : base + e.host, {}, 0, 0, 0, 0, false, false, false};
                f.state.init_from(*e.unit);
                f.reserve = e.unit->has_rule(RuleId::Ambush);
                fighters_.push_back(f);
            }
        }
        for (size_t i = 0; i < fighters_.size(); ++i) {
            auto& f = fighters_[i];
            if (f.host >= 0) continue;
            choose_goal(i, true);
            f.x = std::clamp(objectives_[f.goal][0] + uniform(-6, 6), 2.0, WIDTH - 2);
            const f64 forward = ZONE - 1 + (f.unit->has_rule(RuleId::Scout) ? 6 : 0);
            f.y = f.side ? DEPTH - forward : forward;
        }
        for (auto& f : fighters_) if (f.host >= 0) follow(f);
        const size_t n = fighters_.size();
        shoot_.assign(n * n, 0);
        fight_.assign(n * n, 0);
        for (size_t i = 0; i < n; ++i)
            for (size_t j = 0; j < n; ++j)
                if (fighters_[i].side != fighters_[j].side) {
                    shoot_[i * n + j] = estimate(*fighters_[i].unit, *fighters_[j].unit, true);
                    fight_[i * n + j] = estimate(*fighters_[i].unit, *fighters_[j].unit, false);
                }
    }

    void follow(Fighter& hero) {
        const auto& h = fighters_[static_cast<size_t>(hero.host)];
        if (!on_table(h)) {
            if (h.state.is_out_of_action()) hero.host = -1;    // fights on alone
            else hero.reserve = h.reserve;
            return;
        }
        hero.x = h.x; hero.y = h.y; hero.goal = h.goal; hero.reserve = false;
    }

    // Nearest objective, spreading friends out and preferring ones not yet held.
    void choose_goal(size_t i, bool deploying) {
        auto& f = fighters_[i];
        f64 best = 1e9;
        const f64 pace = std::max<f64>(4, 2 * MovementCalculator::calculate_move_distance(
            *f.unit, nullptr, MovementContext::MoveType::ADVANCE));
        for (size_t o = 0; o < objectives_.size(); ++o) {
            f64 friends = 0;
            for (size_t j = 0; j < fighters_.size(); ++j) {
                const auto& g = fighters_[j];
                if (j == i || g.side != f.side || g.host >= 0 || g.state.is_out_of_action()) continue;
                if (deploying && j > i) continue;
                if (size_t(g.goal) == o) friends += g.unit->points_cost;
            }
            f64 score = deploying ? uniform(0, 1) : std::max(0.0, to_goal(f, o) - 3) / pace;
            score += friends / 250.0;
            if (!deploying && owner_[o] == f.side && size_t(f.goal) != o) score += 1;
            if (!deploying && size_t(f.goal) == o) score -= 0.5;
            if (score < best) { best = score; f.goal = int(o); }
        }
    }

    // Reserves arrive over 9" from every enemy, as near to their objective as that allows.
    void arrive() {
        for (size_t i = 0; i < fighters_.size(); ++i) {
            auto& f = fighters_[i];
            f.just_arrived = false;
            if (!f.reserve || f.host >= 0 || (round_ < 2 && !f.unit->has_rule(RuleId::RapidAmbush))) continue;
            f64 best = 1e9, bx = f.x, by = f.y;
            for (int k = 0; k < 40; ++k) {
                const auto& o = objectives_[size_t(k) % objectives_.size()];
                const f64 x = std::clamp(o[0] + uniform(-14, 14), 1.0, WIDTH - 1);
                const f64 y = std::clamp(o[1] + uniform(-14, 14), 1.0, DEPTH - 1);
                bool clear = true;
                for (const auto& g : fighters_)
                    if (g.side != f.side && on_table(g) && std::hypot(g.x - x, g.y - y) <= 9) clear = false;
                if (!clear) continue;
                const size_t oi = size_t(k) % objectives_.size();
                const f64 score = std::hypot(o[0] - x, o[1] - y) + (owner_[oi] == f.side ? 10 : 0);
                if (score < best) { best = score; bx = x; by = y; f.goal = int(oi); }
            }
            if (best > 1e8) { by = f.side ? DEPTH - 1 : 1; }
            f.x = bx; f.y = by;
            f.reserve = false;
            f.just_arrived = f.state.ambushed = true;
        }
        for (auto& f : fighters_)
            if (f.host >= 0) {
                const bool was = f.reserve;
                follow(f);
                f.just_arrived = was && !f.reserve;
            }
    }

    // Puts a unit (as A) and an enemy (as B, or nobody) into the duel engine.
    void load(size_t i, int foe, int pos_a, int pos_b) {
        auto& s = runner_.state_;
        auto& f = fighters_[i];
        const size_t other = foe >= 0 ? size_t(foe) : i;
        auto side = [&](GameRunner::SingleUseSide& slot, Fighter& g) -> const Unit* {
            slot.active = g.single_use_active;
            slot.base = g.unit->single_use_count ? g.unit : nullptr;
            if (!slot.base) return g.unit;
            slot.live = *g.unit;
            slot.live.set_single_use(*g.unit, slot.active);
            return &slot.live;
        };
        s.unit_a_ptr = side(runner_.single_use_a_, f);
        s.unit_b_ptr = side(runner_.single_use_b_, fighters_[other]);
        s.state_a = f.state;
        s.state_b = fighters_[other].state;
        s.pos_a = static_cast<i8>(pos_a);
        s.pos_b = static_cast<i8>(pos_b);
        s.current_round = static_cast<u8>(round_);
        s.in_melee = false;
        s.unit_a_in_reserve = false;
        s.unit_b_in_reserve = foe < 0;
        s.unit_a_deployed_this_round = f.just_arrived;
        s.unit_b_deployed_this_round = foe >= 0 && fighters_[other].just_arrived;
        s.moved_a = s.moved_b = false;
        s.returned_a = s.returned_b = true;
        const int o = owner_[size_t(f.goal)];
        s.owner = o < 0 ? GameState::Owner::None : o == f.side ? GameState::Owner::A : GameState::Owner::B;
        s.stats.reset();
    }

    void store(size_t i, int foe) {
        fighters_[i].state = runner_.state_.state_a;
        fighters_[i].single_use_active = runner_.single_use_a_.active;
        if (foe < 0) return;
        fighters_[size_t(foe)].state = runner_.state_.state_b;
        fighters_[size_t(foe)].single_use_active = runner_.single_use_b_.active;
    }

    // What GameRunner::run_round does for one unit at the start of a round.
    void begin_round(size_t i) {
        auto& f = fighters_[i];
        f.done = false;
        if (f.state.is_out_of_action()) return;
        load(i, -1, 0, 100);
        auto& s = runner_.state_;
        if (!f.reserve) {
            Unit& self = *const_cast<Unit*>(s.unit_a_ptr);
            runner_.aura_processor_.process_auras_1v1(self, self, s.state_a.modifiers, s.state_b.modifiers,
                                                      0, 100, false, true, false);
            runner_.check_battleborn(true);
            auto u = s.view(true);
            u.state->accumulator = static_cast<u8>(std::min(6, u.state->accumulator + u.get_rule_value(RuleId::SpellAccumulator)));
            if (u.has_rule(RuleId::CasterGroup)) u.state->caster_value = u.alive_count();
            if (!u.is_shaken() && (u.has_rule(RuleId::PiercingGrowth) || u.has_rule(RuleId::DefensiveGrowthAura) ||
                u.has_rule(RuleId::FortifiedGrowth) || u.has_rule(RuleId::PrecisionGrowth)))
                u.state->growth = static_cast<u8>(std::min(4, u.state->growth + 1));
        }
        runner_.spell_caster_.grant_round_tokens(s.state_a, true);
        store(i, -1);
    }

    // How good the best thing unit i can do right now is, and against whom.
    std::pair<int, f64> best_target(size_t i) const {
        const auto& f = fighters_[i];
        const size_t n = fighters_.size();
        const int move = MovementCalculator::calculate_move_distance(*f.unit, nullptr, MovementContext::MoveType::ADVANCE);
        const int charge = MovementCalculator::calculate_charge_range(*f.unit, nullptr);
        int best = -1, nearest = -1;
        f64 value = 0, near = 1e9;
        for (size_t j = 0; j < n; ++j) {
            const auto& g = fighters_[j];
            if (g.side == f.side || !on_table(g)) continue;
            // An attached Hero is hidden in its unit while that lives.
            if (g.host >= 0) continue;
            const f64 d = dist(f, g);
            const f64 gap = d + 0.5 * to_goal(g, size_t(f.goal));
            if (gap < near) { near = gap; nearest = int(j); }
            f64 v = 0;
            if (f.unit->max_range && d <= f.unit->max_range + move) v = std::min(1.0, shoot_[i * n + j]);
            if (d <= charge && f.unit->ai_type != AIType::Shooting) v = std::max(v, std::min(1.0, fight_[i * n + j]));
            v *= g.unit->points_cost;
            // Enemies sitting on objectives are worth more than ones that aren't.
            for (size_t o = 0; o < objectives_.size(); ++o) if (to_goal(g, o) <= 3) { v *= 1.5; break; }
            if (v > value) { value = v; best = int(j); }
        }
        return {best >= 0 ? best : nearest, value};
    }

    int next_unit(int side) {
        int best = -1;
        f64 top = -1;
        for (size_t i = 0; i < fighters_.size(); ++i) {
            const auto& f = fighters_[i];
            if (f.side != side || f.done || !on_table(f)) continue;
            const f64 v = best_target(i).second;
            if (v > top) { top = v; best = int(i); }
        }
        return best;
    }

    static void step(Fighter& f, f64 tx, f64 ty, f64 amount) {   // negative: away from the target
        const f64 dx = tx - f.x, dy = ty - f.y, d = std::hypot(dx, dy);
        if (d < 1e-6) return;
        const f64 k = std::min(amount, d) / d;
        f.x = std::clamp(f.x + dx * k, 0.5, WIDTH - 0.5);
        f.y = std::clamp(f.y + dy * k, 0.5, DEPTH - 0.5);
    }

    void activate(size_t i) {
        auto& f = fighters_[i];
        f.done = true;
        if (f.host >= 0) follow(f);
        else choose_goal(i, false);
        const auto& goal = objectives_[size_t(f.goal)];
        const int foe = best_target(i).first;
        const int away = static_cast<int>(std::lround(to_goal(f, size_t(f.goal))));
        const int pos = -std::min(away, 90);
        int foe_pos = 100;
        if (foe >= 0) {
            const auto& g = fighters_[size_t(foe)];
            const int d = static_cast<int>(std::lround(dist(f, g)));
            const f64 dot = (goal[0] - f.x) * (g.x - f.x) + (goal[1] - f.y) * (g.y - f.y);
            // An enemy further off than the line is long is out of everyone's reach.
            foe_pos = dot >= 0 || away <= 3 ? std::min(pos + d, 120) : std::max(pos - d, -120);
        }
        load(i, foe, pos, foe_pos);
        runner_.activate_unit(true);
        auto& s = runner_.state_;
        if ((s.unit_a_ptr->has_rule(RuleId::InquisitorialAgent) || s.unit_a_ptr->has_rule(RuleId::MartialProwess))
            && !s.state_a.extra_used && s.present(true)) {
            s.state_a.extra_used = true;
            s.state_a.is_fatigued = false;
            runner_.activate_unit(true);
        }
        const int now = s.pos_a, foe_now = s.pos_b;
        store(i, foe);
        if (s.unit_a_in_reserve) { f.reserve = true; return; }     // Ambush Re-Deployment
        if (foe >= 0) {
            auto& g = fighters_[size_t(foe)];
            const int moved = now - pos;
            const bool same_side = foe_pos > pos;
            if (f.state.moved && std::abs(now - foe_pos) <= 1 && f.host < 0) {
                step(f, g.x, g.y, dist(f, g) - 1);                 // charged into contact
            } else if (moved > 0) {
                step(f, goal[0], goal[1], moved);
                // Chasing an enemy beyond the objective goes on towards that enemy.
                if (same_side && moved > away) step(f, g.x, g.y, moved - away);
            } else if (moved < 0) {
                step(f, g.x, g.y, same_side ? moved : -moved);
            }
            const int pushed = foe_now - foe_pos;
            if (pushed) step(g, f.x, f.y, (foe_pos > pos) ? -pushed : pushed);
        } else if (now != pos) {
            step(f, goal[0], goal[1], now - pos);
        }
        for (auto& h : fighters_) if (h.host == int(i) && on_table(f) && !h.state.is_out_of_action()) { h.x = f.x; h.y = f.y; }
    }

    void score_objectives() {
        for (size_t o = 0; o < objectives_.size(); ++o) {
            bool near[2] = {false, false};
            for (const auto& f : fighters_)
                if (on_table(f) && !f.just_arrived && !f.state.is_shaken() && f.host < 0 && to_goal(f, o) <= 3.5)
                    near[f.side] = true;
            if (near[0] && near[1]) owner_[o] = -1;
            else if (near[0] || near[1]) owner_[o] = near[1];
        }
    }
};

} // namespace battle
