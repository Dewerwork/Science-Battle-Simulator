cmake_minimum_required(VERSION 3.20)
project(BattleSimulator VERSION 1.0.0 LANGUAGES CXX)

# ==============================================================================
# Project Configuration
# ==============================================================================

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# Build type configuration
if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

message(STATUS "Build type: ${CMAKE_BUILD_TYPE}")
message(STATUS "C++ Compiler: ${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}")

# ==============================================================================
# Compiler Flags for Maximum Performance
# ==============================================================================

# Platform-specific compiler flags
if(MSVC)
    # MSVC (Windows)
    set(COMMON_FLAGS /W4 /permissive-)

    # Release flags - optimized for performance
    set(CMAKE_CXX_FLAGS_RELEASE "/O2 /DNDEBUG /GL /Oi /Ot /Gy")

    # Debug flags
    set(CMAKE_CXX_FLAGS_DEBUG "/Od /Zi /DDEBUG /RTC1")

    # RelWithDebInfo for profiling
    set(CMAKE_CXX_FLAGS_RELWITHDEBINFO "/O2 /Zi /DNDEBUG")

    # Link-time optimization for Release
    set(CMAKE_EXE_LINKER_FLAGS_RELEASE "${CMAKE_EXE_LINKER_FLAGS_RELEASE} /LTCG")

    # Increase stack size to 4MB - required for initialize_faction_rules() which
    # creates ~21KB FactionArmyRules objects for 43 factions on the stack
    set(CMAKE_EXE_LINKER_FLAGS "${CMAKE_EXE_LINKER_FLAGS} /STACK:4194304")
else()
    # GCC/Clang (Linux/macOS)
    set(COMMON_FLAGS -Wall -Wextra -Wpedantic)

    # Release flags - optimized for 100 billion matchups
    set(CMAKE_CXX_FLAGS_RELEASE "-O3 -DNDEBUG -march=native -mtune=native -flto")
    set(CMAKE_CXX_FLAGS_RELEASE "${CMAKE_CXX_FLAGS_RELEASE} -ffast-math -funroll-loops")
    set(CMAKE_CXX_FLAGS_RELEASE "${CMAKE_CXX_FLAGS_RELEASE} -ftree-vectorize")

    # Debug flags
    set(CMAKE_CXX_FLAGS_DEBUG "-O0 -g -DDEBUG -fsanitize=address,undefined")

    # RelWithDebInfo for profiling
    set(CMAKE_CXX_FLAGS_RELWITHDEBINFO "-O2 -g -DNDEBUG -march=native")
endif()

# ==============================================================================
# Dependencies
# ==============================================================================

# Find threading library
find_package(Threads REQUIRED)

# Optional: OpenMP for additional parallelization
find_package(OpenMP)
if(OpenMP_CXX_FOUND)
    message(STATUS "OpenMP found - parallel simulations enabled")
else()
    message(STATUS "OpenMP not found - using std::thread only")
endif()

# ==============================================================================
# Phase 1: Parser Test (header-only for now)
# ==============================================================================

# The parser is header-only, so we just need the test executable
# Libraries will be added as source files are implemented

# ==============================================================================
# Core Library - Faction Rules and Combat Data
# ==============================================================================

add_library(battle_core STATIC
    src/core/faction_rules.cpp
    src/core/special_rule.cpp
    src/core/spell_registry.cpp
    src/rules/combat_rules.cpp
    src/rules/movement_rules.cpp
    src/rules/endround_rules.cpp
    src/rules/deployment_rules.cpp
    src/rules/factions/faction_rules_registry.cpp
)
target_include_directories(battle_core PUBLIC ${CMAKE_SOURCE_DIR}/include)
target_compile_options(battle_core PRIVATE ${COMMON_FLAGS})

# ==============================================================================
# Main Executable - Full Game Simulator
# ==============================================================================

# battle_sim - primary simulator with full game simulation (movement, AI, objectives)
add_executable(battle_sim src/main.cpp)
target_include_directories(battle_sim PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(battle_sim PRIVATE battle_core Threads::Threads)
target_compile_options(battle_sim PRIVATE ${COMMON_FLAGS})

# batch_sim - large-scale batch processing for 100B+ matchups
add_executable(batch_sim src/batch_sim.cpp)
target_include_directories(batch_sim PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(batch_sim PRIVATE battle_core Threads::Threads)
target_compile_options(batch_sim PRIVATE ${COMMON_FLAGS})

# chunk_sim - chunk-based processing for trillion+ matchups with distributed execution
add_executable(chunk_sim src/chunk_sim.cpp)
target_include_directories(chunk_sim PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(chunk_sim PRIVATE battle_core Threads::Threads)
target_compile_options(chunk_sim PRIVATE ${COMMON_FLAGS})

# rule_signatures - what the parser does with each rule name (builds special_rules_buckets.xlsx)
add_executable(rule_signatures src/rule_signatures.cpp)
target_include_directories(rule_signatures PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(rule_signatures PRIVATE battle_core)
target_compile_options(rule_signatures PRIVATE ${COMMON_FLAGS})

# batch_test - run multiple matchups with detailed logging for rule validation
add_executable(batch_test src/batch_test.cpp)
target_include_directories(batch_test PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(batch_test PRIVATE battle_core Threads::Threads)
target_compile_options(batch_test PRIVATE ${COMMON_FLAGS})

# ==============================================================================
# Tests
# ==============================================================================

enable_testing()

# Parser test
add_executable(test_parser src/test_parser.cpp)
target_include_directories(test_parser PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_parser PRIVATE battle_core)
target_compile_options(test_parser PRIVATE ${COMMON_FLAGS})

# Game engine test
add_executable(test_game src/test_game.cpp)
target_include_directories(test_game PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_game PRIVATE battle_core)
target_compile_options(test_game PRIVATE ${COMMON_FLAGS})

# Rule architecture test (Phase 1-2)
add_executable(test_rule_architecture src/test_rule_architecture.cpp)
target_include_directories(test_rule_architecture PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_rule_architecture PRIVATE battle_core)
target_compile_options(test_rule_architecture PRIVATE ${COMMON_FLAGS})

# Phase 3 hit modifiers A/B test
add_executable(test_phase3_hit_modifiers src/test_phase3_hit_modifiers.cpp)
target_include_directories(test_phase3_hit_modifiers PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_phase3_hit_modifiers PRIVATE battle_core)
target_compile_options(test_phase3_hit_modifiers PRIVATE ${COMMON_FLAGS})

# Phase 4 combat sub-phases A/B test
add_executable(test_phase4_combat_subphases src/test_phase4_combat_subphases.cpp)
target_include_directories(test_phase4_combat_subphases PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_phase4_combat_subphases PRIVATE battle_core)
target_compile_options(test_phase4_combat_subphases PRIVATE ${COMMON_FLAGS})

# Phase 5 unified combat path test
add_executable(test_phase5_unified_combat src/test_phase5_unified_combat.cpp)
target_include_directories(test_phase5_unified_combat PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_phase5_unified_combat PRIVATE battle_core)
target_compile_options(test_phase5_unified_combat PRIVATE ${COMMON_FLAGS})

# Phase 6 movement/deployment/endround test
add_executable(test_phase6_movement_deploy src/test_phase6_movement_deploy.cpp)
target_include_directories(test_phase6_movement_deploy PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_phase6_movement_deploy PRIVATE battle_core)
target_compile_options(test_phase6_movement_deploy PRIVATE ${COMMON_FLAGS})

# Phase 7 AI integration test
add_executable(test_phase7_ai src/test_phase7_ai.cpp)
target_include_directories(test_phase7_ai PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_phase7_ai PRIVATE battle_core)
target_compile_options(test_phase7_ai PRIVATE ${COMMON_FLAGS})

# Phase 8 cleanup and optimization test
add_executable(test_phase8_cleanup src/test_phase8_cleanup.cpp)
target_include_directories(test_phase8_cleanup PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_phase8_cleanup PRIVATE battle_core)
target_compile_options(test_phase8_cleanup PRIVATE ${COMMON_FLAGS})

# Spell casting test
add_executable(test_spell_casting src/test_spell_casting.cpp)
target_include_directories(test_spell_casting PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(test_spell_casting PRIVATE battle_core)
target_compile_options(test_spell_casting PRIVATE ${COMMON_FLAGS})

# Benchmark - parallel simulation
add_executable(benchmark_sim src/benchmark_sim.cpp)
target_include_directories(benchmark_sim PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(benchmark_sim PRIVATE battle_core Threads::Threads)
target_compile_options(benchmark_sim PRIVATE ${COMMON_FLAGS})

# Analysis tool - result file analysis and export
add_executable(analyze_results src/analyze_results.cpp)
target_include_directories(analyze_results PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_compile_options(analyze_results PRIVATE ${COMMON_FLAGS})

# export_game - Single game export with full logging for validation/debugging
add_executable(export_game src/export_game.cpp)
target_include_directories(export_game PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(export_game PRIVATE battle_core)
target_compile_options(export_game PRIVATE ${COMMON_FLAGS})

# OPR Pipeline - Unit loadout generator (C++ port of run_opr_pipeline_all_units_v3_mt.py)
add_executable(opr_pipeline
    src/opr_pipeline_main.cpp
    src/pipeline/opr_pipeline.cpp
    src/pipeline/legal_loadouts.cpp
)
target_include_directories(opr_pipeline PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(opr_pipeline PRIVATE battle_core Threads::Threads)
target_compile_options(opr_pipeline PRIVATE ${COMMON_FLAGS})

# reduce_loadouts - C++ version of docs/reduce_loadouts_by_bucket.py (streams the input)
add_executable(reduce_loadouts src/reduce_loadouts.cpp)
target_include_directories(reduce_loadouts PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_compile_options(reduce_loadouts PRIVATE ${COMMON_FLAGS})

# army_profiles - what each loadout does to each kind of enemy (army list builder)
add_executable(army_profiles src/army_profiles.cpp)
target_include_directories(army_profiles PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(army_profiles PRIVATE battle_core Threads::Threads)
target_compile_options(army_profiles PRIVATE ${COMMON_FLAGS})

# army_battles - simplified full games between armies (checks the army list builder)
add_executable(army_battles src/army_battles.cpp)
target_include_directories(army_battles PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(army_battles PRIVATE battle_core Threads::Threads)
target_compile_options(army_battles PRIVATE ${COMMON_FLAGS})

# army_referee - one full game against a person, with dice rolled outside (Tabletop Simulator).
# Built from the sources, not the library: BATTLE_OUTSIDE_DICE changes DiceRoller.
get_target_property(referee_sources battle_core SOURCES)
add_executable(army_referee src/army_referee.cpp ${referee_sources})
target_include_directories(army_referee PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_compile_definitions(army_referee PRIVATE BATTLE_OUTSIDE_DICE)
target_link_libraries(army_referee PRIVATE Threads::Threads)
target_compile_options(army_referee PRIVATE ${COMMON_FLAGS})

# screen_sim - every loadout against a fixed panel, best per unit to a finals file
add_executable(screen_sim src/screen_sim.cpp)
target_include_directories(screen_sim PRIVATE ${CMAKE_SOURCE_DIR}/include)
target_link_libraries(screen_sim PRIVATE battle_core Threads::Threads)
target_compile_options(screen_sim PRIVATE ${COMMON_FLAGS})

# ==============================================================================
# Installation (enabled when battle_sim is ready)
# ==============================================================================

# install(TARGETS battle_sim DESTINATION bin)
# install(DIRECTORY data/ DESTINATION share/battle_sim/data)

# ==============================================================================
# Summary
# ==============================================================================

message(STATUS "")
message(STATUS "=== Battle Simulator Configuration ===")
message(STATUS "Version:        ${PROJECT_VERSION}")
message(STATUS "Build type:     ${CMAKE_BUILD_TYPE}")
message(STATUS "Install prefix: ${CMAKE_INSTALL_PREFIX}")
message(STATUS "OpenMP:         ${OpenMP_CXX_FOUND}")
message(STATUS "")

include(CTest)
if(BUILD_TESTING)
    # Keep the scripted roller out of production and consistent across all TUs.
    get_target_property(core_sources battle_core SOURCES)
    add_executable(test_p0 src/test_p0.cpp ${core_sources})
    target_include_directories(test_p0 PRIVATE ${CMAKE_SOURCE_DIR}/include)
    target_compile_definitions(test_p0 PRIVATE BATTLE_TEST_DICE)
    target_link_libraries(test_p0 PRIVATE Threads::Threads)
    add_executable(test_p1 src/test_p1.cpp ${core_sources})
    target_include_directories(test_p1 PRIVATE ${CMAKE_SOURCE_DIR}/include)
    target_compile_definitions(test_p1 PRIVATE BATTLE_TEST_DICE)
    target_link_libraries(test_p1 PRIVATE Threads::Threads)
    add_test(NAME p1_scenarios COMMAND test_p1)
    add_executable(test_p2 src/test_p2.cpp ${core_sources})
    target_include_directories(test_p2 PRIVATE ${CMAKE_SOURCE_DIR}/include)
    target_compile_definitions(test_p2 PRIVATE BATTLE_TEST_DICE)
    target_link_libraries(test_p2 PRIVATE Threads::Threads)
    add_test(NAME p2_scenarios COMMAND test_p2)
    add_executable(test_army_battle tests/test_army_battle.cpp ${core_sources})
    target_include_directories(test_army_battle PRIVATE ${CMAKE_SOURCE_DIR}/include)
    target_compile_definitions(test_army_battle PRIVATE BATTLE_TEST_DICE)
    target_link_libraries(test_army_battle PRIVATE Threads::Threads)
    add_test(NAME army_battle_rules COMMAND test_army_battle)
    add_executable(benchmark_p2 EXCLUDE_FROM_ALL tests/benchmark_p2.cpp)
    target_link_libraries(benchmark_p2 PRIVATE battle_core Threads::Threads)
    find_package(Python3 QUIET COMPONENTS Interpreter)
    if(Python3_Interpreter_FOUND)
        add_test(NAME p0_ranked_cli COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_ranked_cli.py
            $<TARGET_FILE:batch_sim> $<TARGET_FILE:chunk_sim>)
        add_test(NAME p2_inventory COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_p2_inventory.py)
        add_test(NAME p0_catalog COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_catalog.py)
        add_test(NAME rule_scenarios COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/rule_scenarios/run_rule_scenarios.py
            --batch-test $<TARGET_FILE:batch_test>)
        add_test(NAME rule_scenarios_self_test COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/rule_scenarios/run_rule_scenarios.py
            --batch-test $<TARGET_FILE:batch_test> --self-test)
        add_test(NAME find_missing_rules COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_find_missing_rules.py $<TARGET_FILE:batch_sim>)
        add_test(NAME gui_tools COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/test_gui_tools.py)
        add_test(NAME loadout_reducer COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_loadout_reducer.py)
        add_test(NAME reduce_loadouts_cpp COMMAND ${Python3_EXECUTABLE}
                 ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_reduce_loadouts_cpp.py $<TARGET_FILE:reduce_loadouts>)
        add_test(NAME screen_sim COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_screen_sim.py
            $<TARGET_FILE:screen_sim> $<TARGET_FILE:batch_sim>)
        add_test(NAME result_files COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_result_files.py
            $<TARGET_FILE:batch_sim> $<TARGET_FILE:chunk_sim> $<TARGET_FILE:analyze_results>)
        add_test(NAME analysis_suite COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_analysis_suite.py
            $<TARGET_FILE:batch_sim> $<TARGET_FILE:analyze_results>)
        add_test(NAME screening_report COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_screening_report.py
            $<TARGET_FILE:screen_sim> $<TARGET_FILE:analyze_results>)
        add_executable(test_army_forge_pipeline
            tests/test_army_forge_pipeline.cpp src/pipeline/opr_pipeline.cpp src/pipeline/legal_loadouts.cpp)
        target_include_directories(test_army_forge_pipeline PRIVATE ${CMAKE_SOURCE_DIR}/include)
        target_link_libraries(test_army_forge_pipeline PRIVATE battle_core Threads::Threads)
        add_test(NAME army_forge_importer COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/test_import_army_forge.py)
        add_test(NAME army_forge_pipeline COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_army_forge_pipeline.py
            $<TARGET_FILE:test_army_forge_pipeline>)
        add_test(NAME army_builder COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_army_builder.py $<TARGET_FILE:opr_pipeline>
            $<TARGET_FILE:reduce_loadouts> $<TARGET_FILE:army_battles>)
        add_test(NAME army_lists COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_build_armies.py $<TARGET_FILE:opr_pipeline>
            $<TARGET_FILE:army_battles>)
        add_test(NAME army_referee COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_referee.py $<TARGET_FILE:army_referee>)
        add_test(NAME tts_bridge COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_tts_bridge.py $<TARGET_FILE:army_referee>)
        add_test(NAME tts_table COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_tts_table.py $<TARGET_FILE:army_referee>)
        set_tests_properties(tts_table PROPERTIES SKIP_RETURN_CODE 77)   # needs lua and curl
        add_test(NAME play_tts COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/check_play_tts.py $<TARGET_FILE:army_referee>)
        set_tests_properties(army_builder PROPERTIES SKIP_RETURN_CODE 77)   # needs numpy and Node.js
    endif()
    add_test(NAME p0_paths COMMAND test_p0)
    # Unscripted dice; BATTLE_TEST_DICE only exposes the runner's internals.
    add_executable(test_rule_averages tests/test_rule_averages.cpp ${core_sources})
    target_include_directories(test_rule_averages PRIVATE ${CMAKE_SOURCE_DIR}/include)
    target_compile_definitions(test_rule_averages PRIVATE BATTLE_TEST_DICE)
    target_link_libraries(test_rule_averages PRIVATE Threads::Threads)
    add_test(NAME rule_averages COMMAND test_rule_averages)

    # Each problem fixed after the Dec 22 2026 review
    add_executable(test_audit_fixes tests/test_audit_fixes.cpp ${core_sources})
    target_include_directories(test_audit_fixes PRIVATE ${CMAKE_SOURCE_DIR}/include)
    target_compile_definitions(test_audit_fixes PRIVATE BATTLE_TEST_DICE)
    target_link_libraries(test_audit_fixes PRIVATE Threads::Threads)
    add_test(NAME audit_fixes COMMAND test_audit_fixes)
    add_test(NAME p0_negative_control COMMAND test_p0 --wrong-hit)
    set_tests_properties(p0_negative_control PROPERTIES WILL_FAIL TRUE)
endif()
