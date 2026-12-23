#pragma once

#include "core/types.hpp"
#include "core/unit.hpp"
#include "core/weapon.hpp"
#include <string>
#include <string_view>
#include <vector>
#include <optional>
#include <fstream>
#include <sstream>
#include <regex>
#include <unordered_map>
#include <algorithm>
#include <cctype>

namespace battle {

// ==============================================================================
// UnitParser - Parses unit text files into Unit structures
// ==============================================================================
//
// Input format:
//   UnitName [model_count] QX+ DX+ | Xpts | Rule1, Rule2, Rule3(value), ...
//   WeaponList (comma-separated)
//
// Example:
//   Assault Walker [1] Q4+ D2+ | 350pts | Devout, Fear(2), Fearless, Tough(9)
//   Stomp (A3, AP(1)), Heavy Claw (A4, AP(1), Rending), Heavy Fist (A4, AP(4))
//

class UnitParser {
public:
    struct ParseResult {
        std::vector<Unit> units;
        std::vector<std::string> errors;
        size_t lines_processed = 0;
        size_t units_parsed = 0;
    };

    // Parse a file containing multiple units (auto-detects JSON or text format)
    static ParseResult parse_file(const std::string& filepath, std::string_view faction_name = "");

    // Parse a string containing multiple units (text format)
    static ParseResult parse_string(const std::string& content, std::string_view faction_name = "");

    // Parse a JSON string containing units
    static ParseResult parse_json_string(const std::string& content, std::string_view faction_name = "");

    // Parse a single unit from two lines (header + weapons)
    static std::optional<Unit> parse_unit(std::string_view header_line,
                                          std::string_view weapons_line,
                                          std::string_view faction_name = "");

private:
    // Check if content looks like JSON
    static bool is_json_content(const std::string& content);

    // Simple JSON value extraction helpers
    static std::string json_get_string(const std::string& json, const std::string& key);
    static int json_get_int(const std::string& json, const std::string& key, int default_val = 0);
    static std::vector<std::string> json_get_string_array(const std::string& json, const std::string& key);
    static std::string json_unescape(const std::string& raw);
    static std::vector<std::string> json_get_object_array(const std::string& json, const std::string& key);
    static std::string find_json_array(const std::string& json, const std::string& key);

    // Parse a single unit from JSON object string
    static std::optional<Unit> parse_unit_from_json(const std::string& json_obj, std::string_view faction_name);

    // Parse a weapon from JSON object string
    static std::optional<Weapon> parse_weapon_from_json(const std::string& json_obj, Unit& owner);


    // Parse the header line: "UnitName [count] QX+ DX+ | Xpts | Rules..."
    static bool parse_header(std::string_view line, Unit& unit, std::string& rule_text);

    // Parse the weapons line: "Weapon1 (stats), Weapon2 (stats), ..."
    static bool parse_weapons(std::string_view line, Unit& unit);

    // Parse a single weapon: "WeaponName (A3, AP(1), Rending)"
    static std::optional<Weapon> parse_weapon(std::string_view weapon_str, Unit& owner);

    // Parse special rules from comma-separated string
    static void parse_rules(std::string_view rules_str, Unit& unit);

    // Parse a single rule: "RuleName" or "RuleName(X)"
    static std::optional<CompactRule> parse_rule(std::string_view rule_str);

    // "NxTough(X)" and "NxDefense(X)", written by the loadout expansion (no spaces, lower case).
    static bool some_models_rule(std::string_view token, Unit& unit);

    // Helper: trim whitespace
    static std::string_view trim(std::string_view sv);

    // Helper: split by delimiter (respecting parentheses)
    static std::vector<std::string_view> split_respecting_parens(std::string_view sv, char delim);

    // Rule name to RuleId mapping
    static const std::unordered_map<std::string, RuleId>& get_rule_map();
};

// ==============================================================================
// Implementation
// ==============================================================================

inline std::string_view UnitParser::trim(std::string_view sv) {
    while (!sv.empty() && std::isspace(sv.front())) sv.remove_prefix(1);
    while (!sv.empty() && std::isspace(sv.back())) sv.remove_suffix(1);
    return sv;
}

inline std::vector<std::string_view> UnitParser::split_respecting_parens(std::string_view sv, char delim) {
    std::vector<std::string_view> result;
    size_t start = 0;
    int paren_depth = 0;

    for (size_t i = 0; i < sv.size(); ++i) {
        char c = sv[i];
        if (c == '(') paren_depth++;
        else if (c == ')') paren_depth = std::max(0, paren_depth - 1);
        else if (c == delim && paren_depth == 0) {
            auto part = trim(sv.substr(start, i - start));
            if (!part.empty()) result.push_back(part);
            start = i + 1;
        }
    }

    // Last part
    if (start < sv.size()) {
        auto part = trim(sv.substr(start));
        if (!part.empty()) result.push_back(part);
    }

    return result;
}

inline const std::unordered_map<std::string, RuleId>& UnitParser::get_rule_map() {
    static const std::unordered_map<std::string, RuleId> map = {
        // Weapon rules
        {"ap", RuleId::AP},
        {"blast", RuleId::Blast},
        {"deadly", RuleId::Deadly},
        {"lance", RuleId::Lance},
        {"poison", RuleId::Poison},
        {"precise", RuleId::Precise},
        {"reliable", RuleId::Reliable},
        {"rending", RuleId::Rending},
        {"bane", RuleId::Bane},
        {"impact", RuleId::Impact},
        {"indirect", RuleId::Indirect},
        {"sniper", RuleId::Sniper},
        {"lock-on", RuleId::Lock_On},
        {"purge", RuleId::Purge},

        // Defense rules
        {"regeneration", RuleId::Regeneration},
        {"tough", RuleId::Tough},
        {"protected", RuleId::Protected},
        {"stealth", RuleId::Stealth},
        {"shield wall", RuleId::ShieldWall},
        {"shieldwall", RuleId::ShieldWall},

        // Unit rules
        {"fearless", RuleId::Fearless},
        {"furious", RuleId::Furious},
        {"hero", RuleId::Hero},
        {"relentless", RuleId::Relentless},
        {"fear", RuleId::Fear},
        {"counter", RuleId::Counter},
        {"brace", RuleId::Brace},
        {"counter-attack", RuleId::CounterAttack},
        {"counterattack", RuleId::CounterAttack},
        {"counter attack", RuleId::CounterAttack},
        {"fast", RuleId::Fast},
        {"flying", RuleId::Flying},
        {"strider", RuleId::Strider},
        {"scout", RuleId::Scout},
        {"vanguard", RuleId::Fanatic},
        {"dash", RuleId::Dash},
        {"ambushing piercing shot", RuleId::AmbushingPiercingShot},
        {"infiltrating precision strike", RuleId::InfiltratingPrecisionStrike},
        {"ambush", RuleId::Ambush},
        {"devout", RuleId::Devout},
        {"piercing assault", RuleId::PiercingAssault},
        {"piercingassault", RuleId::PiercingAssault},
        {"unstoppable", RuleId::Unstoppable},
        {"casting", RuleId::Casting},
        {"caster", RuleId::Casting},
        {"counter in melee aura", RuleId::Counter},
        {"slow", RuleId::Slow},
        {"surge", RuleId::Surge},
        {"thrust", RuleId::Thrust},
        {"takedown", RuleId::Takedown},
        {"limited", RuleId::Limited},
        {"immobile", RuleId::Immobile},

        // Faction-specific rules
        {"shielded", RuleId::Shielded},
        {"resistance", RuleId::Resistance},
        {"no retreat", RuleId::NoRetreat},
        {"noretreat", RuleId::NoRetreat},
        {"morale boost", RuleId::MoraleBoost},
        {"moraleboost", RuleId::MoraleBoost},
        {"rupture", RuleId::Rupture},
        {"agile", RuleId::Agile},
        {"predator shooter", RuleId::PredatorShooter},
        {"dodge", RuleId::Dodge},
        {"versatile expert", RuleId::VersatileExpert},
        {"takedown shot", RuleId::TakedownShot},
        {"spell drain", RuleId::SpellDrain},
        {"defensive frenzy", RuleId::DefensiveFrenzy},
        {"enhanced changebound", RuleId::EnhancedChangebound},
        {"enhanced sturdy", RuleId::EnhancedSturdy},
        {"enhanced plaguebound", RuleId::EnhancedPlaguebound},
        {"enhanced devout", RuleId::EnhancedDevout},
        {"enhanced havocbound", RuleId::EnhancedHavocbound},
        {"enhanced warbound", RuleId::EnhancedWarbound},
        {"enhanced clan warrior", RuleId::EnhancedBloodborn},
        {"enhanced primal", RuleId::EnhancedBloodborn},
        {"enhanced hive bond", RuleId::EnhancedHiveBond},
        {"enhanced guardian", RuleId::EnhancedGuardian},
        {"enhanced targeting visor", RuleId::EnhancedTargetingVisor},
        {"enhanced lustbound", RuleId::EnhancedLustbound},
        {"enhanced harassing", RuleId::EnhancedHarassing},
        {"enhanced mischievous", RuleId::EnhancedMischievous},
        {"enhanced hold the line", RuleId::EnhancedHoldTheLine},
        {"enhanced infected", RuleId::EnhancedWarbound},
        {"enhanced scrapper", RuleId::EnhancedScrapper},
        {"enhanced knightborn", RuleId::EnhancedKnightborn},
        {"enhanced machine-fog", RuleId::EnhancedChangebound},
        {"enhanced ferocious", RuleId::EnhancedFerocious},
        {"enhanced scurry", RuleId::EnhancedScurry},
        {"enhanced self-repair", RuleId::EnhancedPlaguebound},
        {"screened", RuleId::Changebound},
        {"primeborn", RuleId::Fortified},
        {"spell resistance", RuleId::SpellResistance},
        {"piercing marksman", RuleId::PiercingMarksman},
        {"imprecise", RuleId::Imprecise},
        {"piercing charge", RuleId::PiercingCharge},
        {"quick shot", RuleId::QuickShot},
        {"piercing frenzy", RuleId::PiercingFrenzy},
        {"precision frenzy", RuleId::PrecisionFrenzy},
        {"slayer", RuleId::Slayer},
        {"precision fighter", RuleId::PrecisionFighter},
        {"quick throw", RuleId::QuickThrow},
        {"precision charge", RuleId::PrecisionCharge},
        {"versatile warrior", RuleId::Watchborn},
        {"cumbersome", RuleId::Cumbersome},
        {"shadowborn", RuleId::Shadowborn},
        {"predator", RuleId::Predator},
        {"hit & run fighter", RuleId::HitAndRunFighter},
        {"enhanced bloodborn", RuleId::EnhancedBloodborn},
        {"enhanced shadowborn", RuleId::EnhancedShadowborn},
        {"enhanced darkborn", RuleId::EnhancedDarkborn},
        {"enhanced highborn", RuleId::EnhancedHighborn},
        {"enhanced wolfborn", RuleId::EnhancedWolfborn},
        {"enhanced rapid blink", RuleId::EnhancedRapidBlink},
        {"enhanced watchborn", RuleId::EnhancedWatchborn},
        {"hit & run", RuleId::HitAndRun},
        {"hit and run", RuleId::HitAndRun},
        {"hitandrun", RuleId::HitAndRun},
        {"point-blank surge", RuleId::PointBlankSurge},
        {"pointblanksurge", RuleId::PointBlankSurge},
        {"shred", RuleId::Shred},
        {"smash", RuleId::Smash},
        {"battleborn", RuleId::Battleborn},
        {"predator fighter", RuleId::PredatorFighter},
        {"predatorfighter", RuleId::PredatorFighter},
        {"rapid charge", RuleId::RapidCharge},
        {"rapidcharge", RuleId::RapidCharge},
        {"self-destruct", RuleId::SelfDestruct},
        {"selfdestruct", RuleId::SelfDestruct},
        {"versatile attack", RuleId::VersatileAttack},
        {"versatileattack", RuleId::VersatileAttack},
        {"good shot", RuleId::GoodShot},
        {"goodshot", RuleId::GoodShot},
        {"bad shot", RuleId::BadShot},
        {"badshot", RuleId::BadShot},
        {"melee evasion", RuleId::MeleeEvasion},
        {"meleeevasion", RuleId::MeleeEvasion},
        {"melee shrouding", RuleId::MeleeShrouding},
        {"meleeshrouding", RuleId::MeleeShrouding},
        {"ranged shrouding", RuleId::RangedShrouding},
        {"rangedshrouding", RuleId::RangedShrouding},
        {"bane in melee", RuleId::BaneInMelee},
        {"baneinmelee", RuleId::BaneInMelee},
        {"hold the line", RuleId::HoldTheLine},
        {"holdtheline", RuleId::HoldTheLine},

        // === Category A: Simple Modifiers ===
        {"evasive", RuleId::Evasive},
        {"steadfast", RuleId::Steadfast},
        {"swift", RuleId::Swift},
        {"ferocious", RuleId::Ferocious},
        {"lacerate", RuleId::Lacerate},
        {"mischievous", RuleId::Mischievous},
        {"scrapper", RuleId::Scrapper},

        // === Category B: Weapon Conditionals ===
        {"bash", RuleId::Bash},
        {"thrash", RuleId::Thrash},
        {"crack", RuleId::Crack},
        {"destructive", RuleId::Destructive},
        {"fracture", RuleId::Fracture},
        {"break", RuleId::Break},
        {"slash", RuleId::Slash},
        {"butcher", RuleId::Butcher},
        {"slam", RuleId::Slam},
        {"quake", RuleId::Quake},
        {"tear", RuleId::Tear},
        {"scratch", RuleId::Scratch},
        {"puncture", RuleId::Puncture},
        {"shatter", RuleId::Shatter},
        {"demolish", RuleId::Demolish},
        {"impale", RuleId::Impale},
        {"skewer", RuleId::Skewer},
        {"reap", RuleId::Reap},
        {"disintegrate", RuleId::Disintegrate},
        {"decimate", RuleId::Decimate},
        {"fragment", RuleId::Fragment},
        {"wreck", RuleId::Wreck},

        // === Category C: Movement Bonuses ===
        {"lustbound", RuleId::Lustbound},
        {"highborn", RuleId::Highborn},
        {"scurry", RuleId::Scurry},
        {"darkborn", RuleId::Darkborn},
        {"hit & run shooter", RuleId::HitAndRunShooter},
        {"hit and run shooter", RuleId::HitAndRunShooter},
        {"hitandrunshooter", RuleId::HitAndRunShooter},

        // Courage Aura maps to MoraleBoost
        {"courage", RuleId::MoraleBoost},
        {"courage aura", RuleId::MoraleBoost},
        {"courageaura", RuleId::MoraleBoost},

        // Type 1 Auras - Map to their underlying rules
        // These auras simply grant another rule, so we treat them as the underlying rule
        {"furious aura", RuleId::Furious},
        {"furiousaura", RuleId::Furious},
        {"shielded aura", RuleId::Shielded},
        {"shieldedaura", RuleId::Shielded},
        {"regeneration aura", RuleId::Regeneration},
        {"regenerationaura", RuleId::Regeneration},
        {"relentless aura", RuleId::Relentless},
        {"relentlessaura", RuleId::Relentless},
        {"scout aura", RuleId::Scout},
        {"scoutaura", RuleId::Scout},
        {"stealth aura", RuleId::Stealth},
        {"stealthaura", RuleId::Stealth},
        {"counter-attack aura", RuleId::CounterAttack},
        {"counterattack aura", RuleId::CounterAttack},
        {"counter attack aura", RuleId::CounterAttack},
        {"fearless aura", RuleId::Fearless},
        {"fearlessaura", RuleId::Fearless},
        {"ambush aura", RuleId::Ambush},
        {"ambushaura", RuleId::Ambush},
        {"strider aura", RuleId::Strider},
        {"strideraura", RuleId::Strider},

        // Bane auras (melee and shooting variants)
        {"bane in melee aura", RuleId::Bane},
        {"baneinmeleeaura", RuleId::Bane},
        {"bane when shooting aura", RuleId::Bane},
        {"banewhenshootingaura", RuleId::Bane},

        // Rending auras (melee and shooting variants)
        {"rending in melee aura", RuleId::Rending},
        {"rendinginmeleeaura", RuleId::Rending},
        {"rending when shooting aura", RuleId::Rending},
        {"rendingwhenshootingaura", RuleId::Rending},

        // Shred auras (melee and shooting variants)
        {"shred in melee aura", RuleId::Shred},
        {"shredinmeleeaura", RuleId::Shred},
        {"shred when shooting aura", RuleId::Shred},
        {"shredwhenshootingaura", RuleId::Shred},

        // Defense auras
        {"no retreat aura", RuleId::NoRetreat},
        {"noretreat aura", RuleId::NoRetreat},
        {"noretreataua", RuleId::NoRetreat},
        {"resistance aura", RuleId::Resistance},
        {"resistanceaura", RuleId::Resistance},
        {"melee evasion aura", RuleId::MeleeEvasion},
        {"meleeevasionaura", RuleId::MeleeEvasion},
        {"melee shrouding aura", RuleId::MeleeShrouding},
        {"meleeshroudingaura", RuleId::MeleeShrouding},
        {"ranged shrouding aura", RuleId::RangedShrouding},
        {"rangedshroudingaura", RuleId::RangedShrouding},

        // Combat auras
        {"piercing assault aura", RuleId::PiercingAssault},
        {"piercingassaultaura", RuleId::PiercingAssault},
        {"hit & run fighter aura", RuleId::HitAndRunFighter},
        {"hit and run fighter aura", RuleId::HitAndRunFighter},
        {"hitandrunfighteraura", RuleId::HitAndRun},
        {"thrust in melee aura", RuleId::Thrust},
        {"thrustinmeleeaura", RuleId::Thrust},
        {"unstoppable in melee aura", RuleId::Unstoppable},
        {"unstoppableinmeleeaura", RuleId::Unstoppable},
        {"unstoppable when shooting aura", RuleId::Unstoppable},
        {"unstoppablewhenshootingaura", RuleId::Unstoppable},

        // Movement auras
        {"rapid charge aura", RuleId::RapidCharge},
        {"rapidchargeaura", RuleId::RapidCharge},
        {"fast aura", RuleId::Fast},
        {"fastaura", RuleId::Fast},

        // Cover/Indirect auras
        {"ignores cover aura", RuleId::Indirect},
        {"ignorescoveraura", RuleId::Indirect},
        {"ignores cover when shooting aura", RuleId::Indirect},
        {"ignorescoverwhenshootingaura", RuleId::Indirect},
        {"indirect when shooting aura", RuleId::Indirect},
        {"indirectwhenshootingaura", RuleId::Indirect},

        // Precision auras (map to hit modifier rules)
        {"precision shooter aura", RuleId::GoodShot},
        {"precisionshooteraura", RuleId::GoodShot},

        // Buff variants (same effect as auras)
        {"stealth buff", RuleId::Stealth},
        {"stealthbuff", RuleId::Stealth},

        // Mark variants (same effect as auras)
        {"relentless mark", RuleId::Relentless},
        {"relentlessmark", RuleId::Relentless},
        {"rending in melee mark", RuleId::Rending},
        {"rendinginmeleemark", RuleId::Rending},
        {"furious mark", RuleId::Furious},
        {"furiousmark", RuleId::Furious},

        // === Category A: Simple Modifier Auras ===
        {"evasive aura", RuleId::Evasive},
        {"evasiveaura", RuleId::Evasive},
        {"steadfast aura", RuleId::Steadfast},
        {"steadfastaura", RuleId::Steadfast},
        {"ferocious aura", RuleId::Ferocious},
        {"ferociousaura", RuleId::Ferocious},
        {"lacerate aura", RuleId::Lacerate},
        {"lacerateaura", RuleId::Lacerate},
        {"mischievous aura", RuleId::Mischievous},
        {"mischievousaura", RuleId::Mischievous},
        {"scrapper aura", RuleId::Scrapper},
        {"scrapperaura", RuleId::Scrapper},

        // === Category C: Movement Bonus Auras ===
        {"scurry aura", RuleId::Scurry},
        {"scurryaura", RuleId::Scurry},
        {"darkborn aura", RuleId::Darkborn},
        {"darkbornaura", RuleId::Darkborn},
        {"lustbound aura", RuleId::Lustbound},
        {"lustboundaura", RuleId::Lustbound},
        {"highborn aura", RuleId::Highborn},
        {"highbornaura", RuleId::Highborn},
        {"hit & run shooter aura", RuleId::HitAndRunShooter},
        {"hit and run shooter aura", RuleId::HitAndRunShooter},
        {"hitandrunshooteraura", RuleId::HitAndRunShooter},

        // === Category D: Defense Modifiers ===
        {"fortified", RuleId::Fortified},
        {"guardian", RuleId::Guardian},
        {"guardian boost", RuleId::GuardianBoost},
        {"guardianboost", RuleId::GuardianBoost},
        {"sturdy", RuleId::Sturdy},
        {"knightborn", RuleId::Knightborn},
        {"plaguebound", RuleId::Plaguebound},
        {"changebound", RuleId::Changebound},

        // === Category D: Defense Modifier Auras ===
        {"fortified aura", RuleId::Fortified},
        {"fortifiedaura", RuleId::Fortified},
        {"guardian aura", RuleId::Guardian},
        {"guardianaura", RuleId::Guardian},
        {"guardian boost aura", RuleId::GuardianBoost},
        {"guardianboostaura", RuleId::GuardianBoost},
        {"sturdy aura", RuleId::Sturdy},
        {"sturdyaura", RuleId::Sturdy},
        {"sturdy boost aura", RuleId::Sturdy},
        {"sturdyboostaura", RuleId::Sturdy},
        {"changebound aura", RuleId::Changebound},
        {"changeboundaura", RuleId::Changebound},
        // Note: "changebound boost aura" maps to ChangeboundBoostAura in Category R
        {"machine-fog", RuleId::Changebound},
        {"machinefog", RuleId::Changebound},
        {"machine-fog aura", RuleId::Changebound},
        {"machinefogaura", RuleId::Changebound},

        // === Category E: Extra Attack Generation & Distance-based Combat ===
        {"bloodborn", RuleId::Bloodborn},
        {"clan warrior", RuleId::Bloodborn},
        {"clanwarrior", RuleId::Bloodborn},
        {"primal", RuleId::Bloodborn},
        {"targeting visor", RuleId::TargetingVisor},
        {"targetingvisor", RuleId::TargetingVisor},
        {"havocbound", RuleId::Havocbound},
        {"warbound", RuleId::Warbound},
        {"infected", RuleId::Warbound},
        {"brutal fighter", RuleId::BrutalFighter},
        {"brutalfighter", RuleId::BrutalFighter},

        // === Category E: Aura Mappings ===
        {"bloodborn aura", RuleId::Bloodborn},
        {"bloodbornaura", RuleId::Bloodborn},
        {"clan warrior aura", RuleId::Bloodborn},
        {"clanwarrioraura", RuleId::Bloodborn},
        {"primal aura", RuleId::Bloodborn},
        {"primalaura", RuleId::Bloodborn},
        {"targeting visor aura", RuleId::TargetingVisor},
        {"targetingvisoraura", RuleId::TargetingVisor},
        {"targeting visor boost aura", RuleId::TargetingVisor},
        {"targetingvisorboostaura", RuleId::TargetingVisor},
        {"havocbound aura", RuleId::Havocbound},
        {"havocboundaura", RuleId::Havocbound},
        {"havocbound boost aura", RuleId::Havocbound},
        {"havocboundboostaura", RuleId::Havocbound},
        {"warbound aura", RuleId::Warbound},
        {"warboundaura", RuleId::Warbound},
        {"warbound boost aura", RuleId::Warbound},
        {"warboundboostaura", RuleId::Warbound},
        {"infected aura", RuleId::Warbound},
        {"infectedaura", RuleId::Warbound},
        {"infected boost aura", RuleId::Warbound},
        {"infectedboostaura", RuleId::Warbound},
        {"brutal fighter aura", RuleId::BrutalFighter},
        {"brutalfighteraura", RuleId::BrutalFighter},

        // === Category F: Combat Choice & Retaliation ===
        {"unpredictable", RuleId::Unpredictable},
        {"unpredictable fighter", RuleId::UnpredictableFighter},
        {"unpredictablefighter", RuleId::UnpredictableFighter},
        {"unpredictable shooter", RuleId::UnpredictableShooter},
        {"unpredictableshooter", RuleId::UnpredictableShooter},
        {"retaliate", RuleId::Retaliate},
        {"deathstrike", RuleId::Deathstrike},

        // === Category F: Aliases to existing rules ===
        {"self-repair", RuleId::Plaguebound},
        {"selfrepair", RuleId::Plaguebound},
        {"self repair", RuleId::Plaguebound},
        {"reinforced", RuleId::Guardian},
        {"honor code", RuleId::Steadfast},
        {"honorcode", RuleId::Steadfast},

        // === Category F: Aura Mappings ===
        {"unpredictable aura", RuleId::Unpredictable},
        {"unpredictableaura", RuleId::Unpredictable},
        {"unpredictable fighter aura", RuleId::UnpredictableFighter},
        {"unpredictablefighteraura", RuleId::UnpredictableFighter},
        {"unpredictable shooter aura", RuleId::UnpredictableShooter},
        {"unpredictableshooter aura", RuleId::UnpredictableShooter},
        {"unpredictableshooterura", RuleId::UnpredictableShooter},
        {"self-repair aura", RuleId::Plaguebound},
        {"selfrepair aura", RuleId::Plaguebound},
        {"selfrepairura", RuleId::Plaguebound},
        {"self-repair boost aura", RuleId::Plaguebound},
        {"selfrepairboostaura", RuleId::Plaguebound},
        {"reinforced aura", RuleId::Guardian},
        {"reinforcedaura", RuleId::Guardian},

        // === Category G: Enhanced Combat Modifiers & Boost Rules ===
        {"ferocious boost", RuleId::FerociousBoost},
        {"ferociousboost", RuleId::FerociousBoost},
        {"changebound boost", RuleId::ChangeboundBoost},
        {"changeboundboost", RuleId::ChangeboundBoost},
        {"warbound boost", RuleId::WarboundBoost},
        {"warboundboost", RuleId::WarboundBoost},
        {"plaguebound boost", RuleId::PlaegueboundBoost},
        {"plagueboundboost", RuleId::PlaegueboundBoost},
        {"lustbound boost", RuleId::LustboundBoost},
        {"lustboundboost", RuleId::LustboundBoost},
        {"melee slayer", RuleId::MeleeSlayer},
        {"meleeslayer", RuleId::MeleeSlayer},
        {"heavy impact", RuleId::HeavyImpact},
        {"heavyimpact", RuleId::HeavyImpact},
        {"watchborn", RuleId::Watchborn},

        // === Category G: Aura Mappings ===
        {"ferocious boost aura", RuleId::FerociousBoost},
        {"ferociousboostaura", RuleId::FerociousBoost},
        {"changebound boost aura", RuleId::ChangeboundBoost},
        {"changeboundboostaura", RuleId::ChangeboundBoost},
        {"warbound boost aura", RuleId::WarboundBoost},
        {"warboundboostaura", RuleId::WarboundBoost},
        {"plaguebound boost aura", RuleId::PlaegueboundBoost},
        {"plagueboundboostaura", RuleId::PlaegueboundBoost},
        {"lustbound boost aura", RuleId::LustboundBoost},
        {"lustboundboostaura", RuleId::LustboundBoost},
        {"melee slayer aura", RuleId::MeleeSlayer},
        {"meleeslayeraura", RuleId::MeleeSlayer},
        {"heavy impact aura", RuleId::HeavyImpact},
        {"heavyimpactaura", RuleId::HeavyImpact},
        {"watchborn aura", RuleId::Watchborn},
        {"watchbornaura", RuleId::Watchborn},

        // === Category H: Dice-Based Special Attacks & Post-Combat Movement ===
        {"crush", RuleId::Crush},
        {"ravage", RuleId::Ravage},
        {"hazardous", RuleId::Hazardous},
        {"quake when shooting", RuleId::QuakeWhenShooting},
        {"quakewhenshooting", RuleId::QuakeWhenShooting},
        {"harassing", RuleId::Harassing},
        {"guerrilla", RuleId::Guerrilla},

        // === Category H: Aura Mappings ===
        {"crush aura", RuleId::Crush},
        {"crushaura", RuleId::Crush},
        {"ravage aura", RuleId::Ravage},
        {"ravageaura", RuleId::Ravage},
        {"hazardous aura", RuleId::Hazardous},
        {"hazardousaura", RuleId::Hazardous},
        {"quake when shooting aura", RuleId::QuakeWhenShooting},
        {"quakewhenspootingaura", RuleId::QuakeWhenShooting},
        {"harassing aura", RuleId::Harassing},
        {"harassingaura", RuleId::Harassing},
        {"harassing boost aura", RuleId::Harassing},
        {"harassingboostaura", RuleId::Harassing},
        {"guerrilla aura", RuleId::Guerrilla},
        {"guerrillaaura", RuleId::Guerrilla},
        {"guerrilla boost aura", RuleId::Guerrilla},
        {"guerrillaboostaura", RuleId::Guerrilla},

        // === Category I: Aura Rules ===
        {"versatile reach aura", RuleId::VersatileReachAura},
        {"versatilereachaura", RuleId::VersatileReachAura},
        {"unpredictable fighter aura", RuleId::UnpredictableFighterAura},
        {"unpredictablefighteraura", RuleId::UnpredictableFighterAura},
        {"point-blank piercing aura", RuleId::PointBlankPiercingAura},
        {"pointblankpiercingaura", RuleId::PointBlankPiercingAura},
        {"ranged slayer aura", RuleId::RangedSlayerAura},
        {"rangedslayeraura", RuleId::RangedSlayerAura},
        {"targeting visor boost aura", RuleId::TargetingVisorBoostAura},
        {"targetingvisorboostaura", RuleId::TargetingVisorBoostAura},
        {"piercing hunter aura", RuleId::PiercingHunterAura},
        {"piercinghunteraura", RuleId::PiercingHunterAura},
        {"clan warrior boost aura", RuleId::ClanWarriorBoostAura},
        {"clanwarriorboostaura", RuleId::ClanWarriorBoostAura},
        {"precision fighter aura", RuleId::PrecisionFighterAura},
        {"precisionfighteraura", RuleId::PrecisionFighterAura},
        {"mischievous boost aura", RuleId::MischievousBoostAura},
        {"mischievousboostaura", RuleId::MischievousBoostAura},
        {"quick shot aura", RuleId::QuickShot},
        {"quickshotaura", RuleId::QuickShot},
        {"havocbound boost aura", RuleId::HavocboundBoostAura},
        {"havocboundboostaura", RuleId::HavocboundBoostAura},
        {"warbound boost aura", RuleId::WarboundBoostAura},
        {"warboundboostaura", RuleId::WarboundBoostAura},
        {"infected boost aura", RuleId::InfectedBoostAura},
        {"infectedboostaura", RuleId::InfectedBoostAura},
        {"unpredictable shooter aura", RuleId::UnpredictableShooterAura},
        {"unpredictableshooteraura", RuleId::UnpredictableShooterAura},
        {"scrapper boost aura", RuleId::ScrapperBoostAura},
        {"scrapperboostaura", RuleId::ScrapperBoostAura},
        {"ferocious boost aura", RuleId::FerociousBoostAura},
        {"ferociousboostaura", RuleId::FerociousBoostAura},
        {"piercing fighter aura", RuleId::PiercingFighterAura},
        {"piercingfighteraura", RuleId::PiercingFighterAura},
        {"precision charge aura", RuleId::PrecisionChargeAura},
        {"precisionchargeaura", RuleId::PrecisionChargeAura},
        {"grounded precision aura", RuleId::GroundedPrecisionAura},
        {"groundedprecisionaura", RuleId::GroundedPrecisionAura},
        {"melee slayer aura", RuleId::MeleeSlayerAura},
        {"meleeslayeraura", RuleId::MeleeSlayerAura},
        {"piercing shooter aura", RuleId::PiercingShooterAura},
        {"piercingshooteraura", RuleId::PiercingShooterAura},

        // === Category J: Buff Rules ===
        {"righteous fury", RuleId::RighteousFury},
        {"righteousfury", RuleId::RighteousFury},
        {"precision fighter buff", RuleId::PrecisionFighterBuff},
        {"precisionfighterbuff", RuleId::PrecisionFighterBuff},
        {"precision shooter buff", RuleId::PrecisionShooterBuff},
        {"precisionshooterbuff", RuleId::PrecisionShooterBuff},
        {"primal boost buff", RuleId::PrimalBoostBuff},
        {"primalboostbuff", RuleId::PrimalBoostBuff},
        {"precision attacks buff", RuleId::PrecisionAttacksBuff},
        {"precisionattacksbuff", RuleId::PrecisionAttacksBuff},

        // === Category K: Mark Rules ===
        {"unstoppable shooting mark", RuleId::UnstoppableShootingMark},
        {"unstoppableshootingmark", RuleId::UnstoppableShootingMark},
        {"piercing shooting mark", RuleId::PiercingShootingMark},
        {"piercingshootingmark", RuleId::PiercingShootingMark},
        {"slayer mark", RuleId::SlayerMark},
        {"slayermark", RuleId::SlayerMark},
        {"relentless mark", RuleId::RelentlessMark},
        {"relentlessmark", RuleId::RelentlessMark},
        {"rending in melee mark", RuleId::RendingInMeleeMark},
        {"rendinginmeleemark", RuleId::RendingInMeleeMark},
        {"furious mark", RuleId::FuriousMark},
        {"furiousmark", RuleId::FuriousMark},
        {"indirect mark", RuleId::IndirectMark},
        {"indirectmark", RuleId::IndirectMark},
        {"precision shooting mark", RuleId::PrecisionShootingMark},
        {"precisionshootingmark", RuleId::PrecisionShootingMark},
        {"quick shot mark", RuleId::QuickShotMark},
        {"quickshotmark", RuleId::QuickShotMark},

        // === Category L: Debuff Rules ===
        {"unwieldy debuff", RuleId::UnwieldyDebuff},
        {"unwieldydebuff", RuleId::UnwieldyDebuff},
        {"precision debuff", RuleId::PrecisionDebuff},
        {"precisiondebuff", RuleId::PrecisionDebuff},
        {"piercing shooting debuff", RuleId::PiercingShootingDebuff},
        {"piercingshootingdebuff", RuleId::PiercingShootingDebuff},

        // === Category M: Scaling/Frenzy/Growth Rules ===
        {"piercing growth", RuleId::PiercingGrowth},
        {"piercinggrowth", RuleId::PiercingGrowth},
        {"ruinous frenzy", RuleId::RuinousFrenzy},
        {"ruinousfrenzy", RuleId::RuinousFrenzy},
        {"devastating frenzy", RuleId::DevastatingFrenzy},
        {"devastatingfrenzy", RuleId::DevastatingFrenzy},
        {"precision growth", RuleId::PrecisionGrowth},
        {"precisiongrowth", RuleId::PrecisionGrowth},
        {"destructive frenzy", RuleId::DestructiveFrenzy},
        {"destructivefrenzy", RuleId::DestructiveFrenzy},

        // === Category N: Storm AoE Rules ===
        {"storm of change", RuleId::StormOfChange},
        {"stormofchange", RuleId::StormOfChange},
        {"storm of lust", RuleId::StormOfLust},
        {"stormoflust", RuleId::StormOfLust},
        {"storm of plague", RuleId::StormOfPlague},
        {"stormofplague", RuleId::StormOfPlague},
        {"storm of war", RuleId::StormOfWar},
        {"stormofwar", RuleId::StormOfWar},

        // === Category O: Special Combat Rules ===
        {"breath attack", RuleId::BreathAttack},
        {"breathattack", RuleId::BreathAttack},
        {"increased shooting range", RuleId::IncreasedShootingRange},
        {"increasedshootingrange", RuleId::IncreasedShootingRange},
        {"regenerative strength", RuleId::RegenerativeStrength},
        {"regenerativestrength", RuleId::RegenerativeStrength},
        {"strafing", RuleId::Strafing},
        {"surprise attack", RuleId::SurpriseAttack},
        {"surpriseattack", RuleId::SurpriseAttack},
        {"takedown strike", RuleId::TakedownStrike},
        {"takedownstrike", RuleId::TakedownStrike},
        {"instinctive", RuleId::Instinctive},
        {"crossing attack", RuleId::CrossingAttack},
        {"crossingattack", RuleId::CrossingAttack},
        {"quick readjustment", RuleId::QuickReadjustment},
        {"quickreadjustment", RuleId::QuickReadjustment},
        {"crossing strike", RuleId::CrossingStrike},
        {"crossingstrike", RuleId::CrossingStrike},
        {"surprise piercing shot", RuleId::SurprisePiercingShot},
        {"surprisepiercingshot", RuleId::SurprisePiercingShot},
        {"mind wound", RuleId::MindWound},
        {"mindwound", RuleId::MindWound},
        {"mobile artillery", RuleId::MobileArtillery},
        {"mobileartillery", RuleId::MobileArtillery},
        {"vengeance", RuleId::Vengeance},

        // === Category P: Activation Rules ===
        {"martial prowess", RuleId::MartialProwess},
        {"martialprowess", RuleId::MartialProwess},
        {"coordinate", RuleId::Coordinate},
        {"inquisitorial agent", RuleId::InquisitorialAgent},
        {"inquisitorialagent", RuleId::InquisitorialAgent},
        {"delayed action", RuleId::DelayedAction},
        {"delayedaction", RuleId::DelayedAction},

        // === Category Q: Remaining Boost Auras ===
        {"sturdy boost aura", RuleId::SturdyBoostAura},
        {"sturdyboostaura", RuleId::SturdyBoostAura},
        {"versatile defense aura", RuleId::VersatileDefenseAura},
        {"versatiledefenseaura", RuleId::VersatileDefenseAura},
        {"changebound boost aura", RuleId::ChangeboundBoostAura},
        {"changeboundboostaura", RuleId::ChangeboundBoostAura},
        {"plaguebound boost aura", RuleId::PlageboundBoostAura},
        {"plageboundboostaura", RuleId::PlageboundBoostAura},
        {"defensive growth aura", RuleId::DefensiveGrowthAura},
        {"defensivegrowthaura", RuleId::DefensiveGrowthAura},
        {"machine-fog boost aura", RuleId::MachineFogBoostAura},
        {"machinefogboostaura", RuleId::MachineFogBoostAura},
        {"reanimation", RuleId::ReanimationAura},
        {"reanimation aura", RuleId::ReanimationAura},
        {"reanimationaura", RuleId::ReanimationAura},
        {"grounded reinforcement aura", RuleId::GroundedReinforcementAura},
        {"groundedreinforcementaura", RuleId::GroundedReinforcementAura},
        {"devout boost aura", RuleId::DevoutBoostAura},
        {"devoutboostaura", RuleId::DevoutBoostAura},
        {"courage aura", RuleId::CourageAura},
        {"courageaura", RuleId::CourageAura},
        {"hold the line boost aura", RuleId::HoldTheLineBoostAura},
        {"holdthelineboostaura", RuleId::HoldTheLineBoostAura},
        {"rapid rush aura", RuleId::RapidRush},
        {"rapid rush", RuleId::RapidRush},
        {"rapidrushaura", RuleId::RapidRushAura},
        {"harassing boost aura", RuleId::HarassingBoostAura},
        {"harassingboostaura", RuleId::HarassingBoostAura},
        {"swift aura", RuleId::Swift},
        {"swiftaura", RuleId::Swift},
        {"rapid blink boost aura", RuleId::RapidBlinkBoostAura},
        {"rapidblinkboostaura", RuleId::RapidBlinkBoostAura},
        {"lustbound boost aura", RuleId::LustboundBoostAura},
        {"lustboundboostaura", RuleId::LustboundBoostAura},
        {"highborn boost aura", RuleId::HighbornBoostAura},
        {"highbornboostaura", RuleId::HighbornBoostAura},
        {"speed feat aura", RuleId::SpeedFeatAura},
        {"speedfeataura", RuleId::SpeedFeatAura},
        {"scurry boost aura", RuleId::ScurryBoostAura},
        {"scurryboostaura", RuleId::ScurryBoostAura},
        {"guerrilla boost aura", RuleId::GuerrillaBoostAura},
        {"guerrillaboostaura", RuleId::GuerrillaBoostAura},

        // === Category R: Remaining Buffs ===
        {"stealth buff", RuleId::StealthBuff},
        {"stealthbuff", RuleId::StealthBuff},
        {"protective dome", RuleId::ProtectiveDome},
        {"protectivedome", RuleId::ProtectiveDome},
        {"guarded buff", RuleId::Sturdy},
        {"guardedbuff", RuleId::Sturdy},
        {"entrenched buff", RuleId::EntrenchedBuff},
        {"entrenchedbuff", RuleId::EntrenchedBuff},
        {"self-repair boost buff", RuleId::SelfRepairBoostBuff},
        {"selfrepairboostbuff", RuleId::SelfRepairBoostBuff},
        {"courage buff", RuleId::CourageBuff},
        {"couragebuff", RuleId::CourageBuff},
        {"steadfast buff", RuleId::SteadfastBuff},
        {"steadfastbuff", RuleId::SteadfastBuff},
        {"swift buff", RuleId::Swift},
        {"swiftbuff", RuleId::Swift},
        {"extended buff range", RuleId::ExtendedBuffRange},
        {"extendedbuffrange", RuleId::ExtendedBuffRange},
        {"casting buff", RuleId::CastingBuff},
        {"castingbuff", RuleId::CastingBuff},

        // === Category S: Remaining Debuffs ===
        {"fatigue debuff", RuleId::FatigueDebuff},
        {"fatiguedebuff", RuleId::FatigueDebuff},
        {"defense debuff", RuleId::DefenseDebuff},
        {"defensedebuff", RuleId::DefenseDebuff},
        {"morale debuff", RuleId::MoraleDebuff},
        {"moraledebuff", RuleId::MoraleDebuff},
        {"speed debuff", RuleId::SpeedDebuff},
        {"speeddebuff", RuleId::SpeedDebuff},
        {"dangerous terrain debuff", RuleId::DangerousTerrainDebuff},
        {"dangerousterraindebuff", RuleId::DangerousTerrainDebuff},
        {"mind control", RuleId::MindControl},
        {"mindcontrol", RuleId::MindControl},
        {"difficult terrain debuff", RuleId::DifficultTerrainDebuff},
        {"difficultterraindebuff", RuleId::DifficultTerrainDebuff},
        {"casting debuff", RuleId::CastingDebuff},
        {"castingdebuff", RuleId::CastingDebuff},

        // === Category T: Defense/Growth Rules ===
        {"fortified growth", RuleId::FortifiedGrowth},
        {"fortifiedgrowth", RuleId::FortifiedGrowth},
        {"grounded stealth", RuleId::GroundedStealth},
        {"groundedstealth", RuleId::GroundedStealth},
        {"protection feat", RuleId::ProtectionFeat},
        {"protectionfeat", RuleId::ProtectionFeat},

        // === Category U: Deployment Rules ===
        {"infiltrate", RuleId::Infiltrate},
        {"spawn", RuleId::Spawn},
        {"re-deployment", RuleId::ReDeployment},
        {"redeployment", RuleId::ReDeployment},
        {"rapid ambush", RuleId::RapidAmbush},
        {"rapidambush", RuleId::RapidAmbush},
        {"ambush beacon", RuleId::AmbushBeacon},
        {"ambushbeacon", RuleId::AmbushBeacon},
        {"ambush re-deployment", RuleId::AmbushReDeployment},
        {"ambushredeployment", RuleId::AmbushReDeployment},
        {"repel ambushers", RuleId::RepelAmbushers},
        {"repelambushers", RuleId::RepelAmbushers},
        {"reinforcement", RuleId::Reinforcement},
        {"fanatic", RuleId::Fanatic},
        {"split", RuleId::Split},

        // === Category V: Movement Rules ===
        {"teleport", RuleId::Teleport},
        {"wolfborn", RuleId::Wolfborn},
        {"hit & run shooter", RuleId::HitAndRunShooter},
        {"hitandrunshooter", RuleId::HitAndRunShooter},
        {"hit and run shooter", RuleId::HitAndRunShooter},
        {"rapid blink", RuleId::RapidBlink},
        {"rapidblink", RuleId::RapidBlink},
        {"bounding", RuleId::Bounding},

        // === Category W: Faction/Morale/Misc ===
        {"devout boost", RuleId::DevoutBoost},
        {"devoutboost", RuleId::DevoutBoost},
        {"mend", RuleId::Mend},
        {"hive bond", RuleId::HiveBond},
        {"hivebond", RuleId::HiveBond},
        {"re-position artillery", RuleId::RePositionArtillery},
        {"repositionartillery", RuleId::RePositionArtillery},

        // === Category X: Spell & Targeting Rules ===
        {"caster group", RuleId::CasterGroup},
        {"castergroup", RuleId::CasterGroup},
        {"spell conduit", RuleId::SpellConduit},
        {"spellconduit", RuleId::SpellConduit},
        {"spell accumulator", RuleId::SpellAccumulator},
        {"spellaccumulator", RuleId::SpellAccumulator},
        {"precision target", RuleId::PrecisionTarget},
        {"precisiontarget", RuleId::PrecisionTarget},
        {"piercing target", RuleId::PiercingTarget},
        {"piercingtarget", RuleId::PiercingTarget},
        {"precision spotter", RuleId::PrecisionSpotter},
        {"precisionspotter", RuleId::PrecisionSpotter},
        {"piercing spotter", RuleId::PiercingSpotter},
        {"piercingspotter", RuleId::PiercingSpotter},
        {"precision tag", RuleId::PrecisionTag},
        {"precisiontag", RuleId::PrecisionTag},
        {"piercing tag", RuleId::PiercingTag},
        {"piercingtag", RuleId::PiercingTag},
        // v3.6.1 rules added in the Dec 2026 special rules review.
        {"assault", RuleId::Assault},
        {"pierce", RuleId::Pierce},
        {"scourge", RuleId::Scourge},
        {"unwieldy", RuleId::Unwieldy},
        {"parry", RuleId::Parry},
        {"artillery", RuleId::Artillery},
        {"musician", RuleId::Musician},
        {"fatigue debuff", RuleId::FatigueDebuff},
        {"fatiguedebuff", RuleId::FatigueDebuff},
        // v3.6.1 names that reuse existing logic (special rules review, Dec 2026).
        {"enhanced darkborn aura", RuleId::EnhancedDarkborn},
        {"enhanceddarkbornaura", RuleId::EnhancedDarkborn},
        {"enhanced plaguebound aura", RuleId::EnhancedPlaguebound},
        {"enhancedplagueboundaura", RuleId::EnhancedPlaguebound},
        {"enhanced wolfborn aura", RuleId::EnhancedWolfborn},
        {"enhancedwolfbornaura", RuleId::EnhancedWolfborn},
        {"enhanced lustbound aura", RuleId::EnhancedLustbound},
        {"enhancedlustboundaura", RuleId::EnhancedLustbound},
        {"enhanced warbound aura", RuleId::EnhancedWarbound},
        {"enhancedwarboundaura", RuleId::EnhancedWarbound},
        {"enhanced bloodborn aura", RuleId::EnhancedBloodborn},
        {"enhancedbloodbornaura", RuleId::EnhancedBloodborn},
        {"enhanced knightborn aura", RuleId::EnhancedKnightborn},
        {"enhancedknightbornaura", RuleId::EnhancedKnightborn},
        {"enhanced watchborn aura", RuleId::EnhancedWatchborn},
        {"enhancedwatchbornaura", RuleId::EnhancedWatchborn},
        {"enhanced changebound aura", RuleId::EnhancedChangebound},
        {"enhancedchangeboundaura", RuleId::EnhancedChangebound},
        {"enhanced sturdy aura", RuleId::EnhancedSturdy},
        {"enhancedsturdyaura", RuleId::EnhancedSturdy},
        {"enhanced ferocious aura", RuleId::EnhancedFerocious},
        {"enhancedferociousaura", RuleId::EnhancedFerocious},
        {"enhanced infected aura", RuleId::EnhancedWarbound},
        {"enhancedinfectedaura", RuleId::EnhancedWarbound},
        {"enhanced scurry aura", RuleId::EnhancedScurry},
        {"enhancedscurryaura", RuleId::EnhancedScurry},
        {"enhanced devout aura", RuleId::EnhancedDevout},
        {"enhanceddevoutaura", RuleId::EnhancedDevout},
        {"enhanced guerrilla aura", RuleId::EnhancedHarassing},
        {"enhancedguerrillaaura", RuleId::EnhancedHarassing},
        {"enhanced scrapper aura", RuleId::EnhancedScrapper},
        {"enhancedscrapperaura", RuleId::EnhancedScrapper},
        {"enhanced clan warrior aura", RuleId::EnhancedBloodborn},
        {"enhancedclanwarrioraura", RuleId::EnhancedBloodborn},
        {"enhanced machine-fog aura", RuleId::EnhancedChangebound},
        {"enhancedmachine-fogaura", RuleId::EnhancedChangebound},
        {"enhanced shadowborn aura", RuleId::EnhancedShadowborn},
        {"enhancedshadowbornaura", RuleId::EnhancedShadowborn},
        {"enhanced rapid blink aura", RuleId::EnhancedRapidBlink},
        {"enhancedrapidblinkaura", RuleId::EnhancedRapidBlink},
        {"enhanced guardian aura", RuleId::EnhancedGuardian},
        {"enhancedguardianaura", RuleId::EnhancedGuardian},
        {"enhanced harassing aura", RuleId::EnhancedHarassing},
        {"enhancedharassingaura", RuleId::EnhancedHarassing},
        {"enhanced targeting visor aura", RuleId::EnhancedTargetingVisor},
        {"enhancedtargetingvisoraura", RuleId::EnhancedTargetingVisor},
        {"enhanced havocbound aura", RuleId::EnhancedHavocbound},
        {"enhancedhavocboundaura", RuleId::EnhancedHavocbound},
        {"enhanced mischievous aura", RuleId::EnhancedMischievous},
        {"enhancedmischievousaura", RuleId::EnhancedMischievous},
        {"enhanced hold the line aura", RuleId::EnhancedHoldTheLine},
        {"enhancedholdthelineaura", RuleId::EnhancedHoldTheLine},
        {"enhanced hive bond aura", RuleId::EnhancedHiveBond},
        {"enhancedhivebondaura", RuleId::EnhancedHiveBond},
        {"enhanced highborn aura", RuleId::EnhancedHighborn},
        {"enhancedhighbornaura", RuleId::EnhancedHighborn},
        {"enhanced guerrilla", RuleId::EnhancedHarassing},
        {"enhancedguerrilla", RuleId::EnhancedHarassing},
        {"enhanced primal buff", RuleId::EnhancedBloodborn},
        {"enhancedprimalbuff", RuleId::EnhancedBloodborn},
        {"enhanced self-repair buff", RuleId::EnhancedPlaguebound},
        {"enhancedself-repairbuff", RuleId::EnhancedPlaguebound},
        {"enhanced shadowborn buff", RuleId::EnhancedShadowborn},
        {"enhancedshadowbornbuff", RuleId::EnhancedShadowborn},
        {"teleport aura", RuleId::Teleport},
        {"teleportaura", RuleId::Teleport},
        {"infiltrate aura", RuleId::Infiltrate},
        {"infiltrateaura", RuleId::Infiltrate},
        {"dash aura", RuleId::Dash},
        {"dashaura", RuleId::Dash},
        {"bounding aura", RuleId::Bounding},
        {"boundingaura", RuleId::Bounding},
        {"predator aura", RuleId::Predator},
        {"predatoraura", RuleId::Predator},
        {"predator shooter aura", RuleId::PredatorShooter},
        {"predatorshooteraura", RuleId::PredatorShooter},
        {"piercing charge aura", RuleId::PiercingCharge},
        {"piercingchargeaura", RuleId::PiercingCharge},
        {"piercing marksman aura", RuleId::PiercingMarksman},
        {"piercingmarksmanaura", RuleId::PiercingMarksman},
        {"protected aura", RuleId::Protected},
        {"protectedaura", RuleId::Protected},
        {"protection feat aura", RuleId::ProtectionFeat},
        {"protectionfeataura", RuleId::ProtectionFeat},
        {"screened aura", RuleId::Changebound},
        {"screenedaura", RuleId::Changebound},
        {"spell resistance aura", RuleId::SpellResistance},
        {"spellresistanceaura", RuleId::SpellResistance},
        {"increased shooting range aura", RuleId::IncreasedShootingRange},
        {"increasedshootingrangeaura", RuleId::IncreasedShootingRange},
        {"rending in melee", RuleId::Rending},
        {"rendinginmelee", RuleId::Rending},
        {"counter in melee", RuleId::Counter},
        {"counterinmelee", RuleId::Counter},
        {"unstoppable in melee", RuleId::Unstoppable},
        {"unstoppableinmelee", RuleId::Unstoppable},
        {"unstoppable when shooting", RuleId::Unstoppable},
        {"unstoppablewhenshooting", RuleId::Unstoppable},
        {"shred in melee", RuleId::Shred},
        {"shredinmelee", RuleId::Shred},
        {"shred when shooting", RuleId::Shred},
        {"shredwhenshooting", RuleId::Shred},
        {"rapid rush buff", RuleId::RapidRush},
        {"rapidrushbuff", RuleId::RapidRush},
        {"thrust in melee buff", RuleId::Thrust},
        {"thrustinmeleebuff", RuleId::Thrust},
        {"counter in melee buff", RuleId::Counter},
        {"counterinmeleebuff", RuleId::Counter},
        {"furious buff", RuleId::Furious},
        {"furiousbuff", RuleId::Furious},
        {"bane in melee buff", RuleId::Bane},
        {"baneinmeleebuff", RuleId::Bane},
        {"regeneration buff", RuleId::Regeneration},
        {"regenerationbuff", RuleId::Regeneration},
        {"no retreat buff", RuleId::NoRetreat},
        {"noretreatbuff", RuleId::NoRetreat},
        {"increased shooting range buff", RuleId::IncreasedShootingRange},
        {"increasedshootingrangebuff", RuleId::IncreasedShootingRange},
        {"unstoppable mark", RuleId::Unstoppable},
        {"unstoppablemark", RuleId::Unstoppable},
        {"rending mark", RuleId::Rending},
        {"rendingmark", RuleId::Rending},
        {"shred mark", RuleId::Shred},
        {"shredmark", RuleId::Shred},
        {"bane mark", RuleId::Bane},
        {"banemark", RuleId::Bane},
        {"unpredictable shooter mark", RuleId::UnpredictableShooter},
        {"unpredictableshootermark", RuleId::UnpredictableShooter},
        {"precision fighting mark", RuleId::PrecisionFighter},
        {"precisionfightingmark", RuleId::PrecisionFighter},
        {"unpredictable fighter mark", RuleId::UnpredictableFighter},
        {"unpredictablefightermark", RuleId::UnpredictableFighter},
        {"increased shooting range mark", RuleId::IncreasedShootingRange},
        {"increasedshootingrangemark", RuleId::IncreasedShootingRange},
        {"unique hero", RuleId::Hero},
        {"uniquehero", RuleId::Hero},
        {"ignores regeneration", RuleId::IgnoresRegeneration},
        {"ignoresregeneration", RuleId::IgnoresRegeneration},
        {"bravery aura", RuleId::MoraleBoost},
        {"braveryaura", RuleId::MoraleBoost},
        {"bravery buff", RuleId::MoraleBoost},
        {"braverybuff", RuleId::MoraleBoost},
        {"banner", RuleId::Banner},
        {"piercing debuff", RuleId::PiercingDebuff},
        {"piercingdebuff", RuleId::PiercingDebuff},
        {"speed buff", RuleId::Fast},
        {"speedbuff", RuleId::Fast},
        {"speed feat", RuleId::SpeedFeatAura},
        {"speedfeat", RuleId::SpeedFeatAura},
        {"obliterate", RuleId::Obliterate},
        {"sergeant", RuleId::Sergeant},
        {"spell amplifier", RuleId::SpellAmplifier},
        {"spellamplifier", RuleId::SpellAmplifier},
        {"versatile defense", RuleId::VersatileDefenseAura},
        {"versatiledefense", RuleId::VersatileDefenseAura},
        {"rapid advance", RuleId::RapidAdvance},
        {"rapidadvance", RuleId::RapidAdvance},
        {"rapid advance aura", RuleId::RapidAdvance},
        {"rapidadvanceaura", RuleId::RapidAdvance},
        {"rapid advance buff", RuleId::RapidAdvance},
        {"rapidadvancebuff", RuleId::RapidAdvance},
    };
    return map;
}

// Rules about cover, terrain and transports. The simulation has none of these, so
// they are accepted with no effect instead of making the loadout unrankable.
inline bool excluded_noop_rule(std::string_view rule) {
    std::string token;
    for (unsigned char c : rule) {
        if (c == '(') break;
        if (!std::isspace(c)) token += static_cast<char>(std::tolower(c));
    }
    return token == "ignorescover" || token == "ignorescoverwhenshooting" || token == "transport" ||
           token == "groundeddefense" || token == "groundeddefenseaura" || token == "groundedevasion";
}

inline std::optional<CompactRule> UnitParser::parse_rule(std::string_view rule_str) {
    auto trimmed = trim(rule_str);
    if (trimmed.empty()) return std::nullopt;

    std::string rule_name;
    u8 value = 0;

    // Check for value in parentheses: "RuleName(X)"
    auto paren_pos = trimmed.find('(');
    if (paren_pos != std::string_view::npos) {
        rule_name = std::string(trimmed.substr(0, paren_pos));
        auto close_pos = trimmed.rfind(')');
        if (close_pos != trimmed.size()-1) return std::nullopt;
        if (close_pos != std::string_view::npos) {
            auto value_str = trimmed.substr(paren_pos + 1, close_pos - paren_pos - 1);
            if (value_str.empty()) return std::nullopt;
            if (std::isdigit(static_cast<unsigned char>(value_str.front())) ||
                value_str.front() == '+' || value_str.front() == '-') {
                try {
                    size_t parsed = 0;
                    const int number = std::stoi(std::string(value_str), &parsed);
                    if (number < 0 || number > 255 || parsed != value_str.size()) return std::nullopt;
                    value = static_cast<u8>(number);
                } catch (...) { return std::nullopt; }
            }
        } else {
            return std::nullopt;
        }
    } else {
        rule_name = std::string(trimmed);
    }

    // Normalize to lowercase
    std::transform(rule_name.begin(), rule_name.end(), rule_name.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    // Trim trailing spaces
    while (!rule_name.empty() && std::isspace(rule_name.back())) {
        rule_name.pop_back();
    }

    const auto& rule_map = get_rule_map();
    auto it = rule_map.find(rule_name);
    if (it != rule_map.end()) {
        if (!value && (it->second == RuleId::Tough || it->second == RuleId::Deadly ||
                       it->second == RuleId::Blast || it->second == RuleId::AP ||
                       it->second == RuleId::Casting)) return std::nullopt;
        return CompactRule(it->second, value);
    }

    return std::nullopt; // Unknown rule
}

inline bool UnitParser::some_models_rule(std::string_view token, Unit& unit) {
    if (token.empty() || !std::isdigit(static_cast<unsigned char>(token.front()))) return false;
    // Rules that the simulation applies model by model, or that need most models to have them.
    static const std::regex counted(
        R"(^(\d{1,2})x([a-z]+)(?:\((\d{1,2})\))?$)");
    static const std::unordered_map<std::string, RuleId> rules = {
        {"impact", RuleId::Impact}, {"heavyimpact", RuleId::HeavyImpact}, {"vengeance", RuleId::Vengeance},
        {"meleeslayer", RuleId::MeleeSlayer}, {"fortified", RuleId::Fortified},
        {"precisionspotter", RuleId::PrecisionSpotter}, {"piercingspotter", RuleId::PiercingSpotter},
        // One model of a squad has these, so a combined unit has two (Unit::holders). Only
        // full games have those, so a duel would play their casters and tokens as one.
        {"caster", RuleId::Casting}, {"sergeant", RuleId::Sergeant}, {"spellaccumulator", RuleId::SpellAccumulator},
        {"spelldrain", RuleId::SpellDrain}, {"precisiontag", RuleId::PrecisionTag}, {"piercingtag", RuleId::PiercingTag},
        {"precisiontarget", RuleId::PrecisionTarget}, {"piercingtarget", RuleId::PiercingTarget}};
    static const std::regex form(R"(^(\d{1,2})x(tough|defense)\((\d{1,2})\)$)");
    std::match_results<std::string_view::const_iterator> c;
    const bool matched = std::regex_match(token.begin(), token.end(), c, counted);
    if (matched && !c[3].matched)
        if (const auto single = find_single_use(c[2].str()); single && std::stoi(c[1].str())) {      // "2x Stealth Buff"
            unit.add_single_use(*single, static_cast<u8>(std::min<int>(std::stoi(c[1].str()), unit.model_count)));
            return true;
        }
    if (const auto known = matched ? rules.find(c[2].str()) : rules.end(); known != rules.end()) {
        const RuleId id = known->second;
        const int models = std::stoi(c[1].str()), value = c[3].matched ? std::stoi(c[3].str()) : 0;
        if (!models || unit.rule_count >= unit.rules.size()) return false;
        // On top of the same rule for the whole unit there is nothing to count.
        if (unit.has_rule(id) && !unit.some_models_only(id)) return true;
        if (!unit.has_rule(id)) unit.add_rule(id, static_cast<u8>(value));
        if (models < unit.model_count)
            for (auto& slot : unit.carried)
                if (slot.rule == RuleId::None) { slot = {id, static_cast<u8>(models)}; return true; }
        return models >= unit.model_count;
    }
    std::match_results<std::string_view::const_iterator> m;
    if (!std::regex_match(token.begin(), token.end(), m, form)) return false;
    const int holders = std::min<int>(std::stoi(m[1].str()), unit.model_count), value = std::stoi(m[3].str());
    if (!holders || !value) return false;
    if (m[2] == "tough") {
        // Several such rules mean different models. They are the last ones: a tougher
        // model is removed after the rest of its unit.
        int left = holders;
        for (int i = unit.model_count - 1; i >= 0 && left; --i) {
            if (unit.models[size_t(i)].tougher) continue;
            unit.models[size_t(i)].tough = static_cast<u8>(value);
            unit.models[size_t(i)].tougher = true;
            --left;
        }
        return true;
    }
    if (value < 2 || value > 6) return false;
    if (value < unit.defense && holders > unit.shield_count) {
        unit.shield_count = static_cast<u8>(holders);
        unit.shield_defense = static_cast<u8>(value);
    }
    return true;
}

// Rules with one RuleId for several names, where units can have two of them.
inline bool shares_its_id(RuleId id) {
    switch (id) {
        case RuleId::Changebound: case RuleId::Fortified: case RuleId::GoodShot: case RuleId::Plaguebound:
        case RuleId::Steadfast: case RuleId::Watchborn: case RuleId::Bloodborn: case RuleId::Warbound: return true;
        default: return false;
    }
}

inline void UnitParser::parse_rules(std::string_view rules_str, Unit& unit) {
    std::vector<std::pair<RuleId, std::string>> named;
    auto rules = split_respecting_parens(rules_str, ',');
    for (auto rule_sv : rules) {
        if (trim(rule_sv).empty() || trim(rule_sv) == "-") continue;
        // In 1v1 "this model and its unit" only grants to this loadout.
        // Materialize weapon-scoped auras once, after either parser has built profiles.
        std::string token;
        for (unsigned char c : rule_sv)
            if (!std::isspace(c)) token += static_cast<char>(std::tolower(c));
        if (token == "ignorescoveraura" || token == "ignorescoverwhenshootingaura")
            continue; // Cover is excluded. Ignoring cover must not impose Indirect.
        if (excluded_noop_rule(rule_sv)) continue;
        if (token == "aircraft") {
            // Aircraft can't seize or contest objectives, so they can't win this format.
            unit.reject_input("Aircraft (excluded: can't hold objectives)");
            continue;
        }
        // "1x Tough(3)", "2x Defense(3)": equipment that only that many of the models have.
        if (some_models_rule(token, unit)) continue;
        // Army Forge equipment such as Combat Shields grants "Defense(X)":
        // the model counts as having Defense X+. Apply it to the stat line.
        if (token.starts_with("defense(") && token.ends_with(")")) {
            const std::string digits = token.substr(8, token.size() - 9);
            if (!digits.empty() && digits.size() <= 1 && std::isdigit(static_cast<unsigned char>(digits[0]))) {
                const u8 def = static_cast<u8>(digits[0] - '0');
                if (def >= 2 && def <= 6) {
                    unit.defense = def;
                    for (u8 i = 0; i < unit.model_count; ++i) unit.models[i].defense = def;
                    continue;
                }
            }
        }
        if (token == "ravageaura") {
            // "This model and its unit get Ravage(+1)": add one to any Ravage it already has.
            const u8 current = unit.get_rule_value(RuleId::Ravage);
            if (current) {
                for (u8 i = 0; i < unit.rule_count; ++i)
                    if (unit.rules[i].id == RuleId::Ravage) unit.rules[i].value = static_cast<u8>(current + 1);
            } else if (unit.rule_count < unit.rules.size()) {
                unit.add_rule(RuleId::Ravage, 1);
            } else {
                unit.reject_input(rule_sv);
            }
            continue;
        }
        if (auto single = find_single_use(token)) {
            unit.add_single_use(*single);
            continue;
        }
        auto rule = parse_rule(rule_sv);
        // Weapon rules granted to the unit ("in Melee", "when Shooting")
        // live on the weapons they affect, because the resolver reads them per weapon.
        const bool melee_only = token.ends_with("inmeleeaura") || token.ends_with("inmelee");
        const bool ranged_only = token.ends_with("whenshootingaura") || token.ends_with("whenshooting");
        if (rule && (melee_only || ranged_only)) {
            for (u8 i = 0; i < unit.weapon_count; ++i) {
                auto& w = unit.weapons[i];
                if (w.is_melee() != melee_only || w.has_rule(rule->id)) continue;
                if (w.rule_count == w.rules.size()) unit.reject_input(rule_sv);
                else w.add_rule(rule->id,rule->value);
            }
            continue;
        }
        if (!rule || unit.rule_count >= unit.rules.size()) {
            unit.reject_input(rule_sv);
            continue;
        }
        // The same rule from two places: Caster ratings add up, of Fear the highest counts.
        if (rule->id == RuleId::Casting || rule->id == RuleId::Fear) {
            bool added = false;
            for (u8 i = 0; i < unit.rule_count; ++i)
                if (unit.rules[i].id == rule->id) {
                    unit.rules[i].value = rule->id == RuleId::Fear ? std::max(unit.rules[i].value, rule->value)
                        : static_cast<u8>(std::min(255, unit.rules[i].value + rule->value));
                    added = true;
                }
            if (added) continue;
        }
        if (shares_its_id(rule->id) && token.find("boost") == token.npos) {
            // An aura gives the rule it is named after.
            std::string plain = token.ends_with("aura") ? token.substr(0, token.size() - 4) : token;
            std::erase(plain, '-');
            const std::pair<RuleId, std::string> me{rule->id, plain};
            if (std::find(named.begin(), named.end(), me) == named.end()) {
                if (std::any_of(named.begin(), named.end(), [&](const auto& n) { return n.first == me.first; }))
                    for (RuleId& slot : unit.twice) if (slot == RuleId::None) { slot = me.first; break; }
                named.push_back(me);
            }
        }
        {
            unit.add_rule(rule->id, rule->value);

            // Handle special cases
            if (rule->id == RuleId::Tough) {
                // Set tough value on all models
                for (u8 i = 0; i < unit.model_count; ++i) {
                    if (!unit.models[i].tougher) unit.models[i].tough = rule->value;
                }
            } else if (rule->id == RuleId::Hero) {
                // Mark first model as hero (for single-model units)
                if (unit.model_count > 0) {
                    unit.models[0].is_hero = true;
                }
            }
        }
    }
}

inline std::optional<Weapon> UnitParser::parse_weapon(std::string_view weapon_str, Unit& owner) {
    auto trimmed = trim(weapon_str);
    if (trimmed.empty()) return std::nullopt;

    Weapon weapon;
    std::string_view remaining = trimmed;

    // Check for count prefix: "2x WeaponName" or "5x WeaponName"
    // Count represents how many models have this weapon
    u8 weapon_count = 1;
    static const std::regex count_re(R"(^(\d+)x\s+)");
    std::string remaining_str(remaining);
    std::smatch count_match;
    if (std::regex_search(remaining_str, count_match, count_re)) {
        if (count_match[1].length() > 3) {
            owner.reject_input("weapon count overflow");
            return std::nullopt;
        }
        const int count = std::stoi(count_match[1].str());
        if (count < 1 || count > 255) {
            owner.reject_input("weapon count overflow");
            return std::nullopt;
        }
        weapon_count = static_cast<u8>(count);
        remaining = remaining.substr(count_match[0].length());
    }

    // Check for range prefix: '24" WeaponName' or '12" WeaponName'
    static const std::regex range_re("^(\\d+)\"\\s*");
    remaining_str = std::string(remaining);
    std::smatch range_match;
    if (std::regex_search(remaining_str, range_match, range_re)) {
        weapon.range = static_cast<u8>(std::stoi(range_match[1].str()));
        remaining = remaining.substr(range_match[0].length());
    }

    // Find the parentheses with stats
    auto paren_start = remaining.find('(');
    if (paren_start == std::string_view::npos) {
        // No stats parentheses - just a name
        weapon.name = Name(trim(remaining));
        return weapon;
    }

    // Extract weapon name
    weapon.name = Name(trim(remaining.substr(0, paren_start)));

    // Find matching closing paren
    auto paren_end = remaining.rfind(')');
    if (paren_end == std::string_view::npos || paren_end <= paren_start) {
        return weapon;
    }

    // Parse stats inside parentheses
    auto stats_str = remaining.substr(paren_start + 1, paren_end - paren_start - 1);
    auto stats = split_respecting_parens(stats_str, ',');

    for (auto stat : stats) {
        auto stat_trimmed = trim(stat);
        if (stat_trimmed.empty()) continue;

        // Check for range inside parentheses: "24"", "12""
        // This handles formats like "WeaponName (24", A4, AP(1))"
        if (stat_trimmed.size() >= 2 && std::isdigit(stat_trimmed[0])) {
            // Look for the " (inch) marker
            auto quote_pos = stat_trimmed.find('"');
            if (quote_pos != std::string_view::npos && quote_pos > 0) {
                // All characters before the quote should be digits
                bool all_digits = true;
                for (size_t i = 0; i < quote_pos; ++i) {
                    if (!std::isdigit(stat_trimmed[i])) {
                        all_digits = false;
                        break;
                    }
                }
                if (all_digits) {
                    try {
                        weapon.range = static_cast<u8>(std::stoi(std::string(stat_trimmed.substr(0, quote_pos))));
                    } catch (...) {}
                    continue;
                }
            }
        }

        // Check for attacks: "A3", "A10"
        if (stat_trimmed[0] == 'A' && stat_trimmed.size() > 1 && std::isdigit(stat_trimmed[1])) {
            try {
                auto attacks = std::stoi(std::string(stat_trimmed.substr(1)));
                if (attacks < 1 || attacks > 255) owner.reject_input(stat_trimmed);
                else weapon.attacks = static_cast<u8>(attacks);
            } catch (...) { owner.reject_input(stat_trimmed); }
            continue;
        }

        // Otherwise, treat as a special rule
        if (excluded_noop_rule(stat_trimmed)) continue;
        auto rule = parse_rule(stat_trimmed);
        if (!rule || weapon.rule_count >= weapon.rules.size()) {
            owner.reject_input(stat_trimmed);
        } else if (rule->id == RuleId::AP) {
            weapon.ap = std::max(weapon.ap, rule->value);
        } else {
            weapon.add_rule(rule->id, rule->value);
        }
    }

    // Set the weapon count (how many models have this weapon)
    weapon.count = weapon_count;

    return weapon;
}

inline bool UnitParser::parse_header(std::string_view line, Unit& unit, std::string& rule_text) {
    // Format: "UnitName [count] QX+ DX+ | Xpts | Rules..."
    // Reduced format: "UnitName [BKT:XXXXXXXX] [count] QX+ DX+ | Xpts | Rules..."
    // Merged format: "UnitName [FID:XXXXXXXX] [count] QX+ DX+ | Xpts | Rules..."
    // Full format: "UnitName [FID:XXXXXXXX] [BKT:YYYYYYYY] [count] QX+ DX+ | Xpts | Rules..."

    std::string line_str(line);
    std::smatch match;

    // Try format with both FID and BKT tags
    static const std::regex fid_bkt_re(R"(^(.+?)\s*\[FID:([A-Fa-f0-9]{8})\]\s*\[BKT:([A-Fa-f0-9]{8})\]\s*\[(\d+)\]\s*Q(\d)\+\s*D(\d)\+\s*\|\s*(\d+)\s*pts\s*\|\s*(.*)$)");
    if (std::regex_match(line_str, match, fid_bkt_re)) {
        unit.name = Name(trim(match[1].str()));
        unit.set_faction_id(match[2].str());
        unit.set_bucket_hash(match[3].str());
        const int size = std::stoi(match[4].str());
        if (size < 1 || size > int(MAX_MODELS_PER_UNIT)) return false;
        unit.model_count = static_cast<u8>(size);
        unit.quality = static_cast<u8>(std::stoi(match[5].str()));
        unit.defense = static_cast<u8>(std::stoi(match[6].str()));
        unit.points_cost = static_cast<u16>(std::stoi(match[7].str()));

        for (u8 i = 0; i < unit.model_count && i < MAX_MODELS_PER_UNIT; ++i) {
            Model model;
            model.quality = unit.quality;
            model.defense = unit.defense;
            model.tough = 1;
            unit.models[i] = model;
        }
        unit.alive_count = unit.model_count;
        rule_text = match[8].str();
        return true;
    }

    // Try format with FID tag only (from merge_all_factions.py)
    static const std::regex fid_re(R"(^(.+?)\s*\[FID:([A-Fa-f0-9]{8})\]\s*\[(\d+)\]\s*Q(\d)\+\s*D(\d)\+\s*\|\s*(\d+)\s*pts\s*\|\s*(.*)$)");
    if (std::regex_match(line_str, match, fid_re)) {
        unit.name = Name(trim(match[1].str()));
        unit.set_faction_id(match[2].str());
        const int size = std::stoi(match[3].str());
        if (size < 1 || size > int(MAX_MODELS_PER_UNIT)) return false;
        unit.model_count = static_cast<u8>(size);
        unit.quality = static_cast<u8>(std::stoi(match[4].str()));
        unit.defense = static_cast<u8>(std::stoi(match[5].str()));
        unit.points_cost = static_cast<u16>(std::stoi(match[6].str()));

        for (u8 i = 0; i < unit.model_count && i < MAX_MODELS_PER_UNIT; ++i) {
            Model model;
            model.quality = unit.quality;
            model.defense = unit.defense;
            model.tough = 1;
            unit.models[i] = model;
        }
        unit.alive_count = unit.model_count;
        rule_text = match[7].str();
        return true;
    }

    // Try reduced format (BKT tag only)
    static const std::regex reduced_re(R"(^(.+?)\s*\[BKT:([A-Fa-f0-9]{8})\]\s*\[(\d+)\]\s*Q(\d)\+\s*D(\d)\+\s*\|\s*(\d+)\s*pts\s*\|\s*(.*)$)");
    if (std::regex_match(line_str, match, reduced_re)) {
        unit.name = Name(trim(match[1].str()));
        unit.set_bucket_hash(match[2].str());
        const int size = std::stoi(match[3].str());
        if (size < 1 || size > int(MAX_MODELS_PER_UNIT)) return false;
        unit.model_count = static_cast<u8>(size);
        unit.quality = static_cast<u8>(std::stoi(match[4].str()));
        unit.defense = static_cast<u8>(std::stoi(match[5].str()));
        unit.points_cost = static_cast<u16>(std::stoi(match[6].str()));

        for (u8 i = 0; i < unit.model_count && i < MAX_MODELS_PER_UNIT; ++i) {
            Model model;
            model.quality = unit.quality;
            model.defense = unit.defense;
            model.tough = 1;
            unit.models[i] = model;
        }
        unit.alive_count = unit.model_count;
        rule_text = match[7].str();
        return true;
    }

    // Fall back to original format (no tags)
    static const std::regex header_re(R"(^(.+?)\s*\[(\d+)\]\s*Q(\d)\+\s*D(\d)\+\s*\|\s*(\d+)\s*pts\s*\|\s*(.*)$)");
    if (!std::regex_match(line_str, match, header_re)) {
        return false;
    }

    unit.name = Name(trim(match[1].str()));
    const int size = std::stoi(match[2].str());
    if (size < 1 || size > int(MAX_MODELS_PER_UNIT)) return false;
    unit.model_count = static_cast<u8>(size);
    unit.quality = static_cast<u8>(std::stoi(match[3].str()));
    unit.defense = static_cast<u8>(std::stoi(match[4].str()));
    unit.points_cost = static_cast<u16>(std::stoi(match[5].str()));

    for (u8 i = 0; i < unit.model_count && i < MAX_MODELS_PER_UNIT; ++i) {
        Model model;
        model.quality = unit.quality;
        model.defense = unit.defense;
        model.tough = 1;
        unit.models[i] = model;
    }
    unit.alive_count = unit.model_count;
    rule_text = match[6].str();

    return true;
}

inline bool UnitParser::parse_weapons(std::string_view line, Unit& unit) {
    auto weapons = split_respecting_parens(line, ',');

    for (auto weapon_sv : weapons) {
        if (auto weapon = parse_weapon(weapon_sv, unit)) {
            if (unit.weapon_count >= unit.weapons.size()) {
                unit.reject_input("weapon profile capacity");
                continue;
            }
            u8 idx = unit.add_weapon(*weapon);
            // Add weapon reference to first model (simplified - all models share weapons)
            if (unit.model_count > 0) {
                unit.models[0].add_weapon(idx);
            }
            // Assault: the weapon counts as both ranged and melee, so it also fights
            // in melee alongside the unit's melee weapons.
            if (weapon->is_ranged() && weapon->has_rule(RuleId::Assault)) {
                if (unit.weapon_count >= unit.weapons.size()) {
                    unit.reject_input("weapon profile capacity");
                    continue;
                }
                Weapon melee = *weapon;
                melee.range = 0;
                u8 midx = unit.add_weapon(melee);
                if (unit.model_count > 0) unit.models[0].add_weapon(midx);
            }
        } else {
            unit.reject_input(weapon_sv);
        }
    }

    return unit.weapon_count > 0;
}

inline std::optional<Unit> UnitParser::parse_unit(std::string_view header_line,
                                                   std::string_view weapons_line,
                                                   std::string_view faction_name) {
    Unit unit;
    unit.faction = Name(faction_name);

    std::string rule_text;
    if (!parse_header(header_line, unit, rule_text)) {
        return std::nullopt;
    }

    if (!parse_weapons(weapons_line, unit)) {
        return std::nullopt;
    }

    // Compute AI type based on weapons
    parse_rules(rule_text,unit);
    unit.compute_ai_type();
    unit.hand_out_weapons();

    return unit;
}

inline UnitParser::ParseResult UnitParser::parse_string(const std::string& content,
                                                         std::string_view faction_name) {
    ParseResult result;

    // Clean content: remove carriage returns and null bytes
    std::string clean_content;
    clean_content.reserve(content.size());
    for (char c : content) {
        if (c != '\r' && c != '\0') {
            clean_content.push_back(c);
        }
    }

    std::istringstream stream(clean_content);
    std::string line;
    std::string pending_header;
    u32 unit_id = 0;

    while (std::getline(stream, line)) {
        result.lines_processed++;

        auto trimmed = trim(line);
        if (trimmed.empty()) {
            pending_header.clear();
            continue;
        }

        // Check if this looks like a header line (contains "[" and "]" and "pts")
        bool looks_like_header = (line.find('[') != std::string::npos &&
                                  line.find(']') != std::string::npos &&
                                  line.find("pts") != std::string::npos);

        if (looks_like_header) {
            pending_header = line;
        } else if (!pending_header.empty()) {
            // This should be the weapons line
            if (auto unit = parse_unit(pending_header, line, faction_name)) {
                unit->unit_id = unit_id++;
                result.units.push_back(std::move(*unit));
                result.units_parsed++;
            } else {
                result.errors.push_back("Failed to parse unit at line " +
                                       std::to_string(result.lines_processed));
            }
            pending_header.clear();
        }
    }

    return result;
}

inline UnitParser::ParseResult UnitParser::parse_file(const std::string& filepath,
                                                       std::string_view faction_name) {
    ParseResult result;

    std::ifstream file(filepath);
    if (!file.is_open()) {
        result.errors.push_back("Could not open file: " + filepath);
        return result;
    }

    std::stringstream buffer;
    buffer << file.rdbuf();
    std::string content = buffer.str();

    // Try to extract faction name from filename if not provided
    std::string faction;
    if (faction_name.empty()) {
        // Extract from filename:
        // "Blessed_Sisters_pipeline.final.merged.txt" -> "Blessed Sisters"
        // "Blessed_Sisters.reduced.txt" -> "Blessed Sisters"
        // "all_faction.reduced.json" -> "all faction"
        size_t last_slash = filepath.find_last_of("/\\");
        std::string filename = (last_slash == std::string::npos) ? filepath : filepath.substr(last_slash + 1);

        // Remove extension and pipeline/reduced suffix
        size_t pos = filename.find(".reduced.json");
        if (pos == std::string::npos) pos = filename.find(".reduced.txt");
        if (pos == std::string::npos) pos = filename.find("_pipeline");
        if (pos == std::string::npos) pos = filename.find(".final.merged");
        if (pos == std::string::npos) pos = filename.find(".json");
        if (pos == std::string::npos) pos = filename.find(".txt");
        if (pos == std::string::npos) pos = filename.find(".");
        if (pos != std::string::npos) {
            faction = filename.substr(0, pos);
        }

        // Replace underscores with spaces
        std::replace(faction.begin(), faction.end(), '_', ' ');
    } else {
        faction = std::string(faction_name);
    }

    // Auto-detect JSON format
    if (is_json_content(content)) {
        return parse_json_string(content, faction);
    }

    return parse_string(content, faction);
}

// ==============================================================================
// JSON Parsing Implementation
// ==============================================================================

inline bool UnitParser::is_json_content(const std::string& content) {
    // Skip whitespace and check if content starts with '{'
    for (char c : content) {
        if (std::isspace(c)) continue;
        return c == '{';
    }
    return false;
}

inline std::string UnitParser::json_get_string(const std::string& json, const std::string& key) {
    // Find "key": "value" pattern
    std::string search = "\"" + key + "\"";
    size_t pos = json.find(search);
    if (pos == std::string::npos) return "";

    pos = json.find(':', pos + search.length());
    if (pos == std::string::npos) return "";

    // Skip whitespace and find opening quote
    pos++;
    while (pos < json.length() && std::isspace(json[pos])) pos++;
    if (pos >= json.length() || json[pos] != '"') return "";

    pos++; // Skip opening quote
    size_t end = pos;
    while (end < json.length() && json[end] != '"') {
        if (json[end] == '\\' && end + 1 < json.length()) {
            end += 2; // Skip escaped character
        } else {
            end++;
        }
    }

    return json_unescape(json.substr(pos, end - pos));
}

inline int UnitParser::json_get_int(const std::string& json, const std::string& key, int default_val) {
    // Find "key": number pattern
    std::string search = "\"" + key + "\"";
    size_t pos = json.find(search);
    if (pos == std::string::npos) return default_val;

    pos = json.find(':', pos + search.length());
    if (pos == std::string::npos) return default_val;

    // Skip whitespace and find number
    pos++;
    while (pos < json.length() && std::isspace(json[pos])) pos++;
    if (pos >= json.length()) return default_val;

    // Handle negative numbers
    bool negative = false;
    if (json[pos] == '-') {
        negative = true;
        pos++;
    }

    if (!std::isdigit(json[pos])) return default_val;

    int value = 0;
    while (pos < json.length() && std::isdigit(json[pos])) {
        value = value * 10 + (json[pos] - '0');
        pos++;
    }

    return negative ? -value : value;
}

// Decode JSON string escapes (\" in 18\" ranges, \\, \n, \uXXXX as UTF-8).
inline std::string UnitParser::json_unescape(const std::string& raw) {
    if (raw.find('\\') == std::string::npos) return raw;
    std::string out;
    out.reserve(raw.size());
    for (size_t i = 0; i < raw.size(); ++i) {
        if (raw[i] != '\\' || i + 1 >= raw.size()) { out += raw[i]; continue; }
        char c = raw[++i];
        switch (c) {
            case 'n': out += '\n'; break;
            case 't': out += '\t'; break;
            case 'r': out += '\r'; break;
            case 'b': out += '\b'; break;
            case 'f': out += '\f'; break;
            case 'u': {
                if (i + 4 >= raw.size()) { out += c; break; }
                unsigned cp = std::stoul(raw.substr(i + 1, 4), nullptr, 16);
                i += 4;
                if (cp < 0x80) out += char(cp);
                else if (cp < 0x800) { out += char(0xC0 | (cp >> 6)); out += char(0x80 | (cp & 0x3F)); }
                else { out += char(0xE0 | (cp >> 12)); out += char(0x80 | ((cp >> 6) & 0x3F)); out += char(0x80 | (cp & 0x3F)); }
                break;
            }
            default: out += c;  // \" \\ \/
        }
    }
    return out;
}

inline std::vector<std::string> UnitParser::json_get_string_array(const std::string& json, const std::string& key) {
    std::vector<std::string> result;

    std::string array_content = find_json_array(json, key);
    if (array_content.empty()) return result;

    // Parse strings from array
    size_t pos = 0;
    while (pos < array_content.length()) {
        // Find opening quote
        size_t start = array_content.find('"', pos);
        if (start == std::string::npos) break;

        start++; // Skip quote
        size_t end = start;
        while (end < array_content.length() && array_content[end] != '"') {
            if (array_content[end] == '\\' && end + 1 < array_content.length()) {
                end += 2;
            } else {
                end++;
            }
        }

        result.push_back(json_unescape(array_content.substr(start, end - start)));
        pos = end + 1;
    }

    return result;
}

inline std::string UnitParser::find_json_array(const std::string& json, const std::string& key) {
    std::string search = "\"" + key + "\"";
    size_t pos = json.find(search);
    if (pos == std::string::npos) return "";

    pos = json.find(':', pos + search.length());
    if (pos == std::string::npos) return "";

    // Skip whitespace and find opening bracket
    pos++;
    while (pos < json.length() && std::isspace(json[pos])) pos++;
    if (pos >= json.length() || json[pos] != '[') return "";

    // Find matching closing bracket
    size_t start = pos + 1;
    int depth = 1;
    pos++;
    while (pos < json.length() && depth > 0) {
        if (json[pos] == '[') depth++;
        else if (json[pos] == ']') depth--;
        else if (json[pos] == '"') {
            // Skip string content
            pos++;
            while (pos < json.length() && json[pos] != '"') {
                if (json[pos] == '\\' && pos + 1 < json.length()) pos++;
                pos++;
            }
        }
        pos++;
    }

    return json.substr(start, pos - start - 1);
}

inline std::vector<std::string> UnitParser::json_get_object_array(const std::string& json, const std::string& key) {
    std::vector<std::string> result;

    std::string array_content = find_json_array(json, key);
    if (array_content.empty()) return result;

    // Parse objects from array
    size_t pos = 0;
    while (pos < array_content.length()) {
        // Find opening brace
        size_t start = array_content.find('{', pos);
        if (start == std::string::npos) break;

        // Find matching closing brace
        int depth = 1;
        size_t end = start + 1;
        while (end < array_content.length() && depth > 0) {
            if (array_content[end] == '{') depth++;
            else if (array_content[end] == '}') depth--;
            else if (array_content[end] == '"') {
                // Skip string content
                end++;
                while (end < array_content.length() && array_content[end] != '"') {
                    if (array_content[end] == '\\' && end + 1 < array_content.length()) end++;
                    end++;
                }
            }
            end++;
        }

        result.push_back(array_content.substr(start, end - start));
        pos = end;
    }

    return result;
}

inline std::optional<Weapon> UnitParser::parse_weapon_from_json(const std::string& json_obj, Unit& owner) {
    Weapon weapon;

    std::string name = json_get_string(json_obj, "name");
    if (name.empty()) return std::nullopt;

    weapon.name = Name(name);
    const int attacks = json_get_int(json_obj,"attacks",1);
    if (attacks < 1 || attacks > 255) owner.reject_input("invalid attack count");
    else weapon.attacks = static_cast<u8>(attacks);
    const int ap = json_get_int(json_obj,"ap",0);
    if (ap < 0 || ap > 255) owner.reject_input("AP overflow");
    else weapon.ap = static_cast<u8>(ap);
    weapon.range = static_cast<u8>(json_get_int(json_obj, "range", 0));

    // Parse special rules
    auto specials = json_get_string_array(json_obj, "special");
    for (const auto& special : specials) {
        if (excluded_noop_rule(special)) continue;
        auto rule = parse_rule(special);
        if (!rule || weapon.rule_count >= weapon.rules.size()) {
            owner.reject_input(special);
        } else if (rule->id == RuleId::AP) {
            weapon.ap = std::max(weapon.ap, rule->value);
        } else {
            weapon.add_rule(rule->id, rule->value);
        }
    }

    return weapon;
}

inline std::optional<Unit> UnitParser::parse_unit_from_json(const std::string& json_obj,
                                                             std::string_view faction_name) {
    Unit unit;

    std::string name = json_get_string(json_obj, "name");
    if (name.empty()) return std::nullopt;

    unit.name = Name(name);

    // Check for per-unit faction field first, then fall back to provided faction_name
    std::string unit_faction = json_get_string(json_obj, "faction");
    if (!unit_faction.empty()) {
        unit.faction = Name(unit_faction);
    } else {
        unit.faction = Name(faction_name);
    }

    // Get bucket hash if present
    std::string bucket_hash = json_get_string(json_obj, "bucket_hash");
    if (!bucket_hash.empty()) {
        unit.set_bucket_hash(bucket_hash);
    }

    const int size = json_get_int(json_obj, "size", 1);
    if (size < 1 || size > int(MAX_MODELS_PER_UNIT)) return std::nullopt;
    unit.model_count = static_cast<u8>(size);
    unit.quality = static_cast<u8>(json_get_int(json_obj, "quality", 4));
    unit.defense = static_cast<u8>(json_get_int(json_obj, "defense", 4));
    unit.points_cost = static_cast<u16>(json_get_int(json_obj, "points", 0));

    // Create models
    for (u8 i = 0; i < unit.model_count && i < MAX_MODELS_PER_UNIT; ++i) {
        Model model;
        model.quality = unit.quality;
        model.defense = unit.defense;
        model.tough = 1;
        unit.models[i] = model;
    }
    unit.alive_count = unit.model_count;

    // Parse weapons
    auto weapons = json_get_object_array(json_obj, "weapons");
    for (const auto& weapon_json : weapons) {
        if (auto weapon = parse_weapon_from_json(weapon_json, unit)) {
            const int count = json_get_int(weapon_json, "count", 1);
            if (count < 1 || count > 255 || unit.weapon_count >= unit.weapons.size()) {
                unit.reject_input("weapon count or profile capacity");
                continue;
            }
            weapon->count = static_cast<u8>(count);
            unit.models[0].add_weapon(unit.add_weapon(*weapon));
        } else {
            unit.reject_input("invalid weapon");
        }
    }

    if (!unit.weapon_count) unit.reject_input("no weapon profiles");
    for (const auto& token : json_get_string_array(json_obj,"rules"))
        parse_rules(token,unit);
    unit.compute_ai_type();
    unit.hand_out_weapons();

    return unit;
}

inline UnitParser::ParseResult UnitParser::parse_json_string(const std::string& content,
                                                              std::string_view faction_name) {
    ParseResult result;

    // Check for "factions" array format (from merge_all_factions.py)
    // This format has: { "factions": [ { "name": "...", "units": ["text lines..."] } ] }
    auto faction_objects = json_get_object_array(content, "factions");

    if (!faction_objects.empty()) {
        // Parse factions format - each faction contains text-based unit lines
        u32 unit_id = 0;

        for (const auto& faction_json : faction_objects) {
            std::string current_faction = json_get_string(faction_json, "name");

            // Get the "units" array which contains text lines (not structured objects)
            auto unit_lines = json_get_string_array(faction_json, "units");

            // Parse unit lines in pairs (header + weapons)
            std::string pending_header;
            for (const auto& line : unit_lines) {
                result.lines_processed++;

                if (line.empty()) {
                    pending_header.clear();
                    continue;
                }

                // Check if this looks like a header line
                bool looks_like_header = (line.find('[') != std::string::npos &&
                                          line.find(']') != std::string::npos &&
                                          line.find("pts") != std::string::npos);

                if (looks_like_header) {
                    pending_header = line;
                } else if (!pending_header.empty()) {
                    // This should be the weapons line
                    if (auto unit = parse_unit(pending_header, line, current_faction)) {
                        unit->unit_id = unit_id++;
                        result.units.push_back(std::move(*unit));
                        result.units_parsed++;
                    }
                    pending_header.clear();
                }
            }
        }

        return result;
    }

    // Fall back to "units" array format (from bucket_reduced_to_json.py)
    // This format has: { "units": [ { "name": "...", "size": 1, ... } ] }
    auto unit_objects = json_get_object_array(content, "units");

    if (unit_objects.empty()) {
        result.errors.push_back("No 'units' or 'factions' array found in JSON");
        return result;
    }

    u32 unit_id = 0;
    for (const auto& unit_json : unit_objects) {
        result.lines_processed++;

        if (auto unit = parse_unit_from_json(unit_json, faction_name)) {
            unit->unit_id = unit_id++;
            result.units.push_back(std::move(*unit));
            result.units_parsed++;
        } else {
            result.errors.push_back("Failed to parse unit from JSON object");
        }
    }

    return result;
}

} // namespace battle
