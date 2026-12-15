#!/bin/bash
# evalscore seller keepalive.
# Checks the seller on port 8001 and restarts it if it is down.
# The VM is replaced often and the seller does not come back on its own,
# so this runs on a schedule. It never touches anything else.
# Exit 0: seller healthy (or restarted fine). Exit 1: seller still down.
set -u
PROJECT_DIR="$HOME/workspace/solana-bootcamp/evalscore"
LOG_DIR="$HOME/workspace/goals/encode-solana-bootcamp-december/hidden_files"
LOG="$LOG_DIR/evalscore-keepalive.log"
HEALTH_URL="http://127.0.0.1:8001/health"
mkdir -p "$LOG_DIR"

log() {
  echo "$(date '+%Y-%m-%d %H:%M:%S %Z') $1" >> "$LOG"
}

if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
  exit 0
fi

# Health failed. If a seller process is already running, it may just be
# starting up, so give it a moment before deciding it is dead.
if pgrep -f "uvicorn app.main:app" >/dev/null 2>&1; then
  sleep 10
  if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
    exit 0
  fi
fi

log "seller down, restarting"
cd "$PROJECT_DIR" || { log "cannot cd to $PROJECT_DIR"; exit 1; }
nohup .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001 \
  >> "$LOG_DIR/evalscore-seller.log" 2>&1 &
sleep 5
if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
  log "seller restarted, health ok"
  exit 0
fi
log "seller STILL down after restart attempt"
exit 1
