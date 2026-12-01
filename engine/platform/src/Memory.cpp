#include <g7/platform/Memory.hpp>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
// windows.h first
#include <psapi.h>
#elif defined(__linux__)
#include <fstream>
#include <sstream>
#include <string>
#endif

namespace g7::platform
{
std::optional<ProcessMemory> processMemory() noexcept
{
#if defined(_WIN32)
    PROCESS_MEMORY_COUNTERS_EX counters{};
    counters.cb = sizeof(counters);
    if (K32GetProcessMemoryInfo(GetCurrentProcess(), reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&counters),
                                sizeof(counters)) == 0)
    {
        return std::nullopt;
    }
    return ProcessMemory{counters.WorkingSetSize, counters.PeakWorkingSetSize, counters.PrivateUsage};
#elif defined(__linux__)
    try
    {
        std::ifstream status("/proc/self/status");
        if (!status)
        {
            return std::nullopt;
        }
        ProcessMemory memory;
        std::string line;
        while (std::getline(status, line))
        {
            std::istringstream in(line);
            std::string key;
            u64 kb = 0;
            in >> key >> kb;
            if (key == "VmRSS:")
            {
                memory.workingSet = kb * 1024;
            }
            else if (key == "VmHWM:")
            {
                memory.peakWorkingSet = kb * 1024;
            }
            else if (key == "RssAnon:")
            {
                memory.privateBytes = kb * 1024;
            }
        }
        return memory;
    }
    catch (...)
    {
        return std::nullopt;
    }
#else
    return std::nullopt;
#endif
}
} // namespace g7::platform
