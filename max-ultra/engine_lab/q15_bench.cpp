// Basalt v0.11.0 STQ activation preparation (MIT, see LICENSE.basalt).
// Reference: src/kernels/cpu/stq_pair_avx2.cpp, prep_block_q(_split).
// Native microbenchmark only; no trellis multiplication or GPU.
#include <immintrin.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <random>
#include <vector>
#ifdef _MSC_VER
#define NOINLINE __declspec(noinline)
#else
#define NOINLINE __attribute__((noinline))
#endif
struct Act {alignas(64) int16_t qi[128*32];};
// 128 q15 inputs per block. Output layout matches the real Basalt functions.
template<int NT> inline void baseline(const Act* const* a,int b,__m256i (&qa)[8][NT],__m256i (&qb)[8][NT]) {
    for (int k = 0; k < 8; ++k) {
        const int base_i = 16 * (8 * b + k);
        for (int t = 0; t < NT; ++t) {
            const __m256i q15 = _mm256_loadu_si256((const __m256i*) (a[t]->qi + base_i));
            const __m128i lo = _mm256_castsi256_si128(q15);
            const __m128i hi = _mm256_extracti128_si256(q15, 1);
            qa[k][t] = _mm256_broadcastsi128_si256(_mm_unpacklo_epi64(lo, hi));
            qb[k][t] = _mm256_broadcastsi128_si256(_mm_unpackhi_epi64(lo, hi));
        }
    }
}
template<int NT> inline void candidate(const Act* const* a,int b,__m256i (&qa)[8][NT],__m256i (&qb)[8][NT]) {
    for(int k=0;k<8;++k){const int base_i=16*(8*b+k);for(int t=0;t<NT;++t){
        const __m256i q15=_mm256_loadu_si256((const __m256i*)(a[t]->qi+base_i));
        qa[k][t]=_mm256_permute4x64_epi64(q15,0x88);
        qb[k][t]=_mm256_permute4x64_epi64(q15,0xDD);
    }}
}
template<int NT> inline void baseline_split(const Act* const* a,int b,__m256i (&qa0)[8][NT],__m256i (&qa1)[8][NT],__m256i (&qb0)[8][NT],__m256i (&qb1)[8][NT]) {
    for (int k = 0; k < 8; ++k) {
        const int base_i = 16 * (8 * b + k);
        for (int t = 0; t < NT; ++t) {
            const __m256i q15 = _mm256_loadu_si256((const __m256i*) (a[t]->qi + base_i));
            const __m128i lo = _mm256_castsi256_si128(q15);
            const __m128i hi = _mm256_extracti128_si256(q15, 1);
            const __m256i qa = _mm256_broadcastsi128_si256(_mm_unpacklo_epi64(lo, hi));
            const __m256i qb = _mm256_broadcastsi128_si256(_mm_unpackhi_epi64(lo, hi));
            qa0[k][t] = _mm256_shufflelo_epi16(_mm256_shufflehi_epi16(qa, 0xA0), 0xA0);
            qa1[k][t] = _mm256_shufflelo_epi16(_mm256_shufflehi_epi16(qa, 0xF5), 0xF5);
            qb0[k][t] = _mm256_shufflelo_epi16(_mm256_shufflehi_epi16(qb, 0xA0), 0xA0);
            qb1[k][t] = _mm256_shufflelo_epi16(_mm256_shufflehi_epi16(qb, 0xF5), 0xF5);
        }
    }
}
template<int NT> inline void candidate_split(const Act* const* a,int b,__m256i (&qa0)[8][NT],__m256i (&qa1)[8][NT],__m256i (&qb0)[8][NT],__m256i (&qb1)[8][NT]) {
    const __m256i even = _mm256_setr_epi8(0,1,0,1,4,5,4,5,8,9,8,9,12,13,12,13,0,1,0,1,4,5,4,5,8,9,8,9,12,13,12,13);
    const __m256i odd = _mm256_setr_epi8(2,3,2,3,6,7,6,7,10,11,10,11,14,15,14,15,2,3,2,3,6,7,6,7,10,11,10,11,14,15,14,15);
    for(int k=0;k<8;++k){const int base_i=16*(8*b+k);for(int t=0;t<NT;++t){
        const __m256i q15=_mm256_loadu_si256((const __m256i*)(a[t]->qi+base_i));
        const __m256i qa=_mm256_permute4x64_epi64(q15,0x88),qb=_mm256_permute4x64_epi64(q15,0xDD);
        qa0[k][t]=_mm256_shuffle_epi8(qa,even);qa1[k][t]=_mm256_shuffle_epi8(qa,odd);
        qb0[k][t]=_mm256_shuffle_epi8(qb,even);qb1[k][t]=_mm256_shuffle_epi8(qb,odd);
    }}
}
template<int NT,int K> struct alignas(32) Output {__m256i x[K][8][NT];};
template<int NT,bool Split,bool Candidate> NOINLINE void run(const Act* const* a,int b, Output<NT,Split?4:2>& o){
    if constexpr(Split){if constexpr(Candidate)candidate_split<NT>(a,b,o.x[0],o.x[1],o.x[2],o.x[3]);else baseline_split<NT>(a,b,o.x[0],o.x[1],o.x[2],o.x[3]);}
    else{if constexpr(Candidate)candidate<NT>(a,b,o.x[0],o.x[1]);else baseline<NT>(a,b,o.x[0],o.x[1]);}
}
static volatile int sink=0;
static double median(std::vector<double> x){std::sort(x.begin(),x.end());return x.size()%2?x[x.size()/2]:(x[x.size()/2-1]+x[x.size()/2])*0.5;}
template<int NT,bool Split> bool check(const std::array<Act,8>& data,bool& comma) {
    const Act* a[NT];for(int t=0;t<NT;++t)a[t]=&data[t];
    Output<NT,Split?4:2> A{},B{};
    int bad=0,oracle_bad=0;
    for(int b=0;b<32;++b){run<NT,Split,false>(a,b,A);run<NT,Split,true>(a,b,B);bad+=std::memcmp(&A,&B,sizeof(A))!=0;
      for(int bank=0;bank<(Split?4:2);++bank)for(int k=0;k<8;++k)for(int t=0;t<NT;++t){int16_t lanes[16];std::memcpy(lanes,&B.x[bank][k][t],32);
        const int half=Split?bank/2:bank;const int parity=bank%2;
        for(int i=0;i<16;++i){int u=i%8;if constexpr(Split)u=(u/2)*2+parity;const int input=(u<4?u+half*4:u+4+half*4);oracle_bad+=lanes[i]!=a[t]->qi[128*b+16*k+input];}
      }
    }
    using F=void(*)(const Act* const*,int,Output<NT,Split?4:2>&);
    F fns[]={run<NT,Split,false>,run<NT,Split,true>};std::vector<double>times[2];
    constexpr int n=65536;
    for(int round=0;round<12;++round)for(int z=0;z<2;++z){int k=(z+round)%2;auto t0=std::chrono::steady_clock::now();for(int rep=0;rep<n;++rep){fns[k](a,rep%32,B);sink=_mm256_extract_epi32(B.x[0][rep%8][rep%NT],0);}auto t1=std::chrono::steady_clock::now();times[k].push_back(std::chrono::duration<double,std::nano>(t1-t0).count()/n);}
    if(comma)std::cout<<",";comma=true;
    std::cout<<"{\"nt\":"<<NT<<",\"split\":"<<(Split?"true":"false")<<",\"checked_blocks\":32,\"bytes_compared\":"<<32*sizeof(A)<<",\"mismatches\":"<<bad<<",\"oracle_mismatches\":"<<oracle_bad<<",\"baseline_ns\":"<<median(times[0])<<",\"candidate_ns\":"<<median(times[1])<<",\"baseline_samples\":[";
    for(int k=0;k<12;++k)std::cout<<(k?",":"")<<times[0][k];std::cout<<"],\"candidate_samples\":[";for(int k=0;k<12;++k)std::cout<<(k?",":"")<<times[1][k];std::cout<<"]}";
    return bad==0 && oracle_bad==0;
}
template<int NT> bool both(const std::array<Act,8>&data,bool&comma){bool a=check<NT,false>(data,comma);bool b=check<NT,true>(data,comma);return a&&b;}
int main(){std::mt19937 rng(57);std::uniform_int_distribution<int>d(-32768,32767);std::array<Act,8> data;for(auto&a:data)for(auto&v:a.qi)v=(int16_t)d(rng);for(auto&a:data)for(int i=0;i<128;++i)a.qi[i]=(int16_t)(i%3==0?-32768:i%3==1?32767:0);
    bool comma=false,ok=true;std::cout<<"{\"benchmarks\":[";
    ok&=both<1>(data,comma);ok&=both<2>(data,comma);ok&=both<3>(data,comma);ok&=both<4>(data,comma);ok&=both<5>(data,comma);ok&=both<6>(data,comma);ok&=both<7>(data,comma);ok&=both<8>(data,comma);
    std::cout<<"],\"pass\":"<<(ok?"true":"false")<<"}\n";return ok?0:1;
}
