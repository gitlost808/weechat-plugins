"""Options and the state shared by all modules.

Lists and dicts are shared by importing them. Numbers and flags are
rebound, so read and write them as state.<name>."""

import weechat


BUFFER_NAME = "ai"

OPTIONS = {
    "api_key": ("", "API key, evaluated (e.g. ${sec.data.ai_key}); "
                    "may be empty for local servers"),
    "model": ("gpt-4o-mini", "model name"),
    "base_url": ("https://api.openai.com/v1",
                 "base URL of the OpenAI-compatible API"),
    "system_prompt": ("You are a helpful assistant used from the WeeChat IRC "
                      "client. Answer concisely in plain text without "
                      "markdown.", "system prompt (empty = none)"),
    "timeout": ("60", "request timeout in seconds"),
    "max_history": ("20", "previous messages sent as context (0 = none)"),
    "context_lines": ("50", "default number of lines for /ai ask -b and "
                            "/ai summarize"),
    "summary_prompt": ("Summarize the following chat concisely: the main "
                       "topics, questions and decisions, and who was "
                       "involved. Use a few short lines of plain text.",
                       "instruction sent by /ai summarize"),
    "config_prompt": ("You help the user configure the WeeChat IRC client. "
                      "Notes in the conversation say what the user applied "
                      "or undid and the resulting values: build on them. "
                      "Never guess option names or values: look them up "
                      "with the tools, and check what the user already has "
                      "(list_setup, changed_options) before proposing. "
                      "You cannot change anything yourself: to suggest changes, call propose_commands "
                      "once with all commands; the user reviews and applies "
                      "them. Only propose /set, /unset, /key, /filter, "
                      "/bar, /alias, /proxy, /color, /trigger and /ignore "
                      "commands; notify levels are options "
                      "(/set weechat.notify.<buffer> none|highlight|message|"
                      "all). An alias or key may only run harmless commands "
                      "such as /join, /msg, /buffer or /window. A trigger "
                      "may only use the hooks signal, hsignal, line, print "
                      "and config, and its command may only show things "
                      "(/print, /clear, /hotlist, /help, and /buffer or "
                      "/window without ${...}), never send or join. "
                      "In values use ${...} only "
                      "to format (${color:...}, ${if:...}, plain names like "
                      "${buffer.name}). Delete by mask only when the user "
                      "asks for it. Never ask for passwords or keys. "
                      "Do not ask whether to propose: the user reviews "
                      "every command before it runs, so call "
                      "propose_commands directly when the request asks for "
                      "a change, and never only describe commands in text. "
                      "Prefer small, reversible changes and say in one "
                      "line what each one does. Answer concisely in plain "
                      "text without markdown.",
                      "system prompt of /ai config"),
    "config_tools": ("on", "on: the model looks up options itself (needs an "
                           "API with tool calling); off: matching options "
                           "are attached to the request instead"),
    "config_max_rounds": ("5", "most tool-calling rounds per /ai config "
                               "request; at the limit the model is made to "
                               "propose with what it has"),
    "config_reasoning_effort": ("", "reasoning_effort sent with /ai config "
                                    "requests, e.g. none; empty = not sent "
                                    "until the API refuses tools together "
                                    "with reasoning, then none"),
}


# conversation context: list of {"role": ..., "content": ...}
history = []
# bumped by /ai clear: answers to older questions stay out of the history
generation = 0
# in-flight requests: request id -> {"user_message": ..., "generation": ...}
# for /ai ask (/ai config adds "config": True and its tool-loop state) or
# {"summary_buffer": <full name>} for /ai summarize
pending = {}
next_request_id = 0
# set when the API said tools can't be used with reasoning (see url_cb)
reasoning_refused = False
# commands proposed by /ai config: {"command", "explanation", "applied"}
proposals = []
# one list of commands per /ai apply, each undoing it: (description, command)
undo_stack = []


def opt(name):
    return weechat.config_get_plugin(name)


def opt_int(name):
    try:
        return max(0, int(opt(name)))
    except ValueError:
        return int(OPTIONS[name][0])
