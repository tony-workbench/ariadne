#!/bin/bash
# Run on the owner's Mac only after the owner says yes. Needs: macOS Python 3.9+ (/usr/bin/python3 is
# fine) and Google Chrome. Uses no network and no account. Writes everything to
# evidence/mac-run/ and prints one summary line per step.
#   1. preflight: Python version, Chrome, free disk, free port
#   2. ./verify.sh with the Mac's own Python (chain, faults, agent, screens rules, e2e, README numbers, online demo)
#   3. demo/screens.py: real Chrome, page at 1440 x 900 (screenshots) and 1440 x 813 (measured),
#      every frame checked for size rules, cut or overlapping text, broken pictures
# Every step runs; failures are listed at the end. Exit 0 only if everything passed.
set -uo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
OUT="evidence/mac-run"
mkdir -p "$OUT"
LOG="$OUT/run.log"
: > "$LOG"
say() { echo "$*" | tee -a "$LOG"; }
fail=0

say "== Ariadne Mac run $(date -u +%Y-%m-%dT%H:%M:%SZ) on $(uname -s) $(uname -r)"
say "== 1/3 preflight"
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>>"$LOG"; then
  say "FAIL python: need Python 3.9 or newer ($("$PY" --version 2>&1))"; exit 2
fi
say "PASS python: $("$PY" --version 2>&1)"
if [ ! -x "$CHROME" ]; then say "FAIL chrome: not found at $CHROME (set CHROME=...)"; exit 2; fi
say "PASS chrome: $CHROME"
free_kb=$(df -Pk . | awk 'NR==2 {print $4}')
if [ "${free_kb:-0}" -lt 2097152 ]; then say "FAIL disk: less than 2 GiB free here"; exit 2; fi
say "PASS disk: $((free_kb / 1048576)) GiB free"
if "$PY" -c 'import socket,sys; s=socket.socket(); s.bind(("127.0.0.1",0)); s.close()' 2>>"$LOG"; then
  say "PASS loopback port"
else
  say "FAIL loopback port"; exit 2
fi

say "== 2/3 verify.sh"
if PYTHON="$PY" ./verify.sh >>"$LOG" 2>&1; then say "PASS verify.sh"; else say "FAIL verify.sh (see $LOG)"; fail=1; fi
sed -n '/^== Summary/,$p' "$LOG" | tail -n 6

say "== 3/3 real browser screens"
if "$PY" demo/screens.py --chrome "$CHROME" --out "$OUT/screens" >>"$LOG" 2>&1; then
  say "PASS screens: $(grep -c '"png"' "$OUT/screens/report.json") frames at 1440 x 900 and 813"
  # README first screen (plan p.11): local new word, remote old word, restored new word
  IMG="$OUT/readme-img"; mkdir -p "$IMG"
  cp "$OUT/screens/live-saved.png" "$IMG/local.png"
  cp "$OUT/screens/live-route_failed.png" "$IMG/remote.png"
  cp "$OUT/screens/live-reopened.png" "$IMG/restored.png"
  if command -v sips >/dev/null 2>&1; then for f in "$IMG"/*.png; do sips -Z 720 "$f" >/dev/null 2>&1; done; fi
  printf '%s\n' "local.png, remote.png, restored.png: screenshots of a live run in Google Chrome on macOS" \
    "($(date -u +%Y-%m-%d), demo/screens.py via run_on_mac.sh), simulated model, synthetic demo data," \
    "1440 x 900 resized to 720 px wide." > "$IMG/SOURCE.txt"
  say "PASS readme images: $IMG (copy to docs/img/ to use them)"
else
  say "FAIL screens (see $OUT/screens/report.json)"; fail=1
  grep -E '^(FAIL|STOPPED)' "$LOG" | tail -n 30
fi
say "== done: $([ $fail -eq 0 ] && echo 'all passed' || echo 'something failed')"
exit $fail
