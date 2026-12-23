#include "engine/game_runner.hpp"
#include "parser/unit_parser.hpp"
#include "core/faction_rules.hpp"
#include "core/ruleset.hpp"
#include "export/text_match_logger.hpp"
#include <sstream>
#include <iostream>
#include <stdexcept>
using namespace battle;
static std::string source;
#define CHECK(x) do { if (!(x)) throw std::runtime_error(std::string(#x)+" line "+std::to_string(__LINE__)); } while(false)

namespace battle {
struct Trace : TextMatchLogger {
    int hit_target=0, save_target=0, saves_ap=0, defense_sum=0, hit_count=0;
    using TextMatchLogger::TextMatchLogger;
    void on_hit_rolls(u8,i8,u8 target,const std::vector<u8>&,u32 hits,u32,u32) override {
        hit_target=target;
        hit_count=hits;
    }
    void on_defense_modifier(const char* name,i8 mod,const char* why) override {
        defense_sum+=mod;
        TextMatchLogger::on_defense_modifier(name,mod,why);
    }
    void on_defense_rolls(u8,u8 ap,u8 target,bool,const std::vector<u8>&,
        u32,u32,u32,const std::vector<u8>&,u32) override {
        saves_ap=ap;
        save_target=target;
    }
};

struct P2Scenarios {
    std::ostringstream log;
    Trace trace{log};
    DiceRoller dice{361};
    GameRunner game{dice,&trace};
    GameState& s = game.state_;
    Unit a,b;
    static Unit unit(std::string rules="Tough(9)",std::string weapon="Gun (36\", A1)") {
        auto parsed=UnitParser::parse_string("Guard [1] Q4+ D4+ | 100pts | "+rules+"\n"+weapon+"\n","Alien Hives");
        CHECK(parsed.units.size()==1);
        return parsed.units.front();
    }
    void reset(std::string rules="Tough(9)",std::string target="Tough(9)",bool melee=false) {
        a=unit(rules,melee ? "Blade (A1)" : "Gun (36\", A1)");
        b=unit(target);
        if (!a.input_issue.view().empty() || !b.input_issue.view().empty())
            throw std::runtime_error(rules+" / "+target+" invalid input");
        s.init(a,b);
        s.pos_a=-6; s.pos_b=6;
        if (!log.good()) throw std::runtime_error(log.str()); log.str("");
        trace.hit_target=trace.save_target=trace.saves_ap=trace.defense_sum=trace.hit_count=0;
    }
    int attack(std::vector<u8> faces,bool charge=true,bool moved=false) {
        dice.prescribe(faces);
        auto result=a.weapons[0].is_melee() ?
            game.combat_.resolve_melee_phased(s.view_a(),s.view_b(),charge) :
            game.combat_.resolve_shooting_phased(s.view_a(),s.view_b(),s.distance_between(),moved);
        return result.wounds_dealt;
    }
    void factions() {
        source="FR-071";
        reset("Increased Shooting Range");
        s.pos_b=36;
        CHECK(s.can_shoot(true) && attack({4,1})==1);
        ++s.pos_b;
        CHECK(!s.can_shoot(true) && attack({})==0);
        source="FR-072 FR-099 FR-266";
        for (auto rule:{"Piercing Charge","Melee Slayer","Slayer"}) {
            reset(rule,"Tough(3)",true);
            CHECK(attack({4,4},false)==0);
            CHECK(attack({4,4})==1);
            CHECK(trace.saves_ap==(a.has_rule(RuleId::PiercingCharge)?1:2));
            reset(rule,"Tough(2)",true);
            CHECK(attack({4,4})==a.has_rule(RuleId::PiercingCharge));
        }
        reset("Slayer");
        CHECK(attack({4,5},false,true)==0 && attack({4,5})==1);
        source="FR-030 FR-108 FR-299";
        for(bool melee:{true,false}) {
            for(auto rule:{"Unpredictable",melee?"Unpredictable Fighter":"Unpredictable Shooter"}) {
                reset(rule,"Tough(9)",melee);
                CHECK(attack({3,4,4})==1 && trace.saves_ap==1);
                CHECK(attack({4,3,1})==1 && trace.hit_target==3);
            }
            reset(melee?"Unpredictable Shooter":"Unpredictable Fighter","Tough(9)",melee);
            CHECK(attack({3})==0);
        }
        source="FR-014 FR-076";
        reset("Piercing Target(2), Precision Target(2)");
        s.pos_b=13;
        game.prepare_faction(true);
        CHECK(attack({3})==0 && attack({4,4})==0);
        s.pos_b=12;
        game.prepare_faction(true);
        CHECK(attack({3,4})==1);
        s.next_round();
        CHECK(attack({3,4})==1);
        source="FR-351 FR-372";
        reset("Piercing Tag(2), Precision Tag(2)");
        s.pos_b=19;
        game.prepare_faction(true);
        CHECK(attack({3})==0);
        s.pos_b=18;
        game.prepare_faction(true);
        CHECK(attack({3,4})==1 && attack({3,4})==1);
        game.prepare_faction(true);
        CHECK(attack({3})==0 && attack({4,4})==0);
        source="FR-148 FR-322";
        reset("Precision Spotter, Piercing Spotter");
        s.pos_b=25;
        dice.prescribe({3,3,4,4});
        game.prepare_faction(true);
        CHECK(dice.peek_recorded_rolls().empty());
        --s.pos_b;
        game.prepare_faction(true);
        CHECK(!s.state_a.resources.precision_spots && !s.state_a.resources.piercing_spots);
        game.prepare_faction(true);
        CHECK(attack({3,4})==1 && attack({3})==0);
        source="FR-048";
        reset("Tough(9), Mend");
        s.state_a.models[0].wounds_taken=4;
        dice.prescribe({5,1});
        game.prepare_faction(true);
        CHECK(s.view_a().model_wounds_taken(0)==1);
        game.prepare_faction(true);
        game.prepare_faction(true);
        CHECK(s.view_a().model_wounds_taken(0)==0);
        source="FR-449";
        reset("Tough(9)","Protection Feat, Tough(9)");
        CHECK(attack({4,1,5})==0);
        CHECK(attack({4,1})==1);
        s.init(a,b);
        CHECK(attack({4,1,4})==1);
        source="FR-234 FR-246 FR-283";
        reset("Precision Frenzy, Piercing Frenzy","Tough(9), Vengeance");
        CHECK(attack({3})==0);
        game.record_kill(s.view_a(),s.view_b());
        CHECK(attack({3,4})==1 && s.state_a.resources.vengeance==1);
        game.record_kill(s.view_a(),s.view_b());
        game.record_kill(s.view_a(),s.view_b());
        CHECK(s.state_a.resources.kills==2 && attack({2,5})==1);
        source="FR-396";
        reset("Versatile Warrior","Tough(9)",true);
        CHECK(attack({3},false)==0 && attack({3,1},true)==1);
        s.state_a.choose_ap=true;
        CHECK(attack({4,4})==1 && trace.saves_ap==1);
        source="FR-174";
        for(bool quick:{true,false}) {
            reset(quick?"Quick Shot":"Tough(9)");
            dice.prescribe({4,1});
            game.execute_rush(true);
            CHECK(s.view_b().model_wounds_taken(0)==quick);
        }
        source="FR-295";
        reset("Tough(9)","Deathstrike(1)",true);
        dice.prescribe({4,1,1});
        game.execute_melee_round(true,true,4);
        CHECK(s.view_b().is_destroyed() && s.view_a().model_wounds_taken(0)==1);
        reset("Tough(9)","Deathstrike(1)");
        CHECK(attack({4,1})==1 && !s.view_a().model_wounds_taken(0));
        source="FR-233";
        reset("Martial Prowess, Immobile","Immobile");
        a.weapon_count=b.weapon_count=0;
        game.run_round();
        CHECK(!s.state_a.extra_used);         // nothing to gain from it yet
        s.current_round=4;
        game.run_round();
        CHECK(s.state_a.extra_used && !s.state_b.extra_used);
        source="FR-024 FR-333 FR-352";
        reset("Spell Conduit, Coordinate, Quick Throw");
        CHECK(!s.view_a().is_caster() && s.can_shoot(true));
        CHECK(attack({3})==0 && attack({4,1})==1);
        CHECK(!s.state_b.activated);
    }

    void attribution() {
        source="B52 SR-036 SR-037 FR-211";
        for(bool melee:{false,true}) {
            reset("Tough(3)","Sturdy, Shield Wall, Shielded, Tough(9)",melee);
            CHECK(attack({4,2})==0);
            CHECK(trace.defense_sum==2+melee && trace.save_target==2);
            CHECK(log.str().find("Sturdy")!=std::string::npos);
            CHECK(log.str().find("Shielded")!=std::string::npos);
            reset("Tough(3)","Sturdy, Tough(9)",melee);
            s.state_b.activated=s.state_b.moved=true;
            CHECK(attack({4,3})==1 && trace.defense_sum==0);
            CHECK(log.str().find("Shielded")==std::string::npos);
        }
        source="B52 SR-059 SR-060";
        reset("Hold the Line, Morale Boost, Tough(9)");
        dice.prescribe({2});
        CHECK(game.combat_.check_morale(s.view_a(),true));
        CHECK(log.str().find("Hold the Line")!=std::string::npos);
        CHECK(log.str().find("Fearless")==std::string::npos);
        reset("Fearless, Tough(9)");
        dice.prescribe({1,4});
        CHECK(game.combat_.check_morale(s.view_a(),true));
        CHECK(dice.peek_recorded_rolls().size()==2);
    }

    void core() {
        source="B48 1 2 3 4 5 6 7 11 13 15 17 19 20 21 24";
        for(bool side:{false,true}) {
            reset();
            s.init(a,b);
            CHECK(s.pos_a==-12 && s.pos_b==12 && s.distance_between()==24);
            auto& pos=side?s.pos_a:s.pos_b;
            auto& enemy=side?s.pos_b:s.pos_a;
            auto actor=s.view(side);
            CHECK(!s.can_charge(side) && s.can_shoot(side));
            s.move_toward(side,0,12);
            CHECK(pos==0 && s.can_charge(side));
            CHECK(s.owner==GameState::Owner::None);
            s.update_objective_control();
            CHECK(s.unit_a_controls_objective()==side);
            enemy=side?4:-4;
            CHECK(!s.eligible(!side));
            s.move_toward(side,enemy,12);   // moving at the enemy stops next to it
            CHECK(s.distance_between()==2 && s.eligible(side));   // over 1" away
            actor.become_shaken();
            CHECK(RuleAwareAI::decide_action(s,side)==ActionType::Rally);
            game.activate_unit(side);
            CHECK(!actor.is_shaken());
            s.view(!side).state->activated=true;
            game.execute_charge(side);
            CHECK(!s.in_melee && s.distance_between()==1);
            CHECK(actor.is_fatigued() && s.view(!side).is_fatigued() && s.can_charge(side));
            s.next_round();
            CHECK(!actor.is_fatigued() && !s.view(!side).is_fatigued());
            s.view(!side).state->status=UnitStatus::Routed;
            CHECK(RuleAwareAI::decide_action(s,!side)==ActionType::Idle && !s.is_game_over());
            CHECK(!s.can_shoot(side) && !s.can_charge(side));
            s.stats.models_killed_a=10;
            s.stats.wounds_dealt_a=90;
            s.owner=GameState::Owner::None;
            CHECK(GameResult::determine(s).winner==GameWinner::Draw);
        }
        source="SR-048";
        reset();
        b.models[1]=b.models[0]; b.models[0].is_hero=true;
        b.model_count=2; s.init(a,b);
        CHECK(attack({4,1})==1 && s.view_b().model_wounds_taken(1)==1);
        source="SR-052";
        reset();
        a.weapons[0].add_rule(RuleId::Limited);
        s.pos_b=31;
        CHECK(!attack({}) && !s.state_a.is_limited_weapon_used(0));
        --s.pos_b;
        CHECK(!attack({1}) && s.state_a.is_limited_weapon_used(0));
        s.next_round();
        CHECK(!attack({}) && !s.can_shoot(true));
        s.init(a,b);
        CHECK(attack({4,1})==1);
        source="SR-053 SR-055";
        reset("Impact(1)");
        dice.prescribe({2,3});  // Impact hits have no AP in v3.6.1; the 4th argument is now Brace dice
        CHECK(game.combat_.resolve_melee_phased(s.view_a(),s.view_b(),true).wounds_dealt==1);
        CHECK(game.combat_.resolve_melee_phased(s.view_a(),s.view_b(),true,1).wounds_dealt==0);
        source="SR-058 B48 12 14 16";
        reset("Fear(2)");
        s.state_b.activated=true;
        dice.prescribe({1});
        game.execute_charge(true);
        CHECK(s.view_b().is_shaken() && !s.stats.wounds_dealt_a);
        source="SR-063 SR-070";
        reset("Battleborn, Immobile");
        s.view_a().become_shaken();
        dice.prescribe({3,4});
        game.check_battleborn(true);
        CHECK(RuleAwareAI::decide_action(s,true)==ActionType::Rally);
        game.check_battleborn(true);
        CHECK(RuleAwareAI::decide_action(s,true)==ActionType::Hold);
        source="SR-064 SR-067 SR-068 SR-069";
        reset("Fast, Flying","Strider");
        CHECK(s.get_move_speed(a)==8 && s.get_charge_distance(a)==16);
        CHECK(MovementCalculator::calculate_move_distance(a,nullptr,MovementContext::MoveType::RUSH)==16);
        s.move_toward(true,s.pos_b,100);
        CHECK(s.distance_between()==2);
        reset("Rapid Charge");
        CHECK(s.get_move_speed(a)==6 && s.get_charge_distance(a)==16);
        CHECK(MovementCalculator::calculate_move_distance(a,nullptr,MovementContext::MoveType::RUSH)==12);
        source="SR-071 SR-073 SR-074 SR-075 B48 4.05";
        reset("Scout","Scout");
        a.ai_type=b.ai_type=AIType::Melee;
        DeploymentProcessor::apply_deployment(s,a,b);
        CHECK(s.pos_a==-3 && s.pos_b==10);   // B, acting second, stays out of A's 12" charge
        reset("Scout, Ambush, Casting(1)","Immobile");
        a.ai_type=AIType::Melee;
        DeploymentProcessor::apply_deployment(s,a,b);
        CHECK(!s.present(true) && !s.can_shoot(false));
        game.run_round();
        CHECK(s.state_a.spell_tokens==1 && s.unit_a_in_reserve);
        s.pos_b=12;
        game.deploy_ambush_units();
        CHECK(s.pos_a==0 && s.present(true));
        s.pos_a=0;
        CHECK(!s.eligible(true));
        s.next_round(); s.unit_a_deployed_this_round=false;
        CHECK(s.eligible(true));
        reset("Ambush");
        a.ai_type=AIType::Melee;
        s.current_round=2; s.unit_a_in_reserve=true; s.pos_b=0;
        game.deploy_ambush_units();
        CHECK(s.pos_a==-10);  // Ambush: over 9" away
        source="SR-077 B48 18";
        reset("Casting(2)","Casting(1), Tough(9)");
        s.view_a().grant_spell_tokens(); s.view_b().grant_spell_tokens();
        dice.prescribe({4,1});
        game.cast(s.view_a(),s.view_b(),12,true);
        CHECK(!s.state_b.spell_tokens && !s.state_a.spell_tokens && !s.stats.wounds_dealt_a);
        for(int i=0;i<5;++i) s.view_a().grant_spell_tokens();
        CHECK(s.state_a.spell_tokens==6);
        source="B48 8 9 10 23";
        for (int q=2;q<=6;++q) for(int face=1;face<=6;++face) {
            dice.prescribe({u8(face),u8(face)});
            CHECK(dice.roll_quality_test(1,q).hits==(face>=q));
            CHECK(dice.roll_defense_test(1,q,0)==(face<q));
        }
        CHECK(dice.roll_quality_test(0,4).hits==0);
        DiceRoller x(361),y(361);
        for(int n:{1,7,8,9,16,17,255}) {
            auto r=x.roll_quality_test(n,4);
            CHECK(r.hits==y.roll_quality_test(n,4).hits && r.hits<=u32(n));
        }
    }
    void matches() {
        source="B48 22 match and sampled winners";
        for (int seed=361;seed<377;++seed) {
            reset("Fast, Tough(3)","Tough(6)");
            if (seed%2) std::swap(a,b);
            DiceRoller d1(seed),d2(seed),d3(seed);
            GameRunner direct(d1),sampled(d2),replay(d3);
            u8 winners[3]={3,3,3};
            auto plain=direct.run_match(a,b);
            auto report=sampled.run_match(a,b,winners);
            MatchResult expected;
            for(int i=0;i<3;++i) {
                auto g=i==1?replay.run_game(b,a):replay.run_game(a,b);
                auto& st=g.stats;
                if(i==1) {
                    if(g.winner!=GameWinner::Draw)
                        g.winner=g.winner==GameWinner::UnitA?GameWinner::UnitB:GameWinner::UnitA;
                    std::swap(st.wounds_dealt_a,st.wounds_dealt_b);
                    std::swap(st.models_killed_a,st.models_killed_b);
                    std::swap(st.rounds_holding_a,st.rounds_holding_b);
                }
                CHECK(winners[i]==u8(g.winner));
                expected.add_game(g);
                if(expected.games_won_a==2 || expected.games_won_b==2) break;
            }
            expected.determine_winner();
            for(auto m:{plain,report}) {
                CHECK(m.overall_winner==expected.overall_winner && m.games_played==expected.games_played);
                CHECK(m.games_won_a==expected.games_won_a && m.games_won_b==expected.games_won_b);
                CHECK(m.total_wounds_dealt_a==expected.total_wounds_dealt_a && m.total_wounds_dealt_b==expected.total_wounds_dealt_b);
                CHECK(m.total_models_killed_a==expected.total_models_killed_a && m.total_models_killed_b==expected.total_models_killed_b);
                CHECK(m.total_rounds_holding_a==expected.total_rounds_holding_a && m.total_rounds_holding_b==expected.total_rounds_holding_b);
            }
        }
        MatchResult m;
        m.determine_winner(); CHECK(m.overall_winner==GameWinner::Draw);
        m.total_rounds_holding_b=1;
        m.determine_winner(); CHECK(m.overall_winner==GameWinner::UnitB);
        m.total_models_killed_a=1;
        m.determine_winner(); CHECK(m.overall_winner==GameWinner::UnitA);
        m.total_wounds_dealt_b=1;
        m.determine_winner(); CHECK(m.overall_winner==GameWinner::UnitB);
        m.games_won_a=1;
        m.determine_winner(); CHECK(m.overall_winner==GameWinner::UnitA);
    }

    void legacy() {
        source="B47 SR-078";
        CHECK(unit("Hero, Tough(3)").ranking_issue().empty());
        CHECK(!unit("Linked").ranking_issue().empty());
        auto hero=unit("Hero");
        hero.model_count=2;
        CHECK(!hero.ranking_issue().empty());
    }
    void precedence() {
        source="B51 SR-009 FR-077";
        for (bool melee : {false,true}) for(int flags=0;flags<4;++flags) {
            reset("Tough(3)","Tough(4)",melee);
            a.weapons[0].add_rule(RuleId::Purge);
            a.weapons[0].add_rule(RuleId::Purge);
            if (flags&1) s.view_b().become_shaken();
            if (flags&2) s.view_b().set_fatigued(true);
            CHECK(attack({4,5})==(flags!=0));
            CHECK(trace.hit_target==4 && trace.saves_ap==(flags ? 2 : 0));
            CHECK(attack({3})==0);
        }
        source="B51 B06 B09 B14 B16";
        reset("Agile, Hit & Run");
        CHECK(s.get_move_speed(a)==7 && s.get_charge_distance(a)==14);
        CHECK(MovementCalculator::calculate_move_distance(a,nullptr,MovementContext::MoveType::RUSH)==14);
        s.pos_a=-3; s.pos_b=3;
        s.owner=GameState::Owner::B;
        s.view_a().become_shaken(); s.view_b().become_shaken();
        s.update_objective_control();
        CHECK(s.owner==GameState::Owner::B);   // Shaken units neither seize nor contest
        game.escape(true,true);
        CHECK(s.pos_a==-3);                  // Shaken units stay idle
        s.view_a().rally();
        s.pos_a=-8;
        game.escape(true,true); game.escape(true,false);
        CHECK(s.pos_a==-11);                 // once per round; a shooter with time left backs off
        dice.prescribe({1,2,3,4,5,6,6,6,1});
        CHECK(dice.roll_quality_test(9,4).hits==5);
    }
    void primary() {
        struct Hit { const char* id; const char* rule; bool defense; int shot, melee; };
        for (auto c : {
            Hit{"SR-003 FR-145","Good Shot",false,3,4},
            Hit{"SR-004 FR-406","Bad Shot",false,5,4},
            Hit{"SR-005","Stealth",true,5,4},
            Hit{"SR-006","Ranged Shrouding",true,4,4},  // range only (v3.6.1)
            Hit{"SR-007 FR-171","Melee Evasion",true,4,5},
            Hit{"SR-008","Melee Shrouding",true,4,4},  // charge range only (v3.6.1, all army books)
            Hit{"FR-010","Imprecise",false,5,5},
            Hit{"FR-281","Precision Fighter",false,4,3},
            Hit{"FR-408","Precision Charge",false,4,3}}) {
            source=c.id;
            for (bool melee : {false,true}) {
                reset(c.defense?"Tough(9)":c.rule,c.defense?c.rule:"Tough(9)",melee);
                int target=melee?c.melee:c.shot;
                CHECK(attack({u8(target-1),1})==0);
                CHECK(trace.hit_target==target);
                CHECK(attack({u8(target),1})==1);
            }
        }
        source="SR-001 FR-015";
        for (bool melee:{false,true}) {
            reset("Tough(9)","Tough(9)",melee);
            a.weapons[0].add_rule(RuleId::Precise);
            CHECK(attack({3,1})==1 && trace.hit_target==3);
            CHECK(attack({2})==0);
        }
        source="SR-005 SR-006";
        reset("Good Shot","Stealth");
        s.pos_b=3;
        CHECK(attack({3,1})==1);
        s.pos_b=4;
        CHECK(attack({3})==0);
        source="FR-146";
        reset("Tough(9)","Melee Shrouding",true);
        b.faction=decltype(b.faction)("DAO Union");
        CHECK(s.get_charge_distance(a)==10 && attack({4,1})==1);
        s.state_b.activated=s.state_b.moved=true;
        CHECK(s.get_charge_distance(a)==12);
        source="SR-010";
        reset("Versatile Attack");
        CHECK(attack({1,4,4})==1 && trace.saves_ap==1);
        CHECK(attack({6,3,1})==1 && trace.hit_target==3);
        for (bool melee:{false,true}) {
            source="SR-019";
            reset("Tough(3)","Tough(9)",melee);
            a.weapons[0].add_rule(RuleId::Surge);
            CHECK(attack({6,1,1})==2 && attack({5,1})==1);
        }
        source="SR-016 SR-021";
        reset("Furious","Tough(9)",true);
        CHECK(attack({6,1},false)==1);
        a.weapons[0].add_rule(RuleId::Surge);
        CHECK(attack({6,1,1,1})==3);
        source="SR-020";
        reset("Predator Fighter","Tough(9)",true);
        CHECK(attack({6,1,1},false)==2 && attack({5,1})==1);
        for (bool far:{false,true}) {
            source=far?"SR-017":"SR-018";
            reset(far?"Relentless":"Point-Blank Surge");
            s.pos_b=3;
            CHECK(attack({6,1,1},false,true)==(far?1:2));
            s.pos_b=4;
            CHECK(attack({6,1,1},false,true)==(far?2:1));
        }
        source="SR-024 SR-025";
        for(bool rending:{false,true}) {
            reset();
            b.models[1]=b.models[0]; b.model_count=2; s.init(a,b);
            a.weapons[0].add_rule(RuleId::Blast,3);
            a.weapons[0].add_rule(rending?RuleId::Rending:RuleId::Surge);
            CHECK(attack({6,1,1,1,1})==(rending?2:4));
        }
        source="SR-026";
        reset("Furious","Tough(9)",true);
        a.weapons[0].add_rule(RuleId::Rending);
        CHECK(attack({6,4,4})==1);
        source="SR-032";
        reset("Piercing Assault","Tough(9)",true);
        CHECK(attack({4,4})==1 && attack({4,4},false)==0);
        a.weapons[0].ap=2;
        CHECK(attack({4,5})==1 && trace.saves_ap==2);
        source="SR-034 SR-035";
        for(bool melee:{false,true}) {
            reset("Bane in Melee","Regeneration, Tough(9)",melee);
            if (!melee) CHECK(attack({4,6})==0);
            if (!melee) a.weapons[0].add_rule(RuleId::Bane);
            CHECK(attack({4,6,1,6})==1);
        }
        source="SR-043 SR-044 SR-046 SR-047";
        reset("Tough(3)","Regeneration, Resistance, Tough(4)");
        a.weapons[0].add_rule(RuleId::Deadly,3);
        CHECK(attack({4,1,5,5,5})==0);
        CHECK(attack({4,1,1,6,5,5})==0);
        CHECK(attack({4,1,1,1,1,1,1,1})==3 && s.view_b().model_remaining_wounds(0)==1);
        CHECK(attack({4,1,1,1,1,1,1,1})==1 && s.view_b().is_destroyed());
    }
};
}
int main() try {
    initialize_faction_rules();
    P2Scenarios t;
    t.legacy(); t.precedence(); t.primary();
    t.factions(); t.attribution();
    t.core(); t.matches();
    std::cout<<"P2 checks passed "<<ruleset_revision<<" seed=361\n";
} catch(const std::exception& error) {
    std::cerr<<ruleset_revision<<" seed=361 first divergence "<<source<<" "<<error.what()<<"\n";
    return 1;
}
