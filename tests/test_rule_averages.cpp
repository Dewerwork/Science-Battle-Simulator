// Monte Carlo checks for the special rules fixed in the Dec 2026 v3.6.1 review.
// Each case runs many attacks through the live resolver and compares the
// average wounds with the value implied by the official rule text.
// Setup: Quality 4+, 12 attacks, against Defense 4+ and Tough(60) unless noted.
#include "engine/game_runner.hpp"
#include "parser/unit_parser.hpp"
#include <cmath>
#include <functional>
#include <iostream>
#include <string>
using namespace battle;

namespace battle {
// GameRunner befriends P2Scenarios; this is a separate executable.
struct P2Scenarios {
    DiceRoller dice{20261219};
    GameRunner game{dice, nullptr};
    GameState& s = game.state_;
    int failures = 0;

    static Unit unit(const std::string& header, const std::string& weapons) {
        auto parsed = UnitParser::parse_string(header + "\n" + weapons + "\n", "Alien Hives");
        if (parsed.units.size() != 1) throw std::runtime_error("parse failed: " + header);
        auto u = parsed.units.front();
        if (!u.input_issue.view().empty())
            throw std::runtime_error("unrecognized rule in: " + header + " / " + weapons);
        return u.with_single_use();  // these checks measure Buffs and Marks while they are on
    }

    double mean(const std::string& arules, const std::string& weapon, const std::string& drules,
                bool melee, bool charge, int dist, bool moved, std::function<void(GameState&)> prep,
                std::function<double(GameState&)> measure = nullptr, int n = 20000) {
        Unit a = unit("Att [1] Q4+ D4+ | 100pts | " + arules, weapon);
        Unit b = unit("Def [1] Q4+ D4+ | 100pts | " + drules, "Fist (A1)");
        double total = 0;
        for (int i = 0; i < n; ++i) {
            s.init(a, b); s.pos_a = 0; s.pos_b = static_cast<i8>(dist);
            if (prep) prep(s);
            auto r = melee ? game.combat_.resolve_melee_phased(s.view_a(), s.view_b(), charge)
                           : game.combat_.resolve_shooting_phased(s.view_a(), s.view_b(), static_cast<i8>(dist), moved);
            total += measure ? measure(s) : r.wounds_dealt;
        }
        return total / n;
    }

    void expect(const char* name, double got, double want) {
        const bool ok = std::abs(got - want) <= std::max(0.08, 0.04 * want);
        std::cout << (ok ? "ok   " : "FAIL ") << name << ": " << got << " (expected " << want << ")\n";
        failures += !ok;
    }

    int run() {
        const std::string T = "Tough(60)";
        const std::string gun = "24\" Gun (A12";
        const std::string blade = "Blade (A12";
        auto sh = [&](const char* n, std::string ar, std::string w, std::string dr, double want,
                      int dist = 12, bool moved = false, std::function<void(GameState&)> prep = nullptr) {
            expect(n, mean(ar, gun + w + ")", dr, false, false, dist, moved, prep), want);
        };
        auto me = [&](const char* n, std::string ar, std::string w, std::string dr, double want,
                      bool charge = true, std::function<void(GameState&)> prep = nullptr) {
            expect(n, mean(ar, blade + w + ")", dr, true, charge, 1, false, prep), want);
        };
        const double base = 3.0;
        const double six_rr = 6 * (1 - (2 / 6. + 1 / 6. * 3 / 6.));  // re-roll Defense 6s
        auto shaken = [](GameState& g) { g.view_b().become_shaken(); };
        auto moved_target = [](GameState& g) { g.view_b().state->activated = true; g.view_b().state->moved = true; };

        sh("baseline", "Hero", "", T, base);
        me("Thrust charging: +1 to hit and AP(+1)", "Hero", ", Thrust", T, 12 * 4 / 6. * 4 / 6.);
        me("Thrust in Melee Aura", "Thrust in Melee Aura", "", T, 12 * 4 / 6. * 4 / 6.);
        sh("Indirect after moving: no penalty", "Hero", ", Indirect", T, base, 12, true);
        sh("Plaguebound: 6+ ignore", "Hero", "", T + ", Plaguebound", base * 5 / 6.);
        sh("Enhanced Plaguebound: 5+ ignore", "Hero", "", T + ", Plaguebound, Enhanced Plaguebound", base * 4 / 6.);
        me("Impact(3): AP 0 hits", "Impact(3)", "", T, base + 3 * 5 / 6. * 0.5);
        me("Impact(3) while Fatigued: no dice", "Impact(3)", "", T, 12 / 6. * 0.5, true,
           [](GameState& g) { g.view_a().state->is_fatigued = true; });
        me("Heavy Impact(3): AP(1) hits", "Heavy Impact(3)", "", T, base + 3 * 5 / 6. * 4 / 6.);
        sh("Fracture: 6s get AP(+2)", "Hero", ", Fracture", T, 2 * 5 / 6. + 2);
        sh("Shatter: 6s get AP(+3)", "Hero", ", Shatter", T, 2 * 5 / 6. + 2);
        sh("Puncture vs Defense 3+", "Hero", ", Puncture", T + ", Defense(3)", 12 * 0.5 * 4 / 6.);
        sh("Puncture vs Defense 4+: no AP", "Hero", ", Puncture", T, base);
        sh("Puncture ignores Regeneration", "Hero", ", Puncture", T + ", Regeneration", base);
        sh("Destructive vs unit above half", "Hero", ", Destructive", T, 12 * 0.5 * 4 / 6.);
        sh("Reap vs Shaken", "Hero", ", Reap", T, 6 * 0.75, 12, false, shaken);
        sh("Reap vs fresh unit", "Hero", ", Reap", T, base);
        sh("Hazardous: AP(4)", "Hero", ", Hazardous", T, 6 * 5 / 6.);
        expect("Hazardous: attacker takes a wound per 1",
               mean("Tough(60)", gun + ", Hazardous)", T, false, false, 12, false, nullptr,
                    [](GameState& g) { return double(g.view_a().model_wounds_taken(0)); }), 2.0);
        sh("Unstoppable ignores Fortified", "Hero", ", AP(1), Unstoppable", T + ", Fortified", 12 * 0.5 * 4 / 6.);
        sh("Ranged Shrouding Aura: no to-hit penalty", "Hero", "", T + ", Ranged Shrouding Aura", base);
        sh("Grounded Precision Aura: no terrain, no effect", "Grounded Precision Aura", "", T, base);
        sh("Ranged Slayer Aura after moving: no AP", "Ranged Slayer Aura", "", "Tough(9)", base, 12, true);
        sh("Ranged Slayer Aura on Hold: AP(+2)", "Ranged Slayer Aura", "", "Tough(9)", 12 * 0.5 * 5 / 6.);
        me("Ravage Aura grants Ravage(1)", "Ravage Aura", "", T, base + 1 / 6.);
        sh("Quick Shot Aura: no to-hit bonus", "Quick Shot Aura", "", T, base);
        sh("Quick Shot Mark: no bonus to the enemy", "Hero", "", T + ", Quick Shot Mark", base);
        sh("Guarded Buff: bearer gets +1 Defense", "Hero", "", T + ", Guarded Buff", 12 * 0.5 * 2 / 6.);
        sh("Guarded Buff: no bonus to the enemy", "Guarded Buff", "", T, base);
        sh("Entrenched Buff: -1 to hit from over 12\"", "Hero", "", T + ", Entrenched Buff", 12 * 2 / 6. * 0.5, 18);
        sh("Entrenched Buff: not within 12\"", "Hero", "", T + ", Entrenched Buff", base, 12);
        sh("Entrenched Buff: not after the target moved", "Hero", "", T + ", Entrenched Buff", base, 18, false, moved_target);
        sh("Entrenched Buff: no bonus to the enemy", "Entrenched Buff", "", T, base);
        sh("Slayer Mark: bearer gets AP(+2) vs Tough(3)+", "Slayer Mark", "", T, 12 * 0.5 * 5 / 6.);
        sh("Slayer Mark: no bonus to the enemy", "Hero", "", T + ", Slayer Mark", base);
        sh("Precision Shooting Mark: bearer +1 to hit", "Precision Shooting Mark", "", T, 4.0);
        sh("Precision Shooting Mark: no bonus to the enemy", "Hero", "", T + ", Precision Shooting Mark", base);
        sh("Piercing Shooting Mark: bearer AP(+1)", "Piercing Shooting Mark", "", T, 4.0);
        sh("Piercing Shooting Mark: no bonus to the enemy", "Hero", "", T + ", Piercing Shooting Mark", base);
        sh("Defense Debuff: target -1 Defense", "Defense Debuff", "", T, 4.0);
        sh("Defense Debuff: bearer keeps its Defense", "Hero", "", T + ", Defense Debuff", base);
        sh("Casting Buff: no to-hit bonus", "Casting Buff", "", T, base);
        // Ferocious Boost / Devout Boost (legacy): extra hits on unmodified 5-6 instead of only 6.
        auto fatigued = [](GameState& g) { g.view_a().state->is_fatigued = true; };
        me("Ferocious charging: +1 hit per 6", "Ferocious", "", T, 12 * 4 / 6. * 0.5);
        me("Ferocious Boost charging: +1 hit per 5 or 6", "Ferocious, Ferocious Boost", "", T, 12 * 5 / 6. * 0.5);
        me("Ferocious Boost Aura charging", "Ferocious, Ferocious Boost Aura", "", T, 12 * 5 / 6. * 0.5);
        me("Ferocious Boost striking back: no extra hits", "Ferocious, Ferocious Boost", "", T, base, false);
        me("Ferocious Boost while Fatigued: 5s miss, no extra hit", "Ferocious, Ferocious Boost", "", T, 12 * 2 / 6. * 0.5, true, fatigued);
        me("Ferocious Boost without Ferocious: nothing to boost", "Ferocious Boost", "", T, base);
        me("Devout Boost charging: +1 hit per 5 or 6", "Devout, Devout Boost", "", T, 12 * 5 / 6. * 0.5);
        (void)six_rr;

        // ---- Dec 2026 follow-up: v3.6.1 names that reuse existing logic ----
        // Each name must parse and grant the existing rule where the resolver reads it:
        // u = unit, m = melee weapons, r = ranged weapons, w = every weapon.
        struct Alias { const char* name; RuleId id; char scope; };
        const Alias aliases[] = {
            {"Enhanced Darkborn Aura",RuleId::EnhancedDarkborn,'u'}, {"Enhanced Plaguebound Aura",RuleId::EnhancedPlaguebound,'u'},
            {"Enhanced Wolfborn Aura",RuleId::EnhancedWolfborn,'u'}, {"Enhanced Lustbound Aura",RuleId::EnhancedLustbound,'u'},
            {"Enhanced Warbound Aura",RuleId::EnhancedWarbound,'u'}, {"Enhanced Bloodborn Aura",RuleId::EnhancedBloodborn,'u'},
            {"Enhanced Knightborn Aura",RuleId::EnhancedKnightborn,'u'}, {"Enhanced Watchborn Aura",RuleId::EnhancedWatchborn,'u'},
            {"Enhanced Changebound Aura",RuleId::EnhancedChangebound,'u'}, {"Enhanced Sturdy Aura",RuleId::EnhancedSturdy,'u'},
            {"Enhanced Ferocious Aura",RuleId::EnhancedFerocious,'u'}, {"Enhanced Infected Aura",RuleId::EnhancedWarbound,'u'},
            {"Enhanced Scurry Aura",RuleId::EnhancedScurry,'u'}, {"Enhanced Devout Aura",RuleId::EnhancedDevout,'u'},
            {"Enhanced Guerrilla Aura",RuleId::EnhancedHarassing,'u'}, {"Enhanced Scrapper Aura",RuleId::EnhancedScrapper,'u'},
            {"Enhanced Clan Warrior Aura",RuleId::EnhancedBloodborn,'u'}, {"Enhanced Machine-Fog Aura",RuleId::EnhancedChangebound,'u'},
            {"Enhanced Shadowborn Aura",RuleId::EnhancedShadowborn,'u'}, {"Enhanced Rapid Blink Aura",RuleId::EnhancedRapidBlink,'u'},
            {"Enhanced Guardian Aura",RuleId::EnhancedGuardian,'u'}, {"Enhanced Harassing Aura",RuleId::EnhancedHarassing,'u'},
            {"Enhanced Targeting Visor Aura",RuleId::EnhancedTargetingVisor,'u'}, {"Enhanced Havocbound Aura",RuleId::EnhancedHavocbound,'u'},
            {"Enhanced Mischievous Aura",RuleId::EnhancedMischievous,'u'}, {"Enhanced Hold the Line Aura",RuleId::EnhancedHoldTheLine,'u'},
            {"Enhanced Hive Bond Aura",RuleId::EnhancedHiveBond,'u'}, {"Enhanced Highborn Aura",RuleId::EnhancedHighborn,'u'},
            {"Enhanced Primal Buff",RuleId::EnhancedBloodborn,'u'}, {"Enhanced Self-Repair Buff",RuleId::EnhancedPlaguebound,'u'},
            {"Enhanced Shadowborn Buff",RuleId::EnhancedShadowborn,'u'},
            {"Teleport Aura",RuleId::Teleport,'u'}, {"Infiltrate Aura",RuleId::Infiltrate,'u'}, {"Dash Aura",RuleId::Dash,'u'},
            {"Bounding Aura",RuleId::Bounding,'u'}, {"Predator Aura",RuleId::Predator,'u'},
            {"Predator Shooter Aura",RuleId::PredatorShooter,'u'}, {"Piercing Charge Aura",RuleId::PiercingCharge,'u'},
            {"Piercing Marksman Aura",RuleId::PiercingMarksman,'u'}, {"Protected Aura",RuleId::Protected,'u'},
            {"Protection Feat Aura",RuleId::ProtectionFeat,'u'}, {"Screened Aura",RuleId::Changebound,'u'},
            {"Spell Resistance Aura",RuleId::SpellResistance,'u'}, {"Increased Shooting Range Aura",RuleId::IncreasedShootingRange,'u'},
            {"Rending in Melee",RuleId::Rending,'m'}, {"Counter in Melee",RuleId::Counter,'m'},
            {"Unstoppable in Melee",RuleId::Unstoppable,'m'}, {"Unstoppable when Shooting",RuleId::Unstoppable,'r'},
            {"Shred in Melee",RuleId::Shred,'m'}, {"Shred when Shooting",RuleId::Shred,'r'},
            {"Rapid Rush Buff",RuleId::RapidRush,'u'}, {"Thrust in Melee Buff",RuleId::Thrust,'m'},
            {"Counter in Melee Buff",RuleId::Counter,'m'}, {"Furious Buff",RuleId::Furious,'u'},
            {"Bane in Melee Buff",RuleId::Bane,'m'}, {"Regeneration Buff",RuleId::Regeneration,'u'},
            {"No Retreat Buff",RuleId::NoRetreat,'u'}, {"Increased Shooting Range Buff",RuleId::IncreasedShootingRange,'u'},
            {"Unstoppable Mark",RuleId::Unstoppable,'w'}, {"Rending Mark",RuleId::Rending,'w'},
            {"Shred Mark",RuleId::Shred,'w'}, {"Bane Mark",RuleId::Bane,'w'},
            {"Unpredictable Shooter Mark",RuleId::UnpredictableShooter,'u'}, {"Precision Fighting Mark",RuleId::PrecisionFighter,'u'},
            {"Unpredictable Fighter Mark",RuleId::UnpredictableFighter,'u'}, {"Increased Shooting Range Mark",RuleId::IncreasedShootingRange,'u'},
            {"Unique Hero",RuleId::Hero,'u'}, {"Bravery Aura",RuleId::MoraleBoost,'u'}, {"Bravery Buff",RuleId::MoraleBoost,'u'},
            {"Banner",RuleId::MoraleBoost,'u'}, {"Piercing Debuff",RuleId::PiercingDebuff,'u'}, {"Speed Buff",RuleId::Fast,'u'},
            {"Speed Feat Aura",RuleId::SpeedFeatAura,'u'}, {"Morale Debuff",RuleId::MoraleDebuff,'u'},
            {"Speed Debuff",RuleId::SpeedDebuff,'u'}, {"Sergeant",RuleId::Sergeant,'u'},
            {"Versatile Defense Aura",RuleId::VersatileDefenseAura,'u'}, {"Rapid Advance",RuleId::RapidAdvance,'u'},
            {"Rapid Advance Aura",RuleId::RapidAdvance,'u'}, {"Rapid Advance Buff",RuleId::RapidAdvance,'u'},
        };
        int alias_failures = 0;
        for (const auto& al : aliases) {
            Unit u = unit(std::string("Att [1] Q4+ D4+ | 100pts | ") + al.name, "24\" Gun (A1), Blade (A1)");
            const Weapon& gun_w = u.weapons[0];
            const Weapon& blade_w = u.weapons[1];
            bool ok = al.scope == 'u' ? u.has_rule(al.id)
                    : al.scope == 'm' ? blade_w.has_rule(al.id) && !gun_w.has_rule(al.id)
                    : al.scope == 'r' ? gun_w.has_rule(al.id) && !blade_w.has_rule(al.id)
                    : gun_w.has_rule(al.id) && blade_w.has_rule(al.id);
            if (!ok) { std::cout << "FAIL alias " << al.name << "\n"; ++alias_failures; }
        }
        for (const char* w : {"24\" Staff (A1, Spell Amplifier)", "24\" Gun (A1, Ignores Regeneration)", "Axe (A1, Obliterate)"})
            unit("Att [1] Q4+ D4+ | 100pts | Hero", w);  // throws on an unrecognized weapon rule
        std::cout << (alias_failures ? "FAIL " : "ok   ") << sizeof(aliases) / sizeof(aliases[0]) << " rule names parse to existing rules\n";
        failures += alias_failures;

        sh("Rending Mark: weapons get Rending", "Rending Mark", "", T, 2 * 5 / 6. + 4 * 0.5);
        me("Bane in Melee Buff: melee weapons get Bane", "Bane in Melee Buff", "", T, six_rr);
        sh("Ignores Regeneration", "Hero", ", Ignores Regeneration", T + ", Regeneration", base);
        sh("Regeneration without it", "Hero", "", T + ", Regeneration", base * 4 / 6.);
        sh("Obliterate vs Tough(3)+: re-roll Defense 4-6", "Hero", ", Obliterate", T, 6 * 0.75);
        sh("Obliterate ignores Regeneration", "Hero", ", Obliterate", T + ", Regeneration", 6 * 0.75);
        sh("Piercing Debuff: enemy loses AP(1)", "Hero", ", AP(1)", T + ", Piercing Debuff", base);
        sh("Piercing Debuff stacks with Fortified", "Hero", ", AP(2)", T + ", Fortified, Piercing Debuff", base);
        sh("Unstoppable ignores Piercing Debuff", "Hero", ", AP(1), Unstoppable", T + ", Piercing Debuff", 12 * 0.5 * 4 / 6.);
        sh("Sergeant (single model): AP(+1)", "Sergeant", "", T, 12 * 0.5 * 4 / 6.);
        {
            // Five models: four roll at AP(0) and the Sergeant's share at AP(1).
            Unit a = unit("Att [5] Q4+ D4+ | 100pts | Sergeant", "5x 24\" Gun (A12), 5x Blade (A12)");
            Unit b = unit("Def [1] Q4+ D4+ | 100pts | Tough(60)", "Fist (A1)");
            double shoot = 0, fight = 0; const int n = 20000;
            for (int i = 0; i < n; ++i) {
                s.init(a, b); s.pos_a = 0; s.pos_b = 12;
                shoot += game.combat_.resolve_shooting_phased(s.view_a(), s.view_b(), 12, false).wounds_dealt;
                s.init(a, b); s.pos_a = 0; s.pos_b = 1;
                fight += game.combat_.resolve_melee_phased(s.view_a(), s.view_b(), false).wounds_dealt;
            }
            expect("Sergeant in a unit of 5: one model's shots get AP(+1)", shoot / n, 4 * base + 12 * 0.5 * 4 / 6.);
            expect("Sergeant in a unit of 5: one model's melee gets AP(+1)", fight / n, 4 * base + 12 * 0.5 * 4 / 6.);
        }
        sh("Versatile Defense: -1 to hit while stationary", "Hero", "", T + ", Versatile Defense Aura", 12 * 2 / 6. * 0.5);
        sh("Versatile Defense: no effect after moving", "Hero", "", T + ", Versatile Defense Aura", base, 12, false, moved_target);
        sh("Versatile Defense vs Unstoppable: +1 Defense", "Hero", ", Unstoppable", T + ", Versatile Defense Aura", 12 * 0.5 * 2 / 6.);
        {
            auto adv = [&](const char* rules) {
                return int(MovementCalculator::calculate_move_distance(unit(std::string("M [1] Q4+ D4+ | 100pts | ") + rules, "Fist (A1)"),
                                                                       nullptr, MovementContext::MoveType::ADVANCE));
            };
            expect("Rapid Advance: Advance 10\"", adv("Rapid Advance"), 10);
            expect("Rapid Advance Aura: Advance 10\"", adv("Rapid Advance Aura"), 10);
            expect("Speed Buff: Advance 8\" (as Fast)", adv("Speed Buff"), 8);
        }
        {
            // Spell Amplifier on a staff: casting needs 3+ instead of 4+.
            auto book = SpellRegistry::instance().get_faction_spells("Alien Hives");
            auto target_for = [&](const std::string& weapon) {
                Unit c = unit("Caster [1] Q4+ D4+ | 100pts | Caster(6)", weapon);
                Unit e = unit("Def [1] Q4+ D4+ | 100pts | Tough(60)", "Fist (A1)");
                s.init(c, e); s.pos_a = 0; s.pos_b = 6;
                auto cv = s.view_a(); auto ev = s.view_b();
                cv.state->spell_tokens = 6;
                return int(game.spell_caster_.attempt_cast(cv, ev, *book->get_spell(0), 0, 6, true).target_number);
            };
            expect("Spell Amplifier: cast on 3+", target_for("24\" Staff (A1, Spell Amplifier)"), 3);
            expect("No Spell Amplifier: cast on 4+", target_for("24\" Staff (A1)"), 4);
        }
        {
            // Activation-time rules: Morale Debuff, Speed Debuff and Speed Feat.
            Unit a = unit("Att [1] Q4+ D4+ | 100pts | Morale Debuff, Speed Debuff, Speed Feat Aura", "Fist (A1)");
            Unit b = unit("Def [1] Q4+ D4+ | 100pts | Tough(60)", "Fist (A1)");
            s.init(a, b); s.pos_a = -12; s.pos_b = 6;
            game.activate_unit(true);
            expect("Morale Debuff: enemy's next Morale Test at -1", s.view_b().state->morale_penalty, 1);
            expect("Speed Debuff: enemy's next move -2\"/-4\"", s.view_b().state->speed_spell, -2);
            expect("Speed Feat: used once", s.view_a().state->resources.speed_feat_used, 1);
            s.view_a().state->speed_spell = 0;
            game.activate_unit(true);
            expect("Speed Feat: not again", s.view_a().state->speed_spell, 0);
            expect("Speed Debuff: does not stack past -2\"", s.view_b().state->speed_spell, -2);
        }

        // ---- The last ten v3.6.1 rules (Aircraft is excluded) ----
        {
            bool rejected = false;
            auto parsed = UnitParser::parse_string("Jet [1] Q4+ D4+ | 100pts | Aircraft\nFist (A1)\n", "Alien Hives");
            rejected = parsed.units.size() == 1 && !parsed.units.front().input_issue.view().empty();
            expect("Aircraft loadouts are excluded", rejected, 1);
        }
        // Cover, terrain and transport rules have no effect here but must not block a loadout.
        for (const char* w : {"24\" Gun (A1, Ignores Cover)", "24\" Gun (A1, Ignores Cover when Shooting)"})
            unit("Att [1] Q4+ D4+ | 100pts | Hero", w);
        for (const char* r : {"Transport(11)", "Grounded Defense Aura", "Grounded Evasion", "Ignores Cover Aura"})
            unit(std::string("Att [1] Q4+ D4+ | 100pts | ") + r, "Fist (A1)");
        std::cout << "ok   cover, terrain and transport rules are accepted as no-ops\n";
        expect("Assault: the gun also fights in melee",
               mean("Hero", "24\" Gun (A12, Assault)", T, true, false, 1, false, nullptr), base);
        expect("Assault: alongside the melee weapons",
               mean("Hero", "24\" Gun (A12, Assault), Blade (A12)", T, true, false, 1, false, nullptr), 2 * base);
        sh("Pierce: AP(+1) beyond half range", "Hero", ", Pierce", T, 12 * 0.5 * 4 / 6., 18);
        sh("Pierce: no AP within half range", "Hero", ", Pierce", T, base, 12);
        sh("Sturdy without Pierce", "Hero", "", T + ", Sturdy", 12 * 0.5 * 2 / 6., 12);
        sh("Pierce ignores Sturdy's +1 Defense", "Hero", ", Pierce", T + ", Sturdy", base, 12);
        expect("Scourge: 2 phantom wounds per Defense 1",
               mean("Hero", gun + ", Scourge)", T, false, false, 12, false, nullptr,
                    [](GameState& g) { return double(g.view_b().state->scourge); }), 2.0);
        sh("Scourge: real wounds unchanged", "Hero", ", Scourge", T, base);
        {
            // Tough(6) with 2 wounds is above half; 2 phantom wounds push it to the Morale Test.
            Unit v = unit("Def [1] Q6+ D4+ | 100pts | Tough(6)", "Fist (A1)");
            Unit o = unit("Att [1] Q4+ D4+ | 100pts | Hero", "Fist (A1)");
            auto shaken_rate = [&](u16 phantom) {
                double shaken = 0; const int n = 4000;
                for (int i = 0; i < n; ++i) {
                    s.init(o, v);
                    s.view_b().state->models[0].wounds_taken = 2;
                    s.view_b().state->scourge = phantom;
                    game.combat_.check_morale(s.view_b(), false, 0, 0, false);
                    shaken += s.view_b().is_shaken() || s.view_b().is_routed();
                }
                return shaken / n;
            };
            expect("Scourge phantom wounds trigger the half-strength test", shaken_rate(2), 5 / 6.);
            expect("No phantom wounds: no test", shaken_rate(0), 0.0);
        }
        {
            Unit a = unit("Att [1] Q4+ D4+ | 100pts | Hero", "Blade (A12)");
            Unit b = unit("Def [1] Q4+ D4+ | 100pts | Tough(60)", "Shield (A1, Parry(3))");
            double total = 0; const int n = 20000;
            for (int i = 0; i < n; ++i) {
                s.init(a, b); s.pos_a = 0; s.pos_b = 1;
                total += game.combat_.resolve_melee_phased(s.view_a(), s.view_b(), false).wounds_dealt;
            }
            expect("Parry(3) defender", total / n, (6 - 0.5) * 0.5);
        }
        {
            // Unwieldy: a charger with only Unwieldy weapons is killed before it strikes.
            auto charge = [&](const std::string& weapon) {
                Unit a = unit("Att [1] Q4+ D4+ | 100pts | Hero", weapon);
                Unit b2 = unit("Def [1] Q2+ D4+ | 100pts | Tough(60)", "Fist (A12, AP(4))");
                double dealt = 0; const int n = 4000;
                for (int i = 0; i < n; ++i) {
                    s.init(a, b2); s.pos_a = 0; s.pos_b = 1; s.in_melee = true;
                    s.view_b().state->activated = true;
                    game.execute_melee_round(true, true, 1);
                    dealt += s.view_b().model_wounds_taken(0);
                }
                return dealt / n;
            };
            expect("Charging without Unwieldy strikes first", charge("Blade (A12)"), base);
            expect("Unwieldy: strikes last when charging", charge("Blade (A12, Unwieldy)"), 0.0);
        }
        sh("Artillery: +1 to hit on Hold over 12\"", "Artillery", "", T, 4.0, 18);
        sh("Artillery: not after moving", "Artillery", "", T, base, 18, true);
        sh("Artillery target: -1 to be hit from over 12\"", "Hero", "", T + ", Artillery", 2.0, 18);
        sh("Artillery target: not within 12\"", "Hero", "", T + ", Artillery", base, 12);
        expect("Musician: Advance 7\"", int(MovementCalculator::calculate_move_distance(
            unit("M [1] Q4+ D4+ | 100pts | Musician", "Fist (A1)"), nullptr, MovementContext::MoveType::ADVANCE)), 7);
        expect("Musician: Rush 13\"", int(MovementCalculator::calculate_move_distance(
            unit("M [1] Q4+ D4+ | 100pts | Musician", "Fist (A1)"), nullptr, MovementContext::MoveType::RUSH)), 13);
        {
            Unit a = unit("Att [1] Q4+ D4+ | 100pts | Fatigue Debuff", "Fist (A1)");
            Unit b = unit("Def [1] Q4+ D4+ | 100pts | Tough(60)", "Fist (A1)");
            double fatigued = 0; const int n = 4000;
            for (int i = 0; i < n; ++i) {
                s.init(a, b); s.pos_a = -12; s.pos_b = 6;
                game.activate_unit(true);
                fatigued += s.view_b().is_fatigued();
            }
            expect("Fatigue Debuff: enemy fails Q4+ half the time", fatigued / n, 0.5);
        }
        {
            Unit a = unit("Att [1] Q4+ D4+ | 100pts | Tough(6), Reanimation Aura", "Fist (A1)");
            Unit b = unit("Def [1] Q4+ D4+ | 100pts | Tough(60)", "Fist (A1)");
            Unit sq = unit("Squad [3] Q4+ D4+ | 100pts | Reanimation Aura", "3x Fist (A1)");
            double left = 0, revived = 0; const int n = 4000;
            for (int i = 0; i < n; ++i) {
                s.init(a, b); s.pos_a = -30; s.pos_b = 30;
                s.view_a().state->models[0].wounds_taken = 3;
                s.view_a().state->models[0].state = ModelState::Wounded;
                game.activate_unit(true);
                left += s.view_a().model_wounds_taken(0);
                s.init(sq, b); s.pos_a = -30; s.pos_b = 30;
                s.view_a().apply_wound_to_model(0); s.view_a().apply_wound_to_model(1);
                game.activate_unit(true);
                revived += s.view_a().alive_count();
            }
            expect("Reanimation: wounds back on 5+", left / n, 3 - 3 / 3.);
            expect("Reanimation: models back on 5+", revived / n, 1 + 2 / 3.);
        }
        {
            Unit vr = unit("Att [1] Q4+ D4+ | 100pts | Versatile Reach Aura", "Fist (A1)");
            Unit plain = unit("Att [1] Q4+ D4+ | 100pts | Hero", "Fist (A1)");
            Unit gunner = unit("Att [1] Q4+ D4+ | 100pts | Versatile Reach Aura", "24\" Gun (A1)");
            Unit b = unit("Def [1] Q4+ D4+ | 100pts | Tough(60)", "Fist (A1)");
            // Charging at 14" shows up as melee wounds (Fist A1: 0.25 per charge on average).
            auto charged = [&](const Unit& u) {
                double w = 0; const int n = 4000;
                for (int i = 0; i < n; ++i) {
                    s.init(u, b); s.pos_a = 0; s.pos_b = 14; s.view_b().state->activated = true;
                    game.activate_unit(true);
                    w += s.view_b().model_wounds_taken(0);
                }
                return w / n;
            };
            expect("Versatile Reach: +2\" charge reaches 14\"", charged(vr), 0.25);
            expect("Without it: no charge at 14\"", charged(plain), 0.0);
            s.init(gunner, b); s.pos_a = 0; s.pos_b = 40;
            game.activate_unit(true);
            expect("Versatile Reach: +4\" range otherwise", s.view_a().state->range_spell, 4);
        }

        std::cout << (failures ? "FAILED " : "All rule averages passed ") << failures << "\n";
        return failures ? 1 : 0;
    }
};
}

int main() {
    try { return battle::P2Scenarios{}.run(); }
    catch (const std::exception& e) { std::cerr << e.what() << "\n"; return 1; }
}
