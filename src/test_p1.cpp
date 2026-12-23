#include "engine/game_runner.hpp"
#include "parser/unit_parser.hpp"
#include "core/faction_rules.hpp"
#include <iostream>
#include <stdexcept>
using namespace battle;
#define CHECK(x) do { if (!(x)) throw std::runtime_error(std::string(__func__) + ": " #x); } while(false)

static Unit make_unit(std::string rules = "Tough(9)") {
    auto parsed = UnitParser::parse_string("Guard [1] Q4+ D4+ | 100pts | " +
        rules + "\nRifle (24\", A1)\n", "Alien Hives");
    CHECK(parsed.units.size() == 1);
    return parsed.units.front();
}

namespace battle {
struct P1Scenarios {
    DiceRoller dice{21};
    GameRunner game{dice};
    GameState& state = game.state_;
    Unit a = make_unit(), b = make_unit();

    void movement() {
        state.init(a,b);
        state.pos_a = -2;
        state.pos_b = 0;
        CHECK(!state.cross(true,3));
        a.add_rule(RuleId::Flying);
        CHECK(!state.cross(true,3));
        CHECK(state.cross(true,4));
        CHECK(state.pos_a == 2 && state.distance_between() == 2);   // over 1" away
        dice.prescribe({6});
        game.execute_charge(true);
        // A charged unit that has not activated still strikes back, then holds the
        // objective and shoots on its own activation instead of falling back.
        CHECK(state.pos_a == 1 && state.state_b.is_fatigued);
        dice.prescribe({4,1});
        game.activate_unit(false);
        CHECK(state.pos_b == 0 && state.view(true).model_wounds_taken(0) == 1);
        state.pos_b = 0;
        state.state_b.activated = true;
        game.execute_charge(true);
        CHECK(state.state_b.is_fatigued);
        a.add_rule(RuleId::HitAndRunFighter);
        game.escape(true,false);
        CHECK(state.pos_a == 1);
        game.escape(true,true);
        game.escape(true,true);
        CHECK(state.pos_a == 3);   // away from the enemy, but not off the objective
        a = make_unit("Infiltrate");
        state.init(a,b);
        DeploymentProcessor::apply_deployment(state,a,b);
        state.current_round = 2;
        state.pos_b = 0;
        game.deploy_ambush_units();
        CHECK(state.distance_between() == 4 && !state.eligible(true));
        a = make_unit("Rapid Ambush");
        a.ai_type = AIType::Melee;          // shooters stay on the table
        b = make_unit("Repel Ambushers");
        state.init(a,b);
        DeploymentProcessor::apply_deployment(state,a,b);
        CHECK(state.pos_b == STARTING_DISTANCE);
        state.current_round = 1;
        game.deploy_ambush_units();
        CHECK(state.present(true) && state.distance_between() == 13);
    }

    void combat() {
        auto volley = [&](std::string rules, RuleId weapon, std::vector<u8> faces,
                          std::string defense="Tough(9)", bool moved=false, int wounds=0) {
            a = make_unit(rules);
            b = make_unit(defense);
            if (weapon != RuleId::None) a.weapons[0].add_rule(weapon);
            state.init(a,b);
            state.state_b.activated = state.state_b.moved = moved;
            state.state_b.models[0].wounds_taken = wounds;
            dice.prescribe(faces);
            return game.combat_.resolve_shooting_phased(state.view(true),state.view(false),12,false).wounds_dealt;
        };
        for (auto rule : {"Bloodborn","Predator","Predator Shooter"}) {
            CHECK(volley(rule,RuleId::None,{6,1,1}) == 1);
            CHECK(volley(rule,RuleId::None,{6,6,1,1}) == 2);
        }
        CHECK(volley("Enhanced Bloodborn",RuleId::None,{5,1}) == 1);
        CHECK(volley("Bloodborn, Enhanced Bloodborn",RuleId::None,{5,5,1,1}) == 2);
        CHECK(volley("Bloodborn, Enhanced Bloodborn",RuleId::None,{6,6,1,1}) == 2);
        CHECK(volley("Targeting Visor",RuleId::None,{3}) == 0);
        CHECK(volley("Targeting Visor",RuleId::None,{6,1,1}) == 2);
        CHECK(volley("Watchborn",RuleId::None,{3,1}) == 1);
        CHECK(volley("Havocbound",RuleId::None,{4,4}) == 1);
        CHECK(volley("Tough(3)",RuleId::None,{4},"Changebound") == 0);
        CHECK(volley("Tough(3)",RuleId::None,{4,1},"Changebound",true) == 1);
        CHECK(volley("Tough(3)",RuleId::None,{4,3},"Sturdy") == 0);
        CHECK(volley("Tough(3)",RuleId::None,{4,3},"Sturdy",true) == 1);
        for (u8 face : {4,5,6}) CHECK(volley("Tough(3)",RuleId::Fragment,{4,face,1}) == 1);
        CHECK(volley("Tough(3)",RuleId::Decimate,{4,6,1}) == 1);
        CHECK(volley("Tough(3)",RuleId::Decimate,{4,6},"Tough(8)",false,4) == 0);
        CHECK(volley("Tough(3)",RuleId::Disintegrate,{4,5},"Tough(3), Regeneration") == 1);
        CHECK(volley("Tough(3)",RuleId::Disintegrate,{4,4},"Tough(2)") == 0);
        a = make_unit("Takedown Strike(1)");
        b = make_unit();
        b.models[1] = b.models[0];
        b.model_count = 2;
        b.models[1].tough = 5;
        b.models[1].is_hero = true;
        state.init(a,b);
        CHECK(game.combat_.select_model(state.view(false),false,10) == 0);   // the most wounds
        CHECK(game.combat_.select_model(state.view(false),false) == 1);      // the same wounds: closest to dying
        CHECK(game.combat_.select_model(state.view(false),true) == 1);
        dice.prescribe({2,1});
        for(int i=0;i<2;i++) CHECK(game.combat_.resolve_melee_phased(state.view(true),state.view(false),true).wounds_dealt == (i?0:3));
        CHECK(state.view(false).model_wounds_taken(1) == 3);
        a.weapons[0].add_rule(RuleId::Sniper);
        a.weapons[0].add_rule(RuleId::Blast,3);
        dice.prescribe({4,1});
        CHECK(game.combat_.resolve_shooting_phased(state.view(true),state.view(false),12,false).wounds_dealt == 1);
        CHECK(state.view(false).model_wounds_taken(1) == 4);
        a = make_unit("Flying, Crossing Attack(1)");
        a.weapons[0].add_rule(RuleId::CrossingStrike);
        state.init(a,b);
        state.pos_a = -1;
        state.pos_b = 0;
        dice.prescribe({6,4,1});
        CHECK(!state.can_shoot(true));
        game.travel(true,3);
        CHECK(state.pos_a == 2 && state.view(false).total_wounds_remaining() == 12);
        CHECK(!game.combat_.resolve_shooting_phased(state.view(true),state.view(false),1,true).wounds_dealt);
    }

    void prerequisites() {
        struct Case { const char* name; RuleId base, upgrade; };
        constexpr Case cases[] = {
            {"Hive Bond", RuleId::HiveBond, RuleId::EnhancedHiveBond},
            {"Devout", RuleId::Devout, RuleId::EnhancedDevout},
            {"Bloodborn", RuleId::Bloodborn, RuleId::EnhancedBloodborn},
            {"Changebound", RuleId::Changebound, RuleId::EnhancedChangebound},
            {"Guardian", RuleId::Guardian, RuleId::EnhancedGuardian},
            {"Targeting Visor", RuleId::TargetingVisor, RuleId::EnhancedTargetingVisor},
            {"Lustbound", RuleId::Lustbound, RuleId::EnhancedLustbound},
            {"Plaguebound", RuleId::Plaguebound, RuleId::EnhancedPlaguebound},
            {"Warbound", RuleId::Warbound, RuleId::EnhancedWarbound},
            {"Darkborn", RuleId::Darkborn, RuleId::EnhancedDarkborn},
            {"Harassing", RuleId::Harassing, RuleId::EnhancedHarassing},
            {"Sturdy", RuleId::Sturdy, RuleId::EnhancedSturdy},
            {"Rapid Blink", RuleId::RapidBlink, RuleId::EnhancedRapidBlink},
            {"Clan Warrior", RuleId::Bloodborn, RuleId::EnhancedBloodborn},
            {"Mischievous", RuleId::Mischievous, RuleId::EnhancedMischievous},
            {"Havocbound", RuleId::Havocbound, RuleId::EnhancedHavocbound},
            {"Highborn", RuleId::Highborn, RuleId::EnhancedHighborn},
            {"Hold the Line", RuleId::HoldTheLine, RuleId::EnhancedHoldTheLine},
            {"Infected", RuleId::Warbound, RuleId::EnhancedWarbound},
            {"Scrapper", RuleId::Scrapper, RuleId::EnhancedScrapper},
            {"Knightborn", RuleId::Knightborn, RuleId::EnhancedKnightborn},
            {"Machine-Fog", RuleId::Changebound, RuleId::EnhancedChangebound},
            {"Ferocious", RuleId::Ferocious, RuleId::EnhancedFerocious},
            {"Scurry", RuleId::Scurry, RuleId::EnhancedScurry},
            {"Self-Repair", RuleId::Plaguebound, RuleId::EnhancedPlaguebound},
            {"Primal", RuleId::Bloodborn, RuleId::EnhancedBloodborn},
            {"Shadowborn", RuleId::Shadowborn, RuleId::EnhancedShadowborn},
            {"Watchborn", RuleId::Watchborn, RuleId::EnhancedWatchborn},
            {"Wolfborn", RuleId::Wolfborn, RuleId::EnhancedWolfborn},
        };
        for (auto [name,base,upgrade] : cases) {
            const std::string enhanced = std::string("Enhanced ")+name;
            auto alone = make_unit(enhanced);
            auto paired = make_unit(enhanced+", "+name);
            if (!alone.has_rule(upgrade) || alone.has_rule(base) ||
                !paired.has_rule(upgrade) || !paired.has_rule(base))
                throw std::runtime_error(enhanced+" prerequisite binding");
        }
    }

    void spells() {
        auto& registry = SpellRegistry::instance();
        registry.initialize();
        int damage = 0, utility = 0, disabled = 0;
        for (auto& name : registry.get_factions_with_spells()) {
            auto book = registry.get_faction_spells(name);
            for (int i=0; i<book->spell_count; ++i) {
                const auto& spell = *book->get_spell(i);
                a = make_unit("Casting(3)");
                b = make_unit("Tough(30)");
                b.models[0].tough = 30;
                state.init(a,b);
                auto self = state.view(true), target = state.view(false);
                self.state->spell_tokens = 3;
                target.state->spell_tokens = 3;
                FactionSpellList one;
                one.add_spell(spell);
                auto& caster = game.spell_caster_;
                if (spell.prerequisite != RuleId::None) {
                    CHECK(caster.select_spell_ai(self,one,spell.range) == -1);
                    a.add_rule(spell.prerequisite);
                }
                if (caster.select_spell_ai(self,one,spell.range) < 0) {
                    // Without a table nothing is near terrain or out of sight.
                    if (spell.grants_rule != RuleId::GroundedDefense && spell.grants_rule != RuleId::Indirect)
                        throw std::runtime_error(spell.wording);
                    ++disabled;
                    continue;
                }
                CHECK(caster.select_spell_ai(self,one,spell.range+1) == (spell.targets_enemy() ? -1 : 0));
                dice.prescribe(std::vector<u8>(90,1));
                SpellCastResult result{};
                caster.apply_spell_effect(self,target,spell,result,true,spell.range);
                if (spell.is_direct_damage()) {
                    ++damage;
                    CHECK(result.hits_dealt == spell.hits);
                    CHECK(result.wounds_dealt > 0 && result.wounds_dealt == 30-target.total_wounds_remaining());
                    CHECK(!target.state->pending_morale);
                    continue;
                }
                ++utility;
                if (spell.grants_rule != RuleId::None) {
                    bool marked = std::string_view(spell.wording).find("friendly units") != std::string_view::npos;
                    auto recipient = spell.targets_self() || marked ? self : target;
                    CHECK(recipient.modifiers().has_rule(spell.grants_rule));
                } else {
                    CHECK(self.state->shooting_ap || target.state->shooting_ap || self.state->range_spell || self.state->speed_spell || self.state->advance_spell ||
                          self.state->rush_spell || target.state->push_pending || target.state->speed_spell ||
                          target.state->defense_penalty || target.state->morale_penalty || target.is_fatigued() ||
                          target.spell_tokens() == 1);
                }
            }
        }
        CHECK(damage == 144 && utility == 142 && disabled == 2);
        std::cout << damage << " damage, " << utility << " utility, " << disabled << " terrain-only\n";
        a = make_unit("Casting(1)");
        b = make_unit();
        state.init(a,b);
        state.pos_a = -12;
        state.pos_b = 12;
        state.state_a.spell_tokens = 1;
        dice.prescribe({6,1,1});
        game.execute_rush(true);
        CHECK(state.view(false).total_wounds_remaining() == 7);
        state.state_a.spell_tokens = 1;
        game.cast(state.view(true),state.view(false),12,true);
        CHECK(state.state_a.spell_tokens == 1);
        a = UnitParser::parse_string("Agent [1] Q4+ D4+ | 100pts | Casting(1)\nKnife (A1)\n","Human Inquisition").units.at(0);
        state.init(a,b);
        state.pos_a = -7;
        state.pos_b = 7;
        state.state_a.spell_tokens = 1;
        dice.prescribe({6,1,1,1});
        CHECK(!state.can_charge(true));
        game.activate_unit(true);
        CHECK(state.distance_between() == 1 && !state.state_a.spell_tokens && !state.state_a.speed_spell);
        state.init(a,b);
        state.state_a.spell_tokens = 1;
        state.view(true).become_shaken();
        game.activate_unit(true);
        CHECK(!state.state_a.cast_window && state.state_a.spell_tokens == 1);
    }

    void resources() {
        dice.prescribe({});
        a = make_unit("Caster Group, Tough(1)");
        a.models[1] = a.models[0];
        a.model_count = 2;
        b = make_unit();
        state.init(a,b);
        auto u = state.view(true);
        u.grant_spell_tokens();
        CHECK(u.spell_tokens() == 2 && u.apply_wound_to_model(0));
        CHECK(u.caster_value() == 1 && u.spell_tokens() == 2);
        game.run_round();
        CHECK(!u.spell_tokens());
        a = make_unit("Immobile, Piercing Growth, Spell Accumulator(2), Inquisitorial Agent");
        b = make_unit("Immobile");
        a.max_range = b.max_range = a.weapon_count = b.weapon_count = 0;
        state.init(a,b);
        state.current_round = 4;             // off the objective in the last round: worth a second go
        state.state_a.is_fatigued = true;
        game.run_round();
        state.current_round = 1;
        CHECK(state.state_a.extra_used && !state.state_a.is_fatigued && state.state_a.growth == 1);
        for(int i=0;i<4;i++) {
            state.next_round();
            game.run_round();
        }
        CHECK(state.state_a.growth == 4 && state.state_a.accumulator == 6);
        a = make_unit("Immobile, Mind Control, Spell Drain");
        a.max_range = a.weapon_count = 0;
        const Unit fixed = b;
        b = make_unit();
        state.init(a,b);
        state.pos_a = -8;
        state.pos_b = 3;
        state.owner = GameState::Owner::B;
        state.state_b.spell_tokens = 3;
        dice.prescribe({1,1});
        game.activate_unit(true);
        CHECK(state.pos_b == 9 && state.owner == GameState::Owner::B && state.state_b.spell_tokens == 1);
        b = fixed;
        state.init(a,b);
        state.pos_a = -8;
        state.pos_b = 3;
        dice.prescribe({});
        game.activate_unit(true);
        CHECK(state.pos_b == 3);             // Immobile units can't be moved
        a = make_unit("Immobile, Ambush Re-Deployment");
        a.max_range = a.weapon_count = 0;
        state.init(a,b);
        state.owner = GameState::Owner::A;
        game.activate_unit(true);
        CHECK(!state.present(true) && state.owner == GameState::Owner::None);
        state.next_round();
        game.deploy_ambush_units();
        CHECK(state.present(true) && !state.eligible(true));
    }

    void arrivals() {
        a = make_unit("Vanguard");
        b = make_unit("Scout");
        state.init(a,b);
        DeploymentProcessor::apply_deployment(state,a,b);
        CHECK(state.pos_a == -12 && state.pos_b == 12);  // both can shoot from where they are
        for (bool shot : {false,true}) {
            a = make_unit(shot ? "Ambushing Piercing Shot" : "Infiltrating Precision Strike");
            b = make_unit();
            if (!shot) a.weapons[0] = Weapon("Knife",1,0,0);
            a.ai_type = AIType::Melee;
            state.init(a,b);
            DeploymentProcessor::apply_deployment(state,a,b);
            CHECK(!state.present(true));
            state.pos_b = 0;
            state.next_round();
            game.deploy_ambush_units();
            CHECK(state.distance_between()==(shot ? 10 : 4));
            for (int round=2; round<=3; ++round) {
                dice.prescribe(shot ? std::vector<u8>{4,4} : std::vector<u8>{3,1});
                auto result = shot ?
                    game.combat_.resolve_shooting_phased(state.view(true),state.view(false),10,false) :
                    game.combat_.resolve_melee_phased(state.view(true),state.view(false),true);
                CHECK(result.wounds_dealt == (round==2));
                state.next_round();
            }
        }
        a = make_unit("Dash");
        a.weapon_count = a.max_range = 0;
        b = make_unit();
        state.init(a,b);
        state.pos_a = -24;
        dice.prescribe({5});
        game.activate_unit(true);
        CHECK(state.state_a.dashed && state.pos_a == -8);
        state.next_round();
        CHECK(!state.state_a.dashed);
        a = make_unit("Guerrilla");
        state.init(a,b);
        game.escape(true,false);
        CHECK(state.pos_a == -12);     // already as far away as its gun reaches
        state.pos_a = -8;
        game.escape(true,false);
        game.escape(true,true);
        CHECK(state.pos_a == -11);
    }

    void limited() {
        a = make_unit("Takedown Shot(1)");
        b = make_unit();
        state.init(a,b);
        dice.prescribe({2,1,1,1});
        auto fire = [&] { return game.combat_.resolve_shooting_phased(
            state.view(true),state.view(false),8,false).wounds_dealt; };
        CHECK(fire() == 3);   // the Takedown Shot goes before the gun
        state.next_round();
        CHECK(fire() == 0);
        a = make_unit("Ravage(1)");
        state.init(a,b);
        dice.prescribe({6,6});
        auto fight = [&] { return game.combat_.resolve_melee_phased(
            state.view(true),state.view(false),true).wounds_dealt; };
        CHECK(fight() == 1 && fight() == 0);
        state.next_round();
        state.state_a.is_fatigued = true;
        CHECK(fight() == 0);
        state.state_a.is_fatigued = false;
        CHECK(fight() == 1);
        a = make_unit("Surprise Attack(1), Immobile");
        a.weapon_count = a.max_range = 0;
        state.init(a,b);
        state.pos_a = -2;
        state.pos_b = 2;
        dice.prescribe({2,4});
        game.activate_unit(true);
        game.activate_unit(true);
        CHECK(state.view(false).model_wounds_taken(0) == 1);
        b = make_unit("Knightborn, Tough(9)");
        state.init(a,b);
        dice.prescribe({2,2,6});
        auto victim = state.view(false);
        CHECK(!game.combat_.apply_wounds(victim,1,false,-1,1,true).wounds_dealt);
        CHECK(game.combat_.apply_wounds(victim,1).wounds_dealt == 1);
        CHECK(!game.combat_.apply_wounds(victim,1).wounds_dealt);
        state.state_b.activated = state.state_b.moved = true;
        CHECK(game.combat_.apply_wounds(victim,1).wounds_dealt == 1);
    }

    void decisions() {
        a = make_unit();
        b = make_unit("Darkborn");
        state.init(a,b);
        CHECK(state.get_charge_distance(b) == 12);
        CHECK(state.get_effective_shooting_range(a) == 20 && state.get_charge_distance(a) == 10);
        b.add_rule(RuleId::Shadowborn);
        CHECK(GameState::adjusted_range(8,false,a,b,state.state_b) == 6);
        state.state_b.activated = state.state_b.moved = true;
        CHECK(state.get_effective_shooting_range(a) == 24);
        a.add_rule(RuleId::Highborn);
        CHECK(state.get_effective_shooting_range(a) == 28 && state.get_charge_distance(a) == 14);
        state.init(b,b);
        state.state_a.activated = state.state_a.moved = true;
        state.pos_a = -11;
        state.pos_b = 11;
        CHECK(!state.can_shoot(true) && state.can_shoot(false));
        state.pos_a = -5;
        state.pos_b = 6;
        CHECK(!state.can_charge(true) && state.can_charge(false));
        state.init(a,b);
        state.state_b.activated = state.state_b.moved = true;
        a = make_unit("Enhanced Scurry");
        CHECK(state.get_move_speed(a) == 6);
        a = make_unit("Scurry, Enhanced Scurry");
        CHECK(state.get_move_speed(a) == 8 && state.get_charge_distance(a) == 16);
        a = make_unit("Lustbound");
        CHECK(state.get_move_speed(a) == 7 && state.get_charge_distance(a) == 14);
        a = make_unit("Cumbersome");
        CHECK(!state.can_charge(true) && RuleAwareAI::decide_action(state,true) == ActionType::Hold);
        a = make_unit("Instinctive");
        CHECK(RuleAwareAI::decide_action(state,true) == ActionType::Hold);
        a.weapons[0].attacks = 5;
        a.weapons[1] = Weapon("Knife",4,0,0);
        a.weapon_count = 2;
        a.compute_ai_type();
        CHECK(a.ai_type == AIType::Hybrid && a.shooting_damage == 1.25);
        a.weapons[1].attacks = 3;
        a.compute_ai_type();
        CHECK(a.ai_type == AIType::Shooting);
        a.weapons[1].add_rule(RuleId::Deadly,3);
        a.compute_ai_type();
        CHECK(a.charging_damage == 1.5);
        a.weapons[1].attacks = 10;
        dice.prescribe({});
        game.run_match(a,b);
        CHECK(a.charging_damage == 1.5);
    }
};
}

int main() try {
    initialize_faction_rules();
    P1Scenarios scenarios;
    scenarios.movement();
    scenarios.decisions();
    scenarios.combat();
    scenarios.prerequisites();
    scenarios.spells();
    scenarios.resources();
    scenarios.arrivals();
    scenarios.limited();
    std::cout << "P1 scenarios passed\n";
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
