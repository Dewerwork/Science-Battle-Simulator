#pragma once

#include "core/types.hpp"
#include <array>
#include <algorithm>

namespace battle {

// ==============================================================================
// Weapon - Compact representation (32 bytes)
// ==============================================================================

struct alignas(32) Weapon {
    Name name;                                              // 65 bytes -> padded
    std::array<CompactRule, MAX_RULES_PER_ENTITY> rules{};  // 32 bytes
    RuleMask rule_mask = 0; // Bitset for O(1) has_rule() lookup
    u8 attacks = 1;     // A value (number of attack dice per model)
    u8 range   = 0;     // Range in inches (0 = melee)
    u8 ap      = 0;     // Armor Piercing value
    u8 rule_count = 0;  // Number of active rules
    u8 count   = 1;     // Number of models with this weapon (e.g., "2x weapon" = 2)
    u8 first   = 0;     // Which model holds the first copy, see Unit::hand_out_weapons

    // Constructors
    Weapon() = default;

    Weapon(std::string_view weapon_name, u8 atk, u8 rng, u8 armor_pen)
        : name(weapon_name), attacks(atk), range(rng), ap(armor_pen) {}

    // Properties
    bool is_melee() const { return range == 0; }
    bool is_ranged() const { return range > 0; }

    // How many copies the last `alive` of `models` still hold. The copies are dealt out one
    // per model from model `first` on, going around again after the last model.
    u8 held(u8 alive, u8 models) const {
        if (!models) return std::min(count, alive);
        auto up_to = [&](int n) { return n / models * alive + std::min<int>(n % models, alive); };
        return static_cast<u8>(up_to(first + count) - up_to(first));
    }

    // Rule management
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

    const CompactRule* get_rule(RuleId id) const {
        for (u8 i = 0; i < rule_count; ++i) {
            if (rules[i].id == id) return &rules[i];
        }
        return nullptr;
    }
};

// ==============================================================================
// WeaponRef - Lightweight reference to a weapon (for models)
// ==============================================================================

struct WeaponRef {
    WeaponIndex index;  // Index into weapon pool
    u8 quantity;        // How many of this weapon (usually 1)

    WeaponRef() : index(0), quantity(0) {}
    WeaponRef(WeaponIndex idx, u8 qty = 1) : index(idx), quantity(qty) {}
};

} // namespace battle
