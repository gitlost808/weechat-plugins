"""What the /ai config model may see, propose and have run.

Everything the model can reach goes through here: option values are
hidden when sensitive, and commands are checked both when proposed and
again when applied."""

import re
import shlex

import weechat


# /ai config: commands the model may propose (checked again on apply)
CONFIG_COMMANDS = ("set", "unset", "key", "filter", "bar", "alias", "proxy",
                   "color", "trigger", "ignore")
# options the model may neither change nor see values of
SENSITIVE_RE = re.compile(r"password|passwd|passphrase|secret|token|api_key"
                          r"|sasl_key|_key$|\.command$", re.I)
# options it may not change: they load code, run commands or reach the API
DENIED_OPTION_RE = re.compile(r"^(weechat\.plugin\.|weechat\.startup\.command"
                              r"|script\.|sec\.|plugins\.var\.python\.ai\."
                              r"|relay\.|fifo\.|exec\.|xfer\.file\.auto_accept"
                              # where a server connects and how safely: not
                              # a matter of how WeeChat looks
                              r"|irc\.server(_default|\.[^.]+)\."
                              r"(addresses|proxy|tls\w*|ssl\w*)$)")
# options that hold what an alias or key binding runs: /set writes them as
# directly as /alias and /key do, so their values get the same body checks
ALIAS_OPTION_RE = re.compile(r"^alias\.cmd\.")
KEY_OPTION_RE = re.compile(r"^weechat\.key(_\w+)?\.")
# options whose value is never shown: commands run at startup often log in
HIDDEN_OPTION_RE = re.compile(r"^(weechat\.startup\.command|sec\.)")
# autojoin is "#a,#b key1,key2": what follows the space are channel keys
AUTOJOIN_RE = re.compile(r"(^|\.)autojoin$")
# a channel key in a command: /join #chan key, /mode #chan +k key
CHANNEL_KEY_RE = re.compile(r"\bjoin\s+(-\S+\s+)*[^\s-]\S*\s+[^\s-]"
                            r"|\+\w*k\b", re.I)
# bulk operations: fine to propose (/ai undo restores them), not to hide
# in an alias or key that runs later
BULK_RE = re.compile(r"^/(alias|filter|bar|proxy|trigger)\s+del\s.*\*"
                     r"|^/key\s+resetall|^/ignore\s+del\s+-all", re.I)
# commands that carry credentials: an alias or key running one is not shown
SERVICES_RE = re.compile(r"nickserv|chanserv|authserv|\bidentify\b|\boper\b"
                         r"|\blogin\b|\bauth\b|\bpass\b|\bghost\b|\bregain\b"
                         r"|\brecover\b|\brelease\b|\bregister\b", re.I)
# subcommands of a body command that can bind keys or run things
BODY_DENIED_SUBCOMMANDS = {"buffer": ("set", "setauto", "setvar", "delvar")}
# commands an alias or key binding the model proposes may run: the ones above
# (checked like top-level ones) and these, which are harmless to bind
BODY_COMMANDS = CONFIG_COMMANDS + (
    "help", "join", "part", "msg", "query", "me", "notice", "nick", "away",
    "whois", "names", "topic", "mode", "list", "invite", "kick", "quote",
    "buffer", "window", "close", "clear", "hotlist", "layout", "print")
# a trigger runs its command when an event happens, with parts of the event
# (${tg_message}, ${tg_nick}, ...) in it, which anyone on IRC can choose: so
# it only gets commands that show things. Nothing that sends (/msg would
# forward every incoming message), joins or parts (/join ${tg_message}), or
# changes settings; /buffer and /window only without ${...}, as
# "/buffer ${tg_message}" would let the sender pick the subcommand (close)
TRIGGER_COMMANDS = ("print", "buffer", "window", "clear", "hotlist", "help")
TRIGGER_NO_EXPRESSIONS = ("buffer", "window")
TRIGGER_DENIED_SUBCOMMANDS = {"buffer": BODY_DENIED_SUBCOMMANDS["buffer"] + (
    "close", "closeall", "merge", "unmerge", "move", "swap", "renumber",
    "hide", "unhide", "cycle"),
    "window": ("splith", "splitv", "merge", "zoom", "resize", "balance",
               "swap")}
# hooks that only react to events; not command (it can replace a real
# command), timer (repeats on its own), process and url (run programs, fetch
# pages), and not modifier: on irc_in*/irc_out* it carries the raw IRC line,
# and its regex could rewrite or redirect what you send or receive
TRIGGER_HOOKS = ("signal", "hsignal", "line", "print", "config")
TRIGGER_SUBCOMMANDS = ("list", "listfull", "listdefault", "add", "addoff",
                       "addreplace", "set", "rename", "copy", "enable",
                       "disable", "toggle", "restart", "show", "del",
                       "restore", "monitor")
IGNORE_SUBCOMMANDS = ("list", "add", "del")
# notify levels are options that /set can create (weechat.notify.<buffer>)
NOTIFY_OPTION_RE = re.compile(r"weechat\.notify\..+")
TRIGGER_HOOK_OPTION_RE = re.compile(r"trigger\.trigger\..+\.hook")
TRIGGER_OPTION_RE = re.compile(r"trigger\.trigger\.(.+)\.(\w+)")
# WeeChat's own triggers that keep typed passwords off the screen and out of
# the logs; they stay as they are
PROTECTED_TRIGGERS = ("cmd_pass", "cmd_pass_register", "msg_auth",
                      "server_pass")
# what can be done to a named trigger that could rewrite or expose
# something: the first argument names the trigger
TRIGGER_CHANGES = ("set", "rename", "copy", "disable", "toggle", "del",
                   "addreplace")
# ${...} expressions that only format text; every other form (sec.*, env:,
# eval:, hdata:, info: ...) can read secrets or run code
SAFE_EXPRESSIONS = ("color", "if", "raw", "esc", "cut", "cutscr", "repeat",
                    "rev", "revscr", "lower", "upper", "chars", "length",
                    "lengthscr", "calc", "date", "translate")


def read_option(il):
    """Read the current option of an "option" infolist."""
    return {
        "name": weechat.infolist_string(il, "full_name"),
        "type": weechat.infolist_string(il, "type"),
        "value": weechat.infolist_string(il, "value"),
        "default": weechat.infolist_string(il, "default_value"),
        "null": weechat.infolist_integer(il, "value_is_null"),
        "default_null": weechat.infolist_integer(il, "default_value_is_null"),
        "min": weechat.infolist_integer(il, "min"),
        "max": weechat.infolist_integer(il, "max"),
        "values": weechat.infolist_string(il, "string_values"),
        "description": weechat.infolist_string(il, "description"),
    }


def iter_options(mask):
    """Yield the options whose full name matches the mask (* allowed)."""
    il = weechat.infolist_get("option", "", mask)
    try:
        while il and weechat.infolist_next(il):
            yield read_option(il)
    finally:
        if il:
            weechat.infolist_free(il)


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


def shown_body(text):
    """What an alias or key binding runs, unless it may hold a secret."""
    if (SENSITIVE_RE.search(text) or SERVICES_RE.search(text)
            or CHANNEL_KEY_RE.search(text)):
        return "(hidden: may contain a credential)"
    return text


def shown_value(option, key="value"):
    """An option's value as the model may see it (secrets hidden)."""
    value, name = option[key], option["name"]
    if SENSITIVE_RE.search(name) and value \
            and not value.startswith("${sec."):
        return "(hidden)"
    if HIDDEN_OPTION_RE.search(name) and value:
        return "(hidden)"
    if AUTOJOIN_RE.search(name) and " " in value:
        return value.partition(" ")[0] + " (keys hidden)"
    if ALIAS_OPTION_RE.search(name) or KEY_OPTION_RE.search(name):
        return shown_body(value)    # e.g. an alias for /msg nickserv identify
    return "null" if option["null"] and key == "value" else value


def check_expressions(text):
    """Return a reason if text has a ${...} expression that could read
    secrets or run code, else None.

    WeeChat evaluates ${option} (any option, passwords included), builds
    names from nested expressions and evaluates strings again with
    ${eval:...}, so this accepts only formatting expressions
    (SAFE_EXPRESSIONS) and plain names that are not sensitive.
    """
    pos = text.find("${")
    while pos != -1:
        depth = 0
        for end in range(pos + 1, len(text)):
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            if depth == 0:
                break
        else:
            return "unbalanced ${...} expression"
        body = text[pos + 2:end].strip()
        head, colon, _ = body.partition(":")
        head = head.strip()
        if "${" in head:
            return "${...} may not build the name of another expression"
        if colon and head not in SAFE_EXPRESSIONS:
            return "${%s:...} is not allowed here" % head
        if not colon and (SENSITIVE_RE.search(body)
                          or DENIED_OPTION_RE.search(body)):
            return "${%s} would read a secret" % body
        pos = text.find("${", pos + 2)
    return None


def check_body(body, slash_optional, allowed=BODY_COMMANDS,
               who="an alias or key", denied=BODY_DENIED_SUBCOMMANDS):
    """Check the command an alias, key binding or trigger runs.

    It runs later, by the user or by an event, so the body gets the same
    checks as a proposed command, plus an allowlist of what it may run.
    Returns a reason or None.
    """
    body = body.strip()
    if len(body) >= 2 and body[0] == body[-1] == '"':
        body = body[1:-1].strip()           # /key quotes spaces this way
    if not body:
        return None
    if body.startswith("//") or not (slash_optional
                                     or body.startswith("/") or body == "-"):
        return "the command it runs must start with a single /"
    if body == "-":
        return None                         # /key: disables the key
    body = "/" + body.lstrip("/") if slash_optional else body
    name = body[1:].partition(" ")[0].lower()
    if name not in allowed:
        return "%s may not run /%s (allowed: %s)" % (
            who, name, ", ".join("/" + c for c in allowed))
    if BULK_RE.search(body):
        return ("%s may not delete by mask or reset all keys: "
                "it would run later, where /ai undo can't revert it" % who)
    if name in CONFIG_COMMANDS:
        return check_command(body, nested=True)[1]
    sub = body[1:].partition(" ")[2].split(None, 1)[:1]
    if sub and sub[0].lower() in denied.get(name, ()):
        return "%s may not run /%s %s" % (who, name, sub[0])
    if allowed is TRIGGER_COMMANDS and name in TRIGGER_NO_EXPRESSIONS \
            and "${" in body:
        return "%s may not use ${...} in /%s" % (who, name)
    return None


def check_alias(rest):
    sub, _, args = rest.partition(" ")
    sub = sub.lower()
    # add|addreplace <name> [<command>]; addcompletion|addreplacecompletion
    # <completion> <name> [<command>]
    words = {"add": 1, "addreplace": 1, "addcompletion": 2,
             "addreplacecompletion": 2}.get(sub)
    parts = args.split(None, words) if words else []
    if words and len(parts) > words:
        return check_body(parts[words], True)
    return None


def check_key(rest):
    sub, _, args = rest.partition(" ")
    sub = sub.lower()
    # bind <key> [<command>]; bindctxt <context> <key> [<command>]
    words = {"bind": 1, "bindctxt": 2}.get(sub)
    parts = args.split(None, words) if words else []
    if words and len(parts) > words:
        return check_body(parts[words], False)
    return None


def check_proxy(rest):
    parts = [word.lower() for word in rest.split()]
    if parts[:1] in (["add"], ["addreplace"]) and len(parts) > 6:
        return "a proxy password is a secret: set it yourself"
    if parts[:1] == ["set"] and parts[2:3] == ["password"]:
        return "a proxy password is a secret: set it yourself"
    return None


def check_trigger_hook(hook):
    if hook.strip().lower() not in TRIGGER_HOOKS:
        return "a trigger may only use these hooks: %s" % ", ".join(
            TRIGGER_HOOKS)
    return None


def check_trigger_command(body):
    return check_body(body, False, TRIGGER_COMMANDS, "a trigger",
                      TRIGGER_DENIED_SUBCOMMANDS)


def check_trigger_target(name, sub, prop=None):
    """Refuse changes to the triggers that hide passwords, and to a modifier
    trigger's arguments and regex (the arguments say which message it sees,
    the regex rewrites it: irc_out1_privmsg is what you send)."""
    if name in PROTECTED_TRIGGERS:
        return "trigger %s hides passwords: leave it as it is" % name
    rewrites = sub in ("rename", "copy") or (
        sub == "set" and prop in ("arguments", "regex"))
    if rewrites:
        hook = option_info("trigger.trigger.%s.hook" % name)
        if hook and hook["value"].strip().lower() == "modifier":
            return ("trigger %s is a modifier trigger, which can rewrite "
                    "the messages you send or receive: leave it as it is"
                    % name)
    return None


def check_trigger(rest):
    try:
        words = shlex.split(rest)
    except ValueError:
        return "cannot read the quotes in the trigger arguments"
    sub = words[0].lower() if words else ""
    if sub not in TRIGGER_SUBCOMMANDS:
        return "/trigger %s is not allowed (allowed: %s)" % (
            sub, ", ".join(TRIGGER_SUBCOMMANDS))
    args = words[1:]
    if sub in ("disable", "toggle", "del"):
        # these take several names and -all
        if any("*" in word or word == "-all" for word in args):
            return ("/trigger %s takes trigger names, not a mask or -all: "
                    "it could hit the triggers that hide passwords" % sub)
        for word in args:
            reason = check_trigger_target(word, sub)
            if reason:
                return reason
    elif sub in TRIGGER_CHANGES and args:
        reason = check_trigger_target(args[0], sub, args[1] if len(args) > 1
                                      else None)
        if reason:
            return reason
    if sub in ("add", "addoff", "addreplace"):
        # <name> <hook> [<arguments> [<conditions> [<regex> [<command>]]]]
        if len(args) < 2:
            return "missing name or hook"
        reason = check_trigger_hook(args[1])
        if reason is None and len(args) > 5:
            reason = check_trigger_command(args[5])
        return reason
    if sub == "set" and len(args) >= 3:
        value = " ".join(args[2:])
        if args[1] == "hook":
            return check_trigger_hook(value)
        if args[1] == "command":
            return check_trigger_command(value)
    return None


def check_ignore(rest):
    sub = rest.split(None, 1)[0].lower() if rest.split() else ""
    if sub not in IGNORE_SUBCOMMANDS:
        return "/ignore %s is not allowed (allowed: %s)" % (
            sub, ", ".join(IGNORE_SUBCOMMANDS))
    return None


# checks for the allowed commands other than /set and /unset
COMMAND_CHECKS = {"alias": check_alias, "key": check_key,
                  "proxy": check_proxy, "trigger": check_trigger,
                  "ignore": check_ignore}


def check_command(command, nested=False):
    """Return (command, None) if it may be proposed, else (None, reason).

    nested: the command is the body of an alias or key, where $1, $* ...
    stand for arguments that are not known yet.
    """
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
    reason = check_expressions(command)
    if reason:
        return None, reason
    if name not in ("set", "unset"):
        check = COMMAND_CHECKS.get(name)
        reason = check(rest.strip()) if check else None
        return (None, reason) if reason else (command, None)
    parts = rest.split(None, 1)
    if not parts:
        return None, "missing option"
    option = option_info(parts[0])
    if not option and name == "set" and NOTIFY_OPTION_RE.fullmatch(parts[0]):
        option = {"name": parts[0], "type": "enum", "value": "", "default": "",
                  "values": "none|highlight|message|all", "null": 0,
                  "default_null": 0, "min": 0, "max": 0, "description": ""}
    if not option:
        return None, "no option named %s (use search_options)" % parts[0]
    if DENIED_OPTION_RE.search(option["name"]):
        return None, "%s may not be changed here" % option["name"]
    if SENSITIVE_RE.search(option["name"]):
        return None, ("%s holds a secret: set it yourself, e.g. with "
                      "/secure" % option["name"])
    match = TRIGGER_OPTION_RE.fullmatch(option["name"])
    if match:
        reason = check_trigger_target(match.group(1), "set", match.group(2))
        if reason:
            return None, reason
    if name == "unset":
        if len(parts) > 1:
            return None, "too many arguments"
        return command, None
    if len(parts) < 2:
        return None, "missing value"
    value = parts[1].strip()
    if TRIGGER_HOOK_OPTION_RE.fullmatch(option["name"]):
        reason = check_trigger_hook(value.strip('"'))
    elif ALIAS_OPTION_RE.search(option["name"]):
        reason = check_body(value, True)
    elif KEY_OPTION_RE.search(option["name"]):
        reason = check_body(value, False)
    else:
        reason = None if nested and "$" in value \
            else check_value(option, value)
    return (None, reason) if reason else (command, None)


def check_value(option, value):
    """Return a reason if value does not suit the option, else None."""
    kind = option["type"]
    if kind == "boolean" and value.lower() not in ("on", "off", "toggle"):
        return "%s takes on, off or toggle" % option["name"]
    # WeeChat takes the names only, not their numbers
    if kind == "enum" and value not in option["values"].split("|"):
        return "%s takes one of: %s" % (option["name"], option["values"])
    if kind == "integer" and re.fullmatch(r"\d+", value) \
            and not option["min"] <= int(value) <= option["max"]:
        return "%s takes %d..%d" % (option["name"], option["min"],
                                    option["max"])
    return None
