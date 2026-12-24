#include "ahead_order.hpp"

#include <iostream>
#include <random>
#include <stdexcept>

using namespace basalt::prefill::detail;
using Candidates = std::vector<AheadCandidate>;

// Model the consumer, including absent blobs and lexicographic ties.
static std::vector<int32_t> select(Candidates candidates, size_t limit,
                                   const std::vector<bool>& absent, bool optimized) {
    size_t prefix = candidates.size();
    if (optimized) prefix = order_ahead_prefix(candidates, limit);
    else std::sort(candidates.begin(), candidates.end());
    std::vector<int32_t> result;
    for (size_t i = 0; i < candidates.size() && result.size() < limit; ++i) {
        if (optimized && i == prefix) order_ahead_suffix(candidates, prefix);
        const int32_t expert = candidates[i].second;
        if (!absent[expert]) result.push_back(expert);
    }
    return result;
}

int main() {
    std::mt19937 rng(1543);
    size_t comparisons = 0;
    for (int n : {0, 1, 2, 8, 32, 128, 256, 512}) {
        for (size_t k : {0, 1, 2, 4, 8, 16, 32, 64, 256, 512}) {
            for (int trial = 0; trial < 300; ++trial) {
                Candidates candidates;
                std::vector<bool> absent(n);
                for (int e = 0; e < n; ++e) {
                    candidates.emplace_back(-static_cast<int>(rng() % 13), e);
                    absent[e] = trial % 5 == 0 || rng() % 4 == 0;
                }
                std::shuffle(candidates.begin(), candidates.end(), rng);
                if (select(candidates, k, absent, true) != select(candidates, k, absent, false))
                    throw std::runtime_error("ahead ordering parity failure");
                ++comparisons;
            }
        }
    }
    std::cout << "ahead ordering: " << comparisons << " comparisons passed\n";
}
