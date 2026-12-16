"""/ai config: the model looks up options and proposes commands."""

import json
import re

import weechat

from ai_lib import snapshot, state, summary
from ai_lib.api import send_request
from ai_lib.readers import changed_options, list_setup
from ai_lib.safety import (check_command, option_info, read_option,
                           shown_value)
from ai_lib.state import (history, opt, opt_int, proposals, undo_stack)
from ai_lib.ui import get_buffer, print_error, print_lines, strip_quotes


MAX_TOOL_CHARS = 6000
MAX_SEARCH_RESULTS = 25


NO_TOOLS_NOTE = (" The user's server has no tool support: relevant options "
                 "are listed in the question. Put suggested commands in a "
                 "``` block, one per line.")

CONFIG_TOOLS = [
    {"type": "function", "function": {
        "name": "search_options",
        "description": "Find WeeChat options. query: words matched against "
                       "option names and descriptions (e.g. \"join "
                       "filter\"), or a mask with * (e.g. \"irc.look.*\").",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_option",
        "description": "Type, current value, default, allowed range and "
                       "description of one option, by full name.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "get_help",
        "description": "Help text (like /help <command>) of a WeeChat "
                       "command, e.g. \"filter\".",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "list_setup",
        "description": "What the user has set up now, to check before "
                       "proposing changes: filters, bars (with items and "
                       "position), aliases (including WeeChat's own "
                       "defaults), keys (only those the user added or "
                       "changed), triggers or ignores (numbered, as "
                       "/ignore del needs).",
        "parameters": {"type": "object", "properties": {
            "what": {"type": "string",
                     "enum": ["filters", "bars", "aliases", "keys",
                              "triggers", "ignores"]}},
            "required": ["what"]}}},
    {"type": "function", "function": {
        "name": "changed_options",
        "description": "Options the user changed from their default, "
                       "matching a mask with * (e.g. \"buflist.*\", "
                       "\"irc.look.*\"; empty = all).",
        "parameters": {"type": "object", "properties": {
            "mask": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "propose_commands",
        "description": "Show commands to the user, who decides whether to "
                       "run them. Commands are checked first; fix the "
                       "rejected ones and call again.",
        "parameters": {"type": "object", "properties": {
            "commands": {"type": "array", "items": {
                "type": "object", "properties": {
                    "command": {"type": "string",
                                "description": "e.g. /set irc.look.x on"},
                    "explanation": {"type": "string"}},
                "required": ["command"]}}}, "required": ["commands"]}}},
]


def search_options(query):
    """Return (best matches, number of matches) for words or a * mask."""
    mask, words = "*", [w for w in re.split(r"[\s_.]+", query.lower())
                        if len(w) > 1]
    if "*" in query:
        mask, words = query.strip(), []
    il = weechat.infolist_get("option", "", mask)
    hits = []
    while il and weechat.infolist_next(il):
        name = weechat.infolist_string(il, "full_name")
        score = 1
        if words:
            description = weechat.infolist_string(il, "description").lower()
            score = sum(2 if w in name else 1
                        for w in words if w in name or w in description)
        if score:
            hits.append((-score, len(name), read_option(il)))
    if il:
        weechat.infolist_free(il)
    hits.sort(key=lambda hit: hit[:2])
    return [hit[2] for hit in hits[:MAX_SEARCH_RESULTS]], len(hits)


def format_option(option, full=False):
    text = "%s (%s) = %s [default: %s]" % (
        option["name"], option["type"], shown_value(option),
        shown_value(option, "default"))
    if option["values"]:
        text += " values: %s" % option["values"]
    elif option["type"] == "integer":
        text += " range: %d..%d" % (option["min"], option["max"])
    description = option["description"]
    if description:
        text += " - " + (description if full else description[:150])
    return text


def search_result(query):
    hits, total = search_options(query)
    if not hits:
        return "no option matches"
    lines = [format_option(option) for option in hits]
    if total > len(hits):
        lines.append("(%d more matches, be more specific)"
                     % (total - len(hits)))
    return "\n".join(lines)


def help_result(command):
    command = command.strip().lstrip("/").lower()
    il = weechat.infolist_get("hook", "", "command")
    found, names = [], []
    while il and weechat.infolist_next(il):
        name = weechat.infolist_string(il, "command")
        if name == command:
            found = [weechat.string_remove_color(
                weechat.infolist_string(il, key), "")
                for key in ("description", "args", "args_description")]
        elif command and command in name:
            names.append(name)
    if il:
        weechat.infolist_free(il)
    if not found:
        return "no command /%s%s" % (
            command, "; similar: " + " ".join(names[:20]) if names else "")
    return "/%s: %s\nArguments: %s\n%s" % ((command,) + tuple(found))


def add_proposal(request, command, explanation):
    """Check a proposed command; return the reason it was refused or None."""
    command, reason = check_command(command)
    if reason is None and command not in (
            p["command"] for p in request["proposals"]):
        request["proposals"].append({"command": command,
                                     "explanation": explanation,
                                     "applied": False})
    return reason


def propose_result(request, args):
    results = []
    commands = args.get("commands")
    for item in commands if isinstance(commands, list) else []:
        item = item if isinstance(item, dict) else {"command": str(item)}
        command = str(item.get("command", ""))
        reason = add_proposal(request, command,
                              str(item.get("explanation", "")))
        results.append("%s: %s" % (command, "accepted" if reason is None
                                   else "REJECTED, %s" % reason))
    if not results:
        return "no commands given"
    return "\n".join(results) + ("\nAccepted commands are shown to the user, "
                                 "who decides. Fix rejected ones, else "
                                 "briefly summarize and stop.")


def run_tool(call, request):
    """Run a tool call from the model; return the result text."""
    function = call.get("function") or {}
    name = function.get("name", "")
    try:
        args = json.loads(function.get("arguments") or "{}")
        if not isinstance(args, dict):
            raise ValueError
    except ValueError:
        return "arguments are not a JSON object"
    if name == "propose_commands":
        note = "checking proposed commands"
    else:
        note = "looking up: %s %s" % (name, " ".join(
            str(v) for v in args.values() if isinstance(v, str)))
    print_lines(get_buffer(), " \t" + weechat.color("darkgray"), note)
    if name == "search_options":
        result = search_result(str(args.get("query", "")))
    elif name == "get_option":
        option = option_info(str(args.get("name", "")))
        result = format_option(option, True) if option else "no such option"
    elif name == "get_help":
        result = help_result(str(args.get("command", "")))
    elif name == "list_setup":
        result = list_setup(str(args.get("what", "")))
    elif name == "changed_options":
        result = changed_options(str(args.get("mask", "")))
    elif name == "propose_commands":
        result = propose_result(request, args)
    else:
        result = "unknown tool %s" % name
    return result[:MAX_TOOL_CHARS]


def config_system(tools):
    return "%s WeeChat version: %s.%s" % (
        opt("config_prompt"), weechat.info_get("version", ""),
        "" if tools else NO_TOOLS_NOTE)


# an answer that says it will propose something (or asks leave to) instead
# of doing it
PROMISE_IN_TEXT = re.compile(
    r"(?i)\bI(?:'ll| will| would) (?:now )?propose\b|\bI propose\b"
    r"|\bwould you like (?:me )?to (?:proceed|propose)\b"
    r"|\bshall I (?:proceed|propose)\b")
# a command from the allowed set written out in an answer
COMMAND_IN_TEXT = re.compile(
    r"(?m)(?:^|\s)/(?:set|unset|key|filter|bar|alias|proxy|color|trigger"
    r"|ignore)\s")


# at the round limit the model is made to call propose_commands once
FORCE_PROPOSE = {"type": "function", "function": {"name": "propose_commands"}}


def send_config(request):
    tools = request["tools"]
    send_request(request["messages"], request, get_buffer(),
                 system=config_system(tools),
                 tools=CONFIG_TOOLS if tools else None,
                 tool_choice=FORCE_PROPOSE if request.get("forced") is True
                 else None)


def config(args):
    buffer = get_buffer()
    question = strip_quotes(args)
    if not question:
        print_error(buffer, "missing request, usage: /ai config <request>")
        return
    print_lines(buffer, weechat.color("chat_nick_self") + "you\t", question)
    tools = opt("config_tools") == "on"
    content = question
    if not tools:
        hits, _ = search_options(question)
        if hits:
            content = "Possibly relevant options:\n%s\n\nRequest: %s" % (
                "\n".join(format_option(option) for option in hits),
                question)
    # tool calls and results are not kept in the history, only the answer
    user_message = {"role": "user", "content": content}
    max_history = opt_int("max_history")
    messages = (history[-max_history:] if max_history else []) \
        + [user_message]
    send_config({"config": True, "user_message": user_message,
                 "generation": state.generation, "messages": messages,
                 "tools": tools, "rounds": 0, "proposals": []})


def config_reply(request, message):
    """Handle a reply: run its tool calls, or show the final answer."""
    calls = message.get("tool_calls") or []
    forced = request.get("forced") is True
    if forced:
        request["forced"] = "done"          # one forced request only
    limit = request["rounds"] >= max(1, opt_int("config_max_rounds"))
    if calls and limit and not request.get("forced"):
        # too many lookups and no proposal: ask for the proposal itself
        request["forced"] = True
        request["messages"].append({"role": "assistant",
                                    "content": message.get("content"),
                                    "tool_calls": calls})
        for call in calls:
            request["messages"].append({
                "role": "tool", "tool_call_id": call.get("id", ""),
                "content": "round limit reached: no more lookups, call "
                           "propose_commands now with what you have"})
        print_lines(get_buffer(), " \t" + weechat.color("darkgray"),
                    "round limit reached, asking the model to propose now")
        send_config(request)
        return
    if calls and (not limit or (forced and all(
            call.get("function", {}).get("name") == "propose_commands"
            for call in calls))):
        request["rounds"] += 1
        request["messages"].append({"role": "assistant",
                                    "content": message.get("content"),
                                    "tool_calls": calls})
        for call in calls:
            request["messages"].append({"role": "tool",
                                        "tool_call_id": call.get("id", ""),
                                        "content": run_tool(call, request)})
        send_config(request)
        return

    buffer = get_buffer()
    answer = message.get("content") or ""
    if calls:
        print_error(buffer, "stopped after too many tool-calling rounds "
                    "(config_max_rounds)")
    if answer.strip():
        print_lines(buffer, weechat.color("chat_nick_other") + "ai\t",
                    answer)
    if not request["tools"]:
        in_block = False
        for line in answer.splitlines():
            line = line.strip()
            if line.startswith("```"):
                in_block = not in_block
            elif in_block and line.startswith("/"):
                reason = add_proposal(request, line, "")
                if reason:
                    print_error(buffer, "%s: %s" % (line, reason))
    if request["generation"] != state.generation:
        return
    if (request["tools"] and not request["proposals"]
            and not request.get("nudged")
            and (COMMAND_IN_TEXT.search(answer)
                 or PROMISE_IN_TEXT.search(answer))):
        # some models describe or announce the commands instead of calling
        # propose_commands, which leaves nothing to review and apply: ask
        # once for the real call
        request["nudged"] = True
        request["messages"] += [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": "You listed commands in text, but "
             "nothing can be reviewed or applied until you call "
             "propose_commands. Call it now with exactly those commands."}]
        print_lines(buffer, " \t" + weechat.color("darkgray"),
                    "the model did not propose its commands, "
                    "asking it to propose them")
        send_config(request)
        return
    if request["proposals"]:
        proposals[:] = request["proposals"]
        yellow = " \t" + weechat.color("yellow")
        print_lines(buffer, yellow, "proposed commands: run them with "
                    "/ai apply [all|<n>...], drop them with /ai reject; "
                    "/ai undo reverts an apply")
        for number, proposal in enumerate(proposals, 1):
            text = "%d. %s" % (number, proposal["command"])
            if proposal["explanation"]:
                text += "  # " + proposal["explanation"]
            print_lines(buffer, yellow, text)
    history.append(request["user_message"])
    history.append({"role": "assistant", "content": answer})
    del history[:-opt_int("max_history") or len(history)]


def apply_proposals(args):
    buffer = get_buffer()
    tokens = [t for t in re.split(r"[\s,]+", args.strip().lower()) if t]
    if not proposals:
        print_error(buffer, "no proposed commands, ask with /ai config")
        return
    if not tokens or tokens == ["all"]:
        chosen = list(range(1, len(proposals) + 1))
    elif all(t.isdigit() and 1 <= int(t) <= len(proposals) for t in tokens):
        chosen = [int(t) for t in tokens]
    else:
        print_error(buffer, "usage: /ai apply [all|<number>...] "
                    "(1-%d)" % len(proposals))
        return

    undo, notes, results, already = [], [], [], 0
    state_before = snapshot.take()
    for number in chosen:
        proposal = proposals[number - 1]
        if proposal["applied"]:
            already += 1
            continue
        # settings may have changed since the proposal
        command, reason = check_command(proposal["command"])
        if reason:
            print_error(buffer, "%d. not run: %s" % (number, reason))
            continue
        result = weechat.command(buffer, command)
        # what the command changed, even if it failed half way
        state_after = snapshot.take()
        diff = snapshot.changed(state_before, state_after)
        if not snapshot.is_empty(diff):
            restore, problems = snapshot.restore_commands(state_before,
                                                          state_after)
            undo.append({"command": command, "restore": restore,
                         "problems": problems, "expected": diff})
        results += summary.describe(state_before, state_after)
        state_before = state_after
        if result == weechat.WEECHAT_RC_ERROR:
            print_error(buffer, "%d. failed: %s" % (number, command))
            notes.append("failed: " + command)
            continue
        proposal["applied"] = True
        notes.append("ran: " + command)
    if not notes:
        if already:
            print_error(buffer, "already applied: undo them with /ai undo "
                        "to apply again")
        return
    if undo:
        undo_stack.append(undo)
    weechat.prnt(buffer, "%sran %d command%s%s. Changes are written to disk "
                 "on exit or with /save." % (
                     weechat.prefix("network"), len(notes),
                     "" if len(notes) == 1 else "s",
                     ", undo with /ai undo" if undo else ""))
    note = "I applied your proposals. " + "; ".join(notes)
    if results:
        note += ". Resulting changes: " + "; ".join(summary.limited(results))
    history.append({"role": "user", "content": note})
    del history[:-opt_int("max_history") or len(history)]


def undo_apply():
    buffer = get_buffer()
    if not undo_stack:
        print_error(buffer, "nothing to undo")
        return
    steps = undo_stack.pop()
    for record in reversed(steps):
        for command in record["restore"]:
            command = snapshot.resolve(command)
            if command is None:                     # already gone
                continue
            # muted: restoring a proxy password would otherwise print it
            weechat.command(buffer, command if command.startswith("/mute ")
                            else "/mute " + command)
        # check against the real state instead of trusting the commands
        wrong = snapshot.mismatches(record["expected"], snapshot.take())
        if wrong:
            print_error(buffer, "could not fully undo %s: %s still differ"
                        % (record["command"], ", ".join(wrong)))
        else:
            weechat.prnt(buffer, "%sundid %s" % (weechat.prefix("network"),
                                                 record["command"]))
        for problem in record["problems"]:
            print_error(buffer, "%s: %s" % (record["command"], problem))
        # the proposal can be applied again, and the model should know
        for proposal in proposals:
            if proposal["command"] == record["command"]:
                proposal["applied"] = False
    history.append({"role": "user", "content": "I undid these changes "
                    "again: " + "; ".join(r["command"] for r in steps)})
    del history[:-opt_int("max_history") or len(history)]
