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
