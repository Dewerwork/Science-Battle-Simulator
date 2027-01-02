// Checks the full game (army/army_battle.hpp) against the core rules: single situations
// set up by hand, then things that must hold after every activation of whole games.
#include "army/army_battle.hpp"
#include "core/faction_rules.hpp"

#include <algorithm>
#include <bit>
#include <cmath>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>

using namespace battle;

#define CHECK(x) do { if (!(x)) throw std::runtime_error(std::string(#x) + ", line " + std::to_string(__LINE__)); } while (false)

namespace battle {

struct ArmyScenarios {
    using Lines = std::vector<LoadoutLines>;
    DiceRoller dice{77};
    std::vector<ArmyUnit> a, b;
    std::unique_ptr<ArmyBattle> game;

    static LoadoutLines unit(int models, std::string rules, std::string weapons, std::string stats = "Q4+ D4+", int points = 100) {
        return {"Alien Hives", "Guard [" + std::to_string(models) + "] " + stats + " | " + std::to_string(points) + "pts | " + rules, weapons};
    }
    static std::vector<ArmyUnit> army(const Lines& lines) {
        std::vector<ArmyUnit> out;
        for (const auto& l : lines) {
            out.push_back(make_army_unit(l));
            CHECK(out.back().body.input_issue.view().empty());
        }
        return out;
    }

    // Everyone on an empty table with one objective, far apart: a at y = 10, b at y = 34.
    void set(std::vector<ArmyUnit> mine, std::vector<ArmyUnit> theirs) {
        a = std::move(mine);
        b = std::move(theirs);
        game = std::make_unique<ArmyBattle>(dice, a, b);
        game->terrain = false;
        clear();
    }
    void clear() {
        game->set_up();
        auto& s = game->s_;
        s.table.objectives = {{36, 24}};
        s.owner = {-1};
        s.round = 2;
        for (size_t i = 0; i < s.units.size(); ++i) {
            auto& f = s.units[i];
            f.reserve = f.scout = false;
            f.carrier = -1;
            f.at = {10 + 12.0 * f64(i % a.size()), f.side ? 34.0 : 10.0};
        }
    }
    Fighter& mine(size_t i = 0) { return game->s_.units[i]; }
    Fighter& theirs(size_t i = 0) { return game->s_.units[a.size() + i]; }
    size_t foe(size_t i = 0) const { return a.size() + i; }
    void wall(f64 x0, f64 y0, f64 x1, f64 y1, int effects) {
        game->s_.table.terrain.push_back({"test", static_cast<u8>(effects), x0, y0, x1, y1});
    }
    f64 average_shot(int tries = 4000) {
        f64 sum = 0;
        const auto start = game->s_;
        for (int t = 0; t < tries; ++t) {
            game->s_.units = start.units;
            game->shoot(0, false, false);
            sum += start.units[foe()].left - theirs().left;
        }
        game->s_.units = start.units;
        return sum / tries;
    }
    static bool about(f64 x, f64 want, f64 off) {
        if (std::abs(x - want) <= off) return true;
        std::cerr << "got " << x << ", expected " << want << "\n";
        return false;
    }

    void cover_and_sight() {
        set(army({unit(10, "Fearless", "10x 24\" Gun (A1)")}), army({unit(10, "Fearless", "10x CCW (A1)")}));
        theirs().at = {10, 25};
        CHECK(about(average_shot(), 10 * 0.5 * 0.5, 0.06));               // 4+ to hit, 4+ to save
        wall(4, 22, 16, 30, Terrain::COVER);
        CHECK(about(average_shot(), 10 * 0.5 * 2 / 6, 0.06));             // +1 to save in cover
        game->s_.table.terrain.clear();
        wall(0, 15, 30, 17, Terrain::SIGHT);
        CHECK(average_shot(50) == 0);                                     // nothing to see
        CHECK(!game->s_.sees(mine(), theirs()));
        wall(0, 7, 30, 13, Terrain::SIGHT);                               // sees out of the one it is in
        game->s_.table.terrain.erase(game->s_.table.terrain.begin());
        CHECK(game->s_.sees(mine(), theirs()));

        set(army({unit(10, "Fearless", "10x 24\" Mortar (A1, Indirect)")}), army({unit(10, "Fearless", "10x CCW (A1)")}));
        theirs().at = {10, 25};
        wall(0, 15, 30, 17, Terrain::SIGHT);
        CHECK(about(average_shot(), 2.5, 0.06));                          // over the wall, no cover from it
        CHECK(game->ai_[0].best_volley(0, mine().at, false).foe[0] < 0);  // only when holding

        for (const std::string rule : {"Blast(3)", "Ignores Cover"}) {
            set(army({unit(1, "Tough(3)", "10x 24\" Gun (A1, " + rule + ")")}), army({unit(10, "Fearless", "10x CCW (A1)")}));
            theirs().at = {10, 25};
            const f64 open = average_shot();
            wall(4, 22, 16, 30, Terrain::COVER);
            CHECK(about(average_shot(), open, 0.2));
        }
    }

    void terrain() {
        set(army({unit(5, "Fearless", "5x CCW (A1)"), unit(5, "Strider", "5x CCW (A1)"), unit(1, "Tough(6), Flying", "CCW (A1)")}),
            army({unit(5, "Fearless", "5x CCW (A1)")}));
        wall(0, 14, 72, 16, Terrain::DIFFICULT);
        const auto& s = game->s_;
        CHECK(about(s.reach_toward(mine(0), {10, 40}, 12).y, 16, 0.01));
        CHECK(about(s.reach_toward(mine(1), {22, 40}, 12).y, 22, 0.01));
        CHECK(about(s.reach_toward(mine(2), {34, 40}, 12).y, 22, 0.01));
        Point spot;
        theirs().at = {10, 21};
        CHECK(!s.charge_spot(0, foe(), 0, spot));                         // over 6" through it
        theirs().at = {10, 21 - 1e-3 - (distance(mine().at, theirs().at) - mine().radius - theirs().radius - 6)};
        CHECK(s.charge_spot(0, foe(), 0, spot));
        // Dangerous terrain: one die for every wound left, 1s hurt.
        game->s_.table.terrain[0].effects = Terrain::DANGEROUS;
        const auto start = game->s_.units;
        f64 walked = 0, flown = 0;
        for (int t = 0; t < 4000; ++t) {
            game->s_.units = start;
            game->travel(1, Point{22, 20});
            game->travel(2, Point{34, 20});
            walked += 5 - mine(1).left;
            flown += 6 - mine(2).left;
        }
        CHECK(about(walked / 4000, 5. / 6, 0.05) && flown == 0);
    }

    void joined_hero() {
        const auto squad = unit(5, "Fearless", "5x 24\" Gun (A1)", "Q5+ D5+"), hero = unit(1, "Hero, Tough(3)", "24\" Pistol (A3)", "Q3+ D3+", 60);
        std::vector<ArmyUnit> mine_;
        mine_.push_back(make_army_unit(squad, &hero));
        CHECK(mine_[0].points == 160 && mine_[0].body.model_count == 6 && mine_[0].body.weapon_count == 2);
        set(std::move(mine_), army({unit(20, "Fearless", "20x 24\" Gun (A1)")}));
        theirs().at = {10, 25};
        CHECK(about(average_shot(), (5. / 3 + 2) / 2, 0.06));             // squad on 5+, Hero on 3+
        CHECK(game->morale_quality(mine()) == 3);
        // Attackers face the unit's Defense, and the Hero falls last.
        CHECK(mine().target_unit().defense == 5);
        game->combat_.apply_wounds(UnitView(&mine().target_unit(), &mine().state), 5);
        game->s_.refresh(mine());
        CHECK(mine().alive[0] == 0 && mine().alive[1] == 1 && mine().left == 3 && mine().target_unit().defense == 3);
        CHECK(about(average_shot(), 2. / 2, 0.05));
        // A Tough(9) Hero nearby lends its Quality too, unless it is Shaken.
        set(army({unit(5, "Fearless", "5x CCW (A1)", "Q5+ D5+"), unit(1, "Hero, Tough(12)", "CCW (A1)", "Q3+ D3+")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        CHECK(game->morale_quality(mine()) == 5);
        mine(1).at = {17, 10};
        CHECK(game->morale_quality(mine()) == 3);
        mine(1).state.become_shaken();
        CHECK(game->morale_quality(mine()) == 5);
    }

    void split_fire() {
        set(army({unit(1, "Tough(12)", "4x 24\" Gatling (A4), 24\" Cannon (A1, AP(4), Deadly(6))")}),
            army({unit(20, "Fearless", "20x CCW (A1)", "Q5+ D6+", 300), unit(1, "Tough(6)", "CCW (A1)", "Q4+ D2+", 250)}));
        theirs(0).at = {10, 25};
        theirs(1).at = {20, 22};
        const auto v = game->ai_[0].best_volley(0, mine().at, true);
        CHECK(v.foe[0] >= 0 && v.foe[1] >= 0 && v.foe[0] != v.foe[1] && !(v.weapons[0] & v.weapons[1]));
        const size_t cannon = v.foe[0] == int(foe(1)) ? 0 : 1;
        CHECK(v.weapons[cannon] == 2);                                    // the cannon at the tank, bullets at the horde
    }

    // "2x claws" on one model: both attack. In a squad they go with their carriers.
    void several_weapons() {
        set(army({unit(1, "Tough(6)", "4x 24\" Gun (A2)")}), army({unit(20, "Fearless", "20x CCW (A1)")}));
        theirs().at = {10, 25};
        CHECK(about(average_shot(), 8 * 0.5 * 0.5, 0.06));
        set(army({unit(3, "Fearless", "6x 24\" Gun (A2)")}), army({unit(20, "Fearless", "20x CCW (A1)")}));
        theirs().at = {10, 25};
        game->combat_.apply_wounds(UnitView(&mine().kit->body, &mine().state), 1);
        game->s_.refresh(mine());
        CHECK(about(average_shot(), 8 * 0.5 * 0.5, 0.06));
    }

    void objectives() {
        set(army({unit(1, "Tough(6)", "CCW (A1)")}), army({unit(1, "Tough(6)", "CCW (A1)")}));
        auto& s = game->s_;
        const f64 r = mine().radius;
        mine().at = {36, 24 - 3.01 - r};
        s.score_objectives();
        CHECK(s.owner[0] == -1);
        mine().at = {36, 24 - 2.99 - r};
        s.score_objectives();
        CHECK(s.owner[0] == 0);
        mine().at = {5, 5};                                               // stays held
        s.score_objectives();
        CHECK(s.owner[0] == 0);
        mine().at = {36, 21};
        theirs().at = {36, 27};
        theirs().state.become_shaken();                                   // Shaken: can't contest
        s.score_objectives();
        CHECK(s.owner[0] == 0);
        theirs().state.rally();
        theirs().arrived = true;                                          // nor on the round it arrives
        s.score_objectives();
        CHECK(s.owner[0] == 0);
        theirs().arrived = false;
        s.score_objectives();
        CHECK(s.owner[0] == -1);
    }

    void morale() {
        // Half the models gone: a Morale Test, whatever wounds the others have.
        set(army({unit(4, "Tough(3)", "4x CCW (A1)")}), army({unit(4, "Tough(3)", "4x CCW (A1)")}));
        auto test = [&](u32 wounds) {
            int shaken = 0;
            const auto start = game->s_.units;
            for (int t = 0; t < 2000; ++t) {
                game->s_.units = start;
                game->inflict(0, foe(), wounds);
                game->finish(0);
                shaken += theirs().state.is_shaken();
            }
            game->s_.units = start;
            return shaken / 2000.;
        };
        CHECK(test(5) == 0);
        CHECK(about(test(6), 0.5, 0.05));
        // A Shaken unit spends its activation recovering.
        theirs().state.become_shaken();
        const Point where = theirs().at;
        game->activate(foe());
        CHECK(!theirs().state.is_shaken() && theirs().done && distance(where, theirs().at) == 0);
        // Losing a melee at half strength or less routs, above it Shaken.
        for (const bool half : {false, true}) {
            clear();
            if (half) game->inflict(0, foe(), 6);
            theirs().wounded = false;
            int routed = 0, shaken = 0;
            const auto start = game->s_.units;
            for (int t = 0; t < 2000; ++t) {
                game->s_.units = start;
                game->morale(foe(), 0, true, 1, 0);
                routed += theirs().state.is_routed();
                shaken += theirs().state.is_shaken();
            }
            CHECK(about((half ? routed : shaken) / 2000., 0.5, 0.05) && (half ? shaken : routed) == 0);
        }
    }

    void melee() {
        set(army({unit(5, "Fearless", "5x CCW (A2)")}), army({unit(5, "Fearless", "5x CCW (A2)")}));
        const auto start = game->s_.units;
        f64 dealt = 0, taken = 0;
        for (int t = 0; t < 4000; ++t) {
            game->s_.units = start;
            game->fight(0, foe(), 5);
            dealt += 5 - theirs().left;
            taken += 5 - mine().left;
            CHECK(mine().out() || mine().state.is_fatigued);
            if (!mine().out() && !theirs().out()) CHECK(about(ArmyState::gap(mine(), theirs()), 1, 0.01));
        }
        CHECK(dealt / 4000 > 2.2 && dealt / 4000 < 2.5 && taken < 0.65 * dealt);   // 10 x 1/2 x 1/2, then what is left strikes back
        // Fatigued units only hit on 6s.
        f64 tired = 0;
        for (int t = 0; t < 4000; ++t) {
            game->s_.units = start;
            mine().state.is_fatigued = true;
            const int before = theirs().left;
            game->strikes(0, foe(), [&](UnitView x, UnitView y, u8 step, RegistryCombatResolver::Volley& volley) { return game->combat_.resolve_melee_phased(x, y, true, 0, WeaponFilter::ALL, 0, false, step, &volley); });
            tired += before - theirs().left;
        }
        CHECK(about(tired / 4000, 10. / 6 / 2, 0.06));
    }

    void marks_and_buffs() {
        // The bearer marks, another unit uses the mark, and then it is gone.
        set(army({unit(5, "Piercing Shooting Mark", "5x CCW (A1)"), unit(10, "Fearless", "10x 24\" Gun (A1)")}), army({unit(20, "Fearless", "20x CCW (A1)")}));
        theirs().at = {16, 24};
        prepare(0, {Plan::HOLD, mine().at, -1, 0});
        CHECK(theirs().marks != 0);
        f64 with = 0;
        const auto start = game->s_.units;
        for (int t = 0; t < 4000; ++t) {
            game->s_.units = start;
            game->shoot(1, false, false);
            with += 20 - theirs().left;
            CHECK(theirs().marks == 0);
        }
        CHECK(about(with / 4000, 10 * 0.5 * 4 / 6, 0.06));
        // A Buff goes to a friend within 12".
        set(army({unit(5, "Precision Shooter Buff", "5x CCW (A1)"), unit(10, "Fearless", "10x 24\" Gun (A1)")}), army({unit(20, "Fearless", "20x CCW (A1)")}));
        mine(1).at = {40, 10};
        prepare(0, {Plan::HOLD, mine().at, -1, 0});
        CHECK(mine(1).buffs == 0);
        mine(1).at = {20, 10};
        prepare(0, {Plan::HOLD, mine().at, -1, 0});
        CHECK(mine(1).buffs != 0);
    }

    void transports() {
        CHECK(make_army_unit(unit(10, "Fearless", "10x CCW (A1)")).size == 10);
        CHECK(make_army_unit(unit(3, "Tough(3)", "3x CCW (A1)")).size == 9);
        CHECK(make_army_unit(unit(1, "Hero, Tough(6)", "CCW (A1)")).size == 1);
        CHECK(make_army_unit(unit(1, "Tough(6)", "CCW (A1)")).size == 0);
        set(army({unit(1, "Tough(6), Transport(11)", "CCW (A1)"), unit(10, "Fearless", "10x CCW (A1)")}), army({unit(5, "Fearless", "5x 24\" Gun (A9, AP(4), Deadly(3))")}));
        CHECK(a[0].transport == 11);
        mine(1).carrier = 0;
        theirs().at = {10, 25};
        CHECK(!mine(1).on_table());
        CHECK(game->ai_[1].best_volley(foe(), theirs().at, true).foe[0] == 0);     // only the transport can be shot
        game->inflict(foe(), 0, 6);
        CHECK(mine(0).out() && mine(1).carrier < 0 && mine(1).state.is_shaken());
        CHECK(distance(mine(1).at, mine(0).at) + mine(1).radius <= mine(0).radius + 6 + 1e-6);

        // Troops inside a transport that is still in reserve can't act, and count as
        // having arrived with it, so they can't take an objective that round.
        set(army({unit(1, "Tough(6), Ambush, Transport(11)", "CCW (A1)"), unit(10, "Fearless", "10x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        mine(1).carrier = 0;
        mine(0).reserve = true;
        CHECK(game->s_.off_table(mine(0)) && game->s_.off_table(mine(1)) && !game->s_.off_table(theirs()));
        CHECK(!game->has_move(0) && game->has_move(1));
        game->s_.round = 2;
        mine(0).reserve = false;
        mine(0).arrived = true;
        CHECK(game->has_move(0) && !game->s_.off_table(mine(1)));
        const Plan leave{Plan::ADVANCE, {mine(0).at.x, mine(0).at.y + 5}, -1, 0};
        const auto start = game->s_.units;
        game->activate(1, &leave);
        CHECK(mine(1).carrier < 0 && mine(1).arrived);
        game->s_.units = start;                      // the same if the transport is destroyed
        game->inflict(foe(), 0, 6);
        CHECK(mine(0).out() && mine(1).carrier < 0 && mine(1).arrived);

        // Charging out of a transport, a unit doesn't end on top of others.
        set(army({unit(1, "Tough(6), Transport(11)", "CCW (A1)"), unit(10, "Furious", "10x CCW (A4, AP(2))"), unit(10, "Fearless", "10x CCW (A1)")}),
            army({unit(5, "Fearless", "5x 24\" Gun (A4)", "Q4+ D6+")}));
        mine(1).carrier = 0;
        mine(0).at = {36, 20};
        theirs().at = {36, 26.5};
        mine(2).at = {5, 5};
        const Plan out = game->ai_[0].best_plan(1, {0, 0, 0});
        CHECK(out.kind == Plan::CHARGE);
        mine(2).at = out.to;
        const Plan other = game->ai_[0].best_plan(1, {0, 0, 0});
        CHECK(other.kind != Plan::CHARGE || distance(other.to, mine(2).at) >= 0.7 * (mine(1).radius + mine(2).radius));
    }

    void hero_and_shields() {
        // A joined Hero uses its unit's Defense and doesn't count for how many have a shield.
        const LoadoutLines squad = unit(3, "Tough(3), 2x Defense(2)", "3x CCW (A1)", "Q3+ D3+"), leader = unit(1, "Tough(3), Hero", "CCW (A1)", "Q3+ D5+");
        for (const bool joined : {false, true}) {
            std::vector<ArmyUnit> side;
            side.push_back(make_army_unit(squad, joined ? &leader : nullptr));
            set(std::move(side), army({unit(5, "Fearless", "5x CCW (A1)")}));
            CHECK(mine().state.alive_count == 3 + int(joined) && mine().defense() == 2);
            CHECK(UnitView(&mine().target_unit(), &mine().state).defense() == 2);
        }
        // One Weapon Team hardly makes a squad wider.
        set(army({unit(10, "Fearless", "10x CCW (A1)"), unit(10, "1x Tough(3)", "10x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        CHECK(mine(1).radius > mine(0).radius && mine(1).radius < 1.1 * mine(0).radius);
    }

    void one_unit() {
        // The Hero's Deadly hits go on before the squad's, as if one unit held all the weapons.
        for (const bool melee : {false, true}) {
            const std::string gun = melee ? "" : "24\" ";
            const std::string rifles = "10x " + gun + "Rifle (A2)", laser = gun + "Laser (A8, AP(4), Deadly(3))";
            const LoadoutLines squad = unit(10, "Fearless", rifles), leader = unit(1, "Hero", laser);
            const LoadoutLines wall = unit(10, "Tough(3)", "10x CCW (A1)");
            f64 killed[2] = {0, 0};
            for (const bool joined : {false, true}) {
                std::vector<ArmyUnit> side;
                side.push_back(joined ? make_army_unit(squad, &leader) : make_army_unit(unit(11, "Fearless", rifles + ", " + laser)));
                set(std::move(side), army({wall}));
                theirs().at = {10, 22};
                const auto start = game->s_.units;
                for (int t = 0; t < 8000; ++t) {
                    game->s_.units = start;
                    if (melee) game->strikes(0, foe(), [&](UnitView x, UnitView y, u8 step, RegistryCombatResolver::Volley& volley) { return game->combat_.resolve_melee_phased(x, y, false, 0, WeaponFilter::ALL, 0, false, step, &volley); });
                    else game->shoot(0, false, false);
                    killed[joined] += (10 - int(theirs().state.alive_count)) / 8000.;
                }
            }
            CHECK(killed[0] > 4 && about(killed[1], killed[0], 0.08));
        }
    }

    void own_weapons() {
        // All weapons strike at once: a unit its Hazardous weapon kills has used the others too.
        set(army({unit(1, "Tough(3)", "Plas (A3, Deadly(3), Hazardous), Sword (A30)")}), army({unit(1, "Tough(200)", "CCW (A1)")}));
        f64 dealt = 0;
        const auto start = game->s_.units;
        for (int t = 0; t < 8000; ++t) {
            game->s_.units = start;
            game->strikes(0, foe(), [&](UnitView x, UnitView y, u8 step, RegistryCombatResolver::Volley& volley) { return game->combat_.resolve_melee_phased(x, y, false, 0, WeaponFilter::ALL, 0, false, step, &volley); });
            dealt += (200 - theirs().left) / 8000.;
        }
        CHECK(about(dealt, 30 * 0.25 + 3 * 0.5 * 5 / 6 * 3, 0.2));
    }

    void closest_target() {
        // Charging past a nearer enemy is not charging the closest one, wherever the charge ends.
        set(army({unit(1, "Fearless", "CCW (A60, AP(4))")}), army({unit(1, "Tough(100)", "CCW (A1)"), unit(1, "Tough(100)", "CCW (A1)")}));
        theirs(0).at = {20, 10};
        theirs(1).at = {10, 17};
        CHECK(!game->closest_charge(0, foe(0)) && game->closest_charge(0, foe(1)));
        theirs(1).at = {10, 40};
        CHECK(game->closest_charge(0, foe(0)));
        // One it can't get to is no valid target.
        theirs(0).at = {24, 10};
        theirs(1).at = {10, 22};
        CHECK(!game->closest_charge(0, foe(0)));
        wall(0, 13, 18, 15, Terrain::DIFFICULT);
        CHECK(game->closest_charge(0, foe(0)));

        // A Teleport reaches the nearer one too, so that still is the closest.
        CHECK(!game->closest_charge(0, foe(0), 6));

        const LoadoutLines warbound = unit(1, "Tough(100), Warbound", "CCW (A60)");
        f64 dealt[2] = {0, 0};
        for (const bool nearest : {false, true}) {
            set(army({warbound}), army({unit(1, "Tough(200)", "CCW (A1)")}));
            theirs().at = {10, 14};
            const auto start = game->s_.units;
            for (int t = 0; t < 2000; ++t) {
                game->s_.units = start;
                game->fight(0, foe(), 5, nearest);
                dealt[nearest] += (200 - theirs().left) / 2000.;
            }
        }
        CHECK(about(dealt[0], 15, 0.4) && about(dealt[1], 20, 0.5));
    }

    void half_strength() {
        // Three of five models left is more than half, whatever wounds they carry.
        set(army({unit(5, "Tough(3)", "5x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        UnitView x(&mine().kit->body, &mine().state);
        for (int i = 0; i < 6; ++i) x.apply_wound_to_model(static_cast<u8>(i / 3));
        for (int i = 2; i < 5; ++i) x.apply_wound_to_model(static_cast<u8>(i));
        CHECK(x.total_wounds_remaining() * 2 < 15 && !x.is_at_half_strength());
        for (int i = 0; i < 2; ++i) x.apply_wound_to_model(2);
        CHECK(x.is_at_half_strength());
    }

    void movement() {
        set(army({unit(1, "Tough(3), Fast", "CCW (A1)"), unit(1, "Tough(3), Slow", "CCW (A1)")}), army({unit(1, "Tough(3)", "CCW (A1)")}));
        CHECK(ArmyState::advance_of(mine(0)) == 8 && ArmyState::rush_of(mine(0)) == 16 && ArmyState::charge_of(mine(0), theirs()) == 16);
        CHECK(ArmyState::advance_of(mine(1)) == 4 && ArmyState::rush_of(mine(1)) == 8 && ArmyState::charge_of(mine(1), theirs()) == 8);
        theirs().at = {10, 18};
        const auto& s = game->s_;
        CHECK(!s.path_clear(mine(), {10, 26}));                           // not through enemies
        CHECK(s.path_clear(mine(), {16, 14}));
        CHECK(!s.free_spot(mine(), {10, 18 - mine().radius - theirs().radius - 0.9}));
        CHECK(s.free_spot(mine(), {10, 18 - mine().radius - theirs().radius - 1.1}));
    }

    // A squad and a Hero with different rules.
    void joined(const LoadoutLines& squad, const LoadoutLines& hero, const Lines& foes) {
        std::vector<ArmyUnit> mine_;
        mine_.push_back(make_army_unit(squad, &hero));
        set(std::move(mine_), army(foes));
    }
    template <class F> f64 average(int tries, F once) {
        const auto start = game->s_.units;
        f64 sum = 0;
        for (int t = 0; t < tries; ++t) {
            game->s_.units = start;
            sum += once();
        }
        game->s_.units = start;
        return sum / tries;
    }

    void hero_rules() {
        const auto grunts = unit(5, "Fearless", "5x CCW (A1)");
        const Lines foes = {unit(10, "Fearless", "10x CCW (A1)")};
        // Everyone needs a rule that decides how the unit deploys or moves.
        for (const std::string rule : {"Scout", "Vanguard", "Teleport", "Ambush", "Bounding", "Speed Feat", "Hit & Run"}) {
            for (const bool both : {false, true}) {
                joined(both ? unit(5, rule, "5x CCW (A1)") : grunts, unit(1, "Hero, " + rule, "CCW (A1)"), foes);
                auto& f = mine();
                const RuleId id = rule == "Scout" ? RuleId::Scout : rule == "Vanguard" ? RuleId::Fanatic : rule == "Teleport" ? RuleId::Teleport :
                    rule == "Ambush" ? RuleId::Ambush : rule == "Bounding" ? RuleId::Bounding : rule == "Speed Feat" ? RuleId::SpeedFeatAura : RuleId::HitAndRun;
                CHECK(f.has(id) && f.all_have(id) == both);
                if (rule == "Teleport") CHECK(ArmyState::teleport(f, true) == (both ? 6 : 0) && ArmyState::teleport(f, false) == (both ? 3 : 0));
                if (rule == "Bounding") CHECK(ArmyBattle::free_steps(f) == both);
                if (rule == "Ambush") CHECK(f.all(ArmyBattle::ambushes) == both);
                if (rule == "Speed Feat") CHECK(ArmyState::advance_of(f) == (both ? 8 : 6));
                if (rule != "Hit & Run") continue;
                f.at = {36, 10};
                game->escape(0, true);
                CHECK(f.state.escaped == both && f.state.moved_before == both && !f.state.moved);   // not its own activation
            }
        }
        // Only the Hero has Quick Shot, so only he shoots after a Rush.
        joined(unit(10, "Fearless", "10x 24\" Gun (A9)"), unit(1, "Hero, Quick Shot", "24\" Pistol (A4)"), {unit(1, "Tough(200)", "CCW (A1)")});
        theirs().at = {10, 25};
        const auto volley = game->ai_[0].best_volley(0, mine().at, false, true);
        CHECK(volley.foe[0] == int(foe()) && volley.weapons[0] == 2);
        CHECK(about(average(4000, [&] { game->shoot(0, true, true); return 200. - theirs().left; }), 1, 0.06));
        // The Musician and the Banner are for the unit they are in.
        joined(unit(5, "Musician, Banner", "5x CCW (A1)"), unit(1, "Hero", "CCW (A1)"), foes);
        CHECK(ArmyState::advance_of(mine()) == 7 && ArmyState::rush_of(mine()) == 13);
        joined(grunts, unit(1, "Hero, Musician, Banner", "CCW (A1)"), foes);
        CHECK(ArmyState::advance_of(mine()) == 7);
        CHECK(about(average(4000, [&] { game->morale(0, foe(), false); return f64(mine().state.is_shaken()); }), 0, 0.001));   // nobody fell
        CHECK(mine().target_unit().has_rule(RuleId::Banner));
        // They, and auras, are gone with the part that had them.
        for (const bool squad_has : {true, false}) {
            const std::string with = "Musician, Banner, Stealth Aura";
            joined(unit(5, squad_has ? with : "Fearless", "5x CCW (A1)"), unit(1, squad_has ? "Hero" : "Hero, " + with, "CCW (A1)"), foes);
            CHECK(ArmyState::advance_of(mine()) == 7 && mine().target_unit().has_rule(RuleId::Stealth));
            for (u8 m = squad_has ? 0 : 5; m < (squad_has ? 5 : 6); ++m) mine().state.apply_wound_to_model(m, 1);
            game->s_.refresh(mine());
            CHECK(mine().alive[squad_has ? 0 : 1] == 0 && mine().alive[squad_has ? 1 : 0]);
            CHECK(ArmyState::advance_of(mine()) == 6 && !mine().target_unit().has_rule(RuleId::Banner) && !mine().target_unit().has_rule(RuleId::Stealth));
        }
        // A Reinforcement copy is a new unit: nothing that lay on the old one stays.
        set(army({unit(5, "Reinforcement", "5x CCW (A1)")}), army(foes));
        mine().precision_target = mine().casting_buff = true;
        mine().piercing_tags = mine().spell_range = 2;
        mine().spell_ap = 1;
        mine().destroyed = 40;
        game->inflict(foe(), 0, 5);
        CHECK(mine().returning);
        game->arrive(0, true);
        CHECK(mine().on_table() && mine().copy && !mine().returning && mine().left == 5 && mine().lost == 100 && mine().destroyed == 40);
        CHECK(!mine().precision_target && !mine().casting_buff && !mine().piercing_tags && !mine().spell_range && !mine().spell_ap);
        // Surprise Attack can kill the unit it was about to charge: then it plans again.
        set(army({unit(1, "Tough(6), Surprise Attack(60)", "CCW (A4)")}), army({unit(1, "Fearless", "CCW (A1)")}));
        theirs().at = {10, 15};
        const Plan charge{Plan::CHARGE, {10, 13.5}, int(foe()), 0};
        game->activate(0, &charge);
        CHECK(theirs().out() && distance(mine().at, charge.to) > 0.5);
        // Steadfast: most models, and Reanimation: all of them, Shaken or not.
        joined(unit(5, "Steadfast", "5x CCW (A1)"), unit(1, "Hero", "CCW (A1)"), foes);
        CHECK(mine().most_have(RuleId::Steadfast));
        joined(grunts, unit(1, "Hero, Steadfast", "CCW (A1)"), foes);
        CHECK(!mine().most_have(RuleId::Steadfast));
        set(army({unit(5, "Reanimation", "5x CCW (A1)")}), army(foes));
        game->inflict(foe(), 0, 3);
        mine().wounded = false;
        mine().state.become_shaken();
        CHECK(about(average(3000, [&] { game->activate(0); return f64(mine().left); }), 3, 0.06));
    }

    void each_part() {
        const Lines wall = {unit(1, "Tough(200)", "CCW (A1)")};
        // Ravage, Takedown Strike and Hazardous belong to the models that have them.
        joined(unit(4, "Ravage(3)", "4x CCW (A1)"), unit(1, "Hero, Ravage(6)", "CCW (A1)"), wall);
        const auto hit = [&] {
            game->strikes(0, foe(), [&](UnitView x, UnitView y, u8 step, RegistryCombatResolver::Volley& volley) { return game->combat_.resolve_melee_phased(x, y, false, 0, WeaponFilter::ALL, 0, false, step, &volley); });
            return 200. - theirs().left;
        };
        CHECK(about(average(6000, hit), 18 / 6. + 5 * 0.25, 0.08));
        joined(unit(4, "Tough(3)", "4x CCW (A1)"), unit(1, "Hero, Tough(6)", "24\" Plas (A60, Hazardous)"), wall);
        theirs().at = {10, 25};
        mine().wounded = false;
        game->shoot(0, false, false);
        CHECK(mine().alive[0] == 4 && mine().alive[1] == 0 && mine().left == 12);
        CHECK(theirs().destroyed == 0);                                  // its own doing
        // Retaliate and Self-Destruct, by the part that has them.
        joined(unit(5, "Fearless", "5x CCW (A1)"), unit(1, "Hero, Tough(3), Self-Destruct(30)", "CCW (A1)"), wall);
        const f64 blast = average(3000, [&] {
            theirs().state.is_fatigued = true;
            game->fight(0, foe(), 5);
            CHECK(mine().alive[1] == 0 && mine().alive[0] >= 4);
            return 200. - theirs().left;
        });
        CHECK(about(blast, 6 * 0.25 + 30 * 0.5, 0.3));
        // Crossing Attack rolls X dice for every model that has it.
        set(army({unit(3, "Flying, Tough(3), Crossing Attack(4)", "3x CCW (A1)")}), army(wall));
        theirs().at = {10, 18};
        CHECK(about(average(4000, [&] { game->travel(0, Point{10, 26}); return 200. - theirs().left; }), 2, 0.07));
        // One try for each Spotter, and Vengeance for each model with it.
        set(army({unit(6, "3x Precision Spotter", "6x CCW (A1)")}), army(wall));
        CHECK(about(average(3000, [&] { prepare(0, {Plan::HOLD, mine().at, -1, 0}); return f64(theirs().precision_spots); }), 1.5, 0.06));
        joined(unit(5, "Vengeance", "5x CCW (A1)"), unit(1, "Hero", "CCW (A1)"), wall);
        game->inflict(foe(), 0, 6);
        CHECK(mine().out() && theirs().state.resources.vengeance == 5);
    }

    void order_in_melee() {
        // Counter-Attack doesn't help a Fatigued or Shaken unit, nor does Brace.
        for (const std::string state : {"ready", "tired", "shaken"}) {
            set(army({unit(5, "Fearless", "5x Blade (A40, AP(4))")}), army({unit(5, "Counter-Attack", "5x Blade (A40, AP(4))")}));
            if (state == "tired") theirs().state.is_fatigued = true;
            if (state == "shaken") theirs().state.become_shaken();
            game->fight(0, foe(), 5);
            CHECK(mine().out() == (state == "ready") && theirs().out() != mine().out());
            // Whoever struck is Fatigued, whoever didn't is not.
            CHECK((state == "ready" ? theirs() : mine()).state.is_fatigued);
        }
        set(army({unit(5, "Fearless", "5x Blade (A1)")}), army({unit(5, "Fearless", "5x Pike (A40, AP(4), Counter)")}));
        game->fight(0, foe(), 5);
        CHECK(mine().out() && theirs().state.is_fatigued);
        for (const bool tired : {false, true}) {
            set(army({unit(1, "Tough(100), Impact(12)", "CCW (A1)", "Q6+ D2+")}), army({unit(1, "Tough(200), Brace(12)", "CCW (A1)", "Q6+ D6+")}));
            theirs().state.is_fatigued = tired;
            const f64 dealt = average(4000, [&] { game->fight(0, foe(), 5); return 200. - theirs().left; });
            CHECK(about(dealt, (tired ? 10 * 5. / 6 : 0) + 5. / 36, 0.2));
        }
        // What is left of Brace counts against the Hero's Impact, too.
        joined(unit(1, "Impact(2), Tough(50)", "CCW (A1)", "Q6+ D2+"), unit(1, "Hero, Impact(6), Tough(6)", "CCW (A1)", "Q6+ D2+"), {unit(1, "Tough(200), Brace(5)", "CCW (A1)", "Q6+ D6+")});
        CHECK(about(average(6000, [&] { game->fight(0, foe(), 5); return 200. - theirs().left; }), 3 * 25. / 36 + 2 * 5. / 36, 0.08));
        // A destroyed unit always counts as the loser: whoever wiped it out doesn't test.
        set(army({unit(10, "Tough(3)", "10x Sword (A6, AP(4))")}), army({unit(1, "Deathstrike(6)", "CCW (A1)")}));
        const f64 shaken = average(4000, [&] { game->fight(0, foe(), 5); CHECK(theirs().out()); return f64(mine().state.is_shaken()); });
        CHECK(shaken == 0);
    }

    static void grant(Fighter& f, RuleId id, ModifierDuration lasts = ModifierDuration::ONE_USE) {
        ActiveModifier mod(id, 1);
        mod.source = ModifierSource::BUFF;
        mod.duration = lasts;
        f.state.modifiers.add_modifier(mod);
    }

    void who_won() {
        const std::string none = "CCW (A1)";
        const auto big = unit(1, "Tough(100)", none, "Q6+ D2+");
        // Every wound taken in the activation counts, also from before the melee, and so do
        // the extra ones of Scourge.
        for (const std::string before : {"wounds", "scourge", "nothing"}) {
            set(army({big}), army({big}));
            mine().state.is_fatigued = theirs().state.is_fatigued = true;
            int tests = 0, blows = 0;
            const auto start = game->s_.units;
            for (int t = 0; t < 400; ++t) {
                game->s_.units = start;
                if (before == "wounds") game->inflict(0, foe(), 10);
                if (before == "scourge") theirs().state.scourge = 10;
                const int left = theirs().left, own = mine().left;
                game->fight(0, foe(), 5);
                blows += left != theirs().left || own != mine().left;
                tests += theirs().state.is_shaken();
                CHECK(before == "nothing" || !mine().state.is_shaken());
                CHECK(!theirs().wounded || theirs().fought);
            }
            CHECK(blows < 80 && (before == "nothing" ? tests < 40 : tests > 250));     // Q6+
        }
        // A tie: nobody tests, and there is no test for the wounds before it either.
        set(army({unit(4, "Fearless", "4x CCW (A1)", "Q6+ D2+")}), army({unit(4, "", "4x CCW (A1)", "Q6+ D2+")}));
        for (int t = 0; t < 200; ++t) {
            clear();
            mine().state.is_fatigued = theirs().state.is_fatigued = true;
            theirs().at = {10, 14};
            game->inflict(foe(), foe(), 2);
            mine().taken = theirs().taken;
            const int own = mine().left, left = theirs().left;
            game->fight(0, foe(), 5);
            const bool even = own - mine().left == left - theirs().left;
            game->finish(0);
            CHECK(!even || (!mine().state.is_shaken() && !theirs().state.is_shaken() && !theirs().out()));
        }
        // Fear and Brace: the highest rating counts, they never add up.
        joined(unit(5, "Fear(1), Brace(2)", "5x CCW (A1)"), unit(1, "Hero, Fear(2), Brace(3)", none), {big});
        CHECK(mine().value(RuleId::Fear) == 2 && RegistryCombatResolver::brace_of(UnitView(&game->defender_unit(0, -1), &mine().state)) <= 3);
        // A squad and its Hero strike at the same time: their target is as it was for both.
        f64 dealt[2];
        for (const bool tough_hero : {false, true}) {
            std::vector<ArmyUnit> own, enemy;
            const auto squad = unit(10, "Fearless", "10x CCW (A1)", "Q2+ D4+"), hero = unit(1, "Hero", "Blade (A6)", "Q2+ D4+");
            const auto few = unit(2, "Fearless", "2x CCW (A1)", "Q6+ D5+"), lord = unit(1, "Hero, Tough(30)", none, tough_hero ? "Q6+ D2+" : "Q6+ D5+");
            own.push_back(make_army_unit(squad, &hero));
            enemy.push_back(make_army_unit(few, &lord));
            set(std::move(own), std::move(enemy));
            dealt[tough_hero] = average(6000, [&] { game->fight(0, foe(), 5); return 32. - theirs().left; });
        }
        CHECK(about(dealt[0], dealt[1], 0.15));
        // Takedown Strike belongs to the unit's own blows, not to an enemy's Counter.
        set(army({unit(1, "Tough(30), Takedown Strike(1)", none)}), army({unit(1, "Tough(3)", "Spear (A30, AP(4), Counter)")}));
        CHECK(!RegistryCombatResolver::has_counter_weapon(UnitView(&game->attacker_unit(0, 0, foe()), &mine().state)));
        game->combat_.resolve_melee_phased(UnitView(&game->attacker_unit(0, 0, foe()), &mine().state), UnitView(&game->defender_unit(foe(), 0), &theirs().state),
            true, 0, WeaponFilter::COUNTER_ONLY);
        CHECK(!mine().state.takedown_used);
    }

    void strike_back_or_not() {
        // Something harmless charges a strong melee unit that has a juicy target in reach.
        const auto brute = unit(1, "Tough(12)", "Axe (A12, AP(4), Deadly(3))", "Q2+ D2+", 300);
        const auto prey = unit(3, "Tough(6)", "3x 24\" Cannon (A4, AP(3))", "Q4+ D4+", 600);
        const auto gnat = unit(1, "Fearless", "CCW (A1)", "Q6+ D6+", 10);
        set(army({gnat, prey}), army({brute}));
        mine(1).at = {10, 28};
        mine(0).at = {12, 33};
        CHECK(!game->mind(foe()).strikes_back(foe(), 0, 0));
        game->fight(0, foe(), 5);
        CHECK(!theirs().state.is_fatigued && !mine(0).out());
        // Nothing to save its strength for: it hits back.
        for (const std::string why : {"alone", "activated", "simple"}) {
            set(army({gnat, prey}), army({brute}));
            mine(0).at = {12, 33};
            mine(1).at = why == "alone" ? Point{60, 4} : Point{10, 28};
            theirs().done = why == "activated";
            game->ai(1).simple = why == "simple";
            CHECK(game->mind(foe()).strikes_back(foe(), 0, 0));
        }
        // It matters that the charger itself is worth killing.
        set(army({prey}), army({brute}));
        mine().at = {10, 31};
        CHECK(game->mind(foe()).strikes_back(foe(), 0, 0));
    }

    void recovering() {
        // Shaken units stay idle and recover at the end: no Coordinate, no Dash, and their
        // first activation is gone.
        set(army({unit(1, "Tough(6), Coordinate, Dash, Surprise Attack(60)", "CCW (A1)"), unit(5, "Fearless", "5x CCW (A1)")}), army({unit(1, "Tough(6)", "CCW (A1)")}));
        for (const bool shaken : {true, false}) {
            clear();
            theirs().at = {60, 40};
            if (shaken) mine().state.become_shaken();
            const Point from = mine().at;
            game->activate(0);
            game->coordinate(0);
            CHECK(!mine().state.is_shaken() && !mine().state.first_activation && mine().idle == shaken);
            CHECK(mine(1).done == !shaken && (distance(mine().at, from) < 1e-9 || !shaken));
        }
        // Dangerous terrain can still hurt them, and they fail the test for it as Shaken units.
        set(army({unit(1, "Tough(30), Fearless", "CCW (A1)", "Q2+ D2+")}), army({unit(1, "Tough(6)", "CCW (A1)")}));
        int shaken = 0;
        const auto start = game->s_.units;
        for (int t = 0; t < 300; ++t) {
            game->s_.units = start;
            mine().state.become_shaken();
            shaken += !game->passes_test(0);
        }
        CHECK(shaken == 300);                                            // Fearless doesn't help
        // Reinforcement: withdrawn as soon as it becomes Shaken, unless it is the last round.
        for (const int round : {2, int(MAX_ROUNDS)}) {
            set(army({unit(6, "Reinforcement", "6x CCW (A1)", "Q6+ D6+")}), army({unit(1, "Tough(6)", "CCW (A1)")}));
            const f64 back = average(400, [&] {
                game->s_.round = round;
                game->inflict(foe(), 0, 4);
                mine().state.shot = true;
                game->finish(foe());
                CHECK(!mine().state.is_shaken() || round == MAX_ROUNDS);
                return f64(mine().returning);
            });
            CHECK(round == MAX_ROUNDS ? back == 0 : about(back, 5 / 6., 0.08));
        }
    }

    void bonuses_to_morale() {
        // Banner helps in tests after shooting or melee only.
        set(army({unit(10, "Banner", "10x CCW (A1)")}), army({unit(1, "Tough(6)", "CCW (A1)")}));
        for (const bool shot : {true, false}) CHECK(about(average(8000, [&] {
            game->inflict(foe(), 0, 6);
            mine().state.shot = shot;
            game->finish(foe());
            return f64(mine().state.is_shaken());
        }), shot ? 2 / 6. : 3 / 6., 0.03));
        // Courage and a spell's +1 add up, each once.
        for (const int bonus : {0, 1, 2}) {
            set(army({unit(10, bonus ? "Courage" : "", "10x CCW (A1)")}), army({unit(1, "Tough(6)", "CCW (A1)")}));
            CHECK(about(average(8000, [&] {
                if (bonus > 1) grant(mine(), RuleId::MoraleBoost);
                return f64(game->passes_test(0));
            }), (3 + bonus) / 6., 0.03));
        }
    }

    void tests_and_debuffs() {
        set(army({unit(5, "Dangerous Terrain Debuff", "5x CCW (A1)"), unit(1, "Tough(6)", "CCW (A1)")}), army({unit(1, "Tough(30), Immobile", "CCW (A1)")}));
        theirs().at = {10, 22};
        prepare(0, {Plan::HOLD, mine().at, -1, 0});
        CHECK(theirs().state.modifiers.has_rule(RuleId::DangerousTerrainDebuff));
        CHECK(about(average(3000, [&] { game->activate(foe()); return 30. - theirs().left; }), 5, 0.12));
        // The AI sees a minefield on its way.
        wall(5, 14, 15, 16, Terrain::DANGEROUS);
        CHECK(game->s_.dangerous_way(mine(0), Point{10, 20}) && !game->s_.dangerous_way(mine(0), Point{10, 12}) && !game->s_.dangerous_way(mine(1), Point{22, 20}));
        // Tests forced by a rule use every Morale rule; Shaken units fail them.
        set(army({unit(5, "Courage", "5x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        CHECK(about(average(6000, [&] { return f64(game->passes_test(foe())); }), 0.75, 0.03));
        const f64 usual = average(6000, [&] { return f64(game->passes_test(0)); });
        CHECK(usual > 0.45);
        mine().state.morale_penalty = true;
        CHECK(average(6000, [&] { return f64(game->passes_test(0)); }) < usual - 0.1);
        mine().state.become_shaken();
        CHECK(average(100, [&] { return f64(game->passes_test(0)); }) == 0);
        // Rounds with an objective are counted once, however many it holds.
        set(army({unit(1, "Tough(24)", "CCW (A1)")}), army({unit(1, "Tough(3)", "CCW (A1)")}));
        game->s_.table.objectives = {{36, 24}, {36, 27}};
        game->s_.owner = {-1, -1};
        mine().at = {36, 25};
        game->s_.score_objectives();
        CHECK(game->s_.owner[0] == 0 && game->s_.owner[1] == 0 && mine().held == 1);
    }

    void move_buffs() {
        for (const auto& [buff, advance, rush, charge] : {std::tuple{"Speed Buff", 8, 16, 16}, std::tuple{"Rapid Rush Buff", 6, 18, 12}, std::tuple{"Rapid Advance Buff", 10, 12, 12}}) {
            set(army({unit(1, std::string("Tough(3), ") + buff, "CCW (A1)"), unit(10, "Fearless", "10x CCW (A1)", "Q4+ D4+", 300)}), army({unit(5, "Fearless", "5x CCW (A1)")}));
            mine(1).at = {18, 10};
            CHECK(ArmyState::advance_of(mine(0)) == 6 && ArmyState::rush_of(mine(0)) == 12);     // not for its bearer alone
            prepare(0, {Plan::HOLD, mine().at, -1, 0});
            CHECK(ArmyState::advance_of(mine(1)) == advance && ArmyState::rush_of(mine(1)) == rush && ArmyState::charge_of(mine(1), theirs()) == charge);
            const Plan go{Plan::ADVANCE, {18, 12}, -1, 0}, run{Plan::RUSH, {18, 14}, -1, 0};
            game->activate(1, &go);
            CHECK(ArmyState::advance_of(mine(1)) == 6 && (mine(1).move_buffs != 0) == (rush == 18));
            game->activate(1, &run);
            CHECK(!mine(1).move_buffs);
        }
        set(army({unit(1, "Tough(3), Swift Buff", "CCW (A1)"), unit(10, "Slow", "10x CCW (A1)", "Q4+ D4+", 50)}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        mine(1).at = {18, 10};
        prepare(0, {Plan::HOLD, mine().at, -1, 0});
        CHECK(!mine(0).move_buffs && ArmyState::advance_of(mine(1)) == 6 && ArmyState::rush_of(mine(1)) == 12);
        // Increased Shooting Range Mark: the AI knows what is in reach.
        set(army({unit(1, "Tough(3), Increased Shooting Range Mark", "CCW (A1)"), unit(10, "Fearless", "10x 12\" Gun (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        mine(1).at = {18, 10};
        theirs().at = {14, 27};
        CHECK(game->ai_[0].best_volley(1, mine(1).at, true).foe[0] < 0);
        prepare(0, {Plan::HOLD, mine().at, -1, 0});
        CHECK(game->ai_[0].best_volley(1, mine(1).at, true).foe[0] == int(foe()));
        CHECK(average(2000, [&] { game->shoot(1, false, false); return 5. - theirs().left; }) > 1);
        // A Buff covers both targets of one shooting action.
        set(army({unit(1, "Tough(3)", "24\" Gun (A40), 24\" Cannon (A40, AP(4), Deadly(6))")}), army({unit(1, "Tough(200)", "CCW (A1)", "Q4+ D6+"), unit(1, "Tough(200)", "CCW (A1)", "Q4+ D2+", 300)}));
        theirs(0).at = {10, 25};
        theirs(1).at = {20, 22};
        for (size_t id = 0; id < single_use_rules.size(); ++id) if (single_use_rules[id].grants == RuleId::PrecisionShooterBuff) mine().buffs = u64(1) << id;
        CHECK(mine().buffs);
        f64 first = 0;
        const f64 second = average(3000, [&] {
            const Volley v = game->ai_[0].best_volley(0, mine().at, true);
            CHECK(v.foe[1] >= 0);
            game->shoot(0, false, false);
            CHECK(!mine().buffs);
            first += (200. - theirs(0).left) / 3000;
            return 200. - theirs(1).left;
        });
        CHECK(about(first, 40 * 4. / 6 * 5 / 6, 0.6) && about(second, 40 * 4. / 6 * 5 / 6 * 6, 3));
    }

    f64 lost(int tries = 6000) {
        return average(tries, [&] { const int before = theirs().left; game->shoot(0, false, false); return f64(before - theirs().left); });
    }

    void one_model() {
        const auto sniper = unit(1, "Tough(3)", "24\" Rifle (A6, Takedown)");
        const auto facing = [&](const std::string& squad, const std::string& hero) {
            std::vector<ArmyUnit> them;
            const auto s = unit(5, squad, "5x CCW (A1)", "Q4+ D4+"), h = unit(1, "Hero, Tough(60)" + hero, "CCW (A1)", "Q4+ D2+");
            them.push_back(make_army_unit(s, &h));
            set(army({sniper}), std::move(them));
            theirs().at = {10, 25};
        };
        // The Hero is a unit of one with his own rules, but uses the unit's Defense.
        for (const std::string rule : {"Fearless", "Regeneration", "Shielded", "Fortified", "Stealth", "Evasive"}) {
            facing(rule, "");
            CHECK(about(lost(), 6 * 0.25, 0.05));
        }
        facing("Fearless", "");
        const f64 plain = lost();
        facing("Fearless", ", Regeneration");
        CHECK(about(lost(), plain * 4 / 6, 0.06));
        facing("Fearless", ", Evasive");
        CHECK(about(lost(), plain * 2 / 3, 0.06));
        facing("Regeneration Aura", "");                    // auras are his, too
        CHECK(about(lost(), plain * 4 / 6, 0.06));
        // The AI knows.
        {
            std::vector<ArmyUnit> them;
            const auto s = unit(5, "Regeneration", "5x CCW (A1)"), h = unit(1, "Hero, Tough(200)", "CCW (A1)");
            them.push_back(make_army_unit(s, &h));
            set(army({unit(1, "Tough(3)", "24\" Rifle (A96, Takedown)")}), std::move(them));
            CHECK(about(game->ai_[0].odds(0, foe()).shot[0], 24, 3.5));
        }
        // A spell at one model.
        SpellDef bolt;
        bolt.wording = "one enemy model";
        bolt.effect_type = SpellEffectType::DirectDamage;
        bolt.target_type = SpellTargetType::EnemyDirect;
        bolt.hits = 4;
        bolt.range = 18;
        bolt.target_model = true;
        const auto struck = [&] { return average(6000, [&] { const int before = theirs().left; game->resolve_spell(bolt, 0, 0, foe(), *mine().part(0).unit); return f64(before - theirs().left); }); };
        facing("Fearless", "");
        CHECK(about(struck(), 2, 0.06));
        facing("Spell Resistance", "");
        CHECK(about(struck(), 2, 0.06));
        facing("Fearless", ", Spell Resistance");
        CHECK(about(struck(), 2. / 6, 0.05));

        // Takedown picks the model with the best weapon.
        for (const std::string rule : {"Takedown", "Bane"}) {
            set(army({unit(1, "Tough(3)", "24\" Rifle (A1, AP(4), " + rule + ")", "Q2+ D2+")}), army({unit(5, "Fearless", "4x 24\" Gun (A1), 1x 24\" Cannon (A2, AP(3), Deadly(3)), 5x CCW (A1)", "Q4+ D6+")}));
            theirs().at = {10, 25};
            const auto start = game->s_.units;
            int kills = 0;
            for (int t = 0; t < 200; ++t) {
                game->s_.units = start;
                game->shoot(0, false, false);
                if (theirs().left != 4) continue;
                ++kills;
                const u8 gun = theirs().kit->body.weapons[0].name.view() == "Gun" ? 0 : 1;
                const auto held = [&](u8 w) { return int(theirs().kit->body.weapons[w].held(theirs().alive[0] + theirs().state.gunners_lost[0], 5)) - theirs().state.weapons_lost[w]; };
                CHECK(held(u8(!gun)) == (rule != "Takedown") && held(gun) == (rule == "Takedown" ? 4 : 3));
            }
            CHECK(kills > 80);
        }
        // Takedown Shot goes at the target its own model shoots at.
        std::vector<ArmyUnit> own;
        const auto guards = unit(5, "Fearless", "5x 24\" Gun (A8)"), lord = unit(1, "Hero, Tough(3), Takedown Shot(6)", "24\" Lance (A6, AP(4), Deadly(6))");
        own.push_back(make_army_unit(guards, &lord));
        set(std::move(own), army({unit(10, "Fearless", "10x CCW (A1)", "Q4+ D6+"), unit(1, "Tough(200)", "CCW (A1)", "Q4+ D2+", 900)}));
        theirs(0).at = {10, 25};
        theirs(1).at = {20, 22};
        const u32 lance = 1u << 1;
        const auto aimed = [&](size_t y, u32 weapons) { game->shoot_at(0, y, weapons, game->take_aim(0, y, weapons, false, false), false, false); };
        CHECK(game->s_.units[0].kit->body.weapons[1].name.view() == "Lance");
        CHECK(average(500, [&] { aimed(foe(0), ~lance & 3); return f64(mine().own[1].shot); }) == 0);
        CHECK(average(500, [&] { aimed(foe(1), lance); return f64(mine().own[1].shot); }) == 1);
    }

    void half_of_them() {
        // One of two models isn't most of them.
        const auto guards = unit(5, "Evasive, Regeneration", "5x CCW (A1)");
        for (const std::string rule : {"", ", Evasive, Regeneration"}) {
            std::vector<ArmyUnit> them;
            const auto lord = unit(1, "Hero, Tough(3)" + rule, "CCW (A1)");
            them.push_back(make_army_unit(guards, &lord));
            set(army({unit(1, "Tough(3)", "24\" Gun (A1)")}), std::move(them));
            CHECK(theirs().target_unit().has_rule(RuleId::Evasive) && theirs().target_unit().has_rule(RuleId::Regeneration));
            while (theirs().alive[0] > 2) game->inflict(0, foe(), 1);
            CHECK(theirs().alive[1] == 1 && theirs().target_unit().has_rule(RuleId::Evasive));
            while (theirs().alive[0] > 1) game->inflict(0, foe(), 1);
            CHECK(theirs().alive[0] == 1 && theirs().alive[1] == 1);
            CHECK(theirs().target_unit().has_rule(RuleId::Evasive) == !rule.empty() && theirs().target_unit().has_rule(RuleId::Regeneration) == !rule.empty());
        }
    }

    void one_type() {
        // A squad's guns and the same gun of its Hero shoot at one target.
        std::vector<ArmyUnit> own;
        const auto squad = unit(5, "Fearless", "5x 24\" Gun (A1), 5x CCW (A1)"), lord = unit(1, "Hero, Tough(3), Piercing Marksman", "24\" Gun (A1), 24\" Cannon (A2, AP(4), Deadly(6))", "Q2+ D2+");
        own.push_back(make_army_unit(squad, &lord));
        set(std::move(own), army({unit(10, "Fearless", "10x CCW (A1)", "Q4+ D6+"), unit(1, "Tough(18)", "CCW (A1)", "Q4+ D2+", 400), unit(1, "Tough(3)", "CCW (A1)", "Q4+ D4+", 60)}));
        const auto& kit = *mine().kit;
        u32 guns = 0;
        for (u8 w = 0; w < kit.body.weapon_count; ++w) if (kit.body.weapons[w].name.view() == "Gun") guns |= 1u << w;
        CHECK(std::popcount(guns) == 2);
        int split = 0;
        for (int t = 0; t < 400; ++t) {
            for (size_t j : {0u, 1u, 2u}) theirs(j).at = {4 + dice.roll_d6() * 3. + 8 * f64(j), 18 + dice.roll_d6() * 2.};
            const Volley v = game->ai_[0].best_volley(0, mine().at, true);
            split += v.foe[1] >= 0;
            for (u32 mask : v.weapons) CHECK(!(mask & guns) || (mask & guns) == guns);
        }
        CHECK(split > 20);
    }

    void same_effect() {
        const auto target = unit(1, "Tough(60)", "CCW (A1)");
        const auto shots = [&](const std::string& own, const std::string& rules, const std::string& gun = "A12, AP(1)") {
            set(army({unit(1, "Tough(3), " + own, "24\" Gun (" + gun + ")")}), army({unit(1, "Tough(60), " + rules, "CCW (A1)")}));
            theirs().at = {10, 25};
            return lost();
        };
        CHECK(about(shots("Fearless", "Fearless"), 12 * 0.5 * 4 / 6, 0.12));
        // AP(-1) each, -1 to hit each, +1 to hit each.
        CHECK(about(shots("Fearless", "Fortified, Primeborn", "A12, AP(2)"), 12 * 0.5 * 0.5, 0.12));
        CHECK(about(shots("Fearless", "Fortified", "A12, AP(2)"), 12 * 0.5 * 4 / 6, 0.12));
        CHECK(about(shots("Fearless", "Changebound"), 12. / 3 * 4 / 6, 0.12));                     // it hasn't moved
        CHECK(about(shots("Fearless", "Changebound, Screened Aura"), 12. / 6 * 4 / 6, 0.12));
        CHECK(about(shots("Good Shot", "Fearless"), 12 * 4. / 6 * 4 / 6, 0.12));
        CHECK(about(shots("Good Shot, Precision Shooter Aura", "Fearless"), 12 * 5. / 6 * 4 / 6, 0.12));
        CHECK(about(shots("Good Shot, Good Shot", "Fearless"), 12 * 4. / 6 * 4 / 6, 0.12));
        // +1 to hit and AP(+1) with both.
        CHECK(about(shots("Watchborn, Versatile Warrior", "Fearless"), 12 * 4. / 6 * 5 / 6, 0.12));
        // A 6+ each.
        CHECK(about(shots("Fearless", "Plaguebound, Self-Repair"), 12 * 0.5 * 4 / 6 * 25 / 36, 0.12));
        // A die each to recover.
        set(army({unit(5, "Steadfast, Honor Code", "5x CCW (A1)")}), army({target}));
        CHECK(about(average(4000, [&] { mine().state.become_shaken(); game->start_round(0); return f64(!mine().state.is_shaken()); }), 0.75, 0.03));
        set(army({unit(5, "Honor Code", "5x CCW (A1)")}), army({target}));
        CHECK(about(average(4000, [&] { mine().state.become_shaken(); game->start_round(0); return f64(!mine().state.is_shaken()); }), 0.5, 0.03));
        // -2" or -4" each, down to 6".
        set(army({unit(1, "Tough(3)", "24\" Gun (A1)")}), army({unit(1, "Tough(3), Ranged Shrouding, Darkborn, Shadowborn", "CCW (A1)")}));
        CHECK(ArmyAI::weapon_range(mine(), 0, theirs()) == 20 || ArmyAI::weapon_range(mine(), 0, theirs()) == 12);
        theirs().state.activated = theirs().state.moved = false;
        CHECK(ArmyAI::weapon_range(mine(), 0, theirs()) == 12);
    }

    void spell_effects() {
        const auto spell_named = [&](const std::string& name) -> const SpellDef& {
            for (const char* faction : {"Alien Hives", "Battle Brothers", "Human Inquisition", "Robot Legions", "Machine Cults", "Soul-Snatcher Cults", "High Elf Fleets", "Human Defense Force", "Dwarf Guilds", "DAO Union", "Goblin Reclaimers"})
                if (const auto* book = SpellRegistry::instance().get_faction_spells(faction))
                    for (u8 k = 0; k < book->spell_count; ++k) if (book->get_spell(k)->name.view() == name) return *book->get_spell(k);
            throw std::runtime_error("no spell " + name);
        };
        SpellDef bolt;
        bolt.wording = "";
        bolt.effect_type = SpellEffectType::DirectDamage;
        bolt.target_type = SpellTargetType::EnemyDirect;
        bolt.hits = 6;
        bolt.range = 18;
        const auto struck = [&](RuleId granted) {
            return average(6000, [&] {
                if (granted != RuleId::None) grant(theirs(), granted);
                const int before = theirs().left;
                game->resolve_spell(bolt, 0, 0, foe(), *mine().part(0).unit);
                CHECK(theirs().state.modifiers.has_rule(granted) == (granted == RuleId::Shielded));
                return f64(before - theirs().left);
            });
        };
        set(army({unit(1, "Tough(3)", "24\" Gun (A12)")}), army({unit(1, "Tough(60)", "CCW (A1)")}));
        theirs().at = {10, 25};
        // Shielded is for hits that aren't from spells; "+1 to Defense rolls" for all.
        CHECK(about(struck(RuleId::None), 3, 0.08) && about(struck(RuleId::Shielded), 3, 0.08) && about(struck(RuleId::DefenseBonus), 2, 0.08));
        for (const RuleId id : {RuleId::Shielded, RuleId::DefenseBonus}) {
            clear();
            theirs().at = {10, 25};
            grant(theirs(), id);
            CHECK(about(lost(), 2, 0.1));
        }
        clear();
        theirs().at = {10, 25};
        // A spell's +1 to hit comes on top of Good Shot.
        set(army({unit(1, "Tough(3), Good Shot", "24\" Gun (A12)")}), army({unit(1, "Tough(60)", "CCW (A1)")}));
        theirs().at = {10, 25};
        CHECK(about(lost(), 4, 0.12));
        grant(mine(), RuleId::ShootingBonus);
        CHECK(about(lost(), 5, 0.12));
        // Grounded Defense from a spell needs terrain, and knows where its unit is standing.
        const SpellDef& shelter = spell_named("Insidious Protection");
        CHECK(shelter.grants_rule == RuleId::GroundedDefense && shelter.target_limit == 2);
        for (const bool near : {false, true}) {
            set(army({unit(1, "Tough(3)", "24\" Gun (A12)")}), army({unit(1, "Tough(60)", "CCW (A1)")}));
            theirs().at = {10, 25};
            if (near) wall(11, 24, 14, 27, Terrain::DIFFICULT);
            game->resolve_spell(shelter, foe(), foe(), foe(), *theirs().part(0).unit);
            CHECK(theirs().state.modifiers.has_rule(RuleId::GroundedDefense));
            CHECK(about(lost(), near ? 2 : 3, 0.1));
            CHECK(about(average(6000, [&] { game->resolve_spell(bolt, 0, 0, foe(), *mine().part(0).unit); return 60. - theirs().left; }), near ? 2 : 3, 0.08));
            game->shoot(0, false, false);
            CHECK(theirs().state.modifiers.has_rule(RuleId::GroundedDefense) == !near);
        }
        // AP from a mark and an AP penalty of its own.
        set(army({unit(1, "Tough(3)", "24\" Gun (A12, AP(1))")}), army({unit(1, "Tough(60)", "CCW (A1)")}));
        theirs().at = {10, 25};
        theirs().spell_ap = 1;
        CHECK(about(lost(), 5, 0.12));
        mine().state.shooting_ap = -1;
        CHECK(about(lost(), 4, 0.12));
        // Enhanced Knightborn from a spell is used up by the wounds it helped against.
        for (const bool moved : {false, true}) {
            set(army({unit(1, "Tough(3)", "24\" Gun (A40, AP(4))")}), army({unit(1, "Tough(60), Knightborn", "CCW (A1)")}));
            theirs().at = {10, 25};
            theirs().state.activated = theirs().state.moved = moved;
            grant(theirs(), RuleId::EnhancedKnightborn);
            game->shoot(0, false, false);
            CHECK(theirs().state.modifiers.has_rule(RuleId::EnhancedKnightborn) == !moved);
        }
    }

    void indirect_marks() {
        const auto gunner = unit(1, "Tough(3)", "24\" Gun (A12)"), prey = unit(1, "Tough(60)", "CCW (A1)");
        const auto hide = [&](bool all) {
            game->s_.table.terrain.clear();
            wall(0, 15, all ? 30 : 10.1, 17, Terrain::SIGHT);
        };
        const auto mark = [&] { grant_mark(theirs()); };
        for (const bool hidden : {true, false}) {
            set(army({gunner, unit(1, "Tough(3), Indirect Mark", "CCW (A1)")}), army({prey}));
            theirs().at = {10, 25};
            mine(1).at = {hidden ? 32. : 22., 25};
            hide(hidden);
            CHECK(about(lost(), hidden ? 0 : 2, 0.1));                 // out of sight, or in cover behind the wall
            mark();
            CHECK(about(lost(), 3, 0.1));
            CHECK(game->ai_[0].best_volley(0, mine().at, false).foe[0] == (hidden ? -1 : int(foe())));     // only on Hold
            game->shoot(0, true, false);
            CHECK(theirs().spell_marks.has_rule(RuleId::Indirect));
            game->shoot(0, false, false);
            CHECK(!theirs().spell_marks.has_rule(RuleId::Indirect));
        }
        // In the open, a mark makes no difference and stays.
        game->s_.table.terrain.clear();
        mark();
        game->shoot(0, false, false);
        CHECK(theirs().spell_marks.has_rule(RuleId::Indirect));
        // The unit rule and the spell, for a friend who can't see it.
        const SpellDef* bots = nullptr;
        const auto* book = SpellRegistry::instance().get_faction_spells("Robot Legions");
        for (u8 k = 0; k < book->spell_count; ++k) if (book->get_spell(k)->name.view() == "Triangulation Bots") bots = book->get_spell(k);
        CHECK(bots);
        for (const std::string why : {"hidden", "open", "done"}) {
            clear();
            theirs().at = {10, 25};
            mine(1).at = {24, 25};
            game->s_.table.terrain.clear();
            if (why != "open") wall(0, 15, 20, 17, Terrain::SIGHT);
            mine(0).done = why == "done";
            CHECK((game->spell_value(*bots, 1, 1, foe(), -1) > 0) == (why == "hidden"));
            prepare(1, {Plan::HOLD, mine(1).at, -1, 0});
            CHECK(theirs().spell_marks.has_rule(RuleId::Indirect) == (why == "hidden"));
        }
    }
    static void grant_mark(Fighter& f) {
        ActiveModifier mod(RuleId::Indirect, 1);
        mod.duration = ModifierDuration::ONE_USE;
        f.spell_marks.add_modifier(mod);
    }

    void placing_tokens() {
        const auto gun = unit(5, "Fearless", "5x 24\" Gun (A1)"), foe_ = unit(5, "Fearless", "5x CCW (A1)");
        // Enough friends for all tokens on one enemy, or not.
        for (const bool many : {true, false}) {
            const auto tagger = unit(1, "Tough(3), Piercing Tag(3)", "24\" Gun (A1)");
            set(army({tagger, gun, gun}), army({foe_, foe_, foe_, foe_}));
            for (size_t j : {0u, 1u, 2u, 3u}) theirs(j).at = {6 + 9. * f64(j), 26};
            if (!many) mine(1).done = mine(2).done = true;
            prepare(0, {Plan::HOLD, mine().at, -1, 0});
            std::vector<int> tags;
            for (size_t j : {0u, 1u, 2u, 3u}) tags.push_back(theirs(j).piercing_tags);
            std::sort(tags.begin(), tags.end());
            CHECK(mine().state.resources.piercing_used && tags == (many ? std::vector<int>{0, 0, 0, 3} : std::vector<int>{0, 1, 1, 1}));
        }
        // "Once per activation" for the squad's model and for its Hero.
        joined(unit(1, "Tough(3), Speed Debuff", "CCW (A1)"), unit(1, "Hero, Tough(3), Speed Debuff", "CCW (A1)"), {foe_, foe_, foe_});
        for (size_t j : {0u, 1u, 2u}) theirs(j).at = {6 + 9. * f64(j), 22};
        prepare(0, {Plan::HOLD, mine().at, -1, 0});
        CHECK((theirs(0).state.speed_spell < 0) + (theirs(1).state.speed_spell < 0) + (theirs(2).state.speed_spell < 0) == 2);
    }

    void screening() {
        // Everyone hides what is behind them, friend or enemy, big or small.
        const auto gunner = unit(1, "Tough(3)", "48\" Gun (A12)"), small = unit(5, "Fearless", "5x CCW (A1)"), titan = unit(1, "Tough(24)", "CCW (A1)");
        for (const bool friends : {true, false})
            for (const bool big : {true, false}) {
                set(friends ? army({gunner, small}) : army({gunner}), friends ? army({big ? titan : unit(1, "Tough(3)", "CCW (A1)")}) : army({big ? titan : unit(1, "Tough(3)", "CCW (A1)"), small}));
                theirs(0).at = {10, 34};
                Fighter& screen = friends ? mine(1) : theirs(1);
                screen.at = {30, 22};
                CHECK((!friends || lost(300) > 0) && game->s_.sees(mine(), theirs()));
                screen.at = {10, big ? 31 - screen.radius - 0.1 : 22};
                CHECK(!game->s_.sees(mine(), theirs()) && lost(300) == 0);
                CHECK(game->ai_[0].best_volley(0, mine().at, true).foe[0] == (friends ? -1 : int(foe(1))));
                CHECK(game->ai_[0].best_volley(0, mine().at, false, false, nullptr, true).foe[0] == (friends ? -1 : int(foe(1))));
            }
        // Half hidden behind another unit: cover.
        set(army({unit(1, "Tough(3)", "48\" Gun (A12)"), small}), army({unit(1, "Tough(60)", "CCW (A1)")}));
        theirs().at = {10, 34};
        CHECK(about(lost(), 3, 0.1));
        mine(1).at = {10 - mine(1).radius + 0.3, 24};
        CHECK(about(lost(), 2, 0.1));
    }

    // What comes before attacking, as if the unit had done none of it yet.
    void prepare(size_t i, const Plan& plan) {
        game->prepared_ = false;
        game->given_ = {};
        game->before_attacking(i, plan);
    }

    void model_by_model() {
        // Only the models in range shoot, with the best weapons in front.
        const auto squad = unit(20, "Fearless", "20x 24\" Gun (A1)", "Q4+ D4+"), wall_ = unit(1, "Tough(200)", "CCW (A1)", "Q4+ D4+");
        const auto shots = [&](const LoadoutLines& who, f64 y) {
            set(army({who}), army({wall_}));
            theirs().at = {10, y};
            return lost(4000) / 0.25;
        };
        const f64 edge = 10 + 24 + 3;                 // base of the target
        CHECK(about(shots(squad, 30), 20, 0.4));
        const f64 half = shots(squad, edge + 0.6);
        CHECK(half > 7 && half < 13);
        CHECK(shots(squad, edge + 3.9) == 0);
        int before = 21;
        for (f64 y = edge - 4; y < edge + 4; y += 0.5) {
            const int now = int(std::lround(shots(squad, y)));
            CHECK(now <= before + 1);
            before = now;
        }
        const f64 cannon = shots(unit(20, "Fearless", "1x 24\" Cannon (A40), 19x 24\" Gun (A1)"), edge + 2.6);
        CHECK(cannon > 38 && cannon < 48);
        // The AI's quick look agrees with the real shot.
        for (const f64 y : {30., edge, edge + 1.5}) {
            set(army({squad}), army({wall_}));
            theirs().at = {10, y};
            const f64 real = game->ai_[0].best_volley(0, mine().at, true).value, quick = game->ai_[0].best_volley(0, mine().at, true, false, nullptr, true).value;
            CHECK(std::abs(real - quick) < 0.2 * game->ai_[0].hurt_value(foe(), 5));
        }
        // And only those that see it.
        set(army({squad}), army({wall_}));
        theirs().at = {10, 25};
        wall(10, 14.5, 30, 17, Terrain::SIGHT);
        const f64 some = lost(4000) / 0.25;
        CHECK(some > 5 && some < 17);
        // Cover: most of the models, wherever the middle is.
        for (const bool most : {true, false}) {
            set(army({unit(1, "Tough(3)", "24\" Gun (A12)")}), army({unit(10, "Fearless", "10x CCW (A1)")}));
            theirs().at = {10, 25};
            most ? wall(0, 23.8, 20, 40, Terrain::COVER) : wall(8, 23, 11, 25.5, Terrain::COVER);
            CHECK(game->s_.table.inside({10, 25}, Terrain::COVER));
            CHECK(game->s_.most_in_cover(theirs(), theirs().at) == most);
            CHECK(about(lost(), most ? 2 : 3, 0.1));
        }
        // "Within 1 inch of terrain" goes from the bases.
        set(army({unit(1, "Tough(24)", "CCW (A1)"), unit(10, "Fearless", "10x CCW (A1)")}), army({wall_}));
        mine(0).at = {10, 10};
        mine(1).at = {40, 10};
        wall(13.9, 5, 20, 20, Terrain::DIFFICULT);
        wall(41.5, 5, 50, 20, Terrain::DIFFICULT);
        game->read_ground(mine(0));
        game->read_ground(mine(1));
        CHECK(mine(0).state.table.near_terrain && !game->s_.table.near_terrain(mine(0).at, 1));
        CHECK(mine(1).state.table.near_terrain == ArmyState::most_spots(mine(1), mine(1).at, [](Point p, f64 base) { return p.x + base >= 40.5; }));
    }

    void room_in_melee() {
        // Only so many models fit around a small one; 10 infantry always do.
        set(army({unit(10, "Fearless", "10x CCW (A1)"), unit(10, "Tough(6)", "10x CCW (A1)"), unit(1, "Tough(3)", "CCW (A1)")}), army({unit(1, "Fearless", "CCW (A1)"), unit(10, "Fearless", "10x CCW (A1)")}));
        CHECK(ArmyState::room_to_strike(mine(0), theirs(0)) == 10 && ArmyState::room_to_strike(mine(1), theirs(0)) < 10);
        CHECK(ArmyState::room_to_strike(mine(2), theirs(0)) == 1 && ArmyState::room_to_strike(theirs(1), mine(0)) == 10);
        CHECK(ArmyState::room_to_strike(mine(1), theirs(1)) >= ArmyState::room_to_strike(mine(1), theirs(0)));
        // A charge at the end of its reach leaves the back rows behind.
        const auto horde = unit(20, "Fearless", "20x CCW (A1)", "Q4+ D4+"), block = unit(1, "Tough(200)", "CCW (A1)", "Q6+ D4+");
        f64 dealt[2];
        for (const bool far : {false, true}) {
            set(army({horde}), army({block}));
            const f64 touch = mine().radius + theirs().radius;
            theirs().at = {10, 10 + touch + (far ? 11.9 : 4)};
            Way way;
            CHECK(game->s_.charge_way(0, foe(), 0, way));
            const Plan go{Plan::CHARGE, way.to, int(foe()), 0, way};
            dealt[far] = average(3000, [&] { game->activate(0, &go); return 200. - theirs().left; });
        }
        CHECK(about(dealt[0], 5, 0.15) && dealt[1] > 1.5 && dealt[1] < 4);
        // The Hero is in front.
        std::vector<ArmyUnit> own;
        const auto many = unit(19, "Fearless", "19x Stick (A1)", "Q6+ D4+"), lord = unit(1, "Hero", "Blade (A40)", "Q2+ D4+");
        own.push_back(make_army_unit(many, &lord));
        set(std::move(own), army({block}));
        mine().strikers = 1;
        CHECK(about(average(3000, [&] { mine().strikers = 1; game->fight(0, foe(), 5); return 200. - theirs().left; }), 40 * 5. / 6 / 2, 0.4));
    }

    void any_model() {
        // The edge of a squad in dangerous or difficult ground counts for all of it.
        set(army({unit(10, "Tough(3)", "10x CCW (A1)"), unit(5, "Fearless", "5x CCW (A1)")}), army({unit(1, "Tough(3)", "CCW (A1)")}));
        wall(10 + 0.6 * mine().radius, 0, 30, 30, Terrain::DANGEROUS);
        mine(1).at = {60, 10};
        CHECK(!game->s_.table.inside(mine().at, Terrain::DANGEROUS));
        const auto hurt = [&](auto act) { return average(3000, [&] { const int before = mine().left; act(); return f64(before - mine().left); }); };
        CHECK(about(hurt([&] { game->stay(0); }), 5, 0.2));
        CHECK(about(hurt([&] { game->travel(0, Point{10, 14}); }), 5, 0.2));
        game->s_.table.terrain.back().x0 = 10 + 1.01 * mine().radius;
        CHECK(hurt([&] { game->stay(0); }) == 0);
        game->s_.table.terrain.clear();
        wall(10 + 0.6 * mine().radius, 14, 30, 16, Terrain::DIFFICULT);
        CHECK(about(game->s_.reach_toward(mine(), {10, 40}, 12).y, 16, 0.01));
        game->s_.table.terrain.back().x0 = 10 + 0.75 * mine().radius;             // bunches up a little
        CHECK(about(game->s_.reach_toward(mine(), {10, 40}, 12).y, 22, 0.01));
    }

    void ways() {
        const auto five = unit(5, "Fearless", "5x CCW (A1)");
        const auto legal = [&](const Way& w, size_t i, int except, bool charge) {
            return game->s_.in_the_way(game->s_.units[i], w.start, w.bent ? w.bend : w.to, except, charge) < 0 && (!w.bent || game->s_.in_the_way(game->s_.units[i], w.bend, w.to, except, charge) < 0);
        };
        Way way;
        // Not through friends: around them.
        set(army({five, five}), army({five}));
        mine(1).at = {10, 17};
        theirs().at = {60, 40};
        CHECK(!game->s_.path_clear(mine(), {10, 22}));
        CHECK(game->s_.way_toward(mine(), {10, 23}, 16, 0, 0, true, way) && way.bent && legal(way, 0, -1, false));
        CHECK(way.length <= 16 + 1e-6 && way.to.y > 20 && way.length > distance(mine().at, way.to));
        CHECK(!game->s_.way_toward(mine(), {10, 23}, 16, 0, 0, false, way) || way.to.y < 14);
        // A charge ignores the 1" rule on its way past others.
        set(army({five}), army({five, five}));
        theirs(0).at = {10, 19};
        theirs(1).at = {10 + mine().base + theirs(1).radius + 0.4, 13.5};
        CHECK(game->s_.charge_way(0, foe(0), 0, way) && !way.bent);
        CHECK(!game->s_.path_clear(mine(), way.to, int(foe(0))));
        // And goes around someone who is really in the way.
        theirs(1).at = {10, 14.5};
        theirs(0).at = {10, 20.5};
        CHECK(game->s_.charge_way(0, foe(0), 0, way) && way.bent && way.length <= 12 && legal(way, 0, int(foe(0)), true));
        theirs(0).at = {10, 10 + 2 * mine().radius + 11.9};
        CHECK(!game->s_.charge_way(0, foe(0), 0, way));                            // no inches left for the bend
        // Around a corner of difficult ground.
        theirs(1).at = {60, 40};
        theirs(0).at = {10, 21};
        wall(9, 14, 30, 16, Terrain::DIFFICULT);
        CHECK(game->s_.charge_way(0, foe(0), 0, way) && way.bent && way.length <= 12);
        CHECK(!game->s_.slowed(mine(), way.start, way.bend) && !game->s_.slowed(mine(), way.bend, way.to));
        game->s_.table.terrain.back().x0 = 0;
        CHECK(!game->s_.charge_way(0, foe(0), 0, way));
        // A player's order takes the way around, too, and the unit walks it.
        game->s_.table.terrain.clear();
        wall(7, 12, 14.5, 13, Terrain::DANGEROUS);
        const Way around{{10, 10}, {2, 10.5}, {10, 18}, 19, true, false};
        CHECK(!game->s_.dangerous_way(mine(), around) && game->s_.dangerous_way(mine(), Point{10, 18}));
        // Free moves can be shorter: just into reach of the objective, out of the minefield behind.
        set(army({unit(1, "Tough(3)", "CCW (A1)")}), army({five}));
        game->s_.table.objectives = {{10, 16}};
        const f64 need = 6 - mine().radius - Table::SEIZE;
        wall(0, 10 + need + mine().width + 0.2, 72, 30, Terrain::DANGEROUS);
        const Point to = game->ai_[0].best_shift(0, 3);
        CHECK(ArmyState::at_objective(mine(), to, {10, 16}) && distance(to, mine().at) < 2.5);
        // Passengers don't walk out through an enemy.
        set(army({unit(1, "Tough(10), Transport(11)", "CCW (A1)"), unit(1, "Fearless", "CCW (A1)")}), army({unit(1, "Tough(3)", "CCW (A1)")}));
        mine(1).carrier = 0;
        const f64 out = game->s_.exit_reach(mine(1));
        theirs().at = {10, 10 + mine(0).radius + theirs().radius + 0.3};
        const Point beyond{10, 10 + out};
        CHECK(game->s_.free_spot(mine(1), beyond, 0));
        CHECK(!game->s_.free_spot_from_transport(mine(1), beyond, 0) && game->s_.free_spot_from_transport(mine(1), {10 - out, 10}, 0));
        // Fast only when both the living squad and Hero are.
        const auto high = unit(5, "Highborn", "5x CCW (A1)");
        joined(high, unit(1, "Hero, Tough(3)", "CCW (A1)"), {five});
        CHECK(ArmyState::charge_of(mine(), theirs()) == 12);
        mine().state.models[5].wounds_taken = 0;
        while (mine().alive[0]) game->inflict(0, 0, 1);
        CHECK(mine().alive[1] && ArmyState::charge_of(mine(), theirs()) == 12);
        set(army({high}), army({five}));
        CHECK(ArmyState::charge_of(mine(), theirs()) == 14);
        // One Crossing Attack in an activation.
        set(army({unit(3, "Flying, Tough(3), Crossing Attack(4)", "3x CCW (A1)")}), army({unit(1, "Tough(200)", "CCW (A1)")}));
        theirs().at = {10, 18};
        CHECK(about(average(4000, [&] { game->travel(0, Point{10, 26}); game->travel(0, Point{10, 10}); return 200. - theirs().left; }), 2, 0.07));
    }

    void placing() {
        const auto five = unit(5, "Fearless", "5x CCW (A1)");
        // Teleport jumps over what it couldn't walk through.
        set(army({unit(1, "Fearless, Teleport", "CCW (A1)")}), army({unit(1, "Fearless", "CCW (A1)")}));
        theirs().at = {60, 40};
        wall(0, 11, 72, 11.7, Terrain::DANGEROUS);
        Way way;
        CHECK(game->s_.way_toward(mine(), {10, 30}, 6, 0, 3, false, way) && way.placed && about(way.to.y, 19, 0.01));
        CHECK(!game->s_.dangerous_way(mine(), way) && game->s_.dangerous_way(mine(), way.to));
        const Plan go{Plan::ADVANCE, way.to, -1, 0, way};
        CHECK(average(300, [&] { game->activate(0, &go); return f64(mine().out()); }) == 0);
        // Vanguard: the full 9", also after an Ambush.
        set(army({unit(10, "Vanguard, Ambush", "10x CCW (A1)"), unit(10, "Vanguard", "10x CCW (A1)")}), army({five}));
        mine(1).at = {60, 4};
        theirs().at = {40, 44};
        game->s_.table.objectives = {{60, 16.0 + mine(1).radius}};
        game->vanguard(1);
        CHECK(about(distance(mine(1).at, {60, 4}), 9, 0.01));
        for (const bool vanguard : {false, true}) {
            set(army({unit(10, vanguard ? "Vanguard, Ambush" : "Ambush", "10x CCW (A1)")}), army({unit(5, "Repel Ambushers", "5x CCW (A1)")}));
            theirs().at = {36, 24 + 9.5};             // too close to the objective to arrive on it
            int closer = 0;
            for (int t = 0; t < 40; ++t) {
                mine().reserve = true;
                game->arrive(0, false);
                CHECK(ArmyState::gap(mine(), theirs()) > 9);
                closer += ArmyState::gap(mine(), theirs()) <= 12;
            }
            CHECK((closer > 0) == vanguard);
        }
        // An Ambush Beacon only has to be within 6" of the closest model.
        set(army({unit(10, "Ambush", "10x CCW (A1)"), unit(1, "Tough(3), Ambush Beacon", "CCW (A1)")}), army({five}));
        mine(1).at = {40, 24};
        theirs().at = {40, 24 + mine(1).radius + theirs().radius + 1.1};
        f64 furthest = 0;
        for (int t = 0; t < 300; ++t) {
            mine().reserve = true;
            game->arrive(0, false);
            if (!mine().reserve && ArmyState::gap(mine(), theirs()) <= 9) furthest = std::max(furthest, ArmyState::gap(mine(), mine(1)));
        }
        CHECK(furthest > 3 && furthest <= 6);
    }

    // Two squads in one unit keep both models that carry something for themselves.
    void combined_units() {
        using Purse = std::array<u8, 2>;
        const auto pair = [&](const std::string& rules) { return unit(10, rules, "10x CCW (A1)"); };
        const Plan stay{Plan::HOLD, {10, 10}, -1, 0};
        set(army({pair("2x Caster(1)"), pair("Caster(1)")}), army({pair("Fearless")}));
        theirs().at = {60, 34};
        for (const u8 round : {1, 2, 3}) {
            game->start_round(0);
            CHECK((mine().own[0].tokens == Purse{round, round}) && mine().state.spell_tokens == 2 * round && mine().state.caster_value == 2);
            CHECK((mine(1).own[0].tokens == Purse{round, 0}) && mine(1).state.spell_tokens == round);
        }
        mine().drain(2);                                                  // from one caster
        CHECK((mine().own[0].tokens == Purse{1, 3}) && mine().state.spell_tokens == 4);
        mine().drain(2);
        CHECK((mine().own[0].tokens == Purse{1, 1}) && mine().state.spell_tokens == 2);
        mine().take_tokens(2);
        CHECK((mine().own[0].tokens == Purse{0, 0}) && mine().state.spell_tokens == 0);
        for (int k = 0; k < 8; ++k) game->start_round(0);
        CHECK((mine().own[0].tokens == Purse{6, 6}));
        // The casters are the last to die, and the first of them takes his tokens with him.
        for (u8 m = 0; m < 8; ++m) mine().state.apply_wound_to_model(m, 1);
        game->s_.refresh(mine());
        CHECK((mine().own[0].tokens == Purse{6, 6}));
        mine().state.apply_wound_to_model(8, 1);
        game->s_.refresh(mine());
        CHECK((mine().own[0].tokens == Purse{6, 0}) && mine().state.spell_tokens == 6 && mine().state.caster_value == 1);

        // Each may try a spell the other has tried, but not one of his own twice.
        for (const bool two : {false, true}) {
            set(army({pair(two ? "2x Caster(1)" : "Caster(1)")}), army({pair("Tough(3)")}));
            theirs().at = {10, 22};
            const auto start = game->s_.units;
            std::ostringstream said;
            game->trace = &said;
            size_t most = 0;
            for (int t = 0; t < 40; ++t) {
                game->s_.units = start;
                mine().own[0].tokens = {6, u8(two ? 6 : 0)};
                mine().state.spell_tokens = two ? 12 : 6;
                said.str("");
                prepare(0, stay);
                std::map<std::string, size_t> tries;
                std::istringstream lines(said.str());
                for (std::string line; std::getline(lines, line);)
                    if (const auto at = line.find(" casts "); at != line.npos) most = std::max(most, ++tries[line.substr(at, line.find(" on ", at) - at)]);
            }
            game->trace = nullptr;
            CHECK(most == (two ? 2 : 1));
        }
        joined(pair("2x Caster(1)"), unit(1, "Hero, Tough(3), Caster(2)", "CCW (A1)"), {pair("Fearless")});
        game->start_round(0);
        CHECK((mine().own[0].tokens == Purse{1, 1}) && (mine().own[1].tokens == Purse{2, 0}) && mine().state.spell_tokens == 4);

        // Sergeants: 4+ to hit, 4+ to save, and 3+ of the hits of those with AP(+1) get through.
        const auto shots = [&](const std::string& rules) {
            set(army({unit(10, rules, "10x 24\" Gun (A1)")}), army({pair("Tough(3)")}));
            theirs().at = {10, 25};
            return average_shot(40000);
        };
        CHECK(about(shots("Fearless"), 2.5, 0.03) && about(shots("Sergeant"), 2.5 + 1. / 12, 0.03) && about(shots("2x Sergeant"), 2.5 + 2. / 12, 0.03));
        const auto blows = [&](const std::string& rules) {
            set(army({pair(rules)}), army({pair("Tough(3)")}));
            const auto start = game->s_.units;
            return average(40000, [&] {
                game->s_.units = start;
                game->strikes(0, foe(), [&](UnitView x, UnitView y, u8 step, RegistryCombatResolver::Volley& volley) { return game->combat_.resolve_melee_phased(x, y, false, 0, WeaponFilter::ALL, 0, false, step, &volley); });
                return 30. - theirs().left;
            });
        };
        CHECK(about(blows("Sergeant"), 2.5 + 1. / 12, 0.03) && about(blows("2x Sergeant"), 2.5 + 2. / 12, 0.03));

        // What works once per activation or once per game does so for each of the two.
        const auto spent = [&](const std::string& rules, auto read) {
            set(army({pair(rules), pair("Fearless")}), army({pair("Fearless"), pair("Fearless")}));
            mine().at = {10, 10}; mine(1).at = {18, 10}; theirs(0).at = {10, 24}; theirs(1).at = {18, 24};
            prepare(0, stay);
            return read(theirs(0)) + read(theirs(1));
        };
        const auto piercing = [](const Fighter& f) { return int(f.piercing_tags); };
        const auto precision = [](const Fighter& f) { return int(f.precision_tags); };
        const auto pierced = [](const Fighter& f) { return int(f.piercing_target); };
        const auto precise = [](const Fighter& f) { return int(f.precision_target); };
        CHECK(spent("Piercing Tag(2)", piercing) == 2 && spent("2x Piercing Tag(2)", piercing) == 4);
        CHECK(spent("Precision Tag(2)", precision) == 2 && spent("2x Precision Tag(2)", precision) == 4);
        CHECK(spent("Piercing Target(1)", pierced) == 1 && spent("2x Piercing Target(1)", pierced) == 2);
        CHECK(spent("Precision Target(1)", precise) == 1 && spent("2x Precision Target(1)", precise) == 2);
        for (const int n : {1, 2}) {
            const std::string two = n == 2 ? "2x " : "";
            spent(two + "Stealth Buff", piercing);
            CHECK(std::popcount(mine().buffs) + std::popcount(mine(1).buffs) == n);
            set(army({pair(two + "Spell Accumulator(1)")}), army({pair("Fearless")}));
            for (int k = 1; k < 20; ++k) {
                game->start_round(0);
                CHECK(mine().state.accumulator == std::min(6, k) * n);
            }
            // A caster who fails his test on 4+ loses 2 tokens: a quarter of the time all 4.
            set(army({pair(two + "Spell Drain")}), army({unit(5, "Caster(3)", "5x CCW (A1)")}));
            theirs().at = {10, 24};
            const auto start = game->s_.units;
            CHECK(about(average(3000, [&] {
                game->s_.units = start;
                theirs().own[0].tokens[0] = theirs().state.spell_tokens = 6;
                prepare(0, stay);
                return 6. - theirs().state.spell_tokens;
            }), n, 0.08));
        }
    }

    void casters() {
        // A Caster Group counts its own models, and the Hero with it is a caster of his own.
        const auto coven = unit(5, "Caster Group", "5x CCW (A1)"), mage = unit(1, "Hero, Tough(3), Caster(2)", "CCW (A1)");
        joined(coven, mage, {unit(5, "Fearless", "5x CCW (A1)")});
        game->start_round(0);
        CHECK(mine().own[0].tokens[0] == 5 && mine().own[1].tokens[0] == 2 && mine().state.spell_tokens == 7);
        mine().take_tokens(6);
        CHECK(mine().own[0].tokens[0] == 0 && mine().own[1].tokens[0] == 1 && mine().state.spell_tokens == 1);
        game->end_round();
        game->start_round(0);
        CHECK(mine().own[0].tokens[0] == 5 && mine().own[1].tokens[0] == 3);
        game->end_round();
        CHECK(mine().state.spell_tokens == 3);
        const auto& tough = mine().kit->body.models[5].tough;
        while (mine().state.models[5].is_alive()) mine().state.apply_wound_to_model(5, tough);
        game->s_.refresh(mine());
        CHECK(mine().state.spell_tokens == 0 && mine().state.caster_value == 5);
        game->start_round(0);
        CHECK(mine().state.spell_tokens == 5);

        // Hazardous spells wound the caster himself.
        SpellDef risky;
        risky.wording = "12 hits with Hazardous";
        risky.effect_type = SpellEffectType::DirectDamage;
        risky.target_type = SpellTargetType::EnemyDirect;
        risky.hits = 12;
        risky.range = 18;
        joined(unit(5, "Tough(20)", "5x CCW (A1)"), unit(1, "Hero, Tough(50), Caster(2)", "CCW (A1)"), {unit(1, "Tough(200)", "CCW (A1)")});
        const auto hurt = [&](int part, size_t from) {
            return about(average(3000, [&] {
                game->resolve_spell(risky, 0, from, foe(), *mine().part(1).unit);
                return f64((part ? 50 : 100) - ArmyBattle::wounds_left(mine(), part));
            }), part ? 2 : 0, 0.08);
        };
        CHECK(hurt(1, 0) && hurt(0, 0));

        // Only spells that say so need line of sight.
        int seen = 0, blind = 0, marks = 0;
        auto& registry = SpellRegistry::instance();
        set(army({unit(1, "Tough(6), Caster(3)", "CCW (A1)"), unit(10, "Tough(6)", "10x 24\" Gun (A2), 10x CCW (A3)")}), army({unit(10, "Tough(9)", "10x 24\" Gun (A2), 10x CCW (A1)")}));
        mine(1).at = {14, 10};
        theirs().at = {10, 30};
        const auto start = game->s_.units;
        for (const char* faction : {"Alien Hives", "Battle Brothers", "Blood Prime Brothers", "Dark Elf Raiders", "Daemons of War", "Elven Jesters", "Goblin Reclaimers", "High Elf Fleets",
                                    "Human Defense Force", "Human Inquisition", "Infected Colonies", "Jackals", "Machine Cults", "Orc Marauders", "Rebel Guerrillas", "Robot Legions", "Watch Brothers"}) {
            const auto* book = registry.get_faction_spells(faction);
            CHECK(book);
            for (u8 k = 0; k < book->spell_count; ++k) {
                const SpellDef& spell = *book->get_spell(k);
                const std::string text = spell.wording;
                const bool sight = text.find("line of sight") != text.npos;
                game->s_.units = start;
                game->s_.table.terrain.clear();
                theirs().state.spell_tokens = 2;
                const size_t on = spell.targets_self() ? 1 : foe();
                if (spell.targets_self()) mine(1).at = {10, 21};
                if (game->spell_value(spell, 0, 0, on, -1) > 0) {
                    wall(0, 15, 72, 17, Terrain::SIGHT);
                    CHECK(!game->s_.sees(mine(), game->s_.units[on]));
                    CHECK((game->spell_value(spell, 0, 0, on, -1) == 0) == sight);
                    ++(sight ? seen : blind);
                    game->s_.table.terrain.clear();
                }
                // A mark is used up by the attack it helps, and only by that.
                if (spell.targets_self() || text.find("friendly units") == text.npos) continue;
                ++marks;
                game->resolve_spell(spell, 0, 0, foe(), *mine().part(0).unit);
                CHECK(theirs().spell_marks.modifier_count() || theirs().spell_ap || theirs().spell_range);
                const auto marked = game->s_.units;
                bool used = spell.grants_rule == RuleId::Indirect;        // only without a clear sight, see indirect_marks
                for (const int how : {0, 1, 2}) {                         // shoot, shoot after a Rush, charge
                    game->s_.units = marked;
                    if (how == 2) game->fight(1, foe(), 5);
                    else game->shoot(1, how, how);
                    if (theirs().out() || mine(1).out()) continue;
                    used |= !theirs().spell_marks.modifier_count() && !theirs().spell_ap && !theirs().spell_range;
                    mine(1).state.modifiers.for_active([&](ActiveModifier& m) { CHECK(m.source_unit_id != ArmyBattle::FROM_MARK); });
                    if (text.find("in melee") != text.npos && how < 2) CHECK(theirs().spell_marks.modifier_count());
                    if (text.find("when shooting") != text.npos && how == 2) CHECK(theirs().spell_marks.modifier_count() || theirs().spell_ap || theirs().spell_range);
                }
                if (!used) std::cerr << faction << ": " << spell.name.view() << " is never used up\n";
                CHECK(used);
            }
        }
        CHECK(seen > 5 && blind > 5 && marks > 5);
    }

    void reading_lists() {
        const auto cover = [](const std::string& weapons, const std::string& rules = "Fearless") { return make_army_unit(unit(5, rules, weapons)).together.ignores_cover; };
        CHECK(cover("5x 24\" Heavy Gun (A1, Ignores Cover), 5x 24\" Gun (A1)") == 1);         // "Gun" is in "Heavy Gun", too
        CHECK(cover("5x 24\" Gun (A1), 5x 24\" Heavy Gun (A1, Ignores Cover)") == 2);
        CHECK(cover("5x 24\" Gun (A1), 5x CCW (A1)", "Ignores Cover when Shooting") == 3);
        for (const std::string rule : {"Spawn", "Split", "Spawn(No Such Unit [5])", "No Such Rule"}) {
            bool refused = false;
            try { make_army_unit(unit(5, rule, "5x CCW (A1)")); } catch (const std::runtime_error&) { refused = true; }
            CHECK(refused);
        }
    }

    // Answers from a list; everything it is asked is written down.
    struct Script : ArmyPlayer {
        std::vector<Order> orders;
        std::vector<std::optional<Point>> places;
        std::vector<int> choices;
        bool yes = true, delays = false;
        std::string refused;
        std::vector<std::vector<size_t>> offered;
        std::vector<Options> options;
        std::vector<std::string>* diary = nullptr;     // shared by both sides
        std::string label;
        template <class V> static auto next(V& from) { CHECK(!from.empty()); auto out = from.front(); from.erase(from.begin()); return out; }
        Pick pick(bool, const std::vector<size_t>& units, const std::vector<size_t>& can_delay) override {
            offered.push_back(units);
            if (delays && !can_delay.empty()) return {can_delay[0], true};
            return {choices.empty() ? units[0] : size_t(next(choices)), false};
        }
        Point spot(size_t, f64) override { return *next(places); }
        Order order(size_t, const Options& o) override { options.push_back(o); return next(orders); }
        std::array<int, 2> targets(size_t, const std::vector<int>& units) override { offered.emplace_back(units.begin(), units.end()); return {units.empty() ? -1 : units[0], -1}; }
        bool agrees(Question, size_t, int) override { return yes; }
        int choose(Choice, const std::vector<size_t>& units, int) override {
            offered.push_back(units);
            if (diary) diary->push_back(label);
            return choices.empty() ? -1 : next(choices);
        }
        std::optional<Point> place(Place, size_t, const Around&) override { return next(places); }
        void refuse(const std::string& why) override { refused += why + "\n"; }
        bool said(const char* text) const { return refused.find(text) != refused.npos; }
    };

    // Spawn: a new unit when the model activates, fully within 6" of it.
    void spawn() {
        const auto beast = unit(1, "Tough(12), Spawn(Spores [5])", "CCW (A1)", "Q4+ D4+", 300);
        const auto inside = [&](const Fighter& f, const Fighter& g, f64 model) { return distance(f.at, g.at) + g.radius <= model + 6 + 1e-3; };
        for (const auto& known : spawned_units)                            // every profile can be read, and fits within 6"
            for (const std::string rule : {"Spawn", "Split"}) {
                set(army({unit(1, "Tough(12), " + rule + "(" + std::string(known.name) + ")", "CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
                mine().at = {36, 20};
                if (rule == "Spawn") game->activate(0);
                else game->inflict(1, 0, 12);
                const auto& born = game->s_.units[2];
                CHECK(born.on_table() && known.name.starts_with(born.kit->body.name.view()));
            }
        set(army({beast}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        auto& s = game->s_;
        CHECK(s.units.size() == 3 && s.units[2].from == 0 && s.units[2].unborn && !s.units[2].on_table() && s.waiting(0) == 1);
        mine().at = {36, 20};
        mine().state.become_shaken();                                      // it is activated all the same
        game->activate(0);
        auto& born = s.units[2];
        CHECK(born.on_table() && born.side == 0 && born.left == 5 && !born.done && s.waiting(0) == 1);
        CHECK(inside(mine(), born, mine().base) && ArmyState::gap(mine(), born) >= 1);
        // It can't seize on the round it appears. Later what it holds counts for the beast.
        born.at = {36, 24};
        mine().at = {60, 5};
        s.score_objectives();
        CHECK(s.owner[0] == -1 && mine().held == 0);
        born.arrived = false;
        s.score_objectives();
        CHECK(s.owner[0] == 0 && mine().held == 1);
        game->inflict(foe(), 2, 5);                                        // free units are worth no points
        CHECK(born.out() && theirs().destroyed == 0);
        mine().done = false;
        game->activate(0);
        CHECK(born.out());                                                 // once per game

        // Not from inside a transport or in reserve, and without room it waits.
        set(army({beast}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        mine().reserve = true;
        CHECK(!game->bring(0, false) && game->s_.units[2].unborn);
        mine().reserve = false;
        mine().at = {2, 2};
        auto& wide = theirs();
        wide.at = {7, 7};
        wide.radius = 6;
        CHECK(!game->bring(0, false) && game->s_.units[2].unborn);
        wide.at = {60, 40};
        CHECK(game->bring(0, false) && game->s_.units[2].on_table());

        // A Hero's own rule: gone when it is dead, also next to a big squad.
        const auto squad = unit(20, "Fearless", "20x CCW (A1)"), hero = unit(1, "Hero, Tough(3), Spawn(Lust Warriors [5])", "CCW (A1)");
        for (const bool dead : {false, true}) {
            std::vector<ArmyUnit> own;
            own.push_back(make_army_unit(squad, &hero));
            CHECK(own[0].brings.size() == 1 && own[0].brings[0].brought_by == 2);
            set(std::move(own), army({unit(5, "Fearless", "5x CCW (A1)")}));
            mine().at = {36, 20};
            if (dead) {
                auto& model = mine().state.models[mine().kit->parts[1].first];
                model.state = ModelState::Dead;
                model.wounds_taken = 3;
                game->s_.refresh(mine());
                CHECK(mine().alive[0] == 20 && mine().alive[1] == 0);
            }
            CHECK(game->bring(0, false) == !dead);
        }

        // A person says where, or not now. Too near or too far becomes the closest spot allowed.
        set(army({beast}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        mine().at = {36, 20};
        theirs().at = {36 + 6, 20};
        Script me;
        game->players[0] = &me;
        me.places = {std::nullopt};
        CHECK(!game->bring(0, false) && game->s_.units[2].unborn);
        me.places = {Point{70, 20}, Point{36, 47}};
        CHECK(game->bring(0, false) && me.said("no room") && me.places.empty());
        CHECK(about(game->s_.units[2].at.x, 36, 1e-6) && about(distance(mine().at, game->s_.units[2].at), mine().base + 6 - game->s_.units[2].radius, 1e-6));
    }

    // Split: a new unit when the unit is destroyed, which can have the rule itself.
    void split() {
        const auto horrors = unit(5, "Fearless, Split(Lesser Change Horrors [5])", "5x CCW (A1)");
        set(army({horrors}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        auto& s = game->s_;
        CHECK(s.units.size() == 4 && s.units[2].from == 0 && s.units[3].from == 2);
        mine().at = {36, 20};
        game->inflict(foe(), 0, 4);
        CHECK(s.units[2].unborn);
        game->inflict(foe(), 0, 1);
        CHECK(mine().out() && s.units[2].on_table() && s.units[2].arrived && !s.units[2].done && s.units[3].unborn && theirs().destroyed == 100);
        CHECK(distance(mine().at, s.units[2].at) + s.units[2].radius <= ArmyState::base_radius(1) + 6 + 1e-3);
        game->inflict(foe(), 2, 5);
        CHECK(s.units[2].out() && s.units[3].on_table() && s.units[3].left == 10 && theirs().destroyed == 100);
        game->inflict(foe(), 3, 10);
        CHECK(s.units[3].out() && s.waiting(0) == 0);

        // Not in the time a person turned it down, nor when the last model lacks the rule.
        set(army({horrors}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        Script me;
        me.places = {std::nullopt};
        game->players[0] = &me;
        game->inflict(foe(), 0, 5);
        CHECK(me.places.empty() && mine().out() && !s.units[2].on_table() && s.units[2].out());
        game->players[0] = nullptr;
        for (const bool at_once : {true, false})
            for (const bool both : {false, true}) {
                const auto hero = unit(1, both ? "Hero, Split(Lesser Change Horrors [5])" : "Hero", "CCW (A1)");
                std::vector<ArmyUnit> own;
                own.push_back(make_army_unit(horrors, &hero));
                set(std::move(own), army({unit(5, "Fearless", "5x CCW (A1)")}));
                CHECK(game->s_.units.size() == 4);                         // the same rule twice counts once
                mine().at = {36, 20};
                if (at_once) game->inflict(foe(), 0, 6);
                else { game->inflict(foe(), 0, 5); CHECK(game->s_.units[2].unborn); game->inflict(foe(), 0, 1); }
                CHECK(mine().out() && game->s_.units[2].on_table() == (at_once || both));
            }
    }

    // Whole games with new units on both sides.
    void new_units_in_games() {
        a = army({unit(1, "Tough(12), Spawn(Assault Grunts [10])", "18\" Gun (A6)", "Q4+ D3+", 300), unit(5, "Fearless, Split(Lesser Change Horrors [5])", "5x 18\" Gun (A2)", "Q4+ D4+", 200),
                  unit(10, "Fearless", "10x Claws (A2)", "Q4+ D5+", 160)});
        b = army({unit(5, "Fearless, Split(Changelings [10])", "5x 24\" Gun (A2, AP(1))", "Q4+ D4+", 200), unit(1, "Hero, Tough(3), Spawn(Spores [5])", "Blade (A4)", "Q3+ D4+", 100),
                  unit(1, "Tough(12), Flying, Ambush, Spawn(Hive Swarms [3])", "18\" Gun (A6, AP(1))", "Q4+ D3+", 300)});
        ArmyBattle battle(dice, a, b);
        int seen = 0, acted = 0, fell = 0;
        battle.watch = [&](const ArmyState& s, size_t i) {
            acted += s.units[i].from >= 0;
            for (const auto& f : s.units) {
                if (f.from < 0) continue;
                CHECK(!f.unborn || !f.on_table());
                seen += f.on_table();
                if (f.on_table() && f.kit->by_split) CHECK(s.units[size_t(f.from)].out());
            }
        };
        for (int g = 0; g < 200; ++g) {
            const auto r = battle.play();
            CHECK(r.units.size() == 6);
            f64 destroyed[2] = {0, 0}, points[2] = {0, 0};
            for (const auto& u : r.units) { destroyed[u.side] += u.destroyed; CHECK(u.held <= MAX_ROUNDS); }
            for (const auto& u : a) points[0] += u.points;
            for (const auto& u : b) points[1] += u.points;
            for (const auto& f : battle.state().units) fell += f.from >= 0 && !f.unborn && f.out();
            for (int k : {0, 1}) CHECK(r.points_lost[k] <= points[k] + 1e-6 && destroyed[k] <= r.points_lost[1 - k] + 1e-6);
        }
        CHECK(seen > 2000 && acted > 500 && fell > 100);
    }

    void aircraft() {
        const auto jet = [&](const std::string& weapons, const std::string& rules = "Aircraft, Fearless, Tough(6)") { return unit(1, rules, weapons, "Q4+ D4+", 200); };
        const auto squad = unit(10, "Fearless", "10x 24\" Gun (A1)");
        using Order = ArmyPlayer::Order;
        // Refused as a duel unit and with a joined Hero; everything else of the unit is read as usual.
        const auto plain = make_army_unit(jet("18\" Gun (A3)", "Fearless, Tough(6)")), flyer = make_army_unit(jet("18\" Gun (A3)"));
        CHECK(flyer.aircraft && !plain.aircraft && flyer.id != plain.id && flyer.points == 200 && flyer.body.has_rule(RuleId::Fearless) && flyer.body.total_wounds() == 6);
        bool refused = false;
        const auto lone = jet("18\" Gun (A3)"), hero = unit(1, "Hero, Tough(3)", "CCW (A1)");
        try { make_army_unit(lone, &hero); } catch (const std::runtime_error&) { refused = true; }
        CHECK(refused);

        // -12" range and -1 to hit, except for Unstoppable weapons.
        set(army({unit(10, "Fearless", "10x 24\" Gun (A1)")}), army({jet("18\" Gun (A3)")}));
        theirs().at = {10, 10 + 11 + mine().radius + theirs().radius};
        game->s_.units[1].left = 6;
        const auto start = game->s_.units;
        f64 near = 0;
        for (int t = 0; t < 4000; ++t) {
            game->s_.units = start;
            auto& g = theirs();
            game->attack(0, foe(), 0, [&](UnitView x, UnitView y) { return game->combat_.resolve_shooting_phased(x, y, 11, false); });
            near += 6 - g.left;
        }
        CHECK(about(near / 4000, 10 * 2 / 6. * 0.5, 0.06));                // 5+ to hit, 4+ to save
        game->s_.units = start;
        CHECK(ArmyAI::weapon_range(mine(), 0, theirs()) == 12 && game->ai_[0].best_volley(0, mine().at, true).foe[0] == int(foe()));
        theirs().at.y += 2;
        CHECK(game->ai_[0].best_volley(0, mine().at, true).foe[0] < 0);
        set(army({unit(1, "Tough(3)", "10x 24\" Gun (A1, Unstoppable)")}), army({jet("18\" Gun (A3)")}));
        theirs().at = {10, 30};
        CHECK(ArmyAI::weapon_range(mine(), 0, theirs()) == 24 && about(average_shot(), 2.5, 0.06));
        set(army({unit(1, "Tough(3)", "9\" Gun (A1), CCW (A1)")}), army({jet("18\" Gun (A3)")}));
        theirs().at = {10, 10 + 1 + mine().radius + theirs().radius};
        CHECK(ArmyAI::weapon_range(mine(), 0, theirs()) == 0 && game->ai_[0].best_volley(0, mine().at, true).foe[0] < 0);
        // It can't be charged, seize or contest.
        Way way;
        CHECK(!game->s_.charge_way(0, foe(), 0, way) && !game->s_.charge_way(foe(), 0, 0, way));
        theirs().at = {36, 24};
        game->s_.score_objectives();
        CHECK(game->s_.owner[0] == -1 && theirs().held == 0);
        mine().at = {36, 21.5};
        game->s_.score_objectives();
        CHECK(game->s_.owner[0] == 0);

        // 30" and its usual Advance, in a line over units and terrain, where it may also stop.
        set(army({jet("12\" Gun (A3)")}), army({squad, squad}));
        wall(0, 14, 72, 30, Terrain::DIFFICULT | Terrain::DANGEROUS);
        theirs(1).at = {10, 40};
        mine().at = {10, 4};
        Script me;
        game->players[0] = &me;
        me.orders = {Order{Plan::RUSH, {10, 40}}, Order{Plan::CHARGE, {}, int(foe())}, Order{Plan::ADVANCE, {10, 47}}};
        game->activate(0);
        CHECK(me.orders.empty() && me.said("only use Advance") && me.options[0].aircraft && me.options[0].reach == (std::array<f64, 3>{36, 0, 0}));
        CHECK(about(mine().at.y, 40, 1e-6) && mine().left == 6 && mine().state.moved);
        me.orders = {Order{Plan::HOLD}};                                  // stays, but as an Advance
        game->activate(0);
        CHECK(about(mine().at.y, 40, 1e-6) && !mine().state.moved);
        // Shaken: the move, nothing else, and it recovers.
        me.offered.clear();
        mine().state.become_shaken();
        me.orders = {Order{Plan::ADVANCE, {10, 24}}};
        game->activate(0);
        CHECK(about(mine().at.y, 24, 1e-6) && !mine().state.is_shaken() && me.offered.empty() && !me.options.back().can_cast && me.orders.empty());
        game->players[0] = nullptr;

        // A person can't charge it, and is told so.
        game->players[1] = &me;
        me.refused.clear();
        me.orders = {Order{Plan::CHARGE, {}, 0}, Order{Plan::HOLD}};
        game->activate(foe());
        CHECK(me.said("Aircraft can't be charged") && me.orders.empty());
        game->players[1] = nullptr;

        // Nobody is in its way, and it is in nobody's: sight, moving, charging, and standing under it.
        for (const bool flying : {true, false}) {
            const auto big = unit(1, flying ? "Aircraft, Tough(12)" : "Tough(12)", "CCW (A1)");
            set(army({squad, big}), army({squad}));
            mine(0).at = {36, 10};
            mine(1).at = {36, 16.5};
            theirs().at = {36, 23};
            CHECK(game->s_.sees(mine(0), theirs()) == flying);
            CHECK(!game->s_.view(mine(0), mine(0).at, theirs()).hidden == flying);
            CHECK(game->s_.can_move_to(mine(0), {36, 16.5}) == flying && game->s_.path_clear(mine(0), {36, 18}) == flying);
            Way to;
            CHECK(game->s_.charge_way(0, foe(), 0, to) && to.bent != flying);
            mine(1).at = theirs().at;                                     // over the target
            CHECK(!flying || game->s_.charge_way(0, foe(), 0, to));
            mine(1).at = {-100, -100};
            CHECK(game->s_.free_spot(mine(1), {36, 10}) == flying);
        }

        // The AI flies to where it can shoot, and never Holds or Charges.
        set(army({jet("12\" Gun (A6, AP(1))")}), army({squad, squad}));
        theirs(1).at = {40, 34};
        mine().at = {60, 4};
        auto plan = game->ai_[0].best_plan(0, {});
        CHECK(plan.kind == Plan::ADVANCE && !plan.way.bent && distance(mine().at, plan.to) <= 36 + 1e-6);
        CHECK(game->ai_[0].best_volley(0, plan.to, false).foe[0] >= 0);
        mine().state.become_shaken();
        plan = game->ai_[0].best_plan(0, {});
        CHECK(plan.kind == Plan::ADVANCE);
        // With nobody in reach it comes closer.
        theirs(0).at = theirs(1).at = {4, 44};
        mine().at = {70, 4};
        mine().state.status = UnitStatus::Normal;
        plan = game->ai_[0].best_plan(0, {});
        CHECK(distance(plan.to, theirs().at) < distance(mine().at, theirs().at) - 20);
        // With bombs alone it passes over an enemy.
        set(army({jet("Bombs (A3, Blast(3), Crossing Strike)")}), army({squad}));
        mine().at = {10, 14};
        const int before = theirs().left;
        int passes = 0;
        for (int t = 0; t < 5 && !theirs().out(); ++t) { mine().at = {10, 14}; game->activate(0); passes += mine().crossed; }
        CHECK(passes > 0 && theirs().left < before);
    }

    // Whole games with Aircraft on both sides, one of them a transport.
    void aircraft_in_games() {
        a = army({unit(1, "Aircraft, Fearless, Tough(9), Transport(11)", "9\" Gun (A6, AP(1)), 9\" Rockets (A1, AP(2), Deadly(3), Unstoppable)", "Q3+ D3+", 400), unit(10, "Fearless", "10x Claws (A2)", "Q4+ D5+", 160),
                  unit(10, "Fearless", "10x 24\" Gun (A1)", "Q4+ D4+", 150)});
        b = army({unit(1, "Aircraft, Tough(6), Wolfborn, Harassing", "15\" Gun (A6, AP(1)), Bombs (A1, Blast(3), Crossing Strike)", "Q4+ D3+", 250), unit(10, "Fearless", "10x 24\" Gun (A1)", "Q4+ D4+", 150),
                  unit(1, "Tough(12)", "36\" Cannon (A3, AP(2), Deadly(3)), Stomp (A4)", "Q4+ D2+", 300)});
        ArmyBattle battle(dice, a, b);
        std::ostringstream story;
        battle.trace = &story;
        int over = 0;
        battle.watch = [&](const ArmyState& s, size_t) {
            for (const auto& f : s.units) {
                if (!f.kit->aircraft || !f.on_table()) continue;
                CHECK(f.at.x >= f.base && f.at.y >= f.base && f.at.x <= Table::WIDTH - f.base && f.at.y <= Table::DEPTH - f.base);
                CHECK(!f.state.is_fatigued && !f.fought);
                over += f.at.y > 15 && f.at.y < 33;
            }
        };
        f64 lost = 0;
        for (int g = 0; g < 200; ++g) {
            battle.play();
            for (const auto& f : battle.state().units) if (f.kit->aircraft) { CHECK(f.held == 0); lost += f.out(); }
        }
        const auto told = story.str();
        for (const char* text : {"flies on, Shaken", "starts inside A0", "gets out of A0"}) CHECK(told.find(text) != told.npos);
        CHECK(over > 500 && lost > 20);
    }

    // Instinctive only forces an attack on a unit that has one.
    void instinctive() {
        const auto brutes = unit(5, "Instinctive", "5x CCW (A1)");
        set(army({unit(5, "Instinctive", "5x 18\" Gun (A1), 5x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)"), unit(1, "Tough(12)", "CCW (A1)", "Q4+ D4+", 900)}));
        theirs(0).at = {10, 26};
        theirs(1).at = {24, 25};
        const std::array<f64, 3> none{};
        CHECK(game->mind(0).must_attack(0, 0).shoot == int(foe(0)) && game->mind(0).must_attack(0, 0).charge < 0);
        CHECK(game->mind(0).best_plan(0, none).kind == Plan::HOLD);
        Script me;
        me.orders = {{Plan::ADVANCE, {36, 24}}, {Plan::CHARGE, {}, int(foe(1))}, {}};
        game->players[0] = &me;
        game->activate(0);
        CHECK(me.said("shoot the closest") && me.orders.empty() && mine().at.y == 10);
        theirs(0).at = theirs(1).at = {60, 44};                            // nobody in reach: free to move
        CHECK(!game->mind(0).must_attack(0, 0).any());
        CHECK(game->mind(0).best_plan(0, none).kind != Plan::HOLD);
        // One it could charge is closer than the one it could shoot at: that is the one.
        theirs(0).at = {10, 20};
        theirs(1).at = {26, 16};
        CHECK(game->mind(0).must_attack(0, 0).shoot == int(foe(0)));
        wall(0, 15, 14, 16, Terrain::SIGHT);
        CHECK(game->mind(0).best_volley(0, mine().at, true).foe[0] == int(foe(1)));
        CHECK(game->mind(0).must_attack(0, 0).shoot < 0 && game->mind(0).must_attack(0, 0).charge == int(foe(0)));
        // In reach of a charge only: the closest one that it can charge.
        set(army({brutes}), army({unit(5, "Fearless", "5x CCW (A1)"), unit(1, "Tough(3)", "CCW (A1)", "Q6+ D6+", 900)}));
        theirs(0).at = {10, 21};
        theirs(1).at = {20, 15};
        const auto plan = game->mind(0).best_plan(0, none);
        const int close = ArmyState::gap(mine(), theirs(0)) < ArmyState::gap(mine(), theirs(1)) ? 0 : 1;
        CHECK(plan.kind == Plan::CHARGE && plan.foe == int(foe(size_t(close))));
        wall(0, 0, 72, 48, Terrain::DIFFICULT);                            // 6" at most now
        theirs(size_t(close)).at.y += 3;
        theirs(size_t(1 - close)).at = {60, 44};
        CHECK(!game->mind(0).must_attack(0, 0).any() && game->mind(0).best_plan(0, none).kind != Plan::CHARGE);
    }

    // Re-Deployment and the choice of the edge.
    void setting_up() {
        const auto scout_less = unit(5, "Re-Deployment", "5x CCW (A1)");
        std::vector<ArmyUnit> x = army({scout_less, scout_less, scout_less}), y = army({scout_less, scout_less, scout_less});
        Table bare;
        bare.objectives = {{36, 24}};
        int first[2] = {0, 0};
        for (int t = 0; t < 40; ++t) {
            game = std::make_unique<ArmyBattle>(dice, x, y);
            game->table = &bare;
            std::vector<std::string> diary;
            Script p[2];
            for (size_t k : {0u, 1u}) {
                p[k].label = k ? "B" : "A";
                p[k].diary = &diary;
                for (int n = 0; n < 5; ++n) p[k].places.push_back(Point{8 + 12.0 * n, k ? 42.0 : 6.0});
                p[k].choices = k ? std::vector<int>{3, 4, 5, 3, 4} : std::vector<int>{0, 1, 2, 0, 1};
                game->players[k] = &p[k];
            }
            game->set_up();
            const bool b = game->first_;
            ++first[b];
            CHECK(diary == (b ? std::vector<std::string>{"B", "A", "B", "A"} : std::vector<std::string>{"A", "B", "A", "B"}));   // two each, in turn
            CHECK(mine(0).at.x == 44 && game->s_.units[4].at.x == 56 && p[0].offered.back().size() == 2);     // never the same one twice
        }
        CHECK(first[0] && first[1]);

        // Who wins the roll-off takes the edge with the objectives.
        set(army({unit(5, "Fearless", "5x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        game->s_.table.objectives = {{20, 30}, {40, 33}, {60, 24}};
        CHECK(game->ai_[0].edge_value(true) > game->ai_[0].edge_value(false));
        game->s_.table.objectives = {{20, 18}, {40, 15}, {60, 24}};
        CHECK(game->ai_[0].edge_value(true) < game->ai_[0].edge_value(false));
        game->s_.table.objectives = {{20, 24}};
        wall(20, 2, 40, 12, Terrain::SIGHT);
        CHECK(game->ai_[0].edge_value(true) < game->ai_[0].edge_value(false));
        int low[2] = {0, 0};
        for (int t = 0; t < 60; ++t) {
            game->set_up();
            const auto& s = game->s_;
            const bool high = game->ai_[0].edge_value(true) > game->ai_[0].edge_value(false);
            CHECK(s.low == (high ? !game->first_ : game->first_));
            ++low[s.low];
            for (const auto& f : s.units) CHECK(s.deploys_high(f) ? f.at.y > Table::DEPTH - Table::ZONE : f.at.y < Table::ZONE);
        }
        CHECK(low[0] && low[1]);

        // Many units want the objectives far apart, few want them close together.
        const auto apart = [&](size_t many, size_t few) {
            const auto one = unit(5, "Fearless", "5x CCW (A1)");
            x = army(Lines(many, one));
            y = army(Lines(few, one));
            game = std::make_unique<ArmyBattle>(dice, x, y);
            game->ai(1).weights.spread = 0;
            f64 sum = 0;
            for (int t = 0; t < 300; ++t) {
                game->set_up();
                const auto& o = game->s_.table.objectives;
                CHECK(o.size() >= 3 && o.size() <= 5);
                f64 all = 0;
                for (size_t i = 0; i < o.size(); ++i) for (size_t j = 0; j < i; ++j) all += distance(o[i], o[j]);
                sum += all / f64(o.size() * (o.size() - 1) / 2);
            }
            return sum / 300;
        };
        CHECK(apart(5, 1) > apart(1, 5) + 3);
    }

    // Ambush and Scout are choices, and Ambushers can wait.
    void ambush_or_not() {
        const auto hidden = unit(5, "Ambush", "5x 18\" Gun (A1)");
        a = army({hidden, unit(5, "Scout", "5x CCW (A1)")});
        b = army({unit(5, "Fearless", "5x CCW (A1)")});
        game = std::make_unique<ArmyBattle>(dice, a, b);
        game->set_up();
        CHECK(mine(0).reserve && !mine(1).reserve && mine(1).set_aside);
        game->ai(0).weights.ambush_range = 18;
        game->set_up();
        CHECK(!mine(0).reserve && mine(0).on_table());
        Script me;
        me.yes = false;
        Table bare;
        bare.objectives = {{36, 24}};
        game->table = &bare;
        game->players[0] = &me;
        me.places = {Point{10, 6}, Point{30, 20}, Point{30, 6}};
        game->set_up();
        CHECK(mine(0).on_table() && !mine(1).set_aside && me.said("outside the deployment zone"));      // no Scout: 12", not 21"
        // The AI stays away while there is nothing to gain, but comes in time to seize something.
        set(army({hidden}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        game->ai(0).weights.wait = 1e6;
        mine().reserve = true;
        for (int round : {2, 3}) {
            game->s_.round = round;
            game->start_round(0);
            CHECK(mine().reserve == (round == 2));
        }
        // A player says where, or waits.
        set(army({hidden}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        game->players[0] = &me;
        mine().reserve = true;
        me.places = {std::nullopt};
        game->start_round(0);
        CHECK(mine().reserve);
        me.places = {Point{10, 26}, Point{40, 40}};
        game->start_round(0);
        CHECK(me.said("too close to an enemy") && !mine().reserve && mine().at.x == 40 && mine().arrived);
    }

    // Into a transport with a Rush, and out again in a later round.
    void getting_in() {
        const auto squad = unit(5, "Quick Shot", "5x 24\" Gun (A9)"), big = unit(10, "Fearless", "10x CCW (A1)");
        set(army({unit(1, "Tough(6), Fast, Transport(6)", "CCW (A1)"), squad, squad, big}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        const std::array<f64, 3> none{};
        mine(0).at = {10, 10};
        mine(1).at = {10, 22};
        mine(2).at = {24, 10};
        mine(3).at = {12, 2};
        theirs().at = {10, 34};
        Way way;
        CHECK(game->s_.board_way(1, 0, none, way) && !game->s_.board_way(3, 0, none, way) && !game->s_.board_way(0, 0, none, way));
        Script me;
        ArmyPlayer::Order in{Plan::RUSH, {}};
        in.board = 0;
        me.orders = {in};
        game->players[0] = &me;
        game->activate(1);
        CHECK(me.options[0].boards == std::vector<size_t>{0});
        CHECK(mine(1).carrier == 0 && !mine(1).on_table() && theirs().left == 5 && mine(1).done);       // and no shooting
        CHECK(!game->s_.board_way(2, 0, none, way));                       // 5 of 6 places taken
        mine(1).carrier = -1;
        mine(1).at = {10, 40};
        CHECK(!game->s_.board_way(1, 0, none, way));                       // too far
        // The AI takes the lift when it is worth more than anything on foot.
        mine(1).at = {10, 22};
        CHECK(game->mind(1).best_plan(1, none).board < 0);
        game->ai(0).weights.ride = 100;
        CHECK(game->mind(1).best_plan(1, none).board == 0);
        game->s_.round = MAX_ROUNDS;
        CHECK(game->mind(1).best_plan(1, none).board < 0);
        // An enemy's transport is no use.
        CHECK(!game->s_.board_way(foe(), 0, none, way));
    }

    // Bounding: a few inches, then a Hold with everything that comes with it.
    void free_move() {
        const auto mortars = unit(5, "Bounding", "5x 24\" Mortar (A1, Indirect)");
        set(army({mortars}), army({unit(10, "Fearless", "10x CCW (A1)")}));
        theirs().at = {10, 31};
        wall(0, 15, 72, 17, Terrain::SIGHT);
        Script me;
        game->players[0] = &me;
        ArmyPlayer::Order shift{Plan::HOLD, {10, 20}};
        shift.shift = true;
        const auto start = game->s_.units;
        f64 wounds = 0;
        for (int t = 0; t < 2000; ++t) {
            game->s_.units = start;
            me.orders = {shift};
            game->activate(0);
            CHECK(mine().state.moved && mine().at.y >= 12 - 1e-9 && mine().at.y <= 14 + 1e-9);
            wounds += 10 - theirs().left;
        }
        CHECK(me.refused.empty() && about(wounds / 2000, 5 * 0.5 * 0.5, 0.08));
        CHECK(me.options[0].free >= 2 && me.options[0].free <= 4);
        // Without such a rule there is no free move; the AI uses it to get to an objective and shoot.
        set(army({mortars, unit(5, "Fearless", "5x CCW (A1)")}), army({unit(10, "Fearless", "10x CCW (A1)")}));
        game->players[0] = &me;
        me.orders = {shift, {}};
        game->activate(1);
        CHECK(me.said("no free move"));
        game->players[0] = nullptr;
        theirs().at = {30, 31};
        mine(0).at = {36, 24 - 3 - 2.5 - mine(0).radius};
        const auto plan = game->mind(0).best_plan(0, {3, 3, 3});
        CHECK(plan.kind == Plan::HOLD && distance(plan.to, mine(0).at) > 2 && ArmyState::at_objective(mine(0), plan.to, {36, 24}));
        wall(0, 0, 72, 48, Terrain::DANGEROUS);
        CHECK(average(400, [&] { game->activate(0, &plan); return f64(5 - mine(0).left); }) > 0.5);
    }

    // Spells come before the attacks: also before the move, but only once.
    void early_spells() {
        const auto mage = unit(1, "Tough(6), Caster(3)", "CCW (A1)");
        set(army({mage}), army({unit(1, "Tough(50)", "CCW (A1)", "Q4+ D4+", 3000)}));
        theirs().at = {10, 26};
        const auto start = game->s_.units;
        const Plan away{Plan::ADVANCE, {10, 2}, -1, 0, {{10, 10}, {}, {10, 2}, 8}}, closer{Plan::ADVANCE, {10, 16}, -1, 0, {{10, 10}, {}, {10, 16}, 6}};
        const auto give = [&] { mine().own[0].tokens[0] = mine().state.spell_tokens = 3; };
        give();
        CHECK(game->casts_first(0, away) && !game->casts_first(0, closer));
        Script me;
        game->players[0] = &me;
        ArmyPlayer::Order cast;
        cast.cast = true;
        f64 hurt = 0;
        for (int t = 0; t < 600; ++t) {
            game->s_.units = start;
            give();
            me.orders = {cast, {Plan::ADVANCE, {10, 2}}};
            game->activate(0);
            CHECK(mine().at.y < 5 && mine().state.spell_tokens < 3);
            hurt += 50 - theirs().left;
        }
        CHECK(me.refused.empty() && hurt / 600 > 0.5);
        CHECK(me.options[0].can_cast && !me.options[1].can_cast);
        game->s_.units = start;                                            // no tokens
        me.orders = {cast, {}};
        game->activate(0);
        CHECK(me.said("nothing to cast"));
        // The AI does the same when it would lose sight of everyone.
        game->players[0] = nullptr;
        game->s_.units = start;
        give();
        game->activate(0, &away);
        CHECK(mine().state.spell_tokens < 3);
    }

    // Inquisitorial Agent: any time in the round, once per game, a third of the units per round.
    void second_activations() {
        const auto agent = unit(5, "Inquisitorial Agent", "5x 24\" Gun (A2)");
        set(army({agent, agent, agent, agent}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        for (size_t i = 0; i < 4; ++i) mine(i).at = {8 + 14.0 * f64(i), 8};
        theirs().at = {30, 44};
        game->start_round(0);
        CHECK(game->extra_left_[0] == 2);
        Script me;
        game->players[0] = &me;
        me.choices = {0, 0, 0};
        me.orders = {{}, {}, {}};
        CHECK(game->take_turn(0) && me.offered.back() == (std::vector<size_t>{0, 1, 2, 3}));
        CHECK(game->take_turn(0) && me.offered.back() == (std::vector<size_t>{1, 2, 3, 0}));      // again, with others waiting
        CHECK(mine(0).state.extra_used && game->extra_left_[0] == 1);
        me.choices = {1};
        CHECK(game->take_turn(0) && me.offered.back() == (std::vector<size_t>{1, 2, 3}));
        for (size_t i : {2u, 3u}) mine(i).done = true;
        CHECK(!game->take_turn(0) && me.offered.back() == (std::vector<size_t>{1, 2, 3}));        // no thanks
        me.choices = {2};
        me.orders = {{}};
        CHECK(game->take_turn(0) && !game->has_move(0));                   // the second of two
        // The AI only when there is something in it, but then before its other units.
        set(army({agent, agent}), army({unit(1, "Tough(6)", "CCW (A1)", "Q4+ D6+", 400)}));
        mine(0).at = {36, 20};
        mine(1).at = {4, 4};
        theirs().at = {60, 44};
        game->start_round(0);
        mine(0).done = mine(1).done = true;
        game->s_.owner = {0};
        game->ai(0).weights.again = 0.6;
        CHECK(!game->take_turn(0) && !mine(0).state.extra_used);
        theirs().at = {40, 30};
        mine(1).done = false;
        CHECK(game->take_turn(0) && mine(0).state.extra_used && !mine(1).done);
    }

    // Everyone with tokens in reach can help or hinder a spell.
    void meddling() {
        const auto mage = unit(1, "Tough(6), Caster(3)", "CCW (A1)"), store = unit(5, "Spell Accumulator(3)", "5x CCW (A1)");
        const auto coven = unit(5, "Caster Group", "5x CCW (A1)"), hero = unit(1, "Hero, Tough(3), Caster(2)", "CCW (A1)");
        joined(coven, hero, {mage, store});
        theirs(0).at = {10, 22};
        theirs(1).at = {60, 40};
        mine().own[0].tokens[0] = 5;                                       // the group waits its turn: 2 to spare
        mine().own[1].tokens[0] = 2;
        mine().state.spell_tokens = 7;
        CHECK(game->meddling(0, 1, 0, 0) == 1 && mine().own[0].tokens[0] == 4 && mine().own[1].tokens[0] == 2 && mine().state.spell_tokens == 6);
        CHECK(game->meddling(0, 0, 0, 0) == 1 && mine().own[1].tokens[0] == 1);       // the Hero has cast already
        CHECK(game->meddling(0, 0, 0, 2) == 0);                            // 2+ is as good as it gets
        mine().own[1].tokens[0] = 0;
        CHECK(game->meddling(0, 0, 0, 0) == 0);                            // its own tokens are no help
        // Nor is an accumulator of a friend, with nobody else to spend it.
        set(army({mage, store}), army({unit(1, "Fearless", "CCW (A1)")}));
        mine(1).state.accumulator = 6;
        CHECK(game->meddling(0, 0, 0, 0) == 0);
        joined(coven, hero, {mage, store});
        theirs(0).at = {10, 22};
        theirs(1).at = {60, 40};
        // The other side: no tokens of its own, but a Spell Accumulator within 12".
        theirs(0).done = true;
        theirs(1).state.accumulator = 3;
        CHECK(game->meddling(0, 0, 0, 0) == 0);
        theirs(1).at = {22, 22};
        const auto start = game->s_.units;
        CHECK(game->meddling(0, 0, 0, 0) == -2 && theirs(1).state.accumulator == 1);
        game->s_.units = start;
        CHECK(game->meddling(0, 0, 0, -1) == -1);                          // 6+ is as bad as it gets
        game->s_.units = start;
        theirs(1).state.become_shaken();
        CHECK(game->meddling(0, 0, 0, 0) == 0);
        game->s_.units = start;
        theirs(0).at = {10, 40};                                           // over 18" from the caster
        CHECK(game->meddling(0, 0, 0, 0) == 0);
    }

    // What else a player is asked: striking back and Vanguard.
    void asking_players() {
        for (const bool yes : {false, true}) {
            set(army({unit(5, "Fearless", "5x CCW (A1)", "Q6+ D2+")}), army({unit(5, "Fearless", "5x CCW (A1)", "Q4+ D2+")}));
            Script me;
            me.yes = yes;
            game->players[1] = &me;
            theirs().at = {10, 14};
            game->fight(0, foe(), 4);
            CHECK(theirs().state.is_fatigued == yes);
        }
        set(army({unit(5, "Vanguard", "5x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        Script me;
        game->players[0] = &me;
        me.places = {Point{10, 19.5}, Point{15, 17}};
        mine().at = {10, 10};
        game->vanguard(0);
        CHECK(me.said("within 9") && mine().at.x == 15);
        me.places = {std::nullopt};
        game->vanguard(0);
        CHECK(mine().at.x == 15);
    }

    // ---- the second review ---------------------------------------------------------
    void small_moves() {
        const std::string none = "CCW (A1)";
        const auto dummy = unit(1, "Tough(30)", none, "Q4+ D2+");
        // Difficult ground: up to its edge, or 6" if that is further.
        set(army({unit(1, "Tough(3)", none)}), army({dummy}));
        theirs().at = {60, 40};
        const f64 w = mine().width;
        for (const auto& [edge, end] : {std::pair{20.0, 20 - w}, std::pair{12.0, 16.0}, std::pair{40.0, 22.0}}) {
            game->s_.table.terrain.clear();
            wall(0, edge, 30, 45, Terrain::DIFFICULT);
            const f64 y = game->s_.reach_toward(mine(), {10, 40}, 12).y;
            CHECK(y <= end + 1e-6 && y > end - 0.2);
        }
        // Speed Feat is spent only when the move needs it, a longer way round included.
        for (const auto& [length, spent] : {std::pair{11.9, false}, std::pair{12.1, true}}) {
            set(army({unit(1, "Tough(3), Speed Feat", none)}), army({dummy}));
            const Plan rush{Plan::RUSH, {10, 18}, -1, 0, {{10, 10}, {12, 14}, {10, 18}, length, true}};
            CHECK(ArmyState::feat_ready(mine()));
            game->activate(0, &rush);
            CHECK(mine().state.resources.speed_feat_used == spent && mine().at.y == 18);
        }
        for (const bool buffed : {false, true}) {
            set(army({unit(1, "Tough(3), Speed Feat", none)}), army({dummy}));
            if (buffed) mine().move_buffs = army_detail::SPEED_BUFF;
            const Plan rush{Plan::RUSH, {10, 24}, -1, 0, {{10, 10}, {}, {10, 24}, 14}};
            game->activate(0, &rush);
            CHECK(mine().state.resources.speed_feat_used == !buffed);
        }
        // A charge through difficult ground: 6" for those at the back, too.
        int striking[2];
        for (const bool slow : {false, true}) {
            set(army({unit(20, "Fearless", "20x CCW (A1)")}), army({dummy}));
            theirs().at = {10, 10 + mine().radius + theirs().radius + 5};
            if (slow) wall(0, 10 + mine().radius + 1, 30, 40, Terrain::DIFFICULT);
            Way way;
            CHECK(game->s_.charge_way(0, foe(), 0, way) && game->s_.slowed(mine(), way) == slow);
            const Plan charge{Plan::CHARGE, way.to, int(foe()), 0, way};
            const auto start = game->s_.units;
            striking[slow] = 0;
            game->watch = [&](const ArmyState& s, size_t) { striking[slow] = s.units[0].strikers; };
            game->activate(0, &charge);
            game->s_.units = start;
        }
        CHECK(striking[1] < striking[0] && striking[1] > 0);
        // Pushed away: 6", or less when there is no room for that.
        set(army({unit(1, "Tough(3)", none)}), army({unit(1, "Tough(3)", none)}));
        game->s_.table.objectives = {{69.5, 45.5}};
        theirs().at = {69.5, 45.5};
        mine().at = {69.5, 38.5};
        for (const Point p : {Point{63.5, 45.5}, Point{65.2, 41.3}}) wall(p.x - 0.1, p.y - 0.1, p.x + 0.1, p.y + 0.1, Terrain::COVER);
        game->shove(foe());
        CHECK(distance(theirs().at, {69.5, 45.5}) > 1.9);
        set(army({unit(1, "Tough(3)", none), unit(1, "Tough(24)", none), unit(1, "Tough(24)", none)}), army({unit(1, "Tough(3)", none)}));
        game->s_.table.objectives = {{1, 1}};
        theirs().at = {1, 1};                                               // hemmed in: 6" is taken, 4" is free
        mine(0).at = {1, 7.5};
        mine(1).at = {10.5, 1};
        mine(2).at = {8.2, 8.2};
        for (int k : {0, 1, 2}) CHECK(k == 0 || !game->s_.free_spot(theirs(), Point{k == 1 ? 7. : 1 + 6 * std::sqrt(0.5), k == 1 ? 1. : 1 + 6 * std::sqrt(0.5)}));
        CHECK(!game->s_.can_move_to(theirs(), {1, 7}));
        game->shove(foe());
        CHECK(distance(theirs().at, {1, 1}) > 1.9 && distance(theirs().at, {1, 1}) < 4.1);
        // Objectives can be anywhere outside the deployment zones.
        f64 low = 99, side = 99;
        for (int t = 0; t < 4000; ++t) {
            const Point p = Table::random_objective(dice);
            CHECK(p.y > Table::ZONE && p.y < Table::DEPTH - Table::ZONE);
            low = std::min(low, p.y);
            side = std::min(side, p.x);
        }
        CHECK(low < Table::ZONE + 0.5 && side < 1);
    }

    void step_back() {
        const std::string none = "CCW (A1)";
        const auto big = unit(1, "Tough(100)", none, "Q6+ D2+");
        // The charger steps back 1", over 1" from everyone else if it can.
        set(army({big, unit(1, "Tough(3)", none)}), army({big}));
        mine(0).state.is_fatigued = theirs().state.is_fatigued = true;
        theirs().at = {30, 30};
        const f64 touch = mine(0).radius + theirs().radius;
        mine(0).at = {30, 30 - touch};
        mine(1).at = {30, 30 - touch - 1 - mine(0).radius - mine(1).radius - 0.5};
        game->fight(0, foe(), 5);
        CHECK(distance(mine(0).at, theirs().at) > touch + 0.99);
        CHECK(ArmyState::gap(mine(0), mine(1)) > 1);
        // And rolls for dangerous terrain it steps through.
        set(army({big}), army({big}));
        mine().state.is_fatigued = theirs().state.is_fatigued = true;
        theirs().at = {30, 30};
        mine().at = {30, 30 - touch};
        const f64 safe = average(300, [&] { game->fight(0, foe(), 5); return 100. - mine().left; });
        wall(0, 0, 72, 28, Terrain::DANGEROUS);
        const f64 hurt = average(300, [&] { game->fight(0, foe(), 5); return 100. - mine().left; });
        CHECK(safe < 1 && hurt > 12);
    }

    void in_transports() {
        const std::string none = "CCW (A1)";
        // Only the living take room.
        set(army({unit(1, "Tough(6), Transport(6)", none), unit(10, "Fearless", "10x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        Way way;
        mine(1).at = {10, 16};
        CHECK(ArmyState::spaces(mine(1)) == 10 && !game->s_.board_way(1, 0, {}, way));
        game->inflict(foe(), 1, 4);
        CHECK(ArmyState::spaces(mine(1)) == 6 && game->s_.board_way(1, 0, {}, way));
        mine(1).carrier = 0;
        CHECK(game->s_.room_in(0) == 0);
        joined(unit(3, "Tough(3)", "3x CCW (A1)"), unit(1, "Hero, Tough(6)", none), {unit(5, "Fearless", "5x CCW (A1)")});
        CHECK(ArmyState::spaces(mine()) == 10 && ArmyState::spaces(mine()) == mine().kit->size);
        set(army({unit(1, "Hero, Tough(6)", none)}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        CHECK(ArmyState::spaces(mine()) == 1);
        // A big squad can charge out although it ends close to its transport.
        set(army({unit(1, "Tough(12), Transport(21)", none), unit(20, "Fearless", "20x CCW (A1)")}), army({unit(1, "Tough(6)", none)}));
        mine(1).carrier = 0;
        theirs().at = {10, 10 + mine(0).radius + theirs().radius + 2 * mine(1).radius - 1.5};
        CHECK(game->s_.charge_from_transport(1, foe(), way));
        CHECK(distance(way.to, mine(0).at) < mine(0).radius + mine(1).radius);
        // Reinforcement: also withdrawn when it gets Shaken by losing its transport.
        set(army({unit(1, "Tough(6), Transport(11)", none), unit(10, "Reinforcement", "10x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
        mine(1).carrier = 0;
        game->inflict(foe(), 0, 6);
        CHECK(mine(1).returning && mine(1).carrier < 0);
        // Re-Deployment works from inside a transport on the table, not from one in reserve.
        for (const bool reserve : {false, true}) {
            set(army({unit(1, "Tough(6), Transport(11)", none), unit(1, "Hero, Tough(3), Re-Deployment", none), unit(5, "Fearless", "5x CCW (A1)")}), army({unit(5, "Fearless", "5x CCW (A1)")}));
            mine(1).carrier = 0;
            mine(0).reserve = reserve;
            Script me;
            game->players[0] = &me;
            game->redeploy();
            CHECK(me.offered.size() == size_t(!reserve));
        }
    }

    void aiming() {
        const std::string none = "CCW (A1)";
        // Cover: the bases have to be inside.
        set(army({unit(1, "Tough(3)", "24\" Gun (A1)")}), army({unit(2, "Fearless", "2x CCW (A1)"), unit(1, "Tough(12)", none)}));
        const Point first = ArmyState::model_at(theirs(0), theirs(0).at, 0), second = ArmyState::model_at(theirs(0), theirs(0).at, 1);
        const f64 low = std::min(first.y, second.y), r = theirs(0).base;
        wall(0, low - r - 0.1, 20, 48, Terrain::COVER);
        CHECK(game->s_.most_in_cover(theirs(0), theirs(0).at));
        game->s_.table.terrain.clear();
        wall(0, low - 0.1, 20, 48, Terrain::COVER);
        CHECK(!game->s_.most_in_cover(theirs(0), theirs(0).at));
        CHECK(first.x != second.x || first.y != second.y);
        CHECK(game->s_.table.inside({10, 40}, Terrain::COVER) && !game->s_.table.inside({10, low}, Terrain::COVER, r));
        // Both targets are measured before the first shot: one that dies doesn't uncover the other.
        set(army({unit(1, "Tough(3)", "24\" Lance (A20, AP(4)), 24\" Gun (A40)")}), army({unit(1, "", none, "Q4+ D6+", 400), unit(1, "Tough(200)", none, "Q4+ D4+", 100)}));
        theirs(0).at = {10, 20};
        theirs(1).at = {10.5, 31};
        const auto view = game->s_.view(mine(), mine().at, theirs(1));
        if (view.near[0] > 100) {                                          // hidden behind the first one
            const auto aim = game->take_aim(0, foe(1), ~0u, false, false);
            game->s_.units[foe(0)].state.rout();
            const auto then = game->take_aim(0, foe(1), ~0u, false, false);
            CHECK(!aim.in_reach[1] && then.in_reach[1]);
        }
        // Takedown picks among the models it can reach.
        set(army({unit(1, "Tough(3)", "24\" Rifle (A1, AP(4), Takedown)", "Q2+ D4+")}), army({unit(5, "Fearless", "1x Banner Sword (A9), 4x CCW (A1)", "Q4+ D6+")}));
        const auto all = game->take_aim(0, foe(), 1, false, false);
        CHECK(!all.out_of_reach);
        const f64 edge = 10 + mine().base + 24;                            // some of them just out of range
        theirs().at = {10, edge + theirs().base};
        const auto some = game->take_aim(0, foe(), 1, false, false);
        CHECK(some.in_reach[0] == 1 && some.out_of_reach && std::popcount(some.out_of_reach) < 5);
        for (int t = 0; t < 300; ++t) {
            const auto start = game->s_.units;
            game->shoot(0, false, false);
            for (u8 m = 0; m < 5; ++m) CHECK(theirs().state.models[m].is_alive() || !(some.out_of_reach >> m & 1));
            CHECK(!theirs().state.table.out_of_reach);
            game->s_.units = start;
        }
        // A closer enemy counts as closer when bonuses put it in range.
        set(army({unit(1, "Tough(3)", "12\" Gun (A1)")}), army({unit(1, "Tough(6)", none), unit(1, "Tough(6)", none)}));
        theirs(0).at = {10, 10 + mine().base + theirs(0).base + 14};
        theirs(1).at = {10 + mine().base + theirs(1).base + 15, 10};
        CHECK(!game->take_aim(0, foe(1), 1, false, false).far);
        mine().state.range_spell = 6;
        CHECK(game->take_aim(0, foe(1), 1, false, false).far && !game->take_aim(0, foe(0), 1, false, false).far);
        // Versatile Reach and a spell's range add up.
        for (const bool aura : {false, true}) {
            set(army({unit(1, aura ? "Tough(3), Versatile Reach Aura" : "Tough(3)", "12\" Gun (A1)")}), army({unit(1, "Tough(6)", none)}));
            const int plain = ArmyAI::weapon_range(mine(), 0, theirs());
            mine().state.range_spell = 6;
            CHECK(ArmyAI::weapon_range(mine(), 0, theirs()) == plain + 6);
            theirs().at = {10, 10 + mine().base + theirs().base + plain + 5};
            CHECK(lost(300) > 0);
        }
        // Instinctive: the closest to a fraction of an inch.
        set(army({unit(1, "Tough(3), Instinctive", "24\" Gun (A3)")}), army({unit(1, "Tough(6)", none, "Q4+ D4+", 900), unit(1, "Tough(6)", none, "Q4+ D4+", 10)}));
        theirs(0).at = {10, 25.6};
        theirs(1).at = {25.4, 10};
        CHECK(ArmyState::range_to(mine(), mine().at, theirs(0)) == ArmyState::range_to(mine(), mine().at, theirs(1)));
        CHECK(game->ai_[0].best_volley(0, mine().at, true).foe[0] == int(foe(1)) && game->ai_[0].must_attack(0, 0).shoot == int(foe(1)));
        // What a Hero's aura gives the squad's weapons ends with him.
        joined(unit(5, "Fearless", "5x 24\" Gun (A2)"), unit(1, "Hero, Tough(3), Ignores Cover when Shooting Aura", none), {unit(10, "Fearless", "10x CCW (A1)")});
        CHECK((mine().table_rules().ignores_cover & 1) == 1);
        game->inflict(foe(), 0, 5);
        CHECK(mine().alive[1] == 1);
        joined(unit(5, "Fearless", "5x 24\" Gun (A2)"), unit(1, "Hero, Tough(3), Ignores Cover when Shooting Aura", none), {unit(10, "Fearless", "10x CCW (A1)")});
        game->inflict(foe(), 0, 3, static_cast<i8>(mine().part(1).first));
        CHECK(mine().alive[0] == 5 && !mine().alive[1] && !(mine().table_rules().ignores_cover & 1));
        for (const std::string aura : {"Rending in Melee Aura", "Shred when Shooting Aura", "Bane in Melee Aura"}) {
            joined(unit(5, "Fearless", "5x 24\" Gun (A2), 5x CCW (A1)"), unit(1, "Hero, Tough(3), " + aura, "Sword (A3)"), {unit(10, "Fearless", "10x CCW (A1)")});
            const RuleId id = aura[0] == 'R' ? RuleId::Rending : aura[0] == 'S' ? RuleId::Shred : RuleId::Bane;
            const auto has = [&] { const Unit& u = *mine().part(0).unit; for (u8 w = 0; w < u.weapon_count; ++w) if (u.weapons[w].count && u.weapons[w].has_rule(id)) return true; return false; };
            CHECK(has());
            game->inflict(foe(), 0, 3, static_cast<i8>(mine().part(1).first));
            CHECK(!mine().alive[1] && !has());
        }
    }

    void blow_by_blow() {
        const std::string none = "CCW (A1)";
        // Retaliate hits before the charge is answered, Deathstrike too: the charger may be gone by then.
        for (const std::string rule : {"Retaliate(6)", "Deathstrike(12)"}) {
            set(army({unit(5, "Fearless", "5x Sword (A3, AP(4))", "Q2+ D6+")}), army({unit(6, rule, "6x CCW (A1)", "Q4+ D6+")}));
            Script me;
            me.yes = false;                                                // doesn't strike back
            game->players[1] = &me;
            CHECK(average(500, [&] { game->fight(0, foe(), 5); return 5. - mine().left; }) > 3);
            set(army({unit(5, "Fearless", "5x Sword (A1, AP(4))", "Q2+ D6+")}), army({unit(6, rule, "6x CCW (A1)", "Q4+ D6+")}));
            // The charger's own death ends the melee: nobody is left to be struck.
            game->players[1] = nullptr;
            int gone = 0;
            const auto start = game->s_.units;
            for (int t = 0; t < 300; ++t) {
                game->s_.units = start;
                game->fight(0, foe(), 5);
                if (mine().out() && !theirs().out() && !theirs().state.is_fatigued) ++gone;
            }
            game->s_.units = start;
            CHECK(gone > 20);
        }
        // Retaliate answers attacks, not other Retaliate hits.
        set(army({unit(1, "Tough(200), Retaliate(3)", none, "Q6+ D6+")}), army({unit(1, "Tough(200), Retaliate(3)", none, "Q6+ D6+")}));
        CHECK(average(2000, [&] { game->fight(0, foe(), 5); return 400. - mine().left - theirs().left; }) < 4);
        // Self-Destruct: those who live go off at the end, once.
        set(army({unit(1, "Tough(100)", none, "Q6+ D6+")}), army({unit(5, "Self-Destruct(2)", "5x CCW (A1)", "Q6+ D2+")}));
        mine().state.is_fatigued = theirs().state.is_fatigued = true;
        CHECK(about(average(3000, [&] { game->fight(0, foe(), 5); CHECK(theirs().out()); return 100. - mine().left; }), 10 * 5. / 6 + 5. / 6 * 5 / 6, 0.8));
        set(army({unit(1, "Tough(100)", none, "Q6+ D6+")}), army({unit(5, "Self-Destruct(1)", "5x Sword (A6, AP(4))", "Q2+ D2+")}));
        mine().state.is_fatigued = true;
        CHECK(average(500, [&] { game->fight(0, foe(), 5); return 100. - mine().left; }) > 18);     // they strike first
        // Shaken and not willing to strike back: not Fatigued by it.
        for (const bool tired : {false, true}) {
            set(army({unit(1, "Tough(30)", none, "Q6+ D2+")}), army({unit(1, "Tough(30)", none, "Q4+ D2+")}));
            Script me;
            me.yes = false;
            game->players[1] = &me;
            theirs().state.become_shaken();
            theirs().state.is_fatigued = tired;
            game->fight(0, foe(), 5);
            CHECK(theirs().out() || theirs().state.is_fatigued == tired);
        }
        // A player may keep their Counter back.
        for (const std::string rule : {"Counter-Attack", "Fearless"}) for (const bool yes : {false, true}) {
            set(army({unit(5, "Fearless", "5x Blade (A1)", "Q6+ D2+")}), army({unit(5, rule, rule == "Fearless" ? "5x Pike (A1, Counter)" : "5x CCW (A1)", "Q4+ D2+")}));
            Script me;
            me.yes = yes;
            game->players[1] = &me;
            game->fight(0, foe(), 5);
            CHECK(theirs().out() || theirs().state.is_fatigued == yes);
        }
        // Wounds from a Dash through dangerous terrain are tested for in the same activation.
        set(army({unit(1, "Tough(30), Dash", none, "Q6+ D2+")}), army({unit(1, "Tough(6)", none)}));
        theirs().at = {60, 40};
        game->s_.table.objectives = {{10, 16.5}};
        for (int k = 0; k < 20; ++k) mine().state.apply_wound_to_model(0, 30);
        game->s_.refresh(mine());
        wall(0, 10 + mine().width + 0.2, 72, 48, Terrain::DANGEROUS);
        const Plan stay{Plan::HOLD, mine().at, -1, 0, {mine().at, {}, mine().at}};
        CHECK(average(500, [&] { game->activate(0, &stay); CHECK(!mine().wounded && mine().state.dashed); return f64(mine().state.is_shaken()); }) > 0.5);
    }

    void adding_up() {
        const std::string none = "CCW (A1)";
        const auto dummy = unit(1, "Tough(6)", none);
        const auto passes = [&] { return average(8000, [&] { return f64(game->passes_test(0)); }); };
        const auto bit = [&](RuleId id) { u64 bits = 0; for (size_t k = 0; k < single_use_rules.size(); ++k) if (single_use_rules[k].grants == id && !bits) bits = u64(1) << k; return bits; };
        // Bravery and a Bravery Buff add up.
        for (const bool brave : {false, true}) for (const bool buff : {false, true}) {
            set(army({unit(5, brave ? "Courage" : "", "5x CCW (A1)")}), army({dummy}));
            if (buff) mine().buffs = bit(RuleId::MoraleBoost);
            CHECK(about(passes(), (3 + brave + buff) / 6., 0.03));
        }
        // A Morale Debuff and a spell's -1 add up; two of one kind don't.
        for (const u8 penalty : {u8(1), u8(2), u8(3)}) {
            set(army({unit(5, "", "5x CCW (A1)")}), army({dummy}));
            mine().state.morale_penalty = penalty;
            CHECK(about(passes(), (penalty == 3 ? 1 : 2) / 6., 0.03));
        }
        // Protection Feat waits for a hit that matters.
        for (const bool big : {false, true}) {
            set(army({dummy}), army({unit(1, "Tough(30), Protection Feat", none, "Q4+ D4+")}));
            theirs().state.resources.protection_used = false;
            u32 hits = big ? 60 : 1;
            const u32 wounds = game->automatic_hits(0, foe(), hits, 0, false);
            game->inflict(0, foe(), wounds);
            theirs().state.resources.remove_spent();
            CHECK(big ? theirs().state.resources.protection_used : !theirs().state.resources.protection_used);
        }
        // Precision Debuff on the shooter protects both of its targets.
        set(army({unit(1, "Tough(3)", "24\" Gun (A40), 24\" Cannon (A40, AP(4), Deadly(6))")}), army({unit(1, "Tough(200)", none, "Q4+ D6+"), unit(1, "Tough(200)", none, "Q4+ D2+", 300)}));
        theirs(0).at = {10, 25};
        theirs(1).at = {20, 22};
        mine().marks = bit(RuleId::PrecisionDebuff);
        f64 first = 0;
        const f64 second = average(2000, [&] {
            CHECK(game->ai_[0].best_volley(0, mine().at, true).foe[1] >= 0);
            game->shoot(0, false, false);
            CHECK(!mine().marks);
            first += (200. - theirs(0).left) / 2000;
            return 200. - theirs(1).left;
        });
        CHECK(about(first, 40 * 2. / 6 * 5 / 6, 0.6) && about(second, 40 * 2. / 6 * 5 / 6 * 6, 3));
        // Defense Debuff helps the hits of a spell, once, and Guarded Buff is used up by them.
        const FactionSpellList* book = SpellRegistry::instance().get_faction_spells("Alien Hives");
        const SpellDef* bolt = nullptr;
        for (u8 k = 0; book && k < book->spell_count; ++k)
            if (const auto* s = book->get_spell(k); s->is_direct_damage() && (!bolt || s->hits > bolt->hits)) bolt = s;
        CHECK(bolt);
        f64 hurt[2];
        for (const bool marked : {false, true}) {
            set(army({unit(1, "Tough(6), Caster(3)", none)}), army({unit(1, "Tough(200)", none, "Q4+ D3+")}));
            theirs().at = {10, 20};
            hurt[marked] = average(5000, [&] {
                theirs().marks = marked ? bit(RuleId::DefenseDebuff) : 0;
                game->resolve_spell(*bolt, 0, 0, foe(), *mine().part(0).unit);
                CHECK(!theirs().marks && !theirs().state.table.weaker);
                return 200. - theirs().left;
            });
        }
        CHECK(hurt[1] > 1.15 * hurt[0]);
        theirs().buffs = bit(RuleId::Sturdy);
        theirs().state.activated = theirs().state.moved = false;
        game->resolve_spell(*bolt, 0, 0, foe(), *mine().part(0).unit);
        CHECK(!theirs().buffs);
        // Striking back doesn't use up an effect on ranges.
        for (const bool charging : {false, true}) {
            set(army({unit(1, "Tough(30)", none)}), army({unit(1, "Tough(30)", none)}));
            grant(mine(), RuleId::EnhancedDarkborn);
            grant(theirs(), RuleId::EnhancedDarkborn);
            if (charging) game->fight(0, foe(), 5);
            else game->combat_.resolve_melee_phased(UnitView(&game->attacker_unit(foe(), 0, 0), &theirs().state), UnitView(&game->defender_unit(0, int(foe())), &mine().state), false);
            CHECK(mine().state.modifiers.has_rule(RuleId::EnhancedDarkborn));
            CHECK(theirs().state.modifiers.has_rule(RuleId::EnhancedDarkborn) != charging);
        }
    }

    // What is done "before attacking" may come before the move.
    void before_moving() {
        const std::string none = "CCW (A1)";
        const auto far = unit(1, "Tough(6)", none);
        // The AI gives itself Speed Buff before it runs to the objective, with nobody better around.
        set(army({unit(1, "Tough(3), Speed Buff", none)}), army({far}));
        theirs().at = {60, 44};
        mine().at = {36, 5};
        game->s_.table.objectives = {{36, 25}};
        game->activate(0);
        CHECK(mine().at.y > 20.5 && !mine().move_buffs);
        // One Buff for each activation, before or after the move.
        set(army({unit(1, "Tough(3), Speed Buff", none), unit(5, "Fearless", "5x CCW (A1)", "Q4+ D4+", 500), unit(5, "Fearless", "5x CCW (A1)", "Q4+ D4+", 400)}), army({far}));
        mine(1).at = {18, 10};
        mine(2).at = {10, 18};
        theirs().at = {60, 44};
        game->activate(0);
        CHECK(mine(1).move_buffs && !mine(2).move_buffs && !mine(0).move_buffs);
        // A player does all of it before moving, or else after it, not twice.
        for (const auto& [early, y] : {std::pair{false, 4.}, std::pair{true, 4.}, std::pair{true, 11.}}) {
            set(army({unit(1, "Tough(3), Breath Attack, Piercing Tag(2)", none)}), army({unit(1, "Tough(100)", none, "Q4+ D6+")}));
            theirs().at = {10, 17};
            Script me;
            game->players[0] = &me;
            ArmyPlayer::Order cast;
            cast.cast = true;
            const auto start = game->s_.units;
            f64 hurt = 0;
            for (int t = 0; t < 300; ++t) {
                game->s_.units = start;
                me.orders.clear();
                if (early) me.orders.push_back(cast);
                me.orders.push_back({Plan::ADVANCE, {10, y}});
                game->activate(0);
                hurt += 100. - theirs().left;
                CHECK(me.refused.empty() && theirs().piercing_tags == 2);
            }
            CHECK(early ? about(hurt / 300, 5 / 6. * 5 / 6, 0.15) : hurt == 0);
        }
        // Into a transport: everything first.
        set(army({unit(1, "Tough(12), Transport(6)", none, "Q4+ D2+", 200), unit(1, "Hero, Tough(3), Piercing Tag(2)", none)}), army({unit(1, "Tough(100)", none, "Q4+ D6+")}));
        theirs().at = {10, 25};
        mine(1).at = {16, 10};
        Way way;
        CHECK(game->s_.board_way(1, 0, {}, way));
        const Plan board{Plan::RUSH, way.to, -1, 0, way, 0};
        game->activate(1, &board);
        CHECK(mine(1).carrier == 0 && theirs().piercing_tags == 2);
    }

    void more_questions() {
        const std::string none = "5x CCW (A1)";
        // Coordinate: anyone near who hasn't gone, Shaken or not, or nobody.
        for (const int pick : {2, -1}) {
            set(army({unit(5, "Coordinate", none), unit(5, "Fearless", none), unit(5, "Fearless", none), unit(5, "Fearless", none), unit(5, "Fearless", none)}), army({unit(5, "Fearless", none)}));
            mine(1).at = {20, 10};
            mine(2).at = {10, 20};
            mine(3).at = {60, 10};
            mine(4).at = {20, 20};
            mine(4).done = true;
            mine(2).state.become_shaken();
            Script me;
            me.choices = {pick};
            game->players[0] = &me;
            game->coordinate(0);
            CHECK(me.offered.size() == 1 && me.offered[0] == (std::vector<size_t>{1, 2}));
            CHECK(mine(2).done == (pick == 2) && mine(2).state.is_shaken() == (pick < 0) && !mine(1).done);
        }
        // Delayed Action, once each round and only while the other side has more to do.
        set(army({unit(5, "Delayed Action", none)}), army({unit(5, "Fearless", none), unit(5, "Fearless", none)}));
        Script me;
        me.delays = true;
        game->players[0] = &me;
        me.orders = {{}, {}};
        CHECK(game->take_turn(0) && mine().delayed && !mine().done && me.orders.size() == 2);
        CHECK(game->take_turn(0) && mine().done);
        mine().done = mine().delayed = false;
        mine().state.first_activation = true;
        theirs(1).done = true;
        me.orders = {{}};
        CHECK(game->take_turn(0) && !mine().delayed && mine().done);
        // Off the table again to Ambush, and back in the next round for sure.
        for (const bool yes : {false, true}) {
            set(army({unit(5, "Ambush, Ambush Re-Deployment", none)}), army({unit(5, "Fearless", none)}));
            Script who;
            who.yes = yes;
            game->players[0] = &who;
            who.orders = {{}};
            game->activate(0);
            CHECK(mine().reserve == yes);
            if (!yes) continue;
            who.places = {std::nullopt, Point{60, 6}};
            game->s_.round = 3;
            game->start_round(0);
            CHECK(who.said("has to come back") && mine().on_table() && mine().at.x == 60);
        }
        set(army({unit(5, "Ambush, Ambush Re-Deployment", none)}), army({unit(5, "Fearless", none)}));
        game->ai(0).weights.wait = 1e6;                                    // it would always rather wait
        for (const bool left : {false, true}) {
            mine().reserve = true;
            mine().state.redeployed = left;
            game->start_round(0);
            CHECK(mine().on_table() == left);
        }
        // Reinforcement: whether to take it off.
        for (const bool yes : {false, true}) {
            set(army({unit(6, "Reinforcement", "6x CCW (A1)")}), army({unit(5, "Fearless", none)}));
            Script who;
            who.yes = yes;
            game->players[0] = &who;
            mine().state.become_shaken();
            game->withdraw(0);
            CHECK(mine().returning == yes && mine().out() == yes);
        }
        // A second activation is worth it to stop being Shaken on an objective.
        const auto agent = unit(5, "Inquisitorial Agent", none);
        for (const bool holding : {false, true}) {
            set(army({agent, agent, agent}), army({unit(5, "Fearless", none)}));
            game->s_.round = MAX_ROUNDS;
            game->extra_left_ = {1, 0};
            theirs().at = {70, 46};
            for (int k : {0, 1, 2}) mine(size_t(k)).done = true;
            mine(1).at = {60, 4};
            mine(2).at = {4, 4};
            mine(0).at = holding ? Point{36, 24} : Point{36, 5};
            mine(0).state.become_shaken();
            mine(1).immobile = mine(2).immobile = true;
            const bool went = game->take_turn(0);
            CHECK((went && mine(0).state.extra_used) == holding);
        }
    }

    // Whole games between armies that use most of the special rules.
    void whole_games() {
        const Lines first = {unit(10, "Fearless, Scout", "10x 24\" Gun (A1), 10x CCW (A1)", "Q4+ D4+", 150), unit(1, "Tough(6), Fast, Transport(11)", "24\" Gun (A3)", "Q4+ D3+", 150),
            unit(10, "Furious", "10x Claws (A2)", "Q4+ D5+", 160), unit(5, "Infiltrate", "5x 12\" Gun (A2)", "Q4+ D4+", 120),
            unit(1, "Tough(18), Fear(2)", "36\" Cannon (A2, AP(4), Deadly(3)), Stomp (A6, AP(1))", "Q3+ D2+", 500), unit(3, "Tough(3), Vanguard, Bounding", "3x Blade (A3)", "Q3+ D3+", 180),
            unit(1, "Hero, Tough(6), Caster(3), Spell Conduit", "Staff (A3)", "Q3+ D3+", 200)};
        const Lines second = {unit(20, "Fearless", "20x 24\" Gun (A1), 20x CCW (A1)", "Q5+ D5+", 200), unit(10, "Hit & Run", "10x 18\" Gun (A2)", "Q4+ D4+", 200),
            unit(5, "Teleport, Delayed Action", "5x Blade (A3, AP(1))", "Q3+ D4+", 220), unit(1, "Flying, Tough(12), Crossing Attack(6)", "24\" Gun (A6)", "Q4+ D3+", 300),
            unit(5, "Ambush, Coordinate", "5x 18\" Melta (A1, AP(4), Deadly(3))", "Q4+ D4+", 200), unit(1, "Tough(12), Artillery, Immobile", "48\" Gun (A2, Blast(3), Indirect)", "Q4+ D3+", 200),
            unit(5, "Inquisitorial Agent", "5x 24\" Gun (A2)", "Q3+ D4+", 200)};
        a = army(first);
        b = army(second);
        ArmyBattle battle(dice, a, b);
        int passengers = 0, arrivals = 0, wins[3] = {0, 0, 0};
        std::vector<int> acted;
        std::vector<Fighter> before;
        int round = 0;
        battle.watch = [&](const ArmyState& s, size_t i) {
            if (round != s.round) { acted.assign(s.units.size(), 0); round = s.round; }
            ++acted[i];
            CHECK(acted[i] <= 1 + s.units[i].state.extra_used);
            CHECK(s.table.objectives.size() >= 3 && s.table.objectives.size() <= 5);
            for (size_t j = 0; j < s.units.size(); ++j) {
                const auto& f = s.units[j];
                passengers += f.carrier >= 0;
                arrivals += f.arrived;
                CHECK(f.left >= 0 && f.left <= f.kit->body.total_wounds());
                if (!f.on_table()) continue;
                CHECK(f.at.x >= 0 && f.at.y >= 0 && f.at.x <= Table::WIDTH && f.at.y <= Table::DEPTH);
                CHECK(s.round > 1 || !f.kit->body.has_rule(RuleId::Ambush));
                for (size_t k = 0; k < j; ++k)
                    if (s.units[k].on_table() && s.units[k].side != f.side) CHECK(distance(f.at, s.units[k].at) >= 0.7 * (f.radius + s.units[k].radius));
            }
        };
        for (int g = 0; g < 300; ++g) {
            round = 0;
            const auto r = battle.play();
            ++wins[r.winner() + 1];
            const auto& t = battle.state().table;
            f64 area = 0;
            int sight = 0, cover = 0, difficult = 0, dangerous = 0;
            for (size_t i = 0; i < t.terrain.size(); ++i) {
                const auto& p = t.terrain[i];
                area += (p.x1 - p.x0) * (p.y1 - p.y0);
                sight += p.has(Terrain::SIGHT);
                cover += p.has(Terrain::COVER);
                difficult += p.has(Terrain::DIFFICULT);
                dangerous += p.has(Terrain::DANGEROUS);
                for (size_t j = 0; j < i; ++j) {
                    const auto& q = t.terrain[j];
                    CHECK(std::hypot(std::max({p.x0 - q.x1, q.x0 - p.x1, 0.0}), std::max({p.y0 - q.y1, q.y0 - p.y1, 0.0})) >= 6 - 1e-9);
                }
            }
            CHECK(t.terrain.size() == 15 && sight >= 8 && cover >= 5 && difficult >= 5 && dangerous >= 2);
            CHECK(area >= 0.25 * Table::WIDTH * Table::DEPTH);
            for (size_t i = 0; i < t.objectives.size(); ++i) {
                CHECK(t.objectives[i].y > Table::ZONE && t.objectives[i].y < Table::DEPTH - Table::ZONE);
                for (size_t j = 0; j < i; ++j) CHECK(distance(t.objectives[i], t.objectives[j]) > 9);
            }
            f64 destroyed[2] = {0, 0}, points[2] = {0, 0};
            for (const auto& u : r.units) destroyed[u.side] += u.destroyed;
            for (const auto& f : battle.state().units) points[f.side] += f.points();
            for (int k : {0, 1}) CHECK(r.points_lost[k] <= points[k] + 1e-6 && destroyed[k] <= r.points_lost[1 - k] + 1e-6);
        }
        CHECK(passengers > 100 && arrivals > 100 && wins[1] > 20 && wins[2] > 20);

        // The AI has to be clearly better than walking to the nearest objective.
        int won = 0, lost = 0;
        for (const bool swap : {false, true}) {
            ArmyBattle match(dice, a, a, {swap, !swap});
            for (int g = 0; g < 200; ++g) {
                const int w = match.play().winner();
                if (w >= 0) ++(w == int(swap) ? won : lost);
            }
        }
        if (won < 2 * lost) throw std::runtime_error("the AI only won " + std::to_string(won) + " and lost " + std::to_string(lost));
    }
};

} // namespace battle

int main() {
    initialize_faction_rules();
    register_movement_rules();
    int failed = 0;
    auto run = [&](const char* name, void (ArmyScenarios::*test)()) {
        try {
            ArmyScenarios s;
            (s.*test)();
            std::cout << "ok   " << name << "\n";
        } catch (const std::exception& e) {
            std::cout << "FAIL " << name << ": " << e.what() << "\n";
            ++failed;
        }
    };
    run("cover and line of sight", &ArmyScenarios::cover_and_sight);
    run("difficult and dangerous terrain", &ArmyScenarios::terrain);
    run("joined Heroes", &ArmyScenarios::joined_hero);
    run("splitting fire", &ArmyScenarios::split_fire);
    run("several of the same weapon", &ArmyScenarios::several_weapons);
    run("objectives", &ArmyScenarios::objectives);
    run("morale", &ArmyScenarios::morale);
    run("melee", &ArmyScenarios::melee);
    run("marks and buffs", &ArmyScenarios::marks_and_buffs);
    run("transports", &ArmyScenarios::transports);
    run("Heroes and shields", &ArmyScenarios::hero_and_shields);
    run("squad and Hero as one unit", &ArmyScenarios::one_unit);
    run("own Hazardous weapons", &ArmyScenarios::own_weapons);
    run("closest target", &ArmyScenarios::closest_target);
    run("half strength", &ArmyScenarios::half_strength);
    run("movement", &ArmyScenarios::movement);
    run("rules of the squad or its Hero", &ArmyScenarios::hero_rules);
    run("squad and Hero each on their own", &ArmyScenarios::each_part);
    run("order in melee", &ArmyScenarios::order_in_melee);
    run("who won a melee", &ArmyScenarios::who_won);
    run("striking back or not", &ArmyScenarios::strike_back_or_not);
    run("recovering and withdrawing", &ArmyScenarios::recovering);
    run("bonuses to Morale", &ArmyScenarios::bonuses_to_morale);
    run("tests and debuffs", &ArmyScenarios::tests_and_debuffs);
    run("Buffs for friends", &ArmyScenarios::move_buffs);
    run("attacks on one model", &ArmyScenarios::one_model);
    run("half of the models", &ArmyScenarios::half_of_them);
    run("one type of weapon, one target", &ArmyScenarios::one_type);
    run("rules with the same effect", &ArmyScenarios::same_effect);
    run("effects of spells", &ArmyScenarios::spell_effects);
    run("Indirect Marks", &ArmyScenarios::indirect_marks);
    run("placing tokens", &ArmyScenarios::placing_tokens);
    run("screening", &ArmyScenarios::screening);
    run("model by model", &ArmyScenarios::model_by_model);
    run("room in melee", &ArmyScenarios::room_in_melee);
    run("terrain under any model", &ArmyScenarios::any_model);
    run("ways around", &ArmyScenarios::ways);
    run("being placed", &ArmyScenarios::placing);
    run("casters", &ArmyScenarios::casters);
    run("combined units", &ArmyScenarios::combined_units);
    run("Instinctive", &ArmyScenarios::instinctive);
    run("setting up", &ArmyScenarios::setting_up);
    run("Ambush or not", &ArmyScenarios::ambush_or_not);
    run("getting into a transport", &ArmyScenarios::getting_in);
    run("free moves", &ArmyScenarios::free_move);
    run("spells before the move", &ArmyScenarios::early_spells);
    run("second activations", &ArmyScenarios::second_activations);
    run("helping and hindering spells", &ArmyScenarios::meddling);
    run("small moves", &ArmyScenarios::small_moves);
    run("stepping back", &ArmyScenarios::step_back);
    run("in and out of transports", &ArmyScenarios::in_transports);
    run("aiming", &ArmyScenarios::aiming);
    run("blow by blow", &ArmyScenarios::blow_by_blow);
    run("effects that add up", &ArmyScenarios::adding_up);
    run("before moving", &ArmyScenarios::before_moving);
    run("more questions", &ArmyScenarios::more_questions);
    run("asking players", &ArmyScenarios::asking_players);
    run("reading lists", &ArmyScenarios::reading_lists);
    run("Spawn", &ArmyScenarios::spawn);
    run("Split", &ArmyScenarios::split);
    run("games with new units", &ArmyScenarios::new_units_in_games);
    run("Aircraft", &ArmyScenarios::aircraft);
    run("games with Aircraft", &ArmyScenarios::aircraft_in_games);
    run("whole games", &ArmyScenarios::whole_games);
    return failed != 0;
}
