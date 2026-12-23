#pragma once

#include "core/types.hpp"
#include "core/unit.hpp"
#include "engine/game_state.hpp"
#include "rules/movement_rules.hpp"
#include "rules/endround_rules.hpp"
#include <tuple>

namespace battle {

// ==============================================================================
// Rule-Aware AI Controller - Uses rule hints for better decisions
// ==============================================================================

class RuleAwareAI {
public:
    // Main decision function
    static ActionType decide_action(const GameState& state, bool is_unit_a) {
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        const UnitSimState& unit_state = is_unit_a ? state.state_a : state.state_b;
        const UnitSimState& enemy_state = is_unit_a ? state.state_b : state.state_a;

        // Destroyed or routed units are idle
        if (unit_state.is_out_of_action()) {
            return ActionType::Idle;
        }

        // Shaken units must rally
        if (unit_state.is_shaken()) {
            return ActionType::Rally;
        }

        // Immobile units can only Hold
        if (unit->has_rule(RuleId::Immobile)) {
            return ActionType::Hold;
        }

        // Already in melee - continue fighting
        if (state.in_melee) {
            return ActionType::Hold;
        }

        // Enemy destroyed - move to objective
        if (!state.present(!is_unit_a)) {
            return unit->has_rule(RuleId::Cumbersome) ? ActionType::Advance : decide_move_to_objective(state, is_unit_a);
        }

        if (unit->has_rule(RuleId::Cumbersome))
            return decide_cumbersome(state, is_unit_a);
        if (unit->has_rule(RuleId::Instinctive)) {
            if (state.can_shoot(is_unit_a)) return ActionType::Hold;
            if (state.can_charge(is_unit_a)) return ActionType::Charge;
        }
        if (!unit->shooting_damage && !unit->charging_damage && !unit->weapon_count)
            return decide_move_to_objective(state, is_unit_a);
        if (unit->ai_type != AIType::Melee && state.get_effective_shooting_range(*unit,is_unit_a))
            return decide_ranged(state, is_unit_a);

        // Late in the game the objective decides the winner, so it outranks the chase.
        if (state.current_round + 1 >= MAX_ROUNDS) {
            const int pos = is_unit_a ? state.pos_a : state.pos_b;
            const int foe = is_unit_a ? state.pos_b : state.pos_a;
            const int zone = OBJECTIVE_CONTROL_RANGE;
            const bool on_objective = std::abs(pos) <= zone;
            const bool can_charge = state.can_charge(is_unit_a);
            // A charge ends next to the enemy: does that spot hold the objective?
            const bool charge_holds = can_charge && std::abs(foe + (pos < foe ? -1 : 1)) <= zone;
            if (state.current_round >= MAX_ROUNDS) {
                if (charge_holds) return ActionType::Charge;
                if (on_objective) return ActionType::Hold;
                const int rush = 2 * state.get_move_speed(*unit, is_unit_a);
                if (std::abs(pos) - zone <= rush) return ActionType::Rush;   // travel() heads for the objective
            } else if (on_objective && !can_charge) {
                return ActionType::Hold;       // don't get drawn off the objective by a distant enemy
            }
        }

        // What is left is fighting units, or ones with nothing to shoot: charge when they can.
        if (unit->charging_damage > 0 && state.can_charge(is_unit_a)) return ActionType::Charge;

        // Evaluate options based on rules
        float charge_score = evaluate_charge(state, is_unit_a);
        float shoot_score = evaluate_shooting(state, is_unit_a);
        float hold_score = evaluate_hold(state, is_unit_a);
        float rush_score = evaluate_rush(state, is_unit_a);

        // Find best action
        float best_score = charge_score;
        ActionType best_action = ActionType::Charge;

        if (shoot_score > best_score) {
            best_score = shoot_score;
            best_action = ActionType::Advance;
        }
        if (hold_score > best_score) {
            best_score = hold_score;
            best_action = ActionType::Hold;
        }
        if (rush_score > best_score) {
            best_score = rush_score;
            best_action = ActionType::Rush;
        }

        // In the first rounds a fighter with guns takes its shot on the way in.
        if (best_action == ActionType::Rush && state.current_round + 1 < MAX_ROUNDS && unit->shooting_damage > 0) {
            const int range = state.get_effective_shooting_range(*unit, is_unit_a);
            const int move = state.get_move_speed(*unit, is_unit_a);
            const int pos = is_unit_a ? state.pos_a : state.pos_b;
            const int foe = is_unit_a ? state.pos_b : state.pos_a;
            const int spot = std::clamp(melee_move_target(state, is_unit_a, move), pos - move, pos + move);
            // A unit with Self-Destruct takes both down with it, so there it is the marker that wins.
            const bool take_marker = (is_unit_a ? state.unit_b_ptr : state.unit_a_ptr)->has_rule(RuleId::SelfDestruct) &&
                std::abs(pos) <= OBJECTIVE_CONTROL_RANGE + 2 * move;
            if (range > 0 && std::abs(foe - spot) <= range && !take_marker) return ActionType::Advance;
        }

        // Validate the chosen action is possible
        if (best_action == ActionType::Charge && !state.can_charge(is_unit_a)) {
            // Can't charge - fall back to rush or advance
            if (rush_score > shoot_score) {
                return ActionType::Rush;
            }
            return state.can_shoot(is_unit_a) ? ActionType::Advance : ActionType::Rush;
        }

        if ((best_action == ActionType::Advance || best_action == ActionType::Hold) &&
            !state.can_shoot(is_unit_a)) {
            // Can't shoot - rush toward enemy
            return ActionType::Rush;
        }

        return best_action;
    }

private:
    // ==============================================================================
    // Evaluation Functions - Score each action based on rules
    // ==============================================================================

    static float evaluate_charge(const GameState& state, bool is_unit_a) {
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;

        // Base score depends on AI type
        float score = 0.0f;
        switch (unit->ai_type) {
            case AIType::Melee: score = 0.9f; break;
            case AIType::Hybrid: score = 0.6f; break;
            case AIType::Shooting: score = 0.3f; break;
        }

        // Can't charge if out of range
        if (!state.can_charge(is_unit_a)) {
            return -1.0f;  // Invalid action
        }

        // Check movement rule AI hints for charge preference
        score += get_rule_charge_bonus(*unit);

        // Melee-focused rules boost charge score
        if (unit->has_rule(RuleId::Furious)) score += 0.2f;
        if (unit->has_rule(RuleId::Impact)) score += 0.15f;
        if (unit->has_rule(RuleId::Tough)) score += 0.1f;  // More survivable in melee
        if (unit->has_rule(RuleId::Shielded)) score += 0.1f;  // Better defense in melee

        // Anti-melee rules reduce charge score
        if (unit->has_rule(RuleId::Indirect)) score -= 0.3f;  // Prefers indirect fire

        return score;
    }

    static float evaluate_shooting(const GameState& state, bool is_unit_a) {
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;

        // Base score depends on AI type
        float score = 0.0f;
        switch (unit->ai_type) {
            case AIType::Shooting: score = 0.8f; break;
            case AIType::Hybrid: score = 0.6f; break;
            case AIType::Melee: score = 0.2f; break;
        }

        // Can't shoot if out of range
        if (!state.can_shoot(is_unit_a)) {
            return -1.0f;  // Invalid action
        }

        // Shooting-focused rules boost score
        if (unit->has_rule(RuleId::Relentless)) score += 0.2f;
        if (unit->has_rule(RuleId::GoodShot)) score += 0.15f;
        if (unit->has_rule(RuleId::Precise)) score += 0.1f;
        if (unit->has_rule(RuleId::Deadly)) score += 0.15f;
        if (unit->has_rule(RuleId::Indirect)) score += 0.2f;

        // Long range weapons prefer shooting
        i8 dist = state.distance_between();
        if (unit->max_range >= 24 && dist >= 18) {
            score += 0.2f;  // Good range advantage
        }

        return score;
    }

    static float evaluate_hold(const GameState& state, bool is_unit_a) {
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        bool controls = is_unit_a ? state.unit_a_controls_objective() : state.unit_b_controls_objective();

        float score = 0.0f;

        // Huge bonus for holding objective
        if (controls) {
            score += 0.8f;
        }

        // Relentless units get bonus for holding (shoot without penalty)
        if (unit->has_rule(RuleId::Relentless) && state.can_shoot(is_unit_a)) {
            score += 0.3f;
        }

        // Can't hold and shoot if out of range
        if (!state.can_shoot(is_unit_a) && !controls) {
            return -1.0f;  // No point holding
        }

        // Defensive rules make holding better
        if (unit->has_rule(RuleId::Regeneration)) score += 0.1f;
        if (unit->has_rule(RuleId::Shielded)) score += 0.1f;

        return score;
    }

    static float evaluate_rush(const GameState& state, bool is_unit_a) {
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        i8 my_pos = is_unit_a ? state.pos_a : state.pos_b;
        bool controls = is_unit_a ? state.unit_a_controls_objective() : state.unit_b_controls_objective();

        float score = 0.3f;  // Base rush score

        // Need to get to objective?
        if (!controls && std::abs(my_pos) > OBJECTIVE_CONTROL_RANGE) {
            score += 0.4f;  // Priority to reach objective
        }

        // Check movement rule AI hints
        const auto* fast_rule = get_movement_rule(RuleId::Fast);
        if (fast_rule && unit->has_rule(RuleId::Fast)) {
            score += fast_rule->ai_hints.charge_preference * 0.2f;
        }

        // Melee units want to close distance
        if (unit->ai_type == AIType::Melee) {
            score += 0.2f;
        }

        // Can't charge this turn - rush to get in range
        if (!state.can_charge(is_unit_a)) {
            u8 charge_range = state.get_charge_distance(*unit,is_unit_a);
            i8 dist = state.distance_between();
            if (dist <= charge_range + 12) {  // Rush will get us in charge range
                score += 0.3f;
            }
        }

        return score;
    }

    // ==============================================================================
    // Helper Functions
    // ==============================================================================

    static float get_rule_charge_bonus(const Unit& unit) {
        float bonus = 0.0f;

        // Fast units are better at charging
        if (unit.has_rule(RuleId::Fast)) {
            const auto* rule = get_movement_rule(RuleId::Fast);
            if (rule) bonus += rule->ai_hints.charge_preference * 0.3f;
        }

        // RapidCharge explicitly boosts charge
        if (unit.has_rule(RuleId::RapidCharge)) {
            const auto* rule = get_movement_rule(RuleId::RapidCharge);
            if (rule) bonus += rule->ai_hints.charge_preference * 0.3f;
        }

        // Agile units are good at charging
        if (unit.has_rule(RuleId::Agile)) {
            const auto* rule = get_movement_rule(RuleId::Agile);
            if (rule) bonus += rule->ai_hints.charge_preference * 0.2f;
        }

        // Slow units are worse at charging
        if (unit.has_rule(RuleId::Slow)) {
            const auto* rule = get_movement_rule(RuleId::Slow);
            if (rule) bonus -= (1.0f - rule->ai_hints.charge_preference) * 0.3f;
        }

        return bonus;
    }

    // Shooting and hybrid units stand and shoot while the enemy is in range and there is
    // still time to walk onto the objective, move up when the clock says so, and only
    // charge when melee is the better weapon (or nothing can be shot).
    struct RangedPlan {
        int pos, foe, range, move, need, rounds_left;
        bool in_range;
        int objective_point;     // where on the objective zone to stand
        bool must_move;          // an Advance every remaining round is needed to get there
        bool must_rush;          // Advances alone no longer get there
        int advance_target;      // where an Advance goes
    };

    static RangedPlan ranged_plan(const GameState& state, bool is_unit_a) {
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        RangedPlan p{};
        p.pos = is_unit_a ? state.pos_a : state.pos_b;
        p.foe = is_unit_a ? state.pos_b : state.pos_a;
        p.range = state.get_effective_shooting_range(*unit, is_unit_a);
        p.move = state.get_move_speed(*unit, is_unit_a);
        p.need = std::max(0, std::abs(p.pos) - int(OBJECTIVE_CONTROL_RANGE));
        p.rounds_left = std::max(0, int(MAX_ROUNDS) - int(state.current_round));
        p.in_range = std::abs(p.foe - p.pos) <= p.range;
        // Stand on the part of the objective zone the guns can reach the enemy from, if any;
        // otherwise on the side of the zone nearest the enemy.
        const int zone = OBJECTIVE_CONTROL_RANGE;
        const int lo = std::max(-zone, p.foe - p.range), hi = std::min(zone, p.foe + p.range);
        p.objective_point = lo <= hi ? std::clamp(p.pos, lo, hi) : std::clamp(p.foe, -zone, zone);
        p.must_move = p.need > p.move * p.rounds_left;
        p.must_rush = p.need > p.move * (p.rounds_left + 1);
        const int toward_objective = std::clamp(p.objective_point, p.pos - p.move, p.pos + p.move);
        if (p.must_move || std::abs(p.foe - toward_objective) <= p.range)
            p.advance_target = p.objective_point;
        else  // close on the enemy just far enough to shoot
            p.advance_target = p.pos < p.foe ? p.foe - p.range : p.foe + p.range;
        return p;
    }

public:
    // True when Advance/Rush movement follows the ranged plan instead of heading for the enemy.
    static bool uses_ranged_plan(const GameState& state, bool is_unit_a) {
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        return unit->ai_type != AIType::Melee && state.present(!is_unit_a) &&
            state.get_effective_shooting_range(*unit, is_unit_a) > 0;
    }

    // In the last round a unit that plays the melee plan and is off the objective moves
    // onto it instead of toward the enemy.
    static bool seeks_objective(const GameState& state, bool is_unit_a) {
        const int pos = is_unit_a ? state.pos_a : state.pos_b;
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        return (state.current_round >= MAX_ROUNDS || unit->has_rule(RuleId::Cumbersome)) && state.present(!is_unit_a) &&
            !uses_ranged_plan(state, is_unit_a) && std::abs(pos) > OBJECTIVE_CONTROL_RANGE;
    }

    // The most a unit may move when it is activated, before its action.
    static int free_move(const Unit& unit) {
        if (unit.has_rule(RuleId::Bounding)) return 4;
        const bool wolf = unit.has_rule(RuleId::Wolfborn), blink = unit.has_rule(RuleId::RapidBlink);
        if ((wolf && unit.has_rule(RuleId::EnhancedWolfborn)) || (blink && unit.has_rule(RuleId::EnhancedRapidBlink))) return 6;
        return wolf || blink ? 3 : 0;
    }

    // Where the free move at the start of an activation (Bounding, Wolfborn, Rapid Blink: "up
    // to") takes the unit.
    static int free_move_target(const GameState& state, bool is_unit_a, int reach) {
        const int foe = is_unit_a ? state.pos_b : state.pos_a;
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        if (!state.present(!is_unit_a)) return 0;
        // Measured over all default units: only long-range shooters gain from keeping away.
        const bool long_range = unit->ai_type == AIType::Shooting && state.get_effective_shooting_range(*unit, is_unit_a) >= 24;
        if (!long_range) return foe;
        return state.can_shoot(is_unit_a) ? extra_move_target(state, is_unit_a, reach) : ranged_move_target(state, is_unit_a, false);
    }

    // Where the melee plan heads: for the enemy, but not into the charge range of one that
    // would rather fight, as long as the spot just outside it still holds the objective.
    static int melee_move_target(const GameState& state, bool is_unit_a, int speed) {
        if (!state.present(!is_unit_a)) return 0;
        const int pos = is_unit_a ? state.pos_a : state.pos_b;
        const int foe = is_unit_a ? state.pos_b : state.pos_a;
        const Unit* enemy = is_unit_a ? state.unit_b_ptr : state.unit_a_ptr;
        if (enemy->ai_type != AIType::Melee || enemy->has_rule(RuleId::Cumbersome) || enemy->has_rule(RuleId::Immobile)) return foe;
        const int away = pos < foe ? -1 : 1, gap = std::abs(foe - pos);
        const int reach = state.get_charge_distance(*enemy, !is_unit_a);
        // It never steps back, and keeps out of reach of the enemy's free move too if it can.
        for (int keep = std::min(gap, reach + free_move(*enemy) + 1); keep > reach; --keep)
            if (gap - speed < keep && std::abs(foe + away * keep) <= OBJECTIVE_CONTROL_RANGE) return foe + away * keep;
        return foe;
    }

    // Where Hit & Run and the like ("may move by up to X inches") take the unit; its own
    // position if it is better off staying. A unit never gives up the objective for it.
    // Shooters back away from the enemy as far as they can still shoot and get to the
    // objective in time; fighters just use it to get to the objective.
    static int extra_move_target(const GameState& state, bool is_unit_a, int reach) {
        const int pos = is_unit_a ? state.pos_a : state.pos_b;
        const int foe = is_unit_a ? state.pos_b : state.pos_a;
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        if ((is_unit_a ? state.state_a : state.state_b).is_shaken()) return pos;   // must stay idle
        const bool enemy_near = state.present(!is_unit_a);
        const bool shooter = uses_ranged_plan(state, is_unit_a);
        const int range = shooter ? state.get_effective_shooting_range(*unit, is_unit_a) : 0;
        const int walk = state.get_move_speed(*unit, is_unit_a) * std::max(0, int(MAX_ROUNDS) - int(state.current_round));
        const auto need = [](int p) { return std::max(0, std::abs(p) - int(OBJECTIVE_CONTROL_RANGE)); };
        int nearest = need(pos);
        for (int p = pos - reach; p <= pos + reach; ++p)
            if (!enemy_near || p == pos || GameState::may_stand(p, foe)) nearest = std::min(nearest, need(p));
        const int allowed = shooter && nearest > 0 ? std::max(nearest, walk) : nearest;
        const auto value = [&](int p) {      // compared in order: safety, objective, not moving
            const int distance = shooter ? std::min(std::abs(p - foe), range) : 0;
            return std::tuple(distance, -need(p), -std::abs(p - pos));
        };
        int best = need(pos) <= allowed ? pos : 1000;
        for (int p = pos - reach; p <= pos + reach; ++p) {
            if ((enemy_near && p != pos && !GameState::may_stand(p, foe)) || need(p) > allowed) continue;
            if (best == 1000 || value(p) > value(best)) best = p;
        }
        return best == 1000 ? pos : best;
    }

    static int ranged_move_target(const GameState& state, bool is_unit_a, bool rush) {
        const RangedPlan p = ranged_plan(state, is_unit_a);
        return rush ? p.objective_point : p.advance_target;
    }

private:
    static ActionType decide_ranged(const GameState& state, bool is_unit_a) {
        const Unit* unit = is_unit_a ? state.unit_a_ptr : state.unit_b_ptr;
        const RangedPlan p = ranged_plan(state, is_unit_a);
        const int after_advance = std::clamp(p.advance_target, p.pos - p.move, p.pos + p.move);
        const bool in_range_after_advance = std::abs(p.foe - after_advance) <= p.range;

        if (state.can_charge(is_unit_a)) {
            // A tie goes to shooting: nobody strikes back at it.
            const bool melee_better = unit->charging_damage > unit->shooting_damage * (1 + 1e-9);
            if (melee_better || (!p.in_range && !in_range_after_advance)) return ActionType::Charge;
        }

        if (p.need == 0)                                     // on the objective: stay and shoot,
            return !p.in_range && in_range_after_advance     // shifting within it if that finds a shot
                ? ActionType::Advance : ActionType::Hold;
        if (p.must_rush) return ActionType::Rush;            // out of time: run for the objective
        if (p.in_range && !p.must_move) return ActionType::Hold;  // stand and shoot
        if (p.must_move || in_range_after_advance) return ActionType::Advance;
        return ActionType::Rush;                             // nothing to shoot: close the distance
    }

    // Cumbersome: only Hold or Advance, and no shooting after moving. It shoots while there is
    // time to spare, then walks to the objective, unless it can't get there anymore.
    static ActionType decide_cumbersome(const GameState& state, bool is_unit_a) {
        const RangedPlan p = ranged_plan(state, is_unit_a);
        if (!uses_ranged_plan(state, is_unit_a)) {
            if (p.need == 0 || (p.must_rush && state.can_shoot(is_unit_a))) return ActionType::Hold;
            return ActionType::Advance;
        }
        if (p.need == 0) {
            const int after_advance = std::clamp(p.advance_target, p.pos - p.move, p.pos + p.move);
            return !p.in_range && p.rounds_left && std::abs(p.foe - after_advance) <= p.range
                ? ActionType::Advance : ActionType::Hold;
        }
        return p.in_range && (!p.must_move || p.must_rush) ? ActionType::Hold : ActionType::Advance;
    }

    static ActionType decide_move_to_objective(const GameState& state, bool is_unit_a) {
        i8 my_pos = is_unit_a ? state.pos_a : state.pos_b;

        // Already at objective?
        if (std::abs(my_pos) <= OBJECTIVE_CONTROL_RANGE) {
            return ActionType::Hold;
        }

        // Rush to objective
        return ActionType::Rush;
    }
};

} // namespace battle
