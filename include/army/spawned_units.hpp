#pragma once

// The units that Spawn and Split put on the table. An army list only has their name and size
// ("Spores [5]"), so their profiles are kept here, as in the army books v3.6.1.

#include <array>
#include <string_view>

namespace battle {

struct SpawnedUnit { std::string_view name, header, weapons; };

inline constexpr std::array<SpawnedUnit, 11> spawned_units{{
    {"Assault Grunts [10]",
     "Assault Grunts [10] Q5+ D5+ | 90pts | Hive Bond, Strider",
     "10x toxin claws (A1, Bane)"},
    {"Hive Swarms [3]",
     "Hive Swarms [3] Q5+ D6+ | 85pts | Hive Bond, Strider, Tough(3)",
     "3x toxin claws (A3, Bane)"},
    {"Massive Spores [3]",
     "Massive Spores [3] Q6+ D6+ | 120pts | No Retreat, Self-Destruct(6), Slow, Tough(3)",
     "3x strike (A3)"},
    {"Shooter Grunts [5]",
     "Shooter Grunts [5] Q5+ D5+ | 70pts | Hive Bond, Strider",
     "5x 18\" bio-ravager (A2), 5x claws (A1)"},
    {"Spores [5]",
     "Spores [5] Q6+ D6+ | 60pts | No Retreat, Self-Destruct(2), Slow",
     "5x strike (A1)"},
    {"Changelings [10]",
     "Changelings [10] Q6+ D6+ | 85pts | Changebound",
     "10x claws (A1)"},
    {"Lesser Change Horrors [5]",
     "Lesser Change Horrors [5] Q5+ D5+ | 125pts | Changebound, Split(Changelings [10])",
     "5x claws (A1)"},
    {"Lust Warriors [5]",
     "Lust Warriors [5] Q4+ D4+ | 60pts | Lustbound",
     "5x perfect sword (A1, Obliterate)"},
    {"Infected Zombies [10]",
     "Infected Zombies [10] Q5+ D6+ | 115pts | Fearless, Infected, Regeneration, Slow",
     "10x infected claws (A1, Bane)"},
    {"Mine-Drones [5]",
     "Mine-Drones [5] Q6+ D6+ | 60pts | No Retreat, Self-Destruct(2), Slow",
     "5x strike (A1)"},
    {"Bot Swarms [3]",
     "Bot Swarms [3] Q5+ D6+ | 125pts | Self-Repair, Strider, Tough(3)",
     "3x bot claws (A3, Rending)"},
}};

inline const SpawnedUnit* find_spawned_unit(std::string_view name) {
    for (const auto& u : spawned_units) if (u.name == name) return &u;
    return nullptr;
}

} // namespace battle
