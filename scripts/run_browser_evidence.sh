#!/usr/bin/env bash
# Run every browser check and collect its screenshots as review evidence.
#
#   PYTHONPATH=. scripts/run_browser_evidence.sh [OUT_DIR]
#
# Writes OUT_DIR/summary.tsv (script, exit code, status), OUT_DIR/logs/<script>.log
# and all screenshots into OUT_DIR. Every check runs and screenshots are
# collected either way.
#
# KNOWN_FAILURES lists checks that already fail on main, each with its issue:
#   KNOWN_FAILURES="phone_layout=#149 coach=#150"
# A listed check that fails is reported as KNOWN and does not fail the run; a
# listed check that passes fails the run, so the entry gets removed. Any other
# failure fails the run.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
OUT="${1:-artifacts/browser}"
PY="${PYTHON:-python}"
SHARED_PORT="${SHARED_PORT:-8870}"
PER_CHECK_TIMEOUT="${PER_CHECK_TIMEOUT:-600}"
KNOWN_FAILURES="${KNOWN_FAILURES:-}"

known_issue() {
  local entry
  for entry in $KNOWN_FAILURES; do
    if [ "${entry%%=*}" = "$1" ]; then echo "${entry#*=}"; return 0; fi
  done
  return 1
}

mkdir -p "$OUT/logs" .shots
: > "$OUT/summary.tsv"
failed=0

run_check() {
  local name="$1"; shift
  local code=0
  timeout "$PER_CHECK_TIMEOUT" "$PY" "$@" > "$OUT/logs/$name.log" 2>&1 || code=$?
  local issue status
  issue="$(known_issue "$name")" || issue=""
  if [ "$code" -eq 0 ] && [ -z "$issue" ]; then
    status=PASS
  elif [ "$code" -eq 0 ]; then
    status="FIXED: remove from KNOWN_FAILURES ($issue)"; failed=1
  elif [ -n "$issue" ]; then
    status="KNOWN ($issue)"
  else
    status=FAIL; failed=1
  fi
  printf '%s\t%s\t%s\n' "$name" "$code" "$status" >> "$OUT/summary.tsv"
  echo "$status $name (exit $code)"
  if [ "$code" -ne 0 ]; then tail -n 15 "$OUT/logs/$name.log"; fi
}

# Checks that start their own server.
run_check phone_layout scripts/check_phone_layout.py --screenshot-prefix "$OUT/phone"
run_check attack_defense tests/check_attack_defense_browser.py
run_check tile_score tests/check_tile_score_browser.py --shots "$OUT/tile-score"
run_check deal_setup tests/check_deal_setup_browser.py
run_check theme_switch tests/check_theme_switch_browser.py
run_check coach tests/check_coach_browser.py
run_check lessons tests/check_lessons_browser.py

# Checks that expect a running server share one.
"$PY" -m uvicorn server.api:app --host 127.0.0.1 --port "$SHARED_PORT" \
  > "$OUT/logs/shared-server.log" 2>&1 &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null' EXIT
for _ in $(seq 1 60); do
  "$PY" - "$SHARED_PORT" <<'EOF' && break
import sys, urllib.request
try:
    urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/", timeout=1)
except Exception:
    sys.exit(1)
EOF
  sleep 0.5
done

run_check hand_review tests/check_hand_review_browser.py --port "$SHARED_PORT" --shots "$OUT/hand-review"
run_check side_seats tests/check_side_seats_browser.py --port "$SHARED_PORT" --shots "$OUT/side-seats"
run_check opp_info_press tests/check_opp_info_press_browser.py --port "$SHARED_PORT"

# Collect screenshots written to fixed locations by the scripts themselves.
mkdir -p "$OUT/shots"
cp .shots/*.png "$OUT/shots/" 2>/dev/null || true
cp /tmp/lesson-danger-*.png "$OUT/shots/" 2>/dev/null || true

echo "--- summary ($OUT/summary.tsv)"
cat "$OUT/summary.tsv"
exit "$failed"
