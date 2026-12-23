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

    // Counts how often `test` holds.
    double share(const std::function<bool()>& test, int n = 4000) {
        int yes = 0;
        for (int i = 0; i < n; ++i) yes += test();
        return double(yes) / n;
    }

    void dice_rolls() {
        std::array<int, 7> faces{};
        for (int i = 0; i < 6000; ++i) {
            dice.enable_roll_recording(true);
            dice.roll_d6_target(7, 4);
            for (u8 f : dice.take_recorded_rolls()) ++faces[f];
            dice.enable_roll_recording(false);
        }
        bool even = true;
        for (int f = 1; f <= 6; ++f) even &= std::abs(faces[size_t(f)] / 42000. - 1 / 6.) < 0.01;
        check("every face comes up equally often", even);
    }

    void small_attack_rules() {
        const Unit big = one("Tough(200)", "Fist (A1)");
        const Unit squad = unit("Squad [5] Q4+ D4+ | 100pts | 1x Impact(6)", "5x Blade (A1)");
        expect("only the models with Impact roll it", loss(squad, big, [&](UnitView x, UnitView y) {
            game.combat_.resolve_melee_phased(x, y, true, 0, WeaponFilter::IMPACT_ONLY); }), 6 * 5 / 6. / 2);
        const Unit tyrant = one("Tough(200)", "Blade (A6, Rending)");
        const Unit wall = one("Tough(200), Fortified", "Fist (A1)");
        // 2 hits with AP(0) and 1 with AP(4 - 1).
        expect("Fortified also lowers the AP of Rending", loss(tyrant, wall, [&](UnitView x, UnitView y) { strike(x, y, false); }), 2 / 2. + 5 / 6.);
        const Unit half = unit("Half [4] Q4+ D4+ | 100pts | 2x Fortified, Tough(50)", "4x Fist (A1)");
        const Unit lance = one("Tough(200)", "Lance (A60, AP(1))");
        expect("Fortified needs most models", loss(lance, half, [&](UnitView x, UnitView y) { strike(x, y, false); }, 4000), 30 * 4 / 6.);
        const Unit shield = one("Tough(200)", "Sword (A1, Parry(2))");
        expect("Parry rolls X dice for all hits together", loss(one("Tough(200)", "Blade (A12, Reliable)"), shield,
            [&](UnitView x, UnitView y) { strike(x, y, false); }), (10 - 2 / 6.) / 2);
        const Unit spears = unit("Spears [5] Q4+ D4+ | 100pts | Tough(40)", "5x Spear (A1, Brace(3))");
        const Unit bull = one("Tough(200), Impact(10)", "Fist (A1)");
        check("Brace sits on the weapon", RegistryCombatResolver::brace_of((s.init(bull, spears), s.view(false))) == 3);
        const Unit risky = one("Tough(200)", "24\" Launcher (A6, Hazardous)");
        double own = 0;
        for (int i = 0; i < 20000; ++i) {
            s.init(risky, big);
            shoot(s.view(true), s.view(false));
            own += 200 - s.view(true).total_wounds_remaining();
        }
        expect("Hazardous wounds its bearer on every 1", own / 20000, 1);
    }

    void morale_rules() {
        const Unit plain = one("Tough(12)", "Fist (A1)"), brave = one("Tough(12), Fearless", "Fist (A1)");
        const Unit banner = one("Tough(12), Banner", "Fist (A1)"), bravery = one("Tough(12), Bravery Aura", "Fist (A1)");
        const auto passes = [&](const Unit& u, bool forced, bool shaken = false) {
            return share([&] {
                s.init(plain, u);
                if (shaken) s.state_b.become_shaken();
                return roll_morale_test(s.view(false), dice, nullptr, forced);
            }, 20000);
        };
        expect("a forced Morale Test on Quality 4+", passes(plain, true), 0.5);
        expect("Fearless counts for it", passes(brave, true), 0.75);
        expect("Bravery counts for it", passes(bravery, true), 4 / 6.);
        expect("a Banner only after shooting and melee", passes(banner, true), 0.5);
        expect("a Banner after shooting", passes(banner, false), 4 / 6.);
        check("Shaken units always fail", passes(plain, true, true) == 0);

        // Wounds from anything outside melee call for a test at the end of the activation.
        const Unit weak = unit("Weak [2] Q6+ D6+ | 100pts | Tough(1)", "2x Fist (A1)");
        const Unit flyer = one("Tough(6), Flying, Crossing Attack(30)", "Fist (A1)");
        int tested = 0, halved = 0;
        for (int i = 0; i < 600; ++i) {
            s.init(flyer, weak);
            s.pos_a = -3; s.pos_b = 0;
            game.travel(true, 12);
            if (s.view(false).alive_count() != 1) continue;
            ++halved;
            tested += s.state_b.pending_morale;
        }
        check("Crossing Attack wounds lead to a Morale Test", tested == halved);

        const Unit stubborn = unit("Stubborn [10] Q6+ D6+ | 100pts | No Retreat", "10x Fist (A1)");
        double left = 0;
        for (int i = 0; i < 4000; ++i) {
            s.init(plain, stubborn);
            for (u8 m = 0; m < 5; ++m) s.view(false).apply_wound_to_model(m);
            game.combat_.check_morale(s.view(false), true, 5, 0, false);
            left += s.view(false).alive_count();
            check_quietly(!s.state_b.is_out_of_action() || !s.view(false).alive_count());
        }
        expect("No Retreat: one die for each wound left", left / 4000, 2.5 * 5 / 6 + 5 / 6.);   // 1 in 6 passes
    }
    void check_quietly(bool ok) { if (!ok) check("No Retreat never routs", false); }

    void small_spell_rules() {
        Unit wizard = one("Tough(12), Caster(2)", "24\" Gun (A1), Blade (A1)"), foe = one("Tough(12), Caster(2)", "Blade (A6)");
        SpellCaster& caster = game.spell_caster_;
        const auto spell = [](const char* book, const char* name) {
            const auto* all = SpellRegistry::instance().get_faction_spells(book);
            for (u8 i = 0; i < all->spell_count; ++i) if (all->get_spell(i)->name.view() == name) return *all->get_spell(i);
            throw std::runtime_error(name);
        };
        for (const int gap : {18, 19}) {
            s.init(wizard, foe);
            s.state_a.spell_tokens = s.state_b.spell_tokens = 2;
            auto a = s.view(true), b = s.view(false);
            caster.attempt_cast(a, b, spell("Infected Colonies", "Brain Infestation"), 0, static_cast<i8>(gap), true);
            check("casters block within 18\"", s.state_b.spell_tokens == (gap == 18 ? 1 : 2));
        }
        const auto cast = [&](const SpellDef& what) {
            s.init(wizard, foe);
            auto a = s.view(true), b = s.view(false);
            SpellCastResult r;
            caster.apply_spell_effect(a, b, what, r, true, 6);
        };
        cast(spell("Infected Colonies", "Brain Infestation"));
        dice.prescribe({4, 4, 4, 4, 4, 4});
        const auto hit = game.combat_.resolve_melee_phased(s.view(false), s.view(true), true).wounds_dealt;
        check("Brain Infestation counts in melee", hit == 0 && !s.view(false).modifiers().has_rule(RuleId::Imprecise));
        cast(spell("Orc Marauders", "Head Bang"));
        dice.prescribe(std::vector<u8>(20, 1));
        game.combat_.resolve_shooting_phased(s.view(true), s.view(false), 6, false);
        check("Head Bang waits for the melee", s.view(true).modifiers().has_rule(RuleId::Rending));
        game.combat_.resolve_melee_phased(s.view(true), s.view(false), true);
        check("and is used there", !s.view(true).modifiers().has_rule(RuleId::Rending));
    }

    // Found by the review of the small fixes.
    void fourth_review() {
        const auto prefers = [&](const char* rules, const char* weapon, const char* foe, const char* stats = "Q3+ D4+") {
            const Unit a = one(rules, weapon, stats), b = one(foe, "Fist (A1)");     // the state points at them
            s.init(a, b);
            return RegistryCombatResolver::prefers_ap(s.view(true), s.view(false), true);
        };
        check("AP(+1) is picked where it helps", prefers("Versatile Expert, Tough(3)", "Blade (A4)", "Tough(3)"));
        check("but not when Fortified takes it off again", !prefers("Versatile Expert, Tough(3)", "Blade (A4)", "Tough(3), Fortified"));
        check("nor +1 to hit where a 6 is needed anyway",
              prefers("Versatile Expert, Tough(3)", "Blade (A4)", "Tough(3), Dodge", "Q6+ D4+"));
        for (const bool elusive : {false, true}) {
            const Unit a = one("Tough(3)", "24\" Gun (A4)", "Q5+ D4+");
            const Unit b = one(elusive ? "Tough(3), Versatile Defense, Changebound" : "Tough(3), Versatile Defense", "Fist (A1)");
            s.init(a, b);
            check("Versatile Defense: harder to hit only helps while it can", RegistryCombatResolver::harder_to_hit(s.view(true), s.view(false), false) == !elusive);
        }

        // Ten models, one Plasma, nine Rifles: the Plasma kills its bearer, the Rifles stay.
        const Unit team = unit("Squad [10] Q4+ D4+ | 100pts | Fearless", "9x 24\" Rifle (A1), 24\" Plasma (A60, Hazardous), 10x Fist (A1)");
        const Unit post = one("Tough(200)", "Fist (A1)");
        s.init(team, post);
        auto x = s.view(true);
        u8 rifle = 0, plasma = 0, fist = 0;
        for (u8 w = 0; w < team.weapon_count; ++w)
            (team.weapons[w].name.view() == "Rifle" ? rifle : team.weapons[w].name.view() == "Plasma" ? plasma : fist) = w;
        shoot(x, s.view(false));
        check("a gunner killed by Hazardous takes only its own gun along",
              x.alive_count() == 9 && x.armed(rifle, 9) == 9 && !x.armed(plasma, 9) && x.armed(fist, 9) == 9);
        check("later losses take the others", x.armed(rifle, 4) == 4 && !x.armed(plasma, 4) && x.armed(fist, 4) == 4);

        // Vanguard moves as soon as the unit is deployed, Scouts come last and keep away.
        const Unit van = one("Tough(12), Vanguard", "Blade (A4)"), scout = one("Tough(12), Scout", "Blade (A4)");
        const Unit guns = one("Tough(12), Vanguard", "24\" Gun (A4)"), plain = one("Tough(12)", "Blade (A4)");
        const auto placed = [&](const Unit& a, const Unit& b) {
            s.init(a, b);
            DeploymentProcessor::apply_deployment(s, a, b);
            return std::pair<int, int>(s.pos_a, s.pos_b);
        };
        check("a Scout keeps over 9\" away from Vanguard", placed(van, scout).first == -3 && s.pos_b >= 7 && s.pos_b < 12);
        const auto turned = placed(scout, van);
        check("also when it goes first", turned.second <= 12 && turned.second - turned.first >= 10 && turned.first <= -3);
        check("two Scouts may stand closer", placed(scout, scout).first == -3);
        check("Vanguard shooters stay at range", placed(guns, plain).first == -12 && placed(van, plain).first == -3);

        const Unit dasher = one("Tough(12), Dash", "Blade (A1)", "Q6+ D6+"), brute = one("Tough(200)", "Fist (A12, Reliable)");
        int moved = 0, stunned = 0;
        for (int i = 0; i < 300; ++i) {
            s.init(dasher, brute);
            s.pos_a = -11; s.pos_b = -5;
            game.activate_unit(true);
            if (!s.view(true).is_shaken() || s.view(true).is_out_of_action()) continue;
            ++stunned;
            moved += s.state_a.dashed;
        }
        check("a unit Shaken in its own activation does not Dash", stunned > 5 && !moved, std::to_string(stunned));

        const Unit copy = one("Tough(12), Reinforcement", "Blade (A4)");
        s.init(copy, plain);
        s.view(true).rout();
        s.next_round();
        s.reinforce(true);
        check("a unit that came back as a copy is not lost", s.present(true) && !s.out_round_a);

        // A spell at one model rolls against that model's own Defense.
        SpellDef bolt;
        bolt.effect_type = SpellEffectType::DirectDamage;
        bolt.target_type = SpellTargetType::EnemyDirect;
        bolt.hits = 6;
        bolt.range = 18;
        bolt.target_model = true;
        const Unit guards = unit("Guard [5] Q4+ D5+ | 100pts | 3x Defense(2), Tough(20)", "5x Fist (A1)");
        expect("a spell at one model without a shield", loss(one("Caster(1), Tough(3)", "Fist (A1)"), guards, [&](UnitView a, UnitView b) {
            SpellCastResult result;
            game.spell_caster_.apply_spell_effect(a, b, bolt, result, true, 6);
        }), 6 * 4 / 6.);

        SpellDef slow, slower;
        slow.effect_type = slower.effect_type = SpellEffectType::Movement;
        slow.target_type = slower.target_type = SpellTargetType::EnemyDirect;
        slow.speed = slower.speed = -2;
        s.init(plain, plain);
        s.state_b.speed_spell = 2;
        auto a = s.view(true), b = s.view(false);
        SpellCastResult result;
        game.spell_caster_.apply_spell_effect(a, b, slow, result, true, 6);
        check("speed effects add up", s.state_b.speed_spell == 0);
        game.spell_caster_.apply_spell_effect(a, b, slower, result, true, 6);
        game.spell_caster_.apply_spell_effect(a, b, slower, result, true, 6);
        check("but one spell counts once", s.state_b.speed_spell == -2);
    }

    void order_of_play() {
        const Unit fighter = one("Tough(12)", "Blade (A4)"), post = one("Tough(12), Immobile", "Fist (A1)");
        s.init(post, fighter);
        s.pos_a = -3; s.pos_b = 3;
        s.view(false).become_shaken();
        check("a Shaken unit does not contest", (s.update_objective_control(), s.unit_a_controls_objective()));
        s.move_toward(true, 0, 12);
        check("Immobile units don't move", s.pos_a == -3);
        for (u8 w = 0; w < 12; ++w) s.view(false).apply_wound_to_model(0);
        s.pos_a = -12;
        s.owner = GameState::Owner::None;
        check("an Immobile unit wins as the last one standing", GameResult::determine(s).winner == GameWinner::UnitA);

        const Unit scout = one("Tough(12), Scout", "Blade (A4)");
        s.init(scout, fighter);
        DeploymentProcessor::apply_deployment(s, scout, fighter);
        check("Scouts deploy up to 9\" ahead", s.pos_a == -3);
        const Unit gunner = one("Tough(12), Scout", "24\" Gun (A4)");
        s.init(gunner, fighter);
        DeploymentProcessor::apply_deployment(s, gunner, fighter);
        check("but not further than their guns need", s.pos_a == -12);

        const Unit jumper = one("Tough(12), Teleport", "Blade (A4)");
        s.init(jumper, fighter);
        s.pos_a = -12; s.pos_b = 3;
        check("Teleport counts for the charge", s.can_charge(true));
        s.pos_b = 4;
        check("3\" of it", !s.can_charge(true));
        s.init(fighter, fighter);
        s.pos_a = -12; s.pos_b = -1;
        s.move_toward(true, -1, 11);
        check("only a charge ends within 1\" of an enemy", s.pos_a == -3);
        s.pos_a = -5; s.pos_b = -3;
        s.move_toward(true, 0, 3);
        check("an enemy at the edge does not block the marker", s.pos_a == -2);
        s.pos_a = -9;
        s.move_toward(true, 0, 6);
        check("too far to get around it", s.pos_a == -5);

        const Unit agent = one("Tough(12), Martial Prowess", "24\" Gun (A1)");
        s.init(agent, post);
        game.start_game(agent, post);
        s.pos_a = 0; s.pos_b = 12;
        s.current_round = 1;
        game.run_round();
        check("the side that finished first starts the next round", s.state_a.extra_used && !game.a_goes_first_);

        const Unit copy = one("Tough(12), Reinforcement", "Blade (A4)");
        s.init(copy, fighter);
        s.view(true).rout();
        s.next_round();
        s.reinforce(true);
        check("Reinforcement also follows a rout", s.present(true) && s.returned_a);
        // A destroyed unit counts as the loser of a melee: the other one doesn't test.
        // Wounds from before the melee count, too, and Scourge's extra ones.
        Unit guard = one("Tough(12)", "Blade (A1)", "Q6+ D6+");
        const Unit pike = one("Fearless", "Pike (A2, Counter)", "Q2+ D6+");
        const Unit axe = one("Tough(12)", "Axe (A60, AP(4))", "Q2+ D6+");
        int tested = 0, lost = 0;
        for (int t = 0; t < 500; ++t) {
            s.init(axe, pike);
            s.pos_a = -2; s.pos_b = 2;
            game.wounds_at_start_[0] = 12; game.wounds_at_start_[1] = 1;
            game.execute_charge(true);
            tested += s.view(true).is_shaken();
            s.init(guard, guard);
            s.pos_a = -2; s.pos_b = 2;
            s.state_a.is_fatigued = s.state_b.is_fatigued = true;
            game.wounds_at_start_[0] = 12; game.wounds_at_start_[1] = 12;
            for (int k = 0; k < 4; ++k) s.view(false).apply_wound_to_model(0);
            game.execute_charge(true);
            lost += s.view(false).is_shaken();
        }
        game.wounds_at_start_[0] = game.wounds_at_start_[1] = 0;
        check("whoever wipes out the enemy doesn't test", tested == 0, std::to_string(tested));
        check("wounds from before the melee count", lost > 350, std::to_string(lost));
        // Courage is worth +1, not +2.
        Unit brave = one("Courage", "Blade (A1)");
        int passes = 0;
        for (int t = 0; t < 6000; ++t) {
            s.init(brave, guard);
            game.aura_processor_.process_auras_1v1(brave, guard, s.state_a.modifiers, s.state_b.modifiers, 0, 12, false, true, true);
            passes += game.morale_test_passes(s.view(true));
        }
        expect("Courage counts once", passes / 6000., 4 / 6.);
        s.init(fighter, post);
        s.pos_a = 0; s.pos_b = 1;
        s.state_a.moved = true;
        s.state_a.reset_activation_state();
        check("a new activation starts without having moved", !s.state_a.moved && s.state_a.moved_before);
    }

    int run() {
        initialize_faction_rules();
        fourth_review();
        attacks();
        automatic_hits();
        takedown();
        melee();
        spells();
        shields();
        decisions();
        dice_rolls();
        small_attack_rules();
        morale_rules();
        order_of_play();
        small_spell_rules();
        std::cout << (failures ? "FAILED " : "All review fixes hold ") << failures << "\n";
        return failures ? 1 : 0;
    }
};
}

int main() {
    try { return battle::P2Scenarios{}.run(); }
    catch (const std::exception& e) { std::cerr << e.what() << "\n"; return 1; }
}
