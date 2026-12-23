#pragma once

// ArmyState - where everything is in a full game: the table, both armies, who holds
// which objective. Also the measuring: distances, line of sight, cover and movement.
//
// A unit is a disc that shrinks as models die: big enough for its bases in coherency.

#include "army/army_unit.hpp"
#include "army/table.hpp"
#include "engine/game_state.hpp"
#include "simulation/sim_state.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace battle {

struct Fighter {
    const ArmyUnit* kit = nullptr;
    int side = 0;
    UnitSimState state;
    Point at;

    u64 buffs = 0;                 // single-use Buffs waiting on this unit (index into single_use_rules)
    u64 marks = 0;                 // single-use Marks and Debuffs an enemy put on it
    u8 precision_tags = 0, piercing_tags = 0, precision_spots = 0, piercing_spots = 0;
    bool precision_target = false, piercing_target = false;
    UnitModifiers spell_marks;     // spells that help whoever attacks this unit next
    i8 spell_ap = 0;
    u8 spell_range = 0;
    u8 move_buffs = 0;             // Speed Buff and the like, used by its next move
    bool casting_buff = false;     // +1 to its next casting roll

    // What the squad and its Hero each have or use for themselves.
    struct Own { u8 tokens = 0; bool ravaged = false, takedown = false, shot = false; };
    std::array<Own, 2> own{};      // state.spell_tokens is the sum of the tokens

    bool reserve = false;          // waiting to Ambush
    bool scout = false;            // set aside to deploy last
    int carrier = -1;              // the transport it is in
    bool done = false;             // activated this round
    bool arrived = false;          // deployed this round, so it can't seize or contest
    bool delayed = false;          // passed with Delayed Action this round
    bool wounded = false;          // took wounds outside melee in this activation
    int taken = 0;                 // wounds it took in this activation
    bool fought = false;           // was in a melee in this activation
    bool idle = false;             // its latest activation was spent recovering from being Shaken
    bool returning = false, copy = false;   // Reinforcement

    // Depends on who is alive, see ArmyState::refresh.
    std::array<u8, 2> alive{};     // models left in each part
    f64 radius = 1, base = 0.6;
    int advance = 6, rush = 12, charge = 12;
    bool flying = false, strider = false, immobile = false, cumbersome = false;
    int left = 0;                  // wounds until it is destroyed

    // Results of this game.
    f64 destroyed = 0;             // enemy points it destroyed
    f64 lost = 0;                  // points lost before it came back as a copy
    int held = 0;                  // rounds it ended holding an objective

    bool out() const { return state.is_out_of_action(); }
    bool on_table() const { return !reserve && !scout && carrier < 0 && !out(); }
    f64 points() const { return kit->points; }
    f64 per_wound() const { return kit->points / kit->body.total_wounds(); }
    const ArmyUnit::Part& part(int p) const { return (kit->part_count > 1 && !alive[size_t(1 - p)] ? kit->alone : kit->parts)[size_t(p)]; }
    template <class F> bool any(F f) const {
        for (int p = 0; p < kit->part_count; ++p) if (alive[size_t(p)] && f(*part(p).unit)) return true;
        return false;
    }
    template <class F> bool all(F f) const { return !any([&](const Unit& u) { return !f(u); }); }
    bool has(RuleId id) const { return any([&](const Unit& u) { return u.has_rule(id); }); }
    // Rules of "all models", or that let single models move: the unit moves as one.
    bool all_have(RuleId id) const { return state.alive_count && bearers(id) == state.alive_count; }
    bool most_have(RuleId id) const { return 2 * bearers(id) > state.alive_count; }
    int bearers(int p, RuleId id) const { return part(p).unit->has_rule(id) ? part(p).unit->bearers(id, alive[size_t(p)]) : 0; }
    int bearers(RuleId id) const {
        int n = 0;
        for (int p = 0; p < kit->part_count; ++p) n += bearers(p, id);
        return n;
    }
    int value(RuleId id) const {
        int v = 0;
        for (int p = 0; p < kit->part_count; ++p) if (alive[size_t(p)]) v = std::max(v, int(part(p).unit->get_rule_value(id)));
        return v;
    }
    // Spell tokens one part gets each round: Caster(X), or one for each model of a Caster Group.
    int caster_level(int p) const {
        const Unit& u = *part(p).unit;
        if (!alive[size_t(p)]) return 0;
        return u.has_rule(RuleId::CasterGroup) ? bearers(p, RuleId::CasterGroup) : u.get_rule_value(RuleId::Casting);
    }
    // After tokens were taken from state.spell_tokens: a Caster Group loses its own at the end of
    // the round anyway, so those go first.
    void sync_tokens() {
        for (const bool group : {true, false})
            for (int p = 0; p < kit->part_count; ++p) {
                const int over = own[0].tokens + own[1].tokens - state.spell_tokens;
                u8& mine = own[size_t(p)].tokens;
                if (over > 0 && part(p).unit->has_rule(RuleId::CasterGroup) == group) mine = static_cast<u8>(mine - std::min<int>(mine, over));
            }
    }
    void take_tokens(int n) {
        state.spell_tokens = static_cast<u8>(std::max(0, state.spell_tokens - n));
        sync_tokens();
    }
    // A Hero uses its unit's Defense and rules when attacked, until the rest are dead.
    const Unit& target_unit() const {
        if (kit->part_count > 1 && !(alive[0] && alive[1])) return *part(alive[0] ? 0 : 1).unit;
        return kit->part_count > 1 && alive[0] <= alive[1] ? *kit->even : kit->body;     // 1 of 2 isn't most models
    }
    u8 defense() const { return target_unit().defense_of(alive[0] ? alive[0] : state.alive_count); }
    const Unit* hero() const {
        for (int p = kit->part_count - 1; p >= 0; --p)
            if (alive[size_t(p)] && part(p).unit->has_rule(RuleId::Hero)) return part(p).unit;
        return nullptr;
    }
    bool can_seize() const { return on_table() && !arrived && !state.is_shaken(); }
};

class ArmyState {
public:
    Table table;
    std::vector<Fighter> units;
    std::vector<int> owner;        // side holding each objective, or -1
    int round = 1;

    static f64 base_radius(int tough) {   // round bases of the usual sizes, in inches
        return tough <= 2 ? 0.63 : tough <= 5 ? 0.9 : tough <= 9 ? 1.2 : tough <= 14 ? 1.9 : tough <= 20 ? 2.5 : 3;
    }

    void refresh(Fighter& f) const {
        f.alive = {};
        f.left = 0;
        f.base = 0;
        f64 area = 0;
        const auto& body = f.kit->body;
        for (int p = 0; p < f.kit->part_count; ++p)
            for (u8 m = f.part(p).first; m < f.part(p).first + f.part(p).count; ++m)
                if (f.state.models[m].is_alive()) {
                    ++f.alive[size_t(p)];
                    f.left += body.models[m].tough - f.state.models[m].wounds_taken;
                    const f64 r = base_radius(body.models[m].tough);
                    f.base = std::max(f.base, r);
                    area += r * r;
                }
        f.state.alive_count = static_cast<u8>(f.alive[0] + f.alive[1]);
        f.state.table.heroes = f.alive[0] ? f.alive[1] : u8(0);
        // A dead caster's tokens are gone.
        int level = 0;
        for (int p = 0; p < f.kit->part_count; ++p) {
            level += f.caster_level(p);
            if (!f.alive[size_t(p)] && f.own[size_t(p)].tokens) {
                f.state.spell_tokens = static_cast<u8>(f.state.spell_tokens - std::min(f.state.spell_tokens, f.own[size_t(p)].tokens));
                f.own[size_t(p)].tokens = 0;
            }
        }
        f.state.caster_value = static_cast<u8>(level);
        if (!f.state.alive_count) return;
        f.radius = f.state.alive_count == 1 ? f.base : 1.25 * std::sqrt(area);
        f.advance = f.rush = f.charge = 99;
        for (int p = 0; p < f.kit->part_count; ++p) {
            if (!f.alive[size_t(p)]) continue;
            f.advance = std::min(f.advance, f.part(p).advance);
            f.rush = std::min(f.rush, f.part(p).rush);
            f.charge = std::min(f.charge, f.part(p).charge);
        }
        f.flying = f.all_have(RuleId::Flying);
        f.strider = f.flying || f.all_have(RuleId::Strider);
        f.immobile = f.has(RuleId::Immobile);
        f.cumbersome = f.has(RuleId::Cumbersome);
    }

    // ---- measuring -------------------------------------------------------------------
    static f64 gap(const Fighter& a, Point pa, const Fighter& b, Point pb) {
        return std::max(0.0, distance(pa, pb) - a.radius - b.radius);
    }
    static f64 gap(const Fighter& a, const Fighter& b) { return gap(a, a.at, b, b.at); }
    // The average model of the shooter to the nearest enemy one, in full inches.
    static int range_to(const Fighter& a, Point from, const Fighter& b) {
        return std::max(1, int(std::ceil(distance(from, b.at) - a.base - b.radius - 1e-9)));
    }
    static bool at_objective(const Fighter& f, Point p, Point o) { return distance(p, o) <= f.radius + Table::SEIZE; }

    bool blocked_by_units(Point a, Point b, const Fighter& from, const Fighter& to) const {
        // Vehicles and titans hide what is behind them, except from and for models as big.
        const f64 tall = std::max(from.base, to.base);
        for (const auto& g : units)
            if (g.base > tall && g.base >= 1.2 && g.on_table() && &g != &from && &g != &to &&
                segment_distance(a, b, g.at) < 0.8 * g.base) return true;
        return false;
    }
    // How many of three spots of the target (its middle and both flanks) can be seen.
    int visible_spots(const Fighter& from, Point a, const Fighter& to, Point b) const {
        const f64 d = std::max(1e-6, distance(a, b));
        const Point side{-(b.y - a.y) / d * to.radius * 0.7, (b.x - a.x) / d * to.radius * 0.7};
        int seen = 0;
        for (int k : {0, -1, 1}) {
            const Point p{b.x + k * side.x, b.y + k * side.y};
            seen += table.sees(a, p) && !blocked_by_units(a, p, from, to);
        }
        return seen;
    }
    bool sees(const Fighter& from, const Fighter& to) const { return visible_spots(from, from.at, to, to.at) > 0; }

    // ---- moving ----------------------------------------------------------------------
    static bool ignores_difficult(const Fighter& f) { return f.strider || f.state.modifiers.has_rule(RuleId::Flying); }
    static bool flies(const Fighter& f) { return f.flying || f.state.modifiers.has_rule(RuleId::Flying); }
    static int enhanced(const Fighter& f) { return GameState::enhanced_speed(*f.part(0).unit, f.state); }
    static bool feat_ready(const Fighter& f) { return f.all_have(RuleId::SpeedFeatAura) && !f.state.resources.speed_feat_used; }
    // Inches from the Buffs in `f.move_buffs`, for an Advance; twice as many for a Rush or Charge.
    static int buffed(const Fighter& f) {
        const bool swift = (f.move_buffs & army_detail::SWIFT_BUFF) && f.has(RuleId::Slow) && !f.has(RuleId::Swift);
        return 2 * bool(f.move_buffs & army_detail::SPEED_BUFF) + 2 * swift;
    }
    static f64 cap(const Fighter& f, f64 amount) {
        return f.state.modifiers.has_rule(RuleId::DifficultTerrainDebuff) && !ignores_difficult(f) ? std::min(amount, 6.0) : std::max(0.0, amount);
    }
    static f64 advance_of(const Fighter& f) {
        return cap(f, f.advance + f.state.speed_spell + f.state.advance_spell + enhanced(f) + 2 * feat_ready(f) + buffed(f) +
                      4 * bool(f.move_buffs & army_detail::RAPID_ADVANCE_BUFF));
    }
    static f64 rush_of(const Fighter& f) {
        return cap(f, f.rush + 2 * (f.state.speed_spell + enhanced(f) + buffed(f)) + f.state.rush_spell + 4 * feat_ready(f) +
                      6 * bool(f.move_buffs & army_detail::RAPID_RUSH_BUFF));
    }
    static f64 charge_of(const Fighter& f, const Fighter& foe) {
        const int base = std::max(0, f.charge + 2 * (f.state.speed_spell + enhanced(f) + buffed(f)) + 4 * feat_ready(f) + 2 * f.all_have(RuleId::VersatileReachAura));
        return cap(f, GameState::adjusted_range(base, true, *f.part(0).unit, foe.target_unit(), foe.state, &f.state));
    }

    // Would going there mean rolling for dangerous terrain, on the way or where it stands now?
    bool dangerous_way(const Fighter& f, Point to) const {
        return !flies(f) && (table.inside(f.at, Terrain::DANGEROUS) || table.crosses(f.at, to, Terrain::DANGEROUS));
    }

    static Point toward(Point from, Point to, f64 amount) {
        const f64 d = distance(from, to);
        if (d < 1e-9 || amount >= d) return to;
        return {from.x + (to.x - from.x) * amount / d, from.y + (to.y - from.y) * amount / d};
    }
    // Difficult terrain anywhere on the way limits the move to 6". `extra` inches are
    // placed or moved separately (Teleport, Bounding and so on).
    Point reach_toward(const Fighter& f, Point to, f64 amount, f64 extra = 0) const {
        to.x = std::clamp(to.x, f.radius, Table::WIDTH - f.radius);
        to.y = std::clamp(to.y, f.radius, Table::DEPTH - f.radius);
        const Point p = toward(f.at, to, amount + extra);
        if (amount <= 6 || ignores_difficult(f) || !table.crosses(f.at, p, Terrain::DIFFICULT)) return p;
        return toward(f.at, to, 6 + extra);
    }
    // Units end over 1" from every other unit, and don't move through enemies.
    bool free_spot(const Fighter& f, Point p, int except = -1) const {
        if (p.x < f.base || p.y < f.base || p.x > Table::WIDTH - f.base || p.y > Table::DEPTH - f.base) return false;
        for (size_t j = 0; j < units.size(); ++j) {
            const auto& g = units[j];
            if (&g == &f || int(j) == except || !g.on_table()) continue;
            const f64 need = f.radius + g.radius + 1, now = distance(f.at, g.at), then = distance(p, g.at);
            if (then < need && !(f.on_table() && then >= now)) return false;
        }
        return true;
    }
    bool path_clear(const Fighter& f, Point p, int except = -1) const {
        if (flies(f)) return true;
        for (size_t j = 0; j < units.size(); ++j) {
            const auto& g = units[j];
            if (g.side == f.side || int(j) == except || !g.on_table()) continue;
            const f64 need = std::min(f.base + g.radius + 1, distance(f.at, g.at) - 1e-6);
            if (segment_distance(f.at, p, g.at) < need) return false;
        }
        return true;
    }
    bool can_move_to(const Fighter& f, Point p) const { return free_spot(f, p) && path_clear(f, p); }

    // Getting out of a transport: anywhere free next to it.
    bool free_spot_from_transport(const Fighter& f, Point p, int carrier) const {
        return free_spot(f, p, carrier) && distance(p, units[size_t(carrier)].at) >= units[size_t(carrier)].radius + f.radius - 1e-6;
    }

    // Room for a unit in contact with, or stepping back from, `except`: squads can bend
    // around others a little, but not stand on them.
    bool fits(const Fighter& f, Point p, int except) const {
        if (p.x < f.base || p.y < f.base || p.x > Table::WIDTH - f.base || p.y > Table::DEPTH - f.base) return false;
        for (size_t j = 0; j < units.size(); ++j) {
            const auto& g = units[j];
            if (&g != &f && int(j) != except && g.on_table() && distance(p, g.at) < f.radius + g.radius - 0.25 * f.radius) return false;
        }
        return true;
    }

    // Where a charge ends, if the target can be reached. Straight in, or else from the side.
    bool charge_spot(size_t i, size_t foe, f64 extra, Point& spot) const {
        const auto& f = units[i];
        const auto& g = units[foe];
        if (f.immobile || f.cumbersome) return false;
        const f64 reach = charge_of(f, g) + extra, now = distance(f.at, g.at), touch = f.radius + g.radius;
        if (now - touch > reach) return false;
        if (now < 1e-6) { spot = f.at; return true; }
        const Point in{(f.at.x - g.at.x) * touch / now, (f.at.y - g.at.y) * touch / now};
        for (const f64 turn : {0.0, 0.35, -0.35, 0.7, -0.7}) {
            spot = {g.at.x + in.x * std::cos(turn) - in.y * std::sin(turn), g.at.y + in.x * std::sin(turn) + in.y * std::cos(turn)};
            const f64 way = distance(f.at, spot);
            if (now > touch && way > reach) continue;
            if (way > 6 + extra && !ignores_difficult(f) && table.crosses(f.at, spot, Terrain::DIFFICULT)) continue;
            if (fits(f, spot, int(foe)) && path_clear(f, spot, int(foe))) return true;
        }
        return false;
    }

    // ---- objectives ------------------------------------------------------------------
    void score_objectives() {
        std::vector<bool> holds(units.size());
        for (size_t o = 0; o < owner.size(); ++o) {
            bool near[2] = {false, false};
            for (const auto& f : units)
                if (f.can_seize() && at_objective(f, f.at, table.objectives[o])) near[f.side] = true;
            if (near[0] && near[1]) owner[o] = -1;
            else if (near[0] || near[1]) owner[o] = near[1];
            for (size_t i = 0; i < units.size(); ++i)
                if (units[i].side == owner[o] && units[i].can_seize() && at_objective(units[i], units[i].at, table.objectives[o])) holds[i] = true;
        }
        for (size_t i = 0; i < units.size(); ++i) units[i].held += holds[i];     // one round, however many it holds
    }

    int waiting(int side) const {   // units that still have to activate this round
        int n = 0;
        for (const auto& f : units) n += f.side == side && !f.done && !f.out() && !off_table(f);
        return n;
    }
    // In reserve, or inside a transport that is.
    bool off_table(const Fighter& f) const { return f.reserve || (f.carrier >= 0 && units[size_t(f.carrier)].reserve); }
};

} // namespace battle
