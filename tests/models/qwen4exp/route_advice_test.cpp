#include "route_advice.hpp"
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <limits>
#include <random>
#include <stdexcept>
#include <vector>

using basalt::core::dispatch_detail::collect_route_advice;

template<class Eligible>
int64_t reference(const int32_t* ids, int64_t n, int64_t experts,
                  int32_t (&want)[128], Eligible eligible) {
    int64_t m = 0;
    for (int64_t i = 0; i < n && m < 128; ++i) {
        const int32_t e = ids[i];
        if (e < 0 || e >= experts || !eligible(e)) continue;
        bool seen = false;
        for (int64_t j = 0; j < m && !seen; ++j) seen = want[j] == e;
        if (!seen) want[m++] = e;
    }
    return m;
}

static void check(const std::vector<int32_t>& ids, int experts, int policy) {
    int32_t a[128] = {}, b[128] = {};
    std::vector<int32_t> calls_a, calls_b;
    auto eligible = [policy](int32_t e, size_t i) {
        return policy == 0 || (policy == 1 && e % 3 == 0) || (policy == 2 && i % 2 == 0);
    };
    auto n = static_cast<int64_t>(ids.size());
    const auto x = reference(ids.data(), n, experts, a, [&](int32_t e) {
        calls_a.push_back(e); return eligible(e, calls_a.size());
    });
    const auto y = collect_route_advice(ids.data(), n, experts, b, [&](int32_t e) {
        calls_b.push_back(e); return eligible(e, calls_b.size());
    });
    if (x != y || !std::equal(a, a+128, b) || calls_a != calls_b)
        throw std::runtime_error("advice or predicate trace mismatch");
}

using Ids = std::vector<int32_t>;
template<bool Fast>
uint64_t sample(const int32_t* ids, int n) {
    int32_t want[128];
    auto eligible = [](int32_t e) { return e % 3 != 0; };
    int64_t count;
    if constexpr (Fast) count = collect_route_advice(ids, n, 256, want, eligible);
    else count = reference(ids, n, 256, want, eligible);
    uint64_t sum = static_cast<uint64_t>(count);
    for (int64_t i = 0; i < count; ++i) sum += static_cast<uint64_t>(want[i]) * static_cast<uint64_t>(i + 1);
    return sum;
}

int main(int argc, char**) {
    std::mt19937 rng(5060);
    int checks = 0;
    for (int experts : {0, 1, 256, 512, 513, 2048}) {
        for (int n : {0, 1, 8, 16, 32, 64, 128, 256, 512, 2560}) {
            for (int scenario = 0; scenario < 6; ++scenario) {
                for (int trial = 0; trial < 20; ++trial) {
                    Ids ids(n);
                    for (int i = 0; i < n; ++i) {
                        switch (scenario) {
                            case 0: ids[i] = 0; break;
                            case 1: ids[i] = i; break;
                            case 2: ids[i] = static_cast<int32_t>(rng() % 256); break;
                            case 3: ids[i] = static_cast<int32_t>(rng() % 2050) - 1; break;
                            case 4: ids[i] = 511 + i % 3; break;
                            default: ids[i] = i % 2 ? std::numeric_limits<int32_t>::min() : std::numeric_limits<int32_t>::max(); break;
                        }
                    }
                    check(ids, experts, trial % 3);
                    ++checks;
                }
            }
        }
    }
    std::printf("%d exact output and eligibility trace cases passed\n", checks);
    if (argc > 1) return 0;
    using Fn = uint64_t(*)(const int32_t*, int);
    volatile uint64_t sink = 0;
    for (int pool : {256, 8, 1, -1}) for (int n : {8, 16, 32, 64, 128, 256, 512, 2560}) {
        std::vector<Ids> all(128, Ids(n));
        for (auto& ids : all) for (auto& e : ids) e = pool < 0 ? 1 : static_cast<int32_t>(rng() % pool);
        std::array<std::vector<double>,2> samples;
        for (int rep = 0; rep < 9; ++rep) for (int turn = 0; turn < 2; ++turn) {
            const int arm = (rep + turn) % 2;
            Fn fn = arm ? sample<true> : sample<false>;
            uint64_t sum = 0;
            const auto start = std::chrono::steady_clock::now();
            for (int i = 0; i < 8192; ++i) sum += fn(all[i%128].data(), n);
            const auto end = std::chrono::steady_clock::now();
            sink = sum;
            samples[arm].push_back(std::chrono::duration<double,std::nano>(end-start).count()/8192);
        }
        for (auto& v : samples) std::sort(v.begin(),v.end());
        std::printf("pool=%d n=%d stock_ns=%.2f new_ns=%.2f speedup=%.3f\n", pool, n, samples[0][4], samples[1][4], samples[0][4]/samples[1][4]);
    }
    return sink == UINT64_MAX;
}
