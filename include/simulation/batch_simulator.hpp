#pragma once
#include "core/ruleset.hpp"

#include "core/types.hpp"
#include "core/unit.hpp"
#include "engine/dice.hpp"
#include "engine/game_runner.hpp"
#include "simulation/thread_pool.hpp"
#include <vector>
#include <atomic>
#include <chrono>
#include <iostream>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <functional>
#include <cstring>
#include <unordered_map>

namespace battle {

// ==============================================================================
// Batch Configuration
// ==============================================================================

// Format options for result storage
enum class ResultFormat : u8 {
    Compact = 1,          // 8 bytes - basic win/loss only
    Extended = 2,         // 24 bytes - full game stats
    CompactExtended = 3,  // 16 bytes - compressed game stats (33% smaller than Extended)
    Aggregated = 4        // ~256 bytes per unit - comprehensive per-unit statistics
};

// Number of mutex shards for aggregated results (avoids O(n) mutex allocation)
// Using 65536 shards (~2.5MB) provides excellent parallelism for high core counts
static constexpr size_t AGGREGATED_MUTEX_SHARDS = 65536;

struct BatchConfig {
    u32 batch_size = 10000;          // Matchups per batch
    u32 checkpoint_interval = 1000000; // Save progress every N matchups
    u32 num_threads = 0;             // Number of threads (0 = auto-detect)
    u32 matches_per_matchup = 1;     // Times each ordered pairing is played (best of 3 each)
    bool enable_progress = true;
    ResultFormat format = ResultFormat::Compact;  // Output format
    std::string output_file = "results.bin";
    std::string checkpoint_file = "checkpoint.bin";

    // Convenience helpers for backwards compatibility
    bool is_extended() const { return format == ResultFormat::Extended; }
    bool is_compact_extended() const { return format == ResultFormat::CompactExtended; }
    bool has_extended_data() const { return format != ResultFormat::Compact; }

    // Returns size based on format (hardcoded to avoid forward declaration issues)
    // Note: Aggregated format size is per-unit, not per-matchup
    size_t result_size() const {
        switch (format) {
            case ResultFormat::Compact: return 8;   // sizeof(CompactMatchResult)
            case ResultFormat::Extended: return 24; // sizeof(ExtendedMatchResult)
            case ResultFormat::CompactExtended: return 16; // sizeof(CompactExtendedMatchResult)
            case ResultFormat::Aggregated: return 128; // sizeof(AggregatedUnitResult)
        }
        return 8;
    }

    bool is_aggregated() const { return format == ResultFormat::Aggregated; }

    // Never 0, so a zeroed config still plays every pairing once
    u64 repeats() const { return matches_per_matchup ? matches_per_matchup : 1; }
};

// ==============================================================================
// Checkpoint Data
// ==============================================================================

struct CheckpointData {
    u64 completed = 0;
    u64 total = 0;
    u32 units_a_count = 0;
    u32 units_b_count = 0;
    u64 fingerprint = 0;    // of the units and the result format, see run_fingerprint
    bool valid = false;
    bool finished = false;  // this very run is already complete
};

// A resumed run must continue with the same units in the same order and the same
// record format; the number of units alone doesn't show that.
inline u64 run_fingerprint(const std::vector<Unit>& units_a, const std::vector<Unit>& units_b,
                           ResultFormat format) {
    u64 h = 0xcbf29ce484222325ULL;
    auto add = [&](u64 v) { for (int i = 0; i < 8; ++i) { h ^= (v >> (8 * i)) & 0xFF; h *= 0x100000001b3ULL; } };
    auto text = [&](std::string_view s) {
        add(s.size());
        for (char c : s) { h ^= static_cast<unsigned char>(c); h *= 0x100000001b3ULL; }
    };
    auto rules = [&](const auto& owner) {
        add(owner.rule_count);
        for (size_t i = 0; i < owner.rule_count; ++i) {
            add(static_cast<u64>(owner.rules[i].id));
            add(owner.rules[i].value);
        }
    };
    add(static_cast<u64>(format));
    for (auto list : {&units_a, &units_b}) {
        add(list->size());
        for (const Unit& u : *list) {
            add(u.unit_id);
            text(u.name.view());
            text(u.faction.view());
            add(u.points_cost); add(u.quality); add(u.defense); add(u.model_count); add(u.total_wounds());
            add(u.shield_count); add(u.shield_defense);
            for (size_t i = 0; i < u.model_count; ++i) { add(u.models[i].tough); add(u.models[i].is_hero); }
            for (size_t i = 0; i < u.carried.size(); ++i) {      // the first three always, as in older files
                const auto& c = u.carried[i];
                if (i < 3 || c.models) { add(static_cast<u64>(c.rule)); add(c.models); }
            }
            for (size_t i = 0; i < u.single_use_count; ++i) add(u.single_use[i]);
            rules(u);
            add(u.weapon_count);
            for (size_t i = 0; i < u.weapon_count; ++i) {
                const auto& w = u.weapons[i];
                add(w.count); add(w.range); add(w.attacks); add(w.ap);
                rules(w);
            }
        }
    }
    return h;
}

// ==============================================================================
// Compact Result for Storage (8 bytes)
// ==============================================================================

struct CompactMatchResult {
    u32 unit_a_id;        // Unit A ID
    u32 unit_b_id : 20;   // Unit B ID (20 bits for up to 1M units)
    u32 winner : 2;       // 0=A, 1=B, 2=Draw
    u32 games_a : 2;      // Games won by A (0-2)
    u32 games_b : 2;      // Games won by B (0-2)
    u32 padding : 6;      // Reserved

    CompactMatchResult() : unit_a_id(0), unit_b_id(0), winner(2),
                          games_a(0), games_b(0), padding(0) {}

    static CompactMatchResult from_match(const MatchResult& r) {
        CompactMatchResult c;
        c.unit_a_id = r.unit_a_id;
        c.unit_b_id = r.unit_b_id & 0xFFFFF;
        c.winner = static_cast<u32>(r.overall_winner);
        c.games_a = r.games_won_a;
        c.games_b = r.games_won_b;
        return c;
    }
};

static_assert(sizeof(CompactMatchResult) == 8, "CompactMatchResult must be 8 bytes");

// ==============================================================================
// Extended Result for Full Game Statistics (24 bytes)
// Stores detailed per-matchup game statistics for analysis
// ==============================================================================

struct ExtendedMatchResult {
    u32 unit_a_id;        // Unit A ID
    u32 unit_b_id;        // Unit B ID (full 32-bit for compatibility)

    // Match outcome
    u8 winner;            // 0=A, 1=B, 2=Draw
    u8 games_a;           // Games won by A (0-3)
    u8 games_b;           // Games won by B (0-3)
    u8 total_rounds;      // Total rounds played across all games

    // Combat statistics (accumulated across all games in match)
    u16 wounds_dealt_a;   // Total wounds dealt by unit A
    u16 wounds_dealt_b;   // Total wounds dealt by unit B
    u8 models_killed_a;   // Total models killed by unit A
    u8 models_killed_b;   // Total models killed by unit B

    // Objective control
    u8 rounds_holding_a;  // Rounds unit A held objective
    u8 rounds_holding_b;  // Rounds unit B held objective

    // Game ending flags (packed)
    u8 endings;           // Bits: [0-2]=game1, [3-5]=game2, [6-7]=game3 low bits
                          // Per game: 0=objective, 1=destruction_a, 2=destruction_b, 3=rout_a, 4=rout_b
    u8 endings_high;      // Bits: [0]=game3 high bit, [1-7]=reserved

    ExtendedMatchResult() : unit_a_id(0), unit_b_id(0), winner(2), games_a(0), games_b(0),
                           total_rounds(0), wounds_dealt_a(0), wounds_dealt_b(0),
                           models_killed_a(0), models_killed_b(0), rounds_holding_a(0),
                           rounds_holding_b(0), endings(0), endings_high(0) {}

    static ExtendedMatchResult from_match(const MatchResult& r) {
        ExtendedMatchResult e;
        e.unit_a_id = r.unit_a_id;
        e.unit_b_id = r.unit_b_id;
        e.winner = static_cast<u8>(r.overall_winner);
        e.games_a = r.games_won_a;
        e.games_b = r.games_won_b;
        e.wounds_dealt_a = static_cast<u16>(std::min(r.total_wounds_dealt_a, 65535u));
        e.wounds_dealt_b = static_cast<u16>(std::min(r.total_wounds_dealt_b, 65535u));
        e.models_killed_a = static_cast<u8>(std::min(static_cast<u16>(r.total_models_killed_a), static_cast<u16>(255)));
        e.models_killed_b = static_cast<u8>(std::min(static_cast<u16>(r.total_models_killed_b), static_cast<u16>(255)));
        e.rounds_holding_a = r.total_rounds_holding_a;
        e.rounds_holding_b = r.total_rounds_holding_b;
        e.total_rounds = r.rounds_played;
        for (u8 g = 0; g < 3 && g < r.games_played; ++g)
            e.set_game_ending(g, static_cast<GameEnding>(r.game_endings[g]));
        return e;
    }

    // Convert to compact format for backwards compatibility
    CompactMatchResult to_compact() const {
        CompactMatchResult c;
        c.unit_a_id = unit_a_id;
        c.unit_b_id = unit_b_id & 0xFFFFF;
        c.winner = winner;
        c.games_a = games_a;
        c.games_b = games_b;
        return c;
    }

    // Game ending type enum
    enum class GameEnding : u8 {
        Objective = 0,
        DestructionA = 1,  // Unit A destroyed
        DestructionB = 2,  // Unit B destroyed
        RoutA = 3,         // Unit A routed
        RoutB = 4,         // Unit B routed
        Draw = 5
    };

    void set_game_ending(u8 game_index, GameEnding ending) {
        u8 val = static_cast<u8>(ending);
        if (game_index == 0) {
            endings = (endings & 0xF8) | (val & 0x07);
        } else if (game_index == 1) {
            endings = (endings & 0xC7) | ((val & 0x07) << 3);
        } else if (game_index == 2) {
            endings = (endings & 0x3F) | ((val & 0x03) << 6);
            endings_high = (endings_high & 0xFE) | ((val >> 2) & 0x01);
        }
    }

    GameEnding get_game_ending(u8 game_index) const {
        u8 val = 0;
        if (game_index == 0) {
            val = endings & 0x07;
        } else if (game_index == 1) {
            val = (endings >> 3) & 0x07;
        } else if (game_index == 2) {
            val = ((endings >> 6) & 0x03) | ((endings_high & 0x01) << 2);
        }
        return static_cast<GameEnding>(val);
    }
};

static_assert(sizeof(ExtendedMatchResult) == 24, "ExtendedMatchResult must be 24 bytes");

// ==============================================================================
// Compact Extended Result (16 bytes) - 33% smaller than ExtendedMatchResult
// Same figures, without how each game ended
// ==============================================================================

#pragma pack(push, 1)
struct CompactExtendedMatchResult {
    u32 unit_a_id;           // Unit A ID (full 32-bit)
    u32 unit_b_id;           // Unit B ID (full 32-bit)

    // Packed outcome byte:
    // bits 0-1: winner (0=A, 1=B, 2=Draw)
    // bits 2-3: games_a (0-3)
    // bits 4-5: games_b (0-3)
    // bits 6-7: reserved
    u8 outcome;

    u8 total_rounds;         // Total rounds played (0-12 for best-of-3)

    // Wounds / 4. The remainder, and anything above 255 * 4, is in wounds_extra.
    u8 wounds_a_scaled;
    u8 wounds_b_scaled;

    u8 models_killed_a;      // Models killed by A (0-255)
    u8 models_killed_b;      // Models killed by B (0-255)

    // Packed objective holding:
    // bits 0-3: rounds_holding_a (0-15, max actual is 12)
    // bits 4-7: rounds_holding_b (0-15)
    u8 holding;

    // Completes the wounds to 12 bits a side, so they are exact up to 4095.
    // bits 0-1: A modulo 4, bits 2-3: A / 1024, bits 4-7: the same for B.
    // Files written before this existed have 0 here: wounds rounded down to multiples of 4.
    u8 wounds_extra;

    CompactExtendedMatchResult() : unit_a_id(0), unit_b_id(0), outcome(2),
                                   total_rounds(0), wounds_a_scaled(0), wounds_b_scaled(0),
                                   models_killed_a(0), models_killed_b(0), holding(0), wounds_extra(0) {}

    // Create from full MatchResult
    static CompactExtendedMatchResult from_match(const MatchResult& r) {
        CompactExtendedMatchResult c;
        c.unit_a_id = r.unit_a_id;
        c.unit_b_id = r.unit_b_id;

        // Pack outcome: winner(2) | games_a(2) | games_b(2) | reserved(2)
        c.outcome = (static_cast<u8>(r.overall_winner) & 0x03) |
                    ((r.games_won_a & 0x03) << 2) |
                    ((r.games_won_b & 0x03) << 4);

        c.total_rounds = r.rounds_played;
        c.set_wounds(r.total_wounds_dealt_a, r.total_wounds_dealt_b);

        c.models_killed_a = static_cast<u8>(std::min(static_cast<u16>(r.total_models_killed_a), static_cast<u16>(255)));
        c.models_killed_b = static_cast<u8>(std::min(static_cast<u16>(r.total_models_killed_b), static_cast<u16>(255)));

        // Pack holding: a(4) | b(4)
        c.holding = (r.total_rounds_holding_a & 0x0F) |
                    ((r.total_rounds_holding_b & 0x0F) << 4);

        return c;
    }

    // Create from ExtendedMatchResult (for conversion)
    static CompactExtendedMatchResult from_extended(const ExtendedMatchResult& e) {
        CompactExtendedMatchResult c;
        c.unit_a_id = e.unit_a_id;
        c.unit_b_id = e.unit_b_id;
        c.outcome = (e.winner & 0x03) |
                    ((e.games_a & 0x03) << 2) |
                    ((e.games_b & 0x03) << 4);
        c.total_rounds = e.total_rounds;
        c.set_wounds(e.wounds_dealt_a, e.wounds_dealt_b);
        c.models_killed_a = e.models_killed_a;
        c.models_killed_b = e.models_killed_b;
        c.holding = (e.rounds_holding_a & 0x0F) | ((e.rounds_holding_b & 0x0F) << 4);
        return c;
    }

    // Accessors for packed fields
    u8 winner() const { return outcome & 0x03; }
    u8 games_a() const { return (outcome >> 2) & 0x03; }
    u8 games_b() const { return (outcome >> 4) & 0x03; }
    u8 rounds_holding_a() const { return holding & 0x0F; }
    u8 rounds_holding_b() const { return (holding >> 4) & 0x0F; }

    void set_wounds(u32 a, u32 b) {
        a = std::min(a, 4095u);
        b = std::min(b, 4095u);
        wounds_a_scaled = static_cast<u8>(a / 4);
        wounds_b_scaled = static_cast<u8>(b / 4);
        wounds_extra = static_cast<u8>((a & 3) | (a >> 10) << 2 | (b & 3) << 4 | (b >> 10) << 6);
    }
    u16 wounds_dealt_a() const { return wounds(wounds_a_scaled, wounds_extra); }
    u16 wounds_dealt_b() const { return wounds(wounds_b_scaled, wounds_extra >> 4); }
    static u16 wounds(u32 scaled, u32 extra) {
        return static_cast<u16>(((extra >> 2) & 3) * 1024 + scaled * 4 + (extra & 3));
    }

    // Convert to compact format for backwards compatibility
    CompactMatchResult to_compact() const {
        CompactMatchResult c;
        c.unit_a_id = unit_a_id;
        c.unit_b_id = unit_b_id & 0xFFFFF;
        c.winner = winner();
        c.games_a = games_a();
        c.games_b = games_b();
        return c;
    }

    // Convert to full extended format (how each game ended is not stored)
    ExtendedMatchResult to_extended() const {
        ExtendedMatchResult e;
        e.unit_a_id = unit_a_id;
        e.unit_b_id = unit_b_id;
        e.winner = winner();
        e.games_a = games_a();
        e.games_b = games_b();
        e.total_rounds = total_rounds;
        e.wounds_dealt_a = wounds_dealt_a();
        e.wounds_dealt_b = wounds_dealt_b();
        e.models_killed_a = models_killed_a;
        e.models_killed_b = models_killed_b;
        e.rounds_holding_a = rounds_holding_a();
        e.rounds_holding_b = rounds_holding_b();
        e.endings = 0;
        e.endings_high = 0;
        return e;
    }
};
#pragma pack(pop)

static_assert(sizeof(CompactExtendedMatchResult) == 16, "CompactExtendedMatchResult must be 16 bytes");

// ==============================================================================
// Aggregated Unit Result (128 bytes) - Comprehensive per-unit statistics
// Stores aggregated stats from all matchups for a single unit
// This format trades per-matchup detail for massive file size reduction:
// 125,000 units * 128 bytes = 16 MB (fits in L3 cache)
// ==============================================================================

struct AggregatedUnitResult {
    // === Unit Identification (8 bytes) ===
    u32 unit_id;                    // Unit index in the units array
    u16 points_cost;                // Unit's point cost (for reference)
    u16 seats;                      // 2 = matches of both seats are counted; 0 in files
                                    // written when only the first seat was

    // === Overall Win/Loss Statistics (24 bytes) ===
    u32 total_matchups;             // Total matchups this unit participated in
    u32 wins;                       // Matchups won (best-of-3 wins)
    u32 losses;                     // Matchups lost
    u32 draws;                      // Matchups drawn
    u32 games_won;                  // Individual games won across all matchups
    u32 games_lost;                 // Individual games lost across all matchups

    // === Combat Statistics - Totals (24 bytes) ===
    u64 total_wounds_dealt;         // Total wounds inflicted across all matchups
    u64 total_wounds_received;      // Total wounds taken across all matchups
    u32 total_models_killed;        // Total enemy models killed
    u32 total_models_lost;          // Total own models lost

    // === Objective Control Statistics (8 bytes) ===
    u32 total_objective_rounds;     // Total rounds holding objectives
    u16 matchups_with_objective;    // Matchups where objectives were contested
    u16 matchups_won_by_objective;  // Matchups decided by objective control

    // === Performance by Opponent Cost Bracket (24 bytes) ===
    // Win rate against opponents in different point cost ranges
    // Brackets: 0-99, 100-199, 200-299, 300-399, 400-499, 500+
    struct CostBracketStats {
        u16 matchups;               // Matchups in this bracket
        u16 wins;                   // Wins in this bracket
    };
    CostBracketStats cost_brackets[6];  // 4 bytes * 6 = 24 bytes

    // === Underdog/Overdog Stats (8 bytes) ===
    u16 underdog_wins;              // Wins vs higher cost opponents
    u16 underdog_matchups;          // Matchups vs higher cost opponents
    u16 overdog_wins;               // Wins vs lower cost opponents
    u16 overdog_matchups;           // Matchups vs lower cost opponents

    // === Faction Performance (16 bytes) ===
    // Store win stats against top 2 factions (identified by hash)
    struct FactionStats {
        u16 faction_hash;           // CRC16 of faction name (0 = empty slot)
        u16 matchups;               // Matchups against this faction
        u16 wins;                   // Wins against this faction
        u16 reserved;
    };
    FactionStats faction_stats[2];  // 8 bytes * 2 = 16 bytes

    // === Reserved (16 bytes) ===
    u8 reserved_future[16];

    // === Constructors and Methods ===
    AggregatedUnitResult() { std::memset(this, 0, sizeof(*this)); }

    // Accessors for display
    f64 win_rate() const {
        return total_matchups > 0 ? 100.0 * wins / total_matchups : 0.0;
    }

    f64 avg_wounds_dealt() const {
        return total_matchups > 0 ? static_cast<f64>(total_wounds_dealt) / total_matchups : 0.0;
    }
    f64 avg_wounds_received() const {
        return total_matchups > 0 ? static_cast<f64>(total_wounds_received) / total_matchups : 0.0;
    }
    f64 avg_models_killed() const {
        return total_matchups > 0 ? static_cast<f64>(total_models_killed) / total_matchups : 0.0;
    }
    f64 avg_models_lost() const {
        return total_matchups > 0 ? static_cast<f64>(total_models_lost) / total_matchups : 0.0;
    }

    // The 16-bit counters (objectives, brackets, underdog, factions) start over at 65,536.
    bool small_counts_fit() const { return total_matchups <= 65535; }

    f64 underdog_win_rate() const {
        return underdog_matchups > 0 ? 100.0 * underdog_wins / underdog_matchups : 0.0;
    }

    f64 overdog_win_rate() const {
        return overdog_matchups > 0 ? 100.0 * overdog_wins / overdog_matchups : 0.0;
    }

    // Get cost bracket win rate
    f64 bracket_win_rate(size_t bracket) const {
        if (bracket >= 6 || cost_brackets[bracket].matchups == 0) return 0.0;
        return 100.0 * cost_brackets[bracket].wins / cost_brackets[bracket].matchups;
    }
};

static_assert(sizeof(AggregatedUnitResult) == 128, "AggregatedUnitResult must be 128 bytes");

// ==============================================================================
// Local Accumulator for Thread-Local Aggregation (Performance Optimization)
// Lightweight structure to accumulate stats locally before merging to global results
// ==============================================================================

struct LocalAggregatedAccumulator {
    // Win/loss tracking
    u32 total_matchups = 0;
    u32 wins = 0;
    u32 losses = 0;
    u32 draws = 0;
    u32 games_won = 0;
    u32 games_lost = 0;

    // Combat stats
    u64 total_wounds_dealt = 0;
    u64 total_wounds_received = 0;
    u32 total_models_killed = 0;
    u32 total_models_lost = 0;

    // Objective stats
    u32 total_objective_rounds = 0;
    u16 matchups_with_objective = 0;
    u16 matchups_won_by_objective = 0;

    // Cost bracket tracking (6 brackets)
    struct BracketAccum {
        u16 matchups = 0;
        u16 wins = 0;
    };
    BracketAccum cost_brackets[6];

    // Underdog/overdog
    u16 underdog_matchups = 0;
    u16 underdog_wins = 0;
    u16 overdog_matchups = 0;
    u16 overdog_wins = 0;

    // Faction stats (track top 2)
    struct FactionAccum {
        u16 faction_hash = 0;
        u16 matchups = 0;
        u16 wins = 0;
    };
    FactionAccum faction_stats[2];

    // Merge this accumulator into a global AggregatedUnitResult
    void merge_into(AggregatedUnitResult& ar) const {
        ar.total_matchups += total_matchups;
        ar.wins += wins;
        ar.losses += losses;
        ar.draws += draws;
        ar.games_won += games_won;
        ar.games_lost += games_lost;

        ar.total_wounds_dealt += total_wounds_dealt;
        ar.total_wounds_received += total_wounds_received;
        ar.total_models_killed += total_models_killed;
        ar.total_models_lost += total_models_lost;

        ar.total_objective_rounds += total_objective_rounds;
        ar.matchups_with_objective += matchups_with_objective;
        ar.matchups_won_by_objective += matchups_won_by_objective;

        for (size_t b = 0; b < 6; ++b) {
            ar.cost_brackets[b].matchups += cost_brackets[b].matchups;
            ar.cost_brackets[b].wins += cost_brackets[b].wins;
        }

        ar.underdog_matchups += underdog_matchups;
        ar.underdog_wins += underdog_wins;
        ar.overdog_matchups += overdog_matchups;
        ar.overdog_wins += overdog_wins;

        // Merge faction stats (find matching hash or insert)
        for (size_t f = 0; f < 2; ++f) {
            if (faction_stats[f].faction_hash == 0) continue;

            bool found = false;
            for (size_t g = 0; g < 2; ++g) {
                if (ar.faction_stats[g].faction_hash == faction_stats[f].faction_hash) {
                    ar.faction_stats[g].matchups += faction_stats[f].matchups;
                    ar.faction_stats[g].wins += faction_stats[f].wins;
                    found = true;
                    break;
                }
            }
            if (!found) {
                // Find empty or least-used slot
                size_t min_slot = 0;
                u16 min_matchups = ar.faction_stats[0].matchups;
                for (size_t g = 0; g < 2; ++g) {
                    if (ar.faction_stats[g].faction_hash == 0) {
                        min_slot = g;
                        break;
                    }
                    if (ar.faction_stats[g].matchups < min_matchups) {
                        min_matchups = ar.faction_stats[g].matchups;
                        min_slot = g;
                    }
                }
                // Only replace if new faction has more matchups
                if (ar.faction_stats[min_slot].faction_hash == 0 ||
                    faction_stats[f].matchups > ar.faction_stats[min_slot].matchups) {
                    ar.faction_stats[min_slot].faction_hash = faction_stats[f].faction_hash;
                    ar.faction_stats[min_slot].matchups = faction_stats[f].matchups;
                    ar.faction_stats[min_slot].wins = faction_stats[f].wins;
                }
            }
        }
    }

    // Add a single matchup result to this accumulator
    void add_matchup(const MatchResult& mr, const Unit& unit_a, const Unit& unit_b, u16 faction_hash) {
        total_matchups++;

        // Win/loss tracking
        if (mr.overall_winner == GameWinner::UnitA) {
            wins++;
        } else if (mr.overall_winner == GameWinner::UnitB) {
            losses++;
        } else {
            draws++;
        }

        games_won += mr.games_won_a;
        games_lost += mr.games_won_b;

        // Combat stats
        total_wounds_dealt += mr.total_wounds_dealt_a;
        total_wounds_received += mr.total_wounds_dealt_b;
        total_models_killed += mr.total_models_killed_a;
        total_models_lost += mr.total_models_killed_b;

        // Objective stats
        total_objective_rounds += mr.total_rounds_holding_a;
        if (mr.total_rounds_holding_a > 0 || mr.total_rounds_holding_b > 0) {
            matchups_with_objective++;
            // Count if objective decided the match
            if (mr.total_rounds_holding_a > mr.total_rounds_holding_b &&
                mr.overall_winner == GameWinner::UnitA) {
                matchups_won_by_objective++;
            }
        }

        // Cost bracket tracking
        size_t bracket = std::min(static_cast<size_t>(unit_b.points_cost / 100), size_t(5));
        cost_brackets[bracket].matchups++;
        if (mr.overall_winner == GameWinner::UnitA) {
            cost_brackets[bracket].wins++;
        }

        // Underdog/overdog tracking
        if (unit_b.points_cost > unit_a.points_cost) {
            underdog_matchups++;
            if (mr.overall_winner == GameWinner::UnitA) underdog_wins++;
        } else if (unit_b.points_cost < unit_a.points_cost) {
            overdog_matchups++;
            if (mr.overall_winner == GameWinner::UnitA) overdog_wins++;
        }

        // Faction stats - find or add
        bool found = false;
        for (size_t f = 0; f < 2; ++f) {
            if (faction_stats[f].faction_hash == faction_hash) {
                faction_stats[f].matchups++;
                if (mr.overall_winner == GameWinner::UnitA) faction_stats[f].wins++;
                found = true;
                break;
            }
        }
        if (!found) {
            for (size_t f = 0; f < 2; ++f) {
                if (faction_stats[f].faction_hash == 0) {
                    faction_stats[f].faction_hash = faction_hash;
                    faction_stats[f].matchups = 1;
                    faction_stats[f].wins = (mr.overall_winner == GameWinner::UnitA) ? 1 : 0;
                    break;
                }
            }
        }
    }
};

// ==============================================================================
// Aggregated Table - one row for every unit that plays, on either side
// ==============================================================================

struct AggregatedTable {
    std::vector<AggregatedUnitResult> rows;   // units_a in order, then the units only in units_b
    std::vector<u32> second_row;              // row of each unit of units_b

    AggregatedTable(const std::vector<Unit>& units_a, const std::vector<Unit>& units_b) {
        std::unordered_map<u32, u32> row_of;
        auto add = [&](const Unit& u) {
            auto [it, added] = row_of.try_emplace(u.unit_id, static_cast<u32>(rows.size()));
            if (added) new_row(u);
            return it->second;
        };
        rows.reserve(units_a.size());
        for (const Unit& u : units_a) {
            row_of.try_emplace(u.unit_id, static_cast<u32>(rows.size()));
            new_row(u);
        }
        second_row.reserve(units_b.size());
        for (const Unit& u : units_b) second_row.push_back(add(u));
    }

    // The first side's matches are collected per thread; this adds one match for the second side.
    void credit_second(const MatchResult& mr, const Unit& first, const Unit& second, u32 b_idx,
                       u16 first_faction, std::vector<std::mutex>& mutexes) {
        LocalAggregatedAccumulator one;
        one.add_matchup(mr.flipped(), second, first, first_faction);
        const u32 row = second_row[b_idx];
        std::lock_guard<std::mutex> lock(mutexes[row % mutexes.size()]);
        one.merge_into(rows[row]);
    }

    // Written next to the file and renamed, so a failed write leaves the previous file alone.
    static void write(const std::string& file, const std::vector<AggregatedUnitResult>& rows,
                      u32 opponents) {
        const std::string part = file + ".part";
        std::ofstream out(part, std::ios::binary | std::ios::trunc);
        if (!out) throw std::runtime_error("Cannot open output file: " + file);
        // Version 5 = aggregated 128-byte format
        const u32 header[4] = {0x42415453, 5, static_cast<u32>(rows.size()), opponents};
        out.write(reinterpret_cast<const char*>(header), sizeof(header));
        out.write(reinterpret_cast<const char*>(rows.data()), rows.size() * sizeof(rows[0]));
        out.close();
        if (!out) {
            std::filesystem::remove(part);
            throw std::runtime_error("Cannot write output file: " + file);
        }
        std::filesystem::rename(part, file);
    }

private:
    void new_row(const Unit& u) {
        rows.emplace_back();
        rows.back().unit_id = u.unit_id;
        rows.back().points_cost = u.points_cost;
        rows.back().seats = 2;
    }
};

// ==============================================================================
// Progress Callback
// ==============================================================================

// Aggregate stats from full game simulation
struct AggregateGameStats {
    std::atomic<u64> total_rounds_played{0};
    std::atomic<u64> total_games_played{0};
    std::atomic<u64> total_wounds_dealt{0};
    std::atomic<u64> total_models_killed{0};
    std::atomic<u64> total_objective_rounds{0};
    std::atomic<u64> games_ended_by_destruction{0};
    std::atomic<u64> games_ended_by_objective{0};

    void reset() {
        total_rounds_played = 0;
        total_games_played = 0;
        total_wounds_dealt = 0;
        total_models_killed = 0;
        total_objective_rounds = 0;
        games_ended_by_destruction = 0;
        games_ended_by_objective = 0;
    }

    f64 avg_rounds_per_game() const {
        u64 games = total_games_played.load();
        return games > 0 ? static_cast<f64>(total_rounds_played.load()) / games : 0.0;
    }

    f64 avg_wounds_per_game() const {
        u64 games = total_games_played.load();
        return games > 0 ? static_cast<f64>(total_wounds_dealt.load()) / games : 0.0;
    }

    f64 avg_models_killed_per_game() const {
        u64 games = total_games_played.load();
        return games > 0 ? static_cast<f64>(total_models_killed.load()) / games : 0.0;
    }

    f64 objective_game_percent() const {
        u64 games = total_games_played.load();
        return games > 0 ? 100.0 * static_cast<f64>(games_ended_by_objective.load()) / games : 0.0;
    }

    f64 destruction_game_percent() const {
        u64 games = total_games_played.load();
        return games > 0 ? 100.0 * static_cast<f64>(games_ended_by_destruction.load()) / games : 0.0;
    }
};

struct ProgressInfo {
    u64 completed;
    u64 total;
    f64 matchups_per_second;
    f64 elapsed_seconds;
    f64 estimated_remaining_seconds;
    bool resumed;  // True if this is a resumed simulation
    const AggregateGameStats* game_stats;  // Full game statistics
};

using ProgressCallback = std::function<void(const ProgressInfo&)>;

// ==============================================================================
// Batch Simulator - Parallel simulation of matchups with resume support
// ==============================================================================

class BatchSimulator {
public:
    explicit BatchSimulator(const BatchConfig& config = BatchConfig())
        : config_(config), pool_(config.num_threads) {}

    // Get aggregate game stats (for display after simulation)
    const AggregateGameStats& game_stats() const { return game_stats_; }

    // Check if we can resume from checkpoint
    CheckpointData check_checkpoint(const std::vector<Unit>& units_a, const std::vector<Unit>& units_b) {
        const size_t units_a_count = units_a.size(), units_b_count = units_b.size();
        CheckpointData data;

        std::ifstream in(config_.checkpoint_file, std::ios::binary);
        if (!in) return data;

        in.read(reinterpret_cast<char*>(&data.completed), sizeof(data.completed));
        in.read(reinterpret_cast<char*>(&data.total), sizeof(data.total));
        in.read(reinterpret_cast<char*>(&data.units_a_count), sizeof(data.units_a_count));
        in.read(reinterpret_cast<char*>(&data.units_b_count), sizeof(data.units_b_count));

        in.read(reinterpret_cast<char*>(&data.fingerprint), sizeof(data.fingerprint));

        if (!in) return CheckpointData{};

        // Verify checkpoint matches current configuration
        // The total includes the repeats, so a run with another count cannot be resumed
        u64 expected_total = static_cast<u64>(units_a_count) * units_b_count * config_.repeats();
        if (data.total == expected_total &&
            data.units_a_count == units_a_count &&
            data.units_b_count == units_b_count &&
            data.fingerprint == run_fingerprint(units_a, units_b, config_.format)) {
            data.valid = data.completed < data.total;
            if (data.completed == data.total) {
                std::ifstream results(config_.output_file, std::ios::binary | std::ios::ate);
                data.finished = results && static_cast<u64>(results.tellg()) == 16 + data.total * config_.result_size();
            }
        }

        return data;
    }

    // Simulate all matchups with optional resume
    void simulate_all(
        const std::vector<Unit>& units_a,
        const std::vector<Unit>& units_b,
        ProgressCallback progress = nullptr,
        bool try_resume = false
    ) {
        // Handle aggregated format separately (no resume support for aggregated)
        if (config_.format == ResultFormat::Aggregated) {
            simulate_all_aggregated(units_a, units_b, progress);
            return;
        }

        if (config_.format == ResultFormat::Compact) {
            for (const Unit& u : units_b) {
                if (u.unit_id > 0xFFFFF)
                    throw std::invalid_argument("The compact format holds unit numbers up to 1,048,575 and "
                        "this file goes past that. Use -E, -e or -A.");
            }
        }
        validate_batch(units_a, units_b, config_.output_file, try_resume);
        fingerprint_ = run_fingerprint(units_a, units_b, config_.format);
        const u64 repeats = config_.repeats();
        u64 total_matchups = static_cast<u64>(units_a.size()) * units_b.size() * repeats;
        u64 resume_from = 0;
        bool resumed = false;

        // Determine result size based on format
        const size_t result_size = config_.result_size();

        // Reset game stats for this simulation
        game_stats_.reset();

        // Check for resume
        if (try_resume) {
            CheckpointData checkpoint = check_checkpoint(units_a, units_b);
            if (checkpoint.finished) return;      // don't replay over a good file
            if (checkpoint.valid) {
                // Verify output file exists and has correct size
                std::ifstream check_out(config_.output_file, std::ios::binary | std::ios::ate);
                if (check_out) {
                    size_t file_size = check_out.tellg();
                    size_t expected_size = 16 + checkpoint.completed * result_size;
                    if (file_size >= expected_size) {
                        resume_from = checkpoint.completed;
                        resumed = true;
                    }
                }
            }
        }

        // Use a large write buffer (4MB) to reduce syscall frequency
        // This prevents progressive slowdown caused by OS-level I/O throttling
        static constexpr size_t WRITE_BUFFER_SIZE = 4 * 1024 * 1024;  // 4MB
        std::vector<char> write_buffer(WRITE_BUFFER_SIZE);

        // Open output file (append if resuming, truncate if starting fresh)
        std::ofstream out;
        out.rdbuf()->pubsetbuf(write_buffer.data(), write_buffer.size());

        if (resumed) {
            out.open(config_.output_file, std::ios::binary | std::ios::in | std::ios::out);
            if (out) {
                // Seek to position after existing results
                out.seekp(16 + resume_from * result_size);
            }
        } else {
            out.open(config_.output_file, std::ios::binary | std::ios::trunc);
            if (out) {
                write_header(out, units_a.size(), units_b.size());
            }
        }

        if (!out) {
            throw std::runtime_error("Cannot open output file: " + config_.output_file);
        }

        // Track progress
        std::atomic<u64> completed{resume_from};
        u64 last_checkpoint = resume_from;
        auto start_time = std::chrono::high_resolution_clock::now();

        // Create batches
        std::vector<std::pair<u32, u32>> matchups;
        matchups.reserve(config_.batch_size);

        std::mutex output_mutex;  // Kept for API compatibility with process_batch signature

        // Buffers for different formats (only one will be used)
        std::vector<CompactMatchResult> results_buffer;
        std::vector<ExtendedMatchResult> extended_results_buffer;
        std::vector<CompactExtendedMatchResult> compact_extended_results_buffer;
        switch (config_.format) {
            case ResultFormat::Compact:
                results_buffer.reserve(config_.batch_size + 16);
                break;
            case ResultFormat::Extended:
                extended_results_buffer.reserve(config_.batch_size + 16);
                break;
            case ResultFormat::CompactExtended:
                compact_extended_results_buffer.reserve(config_.batch_size + 16);
                break;
            default:
                break;
        }

        // Calculate starting position if resuming
        // Results are stored pairing by pairing, with a pairing's repeats next to each other
        const u64 per_row = static_cast<u64>(units_b.size()) * repeats;
        u32 start_i = static_cast<u32>(resume_from / per_row);
        u32 start_j = static_cast<u32>(resume_from % per_row / repeats);
        u64 start_r = resume_from % per_row % repeats;

        // Process all matchups
        for (u32 i = start_i; i < units_a.size(); ++i) {
            u32 j_start = (i == start_i) ? start_j : 0;
            for (u32 j = j_start; j < units_b.size(); ++j) {
            for (u64 r = (i == start_i && j == start_j) ? start_r : 0; r < repeats; ++r) {
                matchups.emplace_back(i, j);

                // Process batch when full
                if (matchups.size() >= config_.batch_size) {
                    switch (config_.format) {
                        case ResultFormat::Compact:
                            process_batch(units_a, units_b, matchups, results_buffer, output_mutex);
                            {
                                std::lock_guard<std::mutex> lock(output_mutex);
                                out.write(reinterpret_cast<const char*>(results_buffer.data()),
                                         results_buffer.size() * sizeof(CompactMatchResult));
                                completed += results_buffer.size();
                                results_buffer.clear();
                            }
                            break;
                        case ResultFormat::Extended:
                            process_batch_extended(units_a, units_b, matchups, extended_results_buffer, output_mutex);
                            {
                                std::lock_guard<std::mutex> lock(output_mutex);
                                out.write(reinterpret_cast<const char*>(extended_results_buffer.data()),
                                         extended_results_buffer.size() * sizeof(ExtendedMatchResult));
                                completed += extended_results_buffer.size();
                                extended_results_buffer.clear();
                            }
                            break;
                        case ResultFormat::CompactExtended:
                            process_batch_compact_extended(units_a, units_b, matchups, compact_extended_results_buffer, output_mutex);
                            {
                                std::lock_guard<std::mutex> lock(output_mutex);
                                out.write(reinterpret_cast<const char*>(compact_extended_results_buffer.data()),
                                         compact_extended_results_buffer.size() * sizeof(CompactExtendedMatchResult));
                                completed += compact_extended_results_buffer.size();
                                compact_extended_results_buffer.clear();
                            }
                            break;
                        default:
                            break;
                    }

                    matchups.clear();

                    // Report progress
                    if (progress && config_.enable_progress) {
                        auto now = std::chrono::high_resolution_clock::now();
                        f64 elapsed = std::chrono::duration<f64>(now - start_time).count();
                        u64 done = completed.load();
                        u64 done_this_session = done - resume_from;
                        f64 rate = done_this_session / elapsed;
                        f64 remaining = (total_matchups - done) / rate;

                        progress({done, total_matchups, rate, elapsed, remaining, resumed, &game_stats_});
                    }

                    // Checkpoint - also flush here to ensure data safety
                    u64 current_completed = completed.load();
                    if (current_completed - last_checkpoint >= config_.checkpoint_interval) {
                        last_checkpoint = current_completed;
                        out.flush();  // Only flush at checkpoints
                        check_written(out);
                        write_checkpoint(current_completed, total_matchups,
                                        units_a.size(), units_b.size());
                    }
                }
            }
            }
        }

        // Process remaining matchups
        if (!matchups.empty()) {
            switch (config_.format) {
                case ResultFormat::Compact:
                    process_batch(units_a, units_b, matchups, results_buffer, output_mutex);
                    out.write(reinterpret_cast<const char*>(results_buffer.data()),
                             results_buffer.size() * sizeof(CompactMatchResult));
                    completed += results_buffer.size();
                    break;
                case ResultFormat::Extended:
                    process_batch_extended(units_a, units_b, matchups, extended_results_buffer, output_mutex);
                    out.write(reinterpret_cast<const char*>(extended_results_buffer.data()),
                             extended_results_buffer.size() * sizeof(ExtendedMatchResult));
                    completed += extended_results_buffer.size();
                    break;
                case ResultFormat::CompactExtended:
                    process_batch_compact_extended(units_a, units_b, matchups, compact_extended_results_buffer, output_mutex);
                    out.write(reinterpret_cast<const char*>(compact_extended_results_buffer.data()),
                             compact_extended_results_buffer.size() * sizeof(CompactExtendedMatchResult));
                    completed += compact_extended_results_buffer.size();
                    break;
                default:
                    break;
            }
        }
        out.flush();
        check_written(out);

        // Final checkpoint (mark as complete)
        write_checkpoint(completed.load(), total_matchups, units_a.size(), units_b.size());

        // Final progress report
        if (progress) {
            auto now = std::chrono::high_resolution_clock::now();
            f64 elapsed = std::chrono::duration<f64>(now - start_time).count();
            u64 done = completed.load();
            u64 done_this_session = done - resume_from;
            f64 rate = done_this_session / elapsed;
            progress({done, total_matchups, rate, elapsed, 0.0, resumed, &game_stats_});
        }
    }

    // Legacy method for backwards compatibility
    u64 resume_from_checkpoint() {
        std::ifstream in(config_.checkpoint_file, std::ios::binary);
        if (!in) return 0;

        u64 completed;
        in.read(reinterpret_cast<char*>(&completed), sizeof(completed));
        return in ? completed : 0;
    }

    // Get thread count
    size_t thread_count() const { return pool_.thread_count(); }

    // Simulate all matchups with aggregated output (per-unit statistics)
    // Uses chunked processing to keep working set within L3 cache
    void simulate_all_aggregated(
        const std::vector<Unit>& units_a,
        const std::vector<Unit>& units_b,
        ProgressCallback progress = nullptr
    ) {
        validate_batch(units_a,units_b,config_.output_file);
        const size_t num_units = units_a.size();
        const u64 repeats = config_.repeats();
        const u64 total_matchups = static_cast<u64>(num_units) * units_b.size() * repeats;

        // Chunk size for L3 cache optimization
        // 128 bytes per AggregatedUnitResult, target ~10MB working set = ~80K units
        // Use 40K for safety margin (5MB working set per chunk)
        constexpr size_t UNITS_PER_CHUNK = 40000;

        // Reset game stats
        game_stats_.reset();

        // Initialize aggregated results for all units
        AggregatedTable table(units_a, units_b);

        // Use sharded mutexes instead of per-unit mutexes to avoid O(n) memory overhead
        std::vector<std::mutex> unit_mutexes(AGGREGATED_MUTEX_SHARDS);

        // Track progress
        std::atomic<u64> completed{0};
        auto start_time = std::chrono::high_resolution_clock::now();

        // Create batches
        std::vector<std::pair<u32, u32>> matchups;
        matchups.reserve(config_.batch_size);

        // Process units in cache-sized chunks to keep working set in L3
        // Each chunk completes all its matchups before moving to next chunk
        const size_t num_chunks = (num_units + UNITS_PER_CHUNK - 1) / UNITS_PER_CHUNK;

        for (size_t chunk = 0; chunk < num_chunks; ++chunk) {
            const u32 chunk_start = static_cast<u32>(chunk * UNITS_PER_CHUNK);
            const u32 chunk_end = static_cast<u32>(std::min((chunk + 1) * UNITS_PER_CHUNK, num_units));

            // Process all matchups for this chunk of units
            for (u32 i = chunk_start; i < chunk_end; ++i) {
                for (u32 j = 0; j < units_b.size(); ++j) {
                for (u64 r = 0; r < repeats; ++r) {
                    matchups.emplace_back(i, j);

                    // Process batch when full
                    if (matchups.size() >= config_.batch_size) {
                        process_batch_aggregated(units_a, units_b, matchups,
                                                table, unit_mutexes);
                        completed += matchups.size();
                        matchups.clear();

                        // Report progress
                        if (progress && config_.enable_progress) {
                            auto now = std::chrono::high_resolution_clock::now();
                            f64 elapsed = std::chrono::duration<f64>(now - start_time).count();
                            u64 done = completed.load();
                            f64 rate = done / elapsed;
                            f64 remaining = (total_matchups - done) / rate;

                            progress({done, total_matchups, rate, elapsed, remaining, false, &game_stats_});
                        }
                    }
                }
                }
            }

            // Process remaining matchups for this chunk
            if (!matchups.empty()) {
                process_batch_aggregated(units_a, units_b, matchups,
                                        table, unit_mutexes);
                completed += matchups.size();
                matchups.clear();
            }
        }

        // Write output file
        AggregatedTable::write(config_.output_file, table.rows, static_cast<u32>(units_b.size()));

        // Final progress report
        if (progress) {
            auto now = std::chrono::high_resolution_clock::now();
            f64 elapsed = std::chrono::duration<f64>(now - start_time).count();
            u64 done = completed.load();
            f64 rate = done / elapsed;
            progress({done, total_matchups, rate, elapsed, 0.0, false, &game_stats_});
        }
    }

private:
    BatchConfig config_;
    ThreadPool pool_;
    AggregateGameStats game_stats_;
    u64 fingerprint_ = 0;

    void write_header(std::ofstream& out, size_t units_a_count, size_t units_b_count) {
        u32 magic = 0x42415453;  // "SABS" = Science Battle Sim
        u32 version = static_cast<u32>(config_.format);  // 1=compact, 2=extended, 3=compact_extended
        u32 a_count = static_cast<u32>(units_a_count);
        u32 b_count = static_cast<u32>(units_b_count);

        out.write(reinterpret_cast<const char*>(&magic), sizeof(magic));
        out.write(reinterpret_cast<const char*>(&version), sizeof(version));
        out.write(reinterpret_cast<const char*>(&a_count), sizeof(a_count));
        out.write(reinterpret_cast<const char*>(&b_count), sizeof(b_count));
    }

    void check_written(const std::ofstream& out) const {
        if (!out) throw std::runtime_error("Cannot write output file: " + config_.output_file + " (disk full?)");
    }

    void write_checkpoint(u64 completed, u64 total, size_t units_a, size_t units_b) {
        std::ofstream out(config_.checkpoint_file, std::ios::binary);
        if (out) {
            u32 a_count = static_cast<u32>(units_a);
            u32 b_count = static_cast<u32>(units_b);
            out.write(reinterpret_cast<const char*>(&completed), sizeof(completed));
            out.write(reinterpret_cast<const char*>(&total), sizeof(total));
            out.write(reinterpret_cast<const char*>(&a_count), sizeof(a_count));
            out.write(reinterpret_cast<const char*>(&b_count), sizeof(b_count));
            out.write(reinterpret_cast<const char*>(&fingerprint_), sizeof(fingerprint_));
        }
    }

    void process_batch(
        const std::vector<Unit>& units_a,
        const std::vector<Unit>& units_b,
        const std::vector<std::pair<u32, u32>>& matchups,
        std::vector<CompactMatchResult>& results,
        std::mutex& /* unused - kept for API compatibility */
    ) {
        const size_t batch_size = matchups.size();
        const size_t num_threads = pool_.thread_count();
        const size_t chunk_size = (batch_size + num_threads - 1) / num_threads;

        // Pre-allocate results array - threads write directly to their slots
        results.resize(batch_size);

        // Atomic counter for completion tracking (no futures needed)
        std::atomic<size_t> threads_done{0};

        for (size_t t = 0; t < num_threads; ++t) {
            size_t start = t * chunk_size;
            size_t end = std::min(start + chunk_size, batch_size);

            if (start >= end) {
                ++threads_done;  // Empty chunk, count as done
                continue;
            }

            // Fire-and-forget task (no packaged_task allocation)
            pool_.submit_detached([&, start, end, t]() {
                try {
                    // Create fresh instances per task to avoid thread_local issues on Windows/MSVC
                    DiceRoller dice(
                        std::hash<std::thread::id>{}(std::this_thread::get_id()) * 2654435761ULL +
                        static_cast<u64>(std::chrono::high_resolution_clock::now().time_since_epoch().count())
                    );
                    GameRunner runner(dice);

                    // Local accumulators to reduce atomic contention
                    u64 local_games = 0, rounds = 0, eliminations = 0;
                    u64 local_wounds = 0;
                    u64 local_models_killed = 0;
                    u64 local_obj_rounds = 0;
                    u64 local_objective_games = 0;

                    // Write directly to pre-allocated result slots (no vector allocation)
                    for (size_t i = start; i < end; ++i) {
                        auto [a_idx, b_idx] = matchups[i];
                        MatchResult mr = runner.run_match(units_a[a_idx], units_b[b_idx]);
                        results[i] = CompactMatchResult::from_match(mr);

                        // Accumulate full game stats
                        local_games += mr.games_played;
                        rounds += mr.rounds_played;
                        eliminations += mr.elimination_wins;
                        local_objective_games += mr.objective_wins;
                        local_wounds += mr.total_wounds_dealt_a + mr.total_wounds_dealt_b;
                        local_models_killed += mr.total_models_killed_a + mr.total_models_killed_b;
                        local_obj_rounds += mr.total_rounds_holding_a + mr.total_rounds_holding_b;

                    }

                    // Update global stats atomically (batched to reduce contention)
                    game_stats_.total_rounds_played.fetch_add(rounds, std::memory_order_relaxed);
                    game_stats_.games_ended_by_destruction.fetch_add(eliminations, std::memory_order_relaxed);
                    game_stats_.total_games_played.fetch_add(local_games, std::memory_order_relaxed);
                    game_stats_.total_wounds_dealt.fetch_add(local_wounds, std::memory_order_relaxed);
                    game_stats_.total_models_killed.fetch_add(local_models_killed, std::memory_order_relaxed);
                    game_stats_.total_objective_rounds.fetch_add(local_obj_rounds, std::memory_order_relaxed);
                    game_stats_.games_ended_by_objective.fetch_add(local_objective_games, std::memory_order_relaxed);
                } catch (const std::exception& e) {
                    std::cerr << "\n[THREAD " << t << " ERROR] Exception in process_batch: " << e.what() << std::endl;
                    std::cerr << "  Thread range: [" << start << ", " << end << ")" << std::endl;
                } catch (...) {
                    std::cerr << "\n[THREAD " << t << " ERROR] Unknown exception in process_batch" << std::endl;
                }
                ++threads_done;
            });
        }

        // Wait for all threads to complete (simple spin-wait with yield)
        while (threads_done.load(std::memory_order_acquire) < num_threads) {
            std::this_thread::yield();
        }
    }

    void process_batch_extended(
        const std::vector<Unit>& units_a,
        const std::vector<Unit>& units_b,
        const std::vector<std::pair<u32, u32>>& matchups,
        std::vector<ExtendedMatchResult>& results,
        std::mutex& /* unused - kept for API compatibility */
    ) {
        const size_t batch_size = matchups.size();
        const size_t num_threads = pool_.thread_count();
        const size_t chunk_size = (batch_size + num_threads - 1) / num_threads;

        // Pre-allocate results array - threads write directly to their slots
        results.resize(batch_size);

        // Atomic counter for completion tracking (no futures needed)
        std::atomic<size_t> threads_done{0};

        for (size_t t = 0; t < num_threads; ++t) {
            size_t start = t * chunk_size;
            size_t end = std::min(start + chunk_size, batch_size);

            if (start >= end) {
                ++threads_done;  // Empty chunk, count as done
                continue;
            }

            // Fire-and-forget task (no packaged_task allocation)
            pool_.submit_detached([&, start, end, t]() {
                try {
                    // Create fresh instances per task to avoid thread_local issues on Windows/MSVC
                    DiceRoller dice(
                        std::hash<std::thread::id>{}(std::this_thread::get_id()) * 2654435761ULL +
                        static_cast<u64>(std::chrono::high_resolution_clock::now().time_since_epoch().count())
                    );
                    GameRunner runner(dice);

                    // Local accumulators to reduce atomic contention
                    u64 local_games = 0, rounds = 0, eliminations = 0;
                    u64 local_wounds = 0;
                    u64 local_models_killed = 0;
                    u64 local_obj_rounds = 0;
                    u64 local_objective_games = 0;

                    // Write directly to pre-allocated result slots (no vector allocation)
                    for (size_t i = start; i < end; ++i) {
                        auto [a_idx, b_idx] = matchups[i];
                        MatchResult mr = runner.run_match(units_a[a_idx], units_b[b_idx]);
                        results[i] = ExtendedMatchResult::from_match(mr);

                        // Accumulate full game stats
                        local_games += mr.games_played;
                        rounds += mr.rounds_played;
                        eliminations += mr.elimination_wins;
                        local_objective_games += mr.objective_wins;
                        local_wounds += mr.total_wounds_dealt_a + mr.total_wounds_dealt_b;
                        local_models_killed += mr.total_models_killed_a + mr.total_models_killed_b;
                        local_obj_rounds += mr.total_rounds_holding_a + mr.total_rounds_holding_b;

                    }

                    // Update global stats atomically (batched to reduce contention)
                    game_stats_.total_rounds_played.fetch_add(rounds, std::memory_order_relaxed);
                    game_stats_.games_ended_by_destruction.fetch_add(eliminations, std::memory_order_relaxed);
                    game_stats_.total_games_played.fetch_add(local_games, std::memory_order_relaxed);
                    game_stats_.total_wounds_dealt.fetch_add(local_wounds, std::memory_order_relaxed);
                    game_stats_.total_models_killed.fetch_add(local_models_killed, std::memory_order_relaxed);
                    game_stats_.total_objective_rounds.fetch_add(local_obj_rounds, std::memory_order_relaxed);
                    game_stats_.games_ended_by_objective.fetch_add(local_objective_games, std::memory_order_relaxed);
                } catch (const std::exception& e) {
                    std::cerr << "\n[THREAD " << t << " ERROR] Exception in process_batch_extended: " << e.what() << std::endl;
                    std::cerr << "  Thread range: [" << start << ", " << end << ")" << std::endl;
                } catch (...) {
                    std::cerr << "\n[THREAD " << t << " ERROR] Unknown exception in process_batch_extended" << std::endl;
                }
                ++threads_done;
            });
        }

        // Wait for all threads to complete (simple spin-wait with yield)
        while (threads_done.load(std::memory_order_acquire) < num_threads) {
            std::this_thread::yield();
        }
    }

    void process_batch_compact_extended(
        const std::vector<Unit>& units_a,
        const std::vector<Unit>& units_b,
        const std::vector<std::pair<u32, u32>>& matchups,
        std::vector<CompactExtendedMatchResult>& results,
        std::mutex& /* unused - kept for API compatibility */
    ) {
        const size_t batch_size = matchups.size();
        const size_t num_threads = pool_.thread_count();
        const size_t chunk_size = (batch_size + num_threads - 1) / num_threads;

        // Pre-allocate results array - threads write directly to their slots
        results.resize(batch_size);

        // Atomic counter for completion tracking (no futures needed)
        std::atomic<size_t> threads_done{0};

        for (size_t t = 0; t < num_threads; ++t) {
            size_t start = t * chunk_size;
            size_t end = std::min(start + chunk_size, batch_size);

            if (start >= end) {
                ++threads_done;  // Empty chunk, count as done
                continue;
            }

            // Fire-and-forget task (no packaged_task allocation)
            pool_.submit_detached([&, start, end, t]() {
                try {
                    // Create fresh instances per task to avoid thread_local issues on Windows/MSVC
                    DiceRoller dice(
                        std::hash<std::thread::id>{}(std::this_thread::get_id()) * 2654435761ULL +
                        static_cast<u64>(std::chrono::high_resolution_clock::now().time_since_epoch().count())
                    );
                    GameRunner runner(dice);

                    // Local accumulators to reduce atomic contention
                    u64 local_games = 0, rounds = 0, eliminations = 0;
                    u64 local_wounds = 0;
                    u64 local_models_killed = 0;
                    u64 local_obj_rounds = 0;
                    u64 local_objective_games = 0;

                    // Write directly to pre-allocated result slots (no vector allocation)
                    for (size_t i = start; i < end; ++i) {
                        auto [a_idx, b_idx] = matchups[i];
                        MatchResult mr = runner.run_match(units_a[a_idx], units_b[b_idx]);
                        results[i] = CompactExtendedMatchResult::from_match(mr);

                        // Accumulate full game stats
                        local_games += mr.games_played;
                        rounds += mr.rounds_played;
                        eliminations += mr.elimination_wins;
                        local_objective_games += mr.objective_wins;
                        local_wounds += mr.total_wounds_dealt_a + mr.total_wounds_dealt_b;
                        local_models_killed += mr.total_models_killed_a + mr.total_models_killed_b;
                        local_obj_rounds += mr.total_rounds_holding_a + mr.total_rounds_holding_b;

                    }

                    // Update global stats atomically (batched to reduce contention)
                    game_stats_.total_rounds_played.fetch_add(rounds, std::memory_order_relaxed);
                    game_stats_.games_ended_by_destruction.fetch_add(eliminations, std::memory_order_relaxed);
                    game_stats_.total_games_played.fetch_add(local_games, std::memory_order_relaxed);
                    game_stats_.total_wounds_dealt.fetch_add(local_wounds, std::memory_order_relaxed);
                    game_stats_.total_models_killed.fetch_add(local_models_killed, std::memory_order_relaxed);
                    game_stats_.total_objective_rounds.fetch_add(local_obj_rounds, std::memory_order_relaxed);
                    game_stats_.games_ended_by_objective.fetch_add(local_objective_games, std::memory_order_relaxed);
                } catch (const std::exception& e) {
                    std::cerr << "\n[THREAD " << t << " ERROR] Exception in process_batch_compact_extended: " << e.what() << std::endl;
                    std::cerr << "  Thread range: [" << start << ", " << end << ")" << std::endl;
                } catch (...) {
                    std::cerr << "\n[THREAD " << t << " ERROR] Unknown exception in process_batch_compact_extended" << std::endl;
                }
                ++threads_done;
            });
        }

        // Wait for all threads to complete (simple spin-wait with yield)
        while (threads_done.load(std::memory_order_acquire) < num_threads) {
            std::this_thread::yield();
        }
    }

    // Helper function to compute CRC16 hash for faction names
    static u16 crc16_hash(std::string_view str) {
        u16 crc = 0xFFFF;
        for (char c : str) {
            crc ^= static_cast<u16>(c) << 8;
            for (int i = 0; i < 8; ++i) {
                if (crc & 0x8000) {
                    crc = (crc << 1) ^ 0x1021;
                } else {
                    crc <<= 1;
                }
            }
        }
        return crc == 0 ? 1 : crc;  // Ensure non-zero for valid entries
    }

    void process_batch_aggregated(
        const std::vector<Unit>& units_a,
        const std::vector<Unit>& units_b,
        const std::vector<std::pair<u32, u32>>& matchups,
        AggregatedTable& table,
        std::vector<std::mutex>& unit_mutexes
    ) {
        const size_t batch_size = matchups.size();
        const size_t num_threads = pool_.thread_count();
        const size_t chunk_size = (batch_size + num_threads - 1) / num_threads;

        std::atomic<size_t> threads_done{0};

        // Pre-allocate per-thread faction hash caches to avoid thread_local issues
        std::vector<std::vector<u16>> thread_faction_caches(num_threads);
        for (size_t t = 0; t < num_threads; ++t) {
            thread_faction_caches[t].resize(units_b.size(), 0);
        }

        for (size_t t = 0; t < num_threads; ++t) {
            size_t start = t * chunk_size;
            size_t end = std::min(start + chunk_size, batch_size);

            if (start >= end) {
                ++threads_done;
                continue;
            }

            pool_.submit_detached([&, start, end, t]() {
                try {
                    // Create fresh instances per task to avoid thread_local issues on Windows/MSVC
                    DiceRoller dice(
                        std::hash<std::thread::id>{}(std::this_thread::get_id()) * 2654435761ULL +
                        static_cast<u64>(std::chrono::high_resolution_clock::now().time_since_epoch().count())
                    );
                    GameRunner runner(dice);

                    // Local accumulators for global stats
                    u64 local_games = 0, rounds = 0, eliminations = 0;
                    u64 local_wounds = 0;
                    u64 local_models_killed = 0;
                    u64 local_obj_rounds = 0;
                    u64 local_objective_games = 0;

                    // OPTIMIZATION: Sequential accumulation with vector-based faction hash cache
                    // Since matchups are generated in order (all of unit 0's opponents,
                    // then unit 1's, etc.), we track the current unit and flush when it changes.
                    // Faction hashes are cached in a vector indexed by b_idx for O(1) lookup.
                    LocalAggregatedAccumulator current_accum;
                    u16 first_faction = 0;   // hash of the current first side's faction
                    u32 current_unit_idx = UINT32_MAX;  // Invalid initial value

                    // Use pre-allocated per-thread cache (avoids thread_local issues)
                    auto& faction_hash_cache = thread_faction_caches[t];

                    // Lambda to flush current accumulator to global results
                    auto flush_accumulator = [&]() {
                        if (current_unit_idx != UINT32_MAX && current_accum.total_matchups > 0) {
                            std::lock_guard<std::mutex> lock(unit_mutexes[current_unit_idx % AGGREGATED_MUTEX_SHARDS]);
                            current_accum.merge_into(table.rows[current_unit_idx]);
                        }
                    };

                    for (size_t i = start; i < end; ++i) {
                        auto [a_idx, b_idx] = matchups[i];

                        // Check if we've switched to a new unit_a
                        if (a_idx != current_unit_idx) {
                            // Flush previous accumulator
                            flush_accumulator();
                            // Reset for new unit
                            current_accum = LocalAggregatedAccumulator{};
                            current_unit_idx = a_idx;
                            first_faction = crc16_hash(units_a[a_idx].faction.view());
                        }

                        MatchResult mr = runner.run_match(units_a[a_idx], units_b[b_idx]);

                        const Unit& unit_a = units_a[a_idx];
                        const Unit& unit_b = units_b[b_idx];

                        // Update global game stats (thread-local, no locking)
                        local_games += mr.games_played;
                        rounds += mr.rounds_played;
                        eliminations += mr.elimination_wins;
                        local_objective_games += mr.objective_wins;
                        local_wounds += mr.total_wounds_dealt_a + mr.total_wounds_dealt_b;
                        local_models_killed += mr.total_models_killed_a + mr.total_models_killed_b;
                        local_obj_rounds += mr.total_rounds_holding_a + mr.total_rounds_holding_b;

                        // Get faction hash from cache (O(1) vector lookup)
                        u16 faction_hash = faction_hash_cache[b_idx];
                        if (faction_hash == 0) {
                            faction_hash = crc16_hash(unit_b.faction.view());
                            faction_hash_cache[b_idx] = faction_hash;
                        }

                        // A unit's match against itself says nothing about it
                        if (unit_a.unit_id != unit_b.unit_id) {
                            current_accum.add_matchup(mr, unit_a, unit_b, faction_hash);
                            table.credit_second(mr, unit_a, unit_b, b_idx, first_faction, unit_mutexes);
                        }
                    }

                    // Flush final accumulator
                    flush_accumulator();

                    // Update global stats atomically
                    game_stats_.total_rounds_played.fetch_add(rounds, std::memory_order_relaxed);
                    game_stats_.games_ended_by_destruction.fetch_add(eliminations, std::memory_order_relaxed);
                    game_stats_.total_games_played.fetch_add(local_games, std::memory_order_relaxed);
                    game_stats_.total_wounds_dealt.fetch_add(local_wounds, std::memory_order_relaxed);
                    game_stats_.total_models_killed.fetch_add(local_models_killed, std::memory_order_relaxed);
                    game_stats_.total_objective_rounds.fetch_add(local_obj_rounds, std::memory_order_relaxed);
                    game_stats_.games_ended_by_objective.fetch_add(local_objective_games, std::memory_order_relaxed);
                } catch (const std::exception& e) {
                    std::cerr << "\n[THREAD " << t << " ERROR] Exception in process_batch_aggregated: " << e.what() << std::endl;
                    std::cerr << "  Thread range: [" << start << ", " << end << ")" << std::endl;
                    std::cerr << "  units_a.size()=" << units_a.size() << ", units_b.size()=" << units_b.size() << std::endl;
                } catch (...) {
                    std::cerr << "\n[THREAD " << t << " ERROR] Unknown exception in process_batch_aggregated" << std::endl;
                    std::cerr << "  Thread range: [" << start << ", " << end << ")" << std::endl;
                }
                threads_done.fetch_add(1, std::memory_order_release);
            });
        }

        while (threads_done.load(std::memory_order_acquire) < num_threads) {
            std::this_thread::yield();
        }
    }
};

// ==============================================================================
// Benchmark Helper
// ==============================================================================

inline void benchmark_simulation(const std::vector<Unit>& units, size_t num_matchups = 10000) {
    ThreadPool pool;
    std::atomic<u64> completed{0};

    auto start = std::chrono::high_resolution_clock::now();

    std::vector<std::future<void>> futures;
    size_t matchups_per_thread = num_matchups / pool.thread_count();

    for (size_t t = 0; t < pool.thread_count(); ++t) {
        futures.push_back(pool.submit([&, matchups_per_thread]() {
            DiceRoller dice;
            GameRunner runner(dice);

            for (size_t i = 0; i < matchups_per_thread; ++i) {
                size_t a = i % units.size();
                size_t b = (i + 1) % units.size();
                runner.run_match(units[a], units[b]);
                ++completed;
            }
        }));
    }

    for (auto& f : futures) {
        f.get();
    }

    auto end = std::chrono::high_resolution_clock::now();
    f64 elapsed = std::chrono::duration<f64>(end - start).count();
    f64 rate = completed.load() / elapsed;

    std::cout << "Benchmark Results:\n";
    std::cout << "  Threads: " << pool.thread_count() << "\n";
    std::cout << "  Matchups: " << completed.load() << "\n";
    std::cout << "  Time: " << elapsed << " seconds\n";
    std::cout << "  Rate: " << rate << " matchups/second\n";
    std::cout << "  Estimated for 1T matchups: " << (1e12 / rate / 86400) << " days\n";
}

} // namespace battle
