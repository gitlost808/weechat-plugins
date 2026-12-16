#!/bin/bash
# /ai config -> /ai apply -> follow-up, through the real hook_url path in a
# headless WeeChat (throwaway directory) against tests/fake_api.py. Checks that
# the first change was applied, that the follow-up request carried the result
# and that the second proposal was applied too.
set -u
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
python3 tests/fake_api.py 18767 "$tmp/req.log" & server=$!
trap 'kill $server 2>/dev/null; rm -rf "$tmp"' EXIT
sleep 1
LC_ALL=C.UTF-8 timeout 60 weechat-headless -d "$tmp/w" -r "/python load $PWD/ai.py;/set plugins.var.python.ai.base_url http://127.0.0.1:18767/v1;/ai config make it less cluttered;/wait 3 /ai apply all;/wait 6 /ai config a bit tighter;/wait 9 /ai apply all;/wait 12 /quit" >/dev/null 2>&1
log=$(cut -f2- "$tmp"/w/logs/python.ai.weechatlog)
fail=0
check() { if grep -q -- "$2" <<<"$3"; then echo "PASS $1"; else echo "FAIL $1"; fail=1; fi; }
applied=$(grep -c "ran 1 command, undo with" <<<"$log")
if [ "$applied" = 2 ]; then echo "PASS both changes applied"; else echo "FAIL $applied of 2 changes applied"; fail=1; fi
if grep -q "failed:" <<<"$log"; then echo "FAIL a command failed"; fail=1; else echo "PASS no command failed"; fi
check "follow-up carried the result" "Resulting changes: irc.look.smart_filter: on -> off" "$(cat "$tmp/req.log")"
saved=$(cat "$tmp/w/irc.conf" 2>/dev/null)
check "smart_filter saved as off" "^smart_filter = off" "$saved"
check "nick_completion_smart saved as off" "^nick_completion_smart = off" "$saved"
exit $fail
