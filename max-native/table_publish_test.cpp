#include "table_puts.hpp"
#include <random>
#include <stdexcept>
#include <iostream>
using namespace basalt::core::verify_detail;
using basalt::kernels::DmTablePut;
static unsigned long long addr(int32_t v) { return v < 0 ? 0 : (unsigned long long)v * 64 + 4096; }
int main() {
    std::mt19937 rng(320);
    unsigned checks = 0;
    for (int n : {0, 1, 2, 16, 512, 10240}) for (int count : {0, 1, 5, 24, 320, 321, 1000}) {
        for (bool with_ptab : {false,true}) for (int fail : {-1,0,1}) for (int trial=0;trial<20;++trial) {
            std::vector<int32_t> mirror(n), want(n);
            for(int i=0;i<n;++i) mirror[i]=int(rng()%2048)-1;
            want=mirror;
            for(int i=0;i<count && i<n;++i)want[i]=mirror[i]^1;
            const auto prior=mirror;
            DmTablePut rp{}, tp{};
            std::vector<unsigned long long> res((n+1)/2), ptab(n);
            for(int i=0;i<n;++i) {res[i/2]|=(unsigned long long)(uint32_t)mirror[i]<<(32*(i%2));ptab[i]=addr(mirror[i]);}
            rp.tab=res.data();tp.tab=with_ptab?ptab.data():nullptr;
            unsigned calls=0;std::vector<uint32_t> changed;
            const auto result=publish_table_puts(want.data(),mirror,addr,rp,tp,changed,[&](const DmTablePut& p){
                if(int(calls++)==fail)return false;
                for(int i=0;i<p.n;++i){if(p.idx[i]>=(p.tab==rp.tab?res.size():ptab.size()))throw std::runtime_error("bad index");p.tab[p.idx[i]]=p.val[i];}
                return true;
            });
            const int actual=std::min(n,count);
            if(n%2 || actual==0 || actual>320) { if(result!=TablePuts::Skipped || calls!=0 || mirror!=prior)throw std::runtime_error("skip"); }
            else if(fail==0 || (fail==1 && with_ptab)) { if(result!=TablePuts::Failed || !std::all_of(mirror.begin(),mirror.end(),[](int32_t v){return v==kMirrorUnknown;}))throw std::runtime_error("failure"); }
            else { if(result!=TablePuts::Published || mirror!=want)throw std::runtime_error("publish");
                for(int i=0;i<n;++i){if((uint32_t)(res[i/2]>>(32*(i%2)))!=(uint32_t)want[i] || (with_ptab && ptab[i]!=addr(want[i])))throw std::runtime_error("device contents");}
            }
            ++checks;
        }
    }
    std::cout << checks << " publish checks passed\n";
}
