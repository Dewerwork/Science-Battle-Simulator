#include "rules/deployment_rules.hpp"
#include "core/unit.hpp"
#include "engine/rule_aware_ai.hpp"
#include <unordered_map>
#include <algorithm>

namespace battle {

// ==============================================================================
// Deployment Rules Registry
// ==============================================================================

// Ambush deployment minimum distance from enemy
constexpr i8 AMBUSH_MIN_DISTANCE = 10;  // "over 9\""

namespace {

std::unordered_map<u16, DeploymentRuleDefinition> g_deployment_rules;
// Filled once. Worker threads call init_deployment_rules() concurrently, so the
// fill must not race (it corrupted the heap on MSVC builds).
void fill_deployment_rules() {

    // Scout - Forward deploy up to 9" ahead of the deployment zone
    g_deployment_rules[static_cast<u16>(RuleId::Scout)] = {
        RuleId::Scout,
        DeploymentType::Scout,
        SCOUT_FORWARD,
        {true, false, 0.3f}  // Prefers forward position
    };

    // Ambush - Set aside before deployment, deploy after round 1, 9"+ from enemy
    // Units with Ambush can't seize/contest objectives on the round they deploy
    g_deployment_rules[static_cast<u16>(RuleId::Ambush)] = {
        RuleId::Ambush,
        DeploymentType::Ambush,
        0,  // Starts in reserve (position set when deploying)
        {true, true, 0.4f}  // Delayed deployment with flexibility
    };

    // Note: DeepStrike and Infiltrate are placeholders for future expansion
    // They would require more complex game state tracking
}

void init_deployment_rules() {
    static const bool filled = (fill_deployment_rules(), true);
    (void)filled;
}

}  // anonymous namespace

// ==============================================================================
// Public API
// ==============================================================================

void register_deployment_rules() {
    init_deployment_rules();
}

const DeploymentRuleDefinition* get_deployment_rule(RuleId id) {
    init_deployment_rules();
    auto it = g_deployment_rules.find(static_cast<u16>(id));
    if (it != g_deployment_rules.end()) {
        return &it->second;
    }
    return nullptr;
}

bool is_deployment_rule(RuleId id) {
    return get_deployment_rule(id) != nullptr;
}

// ==============================================================================
// DeploymentProcessor Implementation
// ==============================================================================

i8 DeploymentProcessor::calculate_starting_position(
    const Unit& unit,
    bool is_unit_a)
{
    i8 base_position = is_unit_a ? STANDARD_DEPLOY_A : STANDARD_DEPLOY_B;

    // Ambush: a unit that is set aside is not on the table
    // Return a special position indicating "off table"
    // The position will be set when the unit deploys from reserve
    if (unit.has_rule(RuleId::Ambush) && unit.ai_type == AIType::Melee) {
        // Use a far position to indicate reserve (will be updated on deployment)
        // Unit A: -24 (far left), Unit B: +24 (far right)
        return is_unit_a ? -24 : 24;
    }

    // Scout: as far forward as it goes. scout_ahead() may prefer less, knowing the enemy.
    if (unit.has_rule(RuleId::Scout)) {
        base_position += is_unit_a ? SCOUT_FORWARD : -SCOUT_FORWARD;
    }

    return base_position;
}

DeploymentType DeploymentProcessor::get_deployment_type(const Unit& unit) {
    // Check rules in priority order
    if (unit.has_rule(RuleId::Ambush)) {
        return DeploymentType::Ambush;
    }
    if (unit.has_rule(RuleId::Scout)) {
        return DeploymentType::Scout;
    }
    // Future: Check for DeepStrike, Infiltrate

    return DeploymentType::Standard;
}

DeploymentRuleContext DeploymentProcessor::build_context(
    const Unit& unit,
    bool is_unit_a)
{
    DeploymentRuleContext ctx{};
    ctx.unit = &unit;
    ctx.is_unit_a = is_unit_a;

    // Set positions
    ctx.standard_position = is_unit_a ? STANDARD_DEPLOY_A : STANDARD_DEPLOY_B;
    ctx.forward_position = is_unit_a ?
        (STANDARD_DEPLOY_A + SCOUT_FORWARD) :
        (STANDARD_DEPLOY_B - SCOUT_FORWARD);

    // Set ambush zone
    if (is_unit_a) {
        ctx.ambush_min = AMBUSH_MIN_A;
        ctx.ambush_max = AMBUSH_MAX_A;
    } else {
        ctx.ambush_min = AMBUSH_MIN_B;
        ctx.ambush_max = AMBUSH_MAX_B;
    }

    // Check rules
    ctx.has_scout = unit.has_rule(RuleId::Scout);
    ctx.has_ambush = unit.has_rule(RuleId::Ambush);
    ctx.has_deep_strike = false;  // Future expansion
    ctx.has_infiltrate = false;   // Future expansion

    return ctx;
}

static bool may_ambush(const Unit& u) {
    return u.has_rule(RuleId::Ambush) || u.has_rule(RuleId::RapidAmbush) || u.has_rule(RuleId::AmbushingPiercingShot);
}

// How many inches ahead a Scout, or a unit with Vanguard, is placed: a fighter as far as it
// goes, a shooter just far enough to have the enemy in range. B, which acts second, stays out of
// the reach of an enemy that would charge it if it can.
static int placed_ahead(const GameState& state, bool is_unit_a) {
    const Unit& unit = *(is_unit_a ? state.unit_a_ptr : state.unit_b_ptr);
    const Unit& enemy = *(is_unit_a ? state.unit_b_ptr : state.unit_a_ptr);
    // An Immobile unit can't walk to the objective later.
    if (unit.has_rule(RuleId::Immobile) || (is_unit_a ? state.unit_b_in_reserve : state.unit_a_in_reserve)) return SCOUT_FORWARD;
    const int gap = state.pos_b - state.pos_a;
    const bool shoots = unit.ai_type != AIType::Melee && unit.max_range > 0;
    int ahead = SCOUT_FORWARD;
    if (shoots) ahead = std::clamp(gap - state.get_effective_shooting_range(unit, is_unit_a), 0, int(SCOUT_FORWARD));
    if (!is_unit_a && enemy.ai_type != AIType::Shooting) {
        const int reach = state.get_charge_distance(enemy, true) + RuleAwareAI::free_move(enemy);
        ahead = std::min(ahead, std::max(0, gap - reach - 1));
    }
    return ahead;
}

void DeploymentProcessor::apply_deployment(
    GameState& state,
    const Unit& unit_a,
    const Unit& unit_b)
{
    // Setting a unit aside is optional ("may"). Fighters, and whoever may arrive over 3" away,
    // come from reserve; units with guns do better on the table from the start.
    auto starts_off_table = [](const Unit& u) {
        if (u.has_rule(RuleId::Infiltrate) || u.has_rule(RuleId::SurpriseAttack) || u.has_rule(RuleId::InfiltratingPrecisionStrike)) return true;
        return u.ai_type == AIType::Melee && may_ambush(u);
    };
    state.unit_a_in_reserve = starts_off_table(unit_a);
    state.unit_b_in_reserve = starts_off_table(unit_b);

    state.pos_a = state.unit_a_in_reserve ? i8(-24) : STANDARD_DEPLOY_A;
    state.pos_b = state.unit_b_in_reserve ? i8(24) : STANDARD_DEPLOY_B;

    // Up to 9" toward the objective, over 9" away from the enemy unless that has `rule`, too.
    auto place_ahead = [&](bool a, RuleId rule) {
        if (!(a ? unit_a : unit_b).has_rule(rule)) return;
        int ahead = std::min(placed_ahead(state, a), std::abs(a ? state.pos_a : state.pos_b));
        if (!(a ? state.unit_b_in_reserve : state.unit_a_in_reserve) && !(a ? unit_b : unit_a).has_rule(rule))
            ahead = std::min(ahead, state.pos_b - state.pos_a - 10);
        if (ahead > 0) a ? state.pos_a = static_cast<i8>(state.pos_a + ahead) : state.pos_b = static_cast<i8>(state.pos_b - ahead);
    };
    // A places its unit first, then B. Scouts are deployed after all other units. Vanguard and
    // Fanatic move a unit as soon as it is deployed.
    for (const bool scouts : {false, true})
        for (const bool a : {true, false}) {
            const Unit& unit = a ? unit_a : unit_b;
            if ((a ? state.unit_a_in_reserve : state.unit_b_in_reserve) || unit.has_rule(RuleId::Scout) != scouts) continue;
            place_ahead(a, RuleId::Scout);
            place_ahead(a, RuleId::Fanatic);
        }
    // Two units may not stand on the same spot.
    if (state.pos_a == state.pos_b) state.pos_b = static_cast<i8>(state.pos_b + 1);
}

i8 DeploymentProcessor::calculate_ambush_position(
    const Unit& unit,
    bool is_unit_a,
    i8 enemy_position)
{
    // Ambush: Deploy anywhere 9"+ from enemy
    // Choose optimal position based on unit type
    // Unit A deploys on negative side, Unit B on positive side
    i8 safe_distance = AMBUSH_MIN_DISTANCE;

    // Calculate the closest legal position (9" from enemy)
    i8 closest_legal;
    if (is_unit_a) {
        // Unit A is on negative side - deploy at most at enemy_pos - 9"
        // But also stay on negative side (or at least not past enemy)
        closest_legal = enemy_position - safe_distance;
        // If enemy is far positive, we could deploy near objective
        // Clamp to not go past center too far on enemy's side
        if (closest_legal > 0) closest_legal = 0;  // Don't deploy past center
    } else {
        // Unit B is on positive side - deploy at least at enemy_pos + 9"
        closest_legal = enemy_position + safe_distance;
        // Clamp to not go past center on enemy's side
        if (closest_legal < 0) closest_legal = 0;  // Don't deploy past center
    }

    switch (unit.ai_type) {
        case AIType::Melee:
            // Melee units want to be as close as legally possible (9" from enemy)
            return closest_legal;

        case AIType::Shooting:
            // Shooting units prefer to stay at range but close to objective
            // Deploy at a moderate distance, favoring own side
            if (is_unit_a) {
                return std::min(closest_legal, static_cast<i8>(-6));
            } else {
                return std::max(closest_legal, static_cast<i8>(6));
            }

        case AIType::Hybrid:
        default:
            // Hybrid units deploy close to enemy but with flexibility
            return closest_legal;
    }
}

} // namespace battle
