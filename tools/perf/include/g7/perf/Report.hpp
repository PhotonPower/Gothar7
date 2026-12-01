#pragma once

// The result of a perf run (docs/modules/perf.md part B): perf_<scenario>.json and one log line per run.

#include <g7/core/Types.hpp>
#include <g7/runtime/FrameTimes.hpp>

#include <optional>
#include <string>
#include <vector>

namespace g7::perf
{
/// The frame budget of Meilenstein D (60 FPS).
inline constexpr f64 kFrameBudgetMs = 1000.0 / 60.0;

/// One zone of the built-in profiler: its time per frame (all calls added up) over the measured frames.
struct ZoneResult
{
    std::string name;
    FrameTimeSummary ms;
    f64 callsPerFrame = 0.0;
};

/// A GPU pass: its (smoothed) timer-query time, averaged over the measured frames.
struct PassResult
{
    std::string name;
    f64 averageMs = 0.0;
};

/// One scenario at one time of day.
struct RunResult
{
    u32 minuteOfDay = 0;
    FrameTimeSummary frame;
    std::vector<ZoneResult> zones; ///< empty without G7_PROFILING
    std::vector<PassResult> gpu;
    f64 drawCalls = 0.0; ///< averages per frame
    f64 triangles = 0.0;
    f64 lights = 0.0;
    u32 creatures = 0; ///< at the end of the run
    f64 simulatedCreatures = 0.0;
    u32 simulatedMax = 0;
    u32 overBudgetFrames = 0; ///< frames slower than kFrameBudgetMs (60 FPS)
    f64 pathMetres = 0.0;     ///< path scenarios: metres flown
    /// Memory at the end of the run in MiB (perf.md MD0); nullopt where the OS or driver gives nothing.
    std::optional<f64> ramMb;        ///< resident (working set)
    std::optional<f64> ramPeakMb;    ///< highest resident so far
    std::optional<f64> ramPrivateMb; ///< committed private memory
    std::optional<f64> vramUsedMb;   ///< used on the whole GPU (GL_NVX_gpu_memory_info), not only by the game
    std::optional<f64> vramTotalMb;
};

/// A model drawn by a large instance (far view: bounds radius >= far_view_radius) without a level 2.
struct ModelWithoutLod2
{
    std::string model; ///< VFS path
    u32 instances = 0; ///< large instances of it
    u32 levels = 1;    ///< levels of detail it has (1 or 2)
};

struct Report
{
    std::string scenario;
    std::string world; ///< VFS path of the world measured
    std::optional<f64>
        worldChangeMs;    ///< the level change into `world` before this scenario (none: no change)
    std::string build;    ///< BuildInfo or engine version
    std::string renderer; ///< GPU
    u32 width = 0;
    u32 height = 0;
    bool profiling = false;
    std::vector<RunResult> runs;
    std::vector<LoadPhase> loadPhases;
    std::vector<ModelWithoutLod2> largeModelsWithoutLod2; ///< by instances, most first
};

/// The report as JSON (pretty, stable key order).
[[nodiscard]] std::string toJson(const Report& report);
/// "perf markt 10:00: 600 frames: ... ; GPU 6.10 ms; 812 draws, 1.9M tris, 14 lights, 18/42 NPCs simulated"
[[nodiscard]] std::string summaryLine(const std::string& scenario, const RunResult& run);
/// "10:00"
[[nodiscard]] std::string clockText(u32 minuteOfDay);
} // namespace g7::perf
