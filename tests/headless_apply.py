# -*- coding: utf-8 -*-
"""End-to-end check of /ai apply and /ai undo in a real WeeChat: apply
proposals of every kind, undo them, and require everything to be as before.

    d=$(mktemp -d)
    LC_ALL=C.UTF-8 weechat-headless -d "$d" -r \
      "/python load $PWD/tests/headless_apply.py;/wait 1 /quit"
    cat "$d/apply_check.txt"
"""

import os
import sys

import weechat

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

weechat.register("apply_check", "x", "1", "MIT", "apply check", "", "")


def buffer_input_cb(data, buffer, input_data):      # for the "ai" buffer
    return weechat.WEECHAT_RC_OK


def buffer_close_cb(data, buffer):
    return weechat.WEECHAT_RC_OK


from ai_lib import config_assistant, snapshot  # noqa: E402
from ai_lib.state import history, proposals, undo_stack  # noqa: E402

printed = []
for attr in ("prnt", "prnt_date_tags"):
    original = getattr(weechat, attr)
    setattr(weechat, attr, (lambda orig: lambda *a: (
        printed.append(a[-1]), orig(*a))[1])(original))

COMMANDS = [
    "/set irc.look.smart_filter off",
    "/set weechat.look.buffer_time_format %H",
    "/alias add zz /print A",
    "/alias del j",
    "/key bind meta-q /print Q",
    "/key bind meta-x /print K",
    "/filter add ff * irc_join,irc_part x",
    "/bar add mybar window,active top 1 0 [time],buffer_name",
    "/bar hide buflist",
    "/proxy add px socks5 127.0.0.1 1080 me",
    "/color alias 100 red",
    '/trigger add ai_t signal buffer_opened "" "" "/print hi"',
    "/ignore add nasty",
    "/set weechat.notify.irc.libera.#chan none",
]

lines = []
before = snapshot.take()
proposals[:] = [{"command": c, "explanation": "", "applied": False}
                for c in COMMANDS]
config_assistant.apply_proposals("all")
after = snapshot.take()
applied = sum(p["applied"] for p in proposals)
lines.append("%s all %d proposals applied (%d)" % (
    "PASS" if applied == len(COMMANDS) else "FAIL", len(COMMANDS), applied))
note = history[-1]["content"] if history else ""
expected = ("trigger ai_t added", "ignore ^nasty$", "weechat.notify.irc.libera.#chan: (none) -> none")
missing = [e for e in expected if e not in note]
lines.append("%s the model's note names the resulting state%s" % (
    "PASS" if "Resulting changes" in note and not missing else "FAIL",
    "" if not missing else ": missing %s in %s" % (missing, note[:300])))
lines.append("%s one undo step with %d records" % (
    "PASS" if len(undo_stack) == 1 and len(undo_stack[0]) == len(COMMANDS)
    else "FAIL", len(undo_stack[0]) if undo_stack else 0))
lines.append("%s state changed by apply" % (
    "PASS" if not snapshot.is_empty(snapshot.changed(before, after))
    else "FAIL"))

del printed[:]
config_assistant.undo_apply()
final = snapshot.take()
leftover = snapshot.changed(before, final)
lines.append("%s undo restored everything%s" % (
    "PASS" if snapshot.is_empty(leftover) else "FAIL",
    "" if snapshot.is_empty(leftover) else ": %s" % sorted(
        set(leftover["options"]) | set(leftover["filters"]))))
text = "\n".join(printed)
lines.append("%s %d 'undid' lines, no 'could not'" % (
    "PASS" if text.count("undid ") == len(COMMANDS)
    and "could not" not in text else "FAIL", text.count("undid ")))
lines.append("%s undo stack empty afterwards" % (
    "PASS" if not undo_stack else "FAIL"))
# two applies undone in reverse: /ignore del takes a number, and undoing the
# second one puts an ignore back at the end of the list, so the number the
# first apply recorded is no longer right
for command in ("/ignore add keep1", "/ignore add keep2"):
    weechat.command("", command)
start = snapshot.take()
for command in ("/ignore add keepX", "/ignore del 1"):
    proposals[:] = [{"command": command, "explanation": "", "applied": False}]
    config_assistant.apply_proposals("all")
config_assistant.undo_apply()
config_assistant.undo_apply()
end = snapshot.take()
lines.append("%s two applies undone in reverse (ignores renumbered)%s" % (
    "PASS" if end["ignores"].keys() == start["ignores"].keys() else "FAIL",
    "" if end["ignores"].keys() == start["ignores"].keys()
    else ": %s vs %s" % (list(end["ignores"]), list(start["ignores"]))))

path = os.path.join(weechat.info_get("weechat_data_dir", "")
                    or weechat.info_get("weechat_dir", ""), "apply_check.txt")
with open(path, "w") as out:
    out.write("\n".join(lines) + "\n")
    out.write("--- printed by undo\n" + text + "\n")
