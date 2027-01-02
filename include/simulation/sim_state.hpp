#pragma once

#include "core/types.hpp"
#include "core/unit.hpp"
#include "core/modifiers.hpp"
#include "core/spell.hpp"
#include <algorithm>
#include <array>

namespace battle {

// ==============================================================================
// Lightweight Simulation State - Tracks only mutable data during combat
// ==============================================================================

// Per-model mutable state (2 bytes instead of 64+ bytes)
struct ModelSimState {
    u8 wounds_taken = 0;
    ModelState state = ModelState::Healthy;

    void reset() {
        wounds_taken = 0;
        state = ModelState::Healthy;
    }

    bool is_alive() const { return state != ModelState::Dead; }
    bool is_dead() const { return state == ModelState::Dead; }
};

struct Unit;

// What a unit's place on a real table changes. Only the full army games
// (army/army_battle.hpp) set this; the duels have no table and leave it as it is.
struct TableState {
    bool on = false;            // full game: Shaken units always fail morale
    bool aircraft = false;      // -12" range and -1 to hit for weapons aimed at it
    bool far_target = false;    // attacking something other than the closest valid target
    bool in_cover = false;      // +1 Defense when shot at
    bool near_terrain = false;  // most models within 1" of terrain (Demolish and the Grounded rules)
    bool grounded_defense = false, grounded_evasion = false;
    bool save_feats = false;    // Protection Feat waits for wounds that matter
    bool weaker = false;        // Defense Debuff, for hits that no attacker makes
    u8 morale_bonus = 0;        // Bravery Buff on a unit with Bravery
    u64 out_of_reach = 0;       // models that Takedown can't pick now, a bit each
    u8 morale_quality = 0;      // a Hero's Quality used for morale, 0 for the unit's own
    u32 ignores_cover = 0;      // bit per weapon index
    u8 heroes = 0;              // joined Heroes among the living, who use their unit's Defense
    std::array<const Unit*, 2> picked{};   // the squad and its joined Hero on their own, for attacks on one picked model
    bool counted = false;       // in_reach is set: models with a target in range and sight, by weapon index
    std::array<u8, MAX_WEAPONS_PER_MODEL * 2> in_reach{};
    u8 first = 0, crew = 0;     // models the attacking part started with (a joined Hero is its own part)
};

// Per-unit mutable state (~70 bytes instead of ~3KB)
struct UnitSimState {
    std::array<ModelSimState, MAX_MODELS_PER_UNIT> models{};
    UnitStatus status = UnitStatus::Normal;
    u8 alive_count = 0;
    bool is_fatigued = false;
    bool pending_morale = false;
    bool shot = false;          // took wounds from shooting in this activation
    bool activated = false;
    bool moved = false;         // in its latest activation
    bool moved_before = false;  // earlier in the round, or outside its own activation
    bool extra_used = false, redeployed = false, takedown_used = false, first_activation = true;
    bool escaped = false, controlled = false, ravaged = false;
    u8 growth = 0, accumulator = 0, ignored = 0, frenzy = 0;
    bool shot_used = false, strength_used = false;

    bool cast_window = false, group_caster = false, push_pending = false;
    i8 speed_spell = 0, shooting_ap = 0;
    u16 scourge = 0;  // Scourge phantom wounds from the current attack sequence
    struct FactionResources {
        bool protection_used = false, precision_used = false, piercing_used = false, speed_feat_used = false;
        bool precision_target = false, piercing_target = false;
        u8 precision_tags = 0, piercing_tags = 0, precision_spots = 0, piercing_spots = 0;
        u8 kills = 0, vengeance = 0;
        // Tokens removed for the attack being resolved; they help all of its weapons.
        bool precision_tag_spent = false, piercing_tag_spent = false;
        bool precision_spots_spent = false, piercing_spots_spent = false;
        bool protection_spent = false;
        bool borrowed = false;    // full game: the tokens are the target's, see ArmyBattle::attack
        void remove_spent() {
            protection_used |= protection_spent;
            protection_spent = false;
            precision_tags = static_cast<u8>(precision_tags - precision_tag_spent);
            piercing_tags = static_cast<u8>(piercing_tags - piercing_tag_spent);
            if (precision_spots_spent) precision_spots = 0;
            if (piercing_spots_spent) piercing_spots = 0;
            precision_tag_spent = piercing_tag_spent = precision_spots_spent = piercing_spots_spent = false;
        }
    } resources;
    bool dashed = false, ambushed = false;
    u8 advance_spell = 0, rush_spell = 0, range_spell = 0;
    bool defense_penalty = false;
    u8 morale_penalty = 0;      // a bit for each effect that gives -1: 1 Morale Debuff, 2 a spell
    bool defense_penalty_spent = false;
    // Rolled or picked once for a whole attack, see end_attack.
    enum class Unpredictable : u8 { Unrolled, Piercing, Precise } unpredictable = Unpredictable::Unrolled;
    enum class Versatile : u8 { Unpicked, HarderToHit, BetterDefense } versatile = Versatile::Unpicked;
    i16 parry_dice = -1;        // Parry dice left against this attack, -1 before its first hits
    void forget_attack() {
        unpredictable = Unpredictable::Unrolled;
        versatile = Versatile::Unpicked;
        parry_dice = -1;
    }
    bool choose_ap = false, instinct = false;
    u32 single_use_events = 0;  // SingleUseEvent bits raised by the resolver since the last check
    u32 limited_weapons_used = 0;  // Bitmask of Limited weapons already used this game
    std::array<u8, MAX_WEAPONS_PER_MODEL * 2> weapons_lost{};  // copies lost with the models their Hazardous rule killed
    std::array<u8, 2> gunners_lost{};   // and those models, of a squad and of the Hero in it
    const void* speed_from = nullptr;   // the spell last added to speed_spell
    TableState table;

    // Spell casting state (Caster(X) rule)
    u8 spell_tokens = 0;           // Current spell tokens available
    u8 caster_value = 0;           // X from Caster(X) - tokens gained per round
    u8 spells_attempted = 0;       // Bitmask of spell indices attempted this round (max 8)

    // Once-per-activation abilities
    bool breath_attack_used = false;  // Breath Attack used this activation

    // Active modifiers from auras, buffs, faction rules
    UnitModifiers modifiers;

    void init_from(const Unit& unit) {
        alive_count = unit.model_count;
        status = UnitStatus::Normal;
        is_fatigued = false;
        pending_morale = shot = activated = moved = moved_before = false;
        ambushed = dashed = escaped = controlled = ravaged = strength_used = choose_ap = instinct = false;
        limited_weapons_used = 0;
        extra_used = redeployed = takedown_used = false;
        first_activation = true;
        growth = accumulator = ignored = frenzy = 0;
        shot_used = cast_window = push_pending = defense_penalty = false;
        morale_penalty = 0;
        resources = {};
        defense_penalty_spent = false;
        forget_attack();
        weapons_lost = {};
        gunners_lost = {};
        speed_from = nullptr;
        shooting_ap = 0;
        single_use_events = 0;
        scourge = 0;
        speed_spell = advance_spell = rush_spell = range_spell = 0;
        group_caster = unit.has_rule(RuleId::CasterGroup);
        // Initialize spell casting state
        spell_tokens = 0;
        caster_value = unit.has_rule(RuleId::CasterGroup) ? unit.model_count : unit.get_rule_value(RuleId::Casting);  // Caster(X) value
        spells_attempted = 0;
        modifiers.clear();
        for (u8 i = 0; i < unit.model_count; ++i) {
            models[i].wounds_taken = 0;
            models[i].state = ModelState::Healthy;
        }
    }

    void reset(u8 model_count) {
        alive_count = model_count;
        status = UnitStatus::Normal;
        is_fatigued = false;
        pending_morale = shot = activated = moved = moved_before = false;
        ambushed = dashed = escaped = controlled = ravaged = strength_used = choose_ap = instinct = false;
        limited_weapons_used = 0;
        weapons_lost = {};
        gunners_lost = {};
        speed_from = nullptr;
        forget_attack();
        // Note: caster_value is preserved from init_from, tokens reset at round start
        spell_tokens = 0;
        spells_attempted = 0;
        modifiers.clear();
        for (u8 i = 0; i < model_count; ++i) {
            models[i].reset();
        }
    }

    // An attack with all weapons, by or against this unit. What it uses up lasts to its end.
    void begin_attack() {
        if (!modifiers.held()) forget_attack();
        modifiers.hold();
    }
    void end_attack() {
        if (!modifiers.release()) return;
        resources.remove_spent();
        forget_attack();
        if (defense_penalty_spent) defense_penalty = defense_penalty_spent = false;
    }

    // Check if a Limited weapon has been used
    bool is_limited_weapon_used(u8 weapon_idx) const {
        return (limited_weapons_used & (1u << weapon_idx)) != 0;
    }

    // Mark a Limited weapon as used
    void mark_limited_weapon_used(u8 weapon_idx) {
        limited_weapons_used |= (1u << weapon_idx);
    }

    // Spell token management
    bool is_caster() const { return caster_value > 0; }

    // Grant spell tokens at round start (capped at MAX_SPELL_TOKENS)
    void grant_spell_tokens() {
        if (caster_value > 0) {
            u8 new_tokens = spell_tokens + caster_value;
            spell_tokens = (new_tokens > MAX_SPELL_TOKENS) ? MAX_SPELL_TOKENS : new_tokens;
        }
    }

    // Check if a spell has been attempted this round
    bool is_spell_attempted(u8 spell_idx) const {
        return (spells_attempted & (1u << spell_idx)) != 0;
    }

    // Mark a spell as attempted
    void mark_spell_attempted(u8 spell_idx) {
        spells_attempted |= (1u << spell_idx);
    }

    // Spend spell tokens (returns true if successful)
    bool spend_spell_tokens(u8 amount) {
        if (spell_tokens >= amount) {
            spell_tokens -= amount;
            return true;
        }
        return false;
    }

    // Reset spell attempts at round start
    void reset_spell_attempts() {
        spells_attempted = 0;
    }

    // Apply wound to a specific model, returns true if model died
    bool apply_wound_to_model(u8 model_idx, u8 tough) {
        ModelSimState& m = models[model_idx];
        if (m.state == ModelState::Dead) return false;

        m.wounds_taken++;
        if (m.wounds_taken >= tough) {
            m.state = ModelState::Dead;
            alive_count--;
            if (group_caster) caster_value = alive_count;
            return true;
        }
        m.state = ModelState::Wounded;
        return false;
    }

    bool is_destroyed() const { return alive_count == 0; }
    bool is_shaken() const { return status == UnitStatus::Shaken; }
    bool is_routed() const { return status == UnitStatus::Routed; }
    bool is_out_of_action() const { return is_destroyed() || is_routed(); }

    void become_shaken() { status = UnitStatus::Shaken; }
    void rally() { if (status == UnitStatus::Shaken) status = UnitStatus::Normal; }
    void rout() { status = UnitStatus::Routed; }
    void reset_round_state() {
        modifiers.expire_modifiers(true,true);
        is_fatigued = false;
        pending_morale = shot = activated = moved = moved_before = false;
        ambushed = dashed = escaped = controlled = ravaged = strength_used = choose_ap = instinct = false;
        reset_spell_attempts();  // Spells can be attempted again each round
    }

    // Reset state at start of each activation
    void reset_activation_state() {
        cast_window = false;
        breath_attack_used = false;  // Can use Breath Attack again
        moved_before |= moved;
        moved = false;
    }

    // Breath Attack tracking
    bool is_breath_attack_used() const { return breath_attack_used; }
    void mark_breath_attack_used() { breath_attack_used = true; }
};

// Everything one unit does to another in one attack, however many calls resolve it.
struct AttackScope {
    UnitSimState &one, &other;
    AttackScope(UnitSimState& a, UnitSimState& b) : one(a), other(b) { one.begin_attack(); other.begin_attack(); }
    ~AttackScope() { one.end_attack(); other.end_attack(); }
    AttackScope(const AttackScope&) = delete;
    AttackScope& operator=(const AttackScope&) = delete;
};

// ==============================================================================
// Unit View - Combines const unit data with mutable sim state
// ==============================================================================

struct UnitView {
    const Unit* unit;      // Read-only unit data (weapons, rules, stats)
    UnitSimState* state;   // Mutable simulation state

    UnitView() : unit(nullptr), state(nullptr) {}
    UnitView(const Unit* u, UnitSimState* s) : unit(u), state(s) {}

    // Delegate read-only properties to unit
    u32 unit_id() const { return unit->unit_id; }
    u16 points_cost() const { return unit->points_cost; }
    u8 model_count() const { return unit->model_count; }
    u8 quality() const { return unit->quality; }
    u8 defense() const {
        const u8 alive = state->alive_count, heroes = state->table.heroes;
        return unit->defense_of(alive > heroes ? static_cast<u8>(alive - heroes) : alive);
    }
    u8 max_range() const { return unit->max_range; }
    // Effective max range includes Darkborn bonus (+3" when shooting)
    u8 effective_max_range() const {
        if (!unit->max_range) return 0;
        return unit->max_range + state->range_spell + (unit->has_rule(RuleId::Highborn) ?
            (unit->has_rule(RuleId::EnhancedHighborn) ? 8 : 4) : 0);
    }
    AIType ai_type() const { return unit->ai_type; }

    const Name& name() const { return unit->name; }
    const Weapon& get_weapon(u8 idx) const { return unit->get_weapon(idx); }
    u8 weapon_count() const { return unit->weapon_count; }

    bool has_rule(RuleId id) const { return unit->has_rule(id); }
    u8 get_rule_value(RuleId id) const { return unit->get_rule_value(id); }

    // How many copies of a weapon attack when `alive` models do. The rarest weapons are
    // on the models removed last, and nobody uses the weapons of the dead.
    u8 armed(u8 weapon, u8 alive) const {
        const Weapon& w = unit->weapons[weapon];
        if (state->table.counted) alive = std::min(alive, state->table.in_reach[weapon]);   // the best weapons were put where they can shoot
        const u8 crew = state->table.on ? state->table.crew : unit->model_count;
        const u8 gunners = state->gunners_lost[state->table.on && state->table.first];
        if (!gunners || !crew) return w.held(alive, crew);
        // A Hazardous gun killed its own bearer, so not the next in line: the others keep theirs.
        const int held = w.held(static_cast<u8>(std::min<int>(crew, alive + gunners)), crew) - state->weapons_lost[weapon];
        return static_cast<u8>(std::clamp(held, 0, (w.count + crew - 1) / crew * alive));
    }
    u8 bearers(RuleId id) const { return unit->bearers(id, state->alive_count); }
    // For rules of "a unit where most models have this rule".
    bool most_have(RuleId id) const { return unit->has_rule(id) && 2 * bearers(id) > state->alive_count; }

    // Delegate mutable state to sim state
    u8 alive_count() const { return state->alive_count; }
    bool is_destroyed() const { return state->is_destroyed(); }
    bool is_shaken() const { return state->is_shaken(); }
    bool is_routed() const { return state->is_routed(); }
    bool is_out_of_action() const { return state->is_out_of_action(); }
    bool is_fatigued() const { return state->is_fatigued; }
    void set_fatigued(bool val) { state->is_fatigued = val; }

    void become_shaken() { state->become_shaken(); }
    void rally() { state->rally(); }
    void rout() { state->rout(); }
    void reset_round_state() { state->reset_round_state(); }

    // Limited weapon tracking
    // An Assault weapon has a ranged and a melee profile, but it is one weapon.
    bool is_limited_weapon_used(u8 weapon_idx) const { return state->is_limited_weapon_used(unit->main_profile(weapon_idx)); }
    void mark_limited_weapon_used(u8 weapon_idx) { state->mark_limited_weapon_used(unit->main_profile(weapon_idx)); }

    // Spell token tracking (Caster(X) rule)
    bool is_caster() const { return state->is_caster(); }
    u8 spell_tokens() const { return state->spell_tokens; }
    u8 caster_value() const { return state->caster_value; }
    void grant_spell_tokens() { state->grant_spell_tokens(); }
    bool is_spell_attempted(u8 spell_idx) const { return state->is_spell_attempted(spell_idx); }
    void mark_spell_attempted(u8 spell_idx) { state->mark_spell_attempted(spell_idx); }
    bool spend_spell_tokens(u8 amount) { return state->spend_spell_tokens(amount); }
    void reset_spell_attempts() { state->reset_spell_attempts(); }

    // Breath Attack tracking
    bool is_breath_attack_used() const { return state->is_breath_attack_used(); }
    void mark_breath_attack_used() { state->mark_breath_attack_used(); }
    void reset_activation_state() { state->reset_activation_state(); }

    // Modifier access
    UnitModifiers& modifiers() { return state->modifiers; }
    const UnitModifiers& modifiers() const { return state->modifiers; }

    // Check if unit has a rule (including from modifiers)
    bool has_rule_with_modifiers(RuleId id) const {
        return unit->has_rule(id) || state->modifiers.has_rule(id);
    }

    // Get rule value (max of base and modifier)
    u8 get_rule_value_with_modifiers(RuleId id) const {
        u8 base_val = unit->get_rule_value(id);
        u8 mod_val = state->modifiers.get_rule_value(id);
        return std::max(base_val, mod_val);
    }

    // Get aggregated stat modifiers for current context
    StatModifiers get_stat_modifiers(bool is_melee, bool is_charging,
                                      bool is_being_charged, u8 distance) const {
        return state->modifiers.get_stat_modifiers(
            is_melee, is_charging, is_being_charged,
            is_shaken(), false, distance);
    }

    // Model access
    const Model& get_model(u8 idx) const { return unit->models[idx]; }
    ModelSimState& get_model_state(u8 idx) { return state->models[idx]; }
    const ModelSimState& get_model_state(u8 idx) const { return state->models[idx]; }

    bool model_is_alive(u8 idx) const { return state->models[idx].is_alive(); }
    u8 model_wounds_taken(u8 idx) const { return state->models[idx].wounds_taken; }
    u8 model_remaining_wounds(u8 idx) const {
        return unit->models[idx].tough - state->models[idx].wounds_taken;
    }

    // Apply wound to model
    bool apply_wound_to_model(u8 idx) {
        return state->apply_wound_to_model(idx, unit->models[idx].tough);
    }

    // Computed properties
    u16 total_wounds_remaining() const {
        u16 total = 0;
        for (u8 i = 0; i < unit->model_count; ++i) {
            if (state->models[i].is_alive()) {
                total += unit->models[i].tough - state->models[i].wounds_taken;
            }
        }
        return total;
    }

    bool above_half_for_decimate() const {
        return unit->model_count == 1 ? !is_at_half_strength() : 2*alive_count() > unit->model_count;
    }

    bool is_at_half_strength() const {
        if (unit->model_count > 1) return 2 * alive_count() <= unit->model_count;   // half of its models
        return total_wounds_remaining() * 2 <= unit->models[0].tough;               // or of its Tough
    }

    // Get wound allocation order (same logic as Unit but uses sim state)
    // Uses insertion sort for small groups instead of std::sort for better performance
    void get_wound_allocation_order(std::array<u8, MAX_MODELS_PER_UNIT>& order, u8& count) const {
        count = 0;

        // Phase 1: Non-tough, non-hero models (no sorting needed)
        for (u8 i = 0; i < unit->model_count; ++i) {
            const Model& m = unit->models[i];
            if (state->models[i].is_alive() && m.tough == 1 && !m.is_hero) {
                order[count++] = i;
            }
        }

        // Phase 2: Tough non-hero models (most wounded first)
        // Use insertion sort for small groups (typically 0-3 elements)
        u8 tough_start = count;
        for (u8 i = 0; i < unit->model_count; ++i) {
            const Model& m = unit->models[i];
            if (state->models[i].is_alive() && m.tough > 1 && !m.is_hero) {
                // Insert in sorted order (descending by wounds_taken)
                u8 j = count;
                while (j > tough_start && state->models[order[j-1]].wounds_taken < state->models[i].wounds_taken) {
                    order[j] = order[j-1];
                    --j;
                }
                order[j] = i;
                ++count;
            }
        }

        // Phase 3: Heroes (most wounded first)
        // Use insertion sort for small groups (typically 1-2 elements)
        u8 hero_start = count;
        for (u8 i = 0; i < unit->model_count; ++i) {
            const Model& m = unit->models[i];
            if (state->models[i].is_alive() && m.is_hero) {
                // Insert in sorted order (descending by wounds_taken)
                u8 j = count;
                while (j > hero_start && state->models[order[j-1]].wounds_taken < state->models[i].wounds_taken) {
                    order[j] = order[j-1];
                    --j;
                }
                order[j] = i;
                ++count;
            }
        }
    }
};

} // namespace battle
