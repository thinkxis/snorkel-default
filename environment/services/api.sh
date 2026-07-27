#!/bin/bash
set -euo pipefail

# The API must never accept traffic before the cache is warm -- serving
# requests against a cold or partially-warmed cache produces incorrect
# responses to real users, so it fails fast instead.
if [ ! -f "$MINIINIT_RUNTIME_DIR/ready/cache-warmer.service" ]; then
  echo "api: cache warmer not ready, aborting" >&2
  exit 1
fi

sleep 0.2

touch "$MINIINIT_RUNTIME_DIR/ready/api.service"

sleep 3600 &
wait
