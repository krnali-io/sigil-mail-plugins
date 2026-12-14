"""Read-only, bounded MIME attachment previews. Never open links or run file contents."""

import base64
import binascii
import quopri
import subprocess
import sys
from pathlib import Path

from .mime import clean, decode_part

MAX_WIRE = 12 * 1024 * 1024
MAX_BYTES = 8 * 1024 * 1024
PAGE = 12000


def fields(params):
    if not isinstance(params, list) or len(params) % 2:
        return {}
    return {
        k.upper(): v
        for k, v in zip(params[::2], params[1::2])
        if isinstance(k, str) and isinstance(v, str)
    }


def parts(node, path=""):
    if not isinstance(node, list) or not node:
        return
    if isinstance(node[0], list):
        for i, sub in enumerate(node, 1):
            if not isinstance(sub, list):
                break
            yield from parts(sub, f"{path}.{i}" if path else str(i))
        return
    if len(node) < 7 or not all(isinstance(node[i], str) for i in (0, 1, 5, 6)):
        return
    mime = (node[0] + "/" + node[1]).lower()
    pos = 9 if node[0].upper() == "TEXT" else 11 if mime == "message/rfc822" else 8
    disposition = node[pos] if len(node) > pos else None
    attrs = fields(node[2])
    params = (
        fields(disposition[1])
        if isinstance(disposition, list) and len(disposition) > 1
        else {}
    )
    names = [
        v for k, v in {**attrs, **params}.items() if k.startswith(("FILENAME", "NAME"))
    ]
    if not names and not (
        isinstance(disposition, list)
        and disposition
        and str(disposition[0]).upper() == "ATTACHMENT"
    ):
        return
    if not node[6].isdigit():
        return
    yield dict(
        section=path or "1",
        name=clean(names[-1] if names else "attachment", 180),
        mime=clean(mime, 120),
        size=int(node[6]),
        encoding=node[5].upper(),
        charset=attrs.get("CHARSET") or "utf-8",
    )


def listing(node):
    return [
        {
            "index": index,
            "name": part["name"],
            "mime": part["mime"],
            "encoded_bytes": part["size"],
        }
        for index, part in enumerate(parts(node), 1)
    ]


def preview(part, data, offset):
    if len(data) != part["size"] or len(data) > MAX_WIRE:
        raise ValueError("Invalid attachment size")
    encoding = part["encoding"]
    if encoding == "BASE64":
        try:
            data = base64.b64decode(b"".join(data.split()), validate=True)
        except binascii.Error:
            raise ValueError("Invalid transfer encoding") from None
    elif encoding == "QUOTED-PRINTABLE":
        data = quopri.decodestring(data)
    elif encoding not in {"7BIT", "8BIT", "BINARY"}:
        raise ValueError("Invalid transfer encoding")
    if len(data) > MAX_BYTES:
        raise ValueError("Attachment exceeds preview limit")
    mime = part["mime"]
    result = {"name": part["name"], "mime": mime, "bytes": len(data)}
    if mime.startswith("text/") or mime in {"application/json", "application/xml"}:
        spec = {
            **part,
            "subtype": "HTML" if mime == "text/html" else "PLAIN",
            "encoding": "8BIT",
            "size": len(data),
        }
        value = decode_part(spec, data, offset + PAGE + 1)["text"]
    elif mime == "application/pdf" or mime.startswith(
        "application/vnd.openxmlformats-officedocument."
    ):
        worker = Path(__file__).with_name("document_text.py")
        proc = subprocess.run(
            [sys.executable, "-I", str(worker), mime],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=12,
            cwd="/tmp",
            env={"LANG": "C.UTF-8"},
            check=True,
        )
        value = clean(proc.stdout.decode("utf8"), 250000)
        if not value.strip():
            return {**result, "preview_unavailable": True}
    elif (mime == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n")) or (
        mime == "image/jpeg" and data.startswith(b"\xff\xd8\xff")
    ):
        return {**result, "image_base64": base64.b64encode(data).decode("ascii")}
    else:
        return {**result, "preview_unavailable": True}
    result["text"] = value[offset : offset + PAGE]
    if len(value) > offset + PAGE and offset + PAGE < 250000:
        result["next_offset"] = offset + PAGE
    if len(value) >= 250000:
        result["preview_limit_reached"] = True
    return result
