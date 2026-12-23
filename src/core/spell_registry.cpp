#include "core/spell_registry.hpp"
#include <iostream>
#include <string_view>

namespace battle {

void SpellRegistry::register_spell(const char* faction, const SpellDef& spell) {
    auto it = faction_spells_.find(faction);
    if (it == faction_spells_.end()) {
        FactionSpellList list;
        list.faction_name = FixedString<64>(faction);
        faction_spells_[faction] = list;
        factions_with_spells_.push_back(faction);
        it = faction_spells_.find(faction);
    }
    it->second.add_spell(spell);
}

const FactionSpellList* SpellRegistry::get_faction_spells(std::string_view faction) const {
    // merge_all_factions.py names factions after the book file ("GF - Daemons of War").
    if (faction.size() > 5 && faction.substr(0, 5) == "GF - ") faction.remove_prefix(5);
    // Text files are named after the book: "GF - Daemons of War 3.6.1".
    if (const auto space = faction.rfind(' '); space != faction.npos && space + 1 < faction.size()) {
        std::string_view version = faction.substr(space + 1);
        if (version.front() == 'v') version.remove_prefix(1);
        if (!version.empty() && version.find_first_not_of("0123456789.") == version.npos) faction = faction.substr(0, space);
    }
    if (faction == "Wormhole Daemons Change") faction = "Daemons of Change";
    if (faction == "Wormhole Daemons Lust") faction = "Daemons of Lust";
    if (faction == "Wormhole Daemons Plague") faction = "Daemons of Plague";
    if (faction == "Wormhole Daemons War") faction = "Daemons of War";
    if (faction == "Machine Cult") faction = "Machine Cults";
    if (faction == "Saurian Starhost") faction = "Saurian Starhosts";
    if (faction == "Soul Snatcher Cults") faction = "Soul-Snatcher Cults";
    auto it = faction_spells_.find(std::string(faction));
    if (it != faction_spells_.end()) {
        return &it->second;
    }
    return nullptr;
}

bool SpellRegistry::faction_has_spells(std::string_view faction) const {
    return get_faction_spells(faction) != nullptr;
}

void SpellRegistry::warn_about(const std::vector<Unit>& units) {
    initialize();
    u32 count = 0;
    std::string example;
    for (const auto& u : units) {
        if (!u.has_rule(RuleId::Casting) && !u.has_rule(RuleId::CasterGroup)) continue;
        if (faction_has_spells(u.faction.view())) continue;
        if (!count++) example = std::string(u.name.view()) + " (\"" + std::string(u.faction.view()) + "\")";
    }
    if (count)
        std::cerr << "Warning: " << count << " casters have no spells because their faction is not known, such as "
                  << example << ". Name a text file after its faction, or use the merged .json file.\n";
}

namespace {
struct Entry {
    const char *book, *name;
    u8 cost, range, hits, ap, blast, deadly;
    RuleId grant;
    const char *text;
};
constexpr Entry entries[] = {
#include "spells_361.inc"
};
static_assert(sizeof(entries)/sizeof(Entry) == 288);
}

void SpellRegistry::initialize() {
    std::call_once(init_flag_, [this]() {
        for (const auto& e : entries) {
            std::string_view text(e.text);
            auto has = [text](const char* tag) { return text.find(tag) != text.npos; };
            SpellDef spell;
            if (e.hits) {
                spell = make_direct_damage_spell(e.name, e.book, e.cost, e.range, e.hits,
                    e.ap, has("Rupture"), has("Bane"), has("Shred"), has("Surge"),
                    e.blast, e.deadly, has("Smash"));
            } else if (text.find("enemy") < text.find("friendly")) {
                spell = make_debuff_spell(e.name, e.book, e.cost, e.range);
                spell.grants_rule = e.grant;
            } else {
                spell = make_buff_spell(e.name, e.book, e.cost, e.range, e.grant);
            }
            spell.wording = e.text;
            spell.target_model = has("one enemy model");
            spell.target_limit = has("up to three") ? 3 : has("up to two") ? 2 : 1;
            spell.one_use = has("once (next time");
            if (has("Bane when Shooting")) spell.grants_rule = RuleId::Bane;
            if (has("get +1 to hit rolls when shooting")) spell.grants_rule = RuleId::ShootingBonus;
            if (has("gets -1 to hit rolls when attacking")) spell.grants_rule = RuleId::Imprecise;   // shooting and melee
            if (has("+1 to Morale Test rolls")) spell.grants_rule = RuleId::MoraleBoost;
            if (has("gets +1 to Defense rolls")) spell.grants_rule = RuleId::DefenseBonus;
            if (has("get Grounded Defense")) spell.grants_rule = RuleId::GroundedDefense;
            if (has("gets AP(1) on their weapons")) spell.ap_modifier = 1;
            if (has("loses AP(1)")) spell.ap_modifier = -1;
            spell.drain = has("loses 2 spell tokens");
            if (has("Spell Resistance")) spell.grants_rule = RuleId::SpellResistance;
            if (has("Piercing Marksman")) spell.grants_rule = RuleId::PiercingMarksman;
            if (has("gets Furious against")) spell.grants_rule = RuleId::Furious;
            if (has("gets Relentless against")) spell.grants_rule = RuleId::Relentless;
            if (has("gets Unpredictable Fighter against")) spell.grants_rule = RuleId::UnpredictableFighter;
            if (has("gets Unpredictable Shooter against")) spell.grants_rule = RuleId::UnpredictableShooter;
            if (has("gets Quick Shot against")) spell.grants_rule = RuleId::QuickShotMark;
            if (has("gets Slayer against")) spell.grants_rule = RuleId::SlayerMark;
            if (has("Unwieldy on")) spell.grants_rule = RuleId::UnwieldyDebuff;
            if (has("+1 to hit rolls in melee")) spell.grants_rule = RuleId::PrecisionTag;
            if (has("Difficult Terrain")) spell.grants_rule = RuleId::DifficultTerrainDebuff;
            if (has("Dangerous Terrain")) spell.grants_rule = RuleId::DangerousTerrainDebuff;
            if (has("Shred on")) spell.grants_rule = RuleId::Shred;
            if (has("Hit & Run Fighter")) spell.grants_rule = RuleId::HitAndRunFighter;
            if (has("Counter in Melee")) spell.grants_rule = RuleId::CounterAttack;
            if (has("moves +2")) spell.speed = 2;
            if (has("moves -2")) spell.speed = -2;
            if (has("Rapid Advance")) spell.advance = 4;
            if (has("Rapid Rush")) spell.rush = 6;
            if (has("+6\" range")) spell.extra_range = 6;
            if (has("-1 to Defense rolls")) spell.defense_modifier = -1;
            if (has("-1 to Morale Test rolls")) spell.morale_modifier = -1;
            spell.push = has("move it by up to");
            spell.fatigue = has("it becomes Fatigued");
            if (spell.push || spell.advance || spell.rush || spell.speed)
                spell.effect_type = SpellEffectType::Movement;
            if (spell.fatigue) spell.effect_type = SpellEffectType::Morale;
            struct Upgrade { const char* text; RuleId base, enhanced; };
            static constexpr Upgrade upgrades[] = {
                {"Enhanced Hive Bond", RuleId::HiveBond, RuleId::EnhancedHiveBond},
                {"Enhanced Devout", RuleId::Devout, RuleId::EnhancedDevout},
                {"Enhanced Bloodborn", RuleId::Bloodborn, RuleId::EnhancedBloodborn},
                {"Enhanced Changebound", RuleId::Changebound, RuleId::EnhancedChangebound},
                {"Enhanced Guardian", RuleId::Guardian, RuleId::EnhancedGuardian},
                {"Enhanced Targeting Visor", RuleId::TargetingVisor, RuleId::EnhancedTargetingVisor},
                {"Enhanced Lustbound", RuleId::Lustbound, RuleId::EnhancedLustbound},
                {"Enhanced Plaguebound", RuleId::Plaguebound, RuleId::EnhancedPlaguebound},
                {"Enhanced Warbound", RuleId::Warbound, RuleId::EnhancedWarbound},
                {"Enhanced Darkborn", RuleId::Darkborn, RuleId::EnhancedDarkborn},
                {"Enhanced Harassing", RuleId::Harassing, RuleId::EnhancedHarassing},
                {"Enhanced Sturdy", RuleId::Sturdy, RuleId::EnhancedSturdy},
                {"Enhanced Rapid Blink", RuleId::RapidBlink, RuleId::EnhancedRapidBlink},
                {"Enhanced Clan Warrior", RuleId::Bloodborn, RuleId::EnhancedBloodborn},
                {"Enhanced Mischievous", RuleId::Mischievous, RuleId::EnhancedMischievous},
                {"Enhanced Havocbound", RuleId::Havocbound, RuleId::EnhancedHavocbound},
                {"Enhanced Highborn", RuleId::Highborn, RuleId::EnhancedHighborn},
                {"Enhanced Hold the Line", RuleId::HoldTheLine, RuleId::EnhancedHoldTheLine},
                {"Enhanced Infected", RuleId::Warbound, RuleId::EnhancedWarbound},
                {"Enhanced Scrapper", RuleId::Scrapper, RuleId::EnhancedScrapper},
                {"Enhanced Knightborn", RuleId::Knightborn, RuleId::EnhancedKnightborn},
                {"Enhanced Machine-Fog", RuleId::Changebound, RuleId::EnhancedChangebound},
                {"Enhanced Ferocious", RuleId::Ferocious, RuleId::EnhancedFerocious},
                {"Enhanced Scurry", RuleId::Scurry, RuleId::EnhancedScurry},
                {"Enhanced Self-Repair", RuleId::Plaguebound, RuleId::EnhancedPlaguebound},
                {"Enhanced Primal", RuleId::Bloodborn, RuleId::EnhancedBloodborn},
                {"Enhanced Shadowborn", RuleId::Shadowborn, RuleId::EnhancedShadowborn},
                {"Enhanced Watchborn", RuleId::Watchborn, RuleId::EnhancedWatchborn},
                {"Enhanced Wolfborn", RuleId::Wolfborn, RuleId::EnhancedWolfborn},
            };
            if (has("Enhanced ")) for (const auto& upgrade : upgrades) {
                if (!has(upgrade.text)) continue;
                spell.prerequisite = upgrade.base;
                spell.grants_rule = upgrade.enhanced;
                break;
            }
            register_spell(e.book, spell);
        }
    });
}

} // namespace battle
