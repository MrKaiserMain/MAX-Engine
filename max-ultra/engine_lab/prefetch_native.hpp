#pragma once
// Standalone research prototype; NOT a Basalt patch or scheduler.
#include <array>
#include <algorithm>
#include <cstdint>
#include <cstddef>
namespace maxpref {
constexpr size_t E=256,K=8;
using Scores=std::array<uint16_t,E>;
struct Model { Scores present{}, absent{}, order{}; };
struct Result { std::array<uint16_t,K> ids{}; size_t n=0; };
using Route=std::array<uint16_t,K>;
using Mask=std::array<uint8_t,E>;
struct Item { uint16_t score,id; };
inline bool better(Item a,Item b) {return a.score>b.score || (a.score==b.score && a.id<b.id);}
// All inputs validated by caller: unique ids in [0,256), order sorted by absent score/id,
// budget <=8. No allocation, no I/O, no look at future routes.
inline Result select_merge(const Model& m,const Route& prev,const Mask& resident,size_t budget,uint16_t threshold) {
    Result out; if(!budget)return out;
    std::array<Item,K> p{}; size_t pn=0; Mask seen{};
    for(auto e:prev){seen[e]=1;if(!resident[e] && m.present[e]>=threshold)p[pn++]={m.present[e],e};}
    for(size_t i=1;i<pn;++i){auto x=p[i];size_t j=i;while(j && better(x,p[j-1])){p[j]=p[j-1];--j;}p[j]=x;}
    size_t pi=0,ai=0;
    while(out.n<budget){
        while(ai<E && (seen[m.order[ai]] || resident[m.order[ai]]))++ai;
        bool aok=ai<E && m.absent[m.order[ai]]>=threshold;
        if(pi==pn && !aok)break;
        if(pi<pn && (!aok || better(p[pi],{m.absent[m.order[ai]],m.order[ai]})))out.ids[out.n++]=p[pi++].id;
        else out.ids[out.n++]=m.order[ai++];
    }
    return out;
}
inline Result select_scan(const Model& m,const Route& prev,const Mask& resident,size_t budget,uint16_t threshold){
    Result out; if(!budget)return out;
    Mask seen{}; for(auto e:prev)seen[e]=1;
    std::array<Item,K> top{};size_t n=0;
    for(uint16_t e=0;e<E;++e){
        if(resident[e])continue; Item x{seen[e]?m.present[e]:m.absent[e],e};
        if(x.score<threshold || (n==budget && !better(x,top[n-1])))continue;
        size_t j=std::min(n,budget-1);if(n<budget)++n;
        while(j && better(x,top[j-1])){top[j]=top[j-1];--j;}top[j]=x;
    }
    out.n=n;for(size_t i=0;i<n;++i)out.ids[i]=top[i].id;return out;
}
}
