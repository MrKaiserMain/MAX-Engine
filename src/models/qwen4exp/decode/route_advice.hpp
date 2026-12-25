#pragma once

#include <cstddef>
#include <cstdint>
#include <initializer_list>

namespace basalt::core::dispatch_detail {

// Keep the first 128 distinct eligible IDs, in routing order. The eligibility
// predicate is called in the same order as the scalar reference, even on repeats.
// IDs above the common model range use the original bounded linear search.
template<class Eligible>
inline int64_t collect_route_advice(const int32_t* ids, int64_t n, int64_t experts,
                                    int32_t (&want)[128], Eligible eligible) {
    int64_t i = 0;
    for (; i < n; ++i) {
        const int32_t e = ids[i];
        if (e >= 0 && e < experts && eligible(e)) break;
    }
    if (i == n) return 0;
    const int32_t first = ids[i++];
    want[0] = first;
    for (; i < n; ++i) {
        const int32_t e = ids[i];
        if (e >= 0 && e < experts && eligible(e) && e != first) break;
    }
    if (i == n) return 1;
    uint64_t seen[8] = {};
    const int32_t second = ids[i++];
    want[1] = second;
    for (int32_t e : {first, second})
        if (e < 512) seen[static_cast<unsigned>(e) >> 6] |= uint64_t{1} << (static_cast<unsigned>(e) & 63);
    int64_t m = 2;
    for (; i < n && m < 128; ++i) {
        const int32_t e = ids[i];
        if (e < 0 || e >= experts || !eligible(e)) continue;
        if (e < 512) {
            const unsigned u = static_cast<unsigned>(e);
            auto& word = seen[u >> 6];
            const uint64_t mask = uint64_t{1} << (u & 63);
            if (word & mask) continue;
            word |= mask;
        } else {
            bool found = false;
            for (int64_t j = 0; j < m && !found; ++j) found = want[j] == e;
            if (found) continue;
        }
        want[m++] = e;
    }
    return m;
}

}  // namespace basalt::core::dispatch_detail
