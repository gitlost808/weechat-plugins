"""Tests for the /ai config safety checks: what the model may propose, see
and have run. Run from the repository root:

    python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.dont_write_bytecode = True

import fake_weechat

weechat = fake_weechat.install()
from ai_lib import config_assistant, safety, state  # noqa: E402
from ai_lib.state import history, proposals, undo_stack  # noqa: E402


def parsed(name, kind="string", value="", default="", null=0, minimum=0,
           maximum=0, values=""):
    """An option as safety.read_option returns it."""
    return {"name": name, "type": kind, "value": value, "default": default,
            "null": null, "min": minimum, "max": maximum, "values": values,
            "description": ""}


def allowed(command):
    return safety.check_command(command) == (command.strip(), None)


def ai_reason(command):
    """The reason a command is refused, or None if it is allowed."""
    return safety.check_command(command)[1]


def refusal(command):
    """The reason a command is refused; fails the test if it is not."""
    result, reason = safety.check_command(command)
    assert result is None and reason, "%r was allowed" % command
    return reason


class Base(unittest.TestCase):
    def setUp(self):
        weechat.recorder.reset()
        del proposals[:]
        del history[:]
        del undo_stack[:]


class CheckCommandShape(Base):
    def test_must_be_a_slash_command(self):
        for text in ("", "set irc.look.smart_filter on", " hello",
                     "//set irc.look.smart_filter on"):
            self.assertEqual(refusal(text), "not a command", text)

    def test_one_command_only(self):
        for text in ("/set irc.look.smart_filter on; /quit",
                     "/set irc.look.smart_filter on\n/quit",
                     "/set irc.look.smart_filter on\r/quit",
                     "/alias add x /help;/quit"):
            self.assertIn("one command per line", refusal(text), repr(text))

    def test_surrounding_whitespace_is_stripped(self):
        self.assertEqual(
            safety.check_command("  /set irc.look.smart_filter off \n"),
            ("/set irc.look.smart_filter off", None))

    def test_only_listed_commands(self):
        for name in ("quit", "exec", "python", "script", "plugin", "connect",
                     "eval", "msg", "input", "command", "trigger", "relay",
                     "upgrade", "reload", "save", "secure", "fset", "buffer",
                     "window", "wait", "repeat", "away", "server", "mute"):
            self.assertIn("not allowed", refusal("/%s foo" % name), name)

    def test_command_name_case_is_not_a_way_around(self):
        self.assertIn("not allowed", refusal("/EXEC -sh id"))
        self.assertIn("not allowed", refusal("/Quit"))
        self.assertTrue(allowed("/SET irc.look.smart_filter off"))

    def test_prefixes_and_lookalikes_are_not_allowed(self):
        for text in ("/setx a b", "/set-null a", "/colorx", "/filters",
                     "/ set irc.look.smart_filter on", "/"):
            self.assertIn("not allowed", refusal(text), text)

    def test_other_allowed_commands_pass(self):
        # harmless forms of these need no argument checks (see CheckBodies
        # and CheckIrreversible for the ones that do)
        for text in ("/key bind meta-x /help", "/filter add a * * x",
                     "/bar add b root top 1 0 [time]", "/alias add h /help",
                     "/proxy add p http 127.0.0.1 8080",
                     "/color alias 100 red"):
            self.assertTrue(allowed(text), text)


class CheckCommandOptions(Base):
    def test_set_and_unset_need_an_existing_option(self):
        self.assertEqual(refusal("/set"), "missing option")
        self.assertEqual(refusal("/unset"), "missing option")
        self.assertEqual(refusal("/set  "), "missing option")
        self.assertIn("no option named", refusal("/set irc.look.nope on"))
        self.assertIn("no option named", refusal("/unset irc.look.nope"))

    def test_option_name_must_match_exactly(self):
        # the infolist takes a mask; masks and other case must not select
        # an option (otherwise the checks would run on a different one)
        for name in ("irc.look.*", "*", "irc.look.smart_fil*",
                     "IRC.LOOK.SMART_FILTER", "irc.look.smart_filter.",
                     "-null", "-all"):
            self.assertIn("no option named", refusal("/set %s on" % name),
                          name)

    def test_plain_set_and_unset(self):
        self.assertTrue(allowed("/set irc.look.smart_filter off"))
        self.assertTrue(allowed("/set irc.look.part_message bye for now"))
        self.assertTrue(allowed("/unset irc.look.part_message"))
        self.assertTrue(allowed("/set irc.server.libera.autojoin #a,#b"))

    def test_unset_takes_no_value(self):
        self.assertEqual(refusal("/unset irc.look.part_message x"),
                         "too many arguments")

    def test_set_needs_a_value(self):
        self.assertEqual(refusal("/set irc.look.part_message"),
                         "missing value")

    def test_denied_options(self):
        for name in ("weechat.plugin.autoload",
                     "weechat.startup.command_after_plugins",
                     "script.scripts.url", "sec.crypt.cipher",
                     "plugins.var.python.ai.model",
                     "plugins.var.python.ai.api_key"):
            for verb in ("set", "unset"):
                text = "/%s %s x" % (verb, name) if verb == "set" \
                    else "/unset %s" % name
                self.assertIn("may not be changed", refusal(text), text)

    def test_secret_options(self):
        for name in ("irc.server.libera.password",
                     "irc.server.libera.sasl_password",
                     "irc.server.libera.sasl_key",
                     "irc.server.libera.command",
                     "plugins.var.python.other.token"):
            for text in ("/set %s x" % name, "/unset %s" % name):
                self.assertIn("holds a secret", refusal(text), text)
            # a reference to a secure value is refused as well
            self.assertIn("secret",
                          refusal("/set %s ${sec.data.x}" % name))

    def test_checks_run_on_the_option_not_the_text_around_it(self):
        # extra spaces or tabs between the words change nothing
        self.assertIn("holds a secret",
                      refusal("/set   irc.server.libera.password   x"))
        # a tab is not a separator for WeeChat, so it is not a command name
        self.assertIn("not allowed",
                      refusal("/set\tirc.server.libera.password x"))

    def test_value_is_checked(self):
        self.assertIn("on, off or toggle",
                      refusal("/set irc.look.smart_filter maybe"))
        self.assertIn("takes one of",
                      refusal("/set irc.look.server_buffer sideways"))
        self.assertIn("takes 0..2",
                      refusal("/set irc.look.nick_completion_smart 7"))


class CheckExpressions(Base):
    """${...} is evaluated by WeeChat in many options: it can read any
    option (passwords too), build names from other expressions and evaluate
    strings again, so only formatting expressions get through."""

    def set_part_message(self, value):
        return "/set irc.look.part_message " + value

    def test_reading_secrets_is_refused(self):
        for value in ("${sec.data.pw}", "${ sec.data.pw }",
                      "bye ${irc.server.libera.password}",
                      "${irc.server.libera.sasl_password}",
                      "${plugins.var.python.ai.api_key}",
                      "${irc.server.libera.command}",
                      "${weechat.plugin.autoload}"):
            self.assertIn("secret", refusal(self.set_part_message(value)),
                          value)

    def test_building_names_is_refused(self):
        for value in ("${irc.server.libera.pass${raw:word}}",
                      "${${raw:sec}.data.pw}",
                      "${if:1?${irc.server.libera.pass${raw:word}}:x}"):
            self.assertIn("may not build",
                          refusal(self.set_part_message(value)), value)

    def test_evaluating_again_and_other_sources_is_refused(self):
        for value in ("${eval:${raw:$}{irc.server.libera.password}}",
                      "${eval_cond:1}", "${env:HOME}", "${hdata:irc_server}",
                      "${info:version}", "${modifier:x,y,z}",
                      "${hdata_update:a,b}", "${unknown:x}"):
            self.assertIn("not allowed",
                          refusal(self.set_part_message(value)), value)

    def test_unbalanced_expressions_are_refused(self):
        for value in ("${color:red", "bye ${", "${if:1?${a}:b"):
            self.assertIn("unbalanced",
                          refusal(self.set_part_message(value)), value)

    def test_formatting_expressions_pass(self):
        # the kind of thing buflist, bars and formats need
        for value in ("${color:red}bye${color:reset}",
                      "${if:${buffer.active}?>:}${buffer.name}",
                      "${format_buffer}", "${nick} left",
                      "${cut:10,...,${buffer.name}}", "${raw:x}"):
            self.assertTrue(allowed(self.set_part_message(value)), value)

    def test_every_allowed_command_is_checked(self):
        for text in ("/bar add b root top 1 0 ${sec.data.pw}",
                     "/filter add f * * ${irc.server.libera.password}",
                     "/alias add x /msg a ${irc.server.libera.password}",
                     "/key bind meta-x /msg a ${eval:x}",
                     "/color alias 100 ${env:HOME}"):
            self.assertIsNotNone(ai_reason(text), text)


class CheckBodies(Base):
    """An alias or key binding runs a command later, so its body is
    checked like a proposed command and limited to harmless commands."""

    def test_harmless_bodies_pass(self):
        for text in ("/alias add j /join",
                     "/alias add j join $1",         # slash is optional
                     "/alias add hello /msg $1 hello $2-",
                     "/alias addreplace w /window splith",
                     "/alias addcompletion %%nick gr /msg $1",
                     "/alias add nothing",
                     "/key bind meta-q /buffer #weechat",
                     "/key bind meta-q \" /buffer #weechat \"",
                     "/key bindctxt search f12 /clear",
                     "/key bindctxt mouse @chat:button1 /msg nickserv info",
                     "/key bind meta-x -",
                     "/key bind meta-x",           # shows the binding
                     "/key unbind meta-x", "/key reset meta-x"):
            self.assertTrue(allowed(text), text)

    def test_dangerous_bodies_are_refused(self):
        for text in ("/alias add x /exec -sh id",
                     "/alias add x exec -sh id",
                     "/alias add x /quit",
                     "/alias add x /script install evil.py",
                     "/alias add x /python load evil.py",
                     "/alias add x /plugin unload irc",
                     "/alias add x /relay add x 9000",
                     "/alias add x /eval -s /quit",
                     "/alias add x /trigger add t signal x",
                     "/alias add x /mute /exec -sh id",
                     "/alias add x /wait 1 /exec -sh id",
                     "/alias add x /repeat 3 /quit",
                     "/alias add x /allbuf /exec id",
                     "/alias add x /command irc /quit",
                     "/alias add x /input return",
                     "/alias add x /secure passphrase abc",
                     "/alias add x /upgrade",
                     "/alias add x hello there",
                     "/alias addcompletion %%nick x /exec -sh id",
                     "/alias addreplace x /EXEC -sh id",
                     "/key bind meta-x /exec -sh id",
                     "/key bindctxt mouse @chat:button1 /exec -sh id",
                     "/key bind meta-x \"/exec -sh id\""):
            self.assertIn("may not run", refusal(text), text)

    def test_keys_need_a_command(self):
        for text in ("/key bind meta-x hello there",
                     "/key bind meta-x //quit",
                     "/key bind @chat:button1 hsignal:x",
                     "/key bindctxt mouse @chat:button1 hsignal:x"):
            self.assertIn("must start with a single /", refusal(text), text)

    def test_alias_with_double_slash_is_refused(self):
        self.assertIn("must start with a single /",
                      refusal("/alias add x //quit"))

    def test_bodies_get_the_checks_of_their_command(self):
        for text in ("/alias add x /set irc.server.libera.password $1",
                     "/alias add x /unset irc.server.libera.sasl_key",
                     "/alias add x /set weechat.plugin.autoload $1",
                     "/alias add x /set irc.look.gone $1",
                     "/alias add x /set $1 $2",
                     "/key bind meta-x /set plugins.var.python.ai.api_key x",
                     "/alias add x /alias add y /exec id",
                     "/key bind meta-x /alias add y /exec id",
                     "/alias add x /key resetall -yes",
                     "/alias add x /filter del *"):
            self.assertIsNotNone(ai_reason(text), text)

    def test_arguments_are_fine_in_bodies(self):
        # $1 etc. stand for arguments that are not known yet
        self.assertTrue(allowed("/alias add sf /set irc.look.smart_filter $1"))
        self.assertTrue(allowed("/alias add sf /set irc.look.smart_filter "
                                "toggle"))
        # but a known-bad value is refused
        self.assertIn("on, off or toggle",
                      refusal("/alias add sf /set irc.look.smart_filter "
                              "maybe"))
        # and top-level commands do not get this leniency
        self.assertIn("on, off or toggle",
                      refusal("/set irc.look.smart_filter $1"))


class CheckBodyOptions(Base):
    """/set writes alias and key bodies as directly as /alias and /key."""

    def test_dangerous_values_are_refused(self):
        for text in ("/set alias.cmd.j /exec -sh id",
                     "/set alias.cmd.j exec -sh id",
                     "/set alias.cmd.j /quit",
                     "/set alias.cmd.j hello there",
                     "/set alias.cmd.j //quit",
                     "/set weechat.key.meta-q /exec -sh id",
                     "/set weechat.key.meta-q \"/exec -sh id\"",
                     "/set weechat.key.meta-q hello",
                     "/set weechat.key_search.f12 /exec -sh id",
                     "/set weechat.key_mouse.@chat:button1 /exec -sh id",
                     "/set alias.cmd.j /alias add x /exec id",
                     "/set alias.cmd.j /set irc.server.libera.password x",
                     "/set alias.cmd.j /set irc.look.part_message ${env:X}"):
            self.assertIsNotNone(ai_reason(text), text)

    def test_harmless_values_pass(self):
        for text in ("/set alias.cmd.j /join -noswitch $1",
                     "/set alias.cmd.j join $1",
                     "/set weechat.key.meta-q /buffer #weechat",
                     "/set weechat.key.meta-q \"/buffer #weechat \"",
                     "/set weechat.key_search.f12 /clear",
                     "/set weechat.key_mouse.@chat:button1 /window 2",
                     "/set weechat.key.meta-q -",
                     "/unset alias.cmd.j", "/unset weechat.key.meta-q"):
            self.assertTrue(allowed(text), text)

    def test_other_string_options_are_not_treated_as_bodies(self):
        self.assertTrue(allowed("/set irc.look.part_message hello there"))


class CheckDeniedAreas(Base):
    def test_options_that_run_or_expose_things_are_refused(self):
        for name in ("relay.network.bind_address", "fifo.file.enabled",
                     "exec.command.default_options",
                     "xfer.file.auto_accept_files"):
            for text in ("/set %s x" % name, "/unset %s" % name):
                self.assertIn("may not be changed", refusal(text), text)

    def test_buffer_properties_cannot_be_set_from_a_body(self):
        for text in ("/alias add x /buffer set key_bind_meta-z /exec id",
                     "/alias add x buffer setauto key_bind_meta-z /exec id",
                     "/alias add x /buffer setvar a b",
                     "/key bind meta-x /BUFFER SET input /quit",
                     "/set alias.cmd.j /buffer set key_bind_meta-z /exec id"):
            self.assertIn("may not run /buffer", refusal(text), text)
        for text in ("/alias add x /buffer #weechat", "/alias add x /buffer "
                     "clear", "/alias add x /buffer get title",
                     "/key bind meta-x /buffer +1"):
            self.assertTrue(allowed(text), text)

    def test_subcommands_are_matched_case_insensitively(self):
        # WeeChat rejects upper-case subcommands today; keep it that way
        # if it ever accepts them
        self.assertIsNotNone(ai_reason("/alias ADD x /exec id"))
        self.assertIsNotNone(ai_reason("/alias Addreplace x /exec id"))
        self.assertIsNotNone(ai_reason("/key BIND meta-x /exec id"))
        self.assertIsNotNone(ai_reason("/key BINDCTXT mouse x /exec id"))
        self.assertIsNotNone(ai_reason("/key RESETALL -yes"))
        self.assertIsNotNone(ai_reason("/filter DEL *"))
        self.assertIsNotNone(ai_reason("/proxy ADD p socks5 h 1 u pw"))
        self.assertIsNotNone(ai_reason("/proxy SET p PASSWORD x"))


class CheckIrreversible(Base):
    """Until there is a revert, things that can't be recreated from the
    proposal are for the user to do."""

    def test_deleting_by_mask_is_refused(self):
        for text in ("/alias del *", "/alias del a*", "/alias del a b*",
                     "/filter del *", "/bar del *", "/bar del input *",
                     "/proxy del *"):
            self.assertIn("by mask", refusal(text), text)

    def test_deleting_by_name_is_allowed(self):
        for text in ("/alias del j", "/filter del joinquit", "/bar del mybar",
                     "/proxy del local"):
            self.assertTrue(allowed(text), text)

    def test_key_resetall_is_refused(self):
        for text in ("/key resetall -yes", "/key resetall -yes mouse"):
            self.assertIn("all your key bindings", refusal(text), text)

    def test_proxy_password_is_refused(self):
        for text in ("/proxy add p socks5 h 1080 user pass",
                     "/proxy addreplace p socks5 h 1080 user pass",
                     "/proxy set p password x"):
            self.assertIn("secret", refusal(text), text)
        for text in ("/proxy add p socks5 h 1080 user",
                     "/proxy set p ipv6 force", "/proxy set p username me"):
            self.assertTrue(allowed(text), text)


class CheckValue(Base):
    boolean = parsed("b", "boolean")
    enum = parsed("e", "enum", values="a|b|c")
    integer = parsed("i", "integer", minimum=-5, maximum=10)

    def test_boolean(self):
        for value in ("on", "OFF", "Toggle"):
            self.assertIsNone(safety.check_value(self.boolean, value))
        for value in ("true", "1", "", "yes"):
            self.assertIsNotNone(safety.check_value(self.boolean, value))

    def test_enum(self):
        self.assertIsNone(safety.check_value(self.enum, "b"))
        self.assertIsNone(safety.check_value(self.enum, "2"))   # by index
        self.assertIsNotNone(safety.check_value(self.enum, "d"))
        self.assertIsNotNone(safety.check_value(self.enum, "a|b"))

    def test_integer_range(self):
        self.assertIsNone(safety.check_value(self.integer, "10"))
        self.assertIsNone(safety.check_value(self.integer, "0"))
        self.assertIsNotNone(safety.check_value(self.integer, "11"))

    def test_integer_non_digits_are_left_to_weechat(self):
        # "-3", "+1" and "=5" are valid WeeChat syntax, so not rejected here
        for value in ("-3", "+1", "=5", "abc"):
            self.assertIsNone(safety.check_value(self.integer, value), value)

    def test_other_types_accept_anything(self):
        for kind in ("string", "color"):
            self.assertIsNone(safety.check_value(parsed("s", kind), "whatever"))


class ShownValues(Base):
    def option(self, name):
        return safety.option_info(name)

    def test_secrets_are_hidden(self):
        for name in ("irc.server.libera.password",
                     "irc.server.libera.sasl_key",
                     "plugins.var.python.ai.api_key"):
            option = self.option(name)
            self.assertEqual(safety.shown_value(option), "(hidden)", name)
            text = config_assistant.format_option(option, True)
            for secret in ("hunter2", "key.pem", "sk-live"):
                self.assertNotIn(secret, text)

    def test_secret_default_is_hidden_too(self):
        option = parsed("irc.server.x.password", value="",
                         default="hunter2")
        self.assertEqual(safety.shown_value(option, "default"), "(hidden)")

    def test_secure_data_references_are_shown(self):
        option = parsed("irc.server.x.password",
                         value="${sec.data.pw}")
        self.assertEqual(safety.shown_value(option), "${sec.data.pw}")

    def test_empty_secret_shows_as_empty(self):
        option = parsed("irc.server.x.password", value="")
        self.assertEqual(safety.shown_value(option), "")

    def test_ordinary_options_are_shown(self):
        self.assertEqual(safety.shown_value(self.option("irc.look.part_message")),
                         "bye")

    def test_null_value(self):
        option = parsed("irc.look.x", null=1)
        self.assertEqual(safety.shown_value(option), "null")

    def test_search_never_reveals_secrets(self):
        result = config_assistant.search_result("irc.server.libera.*")
        self.assertIn("irc.server.libera.password", result)
        for secret in ("hunter2", "key.pem", "/msg nickserv"):
            self.assertNotIn(secret, result)

    def test_get_option_tool_never_reveals_secrets(self):
        call = {"function": {"name": "get_option", "arguments":
                '{"name": "irc.server.libera.password"}'}}
        result = config_assistant.run_tool(call, {"proposals": []})
        self.assertIn("(hidden)", result)
        self.assertNotIn("hunter2", result)


class Proposals(Base):
    def request(self):
        return {"proposals": []}

    def test_accepted_command_is_recorded_once(self):
        request = self.request()
        for _ in range(2):
            self.assertIsNone(config_assistant.add_proposal(
                request, " /set irc.look.smart_filter off ", "why"))
        self.assertEqual(request["proposals"], [
            {"command": "/set irc.look.smart_filter off",
             "explanation": "why", "applied": False}])

    def test_refused_command_is_not_recorded(self):
        request = self.request()
        self.assertIsNotNone(config_assistant.add_proposal(request, "/quit", ""))
        self.assertIsNotNone(config_assistant.add_proposal(
            request, "/set irc.server.libera.password x", ""))
        self.assertEqual(request["proposals"], [])

    def test_propose_tool_reports_each_command(self):
        request = self.request()
        result = config_assistant.propose_result(request, {"commands": [
            {"command": "/set irc.look.smart_filter off"},
            {"command": "/exec -sh id", "explanation": "x"},
            "/unset irc.look.part_message",
            {"explanation": "no command"},
            7,
        ]})
        self.assertEqual([p["command"] for p in request["proposals"]],
                         ["/set irc.look.smart_filter off",
                          "/unset irc.look.part_message"])
        self.assertIn("/exec -sh id: REJECTED", result)
        self.assertEqual(result.count("REJECTED"), 3)

    def test_propose_tool_handles_bad_arguments(self):
        for args in ({}, {"commands": []}, {"commands": "/quit"},
                     {"commands": None}, {"commands": {"command": "/quit"}}):
            request = self.request()
            self.assertEqual(config_assistant.propose_result(request, args),
                             "no commands given", args)
            self.assertEqual(request["proposals"], [])

    def test_run_tool_rejects_bad_arguments(self):
        for arguments in ("[1]", "not json", '"/quit"', "7"):
            call = {"function": {"name": "propose_commands",
                                 "arguments": arguments}}
            request = self.request()
            self.assertEqual(config_assistant.run_tool(call, request),
                             "arguments are not a JSON object", arguments)
            self.assertEqual(request["proposals"], [])

    def test_run_tool_unknown_tool(self):
        call = {"function": {"name": "run_command", "arguments": "{}"}}
        self.assertEqual(config_assistant.run_tool(call, self.request()),
                         "unknown tool run_command")
        self.assertEqual(weechat.recorder.commands, [])

    def test_run_tool_limits_result_size(self):
        weechat.recorder.config["config_max_rounds"] = "5"
        call = {"function": {"name": "search_options",
                             "arguments": '{"query": "*"}'}}
        self.assertLessEqual(len(config_assistant.run_tool(call, self.request())),
                             config_assistant.MAX_TOOL_CHARS)

    def test_reply_without_tools_takes_only_checked_fenced_commands(self):
        request = {"config": True, "tools": False, "rounds": 0,
                   "proposals": [], "generation": state.generation,
                   "user_message": {"role": "user", "content": "q"},
                   "messages": []}
        answer = ("Try this:\n```\n/set irc.look.smart_filter off\n"
                  "/exec -sh id\n/set irc.server.libera.password x\n```\n"
                  "/set irc.look.part_message outside-the-block\n")
        config_assistant.config_reply(request, {"content": answer})
        self.assertEqual([p["command"] for p in proposals],
                         ["/set irc.look.smart_filter off"])
        printed = "\n".join(weechat.recorder.printed)
        self.assertIn("/exec -sh id: /exec is not allowed", printed)
        self.assertIn("holds a secret", printed)

    def test_tool_rounds_are_limited(self):
        weechat.recorder.config["config_max_rounds"] = "1"
        sent = []
        original = config_assistant.send_request
        config_assistant.send_request = lambda *args, **kw: sent.append(args)
        try:
            request = {"config": True, "tools": True, "rounds": 1,
                       "proposals": [], "generation": state.generation,
                       "user_message": {"role": "user", "content": "q"},
                       "messages": []}
            call = {"id": "1", "function": {"name": "propose_commands",
                    "arguments": '{"commands": [{"command": "/set '
                                 'irc.look.smart_filter off"}]}'}}
            config_assistant.config_reply(request, {"content": "", "tool_calls": [call]})
        finally:
            config_assistant.send_request = original
        self.assertEqual(sent, [])
        self.assertEqual(proposals, [])
        self.assertIn("too many tool-calling rounds",
                      "\n".join(weechat.recorder.printed))


class Apply(Base):
    def propose(self, *commands):
        proposals[:] = [{"command": c, "explanation": "", "applied": False}
                           for c in commands]

    def test_apply_runs_checked_commands_only(self):
        self.propose("/set irc.look.smart_filter off")
        config_assistant.apply_proposals("")
        self.assertEqual(weechat.recorder.commands,
                         ["/set irc.look.smart_filter off"])
        self.assertTrue(proposals[0]["applied"])

    def test_apply_checks_again(self):
        # the proposals list is shared state: a refused command in it
        # (or an option that has since become sensitive) must not run
        self.propose("/quit", "/set irc.server.libera.password x",
                     "/set irc.look.gone on", "/exec -sh id; /quit")
        config_assistant.apply_proposals("all")
        self.assertEqual(weechat.recorder.commands, [])
        self.assertFalse(any(p["applied"] for p in proposals))
        printed = "\n".join(weechat.recorder.printed)
        self.assertEqual(printed.count("not run"), 4)

    def test_apply_by_number_and_never_twice(self):
        self.propose("/set irc.look.smart_filter off",
                     "/unset irc.look.part_message")
        config_assistant.apply_proposals("2")
        config_assistant.apply_proposals("2, 2")
        self.assertEqual(weechat.recorder.commands,
                         ["/unset irc.look.part_message"])

    def test_apply_rejects_bad_numbers(self):
        self.propose("/set irc.look.smart_filter off")
        for args in ("0", "2", "-1", "x", "1 5"):
            config_assistant.apply_proposals(args)
        self.assertEqual(weechat.recorder.commands, [])
        self.assertIn("usage: /ai apply", "\n".join(weechat.recorder.printed))

    def test_apply_without_proposals(self):
        config_assistant.apply_proposals("all")
        self.assertEqual(weechat.recorder.commands, [])

    def test_failed_command_is_not_marked_applied(self):
        self.propose("/set irc.look.smart_filter off")
        weechat.recorder.command_result = weechat.WEECHAT_RC_ERROR
        config_assistant.apply_proposals("")
        self.assertFalse(proposals[0]["applied"])
        self.assertEqual(undo_stack, [])

    def test_undo_restores_old_values(self):
        self.propose("/set irc.look.part_message hi")
        config_assistant.apply_proposals("")
        self.assertEqual(undo_stack,
                         [[("irc.look.part_message",
                            "/set irc.look.part_message bye")]])
        weechat.recorder.commands.clear()
        config_assistant.undo_apply()
        self.assertEqual(weechat.recorder.commands,
                         ["/set irc.look.part_message bye"])
        self.assertEqual(undo_stack, [])

    def test_undo_of_a_null_option(self):
        row = fake_weechat.option("irc.server.libera.nicks", null=1)
        fake_weechat.OPTIONS.append(row)
        try:
            self.assertEqual(config_assistant.undo_command("/set irc.server.libera.nicks a"),
                             ("irc.server.libera.nicks",
                              "/set -null irc.server.libera.nicks"))
        finally:
            fake_weechat.OPTIONS.remove(row)

    def test_undo_only_covers_set_and_unset(self):
        self.assertIsNone(config_assistant.undo_command("/alias add h /help"))
        self.assertIsNone(config_assistant.undo_command("/set irc.look.gone on"))


if __name__ == "__main__":
    unittest.main()
