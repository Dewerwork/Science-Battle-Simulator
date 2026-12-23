#pragma once

#include "core/types.hpp"
#include "core/unit.hpp"
#include "core/rule_registry.hpp"
#include "core/aura_processor.hpp"
#include "engine/dice.hpp"
#include "engine/game_state.hpp"
#include "engine/registry_combat_resolver.hpp"
#include "engine/ai_controller.hpp"
#include "engine/rule_aware_ai.hpp"
#include "engine/match_logger.hpp"
#include "engine/spell_caster.hpp"
#include "rules/deployment_rules.hpp"
#include "rules/movement_rules.hpp"
#include <algorithm>
#include <optional>
#include <utility>

namespace battle {

// ==============================================================================
// Game Runner - Executes a complete game (optimized - no unit copying)
// ==============================================================================
// Uses the new registry-based combat resolver for rule processing.
// Integrates aura processing for faction rules and modifier effects.

class GameRunner {
    friend class ArmyBattle;   // plays each army activation as a duel (army/army_battle.hpp)
#ifdef BATTLE_TEST_DICE
    friend struct BattleScenarios;
    friend struct P1Scenarios;
    friend struct P2Scenarios;
#endif
public:
    explicit GameRunner(DiceRoller& dice, MatchLogger* logger = nullptr)
        : dice_(dice)
        , registry_(get_default_registry())  // Use shared singleton (avoids ~93KB stack allocation)
        , combat_(registry_, dice, logger)
        , spell_caster_(dice, logger)
        , logger_(logger)
    {
        // Register default auras
        register_default_auras(aura_processor_);
    }

    // Run a single game between two units
    GameResult run_game(const Unit& unit_a, const Unit& unit_b) {
        start_game(unit_a, unit_b);

        // Store original positions before deployment
        i8 orig_pos_a = state_.pos_a;
        i8 orig_pos_b = state_.pos_b;

        // Apply deployment rules (Scout, Ambush, etc.)
        DeploymentProcessor::apply_deployment(state_, unit_a, unit_b);

        if (logger_) {
            logger_->on_game_start(unit_a, unit_b, state_.pos_a, state_.pos_b);

            // Log deployment rule changes
            log_deployment_rules(unit_a, true, orig_pos_a, state_.pos_a);
            log_deployment_rules(unit_b, false, orig_pos_b, state_.pos_b);

            // Log active movement rules for both units
            log_movement_rules(unit_a, true);
            log_movement_rules(unit_b, false);
        }

        // Run up to MAX_ROUNDS
        while (!state_.is_game_over() && state_.current_round <= MAX_ROUNDS) {
            run_round();
        }

        GameResult result = GameResult::determine(state_);

        if (logger_) {
            logger_->on_game_end(result, state_);
        }

        return result;
    }

    // Run a best-of-3 match
    MatchResult run_match(const Unit& unit_a, const Unit& unit_b, u8* winners = nullptr) {
        MatchResult result;
        result.unit_a_id = unit_a.unit_id;
        result.unit_b_id = unit_b.unit_id;

        if (logger_) {
            logger_->on_match_start(unit_a, unit_b, dice_.get_seed());
        }

        for (int game = 0; game < 3; ++game) {
            // Alternate starting positions each game
            bool positions_swapped = (game % 2 == 1);

            if (logger_) {
                logger_->on_match_game_start(static_cast<u8>(game + 1), positions_swapped);
            }

            GameResult game_result;
            if (!positions_swapped) {
                game_result = run_game(unit_a, unit_b);
            } else {
                // Swap positions for game 2
                game_result = run_game(unit_b, unit_a);
                // Flip the result perspective
                if (game_result.winner == GameWinner::UnitA) {
                    game_result.winner = GameWinner::UnitB;
                } else if (game_result.winner == GameWinner::UnitB) {
                    game_result.winner = GameWinner::UnitA;
                }
                // Swap stats
                std::swap(game_result.out_round_a,game_result.out_round_b);
                std::swap(game_result.a_destroyed,game_result.b_destroyed);
                std::swap(game_result.a_routed,game_result.b_routed);
                std::swap(game_result.stats.first_blood_a,game_result.stats.first_blood_b);
                std::swap(game_result.stats.wounds_dealt_a, game_result.stats.wounds_dealt_b);
                std::swap(game_result.stats.models_killed_a, game_result.stats.models_killed_b);
                std::swap(game_result.stats.rounds_holding_a, game_result.stats.rounds_holding_b);
            }

            if (winners) winners[game] = static_cast<u8>(game_result.winner);
            result.add_game(game_result);

            // Early exit if match is decided
            if (result.games_won_a == 2 || result.games_won_b == 2) {
                break;
            }
        }

        result.determine_winner();

        if (logger_) {
            logger_->on_match_end(result);
        }

        return result;
    }

private:
    // Single-use Buffs and Marks switch rules on and off during a game, so a unit that
    // has any plays as a copy; the loadout itself is shared between threads.
    struct SingleUseSide {
        const Unit* base = nullptr;  // null: no single-use rules
        Unit live;
        u8 active = 0;               // bit i: base->single_use[i] is switched on
    };
    SingleUseSide single_use_a_, single_use_b_;

    void start_game(const Unit& unit_a, const Unit& unit_b) {
        auto side = [](SingleUseSide& s, const Unit& unit) -> const Unit& {
            s.active = 0;
            s.base = unit.single_use_count ? &unit : nullptr;
            if (s.base) s.live = unit;
            return s.base ? s.live : unit;
        };
        const Unit& a = side(single_use_a_, unit_a);
        const Unit& b = side(single_use_b_, unit_b);
        state_.init(a, b);
        a_goes_first_ = true;
    }

    // Once per activation, before attacking: switch on the bearer's Buffs, or its Marks
    // and Debuffs on the enemy. Unused ones stay on and don't stack.
    void switch_on_single_use(bool a, bool on_enemy) {
        auto& side = a ? single_use_a_ : single_use_b_;
        if (!side.base) return;
        u8 active = side.active;
        for (u8 i = 0; i < side.base->single_use_count; ++i) {
            const auto& rule = single_use_rules[side.base->single_use[i]];
            if (rule.on_enemy != on_enemy || (active >> i & 1)) continue;
            active |= static_cast<u8>(1u << i);
            if (logger_) logger_->on_rule_triggered(rule.name, "switched_on", a);
        }
        if (active != side.active) side.live.set_single_use(*side.base, side.active = active);
    }

    // Switch off what the events since the last call have used up.
    void use_up(bool a, u32 events = 0) {
        auto& side = a ? single_use_a_ : single_use_b_;
        auto& raised = (a ? state_.state_a : state_.state_b).single_use_events;
        events |= raised;
        raised = 0;
        if (!side.active || !events) return;
        u8 active = side.active;
        for (u8 i = 0; i < side.base->single_use_count; ++i) {
            const auto& rule = single_use_rules[side.base->single_use[i]];
            if (!(active >> i & 1) || !(rule.used_by & events)) continue;
            active &= static_cast<u8>(~(1u << i));
            if (logger_) logger_->on_rule_triggered(rule.name, "used_up", a);
        }
        if (active != side.active) side.live.set_single_use(*side.base, side.active = active);
    }

    // One shooting attack with all weapons.
    CombatResult shoot(bool a, i8 distance, bool moved, bool rushed = false, bool crossing = false) {
        UnitView unit = state_.view(a), enemy = state_.view(!a);
        const auto before = unit.total_wounds_remaining();
        u32 own = USE_ATTACK | USE_SHOOT, theirs = USE_ATTACKED | USE_TARGETED;
        if (distance > 9) { own |= USE_SHOOT_FAR; theirs |= USE_SHOT_FAR; }
        if (rushed) own |= USE_RUSH_SHOT;
        if (!moved && RegistryCombatResolver::tough_majority(enemy)) own |= USE_SLAY;
        if (RegistryCombatResolver::stationary_target(enemy)) theirs |= distance > 12 ? USE_GUARDED | USE_ENTRENCHED : USE_GUARDED;
        auto result = combat_.resolve_shooting_phased(unit, enemy, distance, moved, crossing);
        unit.state->pending_morale |= unit.total_wounds_remaining() < before;   // Hazardous
        unit.state->shot |= unit.total_wounds_remaining() < before;
        enemy.state->shot |= result.wounds_dealt > 0;
        use_up(a, own);
        use_up(!a, theirs);
        return result;
    }

    int approach = -1;
    bool a_goes_first_ = true;
    int wounds_at_start_[2] = {0, 0};      // of a and b, when this activation began
    bool fought_ = false;                  // there was a melee in this activation
    bool acting_a_ = true;                 // whose activation it is
    bool reach_effects_done_ = false;      // 18" debuffs already applied in this activation
    bool spotted_this_activation_ = false; // Spotter token roll already made in this activation
    DiceRoller& dice_;
    const RuleRegistry& registry_;  // Reference to shared singleton (was value - caused stack overflow)
    RegistryCombatResolver combat_;
    SpellCaster spell_caster_;  // Handles spell casting phase
    MatchLogger* logger_;
    GameState state_;  // Reusable game state
    AuraProcessor aura_processor_;  // Handles aura effects


    void cast_without_opponent(UnitView caster, UnitView opponent, bool a) {
        UnitSimState absent{};
        opponent.state = &absent;
        spell_caster_.process_spell_phase(caster,opponent,127,a);
    }

    void cast(UnitView caster, UnitView enemy, i8 distance, bool a, ActionType before = ActionType::Idle) {
        const auto wounds = enemy.total_wounds_remaining();
        const auto count = enemy.alive_count();
        const auto own = caster.total_wounds_remaining();
        spell_caster_.process_spell_phase(caster,enemy,distance,a,before);
        if (enemy.state->push_pending) {
            push_away(!a);
            enemy.state->push_pending = false;
        }
        state_.stats.record_wounds(a, wounds-enemy.total_wounds_remaining(), count-enemy.alive_count());
        enemy.state->pending_morale |= enemy.total_wounds_remaining() < wounds;
        caster.state->pending_morale |= caster.total_wounds_remaining() < own;   // Hazardous spells
        use_up(a);
        use_up(!a);
    }

    // A move that is not part of the unit's own activation: rules about units that "didn't move
    // during its activation" don't count it.
    template <class F> void out_of_turn(UnitView unit, F move) {
        const bool moved = std::exchange(unit.state->moved, false);
        move();
        unit.state->moved_before |= unit.state->moved;
        unit.state->moved = moved;
    }

    // Mind Control and the like: "you may move it by up to 6"". Never closer to the objective.
    void push_away(bool a) {
        UnitView unit = state_.view(a);
        const int pos = a ? state_.pos_a : state_.pos_b, foe = a ? state_.pos_b : state_.pos_a;
        const int to = pos + (pos < foe ? -6 : 6);
        if (unit.has_rule(RuleId::Immobile) || std::abs(to) < std::abs(pos)) return;
        out_of_turn(unit, [&] { state_.withdraw(a,6); });
        unit.state->controlled = true;
    }

    void melee_morale(UnitView loser, bool a, u16 suffered, u16 inflicted) {
        const auto before = loser.total_wounds_remaining();
        const auto models = loser.alive_count();
        combat_.check_morale(loser,true,suffered,inflicted,a);
        use_up(a);
        if (loser.is_routed()) state_.stats.record_wounds(!a,before,models);
        loser.state->pending_morale = false;
    }

    void run_round() {
        if (logger_) {
            logger_->on_round_start(state_.current_round, state_);
        }

        // Clear "deployed this round" flags from previous round
        state_.unit_a_deployed_this_round = false;
        state_.unit_b_deployed_this_round = false;

        // Ambush deployment: Units in reserve can deploy at start of round 2+
        deploy_ambush_units();
        if (state_.current_round >= 2) {
            state_.reinforce(true);
            state_.reinforce(false);
        }

        // Process auras at round start
        // A and B are opponents even in mirror matches.
        aura_processor_.process_auras_1v1(
            *const_cast<Unit*>(state_.unit_a_ptr),
            *const_cast<Unit*>(state_.unit_b_ptr),
            state_.state_a.modifiers,
            state_.state_b.modifiers,
            state_.pos_a,
            state_.pos_b,
            false, state_.present(true), state_.present(false)
        );

        // Battleborn: 4+ to rally from Shaken at round start
        if (state_.present(true)) check_battleborn(true);   // Unit A
        if (state_.present(false)) check_battleborn(false);  // Unit B

        for (bool a : {true,false}) {
            auto u = state_.view(a);
            if (!state_.present(a)) continue;
            u.state->accumulator = std::min(6,u.state->accumulator + u.get_rule_value(RuleId::SpellAccumulator));
            if (u.has_rule(RuleId::CasterGroup)) u.state->caster_value = u.alive_count();
            if (!u.is_shaken() && (u.has_rule(RuleId::PiercingGrowth) || u.has_rule(RuleId::DefensiveGrowthAura) ||
                u.has_rule(RuleId::FortifiedGrowth) || u.has_rule(RuleId::PrecisionGrowth)))
                u.state->growth = std::min(4, u.state->growth + 1);
        }
        // Reserve casters bank tokens but cannot act or interfere off the table.
        if (!state_.state_a.is_out_of_action()) spell_caster_.grant_round_tokens(state_.state_a, true);
        if (!state_.state_b.is_out_of_action()) spell_caster_.grant_round_tokens(state_.state_b, false);

        // The side that finished activating first goes first next round; with one unit each
        // that only changes when a unit is activated twice. run_match swaps sides between games.
        const bool a_goes_first = a_goes_first_;
        const u8 initiative_roll = 0;
        const char* initiative_reason = "first_player";

        if (logger_) {
            logger_->on_initiative(state_.current_round, initiative_roll, a_goes_first, initiative_reason);
        }

        // First activation
        if (a_goes_first) {
            activate_unit(true);
            activate_unit(false);
        } else {
            activate_unit(false);
            activate_unit(true);
        }

        for (bool a : {a_goes_first,!a_goes_first}) {
            auto u = state_.view(a);
            if (state_.present(a) && (u.has_rule(RuleId::InquisitorialAgent) || u.has_rule(RuleId::MartialProwess)) &&
                !u.state->extra_used && worth_repeating(a)) {
                u.state->extra_used = true;
                if (logger_) logger_->on_rule_triggered(u.has_rule(RuleId::MartialProwess) ? "Martial Prowess" : "Inquisitorial Agent",
                                                        "extra_activation", u.is_fatigued());
                u.set_fatigued(false);
                activate_unit(a);
                if (a == a_goes_first) a_goes_first_ = !a_goes_first_;   // the other side was done first
                else a_goes_first_ = a_goes_first;
            }
        }
        for (bool a : {true,false})
            if (state_.view(a).has_rule(RuleId::CasterGroup)) state_.view(a).state->spell_tokens = 0;
        // End-round rule processing (Regeneration, etc.)
        if (state_.present(true)) process_end_round_rules(true);   // Unit A
        if (state_.present(false)) process_end_round_rules(false);  // Unit B

        // End of round - check objective control
        bool a_in_range = state_.eligible(true);
        bool b_in_range = state_.eligible(false);
        bool a_shaken = state_.state_a.is_shaken();
        bool b_shaken = state_.state_b.is_shaken();
        bool a_ooa = state_.state_a.is_out_of_action();
        bool b_ooa = state_.state_b.is_out_of_action();

        state_.update_objective_control();
        state_.note_losses();
        withdraw_for_copy(true);
        withdraw_for_copy(false);

        bool a_controls = state_.unit_a_controls_objective();
        bool b_controls = state_.unit_b_controls_objective();

        const char* control_reason = "none";
        if (a_controls && !b_controls) control_reason = "unit_a_controls";
        else if (b_controls && !a_controls) control_reason = "unit_b_controls";
        else if (state_.is_contested()) control_reason = "contested";
        else if (!a_in_range && !b_in_range) control_reason = "no_unit_in_range";

        if (logger_) {
            logger_->on_objective_control_check(
                state_.pos_a, state_.pos_b,
                a_in_range, b_in_range,
                a_shaken, b_shaken,
                a_ooa, b_ooa,
                a_controls, b_controls,
                control_reason);

            logger_->on_round_end(state_.current_round, state_);
        }

        state_.next_round();
    }

    // Is this the round for the one extra activation? It is for an attack, for getting onto
    // the objective in the last round, or for shaking off a Shaken status there.
    bool worth_repeating(bool a) {
        const int off = std::abs(a ? state_.pos_a : state_.pos_b) - int(OBJECTIVE_CONTROL_RANGE);
        const bool last = state_.current_round >= MAX_ROUNDS;
        if (state_.view(a).is_shaken()) return last && off <= 0;
        if (state_.can_charge(a) || state_.can_shoot(a)) return true;
        return last && off > 0;
    }

    // Reinforcement: a Shaken unit is worth more as a fresh copy, if that one still has
    // time to get to the objective.
    void withdraw_for_copy(bool a) {
        UnitView unit = state_.view(a);
        if (state_.current_round > 2 || (a ? state_.returned_a : state_.returned_b) || !state_.present(a) || !unit.is_shaken() ||
            !unit.has_rule(RuleId::Reinforcement)) return;
        unit.rout();
        if (logger_) logger_->on_rule_triggered("Reinforcement", "removed_from_table", state_.current_round);
    }

    static void record_kill(UnitView killer, UnitView victim) {
        auto& r = killer.state->resources;
        r.kills = std::min(2,r.kills+1);
        if (victim.has_rule(RuleId::Vengeance)) r.vengeance += victim.unit->bearers(RuleId::Vengeance, victim.unit->model_count);
    }

    // A Morale Test that a rule or spell makes a unit take.
    bool morale_test_passes(UnitView u) { return roll_morale_test(u, dice_, nullptr, true); }

    void reanimate(UnitView u) {
        u32 lost = 0;
        for (u8 i = 0; i < u.unit->model_count; ++i) lost += u.state->models[i].wounds_taken;
        u32 restored = dice_.roll_d6_target(lost, 5);
        const u32 successes = restored;
        for (u8 i = 0; i < u.unit->model_count && restored; ++i) {   // wounded survivors first
            auto& m = u.state->models[i];
            while (restored && m.is_alive() && m.wounds_taken) {
                --m.wounds_taken; --restored;
                if (!m.wounds_taken) m.state = ModelState::Healthy;
            }
        }
        for (u8 i = 0; i < u.unit->model_count && restored; ++i) {   // then dead models
            auto& m = u.state->models[i];
            if (m.is_alive()) continue;
            m.wounds_taken = static_cast<u8>(u.unit->models[i].tough - 1);
            m.state = m.wounds_taken ? ModelState::Wounded : ModelState::Healthy;
            ++u.state->alive_count;
            --restored;
            while (restored && m.wounds_taken) { --m.wounds_taken; --restored; }
            if (!m.wounds_taken) m.state = ModelState::Healthy;
        }
        if (logger_ && lost) {
            logger_->on_rule_triggered("Reanimation", "dice", lost);
            logger_->on_rule_triggered("Reanimation", "passed_on_5", successes);
        }
        if (logger_ && successes) logger_->on_rule_triggered("Reanimation", "restored", successes - restored);
    }

    // Once per activation, before attacking: effects on an enemy within 18".
    void reach_debuffs(bool is_unit_a) {
        UnitView unit = state_.view(is_unit_a);
        UnitView enemy = state_.view(!is_unit_a);
        if (reach_effects_done_ || unit.is_shaken() || !state_.present(is_unit_a) || !state_.present(!is_unit_a) ||
            state_.distance_between() > 18) return;
        reach_effects_done_ = true;
        if (unit.has_rule(RuleId::FatigueDebuff) && !enemy.is_fatigued()) {
            const bool passed = morale_test_passes(enemy);
            if (logger_) logger_->on_rule_triggered("Fatigue Debuff", "enemy_test_passed", passed);
            if (!passed) enemy.set_fatigued(true);
        }
        if (unit.has_rule(RuleId::SpellDrain) && enemy.spell_tokens()) {
            const bool passed = morale_test_passes(enemy);
            if (logger_) {
                logger_->on_rule_triggered("Spell Drain", "enemy_test_passed", passed);
                logger_->on_rule_triggered("Spell Drain", "enemy_tokens_before", static_cast<u32>(enemy.spell_tokens()));
                logger_->on_rule_triggered("Spell Drain", "tokens_lost", passed ? 0u : static_cast<u32>(std::min<int>(2,enemy.spell_tokens())));
            }
            if (!passed) enemy.state->spell_tokens = std::max(0,enemy.spell_tokens()-2);
        }
        // It would only spoil a charge.
        if (unit.has_rule(RuleId::MindControl) && !enemy.state->controlled && !enemy.has_rule(RuleId::Immobile) &&
            state_.distance_between() > 0 && !(unit.unit->ai_type != AIType::Shooting && state_.can_charge(is_unit_a))) {
            const bool passed = morale_test_passes(enemy);
            if (logger_) logger_->on_rule_triggered("Mind Control", "enemy_test_passed", passed);
            if (!passed) {
                const i8 from = is_unit_a ? state_.pos_b : state_.pos_a;
                push_away(!is_unit_a);
                log_rule_move(!is_unit_a, "Mind Control", from, 6);
            }
        }
        if (unit.has_rule(RuleId::MoraleDebuff)) enemy.state->morale_penalty = true;
        if (unit.has_rule(RuleId::SpeedDebuff) && enemy.state->speed_spell > -2) enemy.state->speed_spell -= 2;
        // Unit versions of the debuffs that spells also grant: the enemy gets them once.
        for (RuleId id : {RuleId::UnwieldyDebuff, RuleId::DifficultTerrainDebuff, RuleId::DangerousTerrainDebuff}) {
            if (!unit.has_rule(id) || enemy.modifiers().has_rule(id)) continue;
            ActiveModifier mod(id,1);
            mod.source = ModifierSource::DEBUFF;
            mod.duration = ModifierDuration::ONE_USE;
            enemy.modifiers().add_modifier(mod);
        }
        switch_on_single_use(is_unit_a, true);
    }

    // Checked at the start of the action and again after moving ("before attacking").
    void prepare_faction(bool a, bool after_move = false) {
        auto u = state_.view(a);
        if (after_move) reach_debuffs(a);
        else spotted_this_activation_ = false;
        if (!after_move && u.has_rule(RuleId::Mend)) {
            for (u8 i=0; i<u.unit->model_count; ++i) {
                if (!u.model_is_alive(i) || !u.model_wounds_taken(i) || u.unit->models[i].tough < 2) continue;
                auto& wounds = u.state->models[i].wounds_taken;
                const int mend_roll = (dice_.roll_d6()+1)/2;
                if (logger_) {
                    logger_->on_rule_triggered("Mend", "wounds_before", wounds);
                    logger_->on_rule_triggered("Mend", "d3_roll", static_cast<u32>(mend_roll));
                    logger_->on_rule_triggered("Mend", "wounds_removed", static_cast<u32>(std::min<int>(wounds,mend_roll)));
                }
                wounds = std::max(0,wounds-mend_roll);
                if (!wounds) u.state->models[i].state = ModelState::Healthy;
                break;
            }
        }
        if (!state_.present(!a)) return;
        auto& r = u.state->resources;
        int d = state_.distance_between();
        if (d <= 18) {
            r.precision_target |= u.get_rule_value(RuleId::PrecisionTarget)>0;
            r.piercing_target |= u.get_rule_value(RuleId::PiercingTarget)>0;
        }
        if (d <= 24) {
            if (!r.precision_used && u.has_rule(RuleId::PrecisionTag)) {
                r.precision_tags = u.get_rule_value(RuleId::PrecisionTag);
                r.precision_used = true;
            }
            if (!r.piercing_used && u.has_rule(RuleId::PiercingTag)) {
                r.piercing_tags = u.get_rule_value(RuleId::PiercingTag);
                r.piercing_used = true;
            }
        }
        if (d <= 30 && !spotted_this_activation_) {
            spotted_this_activation_ = true;
            for (int n = u.has_rule(RuleId::PrecisionSpotter) ? u.bearers(RuleId::PrecisionSpotter) : 0; n > 0; --n) {   // one try each
                const bool spotted = dice_.roll_d6() >= 4;
                r.precision_spots += spotted;
                if (logger_) logger_->on_rule_triggered("Precision Spotter", "token_roll_passed", spotted);
            }
            for (int n = u.has_rule(RuleId::PiercingSpotter) ? u.bearers(RuleId::PiercingSpotter) : 0; n > 0; --n) {   // one try each
                const bool spotted = dice_.roll_d6() >= 4;
                r.piercing_spots += spotted;
                if (logger_) logger_->on_rule_triggered("Piercing Spotter", "token_roll_passed", spotted);
            }
        }
    }

    void activate_unit(bool is_unit_a) {
        UnitView unit = state_.view(is_unit_a);
        UnitView enemy = state_.view(!is_unit_a);
        i8& my_pos = is_unit_a ? state_.pos_a : state_.pos_b;

        // Skip units in reserve (Ambush - haven't deployed yet)
        bool in_reserve = is_unit_a ? state_.unit_a_in_reserve : state_.unit_b_in_reserve;
        if (in_reserve) {
            if (is_unit_a) state_.unit_a_activated = true;
            else state_.unit_b_activated = true;
            return;
        }

        // Skip destroyed or routed units entirely (still mark as activated for round progression)
        if (unit.is_out_of_action()) {
            if (is_unit_a) state_.unit_a_activated = true;
            else state_.unit_b_activated = true;
            return;
        }

        if (logger_) {
            logger_->on_activation_start(is_unit_a, state_);
        }

        if (is_unit_a) state_.unit_a_activated = true;
        else state_.unit_b_activated = true;

        // Reset activation-specific state (Breath Attack can be used again)
        unit.reset_activation_state();
        unit.state->activated = true;
        enemy.state->pending_morale = unit.state->pending_morale = false;
        enemy.state->shot = unit.state->shot = false;
        wounds_at_start_[0] = state_.view(true).total_wounds_remaining();
        wounds_at_start_[1] = state_.view(false).total_wounds_remaining();
        fought_ = false;
        acting_a_ = is_unit_a;
        unit.state->scourge = enemy.state->scourge = 0;

        const bool had_enemy = state_.present(!is_unit_a);
        unit.state->spells_attempted = 0;
        unit.state->instinct = false;
        if (!unit.is_shaken() && !state_.in_melee) {
            if (unit.state->first_activation && unit.has_rule(RuleId::SurpriseAttack)
                && state_.present(!is_unit_a) && state_.distance_between() <= 6) {
                const u32 surprise_hits = dice_.roll_d6_target(unit.get_rule_value(RuleId::SurpriseAttack),2);
                RegistryCombatResolver::AutomaticHits surprise;
                surprise.ap = 1;
                surprise.attacker = &unit;
                const u32 failed = combat_.roll_automatic_hits(enemy,surprise_hits,surprise).wounds;
                if (logger_) {
                    logger_->on_rule_triggered("Surprise Attack", "dice", unit.get_rule_value(RuleId::SurpriseAttack));
                    logger_->on_rule_triggered("Surprise Attack", "hits_on_2", surprise_hits);
                    logger_->on_rule_triggered("Surprise Attack", "unsaved_vs_ap1", failed);
                    logger_->on_rule_triggered("Surprise Attack", "distance", static_cast<u32>(state_.distance_between()));
                }
                inflict(is_unit_a, failed);
            }
            if (!unit.has_rule(RuleId::Immobile) &&
                (unit.has_rule(RuleId::Wolfborn) || unit.has_rule(RuleId::RapidBlink) || unit.has_rule(RuleId::Bounding))) {
                int d = (dice_.roll_d6()+1)/2 + unit.has_rule(RuleId::Bounding);
                if ((unit.has_rule(RuleId::Wolfborn) && (unit.has_rule(RuleId::EnhancedWolfborn) || unit.modifiers().use(RuleId::EnhancedWolfborn))) ||
                    (unit.has_rule(RuleId::RapidBlink) && (unit.has_rule(RuleId::EnhancedRapidBlink) || unit.modifiers().use(RuleId::EnhancedRapidBlink))))
                    d += (dice_.roll_d6()+1)/2;
                const i8 from = is_unit_a ? state_.pos_a : state_.pos_b;
                state_.move_toward(is_unit_a, RuleAwareAI::free_move_target(state_, is_unit_a, d), d);
                log_rule_move(is_unit_a, unit.has_rule(RuleId::Wolfborn) ? "Wolfborn" :
                    unit.has_rule(RuleId::RapidBlink) ? "Rapid Blink" : "Bounding", from, d);
            }
            unit.state->instinct = unit.has_rule(RuleId::Instinctive) &&
                (state_.can_charge(is_unit_a) || state_.can_shoot(is_unit_a));
        }
        // A unit about to walk first casts what makes it move further. Its other spells wait
        // until after the move, when more enemies are in range (or the unit has stopped).
        if (unit.is_caster() && !unit.is_shaken() && state_.present(!is_unit_a)) {
            const ActionType plan = RuleAwareAI::decide_action(state_, is_unit_a);
            if (plan == ActionType::Advance || plan == ActionType::Rush)
                cast(unit,enemy,state_.distance_between(),is_unit_a,plan);
        }
        // Reanimation: roll a die per lost wound/model; each 5+ restores one.
        if (unit.has_rule(RuleId::ReanimationAura)) reanimate(unit);
        bool longer_charge = false;
        // Versatile Reach: +2" charge if that brings the enemy into reach, otherwise +4" range.
        if (unit.has_rule(RuleId::VersatileReachAura) && !unit.is_shaken() && state_.present(!is_unit_a) && !state_.in_melee) {
            const int d = state_.distance_between();
            const int charge = state_.get_charge_distance(*unit.unit, is_unit_a);
            if (d > charge && d <= charge + 2 && unit.unit->ai_type != AIType::Shooting) {
                unit.state->speed_spell += 1;
                longer_charge = true;
            } else unit.state->range_spell = std::max<u8>(unit.state->range_spell, 4);
        }
        // Once-per-activation debuffs on the enemy apply to its next Morale Test / move.
        // "Before attacking": checked now and, if the enemy is not in reach yet, again after moving.
        if (!unit.is_shaken()) switch_on_single_use(is_unit_a, false);
        reach_effects_done_ = false;
        reach_debuffs(is_unit_a);
        // Speed Feat: once per game, +2" Advance and +4" Rush/Charge, used on the first move.
        if (unit.has_rule(RuleId::SpeedFeatAura) && !unit.state->resources.speed_feat_used &&
            !unit.is_shaken() && !state_.in_melee) {
            unit.state->speed_spell += 2;
            unit.state->resources.speed_feat_used = true;
            if (logger_) logger_->on_rule_triggered("Speed Feat", "used", state_.current_round);
        }
        unit.state->first_activation = false;
        // Get AI decision using rule-aware AI
        ActionType action = RuleAwareAI::decide_action(state_, is_unit_a);
        if (longer_charge && action != ActionType::Charge) {      // Versatile Reach is for the range then
            unit.state->speed_spell -= 1;
            unit.state->range_spell = std::max<u8>(unit.state->range_spell, 4);
        }
        unit.state->choose_ap = RegistryCombatResolver::prefers_ap(unit, enemy, action == ActionType::Charge);

        // Log AI decision with context
        if (logger_) {
            i8 dist_to_enemy = state_.distance_between();
            i8 dist_to_objective = static_cast<i8>(std::abs(my_pos));
            bool controls = is_unit_a ? state_.unit_a_controls_objective() : state_.unit_b_controls_objective();

            const char* reasoning = get_ai_reasoning(action, state_, is_unit_a);

            logger_->on_ai_decision(
                is_unit_a,
                unit.unit->ai_type,
                action,
                my_pos,
                dist_to_enemy,
                dist_to_objective,
                controls,
                state_.in_melee,
                unit.is_shaken(),
                unit.is_fatigued(),
                enemy.is_out_of_action(),
                unit.effective_max_range(),  // Use effective range (includes Darkborn bonus)
                state_.get_move_speed(*unit.unit,is_unit_a),
                reasoning);
        }

        // Pre-movement: Wolfborn - place models within 3" before normal action
        const bool moving = action == ActionType::Advance || action == ActionType::Rush || action == ActionType::Charge;
        if (moving && (unit.has_rule(RuleId::Teleport) || unit.modifiers().use(RuleId::Teleport))) {
            const i8 from = is_unit_a ? state_.pos_a : state_.pos_b;
            const int reach = action == ActionType::Rush ? 6 : 3;
            state_.move_toward(is_unit_a, action != ActionType::Charge ? destination(is_unit_a, reach, action == ActionType::Rush) :
                is_unit_a ? state_.pos_b : state_.pos_a, reach);
            log_rule_move(is_unit_a, "Teleport", from, reach);
        }
        // "Counts as being in Dangerous terrain": it hurts units that move and those that don't.
        if (unit.modifiers().use(RuleId::DangerousTerrainDebuff) &&
            !unit.has_rule_with_modifiers(RuleId::Flying)) {
            u32 dice_count = unit.total_wounds_remaining();
            u32 wounds = 0;
            const u32 terrain_dice = dice_count;
            while (dice_count--) wounds += dice_.roll_d6() == 1;
            if (logger_) {
                logger_->on_rule_triggered("Dangerous Terrain Debuff", "dice", terrain_dice);
                logger_->on_rule_triggered("Dangerous Terrain Debuff", "wounds_on_1", wounds);
            }
            inflict(!is_unit_a,wounds);
            if (!state_.present(is_unit_a)) return;
        }
        if (action != ActionType::Rally && action != ActionType::Idle)
            prepare_faction(is_unit_a);
        // Execute action
        switch (action) {
            case ActionType::Hold:
                execute_hold(is_unit_a);
                break;

            case ActionType::Advance:
                execute_advance(is_unit_a);
                break;

            case ActionType::Rush:
                execute_rush(is_unit_a);
                break;

            case ActionType::Charge:
                execute_charge(is_unit_a);
                break;

            case ActionType::Rally:
                if (logger_) {
                    logger_->on_status_changed(is_unit_a, UnitStatus::Shaken, UnitStatus::Normal, "rallied");
                }
                unit.rally();
                break;

            case ActionType::Idle:
            default:
                // Do nothing
                break;
        }

        // Units that were in melee don't test for wounds at the end of the activation.
        if (!fought_ && enemy.state->pending_morale && !enemy.is_out_of_action())
            combat_.check_morale(enemy,false,0,0,!is_unit_a);
        if (!fought_ && unit.state->pending_morale && !unit.is_out_of_action())
            combat_.check_morale(unit,false,0,0,is_unit_a);
        use_up(is_unit_a);
        use_up(!is_unit_a);
        enemy.state->pending_morale = unit.state->pending_morale = false;
        unit.state->instinct = false;
        wounds_at_start_[0] = wounds_at_start_[1] = 0;
        if (had_enemy && enemy.is_destroyed()) record_kill(unit,enemy);
        if (unit.is_destroyed() && had_enemy) record_kill(enemy,unit);
        if (had_enemy && enemy.is_destroyed() && unit.has_rule(RuleId::DefensiveFrenzy))
            unit.state->frenzy = std::min(2,unit.state->frenzy+1);
        if (moving) {
            unit.modifiers().use(RuleId::DifficultTerrainDebuff);
            unit.modifiers().use(RuleId::Flying);
            unit.modifiers().use(RuleId::EnhancedLustbound);
            unit.modifiers().use(RuleId::EnhancedScurry);
        }
        if (unit.has_rule(RuleId::Dash) && !unit.state->dashed && state_.present(is_unit_a) &&
            action != ActionType::Rally && !unit.is_shaken() && !unit.has_rule(RuleId::Immobile) && !state_.in_melee) {
            unit.state->dashed = true;
            const i8 from = is_unit_a ? state_.pos_a : state_.pos_b;
            const int d = 1+(dice_.roll_d6()+1)/2;
            state_.move_toward(is_unit_a,0,d);
            log_rule_move(is_unit_a, "Dash", from, d);
        }
        if (unit.has_rule(RuleId::AmbushReDeployment) && !unit.state->redeployed &&
            state_.current_round < 4 && state_.present(is_unit_a) && !state_.in_melee &&
            state_.distance_between() > 12) {
            unit.state->redeployed = true;
            if (logger_) logger_->on_rule_triggered("Ambush Re-Deployment", "removed_from_table", state_.current_round);
            (is_unit_a ? state_.unit_a_in_reserve : state_.unit_b_in_reserve) = true;
            if (state_.owner == (is_unit_a ? GameState::Owner::A : GameState::Owner::B))
                state_.owner = GameState::Owner::None;
        }
        if (logger_) {
            logger_->on_activation_end(is_unit_a, state_);
        }
    }

    const char* get_ai_reasoning(ActionType action, const GameState& gs, bool is_unit_a) {
        UnitView unit = const_cast<GameState&>(gs).view(is_unit_a);
        UnitView enemy = const_cast<GameState&>(gs).view(!is_unit_a);

        if (unit.is_out_of_action()) return "unit_destroyed_or_routed";
        if (unit.is_shaken() && action == ActionType::Rally) return "shaken_must_rally";
        if (enemy.is_out_of_action()) return "enemy_destroyed_advance_to_objective";
        if (gs.in_melee) return "locked_in_melee";

        i8 dist = gs.distance_between();
        bool can_charge = dist <= gs.get_charge_distance(*unit.unit,is_unit_a);

        switch (unit.unit->ai_type) {
            case AIType::Melee:
                if (can_charge) return "melee_ai_in_charge_range";
                return "melee_ai_closing_distance";
            case AIType::Shooting:
                if (unit.effective_max_range() >= static_cast<u8>(dist)) return "shooting_ai_in_range_hold";
                return "shooting_ai_advancing_to_range";
            case AIType::Hybrid:
                if (can_charge) return "hybrid_ai_charge_preferred";
                if (unit.effective_max_range() >= static_cast<u8>(dist)) return "hybrid_ai_shooting";
                return "hybrid_ai_closing_distance";
            default:
                return "default_behavior";
        }
    }

    void execute_hold(bool is_unit_a) {
        UnitView unit = state_.view(is_unit_a);
        UnitView enemy = state_.view(!is_unit_a);

        // Spell phase: Cast spells before attacking
        if (!state_.present(!is_unit_a)) {
            // Retain self-targeted spells without exposing an off-table opponent.
            cast_without_opponent(unit,enemy,is_unit_a);
            return;
        }
        i8 dist = state_.distance_between();
        cast(unit, enemy, dist, is_unit_a);
        dist = state_.distance_between();

        // Breath Attack: Once per activation, before attacking
        process_breath_attack(is_unit_a);
        use_up(!is_unit_a);

        if (state_.in_melee) {
            // Fight in melee
            execute_melee_round(is_unit_a, false);
        } else {
            // Shoot if possible (use effective_max_range for Darkborn bonus)
            if (state_.can_shoot(is_unit_a) && !enemy.is_out_of_action()) {
                CombatResult result = shoot(is_unit_a, dist, false);
                escape(is_unit_a, false);
                state_.stats.record_wounds(is_unit_a, result.wounds_dealt, result.models_killed);

                // Check morale for defender if took wounds (not just kills)
                // Morale test when unit is at half strength after taking wounds
                if (result.wounds_dealt > 0) {
                    enemy.state->pending_morale = true;
                }
            }
        }
    }

    void execute_advance(bool is_unit_a) {
        UnitView unit = state_.view(is_unit_a);
        UnitView enemy = state_.view(!is_unit_a);
        i8& my_pos = is_unit_a ? state_.pos_a : state_.pos_b;

        if (state_.in_melee) {
            // Spell phase: Cast spells before melee
            i8 dist = state_.distance_between();
            cast(unit, enemy, dist, is_unit_a);
            // Breath Attack: Once per activation, before attacking
            process_breath_attack(is_unit_a);
        use_up(!is_unit_a);
            execute_melee_round(is_unit_a, false);
            return;
        }

        // Move toward center/enemy
        i8 from_pos = my_pos;
        u8 move_speed = state_.get_move_speed(*unit.unit,is_unit_a);
        travel(is_unit_a, move_speed, false);
        unit.state->speed_spell = unit.state->advance_spell = 0;
        unit.state->speed_from = nullptr;

        if (logger_) {
            logger_->on_movement(is_unit_a, "advance", from_pos, my_pos,
                                 static_cast<i8>(std::abs(my_pos - from_pos)), "advancing_toward_enemy");
        }
        prepare_faction(is_unit_a, true);

        // Spell phase: Cast spells after movement, before shooting
        if (!state_.present(!is_unit_a)) {
            // Retain self-targeted spells without exposing an off-table opponent.
            cast_without_opponent(unit,enemy,is_unit_a);
            return;
        }
        i8 dist = state_.distance_between();
        cast(unit, enemy, dist, is_unit_a);
        dist = state_.distance_between();

        // Breath Attack: Once per activation, before attacking
        process_breath_attack(is_unit_a);
        use_up(!is_unit_a);

        // Shoot if possible (use effective_max_range for Darkborn bonus)
        if (state_.can_shoot(is_unit_a) && !enemy.is_out_of_action()) {
            if (unit.has_rule(RuleId::Cumbersome) && unit.state->moved) return;
            CombatResult result = shoot(is_unit_a, dist, true);
            escape(is_unit_a, false);
            state_.stats.record_wounds(is_unit_a, result.wounds_dealt, result.models_killed);

            // Check morale for defender if took wounds
            if (result.wounds_dealt > 0) {
                enemy.state->pending_morale = true;
            }
        }
    }

    void execute_rush(bool is_unit_a) {
        UnitView unit = state_.view(is_unit_a);
        i8& my_pos = is_unit_a ? state_.pos_a : state_.pos_b;

        if (state_.in_melee) {
            execute_melee_round(is_unit_a, false);
            return;
        }

        // Rush (double move, no shooting)
        i8 from_pos = my_pos;
        u8 move_speed = MovementCalculator::calculate_move_distance(
            *unit.unit, nullptr, MovementContext::MoveType::RUSH);
        travel(is_unit_a, GameState::movement_limit(*unit.unit,*unit.state, move_speed+2*(unit.state->speed_spell+GameState::enhanced_speed(*unit.unit,*unit.state))+unit.state->rush_spell), true);
        unit.state->speed_spell = unit.state->rush_spell = 0;
        unit.state->speed_from = nullptr;
        prepare_faction(is_unit_a, true);
        auto enemy = state_.view(!is_unit_a);
        if (state_.present(!is_unit_a)) cast(unit,enemy,state_.distance_between(),is_unit_a);
        else cast_without_opponent(unit,enemy,is_unit_a);
        if (state_.can_shoot(is_unit_a) && (unit.has_rule(RuleId::QuickShot) || unit.has_rule(RuleId::QuickShotMark) || unit.modifiers().use(RuleId::QuickShotMark))) {
            auto result = shoot(is_unit_a,state_.distance_between(),true,true);
            state_.stats.record_wounds(is_unit_a,result.wounds_dealt,result.models_killed);
            enemy.state->pending_morale |= result.wounds_dealt > 0;
            escape(is_unit_a,false);
        }

        if (logger_) {
            logger_->on_movement(is_unit_a, "rush", from_pos, my_pos,
                                 static_cast<i8>(std::abs(my_pos - from_pos)), "rushing_toward_enemy");
        }
    }

    void execute_charge(bool is_unit_a) {
        if (!state_.can_charge(is_unit_a)) return;
        (is_unit_a ? state_.moved_a : state_.moved_b) = true;
        state_.view(is_unit_a).state->moved = true;
        UnitView unit = state_.view(is_unit_a);
        UnitView enemy = state_.view(!is_unit_a);
        i8& my_pos = is_unit_a ? state_.pos_a : state_.pos_b;
        i8& enemy_pos = is_unit_a ? state_.pos_b : state_.pos_a;

        unit.state->speed_spell = 0;
        unit.state->speed_from = nullptr;
        approach = my_pos < enemy_pos ? -1 : 1;
        // Move into contact
        i8 from_pos = my_pos;
        if (is_unit_a) {
            my_pos = enemy_pos;
        } else {
            my_pos = state_.pos_a;
        }

        // Calculate charge distance for rules like Reinforced/Guardian
        u8 charge_dist = static_cast<u8>(std::abs(my_pos - from_pos));
        prepare_faction(is_unit_a, true);

        if (logger_) {
            logger_->on_movement(is_unit_a, "charge", from_pos, my_pos,
                                 static_cast<i8>(charge_dist), "charging_into_melee");
        }

        state_.in_melee = true;

        if (logger_) {
            logger_->on_melee_state_changed(true, "charge_into_contact");
        }

        // Spell phase: Cast spells after movement, before melee
        i8 dist = state_.distance_between();
        cast(unit, enemy, dist, is_unit_a);
        dist = state_.distance_between();

        // Breath Attack: Once per activation, before attacking
        process_breath_attack(is_unit_a);
        use_up(!is_unit_a);

        // Resolve charge (attacker strikes first), passing charge distance for Reinforced rule
        execute_melee_round(is_unit_a, true, charge_dist);
    }

    void execute_melee_round(bool is_unit_a, bool is_charging, u8 charge_distance = 0) {
        UnitView attacker = state_.view(is_unit_a);
        UnitView defender = state_.view(!is_unit_a);

        if (attacker.is_out_of_action() || defender.is_out_of_action()) {
            state_.in_melee = false;
            if (logger_) {
                logger_->on_melee_state_changed(false, "unit_out_of_action");
            }
            return;
        }

        if (logger_) {
            logger_->on_melee_start(is_unit_a, attacker.unit->name.c_str(),
                                    defender.unit->name.c_str(), is_charging, attacker.is_fatigued());
        }

        const int attacker_start = attacker.total_wounds_remaining(), defender_start = defender.total_wounds_remaining();
        // A Shaken unit fights as if Fatigued.
        if (defender.is_shaken()) {
            defender.set_fatigued(true);
            if (logger_) logger_->on_fatigue_changed(!is_unit_a, true, "shaken_unit_strikes_back");
        }

        // Check if defender has Counter-Attack unit rule (ALL weapons strike first, no Impact reduction)
        const bool counter_ready = is_charging && !defender.is_fatigued();
        bool defender_has_counter_attack = counter_ready && (defender.modifiers().use(RuleId::CounterAttack) || defender.has_rule(RuleId::CounterAttack));
        const bool charger_is_last = is_charging && attacker.modifiers().use(RuleId::UnwieldyDebuff);

        // Check if defender has any melee weapon with Counter (for strike order and Impact reduction)
        // Counter: strike first when charged, unless the defender is Fatigued.
        bool defender_has_counter_weapon = counter_ready && combat_.has_counter_weapon(defender);

        // Brace(X): the charger gets -X total Impact rolls, unless the defender is Fatigued.
        u8 brace_dice = defender.is_fatigued() ? 0 : RegistryCombatResolver::brace_of(defender);

        // A charged unit always strikes back, whether or not it has activated yet.
        // Determine strike order:
        // - Counter-Attack (unit rule): ALL defender weapons strike first when charged
        // - Counter (weapon rule): Only Counter weapons strike first when charged
        bool use_counter_attack_order = defender_has_counter_attack || charger_is_last;
        bool use_counter_weapon_order = is_charging && defender_has_counter_weapon && !use_counter_attack_order;

        if (logger_) {
            const char* strike_reason = use_counter_attack_order ? "counter_attack_all_weapons_first" :
                                       use_counter_weapon_order ? "counter_weapon_strikes_first" :
                                       "normal_strike_order";
            logger_->on_melee_strike_order(use_counter_attack_order || use_counter_weapon_order, strike_reason);
        }

        u16 attacker_wounds = 0;
        u16 defender_wounds = 0;

        fought_ = true;
        // Striking makes a unit Fatigued for the next melee, not for the rest of this one.
        bool attacker_struck = false, defender_struck = false;
        // Unwieldy: those weapons strike last when charging.
        const bool unwieldy_last = is_charging && combat_.has_unwieldy_weapon(attacker);
        const WeaponFilter charge_filter = unwieldy_last ? WeaponFilter::SKIP_UNWIELDY : WeaponFilter::ALL;
        const auto attacking_bearers = attacker.alive_count();
        const auto defending_bearers = defender.alive_count();
        // Everything one side does in this melee is one attack for its single-use rules.
        u32 attacker_events = 0, defender_events = 0;
        const u32 guarded_a = RegistryCombatResolver::stationary_target(attacker) ? USE_GUARDED : 0;
        const u32 guarded_d = RegistryCombatResolver::stationary_target(defender) ? USE_GUARDED : 0;
        const u32 charge_events = !is_charging ? 0 :
            USE_CHARGE | (RegistryCombatResolver::tough_majority(defender) ? USE_SLAY : 0);
        // One melee: each side attacks once and is attacked once, in however many steps.
        std::optional<AttackScope> one_melee(std::in_place, *attacker.state, *defender.state);
        bool impact_done = false;
        auto attacker_strikes = [&](u8 brace, WeaponFilter filter) {
            attacker_events |= USE_ATTACK | USE_MELEE | charge_events;
            defender_events |= USE_ATTACKED | guarded_d | (is_charging ? USE_TARGETED : 0);
            return combat_.resolve_melee_phased(attacker, defender, is_charging, brace, filter, charge_distance, impact_done);
        };
        auto defender_strikes = [&](WeaponFilter filter) {
            defender_events |= USE_ATTACK | USE_MELEE;
            attacker_events |= USE_ATTACKED | guarded_a;
            return combat_.resolve_melee_phased(defender, attacker, false, 0, filter);
        };

        if (use_counter_attack_order || use_counter_weapon_order) {
            // Impact is rolled before either unit attacks, so also before Counter.
            const CombatResult impact = attacker_strikes(brace_dice, WeaponFilter::IMPACT_ONLY);
            state_.stats.record_wounds(is_unit_a, impact.wounds_dealt, impact.models_killed);
            defender_wounds += impact.wounds_dealt;
            impact_done = true;
        }

        if (defender.is_out_of_action()) {
            attacker_struck = true;   // destroyed by the Impact hits
        } else if (use_counter_attack_order) {
            // Counter-Attack ordering (unit rule):
            // 1. ALL defender weapons strike first (no Impact reduction)
            // 2. Attacker's all weapons strike

            // Phase 1: ALL defender weapons strike first
            CombatResult def_result = defender_strikes(WeaponFilter::ALL);
            state_.stats.record_wounds(!is_unit_a, def_result.wounds_dealt, def_result.models_killed);
            attacker_wounds += def_result.wounds_dealt;

            if (logger_ && def_result.wounds_dealt > 0) {
                logger_->on_rule_triggered("Counter-Attack", "all_weapons_struck_first", def_result.wounds_dealt);
            }
            defender_struck = true;

            // Phase 2: Attacker's all weapons (if not destroyed)
            if (!attacker.is_out_of_action()) {
                CombatResult atk_result = attacker_strikes(brace_dice, charge_filter);
                state_.stats.record_wounds(is_unit_a, atk_result.wounds_dealt, atk_result.models_killed);
                defender_wounds += atk_result.wounds_dealt;
                attacker_struck = true;
            }
        } else if (use_counter_weapon_order) {
            // Three-phase Counter ordering (weapon rule):
            // 1. Defender's Counter weapons strike first
            // 2. Attacker's all weapons strike (with Impact reduction)
            // 3. Defender's remaining (non-Counter) weapons strike

            // Phase 1: Defender's Counter weapons
            CombatResult counter_result = defender_strikes(WeaponFilter::COUNTER_ONLY);
            defender_struck = true;
            state_.stats.record_wounds(!is_unit_a, counter_result.wounds_dealt, counter_result.models_killed);
            attacker_wounds += counter_result.wounds_dealt;

            if (logger_ && counter_result.wounds_dealt > 0) {
                logger_->on_rule_triggered("Counter", "struck_before_charge", counter_result.wounds_dealt);
            }

            // Phase 2: Attacker's all weapons (if not destroyed)
            if (!attacker.is_out_of_action()) {
                CombatResult atk_result = attacker_strikes(brace_dice, charge_filter);
                state_.stats.record_wounds(is_unit_a, atk_result.wounds_dealt, atk_result.models_killed);
                defender_wounds += atk_result.wounds_dealt;
                attacker_struck = true;
            }

            // Phase 3: Defender's non-Counter weapons (if not destroyed)
            if (!defender.is_out_of_action() && !attacker.is_out_of_action()) {
                CombatResult def_result = defender_strikes(WeaponFilter::SKIP_COUNTER);
                state_.stats.record_wounds(!is_unit_a, def_result.wounds_dealt, def_result.models_killed);
                attacker_wounds += def_result.wounds_dealt;
                defender_struck = true;
            }
        } else {
            // Normal order: attacker first (Brace reduces Impact)
            CombatResult atk_result = attacker_strikes(brace_dice, charge_filter);
            state_.stats.record_wounds(is_unit_a, atk_result.wounds_dealt, atk_result.models_killed);
            defender_wounds = atk_result.wounds_dealt;
            attacker_struck = true;

            // Defender may strike back if not destroyed
            // Shaken units CAN strike back, but count as fatigued (only hit on 6s)
            if (!defender.is_out_of_action() && !attacker.is_out_of_action()) {
                CombatResult def_result = defender_strikes(WeaponFilter::ALL);
                state_.stats.record_wounds(!is_unit_a, def_result.wounds_dealt, def_result.models_killed);
                attacker_wounds = def_result.wounds_dealt;
                defender_struck = true;
            }
        }

        if (unwieldy_last && !attacker.is_out_of_action() && !defender.is_out_of_action()) {
            // The charger's Unwieldy weapons strike after everything else, in the same melee.
            CombatResult late = attacker_strikes(0, WeaponFilter::UNWIELDY_ONLY);
            state_.stats.record_wounds(is_unit_a, late.wounds_dealt, late.models_killed);
            defender_wounds = static_cast<u16>(defender_wounds + late.wounds_dealt);
        }

        if (attacker_struck) {
            attacker.set_fatigued(true);
            if (logger_) logger_->on_fatigue_changed(is_unit_a, true, "struck_in_melee");
        }
        if (defender_struck) {
            defender.set_fatigued(true);
            if (logger_) logger_->on_fatigue_changed(!is_unit_a, true, "struck_in_melee");
        }

        one_melee.reset();
        use_up(is_unit_a, attacker_events);
        use_up(!is_unit_a, defender_events);

        // What a unit did to itself with Hazardous weapons counts as wounds it took, too.
        const int attacker_own = attacker_start - attacker.total_wounds_remaining() - attacker_wounds;
        const int defender_own = defender_start - defender.total_wounds_remaining() - defender_wounds;

        // Both sides finish their strikes first. Each starting bearer triggers
        // once, whether killed during a strike or removed voluntarily below.
        auto deaths = [this](UnitView side, u8 bearers, u16 wounds) -> u32 {
            u32 hits = wounds * side.get_rule_value(RuleId::Retaliate);
            if (logger_ && side.has_rule(RuleId::Retaliate)) {
                logger_->on_rule_triggered("Retaliate", "wounds_taken_in_melee", wounds);
                logger_->on_rule_triggered("Retaliate", "hits_on_enemy", hits);
            }
            hits += (bearers-side.alive_count()) * side.get_rule_value(RuleId::Deathstrike);
            if (logger_ && side.has_rule(RuleId::Deathstrike)) {
                logger_->on_rule_triggered("Deathstrike", "models_killed_in_melee", bearers-side.alive_count());
                logger_->on_rule_triggered("Deathstrike", "hits_on_enemy",
                    (bearers-side.alive_count()) * side.get_rule_value(RuleId::Deathstrike));
            }
            if (side.has_rule(RuleId::SelfDestruct)) {
                if (logger_) {
                    logger_->on_rule_triggered("Self-Destruct", "models_at_start_of_melee", bearers);
                    logger_->on_rule_triggered("Self-Destruct", "hits_on_enemy", bearers * side.get_rule_value(RuleId::SelfDestruct));
                }
                hits += bearers * side.get_rule_value(RuleId::SelfDestruct);
                for (u8 i=0; i<side.unit->model_count; ++i)
                    while (side.model_is_alive(i)) side.apply_wound_to_model(i);
            }
            return hits;
        };
        const auto to_attacker = deaths(defender,defending_bearers,defender_wounds);
        const auto to_defender = deaths(attacker,attacking_bearers,attacker_wounds);
        auto automatic_hits = [&](UnitView victim, bool credit_a, u32 hits) -> u16 {
            if (!hits || victim.is_out_of_action()) return 0;
            RegistryCombatResolver::AutomaticHits blow;
            blow.melee = true;
            const u32 failed = combat_.roll_automatic_hits(victim,hits,blow).wounds;
            auto loss = combat_.apply_wounds(victim,failed);
            if (logger_) {
                logger_->on_rule_triggered("AutomaticHits", "hits", hits);
                logger_->on_rule_triggered("AutomaticHits", "wounds", loss.wounds_dealt);
            }
            state_.stats.record_wounds(credit_a,loss.wounds_dealt,loss.models_killed);
            return loss.wounds_dealt;
        };
        attacker_wounds += automatic_hits(attacker,!is_unit_a,to_attacker);
        defender_wounds += automatic_hits(defender,is_unit_a,to_defender);
        attacker_wounds = static_cast<u16>(attacker_wounds + std::max(0, attacker_own));
        defender_wounds = static_cast<u16>(defender_wounds + std::max(0, defender_own));
        use_up(is_unit_a);
        use_up(!is_unit_a);

        if (logger_) {
            logger_->on_melee_end(is_unit_a, defender_wounds, attacker_wounds,
                                  attacker.is_out_of_action(), defender.is_out_of_action());
        }

        // Wounds from earlier in the activation (spells, Breath Attack...) count, too.
        const auto in_activation = [&](UnitView u, bool a, u16 in_melee) {
            return static_cast<u16>(std::max<int>(in_melee, wounds_at_start_[a ? 0 : 1] - u.total_wounds_remaining()));
        };
        attacker_wounds = in_activation(attacker, is_unit_a, attacker_wounds);
        defender_wounds = in_activation(defender, !is_unit_a, defender_wounds);

        // Apply Fear(X) to wound totals for morale comparison
        // Fear(X) counts as dealing X extra wounds (added to wounds dealt TO opponent)
        // attacker_wounds = wounds attacker received = wounds defender dealt
        // defender_wounds = wounds defender received = wounds attacker dealt
        // Scourge phantom wounds count toward the melee result only.
        u16 attacker_effective_wounds = attacker_wounds + defender.get_rule_value(RuleId::Fear) + attacker.state->scourge;
        u16 defender_effective_wounds = defender_wounds + attacker.get_rule_value(RuleId::Fear) + defender.state->scourge;
        attacker.state->scourge = defender.state->scourge = 0;

        // The unit that took more wounds in this activation lost and tests. A destroyed unit
        // always counts as the loser, so the other one doesn't test then.
        const bool both_left = !attacker.is_out_of_action() && !defender.is_out_of_action();
        if (both_left && defender_effective_wounds > attacker_effective_wounds) {
            // Defender took more damage = defender lost = defender takes morale
            melee_morale(defender,!is_unit_a,defender_wounds,attacker_wounds);
        } else if (both_left && attacker_effective_wounds > defender_effective_wounds) {
            // Attacker took more damage = attacker lost = attacker takes morale
            melee_morale(attacker,is_unit_a,attacker_wounds,defender_wounds);
        }

        attacker.state->pending_morale = defender.state->pending_morale = false;

        // Consolidation moves (after morale resolution)
        bool attacker_destroyed = attacker.is_out_of_action();
        bool defender_destroyed = defender.is_out_of_action();

        if (attacker_destroyed || defender_destroyed) {
            // One unit destroyed/routed - survivor may move up to 3"
            state_.in_melee = false;
            if (logger_) {
                logger_->on_melee_state_changed(false, "unit_destroyed_or_routed");
            }

            if (attacker_destroyed && !defender_destroyed && !defender.has_rule(RuleId::Immobile)) {
                // Defender survives - move up to 3" toward objective (center)
                i8& survivor_pos = is_unit_a ? state_.pos_b : state_.pos_a;
                i8 from_pos = survivor_pos;
                if (survivor_pos > 0) {
                    survivor_pos = std::max(static_cast<i8>(0), static_cast<i8>(survivor_pos - 3));
                } else if (survivor_pos < 0) {
                    survivor_pos = std::min(static_cast<i8>(0), static_cast<i8>(survivor_pos + 3));
                }
                if (logger_ && from_pos != survivor_pos) {
                    logger_->on_movement(!is_unit_a, "consolidation", from_pos, survivor_pos,
                                         static_cast<i8>(std::abs(survivor_pos - from_pos)),
                                         "consolidating_toward_objective");
                }
            } else if (defender_destroyed && !attacker_destroyed && !attacker.has_rule(RuleId::Immobile)) {
                // Attacker survives - move up to 3" toward objective (center)
                i8& survivor_pos = is_unit_a ? state_.pos_a : state_.pos_b;
                i8 from_pos = survivor_pos;
                if (survivor_pos > 0) {
                    survivor_pos = std::max(static_cast<i8>(0), static_cast<i8>(survivor_pos - 3));
                } else if (survivor_pos < 0) {
                    survivor_pos = std::min(static_cast<i8>(0), static_cast<i8>(survivor_pos + 3));
                }
                if (logger_ && from_pos != survivor_pos) {
                    logger_->on_movement(is_unit_a, "consolidation", from_pos, survivor_pos,
                                         static_cast<i8>(std::abs(survivor_pos - from_pos)),
                                         "consolidating_toward_objective");
                }
            }
            // Both destroyed - no consolidation needed
        } else {
            // Both units survive - charging unit must move back 1" to separate
            if (is_charging) {
                i8& charger_pos = is_unit_a ? state_.pos_a : state_.pos_b;
                i8 from_pos = charger_pos;

                charger_pos += approach;
                state_.in_melee = false;

                if (logger_) {
                    logger_->on_movement(is_unit_a, "separation", from_pos, charger_pos, 1,
                                         "charger_separating_after_melee");
                    logger_->on_melee_state_changed(false, "charger_separated");
                }
            }
        }
        escape(is_unit_a,true);
        escape(!is_unit_a,true);
    }

    void escape(bool a, bool melee) {
        auto u = state_.view(a);
        if (!state_.present(a) || u.state->escaped || u.has_rule(RuleId::Immobile)) return;
        if (!u.has_rule(RuleId::Guerrilla) && !u.has_rule(RuleId::Harassing) && !u.has_rule_with_modifiers(RuleId::HitAndRun) &&
            !u.has_rule_with_modifiers(melee ? RuleId::HitAndRunFighter : RuleId::HitAndRunShooter)) return;
        state_.in_melee = false;
        const i8 from = a ? state_.pos_a : state_.pos_b;
        const int reach = (u.has_rule(RuleId::Harassing) || u.has_rule(RuleId::Guerrilla)) &&
            u.has_rule_with_modifiers(RuleId::EnhancedHarassing) ? 6 : 3;  // Enhanced Guerrilla parses as Enhanced Harassing
        // "May move by up to": staying put keeps the move for later in the round.
        const int target = RuleAwareAI::extra_move_target(state_,a,reach);
        if (target == from) return;
        u.state->escaped = true;
        u.modifiers().use(melee ? RuleId::HitAndRunFighter : RuleId::HitAndRunShooter);
        const auto go = [&] { state_.move_toward(a,target,reach); };
        if (a == acting_a_) go();
        else out_of_turn(u, go);
        log_rule_move(a, melee ? "Hit & Run (after melee)" : "Hit & Run (after shooting)", from, reach);
        u.modifiers().use(RuleId::EnhancedHarassing);
    }

    // Extra moves granted by rules get their own movement row: move_type
    // "rule_move", the rule's name as the reason. `allowed` is the distance the
    // rule permitted (the die result), which the row's value records.
    void log_rule_move(bool a, const char* rule, i8 from, int allowed) {
        if (!logger_) return;
        const i8 to = a ? state_.pos_a : state_.pos_b;
        logger_->on_movement(a, "rule_move", from, to, static_cast<i8>(std::abs(to - from)), rule);
        logger_->on_rule_triggered(rule, "extra_move_allowed", static_cast<u32>(allowed));
    }

    void inflict(bool a, u32 wounds) {
        if (!wounds) return;
        auto loss = combat_.apply_wounds(state_.view(!a), wounds);
        state_.stats.record_wounds(a,loss.wounds_dealt,loss.models_killed);
        state_.view(!a).state->pending_morale |= loss.wounds_dealt > 0;
        use_up(!a);
    }

    // Where an Advance or Rush is headed.
    int destination(bool a, int speed, bool rush) const {
        if (RuleAwareAI::uses_ranged_plan(state_,a)) return RuleAwareAI::ranged_move_target(state_,a,rush);
        return RuleAwareAI::seeks_objective(state_,a) ? 0 : RuleAwareAI::melee_move_target(state_,a,speed);
    }

    void travel(bool a, int speed, bool rush = false) {
        auto u = state_.view(a);
        bool strike = false;
        for (int i=0; i<u.weapon_count(); ++i)
            strike |= u.get_weapon(i).has_rule(RuleId::CrossingStrike);
        if ((strike || u.has_rule(RuleId::CrossingAttack)) && state_.cross(a,speed)) {
            const u32 crossing_dice = u.get_rule_value(RuleId::CrossingAttack) * u.alive_count();   // X for each model
            const u32 crossing_wounds = dice_.roll_d6_target(crossing_dice,6);
            if (logger_ && u.has_rule(RuleId::CrossingAttack)) {
                logger_->on_rule_triggered("Crossing Attack", "dice", crossing_dice);
                logger_->on_rule_triggered("Crossing Attack", "wounds_on_6", crossing_wounds);
            }
            inflict(a,crossing_wounds);
            if (strike && state_.present(!a)) {
                auto result = shoot(a,1,true,false,true);
                state_.stats.record_wounds(a,result.wounds_dealt,result.models_killed);
                state_.view(!a).state->pending_morale |= result.wounds_dealt > 0;
            }
        } else state_.move_toward(a,destination(a,speed,rush),speed);
    }

    // Battleborn: 4+ to rally from Shaken at round start
    void check_battleborn(bool is_unit_a) {
        UnitView unit = state_.view(is_unit_a);

        if (!unit.is_shaken()) return;
        if (!unit.has_rule(RuleId::Battleborn) && !unit.has_rule(RuleId::Steadfast)) return;

        // A die for each of them.
        u8 roll = 0;
        for (int n = unit.has_rule(RuleId::Battleborn) + unit.unit->copies(RuleId::Steadfast); n > 0 && roll < 4; --n) roll = dice_.roll_d6();
        bool rallied = roll >= 4;

        if (logger_) {
            logger_->on_round_start_rule(is_unit_a, unit.has_rule(RuleId::Battleborn) ? "Battleborn" : "Steadfast", rallied ? "rallied" : "failed", roll);
        }

        if (rallied) {
            unit.rally();
            if (logger_) {
                logger_->on_status_changed(is_unit_a, UnitStatus::Shaken, UnitStatus::Normal, "battleborn_rallied");
            }
        }
    }

    // Breath Attack: Once per activation, before attacking, roll 2+ to deal Blast(3) AP(1) within 6"
    void process_breath_attack(bool is_unit_a) {
        UnitView unit = state_.view(is_unit_a);
        UnitView enemy = state_.view(!is_unit_a);

        // Check if unit has Breath Attack
        if (!unit.has_rule(RuleId::BreathAttack)) return;

        // Check if already used this activation
        if (unit.is_breath_attack_used()) return;

        // Mark as used (even if it fails the roll)
        unit.mark_breath_attack_used();

        // Check if enemy is valid target
        if (enemy.is_out_of_action()) return;

        // Check range (6")
        i8 distance = state_.distance_between();
        if (distance > 6) return;

        // Roll to activate (2+)
        u8 roll = dice_.roll_d6();
        bool success = roll >= 2;

        if (logger_) {
            logger_->on_rule_triggered("BreathAttack", "activation_roll", roll);
        }

        if (!success) return;

        // Apply Blast(3) AP(1) hits
        const u8 BREATH_HITS = std::min<u8>(3, enemy.alive_count());  // Blast(3)
        constexpr u8 BREATH_AP = 1;    // AP(1)

        // Roll defense saves
        RegistryCombatResolver::AutomaticHits breath;
        breath.ap = BREATH_AP;
        breath.attacker = &unit;
        const u32 failed_saves = combat_.roll_automatic_hits(enemy, BREATH_HITS, breath).wounds;

        if (logger_) {
            logger_->on_rule_triggered("BreathAttack", "hits_applied", BREATH_HITS);
            logger_->on_rule_triggered("BreathAttack", "wounds_dealt", static_cast<u8>(failed_saves));
        }

        // Apply wounds
        if (failed_saves > 0) {
            auto wound_result = combat_.apply_wounds(enemy, failed_saves, false);
            state_.stats.record_wounds(is_unit_a, wound_result.wounds_dealt, wound_result.models_killed);

            // Check morale if took wounds
            if (wound_result.wounds_dealt > 0) {
                enemy.state->pending_morale = true;
            }
        }
    }

    // Deploy units from Ambush reserve (at start of round 2+)
    void deploy_ambush_units() {
        for (bool a : {true,false}) {
            auto u = state_.view(a), foe = state_.view(!a);
            auto& reserve = a ? state_.unit_a_in_reserve : state_.unit_b_in_reserve;
            if (!reserve || (state_.current_round < 2 && !u.has_rule(RuleId::RapidAmbush))) continue;
            auto& pos = a ? state_.pos_a : state_.pos_b;
            int old = pos;
            int enemy = a ? state_.pos_b : state_.pos_a;
            int gap = foe.has_rule(RuleId::RepelAmbushers) ? 13 :
                u.has_rule(RuleId::Infiltrate) || u.has_rule(RuleId::SurpriseAttack) ||
                u.has_rule(RuleId::InfiltratingPrecisionStrike) ? 4 : 10;  // "over 9\"" on the 1\" grid
            pos = !state_.present(!a) ? 0 : a ? std::min(0, enemy-gap) : std::max(0, enemy+gap);
            if (gap == 10 && u.unit->ai_type == AIType::Shooting && !u.has_rule(RuleId::Immobile))
                pos = a ? std::min<int>(-6,pos) : std::max<int>(6,pos);
            reserve = false;
            u.state->ambushed = !u.state->redeployed;
            (a ? state_.unit_a_deployed_this_round : state_.unit_b_deployed_this_round) = true;
            if (logger_) logger_->on_deployment_rule(a,"Ambush",old,pos,"reserve_arrival");
        }
    }

    void log_deployment_rules(const Unit& unit, bool is_unit_a, i8 old_pos, i8 new_pos) {
        if (is_unit_a ? state_.unit_a_in_reserve : state_.unit_b_in_reserve) {
            logger_->on_deployment_rule(is_unit_a, "Ambush", old_pos, new_pos,
                                        "set_aside_in_reserve_deploys_round_2+");
        } else if (unit.has_rule(RuleId::Scout)) {
            if (old_pos != new_pos) {
                logger_->on_deployment_rule(is_unit_a, "Scout", old_pos, new_pos,
                                            "forward_deploy_up_to_9_inches");
            }
        } else if (old_pos != new_pos) {
            // Unknown deployment rule
            logger_->on_deployment_rule(is_unit_a, "Deployment", old_pos, new_pos,
                                        "position_modified");
        }
    }

    // Log movement rules being applied to a unit
    void log_movement_rules(const Unit& unit, bool is_unit_a) {
        if (unit.has_rule(RuleId::Fast)) {
            logger_->on_movement_rule_applied(is_unit_a, "Fast", 0, "+2_advance_+4_rush_charge");
        }
        if (unit.has_rule(RuleId::Slow)) {
            logger_->on_movement_rule_applied(is_unit_a, "Slow", -2, "-2_inch_move");
        }
        if (unit.has_rule(RuleId::Flying)) {
            logger_->on_movement_rule_applied(is_unit_a, "Flying", 0, "ignores_terrain");
        }
        if (unit.has_rule(RuleId::Strider)) {
            logger_->on_movement_rule_applied(is_unit_a, "Strider", 0, "ignores_difficult_terrain");
        }
        if (unit.has_rule(RuleId::Agile)) {
            logger_->on_movement_rule_applied(is_unit_a, "Agile", 0, "bonus_charge_range");
        }
        if (unit.has_rule(RuleId::RapidCharge)) {
            logger_->on_movement_rule_applied(is_unit_a, "RapidCharge", 0, "charge_after_rush");
        }
        if (unit.has_rule(RuleId::HitAndRun)) {
            logger_->on_movement_rule_applied(is_unit_a, "HitAndRun", 0, "disengage_after_melee");
        }
    }

    // Process end-round rules for a unit
    void process_end_round_rules(bool is_unit_a) {
        UnitView unit = state_.view(is_unit_a);

        // Skip destroyed/routed units
        if (unit.is_out_of_action()) return;

        // Note: Regeneration is handled in combat_engine.hpp during wound application
        // (5+ to ignore each wound after defense roll, not end-of-round healing)

        // Fear: Log presence of fear (effect applied during morale checks in combat)
        // (Only log once at start of game, not every round)

        // Fearless, MoraleBoost, HoldTheLine, NoRetreat: Already applied in combat resolver
    }
};

} // namespace battle
