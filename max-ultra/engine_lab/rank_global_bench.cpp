// Actual upstream header vs exact patch; synthetic routing/usage, no GPU.
#include "reference.hpp"
#include "candidate.hpp"
#include <chrono>
#include <iostream>
#include <random>
#include <cstdlib>
#include <cmath>
#include <numeric>
#include <iomanip>
namespace ref=basalt::models::qwen4exp::serve;
namespace opt=max_candidate::models::qwen4exp::serve;
using Clock=std::chrono::steady_clock;
struct Fixture {
    int layers,experts;
    std::vector<float> usage;
    std::vector<int32_t> res,profile,peer;
    std::vector<uint8_t> protected_;
    Fixture(int l,int e,std::mt19937& rng,int mode,int mask):layers(l),experts(e),usage(l*e),res(l*e),profile(l*e),peer(mask&1?l*e:0),protected_(mask&2?l*e:0){
        for(int i=0;i<l*e;++i){bool resident=rng()%4==0;res[i]=resident?i:-1;profile[i]=i%e;
            // Mode 0: settled; 1: some unsettled layers; 2: all unsettled; 3: ties and exact margins.
            bool stable=mode==0||(mode==1&&(i/e)%4!=0);
            usage[i]=mode==4?(resident?0.25f:1.25f):mode==5?(resident?0.25f:0.75f):stable?(resident?12.f+float(rng()%80)/10.f:2.f+float(rng()%80)/10.f):mode==3?float(rng()%9)/2.f:float(rng()%400)/10.f;
            if(!peer.empty())peer[i]=!resident&&rng()%8==0?i:-1;
            if(!protected_.empty())protected_[i]=rng()%13==0;
        }
    }
    ref::SwapRankInput a()const{return {layers,experts,usage,res,profile,peer,protected_};}
    opt::SwapRankInput b()const{return {layers,experts,usage,res,profile,peer,protected_};}
};
static void eq(bool a,bool b,const std::vector<ref::Swap>& x,const std::vector<opt::Swap>& y){
    if(a!=b||x.size()!=y.size())std::exit(2);
    for(size_t i=0;i<x.size();++i){auto u=x[i];auto v=y[i];if(u.gain!=v.gain||u.layer!=v.layer||u.in!=v.in||u.out!=v.out||u.lout!=v.lout)std::exit(3);}
}
int main(){
    std::mt19937 rng(5060);ref::SwapRanker a;opt::SwapRanker b;std::vector<ref::Swap>x;std::vector<opt::Swap>y;
    unsigned checks=0;
    for(unsigned i=0;i<2400;++i){Fixture f(i%2?40:1+rng()%8,i%3?256:1+rng()%48,rng,i%6,(i/6)%4);size_t cap=rng()%129,sat=rng()%200;float promote=float(rng()%12);
        bool s=a.by_layer(f.a(),promote,cap,sat,x);bool t=b.by_layer(f.b(),promote,cap,sat,y);eq(s,t,x,y);++checks;
        s=a.across(f.a(),std::min<size_t>(cap,32),cap,sat,x);t=b.across(f.b(),std::min<size_t>(cap,32),cap,sat,y);eq(s,t,x,y);++checks;
    }
    // Exact boundary and equal gains: keep the original sorting code on equality.
    for(float cold:{0.f,0.5f,2.f,8.f})for(float delta:{-0.01f,0.f,0.01f}){Fixture f(4,256,rng,0,0);for(size_t i=0;i<f.usage.size();++i){f.res[i]=i%2?int32_t(i):-1;f.usage[i]=i%2?cold:cold+1.5f+delta;}for(size_t cap:{0u,1u,32u,2048u}){bool s=a.by_layer(f.a(),0,cap,16,x);bool t=b.by_layer(f.b(),0,cap,16,y);eq(s,t,x,y);++checks;}}
    // Exhaustive small finite domains including once-fill, ties, exact margins, empty tiers,
    // protected entries, zero cap/saturation and peer promotions.
    const float domain[]={0.f,0.25f,0.5f,1.f,1.25f,1.5f,2.f,4.f};
    for(int bits=0;bits<8;++bits)for(int u=0;u<512;++u){Fixture f(1,3,rng,0,0);
        int n=u;for(int e=0;e<3;++e){f.res[e]=bits&(1<<e)?e:-1;f.usage[e]=domain[n%8];n/=8;}
        for(size_t cap=0;cap<4;++cap)for(size_t base=0;base<=cap;++base)for(size_t sat=0;sat<4;++sat){
            bool s=a.across(f.a(),base,cap,sat,x);bool t=b.across(f.b(),base,cap,sat,y);eq(s,t,x,y);++checks;
        }
    }
    std::cout<<std::setprecision(9)<<"{\"pass\":true,\"comparisons\":"<<checks<<",\"rows\":[";
    uint64_t checksum=0;bool first=true;
    for(int mode=0;mode<8;++mode){std::vector<Fixture> f;for(int j=0;j<16;++j)f.emplace_back(40,256,rng,mode==6?(j%2?2:0):mode==7?(j<8?0:2):mode,0);std::vector<double> ta,tb;
        auto run=[&](bool candidate){auto start=Clock::now();for(unsigned j=0;j<192;++j){auto& q=f[j%f.size()];if(candidate){auto z=b.across(q.b(),32,96,96,y);checksum+=y.size()+unsigned(z);}else{auto z=a.across(q.a(),32,96,96,x);checksum+=x.size()+unsigned(z);}}return std::chrono::duration<double,std::micro>(Clock::now()-start).count()/192;};
        run(false);run(true);for(int j=0;j<8;++j){if(j%2){tb.push_back(run(true));ta.push_back(run(false));}else{ta.push_back(run(false));tb.push_back(run(true));}}
        if(!first){std::cout<<',';}first=false;std::cout<<"{\"mode\":"<<mode<<",\"reference_us\":[";for(int j=0;j<8;++j)std::cout<<(j?",":"")<<ta[j];std::cout<<"],\"candidate_us\":[";for(int j=0;j<8;++j)std::cout<<(j?",":"")<<tb[j];std::cout<<"]}";
    }
    std::cout<<"],\"checksum\":"<<checksum<<"}\n";
}
