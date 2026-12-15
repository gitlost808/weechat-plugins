# -*- coding: utf-8 -*-
"""Checks the /ai undo restore commands against a real WeeChat.

For each scenario (tests/undo_scenarios.py): run some setup commands,
snapshot, run the command under test, snapshot, restore from the difference,
and require that every option, filter and alias is exactly as before. A
setup command or the command under test that fails is a failure too.

Each scenario must run in a fresh WeeChat, so use tests/run_headless.sh,
which sets UNDO_SCENARIO to the scenario number. Without it, all scenarios
run in one session (they share state, so only use that to debug one).
"""

import os
import sys

import weechat

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

weechat.register("undo_check", "x", "1", "MIT", "undo check", "", "")

from ai_lib import snapshot  # noqa: E402
import undo_scenarios  # noqa: E402

def run(command):
    return weechat.command("", command)


def check(index, name, setup, command):
    unique = "u%d" % index
    setup = [line.replace("{u}", unique) for line in setup]
    command = command.replace("{u}", unique)
    for line in setup:
        if run(line) == weechat.WEECHAT_RC_ERROR:
            return "FAIL", name, "setup failed (bad scenario): " + line
    before = snapshot.take()
    if run(command) == weechat.WEECHAT_RC_ERROR:
        return "FAIL", name, "the command failed (bad scenario): " + command
    after = snapshot.take()
    diff = snapshot.changed(before, after)
    if snapshot.is_empty(diff):
        return "FAIL", name, "the command changed nothing (bad scenario?)"
    commands, problems = snapshot.restore_commands(before, after)
    for line in commands:
        line = snapshot.resolve(line)
        if line is not None:
            run(line if line.startswith("/mute ") else "/mute " + line)
    final = snapshot.take()
    wrong = snapshot.mismatches(diff, final)
    leftover = snapshot.changed(before, final)
    detail = "restore: %s" % " | ".join(commands)
    if problems:
        detail += " ; problems: %s" % problems
    if wrong or not snapshot.is_empty(leftover):
        detail += " ; NOT RESTORED: %s" % sorted(
            set(wrong) | {name for kind in snapshot.KINDS
                          for name in leftover[kind]})
        return "FAIL", name, detail
    return "PASS", name, detail


only = os.environ.get("UNDO_SCENARIO")
results = []
for index, scenario in enumerate(undo_scenarios.SCENARIOS):
    if only not in (None, "", str(index)):
        continue
    try:
        results.append(check(index, *scenario))
    except Exception as err:      # report, keep going
        results.append(("FAIL", scenario[0], "exception: %r" % err))
path = os.path.join(weechat.info_get("weechat_data_dir", "")
                    or weechat.info_get("weechat_dir", ""),
                    "undo_check.txt")
with open(path, "w") as out:
    for status, name, detail in results:
        out.write("%s %s -- %s\n" % (status, name, detail))
    out.write("%d/%d passed\n" % (sum(r[0] == "PASS" for r in results),
                                  len(results)))
