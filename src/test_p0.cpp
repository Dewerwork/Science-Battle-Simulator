#include "simulation/sampling_simulator.hpp"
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
    CHECK(runner.run_match(a,b).overall_winner == GameWinner::Draw);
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
    std::cout << "P0 checks passed\n";
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Failed: " << e.what() << '\n';
    return 1;
}
