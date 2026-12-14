"""Profile compatibility tests. To test real downloads, set SIGIL_DASHBOARD_FIXTURES."""

import base64
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from sigil_mail import runtime
from sigil_mail.common import (
    SEARCH,
    READ,
    FILE,
    BRIEF,
    TOOLS,
    canonical,
    initialize,
    request_for,
)
from sigil_mail.plugin import Plugin
from sigil_mail.profiles import load_profile, DOMAIN
from .fake_bridge import bridge


class Profiles(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.peer = self.enterContext(bridge(self.base))
        self.peer.uids = b"47"
        self.home = self.base / "profile"
        with patch(
            "sigil_mail.common.secrets.token_hex", return_value="0123456789abcdef"
        ):
            initialize(
                self.home,
                "demo@example.org",
                self.peer.server_address[1],
                "starttls",
                self.peer.pem,
            )
        self.mid = "mail-0123456789abcdef"
        self.gateway = "warehouse-lab"
        self.folder = self.base
        if os.getenv("SIGIL_DASHBOARD_FIXTURES"):
            self.folder = Path(os.environ["SIGIL_DASHBOARD_FIXTURES"])
            return
        key = Ed25519PrivateKey.generate()
        (self.folder / "gateway.pub.pem").write_bytes(
            key.public_key().public_bytes(
                Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
            )
        )
        now = int(time.time())
        for name in ("headers", "unread", "session"):
            basic = name == "headers"
            payload = dict(
                schema="sigil.proton-mail-profile/v1",
                installation=self.gateway,
                operator="duty-operator",
                mailbox_id=self.mid,
                mailbox="INBOX",
                preserve_unread=True,
                issued=now,
                expires=now + (1 if basic else 7) * 86400,
                lifetime="24h" if basic else "7d",
                access="headers" if basic else "attachments",
                review="each" if basic else "session",
                unread_only=name != "session",
            )
            sig = base64.b64encode(key.sign(DOMAIN + canonical(payload))).decode()
            (self.folder / (name + ".json")).write_text(
                json.dumps(dict(payload=payload, signature=sig))
            )

    def profile(self, name):
        return load_profile(
            self.folder / (name + ".json"),
            self.folder / "gateway.pub.pem",
            self.gateway,
            self.mid,
        )

    def plugin(self, name):
        p = self.profile(name)
        plugin = Plugin(
            self.home,
            runtime.activate(),
            "bridge-test-only",
            None if p.review == "session" else lambda op, scope: True,
            p.access == "attachments",
            p,
        )
        self.addCleanup(plugin.ledger.close)
        return plugin

    def test_header_policy(self):
        plugin = self.plugin("headers")
        self.assertEqual(plugin.tools(), [SEARCH])
        plugin.execute(request_for(SEARCH, {}))
        self.assertTrue(any("UNSEEN" in line for line in self.peer.lines))
        for op, extra in [
            (READ, dict(handle="0" * 64)),
            (FILE, dict(handle="0" * 64, attachment_index=1)),
            (BRIEF, {}),
        ]:
            with self.assertRaises(PermissionError):
                plugin.execute(request_for(op, extra))
        self.assertFalse(any("BODY.PEEK[1]" in line for line in self.peer.lines))

    def test_unread_stale(self):
        plugin = self.plugin("unread")
        self.assertEqual(set(plugin.tools()), {SEARCH, READ, FILE})
        item = plugin.execute(request_for(SEARCH, {}))["observation"]["matches"][0]
        self.peer.uids = b""
        with self.assertRaises(ValueError):
            plugin.execute(request_for(READ, dict(handle=item["handle"])))
        with self.assertRaises(ValueError):
            plugin.execute(
                request_for(FILE, dict(handle=item["handle"], attachment_index=1))
            )
        self.assertFalse(
            any(
                "BODY.PEEK[1]" in line or "BODY.PEEK[2]" in line
                for line in self.peer.lines
            )
        )

    def test_session_and_expiry(self):
        plugin = self.plugin("session")
        self.assertEqual(set(plugin.tools()), set(TOOLS))
        item = plugin.execute(request_for(BRIEF, {}))["observation"]["messages"][0]
        attachment = plugin.execute(
            request_for(FILE, dict(handle=item["handle"], attachment_index=1))
        )
        self.assertEqual(attachment["observation"]["text"], "Untrusted attachment")
        with patch("sigil_mail.profiles.time.time", return_value=plugin.policy.expires):
            with self.assertRaises(PermissionError):
                plugin.execute(request_for(SEARCH, {}))

    def test_substitution(self):
        profile = self.folder / "headers.json"
        key = self.folder / "gateway.pub.pem"
        with self.assertRaises(PermissionError):
            load_profile(profile, key, "different", self.mid)
        with self.assertRaises(PermissionError):
            load_profile(profile, key, self.gateway, "mail-ffffffffffffffff")
        forged = json.loads(profile.read_bytes())
        forged["payload"]["access"] = "attachments"
        bad = self.base / "bad.json"
        bad.write_text(json.dumps(forged))
        with self.assertRaises(InvalidSignature):
            load_profile(bad, key, self.gateway, self.mid)
