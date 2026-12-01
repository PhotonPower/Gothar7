#pragma once

#include <g7/core/Types.hpp>

#include <optional>

namespace g7::platform
{
/// Memory of this process (perf.md "Plan Meilenstein D", MD0), in bytes. Fields the OS does not report are 0.
struct ProcessMemory
{
    u64 workingSet = 0;     ///< resident now (Windows working set, Linux VmRSS)
    u64 peakWorkingSet = 0; ///< highest resident so far (Linux VmHWM)
    u64 privateBytes = 0;   ///< committed private memory (Windows PrivateUsage, Linux RssAnon)
};

/// The process's memory now; nullopt where the OS gives nothing.
[[nodiscard]] std::optional<ProcessMemory> processMemory() noexcept;
} // namespace g7::platform
