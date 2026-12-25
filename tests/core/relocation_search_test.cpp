#include "relocation_search.hpp"
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <random>
#include <stdexcept>

namespace {
struct Slot { uint64_t cap; int owner; uint64_t bytes; };
using Slots = std::vector<Slot>;
struct Result {
    int sink = -1;
    std::vector<int> parent;
    std::vector<std::size_t> queue;
};

// The original scalar BFS in ExpertTier::place_with_reloc.
int reference(const Slots& slots, uint64_t need, Result& r) {
    const auto n = slots.size();
    for (std::size_t i = 0; i < n; ++i) {
        if (slots[i].owner >= 0 && slots[i].cap >= need) {
            r.parent[i] = -1;
            r.queue.push_back(i);
        }
    }
    for (std::size_t head = 0; head < r.queue.size(); ++head) {
        const auto u = r.queue[head];
        for (std::size_t v = 0; v < n; ++v) {
            if (r.parent[v] != -2 || slots[v].cap < slots[u].bytes) continue;
            r.parent[v] = static_cast<int>(u);
            if (slots[v].owner < 0) return static_cast<int>(v);
            r.queue.push_back(v);
        }
    }
    return -1;
}

int candidate(const Slots& slots, uint64_t need, Result& r) {
    return basalt::core::tier_detail::relocation_sink(slots.size(), need, r.parent, r.queue,
        [&](std::size_t i) { return slots[i].cap; },
        [&](std::size_t i) { return slots[i].owner; },
        [&](int e) { return slots[static_cast<std::size_t>(e)].bytes; });
}

void reset(Result& r, std::size_t n) {
    r.parent.assign(n, -2);
    r.queue.clear();
    r.queue.reserve(n);
}

void check(const Slots& slots, uint64_t need) {
    Result a, b;
    reset(a, slots.size()); reset(b, slots.size());
    a.sink = reference(slots, need, a);
    b.sink = candidate(slots, need, b);
    if (a.sink != b.sink || a.parent != b.parent || a.queue != b.queue)
        throw std::runtime_error("BFS parity failure");
    if (b.sink >= 0) {
        auto state = slots;
        int cur = b.sink;
        std::size_t steps = 0;
        if (state[static_cast<std::size_t>(cur)].owner >= 0) throw std::runtime_error("occupied sink");
        while (b.parent[static_cast<std::size_t>(cur)] >= 0) {
            const int prev = b.parent[static_cast<std::size_t>(cur)];
            auto& dst = state[static_cast<std::size_t>(cur)];
            auto& src = state[static_cast<std::size_t>(prev)];
            if (dst.owner >= 0 || src.owner < 0 || src.bytes > dst.cap || ++steps > slots.size())
                throw std::runtime_error("invalid relocation");
            dst.owner = src.owner; dst.bytes = src.bytes; src.owner = -1;
            cur = prev;
        }
        if (b.parent[static_cast<std::size_t>(cur)] != -1 || state[static_cast<std::size_t>(cur)].cap < need)
            throw std::runtime_error("invalid root");
    }
}

Slots make_slots(int n, int scenario, std::mt19937& rng) {
    Slots slots(static_cast<std::size_t>(n));
    for (auto& s : slots) s.cap = 1 + rng() % 16;
    std::sort(slots.begin(), slots.end(), [](const Slot& a, const Slot& b) { return a.cap < b.cap; });
    for (int i = 0; i < n; ++i) {
        auto& s = slots[static_cast<std::size_t>(i)];
        s.owner = i; s.bytes = 1 + rng() % s.cap;
        if (scenario == 0 && rng() % 4 == 0) s.owner = -1;
        if (scenario == 1) { s.cap = 1 + static_cast<uint64_t>(i); s.bytes = s.cap; }
        if (scenario == 2) { s.cap = 1 + static_cast<uint64_t>(i); s.bytes = s.cap > 1 ? s.cap - 1 : 1; }
        if (scenario == 3) { s.cap = 8; s.bytes = 8; }
        if (scenario == 4) { s.cap = 8; s.bytes = 1; }
        if (scenario == 5) { s.cap = 0; s.bytes = 0; }
    }
    if (n > 0 && scenario != 0 && scenario != 3) slots[0].owner = -1;
    return slots;
}
}

int main(int argc, char**) {
    std::mt19937 rng(5060);
    int checks = 0;
    for (int n : {0, 1, 2, 3, 8, 16, 32, 64, 128, 256, 512}) {
        for (int scenario = 0; scenario < 6; ++scenario) {
            for (int trial = 0; trial < 80; ++trial) {
                auto slots = make_slots(n, scenario, rng);
                const auto need = trial % 2 == 0 && n > 0 ? slots.back().cap : rng() % 18;
                check(slots, need); ++checks;
            }
        }
    }
    std::printf("%d exact sink, parent, queue and relocation checks passed\n", checks);
    if (argc > 1) return 0;
    using Fn = int(*)(const Slots&, uint64_t, Result&);
    volatile uint64_t sink = 0;
    for (int n : {32, 128, 256}) for (int scenario : {1, 2, 3, 4}) {
        auto slots = make_slots(n, scenario, rng);
        const auto need = slots.back().cap;
        std::array<std::vector<double>, 2> times;
        const int reps = 2048;
        for (int rep = 0; rep < 7; ++rep) for (int turn = 0; turn < 2; ++turn) {
            const int arm = (rep + turn) % 2;
            Fn fn = arm ? candidate : reference;
            Result r; reset(r, slots.size());
            uint64_t sum = 0;
            const auto start = std::chrono::steady_clock::now();
            for (int i = 0; i < reps; ++i) {
                reset(r, slots.size());
                sum += static_cast<uint64_t>(fn(slots, need, r) + 1) + r.queue.size();
            }
            const auto end = std::chrono::steady_clock::now(); sink = sum;
            times[arm].push_back(std::chrono::duration<double, std::nano>(end - start).count() / reps);
        }
        for (auto& t : times) std::sort(t.begin(), t.end());
        std::printf("slots=%d scenario=%d stock_ns=%.2f new_ns=%.2f speedup=%.3f\n", n, scenario,
                    times[0][3], times[1][3], times[0][3]/times[1][3]);
    }
    return sink == UINT64_MAX;
}
