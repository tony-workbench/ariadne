#!/usr/bin/env bash
# Every check, six at a time, on made-up folders in temporary places.
# Usage: ./verify.sh          what cannot run here is named and does not fail
#        ./verify.sh --all    anything that is skipped fails
# Without -e: a part that fails is counted, and the others still run.
set -uo pipefail
cd "$(dirname "$0")" || exit 1
PY="${PYTHON:-python3}"
ALL="${1:-}"
LOGS="$(mktemp -d "${TMPDIR:-/tmp}/ariadne-verify.XXXXXX")" || exit 1
trap 'rm -r "$LOGS"' EXIT
export ARIADNE_RECORDS="$LOGS/records/backups.jsonl"       # never the list of the person at this computer
NAMES=()
part() {
  while [ "$(jobs -pr | wc -l)" -ge 6 ]; do sleep .2; done
  local name="$1"; shift
  # each part writes its own result: bash can forget the number of a process that ended long ago
  { "$@" >"$LOGS/${#NAMES[@]}" 2>&1; echo "$?" >"$LOGS/${#NAMES[@]}.code"; } &
  NAMES+=("$name")
}
echo "== $("$PY" --version 2>&1)"
part "demo page in a browser"            "$PY" -m unittest tests.test_browser_demo
part "own pages in a browser"            "$PY" -m unittest tests.test_browser_pages
part "a real folder is never changed"    "$PY" -m unittest tests.test_check.NeverChanges tests.test_check.Backups tests.test_check.HonestSpace
part "what can come back"                "$PY" -m unittest tests.test_check.CanComeBack
part "zips read from both ends"         "$PY" -m unittest tests.test_ziphead
part "packages against npm's cache"      "$PY" -m unittest tests.test_npm
part "real npm, projects 1"              "$PY" -m unittest tests.test_real_tools.RealNpm
part "real npm, projects 2"              "$PY" -m unittest tests.test_real_tools.RealNpm1
part "real npm, projects 3"              "$PY" -m unittest tests.test_real_tools.RealNpm2
part "real npm, projects 4"              "$PY" -m unittest tests.test_real_tools.RealNpm3
part "real ditto and unzip"              "$PY" -m unittest tests.test_real_tools.RealZip
part "trials, and what holds them in"   "$PY" -m unittest tests.test_trial
part "150 near misses"                   "$PY" -m unittest tests.test_near_misses
part "its own files, stops and disks"    "$PY" -m unittest tests.test_own_files
part "the page's server"                 "$PY" -m unittest tests.test_server
part "scan, refusals and open files"     "$PY" -m unittest tests.test_scan tests.test_metadata tests.test_in_use
part "read from the disk itself"         "$PY" -m unittest tests.test_disk
part "folders of odd shapes"             "$PY" -m unittest tests.test_shapes
part "still backed up, and the records"  "$PY" -m unittest tests.test_again
part "tested again and brought back"     "$PY" -m unittest tests.test_bring
part "every bit of a small backup"      "$PY" -m unittest tests.test_every_bit
part "packed already, and over 2 GB"      "$PY" -m unittest tests.test_as_it_is
part "backup format and what comes back" "$PY" -m unittest tests.test_archive tests.test_backup_bouncer tests.test_what_differs
part "demo code, download and documents" "$PY" -m unittest tests.test_site tests.test_docs
for set in open blind-1 blind-2 blind-3 blind-4 blind-5 blind-6 blind-7 blind-8 blind-9 blind-10 blind-11 blind-12 blind-13 blind-14; do part "made-up folders, $set" "$PY" bench/run.py "bench/$set.json" --strict; done
PASSED=0; PARTLY=0; SKIPPED=0; FAILED=0
wait
for i in "${!NAMES[@]}"; do
  if [ "$(cat "$LOGS/$i.code" 2>/dev/null)" = 0 ]; then
    RAN="$(sed -nE 's/^Ran ([0-9]+) test.*/\1/p' "$LOGS/$i")"
    LEFT="$(sed -nE 's/^OK \(.*skipped=([0-9]+).*/\1/p' "$LOGS/$i")"
    if [ -z "$LEFT" ]; then
      echo "PASS     ${NAMES[$i]}${RAN:+  $RAN tests}"; PASSED=$((PASSED + 1))
    elif [ "$RAN" -eq "$LEFT" ]; then
      echo "SKIPPED  ${NAMES[$i]}  none of its $RAN tests can run here"; SKIPPED=$((SKIPPED + 1))
    else
      echo "PARTLY   ${NAMES[$i]}  $RAN tests, $LEFT of them cannot run here"; PARTLY=$((PARTLY + 1))
    fi
  else
    echo "FAIL     ${NAMES[$i]}"; cat "$LOGS/$i"; FAILED=$((FAILED + 1))
  fi
done
echo "$PASSED passed, $PARTLY partly, $SKIPPED skipped, $FAILED failed"
if [ "$ALL" = "--all" ]; then FAILED=$((FAILED + PARTLY + SKIPPED)); fi
[ "$FAILED" -eq 0 ]
