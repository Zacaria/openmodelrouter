#include "queue.hpp"
#include <cassert>
#include <thread>
#include <atomic>
#include <chrono>
int main(){
 BlockingQueue q; assert(q.push(1)); assert(q.push(2)); q.close(); int x; assert(q.pop(x)&&x==1); assert(q.pop(x)&&x==2); assert(!q.pop(x)); assert(!q.push(3));
 BlockingQueue w; std::atomic<bool> done{false}; int value=0; bool ok=false;
 std::thread t([&]{ok=w.pop(value); done=true;}); std::this_thread::sleep_for(std::chrono::milliseconds(50)); assert(!done.load()); assert(w.push(77)); t.join(); assert(ok&&value==77);
 BlockingQueue c; std::atomic<bool> stopped{false}; std::thread u([&]{int n; assert(!c.pop(n)); stopped=true;}); std::this_thread::sleep_for(std::chrono::milliseconds(20)); c.close(); u.join(); assert(stopped);
}
