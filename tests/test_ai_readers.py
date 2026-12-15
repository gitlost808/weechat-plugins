"""Tests for the read-only /ai config tools (what the model can see of the
user's setup): what they show, and that no secret ever reaches the model.
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.dont_write_bytecode = True

import fake_weechat

weechat = fake_weechat.install()
from ai_lib import config_assistant, readers, safety  # noqa: E402

# values in the fixtures that must never be shown
SECRETS = ("hunter2", "key.pem", "sk-live", "nickserv", "identify", "key1",
           "key2")


def tool(tool_name, **args):
    call = {"function": {"name": tool_name, "arguments": json.dumps(args)}}
    return config_assistant.run_tool(call, {"proposals": []})


class ChangedOptions(unittest.TestCase):
    def test_lists_only_options_that_differ_from_the_default(self):
        result = readers.changed_options("irc.look.*")
        self.assertIn("irc.look.part_message = bye\n", result + "\n")
        self.assertNotIn("irc.look.smart_filter", result)   # unchanged

    def test_null_versus_default(self):
        row = fake_weechat.option("irc.look.nulled", value="", default="x",
                                  null=1)
        fake_weechat.OPTIONS.append(row)
        try:
            self.assertIn("irc.look.nulled = null (default: x)",
                          readers.changed_options("irc.look.*"))
        finally:
            fake_weechat.OPTIONS.remove(row)

    def test_mask_is_optional_and_trimmed(self):
        self.assertEqual(readers.changed_options(""),
                         readers.changed_options("*"))
        self.assertEqual(readers.changed_options("  irc.look.*  "),
                         readers.changed_options("irc.look.*"))

    def test_nothing_changed(self):
        self.assertEqual(readers.changed_options("nothing.here.*"),
                         "no changed options match nothing.here.*")

    def test_long_results_are_cut(self):
        rows = [fake_weechat.option("many.opt%03d" % i, value="1",
                                    default="0") for i in range(100)]
        fake_weechat.OPTIONS.extend(rows)
        try:
            result = readers.changed_options("many.*")
        finally:
            for row in rows:
                fake_weechat.OPTIONS.remove(row)
        self.assertEqual(len(result.splitlines()), readers.MAX_LISTED + 1)
        self.assertIn("40 more", result)

    def test_secret_options_are_hidden(self):
        result = readers.changed_options("irc.server.libera.*")
        self.assertIn("irc.server.libera.password = (hidden)", result)
        self.assertIn("irc.server.libera.sasl_key = (hidden)", result)


class ListSetup(unittest.TestCase):
    def test_filters(self):
        result = readers.list_setup("filters")
        self.assertIn("joinquit [on] buffers: *, tags: "
                      "irc_join,irc_part,irc_quit, regex: *", result)
        self.assertIn("toto [off] buffers: irc.libera.#a", result)
        self.assertNotIn("x" * 101, result)           # regex is cut

    def test_aliases(self):
        result = readers.list_setup("aliases")
        self.assertIn("j => /join", result)

    def test_bars(self):
        result = readers.list_setup("bars")
        self.assertIn("buflist: type=root, position=left, size=0, "
                      "items=buflist", result)
        self.assertIn("my.bar: type=window, items=time", result)  # dotted
        self.assertNotIn("priority", result)

    def test_keys_show_only_added_or_changed(self):
        result = readers.list_setup("keys")
        self.assertIn("meta-x => /print K (default: /buffer zoom)", result)
        self.assertIn("meta-q => /buffer #weechat\n", result + "\n")  # added
        self.assertIn("search f12 => /input search_stop", result)
        self.assertIn("mouse @chat:button1 => /window 1", result)
        self.assertNotIn("ctrl-a", result)                         # default

    def test_argument_is_trimmed_and_checked(self):
        self.assertEqual(readers.list_setup(" Filters "),
                         readers.list_setup("filters"))
        for what in ("", "buffers", "all", "filters; /quit"):
            self.assertEqual(readers.list_setup(what),
                             "what must be one of: filters, bars, aliases, "
                             "keys, triggers, ignores")

    def test_triggers(self):
        result = readers.list_setup("triggers")
        self.assertIn("t1 [on] hook: signal x, conditions: , regex: , "
                      "command: /print x", result)
        self.assertIn("t2 [off] hook: modifier irc_in2_privmsg", result)

    def test_trigger_commands_that_carry_credentials_are_hidden(self):
        result = readers.list_setup("triggers")
        self.assertIn("command: (hidden: may contain a credential)", result)
        self.assertNotIn("hunter2", result)
        self.assertNotIn("nickserv", result)

    def test_ignores_are_numbered(self):
        result = readers.list_setup("ignores")
        self.assertEqual(result.splitlines(), [
            "1. ^nasty$ (server: *, channel: *)",
            "2. ^^spam.*$$ (server: libera, channel: #chan)"])

    def test_empty_setups(self):
        saved = list(fake_weechat.FILTERS)
        del fake_weechat.FILTERS[:]
        try:
            self.assertEqual(readers.list_setup("filters"), "no filters")
        finally:
            fake_weechat.FILTERS.extend(saved)


class NoSecretsReachTheModel(unittest.TestCase):
    def outputs(self):
        for what in ("filters", "bars", "aliases", "keys", "triggers",
                     "ignores", "", "x"):
            yield tool("list_setup", what=what)
        for mask in ("", "*", "irc.*", "weechat.key*", "irc.server.*",
                     "weechat.startup.*", "sec.*", "irc.server*",
                     "plugins.var.*", "weechat.*", "alias.*",
                     "irc.server.libera.password"):
            yield tool("changed_options", mask=mask)

    def test_no_tool_output_contains_a_secret(self):
        seen = 0
        for output in self.outputs():
            seen += 1
            for secret in SECRETS:
                self.assertNotIn(secret, output.lower(), output)
        self.assertGreater(seen, 10)

    def test_credential_aliases_and_keys_are_marked_hidden(self):
        aliases = readers.list_setup("aliases")
        for name in ("ns", "op", "secretive", "jk", "mk"):
            self.assertIn("%s => (hidden" % name, aliases)
        for name, body in (("j", "/join"), ("jn", "/join -noswitch $1"),
                           ("mo", "/mode $channel +o $nick")):
            self.assertIn("%s => %s\n" % (name, body), aliases + "\n")
        keys = readers.list_setup("keys")
        self.assertIn("meta-y => (hidden", keys)
        self.assertIn("meta-z => (hidden", keys)
        self.assertIn("meta-w => /print ok (default: (hidden", keys)
        self.assertNotIn("(default: )", keys)

    def test_shown_body(self):
        for text in ("/msg NickServ identify x", "/msg chanserv op #a",
                     "/oper a b", "/quote pass x", "/set a.b.password x",
                     "/set x.token y", "/msg authserv auth a b",
                     "/join #a,#b key1,key2", "/join -noswitch #a k",
                     "/mode #a +k key", "/mode #a +ik key", "/MODE #a +k k"):
            self.assertTrue(safety.shown_body(text).startswith("(hidden"),
                            text)
        for text in ("/join", "/join #weechat", "/join -noswitch $1",
                     "/mode #a +o nick", "/mode #a -k", "/window splith",
                     "/buffer #weechat",
                     "/set irc.look.smart_filter off", "/msg $1 hi $2-"):
            self.assertEqual(safety.shown_body(text), text)


class OtherPlacesForSecrets(unittest.TestCase):
    """Options whose names give no hint: startup commands (often a login),
    autojoin (channel keys after the space) and secured data."""

    def shown(self, name):
        return safety.shown_value(safety.option_info(name))

    def test_startup_commands_are_hidden(self):
        for name in ("weechat.startup.command_after_plugins",
                     "weechat.startup.command_before_plugins"):
            self.assertEqual(self.shown(name), "(hidden)")
            for result in (tool("get_option", name=name),
                           tool("search_options", query=name),
                           tool("changed_options", mask="weechat.startup.*")):
                self.assertNotIn("hunter2", result)
                self.assertNotIn("/print hello", result)

    def test_autojoin_keys_are_hidden(self):
        self.assertEqual(self.shown("irc.server.libera2.autojoin"),
                         "#a,#b (keys hidden)")
        self.assertEqual(self.shown("irc.server.libera.autojoin"), "#a")
        self.assertEqual(self.shown("irc.server_default.autojoin"), "#c")
        result = tool("changed_options", mask="irc.server*")
        self.assertIn("irc.server.libera2.autojoin = #a,#b (keys hidden)",
                      result)
        self.assertNotIn("key1", result)

    def test_secured_data_options_are_hidden(self):
        self.assertEqual(self.shown("sec.crypt.hash_algo"), "(hidden)")
        self.assertNotIn("sha512", tool("changed_options", mask="sec.*"))

    def test_empty_values_stay_empty(self):
        row = fake_weechat.option("weechat.startup.command_x", value="")
        fake_weechat.OPTIONS.append(row)
        try:
            self.assertEqual(self.shown("weechat.startup.command_x"), "")
        finally:
            fake_weechat.OPTIONS.remove(row)


class AliasAndKeyOptions(unittest.TestCase):
    """Aliases and keys are options too (alias.cmd.*, weechat.key*.*): every
    way of reading an option has to hide credentials in their commands."""

    def test_get_option_and_search_hide_them(self):
        for name in ("weechat.key.meta-y", "weechat.key.meta-z"):
            for result in (tool("get_option", name=name),
                           tool("search_options", query=name)):
                self.assertIn("(hidden", result)
                self.assertNotIn("hunter2", result)

    def test_harmless_ones_are_shown(self):
        self.assertIn("/buffer #weechat",
                      tool("get_option", name="weechat.key.meta-q"))
        self.assertIn("/join", tool("get_option", name="alias.cmd.j"))

    def test_changed_options_hide_them(self):
        result = tool("changed_options", mask="weechat.key*")
        self.assertIn("weechat.key.meta-y = (hidden", result)
        self.assertIn("weechat.key.meta-q = /buffer #weechat", result)


class ToolPlumbing(unittest.TestCase):
    def test_tools_are_offered_to_the_model(self):
        names = [t["function"]["name"] for t in config_assistant.CONFIG_TOOLS]
        self.assertIn("list_setup", names)
        self.assertIn("changed_options", names)
        enum = [t for t in config_assistant.CONFIG_TOOLS
                if t["function"]["name"] == "list_setup"][0]["function"][
            "parameters"]["properties"]["what"]["enum"]
        self.assertEqual(tuple(enum), readers.KINDS)

    def test_tools_run_through_run_tool(self):
        self.assertIn("joinquit", tool("list_setup", what="filters"))
        self.assertIn("irc.look.part_message",
                      tool("changed_options", mask="irc.look.*"))

    def test_bad_arguments(self):
        for args in ({}, {"what": None}, {"what": 5}, {"what": ["bars"]}):
            self.assertIn("what must be one of", tool("list_setup", **args))
        # a non-string mask is read as text, not as a different query
        self.assertIsInstance(tool("changed_options", mask=7), str)
        self.assertIsInstance(tool("changed_options"), str)

    def test_tools_do_not_run_commands_or_change_state(self):
        weechat.recorder.reset()
        tool("list_setup", what="keys")
        tool("changed_options", mask="*")
        self.assertEqual(weechat.recorder.commands, [])

    def test_results_are_limited(self):
        rows = [fake_weechat.option("big.opt%03d" % i, value="v" * 200,
                                    default="") for i in range(60)]
        fake_weechat.OPTIONS.extend(rows)
        try:
            self.assertLessEqual(len(tool("changed_options", mask="big.*")),
                                 config_assistant.MAX_TOOL_CHARS)
        finally:
            for row in rows:
                fake_weechat.OPTIONS.remove(row)

    def test_infolists_are_freed(self):
        freed = []
        original = fake_weechat.infolist_free
        weechat.infolist_free = lambda il: freed.append(il)
        try:
            for what in ("filters", "bars", "aliases", "keys"):
                readers.list_setup(what)
            readers.changed_options("*")
        finally:
            weechat.infolist_free = original
        self.assertGreaterEqual(len(freed), 9)


if __name__ == "__main__":
    unittest.main()
