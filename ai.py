# -*- coding: utf-8 -*-
#
# ai.py - ask an AI (OpenAI-compatible chat completions API) from WeeChat
#
# See /help ai and README.md for usage and setup. The code lives in the
# ai_lib/ directory next to this file; this file only registers the script.

import os
import sys

# resolve symlinks so ai_lib/ is found when this file is linked into
# WeeChat's python/autoload directory
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import weechat  # noqa: E402

# WeeChat looks callbacks up by name in this module
from ai_lib.commands import (  # noqa: E402,F401
    ai_command_cb, buffer_close_cb, buffer_input_cb, config_cb)
from ai_lib.responses import url_cb  # noqa: E402,F401
from ai_lib.state import OPTIONS  # noqa: E402


if weechat.register("ai", "szt", "0.11.1", "MIT",
                    "Ask an AI (OpenAI-compatible API) questions, let it help configure WeeChat", "", ""):
    for name, (default, description) in OPTIONS.items():
        if not weechat.config_is_set_plugin(name):
            weechat.config_set_plugin(name, default)
        weechat.config_set_desc_plugin(
            name, "%s (default: \"%s\")" % (description, default))

    weechat.hook_command(
        "ai",
        "Ask an AI questions",
        "ask [-b <buffer>] [-n <lines>] [-f <file>] <question>"
        " || summarize [<count>] || config <request>"
        " || apply [all|<n>...] || reject || undo || clear",
        "      ask: ask a question, the answer shows up in the \"ai\" buffer\n"
        "       -b: send recent lines of a buffer as context (full name, "
        "name, short name or number; repeatable)\n"
        "       -n: number of lines (default: option context_lines); "
        "without -b, the current buffer is used\n"
        "       -f: send a file as context (repeatable)\n"
        "summarize: summarize the last <count> messages of the current "
        "buffer, shown there as a notice only you can see\n"
        "   config: ask for help configuring WeeChat; the AI looks up "
        "options and may propose commands, it can't run them\n"
        "    apply: run proposed commands (all, or by number)\n"
        "   reject: drop the proposed commands\n"
        "     undo: undo the last apply (/set and /unset only)\n"
        "    clear: forget the conversation context\n"
        "\n"
        "Buffers and files are only sent when asked for with -b/-n/-f. "
        "Without arguments, switch to the \"ai\" buffer; text typed there "
        "is sent as a question (flags work too), closing it clears the "
        "conversation. Options: /set plugins.var.python.ai.*\n"
        "\n"
        "Examples:\n"
        "  /ai ask \"What is the meaning of life?\"\n"
        "  /ai ask -b irc.libera.#weechat what is alice asking about?\n"
        "  /ai summarize 200\n"
        "  /ai config hide join and part messages in big channels",
        "ask -b|-n|-f %(buffers_names)|%(filename) "
        "-b|-n|-f %(buffers_names)|%(filename) || summarize || config"
        " || apply all || reject || undo || clear",
        "ai_command_cb",
        "",
    )
    weechat.hook_config("plugins.var.python.ai.model", "config_cb", "")
