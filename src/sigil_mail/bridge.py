"""The only module talking to Bridge. Dedicated client for each approved action."""

from __future__ import annotations

import hmac
import imaplib
import re
import ssl
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from email import policy
from email.parser import BytesHeaderParser

from . import attachments
from .mime import MAX_LITERAL, clean, decode_part, main_part, structure
from .common import sha

HEADERS = "HEADER.FIELDS (DATE FROM SUBJECT MESSAGE-ID)"
HEAD_CMD = f"(UID BODY.PEEK[{HEADERS}]<0.8192>)"
BODY_CMD = re.compile(r"\(UID BODY\.PEEK\[[1-9]\d*(?:\.[1-9]\d*)*\]<0\.65536>\)")
QUERY = re.compile(
    r"(?:UNSEEN|SINCE \d{2}-[A-Z][a-z]{2}-\d{4}(?: UNSEEN)?)"
    r'(?: FROM "[a-zA-Z0-9 @._+,:\x27()/-]{1,80}")?'
    r'(?: SUBJECT "[a-zA-Z0-9 @._+,:\x27()/-]{1,80}")?'
)
UID = re.compile(r"[1-9]\d{0,9}")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def permitted(name, args, pinned):
    if name in {"CAPABILITY", "LOGOUT"}:
        return not args
    if name == "STARTTLS":
        return not args and not pinned
    if not pinned or any(
        not isinstance(a, str) or "\n" in a or "\r" in a or "\0" in a for a in args
    ):
        return False
    if name == "LOGIN":
        return len(args) == 2 and all(
            re.fullmatch(r'"(?:[^"\\]|\\["\\])*"', a) for a in args
        )
    if name == "EXAMINE":
        return args == ("INBOX",)
    if name == "UID" and len(args) == 2 and args[0] == "SEARCH":
        return bool(QUERY.fullmatch(args[1]))
    if (
        name == "UID"
        and len(args) == 3
        and args[0] == "FETCH"
        and UID.fullmatch(args[1])
    ):
        return args[2] in {HEAD_CMD, "(UID BODYSTRUCTURE)"} or bool(
            BODY_CMD.fullmatch(args[2])
        )
    return False


class Guard:
    pinned = False
    check_window = None
    attachment_cmd = None

    def _command(self, name, *args):
        if self.check_window is not None and name != "LOGOUT":
            self.check_window()
        attachment = (
            self.attachment_cmd is not None
            and self.pinned
            and (name, args) == self.attachment_cmd
        )
        if self.literal is not None or not (
            attachment or permitted(name, args, self.pinned)
        ):
            raise PermissionError("Blocked by IMAP allowlist")
        return super()._command(name, *args)

    def read(self, size):
        if (
            not 0
            <= size
            <= (attachments.MAX_WIRE if self.attachment_cmd else MAX_LITERAL)
        ):
            raise ValueError("Oversized literal")
        return super().read(size)

    # imaplib normally retains a ring buffer of commands including LOGIN.
    def _log(self, *args, **kwargs):
        pass


class StartTLS(Guard, imaplib.IMAP4):
    pass


class TLS(Guard, imaplib.IMAP4_SSL):
    pass


def ok(response):
    status, data = response
    if status != "OK":
        raise RuntimeError("IMAP failed")
    return data


def number(raw):
    s = raw.decode("ascii")
    if not UID.fullmatch(s) or int(s) > 4294967295:
        raise ValueError("Invalid IMAP identifier")
    return int(s)


@dataclass(frozen=True)
class Reference:
    validity: int
    uid: int
    fingerprint: str
    expires: float
    label: str


def fetch_literal(client, uid, section, limit):
    cmd = f"(UID BODY.PEEK[{section}]<0.{limit}>)"
    parts = ok(client.uid("FETCH", str(uid), cmd))
    if len(parts) != 2 or not isinstance(parts[0], tuple):
        raise ValueError("Ambiguous IMAP body")
    (head, data), tail = parts
    # Servers can emit UID before or after a literal.
    line = head + tail
    body = (
        rb"BODY\["
        + re.escape(section.encode())
        + rb"\](?:<0>)? \{"
        + str(len(data)).encode()
        + rb"\}"
    )
    field = rb"UID " + str(uid).encode()
    pattern = rb"\d+ \((?:" + field + b" " + body + b"|" + body + b" " + field + rb")\)"
    if not re.fullmatch(pattern, line, re.I) or len(data) > limit:
        raise ValueError("Unexpected IMAP response")
    return data


def header(client, uid):
    data = fetch_literal(client, uid, HEADERS, 8192)
    if len(data) >= 8192:
        raise ValueError("Header too long")
    msg = BytesHeaderParser(policy=policy.default).parsebytes(data)
    result = {k: clean(str(msg.get(k, "")), 240) for k in ("from", "subject", "date")}
    return result, sha(data)


class Bridge:
    unread_only = False
    check_access = None

    def __init__(self, config, cert, password):
        if sha(ssl.PEM_cert_to_DER_cert(cert)) != config.cert_sha256:
            raise ValueError("Changed certificate")
        if not re.fullmatch(r"[ -~]{1,512}", password):
            raise ValueError("Invalid Bridge secret")
        self.config, self.cert, self.password = config, cert, password

    @contextmanager
    def connect(self, check=None):
        imaplib.Debug = 0
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        # Bridge uses a self-signed local certificate. We trust only the
        # exported certificate and check the exact leaf before LOGIN.
        ctx.check_hostname = False
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_verify_locations(cadata=self.cert)
        ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        addr = ("127.0.0.1", self.config.port)
        c = None
        try:
            if check:
                check()
            if self.config.tls == "starttls":
                c = StartTLS(*addr, timeout=8)
                c.starttls(ctx)
            else:
                c = TLS(*addr, ssl_context=ctx, timeout=8)
            if not hmac.compare_digest(
                sha(c.sock.getpeercert(binary_form=True)), self.config.cert_sha256
            ):
                raise PermissionError("Certificate pin mismatch")
            c.check_window = self.check_access or check
            c.pinned = True
            ok(c.login(c._quote(self.config.username), self.password))
            ok(c.select("INBOX", readonly=True))
            if (
                "READ-ONLY" not in c.untagged_responses
                or "READ-WRITE" in c.untagged_responses
            ):
                raise PermissionError("Bridge did not confirm read-only access")
            values = c.response("UIDVALIDITY")[1]
            if len(values) != 1:
                raise ValueError("Missing or duplicate UIDVALIDITY")
            yield c, number(values[0])
        finally:
            if c is not None:
                try:
                    c.logout()
                except Exception:
                    try:
                        c.shutdown()
                    except Exception:
                        pass

    def search(self, spec, ttl):
        start = date.fromisoformat(spec["since"]) if spec["since"] else date.today()
        query = f"SINCE {start.day:02d}-{MONTHS[start.month - 1]}-{start.year}"
        if spec["unread_only"]:
            query = query + " UNSEEN" if spec["since"] else "UNSEEN"
        for key, op in (("sender", "FROM"), ("subject", "SUBJECT")):
            if spec[key]:
                query += f' {op} "{spec[key]}"'
        matches = []
        with self.connect() as (c, validity):
            result = ok(c.uid("SEARCH", query))
            if len(result) != 1 or len(result[0]) > 300000:
                raise ValueError("Search too broad")
            ids = sorted({number(v) for v in result[0].split()}, reverse=True)
            ids = ids[spec.get("offset", 0) :]
            for uid in ids[: spec["limit"]]:
                item, fingerprint = header(c, uid)
                if spec["unread_only"]:
                    item["unread"] = True
                ref = Reference(
                    validity,
                    uid,
                    fingerprint,
                    time.monotonic() + ttl,
                    f"{item['date']} | {item['from']} | {item['subject']}",
                )
                matches.append((item, ref))
        return matches, len(ids) > len(matches)

    def require_unread(self, c, uid):
        if self.unread_only:
            matches = ok(c.uid("SEARCH", "UNSEEN"))
            if (
                len(matches) != 1
                or len(matches[0]) > 300000
                or str(uid).encode() not in matches[0].split()
            ):
                raise PermissionError("Message is no longer unread")

    def read_message(self, spec, ref, include_files=False):
        with self.connect() as (c, validity):
            if validity != ref.validity or time.monotonic() >= ref.expires:
                raise PermissionError("Expired or stale reference")
            self.require_unread(c, ref.uid)
            item, check = header(c, ref.uid)
            if check != ref.fingerprint:
                raise PermissionError("Message changed")
            response = ok(c.uid("FETCH", str(ref.uid), "(UID BODYSTRUCTURE)"))
            if len(response) != 1 or not isinstance(response[0], bytes):
                raise ValueError("Unsupported MIME structure")
            node = structure(response[0], ref.uid)
            if include_files:
                item["attachments"] = attachments.listing(node)
            part = main_part(node)
            if part is None and include_files:
                return {**item, "body_unavailable": True}
            if part is None:
                raise ValueError("No supported main body")
            data = fetch_literal(c, ref.uid, part["section"], MAX_LITERAL)
            return {**item, **decode_part(part, data, spec["max_chars"])}

    def read_attachment(self, ref, index, offset):
        with self.connect() as (c, validity):
            if validity != ref.validity or time.monotonic() >= ref.expires:
                raise PermissionError("Stale reference")
            self.require_unread(c, ref.uid)
            _, fingerprint = header(c, ref.uid)
            if fingerprint != ref.fingerprint:
                raise PermissionError("Message changed")
            response = ok(c.uid("FETCH", str(ref.uid), "(UID BODYSTRUCTURE)"))
            if len(response) != 1 or not isinstance(response[0], bytes):
                raise ValueError("Unsupported structure")
            files = list(attachments.parts(structure(response[0], ref.uid)))
            if not 1 <= index <= len(files):
                raise ValueError("Missing attachment")
            part = files[index - 1]
            section = part["section"]
            if (
                not re.fullmatch(r"[1-9]\d*(?:\.[1-9]\d*)*", section)
                or part["size"] > attachments.MAX_WIRE
            ):
                raise ValueError("Unsupported attachment")
            cmd = f"(UID BODY.PEEK[{section}]<0.{attachments.MAX_WIRE}>)"
            c.attachment_cmd = ("UID", ("FETCH", str(ref.uid), cmd))
            try:
                data = fetch_literal(c, ref.uid, section, attachments.MAX_WIRE)
            finally:
                c.attachment_cmd = None
        return attachments.preview(part, data, offset)

    def briefing(self, since, cursor, policy, check, register=None):
        """Use one pinned read-only session. Never export IMAP identifiers."""
        query = f"SINCE {since.day:02d}-{MONTHS[since.month - 1]}-{since.year}"
        last = cursor["last"] if cursor else 0
        messages = []
        with self.connect(check) as (c, validity):
            if cursor and cursor["validity"] != validity:
                raise PermissionError("Mailbox identity changed")
            result = ok(c.uid("SEARCH", query))
            if (
                len(result) != 1
                or not isinstance(result[0], bytes)
                or len(result[0]) > 300000
            ):
                raise ValueError("Invalid search")
            ids = sorted(
                uid for uid in {number(v) for v in result[0].split()} if uid > last
            )
            for uid in ids[: policy.max_results]:
                item, fingerprint = header(c, uid)
                response = ok(c.uid("FETCH", str(uid), "(UID BODYSTRUCTURE)"))
                if len(response) != 1 or not isinstance(response[0], bytes):
                    raise ValueError("Invalid structure")
                node = structure(response[0], uid)
                if register is not None:
                    item["attachments"] = (
                        attachments.listing(node) if policy.attachments else []
                    )
                    item["handle"] = register(
                        Reference(
                            validity,
                            uid,
                            fingerprint,
                            time.monotonic() + policy.handle_ttl_seconds,
                            f"{item['date']} | {item['from']} | {item['subject']}",
                        )
                    )
                part = main_part(node)
                if part is None:
                    item["body_unavailable"] = True
                else:
                    data = fetch_literal(c, uid, part["section"], MAX_LITERAL)
                    item.update(decode_part(part, data, policy.max_body_chars))
                messages.append(item)
                last = uid
        check()
        return {"messages": messages, "more": len(ids) > len(messages)}, validity, last
