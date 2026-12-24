// Standalone SM120 CUDA test, NOT a Basalt patch. Pinned H2D, independent streams,
// copy and consumer events; every output word is checked. No model or weights used.
#include <cuda_runtime.h>
#include "staging_guard.hpp"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <chrono>
#include <vector>
using U=std::uint32_t;
constexpr unsigned words=262144, rounds=64; constexpr size_t bytes=words*sizeof(U);
__global__ void transform(const U* x,U* y,U mask){unsigned i=blockIdx.x*blockDim.x+threadIdx.x;if(i<words)y[i]=x[i]^mask;}
static void check(cudaError_t e,const char* where){if(e!=cudaSuccess){std::fprintf(stderr,"%s: %s\n",where,cudaGetErrorString(e)); // no reuse or free after an uncertain fence
    (void)cudaDeviceSynchronize();std::fflush(stderr);std::_Exit(2);}}
#define CU(x) check((x),#x)
static U input(unsigned r,unsigned i){return (r*2654435761u)^(i*2246822519u);}
struct Slot{U *host=nullptr,*result=nullptr,*device=nullptr,*out=nullptr;cudaEvent_t copied{},done{};maxstage::Ticket ticket{};int round=-1;};
int main(){cudaDeviceProp prop{};CU(cudaGetDeviceProperties(&prop,0));if(prop.major!=12||prop.minor!=0){std::fprintf(stderr,"SM120 device required\n");return 3;}CU(cudaSetDevice(0));cudaStream_t copy{},compute{};CU(cudaStreamCreateWithFlags(&copy,cudaStreamNonBlocking));CU(cudaStreamCreateWithFlags(&compute,cudaStreamNonBlocking));Slot s[2];for(auto& a:s){CU(cudaMallocHost((void**)&a.host,bytes));CU(cudaMallocHost((void**)&a.result,bytes));CU(cudaMalloc((void**)&a.device,bytes));CU(cudaMalloc((void**)&a.out,bytes));CU(cudaEventCreateWithFlags(&a.copied,cudaEventDisableTiming));CU(cudaEventCreateWithFlags(&a.done,cudaEventDisableTiming));}
    auto run=[&](bool overlap){maxstage::Queue<2> guard(2*bytes);guard.observe(40*bytes);auto start=std::chrono::steady_clock::now();unsigned checked=0;auto finish=[&](Slot& a){if(a.round<0)return;CU(cudaEventSynchronize(a.done));if(!guard.use_done(a.ticket))std::_Exit(4);for(unsigned i=0;i<words;++i)if(a.result[i]!=(input(a.round,i)^0xa5a5a5a5u)){std::fprintf(stderr,"parity failure\n");std::_Exit(5);}++checked;a.round=-1;};for(unsigned r=0;r<rounds;++r){auto& a=s[overlap?r%2:0];finish(a);for(unsigned i=0;i<words;++i)a.host[i]=input(r,i);if(!guard.reserve(0,r,bytes,a.ticket)||!guard.submit(a.ticket))std::_Exit(4);CU(cudaMemcpyAsync(a.device,a.host,bytes,cudaMemcpyHostToDevice,copy));CU(cudaEventRecord(a.copied,copy)); // CPU observes event before publishing scratch availability
        CU(cudaEventSynchronize(a.copied));if(!guard.copy_done(a.ticket)||!guard.consume(a.ticket,0,r))std::_Exit(4);CU(cudaStreamWaitEvent(compute,a.copied,0));transform<<<(words+255)/256,256,0,compute>>>(a.device,a.out,0xa5a5a5a5u);CU(cudaGetLastError());CU(cudaMemcpyAsync(a.result,a.out,bytes,cudaMemcpyDeviceToHost,compute));CU(cudaEventRecord(a.done,compute));a.round=r;if(!overlap)finish(a);}for(auto& a:s)finish(a);if(checked!=rounds||guard.pending()!=0)std::_Exit(4);return std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();};
    run(false);run(true);std::vector<double> serial,pipeline;for(unsigned i=0;i<4;++i){if(i%2==0){serial.push_back(run(false));pipeline.push_back(run(true));}else{pipeline.push_back(run(true));serial.push_back(run(false));}}CU(cudaStreamSynchronize(copy));CU(cudaStreamSynchronize(compute));for(auto& a:s){CU(cudaEventDestroy(a.copied));CU(cudaEventDestroy(a.done));CU(cudaFree(a.device));CU(cudaFree(a.out));CU(cudaFreeHost(a.host));CU(cudaFreeHost(a.result));}CU(cudaStreamDestroy(copy));CU(cudaStreamDestroy(compute));std::printf("{\"pass\":true,\"sm\":120,\"words_per_round\":%u,\"rounds\":%u,\"serial_ms\":[",words,rounds);for(unsigned i=0;i<4;++i)std::printf("%s%.6f",i?",":"",serial[i]);std::printf("],\"pipeline_ms\":[");for(unsigned i=0;i<4;++i)std::printf("%s%.6f",i?",":"",pipeline[i]);std::puts("]}");}
