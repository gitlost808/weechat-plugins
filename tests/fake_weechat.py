"""A minimal stand-in for the `weechat` module, enough to import and test the
scripts outside WeeChat. Install it with `install()` before importing a script.
"""

import fnmatch
import sys
import types

WEECHAT_RC_OK = 0
WEECHAT_RC_ERROR = -1


def option(name, kind="string", value="", default="", null=0, minimum=0,
           maximum=0, values="", description="", default_null=0):
    return {"full_name": name, "type": kind, "value": value,
            "default_value": default, "value_is_null": null, "min": minimum,
            "max": maximum, "string_values": values,
            "description": description, "default_value_is_null": default_null}


# options known to the fake WeeChat; tests may add to it
OPTIONS = [
    option("irc.look.smart_filter", "boolean", "on", "on"),
    option("irc.look.server_buffer", "enum", "merge_with_core",
           "merge_with_core", values="merge_with_core|merge_without_core"
                                     "|independent"),
    option("irc.look.nick_completion_smart", "integer", "2", "2",
           minimum=0, maximum=2),
    option("irc.look.part_message", "string", "bye", "", description="x"),
    option("irc.server.libera.addresses", "string", "x", ""),
    option("irc.server.libera.proxy", "string", "x", ""),
    option("irc.server.libera.tls", "string", "x", ""),
    option("irc.server.libera.tls_verify", "string", "x", ""),
    option("irc.server.libera.tls_cert", "string", "x", ""),
    option("irc.server.libera.tls_fingerprint", "string", "x", ""),
    option("irc.server.libera.tls_priorities", "string", "x", ""),
    option("irc.server_default.addresses", "string", "x", ""),
    option("irc.server_default.proxy", "string", "x", ""),
    option("irc.server_default.tls", "string", "x", ""),
    option("irc.server_default.tls_verify", "string", "x", ""),
    option("irc.server_default.tls_cert", "string", "x", ""),
    option("irc.server_default.tls_fingerprint", "string", "x", ""),
    option("irc.server_default.tls_priorities", "string", "x", ""),
    option("irc.server.my.net.tls_verify", "string", "x", ""),
    option("irc.server.my.net.addresses", "string", "x", ""),
    option("irc.server.libera.password", "string", "hunter2", ""),
    option("irc.server.libera.sasl_password", "string", "hunter2", ""),
    option("irc.server.libera.sasl_key", "string", "key.pem", ""),
    option("irc.server.libera.command", "string", "/msg nickserv x", ""),
    option("irc.server.libera.autojoin", "string", "#a", ""),
    option("weechat.startup.command_after_plugins", "string",
           "/msg nickserv identify hunter2", ""),
    option("weechat.startup.command_before_plugins", "string",
           "/print hello", ""),
    option("irc.server.libera2.autojoin", "string", "#a,#b key1,key2", ""),
    option("irc.server_default.autojoin", "string", "#c", ""),
    option("sec.crypt.hash_algo", "enum", "sha512", "sha256"),
    option("weechat.plugin.autoload", "string", "*", "*"),
    option("script.scripts.url", "string", "https://x", "https://x"),
    option("sec.crypt.cipher", "enum", "aes256", "aes256",
           values="aes128|aes192|aes256"),
    option("plugins.var.python.ai.api_key", "string", "sk-live", ""),
    option("plugins.var.python.ai.model", "string", "gpt", ""),
    option("plugins.var.python.other.token", "string", "", ""),
    option("alias.cmd.j", "string", "/join", "/join"),
    option("weechat.key.meta-q", "string", "/buffer #weechat", ""),
    option("weechat.key_search.f12", "string", "/input search_stop", ""),
    option("weechat.key_mouse.@chat:button1", "string", "/window 1", ""),
    option("relay.network.bind_address", "string", "", ""),
    option("fifo.file.enabled", "boolean", "on", "on"),
    option("exec.command.default_options", "string", "", ""),
    option("xfer.file.auto_accept_files", "boolean", "off", "off"),
    option("irc.server_default.proxy", "string", "", ""),
    option("weechat.key.meta-x", "string", "/print K", "/buffer zoom"),
    option("weechat.key.ctrl-a", "string", "/input move_beginning_of_line",
           "/input move_beginning_of_line"),
    option("weechat.key.meta-y", "string", "/msg nickserv identify hunter2",
           "", default_null=1),
    option("weechat.key.meta-z", "string", "/set irc.server.libera.password "
           "hunter2", "", default_null=1),
    option("trigger.trigger.t1.hook", "string", "signal", "signal"),
    option("trigger.trigger.t1.command", "string", "/print x", ""),
    option("trigger.trigger.t1.arguments", "string", "x", ""),
    option("trigger.trigger.t1.enabled", "boolean", "on", "on"),
    option("trigger.trigger.t1.conditions", "string", "", ""),
    option("trigger.trigger.t1.regex", "string", "", ""),
    option("trigger.trigger.cmd_pass.hook", "string", "modifier", "modifier"),
    option("trigger.trigger.cmd_pass.arguments", "string",
           "irc_command_auth", ""),
    option("trigger.trigger.cmd_pass.enabled", "boolean", "on", "on"),
    option("trigger.trigger.t2.hook", "string", "modifier", "modifier"),
    option("trigger.trigger.t2.arguments", "string", "irc_in2_privmsg", ""),
    option("trigger.trigger.t2.command", "string",
           "/msg nickserv identify hunter2", ""),
    option("trigger.trigger.t2.regex", "string",
           "/(password )\\S+/${re:1}${hide:*,${re:2}}/", ""),
    option("trigger.trigger.t2.enabled", "boolean", "off", "off"),
    option("trigger.trigger.t2.conditions", "string", "${sec.data.x}", ""),
    option("weechat.key.meta-w", "string", "/print ok",
           "/msg nickserv identify hunter2"),
    option("weechat.bar.buflist.type", "enum", "root", "root"),
    option("weechat.bar.buflist.position", "enum", "left", "left"),
    option("weechat.bar.buflist.size", "integer", "0", "0"),
    option("weechat.bar.buflist.items", "string", "buflist", "buflist"),
    option("weechat.bar.buflist.priority", "integer", "100", "100"),
    option("weechat.bar.my.bar.type", "enum", "window", "window"),
    option("weechat.bar.my.bar.items", "string", "time", "time"),
]

# rows of the "filter" and "alias" infolists
FILTERS = [
    {"name": "joinquit", "enabled": 1, "buffer_name": "*",
     "tags": "irc_join,irc_part,irc_quit", "regex": "*"},
    {"name": "toto", "enabled": 0, "buffer_name": "irc.libera.#a",
     "tags": "nick_toto", "regex": "x" * 300},
]
IGNORES = [{"mask": "^nasty$", "server": "*", "channel": "*"},
           {"mask": "^^spam.*$$", "server": "libera", "channel": "#chan"}]
ALIASES = [
    {"name": "j", "command": "/join"},
    {"name": "jn", "command": "/join -noswitch $1"},
    {"name": "jk", "command": "/join #a,#b key1,key2"},
    {"name": "mk", "command": "/mode #a +k key1"},
    {"name": "mo", "command": "/mode $channel +o $nick"},
    {"name": "ns", "command": "/msg nickserv identify hunter2"},
    {"name": "op", "command": "/oper me hunter2"},
    {"name": "secretive", "command": "/set irc.look.part_message hunter2 "
                                     "password"},
]


class Infolist:
    def __init__(self, rows):
        self.rows = rows
        self.index = -1
        self.freed = False


def infolist_get(name, pointer, arguments):
    if name == "option":
        # like WeeChat: the argument is a mask matched against the full name
        return Infolist([o for o in OPTIONS
                         if fnmatch.fnmatchcase(o["full_name"], arguments)])
    if name == "filter":
        return Infolist(list(FILTERS))
    if name == "alias":
        return Infolist(list(ALIASES))
    if name == "irc_ignore":
        return Infolist(list(IGNORES))
    return Infolist([])


def infolist_next(il):
    il.index += 1
    return il.index < len(il.rows)


def infolist_string(il, key):
    return il.rows[il.index].get(key, "")


def infolist_integer(il, key):
    return il.rows[il.index].get(key, 0)


def infolist_free(il):
    il.freed = True


class Recorder:
    """Records what a script printed and the commands it ran."""

    def __init__(self):
        self.printed = []
        self.commands = []
        self.urls = []
        self.config = {}
        self.command_result = WEECHAT_RC_OK

    def reset(self):
        self.__init__()


recorder = Recorder()


def _command(buffer, command):
    recorder.commands.append(command)
    return recorder.command_result


def install():
    """Put the fake module in sys.modules (once) and return it."""
    if isinstance(sys.modules.get("weechat"), types.ModuleType) \
            and hasattr(sys.modules["weechat"], "recorder"):
        return sys.modules["weechat"]
    w = types.ModuleType("weechat")
    w.recorder = recorder
    w.WEECHAT_RC_OK = WEECHAT_RC_OK
    w.WEECHAT_RC_ERROR = WEECHAT_RC_ERROR
    w.register = lambda *args: False          # skips hook setup on import
    w.config_get_plugin = lambda name: recorder.config.get(name, "")
    w.infolist_get = infolist_get
    w.infolist_next = infolist_next
    w.infolist_string = infolist_string
    w.infolist_integer = infolist_integer
    w.infolist_free = infolist_free
    w.buffer_search = lambda plugin, name: "buffer"
    w.buffer_new = lambda *args: "buffer"
    w.buffer_set = lambda *args: 1
    w.prefix = lambda name: ""
    w.color = lambda name: ""
    w.info_get = lambda name, args: "4.0"
    w.string_remove_color = lambda text, replacement: text
    w.prnt = lambda buffer, text: recorder.printed.append(text)
    w.prnt_date_tags = lambda buffer, date, tags, text: \
        recorder.printed.append(text)
    w.command = _command
    w.string_eval_expression = lambda text, *rest: text
    w.hook_url = lambda *args: recorder.urls.append(args) or "hook"
    sys.modules["weechat"] = w
    return w
