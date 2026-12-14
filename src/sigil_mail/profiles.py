"""Verify an operator-exported profile with an independently pinned gateway key."""

import base64
import json
import time
from typing import Literal
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydantic import Field
from .common import Closed, canonical

DOMAIN = b"sigil.proton-mail-profile/v1\0"


class MailProfile(Closed):
    version: Literal["sigil.proton-mail-profile/v1", "sigil.mail-profile/v1"] = Field(
        alias="schema"
    )
    provider: Literal["proton", "gmail", "outlook"] = "proton"
    installation: str = Field(pattern=r"^[a-z][-a-z0-9]{0,62}$")
    operator: str = Field(pattern=r"^[a-z][-a-z0-9]{0,62}$")
    mailbox_id: str = Field(pattern=r"^mail-[a-f0-9]{16}$")
    mailbox: Literal["INBOX"]
    preserve_unread: Literal[True]
    issued: int
    expires: int
    lifetime: Literal["24h", "7d", "30d"]
    access: Literal["headers", "messages", "attachments"]
    review: Literal["each", "session"]
    unread_only: bool

    def check(self):
        if not self.issued <= time.time() < self.expires:
            raise PermissionError("Profile is outside its validity period")
        if (
            self.expires - self.issued
            != {"24h": 1, "7d": 7, "30d": 30}[self.lifetime] * 86400
        ):
            raise PermissionError("Invalid profile lifetime")


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate key")
    return dict(pairs)


def load_profile(path, public_key, gateway_id, mailbox_id):
    if path.stat().st_size > 4096:
        raise ValueError("Unexpected profile size")
    document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if set(document) != {"payload", "signature"}:
        raise ValueError("Invalid envelope")
    payload = document["payload"]
    key = load_pem_public_key(public_key.read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("Expected an Ed25519 public key")
    legacy = payload.get("schema") == "sigil.proton-mail-profile/v1"
    if legacy == ("provider" in payload):
        raise PermissionError("Invalid provider binding")
    key.verify(
        base64.b64decode(document["signature"], validate=True),
        (DOMAIN if legacy else b"sigil.mail-profile/v1\0") + canonical(payload),
    )
    profile = MailProfile.model_validate(payload)
    if (
        canonical(profile.model_dump(by_alias=True, exclude_unset=True))
        != canonical(payload)
        or profile.installation != gateway_id
        or profile.mailbox_id != mailbox_id
    ):
        raise PermissionError("Mismatched gateway or mailbox")
    profile.check()
    return profile
