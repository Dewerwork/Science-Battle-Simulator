#include "simulation/sampling_simulator.hpp"
#include "export/text_match_logger.hpp"
#include "parser/unit_parser.hpp"
#include "core/faction_rules.hpp"
#include <iostream>
#include <stdexcept>

using namespace battle;

#define CHECK(expr) do { if (!(expr)) throw std::runtime_error(#expr); } while (false)

Unit fixture(std::string rules) {
    auto parsed = UnitParser::parse_string("Guard [1] Q4+ D4+ | 100pts | " +
        rules + "\nRifle (36\", A1)\n", "Alien Hives");
    CHECK(parsed.units.size() == 1);
    return parsed.units.front();
}

void paths() {
    auto a = fixture("Immobile, Tough(9)");
    auto b = fixture("Immobile, Tough(9)");
    DiceRoller dice(123);
    GameRunner runner(dice);
    CHECK(runner.run_game(a,b).rounds_played == 4);
    CHECK(runner.run_match(a,b).games_won_a == 0);
    BatchConfig config;
    config.num_threads = 1;
    config.enable_progress = false;
    config.output_file = "p0-batch.bin";
    config.checkpoint_file = "p0-checkpoint.bin";
    BatchSimulator batch(config);
    batch.simulate_all({a},{b});
    CHECK(batch.game_stats().total_games_played >= 2);
    config.output_file = "p0-sampling.bin";
    SamplingConfig sampling;
    sampling.sample_output_path = "p0-samples.bin";
    sampling.showcase_output_path = "p0-showcase.bin";
    SamplingSimulator sampled(config, sampling);
    sampled.simulate_all_with_sampling({a},{b});
    CHECK(sampled.game_stats().total_games_played == batch.game_stats().total_games_played);
}

struct Trace : TextMatchLogger {
    using TextMatchLogger::TextMatchLogger;
    std::string order;
    void on_initiative(u8, u8 roll, bool a, const char*) override {
        CHECK(roll == 0);
        order += a ? 'A' : 'B';
    }
    void on_round_end(u8 round, const GameState& s) override {
        CHECK(s.round_complete());
        if (round == 1 && s.unit_b_in_reserve) {
            CHECK(s.stats.wounds_dealt_a == 0);
            CHECK(!s.can_shoot(true) && !s.can_charge(true));
        }
    }
};

void rounds() {
    std::ostringstream log;
    Trace trace(log);
    DiceRoller dice(22);
    GameRunner runner(dice,&trace);
    auto fixed = fixture("Immobile, Tough(9)");
    auto mobile = fixture("Tough(9)");
    runner.run_match(fixed,fixed);
    CHECK(trace.order == "ABABABABABAB");
    runner.run_game(fixed,fixture("Ambush, Tough(9)"));
    GameState s;
    s.init(mobile,mobile);
    s.pos_a = -3;
    CHECK(!s.unit_a_controls_objective());
    s.update_objective_control();
    CHECK(s.unit_a_controls_objective());
    s.pos_a = -7;
    s.update_objective_control();
    CHECK(s.stats.rounds_holding_a == 2);
    s.pos_a = -2;
    s.pos_b = 2;
    s.update_objective_control();
    CHECK(s.owner == GameState::Owner::None);
    s.state_b.become_shaken();
    s.update_objective_control();
    CHECK(s.unit_a_controls_objective());
    s.state_a.become_shaken();
    s.update_objective_control();
    CHECK(s.owner == GameState::Owner::None);
    s.unit_b_in_reserve = true;
    s.update_objective_control();
    CHECK(s.unit_a_controls_objective());
    s.state_a.alive_count = 0;
    s.update_objective_control();
    CHECK(s.unit_a_controls_objective());
    s.init(mobile,mobile);
    s.pos_a = -6;
    s.pos_b = -5;
    s.unit_b_in_reserve = true;
    s.move_toward(true,0,12);
    CHECK(s.pos_a == 0 && s.moved_a);
    s.next_round();
    CHECK(!s.moved_a);
    s.unit_b_in_reserve = false;
    s.move_toward(true,-8,12);
    CHECK(s.pos_a == -4);
    s.move_toward(true,3,2);
    CHECK(s.pos_a == -2);
    auto reinforcement = fixture("Reinforcement, Tough(9)");
    s.init(reinforcement,mobile);
    s.state_a.alive_count = s.state_b.alive_count = 0;
    s.next_round();
    CHECK(!s.is_game_over());
    s.reinforce(true);
    CHECK(s.present(true) && s.returned_a);
    s.pos_a = 0;
    s.update_objective_control();
    CHECK(!s.unit_a_controls_objective());
    s.state_a.alive_count = 0;
    s.next_round();
    s.reinforce(true);
    CHECK(s.is_game_over());
    s.init(reinforcement,mobile);
    s.pos_b = -6;
    s.state_a.alive_count = 0;
    s.next_round();
    s.reinforce(true);
    CHECK(s.pos_a == 12);
    s.init(reinforcement,mobile);
    s.current_round = 4;
    s.state_a.alive_count = 0;
    s.next_round();
    s.reinforce(true);
    CHECK(!s.present(true) && s.is_game_over());
    for (bool reverse : {false,true}) {
        for (bool captured : {false,true}) {
            for (bool dead : {false,true}) {
                s.init(reverse ? mobile : fixed, reverse ? fixed : mobile);
                if (captured) (reverse ? s.pos_a : s.pos_b) = 0;
                s.update_objective_control();
                if (dead) (reverse ? s.state_a : s.state_b).alive_count = 0;
                auto expected = captured ? (reverse ? GameWinner::UnitA : GameWinner::UnitB)
                    : dead ? (reverse ? GameWinner::UnitB : GameWinner::UnitA) : GameWinner::Draw;
                CHECK(GameResult::determine(s).winner == expected);
                if (dead && !captured) {
                    (reverse ? s.state_b : s.state_a).alive_count = 0;
                    CHECK(GameResult::determine(s).winner == GameWinner::Draw);
                }
            }
        }
    }
    auto speed = [&](std::string rules, int advance, int rush, int charge) {
        auto unit = fixture(rules);
        CHECK(s.get_move_speed(unit) == advance);
        CHECK(MovementCalculator::calculate_move_distance(unit,nullptr,
            MovementContext::MoveType::RUSH) == rush);
        CHECK(s.get_charge_distance(unit) == charge);
    };
    speed("Tough(3)",6,12,12);
    speed("Slow",4,8,8);
    speed("Fast",8,16,16);
    speed("Agile",7,14,14);
    speed("Agile, Rapid Charge",7,14,18);
}
void catalog() {
    auto& registry = SpellRegistry::instance();
    registry.initialize();
    CHECK(registry.get_factions_with_spells().size() == 48);
    for (auto& name : registry.get_factions_with_spells()) {
        auto book = registry.get_faction_spells(name);
        CHECK(book && book->spell_count == 6);
        for (u8 i = 0; i < 6; ++i) {
            auto spell = book->get_spell(i);
            CHECK(spell && spell->cost == 1+i/2 && spell->range && *spell->wording);
        }
    }
    CHECK(registry.get_faction_spells("Machine Cult") == registry.get_faction_spells("Machine Cults"));
    auto hive = registry.get_faction_spells("Alien Hives")->get_spell(1);
    CHECK(hive->hits == 2 && hive->range == 18 && hive->hit_rules.ap == 1);
    auto txt = UnitParser::parse_unit("Test [5] Q4+ D4+ | 100pts | Hive Bond",
        "5x Rifle (24\", A1, AP(1)), 5x Bow (12\", A1), 3x Gun (18\", A1)");
    auto json = UnitParser::parse_json_string(R"json({"units":[{"name":"Test","size":5,
        "rules":["Hive Bond"],"weapons":[{"name":"Rifle","count":5,"range":24,"ap":1,"special":["AP(1)"]},
        {"name":"Bow","count":5,"range":12},{"name":"Gun","count":3,"range":18}]}]})json");
    CHECK(txt && json.units.size() == 1);
    for (const auto& unit : {*txt,json.units.front()}) {
        CHECK(unit.has_rule(RuleId::HiveBond) && !unit.has_rule(RuleId::MoraleBoost));
        CHECK(unit.weapon_count == 3 && unit.weapons[0].ap == 1);
        CHECK(!unit.weapons[0].has_rule(RuleId::AP));
        for (auto alive : {5,3,1}) {
            GameState s;
            s.init(unit,unit);
            s.state_a.alive_count = alive;
            DiceRoller dice(42);
            int expected = alive == 5 ? 13 : alive == 3 ? 9 : 3;
            dice.prescribe(std::vector<u8>(expected,1));
            RegistryCombatResolver resolver(get_default_registry(),dice);
            resolver.resolve_shooting_phased(s.view(true),s.view(false),6,false);
            CHECK(dice.peek_recorded_rolls().size() == size_t(expected));
        }
    }
    auto attached = UnitParser::parse_unit("Guard [3] Q4+ D4+ | 20pts | Hero","Knife (A1)");
    CHECK(attached);
    std::vector<Unit> units{fixture("Hero"), *attached, fixture("Spawn(2)"),
        fixture("Split"), fixture("unmapped token"),fixture("Reinforcement")};
    std::ostringstream log;
    filter_ranked(units,log);
    CHECK(units.size() == 2 && log.str().find("unmapped token") != std::string::npos);
    CHECK(log.str().find("excluded\t4") != std::string::npos);
    auto bad = UnitParser::parse_json_string(R"({"units":[{"name":"Bad","weapons":[{"name":"Gun","count":256}]}]})");
    CHECK(!bad.units.at(0).ranking_issue().empty());
    bool rejected = false;
    try { validate_batch(bad.units,units,"bad"); }
    catch (const std::invalid_argument&) { rejected = true; }
    CHECK(rejected);
}
int main(int argc, char**) try {
    initialize_faction_rules();
    DiceRoller dice(12);
    for (unsigned count : {7u,8u,9u}) {
        std::vector<u8> faces(count, 4);
        faces.front() = 6;
        dice.prescribe(faces);
        CHECK(dice.roll_quality_test(count,4).hits == count + (argc > 1));
        dice.prescribe(faces);
        CHECK(dice.roll_defense_test(count,4,0,0,false) == 0);
        faces.push_back(1);
        dice.prescribe(faces);
        CHECK(dice.roll_defense_test(count,4,0,0,true) == 1);
        CHECK(dice.peek_recorded_rolls() == faces);
    }
    paths();
    rounds();
    catalog();
    std::cout << "P0 checks passed\n";
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Failed: " << e.what() << '\n';
    return 1;
}
