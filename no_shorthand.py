# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""WeeChat: prevent common SMS-style shorthand in outgoing IRC messages.

Default: expand unambiguous terms; reject ambiguous ones.
Use /set plugins.var.python.no_shorthand.mode block to reject everything.
Use /set plugins.var.python.no_shorthand.channels "libera.#help,#general"
to limit checks to specific channels. An empty channels setting checks all
outgoing targets, including private messages (the original behavior).
Messages to IRC services (NickServ, ...) and to nick@server targets are never
checked, so passwords are sent as typed.
"""

import re
import weechat as w

SCRIPT = "no_shorthand"
VERSION = "1.2.0"

# Add words here to extend the rule. Only standalone words are matched.
EXPAND = {
    "u": "you",
    "r": "are",
    "c": "see",
    "b": "be",
    "ic": "I see",
    "hbu": "how about you",
    "wbu": "what about you",
    "hru": "how are you",
    "cya": "see you",
    "b4": "before",
    "gr8": "great",
    "l8r": "later",
    "w8": "wait",
    "m8": "mate",
    "2day": "today",
    "2nite": "tonight",
}
# These are unclear and should not be silently rewritten.
AMBIGUOUS = {
    "ur": "your / you're",
    "2": "to / too / two",
    "4": "for / four",
    "8": "ate / eight",
}

WORDS = re.compile(
    r"(?<!\w)(?:" + "|".join(
        re.escape(word) for word in sorted(
            (*EXPAND, *AMBIGUOUS), key=len, reverse=True
        )
    ) + r")(?!\w)", re.IGNORECASE
)
# Links and backtick-quoted text are references, not ordinary chat words.
PROTECTED = re.compile(r"(?i)(?:https?://|ftp://|www\.)\S+|`[^`]*`")
WIRE = re.compile(
    r"^(?P<head>(?:@\S+\s+)?(?:PRIVMSG|NOTICE)\s+(?P<target>\S+)\s+:?)"
    r"(?P<body>[^\r\n]*)(?P<end>\r?\n?)$", re.IGNORECASE
)
# Best-effort detection of text in commands typed by a person.
INPUT_SAY = re.compile(r"^/(?:me|say)\s+", re.IGNORECASE)
INPUT_DEST = re.compile(
    r"^/(?:msg|notice)\s+(?:-server\s+(?P<server>\S+)\s+)?"
    r"(?P<target>\S+)\s+", re.IGNORECASE
)
CHANNEL_PREFIXES = "#&+!"


def normalize_channel(target):
    """Remove IRC status prefixes from channel targets like @#ops."""
    if len(target) > 1 and target[0] in "@+%~" and target[1] in CHANNEL_PREFIXES:
        target = target[1:]
    return target.casefold() if target.startswith(tuple(CHANNEL_PREFIXES)) else ""


def is_service(target):
    """Services and nick@server targets receive credentials: never touch them."""
    if normalize_channel(target):
        return False
    return "@" in target or target.casefold().endswith("serv")


def is_selected(server, target):
    """If configured, only enforce on listed channels, not on private messages.

    A plain '#channel' applies on all servers. 'server.#channel' matches
    only that server. Channel comparisons are case-insensitive.
    """
    if is_service(target):
        return False
    setting = w.config_get_plugin("channels").strip()
    if not setting:
        return True  # Backwards-compatible: no channel restriction.
    channel = normalize_channel(target)
    if not channel:
        return False
    server = server.casefold()
    for entry in re.split(r"[,\s]+", setting):
        entry = entry.strip().casefold()
        if not entry:
            continue
        if entry == channel:
            return True
        if "." in entry:
            allowed_server, allowed_channel = entry.split(".", 1)
            if (allowed_server == server or allowed_server == "*") and allowed_channel == channel:
                return True
    return False


def target_scope(server, targets):
    """Return (any_selected, all_selected) for comma-separated IRC targets."""
    choices = [is_selected(server, target) for target in targets.split(",")]
    return any(choices), all(choices)


def protected_ranges(message):
    return [(m.start(), m.end()) for m in PROTECTED.finditer(message)]


def analyze(message):
    """Return (rewritten_text, violations, ambiguous_violations)."""
    protected = protected_ranges(message)
    hits = []
    ambiguous = []
    mode = w.config_get_plugin("mode").lower()

    def replace(match):
        word = match.group(0)
        start, end = match.span()
        if any(start >= left and end <= right for left, right in protected):
            return word
        # Don't mistake a decimal or thousands separator for text shorthand.
        if word in ("2", "4", "8") and end + 1 < len(message) and message[end] in ".," and message[end + 1].isdigit():
            return word
        if word in ("2", "4", "8") and start >= 2 and message[start - 1] in ".," and message[start - 2].isdigit():
            return word
        # Uppercase multi-letter initialisms remain legitimate (e.g. IC).
        if len(word) > 1 and word.isupper():
            return word
        # Preserve common technical single-letter names such as C and R.
        if word in ("C", "R", "B"):
            return word

        key = word.lower()
        hits.append(word)
        if key in AMBIGUOUS:
            ambiguous.append(word)
            return word
        if mode == "block":
            return word
        expanded = EXPAND[key]
        if word[0].isupper():
            expanded = expanded[0].upper() + expanded[1:]
        return expanded

    rewritten = WORDS.sub(replace, message)
    return rewritten, hits, ambiguous


def warning(buffer, words, ambiguous):
    items = ", ".join(sorted(set(words), key=str.lower))
    detail = ""
    if ambiguous:
        examples = ", ".join(
            "{} ({})".format(word, AMBIGUOUS[word.lower()])
            for word in sorted(set(ambiguous), key=str.lower)
        )
        detail = " Ambiguous: {}.".format(examples)
    w.prnt(buffer, "{}[no_shorthand] Not sent: {}.{} Edit the message and retry.".format(
        w.prefix("error"), items, detail
    ))


def input_return_cb(data, buffer, command):
    if w.buffer_get_string(buffer, "plugin") != "irc":
        return w.WEECHAT_RC_OK
    line = w.buffer_get_string(buffer, "input")
    if not line or line.startswith("//"):
        return w.WEECHAT_RC_OK

    server = w.buffer_get_string(buffer, "localvar_server")
    if line.startswith("/"):
        explicit = INPUT_DEST.match(line)
        local = INPUT_SAY.match(line)
        if explicit:
            server = explicit.group("server") or server
            targets = explicit.group("target")
            if targets == "*":  # the current buffer
                targets = w.buffer_get_string(buffer, "localvar_channel")
            start = explicit.end()
        elif local:
            if w.buffer_get_string(buffer, "localvar_type") != "channel" and w.config_get_plugin("channels").strip():
                return w.WEECHAT_RC_OK
            targets = w.buffer_get_string(buffer, "localvar_channel")
            start = local.end()
        else:
            return w.WEECHAT_RC_OK  # IRC modifier handles /quote, etc.
    else:
        if w.buffer_get_string(buffer, "localvar_type") != "channel" and w.config_get_plugin("channels").strip():
            return w.WEECHAT_RC_OK
        targets = w.buffer_get_string(buffer, "localvar_channel")
        start = 0

    selected, all_selected = target_scope(server, targets)
    if not selected:
        return w.WEECHAT_RC_OK
    updated, hits, ambiguous = analyze(line[start:])
    blocked = ambiguous or (w.config_get_plugin("mode").lower() == "block" and hits)
    # A single message addressed to both selected and unselected channels
    # cannot be rewritten safely: reject it rather than alter the latter.
    if hits and not all_selected:
        blocked = True
    if blocked:
        warning(buffer, hits, ambiguous)
        return w.WEECHAT_RC_OK_EAT  # Keep input for correction.
    if updated != line[start:]:
        w.buffer_set(buffer, "input", line[:start] + updated)
    return w.WEECHAT_RC_OK


def outgoing_cb(data, modifier, server, line):
    """Last-chance validation, including /msg and script-generated IRC text."""
    match = WIRE.match(line)
    if not match:
        return line
    selected, all_selected = target_scope(server, match.group("target"))
    if not selected:
        return line
    body = match.group("body")
    # CTCP commands are protocol traffic. Validate /me (CTCP ACTION) only.
    action = body.startswith("\x01ACTION ") and body.endswith("\x01")
    if body.startswith("\x01") and not action:
        return line
    text = body[8:-1] if action else body
    updated, hits, ambiguous = analyze(text)
    if (ambiguous or (w.config_get_plugin("mode").lower() == "block" and hits)
            or (hits and not all_selected)):
        warning("", hits, ambiguous)
        return ""  # Drop the outgoing IRC line.
    if updated == text:
        return line
    new_body = "\x01ACTION {}\x01".format(updated) if action else updated
    return match.group("head") + new_body + match.group("end")


if w.register(SCRIPT, "OpenAI", VERSION, "MIT", "Enforce IRC shorthand rule", "", ""):
    if not w.config_is_set_plugin("mode"):
        w.config_set_plugin("mode", "expand")  # Other choice: block
    w.config_set_desc_plugin("mode", "expand: fix clear shorthand; block: reject all detected shorthand")
    if not w.config_is_set_plugin("channels"):
        w.config_set_plugin("channels", "")  # empty = all, like version 1.0
    w.config_set_desc_plugin(
        "channels", "Comma/space-separated channel allowlist: #channel (all servers), "
                    "libera.#channel (specific server); empty = all targets"
    )
    w.hook_command_run("/input return", "input_return_cb", "")
    w.hook_modifier("100|irc_out1_privmsg", "outgoing_cb", "")
    w.hook_modifier("100|irc_out1_notice", "outgoing_cb", "")
