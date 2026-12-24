// Standalone experiment derived from Basalt v0.11.0 exl3_avx2.cpp (MIT).
// Original: https://github.com/jesdga95/basalt/blob/v0.11.0/src/kernels/cpu/exl3_avx2.cpp
// No model weights or GPU needed. Not a complete STQ kernel.
#include <immintrin.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <iomanip>
#include <limits>
#include <random>
#include <vector>
#ifdef _MSC_VER
#define NOINLINE __declspec(noinline)
#else
#define NOINLINE __attribute__((noinline))
#endif
static constexpr int kExl3Had = 128;
using Block = std::array<float,128>;

// The exact baseline butterfly arithmetic, with the original loop order.
inline void fwht_baseline(__m256 r[16]) {
    for (int i = 0; i < 16; ++i) {
        __m256 v = r[i], b;
        b = _mm256_permute_ps(v, 0xB1);
        v = _mm256_blend_ps(_mm256_add_ps(v, b), _mm256_sub_ps(b, v), 0xAA);
        b = _mm256_permute_ps(v, 0x4E);
        v = _mm256_blend_ps(_mm256_add_ps(v, b), _mm256_sub_ps(b, v), 0xCC);
        b = _mm256_permute2f128_ps(v, v, 1);
        r[i] = _mm256_blend_ps(_mm256_add_ps(v, b), _mm256_sub_ps(b, v), 0xF0);
    }
    for (int len = 1; len < 16; len <<= 1)
        for (int i = 0; i < 16; i += len << 1)
            for (int j = i; j < i + len; ++j) {
                const __m256 a = r[j], c = r[j + len];
                r[j] = _mm256_add_ps(a, c);
                r[j + len] = _mm256_sub_ps(a, c);
            }
    const __m256 scale = _mm256_set1_ps(1.0f / std::sqrt((float) kExl3Had));
    for (int i = 0; i < 16; ++i) r[i] = _mm256_mul_ps(r[i], scale);
}
// Experimental sign masks eliminate one arithmetic/select instruction per
// intra-vector butterfly. Finite-input equality is tested, not assumed.
inline void fwht_xor(__m256 r[16]) {
    const __m256 s1 = _mm256_castsi256_ps(_mm256_setr_epi32(0,INT32_MIN,0,INT32_MIN,0,INT32_MIN,0,INT32_MIN));
    const __m256 s2 = _mm256_castsi256_ps(_mm256_setr_epi32(0,0,INT32_MIN,INT32_MIN,0,0,INT32_MIN,INT32_MIN));
    const __m256 s4 = _mm256_castsi256_ps(_mm256_setr_epi32(0,0,0,0,INT32_MIN,INT32_MIN,INT32_MIN,INT32_MIN));
    for (int i=0;i<16;++i) {
        __m256 v=r[i];
        v=_mm256_add_ps(_mm256_permute_ps(v,0xB1),_mm256_xor_ps(v,s1));
        v=_mm256_add_ps(_mm256_permute_ps(v,0x4E),_mm256_xor_ps(v,s2));
        r[i]=_mm256_add_ps(_mm256_permute2f128_ps(v,v,1),_mm256_xor_ps(v,s4));
    }
    for (int len=1;len<16;len<<=1)
        for(int i=0;i<16;i+=len<<1)
            for(int j=i;j<i+len;++j){const __m256 a=r[j],c=r[j+len];r[j]=_mm256_add_ps(a,c);r[j+len]=_mm256_sub_ps(a,c);}
    const __m256 scale=_mm256_set1_ps(1.0f/std::sqrt((float)kExl3Had));
    for(int i=0;i<16;++i)r[i]=_mm256_mul_ps(r[i],scale);
}
// Another approach: compile-time unrolled cross-register butterfly stages;
// preserves the original arithmetic including operand order.
template<int Len> inline void cross(__m256 r[16]) {
    for(int i=0;i<16;i+=2*Len)
        for(int j=i;j<i+Len;++j){const __m256 a=r[j],c=r[j+Len];r[j]=_mm256_add_ps(a,c);r[j+Len]=_mm256_sub_ps(a,c);}
}
inline void fwht_unroll(__m256 r[16]) {
    for(int i=0;i<16;++i){__m256 v=r[i],b;
        b=_mm256_permute_ps(v,0xB1);v=_mm256_blend_ps(_mm256_add_ps(v,b),_mm256_sub_ps(b,v),0xAA);
        b=_mm256_permute_ps(v,0x4E);v=_mm256_blend_ps(_mm256_add_ps(v,b),_mm256_sub_ps(b,v),0xCC);
        b=_mm256_permute2f128_ps(v,v,1);r[i]=_mm256_blend_ps(_mm256_add_ps(v,b),_mm256_sub_ps(b,v),0xF0);
    }
    cross<1>(r);cross<2>(r);cross<4>(r);cross<8>(r);
    const __m256 scale=_mm256_set1_ps(1.0f/std::sqrt((float)kExl3Had));
    for(int i=0;i<16;++i)r[i]=_mm256_mul_ps(r[i],scale);
}
// Full transform in registers, not the complete expert matmul.
template<void (*F)(__m256*)> NOINLINE void run(const Block* in,Block* out,size_t n) {
    for(size_t j=0;j<n;++j){__m256 r[16];for(int i=0;i<16;++i)r[i]=_mm256_loadu_ps(in[j].data()+i*8);F(r);for(int i=0;i<16;++i)_mm256_storeu_ps(out[j].data()+i*8,r[i]);}
}
using Fn=void(*)(const Block*,Block*,size_t);
// The STQ preparation uses the same FP16 scaling, Hadamard, Q15 rounding,
// block scale and packing as prep_stq_avx2 in Basalt v0.11.0. The output
// transform mirrors finish_avx2. This tests realistic surrounding work.
struct Q15 {float scale; std::array<int16_t,128> qi;};
inline __m256 f16x8(const uint16_t* p) {return _mm256_cvtph_ps(_mm_loadu_si128((const __m128i*)p));}
inline float max8(__m256 m) {
    __m128 v=_mm_max_ps(_mm256_castps256_ps128(m),_mm256_extractf128_ps(m,1));
    v=_mm_max_ps(v,_mm_movehl_ps(v,v));return _mm_cvtss_f32(_mm_max_ss(v,_mm_shuffle_ps(v,v,1)));
}
template<void (*F)(__m256*)> NOINLINE void prep(const Block* in,const uint16_t* sc,Q15* out,size_t n){
    const __m256 sign=_mm256_set1_ps(-0.0f);
    for(size_t j=0;j<n;++j){__m256 r[16];for(int i=0;i<16;++i)r[i]=_mm256_mul_ps(_mm256_loadu_ps(in[j].data()+8*i),f16x8(sc+8*i));F(r);
      __m256 m=_mm256_andnot_ps(sign,r[0]);for(int i=1;i<16;++i)m=_mm256_max_ps(m,_mm256_andnot_ps(sign,r[i]));
      const float amax=max8(m);const bool live=amax>=0x1p-100f;
      const __m256 inv=_mm256_set1_ps(live?16384.0f/amax:0.0f);out[j].scale=live?amax/16384.0f:0.0f;
      for(int kt=0;kt<8;++kt){const __m256i q0=_mm256_cvtps_epi32(_mm256_mul_ps(r[2*kt],inv)),q1=_mm256_cvtps_epi32(_mm256_mul_ps(r[2*kt+1],inv));const __m256i q16=_mm256_packs_epi32(q0,q1);_mm256_storeu_si256((__m256i*)(out[j].qi.data()+16*kt),_mm256_permute4x64_epi64(q16,0xD8));}
    }
}
template<void (*F)(__m256*)> NOINLINE void finish(const Block* in,const uint16_t* sc,Block* out,size_t n){
    for(size_t j=0;j<n;++j){__m256 r[16];for(int i=0;i<16;++i)r[i]=_mm256_loadu_ps(in[j].data()+8*i);F(r);for(int i=0;i<16;++i)_mm256_storeu_ps(out[j].data()+8*i,_mm256_mul_ps(r[i],f16x8(sc+8*i)));}
}
static volatile float sink=0;
static double median(std::vector<double> x){std::sort(x.begin(),x.end());return x.size()%2?x[x.size()/2]:(x[x.size()/2-1]+x[x.size()/2])*0.5;}
int main(){
    constexpr size_t count=16384;
    std::mt19937 rng(57);std::uniform_real_distribution<float>d(-20,20);
    std::vector<Block> in(count), ref(count), out(count);
    for(auto &b:in)for(auto &v:b)v=d(rng);
    // Cover zeros, signed zeros, small normals and subnormal values, extremes,
    // impulse vectors, and arbitrary bounded finite bit patterns.
    for(size_t j=0;j<128;++j){in[j].fill(0);in[j][j]=1;}
    for(size_t j=128;j<256;++j)for(size_t i=0;i<128;++i)in[j][i]=((i+j)&1)?-0.0f:0.0f;
    for(size_t j=256;j<512;++j)for(auto &v:in[j])v=std::ldexp(d(rng),-130);
    for(size_t j=512;j<768;++j)for(auto &v:in[j])v=std::ldexp(d(rng),100);
    for(size_t j=768;j<1024;++j)for(auto &v:in[j]){uint32_t bits=rng();bits=(bits&0x807fffffu)|((bits>>23)%220u<<23);std::memcpy(&v,&bits,4);}
    Fn fns[]={run<fwht_baseline>,run<fwht_xor>,run<fwht_unroll>};const char*names[]={"baseline","xor","unroll"};
    fns[0](in.data(),ref.data(),count);
    std::cout<<"{\"finite_blocks\":"<<count<<",\"values\":"<<count*128<<",\"variants\":[";
    bool ok=true;
    for(int k=0;k<3;++k){fns[k](in.data(),out.data(),count);size_t bad=0;for(size_t j=0;j<count;++j)for(size_t i=0;i<128;++i)if(std::memcmp(&ref[j][i],&out[j][i],4))++bad;ok &= (bad==0);if(k)std::cout<<",";std::cout<<"{\"name\":\""<<names[k]<<"\",\"bit_mismatches\":"<<bad<<"}";}
    // Exact comparison of Q15 bytes and scale, including near-zero inputs.
    std::array<uint16_t,128> scales{};
    for(auto &v:scales){float f=0.25f+std::abs(d(rng))/10;v=(uint16_t)_cvtss_sh(f,0);}
    std::vector<Q15> qref(count),qout(count);
    prep<fwht_baseline>(in.data(),scales.data(),qref.data(),count);
    prep<fwht_unroll>(in.data(),scales.data(),qout.data(),count);
    size_t qpbad=0;for(size_t i=0;i<count;++i)if(std::memcmp(&qref[i].scale,&qout[i].scale,4)||qref[i].qi!=qout[i].qi)++qpbad;
    finish<fwht_baseline>(in.data(),scales.data(),ref.data(),count);
    finish<fwht_unroll>(in.data(),scales.data(),out.data(),count);
    size_t finishbad=0;for(size_t i=0;i<count;++i)if(std::memcmp(ref[i].data(),out[i].data(),sizeof(Block)))++finishbad;
    ok &= qpbad==0 && finishbad==0;
    for(auto &b:in)for(auto &v:b)v=d(rng); // ordinary activations for timing
    std::cout<<"],\"benchmarks\":[";
    for(size_t n:{size_t(32),size_t(1024),count}){
        std::vector<double>times[3];
        const int repeats=(int)(262144/n);
        for(int round=0;round<15;++round){for(int step=0;step<3;++step){int k=(step+round)%3;auto t0=std::chrono::steady_clock::now();for(int rep=0;rep<repeats;++rep){fns[k](in.data(),out.data(),n);sink=out[(size_t)rep%n][0];}auto t1=std::chrono::steady_clock::now();times[k].push_back(std::chrono::duration<double,std::nano>(t1-t0).count()/(n*repeats));}}
        if(n!=32)std::cout<<",";std::cout<<"{\"blocks\":"<<n<<",\"rounds\":15,\"ns_per_block\":{";for(int k=0;k<3;++k){if(k)std::cout<<",";std::cout<<"\""<<names[k]<<"\":"<<median(times[k]);}std::cout<<"},\"samples\":{";for(int k=0;k<3;++k){if(k)std::cout<<",";std::cout<<"\""<<names[k]<<"\":[";for(size_t i=0;i<times[k].size();++i){if(i)std::cout<<",";std::cout<<times[k][i];}std::cout<<"]";}std::cout<<"}}";
    }
    std::cout<<"],\"stq_prep_mismatches\":"<<qpbad<<",\"finish_mismatches\":"<<finishbad<<",\"stq_stages\":[";
    // Alternate ABBA pairs. Fixed 32 blocks (typical contiguous activations).
    for(int stage=0;stage<2;++stage){std::vector<double> ts[2];constexpr size_t n=32;constexpr int repeats=8192;
      for(int round=0;round<12;++round)for(int z=0;z<2;++z){int k=(z+round)%2;auto t0=std::chrono::steady_clock::now();for(int rep=0;rep<repeats;++rep){
        if(stage==0){if(k)prep<fwht_unroll>(in.data(),scales.data(),qout.data(),n);else prep<fwht_baseline>(in.data(),scales.data(),qout.data(),n);sink=qout[rep%n].scale;}
        else{if(k)finish<fwht_unroll>(in.data(),scales.data(),out.data(),n);else finish<fwht_baseline>(in.data(),scales.data(),out.data(),n);sink=out[rep%n][0];}}
        auto t1=std::chrono::steady_clock::now();ts[k].push_back(std::chrono::duration<double,std::nano>(t1-t0).count()/(n*repeats));}
        if(stage)std::cout<<",";std::cout<<"{\"stage\":\""<<(stage?"finish":"prep_q15")<<"\",\"baseline_ns\":"<<median(ts[0])<<",\"candidate_ns\":"<<median(ts[1])<<",\"baseline_samples\":[";for(int i=0;i<12;++i)std::cout<<(i?",":"")<<ts[0][i];std::cout<<"],\"candidate_samples\":[";for(int i=0;i<12;++i)std::cout<<(i?",":"")<<ts[1][i];std::cout<<"]}";
    }
    std::cout<<"],\"pass\":"<<(ok?"true":"false")<<"}\n";return ok?0:1;
}
