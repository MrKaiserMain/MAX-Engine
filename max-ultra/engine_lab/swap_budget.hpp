#pragma once
// Opt-in experiment: keep an ordered prefix of already legal swaps. The upper
// bound counts the two payloads, not actual PCIe traffic, padding, or other DMA.
#include <cstddef>
#include <cstdint>
namespace maxswap {
using U=std::uint64_t;
inline U parse_mib(const char* s){if(!s||!*s)return 0;U n=0;for(;*s;++s){if(*s<'0'||*s>'9')return 0;n=n*10+unsigned(*s-'0');if(n>1024)return 0;}return n*1024*1024;}
struct Result {std::size_t keep=0;U upper_bytes=0;};
template<class Swaps,class Size> Result limit(const Swaps& swaps,U cap,Size size){
    if(!cap)return {swaps.size(),0};
    Result r{};
    for(const auto& s:swaps){const auto in=size(s.layer,s.in),out=size(s.lout,s.out);
        if(!in||!out||in>cap-r.upper_bytes||out>cap-r.upper_bytes-in)break;
        r.upper_bytes+=in+out;++r.keep;
    }return r;
}
}
