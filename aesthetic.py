# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""WeeChat: send a message in a Unicode font style, ＬＩＫＥ　ＴＨＩＳ.

/aesthetic <text> sends the text in fullwidth characters to the current buffer.
A leading flag such as -script picks another style. Only ASCII characters that
exist in the chosen style are replaced. Links and IRC color codes are sent
unchanged.
"""

import re
import string
import weechat as w

SCRIPT = "aesthetic"
VERSION = "1.0.0"

# Links are references and the digits of a color code are markup: keep both.
PROTECTED = re.compile(
    r"(?i)(?:https?://|ftp://|www\.)\S+"
    r"|\x03(?:\d{1,2}(?:,\d{1,2})?)?"
    r"|\x04(?:[0-9a-f]{6}(?:,[0-9a-f]{6})?)?"
)


def letters(upper, lower, digit=None, **exceptions):
    """Map A-Z, a-z and optionally 0-9 onto runs starting at these code points.

    exceptions covers characters that Unicode encoded outside the run.
    """
    table = {}
    for chars, start in ((string.ascii_uppercase, upper),
                         (string.ascii_lowercase, lower),
                         (string.digits, digit)):
        if start is not None:
            table.update((ord(c), chr(start + i)) for i, c in enumerate(chars))
    table.update((ord(c), char) for c, char in exceptions.items())
    return table


# Fullwidth covers all printable ASCII; U+3000 is the matching wide space.
WIDE = {code: chr(code + 0xFEE0) for code in range(0x21, 0x7F)}
WIDE[ord(" ")] = "　"

STYLES = {
    "wide": WIDE,
    "bold": letters(0x1D400, 0x1D41A, 0x1D7CE),
    "italic": letters(0x1D434, 0x1D44E, h="ℎ"),
    "bolditalic": letters(0x1D468, 0x1D482),
    "sans": letters(0x1D5D4, 0x1D5EE, 0x1D7EC),  # sans-serif bold
    "script": letters(0x1D4D0, 0x1D4EA),  # bold script
    "fraktur": letters(0x1D56C, 0x1D586),  # bold fraktur
    "double": letters(
        0x1D538, 0x1D552, 0x1D7D8,
        C="ℂ", H="ℍ", N="ℕ", P="ℙ", Q="ℚ", R="ℝ", Z="ℤ",
    ),
    "mono": letters(0x1D670, 0x1D68A, 0x1D7F6),
    # There is no small capital X.
    "smallcaps": str.maketrans(
        string.ascii_lowercase, "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘꞯʀꜱᴛᴜᴠᴡxʏᴢ"
    ),
    "circled": letters(
        0x24B6, 0x24D0,
        **{"0": "⓪", **{str(n): chr(0x2460 + n - 1) for n in range(1, 10)}},
    ),
}
DEFAULT = "wide"


def stylize(text, style=DEFAULT):
    """Return text in the given style, leaving protected parts unchanged."""
    table = STYLES[style]
    out = []
    pos = 0
    for match in PROTECTED.finditer(text):
        out.append(text[pos:match.start()].translate(table))
        out.append(match.group(0))
        pos = match.end()
    out.append(text[pos:].translate(table))
    return "".join(out)


def parse_args(args):
    """Split "[-style] [--] text" into (style, text).

    Only a first word made of "-" and letters is a flag, so text such as
    "-_-" or "-5 degrees" needs no "--".
    """
    style = DEFAULT
    match = re.match(r"-([a-z]+)(?: |$)", args)
    if match:
        style = match.group(1)
        args = args[match.end():]
    if args == "--" or args.startswith("-- "):
        args = args[3:]
    return style, args


def error(buffer, message):
    w.prnt(buffer, "{}{}: {}, see /help {}".format(
        w.prefix("error"), SCRIPT, message, SCRIPT
    ))
    return w.WEECHAT_RC_ERROR


def aesthetic_cmd_cb(data, buffer, args):
    style, text = parse_args(args)
    if style == "list":
        for name in STYLES:
            w.prnt(buffer, "{}: -{:<11} {}".format(
                SCRIPT, name, stylize("Aesthetic 123", name)
            ))
        return w.WEECHAT_RC_OK
    if style not in STYLES:
        return error(buffer, "unknown style \"{}\"".format(style))
    if not text.strip():
        return error(buffer, "text missing")
    text = stylize(text, style)
    # A leading "/" would run a command; "//" sends it as text. Allowing no
    # commands at all makes sure the message can never run one.
    if text.startswith("/"):
        text = "/" + text
    if w.command_options(buffer, text, {"commands": "-*"}) != w.WEECHAT_RC_OK:
        return w.WEECHAT_RC_ERROR
    return w.WEECHAT_RC_OK


if w.register(SCRIPT, "szt", VERSION, "MIT",
              "Send a message in a Unicode font style", "", ""):
    w.hook_command(
        SCRIPT,
        "Send a message in a Unicode font style to the current buffer.",
        "[-<style>] [--] <text> || -list",
        " style: " + ", ".join(STYLES) + " (default: " + DEFAULT + ")\n"
        " -list: show a sample of each style, only to you\n"
        "    --: end of flags, for text that starts like one\n"
        "  text: message to send\n\n"
        "Characters a style lacks, links and color codes are sent unchanged.\n\n"
        "Examples:\n"
        "  /" + SCRIPT + " vaporwave\n"
        "  /" + SCRIPT + " -script hello there",
        "-list || " + " || ".join("-" + name for name in STYLES),
        "aesthetic_cmd_cb",
        "",
    )
