#include "engine/game_runner.hpp"
#include "parser/unit_parser.hpp"
#include "core/faction_rules.hpp"
#include <iostream>
#include <stdexcept>
using namespace battle;
#define CHECK(x) do { if (!(x)) throw std::runtime_error(std::string(__func__) + ": " #x); } while(false)

static Unit make_unit(std::string rules = "Tough(9)") {
    auto parsed = UnitParser::parse_string("Guard [1] Q4+ D4+ | 100pts | " +
        rules + "\nRifle (24\", A1)\n", "Alien Hives");
    CHECK(parsed.units.size() == 1);
    return parsed.units.front();
}

namespace battle {
struct P1Scenarios {
    DiceRoller dice{21};
    GameRunner game{dice};
    GameState& state = game.state_;
    Unit a = make_unit(), b = make_unit();

    void movement() {
        state.init(a,b);
        state.pos_a = -2;
        state.pos_b = 0;
        CHECK(!state.cross(true,3));
        a.add_rule(RuleId::Flying);
        CHECK(!state.cross(true,2));
        CHECK(state.cross(true,3));
        CHECK(state.pos_a == 1 && state.distance_between() == 1);
        game.execute_charge(true);
        CHECK(state.pos_a == 1 && !state.state_b.is_fatigued);
        state.state_b.activated = true;
        game.execute_charge(true);
        CHECK(state.state_b.is_fatigued);
        a.add_rule(RuleId::HitAndRunFighter);
        game.escape(true,false);
        CHECK(state.pos_a == 1);
        game.escape(true,true);
        game.escape(true,true);
        CHECK(state.pos_a == 4);
        a = make_unit("Infiltrate");
        state.init(a,b);
        DeploymentProcessor::apply_deployment(state,a,b);
        state.current_round = 2;
        state.pos_b = 0;
        game.deploy_ambush_units();
        CHECK(state.distance_between() == 4 && !state.eligible(true));
        a = make_unit("Rapid Ambush");
        b = make_unit("Repel Ambushers");
        state.init(a,b);
        DeploymentProcessor::apply_deployment(state,a,b);
        state.current_round = 1;
        game.deploy_ambush_units();
        CHECK(state.present(true) && state.distance_between() == 13);
    }

    void combat() {
        auto volley = [&](std::string rules, RuleId weapon, std::vector<u8> faces,
                          std::string defense="Tough(9)", bool moved=false, int wounds=0) {
            a = make_unit(rules);
            b = make_unit(defense);
            if (weapon != RuleId::None) a.weapons[0].add_rule(weapon);
            state.init(a,b);
            state.state_b.activated = state.state_b.moved = moved;
            state.state_b.models[0].wounds_taken = wounds;
            dice.prescribe(faces);
            return game.combat_.resolve_shooting_phased(state.view(true),state.view(false),12,false).wounds_dealt;
        };
        for (auto rule : {"Bloodborn","Predator","Predator Shooter"}) {
            CHECK(volley(rule,RuleId::None,{6,1,1}) == 1);
            CHECK(volley(rule,RuleId::None,{6,6,1,1}) == 2);
        }
        CHECK(volley("Enhanced Bloodborn",RuleId::None,{5,1}) == 1);
        CHECK(volley("Bloodborn, Enhanced Bloodborn",RuleId::None,{5,5,1,1}) == 2);
        CHECK(volley("Bloodborn, Enhanced Bloodborn",RuleId::None,{6,6,1,1}) == 2);
        CHECK(volley("Targeting Visor",RuleId::None,{3}) == 0);
        CHECK(volley("Targeting Visor",RuleId::None,{6,1,1}) == 2);
        CHECK(volley("Watchborn",RuleId::None,{3,1}) == 1);
        CHECK(volley("Havocbound",RuleId::None,{4,4}) == 1);
        CHECK(volley("Tough(3)",RuleId::None,{4},"Changebound") == 0);
        CHECK(volley("Tough(3)",RuleId::None,{4,1},"Changebound",true) == 1);
        CHECK(volley("Tough(3)",RuleId::None,{4,3},"Sturdy") == 0);
        CHECK(volley("Tough(3)",RuleId::None,{4,3},"Sturdy",true) == 1);
        for (u8 face : {4,5,6}) CHECK(volley("Tough(3)",RuleId::Fragment,{4,face,1}) == 1);
        CHECK(volley("Tough(3)",RuleId::Decimate,{4,6,1}) == 1);
        CHECK(volley("Tough(3)",RuleId::Decimate,{4,6},"Tough(8)",false,4) == 0);
        CHECK(volley("Tough(3)",RuleId::Disintegrate,{4,5},"Tough(3), Regeneration") == 1);
        CHECK(volley("Tough(3)",RuleId::Disintegrate,{4,4},"Tough(2)") == 0);
        a = make_unit("Takedown Strike(1)");
        b = make_unit();
        b.models[1] = b.models[0];
        b.model_count = 2;
        b.models[1].tough = 5;
        b.models[1].is_hero = true;
        state.init(a,b);
        CHECK(game.combat_.select_model(state.view(false),false) == 0);
        CHECK(game.combat_.select_model(state.view(false),true) == 1);
        dice.prescribe({2,1});
        for(int i=0;i<2;i++) CHECK(game.combat_.resolve_melee_phased(state.view(true),state.view(false),true).wounds_dealt == (i?0:3));
        CHECK(state.view(false).model_wounds_taken(1) == 3);
        a.weapons[0].add_rule(RuleId::Sniper);
        a.weapons[0].add_rule(RuleId::Blast,3);
        dice.prescribe({4,1});
        CHECK(game.combat_.resolve_shooting_phased(state.view(true),state.view(false),12,false).wounds_dealt == 1);
        CHECK(state.view(false).model_wounds_taken(0) == 1);
        a = make_unit("Flying, Crossing Attack(1)");
        a.weapons[0].add_rule(RuleId::CrossingStrike);
        state.init(a,b);
        state.pos_a = -1;
        state.pos_b = 0;
        dice.prescribe({6,4,1});
        game.travel(true,2);
        CHECK(state.pos_a == 1 && state.view(false).total_wounds_remaining() == 12);
        CHECK(!game.combat_.resolve_shooting_phased(state.view(true),state.view(false),1,true).wounds_dealt);
    }

    void decisions() {
        a = make_unit();
        b = make_unit("Darkborn");
        state.init(a,b);
        CHECK(state.get_effective_shooting_range(a) == 20 && state.get_charge_distance(a) == 10);
        b.add_rule(RuleId::Shadowborn);
        CHECK(GameState::adjusted_range(8,false,a,b,state.state_b) == 6);
        state.state_b.activated = state.state_b.moved = true;
        CHECK(state.get_effective_shooting_range(a) == 24);
        a.add_rule(RuleId::Highborn);
        CHECK(state.get_effective_shooting_range(a) == 28 && state.get_charge_distance(a) == 14);
        a = make_unit("Lustbound");
        CHECK(state.get_move_speed(a) == 7 && state.get_charge_distance(a) == 14);
        a = make_unit("Cumbersome");
        CHECK(!state.can_charge(true) && RuleAwareAI::decide_action(state,true) == ActionType::Hold);
        a = make_unit("Instinctive");
        CHECK(RuleAwareAI::decide_action(state,true) == ActionType::Hold);
        a.weapons[0].attacks = 5;
        a.weapons[1] = Weapon("Knife",4,0,0);
        a.weapon_count = 2;
        a.compute_ai_type();
        CHECK(a.ai_type == AIType::Hybrid && a.shooting_damage == 1.25);
        a.weapons[1].attacks = 3;
        a.compute_ai_type();
        CHECK(a.ai_type == AIType::Shooting);
        a.weapons[1].add_rule(RuleId::Deadly,3);
        a.compute_ai_type();
        CHECK(a.charging_damage == 1.5);
        a.weapons[1].attacks = 10;
        game.run_match(a,b);
        CHECK(a.charging_damage == 1.5);
    }
};
}

int main() try {
    initialize_faction_rules();
    P1Scenarios scenarios;
    scenarios.movement();
    scenarios.decisions();
    scenarios.combat();
    std::cout << "P1 scenarios passed\n";
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
