# weechat-plugins

Python scripts for [WeeChat](https://weechat.org/). They need WeeChat's Python
plugin and nothing else.

| Script | Purpose |
| --- | --- |
| `ai.py` | Ask an OpenAI-compatible API questions and summarize buffers |
| `no_shorthand.py` | Expand or block SMS-style shorthand in outgoing IRC messages |
| `mock.py` | Send a message in alternating case |
| `aesthetic.py` | Send a message in a Unicode font style |
| `emote.py` | Send an emoticon such as `¯\_(ツ)_/¯` by name |

## Install

Load a script once:

```
/python load /path/to/weechat-plugins/ai.py
```

To load it on every start, link it into the autoload directory (adjust the path
if your WeeChat data directory differs):

```sh
ln -s "$PWD/ai.py" ~/.local/share/weechat/python/autoload/
```

`ai.py` also needs the `ai_lib/` directory next to it. Linking the file is
fine (the link is resolved), but copying `ai.py` alone is not: copy `ai_lib/`
with it.

Upgrading: option defaults are written only when an option is unset, so an
install from an older version keeps its old `config_prompt` (the model then
does not know about newer commands such as `/trigger` and `/ignore`). To get
the current one:

```
/unset plugins.var.python.ai.config_prompt
/python reload ai
```

## ai.py

### Setup

For OpenAI, store the key in WeeChat's secured data and reference it:

```
/secure set ai_key <your key>
/set plugins.var.python.ai.api_key "${sec.data.ai_key}"
```

For another OpenAI-compatible server, set its URL and a model it serves. The key
may stay empty if the server needs none. For example:

```
/set plugins.var.python.ai.base_url "http://localhost:11434/v1"
/set plugins.var.python.ai.model "<model name>"
```

### Usage

```
/ai ask What is a netsplit?
/ai ask -b irc.libera.#weechat what is alice asking about?
/ai ask -f ~/notes.txt summarize this file
/ai summarize 200
/ai clear
```

See `/help ai` for all flags. After `/ai clear`, answers still in flight are
shown but not added to the history.

Your questions, the system prompt and recent conversation history are sent to
the configured API. Buffer lines are sent only with `-b`, `-n` or
`/ai summarize`, and files only with `-f`. Content attached to a question stays
in the history, so it is sent again with follow-up questions until `/ai clear`
or `max_history` drops it.

### Configuring WeeChat with the AI

```
/ai config hide join and part messages in big channels
/ai apply          (or: /ai apply 2, /ai apply 1 3)
/ai undo
/ai reject
```

In short, for you and anyone you share this with:

- **The AI can**: look at your settings, filters, bars, aliases, keys, triggers
  and ignores (secrets are hidden from it), and propose changes to how
  WeeChat looks, what is shown or hidden, notification levels, key bindings,
  aliases, filters, triggers that only show things, ignores, proxies
  (without passwords) and colors.
- **The AI cannot**: run anything by itself (you read each command and run it
  with `/ai apply`), see or set passwords and other secrets, change scripts,
  plugins, relay, `/exec`, or this script's own settings, create triggers that
  send, join or rewrite messages, create aliases or triggers that run
  arbitrary commands, join or leave channels for you, change what is on a
  server, or change window layouts and move or merge buffers (those are not
  settings that `/ai undo` could restore).
- **You can always**: `/ai reject` to drop the proposals, `/ai undo` to revert
  the last apply, and ask for an adjustment: the model is told what was
  applied and what changed.

What the AI is sent is listed further down. Applied changes are kept by
WeeChat like any other (written to disk on exit or with `/save`).

`/ai config` lets the model look up real WeeChat options and command help,
and see what you have set up now (your filters, bars, aliases, key bindings
and the options you changed from their defaults), through tool calling (it needs
an API that supports tools, as OpenAI does), then propose commands. It cannot run anything: proposals are listed with numbers and
only `/ai apply` runs them. Set `config_tools` to `off` for servers without tool
calling: matching options are then attached to the request and commands are read
from a fenced block in the answer.

Proposals are checked first and again on apply:

- only `/set`, `/unset`, `/key`, `/filter`, `/bar`, `/alias`, `/proxy`,
  `/color`, `/trigger` and `/ignore` are allowed, one command per line, no `;`;
  notify levels are set as options (`/set weechat.notify.<buffer> none`)
- a trigger may only use the hooks `signal`, `hsignal`, `line`, `print` and
  `config`, and its command may only show things (`/print`, `/clear`,
  `/hotlist`, `/help`, and `/buffer` or `/window` without `${...}`, and not
  `/buffer close`, `merge`, `move`, `/window splith`, `zoom` and the like): a
  trigger runs when
  something happens, with parts of the event (a nick, a message) in its
  command, and anyone on IRC chooses those, so it may not send messages (that
  would forward what you receive), join or part, or change settings. No
  `modifier` hook (it can rewrite the raw IRC lines you send and receive), no
  `command`, `timer`, `process` or `url` hooks, no `/trigger default`; the
  built-in triggers that keep typed passwords off the screen and out of the
  logs (`cmd_pass`, `cmd_pass_register`, `msg_auth`, `server_pass`) cannot be
  changed, disabled or deleted, nor can the arguments or regex of any
  existing `modifier` trigger, and triggers are deleted, disabled or toggled by
  name only (no mask, no `-all`; every name is checked)
- `/ignore` takes `add`, `del` and `list`
- `/set` and `/unset` need an existing option and a value of the right type
  and range
- options holding secrets (passwords, keys, tokens, server `command`) cannot
  be set, and `plugins.var.python.ai.*`, `weechat.plugin.*`, `script.*`,
  `sec.*`, `relay.*`, `fifo.*`, `exec.*`, `xfer.file.auto_accept*`, a server's
  `addresses`, `proxy` and `tls*` options (where it connects and how safely) and
  `weechat.startup.command_*` cannot be changed
- `${...}` expressions are limited to formatting (`${color:...}`, `${if:...}`,
  plain names such as `${buffer.name}`): WeeChat can read any option, including
  passwords, through `${...}`, so `${sec.*}`, `${env:...}`, `${eval:...}`,
  names built from other expressions and references to secret options are
  refused
- an alias or key binding may only run harmless commands (`/join`, `/msg`,
  `/buffer`, `/window`, ... and the commands above, checked like top-level
  ones), never `/exec`, `/script`, `/eval`, `/wait` and the like;
  a key must bind a command starting with `/`; the same applies to the options
  that hold them (`/set alias.cmd.*`, `/set weechat.key*.*`)
- a proxy password is a secret, so `/proxy add ... <user> <password>` is
  left to you; an alias or key may not hide a delete by mask or `/key resetall`
  (running them yourself, or proposing them, is fine: they can be undone)

Weaker models sometimes only describe or announce their commands instead of
proposing them, or keep looking things up. When an answer lists commands or
says it will propose them, the model is asked once to call `propose_commands`;
at the round limit it is made to. A server that rejects the `tool_choice`
parameter would answer with an HTTP error at the limit instead.

After `/ai apply` the model is told what changed, not just which commands
ran: the old and new values (secrets hidden as everywhere else), so "make it
quieter" followed by "a bit less" builds on the real result. At most 40 lines
are passed on.

`/ai undo` reverts the last `/ai apply` completely: options, aliases, key
bindings, filters, bars, proxies, colors, triggers, ignores and notify levels, including things the commands
deleted, renamed or replaced (`/alias del *`, `/bar del title`, `/key resetall`,
...). Each applied command is compared with the state before it, so this does
not depend on how the command was written. After restoring, `/ai undo` checks
the real state and says so if anything did not come back. Not covered: what
is not a setting (e.g. `/filter toggle` without a name, which switches
filtering as a whole), and a proxy password you had set before it was deleted
is restored but never printed. The undo list lives in memory: it is gone
after `/python reload ai` or a restart, while applied changes stay (and are
written to disk on exit or with `/save`). After an undo, the same proposals can
be applied again, and the model is told what you undid.

What is sent: your request, the config prompt, the WeeChat version, and the
names, values, defaults and descriptions of the options and commands the model
looks up, and the filters, bars, aliases, key bindings and changed options it
asks to see. Values of options that look secret (password, token, key, server
`command`, ...) are replaced by `(hidden)`; references like `${sec.data.x}` are
shown. The commands of aliases and key bindings are hidden when they look like
they carry a credential (`/msg nickserv identify ...`, `/oper`, words like
password or token), startup commands and secured data are hidden, and
channel keys after the space in `autojoin` are cut. What cannot be recognised
is shown: a password typed into an ordinary command (`/set some.option
hunter2`) or kept in an option whose name gives no hint, such as another
script's `plugins.var.python.x.pw`. The model can list all changed options at
once, so check `/set plugins.var.*` and similar for such values before using
`/ai config`. Tool results are not kept in the history, only your request, the final
answer and a note of what you applied.

### Options

All are under `plugins.var.python.ai.`:

| Option | Default | Meaning |
| --- | --- | --- |
| `api_key` | empty | API key, evaluated by WeeChat |
| `model` | `gpt-4o-mini` | Model name |
| `base_url` | `https://api.openai.com/v1` | API base URL |
| `system_prompt` | concise plain-text assistant | System prompt; empty = none |
| `timeout` | `60` | Request timeout in seconds |
| `max_history` | `20` | Previous messages sent with `/ai ask`; 0 = none |
| `context_lines` | `50` | Default line count for buffer context and summaries |
| `summary_prompt` | see `/set` | Instruction used by `/ai summarize` |
| `config_prompt` | see `/set` | System prompt of `/ai config` |
| `config_tools` | `on` | `off` for servers without tool calling |
| `config_max_rounds` | `5` | Most tool-calling rounds per `/ai config` request; at the limit the model is made to call `propose_commands` once with what it has |
| `config_reasoning_effort` | empty | `reasoning_effort` sent with `/ai config` requests (e.g. `none`) |

Some OpenAI models refuse function tools together with reasoning on the chat
completions endpoint ("Function tools with reasoning_effort are not supported
..."). When that happens `/ai config` retries once with `reasoning_effort` set
to `none` and keeps doing so until WeeChat restarts or the script reloads. Set
`config_reasoning_effort` to send a value from the start.

## no_shorthand.py

Checks outgoing messages and notices for standalone shorthand. Clear cases are
expanded (`u` becomes `you`); ambiguous ones such as `ur` stop the message.
A word counts only when it stands alone, optionally with punctuation, so
`r/linux`, `u.s.` and `b.txt` do not match. The word lists are `EXPAND` and
`AMBIGUOUS` at the top of the script.

Private messages to a nick ending in `serv` (such as `NickServ`) or to a
`nick@server` target are never checked, so passwords sent there arrive as typed.
Other services, such as QuakeNet's plain `Q`, are checked.

Links, backtick-quoted text, multi-letter uppercase words such as `IC` and the
capital letters `C`, `R` and `B` are left alone.

### Options

All are under `plugins.var.python.no_shorthand.`:

| Option | Default | Meaning |
| --- | --- | --- |
| `mode` | `expand` | `block` rejects all detected shorthand instead |
| `channels` | empty | Channels to check; empty = every target except services, including private messages |

```
/set plugins.var.python.no_shorthand.channels "libera.#help,#general"
```

A plain `#channel` matches on every server; `server.#channel` matches only that
server.

## mock.py

```
/mock make this sound stupid
```

sends `mAkE tHiS sOuNd StUpId` to the current buffer. The case alternates over
the whole message, starting lower case. Only letters take turns, so spaces,
digits and punctuation do not break the pattern. Links are sent unchanged.
The text is never run as a command, even when it starts with `/`.

With `no_shorthand.py` loaded, the mocked text is still checked in any case:
`/mock u there` sends `you ThErE`, and an `ur` stops the message.

## aesthetic.py

```
/aesthetic vaporwave
/aesthetic -script hello there
```

sends `ｖａｐｏｒｗａｖｅ`, then `𝓱𝓮𝓵𝓵𝓸 𝓽𝓱𝓮𝓻𝓮`, to the current buffer.

| Flag | Sample | Replaces |
| --- | --- | --- |
| `-wide` (default) | Ａｅｓｔｈｅｔｉｃ　１２３ | all printable ASCII, including spaces |
| `-bold` | 𝐀𝐞𝐬𝐭𝐡𝐞𝐭𝐢𝐜 𝟏𝟐𝟑 | letters, digits |
| `-italic` | 𝐴𝑒𝑠𝑡ℎ𝑒𝑡𝑖𝑐 123 | letters |
| `-bolditalic` | 𝑨𝒆𝒔𝒕𝒉𝒆𝒕𝒊𝒄 123 | letters |
| `-sans` (bold) | 𝗔𝗲𝘀𝘁𝗵𝗲𝘁𝗶𝗰 𝟭𝟮𝟯 | letters, digits |
| `-script` (bold) | 𝓐𝓮𝓼𝓽𝓱𝓮𝓽𝓲𝓬 123 | letters |
| `-fraktur` (bold) | 𝕬𝖊𝖘𝖙𝖍𝖊𝖙𝖎𝖈 123 | letters |
| `-double` | 𝔸𝕖𝕤𝕥𝕙𝕖𝕥𝕚𝕔 𝟙𝟚𝟛 | letters, digits |
| `-mono` | 𝙰𝚎𝚜𝚝𝚑𝚎𝚝𝚒𝚌 𝟷𝟸𝟹 | letters, digits |
| `-smallcaps` | Aᴇꜱᴛʜᴇᴛɪᴄ 123 | lower-case letters except `x` |
| `-circled` | Ⓐⓔⓢⓣⓗⓔⓣⓘⓒ ①②③ | letters, digits |

`/aesthetic -list` shows the samples in WeeChat without sending anything. Use
`--` before text that starts like a flag: `/aesthetic -- -so cool`.

Links and IRC color codes are sent unchanged, and the text is never run as a
command. How a style looks, or whether it shows at all, depends on the reader's
font. Screen readers and searches may not recognize styled letters.

Styled characters take 2 to 4 bytes each, so WeeChat splits long messages
sooner. `-wide` text may be split in the middle of a word.

With `no_shorthand.py` loaded, only characters left in plain ASCII are checked:
`/aesthetic u r` is sent, while `/aesthetic -script u 2` is stopped because of
the `2`.

## emote.py

```
/emote shrug
/emote tableflip mondays
```

sends `¯\_(ツ)_/¯`, then `mondays (╯°□°)╯︵ ┻━┻`, to the current buffer. Text
goes before the emoticon. The text is never run as a command, even when it
starts with `/`.

| Name | Emoticon |
| --- | --- |
| `shrug` | ¯\\\_(ツ)\_/¯ |
| `tableflip` | (╯°□°)╯︵ ┻━┻ |
| `rageflip` | (ノಠ益ಠ)ノ彡┻━┻ |
| `unflip` | ┬─┬ノ( º \_ ºノ) |
| `lenny` | ( ͡° ͜ʖ ͡°) |
| `disapproval` | ಠ\_ಠ |
| `why` | ლ(ಠ\_ಠლ) |
| `facepalm` | (－‸ლ) |
| `yay` | \\o/ |
| `wave` | o/ |
| `sparkles` | (ﾉ◕ヮ◕)ﾉ\*:･ﾟ✧ |
| `dealwithit` | (•\_•) ( •\_•)>⌐■-■ (⌐■\_■) |
| `bear` | ʕ•ᴥ•ʔ |
| `hug` | (づ｡◕‿‿◕｡)づ |
| `gimme` | ༼ つ ◕\_◕ ༽つ |
| `donger` | ヽ༼ຈل͜ຈ༽ﾉ |
| `fight` | (ง'̀-'́)ง |
| `flex` | ᕦ(ò\_óˇ)ᕤ |
| `run` | ᕕ( ᐛ )ᕗ |
| `dance` | ┏(・o・)┛♪┗ (・o・) ┓ |
| `cry` | (╥﹏╥) |
| `sad` | (.\_.) |
| `whatever` | ┐(￣ヘ￣)┌ |
| `love` | (♥‿♥) |
| `cute` | (｡◕‿◕｡) |

`/emote -list` shows them in WeeChat without sending anything. The list is
`EMOTES` at the top of the script. How a face looks depends on the reader's
font.

For a shorter command, add an alias:

```
/alias add shrug /emote shrug
```

With `no_shorthand.py` loaded, no emoticon is changed or blocked, but text
before it is still checked: `/emote lenny u there` sends
`you there ( ͡° ͜ʖ ͡°)`.

## License

All scripts declare the MIT license.

## Development

See [AGENTS.md](AGENTS.md).
