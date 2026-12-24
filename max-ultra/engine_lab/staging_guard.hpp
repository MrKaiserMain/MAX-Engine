#pragma once
// Experimental single-owner staging protocol. Does not publish residency or choose
// model experts. A separate GPU scratch slot and immutable pinned source are required.
// A transport error quarantines the whole queue until the owner drains BOTH streams.
#include <array>
#include <cstdint>
#include <limits>
#include <cstddef>
namespace maxstage {
using U=std::uint64_t;
enum class Phase { free, reserved, copying, ready, consuming, cancelled_copy, cancelled_use, quarantine };
struct Ticket { unsigned slot=0; U epoch=0; };
struct Item { Phase phase=Phase::free; U epoch=0,bytes=0,allocation=0; unsigned layer=0,expert=0; };
template<unsigned N=4> class Queue {
    static_assert(N>0&&N<=32,"bounded staging");
    std::array<Item,N> slots_{}; U budget_,allocated_=0,baseline_=0,waste_=0,pending_=0,epoch_=0; bool failed_=false;
    Item* find(Ticket t){return t.slot<N&&t.epoch&&slots_[t.slot].epoch==t.epoch&&slots_[t.slot].phase!=Phase::free?&slots_[t.slot]:nullptr;}
    void finish(Item& i,bool useful){pending_-=i.bytes;if(!useful)waste_+=i.bytes;allocated_-=i.allocation;i=Item{};}
public:
    explicit Queue(U budget):budget_(budget){}
    Queue(const Queue&)=delete;Queue& operator=(const Queue&)=delete;
    U allocated()const{return allocated_;} U pending()const{return pending_;} U wasted()const{return waste_;} U baseline()const{return baseline_;} bool failed()const{return failed_;}
    U credit()const {auto cap=baseline_/20;return waste_>cap||pending_>cap-waste_?0:cap-waste_-pending_;}
    bool observe(U b){if(b>std::numeric_limits<U>::max()-baseline_)return false;baseline_+=b;return true;}
    bool reserve(unsigned layer,unsigned expert,U bytes,Ticket& out){return reserve(layer,expert,bytes,bytes,out);}
    bool reserve(unsigned layer,unsigned expert,U bytes,U allocation,Ticket& out){
        if(failed_||!bytes||allocation<bytes||bytes>credit()||allocation>budget_-allocated_||epoch_==std::numeric_limits<U>::max())return false;
        for(const auto& i:slots_)if(i.phase!=Phase::free&&i.layer==layer&&i.expert==expert)return false;
        for(unsigned j=0;j<N;++j)if(slots_[j].phase==Phase::free){slots_[j]={Phase::reserved,++epoch_,bytes,allocation,layer,expert};allocated_+=allocation;pending_+=bytes;out={j,epoch_};return true;}
        return false;
    }
    // Call before submitting the async copy. Any ambiguous error afterwards => fail().
    bool submit(Ticket t){auto i=find(t);if(failed_||!i||i->phase!=Phase::reserved)return false;i->phase=Phase::copying;return true;}
    bool copy_done(Ticket t){auto i=find(t);if(failed_||!i)return false;if(i->phase==Phase::cancelled_copy){finish(*i,false);return true;}if(i->phase!=Phase::copying)return false;i->phase=Phase::ready;return true;}
    // Only the actual router may grant this permission; speculative hits alone never do.
    bool consume(Ticket t,unsigned layer,unsigned expert){auto i=find(t);if(failed_||!i||i->phase!=Phase::ready||i->layer!=layer||i->expert!=expert)return false;i->phase=Phase::consuming;return true;}
    bool use_done(Ticket t){auto i=find(t);if(failed_||!i)return false;if(i->phase==Phase::consuming||i->phase==Phase::cancelled_use){finish(*i,i->phase==Phase::consuming);return true;}return false;}
    bool cancel(Ticket t){auto i=find(t);if(failed_||!i)return false;switch(i->phase){case Phase::reserved:pending_-=i->bytes;allocated_-=i->allocation;*i=Item{};return true;case Phase::copying:i->phase=Phase::cancelled_copy;return true;case Phase::ready:finish(*i,false);return true;case Phase::consuming:i->phase=Phase::cancelled_use;return true;default:return false;}}
    void fail(){failed_=true;for(auto& i:slots_)if(i.phase!=Phase::free)i.phase=Phase::quarantine;}
    // Only after positive confirmation that copy AND consumer streams have drained.
    // Failed drain intentionally leaves all slots quarantined. No auto resume.
    bool drain_confirmed(bool copy,bool compute){if(!failed_||!copy||!compute)return false;for(auto& i:slots_)if(i.phase==Phase::quarantine)finish(i,false);return true;}
    Phase phase(Ticket t){auto i=find(t);return i?i->phase:Phase::free;}
};
}
