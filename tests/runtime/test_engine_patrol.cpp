// Patrols (ai/patrol.lua, zs_patrol; label "headless", the camp test world): a routine entry names a route of
// way points, the NPC walks it point by point with a short halt - there and back again or round in a loop -
// and after an interruption it goes on where it stopped.

#include <g7/runtime/Engine.hpp>

#include <doctest/doctest.h>

#include <format>
#include <ostream> // doctest needs it to print std::string operands
#include <string>

using namespace g7;

namespace
{
EngineConfig patrolConfig()
{
    EngineConfig config;
    config.appName = "patrol";
    config.headless = true;
    config.world = fs::fromUtf8("testworld/camp.g7world");
    config.start = "START_LAGER";
    config.startTime = "10:00";
    config.fixedFrameSeconds = 1.0 / 60.0;
    return config;
}

script::Value run(Engine& engine, std::string_view line)
{
    auto result = engine.runConsoleLine(line);
    const std::string what = std::string(line) + ": " + (result.ok() ? "" : result.error().message);
    REQUIRE_MESSAGE(result.ok(), what);
    return result.value();
}

void runSeconds(Engine& engine, f32 seconds)
{
    for (int i = 0; i < static_cast<int>(seconds * 60.0f); ++i)
    {
        REQUIRE(engine.runFrame());
    }
}

/// The guard on a patrol of the camp's waynet; arrivals are collected in Story.patrol_seen ("FIRE CENTER
/// ...").
void startPatrol(Engine& engine, std::string_view route)
{
    run(engine, std::format("Patrols.test_route = {}", route));
    run(engine, "Routine 'rtn_test_patrol' { { from = '00:00', to = '24:00', state = 'zs_patrol', "
                "at = 'wp_camp_fire', patrol = 'test_route' } }");
    run(engine, "Story.met_gate_guard = true"); // he does not walk up to the hero to greet him
    run(engine,
        "Story.patrol_seen = '' on('npc_arrived', function(npc, target) if npc == 'npc_gate_guard' then "
        "Story.patrol_seen = Story.patrol_seen .. string.upper(target):gsub('WP_CAMP_', '') .. ' ' end end)");
    REQUIRE(run(engine, "insert_npc('npc_gate_guard', 'wp_camp_fire')").isString());
    run(engine, "set_routine('npc_gate_guard', 'rtn_test_patrol')");
}

std::string seen(Engine& engine)
{
    return std::string(run(engine, "Story.patrol_seen").asString());
}
} // namespace

TEST_CASE("Patrol: the next point - there and back at the ends of an open round, round again in a loop")
{
    Engine engine(patrolConfig());
    REQUIRE(engine.init().ok());
    CHECK(run(engine, "return table.concat({patrol_next({'a', 'b', 'c'}, 1, 1)}, ' ')").asString() == "2 1");
    CHECK(run(engine, "return table.concat({patrol_next({'a', 'b', 'c'}, 3, 1)}, ' ')").asString() == "2 -1");
    CHECK(run(engine, "return table.concat({patrol_next({'a', 'b', 'c'}, 1, -1)}, ' ')").asString() == "2 1");
    CHECK(run(engine, "return table.concat({patrol_next({'a', 'b', 'c', loop = true}, 3, 1)}, ' ')")
              .asString() == "1 1");
    CHECK(run(engine, "return table.concat({patrol_next({'a'}, 1, 1)}, ' ')").asString() == "1 1");
}

TEST_CASE("Patrol: an open round goes there and back with a halt at each point, a loop goes round")
{
    Engine engine(patrolConfig());
    REQUIRE(engine.init().ok());
    startPatrol(engine, "{ 'WP_CAMP_FIRE', 'WP_CAMP_CENTER', 'WP_CAMP_EAST', wait = 1 }");
    runSeconds(engine, 1.0f);
    CHECK(run(engine, "npc_state('npc_gate_guard').state").asString() == "zs_patrol");
    // Fire - centre 10 m, centre - east 10.5 m: there and back twice in about 80 s at walking pace with
    // halts.
    runSeconds(engine, 90.0f);
    INFO(seen(engine));
    // (Already standing at the fire, he may or may not arrive there first.)
    CHECK(seen(engine).find("CENTER EAST CENTER FIRE CENTER EAST") != std::string::npos);
    CHECK(run(engine, "patrol_state('npc_gate_guard').route").asString() == "test_route");

    // Interrupted (a look around), the patrol goes on at the point it was walking to, not at the start.
    const std::string before(run(engine, "patrol_state('npc_gate_guard').point").asString());
    run(engine, "npc_start_state('npc_gate_guard', 'zs_look_around')");
    runSeconds(engine, 5.0f);
    CHECK(run(engine, "npc_state('npc_gate_guard').state").asString() == "zs_patrol");
    CHECK(run(engine, "patrol_state('npc_gate_guard').point").asString() == before);
}

TEST_CASE("Patrol: a loop goes round over the waynet; without a route the guard stands at the place")
{
    Engine engine(patrolConfig());
    REQUIRE(engine.init().ok());
    // East - west are not neighbours: the way goes over the centre. The entry's place (the fire) is not on
    // the route: he begins at its first point.
    startPatrol(engine, "{ 'WP_CAMP_WEST', 'WP_CAMP_CENTER', 'WP_CAMP_EAST', wait = 0, loop = true }");
    runSeconds(engine, 70.0f);
    INFO(seen(engine));
    CHECK(seen(engine).find("WEST CENTER EAST WEST CENTER EAST") != std::string::npos);

    // An unknown route: he guards the place of the entry.
    run(engine, "Patrols.test_route = nil");
    run(engine, "npc_start_state('npc_gate_guard', 'zs_patrol', 'wp_camp_fire')");
    runSeconds(engine, 30.0f);
    CHECK(run(engine, "npc_state('npc_gate_guard').ambient").asString() == "guard");
}
