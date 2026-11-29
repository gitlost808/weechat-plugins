# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""WeeChat: send a message in alternating case, lIkE tHiS.

/mock <text> sends the text to the current buffer. Only letters that have an
upper and a lower case take a turn, so spaces, digits, punctuation and IRC
formatting codes do not break the pattern. Links are sent unchanged.
"""

import re
import weechat as w

SCRIPT = "mock"
VERSION = "1.0.0"

# Links are references, not chat words: leave them alone.
PROTECTED = re.compile(r"(?i)(?:https?://|ftp://|www\.)\S+")


def mock(text):
    """Alternate the case of cased letters, starting with lower case."""
    out = []
    upper = False
    pos = 0
    for match in [*PROTECTED.finditer(text), None]:
        end = match.start() if match else len(text)
        for char in text[pos:end]:
            if char.lower() != char.upper():
                char = char.upper() if upper else char.lower()
                upper = not upper
            out.append(char)
        if match:
            out.append(match.group(0))
            pos = match.end()
    return "".join(out)


def mock_cmd_cb(data, buffer, args):
    if not args.strip():
        w.prnt(buffer, "{}{}: text missing, see /help {}".format(
            w.prefix("error"), SCRIPT, SCRIPT
        ))
        return w.WEECHAT_RC_ERROR
    text = mock(args)
    # A leading "/" would run a command; "//" sends it as text. Allowing no
    # commands at all makes sure the message can never run one.
    if text.startswith("/"):
        text = "/" + text
    if w.command_options(buffer, text, {"commands": "-*"}) != w.WEECHAT_RC_OK:
        return w.WEECHAT_RC_ERROR
    return w.WEECHAT_RC_OK


if w.register(SCRIPT, "szt", VERSION, "MIT",
              "Send a message in alternating case", "", ""):
    w.hook_command(
        SCRIPT,
        "Send a message in alternating case to the current buffer.",
        "<text>",
        "text: message to send, e.g. \"make this sound stupid\" is sent as "
        "\"mAkE tHiS sOuNd StUpId\"\n\n"
        "Only letters take turns; links are sent unchanged.",
        "",
        "mock_cmd_cb",
        "",
    )
