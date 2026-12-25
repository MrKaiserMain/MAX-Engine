#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace basalt::prefill::detail {

// IDs have already been validated; offsets describe disjoint expert ranges,
// including the caller's CPU/peer placement. Preserve the order within each
// range. The three arrays must be disjoint, as in Group::group().
inline void scatter_routes(const int32_t* ids, int32_t* slots, int32_t* sources,
                           const int32_t* offsets, const int32_t* counts, std::size_t experts,
                           int64_t tokens, int64_t k) {
    if (tokens <= 0 || k <= 0) return;
    if (k == 8 && counts[ids[0]] == tokens * 8) {
        // All rows route to one expert: its only nonempty range begins at zero.
        for (int64_t i = 0; i < tokens * 8; ++i) {
            slots[i] = static_cast<int32_t>(i);
            sources[i] = static_cast<int32_t>(i >> 3);
        }
        return;
    }
    int32_t local[512];
    std::vector<int32_t> heap;
    int32_t* next = local;
    if (experts <= 512) {
        std::copy_n(offsets, experts, next);
    } else {
        heap.assign(offsets, offsets + experts);
        next = heap.data();
    }
    if (k == 8) {
        for (int64_t i = 0; i < tokens * 8; ++i) {
            const int32_t p = next[ids[i]]++;
            slots[i] = p;
            sources[p] = static_cast<int32_t>(i >> 3);
        }
    } else {
        for (int64_t t = 0; t < tokens; ++t) {
            for (int64_t j = 0; j < k; ++j) {
                const int32_t p = next[ids[j]]++;
                slots[j] = p;
                sources[p] = static_cast<int32_t>(t);
            }
            ids += k;
            slots += k;
        }
    }
}

}  // namespace basalt::prefill::detail
