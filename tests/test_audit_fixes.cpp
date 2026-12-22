// Checks for the problems found by the Dec 22 2026 review of the simulator. Averages are
// compared with the values the official v3.6.1 rule texts give; AI choices are counted.
#include "core/faction_rules.hpp"
#include "engine/game_runner.hpp"
#include "parser/unit_parser.hpp"
#include <cmath>
#include <functional>
#include <iostream>
#include <stdexcept>
#include <string>
using namespace battle;

namespace battle {
// GameRunner befriends P2Scenarios; this is a separate executable.
struct P2Scenarios {
    using Prepare = std::function<void(UnitView, UnitView)>;
    DiceRoller dice{20261222};
    GameRunner game{dice, nullptr};
    GameState& s = game.state_;
    int failures = 0;

    static Unit unit(const std::string& header, const std::string& weapons) {
        auto u = UnitParser::parse_unit(header, weapons, "Alien Hives");
        if (!u || !u->input_issue.view().empty()) throw std::runtime_error("bad unit: " + header + " / " + weapons);
        return *u;
    }
    static Unit one(const std::string& rules, const std::string& weapons, const std::string& stats = "Q4+ D4+") {
        return unit("One [1] " + stats + " | 100pts | " + rules, weapons);
    }

    void check(const std::string& name, bool ok, const std::string& detail = "") {
        std::cout << (ok ? "ok   " : "FAIL ") << name << (detail.empty() ? "" : ": " + detail) << "\n";
        failures += !ok;
    }
    void expect(const std::string& name, double got, double want) {
        check(name, std::abs(got - want) <= std::max(0.05, 0.04 * want),
              std::to_string(got) + " (expected " + std::to_string(want) + ")");
    }

    // Average wounds the second unit loses when `act` happens.
    double loss(const Unit& a, const Unit& b, const Prepare& act, int n = 20000) {
        double total = 0;
        for (int i = 0; i < n; ++i) {
            s.init(a, b);
            auto x = s.view(true), y = s.view(false);
            const int before = y.total_wounds_remaining();
            act(x, y);
            total += before - y.total_wounds_remaining();
        }
        return total / n;
    }
    void shoot(UnitView x, UnitView y) { game.combat_.resolve_shooting_phased(x, y, 12, false); }
    void strike(UnitView x, UnitView y, bool charge) { game.combat_.resolve_melee_phased(x, y, charge); }

    void attacks() {
        const Unit big = one("Tough(200)", "Fist (A1)");
        const Unit crowd = unit("Crowd [20] Q4+ D4+ | 100pts | Fearless", "20x Fist (A1)");
        const Unit squad = unit("Squad [5] Q4+ D4+ | 100pts | Fearless", "4x 24\" Rifle (A4), 1x 24\" Plasma (A4)");
        for (int alive : {5, 2, 1})
            expect(std::to_string(alive) + " of 5 models left shoot one gun each", loss(squad, crowd, [&](UnitView x, UnitView y) {
                for (int m = alive; m < 5; ++m) x.apply_wound_to_model(static_cast<u8>(m));
                shoot(x, y);
            }), alive);

        for (const char* rule : {"Surge", "Furious", "Rending", "Bane"})
            expect(std::string("Fatigued 6s do not trigger ") + rule,
                   loss(one("Fearless", std::string("Blade (A60, ") + rule + ")"), big, [&](UnitView x, UnitView y) {
                       x.set_fatigued(true);
                       strike(x, y, true);
                   }), std::string(rule) == "Bane" ? 10 * 0.5 * 7 / 6. : 5);

        // Deadly(3): the wound is multiplied first, then each one is ignored on 5+.
        const Unit tough = unit("Wall [5] Q4+ D4+ | 100pts | Tough(3), Regeneration", "5x Fist (A1)");
        double killed = 0;
        const Unit laser = one("Fearless", "24\" Laser (A1, Deadly(3))");
        loss(laser, tough, [&](UnitView x, UnitView y) { shoot(x, y); killed += 5 - y.alive_count(); }, 40000);
        expect("Deadly(3) against Tough(3) and Regeneration kills", killed / 40000, 0.25 * 8 / 27.);

        // "Once": the whole attack, not only the first weapon.
        const Unit two = one("Fearless", "24\" Gun (A12), 24\" Pistol (A12)");
        int kept = 0;   // only when no wound got through at all
        expect("Regeneration from a spell covers every weapon", loss(two, big, [&](UnitView x, UnitView y) {
            ActiveModifier m(RuleId::Regeneration, 1);
            m.source = ModifierSource::BUFF;
            m.duration = ModifierDuration::ONE_USE;
            y.modifiers().add_modifier(m);
            shoot(x, y);
            kept += y.modifiers().has_rule(RuleId::Regeneration);
        }), 6 * 4 / 6.);
        check("and is then gone", kept < 100, std::to_string(kept) + " of 20000 left");
        expect("One Precision Tag helps both guns", loss(two, big, [&](UnitView x, UnitView y) {
            x.state->resources.precision_tags = 1;
            shoot(x, y);
        }), 24 * 4 / 6. * 0.5);

        expect("Limited and Assault: one use, shooting or melee",
               loss(one("Fearless", "12\" Gun (A12, Assault, Limited)"), big, [&](UnitView x, UnitView y) {
                   shoot(x, y);
                   strike(x, y, false);
               }), 3);
    }

    void automatic_hits() {
        const Unit rammer = one("Impact(60)", "Fist (A1)", "Q6+ D4+");
        const double fist = 1 / 6.;
        auto ram = [&](UnitView x, UnitView y) { strike(x, y, true); };
        expect("Impact against Defense 4+", loss(rammer, one("Tough(200)", "Fist (A1)"), ram), 25 + fist / 2);
        expect("Impact against Shielded", loss(rammer, one("Tough(200), Shielded", "Fist (A1)"), ram), 50 / 3. + fist / 3);
        expect("Impact against Regeneration", loss(rammer, one("Tough(200), Regeneration", "Fist (A1)"), ram), (25 + fist / 2) * 4 / 6.);

        // Impact hits come before Counter strikes back.
        const Unit spear = one("Fearless", "Spear (A60, Counter)");
        const Unit ram_unit = one("Tough(200), Impact(60)", "Fist (A1)");   // the game keeps pointers to its units
        double lost = 0;
        for (int i = 0; i < 4000; ++i) {
            s.init(ram_unit, spear);
            s.pos_a = -2;
            s.pos_b = 2;
            game.execute_charge(true);
            lost += 200 - s.view(true).total_wounds_remaining();
        }
        expect("Impact kills the Counter unit before it strikes", lost / 4000, 0);

        double back = 0;
        const Unit expert = one("Tough(200), Versatile Expert", "Blade (A60)", "Q4+ D2+");
        const Unit fist_unit = one("Tough(200)", "Fist (A1)");
        for (int i = 0; i < 6000; ++i) {
            s.init(fist_unit, expert);
            s.pos_a = -2;
            s.pos_b = 2;
            game.execute_charge(true);
            back += 200 - s.view(true).total_wounds_remaining();
        }
        expect("Versatile Expert does nothing when striking back", back / 6000, 15);
    }

    void takedown() {
        const Unit crowd = unit("Crowd [10] Q4+ D4+ | 100pts | Fearless", "10x Fist (A1)");
        for (const bool melee : {false, true}) {
            const std::string gun = melee ? "" : "24\" ";
            const Unit snipers = unit("Snipers [5] Q4+ D4+ | 100pts | Fearless", "5x " + gun + "Rifle (A1, AP(1), Takedown)");
            auto attack = [&](UnitView x, UnitView y) { if (melee) strike(x, y, false); else shoot(x, y); };
            expect("each Takedown model picks its own target", loss(snipers, crowd, attack), 5 * 0.5 * 4 / 6.);

            // Six attacks that each do a wound one time in four: three wounds are one dead model.
            const Unit three = unit("Snipers [3] Q4+ D4+ | 100pts | Fearless", "3x " + gun + "Rifle (A1, Takedown)");
            double killed = 0;
            loss(three, unit("Wall [3] Q4+ D4+ | 100pts | Tough(3)", "3x Fist (A1)"), [&](UnitView x, UnitView y) {
                attack(x, y);
                attack(x, y);
                killed += 3 - y.alive_count();
            }, 40000);
            check("Takedown finishes a wounded model", std::abs(killed / 40000 - 0.1697) < 0.01, std::to_string(killed / 40000));

            // Protection Feat covers the wounds of the whole attack, however many models did them.
            expect("Protection Feat against several snipers", loss(snipers, unit("Crowd [10] Q4+ D4+ | 100pts | Protection Feat", "10x Fist (A1)"), attack),
                   5 * 0.5 * 4 / 6. * 4 / 6.);

            // Deadly(3) kills one, then the rest does its 6 wounds, wherever the weapon is listed.
            const Unit wall = unit("Wall [10] Q4+ D6+ | 100pts | Tough(3)", "10x Fist (A1)");
            const Unit mixed = unit("Squad [2] Q2+ D4+ | 100pts | Fearless",
                                    gun + "Rifle (A12, Reliable), " + gun + "Laser (A6, AP(4), Deadly(3), Reliable)");
            const Unit swapped = unit("Squad [2] Q2+ D4+ | 100pts | Fearless",
                                      gun + "Laser (A6, AP(4), Deadly(3), Reliable), " + gun + "Rifle (A12, Reliable)");
            expect("Deadly goes first", loss(mixed, wall, attack), loss(swapped, wall, attack));
        }
    }

    void melee() {
        const Unit big = one("Tough(200)", "Fist (A1)");
        expect("Warbound and Shred each give a wound for a 1",
               loss(one("Warbound", "Blade (A60, Shred)"), big, [&](UnitView x, UnitView y) { strike(x, y, true); }), 30 * (0.5 + 2 / 6.));

        // The charger is not Fatigued yet when the enemy strikes back.
        auto struck_back = [&](const std::string& charger, const std::string& defender) {
            const Unit first = one("Tough(200)" + charger, "Fist (A1)"), second = one("Tough(200)", "Blade (A60" + defender + ")");
            double lost = 0;
            for (int i = 0; i < 6000; ++i) {
                s.init(first, second);
                s.pos_a = -2;
                s.pos_b = 2;
                game.execute_charge(true);
                lost += 200 - s.view(true).total_wounds_remaining();
                if (!s.view(true).is_fatigued() || !s.view(false).is_fatigued()) throw std::runtime_error("not Fatigued after a melee");
            }
            return lost / 6000;
        };
        expect("Dodge helps a charger against the strike back", struck_back(", Dodge", ""), 60 / 3. * 0.5);
        expect("Reap does nothing to a fresh charger", struck_back("", ", Reap"), 15);
        expect("Purge does nothing to a fresh charger", struck_back("", ", Purge"), 15);
    }

    void spells() {
        const Unit caster = one("Caster(1), Tough(200)", "Fist (A1)");
        auto cast = [&](const std::string& name, const char* wording, SpellHitRules rules, const std::string& target,
                        double want, const char* stats = "Q4+ D4+") {
            SpellDef spell;
            spell.wording = wording;
            spell.effect_type = SpellEffectType::DirectDamage;
            spell.target_type = SpellTargetType::EnemyDirect;
            spell.hits = 12;
            spell.range = 18;
            spell.hit_rules = rules;
            expect("Spell: " + name, loss(caster, one(target, "Fist (A1)", stats), [&](UnitView x, UnitView y) {
                SpellCastResult result;
                game.spell_caster_.apply_spell_effect(x, y, spell, result, true, 6);
            }), want);
        };
        const std::string T = "Tough(200)";
        cast("12 hits", "12 hits", {}, T, 6);
        cast("Shielded does not work against spells", "12 hits", {}, T + ", Shielded", 6);
        cast("Fracture", "12 hits with Fracture", {}, T, 10 * 0.5 + 2 * 5 / 6.);
        cast("Shatter", "12 hits with Shatter", {}, T, 10 * 0.5 + 2 * 5 / 6.);
        cast("Hazardous", "12 hits with Hazardous", {}, T, 10);
        cast("Regeneration", "12 hits", {}, T + ", Regeneration", 4);
        cast("Lacerate re-rolls saves of 6", "12 hits with Lacerate", {}, T, 7);
        cast("Puncture ignores Regeneration", "12 hits with Puncture", {}, T + ", Regeneration", 6);
        {   // Three hits that go through go for a fresh model, not for one that is nearly dead.
            SpellDef spell;
            spell.effect_type = SpellEffectType::DirectDamage;
            spell.target_type = SpellTargetType::EnemyDirect;
            spell.hits = 3;
            spell.range = 18;
            spell.target_model = true;
            spell.hit_rules.ap = 4;
            const Unit wall = unit("Wall [3] Q4+ D4+ | 100pts | Tough(3)", "3x Fist (A1)");
            expect("Spell at one model does the most wounds", loss(caster, wall, [&](UnitView x, UnitView y) {
                y.apply_wound_to_model(0);
                y.apply_wound_to_model(0);
                SpellCastResult result;
                game.spell_caster_.apply_spell_effect(x, y, spell, result, true, 6);
            }) - 2, 3 * 5 / 6.);
        }
        cast("Puncture against Defense 3+", "12 hits with Puncture", {}, T, 8, "Q4+ D3+");
    }

    void shields() {
        for (int shields : {1, 2, 3}) {
            const Unit u = unit("Guard [5] Q4+ D5+ | 100pts | " + std::to_string(shields) + "x Defense(3)", "5x Fist (A1)");
            check(std::to_string(shields) + " of 5 models with a shield: most models count",
                  u.defense_of(5) == (shields > 2 ? 3 : 5));
        }
        const Unit team = unit("Squad [5] Q4+ D5+ | 100pts | 1x Tough(3)", "5x Fist (A1)");
        int tough = 0, total = 0;
        for (int i = 0; i < team.model_count; ++i) {
            tough += team.models[size_t(i)].tough == 3;
            total += team.models[size_t(i)].tough;
        }
        check("a Weapon Team is one Tough(3) model", tough == 1 && total == 7);

        // Who holds what: `alive` models left, the last ones.
        auto held = [](const Unit& u, const char* weapon, int alive) {
            for (int i = 0; i < u.weapon_count; ++i)
                if (u.weapons[size_t(i)].name.view() == weapon) return int(u.weapons[size_t(i)].held(static_cast<u8>(alive), u.model_count));
            throw std::runtime_error(std::string("no weapon ") + weapon);
        };
        const Unit mixed = unit("Destroyers [3] Q3+ D3+ | 200pts | 1x Defense(2), Tough(3)",
                                "2x Hand Weapon (A1), Energy Fist (A3, AP(2)), 18\" Rifle (A3), 30\" Gatling (A6)");
        check("the model with a shield has no gun", !held(mixed, "Rifle", 1) && !held(mixed, "Gatling", 1) &&
              held(mixed, "Energy Fist", 1) == 1 && held(mixed, "Rifle", 3) == 1 && held(mixed, "Gatling", 3) == 1);
        const Unit infantry = unit("Infantry [10] Q5+ D5+ | 140pts | 1x Tough(3)",
                                   "10x Strike (A1), 7x 24\" Rifle (A1), 18\" Shredder (A3, AP(4)), 24\" Plasma (A2, AP(4)), 30\" Mortar (A1)");
        check("the Weapon Team holds the team's gun", held(infantry, "Mortar", 1) == 1 && !held(infantry, "Plasma", 1));
        const Unit pistols = unit("Raiders [5] Q4+ D4+ | 100pts | Fearless",
                                  "12\" Pistol (A1, Assault), 4x 12\" Carbine (A1, Assault), 2x Axe (A1), 3x Sword (A1)");
        bool same = true;
        for (int i = 0; i < pistols.weapon_count; ++i)
            same &= pistols.weapons[size_t(i)].first == pistols.weapons[pistols.main_profile(static_cast<u8>(i))].first;
        check("an Assault weapon is on one model, shooting and in melee", same);
        const Unit split = unit("Raiders [5] Q4+ D4+ | 100pts | Fearless", "24\" Gun (A1), 24\" Sgt. Gun (A1), 3x 24\" Rifle (A2)");
        const Unit merged = unit("Raiders [5] Q4+ D4+ | 100pts | Fearless", "2x 24\" Gun (A1), 3x 24\" Rifle (A2)");
        for (int alive = 1; alive <= 5; ++alive)
            same &= held(split, "Rifle", alive) == held(merged, "Rifle", alive) &&
                held(split, "Gun", alive) + held(split, "Sgt. Gun", alive) == held(merged, "Gun", alive);
        check("a weapon's name doesn't change who holds it", same);
    }

    // How often the unit charges an enemy `gap` inches away when nothing holds the objective.
    int charges(const Unit& a, int at, int enemy) {
        static const Unit prey = unit("Prey [5] Q4+ D4+ | 130pts | Fearless", "5x Fist (A1)");
        int n = 0;
        for (int i = 0; i < 100; ++i) {
            s.init(a, prey);
            s.pos_a = static_cast<i8>(at);
            s.pos_b = static_cast<i8>(enemy);
            game.activate_unit(true);
            n += s.view(true).is_fatigued() || s.view(true).is_out_of_action();
        }
        return n;
    }

    void decisions() {
        const Unit fast = unit("Claws [10] Q5+ D5+ | 130pts | Flying", "10x Claws (A1)");
        const Unit slow = unit("Brutes [3] Q4+ D3+ | 130pts | Slow, Tough(3)", "3x Claws (A3)");
        check("melee units charge what they can reach", charges(fast, -8, -1) == 100);
        check("Slow melee units too", charges(slow, -8, -1) == 100);

        const Unit even = one("Tough(3)", "24\" Gun (A2), Blade (A2)");
        check("a tie between shooting and fighting shoots", charges(even, -8, 0) == 0);

        auto type = [&](const std::string& rules, const std::string& weapons) { return one(rules, weapons).ai_type; };
        check("Blast counts for the AI type", type("Hero", "24\" Gun (A2, Blast(3)), Blade (A3)") != AIType::Melee);
        check("Impact counts for the AI type", type("Impact(6)", "24\" Gun (A1), Blade (A1)") != AIType::Shooting);

        // Cumbersome: Hold unless something better; it must still walk to the objective.
        const Unit gun = one("Tough(6)", "36\" Cannon (A2, Cumbersome)");
        const Unit far = one("Tough(200)", "Fist (A1)");
        s.init(gun, far);
        s.pos_a = -12;
        s.pos_b = 40;
        for (int i = 0; i < 4; ++i) {
            game.activate_unit(true);
            s.next_round();
        }
        check("a Cumbersome gun walks to a free objective", std::abs(int(s.pos_a)) <= 3, std::to_string(int(s.pos_a)));

        // Before a Rush only a spell that makes the Rush longer, before an Advance the same.
        SpellDef advance, rush;
        advance.advance = 4;
        rush.rush = 6;
        advance.target_type = rush.target_type = SpellTargetType::FriendlyBuff;
        check("movement spells fit the move", SpellCaster::helps(advance, ActionType::Advance) && !SpellCaster::helps(advance, ActionType::Rush) &&
              SpellCaster::helps(rush, ActionType::Rush) && !SpellCaster::helps(rush, ActionType::Advance));

        // Fighters stop just outside a fighter's 12" charge, but come close to shooters.
        auto gap = [&](const Unit& mover, const Unit& enemy, int from, int to) {
            s.init(mover, enemy);
            s.pos_a = static_cast<i8>(from);
            s.pos_b = static_cast<i8>(to);
            game.activate_unit(true);
            return int(s.distance_between());
        };
        const Unit fighter = one("Tough(200)", "Blade (A2)");
        check("stops outside the enemy's charge", gap(fighter, fighter, -12, 12) == 13);
        check("comes close to a shooter", gap(fighter, one("Tough(200)", "24\" Gun (A2)"), -12, 12) == 12);
        check("does not give up the objective for it", gap(fighter, fighter, -12, 4) < 12);
        check("and outside the reach of its free move", gap(fighter, one("Tough(200), Wolfborn", "Blade (A2)"), -12, 12) == 15);
        const Unit pistols = one("Tough(200)", "12\" Pistol (A60), Blade (A200)");
        check("does not advance for a shot it can't get", gap(pistols, fighter, -10, 12) == 13 && std::abs(int(s.pos_a)) <= 3);
        gap(pistols, one("Tough(3), Self-Destruct(3)", "Blade (A2)"), -12, 6);
        check("takes the marker from a Self-Destruct unit", std::abs(int(s.pos_a)) <= 3, std::to_string(int(s.pos_a)));
        check("shoots on the way in", gap(pistols, fighter, -12, 6) == 12 && s.view(false).total_wounds_remaining() < 200);

        const Unit runner = one("Tough(6), Hit & Run", "24\" Gun (A1)");
        s.init(runner, far);
        s.pos_a = 0;
        s.pos_b = 20;
        game.activate_unit(true);
        check("Hit & Run does not give up the objective", std::abs(int(s.pos_a)) <= 3, std::to_string(int(s.pos_a)));
    }

    int run() {
        initialize_faction_rules();
        attacks();
        automatic_hits();
        takedown();
        melee();
        spells();
        shields();
        decisions();
        std::cout << (failures ? "FAILED " : "All review fixes hold ") << failures << "\n";
        return failures ? 1 : 0;
    }
};
}

int main() {
    try { return battle::P2Scenarios{}.run(); }
    catch (const std::exception& e) { std::cerr << e.what() << "\n"; return 1; }
}
