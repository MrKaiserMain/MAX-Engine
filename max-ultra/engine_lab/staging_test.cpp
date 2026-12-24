#include "staging_guard.hpp"
#include <iostream>
#include <random>
#include <cstdlib>
using namespace maxstage;
#define CHECK(x) do{if(!(x)){std::cerr<<"failed line "<<__LINE__<<"\n";std::exit(1);}}while(0)
int main(){
    Queue<2> q(1024); Ticket a,b,c;CHECK(!q.reserve(1,1,1,a));CHECK(q.observe(40000));CHECK(q.reserve(1,1,512,a));CHECK(!q.reserve(1,1,1,b));CHECK(q.reserve(1,2,512,b));CHECK(!q.reserve(1,3,1,c));CHECK(q.submit(a));CHECK(!q.consume(a,1,1));CHECK(q.cancel(a));CHECK(q.allocated()==1024);CHECK(q.copy_done(a));CHECK(q.allocated()==512&&q.wasted()==512);CHECK(q.submit(b));CHECK(q.copy_done(b));CHECK(!q.consume(b,2,2));CHECK(q.consume(b,1,2));CHECK(!q.reserve(1,2,1,c));CHECK(q.use_done(b));CHECK(!q.use_done(b));CHECK(q.reserve(1,3,512,c));CHECK(c.epoch!=a.epoch);CHECK(!q.copy_done(a));CHECK(q.cancel(c));CHECK(q.pending()==0);CHECK(q.reserve(1,4,512,c));CHECK(q.submit(c));q.fail();CHECK(!q.copy_done(c));CHECK(!q.drain_confirmed(true,false));CHECK(q.allocated()==512);CHECK(q.drain_confirmed(true,true));CHECK(q.allocated()==0&&q.failed());CHECK(!q.reserve(2,2,1,c));
    Queue<2> aligned(1024);CHECK(aligned.observe(40000));CHECK(aligned.reserve(1,1,100,768,a));CHECK(aligned.pending()==100&&aligned.allocated()==768);CHECK(!aligned.reserve(1,2,100,512,b));CHECK(aligned.cancel(a));CHECK(aligned.allocated()==0);
    std::mt19937 rng(5060); unsigned rounds=0;
    for(int repeat=0;repeat<2000;++repeat){Queue<4> t(4096);std::array<Ticket,4> active{};for(unsigned i=0;i<100;++i){CHECK(t.observe(1000+rng()%10000));unsigned k=rng()%4;Ticket x=active[k];switch(rng()%7){case 0: if(U b=1+rng()%2048;t.reserve(k,k,b,((b+63)/64)*64,x))active[k]=x;break;case 1:t.submit(x);break;case 2:t.copy_done(x);break;case 3:t.consume(x,k,k);break;case 4:t.use_done(x);break;case 5:t.cancel(x);break;case 6:if(rng()%101==0)t.fail();break;}CHECK(t.allocated()>=t.pending());CHECK(t.allocated()<=4096);CHECK(t.wasted()+t.pending()<=t.baseline()/20);++rounds;}t.fail();CHECK(t.drain_confirmed(true,true));CHECK(t.allocated()==0);}
    std::cout<<"{\"pass\":true,\"random_steps\":"<<rounds<<",\"scenarios\":\"cancel, stale ticket, router identity, drain, byte cap\"}\n";
}
