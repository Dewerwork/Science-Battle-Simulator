#include "simulation/sampling_simulator.hpp"
#include "export/text_match_logger.hpp"
#include "parser/unit_parser.hpp"
#include "core/faction_rules.hpp"
#include <iostream>
#include <stdexcept>

using namespace battle;

#define CHECK(expr) do { if (!(expr)) throw std::runtime_error(#expr); } while (false)

Unit fixture(std::string rules) {
    auto parsed = UnitParser::parse_string("Guard [1] Q4+ D4+ | 100pts | " +
        rules + "\nRifle (36\", A1)\n", "Alien Hives");
    CHECK(parsed.units.size() == 1);
    return parsed.units.front();
}

void paths() {
    auto a = fixture("Immobile, Tough(9)");
    auto b = fixture("Immobile, Tough(9)");
    DiceRoller dice(123);
    GameRunner runner(dice);
    CHECK(runner.run_game(a,b).rounds_played == 4);
    CHECK(runner.run_match(a,b).games_won_a == 0);
    BatchConfig config;
    config.num_threads = 1;
    config.enable_progress = false;
    config.output_file = "p0-batch.bin";
    config.checkpoint_file = "p0-checkpoint.bin";
    BatchSimulator batch(config);
    batch.simulate_all({a},{b});
    CHECK(batch.game_stats().total_games_played >= 2);
    config.output_file = "p0-sampling.bin";
    SamplingConfig sampling;
    sampling.sample_output_path = "p0-samples.bin";
    sampling.showcase_output_path = "p0-showcase.bin";
    SamplingSimulator sampled(config, sampling);
    sampled.simulate_all_with_sampling({a},{b});
    CHECK(sampled.game_stats().total_games_played == batch.game_stats().total_games_played);
    auto mobile = fixture("Tough(9)");
    mobile.weapon_count = a.weapon_count = 0;
    mobile.max_range = a.max_range = 0;
    mobile.ai_type = AIType::Melee;
    u8 winners[3] = {3,3,3};
    auto sweep = runner.run_match(mobile,a,winners);
    CHECK(sweep.games_played == 2 && sweep.games_won_a == 2);
    CHECK(winners[0] == 0 && winners[1] == 0 && winners[2] == 3);
    batch.simulate_all({mobile},{a});
    sampled.simulate_all_with_sampling({a},{mobile});
    for (auto stats : {&batch.game_stats(), &sampled.game_stats()}) {
        CHECK(stats->total_games_played == 2);
        CHECK(stats->total_rounds_played == 8);
        CHECK(stats->games_ended_by_objective == 2);
    }
}

struct Trace : TextMatchLogger {
    using TextMatchLogger::TextMatchLogger;
    std::string order;
    void on_initiative(u8, u8 roll, bool a, const char*) override {
        CHECK(roll == 0);
        order += a ? 'A' : 'B';
    }
    void on_round_end(u8 round, const GameState& s) override {
        CHECK(s.round_complete());
        if (round == 1 && s.unit_b_in_reserve) {
            CHECK(s.stats.wounds_dealt_a == 0);
            CHECK(!s.can_shoot(true) && !s.can_charge(true));
        }
    }
};

void rounds() {
    std::ostringstream log;
    Trace trace(log);
    DiceRoller dice(22);
    GameRunner runner(dice,&trace);
    auto fixed = fixture("Immobile, Tough(9)");
    auto mobile = fixture("Tough(9)");
    runner.run_match(fixed,fixed);
    CHECK(trace.order == "AAAAAAAAAAAA");  // same side first every round
    runner.run_game(fixed,fixture("Ambush, Tough(9)"));
    GameState s;
    s.init(mobile,mobile);
    s.pos_a = -3;
    CHECK(!s.unit_a_controls_objective());
    s.update_objective_control();
    CHECK(s.unit_a_controls_objective());
    s.pos_a = -7;
    s.update_objective_control();
    CHECK(s.stats.rounds_holding_a == 2);
    s.pos_a = -2;
    s.pos_b = 2;
    s.update_objective_control();
    CHECK(s.owner == GameState::Owner::None);
    s.state_b.become_shaken();
    s.update_objective_control();
    CHECK(s.unit_a_controls_objective());
    s.state_a.become_shaken();
    s.owner = GameState::Owner::B;
    s.update_objective_control();
    CHECK(s.owner == GameState::Owner::B);   // Shaken units neither seize nor contest
    s.state_a.rally();
    s.unit_b_in_reserve = true;
    s.update_objective_control();
    CHECK(s.unit_a_controls_objective());
    s.state_a.alive_count = 0;
    s.update_objective_control();
    CHECK(s.unit_a_controls_objective());
    s.init(mobile,mobile);
    s.pos_a = -6;
    s.pos_b = -5;
    s.unit_b_in_reserve = true;
    s.move_toward(true,0,12);
    CHECK(s.pos_a == 0 && s.moved_a);
    s.next_round();
    CHECK(!s.moved_a);
    s.unit_b_in_reserve = false;
    s.move_toward(true,-8,12);
    CHECK(s.pos_a == -8);          // units may move past each other...
    s.move_toward(true,-5,12);
    CHECK(s.pos_a == -7);          // ...but never end within 1"
    s.move_toward(true,3,2);
    CHECK(s.pos_a == -7);
    s.move_toward(true,3,4);
    CHECK(s.pos_a == -3);          // walks past the enemy at -5
    auto reinforcement = fixture("Reinforcement, Tough(9)");
    s.init(reinforcement,mobile);
    s.state_a.alive_count = s.state_b.alive_count = 0;
    s.next_round();
    CHECK(!s.is_game_over());
    s.reinforce(true);
    CHECK(s.present(true) && s.returned_a);
    s.pos_a = 0;
    s.update_objective_control();
    CHECK(!s.unit_a_controls_objective());
    s.state_a.alive_count = 0;
    s.next_round();
    s.reinforce(true);
    CHECK(s.is_game_over());
    s.init(reinforcement,mobile);
    s.pos_b = -6;
    s.state_a.alive_count = 0;
    s.next_round();
    s.reinforce(true);
    CHECK(s.pos_a == 12);
    s.init(reinforcement,mobile);
    s.current_round = 4;
    s.state_a.alive_count = 0;
    s.next_round();
    s.reinforce(true);
    CHECK(!s.present(true) && s.is_game_over());
    for (bool reverse : {false,true}) {
        for (bool captured : {false,true}) {
            for (bool dead : {false,true}) {
                s.init(reverse ? mobile : fixed, reverse ? fixed : mobile);
                if (captured) (reverse ? s.pos_a : s.pos_b) = 0;
                s.update_objective_control();
                if (dead) (reverse ? s.state_a : s.state_b).alive_count = 0;
                auto expected = captured ? (reverse ? GameWinner::UnitA : GameWinner::UnitB)
                    : dead ? (reverse ? GameWinner::UnitB : GameWinner::UnitA) : GameWinner::Draw;
                CHECK(GameResult::determine(s).winner == expected);
                if (!captured) {              // whoever holds the marker wins, Immobile or not
                    s.owner = reverse ? GameState::Owner::B : GameState::Owner::A;
                    CHECK(GameResult::determine(s).winner == (reverse ? GameWinner::UnitB : GameWinner::UnitA));
                    s.owner = GameState::Owner::None;
                }
                if (dead && !captured) {
                    (reverse ? s.state_b : s.state_a).alive_count = 0;
                    CHECK(GameResult::determine(s).winner == GameWinner::Draw);
                }
            }
        }
    }
    auto speed = [&](std::string rules, int advance, int rush, int charge) {
        auto unit = fixture(rules);
        CHECK(s.get_move_speed(unit) == advance);
        CHECK(MovementCalculator::calculate_move_distance(unit,nullptr,
            MovementContext::MoveType::RUSH) == rush);
        CHECK(s.get_charge_distance(unit) == charge);
    };
    speed("Tough(3)",6,12,12);
    speed("Slow",4,8,8);
    speed("Fast",8,16,16);
    speed("Agile",7,14,14);
    speed("Agile, Rapid Charge",7,14,18);
}
void catalog() {
    auto& registry = SpellRegistry::instance();
    registry.initialize();
    CHECK(registry.get_factions_with_spells().size() == 48);
    for (auto& name : registry.get_factions_with_spells()) {
        auto book = registry.get_faction_spells(name);
        CHECK(book && book->spell_count == 6);
        for (u8 i = 0; i < 6; ++i) {
            auto spell = book->get_spell(i);
            CHECK(spell && spell->cost == 1+i/2 && spell->range && *spell->wording);
            std::string_view words(spell->wording);
            CHECK(spell->targets_enemy() == (words.find("enemy") < words.find("friendly")));
            CHECK(spell->target_model == words.starts_with("Pick one enemy model"));
            CHECK(spell->target_limit == (words.starts_with("Pick up to two") ? 2 :
                words.starts_with("Pick up to three") ? 3 : 1));
            CHECK(spell->one_use == (words.find("once (next time") != words.npos));
            CHECK(spell->hit_rules.has_surge == (spell->hits && words.find("Surge") != words.npos));
        }
    }
    CHECK(registry.get_faction_spells("Machine Cult") == registry.get_faction_spells("Machine Cults"));
    auto hive = registry.get_faction_spells("Alien Hives")->get_spell(1);
    CHECK(hive->hits == 2 && hive->range == 18 && hive->hit_rules.ap == 1);
    auto txt = UnitParser::parse_unit("Test [5] Q4+ D4+ | 100pts | Hive Bond",
        "5x Rifle (24\", A1, AP(1)), 5x Bow (12\", A1), 3x Gun (18\", A1)");
    auto json = UnitParser::parse_json_string(R"json({"units":[{"name":"Test","size":5,
        "rules":["Hive Bond"],"weapons":[{"name":"Rifle","count":5,"range":24,"ap":1,"special":["AP(1)"]},
        {"name":"Bow","count":5,"range":12},{"name":"Gun","count":3,"range":18}]}]})json");
    CHECK(txt && json.units.size() == 1);
    for (const auto& unit : {*txt,json.units.front()}) {
        CHECK(unit.has_rule(RuleId::HiveBond) && !unit.has_rule(RuleId::MoraleBoost));
        CHECK(unit.weapon_count == 3 && unit.weapons[0].ap == 1);
        CHECK(!unit.weapons[0].has_rule(RuleId::AP));
        for (auto alive : {5,3,1}) {
            GameState s;
            s.init(unit,unit);
            s.state_a.alive_count = alive;
            DiceRoller dice(42);
            int expected = alive == 5 ? 13 : alive == 3 ? 9 : 3;
            dice.prescribe(std::vector<u8>(expected,1));
            RegistryCombatResolver resolver(get_default_registry(),dice);
            resolver.resolve_shooting_phased(s.view(true),s.view(false),6,false);
            CHECK(dice.peek_recorded_rolls().size() == size_t(expected));
        }
    }
    auto attached = UnitParser::parse_unit("Guard [3] Q4+ D4+ | 20pts | Hero","Knife (A1)");
    CHECK(attached);
    std::vector<Unit> units{fixture("Hero"), *attached, fixture("Spawn(2)"),
        fixture("Split"), fixture("unmapped token"),fixture("Reinforcement")};
    std::ostringstream log;
    filter_ranked(units,log);
    CHECK(units.size() == 2 && log.str().find("unmapped token") != std::string::npos);
    CHECK(log.str().find("excluded\t4") != std::string::npos);
    auto bad = UnitParser::parse_json_string(R"({"units":[{"name":"Bad","weapons":[{"name":"Gun","count":256}]}]})");
    CHECK(!bad.units.at(0).ranking_issue().empty());
    bool rejected = false;
    try { validate_batch(bad.units,units,"bad"); }
    catch (const std::invalid_argument&) { rejected = true; }
    CHECK(rejected);
}
Unit armed(std::string rules, std::string weapon) {
    auto result = UnitParser::parse_unit("Guard [1] Q4+ D4+ | 100pts | " + rules, weapon);
    CHECK(result);
    if (!result->ranking_issue().empty()) throw std::runtime_error(std::string(result->ranking_issue()));
    return *result;
}

void combat_checks() {
    DiceRoller dice(108);
    RegistryCombatResolver resolver(get_default_registry(),dice);
    GameState s;
    auto target = fixture("Tough(9)");
    auto roll = [&](std::string weapon, std::vector<u8> sequence, int loss,
                    std::string rules = "Tough(9)", int distance = 13, bool moved = false) {
        auto shooter = armed("Tough(3)", "Gun (24\", A1, " + weapon + ")");
        auto victim = fixture(rules);
        s.init(shooter,victim);
        dice.prescribe(sequence);
        auto hit = resolver.resolve_shooting_phased(s.view(true),s.view(false),distance,moved);
        if (hit.wounds_dealt != loss || sequence != dice.peek_recorded_rolls())
            throw std::runtime_error("unexpected volley for " + weapon + " damage " +
                std::to_string(hit.wounds_dealt));
    };
    roll("Smash",{4,6},0,"Tough(9)",12);
    roll("Smash",{4,6,1},1);
    roll("Bane, Smash, Shred, Deadly(3)",{4,6,1},6);
    roll("Poison",{4,6,1},1,"Regeneration, Tough(9)");
    roll("Rupture",{6,1,5},0,"Protected, Regeneration, Tough(9)");
    roll("Rending, AP(1)",{4,5},0,"Regeneration, Tough(9)");
    roll("Rending, AP(1)",{6,5},1,"Regeneration, Tough(9)");
    roll("Precise, Lock-On",{3,1},1,"Tough(9), Stealth");
    // v3.6.1 Indirect has no penalty for moving: a 3 misses, a 4 would hit.
    roll("Indirect, Unstoppable",{3},0,"Tough(9), Stealth",13,true);
    roll("Indirect, Unstoppable",{5,1},1,"Tough(9), Stealth, Regeneration",13,true);
    // Deadly multiplies the wound first; each of the three then gets its own rolls to ignore it.
    roll("Deadly(3)",{4,1,1,4,6,6,1,5},0,"Tough(9), Protected, Regeneration, Resistance");
    roll("Deadly(3)",{4,1,6,6,1,1,1},1,"Tough(9), Protected, Regeneration, Resistance");
    roll("Deadly(3)",{4,1,1,1,1,1,1,1,1,1,1},3,"Tough(9), Protected, Regeneration, Resistance");
    auto attacker = armed("Furious","Blade (A1, Reliable, Surge)");
    s.init(attacker,target);
    s.state_a.is_fatigued = true;
    dice.prescribe({5});
    CHECK(!resolver.resolve_melee_phased(s.view(true),s.view(false),true).wounds_dealt);
    s.state_a.modifiers.add_modifier(ActiveModifier(RuleId::Furious,1));
    dice.prescribe({6,1});   // a Fatigued 6 hits, but triggers neither Furious nor Surge
    CHECK(resolver.resolve_melee_phased(s.view(true),s.view(false),true).wounds_dealt == 1);
    s.next_round();
    CHECK(!s.state_a.is_fatigued);
    for (auto name : {"Lance","Thrust"}) {
        auto a = armed("Tough(3)",std::string("Blade (A1, ")+name+")");
        s.init(a,target);
        target.defense = 2;
        dice.prescribe({4,static_cast<u8>(std::string(name) == "Lance" ? 4 : 3)});
        CHECK(!resolver.resolve_melee_phased(s.view(true),s.view(false),true).wounds_dealt);
        dice.prescribe({2});  // Thrust's +1 to hit still misses on a 2
        CHECK(!resolver.resolve_melee_phased(s.view(true),s.view(false),true).wounds_dealt);
    }
    target.defense = 4;
    for (bool reverse : {false,true}) {
        auto a = armed("Tough(3)", "Gun (24\", A1), Cannon (24\", A1, Blast(3))");
        auto b = UnitParser::parse_unit("Guard [4] Q4+ D4+ | 100pts | Fearless","Blade (A1)").value();
        if (reverse) std::swap(a.weapons[0],a.weapons[1]);
        s.init(a,b);
        CHECK(resolver.apply_wounds(s.view(false),2).wounds_dealt == 2);
        dice.prescribe(reverse ? std::vector<u8>{4,1,1,4,1} : std::vector<u8>{4,1,4,1,1});
        auto hit = resolver.resolve_shooting_phased(s.view(true),s.view(false),8,false);
        CHECK(hit.wounds_dealt == 2 && hit.models_killed == 2);
        CHECK(dice.peek_recorded_rolls().size() == 5);
        s.init(a,b);
        CHECK(resolver.apply_wounds(s.view(false),2).models_killed == 2);
        CHECK(resolver.apply_wounds(s.view(false),8).wounds_dealt == 2);
    }
    auto a = armed("Tough(3)","Gun (24\", A1, Purge)");
    for (int flags=0;flags<4;++flags) {
        s.init(a,target);
        if (flags&1) s.state_b.become_shaken();
        s.state_b.is_fatigued = flags&2;
        dice.prescribe({4,5});
        CHECK(resolver.resolve_shooting_phased(s.view(true),s.view(false),10,false).wounds_dealt == (flags!=0));
    }
    ActiveModifier boost(RuleId::Precise,1);
    boost.duration = ModifierDuration::ONE_USE;
    boost.condition = ModifierCondition::SHOOTING_ONLY;
    s.init(a,target);
    s.state_a.modifiers.add_modifier(boost);
    resolver.resolve_melee_phased(s.view(true),s.view(false),false);
    CHECK(s.state_a.modifiers.has_rule(RuleId::Precise));
    dice.prescribe({3,1});
    CHECK(resolver.resolve_shooting_phased(s.view(true),s.view(false),8,false).wounds_dealt == 1);
    CHECK(!s.state_a.modifiers.has_rule(RuleId::Precise));
    s.state_a.modifiers.add_modifier(ActiveModifier(RuleId::Fear,1));
    ActiveModifier strong(RuleId::Fear,3);
    strong.duration = ModifierDuration::UNTIL_END_OF_ROUND;
    s.state_a.modifiers.add_modifier(strong);
    CHECK(s.view(true).get_rule_value_with_modifiers(RuleId::Fear)==3);
    s.next_round();
    CHECK(s.view(true).get_rule_value_with_modifiers(RuleId::Fear)==1);
    s.init(a,target);
    CHECK(!s.state_a.modifiers.has_rule(RuleId::Fear));
}

void morale_checks() {
    DiceRoller dice(9);
    RegistryCombatResolver resolver(get_default_registry(),dice);
    GameState s;
    auto u = UnitParser::parse_unit("Guard [3] Q4+ D4+ | 20pts | Tough(3)","Blade (A1)").value();
    s.init(u,u);
    resolver.apply_wounds(s.view(true),5);     // over half the wounds, but two of three models left
    CHECK(!s.view(true).is_at_half_strength());
    resolver.apply_wounds(s.view(true),1);
    CHECK(s.view(true).is_at_half_strength());
    dice.prescribe({2});
    resolver.check_morale(s.view(true),true);
    CHECK(s.state_a.is_routed());
    for (auto rule : {"Hive Bond","Hold the Line"}) {
        auto side = fixture(rule);
        for (int stage=0;stage<3;++stage) {
            s.init(side,u);
            s.state_a.activated = stage>0;
            s.state_a.moved = stage==2;
            dice.prescribe({3});
            resolver.check_morale(s.view(true),true);
            CHECK(s.state_a.is_shaken() == (stage==2));
        }
    }
    auto fearless = fixture("Fearless");
    s.init(fearless,u);
    dice.prescribe({1,4});
    CHECK(resolver.check_morale(s.view(true),true));
    auto stubborn = fixture("No Retreat, Tough(6)");
    s.init(stubborn,u);
    resolver.apply_wounds(s.view(true),2);
    dice.prescribe({1,1,3,4,6});
    resolver.check_morale(s.view(true),true);
    CHECK(s.view(true).total_wounds_remaining() == 2);
    CHECK(!s.state_a.is_shaken() && !s.state_a.is_routed());
    // A model with several identical weapons attacks with all of them.
    auto gunner = armed("Tough(3)", "2x Gun (24\", A1), 3x Claw (A1)");
    auto target = fixture("Tough(9)");
    s.init(gunner,target);
    dice.prescribe({4,4,1,1});                  // two shots hit, two saves fail
    CHECK(resolver.resolve_shooting_phased(s.view(true),s.view(false),13,false).wounds_dealt == 2);
    s.init(gunner,target);
    dice.prescribe({4,4,4,1,1,1});              // three claws
    CHECK(resolver.resolve_melee_phased(s.view(true),s.view(false),true).wounds_dealt == 3);
    // In a squad, only the models still alive do. One special weapon stays one weapon.
    auto squad = UnitParser::parse_unit("Guard [3] Q4+ D4+ | 100pts | Fearless","6x Claw (A1)").value();
    s.init(squad,target);
    s.state_a.alive_count = 2;
    CHECK(s.view(true).armed(0,2) == 4 && s.view(true).armed(0,3) == 6);
    squad.weapons[0].count = 1;
    CHECK(s.view(true).armed(0,2) == 1);
}
namespace battle {
struct BattleScenarios {
    static void run() {
        DiceRoller dice(8);
        GameRunner g(dice);
        auto& s = g.state_;
        auto swords = armed("Tough(3)", "Sword (A1)");
        auto counter = armed("Tough(3)", "Spear (A1, Counter, Reliable)");
        auto charger = armed("Impact(1)", "Knife (A1)");
        // Impact comes before either unit attacks (the die misses here). A Shaken unit fights
        // as if Fatigued: no Counter, so the charger misses first and a five misses back.
        s.init(charger,counter);
        s.state_b.become_shaken();
        dice.prescribe({1,1,5});
        g.execute_melee_round(true,true,6);
        CHECK(dice.peek_recorded_rolls().size()==3 && s.present(true));
        s.init(charger,counter);
        s.state_b.become_shaken();
        dice.prescribe({1,1,6,1});
        g.execute_melee_round(true,true,6);
        CHECK(!s.present(true) && s.stats.models_killed_b==1);
        s.init(charger,counter);
        dice.prescribe({1,4,1});               // not Shaken: Counter goes first
        g.execute_melee_round(true,true,6);
        CHECK(!s.present(true) && s.present(false));
        s.init(charger,counter);
        dice.prescribe({2,1,1,4,1,6});       // one Impact hit wounds,
        g.execute_melee_round(true,true,6);    // Counter misses, the charger hits, morale holds
        CHECK(s.present(true) && s.stats.wounds_dealt_a==2);
        // Counter Attack with a non-Counter weapon has the same priority.
        auto first = armed("Counter-Attack", "Knife (A1)");
        s.init(charger,first);
        dice.prescribe({1,4,1});
        g.execute_melee_round(true,true,6);
        CHECK(!s.present(true) && s.present(false));
        auto ordinary = armed("Fearless","Blade (A1)");
        s.init(charger,ordinary);
        dice.prescribe({2,1});
        g.execute_melee_round(true,true,6);
        CHECK(s.present(true) && !s.present(false));
        // Self-Destruct after a miss, or on death. Only defense rolls
        // follow the trigger, and voluntary death scores no opposing kill.
        auto bomb = armed("Self-Destruct(2)", "Blade (A1)");
        for (bool dead : {false,true}) {
            s.init(swords,bomb);
            dice.prescribe(dead ? std::vector<u8>{4,1,1,1,6} : std::vector<u8>{1,1,1,1,6});
            g.execute_melee_round(true,true,6);
            CHECK(s.stats.wounds_dealt_b==2 && s.stats.models_killed_a==int(dead));
            CHECK(!s.present(false) && s.present(true));
        }
        auto rifle = fixture("Tough(3)");
        s.init(rifle,bomb);
        dice.prescribe({4,1});
        g.execute_hold(true);
        CHECK(!s.present(false) && s.stats.wounds_dealt_b==0);
        auto retaliator = armed("Retaliate(1), Tough(3)", "Knife (A1)");
        auto heavy = armed("Tough(3)", "Knife (A1, Deadly(2))");
        s.init(heavy,retaliator);
        dice.prescribe({4,1,1,1,1});
        g.execute_melee_round(true,true,6);
        CHECK(s.stats.wounds_dealt_b==2 && s.stats.wounds_dealt_a==2);
        // Routing credits remaining wounds and models once.
        s.init(swords,swords);
        g.combat_.apply_wounds(s.view(false),2);
        dice.prescribe({1});
        g.melee_morale(s.view(false),false,2,0);
        CHECK(s.state_b.is_routed() && s.stats.wounds_dealt_a==1 && s.stats.models_killed_a==1);
        // Two lives are scored separately.
        auto replacement = fixture("Reinforcement");
        s.init(rifle,replacement);
        for (int life=0;life<2;++life) {
            dice.prescribe({4,1});
            g.execute_hold(true);
            CHECK(s.stats.models_killed_a == life+1);
            s.next_round();
            s.reinforce(false);
        }
        CHECK(!s.present(false));
        // Cast Hive Shriek against a target with regeneration.
        auto caster = fixture("Casting(1)");
        auto regen = fixture("Regeneration");
        for (bool a : {false,true}) {
            s.init(a ? caster : regen,a ? regen : caster);
            s.view(a).grant_spell_tokens();
            dice.prescribe({6,1,1,5,2});
            g.cast(s.view(a),s.view(!a),12,a);
            CHECK(!s.present(!a));
            CHECK((a ? s.stats.wounds_dealt_a : s.stats.wounds_dealt_b)==1);
            CHECK((a ? s.stats.models_killed_a : s.stats.models_killed_b)==1);
        }
        auto source = fixture("Hold the Line");
        s.init(source,rifle);
        s.pos_a = -1;
        s.pos_b = 1;
        dice.prescribe({});
        g.run_round();
        CHECK(!s.state_b.modifiers.has_rule(RuleId::HoldTheLine));
    }
};
}
void scope_checks() {
    auto a = armed("Bane when Shooting Aura, Shred in Melee Aura",
        "Rifle (24\", A1, Bane), Sword (A1)");
    CHECK(a.weapons[0].rule_count == 1 && a.weapons[0].has_rule(RuleId::Bane));
    CHECK(a.weapons[1].rule_count == 1 && a.weapons[1].has_rule(RuleId::Shred));
    CHECK(!a.has_rule(RuleId::Shred));
    auto parsed = UnitParser::parse_json_string(R"({"units":[{"name":"Guard",
        "rules":["Bane when Shooting Aura"],"weapons":[{"name":"Sword"},{"name":"Bow","range":24}]}]})");
    CHECK(!parsed.units.at(0).weapons[0].has_rule(RuleId::Bane));
    CHECK(parsed.units.at(0).weapons[1].has_rule(RuleId::Bane));
    CHECK(!fixture("Tough(256)").ranking_issue().empty());
    auto b = fixture("Tough(6)");
    a = armed("Tough(4)", "Rifle (24\", A1), Sword (A1)");
    GameState state;
    state.init(a,b);
    auto attacker = state.view(true);
    auto defender = state.view(false);
    DiceRoller dice(91);
    RegistryCombatResolver resolver(get_default_registry(),dice);
    ActiveModifier mark(RuleId::Shred,1);
    mark.duration = ModifierDuration::ONE_USE;
    mark.condition = ModifierCondition::SHOOTING_ONLY;
    mark.source = ModifierSource::DEBUFF;
    attacker.modifiers().add_modifier(mark);
    dice.prescribe({4,1});
    CHECK(resolver.resolve_melee_phased(attacker,defender,false).wounds_dealt == 1);
    CHECK(attacker.modifiers().has_rule(RuleId::Shred));
    dice.prescribe({4,1,4,1});
    CHECK(resolver.resolve_shooting_phased(attacker,defender,6,false).wounds_dealt == 2);
    CHECK(resolver.resolve_shooting_phased(attacker,defender,6,false).wounds_dealt == 1);
    CHECK(!attacker.modifiers().has_rule(RuleId::Shred));
    ActiveModifier save(RuleId::Regeneration,1);
    save.duration = ModifierDuration::ONE_USE;
    defender.modifiers().add_modifier(save);
    dice.prescribe({6,5});                  // one use covers every wound of the attack
    CHECK(resolver.apply_wounds(defender,2).wounds_dealt == 0);
    CHECK(!defender.modifiers().has_rule(RuleId::Regeneration));

    ActiveModifier penalty(RuleId::BadShot,1);
    penalty.duration = ModifierDuration::ONE_USE;
    penalty.source = ModifierSource::DEBUFF;
    penalty.condition = ModifierCondition::SHOOTING_ONLY;
    attacker.modifiers().add_modifier(penalty);
    dice.prescribe({4,4,1});
    CHECK(!resolver.resolve_shooting_phased(attacker,defender,6,false).wounds_dealt);
    CHECK(resolver.resolve_shooting_phased(attacker,defender,6,false).wounds_dealt == 1);
    auto high = fixture("Fear(1), Fear(3), Fear(2)");
    CHECK(high.get_rule_value(RuleId::Fear) == 3);   // of several sources the highest counts

    // Same-faction opponents never receive the other's friendly aura.
    AuraProcessor processor;
    register_default_auras(processor);
    auto source = fixture("Hold the Line");
    state.init(source,b);
    processor.process_auras_1v1(source,b,attacker.modifiers(),defender.modifiers(),-2,2,false);
    CHECK(attacker.modifiers().has_rule(RuleId::HoldTheLine));
    CHECK(!defender.modifiers().has_rule(RuleId::HoldTheLine));
    processor.process_auras_1v1(source,b,attacker.modifiers(),defender.modifiers(),-2,2,false,false,true);
    CHECK(!attacker.modifiers().has_rule(RuleId::HoldTheLine));
    std::ofstream("p0-resume.bin") << "previous";
    std::ofstream("p0-resume.bin.ruleset") << "another edition";
    bool rejected = false;
    try { validate_batch({a},{b},"p0-resume.bin",true); }
    catch (const std::runtime_error&) { rejected = true; }
    CHECK(rejected);
}
int main(int argc, char**) try {
    initialize_faction_rules();
    DiceRoller dice(12);
    for (unsigned count : {7u,8u,9u}) {
        std::vector<u8> faces(count, 4);
        faces.front() = 6;
        dice.prescribe(faces);
        CHECK(dice.roll_quality_test(count,4).hits == count + (argc > 1));
        dice.prescribe(faces);
        CHECK(dice.roll_defense_test(count,4,0,0,false) == 0);
        faces.push_back(1);
        dice.prescribe(faces);
        CHECK(dice.roll_defense_test(count,4,0,0,true) == 1);
        CHECK(dice.peek_recorded_rolls() == faces);
    }
    paths();
    rounds();
    catalog();
    combat_checks();
    morale_checks();
    BattleScenarios::run();
    scope_checks();
    std::cout << "P0 checks passed\n";
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Failed: " << e.what() << '\n';
    return 1;
}
