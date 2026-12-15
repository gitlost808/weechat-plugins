"""Handling the API's replies (the hook_url callback)."""

import weechat

from ai_lib import state
from ai_lib.api import parse_message, parse_response
from ai_lib.config_assistant import config_reply, send_config
from ai_lib.state import history, opt, opt_int, pending
from ai_lib.ui import (SUMMARY_TAGS, get_buffer, print_error, print_lines,
                       print_notice, update_title)


def url_cb(data, url, options, output):
    request = pending.pop(data, None)
    if request is None:
        # request was discarded (ai buffer closed meanwhile)
        return weechat.WEECHAT_RC_OK
    update_title()
    if request.get("config"):
        message, error = parse_message(output)
        lowered = (error or "").lower()
        if ("reasoning" in lowered and "tool" in lowered
                and not state.reasoning_refused
                and not opt("config_reasoning_effort").strip()):
            # e.g. "Function tools with reasoning_effort are not supported
            # for <model> in /v1/chat/completions": retry without reasoning
            state.reasoning_refused = True
            print_lines(get_buffer(), " \t" + weechat.color("darkgray"),
                        "the API refuses tools together with reasoning, "
                        "retrying with reasoning_effort none")
            send_config(request)
        elif error:
            print_error(get_buffer(), error)
        else:
            config_reply(request, message)
        return weechat.WEECHAT_RC_OK
    answer, error = parse_response(output)

    if "summary_buffer" in request:
        # the chat buffer may have been closed meanwhile
        buffer = weechat.buffer_search("==", request["summary_buffer"])
        if buffer and error:
            print_error(buffer, "/ai summarize: %s" % error, SUMMARY_TAGS)
        elif buffer:
            print_notice(buffer, answer)
    elif error:
        print_error(get_buffer(), error)
    else:
        print_lines(get_buffer(), weechat.color("chat_nick_other") + "ai\t",
                    answer)
        if request["generation"] == state.generation:
            history.append(request["user_message"])
            history.append({"role": "assistant", "content": answer})
            del history[:-opt_int("max_history") or len(history)]
    return weechat.WEECHAT_RC_OK
