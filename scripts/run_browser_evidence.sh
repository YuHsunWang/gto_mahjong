#!/usr/bin/env bash
# Run every browser check and collect its screenshots as review evidence.
#
#   PYTHONPATH=. scripts/run_browser_evidence.sh [OUT_DIR]
#
# Writes OUT_DIR/summary.tsv (script, exit code, status), OUT_DIR/logs/<script>.log
# and all screenshots into OUT_DIR. Every check runs and screenshots are
# collected either way.
#
# scripts/browser_known_failures.tsv lists check, issue and Bash extended regex.
# Exit 1 is KNOWN only when every failure detail matches and at least one
# exists. A listed pass fails the run until the entry is removed.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
OUT="${1:-artifacts/browser}"
PY="${PYTHON:-python}"
SHARED_PORT="${SHARED_PORT:-8870}"
PER_CHECK_TIMEOUT="${PER_CHECK_TIMEOUT:-600}"
KNOWN_FILE="${KNOWN_FILE:-scripts/browser_known_failures.tsv}"
[[ -r "$KNOWN_FILE" ]] || { echo "Cannot read $KNOWN_FILE" >&2; exit 1; }

matches_failure() {
  local log="$1" regex="$2" line found=0
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" =~ FAIL|Error:|Exception: ]] || continue
    [[ "$line" =~ $regex ]] || return 1
    # The aggregate phone verdict alone cannot identify the failing route.
    [[ "$line" == "Phone themes: FAIL ("* ]] || found=1
  done < "$log"
  [[ "$found" == 1 ]]
}

mkdir -p "$OUT/logs" .shots
: > "$OUT/summary.tsv"
failed=0

run_check() {
  local name="$1"; shift
  local code=0
  timeout "$PER_CHECK_TIMEOUT" "$PY" "$@" > "$OUT/logs/$name.log" 2>&1 || code=$?
  local check issue regex status
  if [ "$code" -eq 0 ]; then status=PASS; else status=FAIL; fi
  while IFS=$'\t' read -r check issue regex; do
    [[ "$check" == "$name" ]] || continue
    if [ "$code" -eq 0 ]; then
      status="FIXED: remove the entry from $KNOWN_FILE ($issue)"
    elif [ "$code" -eq 1 ] && [[ -n "$regex" ]] && matches_failure "$OUT/logs/$name.log" "$regex"; then
      status="KNOWN ($issue)"
    fi
    break
  done < "$KNOWN_FILE"
  [[ "$status" == FAIL || "$status" == FIXED:* ]] && failed=1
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
run_check win_choice tests/check_win_choice_browser.py
run_check motion tests/check_motion_browser.py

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

# Collect screenshots written to fixed locations by the scripts themselves.
mkdir -p "$OUT/shots"
cp .shots/*.png "$OUT/shots/" 2>/dev/null || true
cp /tmp/lesson-danger-*.png "$OUT/shots/" 2>/dev/null || true

echo "--- summary ($OUT/summary.tsv)"
cat "$OUT/summary.tsv"
exit "$failed"
