#include "table_span.hpp"
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <limits>
#include <random>
#include <stdexcept>
#include <vector>

using Table = std::vector<int32_t>;
using Span = std::pair<size_t, size_t>;
using Fn = Span(*)(const int32_t*, const int32_t*, size_t);
using basalt::core::verify_detail::changed_table_span;

// Exact scalar span search of Verifier::dm_sync, before copying to the mirror.
static Span reference(const int32_t* want, const int32_t* mirror, size_t n) {
    size_t a = n, b = 0;
    if (n == 0 || std::memcmp(want, mirror, n * sizeof(int32_t)) == 0) return {a, b};
    for (size_t i = 0; i < n; ++i)
        if (want[i] != mirror[i]) { if (a == n) a = i; b = i + 1; }
    return {a, b};
}

static void check(const int32_t* want, const int32_t* mirror, size_t n) {
    const auto got = changed_table_span(want, mirror, n);
    if (got != reference(want, mirror, n)) throw std::runtime_error("span mismatch");
    if (got.first < got.second) {
        Table copy(mirror, mirror + n);
        std::copy(want + got.first, want + got.second, copy.begin() + got.first);
        if (!std::equal(copy.begin(), copy.end(), want)) throw std::runtime_error("mirror mismatch");
    }
}

int main(int argc, char**) {
    std::mt19937 rng(5060);
    size_t checks = 1;
    check(nullptr, nullptr, 0);
    for (size_t n : {1, 2, 7, 15, 16, 17, 31, 32, 33, 63, 64, 65, 255, 256, 257, 10240, 10241}) {
        Table x(n + 3), y(n + 3);
        for (auto& v : x) v = static_cast<int32_t>(rng());
        y = x;
        check(x.data()+1, y.data()+1, n); ++checks;
        for (size_t i = 0; i < n; ++i) {
            y[i+1] ^= 1;
            check(x.data()+1, y.data()+1, n); ++checks;
            y[i+1] ^= 1;
        }
        for (int trial = 0; trial < 400; ++trial) {
            y = x;
            const size_t a = rng() % n, b = rng() % n;
            const size_t lo = std::min(a,b), hi = std::max(a,b);
            for (size_t i = lo; i <= hi; ++i)
                if (trial % 4 == 0 || rng() % 7 == 0) y[i+1] ^= 1;
            check(x.data()+1, y.data()+1, n); ++checks;
        }
        std::fill(y.begin(), y.end(), std::numeric_limits<int32_t>::min());
        check(x.data()+1, y.data()+1, n); ++checks;
    }
    std::printf("%zu span/mirror comparisons passed\n", checks);
    if (argc > 1) return 0;
    constexpr size_t n = 10240, cases = 32, reps = 2048;
    Table base(n);
    for (auto& v : base) v = static_cast<int32_t>(rng());
    std::vector<Table> all(cases, base);
    volatile size_t sink = 0;
    for (int scenario = 0; scenario < 5; ++scenario) {
        for (auto& v : all) {
            v = base;
            if (scenario == 0) continue;
            if (scenario == 1) v[n/2] ^= 1;
            if (scenario == 2) for (size_t i = n/2-200; i < n/2+200; ++i) v[i] ^= 1;
            if (scenario == 3) for (size_t i = 0; i < 400; ++i) v[rng()%n] ^= 1;
            if (scenario == 4) for (auto& e : v) e ^= 1;
        }
        std::array<std::vector<double>,2> samples;
        for (int rep = 0; rep < 9; ++rep) for (int turn = 0; turn < 2; ++turn) {
            const int which = (rep + turn) % 2;
            Fn fn = which ? changed_table_span : reference;
            const auto start = std::chrono::steady_clock::now();
            size_t total = 0;
            for (size_t i = 0; i < reps; ++i) {
                auto [a,b] = fn(all[i%cases].data(), base.data(), n);
                total += a + b;
            }
            const auto end = std::chrono::steady_clock::now(); sink = total;
            samples[which].push_back(std::chrono::duration<double,std::nano>(end-start).count()/reps);
        }
        for (auto& s : samples) std::sort(s.begin(),s.end());
        std::printf("scenario=%d stock_ns=%.2f candidate_ns=%.2f ratio=%.3f\n", scenario, samples[0][4], samples[1][4], samples[1][4]/samples[0][4]);
    }
    return sink == std::numeric_limits<size_t>::max();
}
