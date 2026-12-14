#!/bin/bash

wait_for_port() {
  local host="$1"
  local port="$2"
  local label="$3"

  python3 - "$host" "$port" <<'PY'
import socket
import sys
import time

host = sys.argv[1]
port = int(sys.argv[2])
deadline = time.time() + 120

while True:
    try:
        with socket.create_connection((host, port), timeout=2):
            sys.exit(0)
    except OSError:
        if time.time() >= deadline:
            print(f"Timed out waiting for {host}:{port}", file=sys.stderr)
            sys.exit(1)
        time.sleep(2)
PY
}

echo "Waiting for database proxy..."
wait_for_port pgbouncer 6432 "Postgres proxy"

echo "Waiting for Redis..."
wait_for_port redis 6379 "Redis"

# Apply database migrations
echo "Applying database migrations..."
prisma migrate deploy

# Initialize Vector DB (Set dimension and create index)
echo "Initializing Vector DB..."
python init_vector_db.py

# Start Backend
python api.py &

# Start Frontend (Node.js is needed for Next.js standalone)
# Copy custom server.js to standalone directory
cp web/server.js web/standalone/server.js

cd web/standalone
node server.js
