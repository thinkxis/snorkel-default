#!/bin/bash
set -euo pipefail
mkdir -p "$MINIINIT_RUNTIME_DIR/ready"

# Simulate real database initialization work (allocating buffers,
# replaying the write-ahead log, etc.) before it can serve queries.
sleep 1.2

touch "$MINIINIT_RUNTIME_DIR/ready/db.service"

# Stay "running" so the init system sees a live process.
sleep 3600 &
wait
