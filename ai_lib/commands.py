"""The /ai command and the buffer and config callbacks."""

import weechat

from ai_lib import state
from ai_lib.chat import ask, summarize
from ai_lib.config_assistant import (apply_proposals, config, undo_apply)
from ai_lib.state import history, pending, proposals
from ai_lib.ui import get_buffer, print_error, update_title


def ai_command_cb(data, buffer, args):
    action, _, rest = args.strip().partition(" ")
    if not action:
        weechat.buffer_set(get_buffer(), "display", "1")
    elif action == "ask":
        ask(rest, buffer)
    elif action == "summarize":
        summarize(rest, buffer)
    elif action == "config":
        config(rest)
    elif action == "apply":
        apply_proposals(rest)
    elif action == "reject":
        del proposals[:]
        weechat.prnt(get_buffer(), "%sproposed commands dropped"
                     % weechat.prefix("network"))
    elif action == "undo":
        undo_apply()
    elif action == "clear":
        del history[:]
        del proposals[:]
        state.generation += 1
        weechat.prnt(get_buffer(), "%sconversation cleared"
                     % weechat.prefix("network"))
    else:
        print_error("", "ai: unknown action \"%s\", see /help ai" % action)
        return weechat.WEECHAT_RC_ERROR
    return weechat.WEECHAT_RC_OK


def buffer_input_cb(data, buffer, input_data):
    ask(input_data, buffer)
    return weechat.WEECHAT_RC_OK


def buffer_close_cb(data, buffer):
    # closing the buffer ends the conversation; answers still in flight are
    # dropped so they don't reopen the buffer or refill the history
    # (summaries go to their chat buffers, so they're kept)
    del history[:]
    for request_id, request in list(pending.items()):
        if "user_message" in request:
            del pending[request_id]
    return weechat.WEECHAT_RC_OK


def config_cb(data, option, value):
    update_title()
    return weechat.WEECHAT_RC_OK
