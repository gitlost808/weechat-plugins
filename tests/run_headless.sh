#!/bin/sh
# Runs the checks that need a real WeeChat (weechat-headless), each in its own
# throwaway directory so nothing leaks between them:
#   - one fresh WeeChat per scenario of tests/undo_scenarios.py
#   - tests/headless_apply.py (/ai apply and /ai undo end to end)
# Prints one PASS/FAIL line per check and exits 1 if anything failed.
cd "$(dirname "$0")/.." || exit 1
out=$(mktemp)
count=$(python3 -c 'import sys; sys.path.insert(0, "tests"); import undo_scenarios; print(len(undo_scenarios.SCENARIOS))')

run() {  # run <script> <result file name> [env assignment]
    d=$(mktemp -d)
    env $3 LC_ALL=C.UTF-8 timeout 60 weechat-headless -d "$d" -r \
        "/python load $PWD/tests/$1;/wait 1 /quit" >/dev/null 2>&1
    if [ -f "$d/$2" ]; then
        grep -E '^(PASS|FAIL)' "$d/$2" >> "$out"
    else
        echo "FAIL $1 $3 -- no result file (script did not load?)" >> "$out"
    fi
    rm -rf "$d"
}

i=0
while [ "$i" -lt "$count" ]; do
    run headless_undo.py undo_check.txt "UNDO_SCENARIO=$i"
    i=$((i + 1))
done
run headless_apply.py apply_check.txt ""

cut -c1-150 "$out"
echo "$(grep -c '^PASS' "$out") passed, $(grep -c '^FAIL' "$out") failed"
! grep -q '^FAIL' "$out"
