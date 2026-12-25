#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <utility>

namespace basalt::core::verify_detail {

// The minimal half-open interval covering every changed int32 entry.
// An unchanged table returns {n, 0}, matching the residency upload contract.
inline std::pair<size_t, size_t> changed_table_span(const int32_t* want, const int32_t* mirror, size_t n) {
    constexpr size_t block = 16;
    size_t first = 0;
    while (n - first >= block &&
           std::memcmp(want + first, mirror + first, block * sizeof(int32_t)) == 0)
        first += block;
    while (first < n && want[first] == mirror[first]) ++first;
    if (first == n) return {n, 0};

    size_t last = n;
    while (last - first > block &&
           std::memcmp(want + last - block, mirror + last - block, block * sizeof(int32_t)) == 0)
        last -= block;
    while (last > first + 1 && want[last - 1] == mirror[last - 1]) --last;
    return {first, last};
}

}  // namespace basalt::core::verify_detail
