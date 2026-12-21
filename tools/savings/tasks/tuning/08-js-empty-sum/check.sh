#!/bin/bash
set -eu
sha256sum -c .tests.sha256 >/dev/null
if ! ( node --test average.test.js ) >/dev/null 2>&1; then
  printf "Behavior check failed\n" >&2
  exit 1
fi
