#include "route_groups.hpp"
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <random>
#include <stdexcept>
#include <vector>

namespace {
constexpr int cap = 2560;
using basalt::core::dispatch_detail::RouteGroups;
using Ids = std::vector<int32_t>;

struct Reference {
    int64_t distinct[cap], first[cap];
    int size = 0;
    void build(const int32_t* ids, int n) {
        size = 0;
        for (int64_t i = 0; i < n; ++i) {
            first[i] = i;
            for (int64_t j = 0; j < i; ++j)
                if (ids[j] == ids[i]) { first[i] = first[j]; break; }
            if (first[i] == i) distinct[size++] = i;
        }
    }
};

void check(const Ids& ids, RouteGroups<cap>& g) {
    const int n = static_cast<int>(ids.size());
    Reference old;
    old.build(ids.data(), n);
    g.build(ids.data(), n);
    if (g.size != old.size) throw std::runtime_error("group count");
    int visited = 0;
    for (int q = 0; q < old.size; ++q) {
        const int head = old.distinct[q];
        if (g.distinct[q] != head) throw std::runtime_error("group order");
        auto row = g.begin(q);
        int count = 0;
        for (int j = head; j < n; ++j) {
            if (old.first[j] != head) continue;
            if (row == g.end(q) || *row != j) throw std::runtime_error("row order");
            ++row;
            ++count;
        }
        if (row != g.end(q) || count != g.count(q)) throw std::runtime_error("row count");
        visited += count;
    }
    if (visited != n) throw std::runtime_error("coverage");
}

// Emulate the old host planner's build/count/classify/VRAM group traversals.
// This measures grouping overhead only, not GPU work or inference latency.
uint64_t stock(const int32_t* ids, int n) {
    Reference old;
    old.build(ids, n);
    uint64_t acc = 0;
    for (int q = 0; q < old.size; ++q) {
        const int head = old.distinct[q];
        int count = 0;
        for (int i = head; i < n; ++i) count += old.first[i] == head;
        acc += count;
        for (int i = head; i < n; ++i) if (old.first[i] == head) acc += static_cast<uint64_t>(i + 1) * (q + 1);
        for (int i = head; i < n; ++i) if (old.first[i] == head) acc += static_cast<uint64_t>(i + 1);
    }
    return acc;
}
uint64_t candidate(const int32_t* ids, int n) {
    RouteGroups<cap> g;
    g.build(ids, n);
    uint64_t acc = 0;
    for (int q = 0; q < g.size; ++q) {
        acc += g.count(q);
        for (auto r = g.begin(q); r != g.end(q); ++r) acc += static_cast<uint64_t>(*r + 1) * (q + 1);
        for (auto r = g.begin(q); r != g.end(q); ++r) acc += static_cast<uint64_t>(*r + 1);
    }
    return acc;
}
}

int main(int argc, char**) {
    std::mt19937 rng(5060);
    RouteGroups<cap> groups;
    int checks = 0;
    for (int n : {0, 1, 2, 8, 16, 17, 24, 32, 64, 128, 256, 512, 1024, 2560}) {
        for (int scenario = 0; scenario < 7; ++scenario) {
            for (int trial = 0; trial < 30; ++trial) {
                Ids ids(n);
                for (int i = 0; i < n; ++i) {
                    switch (scenario) {
                        case 0: ids[i] = 0; break;
                        case 1: ids[i] = i; break;
                        case 2: ids[i] = static_cast<int32_t>(rng() % 256); break;
                        case 3: ids[i] = static_cast<int32_t>(rng() % 512); break;
                        case 4: ids[i] = static_cast<int32_t>(rng() % 8); break;
                        case 5: ids[i] = static_cast<int32_t>(rng() % 520) - 4; break;
                        default: ids[i] = i % 2 ? std::numeric_limits<int32_t>::min() : std::numeric_limits<int32_t>::max(); break;
                    }
                }
                check(ids, groups);
                if (stock(ids.data(), n) != candidate(ids.data(), n)) throw std::runtime_error("checksum");
                ++checks;
            }
        }
    }
    std::printf("%d group/row parity cases passed\n", checks);
    if (argc > 1) return 0;
    using Fn = uint64_t(*)(const int32_t*, int);
    volatile uint64_t sink = 0;
    for (int pool : {256, 8, 1}) for (int n : {8, 16, 32, 64, 128, 256, 512, 1024, 2560}) {
        std::vector<Ids> all(64, Ids(n));
        for (auto& ids : all) for (auto& e : ids) e = static_cast<int32_t>(rng() % pool);
        const int reps = n <= 256 ? 4096 : 512;
        std::array<std::vector<double>, 2> samples;
        for (int rep = 0; rep < 7; ++rep) for (int turn = 0; turn < 2; ++turn) {
            const int arm = (rep + turn) % 2;
            Fn fn = arm ? candidate : stock;
            uint64_t sum = 0;
            const auto start = std::chrono::steady_clock::now();
            for (int i = 0; i < reps; ++i) sum += fn(all[i % all.size()].data(), n);
            const auto end = std::chrono::steady_clock::now();
            sink = sum;
            samples[arm].push_back(std::chrono::duration<double, std::nano>(end - start).count() / reps);
        }
        for (auto& a : samples) std::sort(a.begin(), a.end());
        std::printf("pool=%d entries=%d stock_ns=%.2f candidate_ns=%.2f speedup=%.3f\n", pool, n, samples[0][3], samples[1][3], samples[0][3]/samples[1][3]);
    }
    return sink == UINT64_MAX;
}
