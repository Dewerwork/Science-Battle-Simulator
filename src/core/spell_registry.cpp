#include "core/spell_registry.hpp"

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
            if (has("get +1 to hit rolls when shooting")) spell.grants_rule = RuleId::GoodShot;
            if (has("gets -1 to hit rolls when attacking")) spell.grants_rule = RuleId::BadShot;
            if (has("+1 to Morale Test rolls")) spell.grants_rule = RuleId::MoraleBoost;
            if (has("gets +1 to Defense rolls")) spell.grants_rule = RuleId::Shielded;
            register_spell(e.book, spell);
        }
    });
}

} // namespace battle
