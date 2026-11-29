# Ein Test-Executable pro Engine-Modul: g7_tests_<modul>
function(g7_add_test_suite name)
    file(GLOB _sources CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/${name}/*.cpp")
    add_executable(g7_tests_${name} ${CMAKE_CURRENT_SOURCE_DIR}/main.cpp ${_sources})
    target_link_libraries(g7_tests_${name} PRIVATE g7::${name} doctest::doctest)
    target_include_directories(g7_tests_${name} PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/common) # RunTempDir.hpp
    g7_set_warnings(g7_tests_${name})
    set_target_properties(g7_tests_${name} PROPERTIES FOLDER "tests")
    if(NOT ARGV1 STREQUAL "NO_TEST") # NO_TEST: the caller adds the ctest entries (groups)
        add_test(NAME ${name} COMMAND g7_tests_${name})
    endif()
endfunction()

g7_add_test_suite(core)
g7_add_test_suite(runtime NO_TEST)
# The runtime suite runs whole engines with a world: several ctest entries over the one executable, grouped by source
# file and measured run time, so each stays within its timeout in the coverage job (instrumented, about twice as
# slow). Every test case runs in exactly one entry: `runtime` takes the files no group names. An optional third field
# is a doctest test-case filter, to split one file over two entries (both entries name the file, with opposite filters).
set(_g7_runtime_groups
    "scenarios|*test_engine_m9_scenario.cpp,*test_engine_m10_scenario.cpp"
    "scenarios_combat|*test_engine_m11_scenario.cpp,*test_engine_m12_scenario.cpp,*test_engine_dungeon_scenario.cpp"
    "npcs|*test_engine_scripts.cpp,*test_engine_monsters.cpp|--test-case-exclude=Engine NPC*,Engine AI LOD*"
    "npc_routines|*test_engine_scripts.cpp|--test-case=Engine NPC*,Engine AI LOD*"
    "fights|*test_engine_perception.cpp,*test_engine_combat.cpp"
    "dialog|*test_engine_dialog.cpp,*test_engine_weapon_sweep.cpp"
    "magic|*test_engine_magic.cpp,*test_engine_telekinesis.cpp,*test_engine_spell_glow.cpp"
    "spell_light|*test_engine_spell_light.cpp"
    "npc_mobs|*test_engine_npc_mobs.cpp"
    "patrol|*test_engine_patrol.cpp"
    "engelberg|*test_engine_engelberg.cpp|--test-case-exclude=*evening*"
    "engelberg_night|*test_engine_engelberg.cpp|--test-case=*evening*"
    "audio|*test_engine_audio.cpp,*test_engine_footsteps.cpp,*test_engine_m13_music.cpp,*test_engine_voice.cpp,*test_engine_weather.cpp"
    "leonberg|*test_engine_leonberg.cpp"
    "leonberg_doors|*test_engine_leonberg_doors.cpp"
    "leonberg_parish|*test_engine_leonberg_parish.cpp"
    "leonberg_castle|*test_engine_leonberg_castle.cpp"
    "leonberg_residents|*test_engine_leonberg_residents.cpp"
    "leonberg_night|*test_engine_leonberg_residents_night.cpp"
    "leonberg_save|*test_engine_leonberg_save.cpp"
    "leonberg_chapter|*test_engine_leonberg_chapter.cpp"
    "chapter|*test_engine_chapter_save.cpp"
    "ui|*test_engine_ui.cpp,*test_engine_save_slots.cpp,*test_engine_credits.cpp"
    "slice|*test_engine_vertical_slice.cpp"
    "jobs|*test_engine_jobs.cpp"
    "dungeon_monsters|*test_engine_dungeon_monsters.cpp"
    "dungeon|*test_engine_dungeon_mobs.cpp,*test_engine_switches.cpp,*test_engine_teleport.cpp,*test_engine_movers.cpp,*test_engine_events.cpp,*test_engine_spawn.cpp")
set(_g7_runtime_tests runtime)
set(_g7_runtime_grouped "")
foreach(_group IN LISTS _g7_runtime_groups)
    string(REPLACE "|" ";" _parts "${_group}")
    list(GET _parts 0 _name)
    list(GET _parts 1 _files)
    list(LENGTH _parts _count)
    set(_filter "")
    if(_count GREATER 2)
        list(GET _parts 2 _filter)
    endif()
    add_test(NAME runtime_${_name} COMMAND g7_tests_runtime "--source-file=${_files}" ${_filter})
    list(APPEND _g7_runtime_tests runtime_${_name})
    string(APPEND _g7_runtime_grouped "${_files},")
endforeach()
add_test(NAME runtime COMMAND g7_tests_runtime "--source-file-exclude=${_g7_runtime_grouped}")
g7_add_test_suite(platform)
g7_add_test_suite(asset)
g7_add_test_suite(audio)
target_compile_definitions(g7_tests_asset PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source")
# CI builds g7_figures first: then the C++ figure assembly must be compared with every assembled figure (M6 D2).
option(G7_REQUIRE_FIGURES "Asset tests fail when assembled figures (g7_figures) are missing" OFF)
if(G7_REQUIRE_FIGURES)
    target_compile_definitions(g7_tests_asset PRIVATE G7_REQUIRE_FIGURES=1)
endif()
# test_input_sdl.cpp injects synthetic SDL events and a virtual gamepad.
find_package(SDL3 CONFIG REQUIRED)
target_link_libraries(g7_tests_platform PRIVATE SDL3::SDL3)

# Window tests run without a display (CI, headless machines): SDL's offscreen video driver.
set_tests_properties(platform ${_g7_runtime_tests} PROPERTIES ENVIRONMENT "SDL_VIDEO_DRIVER=offscreen")
# test_actions.cpp validates the shipped default configuration.
target_compile_definitions(g7_tests_platform PRIVATE G7_GAME_CONFIG_DIR="${CMAKE_SOURCE_DIR}/game/config")
# test_engine_input.cpp drives the engine with synthetic SDL events.
target_link_libraries(g7_tests_runtime PRIVATE SDL3::SDL3)
target_compile_definitions(g7_tests_runtime PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source"
                                                   G7_GAME_CONFIG="${PROJECT_SOURCE_DIR}/game/config/engine.toml")

g7_add_test_suite(render)
target_compile_definitions(g7_tests_render PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source")
g7_add_test_suite(physics)
g7_add_test_suite(gameplay)
target_compile_definitions(g7_tests_gameplay PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source"
                                                    G7_SCRIPT_DIR="${PROJECT_SOURCE_DIR}/game/scripts")
g7_add_test_suite(animation)
g7_add_test_suite(script)
target_compile_definitions(g7_tests_animation PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source")
g7_add_test_suite(world)
g7_add_test_suite(ai)
# test_day_cycle.cpp checks the shipped day-and-night curves.
target_compile_definitions(g7_tests_world PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source")
g7_add_test_suite(ui)
g7_add_test_suite(save)
# test_debug_ui.cpp inspects ImGui's state directly.
find_package(imgui CONFIG QUIET)
target_link_libraries(g7_tests_ui PRIVATE imgui::imgui)
# test_strings.cpp checks the shipped text tables (assets/source/text).
target_compile_definitions(g7_tests_ui PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source")

# Tests that need a real OpenGL 4.5+ driver. Label "gpu": CI runs them on Linux under Xvfb with
# Mesa llvmpipe and excludes them on Windows (ctest -LE gpu), whose runners have no OpenGL.
file(GLOB _gpu_sources CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/render_gpu/*.cpp")
add_executable(g7_tests_render_gpu ${CMAKE_CURRENT_SOURCE_DIR}/main.cpp ${_gpu_sources})
target_link_libraries(g7_tests_render_gpu PRIVATE g7::runtime g7_editor g7_walk doctest::doctest) # editor, autopilot end to end
target_include_directories(g7_tests_render_gpu PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/common) # RunTempDir.hpp
g7_set_warnings(g7_tests_render_gpu)
set_target_properties(g7_tests_render_gpu PROPERTIES FOLDER "tests")
# Several ctest entries over one executable, so each stays within its timeout in the coverage job (software GL plus
# instrumentation is 10-15 times slower): the render tests, and the engine-level ones (whole engine with a world)
# in groups of similar run time. Every test case runs in exactly one entry (the last group takes what the others
# leave); a new engine-level test needs no entry of its own.
set(_g7_gpu_engine_cases "*GPU:*,Test world*,Test scene*,Engine*")
set(_g7_gpu_group_water "Player GPU: swims*,Player GPU: dives*,Player GPU: walks into the pond*")
set(_g7_gpu_group_player "Player GPU*")
set(_g7_gpu_group_creatures "Creatures GPU*")
set(_g7_gpu_group_autopilot "Autopilot GPU*")
set(_g7_gpu_group_figures "Player figure GPU*,Scripts GPU*,Terrain GPU*,Start view GPU*")
add_test(NAME render_gpu COMMAND g7_tests_render_gpu "--test-case-exclude=${_g7_gpu_engine_cases}")
add_test(NAME render_gpu_water COMMAND g7_tests_render_gpu "--test-case=${_g7_gpu_group_water}")
add_test(NAME render_gpu_player COMMAND g7_tests_render_gpu "--test-case=${_g7_gpu_group_player}"
         "--test-case-exclude=${_g7_gpu_group_water}")
add_test(NAME render_gpu_creatures COMMAND g7_tests_render_gpu "--test-case=${_g7_gpu_group_creatures}")
add_test(NAME render_gpu_autopilot COMMAND g7_tests_render_gpu "--test-case=${_g7_gpu_group_autopilot}")
add_test(NAME render_gpu_figures COMMAND g7_tests_render_gpu "--test-case=${_g7_gpu_group_figures}")
add_test(NAME render_gpu_engine COMMAND g7_tests_render_gpu "--test-case=${_g7_gpu_engine_cases}"
         "--test-case-exclude=${_g7_gpu_group_player},${_g7_gpu_group_creatures},${_g7_gpu_group_autopilot},${_g7_gpu_group_figures}")
set(_g7_gpu_tests render_gpu render_gpu_water render_gpu_player render_gpu_creatures render_gpu_autopilot
    render_gpu_figures render_gpu_engine)
set_tests_properties(${_g7_gpu_tests} PROPERTIES LABELS gpu)
target_compile_definitions(g7_tests_render_gpu PRIVATE G7_SHADER_DIR="${PROJECT_SOURCE_DIR}/engine/render/shaders"
    G7_TESTSCENE="${PROJECT_SOURCE_DIR}/assets/source/testscene/scene.toml"
    G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source")
# test_ui_canvas.cpp draws text from the generated fonts (ADR 0020).
if(TARGET g7_fonts)
    add_dependencies(g7_tests_render_gpu g7_fonts)
endif()
# test_image.cpp encodes PNG/JPEG with stb_image_write.
target_link_libraries(g7_tests_asset PRIVATE g7_stb)
target_link_libraries(g7_tests_render_gpu PRIVATE g7_stb) # test_material.cpp encodes PNGs

# g7-cook (tools/asset-cooker): cooker logic as a library; tests encode PNGs with stb_image_write.
if(TARGET g7_cook_lib)
    file(GLOB _cook_sources CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/cook/*.cpp")
    add_executable(g7_tests_cook ${CMAKE_CURRENT_SOURCE_DIR}/main.cpp ${_cook_sources})
    target_link_libraries(g7_tests_cook PRIVATE g7_cook_lib doctest::doctest g7_stb)
    g7_set_warnings(g7_tests_cook)
    set_target_properties(g7_tests_cook PROPERTIES FOLDER "tests")
    add_test(NAME cook COMMAND g7_tests_cook)
    # test_fonts.cpp cooks the shipped fonts (assets/source/fonts).
    target_compile_definitions(g7_tests_cook PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source")
    # test_ktx2.cpp checks transcoded pixels with libktx directly (vcpkg builds only).
    find_package(Ktx CONFIG QUIET)
    if(Ktx_FOUND)
        target_link_libraries(g7_tests_cook PRIVATE KTX::ktx)
        target_compile_definitions(g7_tests_cook PRIVATE G7_HAS_KTX=1)
    endif()
endif()

# A hanging test turns the run red instead of blocking it for hours (CI and local runs). The GPU
# suite gets more time: under Mesa llvmpipe (CI) it renders in software.
set(G7_TEST_TIMEOUT 300 CACHE STRING "Seconds per test suite before ctest stops it")
get_property(_g7_tests DIRECTORY PROPERTY TESTS)
set_tests_properties(${_g7_tests} PROPERTIES TIMEOUT ${G7_TEST_TIMEOUT})
set_tests_properties(${_g7_gpu_tests} PROPERTIES TIMEOUT 900)

# Editor mode (tools/editor): gizmo maths and world operations on the CPU.
file(GLOB _editor_test_sources CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/editor/*.cpp")
add_executable(g7_tests_editor ${CMAKE_CURRENT_SOURCE_DIR}/main.cpp ${_editor_test_sources})
target_link_libraries(g7_tests_editor PRIVATE g7_editor doctest::doctest)
g7_set_warnings(g7_tests_editor)
set_target_properties(g7_tests_editor PROPERTIES FOLDER "tests")
add_test(NAME editor COMMAND g7_tests_editor)
set_tests_properties(editor PROPERTIES TIMEOUT ${G7_TEST_TIMEOUT})

# Autopilot (tools/walk): route files. The run itself is tested end to end in render_gpu (test_walk.cpp).
file(GLOB _walk_test_sources CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/walk/*.cpp")
add_executable(g7_tests_walk ${CMAKE_CURRENT_SOURCE_DIR}/main.cpp ${_walk_test_sources})
target_link_libraries(g7_tests_walk PRIVATE g7_walk doctest::doctest)
g7_set_warnings(g7_tests_walk)
set_target_properties(g7_tests_walk PROPERTIES FOLDER "tests")
add_test(NAME walk COMMAND g7_tests_walk)
set_tests_properties(walk PROPERTIES TIMEOUT ${G7_TEST_TIMEOUT})

# Perf scenarios (tools/perf): perf.toml, percentiles, report. The run itself needs a GPU and Leonberg (manual).
file(GLOB _perf_test_sources CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/perf/*.cpp")
add_executable(g7_tests_perf ${CMAKE_CURRENT_SOURCE_DIR}/main.cpp ${_perf_test_sources})
target_link_libraries(g7_tests_perf PRIVATE g7_perf doctest::doctest)
target_compile_definitions(g7_tests_perf PRIVATE G7_ASSET_SOURCE_DIR="${PROJECT_SOURCE_DIR}/assets/source")
g7_set_warnings(g7_tests_perf)
set_target_properties(g7_tests_perf PROPERTIES FOLDER "tests")
add_test(NAME perf COMMAND g7_tests_perf)
set_tests_properties(perf PROPERTIES TIMEOUT ${G7_TEST_TIMEOUT})

# Game command line: --help and unknown options must exit at once, without a window or the engine.
if(TARGET gothar)
    foreach(_case IN ITEMS "help|--help|0|--world=" "unknown|--bogus|nonzero|unknown argument '--bogus'"
                          "set_bad|--set=render.bloom|nonzero|--set needs key=value"
                          "set|--set=render.bloom=false,--set,ui.language=en,--no-user-config,--smoke-test,--crash-dir=${CMAKE_CURRENT_BINARY_DIR}/crash_reports,--user-dir=${CMAKE_CURRENT_BINARY_DIR}/user|0|--set ui.language=en"
                          "version|--version|0|Gothar ")
        string(REPLACE "|" ";" _parts "${_case}")
        list(GET _parts 0 _name)
        list(GET _parts 1 _arg)
        string(REPLACE "," ";" _arg "${_arg}") # several arguments: comma-separated in the case
        list(GET _parts 2 _rc)
        list(GET _parts 3 _expect)
        add_test(NAME game.cli.${_name}
                 COMMAND ${CMAKE_COMMAND} -DGOTHAR=$<TARGET_FILE:gothar> "-DARGS=${_arg}" -DEXPECT_RC=${_rc}
                         "-DEXPECT=${_expect}" -P "${CMAKE_CURRENT_SOURCE_DIR}/game/check_cli.cmake")
        set_tests_properties(game.cli.${_name} PROPERTIES TIMEOUT 60)
    endforeach()
    # docs/script-api.md is generated from the engine's script bindings (M7): it must be up to date.
    add_test(NAME game.script_api
             COMMAND ${CMAKE_COMMAND} -DGOTHAR=$<TARGET_FILE:gothar> "-DOUT=${CMAKE_CURRENT_BINARY_DIR}/script-api.md"
                     "-DDOC=${PROJECT_SOURCE_DIR}/docs/script-api.md" -P "${CMAKE_CURRENT_SOURCE_DIR}/game/check_script_api.cmake")
    set_tests_properties(game.script_api PROPERTIES TIMEOUT 120)
endif()

# Crash reports (M17, release.md part B): the tests start this probe as a process of its own, which crashes on
# purpose - the test runner itself never crashes.
add_executable(g7_crash_probe ${CMAKE_CURRENT_SOURCE_DIR}/crash_probe/main.cpp)
target_link_libraries(g7_crash_probe PRIVATE g7::platform g7::core)
g7_set_warnings(g7_crash_probe)
set_target_properties(g7_crash_probe PROPERTIES FOLDER "tests")
add_dependencies(g7_tests_platform g7_crash_probe)
target_compile_definitions(g7_tests_platform PRIVATE G7_CRASH_PROBE="$<TARGET_FILE:g7_crash_probe>")

# The pure package test (M17, release.md part C): label "package", run by tools/release/make_release.cmake with
# the built ZIP in G7_PACKAGE; without it the test passes without checking anything.
add_executable(g7_tests_package ${CMAKE_CURRENT_SOURCE_DIR}/main.cpp ${CMAKE_CURRENT_SOURCE_DIR}/package/test_package.cpp)
target_link_libraries(g7_tests_package PRIVATE g7::core doctest::doctest)
target_include_directories(g7_tests_package PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/common)
target_compile_definitions(g7_tests_package PRIVATE G7_CMAKE="${CMAKE_COMMAND}")
g7_set_warnings(g7_tests_package)
set_target_properties(g7_tests_package PROPERTIES FOLDER "tests")
add_test(NAME package COMMAND g7_tests_package)
set_tests_properties(package PROPERTIES LABELS package TIMEOUT 600)
