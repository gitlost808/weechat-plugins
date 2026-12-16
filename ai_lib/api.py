"""Requests to the chat completions API and parsing its replies."""

import json

import weechat

from ai_lib import state
from ai_lib.state import opt, opt_int, pending
from ai_lib.ui import print_error, update_title


def reasoning_param():
    """reasoning_effort for tool requests: the option, else none once the
    API has refused tools together with reasoning."""
    effort = opt("config_reasoning_effort").strip() or (
        "none" if state.reasoning_refused else "")
    return {"reasoning_effort": effort} if effort else {}


def send_request(messages, request, error_buffer, error_tags="",
                 system=None, tools=None, tool_choice=None):
    """Send messages (after the system prompt); url_cb gets `request`.

    system replaces the system_prompt option; tools are offered to the model.

    Returns False (after printing an error) if it can't be sent.
    """
    base_url = opt("base_url").rstrip("/")
    api_key = weechat.string_eval_expression(opt("api_key"), {}, {}, {})
    if not base_url:
        print_error(error_buffer, "base_url is not set", error_tags)
        return False
    if not api_key and base_url.startswith("https://api.openai.com"):
        print_error(error_buffer, "api_key is not set, see "
                    "/set plugins.var.python.ai.api_key", error_tags)
        return False

    system = opt("system_prompt") if system is None else system
    if system:
        messages = [{"role": "system", "content": system}] + messages
    headers = ["Content-Type: application/json"]
    if api_key:
        headers.append("Authorization: Bearer %s" % api_key)

    request_id = str(state.next_request_id)
    state.next_request_id += 1
    pending[request_id] = request
    weechat.hook_url(
        base_url + "/chat/completions",
        {"post": "1",
         "postfields": json.dumps(dict(
             {"model": opt("model"), "messages": messages},
             **(dict(tools=tools, **reasoning_param(),
                     **({"tool_choice": tool_choice} if tool_choice else {}))
                if tools else {}))),
         "httpheader": "\n".join(headers)},
        opt_int("timeout") * 1000,
        "url_cb",
        request_id,
    )
    update_title()
    return True


def parse_message(output):
    """Return (reply message dict, None) or (None, error message)."""
    if output.get("error"):
        return None, "request failed: %s" % output["error"]
    code, body = output.get("response_code", ""), output.get("output", "")
    try:
        data = json.loads(body)
        if code.startswith("2"):
            return data["choices"][0]["message"], None
        error = data["error"]
        if isinstance(error, dict):
            error = error["message"]
        return None, "HTTP %s: %s" % (code, error)
    except (ValueError, KeyError, IndexError, TypeError):
        return None, "HTTP %s: unexpected response: %s" % (
            code, body.strip()[:500] or "(empty)")


def parse_response(output):
    """Return (answer, None) on success or (None, error message)."""
    message, error = parse_message(output)
    return (None, error) if error else (message.get("content") or "", None)
