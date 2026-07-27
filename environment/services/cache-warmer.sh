#!/bin/bash
set -euo pipefail

# The cache warmer must never run its warm-up queries against a database
# that isn't actually ready yet -- doing so silently produces an empty
# or incomplete cache. It fails fast rather than limping along on bad data.
if [ ! -f "$MINIINIT_RUNTIME_DIR/ready/db.service" ]; then
  echo "cache-warmer: database not ready, aborting" >&2
  exit 1
fi

# Simulate cache warm-up work.
sleep 0.6

touch "$MINIINIT_RUNTIME_DIR/ready/cache-warmer.service"

sleep 3600 &
wait
