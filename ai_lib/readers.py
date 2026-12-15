"""Read-only views of the user's current setup for /ai config.

The model sees only what these return, so every value goes through
shown_value (secret options, and the commands in alias and key options) or
shown_body (the same for aliases and keys read directly).
"""

import re

import weechat

from ai_lib.safety import iter_options, shown_body, shown_value

MAX_LISTED = 60
# properties of a bar worth showing, in this order
BAR_PROPERTIES = ("type", "position", "size", "hidden", "items",
                  "conditions", "separator")
KEY_CONTEXTS = {"weechat.key.": "", "weechat.key_search.": "search ",
                "weechat.key_cursor.": "cursor ",
                "weechat.key_mouse.": "mouse ",
                "weechat.key_histsearch.": "histsearch "}
KINDS = ("filters", "bars", "aliases", "keys", "triggers", "ignores")
TRIGGER_RE = re.compile(r"trigger\.trigger\.(.+)\.(\w+)")


def limited(lines, what):
    if not lines:
        return "no %s" % what
    if len(lines) > MAX_LISTED:
        lines = lines[:MAX_LISTED] + ["(%d more, use a narrower mask)"
                                      % (len(lines) - MAX_LISTED)]
    return "\n".join(lines)


def with_default(option):
    """" (default: x)", or nothing if the default is empty."""
    default = shown_value(option, "default")
    return " (default: %s)" % default if default else ""


def is_changed(option):
    return (option["value"] != option["default"]
            or bool(option["null"]) != bool(option["default_null"]))


def changed_options(mask):
    """Options matching the mask whose value differs from the default."""
    mask = mask.strip() or "*"
    lines = sorted("%s = %s%s" % (
        option["name"], shown_value(option), with_default(option))
        for option in iter_options(mask) if is_changed(option))
    return limited(lines, "changed options match %s" % mask)


def list_filters():
    lines = []
    il = weechat.infolist_get("filter", "", "")
    try:
        while il and weechat.infolist_next(il):
            lines.append("%s [%s] buffers: %s, tags: %s, regex: %s" % (
                weechat.infolist_string(il, "name"),
                "on" if weechat.infolist_integer(il, "enabled") else "off",
                weechat.infolist_string(il, "buffer_name"),
                weechat.infolist_string(il, "tags"),
                weechat.infolist_string(il, "regex")[:100]))
    finally:
        if il:
            weechat.infolist_free(il)
    return limited(sorted(lines), "filters")


def list_aliases():
    lines = []
    il = weechat.infolist_get("alias", "", "")
    try:
        while il and weechat.infolist_next(il):
            lines.append("%s => %s" % (
                weechat.infolist_string(il, "name"),
                shown_body(weechat.infolist_string(il, "command"))))
    finally:
        if il:
            weechat.infolist_free(il)
    return limited(sorted(lines), "aliases")


def list_bars():
    bars = {}
    for option in iter_options("weechat.bar.*"):
        match = re.fullmatch(r"weechat\.bar\.(.+)\.(\w+)", option["name"])
        if match and match.group(2) in BAR_PROPERTIES:
            bars.setdefault(match.group(1), {})[match.group(2)] = \
                shown_value(option)
    lines = ["%s: %s" % (name, ", ".join(
        "%s=%s" % (key, props[key]) for key in BAR_PROPERTIES if key in props))
        for name, props in sorted(bars.items())]
    return limited(lines, "bars")


def list_keys():
    """Key bindings the user added or changed (not the defaults)."""
    lines = []
    for context, label in KEY_CONTEXTS.items():
        for option in iter_options(context + "*"):
            if option["name"].startswith(context) and is_changed(option):
                key = option["name"][len(context):]
                lines.append("%s%s => %s%s" % (
                    label, key, shown_body(option["value"]),
                    with_default(option)))
    return limited(sorted(lines), "changed key bindings")


def list_triggers():
    triggers = {}
    for option in iter_options("trigger.trigger.*"):
        match = TRIGGER_RE.fullmatch(option["name"])
        if match:
            triggers.setdefault(match.group(1), {})[match.group(2)] = \
                option["value"]
    lines = []
    for name, props in sorted(triggers.items()):
        lines.append("%s [%s] hook: %s %s, conditions: %s, regex: %s, "
                     "command: %s" % (
                         name, props.get("enabled", ""), props.get("hook", ""),
                         props.get("arguments", ""),
                         props.get("conditions", ""),
                         shown_body(props.get("regex", ""))[:150],
                         shown_body(props.get("command", ""))))
    return limited(lines, "triggers")


def list_ignores():
    lines = []
    il = weechat.infolist_get("irc_ignore", "", "")
    try:
        while il and weechat.infolist_next(il):
            lines.append("%d. %s (server: %s, channel: %s)" % (
                len(lines) + 1, weechat.infolist_string(il, "mask"),
                weechat.infolist_string(il, "server"),
                weechat.infolist_string(il, "channel")))
    finally:
        if il:
            weechat.infolist_free(il)
    return limited(lines, "ignores")


def list_setup(what):
    readers = {"filters": list_filters, "bars": list_bars,
               "aliases": list_aliases, "keys": list_keys,
               "triggers": list_triggers, "ignores": list_ignores}
    what = what.strip().lower()
    if what not in readers:
        return "what must be one of: %s" % ", ".join(KINDS)
    return readers[what]()
