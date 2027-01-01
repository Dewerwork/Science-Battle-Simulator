#pragma once

#include "engine/dice.hpp"
#include "engine/game_state.hpp"
#include "engine/match_logger.hpp"
#include "core/single_use.hpp"
#include "simulation/sim_state.hpp"
#include <algorithm>

namespace battle {

// Rolls one Morale Test with every bonus the unit has and says whether it passed.
// `forced`: caused by a special rule, a spell or terrain, not by shooting or melee.
inline bool roll_morale_test(UnitView unit, DiceRoller& dice, MatchLogger* logger, bool forced = false) {
    UnitSimState& state = *unit.state;
    state.single_use_events |= USE_MORALE;
    int bonus = 0;
    u8 target = unit.quality();
    if (state.table.morale_quality) target = std::min(target, state.table.morale_quality);
    auto note = [&](const char* rule, const char* effect, u32 value) {
        if (logger) logger->on_rule_triggered(rule, effect, value);
    };

    if (state.morale_penalty) {
        note("Spell", "morale_penalty", 1);
        bonus -= (state.morale_penalty & 1) + (state.morale_penalty >> 1 & 1);
        state.morale_penalty = 0;
    }
    // Bravery and a spell's "+1 to Morale Test rolls" are different rules, so they add up.
    for (const bool from_spell : {false, true}) {
        if (from_spell ? !unit.modifiers().use(RuleId::MoraleBoost) : !unit.has_rule(RuleId::MoraleBoost)) continue;
        ++bonus;
        note("MoraleBoost", "morale_bonus", 1);
    }
    bonus += state.table.morale_bonus;
    if (!forced && unit.has_rule(RuleId::Banner)) {   // "tests triggered by shooting/melee"
        ++bonus;
        note("Banner", "morale_bonus", 1);
    }
    const bool stationary = !state.activated || !state.moved;
    auto steady = [&](RuleId rule, RuleId enhanced, const char* name) {
        if (!unit.has_rule_with_modifiers(rule)) return;
        const bool active = stationary || unit.has_rule(enhanced) || unit.modifiers().use(enhanced);
        bonus += active;
        note(name, active ? "morale_bonus" : "moved", active);
    };
    steady(RuleId::HoldTheLine, RuleId::EnhancedHoldTheLine, "Hold the Line");
    steady(RuleId::HiveBond, RuleId::EnhancedHiveBond, "Hive Bond");

    // Shaken units always fail, a natural 6 always succeeds and a natural 1 always fails.
    const bool shaken = unit.is_shaken();
    int natural = 0;
    {
        BATTLE_DICE_NOTE(dice, &state, "Morale Test", shaken ? "a Shaken unit always fails" : "passes",
                         shaken ? 0 : std::clamp(int(target) - bonus, 2, 6));
        natural = dice.roll_d6();
    }
    const int roll = natural + bonus;
    bool passed = !shaken && natural != 1 && (natural == 6 || roll >= target);
    if (logger) logger->on_morale_roll(static_cast<u8>(std::max(0, roll)), target, passed);

    if (!passed && !shaken && (unit.modifiers().use(RuleId::Fearless) || unit.has_rule(RuleId::Fearless))) {
        BATTLE_DICE_NOTE(dice, &state, "Fearless", "passes the Morale Test after all", 4);
        const u8 again = dice.roll_d6();
        passed = again >= 4;
        if (logger) logger->on_fearless_roll(again, 4, passed);
    }
    return passed;
}

} // namespace battle
