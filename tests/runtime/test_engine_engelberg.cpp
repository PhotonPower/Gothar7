// The residents of Burg Engelberg (docs/design/engelberg-burg.md; label "headless"): their routines name
// places and patrol routes of welt's castle waynet (checked against the versioned world file, also in CI);
// with the generated town (locally, not in CI: generated files are not versioned) they stand at their places
// and the guards walk their rounds on the wall walk and in the Zwinger. Its own ctest entry for the run time.

#include <g7/ai/Waynet.hpp>
#include <g7/runtime/Engine.hpp>
#include <g7/world/WorldFile.hpp>

#include <doctest/doctest.h>

#include <array>
#include <filesystem>
#include <format>
#include <fstream>
#include <ostream> // doctest needs it to print std::string operands
#include <sstream>
#include <string>
#include <utility>

using namespace g7;

namespace
{
const std::string kWorld = std::string(G7_ASSET_SOURCE_DIR) + "/worlds/leonberg/leonberg.g7world";
const std::string kGenerated =
    std::string(G7_ASSET_SOURCE_DIR) + "/worlds/leonberg/generated/leonberg_terrain.r16";

constexpr std::array<const char*, 12> kCastle = {
    "npc_burg_konrad",   "npc_burg_irmgard",    "npc_burg_gate_day",    "npc_burg_gate_night",
    "npc_burg_ring_day", "npc_burg_ring_night", "npc_burg_zwinger_day", "npc_burg_zwinger_night",
    "npc_burg_cook",     "npc_burg_servant_m",  "npc_burg_maid",        "npc_burg_lady_maid"};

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

/// Metres on the ground plane from the NPC to a way point or freepoint.
f32 distanceTo(Engine& engine, std::string_view npc, std::string_view place)
{
    const auto wp = engine.waynet().find(place);
    const auto fp = engine.waynet().findFreepoint(place);
    REQUIRE_MESSAGE((wp || fp), place);
    const Vec3 w = wp ? engine.waynet().points()[*wp].position : engine.waynet().freepoints()[*fp].position;
    const f32 x = static_cast<f32>(run(engine, std::format("npc_state('{}').x", npc)).asNumber());
    const f32 z = static_cast<f32>(run(engine, std::format("npc_state('{}').z", npc)).asNumber());
    return glm::length(Vec2(x - w.x, z - w.z));
}
} // namespace

TEST_CASE("Engelberg residents: every routine place and patrol point is in Leonberg's waynet, every state, "
          "route and figure exists")
{
    std::ifstream in(kWorld, std::ios::binary);
    REQUIRE(in.good());
    std::stringstream text;
    text << in.rdbuf();
    auto world = world::parseWorldFile(text.str(), "leonberg.g7world");
    REQUIRE_MESSAGE(world.ok(), (world.ok() ? "" : world.error().message));
    REQUIRE(world.value().waynet.has_value());
    const ai::Waynet waynet = ai::Waynet::build(*world.value().waynet);

    // The scripts (any world: Leonberg's geometry is not needed for this).
    EngineConfig config;
    config.appName = "engelberg";
    config.headless = true;
    config.world = fs::fromUtf8("testworld/camp.g7world");
    Engine engine(std::move(config));
    REQUIRE(engine.init().ok());
    usize entries = 0;
    usize patrols = 0;
    for (const char* npc : kCastle)
    {
        const script::Instance* def = engine.scripts()->findInstance("Npc", npc);
        REQUIRE_MESSAGE(def != nullptr, npc);
        const std::string figure(def->fields["figure"].asString());
        CHECK_MESSAGE(std::filesystem::exists(std::string(G7_ASSET_SOURCE_DIR) + "/" + figure), npc, ": ",
                      figure);
        const script::Instance* routine =
            engine.scripts()->findInstance("Routine", def->fields["routine"].asString());
        REQUIRE_MESSAGE(routine != nullptr, npc);
        for (const script::Value& e : routine->fields.asTable()->array)
        {
            const std::string at(e["at"].asString());
            CHECK_MESSAGE((waynet.find(at) || waynet.findFreepoint(at)), routine->name, ": ", at);
            CHECK_MESSAGE(engine.scripts()->findInstance("State", e["state"].asString()) != nullptr,
                          routine->name, ": ", e["state"].asString());
            ++entries;
            if (e["state"].asString() != "zs_patrol")
            {
                continue;
            }
            // The route: in Patrols, its points in the waynet, the entry's place one of them.
            const std::string name(e["patrol"].asString());
            const auto points =
                run(engine, std::format("local r = Patrols['{}'] return r and table.concat(r, ' ') "
                                        "or ''",
                                        name));
            const std::string list(points.asString());
            CHECK_MESSAGE(!list.empty(), routine->name, ": no route ", name);
            std::istringstream words(list);
            bool hasAt = false;
            for (std::string point; words >> point;)
            {
                CHECK_MESSAGE(waynet.find(point).has_value(), name, ": ", point);
                hasAt = hasAt || waynet.find(point) == waynet.find(at);
            }
            CHECK_MESSAGE(hasAt, routine->name, ": ", at, " is not on ", name);
            ++patrols;
        }
    }
    CHECK(entries >= 30);
    CHECK(patrols >= 8);
}

TEST_CASE(
    "Engelberg residents: in the morning they are at their places in the castle, the guards walk the wall "
    "and the Zwinger, the night shift sleeps (with the generated town)")
{
    if (!std::filesystem::exists(kGenerated))
    {
        MESSAGE("skipped: Leonberg's generated files are not here");
        return;
    }
    EngineConfig config;
    config.appName = "engelberg";
    config.headless = true;
    config.world = fs::fromUtf8("worlds/leonberg/leonberg.g7world");
    config.start = "START_LEO_BURGPLATEAU";
    config.startTime = "09:00";
    config.fixedFrameSeconds = 1.0 / 60.0;
    Engine engine(std::move(config));
    auto result = engine.init();
    REQUIRE_MESSAGE(result.ok(), (result.ok() ? "" : result.error().message));
    for (const char* npc : kCastle)
    {
        CHECK_MESSAGE(
            run(engine, std::format("npc_state('{}').routine", npc)).asString().starts_with("rtn_burg_"),
            npc);
    }
    // Shorter halts than in the game, for the run time (the content keeps its values).
    run(engine, "Patrols.burg_ring.wait = 0 Patrols.burg_zwinger.wait = 1");
    run(engine, "Story.burg_seen = {} on('npc_arrived', function(npc, target) "
                "Story.burg_seen[npc] = (Story.burg_seen[npc] or '') .. string.upper(target) .. ' ' end)");
    runSeconds(engine, 45.0f);
    // At their places: the gate guard under the arch, the lady reading in her chamber upstairs, the cook at
    // the hearth, the maid sweeping the servants' room; the night shift asleep in the guard room.
    CHECK(distanceTo(engine, "npc_burg_gate_day", "FP_STAND_BURG_TOR_01") < 3.0f);
    CHECK(run(engine, "npc_state('npc_burg_gate_day').state").asString() == "zs_stand_guarding");
    CHECK(distanceTo(engine, "npc_burg_irmgard", "FP_READ_BURG_KEMENATE_02") < 1.0f);
    CHECK(run(engine, "npc_state('npc_burg_irmgard').ambient").asString() == "read");
    CHECK(distanceTo(engine, "npc_burg_cook", "FP_COOK_BURG_KUECHE_01") < 1.0f);
    CHECK(run(engine, "npc_state('npc_burg_cook').ambient").asString() == "cook");
    CHECK(distanceTo(engine, "npc_burg_maid", "FP_SWEEP_BURG_GESINDESTUBE_01") < 1.5f);
    CHECK(run(engine, "npc_state('npc_burg_maid').ambient").asString() == "sweep");
    CHECK(distanceTo(engine, "npc_burg_servant_m", "FP_CHOP_BURG_ZWINGER_01") < 1.0f);
    for (const char* npc : {"npc_burg_gate_night", "npc_burg_ring_night", "npc_burg_zwinger_night"})
    {
        CHECK_MESSAGE(run(engine, std::format("npc_state('{}').mob", npc)).asString() == "bed",
                      std::string(npc));
    }
    CHECK(distanceTo(engine, "npc_burg_gate_night", "WP_BURG_WACHSTUBE") < 6.0f);
    CHECK(distanceTo(engine, "npc_burg_ring_night", "WP_BURG_WACHSTUBE") < 6.0f);
    CHECK(distanceTo(engine, "npc_burg_zwinger_night", "WP_BURG_WACHSTUBE") < 6.0f); // the third bed
    // The patrols: on their routes, walking from point to point.
    CHECK(run(engine, "npc_state('npc_burg_ring_day').state").asString() == "zs_patrol");
    CHECK(run(engine, "patrol_state('npc_burg_ring_day').route").asString() == "burg_ring");
    CHECK(run(engine, "npc_state('npc_burg_konrad').state").asString() == "zs_patrol");
    CHECK(run(engine, "patrol_state('npc_burg_konrad').route").asString() == "burg_inspection");

    // The Zwinger guard: north to south and back again; the wall guard: once along the whole wall walk.
    runSeconds(engine, 150.0f);
    const std::string zwinger(run(engine, "Story.burg_seen.npc_burg_zwinger_day or ''").asString());
    INFO("zwinger: ", zwinger);
    CHECK(zwinger.find("ZWINGER_03 WP_BURG_PATROL_ZWINGER_04 WP_BURG_PATROL_ZWINGER_03") !=
          std::string::npos);
    const std::string ring(run(engine, "Story.burg_seen.npc_burg_ring_day or ''").asString());
    INFO("ring: ", ring);
    CHECK(ring.find("RING_09 WP_BURG_PATROL_RING_10") != std::string::npos);
    CHECK(ring.find("RING_22 WP_BURG_PATROL_RING_23 WP_BURG_PATROL_RING_22") != std::string::npos);
    // On the wall walk, not fallen into the yard.
    CHECK(run(engine, "npc_state('npc_burg_ring_day').y").asNumber() > 100.0);
}

TEST_CASE(
    "Engelberg residents: in the evening the lord and lady eat at the table, at night everybody sleeps in "
    "a bed (with the generated town)")
{
    if (!std::filesystem::exists(kGenerated))
    {
        MESSAGE("skipped: Leonberg's generated files are not here");
        return;
    }
    EngineConfig config;
    config.appName = "engelberg";
    config.headless = true;
    config.world = fs::fromUtf8("worlds/leonberg/leonberg.g7world");
    config.start = "START_LEO_BURGPLATEAU";
    config.startTime = "18:20";
    config.fixedFrameSeconds = 1.0 / 60.0;
    Engine engine(std::move(config));
    auto result = engine.init();
    REQUIRE_MESSAGE(result.ok(), (result.ok() ? "" : result.error().message));
    runSeconds(engine, 40.0f);
    // The evening meal: at the high table in the hall, the guards of the day shift in the guard room.
    for (const char* npc : {"npc_burg_konrad", "npc_burg_irmgard"})
    {
        CHECK_MESSAGE(run(engine, std::format("npc_state('{}').mob", npc)).asString() == "table",
                      std::string(npc));
        CHECK_MESSAGE(distanceTo(engine, npc, "WP_BURG_RITTERSAAL") < 8.0f, std::string(npc));
    }
    CHECK(run(engine, "npc_state('npc_burg_gate_day').mob").asString() == "table");
    // The lady's maid with the servants at the table of the Gesindestube.
    CHECK(run(engine, "npc_state('npc_burg_lady_maid').mob").asString() == "table");
    CHECK(distanceTo(engine, "npc_burg_lady_maid", "WP_BURG_GESINDESTUBE") < 6.0f);

    // Night: the lord and lady in the chamber, the maid in the room next to it, the day shift in the guard
    // room (all three beds), the servants in their chambers. Bedtime: they walk there (up the stairs of the
    // hall, into the guard room and the servants' chambers).
    run(engine, "time(22, 5)");
    runSeconds(engine, 70.0f);
    const std::array<std::pair<const char*, const char*>, 9> beds = {{
        {"npc_burg_konrad", "WP_BURG_KEMENATE"},
        {"npc_burg_irmgard", "WP_BURG_KEMENATE"},
        {"npc_burg_lady_maid", "WP_BURG_STUBE"},
        {"npc_burg_gate_day", "WP_BURG_WACHSTUBE"},
        {"npc_burg_ring_day", "WP_BURG_WACHSTUBE"},
        {"npc_burg_zwinger_day", "WP_BURG_WACHSTUBE"},
        {"npc_burg_cook", "WP_BURG_GESINDE_KAMMER_1"},
        {"npc_burg_maid", "WP_BURG_GESINDE_KAMMER_1"},
        {"npc_burg_servant_m", "WP_BURG_GESINDE_KAMMER_2"},
    }};
    for (const auto& [npc, room] : beds)
    {
        CHECK_MESSAGE(run(engine, std::format("npc_state('{}').mob", npc)).asString() == "bed",
                      std::string(npc));
        CHECK_MESSAGE(distanceTo(engine, npc, room) < 8.0f, std::string(npc), " ", std::string(room));
    }
    // The night shift: the gate guard under the arch, the patrols on their routes.
    CHECK(distanceTo(engine, "npc_burg_gate_night", "FP_STAND_BURG_TOR_02") < 3.0f);
    CHECK(run(engine, "npc_state('npc_burg_ring_night').state").asString() == "zs_patrol");

    // Morning: up from the beds (standing beside a bed no line is walkable - the way starts outside the
    // slot), the day shift back at the gate, the cook at the hearth.
    run(engine, "time(6, 10)");
    runSeconds(engine, 50.0f);
    CHECK(distanceTo(engine, "npc_burg_gate_day", "FP_STAND_BURG_TOR_01") < 3.0f);
    CHECK(run(engine, "npc_state('npc_burg_gate_day').mob").asString().empty());
    CHECK(distanceTo(engine, "npc_burg_cook", "FP_COOK_BURG_KUECHE_01") < 1.0f);
}
