#include "prefetch_native.hpp"
#include <chrono>
#include <iostream>
#include <random>
#include <vector>
#include <numeric>
#include <iomanip>
using namespace maxpref;
struct Case { Model m; Route r; Mask resident; uint16_t threshold; size_t budget; };
volatile uint64_t sink=0;
using Fn=Result(*)(const Model&,const Route&,const Mask&,size_t,uint16_t);
// Avoid compiler hoisting; rotate inputs, consume every output.
#if defined(_MSC_VER)
#define NOINLINE __declspec(noinline)
#else
#define NOINLINE __attribute__((noinline))
#endif
NOINLINE Result scan(const Model& m,const Route& r,const Mask& z,size_t b,uint16_t t){return select_scan(m,r,z,b,t);}
NOINLINE Result merge(const Model& m,const Route& r,const Mask& z,size_t b,uint16_t t){return select_merge(m,r,z,b,t);}
double bench(Fn fn,const std::vector<Case>& cases){
    uint64_t v=0;auto t0=std::chrono::steady_clock::now();
    for(int rep=0;rep<128;++rep)for(auto& c:cases){auto r=fn(c.m,c.r,c.resident,c.budget,c.threshold);v+=r.n;for(size_t i=0;i<r.n;++i)v+=r.ids[i];}
    auto t1=std::chrono::steady_clock::now();sink=v;
    return std::chrono::duration<double,std::nano>(t1-t0).count()/(128*cases.size());
}
int main(){
    std::mt19937 rng(59);std::vector<Case> cases(1024);size_t ncheck=0;
    for(auto& c:cases){
        std::iota(c.m.order.begin(),c.m.order.end(),0);
        for(size_t e=0;e<E;++e){c.m.present[e]=rng()%65536;c.m.absent[e]=rng()%65536;c.resident[e]=(rng()%4==0);}
        std::sort(c.m.order.begin(),c.m.order.end(),[&](uint16_t a,uint16_t b){return better({c.m.absent[a],a},{c.m.absent[b],b});});
        Route r{};std::array<uint16_t,E> ids{};std::iota(ids.begin(),ids.end(),0);std::shuffle(ids.begin(),ids.end(),rng);std::copy_n(ids.begin(),K,r.begin());c.r=r;
        c.budget=1+rng()%8;c.threshold=rng()%65536;
        for(size_t b=0;b<=8;++b)for(uint16_t t:{uint16_t(0),uint16_t(32767),uint16_t(65535),c.threshold}){
            auto a=scan(c.m,c.r,c.resident,b,t), z=merge(c.m,c.r,c.resident,b,t);
            if(a.n!=z.n || a.ids!=z.ids){std::cerr<<"mismatch\n";return 1;}++ncheck;
        }
    }
    std::vector<double>a,b;
    for(int i=0;i<12;++i){if(i%2==0){a.push_back(bench(scan,cases));b.push_back(bench(merge,cases));}else{b.push_back(bench(merge,cases));a.push_back(bench(scan,cases));}}
    auto med=[](std::vector<double> x){std::sort(x.begin(),x.end());return (x[5]+x[6])/2;};
    std::cout<<std::setprecision(10)<<"{\"pass\":true,\"comparisons\":"<<ncheck<<",\"scan_ns\":"<<med(a)<<",\"merge_ns\":"<<med(b)<<",\"scan_samples\":[";
    for(size_t i=0;i<a.size();++i)std::cout<<(i?",":"")<<a[i];std::cout<<"],\"merge_samples\":[";for(size_t i=0;i<b.size();++i)std::cout<<(i?",":"")<<b[i];std::cout<<"]}\n";
}
