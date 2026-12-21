#include "ring.hpp"
#include <cassert>
#include <thread>
#include <atomic>
int main() {
 Ring r(1024); int v; assert(!r.pop(v));
 std::atomic<bool> ok{true}; long long sum=0;
 std::thread p([&]{ for(int i=1;i<=1000000;++i) while(!r.push(i)) std::this_thread::yield(); });
 std::thread c([&]{ for(int i=1;i<=1000000;++i) { int x; while(!r.pop(x)) std::this_thread::yield(); if(x!=i) ok=false; sum+=x; } });
 p.join(); c.join(); assert(ok && sum==500000500000LL); assert(!r.pop(v));
 Ring small(1); assert(small.push(1)); assert(!small.push(2)); assert(small.pop(v) && v==1);
}
