#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <vector>
namespace basalt::core::verify_detail {
inline void collect_table_changes(const int32_t* want, const int32_t* mirror, size_t n,
                            size_t limit, std::vector<uint32_t>& changes) {
    // Compare cache-line-sized groups, then enumerate the changed entries only.
    // memcmp is alignment-safe and does not require AVX2 on the caller's CPU.
    constexpr size_t block = 16;
    constexpr size_t dense_threshold = 24;
    size_t i = 0;
    for (; n - i >= block; i += block) {
        if (std::memcmp(want + i, mirror + i, block * sizeof(int32_t)) == 0) continue;
        for (size_t j = i; j < i + block; ++j) {
            if (want[j] != mirror[j]) {
                changes.push_back(static_cast<uint32_t>(j));
                if (changes.size() > limit) return;
            }
        }
        if (changes.size() >= dense_threshold) { i += block; break; }
    }
    for (; i < n; ++i) {
        if (want[i] != mirror[i]) {
            changes.push_back(static_cast<uint32_t>(i));
            if (changes.size() > limit) return;
        }
    }
}
}
