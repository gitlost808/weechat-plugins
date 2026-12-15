"""Printing in buffers and small text helpers."""

import re

import weechat

from ai_lib.state import BUFFER_NAME, opt, pending


# summary notices are not logged and never fed back into a summary
SUMMARY_TAGS = "ai_summary,no_highlight,notify_none,no_log"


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
