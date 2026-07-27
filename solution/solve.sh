#!/bin/bash
set -euo pipefail

cat > /app/units/db.service <<'EOF'
[Unit]
Description=Primary application database

[Service]
ExecStart=/app/services/db.sh
Type=notify
EOF

cat > /app/units/cache-warmer.service <<'EOF'
[Unit]
Description=Warms the read-through cache once the database is available
After=db.service
Requires=db.service

[Service]
ExecStart=/app/services/cache-warmer.sh
Type=notify
EOF

cat > /app/units/api.service <<'EOF'
[Unit]
Description=Public HTTP API
After=cache-warmer.service
Requires=cache-warmer.service

[Service]
ExecStart=/app/services/api.sh
Type=notify
EOF
