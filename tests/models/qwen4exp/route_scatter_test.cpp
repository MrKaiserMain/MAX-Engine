#include "route_scatter.hpp"
#include <array>
#include <chrono>
#include <cstdio>
#include <numeric>
#include <random>
#include <stdexcept>

namespace {
using basalt::prefill::detail::scatter_routes;
using Vec = std::vector<int32_t>;
struct Input { Vec ids, offsets, counts; int64_t tokens, k; };

void reference(const int32_t* ids, int32_t* slots, int32_t* sources,
               const int32_t* offsets, const int32_t*, std::size_t experts, int64_t tokens, int64_t k) {
    Vec fill(offsets, offsets + experts);
    for (int64_t i = 0; i < tokens * k; ++i) {
        const int32_t p = fill[static_cast<std::size_t>(ids[i])]++;
        slots[i] = p;
        sources[p] = static_cast<int32_t>(i / k);
    }
}

Input fixture(int experts, int tokens, int k, int mode, std::mt19937& rng) {
    Input a{{}, Vec(static_cast<std::size_t>(experts)), Vec(static_cast<std::size_t>(experts)), tokens, k};
    auto& counts = a.counts;
    Vec order(a.offsets.size());
    for (int i = 0; i < tokens*k; ++i) {
        int32_t e = mode == 0 ? 0 : mode == 1 ? i%experts :
            static_cast<int32_t>(rng()%static_cast<unsigned>(mode == 2 ? std::min(experts,8) : experts));
        if (mode == 4) {
            const auto first = a.ids.begin() + (i-i%k);
            while (std::find(first,a.ids.end(),e)!=a.ids.end()) e=static_cast<int32_t>(rng()%static_cast<unsigned>(experts));
        }
        a.ids.push_back(e);
        ++counts[e];
    }
    std::iota(order.begin(), order.end(), 0);
    // Arbitrary placement order exercises CPU and peer blocks as well as GPU.
    std::shuffle(order.begin(), order.end(), rng);
    int32_t pos = 0;
    for (auto e : order) { a.offsets[e] = pos; pos += counts[e]; }
    return a;
}

void check(const Input& a) {
    const auto n = a.ids.size();
    Vec x(n+2,-17), y(n+2,-17), z(n+2,-17), w(n+2,-17);
    reference(a.ids.data(),x.data()+1,y.data()+1,a.offsets.data(),a.counts.data(),a.offsets.size(),a.tokens,a.k);
    scatter_routes(a.ids.data(),z.data()+1,w.data()+1,a.offsets.data(),a.counts.data(),a.offsets.size(),a.tokens,a.k);
    if (x != z || y != w || z.front()!=-17 || z.back()!=-17 || w.front()!=-17 || w.back()!=-17)
        throw std::runtime_error("scatter or sentinel mismatch");
    for (std::size_t i=0; i<n; ++i)
        if (z[i+1]<0 || static_cast<std::size_t>(z[i+1])>=n || w[z[i+1]+1]!=static_cast<int64_t>(i)/a.k)
            throw std::runtime_error("inverse mapping mismatch");
}
}

int main(int argc, char**) {
    std::mt19937 rng(5060);
    int cases=0;
    for (int experts : {1,8,64,256,512,513,1024})
        for (int tokens : {0,1,2,8,31,128,512,1024})
            for (int k : {1,2,3,4,8,16,32})
                for (int mode=0;mode<(experts>=k?5:4);++mode)
                    for (int trial=0;trial<3;++trial) {
                        check(fixture(experts,tokens,k,mode,rng)); ++cases;
                    }
    std::printf("%d exact scatter parity cases passed\n", cases);
    if (argc>1) return 0;
    using Fn=void(*)(const int32_t*,int32_t*,int32_t*,const int32_t*,const int32_t*,std::size_t,int64_t,int64_t);
    volatile uint64_t sink=0;
    for (int mode : {0,2,3,4}) for (int tokens : {1,8,32,128,512,1024}) {
        std::vector<Input> inputs;
        for(int i=0;i<32;++i) inputs.push_back(fixture(256,tokens,8,mode,rng));
        Vec slots(static_cast<std::size_t>(tokens*8)), sources(slots.size());
        std::array<std::vector<double>,2> samples;
        const int reps=tokens<=128?4096:1024;
        for(int round=0;round<7;++round) for(int turn=0;turn<2;++turn) {
            int arm=(round+turn)%2; Fn fn=arm?scatter_routes:reference;
            uint64_t sum=0; const auto begin=std::chrono::steady_clock::now();
            for(int i=0;i<reps;++i) {
                const auto& a=inputs[static_cast<std::size_t>(i)%inputs.size()];
                fn(a.ids.data(),slots.data(),sources.data(),a.offsets.data(),a.counts.data(),a.offsets.size(),a.tokens,a.k);
                sum+=static_cast<uint64_t>(slots[static_cast<std::size_t>(i)%slots.size()]);
                sum+=static_cast<uint64_t>(sources[static_cast<std::size_t>(i)%sources.size()]);
            }
            const auto end=std::chrono::steady_clock::now(); sink=sum;
            samples[arm].push_back(std::chrono::duration<double,std::nano>(end-begin).count()/reps);
        }
        for(auto& v:samples) std::sort(v.begin(),v.end());
        std::printf("mode=%d tokens=%d stock_ns=%.2f new_ns=%.2f speedup=%.3f\n",mode,tokens,samples[0][3],samples[1][3],samples[0][3]/samples[1][3]);
    }
    return sink==UINT64_MAX;
}
