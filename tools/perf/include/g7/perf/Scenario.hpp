#pragma once

// Perf scenarios (docs/modules/perf.md part B): data/perf.toml names fixed views in Leonberg, the times of
// day to measure them at, and optionally extra NPCs (stress). gothar --perf=<name> runs them.

#include <g7/core/Math.hpp>
#include <g7/core/Result.hpp>
#include <g7/core/Types.hpp>

#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace g7::perf
{
struct Scenario
{
    std::string name;
    std::string description;
    Vec3 camera{0.0f}; ///< free camera (like --cam), metres
    f32 yawDegrees = 0.0f;
    f32 pitchDegrees = 0.0f;
    Vec3 player{0.0f};             ///< the hero's feet at a fixed spot (default: 1.6 m below the camera)
    std::vector<u32> minutesOfDay; ///< one run per time, e.g. 600 for 10:00
    u32 extraNpcs = 0;             ///< stress: this many NPCs more, on way points around the hero
    std::vector<std::string> npcs; ///< their Npc instances, in turn
    f32 npcRadius = 25.0f;         ///< way points within this distance of the hero
    /// Weather state of data/weather.toml, set at once and locked for the run (default "klar"; "" leaves it).
    std::string weather = "klar";
    /// VFS path of the world (default "": the world the run started in); another one is a level change,
    /// timed.
    std::string world;
    /// A path scenario (MD0): the free camera flies these points at `speed` m/s, looking along the way (pitch
    /// from `pitch`), one run per time from the first point to the last; `frames` does not apply.
    std::vector<Vec3> path;
    f32 speed = 10.0f;
    [[nodiscard]] bool isPath() const noexcept { return path.size() >= 2; }
};

struct PerfFile
{
    f64 warmupSeconds = 5.0; ///< per run, before measuring (at least until no model load is pending)
    u32 frames = 600;        ///< measured frames per run
    std::vector<Scenario> scenarios;
};

/// "21:00" -> 1260; errors for anything else.
[[nodiscard]] Result<u32> parseClock(std::string_view text);
/// Reads perf.toml; `source` names it in errors.
[[nodiscard]] Result<PerfFile> parsePerfFile(std::string_view toml, std::string_view source);
/// "all" (every scenario, the stress ones last), or names separated by commas, in that order.
[[nodiscard]] Result<std::vector<Scenario>> selectScenarios(const PerfFile& file, std::string_view names);

/// Where a path scenario's camera is after `distance` metres (clamped to the path) and its yaw along the
/// segment.
struct PathPose
{
    Vec3 position{0.0f};
    f32 yawDegrees = 0.0f;
};
/// Yaw in degrees as --yaw takes it (0 looks along -Z, 90 along -X) for a view along `direction` (x/z only).
[[nodiscard]] f32 yawAlong(const Vec3& direction) noexcept;
[[nodiscard]] f32 pathLength(std::span<const Vec3> path) noexcept;
[[nodiscard]] PathPose pathPose(std::span<const Vec3> path, f32 distance) noexcept;
} // namespace g7::perf
