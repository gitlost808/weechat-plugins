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
}

# files attached with -f are cut off after this many characters
MAX_FILE_CHARS = 50000

ASK_USAGE = "/ai ask [-b <buffer>] [-n <lines>] [-f <file>] <question>"

# summary notices are not logged and never fed back into a summary
SUMMARY_TAGS = "ai_summary,no_highlight,notify_none,no_log"

# a leading flag and its value: "quoted", 'quoted' or a run of non-spaces
FLAG_RE = re.compile(r"\s*(-[bnf])\s+(\"[^\"]*\"|'[^']*'|\S+)")

# conversation context: list of {"role": ..., "content": ...}
history = []
# bumped by /ai clear: answers to older questions stay out of the history
generation = 0
# in-flight requests: request id -> {"user_message": ..., "generation": ...}
# for /ai ask or
# {"summary_buffer": <full name>} for /ai summarize
pending = {}
next_request_id = 0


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


def send_request(messages, request, error_buffer, error_tags=""):
    """Send messages (after the system prompt); url_cb gets `request`.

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

    if opt("system_prompt"):
        messages = [{"role": "system", "content": opt("system_prompt")}] \
            + messages
    headers = ["Content-Type: application/json"]
    if api_key:
        headers.append("Authorization: Bearer %s" % api_key)

    request_id = str(next_request_id)
    next_request_id += 1
    pending[request_id] = request
    weechat.hook_url(
        base_url + "/chat/completions",
        {"post": "1",
         "postfields": json.dumps({"model": opt("model"),
                                   "messages": messages}),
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


def parse_response(output):
    """Return (answer, None) on success or (None, error message)."""
    if output.get("error"):
        return None, "request failed: %s" % output["error"]
    code, body = output.get("response_code", ""), output.get("output", "")
    try:
        data = json.loads(body)
        if code.startswith("2"):
            return data["choices"][0]["message"]["content"] or "", None
        error = data["error"]
        if isinstance(error, dict):
            error = error["message"]
        return None, "HTTP %s: %s" % (code, error)
    except (ValueError, KeyError, IndexError, TypeError):
        return None, "HTTP %s: unexpected response: %s" % (
            code, body.strip()[:500] or "(empty)")


def url_cb(data, url, options, output):
    request = pending.pop(data, None)
    if request is None:
        # request was discarded (ai buffer closed meanwhile)
        return weechat.WEECHAT_RC_OK
    update_title()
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


def ai_command_cb(data, buffer, args):
    global generation

    action, _, rest = args.strip().partition(" ")
    if not action:
        weechat.buffer_set(get_buffer(), "display", "1")
    elif action == "ask":
        ask(rest, buffer)
    elif action == "summarize":
        summarize(rest, buffer)
    elif action == "clear":
        del history[:]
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


if weechat.register("ai", "szt", "0.3.1", "MIT",
                    "Ask an AI (OpenAI-compatible API) questions", "", ""):
    for name, (default, description) in OPTIONS.items():
        if not weechat.config_is_set_plugin(name):
            weechat.config_set_plugin(name, default)
        weechat.config_set_desc_plugin(
            name, "%s (default: \"%s\")" % (description, default))

    weechat.hook_command(
        "ai",
        "Ask an AI questions",
        "ask [-b <buffer>] [-n <lines>] [-f <file>] <question>"
        " || summarize [<count>] || clear",
        "      ask: ask a question, the answer shows up in the \"ai\" buffer\n"
        "       -b: send recent lines of a buffer as context (full name, "
        "name, short name or number; repeatable)\n"
        "       -n: number of lines (default: option context_lines); "
        "without -b, the current buffer is used\n"
        "       -f: send a file as context (repeatable)\n"
        "summarize: summarize the last <count> messages of the current "
        "buffer, shown there as a notice only you can see\n"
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
        "  /ai summarize 200",
        "ask -b|-n|-f %(buffers_names)|%(filename) "
        "-b|-n|-f %(buffers_names)|%(filename) || summarize || clear",
        "ai_command_cb",
        "",
    )
    weechat.hook_config("plugins.var.python.ai.model", "config_cb", "")
