#include <g7/core/FileSystem.hpp>
#include <g7/perf/Report.hpp>
#include <g7/perf/Scenario.hpp>

#include <doctest/doctest.h>

#include <string>

using namespace g7;
using namespace g7::perf;

namespace
{
constexpr std::string_view kTwo = R"(
warmup_seconds = 2.5
frames = 100

[[scenario]]
name = "stress"
cam = [0, 2, 0]
extra_npcs = 3
npcs = ["npc_a"]

[[scenario]]
name = "plaza"
description = "test"
cam = [1, 2, 3]
yaw = 30
pitch = -5
player = [1, 0, 3]
times = ["10:00", "21:30"]
)";
} // namespace

TEST_CASE("Perf: clock times")
{
    CHECK(parseClock("10:00").value() == 600);
    CHECK(parseClock("21:30").value() == 1290);
    CHECK(parseClock("0:05").value() == 5);
    CHECK_FALSE(parseClock("24:00"));
    CHECK_FALSE(parseClock("10:60"));
    CHECK_FALSE(parseClock("10"));
    CHECK_FALSE(parseClock("10:0"));
    CHECK_FALSE(parseClock("a0:00"));
    CHECK(clockText(1290) == "21:30");
    CHECK(clockText(5) == "00:05");
}

TEST_CASE("Perf: perf.toml")
{
    auto file = parsePerfFile(kTwo, "test");
    REQUIRE(file);
    CHECK(file.value().warmupSeconds == doctest::Approx(2.5));
    CHECK(file.value().frames == 100);
    REQUIRE(file.value().scenarios.size() == 2);
    const Scenario& stress = file.value().scenarios[0];
    CHECK(stress.player.y == doctest::Approx(0.4f)); // 1.6 m below the camera
    CHECK(stress.minutesOfDay == std::vector<u32>{600});
    CHECK(stress.extraNpcs == 3);
    const Scenario& plaza = file.value().scenarios[1];
    CHECK(plaza.description == "test");
    CHECK(plaza.camera.z == doctest::Approx(3.0f));
    CHECK(plaza.yawDegrees == doctest::Approx(30.0f));
    CHECK(plaza.pitchDegrees == doctest::Approx(-5.0f));
    CHECK(plaza.player.y == doctest::Approx(0.0f));
    CHECK(plaza.minutesOfDay == std::vector<u32>{600, 1290});

    SUBCASE("selection")
    {
        auto all = selectScenarios(file.value(), "all");
        REQUIRE(all);
        REQUIRE(all.value().size() == 2);
        CHECK(all.value()[0].name == "plaza"); // the stress one last
        CHECK(all.value()[1].name == "stress");
        auto some = selectScenarios(file.value(), "stress,plaza");
        REQUIRE(some);
        CHECK(some.value()[0].name == "stress");
        auto unknown = selectScenarios(file.value(), "plaza,markt");
        REQUIRE_FALSE(unknown);
        CHECK(unknown.error().message.find("known: stress, plaza") != std::string::npos);
        CHECK_FALSE(selectScenarios(file.value(), ""));
    }
}

TEST_CASE("Perf: perf.toml errors")
{
    CHECK_FALSE(parsePerfFile("frames = 0", "t"));
    CHECK_FALSE(parsePerfFile("[[scenario]]\ncam = [0, 0, 0]", "t"));                 // no name
    CHECK_FALSE(parsePerfFile("[[scenario]]\nname = \"all\"\ncam = [0, 0, 0]", "t")); // reserved
    CHECK_FALSE(parsePerfFile("[[scenario]]\nname = \"a\"\ncam = [0, 0]", "t"));      // two numbers
    CHECK_FALSE(parsePerfFile("[[scenario]]\nname = \"a\"\ncam = [0, 0, 0]\ntimes = [\"25:00\"]", "t"));
    CHECK_FALSE(parsePerfFile("[[scenario]]\nname = \"a\"\ncam = [0, 0, 0]\nextra_npcs = 2", "t")); // no npcs
    CHECK_FALSE(parsePerfFile("[[scenario]]\nname = \"a\"\ncam = [0, 0, 0]\n[[scenario]]\nname = \"a\"\n"
                              "cam = [0, 0, 0]",
                              "t")); // twice
}

TEST_CASE("Perf: weather, world and path (MD0)")
{
    auto file = parsePerfFile(R"(
[[scenario]]
name = "flug"
path = [[0.0, 10.0, 0.0], [0.0, 10.0, -30.0], [40.0, 10.0, -30.0]]
speed = 20.0
weather = "regen"
world = "worlds/x.g7world"

[[scenario]]
name = "fest"
cam = [1.0, 2.0, 3.0]
weather = ""
)",
                              "t");
    REQUIRE(file);
    const Scenario& flight = file.value().scenarios[0];
    CHECK(flight.isPath());
    CHECK(flight.camera == Vec3(0.0f, 10.0f, 0.0f)); // no cam: the first point
    CHECK(flight.player == Vec3(0.0f, 8.4f, 0.0f));
    CHECK(flight.yawDegrees == doctest::Approx(0.0f)); // along -Z
    CHECK(flight.speed == doctest::Approx(20.0f));
    CHECK(flight.weather == "regen");
    CHECK(flight.world == "worlds/x.g7world");
    const Scenario& fixed = file.value().scenarios[1];
    CHECK_FALSE(fixed.isPath());
    CHECK(fixed.weather.empty());
    CHECK(fixed.world.empty());

    CHECK(pathLength(flight.path) == doctest::Approx(70.0f));
    const PathPose start = pathPose(flight.path, 0.0f);
    CHECK(start.position == Vec3(0.0f, 10.0f, 0.0f));
    const PathPose middle = pathPose(flight.path, 15.0f);
    CHECK(middle.position.z == doctest::Approx(-15.0f));
    CHECK(middle.yawDegrees == doctest::Approx(0.0f));
    const PathPose turn = pathPose(flight.path, 50.0f);
    CHECK(turn.position.x == doctest::Approx(20.0f));
    CHECK(turn.position.z == doctest::Approx(-30.0f));
    CHECK(turn.yawDegrees == doctest::Approx(-90.0f));                           // along +X
    CHECK(pathPose(flight.path, 500.0f).position == Vec3(40.0f, 10.0f, -30.0f)); // clamped
    CHECK(pathPose(flight.path, -5.0f).position == Vec3(0.0f, 10.0f, 0.0f));
    CHECK(yawAlong(Vec3(-1.0f, 0.0f, 0.0f)) == doctest::Approx(90.0f));
    CHECK(yawAlong(Vec3(0.0f, 0.0f, 1.0f)) == doctest::Approx(180.0f));
    CHECK(yawAlong(Vec3(0.0f, 1.0f, 0.0f)) == doctest::Approx(0.0f));

    CHECK_FALSE(parsePerfFile("[[scenario]]\nname = \"a\"\npath = [[0.0, 0.0, 0.0]]", "t")); // one point
    CHECK_FALSE(parsePerfFile(
        "[[scenario]]\nname = \"a\"\npath = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]\nspeed = 0.0", "t"));
    CHECK_FALSE(parsePerfFile("[[scenario]]\nname = \"a\"\npath = [[0.0, 0.0], [1.0, 0.0, 0.0]]", "t"));
}

TEST_CASE("Perf: the game's perf.toml")
{
    auto text = fs::readFile(fs::fromUtf8(G7_ASSET_SOURCE_DIR "/data/perf.toml"));
    REQUIRE(text);
    auto file = parsePerfFile(
        std::string_view(reinterpret_cast<const char*>(text.value().data()), text.value().size()),
        "data/perf.toml");
    REQUIRE(file);
    CHECK(file.value().frames == 600);
    CHECK(file.value().warmupSeconds == doctest::Approx(5.0));
    for (const char* name : {"markt", "gasse", "stube", "markt_voll"})
    {
        CAPTURE(name);
        auto one = selectScenarios(file.value(), name);
        REQUIRE(one);
        if (std::string_view(name) == "markt_voll")
        {
            CHECK(one.value()[0].extraNpcs == 60);
        }
        else
        {
            CHECK(one.value()[0].minutesOfDay == std::vector<u32>{600, 1260});
        }
    }
    auto feld = selectScenarios(file.value(), "feld"); // M17 G1: grass at the town's edge
    REQUIRE(feld);
    CHECK(feld.value()[0].minutesOfDay == std::vector<u32>{600, 1170});
    // Meilenstein D (MD0): weather, another world, paths.
    auto md = selectScenarios(file.value(), "markt_regen,e7,flug_stadt,lauf_burgweg,burgweg");
    REQUIRE(md);
    CHECK(md.value()[0].weather == "regen");
    CHECK(md.value()[1].world == "worlds/leonberg/dungeon/ebene_07.g7world");
    CHECK(md.value()[1].weather == "klar");
    CHECK(md.value()[2].isPath());
    CHECK(md.value()[2].speed == doctest::Approx(30.0f));
    CHECK(md.value()[3].path.size() == 11);
    CHECK_FALSE(md.value()[4].isPath());
}

TEST_CASE("Perf: report")
{
    Report report;
    report.scenario = "markt";
    report.build = "0.1.0";
    report.renderer = "GPU";
    report.width = 1600;
    report.height = 900;
    RunResult run;
    run.minuteOfDay = 600;
    run.frame.frames = 600;
    run.frame.averageMs = 8.0;
    run.frame.p50Ms = 7.5;
    run.zones.push_back({"physics", {600, 0.5, 0.4, 0.8, 1.0, 2.0}, 1.0});
    run.gpu.push_back({"shadow", 1.5});
    run.gpu.push_back({"main", 4.0});
    run.drawCalls = 800.0;
    run.triangles = 1.5e6;
    run.lights = 12.0;
    run.creatures = 42;
    run.simulatedCreatures = 18.5;
    run.simulatedMax = 20;
    report.runs.push_back(run);
    report.loadPhases.push_back({"world", 120.0, 300.0});
    report.world = "worlds/leonberg/leonberg.g7world";
    report.largeModelsWithoutLod2.push_back({"worlds/x/house.glb", 3, 2});

    const std::string json = toJson(report);
    CHECK(json.find("\"scenario\": \"markt\"") != std::string::npos);
    CHECK(json.find("\"time\": \"10:00\"") != std::string::npos);
    CHECK(json.find("\"p50_ms\": 7.5") != std::string::npos);
    CHECK(json.find("\"name\": \"physics\"") != std::string::npos);
    CHECK(json.find("\"gpu_total_ms\": 5.5") != std::string::npos);
    CHECK(json.find("\"npcs_simulated_max\": 20") != std::string::npos);
    CHECK(json.find("\"end_ms\": 300.0") != std::string::npos);
    CHECK(json.find("\"world_change_ms\": null") != std::string::npos);
    CHECK(json.find("\"frames_over_budget\": 0") != std::string::npos);
    CHECK(json.find("\"vram_used_mb\": null") != std::string::npos);
    CHECK(json.find("\"model\": \"worlds/x/house.glb\"") != std::string::npos);
    CHECK(json.find("path_m") == std::string::npos);

    report.worldChangeMs = 812.5;
    report.runs[0].overBudgetFrames = 2;
    report.runs[0].pathMetres = 900.0;
    report.runs[0].ramMb = 1800.0;
    report.runs[0].vramUsedMb = 1024.0;
    const std::string more = toJson(report);
    CHECK(more.find("\"world_change_ms\": 812.5") != std::string::npos);
    CHECK(more.find("\"frames_over_budget\": 2") != std::string::npos);
    CHECK(more.find("\"path_m\": 900.0") != std::string::npos);
    CHECK(more.find("\"ram_mb\": 1800.0") != std::string::npos);
    CHECK(more.find("\"vram_used_mb\": 1024.0") != std::string::npos);
    CHECK(summaryLine("markt", report.runs[0]).find("2 over 16.7 ms") != std::string::npos);

    const std::string line = summaryLine("markt", run);
    CHECK(line.starts_with("perf markt 10:00: 600 frames"));
    CHECK(line.find("GPU 5.50 ms") != std::string::npos);
    CHECK(line.find("18.5/42 NPCs simulated") != std::string::npos);
}
