"""Conservative IMAP BODYSTRUCTURE reader. Never fetch the entire message."""

from __future__ import annotations

import base64
import codecs
import quopri
import re
import unicodedata
from html.parser import HTMLParser

MAX_LITERAL = 65536


def clean(text, limit):
    visible = "".join(
        c if c in "\t\n" or unicodedata.category(c)[0] != "C" else " " for c in text
    )
    return re.sub(r"\n{3,}", "\n\n", visible).strip()[:limit]


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.out = []

    def handle_starttag(self, tag, attrs):
        if tag in {"head", "script", "style", "template", "noscript"}:
            self.hidden += 1
        if tag in {"div", "p", "br", "li", "tr"}:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in {"head", "script", "style", "template", "noscript"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(data)


def decode_part(spec, data, limit):
    partial = len(data) < spec["size"]
    if spec["encoding"] == "BASE64":
        raw = b"".join(data.split())
        data = base64.b64decode(raw[: len(raw) // 4 * 4], validate=True)
    elif spec["encoding"] == "QUOTED-PRINTABLE":
        data = quopri.decodestring(data)
    # Restrict the charset to text codecs. Never use an arbitrary codec name
    # supplied by a message to dynamically decode content.
    try:
        codec = codecs.lookup(spec["charset"]).name
    except LookupError:
        codec = "utf-8"
    if codec not in {
        "utf-8",
        "ascii",
        "iso8859-1",
        "iso8859-15",
        "cp1252",
        "gb18030",
        "gbk",
        "big5",
        "shift_jis",
        "iso2022_jp",
    }:
        codec = "utf-8"
    value = data.decode(codec, "replace")
    if spec["subtype"] == "HTML":
        parser = Text()
        parser.feed(value)
        parser.close()
        value = "".join(parser.out)
    rendered = clean(value, limit + 1)
    return {"text": rendered[:limit], "truncated": len(rendered) > limit or partial}


# Accept only lists, quoted ASCII strings and atoms. If Bridge uses a literal
# inside BODYSTRUCTURE, or returns malformed or excessive nesting, fail closed.
_TOKEN = re.compile(rb'\s+|[()]|"(?:[^"\\\r\n]|\\["\\])*"|[a-zA-Z0-9._+/=-]+')


def structure(data, uid):
    if len(data) > 65536:
        raise ValueError("Structure too large")
    stack = [[]]
    i = 0
    count = 0
    while i < len(data):
        m = _TOKEN.match(data, i)
        if not m or len(stack) > 24 or count > 4096:
            raise ValueError("Unsupported structure")
        i = m.end()
        s = m.group()
        if s.isspace():
            continue
        count += 1
        if s == b"(":
            child = []
            stack[-1].append(child)
            stack.append(child)
        elif s == b")":
            if len(stack) <= 1:
                raise ValueError("Unbalanced response")
            stack.pop()
        elif s.startswith(b'"'):
            stack[-1].append(
                re.sub(rb'\\(["\\])', rb"\1", s[1:-1]).decode("ascii", "replace")
            )
        else:
            stack[-1].append(None if s.upper() == b"NIL" else s.decode("ascii"))
    if len(stack) != 1 or len(stack[0]) != 2 or not stack[0][0].isdigit():
        raise ValueError("Malformed response")
    row = stack[0][1]
    if len(row) != 4 or {row[0].upper(), row[2].upper()} != {"UID", "BODYSTRUCTURE"}:
        raise ValueError("Unsupported response")
    fields = {row[0].upper(): row[1], row[2].upper(): row[3]}
    if fields["UID"] != str(uid):
        raise ValueError("Wrong message")
    return fields["BODYSTRUCTURE"]


def _inline_params(params, disposition):
    if disposition is not None:
        if (
            not isinstance(disposition, list)
            or not disposition
            or disposition[0].upper() != "INLINE"
        ):
            return None
        if len(disposition) != 2 or disposition[1] not in (None, []):
            return None
    if params is None:
        return {}
    if not isinstance(params, list) or len(params) % 2:
        return None
    fields = {k.upper(): v for k, v in zip(params[::2], params[1::2])}
    if any(k.startswith(("NAME", "FILENAME")) for k in fields):
        return None
    return fields


def main_part(node, path=""):
    """Read only a primary inline body, never a later mixed part or forwarded tree."""
    if not isinstance(node, list) or not node:
        return None
    if isinstance(node[0], list):
        i = 0
        while i < len(node) and isinstance(node[i], list):
            i += 1
        if len(node) < i + 3 or _inline_params(node[i + 1], node[i + 2]) is None:
            return None
        kind = node[i].upper()
        prefix = path + "." if path else ""
        if kind in {"MIXED", "RELATED", "SIGNED"}:
            return main_part(node[0], prefix + "1")
        if kind == "ALTERNATIVE":
            choices = [
                main_part(n, prefix + str(j + 1)) for j, n in enumerate(node[:i])
            ]
            choices = [p for p in choices if p]
            return min(choices, key=lambda x: x["subtype"] != "PLAIN", default=None)
        return None
    if (
        len(node) < 10
        or node[0].upper() != "TEXT"
        or node[1].upper() not in {"PLAIN", "HTML"}
    ):
        return None
    params = _inline_params(node[2], node[9])
    if params is None or node[5].upper() not in {
        "7BIT",
        "8BIT",
        "BASE64",
        "QUOTED-PRINTABLE",
    }:
        return None
    return dict(
        section=path or "1",
        subtype=node[1].upper(),
        charset=params.get("CHARSET") or "utf-8",
        encoding=node[5].upper(),
        size=int(node[6]),
    )
