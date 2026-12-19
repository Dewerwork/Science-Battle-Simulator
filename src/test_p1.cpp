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
    std::cout << "P1 scenarios passed\n";
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
