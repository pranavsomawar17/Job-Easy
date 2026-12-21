#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

MODE="local"
case "${1:-}" in
  ""|"--local"|"local")
    MODE="local"
    ;;
  "--docker"|"docker")
    MODE="docker"
    ;;
  "--sqlite"|"sqlite")
    MODE="sqlite"
    ;;
  "--stop"|"stop")
    MODE="stop"
    ;;
  "-h"|"--help"|"help")
    cat <<'EOF'
HireHunt AI — Single-Command Launcher

Usage:
  ./start.sh            Start DB/Redis (Docker), FastAPI backend (:8000), and Vite UI (:5173)
  ./start.sh --docker   Build and start all services via Docker Compose
  ./start.sh --sqlite   Start backend (:8000) and Vite UI (:5173) using local SQLite (no Docker)
  ./start.sh --stop     Stop local processes and Docker Compose services
EOF
    exit 0
    ;;
  *)
    echo "Unknown option: $1 (try ./start.sh --help)" >&2
    exit 1
    ;;
esac

log() {
  printf '\033[1;36m[HireHunt]\033[0m %s\n' "$1"
}

warn() {
  printf '\033[1;33m[HireHunt]\033[0m %s\n' "$1"
}

err() {
  printf '\033[1;31m[HireHunt]\033[0m %s\n' "$1" >&2
}

ensure_env() {
  if [[ ! -f "$ROOT_DIR/.env" ]]; then
    if [[ -f "$ROOT_DIR/.env.example" ]]; then
      cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
      warn "Created .env from .env.example. Add TAVILY_API_KEY in .env for live web discovery."
    else
      err "Missing .env and .env.example."
      exit 1
    fi
  fi
}

port_open() {
  local host="$1"
  local port="$2"
  python3 - "$host" "$port" <<'PY'
import socket, sys
s = socket.socket()
s.settimeout(0.5)
try:
    s.connect((sys.argv[1], int(sys.argv[2])))
    sys.exit(0)
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
}

wait_for_port() {
  local host="$1"
  local port="$2"
  local name="$3"
  local timeout="${4:-30}"
  local elapsed=0
  while ! port_open "$host" "$port"; do
    if (( elapsed >= timeout )); then
      err "$name did not become ready on $host:$port within ${timeout}s."
      return 1
    fi
    sleep 1
    elapsed=$((elapsed + 1))
  done
}

wait_for_http() {
  local url="$1"
  local name="$2"
  local timeout="${3:-30}"
  python3 - "$url" "$name" "$timeout" <<'PY'
import sys, time, urllib.request
url, name, timeout = sys.argv[1], sys.argv[2], int(sys.argv[3])
deadline = time.time() + timeout
while time.time() < deadline:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            if r.status < 500:
                sys.exit(0)
    except Exception:
        pass
    time.sleep(0.5)
print(f"Timed out waiting for {name} at {url}", file=sys.stderr)
sys.exit(1)
PY
}

stop_services() {
  log "Stopping local HireHunt processes..."
  pkill -f "uvicorn app.main:app" 2>/dev/null || true
  pkill -f "vite.*5173" 2>/dev/null || true
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    if [[ -f "$ROOT_DIR/docker-compose.yml" ]]; then
      log "Stopping Docker Compose containers..."
      docker compose down
    fi
  fi
  log "Stopped."
}

if [[ "$MODE" == "stop" ]]; then
  stop_services
  exit 0
fi

ensure_env

if [[ "$MODE" == "docker" ]]; then
  if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    err "Docker daemon is not running. Start Docker first (e.g. 'sudo systemctl start docker') or use './start.sh --sqlite'."
    exit 1
  fi
  log "Building and starting all HireHunt services with Docker Compose..."
  docker compose up --build -d
  wait_for_http "http://localhost:8000/api/v1/health" "Backend API" 45
  wait_for_http "http://localhost:5173" "Frontend UI" 30
  log "HireHunt AI is running!"
  log "  UI:       http://localhost:5173"
  log "  API Docs: http://localhost:8000/docs"
  log "  Stop:     ./start.sh --stop"
  exit 0
fi

# Ensure Python backend environment
VENV_PY="$ROOT_DIR/backend/.venv/bin/python"
if [[ ! -x "$VENV_PY" ]]; then
  log "Creating Python virtual environment in backend/.venv..."
  python3 -m venv "$ROOT_DIR/backend/.venv"
  "$VENV_PY" -m pip install --upgrade pip
  "$VENV_PY" -m pip install -r "$ROOT_DIR/backend/requirements.txt"
fi

# Ensure Node frontend dependencies
if [[ ! -d "$ROOT_DIR/frontend/node_modules" ]]; then
  log "Installing frontend npm dependencies..."
  (cd "$ROOT_DIR/frontend" && npm install)
fi

if [[ "$MODE" == "local" ]]; then
  if port_open "127.0.0.1" 5432; then
    log "PostgreSQL already accepting connections on localhost:5432."
  else
    if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
      log "Starting PostgreSQL & Redis via Docker Compose..."
      docker compose up -d db redis
      wait_for_port "127.0.0.1" 5432 "PostgreSQL" 40
    else
      err "PostgreSQL is not running on localhost:5432 and Docker daemon is unavailable."
      err "Start Docker ('sudo systemctl start docker'), start PostgreSQL, or run './start.sh --sqlite'."
      exit 1
    fi
  fi
elif [[ "$MODE" == "sqlite" ]]; then
  export DATABASE_URL="sqlite:///$ROOT_DIR/hirehunt.db"
  log "Using local SQLite database at $ROOT_DIR/hirehunt.db"
fi

if port_open "127.0.0.1" 8000; then
  err "Port 8000 is already in use. Stop existing service ('./start.sh --stop') and retry."
  exit 1
fi
if port_open "127.0.0.1" 5173; then
  err "Port 5173 is already in use. Stop existing service ('./start.sh --stop') and retry."
  exit 1
fi

BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
  local code=$?
  trap - EXIT INT TERM
  if [[ -n "$FRONTEND_PID" ]] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
    kill "$FRONTEND_PID" 2>/dev/null || true
    wait "$FRONTEND_PID" 2>/dev/null || true
  fi
  if [[ -n "$BACKEND_PID" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    kill "$BACKEND_PID" 2>/dev/null || true
    wait "$BACKEND_PID" 2>/dev/null || true
  fi
  exit "$code"
}
trap cleanup EXIT INT TERM

log "Starting FastAPI backend on http://localhost:8000 ..."
(
  cd "$ROOT_DIR/backend"
  exec "$VENV_PY" -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
) &
BACKEND_PID=$!

wait_for_http "http://localhost:8000/api/v1/health" "Backend API" 30

log "Starting React frontend on http://localhost:5173 ..."
(
  cd "$ROOT_DIR/frontend"
  exec npm run dev -- --host 0.0.0.0 --port 5173
) &
FRONTEND_PID=$!

wait_for_http "http://localhost:5173" "Frontend UI" 25

log "HireHunt AI is ready! Press Ctrl+C to stop."
log "  UI:       http://localhost:5173"
log "  API Docs: http://localhost:8000/docs"

wait -n "$BACKEND_PID" "$FRONTEND_PID"
