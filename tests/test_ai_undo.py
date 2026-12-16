"""Tests for /ai undo: the snapshots, the restore commands derived from
them, and /ai apply and /ai undo around them. tests/headless_undo.py checks
the same restore commands against a real WeeChat.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.dont_write_bytecode = True

import fake_weechat

weechat = fake_weechat.install()
from ai_lib import config_assistant, snapshot, summary  # noqa: E402
from ai_lib.state import history, proposals, undo_stack  # noqa: E402


def state(options=None, filters=None, aliases=None, ignores=None):
    """A snapshot; option values are strings, or None for a null option;
    ignores are (mask, server, channel) tuples in WeeChat's order."""
    return {"options": {name: ("" if value is None else value, value is None)
                        for name, value in (options or {}).items()},
            "filters": dict(filters or {}), "aliases": dict(aliases or {}),
            "ignores": {"\t".join(row): row for row in (ignores or [])}}


def restore(before, after):
    return snapshot.restore_commands(state(**before), state(**after))


class RestoreOptions(unittest.TestCase):
    def test_nothing_changed(self):
        same = {"options": {"a.b.c": "1"}, "filters": {"f": (True, "*", "t",
                                                             "r")}}
        self.assertEqual(restore(same, same), ([], []))

    def test_plain_option(self):
        self.assertEqual(restore({"options": {"irc.look.x": "on"}},
                                 {"options": {"irc.look.x": "off"}}),
                         (['/set irc.look.x "on"'], []))

    def test_null_option(self):
        self.assertEqual(restore({"options": {"irc.look.x": None}},
                                 {"options": {"irc.look.x": "off"}})[0],
                         ["/set -null irc.look.x"])

    def test_value_with_spaces(self):
        self.assertEqual(restore({"options": {"irc.look.x": "a b  c"}},
                                 {"options": {"irc.look.x": ""}})[0],
                         ['/set irc.look.x "a b  c"'])

    def test_only_what_differs(self):
        before = {"options": {"a.x": "1", "a.y": "2", "a.z": "3"}}
        after = {"options": {"a.x": "1", "a.y": "9", "a.z": "3"}}
        self.assertEqual(restore(before, after)[0], ['/set a.y "2"'])

    def test_option_that_did_not_exist_is_reported(self):
        commands, problems = restore({"options": {}},
                                     {"options": {"x.y.z": "1"}})
        self.assertEqual(commands, [])
        self.assertEqual(problems, ["x.y.z was added: remove it yourself"])


class RestoreAliases(unittest.TestCase):
    def test_added_alias_is_deleted(self):
        self.assertEqual(restore({"aliases": {}},
                                 {"aliases": {"j": ("/join", "")}})[0],
                         ["/alias del j"])

    def test_added_alias_with_completion(self):
        commands = restore({"aliases": {}},
                           {"aliases": {"j": ("/join", "%%nick")}})[0]
        self.assertEqual(commands, ["/alias del j"])

    def test_deleted_alias_is_recreated(self):
        self.assertEqual(restore({"aliases": {"j": ("join", "")}},
                                 {"aliases": {}})[0],
                         ["/alias addreplace j join"])

    def test_deleted_alias_keeps_its_completion(self):
        before = {"aliases": {"j": ("/join $1", "%%nick")}}
        self.assertEqual(restore(before, {"aliases": {}})[0],
                         ["/alias addreplacecompletion %%nick j /join $1"])

    def test_replaced_alias(self):
        self.assertEqual(restore({"aliases": {"j": ("/join", "")}},
                                 {"aliases": {"j": ("/part", "")}})[0],
                         ["/alias addreplace j /join"])

    def test_alias_that_gained_a_completion(self):
        self.assertEqual(restore({"aliases": {"j": ("/join", "")}},
                                 {"aliases": {"j": ("/join", "%%nick")}})[0],
                         ["/alias addreplace j /join"])

    def test_renamed_alias(self):
        commands = restore({"aliases": {"a": ("/x", "")}},
                           {"aliases": {"b": ("/x", "")}})[0]
        self.assertEqual(commands, ["/alias addreplace a /x",
                                    "/alias del b"])

    def test_deleted_by_mask(self):
        before = {"aliases": {"a": ("/x", ""), "b": ("/y $1", "%%nick")}}
        self.assertEqual(restore(before, {"aliases": {}})[0],
                         ["/alias addreplace a /x",
                          "/alias addreplacecompletion %%nick b /y $1"])

    def test_alias_name_with_dots(self):
        self.assertEqual(restore({"aliases": {}},
                                 {"aliases": {"a.b": ("/x", "")}})[0],
                         ["/alias del a.b"])


class AliasOptionsAreNotTrusted(unittest.TestCase):
    """WeeChat leaves alias.cmd.* behind after /alias del <mask>, so the
    snapshot ignores those options and reads the aliases themselves."""

    def test_take_reads_aliases_from_the_infolist(self):
        taken = snapshot.take()
        self.assertEqual(taken["aliases"]["j"], ("/join", ""))
        self.assertIn("jn", taken["aliases"])
        self.assertFalse([n for n in taken["options"]
                          if n.startswith("alias.")])


class RestoreKeys(unittest.TestCase):
    def test_added_key_is_unbound(self):
        self.assertEqual(restore({"options": {}}, {"options": {
            "weechat.key.meta-q": "/x"}})[0], ["/key unbind meta-q"])

    def test_removed_or_changed_key_is_bound_again(self):
        before = {"options": {"weechat.key.meta-x": "/buffer zoom"}}
        for after in ({"options": {}},
                      {"options": {"weechat.key.meta-x": "/print K"}}):
            self.assertEqual(restore(before, after)[0],
                             ["/key bind meta-x /buffer zoom"])

    def test_other_contexts(self):
        commands = restore({"options": {}}, {"options": {
            "weechat.key_search.f12": "/x",
            "weechat.key_mouse.@chat:button1": "/y"}})[0]
        self.assertEqual(sorted(commands), [
            "/key unbindctxt mouse @chat:button1",
            "/key unbindctxt search f12"])
        self.assertEqual(
            restore({"options": {"weechat.key_cursor.q": "/z"}},
                    {"options": {}})[0], ["/key bindctxt cursor q /z"])

    def test_unknown_context_is_reported(self):
        commands, problems = restore({"options": {}}, {"options": {
            "weechat.key_future.x": "/y"}})
        self.assertEqual(commands, [])
        self.assertEqual(len(problems), 1)


BAR = {"weechat.bar.b.type": "window", "weechat.bar.b.conditions": "active",
       "weechat.bar.b.position": "top", "weechat.bar.b.size": "1",
       "weechat.bar.b.separator": "on", "weechat.bar.b.items": "[time]",
       "weechat.bar.b.color_fg": "red", "weechat.bar.b.hidden": "off"}


class RestoreBars(unittest.TestCase):
    def test_added_bar_is_deleted(self):
        self.assertEqual(restore({"options": {}}, {"options": BAR})[0],
                         ["/bar del b"])

    def test_changed_property(self):
        after = dict(BAR, **{"weechat.bar.b.size": "3",
                             "weechat.bar.b.hidden": "on"})
        self.assertEqual(restore({"options": BAR}, {"options": after})[0],
                         ['/set weechat.bar.b.hidden "off"', '/set weechat.bar.b.size "1"'])

    def test_deleted_bar_is_recreated_with_all_properties(self):
        commands = restore({"options": BAR}, {"options": {}})[0]
        self.assertEqual(commands[0], "/bar add b window top 1 1 [time]")
        self.assertEqual(sorted(commands[1:]), [
            '/set weechat.bar.b.color_fg "red"',
            '/set weechat.bar.b.conditions "active"',
            '/set weechat.bar.b.hidden "off"'])

    def test_conditions_with_spaces_are_set_separately(self):
        bar = dict(BAR, **{"weechat.bar.b.conditions":
                           "${buffer.full_name} == fset.fset"})
        commands = restore({"options": bar}, {"options": {}})[0]
        self.assertEqual(commands[0], "/bar add b window top 1 1 [time]")
        self.assertIn('/set weechat.bar.b.conditions "${buffer.full_name} '
                      '== fset.fset"', commands)

    def test_bar_without_conditions_or_separator(self):
        bar = dict(BAR, **{"weechat.bar.b.conditions": "",
                           "weechat.bar.b.separator": "off"})
        commands = restore({"options": bar}, {"options": {}})[0]
        self.assertEqual(commands[0], "/bar add b window top 1 0 [time]")
        self.assertNotIn("bar.b.conditions", " ".join(commands))
        self.assertNotIn("bar.b.separator", " ".join(commands))


PROXY = {"weechat.proxy.p.type": "socks5", "weechat.proxy.p.address": "h",
         "weechat.proxy.p.port": "1080", "weechat.proxy.p.username": "me",
         "weechat.proxy.p.password": "pw", "weechat.proxy.p.ipv6": "auto"}


class RestoreProxiesAndColors(unittest.TestCase):
    def test_added_proxy_is_deleted(self):
        self.assertEqual(restore({"options": {}}, {"options": PROXY})[0],
                         ["/proxy del p"])

    def test_changed_proxy_property(self):
        after = dict(PROXY, **{"weechat.proxy.p.ipv6": "force"})
        self.assertEqual(restore({"options": PROXY}, {"options": after})[0],
                         ['/set weechat.proxy.p.ipv6 "auto"'])

    def test_deleted_proxy_is_recreated_and_the_password_stays_muted(self):
        commands = restore({"options": PROXY}, {"options": {}})[0]
        self.assertEqual(commands[0], "/proxy add p socks5 h 1080 me")
        self.assertIn('/mute /set weechat.proxy.p.password "pw"', commands)
        for command in commands:
            if "pw" in command:
                self.assertTrue(command.startswith("/mute "), command)

    def test_deleted_proxy_without_username(self):
        proxy = dict(PROXY, **{"weechat.proxy.p.username": ""})
        self.assertEqual(restore({"options": proxy}, {"options": {}})[0][0],
                         "/proxy add p socks5 h 1080")

    def test_colors(self):
        self.assertEqual(restore({"options": {}}, {"options": {
            "weechat.palette.100": "red"}})[0], ["/color unalias 100"])
        self.assertEqual(restore({"options": {"weechat.palette.100": "red"}},
                                 {"options": {}})[0],
                         ["/color alias 100 red"])


TRIGGER = {"trigger.trigger.t.hook": "signal",
           "trigger.trigger.t.arguments": "buffer_opened",
           "trigger.trigger.t.conditions": "",
           "trigger.trigger.t.regex": "",
           "trigger.trigger.t.command": "/print hi",
           "trigger.trigger.t.return_code": "ok",
           "trigger.trigger.t.post_action": "none",
           "trigger.trigger.t.enabled": "on"}


class RestoreTriggers(unittest.TestCase):
    def test_added_trigger_is_deleted(self):
        self.assertEqual(restore({"options": {}}, {"options": TRIGGER})[0],
                         ["/trigger del t"])

    def test_changed_property(self):
        after = dict(TRIGGER, **{"trigger.trigger.t.command": "/print x"})
        self.assertEqual(restore({"options": TRIGGER}, {"options": after})[0],
                         ['/set trigger.trigger.t.command "/print hi"'])

    def test_deleted_trigger_is_recreated_with_everything(self):
        commands = restore({"options": TRIGGER}, {"options": {}})[0]
        self.assertEqual(commands[0], "/trigger addoff t signal")
        self.assertIn('/set trigger.trigger.t.command "/print hi"', commands)
        self.assertIn('/set trigger.trigger.t.regex ""', commands)
        self.assertEqual(commands[-1], '/set trigger.trigger.t.enabled "on"')

    def test_deleted_disabled_trigger_stays_disabled(self):
        trigger = dict(TRIGGER, **{"trigger.trigger.t.enabled": "off"})
        commands = restore({"options": trigger}, {"options": {}})[0]
        self.assertEqual(commands[0], "/trigger addoff t signal")
        self.assertNotIn("enabled", " ".join(commands))   # addoff is off

    def test_renamed_trigger(self):
        renamed = {k.replace(".t.", ".u."): v for k, v in TRIGGER.items()}
        commands = restore({"options": TRIGGER}, {"options": renamed})[0]
        self.assertEqual(commands[0], "/trigger addoff t signal")
        self.assertEqual(commands[-1], "/trigger del u")

    def test_trigger_name_with_dots(self):
        self.assertEqual(restore({"options": {}}, {"options": {
            "trigger.trigger.a.b.hook": "signal"}})[0], ["/trigger del a.b"])


class RestoreNotifyAndIgnores(unittest.TestCase):
    def test_created_notify_option_is_unset(self):
        self.assertEqual(restore({"options": {}}, {"options": {
            "weechat.notify.irc.libera.#c": "none"}})[0],
            ["/unset weechat.notify.irc.libera.#c"])

    def test_changed_and_removed_notify_options(self):
        before = {"options": {"weechat.notify.irc.libera.#c": "message"}}
        for after in ({"options": {"weechat.notify.irc.libera.#c": "none"}},
                      {"options": {}}):
            self.assertEqual(restore(before, after)[0], [
                '/set weechat.notify.irc.libera.#c "message"'])

    def test_added_ignore_is_deleted_by_content_not_by_number(self):
        a, b, c = ("^a$", "*", "*"), ("^b$", "*", "*"), ("^c$", "libera", "#x")
        key = lambda row: "\t".join(row)       # noqa: E731
        self.assertEqual(restore({"ignores": [a]},
                                 {"ignores": [a, b, c]})[0],
                         ["/ignore del @" + key(b),
                          "/ignore del @" + key(c)])

    def test_resolve_turns_the_ignore_into_its_number_now(self):
        weechat_ignores = fake_weechat.IGNORES
        first = "^nasty$\t*\t*"
        second = "^^spam.*$$\tlibera\t#chan"
        self.assertEqual(snapshot.resolve("/ignore del @" + first),
                         "/ignore del 1")
        self.assertEqual(snapshot.resolve("/ignore del @" + second),
                         "/ignore del 2")
        saved = list(weechat_ignores)
        weechat_ignores.reverse()               # the order changed meanwhile
        try:
            self.assertEqual(snapshot.resolve("/ignore del @" + first),
                             "/ignore del 2")
        finally:
            weechat_ignores[:] = saved

    def test_resolve_skips_an_ignore_that_is_gone(self):
        self.assertIsNone(snapshot.resolve("/ignore del @^zzz$\t*\t*"))

    def test_resolve_leaves_other_commands_alone(self):
        self.assertEqual(snapshot.resolve("/ignore add re:a * *"),
                         "/ignore add re:a * *")
        self.assertEqual(snapshot.resolve('/set a.b "c"'), '/set a.b "c"')

    def test_removed_ignore_is_added_back_as_a_regex(self):
        a = ("^nasty$", "*", "*")
        c = ("^^spam.*$$", "libera", "#x")
        self.assertEqual(restore({"ignores": [a, c]}, {"ignores": []})[0], [
            "/ignore add re:nasty * *",
            "/ignore add re:^spam.*$ libera #x"])

    def test_deleted_and_added_at_once(self):
        a, b = ("^a$", "*", "*"), ("^b$", "*", "*")
        self.assertEqual(restore({"ignores": [a]}, {"ignores": [b]})[0], [
            "/ignore del @^b$\t*\t*", "/ignore add re:a * *"])


ROW = (True, "*", "irc_join", "x")


class RestoreFilters(unittest.TestCase):
    def test_added_filter_is_deleted(self):
        self.assertEqual(restore({"filters": {}}, {"filters": {"f": ROW}})[0],
                         ["/filter del f"])

    def test_deleted_filter_is_recreated(self):
        self.assertEqual(restore({"filters": {"f": ROW}}, {"filters": {}})[0],
                         ["/filter addreplace f * irc_join x"])

    def test_deleted_disabled_filter_stays_disabled(self):
        row = (False,) + ROW[1:]
        self.assertEqual(restore({"filters": {"f": row}}, {"filters": {}})[0],
                         ["/filter addreplace f * irc_join x",
                          "/filter disable f"])

    def test_enable_and_disable(self):
        off = (False,) + ROW[1:]
        self.assertEqual(restore({"filters": {"f": ROW}},
                                 {"filters": {"f": off}})[0],
                         ["/filter enable f"])
        self.assertEqual(restore({"filters": {"f": off}},
                                 {"filters": {"f": ROW}})[0],
                         ["/filter disable f"])

    def test_changed_filter(self):
        after = (True, "irc.*", "irc_part", "y z")
        self.assertEqual(restore({"filters": {"f": ROW}},
                                 {"filters": {"f": after}})[0],
                         ["/filter addreplace f * irc_join x"])

    def test_renamed_filter(self):
        self.assertEqual(restore({"filters": {"a": ROW}},
                                 {"filters": {"b": ROW}})[0],
                         ["/filter addreplace a * irc_join x",
                          "/filter del b"])

    def test_regex_with_spaces(self):
        row = (True, "*", "t", "a b  c")
        self.assertEqual(restore({"filters": {"f": row}}, {"filters": {}})[0],
                         ["/filter addreplace f * t a b  c"])


class Summary(unittest.TestCase):
    """What the model is told about the result of an apply."""

    def test_option_change(self):
        self.assertEqual(summary.describe(
            state({"irc.look.smart_filter": "on"}),
            state({"irc.look.smart_filter": "off"})),
            ["irc.look.smart_filter: on -> off"])

    def test_nothing_changed(self):
        self.assertEqual(summary.describe(state({"a.b": "1"}),
                                          state({"a.b": "1"})), [])

    def test_option_added_or_removed(self):
        self.assertEqual(summary.describe(
            state(), state({"weechat.notify.irc.l.#c": "none"})),
            ["weechat.notify.irc.l.#c: (none) -> none"])

    def test_secrets_are_never_shown(self):
        lines = summary.describe(
            state({"irc.server.x.password": "old-secret"}),
            state({"irc.server.x.password": "new-secret"}))
        self.assertNotIn("secret", " ".join(lines))
        lines = summary.describe(state(), state({
            "weechat.proxy.p.password": "hunter2",
            "weechat.proxy.p.type": "http",
            "weechat.proxy.p.address": "h"}))
        self.assertNotIn("hunter2", " ".join(lines))
        self.assertIn("proxy p added", lines[0])

    def test_bar_trigger_and_filter_and_alias_and_ignore(self):
        lines = summary.describe(
            state(aliases={"a": ("/join #x", "")}),
            state({"weechat.bar.b.type": "root",
                   "weechat.bar.b.position": "top",
                   "trigger.trigger.t.hook": "signal",
                   "trigger.trigger.t.command": "/print hi",
                   "trigger.trigger.t.enabled": "on"},
                  filters={"f": (True, "*", "irc_join", "x")},
                  aliases={"a": ("/join #y", "")},
                  ignores=[("^n$", "*", "*")]))
        text = "\n".join(lines)
        self.assertIn("bar b added: type=root, position=top", text)
        self.assertIn("trigger t added: enabled=on, hook=signal, "
                      "command=/print hi", text)
        self.assertIn("filter f: (none) -> [on] buffers *, tags irc_join, "
                      "regex x", text)
        self.assertIn("alias a: /join #x -> /join #y", text)
        self.assertIn("ignore ^n$ (server *, channel *) added", text)

    def test_trigger_command_that_looks_like_a_login_is_hidden(self):
        lines = summary.describe(state(), state({
            "trigger.trigger.t.hook": "signal",
            "trigger.trigger.t.command": "/msg nickserv identify hunter2"}))
        self.assertNotIn("hunter2", " ".join(lines))

    def test_changed_bar_shows_only_what_changed(self):
        lines = summary.describe(
            state({"weechat.bar.b.size": "1", "weechat.bar.b.type": "root"}),
            state({"weechat.bar.b.size": "2", "weechat.bar.b.type": "root"}))
        self.assertEqual(lines, ["bar b changed: size: 1 -> 2"])

    def test_removed_ones(self):
        lines = summary.describe(
            state({"trigger.trigger.t.hook": "signal"},
                  filters={"f": (True, "*", "t", "r")},
                  ignores=[("^n$", "*", "*")]),
            state())
        self.assertIn("trigger t removed", lines)
        self.assertIn("filter f: [on] buffers *, tags t, regex r -> (none)",
                      lines)
        self.assertIn("ignore ^n$ (server *, channel *) removed", lines)

    def test_limited(self):
        lines = ["line %d" % n for n in range(100)]
        kept = summary.limited(lines)
        self.assertEqual(len(kept), summary.MAX_LINES + 1)
        self.assertEqual(kept[-1], "(60 more changes not listed)")
        self.assertEqual(summary.limited(["a", "b"]), ["a", "b"])
        long = ["x" * 1000] * 5
        self.assertLessEqual(sum(len(x) for x in summary.limited(long)),
                             summary.MAX_CHARS + 100)


class Mismatches(unittest.TestCase):
    def test_compares_only_what_was_changed(self):
        before = state({"a": "1", "b": "2"}, {"f": ROW})
        after = state({"a": "9", "b": "2"}, {})      # filter f is gone
        expected = snapshot.changed(before, after)
        self.assertEqual(snapshot.mismatches(expected, before), [])
        self.assertEqual(snapshot.mismatches(expected, after), ["a", "f"])
        later = state({"a": "1", "b": "unrelated change"}, {"f": ROW})
        self.assertEqual(snapshot.mismatches(expected, later), [])

    def test_something_that_did_not_exist_must_not_exist(self):
        before, after = state({}), state({"x.y.z": "1"})
        expected = snapshot.changed(before, after)
        self.assertEqual(snapshot.mismatches(expected, after), ["x.y.z"])
        self.assertEqual(snapshot.mismatches(expected, before), [])

    def test_changed_ignores_equal_states(self):
        s = state({"a": "1"}, {"f": ROW})
        self.assertTrue(snapshot.is_empty(snapshot.changed(s, s)))


class Scripted:
    """take() returns the given states in turn, then the last again."""

    def __init__(self, *states):
        self.states = list(states)

    def __call__(self):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]


class ApplyAndUndo(unittest.TestCase):
    def setUp(self):
        weechat.recorder.reset()
        del proposals[:]
        del history[:]
        del undo_stack[:]
        self.take = snapshot.take

    def tearDown(self):
        snapshot.take = self.take

    def propose(self, *commands):
        proposals[:] = [{"command": c, "explanation": "", "applied": False}
                        for c in commands]

    def printed(self):
        return "\n".join(weechat.recorder.printed)

    def test_apply_records_what_each_command_changed(self):
        self.propose("/set irc.look.smart_filter off",
                     "/alias add zz /print A")
        s0 = state({"irc.look.smart_filter": "on"})
        s1 = state({"irc.look.smart_filter": "off"})
        s2 = state({"irc.look.smart_filter": "off"},
                   aliases={"zz": ("/print A", "")})
        snapshot.take = Scripted(s0, s1, s2)
        config_assistant.apply_proposals("")
        self.assertEqual(len(undo_stack), 1)
        self.assertEqual([r["command"] for r in undo_stack[0]],
                         ["/set irc.look.smart_filter off",
                          "/alias add zz /print A"])
        self.assertEqual([r["restore"] for r in undo_stack[0]],
                         [['/set irc.look.smart_filter "on"'],
                          ["/alias del zz"]])
        self.assertIn("undo with /ai undo", self.printed())

    def test_undo_runs_restore_commands_in_reverse_and_muted(self):
        self.propose("/set irc.look.smart_filter off",
                     "/alias add zz /print A")
        s0 = state({"irc.look.smart_filter": "on"})
        s1 = state({"irc.look.smart_filter": "off"})
        s2 = state({"irc.look.smart_filter": "off"},
                   aliases={"zz": ("/print A", "")})
        snapshot.take = Scripted(s0, s1, s2)
        config_assistant.apply_proposals("")
        weechat.recorder.reset()
        snapshot.take = Scripted(s0)               # as if restored
        config_assistant.undo_apply()
        self.assertEqual(weechat.recorder.commands, [
            "/mute /alias del zz", '/mute /set irc.look.smart_filter "on"'])
        self.assertEqual(self.printed().count("undid "), 2)
        self.assertEqual(undo_stack, [])

    def test_undo_reports_what_did_not_come_back(self):
        self.propose("/set irc.look.smart_filter off")
        s0 = state({"irc.look.smart_filter": "on"})
        s1 = state({"irc.look.smart_filter": "off"})
        snapshot.take = Scripted(s0, s1)
        config_assistant.apply_proposals("")
        weechat.recorder.reset()
        snapshot.take = Scripted(s1)               # the restore had no effect
        config_assistant.undo_apply()
        self.assertIn("could not fully undo /set irc.look.smart_filter off: "
                      "irc.look.smart_filter still differ", self.printed())
        self.assertNotIn("undid", self.printed())

    def test_undo_does_not_touch_unrelated_later_changes(self):
        self.propose("/set irc.look.smart_filter off")
        s0 = state({"irc.look.smart_filter": "on", "a.b": "1"})
        s1 = state({"irc.look.smart_filter": "off", "a.b": "1"})
        snapshot.take = Scripted(s0, s1)
        config_assistant.apply_proposals("")
        weechat.recorder.reset()
        snapshot.take = Scripted(state({"irc.look.smart_filter": "on",
                                        "a.b": "changed later"}))
        config_assistant.undo_apply()
        self.assertEqual(weechat.recorder.commands,
                         ['/mute /set irc.look.smart_filter "on"'])
        self.assertIn("undid", self.printed())

    def test_problems_are_reported(self):
        self.propose("/set irc.look.smart_filter off")
        snapshot.take = Scripted(state({}), state({"x.y.z": "1"}))
        config_assistant.apply_proposals("")
        weechat.recorder.reset()
        snapshot.take = Scripted(state({}))
        config_assistant.undo_apply()
        self.assertIn("x.y.z was added: remove it yourself", self.printed())

    def test_nothing_changed_means_nothing_to_undo(self):
        self.propose("/set irc.look.smart_filter off")
        snapshot.take = Scripted(state({"a": "1"}))
        config_assistant.apply_proposals("")
        self.assertEqual(undo_stack, [])
        self.assertNotIn("undo with", self.printed())
        config_assistant.undo_apply()
        self.assertIn("nothing to undo", self.printed())

    def test_a_failed_command_that_changed_something_can_be_undone(self):
        self.propose("/set irc.look.smart_filter off")
        weechat.recorder.command_result = weechat.WEECHAT_RC_ERROR
        snapshot.take = Scripted(state({"irc.look.smart_filter": "on"}),
                                 state({"irc.look.smart_filter": "off"}))
        config_assistant.apply_proposals("")
        self.assertFalse(proposals[0]["applied"])
        self.assertEqual(len(undo_stack), 1)
        self.assertIn("failed", self.printed())

    def test_each_apply_is_one_undo_step(self):
        for _ in range(2):
            self.propose("/set irc.look.smart_filter off")
            snapshot.take = Scripted(state({"irc.look.smart_filter": "on"}),
                                     state({"irc.look.smart_filter": "off"}))
            config_assistant.apply_proposals("")
        self.assertEqual(len(undo_stack), 2)
        snapshot.take = Scripted(state({"irc.look.smart_filter": "on"}))
        config_assistant.undo_apply()
        self.assertEqual(len(undo_stack), 1)

    def test_apply_undo_apply_runs_the_commands_again(self):
        self.propose("/set irc.look.smart_filter off")
        on = state({"irc.look.smart_filter": "on"})
        off = state({"irc.look.smart_filter": "off"})
        snapshot.take = Scripted(on, off)
        config_assistant.apply_proposals("")
        self.assertTrue(proposals[0]["applied"])
        snapshot.take = Scripted(on)
        config_assistant.undo_apply()
        self.assertFalse(proposals[0]["applied"])
        weechat.recorder.reset()
        snapshot.take = Scripted(on, off)
        config_assistant.apply_proposals("")
        self.assertEqual(weechat.recorder.commands,
                         ["/set irc.look.smart_filter off"])
        self.assertTrue(proposals[0]["applied"])

    def test_applying_twice_says_why_nothing_ran(self):
        self.propose("/set irc.look.smart_filter off")
        snapshot.take = Scripted(state({"a": "1"}), state({"a": "2"}))
        config_assistant.apply_proposals("")
        weechat.recorder.reset()
        config_assistant.apply_proposals("")
        self.assertEqual(weechat.recorder.commands, [])
        self.assertIn("already applied", self.printed())

    def test_the_model_is_told_about_applying_and_undoing(self):
        self.propose("/set irc.look.smart_filter off")
        on = state({"irc.look.smart_filter": "on"})
        snapshot.take = Scripted(on, state({"irc.look.smart_filter": "off"}))
        config_assistant.apply_proposals("")
        snapshot.take = Scripted(on)
        config_assistant.undo_apply()
        self.assertIn("I applied your proposals", history[-2]["content"])
        self.assertEqual(history[-1]["content"], "I undid these changes "
                         "again: /set irc.look.smart_filter off")

    def test_the_model_is_told_the_resulting_state(self):
        self.propose("/set irc.look.smart_filter off")
        snapshot.take = Scripted(state({"irc.look.smart_filter": "on"}),
                                 state({"irc.look.smart_filter": "off"}))
        config_assistant.apply_proposals("")
        self.assertIn("Resulting changes: irc.look.smart_filter: on -> off",
                      history[-1]["content"])

    def test_no_resulting_changes_when_nothing_changed(self):
        self.propose("/set irc.look.smart_filter off")
        snapshot.take = Scripted(state({"irc.look.smart_filter": "off"}))
        config_assistant.apply_proposals("")
        self.assertNotIn("Resulting changes", history[-1]["content"])

    def test_a_command_is_checked_again_when_it_runs(self):
        # proposed when t2 did not exist, so the check let it through; when
        # it runs t2 is a modifier trigger (the fake has one), so it is not
        self.propose("/trigger set t2 arguments irc_out1_privmsg",
                     "/set irc.look.smart_filter off")
        snapshot.take = Scripted(state())
        config_assistant.apply_proposals("all")
        self.assertIn("modifier trigger", self.printed())
        self.assertEqual(weechat.recorder.commands,
                         ["/set irc.look.smart_filter off"])

    def test_undoing_a_command_that_is_no_longer_proposed(self):
        self.propose("/set irc.look.smart_filter off")
        on = state({"irc.look.smart_filter": "on"})
        snapshot.take = Scripted(on, state({"irc.look.smart_filter": "off"}))
        config_assistant.apply_proposals("")
        del proposals[:]                        # e.g. a new /ai config
        snapshot.take = Scripted(on)
        config_assistant.undo_apply()
        self.assertIn("undid", self.printed())

    def test_undo_never_prints_a_restored_secret(self):
        self.propose("/proxy del p")
        snapshot.take = Scripted(state(PROXY_OPTIONS), state({}))
        config_assistant.apply_proposals("")
        weechat.recorder.reset()
        snapshot.take = Scripted(state(PROXY_OPTIONS))
        config_assistant.undo_apply()
        self.assertNotIn("hunter2", self.printed())
        for command in weechat.recorder.commands:
            if "hunter2" in command:
                self.assertTrue(command.startswith("/mute "), command)
        self.assertTrue(any("hunter2" in c
                            for c in weechat.recorder.commands))


PROXY_OPTIONS = dict(PROXY, **{"weechat.proxy.p.password": "hunter2"})


if __name__ == "__main__":
    unittest.main()
