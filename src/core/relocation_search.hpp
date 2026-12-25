#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

namespace basalt::core::tier_detail {

// Slots must be sorted by ascending capacity (and by the caller's tie break).
// Return the same first empty sink and parent tree as the scalar BFS. Every
// completed expansion visits a suffix, so later expansions need only examine
// the still-unscanned prefix. Roots are marked before the first expansion.
template<class Capacity, class Owner, class Bytes>
int relocation_sink(std::size_t n, uint64_t need, std::vector<int>& parent,
                    std::vector<std::size_t>& q, Capacity capacity, Owner owner, Bytes bytes) {
    for (std::size_t i = 0; i < n; ++i) {
        if (owner(i) >= 0 && capacity(i) >= need) {
            parent[i] = -1;
            q.push_back(i);
        }
    }
    if (q.empty()) return -1;
    // Keep the first expansion scalar: a direct sink can be found before
    // any boundary search. Record the first newly reached vertex, if any.
    std::size_t unscanned = n;
    const std::size_t root = q[0];
    const uint64_t first_required = bytes(owner(root));
    for (std::size_t v = 0; v < n; ++v) {
        if (parent[v] != -2 || capacity(v) < first_required) continue;
        parent[v] = static_cast<int>(root);
        if (owner(v) < 0) return static_cast<int>(v);
        if (unscanned == n) unscanned = v;
        q.push_back(v);
    }
    for (std::size_t head = 1; head < q.size() && unscanned > 0; ++head) {
        const std::size_t u = q[head];
        const uint64_t required = bytes(owner(u));
        std::size_t first = unscanned;
        while (first > 0 && capacity(first - 1) >= required) --first;
        for (std::size_t v = first; v < unscanned; ++v) {
            if (parent[v] != -2) continue;
            parent[v] = static_cast<int>(u);
            if (owner(v) < 0) return static_cast<int>(v);
            q.push_back(v);
        }
        unscanned = first;
    }
    return -1;
}

}  // namespace basalt::core::tier_detail
