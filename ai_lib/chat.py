"""/ai ask and /ai summarize."""

import weechat

from ai_lib import state
from ai_lib.api import send_request
from ai_lib.context import (buffer_context, buffer_lines, collect_context,
                            parse_ask_args)
from ai_lib.state import BUFFER_NAME, history, opt, opt_int
from ai_lib.ui import (SUMMARY_TAGS, get_buffer, plural, positive_int,
                       print_error, print_lines, print_notice)


ASK_USAGE = "/ai ask [-b <buffer>] [-n <lines>] [-f <file>] <question>"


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
    request = {"user_message": user_message, "generation": state.generation}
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
