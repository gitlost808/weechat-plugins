"""Snapshots of the settings /ai apply can change, and the commands that
turn a later state back into an earlier one.

Taking a snapshot before and after each applied command, and restoring from
the difference, covers every way a command can change things (add, del,
rename, addreplace, missing, ...) without interpreting its syntax.

Options hold nearly everything: key bindings (weechat.key*.*), bars,
proxies, palette colors and plain settings. Filters and aliases have their
own infolists. Aliases cannot be read from their options (alias.cmd.*):
after /alias del <mask with *> WeeChat removes the aliases but leaves the
options behind.
"""

import re

import weechat

from ai_lib.safety import iter_options

KEY_CONTEXTS = {"key": "", "key_search": "search", "key_cursor": "cursor",
                "key_mouse": "mouse", "key_histsearch": "histsearch"}

ALIAS_OPTION_RE = re.compile(r"alias\.(cmd|completion)\.")
KINDS = ("options", "filters", "aliases", "ignores")
KEY_RE = re.compile(r"weechat\.(key(?:_\w+)?)\.(.+)")
BAR_RE = re.compile(r"weechat\.bar\.(.+)\.(\w+)")
PROXY_RE = re.compile(r"weechat\.proxy\.(.+)\.(\w+)")
PALETTE_RE = re.compile(r"weechat\.palette\.(.+)")
TRIGGER_RE = re.compile(r"trigger\.trigger\.(.+)\.(\w+)")
# options WeeChat creates and removes with the thing they belong to
NOTIFY_RE = re.compile(r"weechat\.notify\..+")
IGNORE_DEL = "/ignore del @"


def quoted(value):
    """A value for /set: always in double quotes, which WeeChat strips once.
    Unquoted, /set drops leading and trailing spaces and literal quotes,
    shows the option instead of emptying it, and rejects the word null."""
    return '"%s"' % value


def take():
    """Return {"options": {name: (value, is_null)},
    "filters": {name: (enabled, buffers, tags, regex)},
    "aliases": {name: (command, completion)},
    "ignores": {key: (mask, server, channel)} in WeeChat's order}."""
    options = {o["name"]: (o["value"], bool(o["null"]))
               for o in iter_options("*")
               if not ALIAS_OPTION_RE.match(o["name"])}
    return {"options": options,
            "filters": read_infolist("filter", "name", lambda il: (
                bool(weechat.infolist_integer(il, "enabled")),
                weechat.infolist_string(il, "buffer_name"),
                weechat.infolist_string(il, "tags"),
                weechat.infolist_string(il, "regex"))),
            "aliases": read_infolist("alias", "name", lambda il: (
                weechat.infolist_string(il, "command"),
                weechat.infolist_string(il, "completion"))),
            "ignores": read_ignores()}


def read_ignores():
    ignores = {}
    il = weechat.infolist_get("irc_ignore", "", "")
    try:
        while il and weechat.infolist_next(il):
            row = tuple(weechat.infolist_string(il, key)
                        for key in ("mask", "server", "channel"))
            ignores["\t".join(row)] = row
    finally:
        if il:
            weechat.infolist_free(il)
    return ignores


def read_infolist(name, key, row):
    """{key: row(infolist)} for every item of an infolist."""
    rows = {}
    il = weechat.infolist_get(name, "", "")
    try:
        while il and weechat.infolist_next(il):
            rows[weechat.infolist_string(il, key)] = row(il)
    finally:
        if il:
            weechat.infolist_free(il)
    return rows


def changed(before, after):
    """What differs: {"options": {name: before value or None},
    "filters": ..., "aliases": ...} (None = did not exist)."""
    result = {}
    for kind in KINDS:
        old, new = before[kind], after[kind]
        result[kind] = {name: old.get(name)
                        for name in set(old) | set(new)
                        if old.get(name) != new.get(name)}
    return result


def is_empty(diff):
    return not any(diff[kind] for kind in KINDS)


def entity(options, pattern, name):
    """The properties of one thing stored as several options (a bar or a
    proxy): pattern has the groups (name, property)."""
    props = {}
    for full_name, (value, _) in options.items():
        match = pattern.fullmatch(full_name)
        if match and match.group(1) == name:
            props[match.group(2)] = value
    return props


def restore_commands(before, after):
    """Return (commands, problems): commands that turn `after` back into
    `before` for everything that differs, and what they can't restore."""
    diff = changed(before, after)
    old, new = before["options"], after["options"]
    commands, problems = [], []
    keys, bars, proxies, palette = [], set(), set(), []
    triggers = set()
    plain = []
    for name in sorted(diff["options"]):
        if KEY_RE.fullmatch(name):
            keys.append(name)
        elif BAR_RE.fullmatch(name):
            bars.add(BAR_RE.fullmatch(name).group(1))
        elif PROXY_RE.fullmatch(name):
            proxies.add(PROXY_RE.fullmatch(name).group(1))
        elif PALETTE_RE.fullmatch(name):
            palette.append(name)
        elif TRIGGER_RE.fullmatch(name):
            triggers.add(TRIGGER_RE.fullmatch(name).group(1))
        else:
            plain.append(name)

    for name in sorted(diff["aliases"]):
        previous = before["aliases"].get(name)
        if previous is None:
            commands.append("/alias del " + name)
        elif previous[1]:
            commands.append("/alias addreplacecompletion %s %s %s" % (
                previous[1], name, previous[0]))
        else:
            commands.append("/alias addreplace %s %s" % (name, previous[0]))

    for name in keys:
        context, key = KEY_RE.fullmatch(name).groups()
        label = KEY_CONTEXTS.get(context)
        if label is None:
            problems.append("%s: unknown key context" % name)
            continue
        previous = old.get(name)
        context_arg = label + " " if label else ""     # "search " or ""
        if previous is None:
            commands.append("/key unbind%s%s%s" % (
                "ctxt " if label else " ", context_arg, key))
        else:
            commands.append("/key bind%s%s%s %s" % (
                "ctxt " if label else " ", context_arg, key, previous[0]))

    for name in sorted(bars):
        commands += restore_bar(name, entity(old, BAR_RE, name),
                                entity(new, BAR_RE, name))
    for name in sorted(triggers):
        commands += restore_trigger(name, entity(old, TRIGGER_RE, name),
                                    entity(new, TRIGGER_RE, name))
    for name in sorted(proxies):
        commands += restore_proxy(name, entity(old, PROXY_RE, name),
                                  entity(new, PROXY_RE, name))

    for name in palette:
        color = PALETTE_RE.fullmatch(name).group(1)
        previous = old.get(name)
        commands.append("/color unalias %s" % color if previous is None
                        else "/color alias %s %s" % (color, previous[0]))

    for name in plain:
        previous = old.get(name)
        if previous is None and NOTIFY_RE.fullmatch(name):
            commands.append("/unset " + name)
        elif previous is None:
            problems.append("%s was added: remove it yourself" % name)
        elif previous[1]:
            commands.append("/set -null %s" % name)
        else:
            commands.append("/set %s %s" % (name, quoted(previous[0])))

    commands += restore_ignores(before["ignores"], after["ignores"])
    for name in sorted(diff["filters"]):
        commands += restore_filter(name, before["filters"].get(name),
                                   after["filters"].get(name))
    return commands, problems


def restore_bar(name, old, new):
    if not old:
        return ["/bar del " + name]
    commands = []
    if not new:
        # conditions are set afterwards: they may hold spaces, which /bar add
        # can't take in its "type,conditions" argument
        commands.append("/bar add %s %s %s %s %s %s" % (
            name, old["type"], old["position"], old["size"],
            "1" if old.get("separator") == "on" else "0", old["items"]))
        new = {key: old[key] for key in ("type", "position", "size", "items")
               if key in old}
        new["separator"] = "on" if old.get("separator") == "on" else "off"
        new["conditions"] = ""
    for key, value in sorted(old.items()):
        if new.get(key) != value:
            commands.append("/set weechat.bar.%s.%s %s" % (name, key,
                                                           quoted(value)))
    return commands


def restore_proxy(name, old, new):
    if not old:
        return ["/proxy del " + name]
    commands = []
    if not new:
        commands.append("/proxy add %s %s %s %s%s" % (
            name, old["type"], old["address"], old["port"],
            " " + old["username"] if old.get("username") else ""))
        new = {key: old[key] for key in ("type", "address", "port",
                                         "username") if key in old}
    for key, value in sorted(old.items()):
        if new.get(key) != value:
            command = "/set weechat.proxy.%s.%s %s" % (name, key,
                                                       quoted(value))
            # the password must not be printed
            commands.append("/mute " + command if key == "password"
                            else command)
    return commands


def restore_trigger(name, old, new):
    if not old:
        return ["/trigger del " + name]
    commands = []
    if not new:
        # addoff, then every property; enabled last, as it was
        commands.append("/trigger addoff %s %s" % (name, old["hook"]))
        new = {"hook": old["hook"], "enabled": "off"}
    for key, value in sorted(old.items(), key=lambda item: (
            item[0] == "enabled", item[0])):
        if new.get(key) != value:
            commands.append("/set trigger.trigger.%s.%s %s" % (
                name, key, quoted(value)))
    return commands


def restore_ignores(old, new):
    """Delete the ones that were added, then add the ones that were removed.
    /ignore del takes a number, which changes as ignores come and go (also
    through later undos), so the delete is written with the ignore itself
    and turned into a number by resolve() when it runs. A stored mask is
    "^...$" around what was typed, so it is added back as a regular
    expression without those."""
    commands = [IGNORE_DEL + key for key in new if key not in old]
    for key, (mask, server, channel) in old.items():
        if key not in new:
            if mask.startswith("^") and mask.endswith("$"):
                mask = mask[1:-1]
            commands.append("/ignore add re:%s %s %s" % (mask, server,
                                                         channel))
    return commands


def restore_filter(name, old, new):
    if old is None:
        return ["/filter del " + name]
    enabled, buffers, tags, regex = old
    if new is not None and new[1:] == old[1:]:
        return ["/filter %s %s" % ("enable" if enabled else "disable", name)]
    commands = ["/filter addreplace %s %s %s %s" % (name, buffers, tags,
                                                     regex)]
    if not enabled:
        commands.append("/filter disable " + name)
    return commands


def resolve(command):
    """The command to run now: "/ignore del @<ignore>" becomes /ignore del
    with the number that ignore has at this moment; None if it is gone."""
    if not command.startswith(IGNORE_DEL):
        return command
    keys = list(read_ignores())
    key = command[len(IGNORE_DEL):]
    return "/ignore del %d" % (keys.index(key) + 1) if key in keys else None


def mismatches(expected, current):
    """Names in `expected` (from changed()) that are not as they were."""
    wrong = []
    for kind in KINDS:
        for name, value in expected[kind].items():
            if current[kind].get(name) != value:
                wrong.append(name)
    return sorted(wrong)
