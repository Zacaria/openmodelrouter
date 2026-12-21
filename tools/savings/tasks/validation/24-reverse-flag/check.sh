#!/bin/bash
set -eu
sha256sum -c .tests.sha256 >/dev/null
if ! ( python3 -B test_protected.py ) >/dev/null 2>&1; then
  printf "Behavior check failed\n" >&2
  exit 1
fi
