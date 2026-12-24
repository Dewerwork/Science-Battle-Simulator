#pragma once

// The table a full game is played on: terrain, line of sight and cover.
//
// 72" x 48" with 15 pieces, following OPR's tournament guidelines (v3.6.0): over 25% of
// the table covered, at least 6" between large pieces, at least half of them blocking
// line of sight, a third giving Cover, a third Difficult, and two Dangerous.

#include "engine/dice.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace battle {

struct Point { f64 x = 0, y = 0; };
inline f64 length(f64 x, f64 y) { return std::sqrt(x * x + y * y); }   // much faster than std::hypot
inline f64 distance(Point a, Point b) { return length(a.x - b.x, a.y - b.y); }

// Shortest distance from p to the segment a-b.
inline f64 segment_distance(Point a, Point b, Point p) {
    const f64 dx = b.x - a.x, dy = b.y - a.y, len = dx * dx + dy * dy;
    const f64 t = len > 0 ? std::clamp(((p.x - a.x) * dx + (p.y - a.y) * dy) / len, 0.0, 1.0) : 0;
    return length(a.x + t * dx - p.x, a.y + t * dy - p.y);
}

struct Terrain {
    enum Effect : u8 { SIGHT = 1, COVER = 2, DIFFICULT = 4, DANGEROUS = 8 };
    const char* name;
    u8 effects;
    f64 x0, y0, x1, y1;

    bool has(Effect e) const { return effects & e; }
    bool contains(Point p) const { return p.x > x0 && p.x < x1 && p.y > y0 && p.y < y1; }
    Point center() const { return {(x0 + x1) / 2, (y0 + y1) / 2}; }
    f64 distance_to(Point p) const {
        return length(std::max({x0 - p.x, 0.0, p.x - x1}), std::max({y0 - p.y, 0.0, p.y - y1}));
    }
    bool crossed_by(Point a, Point b) const {
        f64 t0 = 0, t1 = 1;
        auto clip = [&](f64 from, f64 delta, f64 lo, f64 hi) {
            if (std::abs(delta) < 1e-12) return from > lo && from < hi;
            f64 u = (lo - from) / delta, v = (hi - from) / delta;
            if (u > v) std::swap(u, v);
            t0 = std::max(t0, u);
            t1 = std::min(t1, v);
            return t0 < t1;
        };
        return clip(a.x, b.x - a.x, x0, x1) && clip(a.y, b.y - a.y, y0, y1);
    }
    // Would something that reaches `width` to each side touch it on the way from a to b?
    bool touched_by(Point a, Point b, f64 width) const {
        if (width <= 0) return crossed_by(a, b);
        if (std::max(a.x, b.x) <= x0 - width || std::min(a.x, b.x) >= x1 + width || std::max(a.y, b.y) <= y0 - width || std::min(a.y, b.y) >= y1 + width) return false;
        if (Terrain{name, effects, x0 - width, y0, x1 + width, y1}.crossed_by(a, b) || Terrain{name, effects, x0, y0 - width, x1, y1 + width}.crossed_by(a, b)) return true;
        for (const Point corner : {Point{x0, y0}, Point{x0, y1}, Point{x1, y0}, Point{x1, y1}})
            if (segment_distance(a, b, corner) < width) return true;
        return false;
    }
};

class Table {
public:
    static constexpr f64 WIDTH = 72, DEPTH = 48, ZONE = 12;
    static constexpr f64 SEIZE = 3;

    std::vector<Terrain> terrain;
    std::vector<Point> objectives;

    // A random number made from dice, so that one seed drives the whole battle.
    static f64 uniform(DiceRoller& dice, f64 lo, f64 hi) {
        int n = 0;
        for (int i = 0; i < 4; ++i) n = n * 6 + dice.roll_d6() - 1;
        return lo + (hi - lo) * n / 1296.0;
    }

    // A random table. In a game between armies the sides place the objectives (ArmyBattle::set_up).
    void set_up(DiceRoller& dice, bool with_terrain = true, bool with_objectives = true) {
        terrain.clear();
        objectives.clear();
        if (with_terrain) place_terrain(dice);
        if (!with_objectives) return;
        const int count = objective_count(dice);
        for (int tries = 0; int(objectives.size()) < count && tries < 1000; ++tries)
            if (const Point p = random_objective(dice); free_for_objective(p)) objectives.push_back(p);
    }
    static int objective_count(DiceRoller& dice) { return (dice.roll_d6() + 1) / 2 + 2; }     // D3+2
    // Objectives go outside the deployment zones, over 9" apart.
    bool free_for_objective(Point p) const {
        return p.x >= 0 && p.x <= WIDTH && p.y > ZONE && p.y < DEPTH - ZONE &&
            std::all_of(objectives.begin(), objectives.end(), [&](Point o) { return distance(o, p) > 9; });
    }
    static Point random_objective(DiceRoller& dice) { return {uniform(dice, 0.5, WIDTH - 0.5), uniform(dice, ZONE + 0.1, DEPTH - ZONE - 0.1)}; }

    // A sight blocker hides what is behind it. Units can see into and out of the one they are in.
    bool sees(Point a, Point b) const {
        for (const auto& t : terrain)
            if (t.has(Terrain::SIGHT) && !t.contains(a) && !t.contains(b) && t.crossed_by(a, b)) return false;
        return true;
    }

    // `base`: the radius that has to be fully inside, 0 for the middle.
    bool inside(Point p, Terrain::Effect e, f64 base = 0) const {
        return std::any_of(terrain.begin(), terrain.end(), [&](const Terrain& t) {
            return t.has(e) && p.x - base > t.x0 && p.x + base < t.x1 && p.y - base > t.y0 && p.y + base < t.y1; });
    }
    bool crosses(Point a, Point b, Terrain::Effect e) const {
        return std::any_of(terrain.begin(), terrain.end(), [&](const Terrain& t) { return t.has(e) && t.crossed_by(a, b); });
    }
    bool touches(Point a, Point b, f64 width, Terrain::Effect e) const {
        return std::any_of(terrain.begin(), terrain.end(), [&](const Terrain& t) { return t.has(e) && t.touched_by(a, b, width); });
    }
    bool near_terrain(Point p, f64 inches) const {
        return std::any_of(terrain.begin(), terrain.end(), [&](const Terrain& t) { return t.distance_to(p) <= inches; });
    }

private:
    void place_terrain(DiceRoller& dice) {
        struct Kind { const char* name; u8 effects; int count; };
        static constexpr Kind kinds[] = {
            {"ruin", Terrain::SIGHT | Terrain::COVER, 5},
            {"forest", Terrain::SIGHT | Terrain::COVER | Terrain::DIFFICULT, 3},
            {"swamp", Terrain::DIFFICULT, 3},
            {"barricades", Terrain::COVER, 2},
            {"minefield", Terrain::DANGEROUS, 2},
        };
        std::array<const Kind*, 15> deck{};
        size_t n = 0;
        for (const auto& k : kinds) for (int i = 0; i < k.count; ++i) deck[n++] = &k;
        for (size_t i = deck.size() - 1; i > 0; --i)
            std::swap(deck[i], deck[std::min(i, size_t(uniform(dice, 0, f64(i + 1))))]);
        // One piece in each cell of a 5 x 3 grid, 3" from the cell's edges.
        constexpr f64 CELL_X = WIDTH / 5, CELL_Y = DEPTH / 3;
        for (size_t i = 0; i < deck.size(); ++i) {
            const f64 w = uniform(dice, 7, CELL_X - 6), h = uniform(dice, 7, CELL_Y - 6);
            const f64 x = f64(i % 5) * CELL_X + uniform(dice, 3, CELL_X - 3 - w);
            const f64 y = f64(i / 5) * CELL_Y + uniform(dice, 3, CELL_Y - 3 - h);
            terrain.push_back({deck[i]->name, deck[i]->effects, x, y, x + w, y + h});
        }
    }
};

} // namespace battle
