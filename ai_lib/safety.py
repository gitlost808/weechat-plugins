"""What the /ai config model may see, propose and have run.

Everything the model can reach goes through here: option values are
hidden when sensitive, and commands are checked both when proposed and
again when applied."""

import re

import weechat


# /ai config: commands the model may propose (checked again on apply)
CONFIG_COMMANDS = ("set", "unset", "key", "filter", "bar", "alias", "proxy",
                   "color")
# options the model may neither change nor see values of
SENSITIVE_RE = re.compile(r"password|passwd|passphrase|secret|token|api_key"
                          r"|sasl_key|_key$|\.command$", re.I)
# options it may not change: they load code, run commands or reach the API
DENIED_OPTION_RE = re.compile(r"^(weechat\.plugin\.|weechat\.startup\.command"
                              r"|script\.|sec\.|plugins\.var\.python\.ai\.)")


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


def shown_value(option, key="value"):
    """An option's value as the model may see it (secrets hidden)."""
    if SENSITIVE_RE.search(option["name"]) and option[key] \
            and not option[key].startswith("${sec."):
        return "(hidden)"
    return "null" if option["null"] and key == "value" else option[key]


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
