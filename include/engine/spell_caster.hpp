#pragma once

#include "core/types.hpp"
#include "core/spell.hpp"
#include "core/spell_registry.hpp"
#include "core/modifiers.hpp"
#include "simulation/sim_state.hpp"
#include "engine/dice.hpp"
#include "engine/registry_combat_resolver.hpp"
#include "engine/match_logger.hpp"
#include <algorithm>

namespace battle {

// ==============================================================================
// Spell Caster - Handles spell casting phase logic
// ==============================================================================
// Implements Caster(X) rule:
// - Gets X spell tokens at round start (max 6)
// - Spend tokens = spell cost to cast (before attacking)
// - Roll 1d6, on 4+ resolve effect
// - Enemy casters can spend tokens for -1 to roll per token
// - Spells must be from caster's faction

class SpellCaster {
public:
    explicit SpellCaster(DiceRoller& dice, MatchLogger* logger = nullptr)
        : dice_(dice), logger_(logger) {
        // Initialize spell registry
        SpellRegistry::instance().initialize();
    }

    // The runner only calls this for deployed casters.
    void grant_round_tokens(UnitSimState& state, bool is_unit_a) {
        if (!state.is_caster()) return;

        u8 old_tokens = state.spell_tokens;
        state.grant_spell_tokens();
        u8 new_tokens = state.spell_tokens;

        if (logger_ && new_tokens > old_tokens) {
            logger_->on_spell_tokens_granted(
                is_unit_a,
                new_tokens - old_tokens,
                new_tokens,
                state.caster_value);
        }
    }

    // Process spell phase for a unit (after movement, before attack)
    // Returns number of spells successfully cast
    u8 process_spell_phase(
        UnitView& caster,
        UnitView& enemy,
        i8 distance,
        bool is_caster_unit_a,
        ActionType before = ActionType::Idle   // Advance or Rush: only spells that make that move longer
    ) {
        if (!caster.is_caster() || caster.is_shaken() || caster.state->cast_window) return 0;
        if (before == ActionType::Idle) caster.state->cast_window = true;
        if (caster.spell_tokens() == 0) return 0;
        if (caster.is_out_of_action()) return 0;

        // Get faction spell list
        const FactionSpellList* spell_list = SpellRegistry::instance().get_faction_spells(
            caster.unit->faction.view());
        if (!spell_list || spell_list->spell_count == 0) return 0;

        u8 spells_cast = 0;
        u8 spells_succeeded = 0;

        // AI spell selection loop: keep casting until out of tokens or no valid spells
        while (caster.spell_tokens() > 0 && !caster.is_out_of_action()) {
            // Select best spell using AI priority
            i8 selected_spell = select_spell_ai(caster, *spell_list, enemy.is_out_of_action() ? 127 : distance, before);
            if (selected_spell < 0) break;  // No valid spell found

            const SpellDef* spell = spell_list->get_spell(static_cast<u8>(selected_spell));
            if (!spell) break;

            // Attempt to cast the spell
            SpellCastResult result = attempt_cast(
                caster, enemy, *spell, static_cast<u8>(selected_spell),
                distance, is_caster_unit_a);

            if (result.attempted) {
                spells_cast++;
                if (result.success) {
                    spells_succeeded++;
                }
            }
        }

        if (logger_ && spells_cast > 0) {
            logger_->on_spell_phase_end(
                is_caster_unit_a,
                spells_cast,
                spells_succeeded,
                caster.spell_tokens());
        }

        return spells_succeeded;
    }

private:
    static constexpr i8 INTERFERENCE_RANGE = 18;   // "Models within 18" of the Caster"
    friend class ArmyBattle;   // chooses its own targets and resolves the effects here
#ifdef BATTLE_TEST_DICE
    friend struct P1Scenarios;
    friend struct P2Scenarios;
#endif
    DiceRoller& dice_;
    MatchLogger* logger_;

    // AI spell selection priority:
    // 1. Direct damage in range -> highest cost first
    // 2. Non-direct enemy targeting in range -> highest cost first
    // 3. Self-targeting -> highest cost first
    i8 select_spell_ai(
        const UnitView& caster,
        const FactionSpellList& spell_list,
        i8 distance,
        ActionType before = ActionType::Idle
    ) {
        u8 tokens = caster.spell_tokens();
        i8 best_direct = -1;
        i8 best_enemy = -1;
        i8 best_self = -1;
        u8 best_direct_cost = 0;
        u8 best_enemy_cost = 0;
        u8 best_self_cost = 0;

        for (u8 i = 0; i < spell_list.spell_count; ++i) {
            const SpellDef* spell = spell_list.get_spell(i);
            if (!spell) continue;

            // Unimplemented utility descriptions remain in the catalog, but must
            // never consume casting tokens or crowd out an executable spell.
            if (spell->prerequisite != RuleId::None && !caster.has_rule(spell->prerequisite)) continue;
            if (!spell->ap_modifier && !spell->drain && !spell->extra_range && !spell->morale_modifier && spell->effect_type != SpellEffectType::Movement &&
                !spell->is_direct_damage() && spell->grants_rule == RuleId::None &&
                !spell->hit_modifier && !spell->defense_modifier &&
                spell->effect_type != SpellEffectType::Morale) continue;

            // Without a table there is no terrain to be near and nothing to shoot around.
            if (spell->grants_rule == RuleId::GroundedDefense || spell->grants_rule == RuleId::Indirect) continue;

            // Skip if already attempted
            if (caster.is_spell_attempted(i)) continue;

            // Skip if not enough tokens
            if (spell->cost > tokens) continue;

            // Check range for enemy-targeting spells
            bool in_range = (spell->range >= static_cast<u8>(distance));

            if (before != ActionType::Idle) {
                if (helps(*spell, before)) return i;
                continue;
            }
            if (spell->is_direct_damage() && in_range) {
                // Priority 1: Direct damage
                if (spell->cost > best_direct_cost) {
                    best_direct = i;
                    best_direct_cost = spell->cost;
                }
            } else if (spell->targets_enemy() && in_range) {
                // Priority 2: Non-direct enemy targeting
                if (spell->cost > best_enemy_cost) {
                    best_enemy = i;
                    best_enemy_cost = spell->cost;
                }
            } else if (spell->targets_self()) {
                // Priority 3: Self targeting (no range check needed)
                if (spell->cost > best_self_cost) {
                    best_self = i;
                    best_self_cost = spell->cost;
                }
            }
        }

        // Return highest priority spell found
        if (best_direct >= 0) return best_direct;
        if (best_enemy >= 0) return best_enemy;
        if (best_self >= 0) return best_self;
        return -1;  // No valid spell
    }

    static bool helps(const SpellDef& spell, ActionType move) {
        return spell.targets_self() && (spell.speed > 0 || (move == ActionType::Rush ? spell.rush : spell.advance));
    }

    // Attempt to cast a spell
    SpellCastResult attempt_cast(
        UnitView& caster,
        UnitView& enemy,
        const SpellDef& spell,
        u8 spell_index,
        i8 distance,
        bool is_caster_unit_a
    ) {


        SpellCastResult result;

        // Check if spell was already attempted
        if (caster.is_spell_attempted(spell_index)) {
            return result;
        }

        // Check if enough tokens
        if (caster.spell_tokens() < spell.cost) {
            return result;
        }

        // Casting Buff: +1 to the first casting roll of the activation.
        const bool casting_buff = caster.has_rule(RuleId::CastingBuff) && caster.state->spells_attempted == 0;
        // Mark spell as attempted and spend tokens
        caster.mark_spell_attempted(spell_index);
        caster.spend_spell_tokens(spell.cost);
        result.attempted = true;
        result.tokens_spent = spell.cost;

        if (logger_) {
            const char* target_type = spell.is_direct_damage() ? "enemy_direct" :
                                      spell.targets_enemy() ? "enemy_debuff" : "self_buff";
            logger_->on_spell_cast_attempt(
                is_caster_unit_a,
                spell.name.c_str(),
                spell.cost,
                caster.spell_tokens(),
                static_cast<i8>(spell.range),
                target_type);
        }

        // Enemy interference: AI spends 1 token if available
        i8 modifier = casting_buff ? 1 : 0;
        // Spell Amplifier (usually on a staff): +1 to casting rolls.
        bool amplifier = caster.has_rule(RuleId::SpellAmplifier);
        for (u8 i = 0; !amplifier && i < caster.weapon_count(); ++i)
            amplifier = caster.get_weapon(i).has_rule(RuleId::SpellAmplifier);
        modifier += amplifier;
        if (!spell.drain && distance <= INTERFERENCE_RANGE && enemy.is_caster() && enemy.spell_tokens() > 0 && !enemy.is_out_of_action()) {
            // Enemy spends 1 token for -1 to the roll
            enemy.spend_spell_tokens(1);
            modifier -= 1;
            result.enemy_tokens_spent = 1;

            if (logger_) {
                logger_->on_spell_interference(!is_caster_unit_a, 1, -1);
            }
        }

        // Roll to cast (need 4+ with modifier)
        u8 roll = dice_.roll_d6();
        u8 target = static_cast<u8>(std::max(2, SPELL_CAST_TARGET - modifier));
        result.roll = roll;
        result.target_number = target;
        result.modifier = modifier;
        result.success = (roll >= target);

        if (logger_) {
            logger_->on_spell_roll(roll, target, modifier, result.success);
        }

        // Apply spell effect if successful
        if (result.success) {
            apply_spell_effect(caster, enemy, spell, result, is_caster_unit_a, distance);
            if (result.self_wounds)
                RegistryCombatResolver(get_default_registry(),dice_,logger_).apply_wounds(caster,result.self_wounds,false,-1,1,true);
        }

        return result;
    }

    // Apply the spell's effect
    static ActiveModifier granted_effect(const SpellDef& spell, const UnitView& caster) {
        ActiveModifier mod(spell.grants_rule,1);
        mod.source_unit_id = caster.unit->unit_id;
        std::string_view text(spell.wording);
        if (text.find("when shooting") != text.npos || text.find("when Shooting") != text.npos) mod.condition = ModifierCondition::SHOOTING_ONLY;
        const bool on_weapons = spell.grants_rule == RuleId::Shred || spell.grants_rule == RuleId::Rending;
        if (on_weapons && text.find("in melee") != text.npos) mod.condition = ModifierCondition::MELEE_ONLY;
        return mod;
    }

    void apply_spell_effect(
        UnitView& caster,
        UnitView& enemy,
        const SpellDef& spell,
        SpellCastResult& result,
        bool is_caster_unit_a, i8 distance
    ) {
        (void)is_caster_unit_a;  // May be used for side-specific effects in future

        const char* effect_type = "none";
        const char* buff_applied = "";

        switch (spell.effect_type) {
            case SpellEffectType::DirectDamage: {
                effect_type = "direct_damage";
                // Apply hits to enemy
                if (spell.hits > 0 && !enemy.is_out_of_action()) {
                    const auto& rules = spell.hit_rules;
                    const std::string_view text(spell.wording);
                    auto has = [&](std::string_view rule) { return text.find(rule) != text.npos; };
                    RegistryCombatResolver resolver(get_default_registry(),dice_,logger_);
                    u32 hits = spell.hits;

                    // "Roll as many dice as hits to see if 'on rolls of 6' (or 1) effects trigger."
                    const int six_ap = has("Shatter") ? 3 : has("Fracture") ? 2 : 0;
                    const bool hazardous = has("Hazardous");
                    u32 sixes = 0, ones = 0;
                    if (rules.has_surge || six_ap || hazardous)
                        for (u32 i = 0; i < hits; ++i) {
                            BATTLE_DICE_NOTE(dice_, nullptr, "", hazardous ? (rules.has_surge || six_ap ? "a 6 hits harder, a 1 wounds the caster" : "a 1 wounds the caster")
                                : rules.has_surge ? "a 6 is an extra hit" : "a 6 has more AP", 0, nullptr, i + 1, spell.hits);
                            const u8 die = dice_.roll_d6();
                            sixes += die == 6;
                            ones += die == 1;
                        }
                    if (rules.has_surge) hits += sixes;
                    u32 six_hits = six_ap ? sixes : 0;
                    if (rules.has_blast && !spell.target_model) {
                        const u32 spread = std::min(enemy.alive_count(),rules.blast_value);
                        hits *= spread;
                        six_hits *= spread;
                    }

                    const u32 deadly = rules.has_deadly ? rules.deadly_value : 1;
                    const u32 expected = (hits * static_cast<u32>(std::clamp(enemy.defense() + (hazardous ? std::max<int>(rules.ap, 4) : rules.ap) - 1, 1, 5)) + 3) / 6;
                    const i8 target = spell.target_model ? resolver.select_model(enemy,false,deadly,expected) : i8(-1);
                    const bool far = distance * 2 > spell.range;
                    // "Resolved as if the target was a unit of [1]": its own Defense and Tough.
                    const u8 defense = target < 0 ? enemy.defense() : RegistryCombatResolver::defense_of_model(enemy, u8(target));
                    const bool tough = target < 0 ? RegistryCombatResolver::tough_majority(enemy) : enemy.unit->models[size_t(target)].tough >= 3;
                    const bool weakened = enemy.is_shaken() || enemy.is_fatigued();
                    const bool above_half = target >= 0
                        ? 2 * enemy.model_remaining_wounds(static_cast<u8>(target)) > enemy.unit->models[size_t(target)].tough
                        : enemy.above_half_for_decimate();
                    const UnitView on = RegistryCombatResolver::as_picked(enemy, target);
                    int ap = hazardous ? std::max<int>(rules.ap, 4) : rules.ap;
                    ap += 2 * (has("Purge") && weakened);
                    ap += 2 * (has("Disintegrate") && tough);
                    ap += 2 * (has("Puncture") && defense <= 3);
                    ap += has("Pierce") && far;
                    ap += has("Destructive") && above_half;
                    ap += has("Demolish") && enemy.state->table.on && enemy.state->table.near_terrain;

                    RegistryCombatResolver::AutomaticHits blow;
                    blow.spell = true;
                    blow.defense = defense;
                    blow.ignores_bonuses = has("Pierce");
                    blow.reroll_sixes = rules.has_bane || (rules.has_smash && far) || has("Lacerate") ||
                        (has("Decimate") && above_half);
                    if ((has("Fragment") && defense >= 4) || (has("Obliterate") && tough) || (has("Reap") && weakened))
                        blow.reroll_min = 4;
                    const AttackScope one_spell(*caster.state, *enemy.state);
                    blow.ap = static_cast<u8>(ap);
                    auto saves = resolver.roll_automatic_hits(on, hits - six_hits, blow);
                    blow.ap = static_cast<u8>(ap + six_ap);
                    const auto six_saves = resolver.roll_automatic_hits(on, six_hits, blow);
                    saves.wounds += six_saves.wounds;
                    saves.ones += six_saves.ones;
                    if (has("Scourge")) enemy.state->scourge = static_cast<u16>(enemy.state->scourge + 2 * saves.ones);

                    const bool no_regeneration = rules.has_bane || has("Disintegrate") || has("Puncture") || has("Obliterate");
                    const auto outcome = resolver.apply_wounds(on,
                        saves.wounds + (rules.has_shred ? saves.ones : 0),no_regeneration,target,
                        deadly,true,rules.has_rupture);
                    if (hazardous) result.self_wounds = ones;
                    result.hits_dealt = static_cast<u8>(hits);
                    result.wounds_dealt = static_cast<u8>(outcome.wounds_dealt);
                    result.models_killed = outcome.models_killed;
                }
                break;
            }

            case SpellEffectType::Buff: {
                effect_type = "buff";
                if (spell.extra_range) caster.state->range_spell = spell.extra_range;
                // Apply buff to caster's unit
                if (spell.grants_rule != RuleId::None) {
                    auto mod = granted_effect(spell, caster);
                    mod.source = ModifierSource::BUFF;
                    mod.duration = ModifierDuration::ONE_USE;
                    caster.modifiers().add_modifier(mod);
                    buff_applied = "rule_granted";
                }
                if (spell.hit_modifier > 0) {
                    // Use Precise for +1 to hit
                    ActiveModifier mod(RuleId::Precise, 1);
                    mod.source = ModifierSource::BUFF;
                    mod.duration = ModifierDuration::ONE_USE;
                    caster.modifiers().add_modifier(mod);
                    buff_applied = "hit_modifier";
                }
                if (spell.defense_modifier > 0) {
                    // Use Shielded for +1 to defense
                    ActiveModifier mod(RuleId::Shielded, 1);
                    mod.source = ModifierSource::BUFF;
                    mod.duration = ModifierDuration::ONE_USE;
                    caster.modifiers().add_modifier(mod);
                    buff_applied = "defense_modifier";
                }
                break;
            }

            case SpellEffectType::Debuff: {
                effect_type = "debuff";
                if (spell.ap_modifier > 0) caster.state->shooting_ap = 1;
                if (spell.ap_modifier < 0) enemy.state->shooting_ap = -1;
                if (spell.drain) enemy.state->spell_tokens = std::max(0,enemy.spell_tokens()-2);
                if (spell.extra_range) caster.state->range_spell = spell.extra_range;
                if (spell.morale_modifier < 0) enemy.state->morale_penalty |= 2;
                if (spell.grants_rule != RuleId::None) {
                    auto mod = granted_effect(spell, caster);
                    mod.source = ModifierSource::DEBUFF;
                    mod.duration = ModifierDuration::ONE_USE;
                    if (std::string_view(spell.wording).find("friendly units") != std::string_view::npos) {
                        // A mark grants the opposing attacker a bonus against this target.
                        caster.modifiers().add_modifier(mod);
                    } else enemy.modifiers().add_modifier(mod);
                }
                // Apply debuff to enemy
                if (spell.hit_modifier < 0) {
                    // Use BadShot for -1 to hit (applied to enemy)
                    ActiveModifier mod(RuleId::BadShot, 1);
                    mod.source = ModifierSource::DEBUFF;
                    mod.duration = ModifierDuration::ONE_USE;
                    enemy.modifiers().add_modifier(mod);
                    buff_applied = "enemy_hit_debuff";
                }
                // Note: defense_modifier debuffs are not yet implemented
                // They would require adding special rules to the combat resolver
                if (spell.defense_modifier < 0) {
                    enemy.state->defense_penalty = true;
                    buff_applied = "defense_debuff";
                }
                break;
            }

            case SpellEffectType::Morale: {
                effect_type = "morale";
                // Force morale test on enemy
                if (!enemy.is_out_of_action() && !roll_morale_test(enemy, dice_, nullptr, true)) {
                    if (spell.fatigue) enemy.set_fatigued(true);
                    else enemy.become_shaken();
                    buff_applied = spell.fatigue ? "enemy_fatigued" : "enemy_shaken";
                }
                break;
            }

            case SpellEffectType::Movement:
                effect_type = "movement";
                if (spell.push) {
                    if (!enemy.state->controlled && !roll_morale_test(enemy, dice_, nullptr, true))
                        enemy.state->push_pending = true;
                } else {
                    auto* recipient = spell.targets_self() ? caster.state : enemy.state;
                    // Adds to other effects, but the same spell doesn't stack with itself.
                    if (spell.speed && (recipient->speed_from != &spell || !recipient->speed_spell)) {
                        recipient->speed_spell = static_cast<i8>(recipient->speed_spell + spell.speed);
                        recipient->speed_from = &spell;
                    }
                    if (spell.advance) recipient->advance_spell = spell.advance;
                    if (spell.rush) recipient->rush_spell = spell.rush;
                }
                buff_applied = "movement_effect";
                break;
        }

        if (logger_) {
            logger_->on_spell_effect(
                spell.name.c_str(),
                effect_type,
                result.hits_dealt,
                result.wounds_dealt,
                result.models_killed,
                buff_applied);
        }
    }

};

} // namespace battle
