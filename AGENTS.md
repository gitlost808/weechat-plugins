# weechat-plugins

Independent WeeChat Python scripts, one file each, except `ai.py`: it is a thin
entry point (registration, hooks) and its code lives in `ai_lib/`. Each script
runs inside WeeChat's embedded Python and depends only on the standard library
and `weechat`.
User-facing setup and usage live in `README.md`; update it when commands,
options or behaviour change.

## Conventions

- WeeChat finds callbacks by name string (`"url_cb"`). When renaming a function,
  rename its string too.
- When behaviour changes, bump the script's version in its `register()` call
  (`no_shorthand.py` keeps it in `VERSION`).
- Settings live under `plugins.var.python.<script>.<option>`. A new option needs
  a default and a description set at registration (`ai_lib/state.py`: the
  `OPTIONS` dict).
- `ai_lib` modules import each other absolutely (`from ai_lib.x import y`).
  Numbers and flags that get rebound (`generation`, `next_request_id`,
  `reasoning_refused`) live in `ai_lib/state.py` and are used as `state.<name>`;
  lists and dicts are imported by name and mutated in place.
- The `/ai config` safety checks are in `ai_lib/safety.py`. Change them only
  together with `tests/test_ai_safety.py`.

## Verification

There is no linter. Run these from the repository root.

Syntax:

```sh
python3 -c 'import sys; [compile(open(f).read(), f, "exec") for f in sys.argv[1:]]' *.py ai_lib/*.py
```

Tests (standard library only, `tests/fake_weechat.py` stands in for `weechat`;
they cover the `/ai config` safety checks, undo, the read tools and the
API paths with made-up replies, never a real model):

```sh
python3 -m unittest discover -s tests
```

Logic: `weechat` is importable only inside WeeChat, so stub it before importing
a script. Add the stub functions the code under test calls.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 - <<'EOF'
import sys, types
w = types.ModuleType("weechat")
w.register = lambda *args: False          # skips hook setup on import
w.config_get_plugin = {"mode": "expand", "channels": ""}.get
sys.modules["weechat"] = w
import no_shorthand
print(no_shorthand.analyze("see u l8r"))
EOF
```

Loading: use headless WeeChat with a throwaway directory, which keeps the user's
real configuration and API key untouched. Load the scripts you changed.

```sh
d=$(mktemp -d)
LC_ALL=C.UTF-8 weechat-headless -d "$d" \
  -r "/python load $PWD/ai.py;/python load $PWD/no_shorthand.py;/wait 1 /quit"
grep -rE 'python: |Traceback' "$d/logs"
```

It passes when each loaded script has a `registered script` line and the output
has no error or traceback. Exit status alone does not show load failures.

This checks loading only. Report IRC and API behaviour as unverified unless you
exercised it.

`/ai undo` depends on how WeeChat stores things (filters, aliases and bars are
not all plain options; `/alias del <mask>` even leaves stale options behind; `/set`
mangles unquoted values), so unit tests are not enough there. Run the checks
against a real WeeChat (about two minutes):

```sh
tests/run_headless.sh
```

It starts a fresh throwaway headless WeeChat for each scenario in
`tests/undo_scenarios.py` (so nothing leaks between them) and one for
`tests/headless_apply.py` (`/ai apply` and `/ai undo` end to end), and prints a
PASS or FAIL line for each. A setup command that fails counts as a failure.

`tests/run_e2e.sh` runs `/ai config`, `/ai apply` and a follow-up through the real
HTTP path against `tests/fake_api.py` (scripted replies, not a model).

Add a scenario to `tests/undo_scenarios.py` whenever `ai_lib/snapshot.py` or the
set of allowed commands changes.
