#pragma once

// ArmyState - where everything is in a full game: the table, both armies, who holds
// which objective. Also the measuring: distances, line of sight, cover and movement.
//
// A unit is a disc that shrinks as models die: big enough for its bases in coherency. It moves
// as one, and every model has its own spot in it for range, sight, cover and terrain.

#include "army/army_unit.hpp"
#include "army/table.hpp"
#include "engine/game_state.hpp"
#include "simulation/sim_state.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace battle {

// How a unit gets somewhere: straight, or around something with one bend. A unit with Teleport
// may be placed at `start` first.
struct Way {
    Point start, bend, to;
    f64 length = 0;                // of the move, without being placed
    bool bent = false, placed = false;
};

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
    struct Own { std::array<u8, 2> tokens{}; bool ravaged = false, takedown = false, shot = false; };
    std::array<Own, 2> own{};      // state.spell_tokens is the sum of the tokens, kept per caster

    bool reserve = false;          // waiting to Ambush
    bool scout = false;            // still to be deployed
    bool set_aside = false;        // with Scout, to deploy last
    int carrier = -1;              // the transport it is in
    bool done = false;             // activated this round
    bool arrived = false;          // deployed this round, so it can't seize or contest
    bool delayed = false;          // passed with Delayed Action this round
    bool wounded = false;          // took wounds outside melee in this activation
    int taken = 0;                 // wounds it took in this activation
    bool crossed = false;          // used Crossing Attack and Crossing Strike in this activation
    u8 strikers = 255;             // models that can get close enough to strike in the current melee
    bool fought = false;           // was in a melee in this activation
    bool idle = false;             // its latest activation was spent recovering from being Shaken
    bool returning = false, copy = false;   // Reinforcement
    int from = -1;                 // the unit that brings it with Spawn or Split
    bool unborn = false;           // and it hasn't yet

    // Depends on who is alive, see ArmyState::refresh.
    std::array<u8, 2> alive{};     // models left in each part
    std::array<u8, 2> stood{};     // the same, but of a destroyed unit: before the blow that did it
    f64 radius = 1, base = 0.6;    // of the disc, and of the biggest model
    f64 grunt = 0.6;               // the base of a squad's models
    f64 width = 0.6;               // how far it reaches to each side when it bunches up to pass terrain
    int spots = 1;                 // models that share the disc
    std::array<Point, MAX_MODELS_PER_UNIT> spot{};   // each from the middle; a joined Hero has the first
    int advance = 6, rush = 12, charge = 12;
    bool flying = false, strider = false, immobile = false, cumbersome = false;
    int left = 0;                  // wounds until it is destroyed

    // Results of this game.
    f64 destroyed = 0;             // enemy points it destroyed
    f64 lost = 0;                  // points lost before it came back as a copy
    int held = 0;                  // rounds it ended holding an objective

    bool out() const { return state.is_out_of_action(); }
    bool on_table() const { return !reserve && !scout && carrier < 0 && !out(); }
    // In the way of sight and of other units. Those pass through and under Aircraft.
    bool solid() const { return on_table() && !kit->aircraft; }
    f64 points() const { return kit->points; }
    f64 per_wound() const { return kit->points / kit->body.total_wounds(); }
    const ArmyUnit::TableRules& table_rules() const {
        return kit->part_count > 1 && !(alive[0] && alive[1]) ? kit->apart[alive[0] ? 0 : 1] : kit->together;
    }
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
    // Models with a rule that one model of a squad has, two in a combined unit.
    int holders(int p, RuleId id) const { return part(p).unit->holders(id, alive[size_t(p)]); }
    int holders(RuleId id) const { return holders(0, id) + (kit->part_count > 1 ? holders(1, id) : 0); }
    // The ratings of all of them together.
    int total(RuleId id) const {
        int sum = 0;
        for (int p = 0; p < kit->part_count; ++p) sum += holders(p, id) * part(p).unit->get_rule_value(id);
        return sum;
    }
    // Casters in one part. A combined unit can have two, each with its own tokens and tries.
    int casters(int p) const {
        return part(p).unit->has_rule(RuleId::CasterGroup) ? alive[size_t(p)] > 0 : std::min(2, holders(p, RuleId::Casting));
    }
    // Spell tokens each of them gets a round: Caster(X), or one for each model of a Caster Group.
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
                if (part(p).unit->has_rule(RuleId::CasterGroup) != group) continue;
                for (u8& mine : own[size_t(p)].tokens) {
                    const int over = own[0].tokens[0] + own[0].tokens[1] + own[1].tokens[0] + own[1].tokens[1] - state.spell_tokens;
                    if (over > 0) mine = static_cast<u8>(mine - std::min<int>(mine, over));
                }
            }
    }
    void take_tokens(int n) {
        state.spell_tokens = static_cast<u8>(std::max(0, state.spell_tokens - n));
        sync_tokens();
    }
    // One of its casters, the one with the most tokens, loses n.
    void drain(int n) {
        u8* most = &own[0].tokens[0];
        for (auto& o : own) for (u8& t : o.tokens) if (t > *most) most = &t;
        n = std::min<int>(n, *most);
        *most = static_cast<u8>(*most - n);
        state.spell_tokens = static_cast<u8>(state.spell_tokens - n);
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
    bool can_seize() const { return on_table() && !arrived && !state.is_shaken() && !kit->aircraft; }
};

class ArmyState {
public:
    Table table;
    std::vector<Fighter> units;
    std::vector<int> owner;        // side holding each objective, or -1
    int round = 1;
    int low = 0;                   // the side that deploys along the edge y = 0
    bool deploys_high(const Fighter& f) const { return f.side != low; }

    static f64 base_radius(int tough) {   // round bases of the usual sizes, in inches
        return tough <= 2 ? 0.63 : tough <= 5 ? 0.9 : tough <= 9 ? 1.2 : tough <= 14 ? 1.9 : tough <= 20 ? 2.5 : 3;
    }

    // Directions that fill a disc evenly, as the seeds of a sunflower do.
    static const std::array<Point, MAX_MODELS_PER_UNIT>& sunflower() {
        static const auto seeds = [] {
            std::array<Point, MAX_MODELS_PER_UNIT> out{};
            for (size_t k = 0; k < out.size(); ++k) out[k] = {std::cos(2.39996323 * f64(k)), std::sin(2.39996323 * f64(k))};
            return out;
        }();
        return seeds;
    }
    static f64 model_base(const Fighter& f, int k) { return k ? f.grunt : f.base; }
    static Point model_at(const Fighter& f, Point p, int k) { return {p.x + f.spot[size_t(k)].x, p.y + f.spot[size_t(k)].y}; }
    // "Most models".
    template <class F> static bool most_spots(const Fighter& f, Point p, F wanted) {
        int n = 0;
        for (int k = 0; k < f.spots; ++k) n += wanted(model_at(f, p, k), model_base(f, k));
        return 2 * n > f.spots;
    }
    bool most_near_terrain(const Fighter& f) const { return most_spots(f, f.at, [&](Point p, f64 base) { return table.near_terrain(p, base + 1); }); }
    bool most_in_cover(const Fighter& f, Point p) const {
        if (f.spots == 1) return table.inside(p, Terrain::COVER);
        return table.touches(p, p, f.radius, Terrain::COVER) && most_spots(f, p, [&](Point m, f64 base) { return table.inside(m, Terrain::COVER, base); });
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
        f.state.table.grounded_defense = f.table_rules().grounded_defense;
        f.state.table.grounded_evasion = f.table_rules().grounded_evasion;
        // A dead caster's tokens are gone.
        int level = 0;
        for (int p = 0; p < f.kit->part_count; ++p) {
            const int casters = f.casters(p);
            level += casters * f.caster_level(p);
            for (int c = casters; c < 2; ++c) {
                u8& lost = f.own[size_t(p)].tokens[size_t(c)];
                f.state.spell_tokens = static_cast<u8>(f.state.spell_tokens - std::min(f.state.spell_tokens, lost));
                lost = 0;
            }
        }
        f.state.caster_value = static_cast<u8>(level);
        if (!f.state.alive_count) return;
        f.stood = f.alive;
        const f64 old_radius = f.radius, old_grunt = f.grunt;
        f.radius = f.state.alive_count == 1 ? f.base : 1.25 * std::sqrt(area);
        f.grunt = f.base;
        if (f.alive[0] && f.alive[1]) f.grunt = base_radius(body.models[f.part(0).first + f.part(0).count - 1].tough);
        f.width = f.state.alive_count == 1 ? f.base : std::max(f.base, 0.7 * f.radius);
        if (f.radius != old_radius || f.grunt != old_grunt) {
            f.spots = f.state.alive_count;
            for (int k = 0; k < f.spots; ++k) {
                const Point way = sunflower()[size_t(k)];
                const f64 out = f.spots == 1 ? 0 : (f.radius - f.grunt) * std::sqrt((k + 0.5) / f.spots);
                f.spot[size_t(k)] = {way.x * out, way.y * out};
            }
        }
        f.advance = f.rush = f.charge = 99;
        for (int p = 0; p < f.kit->part_count; ++p) {
            if (!f.alive[size_t(p)]) continue;
            f.advance = std::min(f.advance, f.part(p).advance);
            f.rush = std::min(f.rush, f.part(p).rush);
            f.charge = std::min(f.charge, f.part(p).charge);
        }
        f.flying = f.kit->aircraft || f.all_have(RuleId::Flying);
        if (f.kit->aircraft) {             // only Advances, and 30" further
            f.advance += 30;
            f.rush = f.advance;
            f.charge = 0;
        }
        f.strider = f.flying || f.all_have(RuleId::Strider);
        f.immobile = f.has(RuleId::Immobile);
        f.cumbersome = f.has(RuleId::Cumbersome);
    }

    // ---- measuring -------------------------------------------------------------------
    static f64 gap(const Fighter& a, Point pa, const Fighter& b, Point pb) {
        return std::max(0.0, distance(pa, pb) - a.radius - b.radius);
    }
    static f64 gap(const Fighter& a, const Fighter& b) { return gap(a, a.at, b, b.at); }
    // Between the closest models, in full inches.
    static int range_to(const Fighter& a, Point from, const Fighter& b) {
        return std::max(1, int(std::ceil(gap(a, from, b, b.at) - 1e-9)));
    }
    static bool at_objective(const Fighter& f, Point p, Point o) { return distance(p, o) <= f.radius + Table::SEIZE; }

    // Nobody sees through another unit, whatever its size. Units that stand in contact can
    // overlap a little, so one that surrounds an end of the line doesn't count.
    static bool hides(const Fighter& g, Point a, Point b) {
        return segment_distance(a, b, g.at) < g.radius && distance(a, g.at) >= g.radius && distance(b, g.at) >= g.radius;
    }
    bool blocked_by_units(Point a, Point b, const Fighter& from, const Fighter& to) const {
        for (const auto& g : units)
            if (&g != &from && &g != &to && g.solid() && hides(g, a, b)) return true;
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

    // What each model of `f`, standing at `from`, has in front of it.
    struct View {
        std::array<f64, MAX_MODELS_PER_UNIT> near, blind;   // inches to the closest enemy model it sees, and to the closest at all
        bool hidden = false;       // most of the target's models are behind something, from the middle of f
    };
    // `each`: set to the inches from each model of g to the closest model of f that sees it.
    View view(const Fighter& f, Point from, const Fighter& g, std::array<f64, MAX_MODELS_PER_UNIT>* each = nullptr) const {
        if (each) each->fill(1e9);
        View v;
        v.near.fill(1e9);
        v.blind.fill(1e9);
        // Only what reaches into the space between the two can be in the way.
        const f64 wide = std::max(f.radius, g.radius);
        std::array<const Terrain*, 32> walls;
        std::array<const Fighter*, 64> others;
        size_t wall_count = 0, other_count = 0;
        for (const auto& t : table.terrain)
            if (t.has(Terrain::SIGHT) && wall_count < walls.size() && t.touched_by(from, g.at, wide)) walls[wall_count++] = &t;
        for (const auto& u : units)
            if (&u != &f && &u != &g && u.solid() && other_count < others.size() && segment_distance(from, g.at, u.at) < u.radius + wide) others[other_count++] = &u;
        const auto clear = [&](Point a, Point b) {
            for (size_t k = 0; k < wall_count; ++k) if (!walls[k]->contains(a) && !walls[k]->contains(b) && walls[k]->crossed_by(a, b)) return false;
            for (size_t k = 0; k < other_count; ++k) if (hides(*others[k], a, b)) return false;
            return true;
        };
        // Of one or two big models the flanks can be seen, too.
        struct Mark { Point at; int model; };
        std::array<Mark, MAX_MODELS_PER_UNIT + 4> marks;
        size_t mark_count = 0;
        const f64 d = std::max(1e-6, distance(from, g.at));
        const Point side{-(g.at.y - from.y) / d * 0.7, (g.at.x - from.x) / d * 0.7};
        const int faces = g.spots < 3 ? 3 : 1;
        for (int m = 0; m < g.spots; ++m) {
            const Point p = model_at(g, g.at, m);
            const f64 r = model_base(g, m);
            for (const int k : {0, -1, 1}) if (k == 0 || faces > 1) marks[mark_count++] = {{p.x + k * r * side.x, p.y + k * r * side.y}, m};
        }
        if (wall_count + other_count) {
            int behind = 0;
            for (size_t k = 0; k < mark_count; k += size_t(faces)) {
                int blocked = 0;
                for (int n = 0; n < faces; ++n) blocked += !clear(from, marks[k + size_t(n)].at);
                behind += 2 * blocked > faces;
            }
            v.hidden = 2 * behind > g.spots;
        }
        for (int k = 0; k < f.spots; ++k) {
            const Point p = model_at(f, from, k);
            const f64 own = model_base(f, k);
            f64 &near = v.near[size_t(k)], &blind = v.blind[size_t(k)];
            for (size_t n = 0; n < mark_count; ++n) {
                const int m = marks[n].model;
                const f64 inches = std::max(0.0, distance(p, model_at(g, g.at, m)) - own - model_base(g, m));
                blind = std::min(blind, inches);
                if (inches >= near && !(each && inches < (*each)[size_t(m)])) continue;
                if (wall_count + other_count && !clear(p, marks[n].at)) continue;
                near = std::min(near, inches);
                if (each) (*each)[size_t(m)] = std::min((*each)[size_t(m)], inches);
            }
        }
        return v;
    }
    // Models of one part of f with an enemy in range.
    static int in_range(const Fighter& f, int p, const std::array<f64, MAX_MODELS_PER_UNIT>& inches, int range) {
        const int hero = f.alive[0] ? f.alive[1] : 0, first = p ? 0 : hero, last = p && f.alive[0] ? hero : f.spots;
        int n = 0;
        for (int k = first; k < last; ++k) n += inches[size_t(k)] <= range + 1e-9;
        return n;
    }

    // ---- melee -----------------------------------------------------------------------
    // How many of f's models find room within 3" of g, on f's side of it.
    static int room_to_strike(const Fighter& f, const Fighter& g) {
        int n = 0;
        for (f64 back = 0; back <= 3 && n < f.spots; back += 2 * f.grunt)
            n += std::max(1, int(3.14159265358979 * (g.radius + back + f.grunt) / (2 * f.grunt)));
        return std::min(n, f.spots);
    }
    // And how many get there when each can move `inches`, with f at `from`.
    static int strikers(const Fighter& f, Point from, const Fighter& g, f64 inches) {
        int n = 0;
        for (int k = 0; k < f.spots; ++k) n += distance(model_at(f, from, k), g.at) - model_base(f, k) - g.radius <= inches + 3 + 1e-6;
        return std::clamp(n, 1, room_to_strike(f, g));
    }

    // ---- moving ----------------------------------------------------------------------
    static bool ignores_difficult(const Fighter& f) { return f.strider || f.state.modifiers.has_rule(RuleId::Flying); }
    static bool flies(const Fighter& f) { return f.flying || f.state.modifiers.has_rule(RuleId::Flying); }
    // The squad and its Hero move together, so the slower one counts.
    template <class F> static int slower(const Fighter& f, F inches) {
        int least = 99;
        for (int p = 0; p < f.kit->part_count; ++p) if (f.alive[size_t(p)]) least = std::min(least, int(inches(*f.part(p).unit)));
        return least;
    }
    static int enhanced(const Fighter& f) { return slower(f, [&](const Unit& u) { return GameState::enhanced_speed(u, f.state); }); }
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
        if (f.kit->aircraft) return 0;
        return cap(f, f.rush + 2 * (f.state.speed_spell + enhanced(f) + buffed(f)) + f.state.rush_spell + 4 * feat_ready(f) +
                      6 * bool(f.move_buffs & army_detail::RAPID_RUSH_BUFF));
    }
    static f64 charge_of(const Fighter& f, const Fighter& foe) {
        if (f.kit->aircraft || foe.kit->aircraft) return 0;
        const int base = std::max(0, f.charge + 2 * (f.state.speed_spell + enhanced(f) + buffed(f)) + 4 * feat_ready(f) + 2 * f.all_have(RuleId::VersatileReachAura));
        return cap(f, slower(f, [&](const Unit& u) { return GameState::adjusted_range(base, true, u, foe.target_unit(), foe.state, &f.state); }));
    }

    // Would going there mean rolling for dangerous terrain, on the way or where it stands now?
    bool dangerous_way(const Fighter& f, const Way& way) const {
        if (flies(f)) return false;
        return table.touches(f.at, f.at, f.width, Terrain::DANGEROUS) || (way.bent
            ? table.touches(way.start, way.bend, f.width, Terrain::DANGEROUS) || table.touches(way.bend, way.to, f.width, Terrain::DANGEROUS)
            : table.touches(way.start, way.to, f.width, Terrain::DANGEROUS));
    }
    // Does difficult ground on the way hold it to 6"?
    bool slowed(const Fighter& f, const Way& way) const {
        return way.bent ? slowed(f, way.start, way.bend) || slowed(f, way.bend, way.to) : slowed(f, way.start, way.to);
    }
    bool dangerous_way(const Fighter& f, Point to) const { return dangerous_way(f, Way{f.at, {}, to}); }

    static Point toward(Point from, Point to, f64 amount) {
        const f64 d = distance(from, to);
        if (d < 1e-9 || amount >= d) return to;
        return {from.x + (to.x - from.x) * amount / d, from.y + (to.y - from.y) * amount / d};
    }
    bool slowed(const Fighter& f, Point a, Point b) const { return !ignores_difficult(f) && table.touches(a, b, f.width, Terrain::DIFFICULT); }
    static Point on_table(const Fighter& f, Point to) {
        return {std::clamp(to.x, f.radius, Table::WIDTH - f.radius), std::clamp(to.y, f.radius, Table::DEPTH - f.radius)};
    }
    // Any model in difficult terrain on the way limits the move to 6". `extra` inches are
    // moved separately (Bounding and so on).
    Point reach_toward(const Fighter& f, Point from, Point to, f64 amount, f64 extra) const {
        to = on_table(f, to);
        const Point p = toward(from, to, amount + extra);
        if (amount <= 6 || !slowed(f, from, p)) return p;
        // Not more than 6" into it, but it may stop at the edge.
        f64 free = 0, far = distance(from, p);
        for (int k = 0; k < 7; ++k) {
            const f64 half = (free + far) / 2;
            (slowed(f, from, toward(from, to, half)) ? far : free) = half;
        }
        return toward(from, to, std::max(free, 6 + extra));
    }
    Point reach_toward(const Fighter& f, Point to, f64 amount, f64 extra = 0) const { return reach_toward(f, f.at, to, amount, extra); }
    // Units end over 1" from every other unit, and never move through them. Aircraft ignore
    // all that, and nobody has to keep away from them.
    bool free_spot(const Fighter& f, Point p, int except = -1) const {
        if (p.x < f.base || p.y < f.base || p.x > Table::WIDTH - f.base || p.y > Table::DEPTH - f.base) return false;
        if (f.kit->aircraft) return true;
        for (size_t j = 0; j < units.size(); ++j) {
            const auto& g = units[j];
            if (&g == &f || int(j) == except || !g.solid()) continue;
            const f64 need = f.radius + g.radius + 1, now = distance(f.at, g.at), then = distance(p, g.at);
            if (then < need && !(f.on_table() && then >= now)) return false;
        }
        return true;
    }
    // The first unit in the way from a to b, or -1. Squads pass in a column. The 1" rule is
    // not for charges.
    int in_the_way(const Fighter& f, Point a, Point b, int except, bool charging) const {
        if (flies(f)) return -1;
        int first = -1;
        for (size_t j = 0; j < units.size(); ++j) {
            const auto& g = units[j];
            if (&g == &f || int(j) == except || int(j) == f.carrier || !g.solid()) continue;
            const f64 need = std::min(f.base + g.radius + (charging ? 0 : 1), distance(a, g.at) - 1e-6);
            if (segment_distance(a, b, g.at) < need && (first < 0 || distance(a, g.at) < distance(a, units[size_t(first)].at))) first = int(j);
        }
        return first;
    }
    bool path_clear(const Fighter& f, Point p, int except = -1) const { return in_the_way(f, f.at, p, except, false) < 0; }
    bool can_move_to(const Fighter& f, Point p) const { return free_spot(f, p) && path_clear(f, p); }

    // Where to turn to get from a to b around what is in the way: a unit, or difficult ground.
    int bends(const Fighter& f, Point a, Point b, int except, bool charging, std::array<Point, 8>& out) const {
        int n = 0;
        const int block = in_the_way(f, a, b, except, charging);
        if (block >= 0) {
            const auto& g = units[size_t(block)];
            const f64 clear = f.base + g.radius + (charging ? 0.05 : 1.05), da = distance(a, g.at), db = distance(b, g.at);
            if (da <= clear || db <= clear) return 0;
            for (const f64 side : {1.0, -1.0}) {           // where the two tangents to the circle around it meet
                const f64 out_a = std::atan2(g.at.y - a.y, g.at.x - a.x) + side * std::asin(clear / da);
                const f64 out_b = std::atan2(g.at.y - b.y, g.at.x - b.x) - side * std::asin(clear / db);
                const Point u{std::cos(out_a), std::sin(out_a)}, w{std::cos(out_b), std::sin(out_b)};
                const f64 cross = u.x * w.y - u.y * w.x;
                if (std::abs(cross) < 1e-9) continue;
                const f64 t = ((b.x - a.x) * w.y - (b.y - a.y) * w.x) / cross;
                if (t > 0) out[size_t(n++)] = {a.x + t * u.x, a.y + t * u.y};
            }
            return n;
        }
        if (ignores_difficult(f)) return 0;
        const f64 off = f.width + 0.05;
        for (const auto& t : table.terrain)
            if (t.has(Terrain::DIFFICULT) && t.touched_by(a, b, f.width)) {
                for (const Point p : {Point{t.x0 - off, t.y0 - off}, Point{t.x0 - off, t.y1 + off}, Point{t.x1 + off, t.y0 - off}, Point{t.x1 + off, t.y1 + off}}) out[size_t(n++)] = p;
                break;
            }
        return n;
    }
    static bool bend_on_table(const Fighter& f, Point p) { return p.x >= f.base && p.y >= f.base && p.x <= Table::WIDTH - f.base && p.y <= Table::DEPTH - f.base; }

    static f64 teleport(const Fighter& f, bool rush) {
        return f.all_have(RuleId::Teleport) || f.state.modifiers.has_rule(RuleId::Teleport) ? rush ? 6 : 3 : 0;
    }

    // As far as it gets towards `to`: straight, or if that is blocked or slowed and `bend` is
    // set, around it.
    bool way_toward(const Fighter& f, Point to, f64 amount, f64 extra, f64 placing, bool bend, Way& way) const {
        way = {f.at, {}, f.at};
        to = on_table(f, to);
        if (placing > 0) {
            const Point p = toward(f.at, to, placing);
            if (free_spot(f, p)) { way.start = p; way.placed = true; }
        }
        const Point from = way.start;
        // The end of a leg, or a little short of it when there is no room.
        const auto stop = [&](Point a, Point& p, f64 most) {
            for (int tries = 0; ; ++tries) {
                if (free_spot(f, p) && in_the_way(f, a, p, -1, false) < 0) return true;
                if (tries == most) return false;
                p = toward(p, a, 1.5);
            }
        };
        way.to = reach_toward(f, from, to, amount, extra);
        const f64 whole = std::min(distance(from, to), amount + extra);
        bool found = stop(from, way.to, 3);
        way.length = distance(from, way.to);
        if (!found && way.placed && free_spot(f, from)) { way.to = from; way.length = 0; found = true; }
        if (!bend || (found && way.length > whole - 0.5)) return found;
        f64 left = found ? distance(way.to, to) - 0.5 : 1e9;
        std::array<Point, 8> turns;
        const int count = bends(f, from, toward(from, to, whole), -1, false, turns);
        for (int k = 0; k < count; ++k) {
            const Point turn = turns[size_t(k)];
            const f64 leg = distance(from, turn);
            if (leg >= amount + extra || !bend_on_table(f, turn) || in_the_way(f, from, turn, -1, false) >= 0) continue;
            Point end = toward(turn, to, amount + extra - leg);
            if (amount > 6 && (slowed(f, from, turn) || slowed(f, turn, end))) {
                if (leg >= 6 + extra) continue;
                end = toward(turn, to, 6 + extra - leg);
            }
            if (!stop(turn, end, 2) || distance(end, to) >= left) continue;
            left = distance(end, to);
            way.bend = turn;
            way.to = end;
            way.bent = found = true;
            way.length = leg + distance(turn, end);
        }
        return found;
    }

    // Getting out of a transport: anywhere free next to it.
    bool free_spot_from_transport(const Fighter& f, Point p, int carrier) const {
        const auto& t = units[size_t(carrier)];
        return free_spot(f, p, carrier) && distance(p, t.at) >= t.radius + f.radius - 1e-6 && in_the_way(f, t.at, p, carrier, false) < 0;
    }

    // Room for a unit in contact with, or stepping back from, `except`: squads can bend
    // around others a little, but not stand on them.
    bool fits(const Fighter& f, Point p, int except, int also = -1) const {
        if (p.x < f.base || p.y < f.base || p.x > Table::WIDTH - f.base || p.y > Table::DEPTH - f.base) return false;
        for (size_t j = 0; j < units.size(); ++j) {
            const auto& g = units[j];
            if (&g != &f && int(j) != except && int(j) != also && g.solid() && distance(p, g.at) < f.radius + g.radius - 0.25 * f.radius) return false;
        }
        return true;
    }

    // Places in contact with g, for f coming from `from`: straight in, or else from the side.
    static std::array<Point, 5> contacts(const Fighter& f, Point from, const Fighter& g) {
        const f64 now = std::max(1e-9, distance(from, g.at)), touch = f.radius + g.radius;
        const Point in{(from.x - g.at.x) * touch / now, (from.y - g.at.y) * touch / now};
        std::array<Point, 5> out;
        size_t n = 0;
        for (const f64 turn : {0.0, 0.35, -0.35, 0.7, -0.7})
            out[n++] = {g.at.x + in.x * std::cos(turn) - in.y * std::sin(turn), g.at.y + in.x * std::sin(turn) + in.y * std::cos(turn)};
        return out;
    }

    // Where a charge ends and how it gets there, if the target can be reached. `extra`: inches
    // moved besides the charge.
    bool charge_way(size_t i, size_t foe, f64 extra, Way& way) const {
        const auto& f = units[i];
        if (f.immobile || f.cumbersome || f.kit->aircraft || units[foe].kit->aircraft) return false;
        return contact_way(i, foe, charge_of(f, units[foe]) + extra, extra, teleport(f, false), true, way);
    }
    // Room it takes in a transport: 1 for each Tough(1) model or Hero, 3 for the others.
    static int spaces(const Fighter& f) {
        const auto& body = f.kit->body;
        int room = 0;
        for (u8 m = 0; m < body.model_count; ++m)
            if (f.state.models[m].is_alive()) room += body.models[m].tough == 1 || body.models[m].is_hero || (f.kit->part_count == 1 && body.has_rule(RuleId::Hero)) ? 1 : 3;
        return room;
    }
    int room_in(size_t transport) const {
        int room = units[transport].kit->transport;
        for (const auto& f : units) if (f.carrier == int(transport) && !f.out()) room -= spaces(f);
        return room;
    }
    // Into contact with a transport to get in, with a Rush or else an Advance.
    bool board_way(size_t i, size_t transport, const std::array<f64, 3>& extra, Way& way) const {
        const auto &f = units[i], &t = units[transport];
        const bool rush = !f.cumbersome;
        if (i == transport || t.side != f.side || f.kit->transport || !t.on_table() || !t.kit->transport || f.carrier >= 0 || f.immobile || !f.kit->size ||
            spaces(f) > room_in(transport)) return false;
        return contact_way(i, transport, (rush ? rush_of(f) : advance_of(f)) + extra[rush], extra[rush], teleport(f, rush), false, way);
    }
    bool contact_way(size_t i, size_t foe, f64 reach, f64 extra, f64 placing, bool charging, Way& way) const {
        const auto& f = units[i];
        const auto& g = units[foe];
        const f64 touch = f.radius + g.radius;
        way = {f.at, {}, f.at};
        const f64 now = distance(f.at, g.at);
        if (now - touch > reach + placing) return false;
        if (now < 1e-6) return true;
        if (placing > 0) {
            const Point p = toward(f.at, g.at, std::min(placing, now - touch - 1.01));
            if (now - touch > 1.01 && free_spot(f, p)) { way.start = p; way.placed = true; }
        }
        const Point from = way.start;
        const f64 left = distance(from, g.at);
        if (left - touch > reach) return false;
        const auto spots = contacts(f, from, g);
        const auto slow = [&](Point a, Point b) { return reach > 6 + extra && slowed(f, a, b); };
        std::array<bool, 5> room;
        for (size_t k = 0; k < spots.size(); ++k) {
            room[k] = fits(f, spots[k], int(foe));
            const f64 length = distance(from, spots[k]);
            if (!room[k] || (left > touch && length > reach) || (length > 6 + extra && slow(from, spots[k])) || in_the_way(f, from, spots[k], int(foe), charging) >= 0) continue;
            way.to = spots[k];
            way.length = length;
            return true;
        }
        for (size_t k = 0; k < spots.size(); ++k) {
            if (!room[k]) continue;
            std::array<Point, 8> turns;
            const int count = bends(f, from, spots[k], int(foe), charging, turns);
            for (int n = 0; n < count; ++n) {
                const Point turn = turns[size_t(n)];
                const f64 length = distance(from, turn) + distance(turn, spots[k]);
                if (length > reach || !bend_on_table(f, turn) || (length > 6 + extra && (slow(from, turn) || slow(turn, spots[k]))) ||
                    in_the_way(f, from, turn, int(foe), charging) >= 0 || in_the_way(f, turn, spots[k], int(foe), charging) >= 0) continue;
                way.bend = turn;
                way.to = spots[k];
                way.length = length;
                way.bent = true;
                return true;
            }
        }
        return false;
    }
    bool charge_spot(size_t i, size_t foe, f64 extra, Point& spot) const {
        Way way;
        const bool found = charge_way(i, foe, extra, way);
        spot = way.to;
        return found;
    }
    // A charge out of a transport, ending fully within 6" of it.
    bool charge_from_transport(size_t i, size_t foe, Way& way) const {
        const auto& f = units[i];
        const auto& t = units[size_t(f.carrier)];
        if (f.cumbersome || units[foe].kit->aircraft) return false;
        const f64 reach = exit_reach(f);
        for (const Point p : contacts(f, t.at, units[foe])) {
            if (distance(p, t.at) > reach || !fits(f, p, int(foe), f.carrier) || in_the_way(f, t.at, p, int(foe), true) >= 0) continue;
            way = {t.at, {}, p, distance(t.at, p)};
            return true;
        }
        return false;
    }
    f64 exit_reach(const Fighter& f) const {
        const f64 inside = units[size_t(f.carrier)].radius;
        return std::max(inside + f.radius + 0.1, inside + 6 - f.radius);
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
        for (size_t i = units.size(); i-- > 0;)          // what a unit brought holds for it; those come later in the list
            if (holds[i] && units[i].from >= 0) holds[size_t(units[i].from)] = true;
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
