#pragma once
#include <cstddef>
class Ring {
public:
    explicit Ring(std::size_t capacity) {}
    bool push(int value) { return false; }
    bool pop(int& value) { return false; }
};
