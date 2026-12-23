#pragma once

#include "core/single_use.hpp"
#include "core/types.hpp"
#include "core/model.hpp"
#include <array>
#include <algorithm>
#include <span>

namespace battle {

// ==============================================================================
// Unit - A group of models that act together
// ==============================================================================

struct Unit {
    // Keep the first issue for ranked diagnostics. Debug replays remain readable.
    Name input_issue{};
    void reject_input(std::string_view token) {
        if (input_issue.view().empty()) input_issue = Name(token);
    }
    std::string_view ranking_issue() const {
        if (!input_issue.view().empty()) return input_issue.view();
        if (single_use_count && !with_single_use().single_use_fits()) return "too many rules";
        if (has_rule(RuleId::Hero) && model_count > 1) return "attached Hero";
        if (has_rule(RuleId::Spawn)) return "Spawn";
        if (has_rule(RuleId::Split)) return "Split";
        for (u8 i = 0; i < weapon_count; ++i)
            if (weapons[i].has_rule(RuleId::Spawn) || weapons[i].has_rule(RuleId::Split))
                return "multi-unit weapon";
        return {};
    }

    Name name;
    Name faction;
    std::array<Model, MAX_MODELS_PER_UNIT> models{};
    std::array<CompactRule, MAX_RULES_PER_ENTITY> rules{};
    std::array<Weapon, MAX_WEAPONS_PER_MODEL * 2> weapons{};  // Weapon storage
    RuleMask rule_mask = 0; // Bitset for O(1) has_rule() lookup

    // Bucket hash for reduced faction files (8 hex chars + null terminator)
    std::array<char, 9> bucket_hash{};  // Empty if not from reduced file

    // Faction ID hash for merged files (8 hex chars + null terminator)
    std::array<char, 9> faction_id{};   // Empty if not from merged file

    u32 unit_id      = 0;    // Unique identifier for this loadout
    u16 points_cost  = 0;    // Points value
    u8  model_count  = 0;    // Total models in unit
    u8  rule_count   = 0;    // Number of unit-wide rules
    u8  weapon_count = 0;    // Total weapons stored
    u8  single_use_count = 0;
    std::array<u8, 8> single_use{};  // Single-use Buffs and Marks: indexes into single_use_rules
    std::array<u8, 8> single_use_by{};  // and how many models have each
    u8  quality      = 4;    // Base quality (Q value)
    u8  defense      = 4;    // Base defense (D value)
    u8  shield_count = 0;    // Models with a better Defense from their own equipment,
    u8  shield_defense = 0;  // and what it is. Used while most models have it (defense_of)

    // Computed fields
    AIType ai_type     = AIType::Hybrid;
    u8  max_range      = 0;    // Longest weapon range

    // Combat state (mutable during simulation)
    UnitStatus status    = UnitStatus::Normal;
    bool is_fatigued     = false;
    u8   alive_count     = 0;  // Cached count of alive models

    // Rules that work model by model and that only some of the models have, from their own
    // equipment ("1x Impact(3)"). Like other special equipment, those models are removed last.
    struct Carried { RuleId rule = RuleId::None; u8 models = 0; };
    std::array<Carried, 6> carried{};

    // Rules this unit has twice under different names that do the same (Good Shot and Precision
    // Shooter Aura): those add up, unlike the same rule from two places.
    std::array<RuleId, 2> twice{RuleId::None, RuleId::None};
    int copies(RuleId id) const { return has_rule(id) ? 1 + (twice[0] == id) + (twice[1] == id) : 0; }

    // How many of `alive` models have this rule, if the unit has it.
    u8 bearers(RuleId id, u8 alive) const {
        for (const auto& c : carried) if (c.rule == id) return std::min(c.models, alive);
        return alive;
    }
    bool some_models_only(RuleId id) const {
        for (const auto& c : carried) if (c.rule == id) return true;
        return false;
    }
    // The same for rules that a squad can only have on one model, such as Caster(1) or Sergeant:
    // one, or the two of a combined unit ("2x Caster(1)").
    u8 holders(RuleId id, u8 alive) const {
        return !has_rule(id) ? u8(0) : some_models_only(id) ? bearers(id, alive) : std::min<u8>(1, alive);
    }

    // Defense while `alive` models are left. The models with shields are removed last.
    u8 defense_of(u8 alive) const {
        return 2 * std::min(shield_count, alive) > alive ? std::min(shield_defense, defense) : defense;
    }

    // Constructors
    Unit() = default;

    Unit(std::string_view unit_name, u16 points = 0)
        : name(unit_name), points_cost(points) {}

    // Model management
    Model& add_model(const Model& model) {
        if (model_count < MAX_MODELS_PER_UNIT) {
            models[model_count] = model;
            alive_count++;
            return models[model_count++];
        }
        return models[0]; // Return first model if full (shouldn't happen)
    }

    // Unit-wide rule management
    void add_rule(RuleId id, u8 value = 0) {
        if (rule_count < MAX_RULES_PER_ENTITY) {
            rules[rule_count++] = CompactRule(id, value);
            rule_mask |= rule_bit(id);
        }
    }

    bool has_rule(RuleId id) const {
        // Fast path: check primary rule mask for rules 0-63
        if (is_primary_rule(id)) {
            return (rule_mask & rule_bit(id)) != 0;
        }
        // Slow path: search rules array for extended rules (64+)
        for (u8 i = 0; i < rule_count; ++i) {
            if (rules[i].id == id) return true;
        }
        return false;
    }

    u8 get_rule_value(RuleId id) const {
        u8 value = 0;
        for (u8 i = 0; i < rule_count; ++i)
            if (rules[i].id == id && rules[i].value > value) value = rules[i].value;
        return value;
    }

    // Single-use Buffs, Marks and Debuffs (single_use.hpp)
    void add_single_use(u8 index, u8 models = 1) {
        for (u8 i = 0; i < single_use_count; ++i) if (single_use[i] == index) return;
        if (single_use_count == single_use.size()) reject_input(single_use_rules[index].name);
        else {
            single_use_by[single_use_count] = models;
            single_use[single_use_count++] = index;
        }
    }

    // Set this copy of `base` to have only the single-use rules in `active` (one bit each).
    void set_single_use(const Unit& base, u8 active) {
        rules = base.rules;
        rule_count = base.rule_count;
        rule_mask = base.rule_mask;
        for (u8 w = 0; w < weapon_count; ++w) weapons[w] = base.weapons[w];
        for (u8 i = 0; i < single_use_count; ++i) {
            if (!(active >> i & 1)) continue;
            const auto& rule = single_use_rules[single_use[i]];
            if (rule.scope == SingleUseScope::Unit) {
                if (!has_rule(rule.grants)) add_rule(rule.grants);
                continue;
            }
            for (u8 w = 0; w < weapon_count; ++w)
                if ((rule.scope == SingleUseScope::AllWeapons || weapons[w].is_melee()) && !weapons[w].has_rule(rule.grants))
                    weapons[w].add_rule(rule.grants);
        }
    }

    // A copy with every single-use rule switched on.
    Unit with_single_use() const {
        Unit copy = *this;
        copy.set_single_use(*this, 0xFF);
        return copy;
    }

    // Whether every single-use rule found room (call on with_single_use()).
    bool single_use_fits() const {
        for (u8 i = 0; i < single_use_count; ++i) {
            const auto& rule = single_use_rules[single_use[i]];
            if (rule.scope == SingleUseScope::Unit) {
                if (!has_rule(rule.grants)) return false;
                continue;
            }
            for (u8 w = 0; w < weapon_count; ++w)
                if ((rule.scope == SingleUseScope::AllWeapons || weapons[w].is_melee()) && !weapons[w].has_rule(rule.grants))
                    return false;
        }
        return true;
    }

    // Bucket hash helpers
    bool has_bucket_hash() const { return bucket_hash[0] != '\0'; }
    std::string_view get_bucket_hash() const {
        if (!has_bucket_hash()) return {};
        return {bucket_hash.data(), 8};
    }
    void set_bucket_hash(std::string_view hash) {
        size_t len = std::min(hash.size(), size_t{8});
        std::copy_n(hash.begin(), len, bucket_hash.begin());
        bucket_hash[len] = '\0';
    }

    // Faction ID helpers
    bool has_faction_id() const { return faction_id[0] != '\0'; }
    std::string_view get_faction_id() const {
        if (!has_faction_id()) return {};
        return {faction_id.data(), 8};
    }
    void set_faction_id(std::string_view fid) {
        size_t len = std::min(fid.size(), size_t{8});
        std::copy_n(fid.begin(), len, faction_id.begin());
        faction_id[len] = '\0';
    }

    // Properties
    bool is_destroyed() const { return alive_count == 0; }
    bool is_shaken() const { return status == UnitStatus::Shaken; }
    bool is_routed() const { return status == UnitStatus::Routed; }
    bool is_out_of_action() const { return is_destroyed() || is_routed(); }

    // Computed properties
    u8 get_base_quality() const {
        if (model_count == 0) return 4;
        return models[0].quality; // Assume uniform quality
    }

    u8 get_base_defense() const {
        if (model_count == 0) return 4;
        return models[0].defense; // Assume uniform defense
    }

    u16 total_wounds() const {
        u16 total = 0;
        for (u8 i = 0; i < model_count; ++i) {
            total += models[i].tough;
        }
        return total;
    }

    u16 total_wounds_remaining() const {
        u16 total = 0;
        for (u8 i = 0; i < model_count; ++i) {
            if (models[i].is_alive()) {
                total += models[i].remaining_wounds();
            }
        }
        return total;
    }

    bool is_at_half_strength() const {
        if (model_count == 1) {
            // Single model - check tough value
            return total_wounds_remaining() <= total_wounds() / 2;
        }
        // Multi-model - check model count
        return alive_count <= model_count / 2;
    }

    // Get alive models in wound allocation order
    // Order: non-tough non-heroes -> tough non-heroes (most wounded first) -> heroes
    void get_wound_allocation_order(std::array<u8, MAX_MODELS_PER_UNIT>& order, u8& count) const {
        count = 0;

        // Phase 1: Non-tough, non-hero models (no sorting needed)
        for (u8 i = 0; i < model_count; ++i) {
            const Model& m = models[i];
            if (m.is_alive() && m.tough == 1 && !m.is_hero) {
                order[count++] = i;
            }
        }

        // Phase 2: Tough non-hero models (most wounded first)
        // Use insertion sort for small groups (typically 0-3 elements)
        u8 tough_start = count;
        for (u8 i = 0; i < model_count; ++i) {
            const Model& m = models[i];
            if (m.is_alive() && m.tough > 1 && !m.is_hero) {
                // Insert in sorted order (descending by wounds_taken)
                u8 j = count;
                while (j > tough_start && models[order[j-1]].wounds_taken < m.wounds_taken) {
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
        for (u8 i = 0; i < model_count; ++i) {
            const Model& m = models[i];
            if (m.is_alive() && m.is_hero) {
                // Insert in sorted order (descending by wounds_taken)
                u8 j = count;
                while (j > hero_start && models[order[j-1]].wounds_taken < m.wounds_taken) {
                    order[j] = order[j-1];
                    --j;
                }
                order[j] = i;
                ++count;
            }
        }
    }

    // State management
    void update_alive_count() {
        alive_count = 0;
        for (u8 i = 0; i < model_count; ++i) {
            if (models[i].is_alive()) alive_count++;
        }
    }

    void become_shaken() {
        status = UnitStatus::Shaken;
    }

    void rally() {
        if (status == UnitStatus::Shaken) {
            status = UnitStatus::Normal;
        }
    }

    void rout() {
        status = UnitStatus::Routed;
    }

    void reset_round_state() {
        is_fatigued = false;
    }

    void reset() {
        status = UnitStatus::Normal;
        is_fatigued = false;
        alive_count = model_count;
        for (u8 i = 0; i < model_count; ++i) {
            models[i].reset();
        }
    }

    // Create a fresh copy for simulation
    Unit copy_fresh() const {
        Unit copy = *this;
        copy.reset();
        return copy;
    }

    // Weapon management at unit level
    u8 add_weapon(const Weapon& weapon) {
        if (weapon_count < weapons.size()) {
            weapons[weapon_count] = weapon;
            if (weapon.range > max_range) {
                max_range = weapon.range;
            }
            return weapon_count++;
        }
        return 0;
    }

    // The melee profile the parser adds right after an Assault weapon leads back to that weapon.
    u8 main_profile(u8 index) const {
        const Weapon& w = weapons[index];
        return index && w.is_melee() && w.has_rule(RuleId::Assault) && weapons[index - 1].is_ranged() &&
            weapons[index - 1].name.view() == w.name.view() ? static_cast<u8>(index - 1) : index;
    }

    // Decides which models hold which weapons. The rarest go first, to the models that are
    // removed last. What isn't known exactly (a loadout only lists how many of each there are)
    // follows what Army Forge can build:
    // - The melee profile of an Assault weapon is on the same model as its ranged one.
    // - A model that swapped its shield for a gun has no shield, so guns start after the shields.
    // - The tougher model of a Weapon Team holds the gun with the longest range.
    // - Weapons that only differ in name count as one.
    void hand_out_weapons() {
        struct Lot { u8 index; int copies; double damage; std::array<u32, MAX_RULES_PER_ENTITY + 1> profile; };
        const auto profile = [&](const Weapon& w) {
            std::array<u32, MAX_RULES_PER_ENTITY + 1> key{};
            key[0] = u32(w.range) << 16 | u32(w.attacks) << 8 | w.ap;
            for (u8 r = 0; r < w.rule_count; ++r) key[r + 1u] = u32(w.rules[r].id) << 8 | w.rules[r].value;
            std::sort(key.begin() + 1, key.begin() + 1 + w.rule_count);
            return key;
        };
        const bool shields = shield_count && shield_count < model_count;
        int teams = 0;
        for (u8 m = 0; m < model_count; ++m) teams += models[m].tougher;
        for (const bool melee : {false, true}) {
            std::array<Lot, MAX_WEAPONS_PER_MODEL * 2> lots{};
            u8 n = 0;
            for (u8 i = 0; i < weapon_count; ++i)
                if (weapons[i].is_melee() == melee && main_profile(i) == i)
                    lots[n++] = {i, 0, mean_damage(weapons[i]), profile(weapons[i])};
            for (u8 i = 0; i < n; ++i)
                for (u8 k = 0; k < n; ++k)
                    if (lots[i].profile == lots[k].profile) lots[i].copies += weapons[lots[k].index].count;
            std::sort(lots.begin(), lots.begin() + n, [&](const Lot& a, const Lot& b) {
                const Weapon &x = weapons[a.index], &y = weapons[b.index];
                if (!melee && x.range != y.range && a.copies <= teams && b.copies <= teams) return x.range > y.range;
                if (shields && !melee && x.has_rule(RuleId::Assault) != y.has_rule(RuleId::Assault)) return y.has_rule(RuleId::Assault);
                if (shields && melee && a.damage != b.damage) return a.damage < b.damage;   // the spare weapon goes with the gun
                if (a.copies != b.copies) return a.copies < b.copies;
                if (a.damage != b.damage) return a.damage > b.damage;
                if (a.profile != b.profile) return a.profile < b.profile;
                return a.index < b.index;
            });
            int next = shields ? shield_count : 0;
            for (u8 i = 0; i < n; ++i) {
                weapons[lots[i].index].first = static_cast<u8>(model_count ? next % model_count : 0);
                next += weapons[lots[i].index].count;
            }
        }
        for (u8 i = 0; i < weapon_count; ++i) weapons[i].first = weapons[main_profile(i)].first;
    }

    const Weapon& get_weapon(u8 index) const {
        return weapons[index];
    }

    // Compute total attacks for AI classification
    u16 total_melee_attacks() const {
        u16 total = 0;
        for (u8 i = 0; i < weapon_count; ++i) {
            if (weapons[i].is_melee()) {
                total += weapons[i].attacks;
            }
        }
        return total;
    }

    u16 total_ranged_attacks() const {
        u16 total = 0;
        for (u8 i = 0; i < weapon_count; ++i) {
            if (weapons[i].is_ranged()) {
                total += weapons[i].attacks;
            }
        }
        return total;
    }

    // Immutable loadout benchmark, shared by every game in a match.
    double shooting_damage = 0, charging_damage = 0;
    // Average damage of one copy against Defense 3+ to 5+, Tough 1 or 3, and for Blast
    // units of 1, 3, 5 or 10 models.
    double mean_damage(const Weapon& w) const {
        const double hit = w.has_rule(RuleId::Reliable) ? 5./6 :
            std::clamp(7 - int(quality), 1, 5) / 6.;
        double mean = 0;
        for (int defense : {5,4,3}) for (int tough : {1,3}) {
            const double failed = std::clamp(defense + int(w.ap) - 1, 1, 5) / 6.;
            const int damage = std::clamp(int(w.get_rule_value(RuleId::Deadly)), 1, tough);
            mean += hit * failed * damage / 6.;
        }
        if (const int blast = w.get_rule_value(RuleId::Blast); blast > 1) {
            double hits = 0;
            for (int size : {1,3,5,10}) hits += std::min(blast, size) / 4.;
            mean *= hits;
        }
        return mean * w.attacks;
    }
    void compute_ai_type() {
        shooting_damage = charging_damage = 0;
        for (int i = 0; i < weapon_count; ++i) {
            const auto& w = weapons[i];
            if (w.has_rule(RuleId::CrossingStrike)) continue;
            (w.is_ranged() ? shooting_damage : charging_damage) += mean_damage(w) * w.count;
        }
        for (const bool heavy : {false, true}) {     // Impact(X): X dice per model, hits on 2+
            const RuleId id = heavy ? RuleId::HeavyImpact : RuleId::Impact;
            const int dice = bearers(id, model_count) * get_rule_value(id);
            for (int defense : {5,4,3})
                charging_damage += dice * 5./6 * std::clamp(defense + heavy - 1, 1, 5) / 6. / 3;
        }
        double best = std::max(shooting_damage,charging_damage);
        ai_type = best > 0 && std::min(shooting_damage,charging_damage) + 1e-10 >= .8 * best
            ? AIType::Hybrid : charging_damage > shooting_damage ? AIType::Melee : AIType::Shooting;
    }

};

} // namespace battle
