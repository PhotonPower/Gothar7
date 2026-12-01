#include <g7/platform/Memory.hpp>

#include <doctest/doctest.h>

#include <vector>

using namespace g7;

TEST_CASE("processMemory: reports this process and grows with what it touches")
{
#if defined(_WIN32) || defined(__linux__)
    const auto before = platform::processMemory();
    REQUIRE(before);
    CHECK(before->workingSet > 0);
    CHECK(before->peakWorkingSet >= before->workingSet);
    CHECK(before->privateBytes > 0);
    std::vector<unsigned char> block(64u * 1024u * 1024u, 1); // touched: resident and private
    const auto after = platform::processMemory();
    REQUIRE(after);
    CHECK(after->privateBytes >= before->privateBytes + 32u * 1024u * 1024u);
    CHECK(after->peakWorkingSet >= before->peakWorkingSet);
    CHECK(block[block.size() - 1] == 1);
#else
    CHECK_FALSE(platform::processMemory());
#endif
}
