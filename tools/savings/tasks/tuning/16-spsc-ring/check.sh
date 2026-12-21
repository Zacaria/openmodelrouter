#!/bin/bash
set -eu
sha256sum -c .tests.sha256 >/dev/null
if ! grep -Eq 'std::atomic' ring.hpp || grep -Eq 'std::(mutex|lock_guard|unique_lock)' ring.hpp; then
  printf 'Expected atomic, non-mutex queue\n' >&2; exit 1
fi
if ! ( g++ -std=c++17 -O2 -pthread test.cpp -o ring_test && timeout 15s ./ring_test ) >/dev/null 2>&1; then
  printf "Behavior check failed\n" >&2
  exit 1
fi
