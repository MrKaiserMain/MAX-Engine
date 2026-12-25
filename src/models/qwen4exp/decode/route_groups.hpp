#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>

namespace basalt::core::dispatch_detail {

// Group equal raw IDs in first-occurrence order; each group's rows remain in
// original routing order. Negative and out-of-range IDs are not discarded:
// the caller still owns validation and the dropped-row policy.
template<size_t Capacity>
struct RouteGroups {
    static_assert(Capacity > 0 && Capacity <= std::numeric_limits<int16_t>::max());
    int16_t distinct[Capacity];
    int16_t offset[Capacity + 1];
    int16_t rows[Capacity];
    int size = 0;

    // Precondition: 0 <= n <= Capacity.
    void build(const int32_t* ids, int n) {
        // A degenerate window can contain just one raw ID. Avoid the scatter
        // and its loop-carried dependency in that case.
        if (n > 0 && (n == 1 || ids[0] == ids[1]) &&
            std::all_of(ids + 1, ids + n, [e = ids[0]](int32_t x) { return x == e; })) {
            size = 1;
            distinct[0] = 0;
            offset[0] = 0;
            offset[1] = static_cast<int16_t>(n);
            for (int i = 0; i < n; ++i) rows[i] = static_cast<int16_t>(i);
            return;
        }
        constexpr int dense_ids = 512;
        int16_t group_of[Capacity], cursor[Capacity];
        std::array<int16_t, dense_ids> map;
        const bool dense = n > 16;
        if (dense) map.fill(-1);
        size = 0;
        for (int i = 0; i < n; ++i) {
            const int32_t e = ids[i];
            const bool mapped = dense && e >= 0 && e < dense_ids;
            int q = -1;
            if (mapped) {
                q = map[static_cast<size_t>(e)];
            } else {
                for (int j = 0; j < size; ++j)
                    if (ids[distinct[j]] == e) { q = j; break; }
            }
            if (q < 0) {
                q = size++;
                distinct[q] = static_cast<int16_t>(i);
                cursor[q] = 0;
                if (mapped) map[static_cast<size_t>(e)] = static_cast<int16_t>(q);
            }
            ++cursor[q];
            group_of[i] = static_cast<int16_t>(q);
        }
        if (size == n) {
            for (int i = 0; i < n; ++i) rows[i] = offset[i] = static_cast<int16_t>(i);
            offset[size] = static_cast<int16_t>(n);
            return;
        }
        int pos = 0;
        for (int q = 0; q < size; ++q) {
            offset[q] = static_cast<int16_t>(pos);
            pos += cursor[q];
            cursor[q] = offset[q];
        }
        offset[size] = static_cast<int16_t>(pos);
        for (int i = 0; i < n; ++i) rows[cursor[group_of[i]]++] = static_cast<int16_t>(i);
    }

    int count(int q) const { return offset[q + 1] - offset[q]; }
    const int16_t* begin(int q) const { return rows + offset[q]; }
    const int16_t* end(int q) const { return rows + offset[q + 1]; }
};

}  // namespace basalt::core::dispatch_detail
