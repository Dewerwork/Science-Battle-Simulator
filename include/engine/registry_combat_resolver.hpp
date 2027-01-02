#pragma once
#include <tuple>

// ==============================================================================
// Registry-Based Combat Resolver (Phase 3)
// ==============================================================================
// This implements combat resolution using the RuleRegistry instead of hardcoded
// conditionals. It provides the same functionality as combat_engine.hpp but
// uses the new registry-based approach.
//
// A/B Testing: This resolver can be run in parallel with the old resolver
// to verify they produce identical results.

#include "core/types.hpp"
#include "core/unit.hpp"
#include "core/weapon.hpp"
#include "core/phases.hpp"
#include "core/contexts.hpp"
#include "core/rule_registry.hpp"
#include "engine/dice.hpp"
#include "engine/morale_test.hpp"
#include "engine/game_state.hpp"      // For CombatResult, ActionType
#include "engine/match_logger.hpp"    // Requires ActionType from game_state.hpp
#include "simulation/sim_state.hpp"   // For UnitView

namespace battle {

// ==============================================================================
// Hit Modifier Result - Result of applying all hit modifiers
// ==============================================================================

struct HitModifierResult {
    i8 hit_modifier = 0;         // Total hit modifier
    u8 quality_override = 0;     // Quality override (0 = use default)
    bool skip_hit_roll = false;  // Skip hit roll entirely (e.g., auto-hit)
};

// ==============================================================================
// Hit Separation Result - Result of Rending/Rupture processing
// ==============================================================================

struct HitSeparationResult {
    u32 normal_hits = 0;         // Hits without special effects
    u32 rending_hits = 0;        // Hits with AP+4 (from natural 6s)
    u32 rupture_hits = 0;        // Hits that bypass regen and deal +1 wound
    bool has_rending = false;    // Whether Rending was applied
    bool has_rupture = false;    // Whether Rupture was applied
};

// ==============================================================================
// Hit Bonuses Result - Result of extra hit generation
// ==============================================================================

struct HitBonusesResult {
    u32 bonus_hits = 0;          // Extra hits generated (Relentless, Surge, etc.)
    u32 total_hits = 0;          // Total hits after bonuses
};

// ==============================================================================
// Hit Multiplication Result - Result of Blast processing
// ==============================================================================

struct HitMultiplicationResult {
    u32 total_hits = 0;          // Hits after multiplication
    u32 rending_hits = 0;        // Rending hits after multiplication
    u32 rupture_hits = 0;        // Rupture hits after multiplication
    u8 multiplier_used = 1;      // The multiplier that was applied
};

// ==============================================================================
// Detailed Combat Result - Internal result of unified combat resolution (Phase 5)
// ==============================================================================
// This is a detailed result used internally by the registry-based combat resolver.
// For the game interface, see CombatResult in game_state.hpp.

struct DetailedCombatResult {
    // Hits
    u32 attacks = 0;             // Total attacks made
    u32 hits = 0;                // Total hits scored
    u32 natural_sixes = 0;       // Natural 6s rolled (for bonus effects)
    u32 natural_fives = 0;       // Natural 5s rolled (for ClanWarriorBoost)
    u32 rending_hits = 0;        // Hits with AP+4
    u32 rupture_hits = 0;        // Hits that bypass regen

    // Wounds
    u32 wounds_dealt = 0;        // Wounds inflicted on defender
    u32 models_killed = 0;       // Models removed from defender

    // Counter-damage (from SelfDestruct, etc.)
    u32 attacker_wounds = 0;     // Wounds taken by attacker
    u32 attacker_models_killed = 0;
    u32 self_destruct_hits = 0;  // SelfDestruct hits queued for attacker

    // Modifiers used
    i8 hit_modifier = 0;         // Hit modifier applied
    u8 quality_used = 4;         // Quality value used
    u8 ap_used = 0;              // AP value used
    u8 blast_multiplier = 1;     // Blast multiplier used

    // Trait flags
    bool bypassed_regeneration = false;
    bool bypassed_resistance = false;
    bool forced_defense_reroll = false;
};

// ==============================================================================
// Unified Combat Context - Full context for combat resolution (Phase 5)
// ==============================================================================

struct UnifiedCombatContext {
    UnitSimState* attacking = nullptr;
    UnitSimState* defending = nullptr;
    u8 target_count = 0;
    // Participants
    Unit* attacker = nullptr;
    Unit* defender = nullptr;
    Weapon* weapon = nullptr;

    // Combat parameters
    CombatType combat_type = CombatType::SHOOTING;
    u8 distance = 0;
    bool is_charge = false;

    // Hit phase state
    i8 hit_modifier = 0;
    u8 quality_used = 4;
    u32 attacks = 0;
    u32 hits = 0;
    u32 natural_sixes = 0;
    u32 natural_fives = 0;

    // Hit separation state
    u32 normal_hits = 0;
    u32 rending_hits = 0;
    u32 rupture_hits = 0;

    // Bonus hits state
    u32 bonus_hits = 0;

    // Defense phase state
    u8 base_ap = 0;
    u8 effective_ap = 0;
    i8 defense_modifier = 0;  // From Shielded, etc.
    u32 wounds = 0;
    u32 models_killed = 0;

    // Trait flags (aggregated from all applicable rules)
    bool bypasses_regeneration = false;
    bool bypasses_resistance = false;
    bool forces_defense_reroll = false;  // Poison

    // Counter-damage tracking
    u32 attacker_wounds = 0;
    u32 attacker_models_killed = 0;

    // Takedown targeting
    bool has_takedown = false;
    i8 takedown_target_idx = -1;

    // VersatileAttack state
    bool versatile_ap_chosen = false;  // True = +1 AP, False = +1 hit (already applied)

    // Movement state (for Indirect penalty)
    bool moved_this_activation = false;  // Did unit move before shooting

    // Unstoppable state
    bool ignores_negative_hit_mods = false;  // Ignore negative hit modifiers
};

// ==============================================================================
// Weapon Filter - For Counter weapon ordering in melee
// ==============================================================================

enum class WeaponFilter : u8 {
    ALL,           // Use all weapons (default)
    COUNTER_ONLY,  // Only weapons with Counter rule
    SKIP_COUNTER,  // Only weapons WITHOUT Counter rule
    SKIP_UNWIELDY, // Charging: weapons that strike in the normal order
    UNWIELDY_ONLY, // Charging: Unwieldy weapons, which strike last
    IMPACT_ONLY    // Charging: no weapons, just Impact, which comes before either unit attacks
};

// ==============================================================================
// Registry Combat Resolver
// ==============================================================================

class RegistryCombatResolver {
public:
    explicit RegistryCombatResolver(
        const RuleRegistry& registry,
        DiceRoller& dice,
        MatchLogger* logger = nullptr
    ) : registry_(registry), dice_(dice), logger_(logger) {}

    // ==============================================================================
    // Hit Modifier Phase (Phase 3 Focus)
    // ==============================================================================

    // Apply all hit modifiers for a weapon attack
    // This is the registry-based equivalent of the hardcoded hit modifier logic
    HitModifierResult apply_hit_modifiers(
        const Unit& attacker,
        const Unit& defender,
        const Weapon& weapon,
        CombatType combat_type,
        u8 distance,
        bool is_charge
    ) {
        HitModifierResult result;

        // Build combat context for condition checking
        CombatContextCore ctx;
        ctx.attacker = const_cast<Unit*>(&attacker);
        ctx.defender = const_cast<Unit*>(&defender);
        ctx.weapon = const_cast<Weapon*>(&weapon);
        ctx.combat_type = combat_type;
        ctx.distance = distance;
        ctx.is_charge = is_charge;
        ctx.hit_modifier = 0;
        ctx.quality_used = attacker.quality;

        // Collect applicable rules for HIT_MODIFIERS phase
        auto rules = registry_.collect_combat_rules(
            CombatSubPhase::HIT_MODIFIERS,
            combat_type,
            attacker,
            defender,
            weapon
        );

        // Apply each rule's effect
        for (const auto& rule : rules) {
            const auto& effects = registry_.get_effects(rule.id);
            auto effect_fn = effects.combat_effects[static_cast<size_t>(CombatSubPhase::HIT_MODIFIERS)];
            auto condition_fn = effects.conditions[static_cast<size_t>(CombatSubPhase::HIT_MODIFIERS)];

            // Check condition if one exists
            if (condition_fn && !condition_fn(ctx)) {
                if (logger_) logger_->on_rule_triggered(registry_.get_cold_data(rule.id).name,"condition_not_met",0);
                continue;  // Condition not met, skip this rule
            }

            // Apply effect
            if (effect_fn) {
                effect_fn(ctx, nullptr, rule.value);

                // Update result
                result.hit_modifier = ctx.hit_modifier;
            }
        }

        // Also check for ROLL_HITS phase quality overrides (like Reliable)
        auto roll_rules = registry_.collect_combat_rules(
            CombatSubPhase::ROLL_HITS,
            combat_type,
            attacker,
            defender,
            weapon
        );

        CombatContextExtended ext;
        for (const auto& rule : roll_rules) {
            const auto& effects = registry_.get_effects(rule.id);
            auto effect_fn = effects.combat_effects[static_cast<size_t>(CombatSubPhase::ROLL_HITS)];

            if (effect_fn) {
                effect_fn(ctx, &ext, rule.value);

                if (ext.quality_override.has_value()) {
                    result.quality_override = ext.quality_override.value();
                }
            }
        }

        return result;
    }

    // ==============================================================================
    // HIT_SEPARATION Phase (Phase 4)
    // ==============================================================================

    // Apply hit separation rules (Rending, Rupture)
    // Separates natural 6s for special treatment
    HitSeparationResult apply_hit_separation(
        const Unit& attacker,
        const Unit& defender,
        const Weapon& weapon,
        CombatType combat_type,
        u32 total_hits,
        u32 natural_sixes
    ) {
        // Suppress unused parameter warnings - these may be used for future rules
        (void)attacker;
        (void)defender;
        (void)combat_type;

        HitSeparationResult result;
        result.normal_hits = total_hits;

        // Check for Rending
        if (weapon.has_rule(RuleId::Rending)) {
            result.has_rending = true;
            result.rending_hits = natural_sixes;
            result.normal_hits = total_hits - natural_sixes;
        }

        // Check for Rupture (can stack with Rending)
        if (weapon.has_rule(RuleId::Rupture)) {
            result.has_rupture = true;
            result.rupture_hits = natural_sixes;
        }

        return result;
    }

    // ==============================================================================
    // HIT_BONUSES Phase (Phase 4)
    // ==============================================================================

    // Apply hit bonus rules (Relentless, Surge, PointBlankSurge, Furious)
    // Generates extra hits from natural 6s
    HitBonusesResult apply_hit_bonuses(
        const Unit& attacker,
        const Unit& defender,
        const Weapon& weapon,
        CombatType combat_type,
        u8 distance,
        bool is_charge,
        u32 current_hits,
        u32 natural_sixes,
        u8 quality,
        i8 hit_modifier
    ) {
        HitBonusesResult result;
        result.total_hits = current_hits;

        // Build context for condition checks
        CombatContextCore ctx;
        ctx.attacker = const_cast<Unit*>(&attacker);
        ctx.defender = const_cast<Unit*>(&defender);
        ctx.weapon = const_cast<Weapon*>(&weapon);
        ctx.combat_type = combat_type;
        ctx.distance = distance;
        ctx.is_charge = is_charge;
        ctx.natural_sixes = natural_sixes;

        // Relentless: extra hits on 6s when shooting >9"
        if (attacker.has_rule(RuleId::Relentless) &&
            combat_type == CombatType::SHOOTING && distance > 9) {
            result.bonus_hits += natural_sixes;
        }

        // Surge: extra hits on 6s (weapon rule)
        if (weapon.has_rule(RuleId::Surge)) {
            result.bonus_hits += natural_sixes;
        }

        // PointBlankSurge: extra hits on 6s at close range
        if (attacker.has_rule(RuleId::PointBlankSurge) &&
            combat_type == CombatType::SHOOTING && distance <= 9) {
            result.bonus_hits += natural_sixes;
        }

        // Furious: extra hits on 6s when charging (melee only)
        if (attacker.has_rule(RuleId::Furious) &&
            combat_type == CombatType::MELEE && is_charge) {
            result.bonus_hits += natural_sixes;
        }

        // PredatorFighter: recursive extra attacks on 6s (melee only)
        if (attacker.has_rule(RuleId::PredatorFighter) &&
            combat_type == CombatType::MELEE && natural_sixes > 0) {
            u32 total_bonus = 0;
            u32 current_sixes = natural_sixes;

            while (current_sixes > 0) {
                auto bonus_result = dice_.roll_quality_test(current_sixes, quality, hit_modifier);
                total_bonus += bonus_result.hits;
                current_sixes = bonus_result.sixes;
            }
            result.bonus_hits += total_bonus;
        }

        result.total_hits = current_hits + result.bonus_hits;
        return result;
    }

    // ==============================================================================
    // HIT_MULTIPLICATION Phase (Phase 4)
    // ==============================================================================

    // Apply hit multiplication rules (Blast)
    HitMultiplicationResult apply_hit_multiplication(
        const Unit& defender,
        const Weapon& weapon,
        u32 total_hits,
        u32 rending_hits,
        u32 rupture_hits,
        bool has_takedown
    ) {
        HitMultiplicationResult result;
        result.total_hits = total_hits;
        result.rending_hits = rending_hits;
        result.rupture_hits = rupture_hits;
        result.multiplier_used = 1;

        // Blast: multiply hits by value (capped at defender model count)
        u8 blast_value = weapon.get_rule_value(RuleId::Blast);
        if (blast_value > 0) {
            u8 max_multiplier = has_takedown ? u8(1) : defender.alive_count;
            u8 multiplier = std::min(blast_value, max_multiplier);

            result.total_hits *= multiplier;
            result.rending_hits *= multiplier;
            result.rupture_hits *= multiplier;
            result.multiplier_used = multiplier;
        }

        return result;
    }

    // ==============================================================================
    // UNIFIED COMBAT RESOLUTION (Phase 5)
    // ==============================================================================

    // Resolve combat using unified path - works for both shooting and melee
    // Returns DetailedCombatResult with full tracking information.
    // For the simpler game interface, use resolve_shooting() or resolve_melee().
    DetailedCombatResult resolve_combat(
        Unit& attacker,
        Unit& defender,
        const Weapon& weapon,
        CombatType combat_type,
        u8 distance,
        bool is_charge
    ) {
        return resolve_combat_internal(attacker, defender, weapon, combat_type, distance, is_charge);
    }

    // ==============================================================================
    // PHASE-BASED COMBAT RESOLUTION (New Architecture)
    // ==============================================================================
    // This method uses the registry's effect system for ALL rule application.
    // Rules are defined once and apply automatically to both shooting and melee.

    DetailedCombatResult resolve_attack_phased(
        Unit& attacker,
        Unit& defender,
        const Weapon& weapon,
        CombatType combat_type,
        u8 distance,
        bool is_charge,
        u8 models_attacking
    ) {
        DetailedCombatResult result;

        // Initialize unified context
        UnifiedCombatContext ctx;
        ctx.attacker = &attacker;
        ctx.defender = &defender;
        ctx.weapon = const_cast<Weapon*>(&weapon);
        ctx.combat_type = combat_type;
        ctx.distance = distance;
        ctx.is_charge = is_charge;
        ctx.quality_used = attacker.quality;
        ctx.base_ap = weapon.ap;
        ctx.effective_ap = weapon.ap;
        ctx.attacks = static_cast<u32>(models_attacking) * weapon.attacks;

        // ============================================
        // Phase 1: PRE_ATTACK
        // ============================================
        // VersatileAttack choice, Limited check, Impact hits, Takedown targeting
        apply_all_phase_effects(CombatSubPhase::PRE_ATTACK, ctx);

        // ============================================
        // Phase 2: HIT_MODIFIERS
        // ============================================
        // Precise, Stealth, Shrouding, GoodShot, BadShot, etc.
        apply_all_phase_effects(CombatSubPhase::HIT_MODIFIERS, ctx);

        // ============================================
        // Phase 3: ROLL_HITS
        // ============================================
        // Quality overrides (Reliable) then actual dice roll
        apply_all_phase_effects(CombatSubPhase::ROLL_HITS, ctx);

        // Actually roll the dice
        auto hit_result = dice_.roll_quality_test(ctx.attacks, ctx.quality_used, ctx.hit_modifier);
        ctx.hits = hit_result.hits;
        ctx.natural_sixes = hit_result.sixes;
        ctx.natural_fives = hit_result.fives;

        // ============================================
        // Phase 4: HIT_SEPARATION
        // ============================================
        // Rending, Rupture - separate natural 6s
        apply_all_phase_effects(CombatSubPhase::HIT_SEPARATION, ctx);

        // If no explicit separation, normal hits = total hits
        if (ctx.rending_hits == 0 && ctx.rupture_hits == 0) {
            ctx.normal_hits = ctx.hits;
        } else {
            ctx.normal_hits = ctx.hits - ctx.rending_hits;
        }

        // ============================================
        // Phase 5: HIT_BONUSES
        // ============================================
        // Surge, Relentless, Furious, PredatorFighter - extra hits on 6s
        // Note: Phase effects update ctx.hits directly
        apply_all_phase_effects(CombatSubPhase::HIT_BONUSES, ctx);

        // ============================================
        // Phase 6: HIT_MULTIPLICATION
        // ============================================
        // Blast - multiply hits
        apply_all_phase_effects(CombatSubPhase::HIT_MULTIPLICATION, ctx);

        // Recalculate normal_hits after blast multiplication
        ctx.normal_hits = ctx.hits - ctx.rending_hits;

        // ============================================
        // Phase 7: DEFENSE_RESOLUTION
        // ============================================
        // AP modifiers (Lance, Thrust), Shielded, Poison reroll, etc.
        apply_all_phase_effects(CombatSubPhase::DEFENSE_RESOLUTION, ctx);

        // Calculate effective defense target
        u8 defense_target = defender.defense;

        // Apply AP to defense target
        i8 effective_target = static_cast<i8>(defense_target) + static_cast<i8>(ctx.effective_ap);
        effective_target = std::max(i8(2), std::min(i8(6), effective_target));

        // Check if attacker has Warbound/Infected (extra wound on defense 1s)
        bool warbound_active = attacker.has_rule(RuleId::Warbound);

        // Roll defense for normal hits
        u32 wounds_from_normal = 0;
        u32 extra_wounds_from_ones = 0;
        if (warbound_active) {
            auto result = dice_.roll_defense_test_with_ones(
                ctx.normal_hits, defense_target, ctx.effective_ap, 0, ctx.forces_defense_reroll);
            wounds_from_normal = result.wounds;
            extra_wounds_from_ones = result.ones;
            if (logger_ && result.ones > 0) {
                logger_->on_rule_triggered("Warbound", "extra_wounds_on_defense_1s", result.ones);
            }
        } else {
            wounds_from_normal = dice_.roll_defense_test(
                ctx.normal_hits, defense_target, ctx.effective_ap, 0, ctx.forces_defense_reroll);
        }

        // Roll defense for rending hits (AP+4)
        u32 wounds_from_rending = 0;
        if (ctx.rending_hits > 0) {
            u8 rending_ap = ctx.effective_ap + 4;
            if (warbound_active) {
                auto result = dice_.roll_defense_test_with_ones(
                    ctx.rending_hits, defense_target, rending_ap, 0, ctx.forces_defense_reroll);
                wounds_from_rending = result.wounds;
                extra_wounds_from_ones += result.ones;
                if (logger_ && result.ones > 0) {
                    logger_->on_rule_triggered("Warbound", "extra_wounds_on_defense_1s_rending", result.ones);
                }
            } else {
                wounds_from_rending = dice_.roll_defense_test(
                    ctx.rending_hits, defense_target, rending_ap, 0, ctx.forces_defense_reroll);
            }
        }

        ctx.wounds = wounds_from_normal + wounds_from_rending + extra_wounds_from_ones;

        // ============================================
        // Phase 8: WOUND_ALLOCATION
        // ============================================
        // Regeneration, Resistance, Tough, Deadly, Hero targeting
        apply_all_phase_effects(CombatSubPhase::WOUND_ALLOCATION, ctx);

        // Build result
        result.attacks = ctx.attacks;
        result.hits = ctx.hits;
        result.natural_sixes = ctx.natural_sixes;
        result.natural_fives = ctx.natural_fives;
        result.rending_hits = ctx.rending_hits;
        result.rupture_hits = ctx.rupture_hits;
        result.wounds_dealt = ctx.wounds;
        result.models_killed = ctx.models_killed;
        result.hit_modifier = ctx.hit_modifier;
        result.quality_used = ctx.quality_used;
        result.ap_used = ctx.effective_ap;
        result.bypassed_regeneration = ctx.bypasses_regeneration;
        result.bypassed_resistance = ctx.bypasses_resistance;
        result.forced_defense_reroll = ctx.forces_defense_reroll;

        return result;
    }

private:
    // Internal implementation of resolve_combat
    DetailedCombatResult resolve_combat_internal(
        Unit& attacker,
        Unit& defender,
        const Weapon& weapon,
        CombatType combat_type,
        u8 distance,
        bool is_charge
    ) {
        DetailedCombatResult result;

        // Initialize context
        UnifiedCombatContext ctx;
        ctx.attacker = &attacker;
        ctx.defender = &defender;
        ctx.weapon = const_cast<Weapon*>(&weapon);
        ctx.combat_type = combat_type;
        ctx.distance = distance;
        ctx.is_charge = is_charge;
        ctx.quality_used = attacker.quality;
        ctx.base_ap = weapon.ap;

        // Check for Takedown
        ctx.has_takedown = weapon.has_rule(RuleId::Takedown);

        // Phase 1: HIT_MODIFIERS
        execute_hit_modifiers(ctx);

        // Phase 2: ROLL_HITS
        execute_roll_hits(ctx);

        // Phase 3: HIT_SEPARATION
        execute_hit_separation(ctx);

        // Phase 4: HIT_BONUSES
        execute_hit_bonuses(ctx);

        // Phase 5: HIT_MULTIPLICATION
        execute_hit_multiplication(ctx);

        // Phase 6: DEFENSE_RESOLUTION
        execute_defense_resolution(ctx);

        // Phase 7: WOUND_ALLOCATION
        execute_wound_allocation(ctx);

        // Build result
        result.attacks = ctx.attacks;
        result.hits = ctx.hits + ctx.bonus_hits;
        result.natural_sixes = ctx.natural_sixes;
        result.natural_fives = ctx.natural_fives;
        result.rending_hits = ctx.rending_hits;
        result.rupture_hits = ctx.rupture_hits;
        result.wounds_dealt = ctx.wounds;
        result.models_killed = ctx.models_killed;
        result.attacker_wounds = ctx.attacker_wounds;
        result.attacker_models_killed = ctx.attacker_models_killed;
        result.hit_modifier = ctx.hit_modifier;
        result.quality_used = ctx.quality_used;
        result.ap_used = ctx.effective_ap;
        result.bypassed_regeneration = ctx.bypasses_regeneration;
        result.bypassed_resistance = ctx.bypasses_resistance;
        result.forced_defense_reroll = ctx.forces_defense_reroll;

        return result;
    }

private:
    // ==============================================================================
    // Generic Phase Effect Application
    // ==============================================================================
    // This method applies all registered effects for a given combat sub-phase.
    // It bridges UnifiedCombatContext with the CombatContextCore used by effects.

    void apply_all_phase_effects(CombatSubPhase phase, UnifiedCombatContext& uctx) {
        // Build CombatContextCore from UnifiedCombatContext
        CombatContextCore ctx;
        ctx.attacker = uctx.attacker;
        ctx.defender = uctx.defender;
        ctx.weapon = uctx.weapon;
        ctx.combat_type = uctx.combat_type;
        ctx.distance = uctx.distance;
        ctx.is_charge = uctx.is_charge;
        ctx.hit_modifier = uctx.hit_modifier;
        ctx.quality_used = uctx.quality_used;
        ctx.defense_modifier = 0;  // Will be set by effects
        // Initialize ap_modifier from effective_ap for DEFENSE_RESOLUTION phase
        // so Guardian/GuardianBoost can reduce it (they check if ap_modifier > 0)
        ctx.ap_modifier = (phase == CombatSubPhase::DEFENSE_RESOLUTION)
            ? static_cast<i8>(uctx.effective_ap)
            : static_cast<i8>(0);
        ctx.attacks = uctx.attacks;
        ctx.hits = uctx.hits;
        ctx.natural_sixes = uctx.natural_sixes;
        ctx.natural_fives = uctx.natural_fives;

        // Set trait flags
        if (uctx.bypasses_regeneration) ctx.set_bypass_regen(true);
        if (uctx.bypasses_resistance) ctx.set_bypass_resist(true);
        if (uctx.forces_defense_reroll) ctx.set_force_reroll(true);
        if (uctx.has_takedown) ctx.set_has_takedown(true);

        // Extended context for complex rules
        CombatContextExtended ext;
        ext.rending_hits = uctx.rending_hits;
        ext.rupture_hits = uctx.rupture_hits;
        ext.bonus_hits = uctx.bonus_hits;
        ext.versatile_ap_chosen = uctx.versatile_ap_chosen;  // Preserve across phases
        ext.moved_this_activation = uctx.moved_this_activation;  // For Indirect penalty
        ext.logger = logger_;
        ext.dice = &dice_;

        // Collect all rules that apply in this phase
        auto& rules = phase_rules_;
        registry_.collect_combat_rules(
            phase,
            uctx.combat_type,
            *uctx.attacker,
            *uctx.defender,
            *uctx.weapon,
            rules
        );

        // Apply each rule's effect
        // Merge live grants without mutating a shared unit or its rule mask.
        auto collect = [&](UnitSimState* side, bool defending) {
            if (!side || !side->modifiers.modifier_count()) return;
            side->modifiers.for_active([&](ActiveModifier& m) {
                const auto& hot = registry_.get_hot_data(m.rule_id);
                if (hot.game_phase != GamePhase::COMBAT || hot.combat_sub_phase() != phase ||
                    (hot.combat_type != CombatType::BOTH && hot.combat_type != ctx.combat_type) ||
                    (hot.target == Target::DEFENDER) != defending) return;
                if (!m.condition_met(ctx.combat_type == CombatType::MELEE,
                        !defending && ctx.is_charge, defending && ctx.is_charge,
                        side->is_shaken(), false, ctx.distance)) return;
                rules.push_back({m.rule_id,m.value,&hot,defending ? Target::DEFENDER : Target::ATTACKER});
            });
        };
        const auto native_count = rules.size();
        collect(uctx.attacking, false);
        collect(uctx.defending, true);
        if (native_count != rules.size())
            RuleRegistry::sort_by_priority(rules);

        // Deduplicate within this weapon and side, keeping distinct sources alive
        // for expiry. Different rules (e.g. Furious and Surge) still combine.
        for (size_t i = 0; i < rules.size(); ++i) {
            auto& rule = rules[i];
            if (rule.id == RuleId::None) continue;
            for (size_t j = i+1; j < rules.size(); ++j) {
                auto& other = rules[j];
                if (rule.id == other.id &&
                    (rule.source == Target::DEFENDER) == (other.source == Target::DEFENDER)) {
                    rule.value = std::max(rule.value, other.value);
                    other.id = RuleId::None;
                }
            }
            if (uctx.attacking) {
                // These use live state, distance or wound-level timing below.
                if (rule.id == RuleId::Demolish)
                    continue; // needs terrain near the target, see resolve_weapon_attack_phased
                if (rule.id == RuleId::MeleeShrouding)
                    continue; // -2" charge range in every v3.6.1 army book (game_state), not a hit modifier.
                switch (rule.id) {
                    case RuleId::PiercingAssault: case RuleId::MeleeSlayer: case RuleId::Unpredictable:
                    case RuleId::UnpredictableFighter: case RuleId::UnpredictableShooter:
                    case RuleId::PrecisionTag: case RuleId::PiercingTag: case RuleId::ProtectionFeat:
                    case RuleId::PiercingTarget: case RuleId::PrecisionTarget: case RuleId::Vengeance:
                    case RuleId::PrecisionSpotter: case RuleId::PiercingSpotter: case RuleId::Deathstrike:
                    case RuleId::Guardian: case RuleId::Ferocious:
                    case RuleId::FerociousBoost: case RuleId::FerociousBoostAura:
                    case RuleId::DevoutBoost: case RuleId::DevoutBoostAura:
                    case RuleId::Bloodborn: case RuleId::PredatorFighter: case RuleId::TargetingVisor:
                    case RuleId::Watchborn: case RuleId::Instinctive: case RuleId::Devout:
                    case RuleId::Havocbound: case RuleId::Warbound: case RuleId::Changebound:
                    case RuleId::Sturdy: case RuleId::Fortified: case RuleId::Plaguebound:
                    case RuleId::Fragment: case RuleId::Decimate: case RuleId::Disintegrate:
                    case RuleId::PiercingGrowth: case RuleId::PrecisionGrowth: case RuleId::FortifiedGrowth:
                    case RuleId::DefensiveGrowthAura:
                    case RuleId::UnwieldyDebuff:  // strike order only (game_runner); not a hit modifier
                    case RuleId::CrossingAttack: case RuleId::CrossingStrike: case RuleId::SurpriseAttack:
                    case RuleId::Ravage: case RuleId::TakedownStrike: case RuleId::RegenerativeStrength:
                    case RuleId::Indirect: case RuleId::Lock_On: case RuleId::Unstoppable:
                    case RuleId::Purge: case RuleId::Thrust: case RuleId::Smash:
                    case RuleId::Rupture: case RuleId::Protected:
                    case RuleId::Fracture: case RuleId::Shatter: case RuleId::Puncture:
                    case RuleId::Destructive: case RuleId::Reap: case RuleId::Hazardous:
                    // Handled below on the correct side, or no effect in the 1v1 arena.
                    case RuleId::RangedShrouding: case RuleId::GroundedPrecisionAura:
                    case RuleId::RangedSlayerAura: case RuleId::QuickShotMark: case RuleId::QuickShotAura:
                    case RuleId::EntrenchedBuff: case RuleId::GuardedBuff: case RuleId::SlayerMark:
                    case RuleId::PrecisionShootingMark: case RuleId::PiercingShootingMark:
                    case RuleId::DefenseDebuff: case RuleId::CastingBuff:
                    case RuleId::VersatileDefenseAura: case RuleId::VersatileReachAura: case RuleId::ReanimationAura: continue;
                    default: break;
                }
            }
            const auto& effects = registry_.get_effects(rule.id);

            // Check condition if one exists
            if (!check_combat_condition(effects, phase, ctx)) {
                if (logger_) logger_->on_rule_triggered(registry_.get_cold_data(rule.id).name,"condition_not_met",0);
                continue;  // Condition not met, skip this rule
            }

            // Apply effect
            const auto before = ctx.hit_modifier;
            const auto defense_before = ctx.defense_modifier;
            if (uctx.attacking && rule.id == RuleId::Blast) {
                auto multiplier = ctx.has_takedown() ? 1 : std::min(rule.value, uctx.target_count);
                ctx.hits *= multiplier;
                ext.rending_hits *= multiplier;
            } else {
                apply_combat_effect(effects, phase, ctx, &ext, rule.value);
            }
            if (phase == CombatSubPhase::HIT_MODIFIERS && ctx.hit_modifier < before &&
                (uctx.weapon->has_rule(RuleId::Lock_On) ||
                 (rule.source == Target::DEFENDER && uctx.weapon->has_rule(RuleId::Unstoppable))))
                ctx.hit_modifier = before;
            auto* owner = rule.source == Target::DEFENDER ? uctx.defending : uctx.attacking;
            if (owner && owner->modifiers.modifier_count() &&
                (rule.id != RuleId::Furious || ctx.natural_sixes)) {
                owner->modifiers.for_active([&](ActiveModifier& m) {
                    if (m.duration == ModifierDuration::ONE_USE && m.rule_id == rule.id &&
                        m.condition_met(ctx.combat_type == CombatType::MELEE,
                            owner == uctx.attacking && ctx.is_charge,
                            owner == uctx.defending && ctx.is_charge,
                            owner->is_shaken(), false, ctx.distance)) owner->modifiers.spend(m);
                });
            }


            // Log the rule application
            if (logger_) {
                const auto& cold = registry_.get_cold_data(rule.id);
                if (ctx.hit_modifier != before)
                    logger_->on_hit_modifier(cold.name,ctx.hit_modifier-before,"hit_roll");
                if (ctx.defense_modifier != defense_before)
                    logger_->on_defense_modifier(cold.name,ctx.defense_modifier-defense_before,"defense_roll");
                CombatContextExtended::RuleApplication app;
                app.rule = rule.id;
                app.value = rule.value;
                app.effect_description = cold.description;
                ext.applied_rules.push_back(app);

                // Emit on_rule_triggered for trait-based effects
                const auto& hot = registry_.get_hot_data(rule.id);
                if (hot.has_trait(RuleTrait::FORCES_DEFENSE_REROLL)) {
                    logger_->on_rule_triggered(cold.name, "defense_reroll_6s", 1);
                }
                if (hot.has_trait(RuleTrait::BYPASSES_REGENERATION)) {
                    logger_->on_rule_triggered(cold.name, "bypasses_regeneration", 1);
                }
                if (hot.has_trait(RuleTrait::GENERATES_EXTRA_HITS) && ext.bonus_hits > 0) {
                    logger_->on_rule_triggered(cold.name, "extra_hits", ext.bonus_hits);
                }
            }
        }

        // Copy results back to UnifiedCombatContext
        uctx.hit_modifier = ctx.hit_modifier;
        uctx.quality_used = ctx.quality_used;
        uctx.defense_modifier = ctx.defense_modifier;
        // Apply ap_modifier back to effective_ap for DEFENSE_RESOLUTION phase
        // Guardian/GuardianBoost reduce ap_modifier, which should reduce effective_ap
        if (phase == CombatSubPhase::DEFENSE_RESOLUTION) {
            uctx.effective_ap = static_cast<u8>(std::max(static_cast<i8>(0), ctx.ap_modifier));
        }
        uctx.hits = ctx.hits;
        uctx.natural_sixes = ctx.natural_sixes;
        uctx.natural_fives = ctx.natural_fives;

        // Copy trait flags back
        uctx.bypasses_regeneration = ctx.bypasses_regeneration();
        uctx.bypasses_resistance = ctx.bypasses_resistance();
        uctx.forces_defense_reroll = ctx.forces_defense_reroll();
        uctx.has_takedown = ctx.has_takedown();

        // Copy extended context results
        uctx.rending_hits = ext.rending_hits;
        uctx.rupture_hits = ext.rupture_hits;
        uctx.bonus_hits = ext.bonus_hits;
        uctx.versatile_ap_chosen = ext.versatile_ap_chosen;

        // Handle quality override from extended context
        if (ext.quality_override.has_value()) {
            uctx.quality_used = ext.quality_override.value();
        }
    }

    // ==============================================================================
    // Phase Execution Methods
    // ==============================================================================

    void execute_hit_modifiers(UnifiedCombatContext& ctx) {
        auto mod_result = apply_hit_modifiers(
            *ctx.attacker, *ctx.defender, *ctx.weapon,
            ctx.combat_type, ctx.distance, ctx.is_charge);

        ctx.hit_modifier = mod_result.hit_modifier;
        if (mod_result.quality_override > 0) {
            ctx.quality_used = mod_result.quality_override;
        }
    }

    void execute_roll_hits(UnifiedCombatContext& ctx) {
        // Calculate total attacks
        ctx.attacks = ctx.weapon->attacks * ctx.attacker->alive_count;

        // Roll to hit
        auto roll_result = dice_.roll_quality_test(
            ctx.attacks, ctx.quality_used, ctx.hit_modifier);

        ctx.hits = roll_result.hits;
        ctx.natural_sixes = roll_result.sixes;
        ctx.natural_fives = roll_result.fives;
        ctx.normal_hits = ctx.hits;
    }

    void execute_hit_separation(UnifiedCombatContext& ctx) {
        auto sep_result = apply_hit_separation(
            *ctx.attacker, *ctx.defender, *ctx.weapon,
            ctx.combat_type, ctx.hits, ctx.natural_sixes);

        ctx.normal_hits = sep_result.normal_hits;
        ctx.rending_hits = sep_result.rending_hits;
        ctx.rupture_hits = sep_result.rupture_hits;

        // Aggregate traits for later phases
        if (sep_result.has_rending || sep_result.has_rupture) {
            ctx.bypasses_regeneration = true;
        }
    }

    void execute_hit_bonuses(UnifiedCombatContext& ctx) {
        auto bonus_result = apply_hit_bonuses(
            *ctx.attacker, *ctx.defender, *ctx.weapon,
            ctx.combat_type, ctx.distance, ctx.is_charge,
            ctx.hits, ctx.natural_sixes, ctx.quality_used, ctx.hit_modifier);

        ctx.bonus_hits = bonus_result.bonus_hits;
        ctx.hits = bonus_result.total_hits;
    }

    void execute_hit_multiplication(UnifiedCombatContext& ctx) {
        auto mult_result = apply_hit_multiplication(
            *ctx.defender, *ctx.weapon,
            ctx.hits, ctx.rending_hits, ctx.rupture_hits, ctx.has_takedown);

        ctx.hits = mult_result.total_hits;
        ctx.rending_hits = mult_result.rending_hits;
        ctx.rupture_hits = mult_result.rupture_hits;
    }

    void execute_defense_resolution(UnifiedCombatContext& ctx) {
        // Aggregate traits from all applicable rules
        aggregate_combat_traits(ctx);

        // Calculate effective AP
        ctx.effective_ap = ctx.base_ap;

        // Apply Guardian/GuardianBoost AP reduction via phase effects
        // This handles defender abilities that reduce incoming AP
        apply_all_phase_effects(CombatSubPhase::DEFENSE_RESOLUTION, ctx);

        // Fragment: +1 AP against Defense 2+ to 4+ (defense values 2, 3, or 4)
        if (ctx.weapon->has_rule(RuleId::Fragment)) {
            u8 def = ctx.defender->defense;
            if (def >= 2 && def <= 4) {
                ctx.effective_ap += 1;
                if (logger_) logger_->on_rule_triggered("Fragment", "ap_bonus_vs_defense", def);
            }
        }

        // Decimate: +2 AP against Defense 2+ to 3+ (defense values 2 or 3)
        if (ctx.weapon->has_rule(RuleId::Decimate)) {
            u8 def = ctx.defender->defense;
            if (def >= 2 && def <= 3) {
                ctx.effective_ap += 2;
                if (logger_) logger_->on_rule_triggered("Decimate", "ap_bonus_vs_defense", def);
            }
        }

        // Disintegrate: +2 AP against Defense 2+ to 3+ (defense values 2 or 3)
        if (ctx.weapon->has_rule(RuleId::Disintegrate)) {
            u8 def = ctx.defender->defense;
            if (def >= 2 && def <= 3) {
                ctx.effective_ap += 2;
                if (logger_) logger_->on_rule_triggered("Disintegrate", "ap_bonus_vs_defense", def);
            }
            // Note: Disintegrate also bypasses regeneration (handled in trait aggregation)
        }

        // Check if attacker has Warbound/Infected (extra wound on defense 1s)
        bool warbound_active = ctx.attacker->has_rule(RuleId::Warbound);

        // Process normal hits
        u32 normal_wounds = 0;
        u32 extra_wounds_from_ones = 0;
        if (ctx.normal_hits > 0) {
            if (warbound_active) {
                auto result = dice_.roll_defense_test_with_ones(
                    ctx.normal_hits, ctx.defender->defense, ctx.effective_ap,
                    0, ctx.forces_defense_reroll);
                normal_wounds = result.wounds;
                extra_wounds_from_ones = result.ones;
            } else {
                normal_wounds = dice_.roll_defense_test(
                    ctx.normal_hits, ctx.defender->defense, ctx.effective_ap,
                    0, ctx.forces_defense_reroll);
            }
        }

        // Process rending hits (AP+4)
        u32 rending_wounds = 0;
        if (ctx.rending_hits > 0) {
            u8 rending_ap = ctx.effective_ap + 4;
            if (warbound_active) {
                auto result = dice_.roll_defense_test_with_ones(
                    ctx.rending_hits, ctx.defender->defense, rending_ap,
                    0, ctx.forces_defense_reroll);
                rending_wounds = result.wounds;
                extra_wounds_from_ones += result.ones;
            } else {
                rending_wounds = dice_.roll_defense_test(
                    ctx.rending_hits, ctx.defender->defense, rending_ap,
                    0, ctx.forces_defense_reroll);
            }
        }

        ctx.wounds = normal_wounds + rending_wounds + extra_wounds_from_ones;

        // Rupture adds +1 wound per wound from rupture hits
        // (simplified - in full implementation would track which wounds came from rupture)
    }

    void execute_wound_allocation(UnifiedCombatContext& ctx) {
        if (ctx.wounds == 0) return;

        u32 wounds_remaining = ctx.wounds;
        u32 models_killed = 0;

        // Get wound allocation order
        std::array<u8, MAX_MODELS_PER_UNIT> order;
        u8 order_count;
        ctx.defender->get_wound_allocation_order(order, order_count);

        // Apply Deadly multiplier
        u8 deadly_value = ctx.weapon->get_rule_value(RuleId::Deadly);
        if (deadly_value > 1) {
            wounds_remaining *= deadly_value;
        }

        // Allocate wounds to models
        for (u8 i = 0; i < order_count && wounds_remaining > 0; ++i) {
            Model& model = ctx.defender->models[order[i]];
            if (!model.is_alive()) continue;

            u32 wounds_to_apply = wounds_remaining;

            // Check regeneration (if not bypassed)
            if (!ctx.bypasses_regeneration && ctx.defender->has_rule(RuleId::Regeneration)) {
                u8 regen_target = ctx.defender->get_rule_value(RuleId::Regeneration);
                if (regen_target == 0) regen_target = 5;  // Default 5+
                wounds_to_apply = dice_.roll_regeneration(wounds_to_apply, regen_target);
            }

            // Apply wounds to model
            u32 model_wounds = std::min(wounds_to_apply,
                static_cast<u32>(model.remaining_wounds()));

            model.wounds_taken += static_cast<u8>(model_wounds);
            wounds_remaining -= model_wounds;

            if (!model.is_alive()) {
                models_killed++;
            }
        }

        ctx.models_killed = models_killed;
        ctx.defender->update_alive_count();
    }

    void aggregate_combat_traits(UnifiedCombatContext& ctx) {
        // Check weapon traits
        if (ctx.weapon->has_rule(RuleId::Poison)) {
            ctx.forces_defense_reroll = true;
        }
        if (ctx.weapon->has_rule(RuleId::Bane)) {
            ctx.bypasses_regeneration = true;
        }
        if (ctx.weapon->has_rule(RuleId::Rending) ||
            ctx.weapon->has_rule(RuleId::Rupture)) {
            ctx.bypasses_regeneration = true;
        }

        // Check attacker traits
        // (none currently affect defense resolution)
    }

    // Helper to get weapon rules as a string for logging
    std::string get_weapon_rules_str(const Weapon& w) const {
        std::string rules;
        if (w.has_rule(RuleId::Rending)) rules += "Rending,";
        if (w.has_rule(RuleId::Deadly)) {
            rules += "Deadly(" + std::to_string(w.get_rule_value(RuleId::Deadly)) + "),";
        }
        if (w.has_rule(RuleId::Blast)) {
            rules += "Blast(" + std::to_string(w.get_rule_value(RuleId::Blast)) + "),";
        }
        if (w.has_rule(RuleId::Poison)) rules += "Poison,";
        if (w.has_rule(RuleId::Bane)) rules += "Bane,";
        if (w.has_rule(RuleId::Reliable)) rules += "Reliable,";
        if (w.has_rule(RuleId::Surge)) rules += "Surge,";
        if (w.has_rule(RuleId::Lance)) rules += "Lance,";
        if (w.has_rule(RuleId::Thrust)) rules += "Thrust,";
        if (w.has_rule(RuleId::Unstoppable)) rules += "Unstoppable,";
        if (w.has_rule(RuleId::Rupture)) rules += "Rupture,";
        if (w.has_rule(RuleId::Precise)) rules += "Precise,";
        if (w.has_rule(RuleId::Purge)) rules += "Purge,";
        if (w.has_rule(RuleId::Shred)) rules += "Shred,";
        if (w.has_rule(RuleId::Takedown)) rules += "Takedown,";
        if (w.has_rule(RuleId::Limited)) rules += "Limited,";
        if (!rules.empty()) rules.pop_back();  // Remove trailing comma
        return rules;
    }

    // ==============================================================================
    // Unified Per-Weapon Attack - Uses phase-based effect dispatch
    // ==============================================================================
    // This method resolves a single weapon's attack using the phase system.
    // Rules are applied via registered effects, not manual if-checks.

public:
    // The model one Takedown attack goes for: a Hero first, then where it does the most wounds
    // (`unsaved`: how many unsaved hits to expect), then whichever is closest to dying.
    static i8 select_model(UnitView defender, bool takedown, u32 deadly = 1, u32 unsaved = 1) {
        i8 best = -1;
        const int punch = static_cast<int>(std::max<u32>(1, unsaved) * std::max<u32>(1, deadly));
        auto rank = [&](u8 i) {
            const int left = defender.model_remaining_wounds(i);
            return std::tuple(takedown && defender.unit->models[i].is_hero, std::min(left, punch), -left);
        };
        for (const u64 skip : {defender.state->table.out_of_reach, u64(0)}) {
            for (u8 i=0; i<defender.unit->model_count; ++i)
                if (defender.model_is_alive(i) && !(skip >> i & 1) && (best < 0 || rank(i)>rank(best))) best = i;
            if (best >= 0 || !skip) break;
        }
        return best;
    }

    // A picked model's own Defense. The models with shields are removed last, so while any
    // other is left the attacker picks that one. A joined Hero uses its unit's.
    static u8 defense_of_model(UnitView unit, u8 model) {
        const Unit& u = *unit.unit;
        if (!u.shield_count || (u.models[model].is_hero && unit.state->table.heroes)) return unit.defense();
        const int squad = unit.alive_count() - unit.state->table.heroes;
        return squad > u.shield_count ? u.defense : std::min(u.shield_defense, u.defense);
    }

    // "Resolved as if it was a unit of [1]": a picked model of a squad with a joined Hero has
    // only its own rules and the auras they share.
    static UnitView as_picked(UnitView unit, i8 model) {
        if (model < 0) return unit;
        const Unit* own = unit.state->table.picked[unit.unit->models[size_t(model)].is_hero];
        return own ? UnitView(own, unit.state) : unit;
    }

    // Takedown killed a model of a squad: the attacker picked the one with the best weapon.
    // The rarest weapons are otherwise the last to go (UnitView::armed).
    static void take_best_weapon(UnitView unit) {
        int squad = 0;
        for (u8 m = 0; m < unit.unit->model_count; ++m) squad += !unit.unit->models[m].is_hero;
        if (squad < 2 || unit.is_destroyed()) return;
        auto& lost = unit.state->weapons_lost;
        const int now = unit.alive_count() - unit.state->table.heroes, gone = unit.state->gunners_lost[0];
        if (now < 1) return;
        const auto worth = [](const Weapon& w) {
            return w.attacks * (1 + 0.5 * w.ap) * std::max(1., 0.7 * w.get_rule_value(RuleId::Deadly)) *
                std::max(1., 0.6 * w.get_rule_value(RuleId::Blast)) * (w.is_ranged() ? 1.5 : 1);
        };
        int best = -1;
        f64 usual = 0, top = 0;
        for (u8 w = 0; w < unit.weapon_count(); ++w) {
            const Weapon& weapon = unit.get_weapon(w);
            if (!weapon.count || unit.unit->main_profile(w) != w) continue;
            if (weapon.count >= squad) continue;                  // everyone has it
            // Held by the models that were left before this one fell?
            const int held = weapon.held(static_cast<u8>(std::min(squad, now + 1 + gone)), static_cast<u8>(squad)) - lost[w];
            if (held < 1) continue;
            if (weapon.held(static_cast<u8>(std::min(squad, now + gone)), static_cast<u8>(squad)) - lost[w] < held) usual = std::max(usual, worth(weapon));
            if (worth(weapon) > top) { top = worth(weapon); best = w; }
        }
        if (best < 0 || top <= usual) return;
        ++unit.state->gunners_lost[0];
        ++lost[size_t(best)];
        if (best + 1 < unit.weapon_count() && unit.unit->main_profile(static_cast<u8>(best + 1)) == best) ++lost[size_t(best) + 1];
    }

    static bool picks_model(const Weapon& w) { return w.has_rule(RuleId::Takedown) || w.has_rule(RuleId::Sniper); }

    // The order wounds go on in: Takedown attacks before other weapons, then Deadly, then the rest.
    enum AttackStep : u8 { TAKEDOWN_STEP = 1, DEADLY_STEP = 2, LAST_STEP = 4, ALL_STEPS = 7 };
    static AttackStep step_of(const Weapon& w) {
        return picks_model(w) ? TAKEDOWN_STEP : w.has_rule(RuleId::Deadly) ? DEADLY_STEP : LAST_STEP;
    }

    // How many Sergeants (two in a combined unit) use this weapon: they have the most common
    // one of its kind in the unit, and any other that every model has.
    static u8 sergeants_with(UnitView unit, u8 weapon) {
        const u8 all = unit.unit->holders(RuleId::Sergeant, unit.alive_count());
        if (!all) return 0;
        const Weapon& mine = unit.get_weapon(weapon);
        const u8 crew = unit.state->table.on ? unit.state->table.crew : unit.model_count();
        if (mine.count >= crew) return all;
        for (u8 i = 0; i < unit.weapon_count(); ++i) {
            const Weapon& w = unit.get_weapon(i);
            if (i != weapon && w.is_melee() == mine.is_melee() && (w.count > mine.count || (w.count == mine.count && i < weapon))) return 0;
        }
        return all;
    }

    // Chances of a hit and of an unsaved wound, for picking the better of two effects.
    static f64 success(int target) { return (7 - std::clamp(target, 2, 6)) / 6.; }
    static f64 failure(int target) { return (std::clamp(target, 2, 6) - 1) / 6.; }

    // Calls use(weapon, attacks) for every weapon the unit would attack with.
    template <class F> static void each_weapon(UnitView unit, bool melee, F use) {
        for (u8 i = 0; i < unit.weapon_count(); ++i) {
            const Weapon& w = unit.get_weapon(i);
            if (!w.count || w.is_melee() != melee || w.has_rule(RuleId::CrossingStrike)) continue;
            use(w, f64(w.attacks) * unit.armed(i, unit.alive_count()));
        }
    }

    // AP the target takes off every attack (Fortified, Guardian and the like).
    static int ap_reduction(UnitView target) {
        return (target.most_have(RuleId::Fortified) ? target.unit->copies(RuleId::Fortified) : 0) +
            (target.has_rule(RuleId::Guardian) ? 1 + target.has_rule_with_modifiers(RuleId::EnhancedGuardian) : 0) +
            (target.has_rule(RuleId::FortifiedGrowth) ? target.state->growth / 2 : 0);
    }
    // The AP a weapon ends up with against this target, `more` added to its own.
    static int ap_against(const Weapon& w, UnitView target, int more = 0) {
        const int ap = (w.has_rule(RuleId::Hazardous) ? std::max<int>(w.ap, 4) : w.ap) + more;
        if (w.has_rule(RuleId::Unstoppable)) return ap;
        return std::max(0, ap - ap_reduction(target) - target.has_rule(RuleId::PiercingDebuff));
    }
    // Changebound, Screened and Machine-Fog: -1 to hit each. Only one of them is enhanced.
    static int screens(UnitView target, bool stationary) {
        const int copies = target.unit->copies(RuleId::Changebound);
        return stationary ? copies : copies && target.has_rule_with_modifiers(RuleId::EnhancedChangebound);
    }
    // What the target's own rules already take off rolls to hit it.
    static int hard_to_hit(const Weapon& w, UnitView target, bool melee) {
        if (w.has_rule(RuleId::Lock_On) || w.has_rule(RuleId::Unstoppable)) return 0;
        const TableState& ground = target.state->table;
        return screens(target, stationary_target(target)) +
            (melee && target.has_rule(RuleId::Dodge) && !target.is_fatigued()) + (ground.grounded_evasion && ground.near_terrain) + (!melee && ground.aircraft);
    }

    // "Pick one effect: AP(+1), or +1 to hit rolls": the one that does more wounds with the
    // weapons about to be used.
    static bool prefers_ap(UnitView attacker, UnitView defender, bool melee) {
        const bool tired = melee && (attacker.is_fatigued() || attacker.is_shaken());
        f64 piercing = 0, precise = 0;
        each_weapon(attacker, melee, [&](const Weapon& w, f64 attacks) {
            const int hit = tired ? 6 : (w.has_rule(RuleId::Reliable) ? 2 : attacker.quality()) + hard_to_hit(w, defender, melee);
            const f64 worth = attacks * std::max<int>(1, std::min(w.get_rule_value(RuleId::Blast), defender.alive_count()));
            piercing += worth * success(hit) * failure(defender.defense() + ap_against(w, defender, 1));
            precise += worth * success(tired ? hit : hit - 1) * failure(defender.defense() + ap_against(w, defender));
        });
        return piercing > precise;
    }

    // Versatile Defense: "+1 to Defense rolls, or enemy units get -1 to hit rolls", picked
    // once each time the unit is attacked.
    static bool harder_to_hit(UnitView attacker, UnitView defender, bool melee) {
        auto& pick = defender.state->versatile;
        using Pick = UnitSimState::Versatile;
        if (pick == Pick::Unpicked) {
            const bool tired = melee && (attacker.is_fatigued() || attacker.is_shaken());
            f64 dodging = 0, blocking = 0;
            each_weapon(attacker, melee, [&](const Weapon& w, f64 attacks) {
                const int hit = tired ? 6 : (w.has_rule(RuleId::Reliable) ? 2 : attacker.quality()) + hard_to_hit(w, defender, melee);
                const int save = defender.defense() + ap_against(w, defender);
                const bool sure = tired || w.has_rule(RuleId::Unstoppable) || w.has_rule(RuleId::Lock_On);
                const f64 worth = attacks * std::max<int>(1, std::min(w.get_rule_value(RuleId::Blast), defender.alive_count()));
                dodging += worth * success(sure ? hit : hit + 1) * failure(save);
                blocking += worth * success(hit) * failure(w.has_rule(RuleId::Pierce) ? save : save - 1);
            });
            pick = dodging < blocking ? Pick::HarderToHit : Pick::BetterDefense;
        }
        return pick == Pick::HarderToHit;
    }

    static bool stationary_target(UnitView target) {
        return !target.state->activated || !target.state->moved;
    }

    static bool tough_majority(UnitView target) {
        int count = 0;
        for (u8 i=0; i<target.unit->model_count; ++i)
            count += target.model_is_alive(i) && target.unit->models[i].tough >= 3;
        return 2*count > target.alive_count();
    }

private:
    struct DamagePacket {
        u32 wounds;
        u8 deadly;
        bool bypass_regen;
        bool bypass_protected;
        i8 target = -1;
        u8 log_slot = 0;   // which attack of this shooting the packet came from (logging only)
        bool logged = false;
    };
public:
    // Everything one unit shot or struck at a target, before the wounds go on. A squad and its
    // joined Hero share one.
    struct Volley {
        std::array<DamagePacket, (MAX_WEAPONS_PER_MODEL * 2 + 1) * 2> packets;
        size_t count = 0;
        DamagePacket* add() { packets[count] = {}; return &packets[count++]; }
    };

private:
    struct WeaponAttackResult {
        u32 wounds_dealt = 0;
        u8 models_killed = 0;
        u32 self_destruct_hits = 0;
    };

    // Each model with a Takedown weapon picks its own target.
    void resolve_takedown(UnitView attacker, UnitView defender, const Weapon& w, u8 index, CombatType type,
                          u8 distance, bool is_charge, u8 bearers, bool moved, u8 sergeants, u8 slayers, CombatResult& result) {
        for (u8 b = 0; b < bearers && !defender.is_out_of_action(); ++b) {
            sergeant_attack_ = b < sergeants;
            slayer_attack_ = b < slayers;
            const auto one = resolve_weapon_attack_phased(attacker, defender, w, index, type, distance, is_charge, 1, moved);
            result.wounds_dealt = static_cast<u16>(result.wounds_dealt + one.wounds_dealt);
            result.models_killed = static_cast<u8>(result.models_killed + one.models_killed);
            result.self_destruct_hits += one.self_destruct_hits;
        }
        sergeant_attack_ = slayer_attack_ = false;
    }

    // Parry(X): X dice per model with it, at most one per hit; each 6+ cancels a hit. One pool
    // of dice for everything that hits the unit in this strike.
    u32 parry(UnitView defender, u32 hits) {
        i16& left = defender.state->parry_dice;
        if (!hits || !left) return 0;
        if (left < 0) {
            left = 0;
            for (u8 i = 0; i < defender.weapon_count(); ++i) {
                const Weapon& w = defender.get_weapon(i);
                if (w.has_rule(RuleId::Parry))
                    left = static_cast<i16>(left + w.get_rule_value(RuleId::Parry) * std::min(w.count, defender.alive_count()));
            }
        }
        const u32 dice = std::min<u32>(hits, u32(left));
        left = static_cast<i16>(left - i16(dice));
        BATTLE_DICE_NOTE(dice_, defender.state, "Parry", "cancels a hit");
        const u32 parried = dice_.roll_d6_target(dice, 6);
        if (logger_ && parried) logger_->on_rule_triggered("Parry", "hits_cancelled", parried);
        return parried;
    }

    // Hazardous: "on unmodified results of 1 to hit this model takes one wound, or X wounds if
    // this weapon has the Blast(X)/Deadly(X) rule". `ones`: how many each model rolled.
    void take_hazard(UnitView unit, const Weapon& weapon, u8 weapon_index, const std::array<u8, MAX_MODELS_PER_UNIT>& ones) {
        const u32 per_one = std::max<u32>({1u, weapon.get_rule_value(RuleId::Blast), weapon.get_rule_value(RuleId::Deadly)});
        std::array<u8, MAX_MODELS_PER_UNIT> order;
        u8 count = 0, next = 0;
        unit.get_wound_allocation_order(order, count);
        const TableState& ground = unit.state->table;
        u32 taken = 0;
        for (const u8 rolled : ones) {
            if (!rolled) continue;
            // In a full game a joined Hero and its squad each have their own models.
            while (next < count && ground.on && (order[next] < ground.first || order[next] >= ground.first + ground.crew)) ++next;
            if (next >= count) break;
            const u8 model = order[next++];
            taken += rolled * per_one;
            apply_wounds(unit, rolled * per_one, false, static_cast<i8>(model));
            if (!unit.model_is_alive(model) && weapon_index < unit.weapon_count()) {   // its gun is gone too
                auto& lost = unit.state->weapons_lost;
                ++unit.state->gunners_lost[ground.on && ground.first];
                const u8 main = unit.unit->main_profile(weapon_index);
                ++lost[main];
                if (main != weapon_index) ++lost[weapon_index];
                else if (main + 1 < unit.weapon_count() && unit.unit->main_profile(static_cast<u8>(main + 1)) == main) ++lost[main + 1u];
            }
        }
        if (logger_ && taken) logger_->on_rule_triggered("Hazardous", "self_wounds_on_ones", taken);
    }

    // Attacks of a model that carries this weapon, maybe more than one of them.
    static u32 attacks_per_model(UnitView unit, const Weapon& weapon) {
        const u32 crew = std::max<u32>(1, unit.state->table.on ? unit.state->table.crew : unit.model_count());
        return std::max<u32>(1, weapon.attacks * ((weapon.count + crew - 1) / crew));
    }
    // Rolls the attacks of a Hazardous weapon only for what they do to the unit itself.
    void hazard_only(UnitView unit, const Weapon& weapon, u8 weapon_index, u8 models) {
        std::array<u8, MAX_MODELS_PER_UNIT> ones{};
        const u32 each = attacks_per_model(unit, weapon);
        for (u32 i = 0; i < u32(weapon.attacks) * models; ++i) {
            BATTLE_DICE_NOTE(dice_, unit.state, "Hazardous", "the target is gone, but a 1 still wounds the unit itself", 0, nullptr, i + 1, u32(weapon.attacks) * models);
            ones[(i / each) % ones.size()] += dice_.roll_d6() == 1;
        }
        take_hazard(unit, weapon, weapon_index, ones);
    }

    WeaponAttackResult resolve_weapon_attack_phased(
        UnitView attacker,
        UnitView defender,
        const Weapon& base_weapon,
        u8 weapon_index,
        CombatType combat_type,
        u8 distance,
        bool is_charge,
        u8 models_attacking,
        bool moved = false,
        DamagePacket* pending = nullptr
    ) {
#ifdef BATTLE_OUTSIDE_DICE
        const DiceRoller::Subject rolling_for(dice_, &base_weapon, models_attacking, attacker.state, defender.state);     // for a person at the table
#endif
        // A mark is bound to this challenger in the two-unit game. Apply only
        // to the next eligible weapon, leaving unrelated grants untouched.
        std::optional<Weapon> granted;
        if (attacker.modifiers().modifier_count()) {
            attacker.modifiers().for_active([&](ActiveModifier& m) {
                switch (m.rule_id) {
                    case RuleId::Unstoppable: case RuleId::Shred: case RuleId::Bane:
                    case RuleId::Rending: case RuleId::Lock_On: break;
                    default: return;
                }
                if (!m.condition_met(combat_type == CombatType::MELEE,is_charge,false,
                                     attacker.is_shaken(),false,distance)) return;
                if (!granted) granted.emplace(base_weapon);
                if (!granted->has_rule(m.rule_id)) granted->add_rule(m.rule_id,m.value);
                if (m.duration == ModifierDuration::ONE_USE && granted->has_rule(m.rule_id))
                    attacker.modifiers().spend(m);
            });
        }
        const Weapon& weapon = granted ? *granted : base_weapon;
        WeaponAttackResult result;

        // Build unified context - use const_cast because effects need non-const
        // but we won't actually modify the original units through these pointers
        UnifiedCombatContext ctx;
        ctx.attacking = attacker.state;
        ctx.defending = defender.state;
        ctx.has_takedown = picks_model(weapon);
        const i8 target = ctx.has_takedown ? select_model(defender,weapon.has_rule(RuleId::Takedown),
            weapon.get_rule_value(RuleId::Deadly),(static_cast<u32>(models_attacking)*weapon.attacks+1)/3) : -1;   // about a third get through
        ctx.target_count = ctx.has_takedown ? 1 : defender.alive_count();
        // A picked model is attacked "as if it was a unit of [1]": its own Defense, its own Tough.
        const bool tough_target = target < 0 ? tough_majority(defender) : defender.get_model(u8(target)).tough >= 3;
        const bool healthy_target = target < 0 ? defender.above_half_for_decimate() :
            2 * defender.model_remaining_wounds(u8(target)) > defender.get_model(u8(target)).tough;
        const u8 target_defense = target < 0 ? defender.defense() : defense_of_model(defender, u8(target));
        defender = as_picked(defender, target);
        ctx.attacker = const_cast<Unit*>(attacker.unit);
        ctx.defender = const_cast<Unit*>(defender.unit);
        ctx.weapon = const_cast<Weapon*>(&weapon);
        ctx.combat_type = combat_type;
        ctx.distance = distance;
        ctx.is_charge = is_charge;
        ctx.moved_this_activation = moved;  // Track movement for Indirect penalty
        ctx.quality_used = fixed_quality_ ? fixed_quality_ : attacker.quality();
        ctx.base_ap = weapon.ap;
        ctx.effective_ap = weapon.ap;
        ctx.attacks = static_cast<u32>(models_attacking) * weapon.attacks;

        // Log weapon attack start
        if (logger_) {
            std::string rules_str = get_weapon_rules_str(weapon);
            bool is_melee = (combat_type == CombatType::MELEE);
            logger_->on_weapon_attack_start(weapon.name.c_str(), is_melee,
                is_melee ? 0 : weapon.range, distance, weapon.attacks, weapon.ap, rules_str.c_str());
            ++attack_log_seq_;
            logger_->on_attack_count(models_attacking, weapon.attacks, ctx.attacks);
        }

        // ============================================
        // Phase 1: PRE_ATTACK
        // ============================================
        apply_all_phase_effects(CombatSubPhase::PRE_ATTACK, ctx);

        // ============================================
        // Phase 2: HIT_MODIFIERS
        // ============================================
        apply_all_phase_effects(CombatSubPhase::HIT_MODIFIERS, ctx);

        const bool shooting = combat_type == CombatType::SHOOTING;
        const bool offensive = shooting || is_charge;
        const bool closest = offensive && !attacker.state->table.far_target;   // "the closest valid target"
        const TableState& ground = defender.state->table;
        const bool stationary = !defender.state->activated || !defender.state->moved;
        // Versatile Expert and Watchborn last for the unit's own activation: not when striking back.
        const int watchborn = attacker.unit->copies(RuleId::Watchborn);
        const int choices = (offensive && attacker.has_rule(RuleId::VersatileExpert)) +
            (closest ? watchborn : watchborn && attacker.has_rule_with_modifiers(RuleId::EnhancedWatchborn));
        // With two such rules it picks both effects.
        if (choices > 1 || (choices && !attacker.state->choose_ap)) ++ctx.hit_modifier;
        auto& resources = attacker.state->resources;
        auto hit_delta = [&](const char* name, int delta) {
            ctx.hit_modifier += delta;
            if (logger_) logger_->on_hit_modifier(name,delta,delta ? "hit_roll" : "condition_not_met");
        };
        if ((attacker.has_rule(RuleId::Imprecise) || weapon.has_rule(RuleId::Imprecise)) &&
            !weapon.has_rule(RuleId::Lock_On)) hit_delta("Imprecise",-1);
        if (attacker.modifiers().use(RuleId::Imprecise) && !weapon.has_rule(RuleId::Lock_On) &&
            !weapon.has_rule(RuleId::Unstoppable)) hit_delta("Brain Infestation",-1);
        if (is_charge && !shooting && weapon.has_rule(RuleId::Thrust)) hit_delta("Thrust",1);
        if (shooting && attacker.unit->copies(RuleId::GoodShot) > 1) hit_delta("Precision Shooter",1);
        if (shooting && attacker.modifiers().use(RuleId::ShootingBonus)) hit_delta("Spell",1);
        if (shooting && attacker.has_rule(RuleId::PrecisionShootingMark)) hit_delta("Precision Shooting Mark",1);
        if (shooting && distance > 12 && defender.has_rule(RuleId::EntrenchedBuff) && stationary_target(defender) &&
            !weapon.has_rule(RuleId::Unstoppable)) hit_delta("Entrenched",-1);
        if (attacker.has_rule(RuleId::PrecisionFighter)) hit_delta("Precision Fighter",!shooting);
        // Artillery: +1 to hit on Hold against targets over 12" away.
        if (shooting && !moved && distance > 12 && attacker.has_rule(RuleId::Artillery)) hit_delta("Artillery",1);
        if (attacker.has_rule(RuleId::PrecisionCharge)) hit_delta("Precision Charge",is_charge);
        if (attacker.has_rule(RuleId::PrecisionFrenzy)) hit_delta("Precision Frenzy",resources.kills);
        if (resources.precision_target) hit_delta("Precision Target",1);
        // Tokens are removed for the whole attack, so they help every weapon in it.
        if (resources.precision_tags) { hit_delta("Precision Tag",1); resources.precision_tag_spent = true; }
        if (resources.precision_spots) { hit_delta("Precision Spotter",resources.precision_spots); resources.precision_spots_spent = true; }
        if (defender.state->resources.vengeance) hit_delta("Vengeance",defender.state->resources.vengeance);
        const auto random_rule = shooting ? RuleId::UnpredictableShooter : RuleId::UnpredictableFighter;
        bool random_ap = false;
        if (attacker.has_rule(RuleId::Unpredictable) || attacker.has_rule(random_rule) ||
            attacker.modifiers().use(random_rule)) {
            // One die for the whole attack, whatever it is made with.
            using Roll = UnitSimState::Unpredictable;
            auto& roll = attacker.state->unpredictable;
            BATTLE_DICE_NOTE(dice_, attacker.state, "Unpredictable", "1-3: AP(+1), 4-6: +1 to hit");
            if (roll == Roll::Unrolled) roll = dice_.roll_d6() <= 3 ? Roll::Piercing : Roll::Precise;
            random_ap = roll == Roll::Piercing;
            if (!random_ap) hit_delta("Unpredictable",1);
        }
        if (!shooting && attacker.modifiers().use(RuleId::PrecisionTag)) ++ctx.hit_modifier;
        if (!shooting && attacker.state->ambushed && attacker.has_rule(RuleId::InfiltratingPrecisionStrike))
            ++ctx.hit_modifier;
        if (attacker.state->instinct && offensive) ++ctx.hit_modifier;
        if (attacker.has_rule(RuleId::PrecisionGrowth)) ctx.hit_modifier += attacker.state->growth/2;
        if (attacker.state->table.near_terrain && attacker.has_rule(RuleId::GroundedPrecisionAura)) hit_delta("Grounded Precision",1);
        // Versatile Defense: -1 to hit here, or +1 Defense below.
        const bool versatile = stationary && defender.has_rule(RuleId::VersatileDefenseAura);
        if (!weapon.has_rule(RuleId::Lock_On) && !weapon.has_rule(RuleId::Unstoppable)) {
            if (ground.grounded_evasion && ground.near_terrain) hit_delta("Grounded Evasion",-1);
            if (shooting && ground.aircraft) hit_delta("Aircraft",-1);
            ctx.hit_modifier -= screens(defender, offensive && stationary);
            if (!shooting && defender.has_rule(RuleId::Dodge) && !defender.is_fatigued()) --ctx.hit_modifier;
            if (versatile && harder_to_hit(attacker, defender, !shooting)) hit_delta("Versatile Defense",-1);
            // Artillery: -1 to be hit from over 12" away while it hasn't moved this round.
            if (shooting && distance > 12 && defender.has_rule(RuleId::Artillery) && !defender.state->moved && !defender.state->moved_before)
                hit_delta("Artillery",-1);
        }
        // v3.6.1 Indirect has no penalty for moving; without line of sight it changes nothing here.

        apply_all_phase_effects(CombatSubPhase::ROLL_HITS, ctx);

        // Roll dice
        if (logger_) dice_.enable_roll_recording(true);
        const bool tired = combat_type == CombatType::MELEE && (attacker.is_fatigued() || attacker.is_shaken());
        if (tired) {
            ctx.quality_used = 6;
            ctx.hit_modifier = 0;
        }
        // Hazardous needs the unmodified 1s, so roll those dice one at a time.
        const bool hazardous = weapon.has_rule(RuleId::Hazardous);
        std::array<u8, MAX_MODELS_PER_UNIT> hazard_ones{};    // by the model that rolled them
        auto roll_to_hit = [&](u32 attacks) {
            if (!hazardous) return dice_.roll_quality_test(attacks, ctx.quality_used, ctx.hit_modifier);
            DiceRoller::QualityResult r{0,0,0};
            const int eff = std::clamp(int(ctx.quality_used) - ctx.hit_modifier, 2, 6);
            const u32 each = attacks_per_model(attacker, weapon);
            for (u32 i = 0; i < attacks; ++i) {
                BATTLE_DICE_NOTE(dice_, attacker.state, "Hazardous", "a 1 wounds the unit itself", eff, "hit", i + 1, attacks);
                const u8 die = dice_.roll_d6();
                r.hits += die >= eff;
                r.sixes += die == 6;
                r.fives += die == 5;
                hazard_ones[(i / each) % hazard_ones.size()] += die == 1;
            }
            return r;
        };
        DiceRoller::QualityResult hit_result = roll_to_hit(ctx.attacks);
        // The 6s of a Fatigued (or Shaken) unit hit, but don't count as 6s for special rules.
        if (tired) hit_result.sixes = hit_result.fives = 0;
        ctx.hits = hit_result.hits;
        ctx.natural_sixes = hit_result.sixes;
        ctx.natural_fives = hit_result.fives;

        // Log hit rolls
        if (logger_) {
            std::vector<u8> hit_rolls = dice_.take_recorded_rolls();
            i8 effective = static_cast<i8>(ctx.quality_used) - ctx.hit_modifier;
            effective = std::max(i8(2), std::min(i8(6), effective));
            logger_->on_hit_rolls(attacker.quality(), ctx.hit_modifier,
                static_cast<u8>(effective), hit_rolls, ctx.hits, ctx.natural_sixes, ctx.natural_fives);
        }

        // "This model may roll +1 attack with that weapon" for each 6: attacks like the others,
        // so their 6s count for other rules. Only the first ones lead to more attacks.
        u32 extra = 0;
        if (attacker.has_rule(RuleId::Bloodborn)) {
            extra += hit_result.sixes * attacker.unit->copies(RuleId::Bloodborn);
            if (attacker.has_rule_with_modifiers(RuleId::EnhancedBloodborn) &&
                int(ctx.quality_used)-ctx.hit_modifier <= 5) extra += hit_result.fives;
            if (hit_result.fives) attacker.modifiers().use(RuleId::EnhancedBloodborn);
        }
        if (attacker.has_rule(RuleId::Predator) || (shooting && attacker.has_rule(RuleId::PredatorShooter)))
            extra += hit_result.sixes;
        if (extra) {
            const auto more = roll_to_hit(extra);
            hit_result.hits += more.hits;
            hit_result.sixes += more.sixes;
            hit_result.fives += more.fives;
            ctx.hits = hit_result.hits;
            ctx.natural_sixes = hit_result.sixes;
            ctx.natural_fives = hit_result.fives;
            if (logger_) {
                logger_->on_rule_triggered("ExtraAttacks", "attacks_rolled", extra);
                logger_->on_rule_triggered("ExtraAttacks", "hits", more.hits);
            }
        }
        if (hazardous) take_hazard(attacker, weapon, weapon_index, hazard_ones);

        // ============================================
        // Phase 4: HIT_SEPARATION
        // ============================================
        apply_all_phase_effects(CombatSubPhase::HIT_SEPARATION, ctx);
        // Rending: natural 6s get AP(+4). Shatter: AP(+3). Fracture: AP(+2).
        u8 six_ap = 4;
        if (ctx.rending_hits == 0 && (weapon.has_rule(RuleId::Shatter) || weapon.has_rule(RuleId::Fracture))) {
            ctx.rending_hits = std::min(ctx.hits, ctx.natural_sixes);
            six_ap = weapon.has_rule(RuleId::Shatter) ? 3 : 2;
        }
        if (ctx.rending_hits == 0) {
            ctx.normal_hits = ctx.hits;
        } else {
            ctx.normal_hits = ctx.hits - ctx.rending_hits;
        }

        // ============================================
        // Phase 5: HIT_BONUSES
        // ============================================
        // Note: Phase effects (Surge, Furious, etc.) update ctx.hits directly
        apply_all_phase_effects(CombatSubPhase::HIT_BONUSES, ctx);
        // Only original rolls trigger further effects. Fresh attacks can miss.
        const bool ferocious_on = attacker.has_rule(RuleId::Ferocious) &&
            (closest || attacker.has_rule_with_modifiers(RuleId::EnhancedFerocious));
        const bool devout_on = attacker.has_rule(RuleId::Devout) &&
            (closest || attacker.has_rule_with_modifiers(RuleId::EnhancedDevout));
        if ((attacker.has_rule(RuleId::TargetingVisor) && ((shooting && closest) || attacker.has_rule_with_modifiers(RuleId::EnhancedTargetingVisor))) ||
            ferocious_on || devout_on)
            ctx.hits += hit_result.sixes;
        // Ferocious Boost / Devout Boost: extra hits on unmodified 5-6 instead of only 6,
        // so each unmodified 5 that hits adds one more hit (the 6s are counted above).
        if (((ferocious_on && (attacker.has_rule_with_modifiers(RuleId::FerociousBoost) ||
                               attacker.has_rule_with_modifiers(RuleId::FerociousBoostAura))) ||
             (devout_on && (attacker.has_rule_with_modifiers(RuleId::DevoutBoost) ||
                            attacker.has_rule_with_modifiers(RuleId::DevoutBoostAura)))) &&
            int(ctx.quality_used) - ctx.hit_modifier <= 5)
            ctx.hits += hit_result.fives;
        if (!shooting && attacker.has_rule(RuleId::PredatorFighter)) ctx.hits += hit_result.sixes;

        // ============================================
        // Phase 6: HIT_MULTIPLICATION
        // ============================================
        apply_all_phase_effects(CombatSubPhase::HIT_MULTIPLICATION, ctx);

        // Recalculate normal_hits after blast multiplication
        ctx.normal_hits = ctx.hits - ctx.rending_hits;

        // The defender cancels the six-boosted hits first.
        if (const u32 parried = shooting ? 0 : parry(defender, ctx.hits)) {
            const u32 from_six = std::min(parried, ctx.rending_hits);
            ctx.rending_hits -= from_six;
            ctx.hits -= parried;
            ctx.normal_hits = ctx.hits - ctx.rending_hits;
        }

        // Log hits after modifiers
        if (logger_) {
            logger_->on_hits_after_modifiers(ctx.normal_hits, ctx.rending_hits, ctx.hits);
        }

        // ============================================
        // Phase 7: DEFENSE_RESOLUTION
        // ============================================
        apply_all_phase_effects(CombatSubPhase::DEFENSE_RESOLUTION, ctx);
        // Pierce ignores positive Defense modifiers; track the bonuses the target receives.
        int defense_bonus = std::max<int>(0, ctx.defense_modifier);

        // Apply VersatileAttack AP bonus if chosen
        if (ctx.versatile_ap_chosen) {
            ctx.effective_ap += 1;
            if (logger_) logger_->on_rule_triggered("VersatileAttack", "ap+1_bonus_applied", 1);
        }

        // Lance: +2 AP when charging
        if (weapon.has_rule(RuleId::Purge)) {
            bool applies = defender.is_shaken() || defender.is_fatigued();
            if (applies) ctx.effective_ap += 2;
            if (logger_) logger_->on_rule_triggered("Purge",applies ? "ap_bonus" : "condition_not_met",applies ? 2 : 0);
        }
        if (random_ap) ++ctx.effective_ap;
        if (is_charge && (weapon.has_rule(RuleId::PiercingAssault) || attacker.has_rule(RuleId::PiercingAssault)))
            ctx.effective_ap = std::max<u8>(1,ctx.effective_ap);
        if (is_charge && attacker.has_rule(RuleId::PiercingCharge)) ++ctx.effective_ap;
        if (attacker.has_rule(RuleId::PiercingFrenzy)) ctx.effective_ap += resources.kills;
        if (resources.piercing_target) ++ctx.effective_ap;
        if (ctx.hits && resources.piercing_tags) { ++ctx.effective_ap; resources.piercing_tag_spent = true; }
        if (ctx.hits && resources.piercing_spots) {
            ctx.effective_ap += resources.piercing_spots;
            resources.piercing_spots_spent = true;
        }
        if (((is_charge && attacker.has_rule(RuleId::MeleeSlayer) &&
              (slayer_attack_ || !attacker.unit->some_models_only(RuleId::MeleeSlayer))) ||
            ((is_charge || (shooting && !moved)) && attacker.has_rule(RuleId::Slayer))) &&
            tough_target) ctx.effective_ap += 2;
        if (ctx.is_charge && ctx.weapon->has_rule(RuleId::Thrust)) {
            ctx.effective_ap += 1;
            if (logger_) logger_->on_rule_triggered("Thrust", "ap_bonus_on_charge", 1);
        }

        const bool fragment = weapon.has_rule(RuleId::Fragment) && target_defense >= 4;
        const bool trick = (attacker.has_rule(RuleId::Mischievous) && attacker.has_rule_with_modifiers(RuleId::EnhancedMischievous)) ||
            (attacker.has_rule(RuleId::Scrapper) && attacker.has_rule_with_modifiers(RuleId::EnhancedScrapper));
        const bool reap = weapon.has_rule(RuleId::Reap) && (defender.is_shaken() || defender.is_fatigued());
        const bool obliterate = weapon.has_rule(RuleId::Obliterate) && tough_target;
        const u8 reroll_min = (fragment || reap || obliterate) ? 4 : trick ? 5 : 0;
        if (attacker.has_rule(RuleId::Mischievous) || attacker.has_rule(RuleId::Scrapper)) ctx.forces_defense_reroll = true;
        const bool disintegrate = weapon.has_rule(RuleId::Disintegrate);
        if (shooting && distance > 9 && (attacker.has_rule(RuleId::PiercingMarksman) ||
            attacker.modifiers().use(RuleId::PiercingMarksman))) ++ctx.effective_ap;
        if (((shooting && !moved) || is_charge) && tough_target &&
            (attacker.has_rule(RuleId::SlayerMark) || attacker.modifiers().use(RuleId::SlayerMark))) ctx.effective_ap += 2;
        if (shooting && !moved && tough_target && attacker.has_rule(RuleId::RangedSlayerAura))
            ctx.effective_ap += 2;
        if (shooting && attacker.has_rule(RuleId::PiercingShootingMark)) ++ctx.effective_ap;
        if (ground.near_terrain && weapon.has_rule(RuleId::Demolish)) ++ctx.effective_ap;
        if (sergeant_attack_) ++ctx.effective_ap;  // Sergeant: AP(+1) on that model's attacks
        if (disintegrate && tough_target) ctx.effective_ap += 2;
        if (weapon.has_rule(RuleId::Hazardous))  // Hazardous weapons count as AP(4).
            ctx.effective_ap = static_cast<u8>(ctx.effective_ap - weapon.ap + std::max<u8>(weapon.ap, 4));
        const bool puncture = weapon.has_rule(RuleId::Puncture);
        if (puncture && target_defense <= 3) ctx.effective_ap += 2;
        // Pierce: AP(+1) against targets over half the weapon's range away.
        if (weapon.has_rule(RuleId::Pierce) && weapon.is_ranged() && 2 * distance > weapon.range) ++ctx.effective_ap;
        if (weapon.has_rule(RuleId::Destructive) && healthy_target) ++ctx.effective_ap;
        if (weapon.has_rule(RuleId::Decimate) && healthy_target) ctx.forces_defense_reroll = true;
        if (attacker.has_rule(RuleId::PiercingGrowth)) ctx.effective_ap += attacker.state->growth/2;
        if (attacker.has_rule(RuleId::Havocbound) && (closest || attacker.has_rule_with_modifiers(RuleId::EnhancedHavocbound)))
            ++ctx.effective_ap;
        if (choices > 1 || (choices && attacker.state->choose_ap)) ++ctx.effective_ap;
        if (shooting && attacker.state->ambushed && attacker.has_rule(RuleId::AmbushingPiercingShot))
            ++ctx.effective_ap;
        if (shooting && (attacker.state->shooting_ap > 0 || !weapon.has_rule(RuleId::Unstoppable)))
            ctx.effective_ap = std::max(0,ctx.effective_ap+attacker.state->shooting_ap);
        // Unstoppable ignores negative modifiers that are not from the attacker's own rules,
        // including the defender's AP reductions (Fortified, Guardian, Fortified Growth).
        // Piercing Debuff: in a 1v1 the debuffed enemy only ever attacks the bearer.
        const int reduction = weapon.has_rule(RuleId::Unstoppable) ? 0 : ap_reduction(defender) + defender.has_rule(RuleId::PiercingDebuff);
        // It comes off the AP of a natural 6 as well.
        const u8 rending_ap = static_cast<u8>(std::max(0, int(ctx.effective_ap) + six_ap - reduction));
        ctx.effective_ap = static_cast<u8>(std::max(0, int(ctx.effective_ap) - reduction));
        if (defender.has_rule(RuleId::Sturdy)) {
            bool applies = stationary || defender.has_rule_with_modifiers(RuleId::EnhancedSturdy);
            ctx.defense_modifier += applies;
            defense_bonus += applies;
            if (logger_) logger_->on_defense_modifier("Sturdy",applies,applies ? "defense_roll" : "moved");
        }
        if (shooting && ground.in_cover && !(attacker.state->table.ignores_cover >> weapon_index & 1) &&
            !weapon.has_rule(RuleId::Blast) && !weapon.has_rule(RuleId::Demolish)) {
            ++ctx.defense_modifier;
            ++defense_bonus;
        }
        if (defender.modifiers().use(RuleId::DefenseBonus)) {
            ++ctx.defense_modifier;
            ++defense_bonus;
            if (logger_) logger_->on_defense_modifier("Spell",1,"defense_roll");
        }
        if (ground.near_terrain && (ground.grounded_defense || defender.modifiers().use(RuleId::GroundedDefense))) {
            ++ctx.defense_modifier;
            ++defense_bonus;
        }
        if (attacker.has_rule(RuleId::DefenseDebuff)) --ctx.defense_modifier;
        if (versatile && !harder_to_hit(attacker, defender, !shooting)) {
            ++ctx.defense_modifier;
            ++defense_bonus;
        }
        ctx.defense_modifier += defender.state->frenzy;
        defense_bonus += defender.state->frenzy;
        if (defender.has_rule(RuleId::DefensiveGrowthAura)) {  // +1 Defense for every two growth tokens
            ctx.defense_modifier += defender.state->growth/2;
            defense_bonus += defender.state->growth/2;
        }
        if (logger_ && defender.state->frenzy)
            logger_->on_defense_modifier("Defensive Frenzy",defender.state->frenzy,"defense_roll");
        if (defender.state->defense_penalty && ctx.hits) {
            --ctx.defense_modifier;
            if (logger_) logger_->on_defense_modifier("Spell",-1,"defense_penalty");
            defender.state->defense_penalty_spent = true;   // cleared when the attack ends
        }
        if (weapon.has_rule(RuleId::Pierce) && defense_bonus) {
            ctx.defense_modifier = static_cast<i8>(ctx.defense_modifier - defense_bonus);
            if (logger_) logger_->on_defense_modifier("Pierce",-defense_bonus,"ignores_defense_bonus");
        }

        // Check if attacker has Warbound/Infected (extra wound on defense 1s)
        const bool bane = weapon.has_rule(RuleId::Bane) || weapon.has_rule(RuleId::Poison) ||
                          (!shooting && attacker.has_rule(RuleId::BaneInMelee));
        ctx.forces_defense_reroll |= bane || (weapon.has_rule(RuleId::Smash)
            && weapon.is_ranged() && 2 * distance > weapon.range);
        // Two different rules, so a weapon with both does two extra wounds for each 1.
        const int warbound = attacker.unit->copies(RuleId::Warbound);
        const u32 wounds_per_one = (closest ? warbound : warbound && attacker.has_rule_with_modifiers(RuleId::EnhancedWarbound)) +
            weapon.has_rule(RuleId::Shred);
        const bool warbound_active = wounds_per_one > 0;
        u32 extra_wounds_from_ones = 0;

        // Roll defense for normal hits
        const u8 defense_target = target_defense;
        u32 wounds_from_normal = 0;
        if (logger_) dice_.enable_roll_recording(true);

        // Scourge: each unmodified 1 to block counts as 2 extra wounds for the melee
        // result and the shooting Morale Test check, without removing models.
        const bool scourge = weapon.has_rule(RuleId::Scourge);
        u32 scourge_ones = 0;
        if (warbound_active || scourge) {
            auto def_result = dice_.roll_defense_test_with_ones(
                ctx.normal_hits, defense_target, ctx.effective_ap, ctx.defense_modifier, ctx.forces_defense_reroll, reroll_min);
            wounds_from_normal = def_result.wounds;
            scourge_ones += scourge ? def_result.ones : 0;
            extra_wounds_from_ones = wounds_per_one * def_result.ones;
            if (warbound_active && def_result.ones > 0 && logger_) {
                logger_->on_rule_triggered("Warbound", "extra_wounds_on_defense_1s", wounds_per_one * def_result.ones);
            }
        } else {
            wounds_from_normal = dice_.roll_defense_test(
                ctx.normal_hits, defense_target, ctx.effective_ap, ctx.defense_modifier, ctx.forces_defense_reroll, reroll_min);
        }

        // Log defense rolls
        if (logger_) {
            std::vector<u8> all_rolls = dice_.take_recorded_rolls();
            i8 effective_target = static_cast<i8>(defense_target) + static_cast<i8>(ctx.effective_ap) - ctx.defense_modifier;
            effective_target = std::max(i8(2), std::min(i8(6), effective_target));
            u32 saves = ctx.normal_hits - wounds_from_normal;

            // Split recorded rolls into initial rolls and rerolls
            // First normal_hits rolls are initial, rest are rerolls of 6s
            std::vector<u8> def_rolls;
            std::vector<u8> rerolls;
            u32 sixes_count = 0;

            if (reroll_min) {
                // Threshold rerolls are made immediately after each qualifying save.
                size_t cursor = 0;
                for (u32 i=0; i<ctx.normal_hits; ++i) {
                    auto face = all_rolls.at(cursor++);
                    def_rolls.push_back(face);
                    if (face >= reroll_min && face >= effective_target)
                        rerolls.push_back(all_rolls.at(cursor++));
                }
                sixes_count = static_cast<u32>(rerolls.size());
                logger_->on_rule_triggered(fragment ? "Fragment" : reap ? "Reap" : obliterate ? "Obliterate" :
                    attacker.has_rule(RuleId::Scrapper) ? "Scrapper" : "Mischievous",
                    "successful_saves_rerolled",sixes_count);
                logger_->on_rule_triggered("Defense", "successful_saves_rerolled_from", reroll_min);
            } else if (ctx.forces_defense_reroll && all_rolls.size() > ctx.normal_hits) {
                def_rolls.assign(all_rolls.begin(), all_rolls.begin() + ctx.normal_hits);
                rerolls.assign(all_rolls.begin() + ctx.normal_hits, all_rolls.end());
                sixes_count = static_cast<u32>(rerolls.size());
            } else {
                def_rolls = std::move(all_rolls);
            }

            u32 reroll_saves = 0;
            for (u8 r : rerolls) {
                reroll_saves += (r >= static_cast<u8>(effective_target));
            }

            logger_->on_defense_rolls(defense_target, ctx.effective_ap,
                static_cast<u8>(effective_target), ctx.forces_defense_reroll || reroll_min,
                def_rolls, saves, wounds_from_normal, sixes_count, rerolls, reroll_saves);
        }

        // Roll defense for rending hits (AP+4)
        u32 wounds_from_rending = 0;
        if (ctx.rending_hits > 0) {
            if (logger_) dice_.enable_roll_recording(true);

            if (warbound_active || scourge) {
                auto def_result = dice_.roll_defense_test_with_ones(
                    ctx.rending_hits, defense_target, rending_ap, ctx.defense_modifier, ctx.forces_defense_reroll, reroll_min);
                wounds_from_rending = def_result.wounds;
                scourge_ones += scourge ? def_result.ones : 0;
                extra_wounds_from_ones += wounds_per_one * def_result.ones;
                if (warbound_active && def_result.ones > 0 && logger_) {
                    logger_->on_rule_triggered("Warbound", "extra_wounds_on_defense_1s_rending", wounds_per_one * def_result.ones);
                }
            } else {
                wounds_from_rending = dice_.roll_defense_test(
                    ctx.rending_hits, defense_target, rending_ap, ctx.defense_modifier, ctx.forces_defense_reroll, reroll_min);
            }

            if (logger_) {
                std::vector<u8> rend_rolls = dice_.take_recorded_rolls();
                i8 effective_target = static_cast<i8>(defense_target) + static_cast<i8>(rending_ap) - ctx.defense_modifier;
                effective_target = std::max(i8(2), std::min(i8(6), effective_target));
                u32 saves = ctx.rending_hits - wounds_from_rending;
                logger_->on_defense_rolls_rending(defense_target, rending_ap,
                    static_cast<u8>(effective_target), rend_rolls, saves, wounds_from_rending);
            }
        }

        if (logger_) dice_.enable_roll_recording(false);

        u32 total_wounds = wounds_from_normal + wounds_from_rending + extra_wounds_from_ones;
        ctx.wounds = total_wounds;
        if (logger_ && fixed_quality_) {
            logger_->on_rule_triggered(weapon.name.c_str(), "hits_on_2", hit_result.hits);
            logger_->on_rule_triggered(weapon.name.c_str(), "unsaved_vs_ap2", total_wounds);
        }
        if (scourge_ones) {
            defender.state->scourge = static_cast<u16>(defender.state->scourge + 2 * scourge_ones);
            if (logger_) logger_->on_rule_triggered("Scourge", "phantom_wounds", 2 * scourge_ones);
        }
        for (auto id : {RuleId::EnhancedMischievous,RuleId::EnhancedScrapper,RuleId::EnhancedDevout,
                        RuleId::EnhancedTargetingVisor,RuleId::EnhancedHavocbound,RuleId::EnhancedWarbound,
                        RuleId::EnhancedWatchborn,RuleId::EnhancedFerocious})
            attacker.modifiers().use(id);
        for (auto id : {RuleId::EnhancedGuardian,RuleId::EnhancedChangebound,RuleId::EnhancedSturdy})
            defender.modifiers().use(id);
        if (shooting || is_charge) {       // these change ranges, so striking back doesn't use them up
            attacker.modifiers().use(RuleId::EnhancedHighborn);
            for (auto id : {RuleId::EnhancedDarkborn,RuleId::EnhancedShadowborn}) defender.modifiers().use(id);
        }


        // ============================================
        // Phase 8: WOUND_ALLOCATION
        // ============================================
        apply_all_phase_effects(CombatSubPhase::WOUND_ALLOCATION, ctx);

        // Apply wounds to defender
        if (total_wounds > 0) {
            u8 deadly_value = weapon.get_rule_value(RuleId::Deadly);
            if (deadly_value == 0) deadly_value = 1;  // No Deadly = 1 damage per wound
            const bool bypass = ctx.bypasses_regeneration || bane || disintegrate || puncture ||
                weapon.has_rule(RuleId::Rending) || weapon.has_rule(RuleId::Unstoppable) ||
                weapon.has_rule(RuleId::IgnoresRegeneration) || weapon.has_rule(RuleId::Obliterate);
            const bool rupture = weapon.has_rule(RuleId::Rupture);
            if (pending) {
                *pending = {total_wounds, deadly_value, bypass, rupture, target};
                pending->log_slot = static_cast<u8>(attack_log_seq_ ? attack_log_seq_ - 1 : 0);
                pending->logged = logger_ != nullptr;
                return result;
            }
            auto wound_result = apply_wounds(defender, total_wounds, bypass, target, deadly_value, false, rupture);
            result.wounds_dealt = wound_result.wounds_dealt;
            result.models_killed = wound_result.models_killed;
            result.self_destruct_hits = wound_result.self_destruct_hits;
            if (wound_result.models_killed && target >= 0 && !defender.unit->models[size_t(target)].is_hero) take_best_weapon(defender);
        }

        if (logger_) {
            logger_->on_weapon_attack_end(weapon.name.c_str(), result.wounds_dealt, result.models_killed,
                                          attacker.total_wounds_remaining(), defender.total_wounds_remaining());
        }

        return result;
    }

public:
    // ==============================================================================
    // Game Interface Methods - Drop-in replacement for CombatEngine
    // ==============================================================================
    // These methods provide the same interface as the deprecated CombatEngine,
    // allowing GameRunner to use RegistryCombatResolver as a drop-in replacement.

    // Wound result structure (same as CombatEngine::WoundResult)
    struct WoundResult {
        u16 wounds_dealt = 0;
        u8 models_killed = 0;
        u32 self_destruct_hits = 0;  // Hits to return from SelfDestruct models
    };

    // Resolve shooting attack - iterates over all ranged weapons
    CombatResult resolve_shooting(UnitView attacker, UnitView defender, i8 distance, bool /*moved*/) {
        CombatResult result;

        u8 models_shooting = attacker.alive_count();
        if (models_shooting == 0) return result;

        auto range_of = [&](const Weapon& w) {
            return GameState::adjusted_range(w.range + attacker.state->range_spell,false,*attacker.unit,*defender.unit,*defender.state,attacker.state,w.has_rule(RuleId::Unstoppable));
        };

        // Check if any ranged weapons are in range
        bool has_valid_weapon = false;
        for (u8 i = 0; i < attacker.weapon_count(); ++i) {
            const Weapon& w = attacker.get_weapon(i);
            if (w.is_ranged() && (range_of(w)) >= static_cast<u8>(distance)) {
                has_valid_weapon = true;
                break;
            }
        }
        if (!has_valid_weapon) return result;

        if (logger_) {
            logger_->on_shooting_start(true, attacker.unit->name.c_str(),
                                       defender.unit->name.c_str(), distance, models_shooting);
        }

        // Process each weapon
        for (u8 i = 0; i < attacker.weapon_count(); ++i) {
            const Weapon& w = attacker.get_weapon(i);
            if (!w.is_ranged() || (range_of(w)) < static_cast<u8>(distance)) continue;

            // Limited: skip if already used this game
            if (w.has_rule(RuleId::Limited)) {
                if (attacker.is_limited_weapon_used(i)) {
                    if (logger_) logger_->on_rule_triggered("Limited", "weapon_already_used", i);
                    continue;
                }
                attacker.mark_limited_weapon_used(i);
                if (logger_) logger_->on_rule_triggered("Limited", "using_one_time_weapon", i);
            }

            // Calculate models with this weapon
            u8 models_with_weapon = attacker.armed(i, models_shooting);
            if (models_with_weapon == 0) continue;

            // Calculate attacks
            u32 attacks = static_cast<u32>(models_with_weapon) * w.attacks;

            // Log weapon attack start (show effective range with Darkborn bonus)
            if (logger_) {
                std::string rules_str = get_weapon_rules_str(w);
                logger_->on_weapon_attack_start(w.name.c_str(), false, static_cast<u8>(range_of(w)), static_cast<u8>(distance), w.attacks, w.ap, rules_str.c_str());
                logger_->on_attack_count(models_with_weapon, w.attacks, attacks);
            }

            // Roll to hit with modifiers
            u8 base_quality = attacker.quality();
            u8 quality = base_quality;
            i8 hit_modifier = 0;
            bool versatile_ap_bonus = false;

            // VersatileAttack: roll d6 to choose AP+1 (1-3) or +1 hit (4-6)
            if (attacker.has_rule(RuleId::VersatileAttack)) {
                u8 versatile_roll = dice_.roll_d6();
                if (versatile_roll <= 3) {
                    versatile_ap_bonus = true;
                    if (logger_) logger_->on_rule_triggered("VersatileAttack", "rolled_ap+1", versatile_roll);
                } else {
                    hit_modifier += 1;
                    if (logger_) logger_->on_hit_modifier("VersatileAttack", +1, "rolled_+1_hit");
                }
            }

            // Watchborn: roll d6 to choose AP+1 (1-3) or +1 hit (4-6)
            if (attacker.has_rule(RuleId::Watchborn)) {
                u8 watchborn_roll = dice_.roll_d6();
                if (watchborn_roll <= 3) {
                    versatile_ap_bonus = true;
                    if (logger_) logger_->on_rule_triggered("Watchborn", "chose_ap+1", watchborn_roll);
                } else {
                    hit_modifier += 1;
                    if (logger_) logger_->on_hit_modifier("Watchborn", +1, "chose_+1_hit");
                }
            }

            // Apply hit modifiers and log each one
            if (w.has_rule(RuleId::Reliable)) {
                quality = 2;
                if (logger_) logger_->on_hit_modifier("Reliable", 0, "quality_becomes_2+");
            }
            if (defender.has_rule(RuleId::Stealth) && distance > 9) {
                hit_modifier -= 1;
                if (logger_) logger_->on_hit_modifier("Stealth", -1, "target_beyond_9\"");
            }
            if (defender.has_rule(RuleId::RangedShrouding)) {
                hit_modifier -= 1;
                if (logger_) logger_->on_hit_modifier("RangedShrouding", -1, "harder_to_hit_at_range");
            }
            if (w.has_rule(RuleId::Precise)) {
                hit_modifier += 1;
                if (logger_) logger_->on_hit_modifier("Precise", +1, "weapon_accuracy");
            }
            if (attacker.has_rule(RuleId::GoodShot)) {
                hit_modifier += 1;
                if (logger_) logger_->on_hit_modifier("GoodShot", +1, "skilled_shooter");
            }
            if (attacker.has_rule(RuleId::BadShot)) {
                hit_modifier -= 1;
                if (logger_) logger_->on_hit_modifier("BadShot", -1, "poor_shooter");
            }

            // Enable roll recording for logging
            if (logger_) dice_.enable_roll_recording(true);

            auto hit_result = dice_.roll_quality_test(attacks, quality, hit_modifier);
            u32 hits = hit_result.hits;
            u32 sixes = hit_result.sixes;
            u32 fives = hit_result.fives;

            // Log hit rolls
            if (logger_) {
                std::vector<u8> hit_rolls = dice_.take_recorded_rolls();
                i8 effective = static_cast<i8>(quality) - hit_modifier;
                effective = std::max(i8(2), std::min(i8(6), effective));
                logger_->on_hit_rolls(base_quality, hit_modifier, static_cast<u8>(effective), hit_rolls, hits, sixes, fives);
            }

            // Apply hit separation (Rending/Rupture)
            bool has_rending = w.has_rule(RuleId::Rending);
            bool has_rupture = w.has_rule(RuleId::Rupture);
            u32 rending_hits = has_rending ? sixes : 0;
            u32 normal_hits = hits - rending_hits;

            // Log Rending/Rupture triggers
            if (logger_ && has_rending && sixes > 0) logger_->on_rule_triggered("Rending", "ap+4_on_6s", sixes);
            if (logger_ && has_rupture && sixes > 0) logger_->on_rule_triggered("Rupture", "bonus_wounds_on_6s", sixes);

            // Apply hit bonuses (Relentless, Surge, etc.)
            u32 bonus_hits = 0;
            if (attacker.has_rule(RuleId::Relentless) && distance > 9) {
                bonus_hits += sixes;
                hits += sixes;
                if (logger_) logger_->on_rule_triggered("Relentless", "extra_hits_on_6s", sixes);
            }
            if (w.has_rule(RuleId::Surge)) {
                bonus_hits += sixes;
                hits += sixes;
                if (logger_) logger_->on_rule_triggered("Surge", "extra_hits_on_6s", sixes);
            }
            if (attacker.has_rule(RuleId::PointBlankSurge) && distance <= 9) {
                bonus_hits += sixes;
                hits += sixes;
                if (logger_) logger_->on_rule_triggered("PointBlankSurge", "extra_hits_on_6s_at_close_range", sixes);
            }

            // Apply hit multiplication (Blast)
            bool has_takedown = w.has_rule(RuleId::Takedown);
            u8 blast_value = w.get_rule_value(RuleId::Blast);
            if (blast_value > 0) {
                u8 max_multiplier = has_takedown ? u8(1) : static_cast<u8>(defender.alive_count());
                u8 multiplier = std::min(blast_value, max_multiplier);
                u32 old_hits = hits;
                hits *= multiplier;
                rending_hits *= multiplier;
                normal_hits = hits - rending_hits;
                if (logger_) logger_->on_rule_triggered("Blast", "multiplied_hits", hits - old_hits);
            }

            // Log hits after modifiers
            if (logger_) {
                logger_->on_hits_after_modifiers(normal_hits, rending_hits, hits);
            }

            // Calculate effective AP with VersatileAttack bonus
            u8 effective_ap = w.ap;
            if (w.has_rule(RuleId::Purge) && (defender.is_shaken() || defender.is_fatigued()))
                effective_ap += 2;
            if (versatile_ap_bonus) {
                effective_ap += 1;
                if (logger_) logger_->on_rule_triggered("VersatileAttack", "ap+1_bonus_applied", 1);
            }

            // Determine bypass and reroll flags
            bool bypass_regen = has_rending || has_rupture ||
                                w.has_rule(RuleId::Bane) || w.has_rule(RuleId::Shred) ||
                                w.has_rule(RuleId::Unstoppable);
            bool force_reroll = w.has_rule(RuleId::Poison) || w.has_rule(RuleId::Bane);

            // Log reroll rule triggers
            if (force_reroll && logger_) {
                if (w.has_rule(RuleId::Poison)) logger_->on_rule_triggered("Poison", "defense_reroll_6s", 1);
                if (w.has_rule(RuleId::Bane)) logger_->on_rule_triggered("Bane", "defense_reroll_6s", 1);
            }

            // Calculate defense modifiers
            u8 effective_defense = defender.defense();
            if (defender.has_rule(RuleId::Shielded)) {
                effective_defense = std::max(u8(2), static_cast<u8>(effective_defense - 1));
                if (logger_) logger_->on_defense_modifier("Shielded", -1, "easier_saves_vs_shooting");
            }

            // Roll defense for normal hits
            if (logger_) dice_.enable_roll_recording(true);
            u32 wounds_from_normal = dice_.roll_defense_test(normal_hits, effective_defense, effective_ap, 0, force_reroll);

            // Log defense rolls
            if (logger_) {
                std::vector<u8> all_rolls = dice_.take_recorded_rolls();
                i8 effective_target = static_cast<i8>(effective_defense) + static_cast<i8>(effective_ap);
                effective_target = std::max(i8(2), std::min(i8(6), effective_target));
                u32 saves = normal_hits - wounds_from_normal;

                // Split recorded rolls into initial rolls and rerolls
                std::vector<u8> def_rolls;
                std::vector<u8> rerolls;
                u32 sixes_count = 0;

                if (force_reroll && all_rolls.size() > normal_hits) {
                    def_rolls.assign(all_rolls.begin(), all_rolls.begin() + normal_hits);
                    rerolls.assign(all_rolls.begin() + normal_hits, all_rolls.end());
                    sixes_count = static_cast<u32>(rerolls.size());
                } else {
                    def_rolls = std::move(all_rolls);
                }

                u32 reroll_saves = 0;
                for (u8 r : rerolls) {
                    reroll_saves += (r >= static_cast<u8>(effective_target));
                }

                logger_->on_defense_rolls(effective_defense, effective_ap, static_cast<u8>(effective_target), force_reroll,
                                          def_rolls, saves, wounds_from_normal, sixes_count, rerolls, reroll_saves);
            }

            // Roll defense for rending hits (AP+4)
            u32 wounds_from_rending = 0;
            if (rending_hits > 0) {
                u8 rending_ap = effective_ap + 4;
                if (logger_) dice_.enable_roll_recording(true);
                wounds_from_rending = dice_.roll_defense_test(rending_hits, effective_defense, rending_ap, 0, force_reroll);

                if (logger_) {
                    std::vector<u8> rend_rolls = dice_.take_recorded_rolls();
                    i8 effective_target = static_cast<i8>(effective_defense) + static_cast<i8>(rending_ap);
                    effective_target = std::max(i8(2), std::min(i8(6), effective_target));
                    u32 saves = rending_hits - wounds_from_rending;
                    logger_->on_defense_rolls_rending(defender.defense(), rending_ap, static_cast<u8>(effective_target),
                                                      rend_rolls, saves, wounds_from_rending);
                }
            }

            if (logger_) dice_.enable_roll_recording(false);

            u32 total_wounds = wounds_from_normal + wounds_from_rending;
            u8 weapon_models_killed = 0;
            u16 actual_wounds_dealt = 0;

            // Apply wounds
            if (total_wounds > 0) {
                u8 deadly_value = w.get_rule_value(RuleId::Deadly);
                if (deadly_value == 0) deadly_value = 1;
                auto wound_result = apply_wounds(defender, total_wounds, bypass_regen, -1, deadly_value);
                actual_wounds_dealt = wound_result.wounds_dealt;
                result.wounds_dealt += wound_result.wounds_dealt;
                result.models_killed += wound_result.models_killed;
                weapon_models_killed = wound_result.models_killed;
                result.self_destruct_hits += wound_result.self_destruct_hits;
            }

            if (logger_) {
                logger_->on_weapon_attack_end(w.name.c_str(), actual_wounds_dealt, weapon_models_killed,
                                              attacker.total_wounds_remaining(), defender.total_wounds_remaining());
            }
        }

        result.target_destroyed = defender.is_destroyed();
        result.target_shaken = defender.is_shaken();
        result.target_routed = defender.is_routed();

        if (logger_) {
            logger_->on_shooting_end(true, result.wounds_dealt, result.models_killed, result.target_destroyed);
        }

        return result;
    }

    // Resolve melee attack - handles Impact, Counter, etc.
    CombatResult resolve_melee(UnitView attacker, UnitView defender, bool is_charging, u8 counter_models = 0) {
        CombatResult result;

        u8 models_fighting = attacker.alive_count();
        if (models_fighting == 0) return result;

        // Impact attacks (only when charging)
        if (is_charging && attacker.has_rule(RuleId::Impact)) {
            u8 impact_value = attacker.get_rule_value(RuleId::Impact);
            if (impact_value > 0) {
                // Counter: reduce Impact attacks by models with Counter
                u8 effective_impact = (impact_value > counter_models) ? (impact_value - counter_models) : 0;
                if (effective_impact > 0) {
                    u32 impact_attacks = static_cast<u32>(effective_impact) * models_fighting;
                    if (logger_) {
                        logger_->on_rule_triggered("Impact", "bonus_attacks_on_charge", impact_attacks);
                        if (counter_models > 0) {
                            logger_->on_rule_triggered("Counter", "reduced_impact_attacks", counter_models);
                        }
                    }

                    // Impact attacks hit on 2+
                    if (logger_) dice_.enable_roll_recording(true);
                    auto impact_hits = dice_.roll_d6_target(impact_attacks, 2);

                    if (logger_) {
                        std::vector<u8> rolls = dice_.take_recorded_rolls();
                        logger_->on_hit_rolls(2, 0, 2, rolls, impact_hits, 0);
                    }

                    // Roll defense
                    if (logger_) dice_.enable_roll_recording(true);
                    u32 impact_wounds = dice_.roll_defense_test(
                        impact_hits, defender.defense(), 0, 0, false);

                    if (logger_) {
                        std::vector<u8> def_rolls = dice_.take_recorded_rolls();
                        u32 saves = impact_hits - impact_wounds;
                        logger_->on_defense_rolls(defender.defense(), 0, defender.defense(), false,
                                                  def_rolls, saves, impact_wounds, 0, {}, 0);
                        dice_.enable_roll_recording(false);
                    }

                    if (impact_wounds > 0) {
                        auto wound_result = apply_wounds(defender, impact_wounds, false);
                        result.wounds_dealt += wound_result.wounds_dealt;
                        result.models_killed += wound_result.models_killed;
                        result.self_destruct_hits += wound_result.self_destruct_hits;
                    }
                }
            }
        }

        // Process each melee weapon
        for (u8 i = 0; i < attacker.weapon_count(); ++i) {
            const Weapon& w = attacker.get_weapon(i);
            if (!w.is_melee()) continue;

            // Limited: skip if already used
            if (w.has_rule(RuleId::Limited)) {
                if (attacker.is_limited_weapon_used(i)) {
                    if (logger_) logger_->on_rule_triggered("Limited", "weapon_already_used", i);
                    continue;
                }
                attacker.mark_limited_weapon_used(i);
                if (logger_) logger_->on_rule_triggered("Limited", "using_one_time_weapon", i);
            }

            u8 models_with_weapon = attacker.armed(i, models_fighting);
            if (models_with_weapon == 0) continue;

            // Calculate attacks
            u32 attacks = static_cast<u32>(models_with_weapon) * w.attacks;

            // Log weapon attack start
            if (logger_) {
                std::string rules_str = get_weapon_rules_str(w);
                logger_->on_weapon_attack_start(w.name.c_str(), true, 0, 0, w.attacks, w.ap, rules_str.c_str());
                logger_->on_attack_count(models_with_weapon, w.attacks, attacks);
            }

            // Roll to hit with modifiers
            u8 base_quality = attacker.quality();
            u8 quality = base_quality;
            i8 hit_modifier = 0;
            bool versatile_ap_bonus = false;

            // VersatileAttack: roll d6 to choose AP+1 (1-3) or +1 hit (4-6)
            if (attacker.has_rule(RuleId::VersatileAttack)) {
                u8 versatile_roll = dice_.roll_d6();
                if (versatile_roll <= 3) {
                    versatile_ap_bonus = true;
                    if (logger_) logger_->on_rule_triggered("VersatileAttack", "rolled_ap+1", versatile_roll);
                } else {
                    hit_modifier += 1;
                    if (logger_) logger_->on_hit_modifier("VersatileAttack", +1, "rolled_+1_hit");
                }
            }

            // Watchborn: roll d6 to choose AP+1 (1-3) or +1 hit (4-6)
            if (attacker.has_rule(RuleId::Watchborn)) {
                u8 watchborn_roll = dice_.roll_d6();
                if (watchborn_roll <= 3) {
                    versatile_ap_bonus = true;
                    if (logger_) logger_->on_rule_triggered("Watchborn", "chose_ap+1", watchborn_roll);
                } else {
                    hit_modifier += 1;
                    if (logger_) logger_->on_hit_modifier("Watchborn", +1, "chose_+1_hit");
                }
            }

            // Apply hit modifiers and log each one
            if (w.has_rule(RuleId::Reliable)) {
                quality = 2;
                if (logger_) logger_->on_hit_modifier("Reliable", 0, "quality_becomes_2+");
            }
            if (w.has_rule(RuleId::Precise)) {
                hit_modifier += 1;
                if (logger_) logger_->on_hit_modifier("Precise", +1, "weapon_accuracy");
            }

            if (defender.has_rule(RuleId::MeleeEvasion)) {
                hit_modifier -= 1;
                if (logger_) logger_->on_hit_modifier("Melee Evasion", -1, "target_evasive");
            }
            if (defender.has_rule(RuleId::MeleeShrouding)) {
                hit_modifier -= 1;
                if (logger_) logger_->on_hit_modifier("Melee Shrouding", -1, "target_shrouded");
            }

            // Enable roll recording for logging
            if (logger_) dice_.enable_roll_recording(true);

            auto hit_result = dice_.roll_quality_test(attacks, quality, hit_modifier);
            u32 hits = hit_result.hits;
            u32 sixes = hit_result.sixes;
            u32 fives = hit_result.fives;

            // Log hit rolls
            if (logger_) {
                std::vector<u8> hit_rolls = dice_.take_recorded_rolls();
                i8 effective = static_cast<i8>(quality) - hit_modifier;
                effective = std::max(i8(2), std::min(i8(6), effective));
                logger_->on_hit_rolls(base_quality, hit_modifier, static_cast<u8>(effective), hit_rolls, hits, sixes, fives);
            }

            // Apply hit separation (Rending/Rupture)
            bool has_rending = w.has_rule(RuleId::Rending);
            bool has_rupture = w.has_rule(RuleId::Rupture);
            u32 rending_hits = has_rending ? sixes : 0;
            u32 normal_hits = hits - rending_hits;

            // Log Rending/Rupture triggers
            if (logger_ && has_rending && sixes > 0) logger_->on_rule_triggered("Rending", "ap+4_on_6s", sixes);
            if (logger_ && has_rupture && sixes > 0) logger_->on_rule_triggered("Rupture", "bonus_wounds_on_6s", sixes);

            // Apply hit bonuses (Furious)
            u32 bonus_hits = 0;
            if (is_charging && attacker.has_rule(RuleId::Furious)) {
                bonus_hits += sixes;
                hits += sixes;
                if (logger_) logger_->on_rule_triggered("Furious", "extra_hits_on_6s_when_charging", sixes);
            }
            if (w.has_rule(RuleId::Surge)) {
                bonus_hits += sixes;
                hits += sixes;
                if (logger_) logger_->on_rule_triggered("Surge", "extra_hits_on_6s", sixes);
            }

            // Apply hit multiplication (Blast)
            bool has_takedown = w.has_rule(RuleId::Takedown);
            u8 blast_value = w.get_rule_value(RuleId::Blast);
            if (blast_value > 0) {
                u8 max_multiplier = has_takedown ? u8(1) : static_cast<u8>(defender.alive_count());
                u8 multiplier = std::min(blast_value, max_multiplier);
                u32 old_hits = hits;
                hits *= multiplier;
                rending_hits *= multiplier;
                normal_hits = hits - rending_hits;
                if (logger_) logger_->on_rule_triggered("Blast", "multiplied_hits", hits - old_hits);
            }

            // Log hits after modifiers
            if (logger_) {
                logger_->on_hits_after_modifiers(normal_hits, rending_hits, hits);
            }

            // Calculate AP with charge bonuses
            u8 effective_ap = w.ap;
            if (w.has_rule(RuleId::Purge) && (defender.is_shaken() || defender.is_fatigued()))
                effective_ap += 2;
            if (is_charging && w.has_rule(RuleId::Lance)) {
                effective_ap += 2;
                if (logger_) logger_->on_rule_triggered("Lance", "ap+2_on_charge", 2);
            }
            if (is_charging && w.has_rule(RuleId::Thrust)) {
                effective_ap += 1;
                if (logger_) logger_->on_rule_triggered("Thrust", "ap+1_on_charge", 1);
            }
            // VersatileAttack AP bonus (if rolled earlier)
            if (versatile_ap_bonus) {
                effective_ap += 1;
                if (logger_) logger_->on_rule_triggered("VersatileAttack", "ap+1_bonus_applied", 1);
            }

            // Determine bypass and reroll flags
            bool bypass_regen = has_rending || has_rupture ||
                                w.has_rule(RuleId::Bane) || w.has_rule(RuleId::Shred) ||
                                w.has_rule(RuleId::Unstoppable) ||
                                attacker.has_rule(RuleId::BaneInMelee);
            bool force_reroll = w.has_rule(RuleId::Poison) || w.has_rule(RuleId::Bane) ||
                                attacker.has_rule(RuleId::BaneInMelee);

            // Log reroll rule triggers
            if (force_reroll && logger_) {
                if (w.has_rule(RuleId::Poison)) logger_->on_rule_triggered("Poison", "defense_reroll_6s", 1);
                if (w.has_rule(RuleId::Bane)) logger_->on_rule_triggered("Bane", "defense_reroll_6s", 1);
                if (attacker.has_rule(RuleId::BaneInMelee)) logger_->on_rule_triggered("BaneInMelee", "defense_reroll_6s", 1);
            }

            // Calculate defense modifiers
            i8 defense_mod = 0;
            // Shielded: +1 to Defense vs non-spell attacks (easier saves)
            if (defender.has_rule(RuleId::Shielded)) {
                defense_mod -= 1;  // easier save (lower defense roll needed)
                if (logger_) logger_->on_defense_modifier("Shielded", -1, "easier_saves_vs_melee");
            }

            // Check if attacker has Warbound/Infected (extra wound on defense 1s)
            bool warbound_active = attacker.has_rule(RuleId::Warbound);
            u32 extra_wounds_from_ones = 0;

            // Roll defense for normal hits
            u32 wounds_from_normal = 0;
            if (logger_) dice_.enable_roll_recording(true);

            if (warbound_active) {
                auto def_result = dice_.roll_defense_test_with_ones(normal_hits, defender.defense(), effective_ap, defense_mod, force_reroll);
                wounds_from_normal = def_result.wounds;
                extra_wounds_from_ones = def_result.ones;
                if (def_result.ones > 0 && logger_) {
                    logger_->on_rule_triggered("Warbound", "extra_wounds_on_defense_1s", def_result.ones);
                }
            } else {
                wounds_from_normal = dice_.roll_defense_test(normal_hits, defender.defense(), effective_ap, defense_mod, force_reroll);
            }

            // Log defense rolls
            if (logger_) {
                std::vector<u8> all_rolls = dice_.take_recorded_rolls();
                i8 effective_target = static_cast<i8>(defender.defense()) + static_cast<i8>(effective_ap);
                effective_target = std::max(i8(2), std::min(i8(6), effective_target));
                u32 saves = normal_hits - wounds_from_normal;

                // Split recorded rolls into initial rolls and rerolls
                std::vector<u8> def_rolls;
                std::vector<u8> rerolls;
                u32 sixes_count = 0;

                if (force_reroll && all_rolls.size() > normal_hits) {
                    def_rolls.assign(all_rolls.begin(), all_rolls.begin() + normal_hits);
                    rerolls.assign(all_rolls.begin() + normal_hits, all_rolls.end());
                    sixes_count = static_cast<u32>(rerolls.size());
                } else {
                    def_rolls = std::move(all_rolls);
                }

                u32 reroll_saves = 0;
                for (u8 r : rerolls) {
                    reroll_saves += (r >= static_cast<u8>(effective_target));
                }

                logger_->on_defense_rolls(defender.defense(), effective_ap, static_cast<u8>(effective_target), force_reroll,
                                          def_rolls, saves, wounds_from_normal, sixes_count, rerolls, reroll_saves);
            }

            // Roll defense for rending hits (AP+4)
            u32 wounds_from_rending = 0;
            if (rending_hits > 0) {
                u8 rending_ap = effective_ap + 4;
                if (logger_) dice_.enable_roll_recording(true);

                if (warbound_active) {
                    auto def_result = dice_.roll_defense_test_with_ones(rending_hits, defender.defense(), rending_ap, defense_mod, force_reroll);
                    wounds_from_rending = def_result.wounds;
                    extra_wounds_from_ones += def_result.ones;
                    if (def_result.ones > 0 && logger_) {
                        logger_->on_rule_triggered("Warbound", "extra_wounds_on_defense_1s_rending", def_result.ones);
                    }
                } else {
                    wounds_from_rending = dice_.roll_defense_test(rending_hits, defender.defense(), rending_ap, defense_mod, force_reroll);
                }

                if (logger_) {
                    std::vector<u8> rend_rolls = dice_.take_recorded_rolls();
                    i8 effective_target = static_cast<i8>(defender.defense()) + static_cast<i8>(rending_ap);
                    effective_target = std::max(i8(2), std::min(i8(6), effective_target));
                    u32 saves = rending_hits - wounds_from_rending;
                    logger_->on_defense_rolls_rending(defender.defense(), rending_ap, static_cast<u8>(effective_target),
                                                      rend_rolls, saves, wounds_from_rending);
                }
            }

            if (logger_) dice_.enable_roll_recording(false);

            u32 total_wounds = wounds_from_normal + wounds_from_rending + extra_wounds_from_ones;
            u8 weapon_models_killed = 0;
            u16 actual_wounds_dealt = 0;

            // Apply wounds
            if (total_wounds > 0) {
                u8 deadly_value = w.get_rule_value(RuleId::Deadly);
                if (deadly_value == 0) deadly_value = 1;
                auto wound_result = apply_wounds(defender, total_wounds, bypass_regen, -1, deadly_value);
                actual_wounds_dealt = wound_result.wounds_dealt;
                result.wounds_dealt += wound_result.wounds_dealt;
                result.models_killed += wound_result.models_killed;
                weapon_models_killed = wound_result.models_killed;
                result.self_destruct_hits += wound_result.self_destruct_hits;
            }

            if (logger_) {
                logger_->on_weapon_attack_end(w.name.c_str(), actual_wounds_dealt, weapon_models_killed,
                                              attacker.total_wounds_remaining(), defender.total_wounds_remaining());
            }
        }

        result.target_destroyed = defender.is_destroyed();
        result.target_shaken = defender.is_shaken();
        result.target_routed = defender.is_routed();

        return result;
    }

    // ==============================================================================
    // PHASED COMBAT METHODS - Use registry effect dispatch
    // ==============================================================================
    // These methods use the new phase-based effect system where rules are defined
    // once and apply automatically. They can replace the manual methods above.

    // Resolve shooting using phase-based effect dispatch
    // Hits that don't come from a weapon profile: Impact, Takedown Strike, Breath Attack,
    // Retaliate, spells... The target's Defense rules count against them too.
    struct AutomaticHits {
        u8 ap = 0;
        bool spell = false;              // Shielded doesn't help, and it is not an attack
        bool melee = false, shooting = false;
        bool reroll_sixes = false;
        u8 reroll_min = 0;               // successful saves from this roll on are rerolled
        bool ignores_bonuses = false;    // Pierce
        u8 defense = 0;                  // of the picked model, 0 for the unit's
        const UnitView* attacker = nullptr;
        struct Save { u8 ap; i8 modifier; };
    };

    AutomaticHits::Save automatic_save(UnitView target, const AutomaticHits& h) {
        auto& state = *target.state;
        const TableState& ground = state.table;
        const bool stationary = stationary_target(target);
        const int reduction = ap_reduction(target);
        int bonus = 0;
        bonus += target.modifiers().use(RuleId::DefenseBonus);
        bonus += !h.spell && (target.modifiers().use(RuleId::Shielded) || target.has_rule(RuleId::Shielded));
        bonus += h.melee && target.has_rule_with_modifiers(RuleId::ShieldWall);
        bonus += target.has_rule(RuleId::Sturdy) && (stationary || target.has_rule_with_modifiers(RuleId::EnhancedSturdy));
        // Nothing is rolled to hit, so Versatile Defense picks its Defense bonus.
        bonus += !h.spell && stationary && target.has_rule(RuleId::VersatileDefenseAura);
        bonus += state.frenzy;
        bonus += target.has_rule(RuleId::DefensiveGrowthAura) ? state.growth / 2 : 0;
        bonus += ground.near_terrain && (ground.grounded_defense || target.modifiers().use(RuleId::GroundedDefense));
        bonus += h.shooting && ground.in_cover;
        if (h.ignores_bonuses) bonus = 0;
        if (ground.weaker || (h.attacker && h.attacker->has_rule(RuleId::DefenseDebuff))) --bonus;
        if (state.defense_penalty) {
            --bonus;
            if (state.modifiers.held()) state.defense_penalty_spent = true;
            else state.defense_penalty = false;
        }
        return {static_cast<u8>(std::max(0, int(h.ap) - reduction)), static_cast<i8>(bonus)};
    }

    DiceRoller::DefenseResult roll_automatic_hits(UnitView target, u32 hits, const AutomaticHits& h) {
        if (h.melee) hits -= parry(target, hits);
        if (!hits) return {0, 0};
        const auto save = automatic_save(target, h);
        BATTLE_DICE_NOTE(dice_, target.state, "", "blocks a hit");
        return dice_.roll_defense_test_with_ones(hits, h.defense ? h.defense : target.defense(), save.ap, save.modifier, h.reroll_sixes, h.reroll_min);
    }

    static constexpr u8 NO_WEAPON = 31;    // the index of attacks that no carried weapon makes

    void special_strike(UnitView attacker, UnitView defender, bool shot, CombatResult& result, u8 distance = 0,
                        bool charging = false, bool moved = false) {
        auto deal = [&](u32 wounds, i8 target=-1, u8 deadly=1) {
            auto loss = apply_wounds(defender,wounds,false,target,deadly);
            result.wounds_dealt += loss.wounds_dealt;
            result.models_killed += loss.models_killed;
        };
        if (!shot && !attacker.is_fatigued() && !attacker.is_shaken()) {
            if (attacker.has_rule(RuleId::Ravage) && !attacker.state->ravaged) {
                attacker.state->ravaged = true;
                const u32 dice = attacker.alive_count()*attacker.get_rule_value(RuleId::Ravage);
                BATTLE_DICE_NOTE(dice_, attacker.state, "Ravage", "is a wound");
                const u32 wounds = dice_.roll_d6_target(dice,6);
                if (logger_) {
                    logger_->on_rule_triggered("Ravage", "dice", dice);
                    logger_->on_rule_triggered("Ravage", "wounds_on_6", wounds);
                }
                deal(wounds);
            }
            if (!attacker.state->strength_used && attacker.state->ignored && !defender.is_out_of_action()) {
                attacker.state->strength_used = true;
                BATTLE_DICE_NOTE(dice_, attacker.state, "Regenerative Strength", "is a wound");
                const u32 wounds = dice_.roll_d6_target(attacker.state->ignored,4);
                if (logger_) {
                    logger_->on_rule_triggered("Regenerative Strength", "dice", attacker.state->ignored);
                    logger_->on_rule_triggered("Regenerative Strength", "wounds_on_4", wounds);
                }
                deal(wounds);
            }
        }
        auto& used = shot ? attacker.state->shot_used : attacker.state->takedown_used;
        auto attacks = attacker.get_rule_value(shot ? RuleId::TakedownShot : RuleId::TakedownStrike);
        if (!used && attacks && !defender.is_out_of_action()) {
            used = true;
            // "X attacks at Quality 2+ with AP(2), Deadly(3), and Takedown": attacks like any
            // other of the model, so Fatigue, Stealth and so on count.
            const char* name = shot ? "Takedown Shot" : "Takedown Strike";
            Weapon strike(name, attacks, shot ? 24 : 0, 2);
            strike.add_rule(RuleId::Deadly, 3);
            strike.add_rule(RuleId::Takedown);
            const u32 before = result.wounds_dealt;
            if (logger_) logger_->on_rule_triggered(name, "attacks", attacks);
            fixed_quality_ = 2;
            resolve_takedown(attacker, defender, strike, NO_WEAPON, shot ? CombatType::SHOOTING : CombatType::MELEE,
                             distance, charging, 1, moved, false, 0, result);
            fixed_quality_ = 0;
            if (logger_) logger_->on_rule_triggered(name, "wounds_dealt", result.wounds_dealt - before);
        }
    }

    // weapon_mask: one bit per weapon index, for units that split their fire.
    // shared: collects the wounds instead of applying them; apply_volley puts them on.
    CombatResult resolve_shooting_phased(UnitView attacker, UnitView defender, i8 distance, bool moved, bool crossing = false,
                                         u32 weapon_mask = ~0u, Volley* shared = nullptr) {
        CombatResult result;

        u8 models_shooting = attacker.alive_count();
        if (models_shooting == 0) return result;
        const AttackScope one_attack(*attacker.state, *defender.state);

        auto range_of = [&](const Weapon& w) {
            return GameState::adjusted_range(w.range + attacker.state->range_spell,false,*attacker.unit,*defender.unit,*defender.state,attacker.state,w.has_rule(RuleId::Unstoppable));
        };

        // Crossing Strike weapons are used while moving over the enemy, and in no other way.
        auto in_reach = [&](const Weapon& w) {
            if (crossing || w.has_rule(RuleId::CrossingStrike)) return crossing && w.has_rule(RuleId::CrossingStrike);
            return w.is_ranged() && range_of(w) >= static_cast<u8>(distance);
        };

        // Check if any ranged weapons are in range
        bool has_valid_weapon = false;
        for (u8 i = 0; i < attacker.weapon_count(); ++i) {
            const Weapon& w = attacker.get_weapon(i);
            if (in_reach(w)) {
                has_valid_weapon = true;
                break;
            }
        }
        if (!has_valid_weapon) return result;

        if (logger_) {
            logger_->on_shooting_start(true, attacker.unit->name.c_str(),
                                       defender.unit->name.c_str(), distance, models_shooting);
        }

        // Takedown attacks are resolved before other weapons. The others roll against a
        // single defender snapshot: their casualties go on only after every profile has
        // resolved, in a stable damage order.
        attack_log_seq_ = 0;
        Volley own;
        Volley& volley = shared ? *shared : own;
        // Takedown Shot goes at the target the model's own weapons shoot at.
        bool fires = false, armed = false;
        for (u8 i = 0; i < attacker.weapon_count(); ++i) {
            const Weapon& w = attacker.get_weapon(i);
            if (!w.count || !w.is_ranged()) continue;
            armed = true;
            fires |= weapon_mask >> i & 1;
        }
        fires |= weapon_mask == ~0u || !armed;
        if (defender.state->table.aircraft && distance > 24 - 12) fires = false;      // Takedown Shot's own range
        if (!crossing && fires) special_strike(attacker,defender,true,result,static_cast<u8>(distance),false,moved);
        for (const bool takedown : {true, false})
        for (u8 i = 0; i < attacker.weapon_count(); ++i) {
            const Weapon& w = attacker.get_weapon(i);
            if (picks_model(w) != takedown) continue;
            if (!in_reach(w)) continue;
            if (!(weapon_mask >> i & 1) || !w.count) continue;

            // Limited: skip if already used this game
            if (w.has_rule(RuleId::Limited)) {
                if (attacker.is_limited_weapon_used(i)) {
                    if (logger_) logger_->on_rule_triggered("Limited", "weapon_already_used", i);
                    continue;
                }
                attacker.mark_limited_weapon_used(i);
                if (logger_) logger_->on_rule_triggered("Limited", "using_one_time_weapon", i);
            }

            u8 models_with_weapon = attacker.armed(i, models_shooting);
            if (models_with_weapon == 0) continue;

            // Sergeant: that model's attacks with this profile get AP(+1).
            const u8 sergeants = std::min(models_with_weapon, sergeants_with(attacker, i));
            if (takedown) {
                resolve_takedown(attacker, defender, w, i, CombatType::SHOOTING, static_cast<u8>(distance),
                                 false, models_with_weapon, moved, sergeants, 0, result);
                continue;
            }
            if (sergeants && models_with_weapon > sergeants) {
                resolve_weapon_attack_phased(attacker, defender, w, i, CombatType::SHOOTING,
                    static_cast<u8>(distance), false, static_cast<u8>(models_with_weapon - sergeants),
                    moved, volley.add());
                models_with_weapon = sergeants;
            }
            sergeant_attack_ = sergeants > 0;
            // Use phased weapon attack resolution
            resolve_weapon_attack_phased(
                attacker, defender, w, i,
                CombatType::SHOOTING, static_cast<u8>(distance),
                false,  // not charging
                models_with_weapon,
                moved, volley.add());
            sergeant_attack_ = false;
        }
        if (!crossing) {
            attacker.state->shooting_ap = 0;
            attacker.state->range_spell = 0;
        }
        if (!shared) apply_volley(attacker, defender, volley, result);

        result.target_destroyed = defender.is_destroyed();
        result.target_shaken = defender.is_shaken();
        result.target_routed = defender.is_routed();

        if (logger_) {
            logger_->on_shooting_end(true, result.wounds_dealt, result.models_killed, result.target_destroyed);
        }

        return result;
    }

    // Puts the wounds of a volley on the target: Deadly first.
    void apply_volley(UnitView attacker, UnitView defender, Volley& volley, CombatResult& result) {
        std::sort(volley.packets.begin(), volley.packets.begin()+volley.count, [](const auto& a, const auto& b) {
            return std::tie(a.deadly,a.bypass_regen,a.bypass_protected) >
                   std::tie(b.deadly,b.bypass_regen,b.bypass_protected);
        });
        for (size_t i=0; i<volley.count; ++i) {
            const auto& packet = volley.packets[i];
            if (!packet.wounds) continue;
            // Shooting wounds are applied after every weapon has rolled; point the
            // logger back at the attack they belong to so its row gets the outcome.
            if (logger_ && packet.logged) logger_->on_deferred_wounds_start(packet.log_slot);
            auto w = apply_wounds(defender, packet.wounds, packet.bypass_regen, packet.target,
                                  packet.deadly, false, packet.bypass_protected);
            result.wounds_dealt += w.wounds_dealt;
            result.models_killed += w.models_killed;
            if (logger_ && packet.logged)
                logger_->on_weapon_attack_end("", w.wounds_dealt, w.models_killed,
                                              attacker.total_wounds_remaining(), defender.total_wounds_remaining());
        }
    }

    // Check if a unit has any melee weapon with the Counter rule
    static bool has_unwieldy_weapon(const UnitView& unit) {
        for (u8 i = 0; i < unit.weapon_count(); ++i)
            if (unit.get_weapon(i).is_melee() && unit.get_weapon(i).has_rule(RuleId::Unwieldy)) return true;
        return false;
    }

    // Brace(X) of the living: enemies charging the unit roll X fewer Impact dice.
    static u8 brace_of(const UnitView& unit) {
        int most = unit.get_rule_value(RuleId::Brace);
        for (u8 i = 0; i < unit.weapon_count(); ++i) {
            const Weapon& w = unit.get_weapon(i);
            if (w.has_rule(RuleId::Brace) && unit.armed(i, unit.alive_count())) most = std::max(most, int(w.get_rule_value(RuleId::Brace)));
        }
        return static_cast<u8>(most);
    }

    static bool has_counter_weapon(const UnitView& unit) {
        for (u8 i = 0; i < unit.weapon_count(); ++i) {
            const Weapon& w = unit.get_weapon(i);
            if (w.is_melee() && w.has_rule(RuleId::Counter)) {
                return true;
            }
        }
        return false;
    }

    // Resolve melee using phase-based effect dispatch
    // weapon_filter: controls which weapons participate (for Counter ordering)
    // charge_distance: distance the attacker charged from (for Reinforced/Guardian rule)
    // steps: which AttackSteps to resolve, for a squad and its Hero that strike as one unit.
    // Impact and the once-per-game strikes belong to the first.
    // shared: collects the wounds, except of Takedown, for apply_volley.
    CombatResult resolve_melee_phased(UnitView attacker, UnitView defender, bool is_charging,
                                      u8 brace_dice = 0, WeaponFilter weapon_filter = WeaponFilter::ALL,
                                      u8 charge_distance = 0, bool impact_done = false,
                                      u8 steps = ALL_STEPS, Volley* shared = nullptr) {
        CombatResult result;

        u8 models_fighting = attacker.alive_count();
        if (models_fighting == 0) return result;
        const AttackScope one_attack(*attacker.state, *defender.state);

        // Impact(X) / Heavy Impact(X): when charging and not Fatigued, roll X dice per
        // model, each 2+ is one hit (AP 0 for Impact, AP 1 for Heavy Impact).
        // brace_dice: the defender's total Brace(X) reduction (0 if it is Fatigued).
        // It comes before either unit attacks: IMPACT_ONLY resolves it ahead of Counter, and
        // the strikes that follow are then called with impact_done.
        if (is_charging && !impact_done && (steps & TAKEDOWN_STEP) && !attacker.is_fatigued() && weapon_filter != WeaponFilter::UNWIELDY_ONLY) {
            for (const bool heavy : {false, true}) {
                const RuleId id = heavy ? RuleId::HeavyImpact : RuleId::Impact;
                if (!attacker.has_rule(id)) continue;
                const u32 per_model = attacker.get_rule_value(id);
                u32 impact_attacks = per_model * attacker.bearers(id);
                const u32 braced = std::min<u32>(impact_attacks, brace_dice);
                impact_attacks -= braced;
                brace_dice = static_cast<u8>(brace_dice - braced);
                if (!impact_attacks) continue;
                if (logger_) {
                    // Impact gets its own attack row in the logs.
                    logger_->on_weapon_attack_start(heavy ? "Heavy Impact" : "Impact", true, 0, 0,
                                                    static_cast<u8>(per_model), heavy ? 1 : 0, "");
                    logger_->on_attack_count(models_fighting, static_cast<u8>(per_model), impact_attacks);
                    logger_->on_rule_triggered(heavy ? "Heavy Impact" : "Impact", "bonus_attacks_on_charge", impact_attacks);
                    if (braced) logger_->on_rule_triggered("Brace", "reduced_impact_rolls", braced);
                    dice_.enable_roll_recording(true);
                }
                BATTLE_DICE_NOTE(dice_, attacker.state, heavy ? "Heavy Impact" : "Impact", "is a hit");
                u32 impact_hits = dice_.roll_d6_target(impact_attacks, 2);
                impact_hits -= parry(defender, impact_hits);
                if (logger_) {
                    std::vector<u8> rolls = dice_.take_recorded_rolls();
                    logger_->on_hit_rolls(2, 0, 2, rolls, impact_hits, 0);
                    logger_->on_hits_after_modifiers(impact_hits, 0, impact_hits);
                    dice_.enable_roll_recording(false);
                }
                auto end_impact_log = [&](u32 wounds, u8 killed) {
                    if (logger_) logger_->on_weapon_attack_end(heavy ? "Heavy Impact" : "Impact", wounds, killed,
                        attacker.total_wounds_remaining(), defender.total_wounds_remaining());
                };
                if (!impact_hits) { end_impact_log(0, 0); continue; }
                const u8 impact_ap = heavy ? 1 : 0;
                if (logger_) dice_.enable_roll_recording(true);
                AutomaticHits impact;
                impact.ap = impact_ap;
                impact.melee = true;
                impact.attacker = &attacker;
                const auto save = automatic_save(defender, impact);
                BATTLE_DICE_NOTE(dice_, defender.state, "", "blocks a hit");
                u32 impact_wounds = dice_.roll_defense_test(impact_hits, defender.defense(), save.ap, save.modifier, false);
                if (logger_) {
                    std::vector<u8> def_rolls = dice_.take_recorded_rolls();
                    u8 defense_target = static_cast<u8>(std::clamp(int(defender.defense()) + save.ap - save.modifier, 2, 6));
                    logger_->on_defense_rolls(defender.defense(), save.ap, defense_target, false,
                                              def_rolls, impact_hits - impact_wounds, impact_wounds, 0, {}, 0);
                    dice_.enable_roll_recording(false);
                }
                if (impact_wounds > 0) {
                    auto wound_result = apply_wounds(defender, impact_wounds, false);
                    result.wounds_dealt += wound_result.wounds_dealt;
                    result.models_killed += wound_result.models_killed;
                    result.self_destruct_hits += wound_result.self_destruct_hits;
                    end_impact_log(wound_result.wounds_dealt, wound_result.models_killed);
                } else {
                    end_impact_log(0, 0);
                }
            }
        }

        result.brace_left = brace_dice;
        if (weapon_filter == WeaponFilter::IMPACT_ONLY) {
            result.target_destroyed = defender.is_destroyed();
            return result;
        }

        if (logger_) {
            const char* charge_str = is_charging ? " (CHARGING)" : "";
            std::string msg = std::string("MELEE: ") + attacker.unit->name.c_str() +
                              " vs " + defender.unit->name.c_str() + charge_str;
        }

        // Destroyed by the Impact hits, which come before either unit attacks.
        if (is_charging && !impact_done && (steps & TAKEDOWN_STEP) && defender.is_out_of_action()) {
            result.target_destroyed = true;
            return result;
        }

        // The models with Counter strike first; for the others it isn't their turn yet.
        if (!defender.is_out_of_action() && (steps & TAKEDOWN_STEP) && weapon_filter != WeaponFilter::UNWIELDY_ONLY &&
            (weapon_filter != WeaponFilter::COUNTER_ONLY || has_counter_weapon(attacker)))
            special_strike(attacker,defender,false,result,charge_distance,is_charging);
        // Everything rolls against the unit as it stands after Takedown; casualties come off once.
        Volley own;
        Volley& volley = shared ? *shared : own;
        attack_log_seq_ = 0;
        if (logger_) logger_->on_strike_start();
        for (const u8 step : {TAKEDOWN_STEP, DEADLY_STEP, LAST_STEP})
        for (u8 i = 0; i < attacker.weapon_count() && (steps & step); ++i) {
            const Weapon& w = attacker.get_weapon(i);
            // The unit attacks with everything at once: when some weapons finish the enemy,
            // the Hazardous ones have still been used.
            const bool too_late = defender.is_out_of_action();
            if (too_late && !w.has_rule(RuleId::Hazardous)) continue;
            if (!w.is_melee() || step_of(w) != step || w.has_rule(RuleId::CrossingStrike)) continue;

            // Apply weapon filter for Counter ordering
            bool has_counter = w.has_rule(RuleId::Counter);
            if (weapon_filter == WeaponFilter::COUNTER_ONLY && !has_counter) continue;
            if (weapon_filter == WeaponFilter::SKIP_COUNTER && has_counter) continue;
            const bool unwieldy = w.has_rule(RuleId::Unwieldy);
            if (weapon_filter == WeaponFilter::SKIP_UNWIELDY && unwieldy) continue;
            if (weapon_filter == WeaponFilter::UNWIELDY_ONLY && !unwieldy) continue;
            if (!w.count) continue;

            // Limited: skip if already used
            if (w.has_rule(RuleId::Limited)) {
                if (attacker.is_limited_weapon_used(i)) {
                    if (logger_) logger_->on_rule_triggered("Limited", "weapon_already_used", i);
                    continue;
                }
                attacker.mark_limited_weapon_used(i);
                if (logger_) logger_->on_rule_triggered("Limited", "using_one_time_weapon", i);
            }

            u8 models_with_weapon = attacker.armed(i, models_fighting);
            if (models_with_weapon == 0) continue;
            if (too_late) {
                hazard_only(attacker, w, i, models_with_weapon);
                continue;
            }

            // Sergeant: that model's attacks with this profile get AP(+1).
            const u8 sergeants = std::min(models_with_weapon, sergeants_with(attacker, i));
            const u8 slayers = attacker.unit->some_models_only(RuleId::MeleeSlayer) ?
                std::min(models_with_weapon, attacker.armed(i, attacker.bearers(RuleId::MeleeSlayer))) : u8(0);
            if (step == TAKEDOWN_STEP) {
                resolve_takedown(attacker, defender, w, i, CombatType::MELEE, charge_distance,
                                 is_charging, models_with_weapon, false, sergeants, slayers, result);
                continue;
            }
            const u8 special = slayers ? slayers : sergeants;
            if (special && models_with_weapon > special) {
                resolve_weapon_attack_phased(attacker, defender, w, i, CombatType::MELEE,
                    charge_distance, is_charging, static_cast<u8>(models_with_weapon - special), false, volley.add());
                models_with_weapon = special;
            }
            sergeant_attack_ = sergeants && !slayers;
            slayer_attack_ = slayers > 0;
            // Use phased weapon attack resolution
            // For charging attacks, use charge_distance for rules like Reinforced/Guardian
            resolve_weapon_attack_phased(
                attacker, defender, w, i,
                CombatType::MELEE, charge_distance,
                is_charging,
                models_with_weapon, false, volley.add()
            );
            sergeant_attack_ = slayer_attack_ = false;
        }
        if (!shared) apply_volley(attacker, defender, volley, result);

        result.target_destroyed = defender.is_destroyed();
        result.target_shaken = defender.is_shaken();
        result.target_routed = defender.is_routed();

        return result;
    }

    static u32 wounds_left(UnitView unit) {
        u32 left = 0;
        for (u8 i = 0; i < unit.unit->model_count; ++i) if (unit.model_is_alive(i)) left += unit.model_remaining_wounds(i);
        return left;
    }

    // Apply wounds to a unit with proper wound allocation
    // deadly_value: each unsaved wound deals this much damage (no carry-over between models)
    // Knightborn blocks on 2+ against spells and 6+ otherwise.
    WoundResult apply_wounds(UnitView unit, u32 wounds, bool bypass_regeneration = false, i8 takedown_target = -1, u8 deadly_value = 1, bool from_spell = false, bool bypass_protected = false) {
        WoundResult result;

        if (unit.is_out_of_action()) return result;
        if (!wounds) return result;
        const AttackScope one_use(*unit.state, *unit.state);   // one-use effects cover all of these wounds
        // Deadly multiplies a wound before the target rolls to ignore wounds ("takes wounds"),
        // so every multiplied wound gets its own roll. A Deadly wound stays on one model.
        const bool feat = unit.has_rule(RuleId::ProtectionFeat) && !unit.state->resources.protection_used && !(unit.state->table.save_feats && 5 * wounds * deadly_value < wounds_left(unit));
        if (feat) unit.state->resources.protection_spent = true;   // it lasts for the whole attack
        const bool protect = !bypass_protected && unit.has_rule_with_modifiers(RuleId::Protected);
        const bool regen = !bypass_regeneration && unit.has_rule_with_modifiers(RuleId::Regeneration);
        const bool resist = unit.has_rule_with_modifiers(RuleId::Resistance);
        const bool plague = unit.has_rule(RuleId::Plaguebound);
        const bool knightborn = unit.has_rule(RuleId::Knightborn) && (from_spell || !unit.state->activated || !unit.state->moved);
        const bool knight = knightborn || (unit.has_rule(RuleId::Knightborn) &&
            (unit.has_rule(RuleId::EnhancedKnightborn) || unit.modifiers().use(RuleId::EnhancedKnightborn))) ||
            unit.has_rule_with_modifiers(RuleId::SpellResistance);
        const bool ignores = feat || protect || regen || resist || plague || knight;
        const u8 plague_target = plague && (unit.has_rule(RuleId::EnhancedPlaguebound) ||
            unit.modifiers().has_rule(RuleId::EnhancedPlaguebound)) ? 5 : 6;
        // Dice are recorded for the logger only.
        std::vector<u8> plague_rolls, regen_rolls, other_rolls;  // other: Protected, Resistance (6+)
        u32 feat_dice = 0, feat_ignored = 0, knight_blocked = 0;
#ifdef BATTLE_OUTSIDE_DICE
        // For a person at the table: which of the wounds a die is for, of how many.
        u32 wound_dice = 0;
        const u32 all_wound_dice = feat ? 0 : wounds * std::max<u32>(1, deadly_value);
#endif
        auto not_ignored = [&](u32 taken) -> u32 {
            const u32 all = taken;
            if (feat) {
                BATTLE_DICE_NOTE(dice_, unit.state, "Protection Feat", "ignores a wound");
                feat_dice += taken;
                const u32 saved = dice_.roll_d6_target(taken,5);
                feat_ignored += saved;
                taken -= saved;
            }
            if (protect || regen || resist || plague) {
                u32 through = 0;
                for (u32 i = 0; i < taken; ++i) {
#ifdef BATTLE_OUTSIDE_DICE
                    if (all_wound_dice) ++wound_dice;
#endif
                    auto prevent = [&](RuleId id, u8 target) {
                        BATTLE_DICE_NOTE(dice_, unit.state, id == RuleId::Regeneration ? "Regeneration" : id == RuleId::Protected ? "Protected" : "Resistance",
                                         "ignores the wound", target, nullptr, wound_dice, all_wound_dice);
                        unit.modifiers().use(id);
                        if (id == RuleId::Regeneration) unit.state->single_use_events |= USE_REGENERATE;
                        const u8 roll = dice_.roll_d6();
                        if (logger_) (id == RuleId::Regeneration ? regen_rolls : other_rolls).push_back(roll);
                        return roll >= target;
                    };
                    if (plague) {
                        unit.modifiers().use(RuleId::EnhancedPlaguebound);
                        unit.state->single_use_events |= USE_SELF_REPAIR;
                        BATTLE_DICE_NOTE(dice_, unit.state, "Plaguebound", "ignores the wound", plague_target, nullptr, wound_dice, all_wound_dice);
                        const u8 roll = dice_.roll_d6();
                        if (logger_) plague_rolls.push_back(roll);
                        if (roll >= plague_target) continue;
                        BATTLE_DICE_NOTE(dice_, unit.state, "Self-Repair", "ignores the wound", 6, nullptr, wound_dice, all_wound_dice);
                        if (unit.unit->copies(RuleId::Plaguebound) > 1 && dice_.roll_d6() >= 6) continue;   // Self-Repair, too
                    }
                    if (protect && prevent(RuleId::Protected,6)) continue;
                    if (regen && prevent(RuleId::Regeneration,5)) continue;
                    if (resist && prevent(RuleId::Resistance,6)) continue;
                    ++through;
                }
                taken = through;
            }
            if (taken && knight) {
                if (!unit.has_rule(RuleId::SpellResistance)) unit.modifiers().use(RuleId::SpellResistance);
                BATTLE_DICE_NOTE(dice_, unit.state, unit.has_rule(RuleId::Knightborn) ? "Knightborn" : "Spell Resistance", "ignores a wound");
                const u32 left = dice_.roll_regeneration(taken, from_spell ? 2 : 6);
                knight_blocked += taken - left;
                taken = left;
            }
            if (unit.has_rule(RuleId::RegenerativeStrength))
                unit.state->ignored = static_cast<u8>(std::min<u32>(255, unit.state->ignored + all - taken));
            return taken;
        };
        std::array<u16, 256> deadly_damage;     // per unsaved Deadly wound, what wasn't ignored
        const bool rolled_deadly = ignores && deadly_value > 1;
        if (rolled_deadly) {
            // Only wounds that can still find a model matter.
            wounds = std::min<u32>(wounds, deadly_damage.size());
            for (u32 w = 0; w < wounds; ++w) deadly_damage[w] = static_cast<u16>(not_ignored(deadly_value));
        } else if (ignores) {
            wounds = not_ignored(wounds);
        }
        auto damage_of = [&](u32 w) -> u32 { return rolled_deadly ? deadly_damage[w] : deadly_value; };
        if (logger_) {
            if (feat) {
                logger_->on_rule_triggered("Protection Feat", "wounds", feat_dice);
                logger_->on_rule_triggered("Protection Feat", "ignored_on_5", feat_ignored);
            }
            auto report = [&](const std::vector<u8>& rolls, u8 target) {
                if (rolls.empty()) return;
                u32 saved = 0;
                for (u8 r : rolls) saved += r >= target;
                logger_->on_regeneration(static_cast<u32>(rolls.size()), target, rolls, saved,
                                         static_cast<u32>(rolls.size()) - saved, false, "");
            };
            report(plague_rolls, plague_target);
            report(other_rolls, 6);
            report(regen_rolls, 5);
            if (knight)
                logger_->on_rule_triggered("Knightborn", from_spell ? "blocked_spell_wounds" : "blocked_wounds", knight_blocked);
        }

        // A selected model cannot spill damage onto the rest of the unit.
        if (takedown_target >= 0 && !unit.model_is_alive(takedown_target)) return result;
        if (takedown_target >= 0 && unit.model_is_alive(static_cast<u8>(takedown_target))) {
            u8 model_idx = static_cast<u8>(takedown_target);
            u8 wounds_to_kill = unit.model_remaining_wounds(model_idx);
            u32 damage = 0;
            for (u32 w = 0; w < wounds && damage < wounds_to_kill; ++w) damage += damage_of(w);
            u8 wounds_applied = static_cast<u8>(std::min(damage, static_cast<u32>(wounds_to_kill)));

            result.wounds_dealt = wounds_applied;
            for (u8 w = 0; w < wounds_applied; ++w) {
                if (unit.apply_wound_to_model(model_idx)) {
                    result.models_killed++;
                    // SelfDestruct: when model dies, queue hits for attacker
                    if (unit.has_rule(RuleId::SelfDestruct)) {
                        u8 destruct_value = unit.get_rule_value(RuleId::SelfDestruct);
                        result.self_destruct_hits += destruct_value;
                        if (logger_) logger_->on_rule_triggered("SelfDestruct", "queued_hits_for_attacker", destruct_value);
                    }
                    break;
                }
            }
            return result;
        }

        // Get wound allocation order (normal allocation)
        std::array<u8, MAX_MODELS_PER_UNIT> order;
        u8 order_count = 0;
        unit.get_wound_allocation_order(order, order_count);

        // Deadly(X): each wound deals X damage, but doesn't carry over between models
        if (deadly_value > 1) {
            if (logger_) logger_->on_rule_triggered("Deadly", "damage_per_wound", deadly_value);

            u8 order_idx = 0;
            for (u32 w = 0; w < wounds && order_idx < order_count; ++w) {
                // Find next alive model
                while (order_idx < order_count && !unit.model_is_alive(order[order_idx])) {
                    order_idx++;
                }
                if (order_idx >= order_count) break;

                u8 model_idx = order[order_idx];
                u8 model_wounds_remaining = unit.model_remaining_wounds(model_idx);

                // Apply up to deadly_value wounds to this model (capped at what kills it)
                u8 damage_to_apply = static_cast<u8>(std::min<u32>(damage_of(w), model_wounds_remaining));
                result.wounds_dealt += damage_to_apply;

                for (u8 d = 0; d < damage_to_apply; ++d) {
                    if (unit.apply_wound_to_model(model_idx)) {
                        result.models_killed++;
                        if (unit.has_rule(RuleId::SelfDestruct)) {
                            u8 destruct_value = unit.get_rule_value(RuleId::SelfDestruct);
                            result.self_destruct_hits += destruct_value;
                            if (logger_) logger_->on_rule_triggered("SelfDestruct", "queued_hits_for_attacker", destruct_value);
                        }
                        order_idx++;  // Move to next model for next wound
                        break;
                    }
                }
                // Note: excess damage from Deadly is lost (doesn't carry over)
            }
            return result;
        }

        // Normal wound allocation (no Deadly)
        u32 remaining_wounds = wounds;

        for (u8 i = 0; i < order_count && remaining_wounds > 0; ++i) {
            u8 model_idx = order[i];
            if (!unit.model_is_alive(model_idx)) continue;

            u8 wounds_to_kill = unit.model_remaining_wounds(model_idx);
            u8 wounds_applied = static_cast<u8>(std::min(remaining_wounds, static_cast<u32>(wounds_to_kill)));

            for (u8 w = 0; w < wounds_applied; ++w) {
                if (unit.apply_wound_to_model(model_idx)) {
                    result.models_killed++;
                    if (unit.has_rule(RuleId::SelfDestruct)) {
                        u8 destruct_value = unit.get_rule_value(RuleId::SelfDestruct);
                        result.self_destruct_hits += destruct_value;
                        if (logger_) logger_->on_rule_triggered("SelfDestruct", "queued_hits_for_attacker", destruct_value);
                    }
                    break;
                }
            }
            result.wounds_dealt += wounds_applied;
            remaining_wounds -= wounds_applied;
        }

        return result;
    }

    // Morale check
    bool check_morale(UnitView unit, bool is_from_melee = false, u32 melee_wounds_taken = 0, u32 melee_wounds_dealt = 0, bool is_unit_a = true) {
        if (unit.is_out_of_action()) return true;
        // Check if morale test is needed
        bool needs_test = false;
        const char* trigger_reason = "";

        // At half strength. Scourge phantom wounds from shooting count toward this check.
        u16 phantom = is_from_melee ? 0 : unit.state->scourge;
        unit.state->scourge = 0;
        bool half = unit.is_at_half_strength();
        if (!half && phantom) {        // would it be at half if those had been real wounds?
            std::array<u8, MAX_MODELS_PER_UNIT> order;
            u8 count = 0;
            unit.get_wound_allocation_order(order, count);
            int models = count, left = phantom;
            for (u8 i = 0; i < count && left >= unit.model_remaining_wounds(order[i]); ++i) {
                left -= unit.model_remaining_wounds(order[i]);
                --models;
            }
            half = unit.model_count() > 1 ? 2 * models <= unit.model_count()
                : 2 * (int(unit.total_wounds_remaining()) - int(phantom)) <= int(unit.unit->models[0].tough);
        }
        if (half && !unit.is_shaken() && !unit.is_routed()) {
            needs_test = true;
            trigger_reason = "half_strength";
        }

        // Lost melee - caller already determined this unit lost (including Fear adjustment)
        if (is_from_melee) {
            needs_test = true;
            trigger_reason = "lost_melee";
        }

        if (!needs_test) return true;

        UnitStatus old_status = unit.state->status;

        if (logger_) {
            logger_->on_morale_check_start(is_unit_a, unit.unit->name.c_str(), trigger_reason,
                                           unit.alive_count(), unit.unit->model_count,
                                           static_cast<u16>(melee_wounds_taken), static_cast<u16>(melee_wounds_dealt));
        }

        const bool passed = roll_morale_test(unit, dice_, logger_, !is_from_melee && !unit.state->shot);
        if (passed) {
            if (logger_) logger_->on_morale_check_end(true, old_status, old_status, "passed");
            return true;
        }

        // Failed morale
        unit.state->single_use_events |= USE_MORALE_FAIL;
        UnitStatus new_status = old_status;
        const char* result_desc = "";

        // No Retreat: a failure that would leave the unit Shaken or Routed counts as passed,
        // for one die per wound left; each 1-3 is a wound that nothing can ignore.
        const bool worse = !unit.is_shaken() || (is_from_melee && unit.is_at_half_strength());
        if (unit.has_rule(RuleId::NoRetreat) && worse) {
            const u32 dice = unit.total_wounds_remaining();
            BATTLE_DICE_NOTE(dice_, unit.state, "No Retreat", "avoids a wound");
            u32 taken = dice - dice_.roll_d6_target(dice, 4);
            std::array<u8, MAX_MODELS_PER_UNIT> order;
            u8 count = 0;
            unit.get_wound_allocation_order(order, count);
            for (u8 i = 0; i < count; ++i)
                for (; taken && unit.model_is_alive(order[i]); --taken) unit.apply_wound_to_model(order[i]);
            result_desc = "no_retreat_wounds_taken";
            if (logger_) logger_->on_morale_check_end(true, old_status, old_status, result_desc);
            return true;
        } else if (is_from_melee) {
            if (unit.is_at_half_strength()) {
                unit.rout();
                new_status = UnitStatus::Routed;
                result_desc = "routed_at_half_strength";
            } else {
                unit.become_shaken();
                new_status = UnitStatus::Shaken;
                result_desc = "shaken_from_melee";
            }
        } else {
            unit.become_shaken();
            new_status = UnitStatus::Shaken;
            result_desc = "shaken_from_shooting";
        }

        if (logger_) {
            logger_->on_morale_check_end(false, old_status, new_status, result_desc);
            logger_->on_status_changed(is_unit_a, old_status, new_status, result_desc);
        }

        return false;
    }

    // ==============================================================================
    // Comparison Helper - For A/B Testing
    // ==============================================================================

    // Compare registry-based result with expected values from old implementation
    struct ComparisonResult {
        bool match = true;
        i8 expected_modifier = 0;
        i8 actual_modifier = 0;
        u8 expected_quality = 0;
        u8 actual_quality = 0;
        const char* mismatch_reason = nullptr;
    };

    ComparisonResult compare_hit_modifiers(
        const HitModifierResult& registry_result,
        i8 old_hit_modifier,
        u8 old_quality
    ) {
        ComparisonResult cmp;
        cmp.expected_modifier = old_hit_modifier;
        cmp.actual_modifier = registry_result.hit_modifier;
        cmp.expected_quality = old_quality;
        cmp.actual_quality = registry_result.quality_override > 0 ?
                             registry_result.quality_override : old_quality;

        if (cmp.expected_modifier != cmp.actual_modifier) {
            cmp.match = false;
            cmp.mismatch_reason = "hit_modifier_mismatch";
        } else if (cmp.expected_quality != cmp.actual_quality) {
            cmp.match = false;
            cmp.mismatch_reason = "quality_mismatch";
        }

        return cmp;
    }

private:
    const RuleRegistry& registry_;
    DiceRoller& dice_;
    MatchLogger* logger_;
    std::vector<ApplicableRule> phase_rules_;  // reused by apply_all_phase_effects
    bool sergeant_attack_ = false;  // Resolving the Sergeant model's share of a profile
    bool slayer_attack_ = false;    // Resolving the share of the models with Melee Slayer, if only some have it
    u8 fixed_quality_ = 0;          // "at Quality 2+", 0 for the unit's own
    u32 attack_log_seq_ = 0;        // Attacks logged so far in the current shooting (logging only)
};

// ==============================================================================
// A/B Test Helper Functions - DEPRECATED
// ==============================================================================
// These functions were used during migration (Phases 3-5) to validate that
// the registry-based implementation produces identical results to the old
// hardcoded implementation. Migration is now complete (Phase 8).
//
// These functions are kept for reference and potential debugging but should
// not be used in production code.
// ==============================================================================

// Compute old-style hit modifier (for comparison)
// DEPRECATED: Use apply_hit_modifiers() instead
inline i8 compute_hit_modifier_old_style(
    const Unit& attacker,
    const Unit& defender,
    const Weapon& weapon,
    CombatType combat_type,
    u8 distance,
    bool is_charge
) {
    i8 hit_modifier = 0;

    if (combat_type == CombatType::SHOOTING) {
        // Stealth: -1 to hit from >9"
        if (defender.has_rule(RuleId::Stealth) && distance > 9) {
            hit_modifier -= 1;
        }

        // RangedShrouding: -1 to be hit when shot
        if (defender.has_rule(RuleId::RangedShrouding)) {
            hit_modifier -= 1;
        }

        // Precise: +1 to hit (weapon rule)
        if (weapon.has_rule(RuleId::Precise)) {
            hit_modifier += 1;
        }

        // GoodShot: +1 to hit when shooting (unit rule)
        if (attacker.has_rule(RuleId::GoodShot)) {
            hit_modifier += 1;
        }

        // BadShot: -1 to hit when shooting (unit rule)
        if (attacker.has_rule(RuleId::BadShot)) {
            hit_modifier -= 1;
        }

    } else {
        // Melee

        // Precise: +1 to hit (weapon rule)
        if (weapon.has_rule(RuleId::Precise)) {
            hit_modifier += 1;
        }

        // MeleeEvasion: -1 to be hit in melee (defender rule)
        if (defender.has_rule(RuleId::MeleeEvasion)) {
            hit_modifier -= 1;
        }

        // MeleeShrouding: -1 to be hit in melee (defender rule)
        if (defender.has_rule(RuleId::MeleeShrouding)) {
            hit_modifier -= 1;
        }

    }

    return hit_modifier;
}

// Compute old-style quality (for comparison)
inline u8 compute_quality_old_style(const Unit& attacker, const Weapon& weapon) {
    u8 quality = attacker.quality;

    // Reliable: Quality becomes 2+
    if (weapon.has_rule(RuleId::Reliable)) {
        quality = 2;
    }

    return quality;
}

// ==============================================================================
// A/B Test Helper Functions for Phase 4 Sub-Phases
// ==============================================================================

// Compute old-style hit separation (for comparison)
inline HitSeparationResult compute_hit_separation_old_style(
    const Unit& attacker,
    const Unit& defender,
    const Weapon& weapon,
    u32 total_hits,
    u32 natural_sixes
) {
    (void)attacker;
    (void)defender;

    HitSeparationResult result;
    result.normal_hits = total_hits;

    if (weapon.has_rule(RuleId::Rending)) {
        result.has_rending = true;
        result.rending_hits = natural_sixes;
        result.normal_hits = total_hits - natural_sixes;
    }

    if (weapon.has_rule(RuleId::Rupture)) {
        result.has_rupture = true;
        result.rupture_hits = natural_sixes;
    }

    return result;
}

// Compute old-style hit bonuses (for comparison)
inline HitBonusesResult compute_hit_bonuses_old_style(
    const Unit& attacker,
    const Unit& defender,
    const Weapon& weapon,
    CombatType combat_type,
    u8 distance,
    bool is_charge,
    u32 current_hits,
    u32 natural_sixes,
    u8 quality,
    i8 hit_modifier,
    DiceRoller& dice
) {
    (void)defender;

    HitBonusesResult result;
    result.total_hits = current_hits;

    // Relentless: extra hits on 6s when shooting >9"
    if (attacker.has_rule(RuleId::Relentless) &&
        combat_type == CombatType::SHOOTING && distance > 9) {
        result.bonus_hits += natural_sixes;
    }

    // Surge: extra hits on 6s (weapon rule)
    if (weapon.has_rule(RuleId::Surge)) {
        result.bonus_hits += natural_sixes;
    }

    // PointBlankSurge: extra hits on 6s at close range
    if (attacker.has_rule(RuleId::PointBlankSurge) &&
        combat_type == CombatType::SHOOTING && distance <= 9) {
        result.bonus_hits += natural_sixes;
    }

    // Furious: extra hits on 6s when charging (melee only)
    if (attacker.has_rule(RuleId::Furious) &&
        combat_type == CombatType::MELEE && is_charge) {
        result.bonus_hits += natural_sixes;
    }

    // PredatorFighter: recursive extra attacks on 6s (melee only)
    if (attacker.has_rule(RuleId::PredatorFighter) &&
        combat_type == CombatType::MELEE && natural_sixes > 0) {
        u32 total_bonus = 0;
        u32 current_sixes = natural_sixes;

        while (current_sixes > 0) {
            auto bonus_result = dice.roll_quality_test(current_sixes, quality, hit_modifier);
            total_bonus += bonus_result.hits;
            current_sixes = bonus_result.sixes;
        }
        result.bonus_hits += total_bonus;
    }

    result.total_hits = current_hits + result.bonus_hits;
    return result;
}

// Compute old-style hit multiplication (for comparison)
inline HitMultiplicationResult compute_hit_multiplication_old_style(
    const Unit& defender,
    const Weapon& weapon,
    u32 total_hits,
    u32 rending_hits,
    u32 rupture_hits,
    bool has_takedown
) {
    HitMultiplicationResult result;
    result.total_hits = total_hits;
    result.rending_hits = rending_hits;
    result.rupture_hits = rupture_hits;
    result.multiplier_used = 1;

    u8 blast_value = weapon.get_rule_value(RuleId::Blast);
    if (blast_value > 0) {
        u8 max_multiplier = has_takedown ? u8(1) : defender.alive_count;
        u8 multiplier = std::min(blast_value, max_multiplier);

        result.total_hits *= multiplier;
        result.rending_hits *= multiplier;
        result.rupture_hits *= multiplier;
        result.multiplier_used = multiplier;
    }

    return result;
}

// ==============================================================================
// A/B Test Mode Flag - DEPRECATED
// ==============================================================================
// A/B testing was used during migration (Phases 3-5) to validate correctness.
// Migration is now complete (Phase 8). These flags are disabled by default.
// Enable only if debugging migration-related issues.

inline constexpr bool AB_TEST_HIT_MODIFIERS = false;
inline constexpr bool AB_TEST_HIT_SEPARATION = false;
inline constexpr bool AB_TEST_HIT_BONUSES = false;
inline constexpr bool AB_TEST_HIT_MULTIPLICATION = false;

} // namespace battle
