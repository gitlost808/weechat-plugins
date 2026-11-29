# weechat-plugins

Python scripts for [WeeChat](https://weechat.org/). They need WeeChat's Python
plugin and nothing else.

| Script | Purpose |
| --- | --- |
| `ai.py` | Ask an OpenAI-compatible API questions and summarize buffers |
| `no_shorthand.py` | Expand or block SMS-style shorthand in outgoing IRC messages |
| `mock.py` | Send a message in alternating case |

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

See `/help ai` for all flags.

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
expanded (`u` becomes `you`); ambiguous ones such as `ur` or `2` stop the
message. The word lists are `EXPAND` and `AMBIGUOUS` at the top of the script.
Links, backtick-quoted text, multi-letter uppercase words such as `IC` and the
capital letters `C`, `R` and `B` are left alone.

### Options

All are under `plugins.var.python.no_shorthand.`:

| Option | Default | Meaning |
| --- | --- | --- |
| `mode` | `expand` | `block` rejects all detected shorthand instead |
| `channels` | empty | Channels to check; empty = every target, including private messages |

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

## License

All scripts declare the MIT license.

## Development

See [AGENTS.md](AGENTS.md).
