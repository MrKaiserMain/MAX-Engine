#pragma once
// MAX 6.0 standalone policy primitive. Does not issue DMA or change Basalt.
// Caller must provide actual current idle slack, aligned allocation size, safe
// separate staging, residency and serialized completion/cancellation accounting.
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
namespace maxbyte {
using U=std::uint64_t;
constexpr unsigned MAX=8;
struct Candidate { unsigned id, probability; U bytes, stage, ns; };
struct Limits { U credit,stage,idle; unsigned slots; };
struct Result { unsigned mask=0; U value=0,bytes=0,stage=0,ns=0; bool valid=true; };
inline bool validate(const Candidate* c,unsigned n,Limits l) {
    if(n>MAX || l.slots>MAX || (n && !c))return false;
    for(unsigned i=0;i<n;++i){
        const auto& a=c[i];
        if(a.id>=512 || a.probability>65535 || !a.bytes || a.bytes>64ull*1024*1024 || a.stage<a.bytes || a.stage>128ull*1024*1024 || !a.ns || a.ns>2000000000ull)return false;
        for(unsigned j=0;j<i;++j)if(a.id==c[j].id)return false;
    }return true;
}
inline bool better(const Result& a,const Result& b) {
    if(a.value!=b.value)return a.value>b.value;
    if(a.bytes!=b.bytes)return a.bytes<b.bytes;
    if(a.ns!=b.ns)return a.ns<b.ns;
    return a.mask<b.mask;
}
inline bool append(Result& r,const Candidate& a,unsigned i,Limits l) {
    // Inputs bounded by validation. Aggregates cannot overflow for <=8 items.
    if(r.bytes+a.bytes>l.credit || r.stage+a.stage>l.stage || r.ns+a.ns>l.idle)return false;
    r.mask|=1u<<i;r.bytes+=a.bytes;r.stage+=a.stage;r.ns+=a.ns;r.value+=U(a.probability)*a.ns;return true;
}
inline void dfs(const Candidate* c,unsigned n,Limits l,unsigned start,unsigned depth,Result r,Result& best){
    if(better(r,best))best=r;
    if(depth==l.slots)return;
    for(unsigned i=start;i<n;++i){auto next=r;if(append(next,c[i],i,l))dfs(c,n,l,i+1,depth+1,next,best);}
}
inline Result choose(const Candidate* c,unsigned n,Limits l) {
    Result best{};if(!validate(c,n,l)){best.valid=false;return best;}
    if(!l.slots || !n)return best;
    if(l.slots<=2){ // usual hot path: up to 36 combinations, no recursive call
        for(unsigned i=0;i<n;++i){Result a{};if(!append(a,c[i],i,l))continue;
            if(better(a,best))best=a;
            if(l.slots==2)for(unsigned j=i+1;j<n;++j){auto b=a;if(append(b,c[j],j,l)&&better(b,best))best=b;}
        }
    } else dfs(c,n,l,0,0,Result{},best);
    return best;
}
// Simple, single-owner credit ledger. All speculative bytes are reserved
// before issue. On cancellation after submission, charge them as wasted.
// No promise about GPU buffer lifetime: that belongs to the engine.
class Ledger {
    U baseline_=0,waste_=0,pending_=0;
public:
    U baseline()const{return baseline_;} U wasted()const{return waste_;} U pending()const{return pending_;}
    U credit()const { U cap=baseline_/20;return waste_>cap || pending_>cap-waste_?0:cap-waste_-pending_; }
    bool observe_demand(U b){if(b>std::numeric_limits<U>::max()-baseline_)return false;baseline_+=b;return true;}
    bool reserve(U b){if(!b || b>credit())return false;pending_+=b;return true;}
    bool settle(U submitted,U useful){if(!submitted||submitted>pending_||useful>submitted)return false;pending_-=submitted;waste_+=submitted-useful;return true;}
};
}
