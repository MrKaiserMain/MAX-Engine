#include "stream_copy.hpp"
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <vector>
#include <stdexcept>
using Clock=std::chrono::steady_clock;
using namespace std::chrono_literals;
using New=basalt::prefill::detail::BasicCopyProgress<true>;
using Old=basalt::prefill::detail::BasicCopyProgress<false>;
static void check(bool b) { if(!b)throw std::runtime_error("copy progress failure"); }
template<class P> void parity() {
    for(int trial=0;trial<80;++trial) {
        P p; std::vector<int> payload(512); std::string err;
        std::thread producer([&] {
            for(size_t i=0;i<payload.size();++i) {
                payload[i]=int(i)+1;
                if(i%13==0)std::this_thread::yield();
                p.publish(i+1);
            }
        });
        for(size_t i=0;i<payload.size();++i) {check(p.wait(i,err));check(payload[i]==int(i)+1);}
        producer.join();
    }
    for(int trial=0;trial<100;++trial) {
        P p; std::string err; std::thread t([&] { if(trial%2)std::this_thread::sleep_for(100us);p.fail("expected failure"); });
        check(!p.wait(100,err));check(err=="expected failure");t.join();
        check(!p.wait(100,err));
    }
}
#ifndef _WIN32
static double cpu() { timespec ts{}; clock_gettime(CLOCK_THREAD_CPUTIME_ID,&ts);return ts.tv_sec+ts.tv_nsec*1e-9; }
#else
static double cpu(){return 0;}
#endif
struct Timing{double wall,cpu_s;};
template<class P> Timing bench(int delay, size_t count) {
    P p; std::string err; std::atomic<size_t> consumed{0};
    std::thread producer([&] {
        for(size_t i=0;i<count;++i) {
            while(consumed.load(std::memory_order_acquire)<i)std::this_thread::yield();
            if(delay)std::this_thread::sleep_for(std::chrono::microseconds(delay));
            p.publish(i+1);
        }
    });
    const auto t=Clock::now(); const double c=cpu();
    for(size_t i=0;i<count;++i){check(p.wait(i,err));consumed.store(i+1,std::memory_order_release);}
    const double c2=cpu();const auto end=Clock::now();producer.join();
    return {std::chrono::duration<double>(end-t).count(),c2-c};
}
int main(int argc,char**){
    parity<Old>();parity<New>();std::puts("81920 ordered payload checks + 200 failure trials passed");
    if(argc>1)return 0;
    for(int delay:{0,25,100,500}) {
        std::vector<double> ow,nw,oc,nc;
        for(int r=0;r<5;++r){Timing a,b;if(r%2){b=bench<New>(delay,500);a=bench<Old>(delay,500);}else{a=bench<Old>(delay,500);b=bench<New>(delay,500);}ow.push_back(a.wall);nw.push_back(b.wall);oc.push_back(a.cpu_s);nc.push_back(b.cpu_s);}
        for(auto* v:{&ow,&nw,&oc,&nc})std::sort(v->begin(),v->end());
        std::printf("delay_us=%d wall_stock=%.6f wall_new=%.6f consumer_cpu_stock=%.6f consumer_cpu_new=%.6f\n",delay,ow[2],nw[2],oc[2],nc[2]);
    }
}
