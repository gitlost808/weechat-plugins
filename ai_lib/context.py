"""Context for /ai ask: parsing flags, buffer lines and files."""

import os
import re
import time

import weechat

from ai_lib.state import BUFFER_NAME, opt_int
from ai_lib.ui import plural, positive_int, strip_quotes


# files attached with -f are cut off after this many characters
MAX_FILE_CHARS = 50000


# a leading flag and its value: "quoted", 'quoted' or a run of non-spaces
FLAG_RE = re.compile(r"\s*(-[bnf])\s+(\"[^\"]*\"|'[^']*'|\S+)")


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
