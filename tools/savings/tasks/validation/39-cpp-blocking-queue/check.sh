#!/bin/bash
set -eu
sha256sum -c .tests.sha256 >/dev/null
if ! ( g++ -std=c++17 -pthread test.cpp -o queue_test && timeout 10s ./queue_test ) >/dev/null 2>&1; then
  printf "Behavior check failed\n" >&2
  exit 1
fi
