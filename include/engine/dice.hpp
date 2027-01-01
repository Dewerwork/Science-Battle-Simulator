#pragma once
#include <stdexcept>

#include "core/types.hpp"
#include <array>
#include <vector>
#include <thread>
#include <functional>
#include <algorithm>
#include <cstring>
#include <string_view>

namespace battle {

// ==============================================================================
// High-Performance Dice Roller
// Using xoshiro256++ PRNG - fast and high quality
// ==============================================================================

class DiceRoller {
public:
    // Constructor with optional seed
    explicit DiceRoller(u64 seed = 0) {
        if (seed == 0) {
            // Use a good default seed based on compile-time and runtime entropy
            seed = 0x853c49e6748fea9bULL;
        }
        seed_ = seed;
        init_state(seed);
    }

    // Seed the generator
    void seed(u64 s) { seed_ = s; init_state(s); }

    // Get the seed used for this roller (for reproducibility)
    u64 get_seed() const { return seed_; }

    // =========================================================================
    // Roll Recording (for debug mode)
    // When enabled, individual dice values are stored for logging
    // =========================================================================

    void enable_roll_recording(bool enable) {
        record_rolls_ = enable;
#ifdef BATTLE_TEST_DICE
        // A logger ending a phase must not bypass the rest of a scripted volley.
        if (!script_.empty()) record_rolls_ = true;
#endif
        if (enable) {
            recorded_rolls_.clear();
            recorded_rolls_.reserve(256);
        }
    }

    bool is_recording() const { return record_rolls_; }

    // Get and clear recorded rolls
    std::vector<u8> take_recorded_rolls() {
        std::vector<u8> result = std::move(recorded_rolls_);
        recorded_rolls_.clear();
        return result;
    }

    // Peek at recorded rolls without clearing
    const std::vector<u8>& peek_recorded_rolls() const {
        return recorded_rolls_;
    }

    // Roll a single D6 (1-6)
#ifdef BATTLE_TEST_DICE
    void prescribe(std::vector<u8> values) {
        for (auto v : values)
            if (!v || v > 6) throw std::invalid_argument("invalid D6");
        script_ = std::move(values);
        cursor_ = 0;
        enable_roll_recording(true);
    }
private:
    std::vector<u8> script_;
    size_t cursor_ = 0;
public:
#endif
#ifdef BATTLE_OUTSIDE_DICE
    // Dice that are rolled somewhere else, such as on a table in front of the players.
    struct Source {
        virtual ~Source() = default;
        // why: "hit" or "block" (each die that reaches `need` counts), "test" (the same, for
        // anything else) or "roll" (the faces are read some other way).
        virtual void roll(u8* faces, u32 count, const char* why, u8 need) = 0;
    };
    Source* source = nullptr;
    // What the dice being rolled are for. Only read by a Source, to tell a person about the
    // roll. Units are named by the address of their UnitSimState. Both last as long as the
    // object lives; the one before comes back after.
    struct Note;
    struct Subject {       // an attack: a Weapon, how many models attack with it, who and whom
        DiceRoller& dice;
        const Subject* was;
        const Note* around;         // what led to the attack doesn't name its dice
        const void *weapon, *attacker, *target;
        u32 count;
        Subject(DiceRoller& d, const void* what, u32 n, const void* by, const void* at) : dice(d), was(d.subject), around(d.note), weapon(what), attacker(by), target(at), count(n) { d.subject = this; d.note = nullptr; }
        Subject(const Subject&) = delete;
        ~Subject() { dice.subject = was; dice.note = around; }
    };
    const Subject* subject = nullptr;
    const Note* note = nullptr;
    struct Note {          // anything else: who rolls, for which rule, and what the dice do
        DiceRoller& dice;
        const Note* was;
        const void* who;            // without one, and without a rule, those of the note around it
        std::string_view rule;
        std::string_view does;      // what a die that reaches `need` does, or how to read the faces
        u8 need;                    // for single dice; the functions that count dice say it themselves
        const char* why;            // "hit" for attacks that are rolled one at a time
        u32 at, of;                 // this is die 2 of 9
        Note(DiceRoller& d, const void* unit, std::string_view name, std::string_view effect, int needed = 0, const char* reason = nullptr, u32 nth = 0, u32 all = 0)
            : dice(d), was(d.note), who(unit || !was ? unit : was->who), rule(!name.empty() || !was ? name : was->rule), does(effect),
              need(static_cast<u8>(needed)), why(reason), at(nth), of(all) { d.note = this; }
        Note(const Note&) = delete;
        ~Note() { dice.note = was; }
    };
private:
    const char* why_ = nullptr;
    u8 need_ = 0;
    struct Reason {        // the outermost one names the roll
        DiceRoller& dice;
        const bool mine;
        Reason(DiceRoller& d, const char* why, u8 need) : dice(d), mine(!d.why_) { if (mine) { d.why_ = why; d.need_ = need; } }
        ~Reason() { if (mine) dice.why_ = nullptr; }
    };
    void ask(u8* faces, u32 count) {
        const u8 need = why_ ? need_ : note ? note->need : u8(0);
        source->roll(faces, count, why_ ? why_ : note && note->why ? note->why : need ? "test" : "roll", need);
        for (u32 i = 0; i < count; ++i)
            if (!faces[i] || faces[i] > 6) throw std::invalid_argument("invalid D6");
    }
#define BATTLE_DICE_REASON(why, need) const Reason reason(*this, why, need)
#define BATTLE_DICE_JOIN2(a, b) a##b
#define BATTLE_DICE_JOIN(a, b) BATTLE_DICE_JOIN2(a, b)
// (dice, unit's state, rule, effect[, need[, why[, nth, all]]]): tells what the dice rolled
// in the rest of the block are for. Nothing in programs that roll their own dice.
#define BATTLE_DICE_NOTE(...) const DiceRoller::Note BATTLE_DICE_JOIN(dice_note_, __LINE__)(__VA_ARGS__)
public:
#else
#define BATTLE_DICE_REASON(why, need)
#define BATTLE_DICE_NOTE(...) static_cast<void>(0)
#endif
    u8 roll_d6() {
#ifdef BATTLE_OUTSIDE_DICE
        if (source) {
            u8 face = 0;
            ask(&face, 1);
            if (record_rolls_) recorded_rolls_.push_back(face);
            return face;
        }
#endif
#ifdef BATTLE_TEST_DICE
        if (!script_.empty()) {
            auto face = script_.at(cursor_++);
            recorded_rolls_.push_back(face);
            return face;
        }
#endif
        const u8 result = to_face(next());
        if (record_rolls_) [[unlikely]] {
            recorded_rolls_.push_back(result);
        }
        return result;
    }

    // Roll multiple D6 into an array
    template<size_t N>
    void roll_d6_array(std::array<u8, N>& results) {
        for (size_t i = 0; i < N; ++i) {
            results[i] = roll_d6();
        }
    }

    // Roll and count successes against a target (optimized hot path)
    u32 roll_d6_target(u32 count, u8 target) {
        if (count == 0) return 0;
        BATTLE_DICE_REASON("test", target);

        u32 successes = 0;
        roll_each(count, [&](u8 die) { successes += die >= target; });
        return successes;
    }

    // Roll quality test (hits on quality+ with modifier)
    // Returns (successes, sixes_count, fives_count) for Furious/Rending/ClanWarriorBoost
    struct QualityResult {
        u32 hits;
        u32 sixes;
        u32 fives;
    };

    // Defense test result (for Shred tracking)
    struct DefenseResult {
        u32 wounds;     // Failed saves
        u32 ones;       // Unmodified 1s rolled (for Shred)
    };

    QualityResult roll_quality_test(u32 attacks, u8 quality, i8 modifier = 0) {
        if (attacks == 0) return {0, 0, 0};

        // Calculate effective target (clamped 2-6)
        i8 effective = static_cast<i8>(quality) - modifier;
        effective = std::max(i8(2), std::min(i8(6), effective));
        u8 eff_target = static_cast<u8>(effective);
        BATTLE_DICE_REASON("hit", eff_target);

        QualityResult result{0, 0, 0};
        roll_each(attacks, [&](u8 die) {
            result.hits += die >= eff_target;
            result.sixes += die == 6;
            result.fives += die == 5;
        });
        return result;
    }

    // Roll defense test
    // Returns wounds (failed saves)
    u32 roll_defense_test(u32 hits, u8 defense, u8 ap, i8 modifier = 0, bool reroll_sixes = false, u8 reroll_min = 0) {
        return roll_defense_test_with_ones(hits, defense, ap, modifier, reroll_sixes, reroll_min).wounds;
    }

    // Roll defense test with ones tracking (for Shred)
    // Returns wounds (failed saves) and count of unmodified 1s
    DefenseResult roll_defense_test_with_ones(u32 hits, u8 defense, u8 ap, i8 modifier = 0, bool reroll_sixes = false, u8 reroll_min = 0) {
        if (reroll_min) {
            DefenseResult result{0,0};
            const int target = std::clamp(int(defense)+ap-modifier,2,6);
            BATTLE_DICE_REASON("block", static_cast<u8>(target));
            for (u32 i=0; i<hits; ++i) {
                auto face = roll_d6();
                if (face >= reroll_min && face >= target) face = roll_d6();
                result.wounds += face < target;
                result.ones += face == 1;
            }
            return result;
        }
        if (hits == 0) return {0, 0};

        // AP increases the target number needed
        i8 effective = static_cast<i8>(defense) + static_cast<i8>(ap) - modifier;
        effective = std::max(i8(2), std::min(i8(6), effective));
        u8 eff_target = static_cast<u8>(effective);
        BATTLE_DICE_REASON("block", eff_target);

        u32 saves = 0, ones = 0, again = 0;
        roll_each(hits, [&](u8 die) {
            ones += die == 1;
            again += die == 6;
            saves += die >= eff_target;
        });
        if (reroll_sixes && again) {
            saves -= again;     // a 6 always blocks, until it is rolled again
            roll_each(again, [&](u8 die) {
                ones += die == 1;
                saves += die >= eff_target;
            });
        }
        return {hits - saves, ones};
    }

    // Roll regeneration (default 5+)
    u32 roll_regeneration(u32 wounds, u8 target = 5) {
        if (wounds == 0) return 0;
        u32 saved = roll_d6_target(wounds, target);
        return wounds - saved;
    }

    // Roll Impact attacks (hits on 2+)
    u32 roll_impact(u32 count) {
        if (count == 0) return 0;
        return roll_d6_target(count, 2);
    }

    // Generate raw 64-bit value (for custom use)
    u64 next() {
        const u64 result = rotl(state[0] + state[3], 23) + state[0];

        const u64 t = state[1] << 17;

        state[2] ^= state[0];
        state[3] ^= state[1];
        state[1] ^= state[2];
        state[0] ^= state[3];

        state[2] ^= t;
        state[3] = rotl(state[3], 45);

        return result;
    }

private:
    std::array<u64, 4> state;
    u64 seed_ = 0;
    bool record_rolls_ = false;
    std::vector<u8> recorded_rolls_;

    // A D6 from 32 random bits: every face is as likely as the others to 1 in a billion.
    static u8 to_face(u64 bits) { return static_cast<u8>((bits >> 32) * 6 >> 32) + 1; }

    // Rolls dice and hands each to `use`. Two to a random number, unless they are recorded.
    template <class F> void roll_each(u32 count, F use) {
#ifdef BATTLE_OUTSIDE_DICE
        if (source) {
            std::vector<u8> faces(count);
            if (count) ask(faces.data(), count);
            for (const u8 face : faces) {
                if (record_rolls_) recorded_rolls_.push_back(face);
                use(face);
            }
            return;
        }
#endif
        if (record_rolls_) [[unlikely]] {
            while (count--) use(roll_d6());
            return;
        }
        for (; count >= 2; count -= 2) {
            const u64 r = next();
            use(to_face(r));
            use(to_face(r << 32));
        }
        if (count) use(to_face(next()));
    }

    void init_state(u64 seed) {
        // Use splitmix64 to initialize state from seed
        u64 z = seed;
        for (int i = 0; i < 4; ++i) {
            z += 0x9e3779b97f4a7c15ULL;
            z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
            z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
            state[i] = z ^ (z >> 31);
        }
    }

    static u64 rotl(u64 x, int k) {
        return (x << k) | (x >> (64 - k));
    }
};

// ==============================================================================
// Thread-Local Dice Roller
// Each thread gets its own seeded instance
// ==============================================================================

inline DiceRoller& get_thread_dice() {
    thread_local DiceRoller roller(
        std::hash<std::thread::id>{}(std::this_thread::get_id()) ^
        static_cast<u64>(reinterpret_cast<uintptr_t>(&roller))
    );
    return roller;
}

// ==============================================================================
// Batch Dice Operations (for SIMD optimization in critical paths)
// ==============================================================================

struct BatchDiceResult {
    std::array<u8, 64> rolls;
    u32 count;
    u32 successes;
    u32 sixes;
};

// Roll up to 64 dice and analyze results (optimized with branchless counting)
inline BatchDiceResult batch_roll_d6(DiceRoller& roller, u32 count, u8 target) {
    BatchDiceResult result{};
    result.count = std::min(count, u32(64));
    result.successes = 0;
    result.sixes = 0;

    for (u32 i = 0; i < result.count; ++i) {
        u8 roll = roller.roll_d6();
        result.rolls[i] = roll;
        result.successes += (roll >= target);
        result.sixes += (roll == 6);
    }

    return result;
}

} // namespace battle
