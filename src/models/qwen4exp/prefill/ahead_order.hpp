#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <utility>
#include <vector>

namespace basalt::prefill::detail {
using AheadCandidate = std::pair<int32_t, int32_t>;

// Keep the lexicographic order, including ties. Only large lists with a small
// copy budget use partial sorting; a missing blob may require the suffix.
inline size_t order_ahead_prefix(std::vector<AheadCandidate>& candidates, size_t limit) {
    const size_t n = candidates.size();
    if (limit == 0 || n == 0) return 0;
    if (n >= 64 && limit <= n / 8) {
        std::partial_sort(candidates.begin(), candidates.begin() + limit, candidates.end());
        return limit;
    }
    std::sort(candidates.begin(), candidates.end());
    return n;
}
inline void order_ahead_suffix(std::vector<AheadCandidate>& candidates, size_t prefix) {
    std::sort(candidates.begin() + prefix, candidates.end());
}
}  // namespace basalt::prefill::detail
