// Build this same driver against each revision. Count C++ heap allocations
// only during warmed, single-threaded match execution.
#include "engine/game_runner.hpp"
#include "parser/unit_parser.hpp"
#include "core/faction_rules.hpp"
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <new>
static size_t calls = 0;
void* operator new(std::size_t size) {
    ++calls;
    if (auto p = std::malloc(size ? size : 1)) return p;
    throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
int main() {
    using namespace battle;
    initialize_faction_rules();
    auto a = UnitParser::parse_string("Guard [1] Q4+ D4+ | 100pts | Tough(6)\nRifle (24\", A3)\n","Alien Hives").units.at(0);
    auto b = UnitParser::parse_string("Scout [1] Q4+ D4+ | 100pts | Tough(6), Fast\nBlade (A4)\n","Alien Hives").units.at(0);
    DiceRoller dice(361);
    GameRunner runner(dice);
    runner.run_match(a,b);
    const int n = 3000;
    for(int trial=0;trial<5;++trial) {
        size_t checksum=0;
        auto start = std::chrono::steady_clock::now();
        auto baseline = calls;
        for(int i=0;i<n;++i) {
            auto m = runner.run_match(a,b);
            checksum += int(m.overall_winner) + m.total_wounds_dealt_a + m.total_wounds_dealt_b;
        }
        auto elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
        auto allocations = calls-baseline;
        std::cout << trial << "," << n/elapsed << "," << double(allocations)/n << "," << checksum << "\n";
    }
}
