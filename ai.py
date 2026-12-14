# -*- coding: utf-8 -*-
#
# ai.py - ask an AI (OpenAI-compatible chat completions API) from WeeChat
#
# See /help ai and README.md for usage and setup.

import json
import os
import re
import time

import weechat

BUFFER_NAME = "ai"

OPTIONS = {
    "api_key": ("", "API key, evaluated (e.g. ${sec.data.ai_key}); "
                    "may be empty for local servers"),
    "model": ("gpt-4o-mini", "model name"),
    "base_url": ("https://api.openai.com/v1",
                 "base URL of the OpenAI-compatible API"),
    "system_prompt": ("You are a helpful assistant used from the WeeChat IRC "
                      "client. Answer concisely in plain text without "
                      "markdown.", "system prompt (empty = none)"),
    "timeout": ("60", "request timeout in seconds"),
    "max_history": ("20", "previous messages sent as context (0 = none)"),
    "context_lines": ("50", "default number of lines for /ai ask -b and "
                            "/ai summarize"),
    "summary_prompt": ("Summarize the following chat concisely: the main "
                       "topics, questions and decisions, and who was "
                       "involved. Use a few short lines of plain text.",
                       "instruction sent by /ai summarize"),
    "config_prompt": ("You help the user configure the WeeChat IRC client. "
                      "Never guess option names or values: look them up "
                      "with the tools. You cannot change anything "
                      "yourself: to suggest changes, call propose_commands "
                      "once with all commands; the user reviews and applies "
                      "them. Only propose /set, /unset, /key, /filter, "
                      "/bar, /alias, /proxy and /color commands. Never ask "
                      "for passwords or keys. Answer concisely in plain "
                      "text without markdown.",
                      "system prompt of /ai config"),
    "config_tools": ("on", "on: the model looks up options itself (needs an "
                           "API with tool calling); off: matching options "
                           "are attached to the request instead"),
    "config_max_rounds": ("5", "most tool-calling rounds per /ai config "
                               "request"),
    "config_reasoning_effort": ("", "reasoning_effort sent with /ai config "
                                    "requests, e.g. none; empty = not sent "
                                    "until the API refuses tools together "
                                    "with reasoning, then none"),
}

# files attached with -f are cut off after this many characters
MAX_FILE_CHARS = 50000

ASK_USAGE = "/ai ask [-b <buffer>] [-n <lines>] [-f <file>] <question>"

# summary notices are not logged and never fed back into a summary
SUMMARY_TAGS = "ai_summary,no_highlight,notify_none,no_log"

# a leading flag and its value: "quoted", 'quoted' or a run of non-spaces
FLAG_RE = re.compile(r"\s*(-[bnf])\s+(\"[^\"]*\"|'[^']*'|\S+)")

# /ai config: commands the model may propose (checked again on apply)
CONFIG_COMMANDS = ("set", "unset", "key", "filter", "bar", "alias", "proxy",
                   "color")
# options the model may neither change nor see values of
SENSITIVE_RE = re.compile(r"password|passwd|passphrase|secret|token|api_key"
                          r"|sasl_key|_key$|\.command$", re.I)
# options it may not change: they load code, run commands or reach the API
DENIED_OPTION_RE = re.compile(r"^(weechat\.plugin\.|weechat\.startup\.command"
                              r"|script\.|sec\.|plugins\.var\.python\.ai\.)")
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

# conversation context: list of {"role": ..., "content": ...}
history = []
# bumped by /ai clear: answers to older questions stay out of the history
generation = 0
# in-flight requests: request id -> {"user_message": ..., "generation": ...}
# for /ai ask (/ai config adds "config": True and its tool-loop state) or
# {"summary_buffer": <full name>} for /ai summarize
pending = {}
next_request_id = 0
# set when the API said tools can't be used with reasoning (see url_cb)
reasoning_refused = False
# commands proposed by /ai config: {"command", "explanation", "applied"}
proposals = []
# one list of commands per /ai apply, each undoing it: (description, command)
undo_stack = []


def opt(name):
    return weechat.config_get_plugin(name)


def opt_int(name):
    try:
        return max(0, int(opt(name)))
    except ValueError:
        return int(OPTIONS[name][0])


def get_buffer():
    buffer = weechat.buffer_search("python", BUFFER_NAME)
    if not buffer:
        buffer = weechat.buffer_new(
            BUFFER_NAME, "buffer_input_cb", "", "buffer_close_cb", ""
        )
        update_title(buffer)
    return buffer


def update_title(buffer=None):
    buffer = buffer or weechat.buffer_search("python", BUFFER_NAME)
    if buffer:
        thinking = any("user_message" in r for r in pending.values())
        weechat.buffer_set(buffer, "title", "AI: %s%s" % (
            opt("model"), " - thinking..." if thinking else ""))


def print_lines(buffer, prefix, text, tags=""):
    """Print text line by line; prefix (ending in a tab) on the first."""
    for line in text.strip().split("\n"):
        weechat.prnt_date_tags(buffer, 0, tags, prefix + line)
        prefix = " \t"


def print_error(buffer, text, tags=""):
    print_lines(buffer, weechat.prefix("error"), text, tags)


def print_notice(buffer, text):
    """Print text in a chat buffer, styled like an IRC notice from "ai"."""
    prefix = "%s%sNotice%s(%sai%s): %s" % (
        weechat.prefix("network"), weechat.color("green"),
        weechat.color("chat_delimiters"), weechat.color("chat_nick_other"),
        weechat.color("chat_delimiters"), weechat.color("reset"))
    print_lines(buffer, prefix, re.sub(r"\n\s*\n", "\n", text.strip()),
                SUMMARY_TAGS)


def strip_quotes(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1].strip()
    return text


def positive_int(value, what):
    if not value.isdigit() or int(value) < 1:
        raise ValueError("%s must be a positive number, got \"%s\""
                         % (what, value))
    return int(value)


def plural(count, unit):
    return "%d %s%s" % (count, unit, "" if count == 1 else "s")


def parse_ask_args(args):
    """Split leading -b/-n/-f flags off the question.

    Returns (buffer names, file paths, line count or None, question).
    """
    buffer_names, files, lines = [], [], None
    match = FLAG_RE.match(args)
    while match:
        flag, value = match.group(1), strip_quotes(match.group(2))
        if flag == "-b":
            buffer_names.append(value)
        elif flag == "-f":
            files.append(value)
        else:
            lines = positive_int(value, "-n")
        args = args[match.end():]
        match = FLAG_RE.match(args)
    return buffer_names, files, lines, strip_quotes(args)


def find_buffer(name):
    """Find a buffer by full name, name, short name or number."""
    buffer = weechat.buffer_search("==", name)
    hdata = weechat.hdata_get("buffer")
    if not buffer:
        buffer = weechat.hdata_get_list(hdata, "gui_buffers")
    while buffer and name not in (
            weechat.buffer_get_string(buffer, "full_name"),
            weechat.buffer_get_string(buffer, "name"),
            weechat.buffer_get_string(buffer, "short_name"),
            str(weechat.buffer_get_integer(buffer, "number"))):
        buffer = weechat.hdata_move(hdata, buffer, 1)
    return buffer


def buffer_lines(buffer, count, messages_only=False):
    """Return the last `count` displayed lines of a buffer as plain text.

    With messages_only, only IRC chat messages are returned (no joins,
    notices, ...).
    """
    h_line, h_data = weechat.hdata_get("line"), weechat.hdata_get("line_data")
    lines = weechat.hdata_pointer(weechat.hdata_get("buffer"), buffer,
                                  "own_lines")
    line = weechat.hdata_pointer(weechat.hdata_get("lines"), lines,
                                 "last_line")
    result = []
    while line and len(result) < count:
        data = weechat.hdata_pointer(h_line, line, "data")
        line = weechat.hdata_move(h_line, line, -1)
        tags = [weechat.hdata_string(h_data, data, "%d|tags_array" % i)
                for i in range(weechat.hdata_integer(h_data, data,
                                                     "tags_count"))]
        # skip lines hidden by filters (e.g. joins/quits) and our summaries
        if (not weechat.hdata_char(h_data, data, "displayed")
                or "ai_summary" in tags
                or (messages_only and "irc_privmsg" not in tags)):
            continue
        prefix, message = (
            weechat.string_remove_color(
                weechat.hdata_string(h_data, data, key), "").strip()
            for key in ("prefix", "message"))
        if "irc_privmsg" in tags and "irc_action" not in tags:
            prefix = "<%s>" % prefix
        text = " ".join(part for part in (prefix, message) if part)
        if text:
            date = weechat.hdata_time(h_data, data, "date")
            result.append("[%s] %s" % (
                time.strftime("%H:%M", time.localtime(date)), text))
    return result[::-1]


def buffer_context(buffer, lines, unit="line"):
    """Return (prompt block, short note) for lines taken from a buffer."""
    name = weechat.buffer_get_string(buffer, "full_name")
    header = "Last %s of WeeChat buffer %s" % (plural(len(lines), unit), name)
    title = weechat.string_remove_color(
        weechat.buffer_get_string(buffer, "title"), "")
    if title:
        header += " (title/topic: %s)" % title
    nick = weechat.buffer_get_string(buffer, "localvar_nick")
    if nick:
        header += "; my nick there is %s" % nick
    return ("%s:\n```\n%s\n```" % (header, "\n".join(lines)),
            "%s from %s" % (plural(len(lines), unit), name))


def file_context(path):
    """Return (prompt block, short note) for a file."""
    try:
        with open(os.path.expanduser(path), encoding="utf-8",
                  errors="replace") as f:
            content = f.read(MAX_FILE_CHARS + 1)
    except OSError as err:
        raise ValueError("cannot read %s: %s" % (path, err.strerror))
    note = "file %s" % path
    if len(content) > MAX_FILE_CHARS:
        content = content[:MAX_FILE_CHARS] + "\n[... truncated ...]"
        note += " (truncated to %d chars)" % MAX_FILE_CHARS
    return ("Contents of file %s:\n```\n%s\n```"
            % (os.path.basename(path), content.rstrip("\n")), note)


def collect_context(buffer_names, files, lines, source_buffer):
    """Return (prompt blocks, notes to display) for the -b/-n/-f flags."""
    buffers = []
    for name in buffer_names:
        buffer = find_buffer(name)
        if not buffer:
            raise ValueError("buffer not found: %s" % name)
        buffers.append(buffer)
    if lines is not None and not buffers:
        # -n without -b: use the buffer the command was run from
        if source_buffer == weechat.buffer_search("python", BUFFER_NAME):
            raise ValueError("-n without -b needs to be run from another "
                             "buffer, or use -b <buffer>")
        buffers.append(source_buffer)
    count = lines or max(1, opt_int("context_lines"))
    contexts = [buffer_context(buffer, buffer_lines(buffer, count))
                for buffer in buffers]
    contexts += [file_context(path) for path in files]
    return [block for block, _ in contexts], [note for _, note in contexts]


def reasoning_param():
    """reasoning_effort for tool requests: the option, else none once the
    API has refused tools together with reasoning."""
    effort = opt("config_reasoning_effort").strip() or (
        "none" if reasoning_refused else "")
    return {"reasoning_effort": effort} if effort else {}


def send_request(messages, request, error_buffer, error_tags="",
                 system=None, tools=None):
    """Send messages (after the system prompt); url_cb gets `request`.

    system replaces the system_prompt option; tools are offered to the model.

    Returns False (after printing an error) if it can't be sent.
    """
    global next_request_id

    base_url = opt("base_url").rstrip("/")
    api_key = weechat.string_eval_expression(opt("api_key"), {}, {}, {})
    if not base_url:
        print_error(error_buffer, "base_url is not set", error_tags)
        return False
    if not api_key and base_url.startswith("https://api.openai.com"):
        print_error(error_buffer, "api_key is not set, see "
                    "/set plugins.var.python.ai.api_key", error_tags)
        return False

    system = opt("system_prompt") if system is None else system
    if system:
        messages = [{"role": "system", "content": system}] + messages
    headers = ["Content-Type: application/json"]
    if api_key:
        headers.append("Authorization: Bearer %s" % api_key)

    request_id = str(next_request_id)
    next_request_id += 1
    pending[request_id] = request
    weechat.hook_url(
        base_url + "/chat/completions",
        {"post": "1",
         "postfields": json.dumps(dict(
             {"model": opt("model"), "messages": messages},
             **(dict(tools=tools, **reasoning_param()) if tools else {}))),
         "httpheader": "\n".join(headers)},
        opt_int("timeout") * 1000,
        "url_cb",
        request_id,
    )
    update_title()
    return True


def ask(args, source_buffer):
    buffer = get_buffer()
    try:
        buffer_names, files, lines, question = parse_ask_args(args)
        if not question:
            raise ValueError("missing question, usage: %s" % ASK_USAGE)
        blocks, notes = collect_context(buffer_names, files, lines,
                                        source_buffer)
    except ValueError as err:
        print_error(buffer, str(err))
        return

    print_lines(buffer, weechat.color("chat_nick_self") + "you\t", question)
    for note in notes:
        print_lines(buffer, " \t" + weechat.color("darkgray"),
                    "context: " + note)

    # context is kept in the stored message so follow-up questions can
    # refer to it
    content = question
    if blocks:
        content = "\n\n".join(blocks + ["Question: " + question])
    user_message = {"role": "user", "content": content}
    max_history = opt_int("max_history")
    messages = (history[-max_history:] if max_history else []) \
        + [user_message]
    request = {"user_message": user_message, "generation": generation}
    send_request(messages, request, buffer)


def summarize(args, buffer):
    try:
        if buffer == weechat.buffer_search("python", BUFFER_NAME):
            raise ValueError("run it from the chat buffer you want "
                             "summarized")
        count = max(1, opt_int("context_lines"))
        if args.strip():
            count = positive_int(args.strip(), "the number of messages")
    except ValueError as err:
        print_error(buffer, "/ai summarize: %s" % err, SUMMARY_TAGS)
        return

    # in IRC buffers count only real chat messages (no joins, modes, ...)
    is_irc = weechat.buffer_get_string(buffer, "plugin") == "irc"
    unit = "message" if is_irc else "line"
    lines = buffer_lines(buffer, count, messages_only=is_irc)
    if not lines:
        print_notice(buffer, "nothing to summarize")
        return

    block, _ = buffer_context(buffer, lines, unit)
    messages = [{"role": "user",
                 "content": "%s\n\n%s" % (opt("summary_prompt"), block)}]
    request = {"summary_buffer": weechat.buffer_get_string(buffer,
                                                           "full_name")}
    if send_request(messages, request, buffer, SUMMARY_TAGS):
        print_notice(buffer, "summarizing the last %s..."
                     % plural(len(lines), unit))


def parse_message(output):
    """Return (reply message dict, None) or (None, error message)."""
    if output.get("error"):
        return None, "request failed: %s" % output["error"]
    code, body = output.get("response_code", ""), output.get("output", "")
    try:
        data = json.loads(body)
        if code.startswith("2"):
            return data["choices"][0]["message"], None
        error = data["error"]
        if isinstance(error, dict):
            error = error["message"]
        return None, "HTTP %s: %s" % (code, error)
    except (ValueError, KeyError, IndexError, TypeError):
        return None, "HTTP %s: unexpected response: %s" % (
            code, body.strip()[:500] or "(empty)")


def parse_response(output):
    """Return (answer, None) on success or (None, error message)."""
    message, error = parse_message(output)
    return (None, error) if error else (message.get("content") or "", None)


def url_cb(data, url, options, output):
    global reasoning_refused

    request = pending.pop(data, None)
    if request is None:
        # request was discarded (ai buffer closed meanwhile)
        return weechat.WEECHAT_RC_OK
    update_title()
    if request.get("config"):
        message, error = parse_message(output)
        lowered = (error or "").lower()
        if ("reasoning" in lowered and "tool" in lowered
                and not reasoning_refused
                and not opt("config_reasoning_effort").strip()):
            # e.g. "Function tools with reasoning_effort are not supported
            # for <model> in /v1/chat/completions": retry without reasoning
            reasoning_refused = True
            print_lines(get_buffer(), " \t" + weechat.color("darkgray"),
                        "the API refuses tools together with reasoning, "
                        "retrying with reasoning_effort none")
            send_config(request)
        elif error:
            print_error(get_buffer(), error)
        else:
            config_reply(request, message)
        return weechat.WEECHAT_RC_OK
    answer, error = parse_response(output)

    if "summary_buffer" in request:
        # the chat buffer may have been closed meanwhile
        buffer = weechat.buffer_search("==", request["summary_buffer"])
        if buffer and error:
            print_error(buffer, "/ai summarize: %s" % error, SUMMARY_TAGS)
        elif buffer:
            print_notice(buffer, answer)
    elif error:
        print_error(get_buffer(), error)
    else:
        print_lines(get_buffer(), weechat.color("chat_nick_other") + "ai\t",
                    answer)
        if request["generation"] == generation:
            history.append(request["user_message"])
            history.append({"role": "assistant", "content": answer})
            del history[:-opt_int("max_history") or len(history)]
    return weechat.WEECHAT_RC_OK


def read_option(il):
    """Read the current option of an "option" infolist."""
    return {
        "name": weechat.infolist_string(il, "full_name"),
        "type": weechat.infolist_string(il, "type"),
        "value": weechat.infolist_string(il, "value"),
        "default": weechat.infolist_string(il, "default_value"),
        "null": weechat.infolist_integer(il, "value_is_null"),
        "min": weechat.infolist_integer(il, "min"),
        "max": weechat.infolist_integer(il, "max"),
        "values": weechat.infolist_string(il, "string_values"),
        "description": weechat.infolist_string(il, "description"),
    }


def option_info(name):
    """Return the option with this exact full name, or None."""
    il = weechat.infolist_get("option", "", name)
    info = None
    while il and info is None and weechat.infolist_next(il):
        if weechat.infolist_string(il, "full_name") == name:
            info = read_option(il)
    if il:
        weechat.infolist_free(il)
    return info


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


def shown_value(option, key="value"):
    """An option's value as the model may see it (secrets hidden)."""
    if SENSITIVE_RE.search(option["name"]) and option[key] \
            and not option[key].startswith("${sec."):
        return "(hidden)"
    return "null" if option["null"] and key == "value" else option[key]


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


def check_command(command):
    """Return (command, None) if it may be proposed, else (None, reason)."""
    command = command.strip()
    if not command.startswith("/") or command.startswith("//"):
        return None, "not a command"
    if re.search(r"[;\r\n]", command):
        return None, "one command per line, no \";\""
    name, _, rest = command[1:].partition(" ")
    name = name.lower()
    if name not in CONFIG_COMMANDS:
        return None, "/%s is not allowed (allowed: %s)" % (
            name, ", ".join("/" + c for c in CONFIG_COMMANDS))
    if name not in ("set", "unset"):
        return command, None
    parts = rest.split(None, 1)
    if not parts:
        return None, "missing option"
    option = option_info(parts[0])
    if not option:
        return None, "no option named %s (use search_options)" % parts[0]
    if DENIED_OPTION_RE.search(option["name"]):
        return None, "%s may not be changed here" % option["name"]
    if SENSITIVE_RE.search(option["name"]):
        return None, ("%s holds a secret: set it yourself, e.g. with "
                      "/secure" % option["name"])
    if name == "unset":
        if len(parts) > 1:
            return None, "too many arguments"
        return command, None
    if len(parts) < 2:
        return None, "missing value"
    reason = check_value(option, parts[1].strip())
    return (None, reason) if reason else (command, None)


def check_value(option, value):
    """Return a reason if value does not suit the option, else None."""
    kind = option["type"]
    if kind == "boolean" and value.lower() not in ("on", "off", "toggle"):
        return "%s takes on, off or toggle" % option["name"]
    if kind == "enum" and value not in option["values"].split("|") \
            and not value.isdigit():
        return "%s takes one of: %s" % (option["name"], option["values"])
    if kind == "integer" and re.fullmatch(r"\d+", value) \
            and not option["min"] <= int(value) <= option["max"]:
        return "%s takes %d..%d" % (option["name"], option["min"],
                                    option["max"])
    return None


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
    elif name == "propose_commands":
        result = propose_result(request, args)
    else:
        result = "unknown tool %s" % name
    return result[:MAX_TOOL_CHARS]


def config_system(tools):
    return "%s WeeChat version: %s.%s" % (
        opt("config_prompt"), weechat.info_get("version", ""),
        "" if tools else NO_TOOLS_NOTE)


def send_config(request):
    tools = request["tools"]
    send_request(request["messages"], request, get_buffer(),
                 system=config_system(tools),
                 tools=CONFIG_TOOLS if tools else None)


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
                 "generation": generation, "messages": messages,
                 "tools": tools, "rounds": 0, "proposals": []})


def config_reply(request, message):
    """Handle a reply: run its tool calls, or show the final answer."""
    calls = message.get("tool_calls") or []
    if calls and request["rounds"] < max(1, opt_int("config_max_rounds")):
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
    if request["generation"] != generation:
        return
    if request["proposals"]:
        proposals[:] = request["proposals"]
        yellow = " \t" + weechat.color("yellow")
        print_lines(buffer, yellow, "proposed commands: run them with "
                    "/ai apply [all|<n>...], drop them with /ai reject")
        for number, proposal in enumerate(proposals, 1):
            text = "%d. %s" % (number, proposal["command"])
            if proposal["explanation"]:
                text += "  # " + proposal["explanation"]
            print_lines(buffer, yellow, text)
    history.append(request["user_message"])
    history.append({"role": "assistant", "content": answer})
    del history[:-opt_int("max_history") or len(history)]


def undo_command(command):
    """Return (option name, command restoring it), or None."""
    name, _, rest = command[1:].partition(" ")
    if name.lower() not in ("set", "unset"):
        return None
    option = option_info(rest.split(None, 1)[0])
    if not option:
        return None
    restore = ("/set -null %s" % option["name"] if option["null"] else
               "/set %s %s" % (option["name"], option["value"]))
    return option["name"], restore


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

    undo, notes = [], []
    for number in chosen:
        proposal = proposals[number - 1]
        if proposal["applied"]:
            continue
        # settings may have changed since the proposal
        command, reason = check_command(proposal["command"])
        if reason:
            print_error(buffer, "%d. not run: %s" % (number, reason))
            continue
        restore = undo_command(command)
        if weechat.command(buffer, command) == weechat.WEECHAT_RC_ERROR:
            print_error(buffer, "%d. failed: %s" % (number, command))
            notes.append("failed: " + command)
            continue
        proposal["applied"] = True
        notes.append("ran: " + command)
        if restore:
            undo.append(restore)
    if not notes:
        return
    if undo:
        undo_stack.append(undo)
    weechat.prnt(buffer, "%sran %d command%s%s. Changes are written to disk "
                 "on exit or with /save." % (
                     weechat.prefix("network"), len(notes),
                     "" if len(notes) == 1 else "s",
                     ", undo with /ai undo" if undo else ""))
    history.append({"role": "user", "content": "I applied your proposals. "
                    + "; ".join(notes)})
    del history[:-opt_int("max_history") or len(history)]


def undo_apply():
    buffer = get_buffer()
    if not undo_stack:
        print_error(buffer, "nothing to undo")
        return
    for name, command in reversed(undo_stack.pop()):
        weechat.command(buffer, command)
        weechat.prnt(buffer, "%srestored %s" % (weechat.prefix("network"),
                                                name))


def ai_command_cb(data, buffer, args):
    global generation

    action, _, rest = args.strip().partition(" ")
    if not action:
        weechat.buffer_set(get_buffer(), "display", "1")
    elif action == "ask":
        ask(rest, buffer)
    elif action == "summarize":
        summarize(rest, buffer)
    elif action == "config":
        config(rest)
    elif action == "apply":
        apply_proposals(rest)
    elif action == "reject":
        del proposals[:]
        weechat.prnt(get_buffer(), "%sproposed commands dropped"
                     % weechat.prefix("network"))
    elif action == "undo":
        undo_apply()
    elif action == "clear":
        del history[:]
        del proposals[:]
        generation += 1
        weechat.prnt(get_buffer(), "%sconversation cleared"
                     % weechat.prefix("network"))
    else:
        print_error("", "ai: unknown action \"%s\", see /help ai" % action)
        return weechat.WEECHAT_RC_ERROR
    return weechat.WEECHAT_RC_OK


def buffer_input_cb(data, buffer, input_data):
    ask(input_data, buffer)
    return weechat.WEECHAT_RC_OK


def buffer_close_cb(data, buffer):
    # closing the buffer ends the conversation; answers still in flight are
    # dropped so they don't reopen the buffer or refill the history
    # (summaries go to their chat buffers, so they're kept)
    del history[:]
    for request_id, request in list(pending.items()):
        if "user_message" in request:
            del pending[request_id]
    return weechat.WEECHAT_RC_OK


def config_cb(data, option, value):
    update_title()
    return weechat.WEECHAT_RC_OK


if weechat.register("ai", "szt", "0.4.1", "MIT",
                    "Ask an AI (OpenAI-compatible API) questions, let it help configure WeeChat", "", ""):
    for name, (default, description) in OPTIONS.items():
        if not weechat.config_is_set_plugin(name):
            weechat.config_set_plugin(name, default)
        weechat.config_set_desc_plugin(
            name, "%s (default: \"%s\")" % (description, default))

    weechat.hook_command(
        "ai",
        "Ask an AI questions",
        "ask [-b <buffer>] [-n <lines>] [-f <file>] <question>"
        " || summarize [<count>] || config <request>"
        " || apply [all|<n>...] || reject || undo || clear",
        "      ask: ask a question, the answer shows up in the \"ai\" buffer\n"
        "       -b: send recent lines of a buffer as context (full name, "
        "name, short name or number; repeatable)\n"
        "       -n: number of lines (default: option context_lines); "
        "without -b, the current buffer is used\n"
        "       -f: send a file as context (repeatable)\n"
        "summarize: summarize the last <count> messages of the current "
        "buffer, shown there as a notice only you can see\n"
        "   config: ask for help configuring WeeChat; the AI looks up "
        "options and may propose commands, it can't run them\n"
        "    apply: run proposed commands (all, or by number)\n"
        "   reject: drop the proposed commands\n"
        "     undo: undo the last apply (/set and /unset only)\n"
        "    clear: forget the conversation context\n"
        "\n"
        "Buffers and files are only sent when asked for with -b/-n/-f. "
        "Without arguments, switch to the \"ai\" buffer; text typed there "
        "is sent as a question (flags work too), closing it clears the "
        "conversation. Options: /set plugins.var.python.ai.*\n"
        "\n"
        "Examples:\n"
        "  /ai ask \"What is the meaning of life?\"\n"
        "  /ai ask -b irc.libera.#weechat what is alice asking about?\n"
        "  /ai summarize 200\n"
        "  /ai config hide join and part messages in big channels",
        "ask -b|-n|-f %(buffers_names)|%(filename) "
        "-b|-n|-f %(buffers_names)|%(filename) || summarize || config"
        " || apply all || reject || undo || clear",
        "ai_command_cb",
        "",
    )
    weechat.hook_config("plugins.var.python.ai.model", "config_cb", "")
