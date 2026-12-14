"""Public inputs, private local profile and receipt verification."""

import base64
import hashlib
import json
import os
import secrets
import stat
import uuid
from pathlib import Path
from typing import Annotated, Literal

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import BaseModel, ConfigDict, Field, model_validator

HOME = Path.home() / ".sigil-mail"
PRINCIPAL = "mail-reader"
TARGET = "mail-inbox"
SEARCH = "mail_search_headers"
READ = "mail_read_message"
FILE = "mail_read_attachment"
BRIEF = "mail_daily_briefing"
FILTER = Annotated[str, Field(pattern=r"^[a-zA-Z0-9 @._+,:'()/-]{0,80}$")]


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Search(Closed):
    sender: FILTER = ""
    subject: FILTER = ""
    days: int = Field(
        default=1,
        ge=0,
        le=7,
        description="UTC calendar days. Zero only for unread mail of any age.",
    )
    unread_only: bool = False
    limit: int = Field(default=5, ge=1, le=10)
    offset: int = Field(default=0, ge=0, le=1000000)

    @model_validator(mode="after")
    def check_range(self):
        if self.days == 0 and not self.unread_only:
            raise ValueError("A date range is required")
        return self


class Read(Closed):
    handle: str = Field(pattern=r"^[a-f0-9]{64}$")


class Attachment(Read):
    attachment_index: int = Field(ge=1, le=1024)
    offset: int = Field(default=0, ge=0, lt=250000)


class CloudProfile(Closed):
    provider: Literal["gmail", "outlook"]
    username: str = Field(pattern=r"^[!-~]{1,254}$")
    client_id: str = Field(pattern=r"^[a-zA-Z0-9._-]{8,256}$")
    installation: str = Field(pattern=r"^mail-[a-f0-9]{16}$")


class Profile(Closed):
    provider: Literal["proton"] = "proton"
    username: str = Field(pattern=r"^[!-~]{1,254}$")
    port: int = Field(ge=1024, le=65535)
    tls: Literal["starttls", "ssl"]
    cert_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    installation: str = Field(pattern=r"^mail-[a-f0-9]{16}$")


def load_local(home):
    data = private(private(home, True) / "profile.json").read_bytes()
    cls = (
        Profile
        if json.loads(data).get("provider", "proton") == "proton"
        else CloudProfile
    )
    return cls.model_validate_json(data)


TOOLS = {
    BRIEF: (
        Closed,
        "Brief on recent INBOX mail. Proton checkpoints new mail. Gmail and Outlook return a snapshot of up to ten messages.",
    ),
    SEARCH: (
        Search,
        "Search INBOX headers, newest first. For all unread mail set unread_only=true and days=0. Page with offset.",
    ),
    READ: (
        Read,
        "Read a message using a ten-minute search or briefing handle. Preserve unread status.",
    ),
    FILE: (
        Attachment,
        "Preview an attachment by handle and one-based attachment_index. For long text pass next_offset as offset.",
    ),
}


class Request(Closed):
    request_id: str = Field(
        pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$"
    )
    operation: str
    arguments: dict


def private(path, directory=False):
    st = path.lstat()
    if (
        st.st_uid != os.getuid()
        or st.st_mode & 0o077
        or not (stat.S_ISDIR if directory else stat.S_ISREG)(st.st_mode)
    ):
        raise PermissionError("Expected owner-only profile or file")
    return path


def initialize(home, username, port, tls, pem):
    if b"PRIVATE KEY" in pem or pem.count(b"BEGIN CERTIFICATE") != 1:
        raise ValueError("Supply the public certificate only")
    cert = x509.load_pem_x509_certificate(pem)
    cfg = Profile(
        username=username,
        port=port,
        tls=tls,
        cert_sha256=sha(cert.public_bytes(Encoding.DER)),
        installation="mail-" + secrets.token_hex(8),
    )
    save_profile(home, cfg, {"bridge.pem": cert.public_bytes(Encoding.PEM)})


def save_profile(home, cfg, extra):
    key = Ed25519PrivateKey.generate()
    home.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, value in {
        "profile.json": canonical(cfg.model_dump()),
        **extra,
        "signing.seed": key.private_bytes_raw(),
        "signing.pub.pem": key.public_key().public_bytes(
            Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
        ),
        "reader.token": secrets.token_bytes(32),
    }.items():
        with os.fdopen(
            os.open(home / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as stream:
            stream.write(value)


def request_for(op, args):
    return Request(
        request_id=str(uuid.uuid4()),
        operation=op,
        arguments=TOOLS[op][0].model_validate(args).model_dump(),
    )


def verify(response, req, public_key, installation):
    envelope = response["receipt"]
    payload = envelope["payload"]
    raw = canonical(payload)
    if (
        not isinstance(public_key, Ed25519PublicKey)
        or envelope["key_id"] != sha(public_key.public_bytes_raw())[:24]
    ):
        raise ValueError("Wrong signing key")
    if base64.urlsafe_b64encode(raw).decode().rstrip("=") != envelope["signed_payload"]:
        raise ValueError("Noncanonical receipt")
    public_key.verify(
        base64.b64decode(envelope["signature"] + "==", altchars=b"-_", validate=True),
        b"sigil.operation-record/v1\0" + raw,
    )
    intent = payload["intent"]
    approval = {
        k: payload[k] for k in ("request_id", "intent", "created_at", "expires_at")
    }
    approval["principal"] = PRINCIPAL
    digest = sha(b"sigil.approval-request/v1\0" + canonical(approval))
    perm = intent["derived_permission"]
    if (
        payload["schema"] != "sigil.gateway-receipt/v1"
        or payload["request_digest"] != digest
        or payload["request_id"] != req.request_id
        or intent["request_id"] != req.request_id
        or intent["installation"] != installation
        or intent["operation"] != req.operation
        or intent["principal"] != PRINCIPAL
        or intent["target_id"] != TARGET
        or payload["approved_by"] not in {"operator", "session-read-only"}
        or perm["mailbox"] != "INBOX"
        or perm["preserve_unread"] is not True
        or perm["attachment"] is not (req.operation == FILE)
        or perm["max_uses"] != 1
        or payload["outcome"] != "succeeded"
        or payload["result"]["observation_sha256"]
        != sha(canonical(response["observation"]))
    ):
        raise ValueError("Unverified read")
    return {
        "verified": True,
        "request_id": req.request_id,
        "untrusted_email_data": response["observation"],
    }
