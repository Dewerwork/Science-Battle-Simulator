#pragma once

#include "core/types.hpp"
#include <array>
#include <cctype>
#include <optional>
#include <string>
#include <string_view>

namespace battle {

// ==============================================================================
// Single-use Buffs, Marks and Debuffs
// ==============================================================================
// "Once per activation, before attacking, pick one friendly unit within 12" (or one
// enemy unit within 18" in line of sight), which gets X once (next time the effect
// would apply)."
//
// In a 1v1 the bearer buffs itself, and a mark or debuff on the enemy only matters
// against the bearer, so all of them are stored as a rule the bearer has for a while:
// GameRunner adds the rule in the bearer's activation and removes it after one use.
//
// Not listed here:
// - Speed, Rapid Rush, Rapid Advance and Swift Buff: renewed at the start of every
//   activation and used by the move in it, so the parser grants them permanently.
// - Casting Buff (spell_caster.hpp) and the Morale, Speed, Fatigue, Unwieldy and
//   Terrain Debuffs (GameRunner::reach_debuffs): already once per activation.
// - Indirect Mark: Indirect does nothing in an arena without line of sight or cover.

// What uses an effect up. An attack with all its weapons is one use.
enum SingleUseEvent : u32 {
    USE_NEVER       = 0,        // no "once" in the rule text: lasts after the first activation
    USE_ATTACK      = 1u << 0,  // the bearer attacks
    USE_SHOOT       = 1u << 1,  // the bearer shoots
    USE_SHOOT_FAR   = 1u << 2,  // the bearer shoots from over 9"
    USE_RUSH_SHOT   = 1u << 3,  // the bearer shoots after a Rush
    USE_MELEE       = 1u << 4,  // the bearer strikes in melee
    USE_CHARGE      = 1u << 5,  // the bearer strikes on a charge
    USE_SLAY        = 1u << 6,  // hold and shoot, or charge, against mostly Tough(3)+
    USE_ATTACKED    = 1u << 7,  // the enemy attacks the bearer
    USE_TARGETED    = 1u << 8,  // the enemy shoots or charges the bearer
    USE_SHOT_FAR    = 1u << 9,  // the bearer is shot from over 9"
    USE_ENTRENCHED  = 1u << 10, // shot from over 12" while it hasn't moved
    USE_GUARDED     = 1u << 11, // attacked while it hasn't activated or moved
    USE_REGENERATE  = 1u << 12, // Regeneration dice were rolled
    USE_SELF_REPAIR = 1u << 13, // Self-Repair dice were rolled
    USE_MORALE      = 1u << 14, // a Morale Test was taken
    USE_MORALE_FAIL = 1u << 15  // a Morale Test was failed
};

enum class SingleUseScope : u8 { Unit, MeleeWeapons, AllWeapons };

struct SingleUseRule {
    std::string_view token;   // lower case, no spaces
    const char* name;
    RuleId grants;
    SingleUseScope scope;
    bool on_enemy;            // needs the enemy within 18"
    u32 used_by;
};

inline constexpr std::array single_use_rules = {
    SingleUseRule{"stealthbuff", "Stealth Buff", RuleId::Stealth, SingleUseScope::Unit, false, USE_SHOT_FAR},
    SingleUseRule{"regenerationbuff", "Regeneration Buff", RuleId::Regeneration, SingleUseScope::Unit, false, USE_REGENERATE},
    SingleUseRule{"furiousbuff", "Furious Buff", RuleId::Furious, SingleUseScope::Unit, false, USE_CHARGE},
    SingleUseRule{"enhancedprimalbuff", "Enhanced Primal Buff", RuleId::EnhancedBloodborn, SingleUseScope::Unit, false, USE_ATTACK},
    SingleUseRule{"enhancedself-repairbuff", "Enhanced Self-Repair Buff", RuleId::EnhancedPlaguebound, SingleUseScope::Unit, false, USE_SELF_REPAIR},
    SingleUseRule{"enhancedshadowbornbuff", "Enhanced Shadowborn Buff", RuleId::EnhancedShadowborn, SingleUseScope::Unit, false, USE_TARGETED},
    SingleUseRule{"precisionshooterbuff", "Precision Shooter Buff", RuleId::PrecisionShooterBuff, SingleUseScope::Unit, false, USE_SHOOT},
    SingleUseRule{"precisionfighterbuff", "Precision Fighter Buff", RuleId::PrecisionFighterBuff, SingleUseScope::Unit, false, USE_MELEE},
    SingleUseRule{"precisionattacksbuff", "Precision Attacks Buff", RuleId::PrecisionAttacksBuff, SingleUseScope::Unit, false, USE_ATTACK},
    SingleUseRule{"entrenchedbuff", "Entrenched Buff", RuleId::EntrenchedBuff, SingleUseScope::Unit, false, USE_ENTRENCHED},
    SingleUseRule{"guardedbuff", "Guarded Buff", RuleId::Sturdy, SingleUseScope::Unit, false, USE_GUARDED},
    SingleUseRule{"thrustinmeleebuff", "Thrust in Melee Buff", RuleId::Thrust, SingleUseScope::MeleeWeapons, false, USE_CHARGE},
    SingleUseRule{"counterinmeleebuff", "Counter in Melee Buff", RuleId::Counter, SingleUseScope::MeleeWeapons, false, USE_NEVER},
    SingleUseRule{"baneinmeleebuff", "Bane in Melee Buff", RuleId::Bane, SingleUseScope::MeleeWeapons, false, USE_MELEE},
    SingleUseRule{"braverybuff", "Bravery Buff", RuleId::MoraleBoost, SingleUseScope::Unit, false, USE_MORALE},
    SingleUseRule{"noretreatbuff", "No Retreat Buff", RuleId::NoRetreat, SingleUseScope::Unit, false, USE_MORALE_FAIL},
    SingleUseRule{"increasedshootingrangebuff", "Increased Shooting Range Buff", RuleId::IncreasedShootingRange, SingleUseScope::Unit, false, USE_SHOOT},
    SingleUseRule{"increasedshootingrangemark", "Increased Shooting Range Mark", RuleId::IncreasedShootingRange, SingleUseScope::Unit, true, USE_SHOOT},
    SingleUseRule{"unstoppablemark", "Unstoppable Mark", RuleId::Unstoppable, SingleUseScope::AllWeapons, true, USE_ATTACK},
    SingleUseRule{"rendingmark", "Rending Mark", RuleId::Rending, SingleUseScope::AllWeapons, true, USE_ATTACK},
    SingleUseRule{"shredmark", "Shred Mark", RuleId::Shred, SingleUseScope::AllWeapons, true, USE_ATTACK},
    SingleUseRule{"banemark", "Bane Mark", RuleId::Bane, SingleUseScope::AllWeapons, true, USE_ATTACK},
    SingleUseRule{"quickshotmark", "Quick Shot Mark", RuleId::QuickShotMark, SingleUseScope::Unit, true, USE_RUSH_SHOT},
    SingleUseRule{"unpredictablefightermark", "Unpredictable Fighter Mark", RuleId::UnpredictableFighter, SingleUseScope::Unit, true, USE_MELEE},
    SingleUseRule{"unpredictableshootermark", "Unpredictable Shooter Mark", RuleId::UnpredictableShooter, SingleUseScope::Unit, true, USE_SHOOT},
    SingleUseRule{"relentlessmark", "Relentless Mark", RuleId::Relentless, SingleUseScope::Unit, true, USE_SHOOT_FAR},
    SingleUseRule{"furiousmark", "Furious Mark", RuleId::Furious, SingleUseScope::Unit, true, USE_CHARGE},
    SingleUseRule{"precisionfightingmark", "Precision Fighting Mark", RuleId::PrecisionFighter, SingleUseScope::Unit, true, USE_MELEE},
    SingleUseRule{"precisionshootingmark", "Precision Shooting Mark", RuleId::PrecisionShootingMark, SingleUseScope::Unit, true, USE_SHOOT},
    SingleUseRule{"piercingshootingmark", "Piercing Shooting Mark", RuleId::PiercingShootingMark, SingleUseScope::Unit, true, USE_SHOOT},
    SingleUseRule{"slayermark", "Slayer Mark", RuleId::SlayerMark, SingleUseScope::Unit, true, USE_SLAY},
    // Debuffs on the enemy, stored on the bearer: it is the only unit the enemy fights.
    SingleUseRule{"precisiondebuff", "Precision Debuff", RuleId::PrecisionDebuff, SingleUseScope::Unit, true, USE_ATTACKED},
    SingleUseRule{"piercingdebuff", "Piercing Debuff", RuleId::PiercingDebuff, SingleUseScope::Unit, true, USE_ATTACKED},
    SingleUseRule{"defensedebuff", "Defense Debuff", RuleId::DefenseDebuff, SingleUseScope::Unit, true, USE_ATTACK},
};

// token: the rule name in lower case without spaces.
inline std::optional<u8> find_single_use(std::string_view token) {
    for (size_t i = 0; i < single_use_rules.size(); ++i)
        if (single_use_rules[i].token == token) return static_cast<u8>(i);
    return std::nullopt;
}

} // namespace battle
