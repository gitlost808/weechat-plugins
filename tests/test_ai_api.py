"""Tests for talking to the API: building requests, parsing replies and
url_cb, the callback that handles them (also the reasoning retry and the
fallback for servers without tool calling). No real API is involved: the
replies are made up, so what a real model does is not tested here.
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
from ai_lib import api, config_assistant, responses, state  # noqa: E402
from ai_lib.state import history, pending, proposals  # noqa: E402


def reply(content=None, tool_calls=None, code="200"):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"response_code": code,
            "output": json.dumps({"choices": [{"message": message}]})}


def error_reply(message, code="400"):
    return {"response_code": code,
            "output": json.dumps({"error": {"message": message}})}


def call(name, **arguments):
    return {"id": "c1", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


class Base(unittest.TestCase):
    def setUp(self):
        fake_weechat.recorder.reset()
        fake_weechat.recorder.config.update({
            "base_url": "http://localhost:1234/v1", "model": "m",
            "api_key": "", "timeout": "30", "max_history": "10",
            "config_tools": "on", "config_max_rounds": "3",
            "config_reasoning_effort": "", "system_prompt": "be brief"})
        del history[:], proposals[:]
        pending.clear()
        state.reasoning_refused = False
        state.next_request_id = 1

    def printed(self):
        return "\n".join(fake_weechat.recorder.printed)

    def sent(self):
        return [json.loads(url[1]["postfields"])
                for url in fake_weechat.recorder.urls]


class ParseReplies(unittest.TestCase):
    def test_success(self):
        message, error = api.parse_message(reply("hi"))
        self.assertEqual((message["content"], error), ("hi", None))
        self.assertEqual(api.parse_response(reply("hi")), ("hi", None))

    def test_null_content_is_an_empty_answer(self):
        self.assertEqual(api.parse_response(reply(None)), ("", None))

    def test_transport_error(self):
        self.assertEqual(api.parse_message({"error": "timeout"}),
                         (None, "request failed: timeout"))

    def test_error_object_and_plain_error(self):
        self.assertEqual(api.parse_message(error_reply("bad", "401")),
                         (None, "HTTP 401: bad"))
        self.assertEqual(api.parse_message({
            "response_code": "500",
            "output": json.dumps({"error": "boom"})}),
            (None, "HTTP 500: boom"))

    def test_garbage_and_empty_bodies(self):
        for body, shown in (("<html>nope</html>", "<html>nope</html>"),
                            ("", "(empty)"), ("{}", "{}"),
                            ('{"choices": []}', '{"choices": []}')):
            message, error = api.parse_message({"response_code": "200",
                                                "output": body})
            self.assertIsNone(message)
            self.assertIn("unexpected response: " + shown, error)

    def test_long_bodies_are_cut(self):
        _, error = api.parse_message({"response_code": "502",
                                      "output": "x" * 5000})
        self.assertLess(len(error), 600)


class SendRequest(Base):
    def test_request_is_built_from_the_options(self):
        fake_weechat.recorder.config["api_key"] = "sk-test"
        self.assertTrue(api.send_request([{"role": "user", "content": "q"}],
                                         {"x": 1}, "buffer"))
        url, options, timeout, callback, data = \
            fake_weechat.recorder.urls[0]
        self.assertEqual(url, "http://localhost:1234/v1/chat/completions")
        self.assertEqual((timeout, callback, data), (30000, "url_cb", "1"))
        self.assertIn("Authorization: Bearer sk-test", options["httpheader"])
        body = json.loads(options["postfields"])
        self.assertEqual(body["messages"][0], {"role": "system",
                                               "content": "be brief"})
        self.assertEqual(body["model"], "m")
        self.assertNotIn("tools", body)
        self.assertEqual(pending["1"], {"x": 1})

    def test_missing_settings_are_reported_and_nothing_is_sent(self):
        fake_weechat.recorder.config["base_url"] = ""
        self.assertFalse(api.send_request([], {}, "buffer"))
        fake_weechat.recorder.config["base_url"] = "https://api.openai.com/v1"
        self.assertFalse(api.send_request([], {}, "buffer"))
        self.assertIn("api_key is not set", self.printed())
        self.assertEqual(fake_weechat.recorder.urls, [])
        self.assertEqual(pending, {})

    def test_reasoning_effort_only_goes_with_tools(self):
        fake_weechat.recorder.config["config_reasoning_effort"] = "low"
        api.send_request([], {}, "buffer")
        api.send_request([], {}, "buffer", tools=[{"type": "function"}])
        plain, with_tools = self.sent()
        self.assertNotIn("reasoning_effort", plain)
        self.assertEqual(with_tools["reasoning_effort"], "low")

    def test_reasoning_param_after_a_refusal(self):
        self.assertEqual(api.reasoning_param(), {})
        state.reasoning_refused = True
        self.assertEqual(api.reasoning_param(),
                         {"reasoning_effort": "none"})
        fake_weechat.recorder.config["config_reasoning_effort"] = "high"
        self.assertEqual(api.reasoning_param(),
                         {"reasoning_effort": "high"})


class Ask(Base):
    def request(self, **extra):
        user = {"role": "user", "content": "q"}
        return dict({"user_message": user, "generation": state.generation},
                    **extra)

    def test_answer_is_shown_and_kept_in_the_history(self):
        pending["7"] = self.request()
        responses.url_cb("7", "", {}, reply("the answer"))
        self.assertIn("the answer", self.printed())
        self.assertEqual([m["content"] for m in history],
                         ["q", "the answer"])
        self.assertNotIn("7", pending)

    def test_history_is_cut_to_max_history(self):
        fake_weechat.recorder.config["max_history"] = "2"
        history[:] = [{"role": "user", "content": "old"}] * 4
        pending["7"] = self.request()
        responses.url_cb("7", "", {}, reply("a"))
        self.assertEqual([m["content"] for m in history], ["q", "a"])

    def test_error_is_shown_and_not_kept(self):
        pending["7"] = self.request()
        responses.url_cb("7", "", {}, error_reply("no such model", "404"))
        self.assertIn("HTTP 404: no such model", self.printed())
        self.assertEqual(history, [])

    def test_a_request_from_before_a_reset_is_shown_but_not_kept(self):
        pending["7"] = self.request()
        state.generation += 1
        responses.url_cb("7", "", {}, reply("late"))
        self.assertIn("late", self.printed())
        self.assertEqual(history, [])

    def test_unknown_request_is_ignored(self):
        self.assertEqual(responses.url_cb("99", "", {}, reply("x")),
                         weechat.WEECHAT_RC_OK)
        self.assertEqual(self.printed(), "")

    def test_summary_goes_to_its_buffer_only(self):
        pending["7"] = self.request(summary_buffer="irc.x.#c")
        responses.url_cb("7", "", {}, reply("they talked"))
        self.assertIn("they talked", self.printed())
        self.assertEqual(history, [])

    def test_summary_error(self):
        pending["7"] = self.request(summary_buffer="irc.x.#c")
        responses.url_cb("7", "", {}, {"error": "timeout"})
        self.assertIn("/ai summarize: request failed: timeout",
                      self.printed())


class ConfigReplies(Base):
    def start(self, question="make it quiet"):
        config_assistant.config(question)
        return pending["1"]

    def test_a_question_sends_the_tools_and_remembers_nothing_yet(self):
        self.start()
        body = self.sent()[0]
        names = [t["function"]["name"] for t in body["tools"]]
        self.assertIn("propose_commands", names)
        self.assertEqual(body["messages"][-1]["content"], "make it quiet")
        self.assertEqual(history, [])

    def test_tool_round_then_proposal(self):
        self.start()
        responses.url_cb("1", "", {}, reply(tool_calls=[
            call("search_options", query="smart_filter")]))
        second = self.sent()[1]
        self.assertEqual(second["messages"][-1]["role"], "tool")
        self.assertEqual(second["messages"][-2]["role"], "assistant")
        responses.url_cb("2", "", {}, reply(tool_calls=[call(
            "propose_commands",
            commands=[{"command": "/set irc.look.smart_filter on",
                       "explanation": "hide joins"}])]))
        responses.url_cb("3", "", {}, reply("Proposed one command."))
        self.assertEqual([p["command"] for p in proposals],
                         ["/set irc.look.smart_filter on"])
        self.assertIn("/ai apply", self.printed())
        self.assertEqual(history[-1]["content"], "Proposed one command.")

    def test_too_many_rounds_stop_the_loop(self):
        fake_weechat.recorder.config["config_max_rounds"] = "1"
        self.start()
        responses.url_cb("1", "", {}, reply(tool_calls=[
            call("search_options", query="a")]))
        responses.url_cb("2", "", {}, reply(tool_calls=[
            call("search_options", query="b")]))
        responses.url_cb("3", "", {}, reply(tool_calls=[
            call("search_options", query="c")]))
        self.assertIn("too many tool-calling rounds", self.printed())
        self.assertEqual(len(fake_weechat.recorder.urls), 3)

    def test_at_the_round_limit_the_model_must_propose(self):
        fake_weechat.recorder.config["config_max_rounds"] = "1"
        self.start()
        responses.url_cb("1", "", {}, reply(tool_calls=[
            call("search_options", query="a")]))
        responses.url_cb("2", "", {}, reply(tool_calls=[
            call("search_options", query="b")]))
        self.assertIn("round limit reached", self.printed())
        forced = self.sent()[2]
        self.assertEqual(forced["tool_choice"]["function"]["name"],
                         "propose_commands")
        self.assertNotIn("tool_choice", self.sent()[1])
        responses.url_cb("3", "", {}, self.propose_call())
        later = self.sent()[3]                  # after the proposal
        self.assertNotIn("tool_choice", later)
        responses.url_cb("4", "", {}, reply("Proposed."))
        self.assertEqual([p["command"] for p in proposals],
                         ["/set irc.look.smart_filter on"])
        self.assertNotIn("too many tool-calling rounds", self.printed())

    def test_a_forced_request_that_looks_things_up_again_stops(self):
        fake_weechat.recorder.config["config_max_rounds"] = "1"
        self.start()
        for n in "123":
            responses.url_cb(n, "", {}, reply(tool_calls=[
                call("search_options", query=n)]))
        self.assertIn("too many tool-calling rounds", self.printed())
        self.assertEqual(len(fake_weechat.recorder.urls), 3)

    def propose_call(self):
        return reply(tool_calls=[call(
            "propose_commands",
            commands=[{"command": "/set irc.look.smart_filter on",
                       "explanation": "x"}])])

    def test_error_in_a_config_request(self):
        self.start()
        responses.url_cb("1", "", {}, error_reply("rate limit", "429"))
        self.assertIn("HTTP 429: rate limit", self.printed())
        self.assertEqual(len(fake_weechat.recorder.urls), 1)

    def test_tools_with_reasoning_are_retried_without_reasoning_once(self):
        self.start()
        refusal = error_reply("Function tools with reasoning_effort are not "
                              "supported for this model")
        responses.url_cb("1", "", {}, refusal)
        self.assertTrue(state.reasoning_refused)
        self.assertIn("retrying with reasoning_effort none", self.printed())
        retry = self.sent()[1]
        self.assertEqual(retry["reasoning_effort"], "none")
        self.assertEqual(retry["messages"][-1]["content"], "make it quiet")
        responses.url_cb("2", "", {}, refusal)         # refused again: stop
        self.assertEqual(len(fake_weechat.recorder.urls), 2)
        self.assertIn("HTTP 400", self.printed())

    def test_no_retry_when_the_user_chose_an_effort(self):
        fake_weechat.recorder.config["config_reasoning_effort"] = "low"
        self.start()
        responses.url_cb("1", "", {}, error_reply(
            "tools with reasoning_effort are not supported"))
        self.assertFalse(state.reasoning_refused)
        self.assertEqual(len(fake_weechat.recorder.urls), 1)

    def test_other_errors_do_not_trigger_the_retry(self):
        self.start()
        responses.url_cb("1", "", {}, error_reply("tool_choice invalid"))
        self.assertFalse(state.reasoning_refused)
        self.assertEqual(len(fake_weechat.recorder.urls), 1)

    def test_a_reply_after_a_reset_proposes_nothing(self):
        self.start()
        state.generation += 1
        responses.url_cb("1", "", {}, reply(tool_calls=[call(
            "propose_commands",
            commands=[{"command": "/set irc.look.smart_filter on",
                       "explanation": ""}])]))
        responses.url_cb("2", "", {}, reply("done"))
        self.assertEqual(proposals, [])
        self.assertEqual(history, [])


class ModelDescribesInsteadOfProposing(Base):
    """Seen with a real model: it lists the commands in its answer and never
    calls propose_commands, so there is nothing to apply."""

    def test_it_is_asked_once_to_propose_them(self):
        config_assistant.config("quiet")
        responses.url_cb("1", "", {}, reply(
            "Try:\n1. /set irc.look.smart_filter on - hide joins"))
        self.assertIn("asking it to propose them", self.printed())
        nudge = self.sent()[1]["messages"]
        self.assertIn("call propose_commands", nudge[-1]["content"])
        self.assertEqual(nudge[-2]["role"], "assistant")
        responses.url_cb("2", "", {}, reply(tool_calls=[call(
            "propose_commands", commands=[{
                "command": "/set irc.look.smart_filter on",
                "explanation": "hide joins"}])]))
        responses.url_cb("3", "", {}, reply("Proposed."))
        self.assertEqual([p["command"] for p in proposals],
                         ["/set irc.look.smart_filter on"])

    def test_a_promise_to_propose_is_asked_for_too(self):
        for text in ("I'll propose the command to do this. Would you like "
                     "to proceed?", "Shall I proceed?",
                     "I will propose a change next.",
                     "To reduce noise, I propose the following changes:"):
            fake_weechat.recorder.reset()
            fake_weechat.recorder.config.update({
                "base_url": "http://x/v1", "config_tools": "on",
                "config_max_rounds": "3", "max_history": "10", "timeout": "5"})
            pending.clear()
            state.next_request_id = 1
            config_assistant.config("quiet")
            responses.url_cb("1", "", {}, reply(text))
            self.assertEqual(len(fake_weechat.recorder.urls), 2, text)

    def test_it_is_not_asked_twice(self):
        config_assistant.config("quiet")
        text = "Try /set irc.look.smart_filter on"
        responses.url_cb("1", "", {}, reply(text))
        responses.url_cb("2", "", {}, reply(text))
        self.assertEqual(len(fake_weechat.recorder.urls), 2)
        self.assertEqual(proposals, [])

    def test_plain_answers_are_left_alone(self):
        config_assistant.config("what is a filter")
        responses.url_cb("1", "", {}, reply("A filter hides lines."))
        self.assertEqual(len(fake_weechat.recorder.urls), 1)


class WithoutTools(Base):
    """config_tools off: no tool calls; the model answers with a code block
    and the commands in it are proposed after the same checks."""

    def setUp(self):
        super().setUp()
        fake_weechat.recorder.config["config_tools"] = "off"

    def test_nothing_is_offered_and_relevant_options_are_included(self):
        config_assistant.config("smart_filter")
        body = self.sent()[0]
        self.assertNotIn("tools", body)
        self.assertIn("Possibly relevant options", body["messages"][-1][
            "content"])

    def test_commands_in_a_code_block_are_proposed_and_checked(self):
        config_assistant.config("quiet")
        answer = ("Try this:\n```\n/set irc.look.smart_filter on\n"
                  "/exec -sh id\n```\n/set irc.look.smart_filter off")
        responses.url_cb("1", "", {}, reply(answer))
        self.assertEqual([p["command"] for p in proposals],
                         ["/set irc.look.smart_filter on"])
        self.assertIn("/exec -sh id", self.printed())
        self.assertIn("not allowed", self.printed())


class Conversation(Base):
    """"make it less cluttered", apply, then "tighten it": the second
    request carries what the first apply did, and the proposals of the first
    round are replaced. The model's replies are scripted."""

    def propose_reply(self, command):
        return reply(tool_calls=[call("propose_commands", commands=[{
            "command": command, "explanation": "x"}])])

    def test_propose_apply_then_adjust(self):
        from ai_lib import snapshot
        saved = snapshot.take
        before = {"options": {"irc.look.smart_filter": ("on", False)},
                  "filters": {}, "aliases": {}, "ignores": {}}
        after = {"options": {"irc.look.smart_filter": ("off", False)},
                 "filters": {}, "aliases": {}, "ignores": {}}
        states = [before, after, after, after]
        snapshot.take = lambda: states.pop(0) if len(states) > 1 \
            else states[0]
        try:
            config_assistant.config("make it less cluttered")
            responses.url_cb("1", "", {}, self.propose_reply(
                "/set irc.look.smart_filter off"))
            responses.url_cb("2", "", {}, reply("Done: smart filter off."))
            self.assertEqual(len(proposals), 1)
            config_assistant.apply_proposals("all")
            self.assertEqual(fake_weechat.recorder.commands[-1],
                             "/set irc.look.smart_filter off")

            config_assistant.config("a bit tighter")
            messages = self.sent()[-1]["messages"]
            notes = [m["content"] for m in messages if m["role"] == "user"]
            self.assertEqual(notes[0], "make it less cluttered")
            self.assertIn("Resulting changes: irc.look.smart_filter: "
                          "on -> off", notes[1])
            self.assertEqual(notes[2], "a bit tighter")
            self.assertEqual(messages[-3]["content"], "Done: smart filter "
                             "off.")
            responses.url_cb("3", "", {}, self.propose_reply(
                "/set irc.look.nick_completion_smart 1"))
            responses.url_cb("4", "", {}, reply("Longer delay."))
            self.assertEqual([p["command"] for p in proposals],
                             ["/set irc.look.nick_completion_smart 1"])
        finally:
            snapshot.take = saved


if __name__ == "__main__":
    unittest.main()
