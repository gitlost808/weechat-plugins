# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""WeeChat: send an emoticon such as ¯\\_(ツ)_/¯ by name.

/emote <name> [text] sends the text followed by the emoticon to the current
buffer, or the emoticon alone. /emote -list shows every name and face without
sending anything.
"""

import weechat as w

SCRIPT = "emote"
VERSION = "1.0.0"

# Raw strings keep backslashes, such as the shrug's arm, exactly as written.
EMOTES = {
    "shrug": r"¯\_(ツ)_/¯",
    "tableflip": r"(╯°□°)╯︵ ┻━┻",
    "rageflip": r"(ノಠ益ಠ)ノ彡┻━┻",
    "unflip": r"┬─┬ノ( º _ ºノ)",
    "lenny": r"( ͡° ͜ʖ ͡°)",
    "disapproval": r"ಠ_ಠ",
    "why": r"ლ(ಠ_ಠლ)",
    "facepalm": r"(－‸ლ)",
    "yay": r"\o/",
    "wave": r"o/",
    "sparkles": r"(ﾉ◕ヮ◕)ﾉ*:･ﾟ✧",
    "dealwithit": r"(•_•) ( •_•)>⌐■-■ (⌐■_■)",
    "bear": r"ʕ•ᴥ•ʔ",
    "hug": r"(づ｡◕‿‿◕｡)づ",
    "gimme": r"༼ つ ◕_◕ ༽つ",
    "donger": r"ヽ༼ຈل͜ຈ༽ﾉ",
    "fight": r"(ง'̀-'́)ง",
    "flex": r"ᕦ(ò_óˇ)ᕤ",
    "run": r"ᕕ( ᐛ )ᕗ",
    "dance": r"┏(・o・)┛♪┗ (・o・) ┓",
    "cry": r"(╥﹏╥)",
    "sad": r"(._.)",
    "whatever": r"┐(￣ヘ￣)┌",
    "love": r"(♥‿♥)",
    "cute": r"(｡◕‿◕｡)",
}


def compose(name, text=""):
    """Return text followed by the named emoticon, or the emoticon alone."""
    face = EMOTES[name]
    text = text.strip()
    return text + " " + face if text else face


def error(buffer, message):
    w.prnt(buffer, "{}{}: {}, see /help {}".format(
        w.prefix("error"), SCRIPT, message, SCRIPT
    ))
    return w.WEECHAT_RC_ERROR


def emote_cmd_cb(data, buffer, args):
    name, _, text = args.strip().partition(" ")
    if name == "-list":
        for key, face in EMOTES.items():
            w.prnt(buffer, "{}: {:<12} {}".format(SCRIPT, key, face))
        return w.WEECHAT_RC_OK
    if not name:
        return error(buffer, "emoticon name missing")
    if name not in EMOTES:
        return error(buffer, "unknown emoticon \"{}\"".format(name))
    text = compose(name, text)
    # A leading "/" would run a command; "//" sends it as text. Allowing no
    # commands at all makes sure the message can never run one.
    if text.startswith("/"):
        text = "/" + text
    if w.command_options(buffer, text, {"commands": "-*"}) != w.WEECHAT_RC_OK:
        return w.WEECHAT_RC_ERROR
    return w.WEECHAT_RC_OK


if w.register(SCRIPT, "szt", VERSION, "MIT",
              "Send an emoticon such as a shrug by name", "", ""):
    w.hook_command(
        SCRIPT,
        "Send an emoticon to the current buffer, after optional text.",
        "<name> [<text>] || -list",
        " name: " + ", ".join(EMOTES) + "\n"
        " text: message to send before the emoticon\n"
        "-list: show every emoticon, only to you\n\n"
        "Examples:\n"
        "  /" + SCRIPT + " shrug\n"
        "  /" + SCRIPT + " tableflip mondays",
        "-list || " + " || ".join(EMOTES),
        "emote_cmd_cb",
        "",
    )
