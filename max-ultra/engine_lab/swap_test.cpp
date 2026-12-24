#include "swap_budget.hpp"
#include <vector>
#include <random>
#include <iostream>
#include <cstdlib>
#define CHECK(x) do{if(!(x)){std::cerr<<"failed line "<<__LINE__<<"\n";std::exit(1);}}while(0)
struct Swap {float gain;int layer,in,out,lout;};
int main(){CHECK(maxswap::parse_mib(nullptr)==0);CHECK(maxswap::parse_mib("0")==0);CHECK(maxswap::parse_mib("-1")==0);CHECK(maxswap::parse_mib("8 ")==0);CHECK(maxswap::parse_mib("1025")==0);CHECK(maxswap::parse_mib("16")==16*1024*1024);CHECK(maxswap::parse_mib("1024")==1024ull*1024*1024);std::mt19937 rng(5060);for(int i=0;i<100000;++i){std::vector<Swap> s;unsigned n=rng()%64;for(unsigned j=0;j<n;++j)s.push_back({1,0,int(rng()%256),int(rng()%256),0});auto size=[](int l,int e)->maxswap::U{return l>=0&&e>=0?65536ull*(1+unsigned(e)%32):0;};auto cap=1+rng()%67108864;auto r=maxswap::limit(s,cap,size);maxswap::U sum=0;for(size_t j=0;j<r.keep;++j)sum+=size(s[j].layer,s[j].in)+size(s[j].lout,s[j].out);CHECK(sum==r.upper_bytes&&sum<=cap&&r.keep<=s.size());if(r.keep<s.size()){auto next=s[r.keep];CHECK(sum+size(next.layer,next.in)+size(next.lout,next.out)>cap);}CHECK(maxswap::limit(s,0,size).keep==s.size());}std::cout<<"{\"pass\":true,\"random_cases\":100000}\n";}
