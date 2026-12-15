"""What an applied command changed, in words, for the model.

After /ai apply the model is told what happened to the settings, not just
which commands ran, so that "now tighten it" builds on the real state. This
is built from the same before and after snapshots as /ai undo, and everything
goes through shown_value / shown_body, so no secret reaches the model.
"""

from ai_lib.safety import shown_body, shown_value
from ai_lib.snapshot import (BAR_RE, KEY_RE, PALETTE_RE, PROXY_RE,
                             TRIGGER_RE, changed)

MAX_LINES = 40
MAX_CHARS = 1800
# per kind of thing made of several options: the properties worth showing
ENTITIES = (("bar", BAR_RE), ("proxy", PROXY_RE), ("trigger", TRIGGER_RE))
SHOWN_PROPERTIES = {
    "bar": ("type", "position", "size", "items", "conditions", "hidden"),
    "proxy": ("type", "address", "port", "username"),
    "trigger": ("enabled", "hook", "arguments", "conditions", "regex",
                "command", "return_code", "post_action"),
}


def display(name, value):
    """An option's value ((value, is_null) or None) as the model may see it."""
    if value is None:
        return "(none)"
    option = {"name": name, "value": value[0], "default": "",
              "null": value[1], "default_null": 0}
    return shown_value(option)


def property_value(kind, full_name, value):
    if kind == "trigger" and full_name.endswith(".command"):
        return shown_body(value[0])          # a trigger's command, not a login
    return display(full_name, value)


def describe_entity(kind, pattern, name, old, new, shown):
    """One line for a bar, proxy or trigger that was added, removed or
    changed. old and new map option names to (value, is_null)."""
    def props(options):
        found = {}
        for full_name, value in options.items():
            match = pattern.fullmatch(full_name)
            if match and match.group(1) == name:
                found[match.group(2)] = (full_name, value)
        return found

    before, after = props(old), props(new)
    if not before:
        listed = ", ".join("%s=%s" % (prop, property_value(kind, *after[prop]))
                           for prop in shown if prop in after)
        return "%s %s added: %s" % (kind, name, listed)
    if not after:
        return "%s %s removed" % (kind, name)
    parts = ["%s: %s -> %s" % (prop, property_value(kind, *before[prop]),
                               property_value(kind, *after[prop]))
             for prop in sorted(after)
             if prop in before and before[prop][1] != after[prop][1]]
    return "%s %s changed: %s" % (kind, name, ", ".join(parts))


def describe(before, after):
    """Lines saying what differs between two snapshots."""
    diff = changed(before, after)
    old, new = before["options"], after["options"]
    lines, entities, plain = [], {}, []
    for name in sorted(diff["options"]):
        for kind, pattern in ENTITIES:
            match = pattern.fullmatch(name)
            if match:
                entities.setdefault((kind, pattern), set()).add(match.group(1))
                break
        else:
            plain.append(name)
    for (kind, pattern), names in sorted(entities.items(),
                                         key=lambda item: item[0][0]):
        for name in sorted(names):
            lines.append(describe_entity(kind, pattern, name, old, new,
                                         SHOWN_PROPERTIES[kind]))
    for name in plain:
        label = "key " + name if KEY_RE.fullmatch(name) else name
        if PALETTE_RE.fullmatch(name):
            label = "color " + name.rsplit(".", 1)[1]
        lines.append("%s: %s -> %s" % (label, display(name, old.get(name)),
                                       display(name, new.get(name))))
    for name in sorted(diff["filters"]):
        lines.append("filter %s: %s -> %s" % (
            name, filter_text(before["filters"].get(name)),
            filter_text(after["filters"].get(name))))
    for name in sorted(diff["aliases"]):
        lines.append("alias %s: %s -> %s" % (
            name, alias_text(before["aliases"].get(name)),
            alias_text(after["aliases"].get(name))))
    for key in sorted(set(before["ignores"]) ^ set(after["ignores"])):
        row = before["ignores"].get(key) or after["ignores"][key]
        lines.append("ignore %s (server %s, channel %s) %s" % (
            row[0], row[1], row[2],
            "removed" if key in before["ignores"] else "added"))
    return lines


def filter_text(row):
    if row is None:
        return "(none)"
    enabled, buffers, tags, regex = row
    return "[%s] buffers %s, tags %s, regex %s" % (
        "on" if enabled else "off", buffers, tags, regex[:100])


def alias_text(row):
    return "(none)" if row is None else shown_body(row[0])


def limited(lines):
    """The lines cut to a size that fits in the conversation."""
    kept, size = [], 0
    for line in lines:
        if len(kept) >= MAX_LINES or size + len(line) > MAX_CHARS:
            kept.append("(%d more changes not listed)" % (
                len(lines) - len(kept)))
            break
        kept.append(line)
        size += len(line)
    return kept
