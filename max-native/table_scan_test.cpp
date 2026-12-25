#include "table_change_scan.hpp"
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <random>
#include <stdexcept>
using Vec = std::vector<uint32_t>;
using Table = std::vector<int32_t>;
void reference(const int32_t* want,const int32_t* mirror,size_t n,size_t limit,Vec& ch) {
    for(size_t i=0;i<n;++i) if(want[i]!=mirror[i]) { ch.push_back((uint32_t)i); if(ch.size()>limit)return; }
}
using Fn=void(*)(const int32_t*,const int32_t*,size_t,size_t,Vec&);
int main(int argc,char**) {
    std::mt19937 gen(1234); Vec a,b;
    size_t checks=0;
    for(size_t n:{0,1,7,15,16,17,31,32,63,64,256,10240,10241}) {
      for(size_t limit:{0,1,8,32,320}) for(int iter=0;iter<100;++iter) {
        Table x(n+3),y(n+3); for(auto& v:x)v=(int32_t)gen(); y=x;
        for(size_t j=0;j<n;++j) if(gen()%((iter%5==0)?2:101)==0)y[j+1]^=1;
        a.clear();b.clear();reference(x.data()+1,y.data()+1,n,limit,a);basalt::core::verify_detail::collect_table_changes(x.data()+1,y.data()+1,n,limit,b);
        if(a!=b)throw std::runtime_error("parity");
        ++checks;
      }
    }
    std::printf("%zu checks passed\n",checks);
    if(argc>1)return 0;
    constexpr size_t n=10240; std::vector<Table> all(32,Table(n));Table base(n);
    for(auto& v:base)v=(int32_t)gen();
    volatile uint64_t sink=0;
    for(int count:{0,1,8,40,128,320,321,1000,10240}) {
      for(auto& t:all) {t=base; for(int j=0;j<count;++j)t[(j*7919+(int)(gen()%n))%n]^=1;}
      if(count==10240)for(auto& t:all)for(auto& v:t)v^=1;
      std::array<std::vector<double>,2> results;
      for(int rep=0;rep<12;++rep) for(int turn=0;turn<2;++turn) {
        int which=(rep+turn)%2; Fn f=which?basalt::core::verify_detail::collect_table_changes:reference; Vec out;out.reserve(321);
        auto start=std::chrono::steady_clock::now();uint64_t total=0;
        for(int iter=0;iter<2048;++iter){out.clear();f(all[iter%32].data(),base.data(),n,320,out);total+=out.size();if(!out.empty())total+=out.back();}
        auto end=std::chrono::steady_clock::now();sink=total;
        results[which].push_back(std::chrono::duration<double,std::nano>(end-start).count()/2048);
      }
      for(auto& r:results)std::sort(r.begin(),r.end());
      std::printf("changes_requested=%d reference_ns=%.2f block_ns=%.2f ratio=%.3f\n",count,results[0][6],results[1][6],results[1][6]/results[0][6]);
    }
    return sink==UINT64_MAX;
}
