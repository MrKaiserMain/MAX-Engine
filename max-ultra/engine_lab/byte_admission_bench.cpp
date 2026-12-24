#include "byte_admission.hpp"
#include <algorithm>
#include <chrono>
#include <iostream>
#include <random>
#include <vector>
using namespace maxbyte;
struct Input{std::array<Candidate,MAX> c;unsigned n;Limits l;};
Result reference(const Candidate* c,unsigned n,Limits l){
    Result best{};if(!validate(c,n,l)){best.valid=false;return best;}
    for(unsigned mask=1;mask<(1u<<n);++mask){Result r{};unsigned k=0;
        for(unsigned i=0;i<n;++i)if(mask&(1u<<i)){++k;r.bytes+=c[i].bytes;r.stage+=c[i].stage;r.ns+=c[i].ns;r.value+=U(c[i].probability)*c[i].ns;}
        r.mask=mask;if(k<=l.slots&&r.bytes<=l.credit&&r.stage<=l.stage&&r.ns<=l.idle&&better(r,best))best=r;
    }return best;
}
bool equal(Result a,Result b){return a.valid==b.valid&&a.mask==b.mask&&a.value==b.value&&a.bytes==b.bytes&&a.stage==b.stage&&a.ns==b.ns;}
volatile U sink=0;
template<class F> double run(const std::vector<Input>& v,F f){auto start=std::chrono::steady_clock::now();U sum=0;for(int rep=0;rep<16;++rep)for(const auto& x:v)sum+=f(x.c.data(),x.n,x.l).mask;sink=sum;auto end=std::chrono::steady_clock::now();return std::chrono::duration<double,std::nano>(end-start).count()/(16*v.size());}
int main(){
    std::mt19937 rng(600);std::vector<Input> hot;unsigned comparisons=0;
    for(unsigned i=0;i<20000;++i){Input x{};x.n=rng()%9;x.l={rng()%10000000u,rng()%10000000u,rng()%1000000u,unsigned(rng()%9u)};
        for(unsigned j=0;j<x.n;++j){U b=1+rng()%2000000u;x.c[j]={j,unsigned(rng()%65536u),b,((b+255)/256)*256,1+rng()%300000u};}
        if(!equal(reference(x.c.data(),x.n,x.l),choose(x.c.data(),x.n,x.l)))return 1;
        ++comparisons;if(i<4096){x.n=8;for(unsigned j=0;j<8;++j){U b=1+rng()%2000000u;x.c[j]={j,unsigned(rng()%65536u),b,((b+255)/256)*256,1+rng()%300000u};}x.l.slots=2;hot.push_back(x);}
    }
    for(auto& x:hot){if(!equal(reference(x.c.data(),x.n,x.l),choose(x.c.data(),x.n,x.l)))return 2;++comparisons;}
    Ledger l;unsigned ledger_checks=0;
    if(l.reserve(1)||l.settle(1,1)||!l.observe_demand(100)||!l.reserve(5)||l.reserve(1)||l.settle(5,6)||!l.settle(5,0)||l.credit()!=0)return 3;
    for(unsigned i=0;i<100000;++i){U b=rng()%2000000u;if(!l.observe_demand(b))return 4;U c=l.credit();U a=c?1+rng()%c:0;if(a){if(!l.reserve(a)||l.credit()+a!=c||!l.settle(a,rng()%(a+1)))return 5;}if(l.wasted()+l.pending()>l.baseline()/20)return 6;++ledger_checks;}
    Ledger over;if(!over.observe_demand(std::numeric_limits<U>::max())||over.observe_demand(1))return 7;
    Candidate bad{0,65536,1,1,1};if(choose(&bad,1,{1,1,1,1}).valid)return 8;
    auto med=[](std::vector<double> x){std::sort(x.begin(),x.end());return (x[5]+x[6])/2;};std::vector<double> a,b;
    for(int i=0;i<12;++i){if(i%2){b.push_back(run(hot,choose));a.push_back(run(hot,reference));}else{a.push_back(run(hot,reference));b.push_back(run(hot,choose));}}
    std::cout<<"{\"pass\":true,\"comparisons\":"<<comparisons<<",\"ledger_checks\":"<<ledger_checks<<",\"reference_ns\":"<<med(a)<<",\"optimized_ns\":"<<med(b)<<",\"reference_samples\":[";
    for(int i=0;i<12;++i)std::cout<<(i?",":"")<<a[i];std::cout<<"],\"optimized_samples\":[";for(int i=0;i<12;++i)std::cout<<(i?",":"")<<b[i];std::cout<<"]}\n";
}
