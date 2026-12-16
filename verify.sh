#!/usr/bin/env bash
# One command, no account, no network: rebuild the demo in a new temp folder and check
# the whole chain, then the fault table, the agent rules, the screens, the replay, the README
# numbers and the online demo.
# Every step runs even if an earlier one fails; the summary at the end lists each step,
# and any failure exits non-zero. Usage: ./verify.sh   (about 5 minutes)
set -uo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
export PYTHONPATH="$PWD"
export ARIADNE_TEST_CACHE="$(mktemp -d -t ariadne-verify-cache.XXXXXX)"
trap '"$PY" -c "import shutil, sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$ARIADNE_TEST_CACHE" || true' EXIT
echo "== Python: $("$PY" --version 2>&1)"
SUMMARY=()
FAILED=0
step() {  # step "name" command...
  local name="$1"; shift
  echo "== $name"
  if "$@"; then SUMMARY+=("PASS  $name"); else SUMMARY+=("FAIL  $name"); FAILED=$((FAILED + 1)); fi
}
step "1/5 Chain (plan p.11): generate, change word, refuse old, trial restore, clean, reopen offline" \
  "$PY" demo/verify_chain.py
step "2/5 Fault table (p.9), agent rules (p.6), scan refusals (p.7), counterexample (p.5), comparison (p.8)" \
  "$PY" -m unittest tests.test_faults tests.test_agent tests.test_scan tests.test_counterexample tests.test_compare
step "3/5 Screens (p.3): type sizes, one main action, no CJK, nothing loaded from the internet" \
  "$PY" -m unittest tests.test_static
step "4/5 The 60-second flow end to end through the stage (3 rounds, random words)" \
  env ARIADNE_E2E_ROUNDS="${ARIADNE_E2E_ROUNDS:-3}" "$PY" -m unittest tests.test_e2e
step "5/5 README numbers match the evidence, links exist, no keys; the online demo builds" \
  "$PY" -m unittest tests.test_readme tests.test_pages
echo "== Summary"
printf '%s\n' "${SUMMARY[@]}"
if [ "$FAILED" -eq 0 ]; then echo "ALL CHECKS PASSED (${#SUMMARY[@]})"; else echo "== $FAILED of ${#SUMMARY[@]} step(s) failed."; exit 1; fi
