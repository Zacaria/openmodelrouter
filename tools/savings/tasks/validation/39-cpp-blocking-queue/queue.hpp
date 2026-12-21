#pragma once
#include <queue>
class BlockingQueue { public: bool push(int x) { q.push(x); return true; } bool pop(int& x) { if(q.empty()) return false; x=q.front(); q.pop(); return true; } void close() {} private: std::queue<int> q; };
