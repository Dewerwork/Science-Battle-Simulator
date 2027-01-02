#pragma once

// ArmyBattle - a full game of Grimdark Future between two armies (core rules v3.6.1).
//
// 72" x 48" table with terrain, D3+2 objectives, alternating deployment and activations,
// four rounds. Attacks, morale and spell effects use the same code as the duels
// (RegistryCombatResolver, SpellCaster). This file adds what a duel does not have: moving,
// line of sight, joined Heroes, transports, and rules that pick other units. ArmyAI
// (army_ai.hpp) makes the decisions. docs/FULL_GAME.md lists what is simplified.

#include "army/army_ai.hpp"
#include "army/army_state.hpp"
#include "core/single_use.hpp"
#include "engine/dice.hpp"
#include "engine/morale_test.hpp"
#include "engine/registry_combat_resolver.hpp"
#include "engine/spell_caster.hpp"

#include <algorithm>
#include <optional>
#include <array>
#include <cmath>
#include <functional>
#include <ostream>
#include <string>
#include <utility>
#include <vector>

namespace battle {

struct ArmyResult {
    struct UnitResult {
        int side = 0, entry = 0;   // position in the army list
        f64 destroyed = 0;         // enemy points it destroyed
        f64 left = 0;              // share of it left at the end
        int held = 0;              // rounds that ended with it holding an objective
    };
    int objectives[2] = {0, 0};
    f64 points_lost[2] = {0, 0};
    std::vector<UnitResult> units;
    int winner() const { return objectives[0] > objectives[1] ? 0 : objectives[1] > objectives[0] ? 1 : -1; }
};

// A person playing one side. They choose where units deploy, which unit goes next, what
// it does and what it shoots at; the rest is still done for them (see docs/REFEREE.md).
// Every answer is checked. After refuse() says why one can't be done, it is asked for again.
struct ArmyPlayer {
    struct Order {
        Plan::Kind kind = Plan::HOLD;       // IDLE: stay in the transport
        Point to;
        int foe = -1;                       // to Charge
        int board = -1;                     // or the transport to get into
        bool shift = false;                 // Hold: use its free move towards `to` first
        bool cast = false;                  // cast spells and pick its targets now, then ask again what it does
    };
    struct Pick { size_t unit = 0; bool delay = false; };     // delay: pass with its Delayed Action
    struct Options {
        std::array<f64, 3> reach{};         // how far it can Advance, Rush and Charge
        f64 free = 0;                       // inches it can also move before a Hold (Bounding...)
        bool carried = false, can_cast = false;
        std::vector<size_t> boards;         // transports it can get into
        bool aircraft = false;              // it may only Advance
    };
    // Set it aside to Ambush, to Scout? Leave the table to Ambush again? Take it off for its Reinforcement?
    enum class Question { AMBUSH, SCOUT, STRIKE_BACK, LEAVE, WITHDRAW };
    // A unit to start inside `about`, to deploy again, to activate again, to activate now with the Coordinate of `about`.
    enum class Choice { LOAD, REDEPLOY, AGAIN, COORDINATE };
    // Out of Ambush, as a Reinforcement copy, Vanguard's 9", a new unit from Spawn or Split.
    enum class Place { ARRIVE, RETURN, VANGUARD, SPAWN, SPLIT };
    virtual ~ArmyPlayer() = default;
    virtual Pick pick(bool deploying, const std::vector<size_t>& units, const std::vector<size_t>& can_delay) = 0;
    virtual Point spot(size_t unit, f64 depth) = 0;            // where it deploys, within `depth` inches of its edge
    // `to` is the middle of the unit; it goes as far towards it as it can.
    virtual Order order(size_t unit, const Options& options) = 0;
    virtual std::array<int, 2> targets(size_t unit, const std::vector<int>& in_reach) = 0;   // -1: none
    virtual bool agrees(Question question, size_t unit, int foe) = 0;
    virtual int choose(Choice choice, const std::vector<size_t>& units, int about) = 0;         // -1: none (any more)
    // Where a new unit from Spawn or Split can go: how far its middle has to be from the model that brings it.
    struct Around { Point middle; f64 near = 0, far = 0; };
    virtual std::optional<Point> place(Place place, size_t unit, const Around& around) = 0;     // nothing: not now
    virtual void refuse(const std::string& why) = 0;
};

// The units of a game: both armies, then those that Spawn and Split can bring, in this order
// everywhere. `from`: the number of the unit that brings it, or -1.
struct ArmySlot { const ArmyUnit* kit; int side, from; };
inline std::vector<ArmySlot> army_slots(const std::vector<ArmyUnit>& a, const std::vector<ArmyUnit>& b) {
    std::vector<ArmySlot> out;
    for (const auto& u : a) out.push_back({&u, 0, -1});
    for (const auto& u : b) out.push_back({&u, 1, -1});
    for (size_t i = 0; i < out.size(); ++i) {
        const ArmySlot by = out[i];
        for (const auto& u : by.kit->brings) out.push_back({&u, by.side, int(i)});
    }
    return out;
}

class ArmyBattle {
#ifdef BATTLE_TEST_DICE
    friend struct ArmyScenarios;
#endif
public:
    // simple: play that side with the baseline AI. The armies must outlive this.
    ArmyBattle(DiceRoller& dice, const std::vector<ArmyUnit>& a, const std::vector<ArmyUnit>& b,
               std::array<bool, 2> simple = {false, false}, ArmyAI::Memory* memory = nullptr)
        : dice_(dice), combat_(get_default_registry(), dice, nullptr), spells_(dice, nullptr),
          armies_{&a, &b}, odds_(measure(a, b, memory)), ai_{ArmyAI(s_, odds_), ArmyAI(s_, odds_)} {
        for (size_t k : {0u, 1u}) ai_[k].simple = simple[k];
    }
    ArmyBattle(const ArmyBattle&) = delete;
    ArmyBattle& operator=(const ArmyBattle&) = delete;

    ArmyAI& ai(int side) { return ai_[size_t(side)]; }
    std::ostream* trace = nullptr;     // play-by-play
    // Called when a unit starts something, before any dice of it are rolled: "activate", "shoot",
    // "fight", "strike_back", "morale", "cast" or "dangerous", the unit, and the enemy it is aimed at (or -1).
    std::function<void(const char*, int, int)> doing;
    std::function<void(const ArmyState&, size_t)> watch;   // called after every activation with who acted
    bool terrain = true;
    const Table* table = nullptr;      // play on this table, with army 0 at the edge y = 0, not on a random one
    std::array<ArmyPlayer*, 2> players{};
    DiceRoller* guesses = nullptr;     // for trying out spots, when the game's dice are real ones

    ArmyResult play() {
        set_up();
        int first = first_;
        for (s_.round = 1; s_.round <= MAX_ROUNDS; ++s_.round) {
            if (trace) *trace << "\nRound " << s_.round << "\n";
            start_round(first);
            int side = first, finished = -1;
            for (;;) {
                if (!has_move(side)) {
                    if (finished < 0) finished = side;
                    side = !side;
                    if (!has_move(side)) break;
                }
                if (take_turn(side)) side = !side;
                else rested_[size_t(side)] = true;          // nobody left, and no second activation worth it
            }
            first = finished < 0 ? !first : finished;   // whoever finished first starts the next round
            end_round();
        }
        ArmyResult r;
        for (int o : s_.owner) if (o >= 0) ++r.objectives[o];
        for (size_t i = s_.units.size(); i-- > 0;)      // what Spawn and Split brought counts for the unit that has the rule
            if (at(i).from >= 0) at(size_t(at(i).from)).destroyed += at(i).destroyed;
        for (const auto& f : s_.units) {
            if (f.from >= 0) continue;                  // they cost nothing, so there are no points to lose
            const f64 left = f.out() || f.reserve ? 0 : f64(f.left) / f.kit->body.total_wounds();
            r.points_lost[f.side] += f.lost + f.points() * (1 - left);
            r.units.push_back({f.side, f.kit->entry, f.destroyed, left, f.held});
        }
        if (trace) *trace << "\nObjectives " << r.objectives[0] << " - " << r.objectives[1] << ", points lost "
                          << std::lround(r.points_lost[0]) << " - " << std::lround(r.points_lost[1]) << "\n";
        return r;
    }

    const ArmyState& state() const { return s_; }

private:
    DiceRoller& dice_;
    RegistryCombatResolver combat_;
    SpellCaster spells_;
    std::array<const std::vector<ArmyUnit>*, 2> armies_;
    ArmyState s_;
    ArmyAI::OddsTable odds_;
    std::array<ArmyAI, 2> ai_;
    int first_ = 0;
    int acting_ = -1;                     // whose activation it is
    int unmoved_ = -1;                    // who is casting before it moves
    std::array<u8, 2> given_{};           // move and casting Buffs that its squad and its Hero have handed out
    bool prepared_ = false;               // it has done the rest of what comes before attacking
    std::array<int, 2> extra_left_{};     // Inquisitorial Agent and Martial Prowess uses this round
    std::array<bool, 2> rested_{};        // sides that won't use more of them this round
    Unit attacker_, defender_;            // copies with single-use rules switched on
    std::array<Unit, 2> picked_;          // and of the squad and its Hero, see TableState::picked

    static ArmyAI::OddsTable measure(const std::vector<ArmyUnit>& a, const std::vector<ArmyUnit>& b, ArmyAI::Memory* memory) {
        std::vector<const ArmyUnit*> all;
        std::vector<int> side;
        for (const auto& u : army_slots(a, b)) { all.push_back(u.kit); side.push_back(u.side); }
        return ArmyAI::measure(all, side, memory);
    }

    std::vector<Fighter>& units() { return s_.units; }
    Fighter& at(size_t i) { return s_.units[i]; }
    const ArmyAI& mind(size_t i) const { return ai_[size_t(s_.units[i].side)]; }
    int d3() { return (dice_.roll_d6() + 1) / 2; }
    DiceRoller& guess() { return guesses ? *guesses : dice_; }

    std::string name(size_t i) const {
        const auto& f = s_.units[i];
        std::string out = std::string(f.side ? "B" : "A") + std::to_string(f.kit->entry) + " " + std::string(f.kit->body.name.view());
        if (f.kit->part_count > 1) out += " + " + std::string(f.part(1).unit->name.view());
        return out;
    }
    void act(const char* what, size_t i, int foe = -1) {
        if (doing) doing(what, int(i), foe);
    }
    template <class... A> void say(const A&... parts) {
        if (!trace) return;
        *trace << "  ";
        ((*trace << parts), ...);
        *trace << "\n";
    }

    // ==================================================================================
    // Setting up
    // ==================================================================================
    void set_up() {
        if (table) s_.table = *table;
        else s_.table.set_up(dice_, terrain, false);
        s_.round = 1;
        s_.low = 0;
        s_.units.clear();
        for (const auto& slot : army_slots(*armies_[0], *armies_[1])) {
            Fighter f;
            f.kit = slot.kit;
            f.side = slot.side;
            f.from = slot.from;
            reset(f);
            if (f.from >= 0) { f.unborn = true; f.state.rout(); }
            s_.units.push_back(f);
        }
        if (!table) place_objectives();
        s_.owner.assign(s_.table.objectives.size(), -1);
        if (trace) {
            *trace << "Objectives:";
            for (const auto& o : s_.table.objectives) *trace << " (" << std::lround(o.x) << "," << std::lround(o.y) << ")";
            *trace << "\n";
        }
        {
            BATTLE_DICE_NOTE(dice_, nullptr, "Who goes first", "1-3: army A, 4-6: army B");
            first_ = dice_.roll_d6() > 3;     // chooses the edge, deploys first and starts round 1
        }
        if (!table) {
            const auto& chooser = ai_[size_t(first_)];
            const bool high = chooser.simple ? first_ : chooser.edge_value(true) > chooser.edge_value(false);
            s_.low = high ? !first_ : first_;
            say(s_.low ? "Army B" : "Army A", " deploys at the edge y = 0");
        }
        for (int side : {0, 1}) load_transports(side);
        for (size_t i = 0; i < units().size(); ++i) {
            auto& f = at(i);
            f.reserve = f.scout = f.set_aside = false;
            if (f.carrier >= 0 || f.unborn) continue;
            auto* who = players[size_t(f.side)];
            using Q = ArmyPlayer::Question;
            if (f.all(ambushes)) f.reserve = who ? who->agrees(Q::AMBUSH, i, -1) : mind(i).simple || f.kit->body.max_range < mind(i).weights.ambush_range;
            f.scout = !f.reserve;
            if (f.scout && f.all_have(RuleId::Scout)) f.set_aside = !who || who->agrees(Q::SCOUT, i, -1);
        }
        const auto later = [](const Fighter& f) { return f.set_aside; };       // Scouts, once all others are down
        deploy([&](const Fighter& f) { return !later(f); }, 0);
        redeploy();
        deploy(later, 9);
    }

    // After a roll-off the sides place one each in turn.
    void place_objectives() {
        const int count = Table::objective_count(dice_);
        int side = dice_.roll_d6() > 3;
        for (int n = 0; n < count; ++n, side = !side) {
            Point best{-1, -1};
            f64 top = -1e18;
            const int options = ai_[size_t(side)].simple ? 1 : 8;
            for (int k = 0, found = 0; k < 1000 && found < options; ++k) {
                const Point p = Table::random_objective(guess());
                if (!s_.table.free_for_objective(p)) continue;
                ++found;
                const f64 v = ai_[size_t(side)].objective_spot(side, p);
                if (v > top) { top = v; best = p; }
            }
            if (best.x >= 0) s_.table.objectives.push_back(best);
        }
    }

    // A squad and its Hero stay together, so both need a way to Ambush.
    static bool infiltrates(const Unit& u) {
        return u.has_rule(RuleId::Infiltrate) || u.has_rule(RuleId::SurpriseAttack) || u.has_rule(RuleId::InfiltratingPrecisionStrike);
    }
    static bool ambushes(const Unit& u) {
        return infiltrates(u) || u.has_rule(RuleId::Ambush) || u.has_rule(RuleId::RapidAmbush) || u.has_rule(RuleId::AmbushingPiercingShot);
    }

    void reset(Fighter& f) {
        f.own = {};
        f.state.init_from(f.kit->body);
        f.state.table = {};
        f.state.table.on = f.state.table.save_feats = true;
        f.state.table.aircraft = f.kit->aircraft;
        f.state.table.ignores_cover = f.kit->together.ignores_cover;
        s_.refresh(f);
    }

    // Units that gain most from a lift: short-ranged ones, the most expensive first.
    void load_transports(int side) {
        for (size_t t = 0; t < units().size(); ++t) {
            if (at(t).side != side || !at(t).kit->transport || ai_[size_t(side)].simple) continue;
            if (auto* who = players[size_t(side)]) {
                for (;;) {
                    std::vector<size_t> fitting;
                    for (size_t i = 0; i < units().size(); ++i)
                        if (at(i).side == side && !at(i).unborn && at(i).carrier < 0 && !at(i).kit->transport && at(i).kit->size && ArmyState::spaces(at(i)) <= s_.room_in(t)) fitting.push_back(i);
                    const int pick = fitting.empty() ? -1 : chosen_or_none(*who, ArmyPlayer::Choice::LOAD, fitting, int(t));
                    if (pick < 0) break;
                    at(size_t(pick)).carrier = int(t);
                    say(name(size_t(pick)), " starts inside ", name(t));
                }
                continue;
            }
            int space = at(t).kit->transport;
            for (;;) {
                int best = -1;
                for (size_t i = 0; i < units().size(); ++i) {
                    const auto& f = at(i);
                    if (f.side != side || f.unborn || f.carrier >= 0 || !f.kit->size || f.kit->size > space || f.kit->transport ||
                        f.kit->body.max_range > 18 || f.immobile || f.rush >= at(t).rush + 6 ||
                        f.all(ambushes) || f.all_have(RuleId::Scout)) continue;
                    if (best < 0 || f.points() > at(size_t(best)).points()) best = int(i);
                }
                if (best < 0) break;
                at(size_t(best)).carrier = int(t);
                space -= at(size_t(best)).kit->size;
                say(name(size_t(best)), " starts inside ", name(t));
            }
        }
    }

    // Players alternate placing one unit each. `scout` marks the ones still to place.
    template <class F> void deploy(F wanted, f64 forward) {
        for (int side = first_, passed = 0; passed < 2; side = !side) {
            int pick = -1;
            for (size_t i = 0; i < units().size(); ++i) {
                const auto& f = at(i);
                if (f.side != side || !f.scout || !wanted(f)) continue;
                // Cheap units first, so the enemy learns the least.
                if (pick < 0 || f.points() < at(size_t(pick)).points()) pick = int(i);
            }
            if (pick < 0) { ++passed; continue; }
            passed = 0;
            if (auto* who = players[size_t(side)]) {
                std::vector<size_t> waiting;
                for (size_t i = 0; i < units().size(); ++i)
                    if (at(i).side == side && at(i).scout && wanted(at(i))) waiting.push_back(i);
                pick = int(chosen(*who, true, waiting).unit);
            }
            place(size_t(pick), forward);
        }
    }

    void place(size_t i, f64 forward) {
        auto& f = at(i);
        f.scout = false;
        const f64 depth = Table::ZONE + forward;
        if (auto* who = players[size_t(f.side)]) {
            f.at = {-100, -100};
            f.scout = true;                    // not on the table while its spot is asked for
            for (;;) {
                const Point p = who->spot(i, depth);
                const f64 in = s_.deploys_high(f) ? Table::DEPTH - p.y : p.y;
                if (in < f.base || in > std::max(depth - f.radius, f.base) + 1e-6) who->refuse("that is outside the deployment zone");
                else if (!s_.free_spot(f, p)) who->refuse("there is no room for the unit there");
                else if (forward > 0 && near_enemy(f, p, 9, RuleId::Scout)) who->refuse("Scouts deploy over 9\" away from enemies");
                else { f.at = p; f.scout = false; break; }
            }
            say(name(i), " deploys at ", std::lround(f.at.x), ",", std::lround(f.at.y));
            vanguard(i);
            return;
        }
        Point best{-1, -1};
        f64 top = -1e18;
        const int tries = mind(i).simple ? 1 : 14;
        for (int k = 0, found = 0; k < 200 && found < tries; ++k) {
            // Fully inside the zone; huge units may stick out of the back of it.
            f64 y = Table::uniform(guess(), std::min(f.radius, depth - f.radius), depth - f.radius);
            y = std::max(y, f.base);
            const Point p{Table::uniform(guess(), f.radius, Table::WIDTH - f.radius), s_.deploys_high(f) ? Table::DEPTH - y : y};
            f.at = {-100, -100};
            if (!s_.free_spot(f, p) || (forward > 0 && near_enemy(f, p, 9, RuleId::Scout))) continue;
            ++found;
            const f64 v = mind(i).position_value(i, p);
            if (v > top) { top = v; best = p; }
        }
        if (best.x < 0) best = squeeze(f, forward);
        f.at = best;
        say(name(i), " deploys at ", std::lround(best.x), ",", std::lround(best.y));
        vanguard(i);
    }

    // Vanguard: once deployed it may be placed again within 9".
    void vanguard(size_t i) {
        auto& f = at(i);
        if (!f.all_have(RuleId::Fanatic)) return;
        const Point now = f.at;
        // The unit is picked up first, so its old place doesn't matter.
        const auto fault = [&](Point p) -> const char* {
            f.at = {-100, -100};
            const bool room = s_.free_spot(f, p);
            f.at = now;
            return distance(now, p) > 9 + 1e-6 ? "Vanguard places it within 9\"" : !room ? "there is no room for the unit there"
                : near_enemy(f, p, 9, RuleId::Fanatic) ? "Vanguard units are placed over 9\" away from enemies" : nullptr;
        };
        Point to = now;
        if (auto* who = players[size_t(f.side)]) {
            while (const auto p = who->place(ArmyPlayer::Place::VANGUARD, i, {})) {
                const char* why = fault(*p);
                if (!why) { to = *p; break; }
                who->refuse(why);
            }
        } else {
            f64 value = mind(i).position_value(i, now);
            for (int k = 0; k < 24; ++k) {
                const f64 angle = k * 3.14159265358979 / 6, r = k < 12 ? 9 : 5;
                const Point p{now.x + r * std::cos(angle), now.y + r * std::sin(angle)};
                if (fault(p)) continue;
                const f64 v = mind(i).position_value(i, p);
                if (v > value) { value = v; to = p; }
            }
        }
        f.at = to;
        if (distance(now, to) > 1e-6) say(name(i), " is placed at ", std::lround(to.x), ",", std::lround(to.y), " with Vanguard");
    }

    // The zone is nearly full: take the spot with the least overlap.
    Point squeeze(const Fighter& f, f64 forward) {
        Point best{Table::WIDTH / 2, s_.deploys_high(f) ? Table::DEPTH - f.radius : f.radius};
        f64 top = -1e18;
        for (int k = 0; k < 200; ++k) {
            const f64 y = std::max(f.base, Table::uniform(guess(), f.base, Table::ZONE + forward - f.base));
            const Point p{Table::uniform(guess(), f.base, Table::WIDTH - f.base), s_.deploys_high(f) ? Table::DEPTH - y : y};
            f64 room = 1e9;
            for (const auto& g : units()) if (&g != &f && g.on_table()) room = std::min(room, distance(p, g.at) - g.radius - f.radius);
            if (room > top) { top = room; best = p; }
        }
        return best;
    }

    bool near_enemy(const Fighter& f, Point p, f64 inches, RuleId except = RuleId::None) const {
        for (const auto& g : s_.units)
            if (g.side != f.side && g.on_table() && (except == RuleId::None || !g.all_have(except)) &&
                ArmyState::gap(f, p, g, g.at) <= inches) return true;
        return false;
    }

    // Re-Deployment: up to two units go again, now that everyone can be seen. The sides take
    // turns, starting with the one that activates next.
    void redeploy() {
        std::array<int, 2> left{};
        for (const auto& f : units())
            if ((f.on_table() || (f.carrier >= 0 && at(size_t(f.carrier)).on_table())) && f.has(RuleId::ReDeployment)) left[size_t(f.side)] = 2;
        std::vector<bool> again(units().size());
        for (int side = first_; left[0] + left[1] > 0; side = !side) {
            if (!left[size_t(side)]) continue;
            int pick = -1;
            f64 low = 0;
            std::vector<size_t> placed;
            for (size_t i = 0; i < units().size(); ++i) {
                if (at(i).side != side || !at(i).on_table() || again[i]) continue;
                placed.push_back(i);
                if (players[size_t(side)]) continue;
                const f64 v = mind(i).position_value(i, at(i).at) - 0.2 * mind(i).objective_worth();
                if (v < low) { low = v; pick = int(i); }
            }
            if (auto* who = players[size_t(side)]; who && !placed.empty()) pick = chosen_or_none(*who, ArmyPlayer::Choice::REDEPLOY, placed, -1);
            if (pick < 0) { left[size_t(side)] = 0; continue; }
            --left[size_t(side)];
            again[size_t(pick)] = true;
            say(name(size_t(pick)), " is deployed again");
            place(size_t(pick), 0);
        }
    }

    // ==================================================================================
    // Rounds
    // ==================================================================================
    void start_round(int first) {
        for (auto& f : units()) f.done = f.arrived = f.delayed = false;
        rested_ = {};
        // Ambushers arrive one at a time or wait for a later round, starting with the player that activates next.
        for (int side = first, passed = 0; passed < 2; side = !side) {
            int pick = -1;
            for (size_t i = 0; i < units().size() && pick < 0; ++i) {
                const auto& f = at(i);
                if (f.side == side && f.reserve && !f.arrived && (s_.round >= 2 || f.all_have(RuleId::RapidAmbush))) pick = int(i);
            }
            if (pick < 0) { ++passed; continue; }
            passed = 0;
            at(size_t(pick)).arrived = true;                 // tried this round
            arrive(size_t(pick), false);
        }
        for (size_t i = 0; i < units().size(); ++i) if (at(i).returning) arrive(i, true);

        for (int side : {0, 1}) {
            int agents = 0;
            for (const auto& f : units())
                agents += f.side == side && (f.kit->every_part_has(RuleId::InquisitorialAgent) || f.kit->every_part_has(RuleId::MartialProwess));
            extra_left_[size_t(side)] = (agents + 2) / 3;
        }
        for (size_t i = 0; i < units().size(); ++i) {
            auto& f = at(i);
            if (f.out()) continue;
            f.state.spell_tokens = 0;
            for (int p = 0; p < f.kit->part_count; ++p) {
                for (int c = 0; c < f.casters(p); ++c) {
                    u8& tokens = f.own[size_t(p)].tokens[size_t(c)];
                    tokens = static_cast<u8>(std::min(6, tokens + f.caster_level(p)));
                    f.state.spell_tokens = static_cast<u8>(f.state.spell_tokens + tokens);
                }
            }
            if (!f.on_table()) continue;
            // A die for each of them; Honor Code does the same as Steadfast.
            const int steadfast = f.most_have(RuleId::Steadfast) ? f.target_unit().copies(RuleId::Steadfast) : 0;
            for (int n = f.most_have(RuleId::Battleborn) + steadfast; n > 0 && f.state.is_shaken(); --n) {
                BATTLE_DICE_NOTE(dice_, &f.state, n > steadfast ? "Battleborn" : "Steadfast", "stops being Shaken", 4);
                if (dice_.roll_d6() < 4) continue;
                f.state.rally();
                say(name(i), " stops being Shaken");
            }
            f.state.accumulator = static_cast<u8>(std::min(6 * f.holders(RuleId::SpellAccumulator), f.state.accumulator + f.total(RuleId::SpellAccumulator)));
            if (!f.state.is_shaken() && (f.has(RuleId::PiercingGrowth) || f.has(RuleId::DefensiveGrowthAura) ||
                                         f.has(RuleId::FortifiedGrowth) || f.has(RuleId::PrecisionGrowth)))
                f.state.growth = static_cast<u8>(std::min(4, f.state.growth + 1));
        }
    }

    // Ambush, or a Reinforcement copy (within 9" of a table edge).
    void arrive(size_t i, bool copy) {
        auto& f = at(i);
        if (copy) {
            Fighter fresh;             // nothing that lay on the lost unit stays
            fresh.kit = f.kit;
            fresh.side = f.side;
            fresh.from = f.from;
            fresh.done = f.done;
            fresh.destroyed = f.destroyed;
            fresh.lost = f.lost + f.points();
            fresh.held = f.held;
            fresh.copy = fresh.reserve = true;
            f = fresh;
            reset(f);
        }
        f.at = {-100, -100};
        Point best{-1, -1};
        if (auto* who = players[size_t(f.side)]) {
            for (;;) {
                const auto p = who->place(copy ? ArmyPlayer::Place::RETURN : ArmyPlayer::Place::ARRIVE, i, {});
                if (!p) {
                    if (!f.state.redeployed || arrival_spot(i, copy).x < 0) break;
                    who->refuse("it left for one round only, so it has to come back now");
                    continue;
                }
                const char* why = arrival_fault(f, *p, copy);
                if (!why) { best = *p; break; }
                who->refuse(why);
            }
        } else best = arrival_spot(i, copy);
        f.arrived = true;
        if (best.x < 0) {                    // no room, or not yet: Ambushers wait, a copy tries again
            if (copy) { f.lost -= f.points(); f.returning = true; f.reserve = false; f.state.rout(); }
            return;
        }
        f.at = best;
        f.reserve = false;
        f.state.ambushed = !copy;
        say(name(i), copy ? " returns at " : " arrives at ", std::lround(best.x), ",", std::lround(best.y));
        if (!copy) vanguard(i);
    }

    // Why a unit can't come in at p, or nothing.
    const char* arrival_fault(const Fighter& f, Point p, bool copy) const {
        const f64 r = f.radius, edge = std::min({p.x, p.y, Table::WIDTH - p.x, Table::DEPTH - p.y});
        if (edge < r) return "it has to be fully on the table";
        if (copy && edge + r > std::max(9.0, 2 * r + 0.1)) return "it has to be within 9\" of a table edge";
        if (!s_.free_spot(f, p)) return "there is no room for the unit there";
        if (!copy && std::any_of(s_.units.begin(), s_.units.end(), [&](const Fighter& g) {
                return g.side == f.side && g.on_table() && g.has(RuleId::AmbushBeacon) && ArmyState::gap(f, p, g, g.at) <= 6; })) return nullptr;
        if (near_enemy(f, p, f.all(infiltrates) && !copy ? 3 : 9)) return "it is too close to an enemy";
        for (const auto& g : s_.units)
            if (!copy && g.side != f.side && g.on_table() && g.has(RuleId::RepelAmbushers) && ArmyState::gap(f, p, g, g.at) <= 12) return "it is within 12\" of a unit with Repel Ambushers";
        return nullptr;
    }
    Point arrival_spot(size_t i, bool copy) {
        const auto& f = at(i);
        Point best{-1, -1};
        f64 top = -1e18;
        for (int k = 0; k < 60; ++k) {
            Point p;
            if (copy) {
                const f64 along = Table::uniform(guess(), 0, 1), in = Table::uniform(guess(), f.radius, std::max(f.radius + 0.1, 9 - f.radius));
                const int edge = k % 4;
                p = edge < 2 ? Point{along * Table::WIDTH, edge ? in : Table::DEPTH - in} : Point{edge == 2 ? in : Table::WIDTH - in, along * Table::DEPTH};
            } else if (k % 3) {
                const auto& o = s_.table.objectives[size_t(k) % s_.table.objectives.size()];
                p = {o.x + Table::uniform(guess(), -12, 12), o.y + Table::uniform(guess(), -12, 12)};
            } else p = {Table::uniform(guess(), 0, Table::WIDTH), Table::uniform(guess(), 0, Table::DEPTH)};
            if (arrival_fault(f, p, copy)) continue;
            const f64 v = mind(i).position_value(i, p) + 0.6 * mind(i).best_volley(i, p, false, false, nullptr, true).value;
            if (v > top) { top = v; best = p; }
        }
        // Waiting is only worth it while it can still seize something afterwards.
        if (!copy && !f.state.redeployed && !mind(i).simple && s_.round < MAX_ROUNDS - 1 && top < mind(i).weights.wait * mind(i).objective_worth()) return {-1, -1};
        return best;
    }

    void end_round() {
        s_.score_objectives();
        if (trace) {
            *trace << "  End of round, objectives:";
            for (int o : s_.owner) *trace << " " << (o < 0 ? "-" : o ? "B" : "A");
            *trace << "\n";
        }
        for (auto& f : units()) {
            f.state.reset_round_state();
            for (int p = 0; p < f.kit->part_count; ++p) {
                f.own[size_t(p)].ravaged = false;
                if (f.part(p).unit->has_rule(RuleId::CasterGroup)) {     // unspent tokens are lost
                    f.state.spell_tokens = static_cast<u8>(f.state.spell_tokens - f.own[size_t(p)].tokens[0]);
                    f.own[size_t(p)].tokens[0] = 0;
                }
            }
        }
    }

    bool can_repeat(const Fighter& f) const {
        return !rested_[size_t(f.side)] && f.done && f.on_table() && !f.state.extra_used && extra_left_[size_t(f.side)] > 0 &&
            (f.kit->every_part_has(RuleId::InquisitorialAgent) || f.kit->every_part_has(RuleId::MartialProwess));
    }
    bool has_move(int side) const {
        for (const auto& f : s_.units)
            if (f.side == side && ((!f.done && !f.out() && !s_.off_table(f)) || can_repeat(f))) return true;
        return false;
    }

    // Activates one unit. False if the side has only second activations left and wants none.
    bool take_turn(int side) {
        // The most urgent units are looked at closely; the one with the best plan goes.
        const auto& ai = ai_[size_t(side)];
        std::vector<std::pair<f64, size_t>> queue;
        std::vector<size_t> repeats;             // could activate a second time
        for (size_t i = 0; i < units().size(); ++i) {
            const auto& f = at(i);
            if (f.side != side) continue;
            if (can_repeat(f)) repeats.push_back(i);
            if (!f.done && !f.out() && !s_.off_table(f))
                queue.push_back({ai.simple ? f64(dice_.roll_d6()) : ai.urgency(i), i});
        }
        if (auto* who = players[size_t(side)]) {
            std::vector<size_t> ready;
            std::vector<size_t> can_delay;
            for (const auto& entry : queue) {
                ready.push_back(entry.second);
                if (may_delay(entry.second, queue.size())) can_delay.push_back(entry.second);
            }
            ready.insert(ready.end(), repeats.begin(), repeats.end());
            ArmyPlayer::Pick chose;
            if (!queue.empty()) chose = chosen(*who, false, ready, can_delay);
            const int pick = queue.empty() ? chosen_or_none(*who, ArmyPlayer::Choice::AGAIN, ready, -1) : int(chose.unit);
            if (pick < 0) return false;
            if (chose.delay) { delay(size_t(pick)); return true; }
            go(size_t(pick));
            return true;
        }
        if (queue.empty() && ai.simple) {
            if (repeats.empty()) return false;
            go(repeats[0]);
            return true;
        }
        std::sort(queue.begin(), queue.end(), [](const auto& a, const auto& b) { return a.first > b.first || (a.first == b.first && a.second < b.second); });
        // Delayed Action: with nothing urgent to do, let the opponent show their hand.
        if (!ai.simple)
            for (const auto& [urgency, i] : queue)
                if (may_delay(i, queue.size()) && !at(i).state.is_shaken() && urgency < 0.25 * at(i).points()) { delay(i); return true; }
        const size_t look = ai.simple ? 1 : std::min(size_t(ai.weights.look), queue.size());
        int pick = -1;
        Plan plan;
        f64 top = -1e18;
        const auto weigh = [&](size_t i, f64 urgency, f64 least) {
            const Plan p = ai.best_plan(i, extra_inches(at(i), 2));
            // Shaken: it recovers, and can hold objectives again.
            const f64 here = at(i).carrier < 0 ? ai.position_value(i, at(i).at) : 0;
            const f64 more = at(i).done && at(i).state.is_shaken() ? (s_.round < MAX_ROUNDS ? p.score : 0) + std::max(0.0, here) : p.score - here, gain = more + ai.weights.urgency * urgency;
            if (more >= least && gain > top) { top = gain; pick = int(i); plan = p; }
        };
        for (size_t k = 0; k < look; ++k) weigh(queue[k].second, queue[k].first, -1e18);
        // Once a game, so it has to be worth it, but there is nothing to save it for in the end.
        if (!ai.simple) for (const size_t i : repeats) weigh(i, ai.urgency(i), (s_.round < MAX_ROUNDS ? ai.weights.again : 0.02) * at(i).points());
        if (pick < 0) return false;
        go(size_t(pick), &plan);
        return true;
    }
    bool may_delay(size_t i, size_t ready) const {
        const auto& f = s_.units[i];
        return f.has(RuleId::DelayedAction) && !f.delayed && s_.waiting(!f.side) > int(ready);
    }
    void delay(size_t i) {
        at(i).delayed = true;
        say(name(i), " uses Delayed Action");
    }
    // One activation, a unit's second one if it had its first already.
    void go(size_t i, const Plan* plan = nullptr) {
        auto& f = at(i);
        if (f.done) {
            f.state.extra_used = true;
            f.state.is_fatigued = false;
            f.state.reset_spell_attempts();
            --extra_left_[size_t(f.side)];
            say(name(i), " activates again");
        }
        activate(i, plan);
        coordinate(i);
    }

    void coordinate(size_t i) {
        const auto& f = at(i);
        if (!f.on_table() || f.idle || !f.has(RuleId::Coordinate)) return;
        int next = -1;
        f64 top = -1e18;
        std::vector<size_t> near;
        for (size_t j = 0; j < units().size(); ++j) {
            const auto& g = at(j);
            if (j == i || g.side != f.side || g.done || !g.on_table() || ArmyState::gap(f, g) > 12) continue;
            near.push_back(j);
            const f64 u = mind(j).urgency(j);
            if (u > top) { top = u; next = int(j); }
        }
        if (auto* who = players[size_t(f.side)]; who && !near.empty()) next = chosen_or_none(*who, ArmyPlayer::Choice::COORDINATE, near, int(i));
        if (next < 0) return;
        say(name(i), " coordinates ", name(size_t(next)));
        activate(size_t(next));
    }

    // Inches moved outside the action: for Advance, Rush, Charge. See also ArmyState::teleport.
    static bool free_steps(const Fighter& f) {
        return f.all([](const Unit& u) { return u.has_rule(RuleId::Wolfborn) || u.has_rule(RuleId::RapidBlink) || u.has_rule(RuleId::Bounding); });
    }
    static std::array<f64, 3> extra_inches(const Fighter& f, int roll) {
        const f64 step = !free_steps(f) || f.immobile ? 0 : roll + f.all_have(RuleId::Bounding);
        return {step, step, step};
    }

    // ==================================================================================
    // One activation
    // ==================================================================================
    void activate(size_t i, const Plan* planned = nullptr) {
        auto& f = at(i);
        f.done = true;
        acting_ = int(i);
        act("activate", i);
        for (auto& unit : units()) {
            unit.state.scourge = 0;
            unit.state.shot = unit.fought = unit.crossed = false;
            unit.strikers = 255;
            unit.taken = 0;
        }
        f.state.reset_activation_state();
        f.state.activated = true;
        f.state.spells_attempted = 0;
        given_ = {};
        prepared_ = false;
        if (f.all_have(RuleId::ReanimationAura)) reanimate(f);
        if (!f.kit->brings.empty() && bring(i, false)) planned = nullptr;       // think again
        const bool first = std::exchange(f.state.first_activation, false);
        f.idle = f.state.is_shaken();
        if (f.idle) {                         // stays idle, and recovers at the end
            if (f.kit->aircraft && f.on_table()) {
                const Plan plan = players[size_t(f.side)] ? ordered(i, {}) : mind(i).best_plan(i, {});
                if (distance(f.at, plan.to) > 1e-6) say(name(i), " flies on, Shaken, to ", std::lround(plan.to.x), ",", std::lround(plan.to.y));
                move(i, plan);
            } else stay(i);
            finish(i);
            if (!f.out()) {
                f.state.rally();
                say(name(i), " recovers from being Shaken");
            }
            return;
        }
        if (f.on_table() && first && f.has(RuleId::SurpriseAttack)) {
            const int foe = pick_enemy(i, 6, [](const Fighter&) { return true; });
            if (foe >= 0) {
                const int x = f.value(RuleId::SurpriseAttack);
                BATTLE_DICE_NOTE(dice_, &f.state, "Surprise Attack", "is a hit");
                inflict(i, size_t(foe), automatic_hits(i, size_t(foe), dice_.roll_d6_target(u32(x), 2), 1, false));
                if (at(size_t(foe)).out()) planned = nullptr;      // think again
            }
        }
        int roll = 0;
        if (free_steps(f)) {
            BATTLE_DICE_NOTE(dice_, &f.state, f.all_have(RuleId::Bounding) ? "Bounding" : f.all_have(RuleId::Wolfborn) ? "Wolfborn" : f.all_have(RuleId::RapidBlink) ? "Rapid Blink" : "Free move",
                             f.all_have(RuleId::Bounding) ? "extra inches to move: 1-2 is 2, 3-4 is 3, 5-6 is 4" : "extra inches to move: 1-2 is 1, 3-4 is 2, 5-6 is 3");
            roll = d3();
            const bool more = (f.all_have(RuleId::Wolfborn) && (f.all_have(RuleId::EnhancedWolfborn) || f.state.modifiers.use(RuleId::EnhancedWolfborn))) ||
                (f.all_have(RuleId::RapidBlink) && (f.all_have(RuleId::EnhancedRapidBlink) || f.state.modifiers.use(RuleId::EnhancedRapidBlink)));
            if (more) roll += d3();
        }
        const auto extra = extra_inches(f, roll);
        if (!players[size_t(f.side)] && !mind(i).simple && f.on_table()) {
            const u8 had = f.move_buffs;
            hand_out_moves(i, true);
            if (f.move_buffs != had) planned = nullptr;
        }
        Plan plan = players[size_t(f.side)] ? ordered(i, extra) : planned && !roll ? *planned : mind(i).best_plan(i, extra);
        if (!players[size_t(f.side)] && !mind(i).simple && plan.board >= 0) {
            prepare_unmoved(i);                       // nothing of it can be done from inside
            if (f.out()) { finish(i); return; }
        } else if (!players[size_t(f.side)] && casts_first(i, plan)) {
            cast_unmoved(i);
            if (f.out()) { finish(i); return; }
            plan = mind(i).best_plan(i, extra);
        }
        if (f.carrier >= 0) {
            if (plan.kind == Plan::IDLE) return;          // stays inside
            say(name(i), " gets out of ", name(size_t(f.carrier)));
            f.at = at(size_t(f.carrier)).at;
            f.arrived |= at(size_t(f.carrier)).arrived;     // came in with it this round
            f.carrier = -1;
        }
        if (distance(plan.way.to, plan.to) > 1e-9) plan.way = {f.at, {}, plan.to, distance(f.at, plan.to)};
        const bool nearest = plan.kind != Plan::CHARGE || closest_charge(i, size_t(plan.foe), extra[2]);   // before Teleport and Speed Feat are spent
        const bool moving = plan.kind == Plan::ADVANCE || plan.kind == Plan::RUSH || plan.kind == Plan::CHARGE;
        const f64 went = plan.way.length + distance(f.at, plan.way.start);
        const bool feat = moving && ArmyState::feat_ready(f);
        bool feat_needed = false;
        if (feat) {
            auto& used = f.state.resources.speed_feat_used;
            used = true;
            const f64 usual = plan.kind == Plan::ADVANCE ? ArmyState::advance_of(f) + extra[0] : plan.kind == Plan::RUSH ? ArmyState::rush_of(f) + extra[1]
                : ArmyState::charge_of(f, at(size_t(plan.foe))) + extra[2];
            feat_needed = plan.way.length > usual + 1e-6;
            used = !feat_needed;
        }
        if (plan.kind == Plan::CHARGE) {
            // The models at the back may not get close enough to strike.
            const auto& foe = at(size_t(plan.foe));
            const f64 detour = plan.way.length - distance(plan.way.start, plan.to);
            const f64 reach = ArmyState::charge_of(f, foe);
            f.strikers = static_cast<u8>(ArmyState::strikers(f, plan.way.start, foe, (s_.slowed(f, plan.way) ? std::min(6.0, reach) : reach) + extra[2] - detour));
        }
        if (feat) f.state.resources.speed_feat_used = feat_needed;
        if (moving) f.state.modifiers.use(RuleId::Teleport);
        const f64 charged = plan.kind == Plan::CHARGE ? ArmyState::gap(f, at(size_t(plan.foe))) : 0;
        const bool shifts = plan.kind == Plan::HOLD && went > 1e-6;      // Bounding and the like, then a Hold
        if (trace && (plan.kind != Plan::HOLD || shifts))
            say(name(i), shifts ? " moves " : plan.kind == Plan::ADVANCE ? " advances " : plan.kind == Plan::RUSH ? " rushes " : " charges ", std::lround(went * 10) / 10.0,
                "\" to ", std::lround(plan.to.x), ",", std::lround(plan.to.y),
                plan.way.placed ? ", teleporting" : "", plan.way.bent ? ", going around" : "",
                (plan.kind == Plan::RUSH || plan.kind == Plan::CHARGE) && went <= 6.05 + extra[plan.kind == Plan::RUSH ? 1 : 2] &&
                (s_.slowed(f, plan.way.start, plan.way.bent ? plan.way.bend : plan.way.to) || (plan.way.bent && s_.slowed(f, plan.way.bend, plan.way.to)))
                    ? ", held to 6\" by difficult terrain" : "");
        if (moving) move(i, plan);
        else if (shifts) travel(i, plan.way);
        else stay(i);
        if (f.out()) { finish(i); return; }
        if (plan.board >= 0 && at(size_t(plan.board)).on_table()) {
            f.carrier = plan.board;
            say(name(i), " gets into ", name(size_t(plan.board)));
            finish(i);
            return;
        }

        before_attacking(i, plan);
        if (!f.out() && plan.kind == Plan::CHARGE) {
            if (!at(size_t(plan.foe)).out()) fight(i, size_t(plan.foe), charged, nearest);
        } else if (!f.out()) {
            const bool moved = (f.state.moved && plan.kind != Plan::HOLD) || f.kit->aircraft;      // a free move doesn't change the action, and Aircraft never Hold
            const bool allowed = !(f.cumbersome && f.state.moved);
            if (allowed) shoot(i, moved, plan.kind == Plan::RUSH);
        }
        finish(i);
    }

    // The move of an Advance, Rush or Charge, and what it uses up.
    void move(size_t i, const Plan& plan) {
        auto& f = at(i);
        travel(i, plan.way);
        f.state.speed_spell = 0;
        f.state.speed_from = nullptr;
        (plan.kind == Plan::ADVANCE ? f.state.advance_spell : f.state.rush_spell) = 0;
        using namespace army_detail;
        const int spent = SPEED_BUFF | SWIFT_BUFF | (plan.kind == Plan::ADVANCE ? RAPID_ADVANCE_BUFF : plan.kind == Plan::RUSH ? RAPID_RUSH_BUFF : 0);
        f.move_buffs = static_cast<u8>(f.move_buffs & ~spent);
        for (RuleId id : {RuleId::DifficultTerrainDebuff, RuleId::Flying, RuleId::EnhancedLustbound, RuleId::EnhancedScurry}) f.state.modifiers.use(id);
    }

    ArmyPlayer::Pick chosen(ArmyPlayer& who, bool deploying, const std::vector<size_t>& from, const std::vector<size_t>& can_delay = {}) {
        for (;;) {
            const auto pick = who.pick(deploying, from, can_delay);
            const auto& in = pick.delay ? can_delay : from;
            if (std::find(in.begin(), in.end(), pick.unit) != in.end()) return pick;
            who.refuse(pick.delay ? "that unit can't use Delayed Action now" : deploying ? "that unit can't be deployed now" : "that unit can't be activated now");
        }
    }

    int chosen_or_none(ArmyPlayer& who, ArmyPlayer::Choice choice, const std::vector<size_t>& from, int about) {
        for (;;) {
            const int pick = who.choose(choice, from, about);
            if (pick < 0 || std::find(from.begin(), from.end(), size_t(pick)) != from.end()) return std::max(-1, pick);
            who.refuse("that unit can't be picked");
        }
    }

    // What a player wants the unit to do, once it is something the rules allow.
    Plan ordered(size_t i, const std::array<f64, 3>& extra) {
        const auto& f = at(i);
        auto& who = *players[size_t(f.side)];
        for (;;) {
            const std::array<f64, 3> reach{ArmyState::advance_of(f) + extra[0], ArmyState::rush_of(f) + extra[1], f.charge + extra[2]};
            const auto placed = [&](size_t kind) { return reach[kind] + ArmyState::teleport(f, kind == 1); };
            ArmyPlayer::Options options{{placed(0), placed(1), placed(2)}, extra[0], f.carrier >= 0, false, {}};
            options.aircraft = f.kit->aircraft;
            if (options.aircraft) options.reach[1] = options.reach[2] = options.free = 0;
            options.can_cast = !f.idle && f.carrier < 0 && !prepared_ && (cast_value(i, -1) > 0 || has_picks(f));
            Way way;
            for (size_t t = 0; t < units().size(); ++t) if (s_.board_way(i, t, extra, way)) options.boards.push_back(t);
            const auto urge = mind(i).must_attack(i, extra[2]);
            if (urge.any()) options.boards.clear();
            auto order = who.order(i, options);
            if (f.kit->aircraft) {
                if (order.kind == Plan::RUSH || order.kind == Plan::CHARGE || order.board >= 0) { who.refuse("Aircraft may only use Advance actions"); continue; }
                if (order.kind != Plan::ADVANCE) order.to = f.at;       // an Advance of 0"
                order.kind = Plan::ADVANCE;
            }
            if (order.cast) {
                if (!options.can_cast) { who.refuse("it has nothing to cast or to pick now"); continue; }
                prepare_unmoved(i);
                if (f.out()) return {Plan::HOLD, f.at, -1, 0, {f.at, {}, f.at}};
                continue;
            }
            Plan plan{order.kind, f.at, order.foe, 0, {f.at, {}, f.at}};
            if (urge.any() && !(order.kind == Plan::HOLD && !order.shift && urge.shoot >= 0) && !(order.kind == Plan::CHARGE && order.foe == urge.charge)) {
                who.refuse(urge.shoot < 0 ? "Instinctive: it has to Charge the closest enemy" : urge.charge < 0
                    ? "Instinctive: it has to Hold and shoot the closest enemy" : "Instinctive: it has to shoot or Charge the closest enemy");
                continue;
            }
            if (order.board >= 0) {
                if (std::find(options.boards.begin(), options.boards.end(), size_t(order.board)) == options.boards.end()) { who.refuse("it can't get into that transport"); continue; }
                s_.board_way(i, size_t(order.board), extra, plan.way);
                plan.kind = f.cumbersome ? Plan::ADVANCE : Plan::RUSH;
                plan.to = plan.way.to;
                plan.board = order.board;
                plan.foe = -1;
                return plan;
            }
            const bool enemy = order.foe >= 0 && size_t(order.foe) < units().size() && at(size_t(order.foe)).side != f.side && at(size_t(order.foe)).on_table();
            if (order.kind == Plan::CHARGE && !enemy) { who.refuse("that is not an enemy unit on the table"); continue; }
            if (order.kind == Plan::CHARGE && at(size_t(order.foe)).kit->aircraft) { who.refuse("Aircraft can't be charged"); continue; }
            if (f.carrier >= 0) {
                const auto& t = at(size_t(f.carrier));
                const f64 near = t.radius + f.radius, far = s_.exit_reach(f);
                if (order.kind == Plan::IDLE) { plan.to = t.at; return plan; }
                if (order.kind == Plan::ADVANCE) {
                    const f64 d = distance(t.at, order.to);
                    if (d < 1e-6) { who.refuse("pick a spot next to the transport"); continue; }
                    plan.to = ArmyState::toward(t.at, order.to, std::clamp(d, near, far));
                    if (d < near) plan.to = {t.at.x + (order.to.x - t.at.x) * near / d, t.at.y + (order.to.y - t.at.y) * near / d};
                    plan.way = {t.at, {}, plan.to, distance(t.at, plan.to)};
                    if (s_.free_spot_from_transport(f, plan.to, f.carrier)) return plan;
                    who.refuse("there is no room for the unit there");
                } else if (order.kind == Plan::CHARGE && !f.cumbersome) {
                    if (s_.charge_from_transport(i, size_t(order.foe), plan.way)) { plan.to = plan.way.to; return plan; }
                    who.refuse("it can't reach that unit from the transport");
                } else who.refuse("a unit in a transport stays inside, gets out with an Advance, or Charges");
                continue;
            }
            if (order.kind == Plan::HOLD || order.kind == Plan::IDLE) {
                plan.kind = Plan::HOLD;
                if (!order.shift) return plan;
                if (extra[0] <= 0) { who.refuse("it has no free move before a Hold"); continue; }
                if (!s_.way_toward(f, order.to, 0, extra[0], 0, false, plan.way)) { who.refuse("there is no room for the unit there"); continue; }
                plan.to = plan.way.to;
                return plan;
            }
            if (f.immobile) { who.refuse("this unit can't move"); continue; }
            if (order.kind == Plan::CHARGE) {
                if (f.cumbersome) { who.refuse("this unit can't Charge"); continue; }
                if (!s_.charge_way(i, size_t(order.foe), extra[2], plan.way)) { who.refuse("it can't reach that unit"); continue; }
                plan.to = plan.way.to;
                return plan;
            }
            const bool rush = order.kind == Plan::RUSH;
            if (rush && f.cumbersome) { who.refuse("this unit can't Rush"); continue; }
            plan.foe = -1;
            const bool found = s_.way_toward(f, order.to, rush ? ArmyState::rush_of(f) : ArmyState::advance_of(f), extra[rush], ArmyState::teleport(f, rush), true, plan.way);
            plan.to = plan.way.to;
            if (found) return plan;
            who.refuse("the unit can't end there: no room, or another unit is in the way");
        }
    }

    // Activated without moving: dangerous terrain it stands in still hurts.
    void stay(size_t i) {
        auto& f = at(i);
        if (!f.on_table()) return;
        const bool cursed = f.state.modifiers.use(RuleId::DangerousTerrainDebuff);
        if (!ArmyState::flies(f) && (cursed || s_.table.touches(f.at, f.at, f.width, Terrain::DANGEROUS))) dangerous(i, i);
    }

    // Everything that happens once the attacks are done.
    void finish(size_t i) {
        test_the_wounded(i);
        after_attacks(i);
        test_the_wounded(i);                 // Dash through dangerous terrain
        if (watch) watch(s_, i);
    }

    void test_the_wounded(size_t by) {
        for (size_t j = 0; j < units().size(); ++j) {
            if (!at(j).wounded) continue;
            at(j).wounded = false;
            // Units that were in melee don't test for wounds at the end of the activation.
            if (!at(j).out() && !at(j).fought) morale(j, by, false);
        }
    }

    void after_attacks(size_t i) {
        auto& f = at(i);
        if (f.out() || !f.on_table()) return;
        if (f.all_have(RuleId::Dash) && !f.state.dashed && !f.immobile && !f.state.is_shaken()) {
            f.state.dashed = true;
            BATTLE_DICE_NOTE(dice_, &f.state, "Dash", "inches to move: 1-2 is 2, 3-4 is 3, 5-6 is 4");
            travel(i, mind(i).best_shift(i, 1 + d3()));
        }
        // Gone until next round, when it would do more good somewhere else.
        if (f.kit->every_part_has(RuleId::AmbushReDeployment) && !f.state.redeployed && s_.round < MAX_ROUNDS && !f.state.is_shaken() &&
            (players[size_t(f.side)] ? players[size_t(f.side)]->agrees(ArmyPlayer::Question::LEAVE, i, -1)
                : !mind(i).simple && mind(i).position_value(i, f.at) < 0.1 * mind(i).objective_worth())) {
            f.state.redeployed = true;
            f.reserve = true;
            say(name(i), " leaves the table to Ambush");
        }
    }

    // Reinforcement: a unit that just became Shaken is worth more as a fresh copy.
    void withdraw(size_t i) {
        auto& f = at(i);
        if (f.out() || !f.on_table() || !f.state.is_shaken() || !f.kit->every_part_has(RuleId::Reinforcement) || f.copy || s_.round >= MAX_ROUNDS) return;
        if (auto* who = players[size_t(f.side)]; who ? !who->agrees(ArmyPlayer::Question::WITHDRAW, i, -1) : mind(i).simple) return;
        const int before = f.left;
        f.state.rout();
        say(name(i), " is withdrawn");
        settle(-1, i, before);
    }

    // Moves, and rolls for dangerous terrain on the way.
    void step(size_t i, Point to) { step(i, Way{at(i).at, {}, to}); }
    void step(size_t i, const Way& way) {
        auto& f = at(i);
        if (distance(f.at, way.to) < 1e-6) return;
        const bool danger = s_.dangerous_way(f, way);
        f.at = way.to;
        // Rules about units that "didn't move during its activation" only count its own.
        (int(i) == acting_ ? f.state.moved : f.state.moved_before) = true;
        const bool flies = ArmyState::flies(f);
        const bool cursed = f.state.modifiers.use(RuleId::DangerousTerrainDebuff) && !flies;
        if (cursed || danger) dangerous(i, i);
    }

    // A move that may also strike whoever the unit flies over.
    void travel(size_t i, Point to) { travel(i, Way{at(i).at, {}, to}); }
    void travel(size_t i, const Way& way) {
        auto& f = at(i);
        const Point from = way.start, to = way.to;
        step(i, way);
        if (f.out() || f.crossed || distance(from, f.at) < 1e-6 || !ArmyState::flies(f) || f.state.is_shaken()) return;
        bool strikes = false;
        for (u8 w = 0; w < f.kit->body.weapon_count; ++w) strikes |= f.kit->body.weapons[w].has_rule(RuleId::CrossingStrike);
        int dice = 0;                          // X for each model that has it
        for (int p = 0; p < f.kit->part_count; ++p) dice += f.bearers(p, RuleId::CrossingAttack) * f.part(p).unit->get_rule_value(RuleId::CrossingAttack);
        if (!strikes && !dice) return;
        int foe = -1;
        for (size_t j = 0; j < units().size(); ++j)
            if (at(j).side != f.side && at(j).on_table() && segment_distance(from, to, at(j).at) < at(j).radius &&
                (foe < 0 || at(j).points() > at(size_t(foe)).points())) foe = int(j);
        if (foe < 0) return;
        f.crossed = true;
        if (dice) {
            BATTLE_DICE_NOTE(dice_, &f.state, "Crossing Attack", "is a wound");
            inflict(i, size_t(foe), dice_.roll_d6_target(u32(dice), 6));
        }
        if (strikes && !at(size_t(foe)).out()) {
            const int before = at(size_t(foe)).left;
            pick_effect(i, size_t(foe), false);
            for (int p = 0; p < f.kit->part_count; ++p)
                attack(i, size_t(foe), p, [&](UnitView a, UnitView d) { return combat_.resolve_shooting_phased(a, d, 1, true, true); });
            settle(int(i), size_t(foe), before);
            at(size_t(foe)).wounded |= at(size_t(foe)).left < before;
            at(size_t(foe)).state.shot |= at(size_t(foe)).left < before;
        }
    }

    // One die for each wound it would take to destroy the unit; every 1 is a wound.
    void dangerous(size_t i, size_t by) {
        act("dangerous", i);
        const u32 dice = u32(at(i).left);
        BATTLE_DICE_NOTE(dice_, &at(i).state, "Dangerous terrain", "is safe, a 1 is a wound");
        const u32 ones = dice - dice_.roll_d6_target(dice, 2);
        if (ones) say(name(i), " takes ", ones, " wounds from dangerous terrain");
        inflict(by, i, ones);
    }

    // ==================================================================================
    // "Once per activation, before attacking": pick friends or enemies
    // ==================================================================================
    template <class F> int pick_enemy(size_t i, f64 inches, F wanted, int preferred = -1) {
        int best = -1;
        f64 top = -1;
        const auto& f = at(i);
        for (size_t j = 0; j < units().size(); ++j) {
            const auto& g = at(j);
            if (g.side == f.side || !g.on_table() || ArmyState::gap(f, g) > inches || !wanted(g) || !s_.sees(f, g)) continue;
            const f64 v = g.points() * (g.done ? 1 : 1.3) + (int(j) == preferred ? 1e6 : 0);
            if (v > top) { top = v; best = int(j); }
        }
        return best;
    }

    int morale_quality(const Fighter& f) const {
        int q = f.target_unit().quality;
        for (int p = 0; p < f.kit->part_count; ++p)      // its own Hero's
            if (f.alive[size_t(p)] && f.part(p).unit->has_rule(RuleId::Hero)) q = std::min<int>(q, f.part(p).unit->quality);
        for (const auto& g : s_.units) {                  // a friendly Tough(9)+ Hero within 6"
            if (g.side != f.side || &g == &f || !g.on_table() || g.state.is_shaken() || ArmyState::gap(f, g) > 6) continue;
            const Unit* hero = g.hero();
            if (hero && hero->models[g.kit->part_count > 1 ? g.part(1).first : 0].tough >= 9) q = std::min<int>(q, hero->quality);
        }
        return q;
    }
    void ready_for_morale(Fighter& f) {
        f.state.table.morale_quality = static_cast<u8>(morale_quality(f));
        // Bravery Buff adds to the unit's own Bravery, which `grant` can't do.
        f.state.table.morale_bonus = ArmyAI::granted(f.buffs, RuleId::MoraleBoost) && f.target_unit().has_rule(RuleId::MoraleBoost);
    }
    // A Morale Test forced by a special rule.
    bool passes_test(size_t i) {
        auto& f = at(i);
        act("morale", i);
        ready_for_morale(f);
        const bool passed = roll_morale_test(UnitView(&defender_unit(i, -1), &f.state), dice_, nullptr, true);
        use_up(i, 0);
        return passed;
    }

    // Moves an enemy up to 6" in a straight line to where it does the least good.
    void shove(size_t j) {
        auto& g = at(j);
        if (g.immobile || g.state.controlled) return;
        g.state.controlled = true;
        Point worst = g.at;
        f64 low = mind(j).position_value(j, g.at);
        for (int k = 0; k < 24; ++k) {
            const f64 angle = k * 3.14159265358979 / 4, inches = 6 - 2 * (k / 8);
            const Point p{g.at.x + inches * std::cos(angle), g.at.y + inches * std::sin(angle)};
            if (p.x < g.radius || p.y < g.radius || p.x > Table::WIDTH - g.radius || p.y > Table::DEPTH - g.radius || !s_.can_move_to(g, p)) continue;
            const f64 v = mind(j).position_value(j, p);
            if (v < low) { low = v; worst = p; }
        }
        if (distance(worst, g.at) < 0.1) return;
        say(name(j), " is moved away");
        step(j, worst);
    }

    void add_debuff(Fighter& g, RuleId id) {
        ActiveModifier mod(id, 1);
        mod.source = ModifierSource::DEBUFF;
        mod.duration = ModifierDuration::ONE_USE;
        g.state.modifiers.add_modifier(mod);
    }

    // X tokens on one enemy, or one on each of X enemies: whatever more attacks can use.
    bool place_tags(size_t i, int tokens, u8 Fighter::*tags, int target) {
        std::vector<int> picked;
        const auto fresh = [&](const Fighter& g) { return std::find(picked.begin(), picked.end(), int(&g - &at(0))) == picked.end(); };
        for (int g; int(picked.size()) < tokens && (g = pick_enemy(i, 24, fresh, target)) >= 0;) picked.push_back(g);
        if (picked.empty()) return false;
        const auto& first = at(size_t(picked[0]));
        int friends = 0;                         // who can still attack the best one this round
        for (const auto& e : units()) {
            const int reach = std::max(ArmyState::charge_of(e, first), e.kit->body.max_range ? e.kit->body.max_range + ArmyState::advance_of(e) : 0);
            friends += e.side == at(i).side && e.on_table() && (&e == &at(i) || !e.done) && ArmyState::gap(e, first) <= reach;
        }
        const bool spread = int(picked.size()) > std::min(tokens, friends);
        for (int g : picked) {
            u8& n = at(size_t(g)).*tags;
            n = static_cast<u8>(n + (spread ? 1 : tokens));
            if (!spread) break;
        }
        return true;
    }

    // What friends still to act gain if they may shoot at j like Indirect weapons.
    f64 indirect_value(size_t i, size_t j) const {
        const auto& g = s_.units[j];
        if (g.spell_marks.has_rule(RuleId::Indirect)) return 0;
        const bool inside = s_.table.inside(g.at, Terrain::COVER);
        f64 best = 0;
        for (size_t k = 0; k < s_.units.size(); ++k) {
            const auto& f = s_.units[k];
            if (k == i || f.side == g.side || f.done || !f.on_table() || f.state.is_shaken() || !f.kit->body.max_range) continue;
            const int d = ArmyState::range_to(f, f.at, g);
            if (d > f.kit->body.max_range) continue;
            const int seen = s_.visible_spots(f, f.at, g, g.at);
            if (seen > 1 || (seen && inside)) continue;
            f64 wounds = 0;
            for (u8 w = 0; w < f.kit->body.weapon_count; ++w)
                if (!(f.table_rules().indirect >> w & 1) && ArmyAI::weapon_range(f, w, g) >= d) wounds += mind(i).odds(k, j).shot[w] * ArmyAI::alive_share(f, w);
            best = std::max(best, mind(i).hurt_value(j, wounds) * (seen ? 0.25 : 1));    // out of cover, or in sight at all
        }
        return 0.5 * best;
    }

    // Does it have anything to pick friends or enemies for, besides spells?
    static bool has_picks(const Fighter& f) {
        for (RuleId id : {RuleId::Mend, RuleId::PrecisionTag, RuleId::PiercingTag, RuleId::IndirectMark, RuleId::PrecisionTarget, RuleId::PiercingTarget,
                          RuleId::PrecisionSpotter, RuleId::PiercingSpotter, RuleId::MindControl, RuleId::SpellDrain, RuleId::FatigueDebuff, RuleId::MoraleDebuff,
                          RuleId::SpeedDebuff, RuleId::UnwieldyDebuff, RuleId::DifficultTerrainDebuff, RuleId::DangerousTerrainDebuff, RuleId::BreathAttack,
                          RuleId::CastingBuff}) if (f.has(id)) return true;
        for (int p = 0; p < f.kit->part_count; ++p)
            if (f.alive[size_t(p)] && (f.part(p).move_buffs || f.part(p).unit->single_use_count)) return true;
        return false;
    }
    // All of it from where it stands, before its move.
    void prepare_unmoved(size_t i) {
        unmoved_ = int(i);
        before_attacking(i, Plan{Plan::HOLD, at(i).at, -1, 0, {at(i).at, {}, at(i).at}});
        unmoved_ = -1;
    }

    void before_attacking(size_t i, const Plan& plan) {
        if (std::exchange(prepared_, true)) return;
        auto& f = at(i);
        const int target = plan.kind == Plan::CHARGE ? plan.foe : mind(i).best_volley(i, f.at, plan.kind == Plan::HOLD).foe[0];
        // "Once per activation" is for each model that has it: the squad's, and its Hero's.
        const auto times = [&](RuleId id) { return f.holders(id); };
        for (int n = times(RuleId::Mend); n > 0; --n) mend(f);
        if (!f.state.resources.precision_used && f.has(RuleId::PrecisionTag))
            f.state.resources.precision_used = place_tags(i, f.total(RuleId::PrecisionTag), &Fighter::precision_tags, target);
        if (!f.state.resources.piercing_used && f.has(RuleId::PiercingTag))
            f.state.resources.piercing_used = place_tags(i, f.total(RuleId::PiercingTag), &Fighter::piercing_tags, target);
        for (int n = times(RuleId::IndirectMark); n > 0; --n) {
            int best = -1;
            f64 top = 0;
            for (size_t j = 0; j < units().size(); ++j) {
                const auto& g = at(j);
                if (g.side == f.side || !g.on_table() || ArmyState::gap(f, g) > 18 || !s_.sees(f, g)) continue;
                if (const f64 v = indirect_value(i, j); v > top) { top = v; best = int(j); }
            }
            if (best < 0) break;
            ActiveModifier mark(RuleId::Indirect, 1);
            mark.duration = ModifierDuration::ONE_USE;
            at(size_t(best)).spell_marks.add_modifier(mark);
            say(name(i), " marks ", name(size_t(best)), " for Indirect shots");
        }
        if (f.has(RuleId::PrecisionTarget) && !f.state.resources.precision_used)
            for (int n = f.total(RuleId::PrecisionTarget); n > 0; --n) {
                const int g = pick_enemy(i, 18, [](const Fighter& e) { return !e.precision_target; }, target);
                if (g >= 0) at(size_t(g)).precision_target = f.state.resources.precision_used = true;
            }
        if (f.has(RuleId::PiercingTarget) && !f.state.resources.piercing_used)
            for (int n = f.total(RuleId::PiercingTarget); n > 0; --n) {
                const int g = pick_enemy(i, 18, [](const Fighter& e) { return !e.piercing_target; }, target);
                if (g >= 0) at(size_t(g)).piercing_target = f.state.resources.piercing_used = true;
            }
        for (const bool precision : {true, false}) {
            for (int n = f.bearers(precision ? RuleId::PrecisionSpotter : RuleId::PiercingSpotter); n > 0; --n) {   // one try each
                const int g = pick_enemy(i, 30, [](const Fighter&) { return true; }, target);
                BATTLE_DICE_NOTE(dice_, &f.state, precision ? "Precision Spotter" : "Piercing Spotter", "marks the target", 4);
                if (g >= 0 && dice_.roll_d6() >= 4) ++(precision ? at(size_t(g)).precision_spots : at(size_t(g)).piercing_spots);
            }
        }
        for (int n = times(RuleId::MindControl); n > 0; --n) {
            const int g = pick_enemy(i, 18, [&](const Fighter& e) {
                return !e.state.controlled && !e.immobile && !e.kit->aircraft && std::any_of(s_.table.objectives.begin(), s_.table.objectives.end(),
                    [&](Point o) { return ArmyState::at_objective(e, e.at, o); });
            });
            if (g >= 0 && g != plan.foe && !passes_test(size_t(g))) shove(size_t(g));
        }
        for (int n = times(RuleId::SpellDrain); n > 0; --n) {
            const int g = pick_enemy(i, 18, [](const Fighter& e) { return e.state.spell_tokens > 0; });
            if (g >= 0 && !passes_test(size_t(g))) at(size_t(g)).drain(2);
        }
        for (int n = times(RuleId::FatigueDebuff); n > 0; --n) {
            const int g = pick_enemy(i, 18, [](const Fighter& e) { return !e.state.is_fatigued; }, plan.foe);
            if (g >= 0 && !passes_test(size_t(g))) at(size_t(g)).state.is_fatigued = true;
        }
        for (int n = times(RuleId::MoraleDebuff); n > 0; --n) {
            const int g = pick_enemy(i, 18, [](const Fighter& e) { return !(e.state.morale_penalty & 1); }, target);
            if (g >= 0) at(size_t(g)).state.morale_penalty |= 1;
        }
        for (int n = times(RuleId::SpeedDebuff); n > 0; --n) {
            const int g = pick_enemy(i, 18, [](const Fighter& e) { return e.state.speed_spell > -2; });
            if (g >= 0) at(size_t(g)).state.speed_spell = static_cast<i8>(at(size_t(g)).state.speed_spell - 2);
        }
        for (RuleId id : {RuleId::UnwieldyDebuff, RuleId::DifficultTerrainDebuff, RuleId::DangerousTerrainDebuff}) {
            if (!f.has(id)) continue;
            const int g = pick_enemy(i, 18, [&](const Fighter& e) { return !e.state.modifiers.has_rule(id); });
            if (g >= 0) add_debuff(at(size_t(g)), id);
        }
        for (int p = 0; p < f.kit->part_count; ++p)
            if (f.alive[size_t(p)]) hand_out(i, *f.part(p).unit, target);
        hand_out_moves(i, int(i) == unmoved_);
        hand_out_moves(i, false);
        cast_spells(i, target);
        if (!f.out() && f.has(RuleId::BreathAttack)) {
            const int g = pick_enemy(i, 6, [](const Fighter&) { return true; }, target);
            BATTLE_DICE_NOTE(dice_, &f.state, "Breath Attack", "hits", 2);
            if (g >= 0 && dice_.roll_d6() >= 2) {
                auto& e = at(size_t(g));
                inflict(i, size_t(g), automatic_hits(i, size_t(g), std::min<u32>(3, e.state.alive_count), 1, false));
            }
        }
    }

    static bool shared_by_attackers(size_t rule) { return single_use_rules[rule].used_by != USE_ATTACKED; }

    // Single-use Buffs go to a friend within 12", Marks and Debuffs to an enemy within 18".
    void hand_out(size_t i, const Unit& bearer, int target) {
        auto& f = at(i);
        for (u8 k = 0; k < bearer.single_use_count; ++k)
            for (int n = std::min(bearer.single_use_by[k], f.state.alive_count); n > 0; --n) hand_out(i, bearer.single_use[k], target);
    }
    void hand_out(size_t i, size_t id, int target) {
        auto& f = at(i);
        const auto& rule = single_use_rules[id];
        const u64 bit = u64(1) << id;
        if (rule.on_enemy) {
            // A mark is for attackers; a debuff hinders an enemy that still has to act.
            const int g = pick_enemy(i, 18, [&](const Fighter& e) { return !(e.marks & bit); }, shared_by_attackers(id) ? target : -1);
            if (g >= 0) at(size_t(g)).marks |= bit;
            return;
        }
        constexpr u32 SHOOTING = USE_SHOOT | USE_SHOOT_FAR | USE_RUSH_SHOT, FIGHTING = USE_MELEE | USE_CHARGE;
        const bool attack = rule.used_by & (USE_ATTACK | SHOOTING | FIGHTING | USE_SLAY);
        int best = -1;
        f64 top = 0;
        for (size_t j = 0; j < units().size(); ++j) {
            const auto& g = at(j);
            if (g.side != f.side || !g.on_table() || (g.buffs & bit)) continue;
            if (!in_buff_range(f, g)) continue;
            const auto type = g.kit->body.ai_type;
            if ((rule.used_by & SHOOTING && type == AIType::Melee) || (rule.used_by & FIGHTING && type == AIType::Shooting)) continue;
            f64 v = attack ? g.points() * (j == i ? 1.2 : g.done ? 0.3 : 1) : 1 + mind(j).expected_loss(j, g.at);
            if (g.state.is_shaken()) v *= 0.2;
            if (v > top) { top = v; best = int(j); }
        }
        if (best >= 0) at(size_t(best)).buffs |= bit;
    }

    // Is g close enough for f's "friendly unit within 12"" rules?
    static bool in_buff_range(const Fighter& f, const Fighter& g) {
        const bool extended = f.has(RuleId::ExtendedBuffRange) && f.hero() && g.has(RuleId::ExtendedBuffRange);
        return &f == &g || ArmyState::gap(f, g) <= (extended ? 24 : 12);
    }
    // Speed Buff and the like, to the friend with the most still to gain from moving. Casting
    // Buff to the caster that casts next. `early`: before its own move, so it can have them itself,
    // and only for those that still get all of it; the rest once it has moved.
    void hand_out_moves(size_t i, bool early) {
        for (int p = 0; p < at(i).kit->part_count; ++p) if (at(i).alive[size_t(p)]) hand_out_moves(i, at(i).part(p), given_[size_t(p)], early);
    }
    void hand_out_moves(size_t i, const ArmyUnit::Part& bearer, u8& given, bool early) {
        using namespace army_detail;
        constexpr u8 CASTING = 128;
        static_assert(!((SPEED_BUFF | RAPID_RUSH_BUFF | RAPID_ADVANCE_BUFF | SWIFT_BUFF) & CASTING));
        const auto& f = at(i);
        for (const u8 buff : {SPEED_BUFF, RAPID_RUSH_BUFF, RAPID_ADVANCE_BUFF, SWIFT_BUFF}) {
            if (!(bearer.move_buffs & buff & ~given)) continue;
            Fighter* best = nullptr;
            f64 top = 0;
            for (auto& g : units()) {
                if (g.side != f.side || !g.on_table() || (g.move_buffs & buff) || g.immobile || !in_buff_range(f, g)) continue;
                if (buff == SWIFT_BUFF && (!g.has(RuleId::Slow) || g.has(RuleId::Swift))) continue;
                if (buff == RAPID_RUSH_BUFF && g.cumbersome) continue;
                if (early && (g.state.is_shaken() || (g.done && &g != &f))) continue;
                f64 v = g.points() * (g.done && !(early && &g == &f) ? 0.3 : 1) * (g.state.is_shaken() ? 0.2 : 1);
                if (buff != RAPID_ADVANCE_BUFF && g.kit->body.ai_type == AIType::Shooting) v *= 0.5;
                if (v > top) { top = v; best = &g; }
            }
            if (!best) continue;
            best->move_buffs = static_cast<u8>(best->move_buffs | buff);
            given |= buff;
        }
        if (!bearer.unit->has_rule(RuleId::CastingBuff) || (given & CASTING)) return;
        Fighter* best = nullptr;
        f64 top = 0;
        for (auto& g : units()) {
            if (g.side != f.side || !g.on_table() || g.casting_buff || !g.state.is_caster() || g.state.is_shaken() || !in_buff_range(f, g)) continue;
            const f64 v = g.state.spell_tokens + (&g == &f ? 6 : 0) + (g.done ? 0 : 3) + 0.1;
            if (v > top) { top = v; best = &g; }
        }
        if (!best) return;
        best->casting_buff = true;
        given |= CASTING;
    }

    // Removes D3 wounds from the most wounded friendly model within 3".
    void mend(const Fighter& f) {
        Fighter* who = nullptr;
        u8 model = 0;
        for (auto& g : units()) {
            if (g.side != f.side || !g.on_table() || ArmyState::gap(f, g) > 3) continue;
            for (u8 m = 0; m < g.kit->body.model_count; ++m)
                if (g.state.models[m].is_alive() && g.kit->body.models[m].tough > 1 && g.state.models[m].wounds_taken &&
                    (!who || g.state.models[m].wounds_taken > who->state.models[model].wounds_taken)) { who = &g; model = m; }
        }
        if (!who) return;
        auto& m = who->state.models[model];
        BATTLE_DICE_NOTE(dice_, &f.state, "Mend", "wounds to heal: 1-2 is 1, 3-4 is 2, 5-6 is 3");
        m.wounds_taken = static_cast<u8>(std::max(0, m.wounds_taken - d3()));
        if (!m.wounds_taken) m.state = ModelState::Healthy;
        s_.refresh(*who);
    }

    // One die for each lost wound; every 5+ restores one, wounded models first.
    void reanimate(Fighter& f) {
        const auto& body = f.kit->body;
        u32 lost = 0;
        for (u8 m = 0; m < body.model_count; ++m) lost += f.state.models[m].wounds_taken;
        BATTLE_DICE_NOTE(dice_, &f.state, "Reanimation", "brings back a wound");
        u32 back = dice_.roll_d6_target(lost, 5);
        for (const bool dead : {false, true})
            for (u8 m = 0; m < body.model_count && back; ++m) {
                auto& s = f.state.models[m];
                if (s.is_alive() == dead) continue;
                while (back && s.wounds_taken) { --s.wounds_taken; --back; }
                s.state = s.wounds_taken ? ModelState::Wounded : ModelState::Healthy;
            }
        s_.refresh(f);
    }

    // ==================================================================================
    // Spells
    // ==================================================================================
    // Tokens that other casters within 18" of unit i put into a roll of its caster (p, c), which
    // has `bonus` already. Casters of i itself can help, and everyone can use the Spell
    // Accumulators of their friends. `robbed`: the unit that would lose 2 tokens to this spell,
    // and may not spend those to stop it.
    int meddling(size_t i, int p, int c, int bonus, int robbed = -1) {
        const bool last = s_.round == MAX_ROUNDS;
        // What someone can do without: whoever has cast already has no better use for tokens this round.
        const auto spare = [&](int tokens, bool still_casts) { return std::max(0, still_casts ? tokens - 3 : last ? tokens : std::min(2, tokens)); };
        const auto side = [&](bool friends, int most) {
            int sum = 0;
            for (size_t g = 0; g < units().size() && sum < most; ++g) {
                auto& u = at(g);
                if ((u.side == at(i).side) != friends || !u.on_table() || !u.state.is_caster() || ArmyState::gap(at(i), u) > 18) continue;
                int want = friends ? 1 : most - sum;
                if (g != i) {
                    const int own = std::min(want, spare(u.state.spell_tokens - (int(g) == robbed ? 2 : 0), !u.done));
                    u.take_tokens(own);
                    sum += own;
                    want -= own;
                } else {
                    bool other = false;
                    for (int q = 0; q < u.kit->part_count; ++q)
                        for (int k = 0; k < u.casters(q); ++k) {
                            if (q == p && k == c) continue;
                            other = true;
                            const int own = std::min(want, spare(u.own[size_t(q)].tokens[size_t(k)], q < p || (q == p && k < c)));      // the Hero casts first
                            if (own <= 0) continue;
                            u.own[size_t(q)].tokens[size_t(k)] = static_cast<u8>(u.own[size_t(q)].tokens[size_t(k)] - own);
                            u.state.spell_tokens = static_cast<u8>(u.state.spell_tokens - own);
                            sum += own;
                            want -= own;
                        }
                    if (!other) continue;                     // nobody can help themselves
                }
                for (size_t j = 0; j < units().size() && want > 0; ++j) {
                    auto& store = at(j);
                    if (j == g || store.side != u.side || !store.on_table() || store.state.is_shaken() || !store.state.accumulator || ArmyState::gap(u, store) > 12) continue;
                    const bool needed = std::any_of(units().begin(), units().end(), [&](const Fighter& e) {
                        return e.side == u.side && e.on_table() && e.state.is_caster() && (!e.done || &e == &at(i)) && ArmyState::gap(e, store) <= 12; });
                    const int n = std::min(want, spare(store.state.accumulator, needed));
                    store.state.accumulator = static_cast<u8>(store.state.accumulator - n);
                    sum += n;
                    want -= n;
                }
            }
            return sum;
        };
        // It works on 4+ at best 2+ and at worst 6+.
        const int help = side(true, 2 - bonus);
        return help - side(false, 2 + bonus + help);
    }

    // The Hero, a Caster Group he leads and both casters of a combined unit each have their own
    // tokens and their own tries.
    void cast_spells(size_t i, int target) {
        auto& f = at(i);
        if (f.state.cast_window) return;
        f.state.cast_window = true;
        for (int p = f.kit->part_count - 1; p >= 0; --p)
            for (int c = f.casters(p) - 1; c >= 0; --c)
                if (!f.out() && c < f.casters(p) && f.caster_level(p)) cast_as(i, p, c, target);
    }
    struct SpellChoice { int spell = -1; std::vector<size_t> on; size_t from = 0; f64 value = 0; };
    // The spell this caster gets most out of now. `stores`: the units whose tokens it can use.
    SpellChoice best_spell(size_t i, int p, int c, int target, std::vector<size_t>* stores = nullptr) const {
        SpellChoice best;
        const auto& f = s_.units[i];
        const FactionSpellList* book = SpellRegistry::instance().get_faction_spells(f.part(p).unit->faction.view());
        if (!book) return best;
        // Other units can hold tokens (Spell Accumulator) or be cast through (Spell Conduit).
        std::vector<size_t> sources{i};
        int tokens = f.own[size_t(p)].tokens[size_t(c)];
        if (stores) stores->clear();
        for (size_t j = 0; j < s_.units.size(); ++j) {
            const auto& g = s_.units[j];
            if (j == i || g.side != f.side || !g.on_table() || g.state.is_shaken() || ArmyState::gap(f, g) > 12) continue;
            if (g.state.accumulator && stores) stores->push_back(j);
            tokens += g.state.accumulator;
            if (g.has(RuleId::SpellConduit)) sources.push_back(j);
        }
        for (u8 k = 0; k < book->spell_count; ++k) {
            const SpellDef* spell = book->get_spell(k);
            if (!spell || spell->cost > tokens || f.state.is_spell_attempted(k) || !playable(*spell)) continue;
            for (size_t from : sources) {
                std::vector<std::pair<f64, size_t>> options;
                for (size_t j = 0; j < s_.units.size(); ++j) {
                    const f64 v = spell_value(*spell, i, from, j, target);
                    if (v > 0) options.push_back({v, j});
                }
                std::sort(options.begin(), options.end(), std::greater<>());
                if (options.size() > spell->target_limit) options.resize(std::max<size_t>(1, spell->target_limit));
                f64 v = 0;
                for (const auto& o : options) v += o.first;
                if (from != i) v *= 1.2;               // +1 to cast
                if (v <= best.value) continue;
                best = {k, {}, from, v};
                for (const auto& o : options) best.on.push_back(o.second);
            }
        }
        return best;
    }
    // What the first spell of each of its casters is worth from where it stands.
    f64 cast_value(size_t i, int target) const {
        const auto& f = s_.units[i];
        f64 sum = 0;
        if (!f.on_table() || !f.state.is_caster()) return 0;
        for (int p = 0; p < f.kit->part_count; ++p)
            for (int c = 0; c < f.casters(p); ++c) if (f.caster_level(p)) sum += best_spell(i, p, c, target).value;
        return sum;
    }
    // Spells come before the attacks, so also before the move: better when it moves out of
    // range or sight, or when a spell lets it move further.
    bool casts_first(size_t i, const Plan& plan) {
        auto& f = at(i);
        if (mind(i).simple || !f.on_table() || !f.state.is_caster() || f.state.cast_window || distance(f.at, plan.to) < 1e-6) return false;
        const Point here = f.at;
        unmoved_ = int(i);
        const f64 now = cast_value(i, plan.foe);
        unmoved_ = -1;
        if (now <= 0) return false;
        if (plan.board >= 0) return true;
        f.at = plan.to;
        const f64 then = cast_value(i, plan.foe);
        f.at = here;
        return now > 1.1 * then;
    }
    void cast_unmoved(size_t i) {
        unmoved_ = int(i);
        cast_spells(i, mind(i).best_volley(i, at(i).at, true).foe[0]);
        unmoved_ = -1;
    }
    void cast_as(size_t i, int p, int c, int target) {
        auto& f = at(i);
        act("cast", i);
        const Unit* caster = f.part(p).unit;
        f.state.spells_attempted = 0;
        const FactionSpellList* book = SpellRegistry::instance().get_faction_spells(caster->faction.view());
        if (!book) return;
        bool amplifier = caster->has_rule(RuleId::SpellAmplifier);
        for (u8 w = 0; w < caster->weapon_count; ++w) amplifier |= caster->weapons[w].count && caster->weapons[w].has_rule(RuleId::SpellAmplifier);
        std::vector<size_t> stores;
        for (;;) {
            const SpellChoice best = best_spell(i, p, c, target, &stores);
            if (best.spell < 0) return;
            const SpellDef& spell = *book->get_spell(u8(best.spell));
            f.state.mark_spell_attempted(u8(best.spell));
            int due = spell.cost;
            for (size_t j : stores) {
                const int part = std::min<int>(due, at(j).state.accumulator);
                at(j).state.accumulator = static_cast<u8>(at(j).state.accumulator - part);
                due -= part;
            }
            u8& mine = f.own[size_t(p)].tokens[size_t(c)];
            mine = static_cast<u8>(mine - due);
            f.state.spell_tokens = static_cast<u8>(f.state.spell_tokens - due);
            int bonus = amplifier + std::exchange(f.casting_buff, false) + (best.from != i);
            bonus += meddling(i, p, c, bonus, spell.drain ? int(best.on[0]) : -1);
            BATTLE_DICE_NOTE(dice_, &f.state, spell.name.view(), "casts the spell", std::clamp(4 - bonus, 2, 6));
            const bool works = dice_.roll_d6() >= std::clamp(4 - bonus, 2, 6);
            say(name(i), " casts ", spell.name.view(), " on ", name(best.on[0]), works ? "" : ", which fails");
            if (works) for (size_t j : best.on) if (!at(j).out()) resolve_spell(spell, i, best.from, j, *caster);
            if (c >= f.casters(p)) return;
        }
    }

    static bool playable(const SpellDef& s) {
        return s.ap_modifier || s.drain || s.extra_range || s.morale_modifier || s.effect_type == SpellEffectType::Movement || s.is_direct_damage() ||
            s.grants_rule != RuleId::None || s.hit_modifier || s.defense_modifier || s.effect_type == SpellEffectType::Morale;
    }

    // Rough worth of a spell on unit j, 0 if it can't be the target.
    f64 spell_value(const SpellDef& spell, size_t i, size_t from, size_t j, int target) const {
        const auto& f = s_.units[i];
        const auto& source = s_.units[from];
        const auto& g = s_.units[j];
        if (!g.on_table() || (g.side == f.side) != spell.targets_self()) return 0;
        if (j != from && ArmyState::gap(source, g) > spell.range) return 0;
        if (j != from && std::string_view(spell.wording).find("line of sight") != std::string_view::npos && !s_.sees(source, g)) return 0;
        if (spell.prerequisite != RuleId::None && spell.targets_self() && !g.has(spell.prerequisite)) return 0;
        const f64 worth = g.points() * (g.done ? 0.4 : 1);
        if (spell.targets_self()) {
            if (g.state.is_shaken() || g.state.modifiers.has_rule(spell.grants_rule)) return 0;
            const bool speed = spell.speed > 0 || spell.advance || spell.rush;
            if (speed && g.done && int(j) != unmoved_) return 0;
            return 0.03 * worth + 4 * spell.cost;
        }
        if (spell.is_direct_damage()) {
            const auto& r = spell.hit_rules;
            const Unit& e = g.target_unit();
            const f64 hits = f64(spell.hits) * (r.has_surge ? 7. / 6 : 1) * (r.has_blast && !spell.target_model ? std::min<int>(r.blast_value, g.state.alive_count) : 1);
            const f64 deadly = r.has_deadly ? std::min<int>(r.deadly_value, e.models[0].tough) : 1;
            return 0.5 * mind(i).hurt_value(j, hits * std::clamp(g.defense() + r.ap - 1, 1, 5) / 6. * deadly);
        }
        if (spell.drain) return g.state.spell_tokens ? 8 * g.state.spell_tokens : 0;
        if (spell.effect_type == SpellEffectType::Morale) return g.state.is_shaken() ? 0 : 0.1 * worth;
        if (spell.push) return g.state.controlled || g.immobile || int(j) == target ? 0 : 0.05 * g.points();
        const bool mark = std::string_view(spell.wording).find("friendly units") != std::string_view::npos;
        if (spell.grants_rule == RuleId::Indirect) return indirect_value(i, j);
        if (mark) return g.spell_marks.has_rule(spell.grants_rule) ? 0 : 0.03 * g.points() * (int(j) == target ? 2 : 0.6) + 3 * spell.cost;
        return (spell.grants_rule != RuleId::None && g.state.modifiers.has_rule(spell.grants_rule)) || g.state.is_shaken() ? 0 : 0.03 * worth + 3 * spell.cost;
    }

    void resolve_spell(const SpellDef& spell, size_t i, size_t from, size_t j, const Unit& caster) {
        auto& g = at(j);
        SpellCastResult result;
        const i8 inches = static_cast<i8>(std::ceil(ArmyState::gap(at(from), g)));
        read_ground(g);
        const Unit& body = defender_unit(j, -1);
        UnitView on(&body, &g.state);
        if (spell.targets_self()) {                    // the friend gets what a duel gives the caster
            spells_.apply_spell_effect(on, on, spell, result, true, inches);
            return;
        }
        UnitSimState shared;                           // effects for whoever attacks this enemy next
        shared.init_from(caster);
        UnitView by(&caster, &shared);
        const int before = g.left;
        ready_for_morale(g);
        const bool hits = spell.is_direct_damage(), guarded = hits && RegistryCombatResolver::stationary_target(on);
        g.state.table.weaker = hits && ArmyAI::granted(g.marks, RuleId::DefenseDebuff);
        spells_.apply_spell_effect(by, on, spell, result, true, inches);
        if (std::exchange(g.state.table.weaker, false)) spend_defense_debuff(g);
        g.sync_tokens();
        shared.modifiers.for_active([&](ActiveModifier& m) { g.spell_marks.add_modifier(m); });
        if (shared.shooting_ap) g.spell_ap = shared.shooting_ap;
        g.spell_range = std::max(g.spell_range, shared.range_spell);
        s_.refresh(g);
        settle(int(i), j, before);
        g.wounded |= g.left < before;
        use_up(j, guarded ? u32(USE_GUARDED) : 0u);
        if (result.self_wounds) {                      // Hazardous: "this model takes one wound", the caster
            const auto& kit = *at(i).kit;
            const bool joined = kit.part_count > 1 && (&caster == kit.parts[1].unit || &caster == kit.alone[1].unit);
            inflict(i, i, result.self_wounds, joined ? static_cast<i8>(kit.parts[1].first) : i8(-1));
        }
        if (g.state.push_pending) {
            g.state.push_pending = false;
            if (!g.out()) shove(j);
        }
    }

    // ==================================================================================
    // Attacks
    // ==================================================================================
    static void grant(Unit& u, u64 rules) {
        for (size_t id = 0; id < single_use_rules.size(); ++id) {
            if (!(rules >> id & 1)) continue;
            const auto& rule = single_use_rules[id];
            if (rule.scope == SingleUseScope::Unit) {
                if (!u.has_rule(rule.grants)) u.add_rule(rule.grants);
                continue;
            }
            for (u8 w = 0; w < u.weapon_count; ++w)
                if ((rule.scope == SingleUseScope::AllWeapons || u.weapons[w].is_melee()) && !u.weapons[w].has_rule(rule.grants))
                    u.weapons[w].add_rule(rule.grants);
        }
    }
    static u64 attacked_bits() {
        u64 bits = 0;
        for (size_t id = 0; id < single_use_rules.size(); ++id) if (!shared_by_attackers(id)) bits |= u64(1) << id;
        return bits;
    }
    const Unit& attacker_unit(size_t x, int p, size_t y) {
        const Unit& u = *at(x).part(p).unit;
        const u64 rules = at(x).buffs | (at(y).marks & ~attacked_bits());
        if (!rules) return u;
        attacker_ = u;
        grant(attacker_, rules);
        return attacker_;
    }
    // x: who attacks it, or -1. An attacker's Precision or Piercing Debuff protects its target.
    const Unit& defender_unit(size_t y, int x) {
        const Unit& u = at(y).target_unit();
        const u64 rules = at(y).buffs | (x < 0 ? 0 : at(size_t(x)).marks & attacked_bits());
        auto& picked = at(y).state.table.picked;
        picked = {};
        if (at(y).alive[0] && at(y).alive[1])
            for (size_t p : {0u, 1u}) {
                picked[p] = at(y).part(int(p)).unit;
                if (!rules) continue;
                picked_[p] = *picked[p];
                grant(picked_[p], rules);
                picked[p] = &picked_[p];
            }
        if (!rules) return u;
        defender_ = u;
        grant(defender_, rules);
        return defender_;
    }
    static void spend_defense_debuff(Fighter& g) {
        for (size_t id = 0; id < single_use_rules.size(); ++id) if (single_use_rules[id].grants == RuleId::DefenseDebuff) g.marks &= ~(u64(1) << id);
    }
    static u64 used(u64 bits, u32 events) {
        for (size_t id = 0; id < single_use_rules.size(); ++id)
            if ((bits >> id & 1) && (single_use_rules[id].used_by & events)) bits &= ~(u64(1) << id);
        return bits;
    }
    void use_up(size_t i, u32 events) {
        events |= at(i).state.single_use_events;
        at(i).state.single_use_events = 0;
        at(i).buffs = used(at(i).buffs, events);
    }
    // x attacked y: `own` events for the attacker's rules, `theirs` for the target's.
    void use_up(size_t x, size_t y, u32 own, u32 theirs) {
        own |= at(x).state.single_use_events;
        use_up(x, own);
        use_up(y, theirs);
        at(y).marks = (at(y).marks & attacked_bits()) | used(at(y).marks & ~attacked_bits(), own);
        at(x).marks = (at(x).marks & ~attacked_bits()) | used(at(x).marks & attacked_bits(), theirs);
    }

    // One part of x (the squad, or its Hero) attacks y.
    // `count`: how many of its models attack, if some fell to their own weapons since it began.
    // `also_dead`: attack a unit that fell a moment ago, for the Hazardous dice of the other weapons.
    template <class F> CombatResult attack(size_t x, size_t y, int p, F resolve, int count = -1, bool also_dead = false) {
        auto &f = at(x), &g = at(y);
        if (count < 0) count = f.out() ? 0 : f.alive[size_t(p)];
        if (!count || (g.out() && !also_dead)) return {};
        const Unit& a = attacker_unit(x, p, y);
        const Unit& d = defender_unit(y, int(x));
        const bool part_of_more = f.state.modifiers.held();     // shoot_at and fight return the tokens
        auto& r = f.state.resources;
        r.borrowed = true;
        r.precision_target = g.precision_target;
        r.piercing_target = g.piercing_target;
        r.precision_tags = g.precision_tags;
        r.piercing_tags = g.piercing_tags;
        r.precision_spots = g.precision_spots;
        r.piercing_spots = g.piercing_spots;
        f.state.alive_count = static_cast<u8>(count);
        f.state.table.first = f.part(p).first;
        f.state.table.crew = f.part(p).count;
        const bool instinct = f.state.instinct;
        f.state.instinct = instinct && a.has_rule(RuleId::Instinctive);
        auto& own = f.own[size_t(p)];            // what the squad has used, its Hero has not
        f.state.ravaged = own.ravaged;
        f.state.takedown_used = own.takedown;
        f.state.shot_used = own.shot;
        const CombatResult result = resolve(UnitView(&a, &f.state), UnitView(&d, &g.state));
        own.ravaged = f.state.ravaged;
        own.takedown = f.state.takedown_used;
        own.shot = f.state.shot_used;
        f.state.instinct = instinct;
        r.precision_target = r.piercing_target = false;
        if (!part_of_more) return_tokens(f, g);
        s_.refresh(f);
        s_.refresh(g);
        return result;
    }

    // "Pick one effect: AP(+1) or +1 to hit", for x's whole unit against y.
    void pick_effect(size_t x, size_t y, bool melee) {
        auto& f = at(x);
        f.state.choose_ap = false;
        for (int p = 0; p < f.kit->part_count; ++p) {
            const Unit& u = *f.part(p).unit;
            if (!f.alive[size_t(p)] || !(u.has_rule(RuleId::VersatileExpert) || u.has_rule(RuleId::Watchborn))) continue;
            f.state.alive_count = f.alive[size_t(p)];
            f.state.table.crew = f.part(p).count;
            f.state.choose_ap = RegistryCombatResolver::prefers_ap(UnitView(&u, &f.state), UnitView(&at(y).target_unit(), &at(y).state), melee);
            f.state.alive_count = static_cast<u8>(f.alive[0] + f.alive[1]);
            return;
        }
    }

    // The tokens on g that f's attack didn't remove.
    static void return_tokens(Fighter& f, Fighter& g) {
        auto& r = f.state.resources;
        if (!r.borrowed) return;
        g.precision_tags = r.precision_tags;
        g.piercing_tags = r.piercing_tags;
        g.precision_spots = r.precision_spots;
        g.piercing_spots = r.piercing_spots;
        r.precision_tags = r.piercing_tags = r.precision_spots = r.piercing_spots = 0;
        r.borrowed = false;
    }

    static constexpr u32 FROM_MARK = 0xFFFFFFFF;    // source_unit_id of a spell mark being used
    void take_spell_marks(size_t x, size_t y, bool melee) {
        auto &f = at(x), &g = at(y);
        g.spell_marks.for_active([&](ActiveModifier& m) {
            if (m.condition == (melee ? ModifierCondition::SHOOTING_ONLY : ModifierCondition::MELEE_ONLY)) return;
            ActiveModifier mine = m;
            mine.source_unit_id = FROM_MARK;
            f.state.modifiers.add_modifier(mine);
            m.used = true;
        });
        g.spell_marks.expire_modifiers(false, false);
        if (melee) return;
        f.state.shooting_ap = static_cast<i8>(f.state.shooting_ap + g.spell_ap);
        f.state.range_spell = static_cast<u8>(f.state.range_spell + g.spell_range);
        g.spell_ap = 0;
        g.spell_range = 0;
    }

    // After x attacked y: the marks that made no difference stay on y for the next attack.
    void return_spell_marks(size_t x, size_t y) {
        auto &f = at(x), &g = at(y);
        f.state.modifiers.for_active([&](ActiveModifier& m) {
            if (m.source_unit_id != FROM_MARK || m.spent || g.out()) return;
            m.source_unit_id = 0;
            g.spell_marks.add_modifier(m);
            m.source_unit_id = FROM_MARK;
        });
        f.state.modifiers.remove_modifiers_from_source(FROM_MARK);
    }

    void read_ground(Fighter& f) { f.state.table.near_terrain = s_.most_near_terrain(f); }

    void shoot(size_t i, bool moved, bool rushed) {
        auto& f = at(i);
        const bool held = !moved && !rushed;
        if (rushed && !mind(i).can_shoot_after_rush(f)) return;
        Volley volley = mind(i).best_volley(i, f.at, held, rushed);
        if (volley.foe[0] < 0) {
            // A player is told why nothing is asked: the unit has guns and nobody to aim them at.
            if (players[size_t(f.side)] && f.kit->body.max_range) say(name(i), " has no enemy in range and in sight to shoot");
            return;
        }
        if (auto* who = players[size_t(f.side)]; who && !f.has(RuleId::Instinctive)) {     // Instinctive: the closest, no choice
            std::vector<int> in_reach;
            for (size_t j = 0; j < units().size(); ++j) {
                const std::array<int, 2> only{int(j), -1};
                if (mind(i).best_volley(i, f.at, held, rushed, &only).foe[0] >= 0) in_reach.push_back(int(j));
            }
            for (;;) {
                const auto only = who->targets(i, in_reach);
                const auto known = [&](int j) { return std::find(in_reach.begin(), in_reach.end(), j) != in_reach.end(); };
                if (only[0] < 0) return;                 // holds its fire
                if (known(only[0]) && (only[1] < 0 || (known(only[1]) && only[1] != only[0]))) {
                    volley = mind(i).best_volley(i, f.at, held, rushed, &only);
                    break;
                }
                who->refuse("it can't shoot at that");
            }
        }
        pick_effect(i, size_t(volley.foe[0]), false);
        f.state.instinct = f.has(RuleId::Instinctive);
        const i8 ap = f.state.shooting_ap;
        const u8 range = f.state.range_spell;
        const u64 buffs = f.buffs, marks = f.marks;
        u64 spent = 0, spent_marks = 0;
        // Ranges, sight and Cover for both targets, before anyone falls.
        std::array<Aim, 2> aims;
        for (size_t t : {0u, 1u}) if (volley.foe[t] >= 0) aims[t] = take_aim(i, size_t(volley.foe[t]), volley.weapons[t], moved, rushed);
        f.state.begin_attack();                  // "once" covers all of its shooting, at two targets too
        for (size_t t : {0u, 1u}) {
            if (volley.foe[t] < 0 || f.out()) continue;
            const size_t y = size_t(volley.foe[t]);
            if (at(y).out()) continue;
            f.state.shooting_ap = ap;
            f.state.range_spell = range;
            f.buffs = buffs;
            f.marks = marks;
            shoot_at(i, y, volley.weapons[t], aims[t], moved, rushed);
            spent |= buffs & ~f.buffs;
            spent_marks |= marks & ~f.marks;
            if (rushed) at(y).spell_marks.use(RuleId::QuickShotMark);
        }
        f.state.end_attack();
        f.buffs = buffs & ~spent;
        f.marks = marks & ~spent_marks;
        f.state.shooting_ap = 0;
        f.state.range_spell = 0;
        f.state.instinct = false;
        f.state.modifiers.use(RuleId::QuickShotMark);
        escape(i, false);
    }

    struct Aim {
        int d = 0;
        bool covered = false, far = false;
        u32 ignores_cover = 0;
        u64 out_of_reach = 0;                            // see TableState
        std::array<u8, MAX_WEAPONS_PER_MODEL * 2> in_reach{};
    };
    Aim take_aim(size_t i, size_t y, u32 weapons, bool moved, bool rushed) {
        auto &f = at(i), &g = at(y);
        Aim aim;
        aim.d = ArmyState::range_to(f, f.at, g);
        int sniping = 0;                                 // range of its Takedown weapons
        for (u8 w = 0; w < f.kit->body.weapon_count; ++w)
            if ((weapons >> w & 1) && f.kit->body.weapons[w].has_rule(RuleId::Takedown)) sniping = std::max(sniping, ArmyAI::weapon_range(f, w, g));
        std::array<f64, MAX_MODELS_PER_UNIT> each;
        const auto view = s_.view(f, f.at, g, sniping ? &each : nullptr);
        if (sniping) {                                   // the Hero has the first place, the others stand in their order
            const bool led = g.alive[0] && g.alive[1];
            int k = led;
            for (int m = 0; m < g.kit->body.model_count; ++m) {
                if (!g.state.models[size_t(m)].is_alive()) continue;
                const int place = led && m >= g.part(1).first ? 0 : k++;
                if (each[size_t(place)] > sniping) aim.out_of_reach |= u64(1) << m;
            }
        }
        const bool inside = s_.most_in_cover(g, g.at);
        const bool held = !moved && !rushed;
        // The models of each weapon that see an enemy in range, or don't need to.
        bool needs_mark = false;
        for (u8 w = 0; w < f.kit->body.weapon_count; ++w) {
            if (!(weapons >> w & 1)) continue;
            const int p = ArmyAI::part_of(f, w), range = ArmyAI::weapon_range(f, w, g);
            const bool lobbed = (f.table_rules().indirect >> w & 1) && (held || f.part(p).unit->has_rule(RuleId::QuickThrow));
            const int seeing = ArmyState::in_range(f, p, view.near, range), all = ArmyState::in_range(f, p, view.blind, range);
            aim.in_reach[w] = static_cast<u8>(lobbed ? all : seeing);
            needs_mark |= held && !lobbed && (all > seeing || (view.hidden && !inside));
        }
        // An Indirect Mark is used up by whoever needed it to see the target, or to see past its cover.
        const bool marked = needs_mark && g.spell_marks.use(RuleId::Indirect);
        if (marked)
            for (u8 w = 0; w < f.kit->body.weapon_count; ++w)
                if (weapons >> w & 1) aim.in_reach[w] = static_cast<u8>(ArmyState::in_range(f, ArmyAI::part_of(f, w), view.blind, ArmyAI::weapon_range(f, w, g)));
        aim.covered = inside || view.hidden;
        aim.ignores_cover = f.table_rules().ignores_cover | (!inside && !moved ? marked ? ~0u : f.table_rules().indirect : 0);
        for (const auto& e : units()) {
            if (&e == &g || e.side == f.side || !e.on_table() || ArmyState::gap(f, e) >= ArmyState::gap(f, g)) continue;
            int range = 0;
            for (u8 w = 0; w < f.kit->body.weapon_count; ++w) range = std::max(range, ArmyAI::weapon_range(f, w, e));
            aim.far |= ArmyState::gap(f, e) <= range && s_.sees(f, e);
        }
        return aim;
    }

    void shoot_at(size_t i, size_t y, u32 weapons, const Aim& aim, bool moved, bool rushed) {
        auto &f = at(i), &g = at(y);
        act("shoot", i, int(y));
        const int d = aim.d;
        take_spell_marks(i, y, false);
        read_ground(f);
        read_ground(g);
        f.state.table.in_reach = aim.in_reach;
        f.state.table.ignores_cover = aim.ignores_cover;
        f.state.table.far_target = aim.far;
        g.state.table.in_cover = aim.covered;
        g.state.table.out_of_reach = aim.out_of_reach;
        const i8 ap = f.state.shooting_ap;
        const u8 range = f.state.range_spell;
        const int before = g.left, own_before = f.left;
        const UnitView target(&g.target_unit(), &g.state);
        u32 own = USE_ATTACK | USE_SHOOT, theirs = USE_ATTACKED | USE_TARGETED;
        if (d > 9) { own |= USE_SHOOT_FAR; theirs |= USE_SHOT_FAR; }
        if (rushed) own |= USE_RUSH_SHOT;
        if (!moved && RegistryCombatResolver::tough_majority(target)) own |= USE_SLAY;
        if (RegistryCombatResolver::stationary_target(target)) theirs |= d > 12 ? USE_GUARDED | USE_ENTRENCHED : USE_GUARDED;
        std::optional<AttackScope> one_attack(std::in_place, f.state, g.state);   // the squad and its Hero together
        // One unit: every Deadly wound goes on before the others, the Hero's too.
        RegistryCombatResolver::Volley volley;
        const auto alive = f.alive;
        f.state.table.counted = true;
        for (int p = 0; p < f.kit->part_count; ++p) {
            if (rushed && !(weapons & weapons_of(f, p))) continue;       // models without Quick Shot
            f.state.shooting_ap = ap;
            f.state.range_spell = static_cast<u8>(range + 4 * f.part(p).unit->has_rule(RuleId::VersatileReachAura));
            attack(i, y, p, [&](UnitView a, UnitView b) { return combat_.resolve_shooting_phased(a, b, static_cast<i8>(d), moved, false, weapons, &volley); }, alive[size_t(p)]);
        }
        f.state.table.counted = false;
        if (volley.count && !g.out()) {
            CombatResult total;
            combat_.apply_volley(UnitView(&attacker_unit(i, 0, y), &f.state), UnitView(&defender_unit(y, int(i)), &g.state), volley, total);
            s_.refresh(g);
        }
        one_attack.reset();
        f.state.resources.remove_spent();        // tokens on this target; shoot() is still holding f's own effects
        return_tokens(f, g);
        return_spell_marks(i, y);
        use_up(i, y, own, theirs);
        say(name(i), " shoots ", name(y), " from ", d, "\"", g.state.table.in_cover ? " in cover" : "", ": ", before - g.left, " wounds, ", g.left, " left");
        g.state.table.in_cover = false;
        g.state.table.out_of_reach = 0;
        settle(int(i), y, before);
        settle(-1, i, own_before);                   // Hazardous, nobody else's doing
        g.wounded |= g.left < before;
        f.wounded |= f.left < own_before;
        g.state.shot |= g.left < before;
        f.state.shot |= f.left < own_before;
    }

    static u32 weapons_of(const Fighter& f, int p) {
        u32 mask = 0;
        for (u8 w = 0; w < f.kit->body.weapon_count; ++w) mask |= u32(ArmyAI::part_of(f, w) == p) << w;
        return mask;
    }

    // Unsaved wounds from hits that no weapon made (Breath Attack, Retaliate...).
    u32 automatic_hits(size_t by, size_t y, u32 hits, u8 ap, bool melee) {
        const UnitView attacker(&attacker_unit(by, at(by).alive[0] || at(by).kit->part_count < 2 ? 0 : 1, y), &at(by).state);
        RegistryCombatResolver::AutomaticHits blow;
        blow.ap = ap;
        blow.melee = melee;
        blow.attacker = &attacker;
        read_ground(at(y));
        const u32 wounds = combat_.roll_automatic_hits(UnitView(&defender_unit(y, -1), &at(y).state), hits, blow).wounds;
        if (!at(y).fought) spend_defense_debuff(at(y));      // a melee uses it up at its end
        return wounds;
    }

    // Wounds from special rules. `by` may be the unit itself.
    // `model`: the one that takes them, -1 for the usual order.
    void inflict(size_t by, size_t y, u32 wounds, i8 model = -1) {
        auto& g = at(y);
        if (!wounds || g.out()) return;
        const int before = g.left;
        combat_.apply_wounds(UnitView(&defender_unit(y, -1), &g.state), wounds, false, model);
        s_.refresh(g);
        use_up(y, 0);
        g.wounded |= g.left < before;
        settle(int(by), y, before);
    }

    // Books the points x just destroyed, and what a destroyed unit sets off.
    void settle(int x, size_t y, int before) {
        auto& g = at(y);
        const int left = g.state.is_routed() ? 0 : g.left;
        if (left >= before) return;
        g.taken += before - left;
        if (x >= 0 && at(size_t(x)).side != g.side && g.from < 0) at(size_t(x)).destroyed += (before - left) * g.per_wound();
        if (!g.out()) return;
        say(name(y), g.state.is_routed() ? " routs" : " is destroyed");
        g.wounded = false;
        if (x >= 0 && at(size_t(x)).side != g.side) {
            auto& killer = at(size_t(x));
            auto& r = killer.state.resources;
            r.kills = static_cast<u8>(std::min(2, r.kills + 1));
            if (killer.most_have(RuleId::DefensiveFrenzy)) killer.state.frenzy = static_cast<u8>(std::min(2, killer.state.frenzy + 1));
            r.vengeance = static_cast<u8>(std::min(255, r.vengeance + g.kit->bearers(RuleId::Vengeance)));
        }
        if (g.kit->every_part_has(RuleId::Reinforcement) && !g.copy) g.returning = true;
        for (size_t j = 0; j < units().size(); ++j) if (at(j).carrier == int(y) && !at(j).out()) spill(j, y, x);
        if (!g.kit->brings.empty()) bring(y, true);
    }

    // ==================================================================================
    // Spawn and Split: a new unit, fully within 6" of the model that has the rule
    // ==================================================================================
    bool bring(size_t i, bool split) {
        const auto& f = at(i);
        if (f.reserve || f.scout || f.carrier >= 0) return false;
        bool any = false;
        for (size_t j = i + 1; j < units().size(); ++j) {
            const auto& g = at(j);
            // A rule is gone with the last model that has it.
            const bool lives = (g.kit->brought_by & 1 && f.stood[0]) || (g.kit->brought_by & 2 && f.stood[1]);
            if (g.from == int(i) && g.unborn && g.kit->by_split == split && lives) any |= put_new(i, j, split);
        }
        return any;
    }

    // Distances from the middle of unit i, at which unit j fits. Of a destroyed unit the last
    // model is still there, the others aren't. A Hero stands in the middle of its squad, so
    // there the new unit may always stand next to the squad.
    std::array<f64, 2> new_unit_band(size_t i, size_t j, bool split) const {
        const auto &f = s_.units[i], &g = s_.units[j];
        const f64 model = split ? (f.stood[1] && f.stood[0] ? ArmyState::base_radius(f.kit->body.models[f.kit->parts[1].first].tough) : f.grunt) : f.base;
        const f64 near = (split ? model : f.radius) + g.radius + 1 + 1e-6;
        return {near, std::max(near, model + 6 - g.radius)};
    }
    bool put_new(size_t i, size_t j, bool split) {
        auto& g = at(j);
        const Point mid = at(i).at;
        const auto [near, far] = new_unit_band(i, j, split);
        g.at = {-100, -100};
        const auto fault = [&](Point p) -> const char* {
            if (p.x < g.radius || p.y < g.radius || p.x > Table::WIDTH - g.radius || p.y > Table::DEPTH - g.radius) return "it has to be fully on the table";
            return s_.free_spot(g, p) ? nullptr : "there is no room for the unit there";
        };
        std::optional<Point> to;
        g.arrived = true;                        // it can't seize or contest this round
        if (auto* who = players[size_t(g.side)]) {
            while (auto p = who->place(split ? ArmyPlayer::Place::SPLIT : ArmyPlayer::Place::SPAWN, j, {mid, near, far})) {
                // In the direction of that spot, as close to it as the rule allows.
                const f64 d = distance(mid, *p), in = std::clamp(d, near, far);
                const Point spot = d < 1e-6 ? Point{mid.x + in, mid.y} : Point{mid.x + (p->x - mid.x) * in / d, mid.y + (p->y - mid.y) * in / d};
                const char* why = fault(spot);
                if (!why) { to = spot; break; }
                who->refuse(why);
            }
        } else {
            f64 top = -1e18;
            for (int k = 0; k < 72 && !(to && mind(j).simple); ++k) {
                const f64 angle = k * 3.14159265358979 / 12, r = far - (far - near) * (k / 24) / 2;
                const Point p{mid.x + r * std::cos(angle), mid.y + r * std::sin(angle)};
                if (fault(p)) continue;
                const f64 v = mind(j).position_value(j, p);
                if (v > top) { top = v; to = p; }
            }
        }
        if (!to) {                               // Spawn can wait for its next activation, Split can't
            if (split) g.unborn = false;
            return false;
        }
        g.unborn = false;
        reset(g);
        g.at = *to;
        say(name(j), split ? " splits off " : " is spawned by ", name(i), " at ", std::lround(to->x), ",", std::lround(to->y));
        return true;
    }

    // The transport is gone: its passengers are placed within 6", Shaken and hurt.
    void spill(size_t j, size_t transport, int by) {
        auto& p = at(j);
        const auto& t = at(transport);
        Point best = t.at;
        f64 top = -1e18;
        const f64 reach = std::max(0.5, t.radius + 6 - p.radius);
        p.at = t.at;
        for (int k = 0; k < 24; ++k) {
            const f64 angle = k * 3.14159265358979 / 8, r = k < 16 ? reach : reach / 2;
            const Point spot{t.at.x + r * std::cos(angle), t.at.y + r * std::sin(angle)};
            if (!s_.free_spot(p, spot)) continue;
            const f64 v = mind(j).position_value(j, spot);
            if (v > top) { top = v; best = spot; }
        }
        p.at = best;
        p.carrier = -1;
        p.arrived |= t.arrived;                      // came in with it this round
        p.state.become_shaken();
        say(name(j), " tumbles out");
        dangerous(j, by >= 0 ? size_t(by) : j);
        withdraw(j);
    }

    void morale(size_t i, size_t by, bool melee, u32 suffered = 0, u32 inflicted = 0) {
        auto& f = at(i);
        if (f.out()) return;
        const int before = f.left;
        const bool shaken = f.state.is_shaken();
        ready_for_morale(f);
        combat_.check_morale(UnitView(&defender_unit(i, -1), &f.state), melee, suffered, inflicted);
        s_.refresh(f);
        use_up(i, 0);
        if (!shaken && f.state.is_shaken()) say(name(i), " is Shaken");
        settle(int(by), i, before);
        if (!shaken) withdraw(i);
    }

    // ---- melee -----------------------------------------------------------------------
    static int wounds_left(const Fighter& f, int p) {
        int left = 0;
        const auto& part = f.part(p);
        for (int m = part.first; m < part.first + part.count; ++m)
            if (f.state.models[size_t(m)].is_alive()) left += f.kit->body.models[size_t(m)].tough - f.state.models[size_t(m)].wounds_taken;
        return left;
    }

    // `own_hurt`: adds what x's Hazardous weapons did to its squad and its Hero.
    template <class F> u16 strikes(size_t x, size_t y, F resolve, std::array<int, 2>* own_hurt = nullptr) {
        const int before = at(y).left, own = at(x).left;
        const auto alive = at(x).alive;
        // Only models within 3" of an enemy, the Hero first.
        std::array<int, 2> fighting{alive[0], alive[1]};
        if (alive[0]) fighting[0] = std::clamp<int>(at(x).strikers - alive[1], 0, alive[0]);
        std::array<int, 2> whole{};
        for (int p = 0; p < at(x).kit->part_count; ++p) whole[size_t(p)] = wounds_left(at(x), p);
        // The squad and its Hero strike as one unit: Takedown, then Deadly, then the rest.
        // Takedown wounds go on at once, all others together when both have rolled.
        RegistryCombatResolver::Volley volley;
        for (const u8 step : {u8(RegistryCombatResolver::TAKEDOWN_STEP), u8(RegistryCombatResolver::DEADLY_STEP | RegistryCombatResolver::LAST_STEP)})
            for (int p = 0; p < at(x).kit->part_count; ++p)
                attack(x, y, p, [&](UnitView a, UnitView d) { return resolve(a, d, step, volley); }, fighting[size_t(p)], true);
        if (volley.count && !at(y).out()) {
            CombatResult total;
            combat_.apply_volley(UnitView(&attacker_unit(x, 0, y), &at(x).state), UnitView(&defender_unit(y, int(x)), &at(y).state), volley, total);
            s_.refresh(at(y));
        }
        if (own_hurt) for (int p = 0; p < at(x).kit->part_count; ++p) (*own_hurt)[size_t(p)] += whole[size_t(p)] - wounds_left(at(x), p);
        settle(int(x), y, before);
        settle(-1, x, own);
        return static_cast<u16>(before - at(y).left);
    }

    // Is d the closest enemy that x could charge from where it stands? `extra`: inches it can
    // be placed or moved besides the charge.
    bool closest_charge(size_t x, size_t d, f64 extra = 0) const {
        const auto& f = s_.units[x];
        const f64 to_foe = ArmyState::gap(f, s_.units[d]);
        Point spot;
        for (size_t j = 0; j < s_.units.size(); ++j) {
            const auto& e = s_.units[j];
            if (j != d && e.side != f.side && e.on_table() && ArmyState::gap(f, e) < to_foe - 1e-6 && s_.charge_spot(x, j, extra, spot)) return false;
        }
        return true;
    }

    bool wants_to_strike_back(size_t d, size_t a) {
        const auto &f = at(a), &g = at(d);
        if (f.out() || g.out()) return true;
        if (auto* who = players[size_t(g.side)]) return who->agrees(ArmyPlayer::Question::STRIKE_BACK, d, int(a));
        return mind(d).strikes_back(d, a, g.taken - f.taken);
    }

    void fight(size_t a, size_t d, f64 distance_charged, bool nearest = true) {
        auto &f = at(a), &g = at(d);
        take_spell_marks(a, d, true);
        pick_effect(a, d, true);
        pick_effect(d, a, true);
        read_ground(f);
        read_ground(g);
        f.state.instinct = f.has(RuleId::Instinctive);
        f.state.table.far_target = !nearest;
        f.fought = g.fought = true;
        const u8 inches = static_cast<u8>(std::ceil(distance_charged));
        f.strikers = std::min(f.strikers, static_cast<u8>(ArmyState::room_to_strike(f, g)));
        // The defenders move up to 3" closer.
        g.strikers = static_cast<u8>(ArmyState::strikers(g, g.at, f, 3 + ArmyState::gap(f, g)));

        const Unit& body = g.target_unit();
        const UnitView foe_view(&body, &g.state);
        const bool rested = !g.state.is_fatigued;
        if (g.state.is_shaken()) g.state.is_fatigued = true;       // a Shaken unit strikes back as if Fatigued
        const bool ready = !g.state.is_fatigued;
        const bool last = f.state.modifiers.use(RuleId::UnwieldyDebuff);
        const bool counter_all = last || (ready && (g.state.modifiers.use(RuleId::CounterAttack) || g.has(RuleId::CounterAttack)));
        bool counter = false, unwieldy = false;
        for (int p = 0; p < g.kit->part_count; ++p) if (g.alive[size_t(p)]) counter |= has_melee(attacker_unit(d, p, a), RuleId::Counter);
        counter &= ready && !counter_all;
        for (int p = 0; p < f.kit->part_count; ++p) if (f.alive[size_t(p)]) unwieldy |= has_melee(*f.part(p).unit, RuleId::Unwieldy);
        u8 brace = ready ? brace_of(g) : u8(0);
        struct Side { std::array<u8, 2> models{}; std::array<int, 2> wounds{}, own{}; bool struck = false; };
        const auto side_of = [](const Fighter& u) {
            Side s;
            s.models = u.alive;
            for (int p = 0; p < u.kit->part_count; ++p) s.wounds[size_t(p)] = wounds_left(u, p);
            return s;
        };
        Side mine = side_of(f), foes = side_of(g);

        u32 own = 0, theirs = 0;
        const u32 guarded_a = RegistryCombatResolver::stationary_target(UnitView(&f.target_unit(), &f.state)) ? u32(USE_GUARDED) : 0;
        const u32 guarded_d = RegistryCombatResolver::stationary_target(foe_view) ? u32(USE_GUARDED) : 0;
        const u32 slay = RegistryCombatResolver::tough_majority(foe_view) ? u32(USE_SLAY) : 0;
        u32 back_own = 0, back_theirs = 0;
        std::optional<AttackScope> one_melee(std::in_place, f.state, g.state);
        // Retaliate, Deathstrike and Self-Destruct, right after the strikes that set them off.
        // The squad and its Hero each by their own rules. `end`: those who still have
        // Self-Destruct go off, too.
        auto deaths = [&](size_t i, Side& start, bool end) -> u32 {
            auto& u = at(i);
            const int before = u.left;
            const auto alive = u.alive;
            u32 hits = 0;
            for (int p = 0; p < u.kit->part_count; ++p) {
                const Unit& unit = *u.part(p).unit;
                const u8 then = start.models[size_t(p)], now = alive[size_t(p)];
                if (!then) continue;
                const int left = wounds_left(u, p), taken = start.wounds[size_t(p)] - left - start.own[size_t(p)];      // from the enemy
                hits += u32(std::max(0, taken)) * unit.get_rule_value(RuleId::Retaliate);
                for (RuleId id : {RuleId::Deathstrike, RuleId::SelfDestruct})
                    if (unit.has_rule(id)) hits += u32(unit.bearers(id, then) - unit.bearers(id, now)) * unit.get_rule_value(id);
                start.models[size_t(p)] = now;
                start.wounds[size_t(p)] = left;
                start.own[size_t(p)] = 0;
                if (!end || !unit.has_rule(RuleId::SelfDestruct)) continue;
                int bombs = unit.bearers(RuleId::SelfDestruct, now);
                hits += u32(bombs) * unit.get_rule_value(RuleId::SelfDestruct);
                for (int m = u.part(p).first + u.part(p).count - 1; m >= u.part(p).first && bombs > 0; --m) {
                    if (!u.state.models[size_t(m)].is_alive()) continue;
                    while (u.state.models[size_t(m)].is_alive()) u.state.apply_wound_to_model(static_cast<u8>(m), unit.models[size_t(m)].tough);
                    --bombs;
                    --start.models[size_t(p)];
                }
                start.wounds[size_t(p)] = wounds_left(u, p);
            }
            s_.refresh(u);
            settle(-1, i, before);
            return hits;
        };
        auto automatic = [&](size_t by, size_t y, Side& start, u32 hits) {
            if (!hits || at(y).out()) return;
            const int before = at(y).left;
            BATTLE_DICE_NOTE(dice_, nullptr, "Retaliate, Deathstrike or Self-Destruct", "");
            const u32 unsaved = automatic_hits(by, y, hits, 0, true);
            combat_.apply_wounds(UnitView(&defender_unit(y, -1), &at(y).state), unsaved);
            s_.refresh(at(y));
            settle(int(by), y, before);
            // Not wounds from an attack, so Retaliate doesn't answer them.
            for (int p = 0; p < at(y).kit->part_count; ++p) start.wounds[size_t(p)] = std::min(start.wounds[size_t(p)], wounds_left(at(y), p));
        };
        auto answers = [&](bool end = false) {
            for (;;) {
                const u32 to_attacker = deaths(d, foes, end), to_defender = deaths(a, mine, end);
                if (!to_attacker && !to_defender) return;
                automatic(d, a, mine, to_attacker);
                automatic(a, d, foes, to_defender);
                end = false;
            }
        };
        bool impact_done = false;
        auto charge = [&](WeaponFilter filter) {
            if (f.out() || g.out()) return;
            own |= USE_ATTACK | USE_MELEE | USE_CHARGE | slay;
            theirs |= USE_ATTACKED | USE_TARGETED | guarded_d;
            mine.struck = true;
            act("fight", a, int(d));
            strikes(a, d, [&](UnitView x, UnitView y, u8 step, RegistryCombatResolver::Volley& volley) {
                const CombatResult r = combat_.resolve_melee_phased(x, y, true, brace, filter, inches, impact_done, step, &volley);
                brace = r.brace_left;
                return r;
            }, &mine.own);
            answers();
        };
        auto strike_back = [&](WeaponFilter filter) {
            if (f.out() || g.out()) return;
            back_own |= USE_ATTACK | USE_MELEE;
            back_theirs |= USE_ATTACKED | guarded_a;
            if (!foes.struck) take_spell_marks(d, a, true);       // a marked charger is easier to hit, too
            foes.struck = true;
            act("strike_back", d, int(a));
            strikes(d, a, [&](UnitView x, UnitView y, u8 step, RegistryCombatResolver::Volley& volley) { return combat_.resolve_melee_phased(x, y, false, 0, filter, 0, false, step, &volley); }, &foes.own);
            answers();
        };
        const WeaponFilter main = unwieldy ? WeaponFilter::SKIP_UNWIELDY : WeaponFilter::ALL;
        if (f.has(RuleId::Impact) || f.has(RuleId::HeavyImpact)) {    // before either unit attacks
            charge(WeaponFilter::IMPACT_ONLY);
            impact_done = true;
        }
        // It may choose not to strike back, and not be Fatigued. The AI always does when it can
        // strike before the charger.
        const bool early = counter_all || counter;
        const bool willing = early && (!players[size_t(g.side)] || wants_to_strike_back(d, a));
        if (counter_all) {
            if (willing) strike_back(WeaponFilter::ALL);
            charge(main);
        } else {
            if (willing) strike_back(WeaponFilter::COUNTER_ONLY);
            charge(main);
            if (early ? willing : wants_to_strike_back(d, a))
                strike_back(counter ? WeaponFilter::SKIP_COUNTER : WeaponFilter::ALL);
        }
        if (unwieldy) charge(WeaponFilter::UNWIELDY_ONLY);
        answers(true);
        // Striking makes a unit Fatigued for the next melee, not for the rest of this one.
        f.state.is_fatigued |= mine.struck;
        g.state.is_fatigued = foes.struck || !rested;
        one_melee.reset();
        return_tokens(f, g);
        return_tokens(g, f);
        return_spell_marks(a, d);
        return_spell_marks(d, a);
        use_up(a, d, own, theirs);
        if (back_own) use_up(d, a, back_own, back_theirs);
        f.state.instinct = false;

        use_up(a, 0);
        use_up(d, 0);

        // Everything they took in this activation, also before the melee.
        const int f_lost = f.taken, g_lost = g.taken;
        say(name(a), " fights ", name(d), ": deals ", g_lost, ", takes ", f_lost);
        const int f_total = f_lost + g.value(RuleId::Fear) + f.state.scourge, g_total = g_lost + f.value(RuleId::Fear) + g.state.scourge;
        f.state.scourge = g.state.scourge = 0;
        // The unit that took more wounds tests. A destroyed unit always counts as the loser,
        // so the other one doesn't test then.
        if (!f.out() && !g.out()) {
            if (g_total > f_total) morale(d, a, true, u32(g_lost), u32(f_lost));
            else if (f_total > g_total) morale(a, d, true, u32(f_lost), u32(g_lost));
        }

        if (f.out() != g.out()) {
            const size_t winner = f.out() ? d : a;    // consolidates up to 3"
            if (!at(winner).immobile) step(winner, mind(winner).best_shift(winner, 3));
        } else if (!f.out() && !f.immobile) {         // the charger steps back 1"
            const f64 now = distance(f.at, g.at), want = f.radius + g.radius + 1;
            if (now > 1e-6) {
                const Point away{(f.at.x - g.at.x) * want / now, (f.at.y - g.at.y) * want / now};
                Point back = f.at;                    // hemmed in: stays in contact
                for (const f64 turn : {0.0, 0.3, -0.3, 0.6, -0.6, 0.9, -0.9}) {
                    const Point p{g.at.x + away.x * std::cos(turn) - away.y * std::sin(turn), g.at.y + away.x * std::sin(turn) + away.y * std::cos(turn)};
                    // Over 1" from everyone else if it can, or else as close as it has to.
                    if (s_.free_spot(f, p, int(d))) { back = p; break; }
                    if (distance(back, f.at) < 1e-9 && s_.fits(f, p, int(d))) back = p;
                }
                step(a, Point{std::clamp(back.x, f.base, Table::WIDTH - f.base), std::clamp(back.y, f.base, Table::DEPTH - f.base)});
            }
        }
        escape(a, true);
        escape(d, true);
    }
    // Brace(X) of the living, as in the duels.
    static u8 brace_of(const Fighter& f) {
        int most = 0;
        for (int p = 0; p < f.kit->part_count; ++p) {
            if (!f.alive[size_t(p)]) continue;
            const Unit& u = *f.part(p).unit;
            most = std::max<int>(most, u.get_rule_value(RuleId::Brace));
            for (u8 w = 0; w < u.weapon_count; ++w)
                if (u.weapons[w].has_rule(RuleId::Brace) && u.weapons[w].count && u.weapons[w].held(f.alive[size_t(p)], f.part(p).count))
                    most = std::max<int>(most, u.weapons[w].get_rule_value(RuleId::Brace));
        }
        return static_cast<u8>(most);
    }
    static bool has_melee(const Unit& u, RuleId id) {
        for (u8 w = 0; w < u.weapon_count; ++w) if (u.weapons[w].count && u.weapons[w].is_melee() && u.weapons[w].has_rule(id)) return true;
        return false;
    }

    // Hit & Run, Harassing, Guerrilla: once per round, 3" after shooting or melee.
    void escape(size_t i, bool melee) {
        auto& f = at(i);
        const RuleId half = melee ? RuleId::HitAndRunFighter : RuleId::HitAndRunShooter;
        if (!f.on_table() || f.state.escaped || f.immobile || f.state.is_shaken()) return;
        const auto harasses = [](const Unit& u) { return u.has_rule(RuleId::Guerrilla) || u.has_rule(RuleId::Harassing); };
        const bool harassing = f.all(harasses);
        if (!f.state.modifiers.has_rule(RuleId::HitAndRun) && !f.state.modifiers.has_rule(half) &&
            !f.all([&](const Unit& u) { return harasses(u) || u.has_rule(RuleId::HitAndRun) || u.has_rule(half); })) return;
        const f64 inches = harassing && (f.all_have(RuleId::EnhancedHarassing) || f.state.modifiers.has_rule(RuleId::EnhancedHarassing)) ? 6 : 3;
        const Point to = mind(i).best_shift(i, inches);
        if (distance(to, f.at) < 0.1) return;
        f.state.escaped = true;
        f.state.modifiers.use(half);
        f.state.modifiers.use(RuleId::EnhancedHarassing);
        travel(i, to);
    }
};

} // namespace battle
