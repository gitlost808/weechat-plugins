# weechat-plugins

Independent WeeChat Python scripts, one file each. Each runs inside WeeChat's
embedded Python and depends only on the standard library and `weechat`.
User-facing setup and usage live in `README.md`; update it when commands,
options or behaviour change.

## Conventions

- WeeChat finds callbacks by name string (`"url_cb"`). When renaming a function,
  rename its string too.
- When behaviour changes, bump the script's version in its `register()` call
  (`no_shorthand.py` keeps it in `VERSION`).
- Settings live under `plugins.var.python.<script>.<option>`. A new option needs
  a default and a description set at registration (`ai.py`: the `OPTIONS` dict).

## Verification

There is no test suite or linter. Run these from the repository root.

Syntax:

```sh
python3 -c 'import sys; [compile(open(f).read(), f, "exec") for f in sys.argv[1:]]' *.py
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
