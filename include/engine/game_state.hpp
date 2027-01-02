#pragma once

#include "core/types.hpp"
#include "core/unit.hpp"
#include "simulation/sim_state.hpp"
#include "rules/movement_rules.hpp"
#include <array>
#include <algorithm>
#include <cstdlib>

namespace battle {

// ==============================================================================
// Game Constants
// ==============================================================================

constexpr i8 STARTING_DISTANCE = 12;   // Units start 12" from center (24" apart)
constexpr i8 OBJECTIVE_CONTROL_RANGE = 3;  // Must be within 3" to control
constexpr u8 MAX_ROUNDS = 4;
// Movement constants kept for reference, but actual values from MovementCalculator
constexpr u8 STANDARD_MOVE = 6;
constexpr u8 FAST_MOVE = 9;       // Fast: +3" movement (was 8, corrected)
constexpr u8 SLOW_MOVE = 4;       // Slow: -2" movement
constexpr u8 RUSH_MULTIPLIER = 2;      // Rush = 2x movement
constexpr u8 CHARGE_DISTANCE = 12;     // Standard charge distance
constexpr u8 FAST_CHARGE_DISTANCE = 15; // Fast units can charge from farther (9" move + 6" charge)

// ==============================================================================
// Action Types
// ==============================================================================

enum class ActionType : u8 {
    Hold = 0,       // Stay in place (can shoot with bonuses if Relentless)
    Advance = 1,    // Move 6" and shoot
    Rush = 2,       // Move 12", no shooting
    Charge = 3,     // Move 12" into melee
    Rally = 4,      // Remove Shaken status
    Idle = 5        // Forced idle (destroyed/routed)
};

// ==============================================================================
// Combat Results
// ==============================================================================

struct CombatResult {
    u16 wounds_dealt = 0;
    u8 models_killed = 0;
    u32 self_destruct_hits = 0;  // Hits to return to attacker from SelfDestruct
    bool target_destroyed = false;
    bool target_shaken = false;
    bool target_routed = false;
    u8 brace_left = 0;           // the target's Brace dice that found no Impact roll to cancel
};

// ==============================================================================
// Game Statistics (for tiebreakers)
// ==============================================================================

struct GameStats {
    u16 wounds_dealt_a = 0;
    u16 wounds_dealt_b = 0;
    u8 models_killed_a = 0;
    u8 models_killed_b = 0;
    u8 rounds_holding_a = 0;
    u8 rounds_holding_b = 0;
    bool first_blood_a = false;
    bool first_blood_b = false;
    bool first_blood_set = false;

    void record_wounds(bool is_unit_a, u16 wounds, u8 models) {
        if (is_unit_a) {
            wounds_dealt_a += wounds;
            models_killed_a += models;
        } else {
            wounds_dealt_b += wounds;
            models_killed_b += models;
        }

        if (!first_blood_set && (wounds > 0 || models > 0)) {
            first_blood_set = true;
            if (is_unit_a) first_blood_a = true;
            else first_blood_b = true;
        }
    }

    void reset() {
        wounds_dealt_a = 0;
        wounds_dealt_b = 0;
        models_killed_a = 0;
        models_killed_b = 0;
        rounds_holding_a = 0;
        rounds_holding_b = 0;
        first_blood_a = false;
        first_blood_b = false;
        first_blood_set = false;
    }
};

// ==============================================================================
// Game State - Optimized to avoid copying units
// ==============================================================================

struct GameState {
    enum class Owner { None, A, B };
    Owner owner = Owner::None;
    bool returned_a = false, returned_b = false;
    bool moved_a = false, moved_b = false;

    // Const pointers to original units (no copying!)
    const Unit* unit_a_ptr = nullptr;
    const Unit* unit_b_ptr = nullptr;

    // Lightweight mutable state (~70 bytes each instead of ~3KB)
    UnitSimState state_a;
    UnitSimState state_b;

    // Positions: distance from center (negative = A's side, positive = B's side)
    i8 pos_a = -STARTING_DISTANCE;
    i8 pos_b = STARTING_DISTANCE;

    // Game progress
    u8 current_round = 1;
    bool unit_a_activated = false;
    bool unit_b_activated = false;
    bool in_melee = false;

    // Ambush/Reserve tracking
    bool unit_a_in_reserve = false;      // Unit A is in Ambush reserve
    bool unit_b_in_reserve = false;      // Unit B is in Ambush reserve
    bool unit_a_deployed_this_round = false;  // Can't contest objectives this round
    bool unit_b_deployed_this_round = false;  // Can't contest objectives this round

    // Round in which each unit was first out of action (0: still in the game)
    u8 out_round_a = 0, out_round_b = 0;
    void note_losses() {
        if (!out_round_a && state_a.is_out_of_action()) out_round_a = current_round;
        if (!out_round_b && state_b.is_out_of_action()) out_round_b = current_round;
    }

    // Statistics
    GameStats stats;

    // Get UnitView for convenient access
    UnitView view_a() { return UnitView(unit_a_ptr, &state_a); }
    UnitView view_b() { return UnitView(unit_b_ptr, &state_b); }
    UnitView view(bool is_unit_a) { return is_unit_a ? view_a() : view_b(); }

    // Initialization - just sets pointers and resets state (no copying!)
    void init(const Unit& a, const Unit& b) {
        owner = Owner::None;
        returned_a = returned_b = false;
        moved_a = moved_b = false;
        unit_a_ptr = &a;
        unit_b_ptr = &b;
        state_a.init_from(a);
        state_b.init_from(b);
        pos_a = -STARTING_DISTANCE;
        pos_b = STARTING_DISTANCE;
        current_round = 1;
        unit_a_activated = false;
        unit_b_activated = false;
        in_melee = false;
        out_round_a = out_round_b = 0;
        unit_a_in_reserve = false;
        unit_b_in_reserve = false;
        unit_a_deployed_this_round = false;
        unit_b_deployed_this_round = false;
        stats.reset();
    }

    // Position helpers
    i8 distance_between() const {
        return static_cast<i8>(std::abs(pos_b - pos_a));
    }

    bool present(bool a) const {
        return a ? !unit_a_in_reserve && !state_a.is_out_of_action()
                 : !unit_b_in_reserve && !state_b.is_out_of_action();
    }

    bool eligible(bool a) const {
        return present(a) && !(a ? state_a : state_b).is_shaken() && !(a ? unit_a_deployed_this_round : unit_b_deployed_this_round)
            && std::abs(a ? pos_a : pos_b) <= OBJECTIVE_CONTROL_RANGE;
    }

    bool unit_a_controls_objective() const { return owner == Owner::A; }
    bool unit_b_controls_objective() const { return owner == Owner::B; }
    bool is_contested() const {
        return eligible(true) && eligible(false);
    }

    static constexpr int CLEARANCE = 2;   // "over 1\"" on the 1" grid

    // Only a charge may end within 1" of an enemy. A line has no sideways, though: on a table
    // a unit goes around one that stands in front of the marker, and next to it there is room
    // both beside that enemy and within 3" of the marker.
    static bool may_stand(int spot, int foe) {
        return std::abs(spot - foe) >= CLEARANCE || (spot != foe && std::abs(spot) < int(OBJECTIVE_CONTROL_RANGE));
    }

    // No invisible position clamp from a reserve, casualty or routed opponent.
    void move_toward(bool a, int target, int allowance) {
        if (!present(a) || in_melee || allowance <= 0 || (a ? unit_a_ptr : unit_b_ptr)->has_rule(RuleId::Immobile)) return;
        auto& pos = a ? pos_a : pos_b;
        int dest = std::clamp(target, pos - allowance, pos + allowance);
        // The arena is one line, but on a real table a unit can skirt around another:
        // units may move past each other. They can't end too close, though.
        if (present(!a)) {
            const int foe = a ? pos_b : pos_a;
            if (std::abs(dest - foe) < CLEARANCE) {
                const int side = pos < foe ? -1 : 1;
                int spot = std::abs(pos - foe) < CLEARANCE ? int(pos) : foe + side * CLEARANCE;
                if (std::abs(target) <= int(OBJECTIVE_CONTROL_RANGE)) {      // it wants to get to the marker
                    for (int p : {spot, foe + side * CLEARANCE, foe - side * CLEARANCE, foe + side, foe - side}) {
                        if (std::abs(p) > int(OBJECTIVE_CONTROL_RANGE) || std::abs(p - pos) > allowance ||
                            (p != pos && !may_stand(p, foe))) continue;
                        spot = p;
                        break;
                    }
                }
                dest = spot;
            }
        }
        if (pos != dest) {
            (a ? moved_a : moved_b) = true;
            (a ? state_a : state_b).moved = true;
        }
        pos = static_cast<i8>(dest);
    }

    bool can_return(bool a) const {
        const auto& side = a ? state_a : state_b;
        return side.is_out_of_action() && !(a ? returned_a : returned_b)
            && (a ? unit_a_ptr : unit_b_ptr)->has_rule(RuleId::Reinforcement);
    }

    void reinforce(bool a) {
        if (current_round < 2 || current_round > MAX_ROUNDS || !can_return(a)) return;
        // In the one-dimensional arena prefer the original deployment endpoint.
        int edge = a ? -STARTING_DISTANCE : STARTING_DISTANCE;
        int enemy = a ? pos_b : pos_a;
        if (present(!a) && std::abs(enemy - edge) <= 9) edge = -edge;
        if (present(!a) && std::abs(enemy - edge) <= 9) return;
        (a ? pos_a : pos_b) = static_cast<i8>(edge);
        (a ? state_a : state_b).init_from(*(a ? unit_a_ptr : unit_b_ptr));
        (a ? returned_a : returned_b) = true;
        (a ? out_round_a : out_round_b) = 0;      // unless the copy is lost, too
        (a ? unit_a_deployed_this_round : unit_b_deployed_this_round) = true;
        in_melee = false;
    }

    static int enhanced_speed(const Unit& u, const UnitSimState& st) {
        return (u.has_rule(RuleId::Lustbound) &&
                (u.has_rule(RuleId::EnhancedLustbound) || st.modifiers.has_rule(RuleId::EnhancedLustbound))) ||
               (u.has_rule(RuleId::Scurry) &&
                (u.has_rule(RuleId::EnhancedScurry) || st.modifiers.has_rule(RuleId::EnhancedScurry)));
    }

    static int movement_limit(const Unit& unit, const UnitSimState& status, int amount) {
        if (status.modifiers.has_rule(RuleId::DifficultTerrainDebuff) &&
            !unit.has_rule(RuleId::Strider) && !unit.has_rule(RuleId::Flying) &&
            !status.modifiers.has_rule(RuleId::Flying)) amount = std::min(amount,6);
        return std::max(0,amount);
    }

    u8 get_move_speed(const Unit& unit) const {
        return get_move_speed(unit,&unit == unit_a_ptr);
    }

    u8 get_move_speed(const Unit& unit, bool a) const {
        const auto& status = a ? state_a : state_b;
        return movement_limit(unit,status, MovementCalculator::calculate_move_distance(
            unit, nullptr, MovementContext::MoveType::ADVANCE) + status.speed_spell + status.advance_spell + enhanced_speed(unit,status));
    }

    static int adjusted_range(int base, bool charge, const Unit& source, const Unit& target,
                              const UnitSimState& target_state, const UnitSimState* shooter = nullptr, bool unstoppable = false) {
        if (!base) return 0;
        if (!charge && source.has_rule(RuleId::IncreasedShootingRange)) base += 6;
        if (source.has_rule(RuleId::Highborn)) base += (charge ? 2 : 4) * (source.has_rule(RuleId::EnhancedHighborn) || (shooter && shooter->modifiers.has_rule(RuleId::EnhancedHighborn)) ? 2 : 1);
        bool stationary = !target_state.activated || !target_state.moved;
        // Different rules, so they add up.
        const int cuts = (charge && stationary && target.has_rule(RuleId::MeleeShrouding)) +
            (target.has_rule(RuleId::Darkborn) && (stationary || target.has_rule(RuleId::EnhancedDarkborn) || target_state.modifiers.has_rule(RuleId::EnhancedDarkborn))) +
            (target.has_rule(RuleId::Shadowborn) && (stationary || target.has_rule(RuleId::EnhancedShadowborn) || target_state.modifiers.has_rule(RuleId::EnhancedShadowborn))) +
            (!charge && stationary && target.has_rule(RuleId::RangedShrouding));
        if (cuts) base = std::min(base, std::max(6, base - cuts * (charge ? 2 : 4)));
        // Aircraft, only in full games. Unstoppable "ignores all negative modifiers".
        return !charge && target_state.table.aircraft && !unstoppable ? std::max(0, base - 12) : base;
    }

    // A mirror match can use the very same loadout on both sides.
    // The acting side determines which mutable grants and history apply.
    u8 get_charge_distance(const Unit& unit) const {
        return get_charge_distance(unit,&unit == unit_a_ptr);
    }

    u8 get_charge_distance(const Unit& unit, bool a) const {
        const auto& actor = a ? state_a : state_b;
        const auto* target = a ? unit_b_ptr : unit_a_ptr;
        int base = MovementCalculator::calculate_charge_range(unit,nullptr) +
                   2*(actor.speed_spell + enhanced_speed(unit,actor));
        if (target) base = adjusted_range(std::max(0,base),true,unit,*target,
                                          a ? state_b : state_a,&actor);
        // Teleport places the unit up to 3" away before the charge itself.
        const bool teleports = unit.has_rule(RuleId::Teleport) || actor.modifiers.has_rule(RuleId::Teleport);
        return static_cast<u8>(movement_limit(unit,actor,base) + 3 * teleports);
    }

    u8 get_effective_shooting_range(const Unit& unit) const {
        return get_effective_shooting_range(unit,&unit == unit_a_ptr);
    }

    u8 get_effective_shooting_range(const Unit& unit, bool a) const {
        const auto& actor = a ? state_a : state_b;
        const auto* target = a ? unit_b_ptr : unit_a_ptr;
        if (!target) return unit.max_range;
        int longest = 0;
        for (int i = 0; i < unit.weapon_count; ++i) {
            const auto& w = unit.weapons[i];
            if (!w.is_ranged() || w.has_rule(RuleId::CrossingStrike) ||
                (w.has_rule(RuleId::Limited) && actor.is_limited_weapon_used(i))) continue;
            longest = std::max(longest,int(w.range));
        }
        return adjusted_range(longest ? longest + actor.range_spell : 0,false,unit,*target,
                              a ? state_b : state_a,&actor);
    }

    bool cross(bool a, int allowance) {
        const auto& unit = *(a ? unit_a_ptr : unit_b_ptr);
        if (!present(a) || !present(!a) || in_melee || (!unit.has_rule(RuleId::Flying) && !(a ? state_a : state_b).modifiers.has_rule(RuleId::Flying))
            || distance_between() + CLEARANCE > allowance) return false;
        auto& pos = a ? pos_a : pos_b;
        int enemy = a ? pos_b : pos_a;
        pos = static_cast<i8>(enemy + (pos < enemy ? CLEARANCE : -CLEARANCE));
        (a ? state_a : state_b).moved = (a ? moved_a : moved_b) = true;
        return true;
    }

    void withdraw(bool a, int distance) {
        int pos = a ? pos_a : pos_b, enemy = a ? pos_b : pos_a;
        move_toward(a, std::clamp(pos + (pos < enemy ? -distance : distance), -60, 60), distance);
    }

    bool can_charge(bool is_unit_a) const {
        if (in_melee || !present(true) || !present(false)) return false;
        const Unit* unit = is_unit_a ? unit_a_ptr : unit_b_ptr;
        return !unit->has_rule(RuleId::Cumbersome) && !unit->has_rule(RuleId::Immobile) && distance_between() <= get_charge_distance(*unit,is_unit_a);
    }

    bool can_shoot(bool is_unit_a) const {
        if (in_melee || !present(true) || !present(false)) return false;
        const Unit* shooter = is_unit_a ? unit_a_ptr : unit_b_ptr;
        auto range = get_effective_shooting_range(*shooter,is_unit_a);
        return range && range >= static_cast<u8>(distance_between());
    }

    // Game state checks
    bool is_game_over() const {
        if (current_round > MAX_ROUNDS) return true;
        if (state_a.is_out_of_action() && state_b.is_out_of_action())
            return !can_return(true) && !can_return(false);
        return false;
    }

    bool round_complete() const {
        return unit_a_activated && unit_b_activated;
    }

    void next_round() {
        current_round++;
        moved_a = moved_b = false;
        unit_a_activated = false;
        unit_b_activated = false;
        state_a.reset_round_state();
        state_b.reset_round_state();
    }

    void update_objective_control() {
        const bool a = eligible(true), b = eligible(false);
        if (is_contested()) owner = Owner::None;
        else if (a) owner = Owner::A;
        else if (b) owner = Owner::B;
        if (unit_a_controls_objective()) stats.rounds_holding_a++;
        if (unit_b_controls_objective()) stats.rounds_holding_b++;
    }
};

// ==============================================================================
// Game Result
// ==============================================================================

enum class GameWinner : u8 {
    UnitA = 0,
    UnitB = 1,
    Draw = 2
};

struct GameResult {
    GameWinner winner = GameWinner::Draw;
    GameStats stats;
    u8 rounds_played = 0;
    u8 out_round_a = 0, out_round_b = 0;  // round each unit was lost in, 0 if it survived
    bool a_destroyed = false;
    bool b_destroyed = false;
    bool a_routed = false;
    bool b_routed = false;

    // How the game ended: 0 = played out, 1/2 = unit A/B destroyed, 3/4 = unit A/B routed,
    // 5 = draw. With both units gone, the loser's end is the one that counts.
    u8 ending() const {
        const bool a_out = a_destroyed || a_routed, b_out = b_destroyed || b_routed;
        if (winner == GameWinner::Draw) return 5;
        if (winner == GameWinner::UnitB && a_out) return a_routed ? 3 : 1;
        if (winner == GameWinner::UnitA && b_out) return b_routed ? 4 : 2;
        return 0;
    }

    static GameResult determine(const GameState& state) {
        GameResult result;
        result.stats = state.stats;
        // GameRunner advances the round after scoring, including an early finish.
        result.rounds_played = std::min<int>(MAX_ROUNDS, state.current_round - 1);
        result.out_round_a = state.out_round_a;
        result.out_round_b = state.out_round_b;
        result.a_destroyed = state.state_a.is_destroyed();
        result.b_destroyed = state.state_b.is_destroyed();
        result.a_routed = state.state_a.is_routed();
        result.b_routed = state.state_b.is_routed();

        bool a_controls = state.unit_a_controls_objective();
        bool b_controls = state.unit_b_controls_objective();

        if (a_controls && !b_controls) {
            result.winner = GameWinner::UnitA;
        } else if (b_controls && !a_controls) {
            result.winner = GameWinner::UnitB;
        } else {
            // Nobody holds the marker. An Immobile unit can't walk to it, so it wins by
            // being the only one left.
            const bool a_left = state.present(true), b_left = state.present(false);
            if (a_left && !b_left && state.state_b.is_out_of_action() && state.unit_a_ptr->has_rule(RuleId::Immobile))
                result.winner = GameWinner::UnitA;
            else if (b_left && !a_left && state.state_a.is_out_of_action() && state.unit_b_ptr->has_rule(RuleId::Immobile))
                result.winner = GameWinner::UnitB;
        }

        return result;
    }
};

// ==============================================================================
// Match Result (Best of 3)
// ==============================================================================

struct MatchResult {
    u32 unit_a_id = 0;
    u32 unit_b_id = 0;
    u8 games_won_a = 0;
    u8 games_won_b = 0;
    GameWinner overall_winner = GameWinner::Draw;

    u32 total_wounds_dealt_a = 0;
    u32 total_wounds_dealt_b = 0;
    u16 total_models_killed_a = 0;
    u16 total_models_killed_b = 0;
    u8 total_rounds_holding_a = 0;
    u8 total_rounds_holding_b = 0;

    u8 games_played = 0;
    u8 rounds_played = 0;
    u8 objective_wins = 0;
    u8 elimination_wins = 0;
    u8 game_rounds[3] = {};      // rounds played in each game
    u8 game_endings[3] = {};     // GameResult::ending() of each game

    void add_game(const GameResult& game) {
        if (games_played < 3) {
            game_rounds[games_played] = game.rounds_played;
            game_endings[games_played] = game.ending();
        }
        ++games_played;
        rounds_played += game.rounds_played;
        if (game.winner != GameWinner::Draw) {
            const auto held = game.winner == GameWinner::UnitA
                ? game.stats.rounds_holding_a : game.stats.rounds_holding_b;
            if (held) ++objective_wins;
            else ++elimination_wins;
        }
        if (game.winner == GameWinner::UnitA) games_won_a++;
        else if (game.winner == GameWinner::UnitB) games_won_b++;

        total_wounds_dealt_a += game.stats.wounds_dealt_a;
        total_wounds_dealt_b += game.stats.wounds_dealt_b;
        total_models_killed_a += game.stats.models_killed_a;
        total_models_killed_b += game.stats.models_killed_b;
        total_rounds_holding_a += game.stats.rounds_holding_a;
        total_rounds_holding_b += game.stats.rounds_holding_b;
    }

    void determine_winner() {
        if (games_won_a > games_won_b) {
            overall_winner = GameWinner::UnitA;
        } else if (games_won_b > games_won_a) {
            overall_winner = GameWinner::UnitB;
        } else {
            if (total_wounds_dealt_a > total_wounds_dealt_b) {
                overall_winner = GameWinner::UnitA;
            } else if (total_wounds_dealt_b > total_wounds_dealt_a) {
                overall_winner = GameWinner::UnitB;
            } else if (total_models_killed_a > total_models_killed_b) {
                overall_winner = GameWinner::UnitA;
            } else if (total_models_killed_b > total_models_killed_a) {
                overall_winner = GameWinner::UnitB;
            } else if (total_rounds_holding_a > total_rounds_holding_b) {
                overall_winner = GameWinner::UnitA;
            } else if (total_rounds_holding_b > total_rounds_holding_a) {
                overall_winner = GameWinner::UnitB;
            } else {
                overall_winner = GameWinner::Draw;
            }
        }
    }

    // The same match told from unit B's side
    MatchResult flipped() const {
        MatchResult r = *this;
        std::swap(r.unit_a_id, r.unit_b_id);
        std::swap(r.games_won_a, r.games_won_b);
        std::swap(r.total_wounds_dealt_a, r.total_wounds_dealt_b);
        std::swap(r.total_models_killed_a, r.total_models_killed_b);
        std::swap(r.total_rounds_holding_a, r.total_rounds_holding_b);
        if (overall_winner == GameWinner::UnitA) r.overall_winner = GameWinner::UnitB;
        else if (overall_winner == GameWinner::UnitB) r.overall_winner = GameWinner::UnitA;
        for (u8& e : r.game_endings) if (e >= 1 && e <= 4) e = static_cast<u8>(((e - 1) ^ 1) + 1);
        return r;
    }
};

} // namespace battle
