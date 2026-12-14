"""Contract tests with the actual Sigil runtime, a real MCP client and a fake TLS mailbox."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from sigil_mail import runtime
from sigil_mail.common import (
    BRIEF,
    SEARCH,
    READ,
    FILE,
    TOOLS,
    PRINCIPAL,
    initialize,
    request_for,
    verify,
)
from sigil_mail.transport import service, exchange
from sigil_mail.plugin import Plugin
from sigil_mail.bridge import permitted
from .fake_bridge import BODY, bridge, make_cert


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend = runtime.activate()

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.peer = self.enterContext(bridge(self.root))
        self.peer.uids = b"47"
        self.home = self.root / "mail"
        initialize(
            self.home,
            "demo@example.org",
            self.peer.server_address[1],
            "starttls",
            self.peer.pem,
        )
        self.plugin = Plugin(self.home, self.backend, "bridge-test-only", None, True)
        self.addCleanup(self.plugin.ledger.close)

    def serve(self):
        server = self.enterContext(service(self.plugin))
        self.enterContext(server.lock)
        thread = threading.Thread(
            target=server.serve_forever, args=(0.01,), daemon=True
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def test_briefing_checkpoint(self):
        first = self.plugin.execute(request_for(BRIEF, {}))
        self.assertEqual(len(first["observation"]["messages"]), 1)
        second = Plugin(self.home, self.backend, "bridge-test-only", None, True)
        self.addCleanup(second.ledger.close)
        self.assertEqual(
            second.execute(request_for(BRIEF, {}))["observation"]["messages"], []
        )
        data = (self.home / "briefing.bin").read_bytes()
        self.assertNotIn(b"validity", data)
        (self.home / "briefing.bin").write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        from cryptography.exceptions import InvalidTag

        with self.assertRaises(InvalidTag):
            second.execute(request_for(BRIEF, {}))

    def test_denial_never_contacts_bridge(self):
        self.plugin.review = lambda op, scope: False
        req = request_for(SEARCH, {})
        with self.assertRaises(PermissionError):
            self.plugin.execute(req)
        self.assertEqual(
            self.plugin.ledger.get(PRINCIPAL, req.request_id)["state"], "denied"
        )
        self.assertFalse(self.peer.lines)

    def test_expired_review(self):
        def late(*args):
            mock.return_value += 61
            return True

        self.plugin.review = late
        with patch("sigil_operations.approvals.time", return_value=100) as mock:
            with self.assertRaises(ValueError):
                self.plugin.execute(request_for(SEARCH, {}))
        self.assertFalse(self.peer.lines)

    def test_generated_receipt_and_replay(self):
        self.plugin.review = lambda op, scope: True
        req = request_for(SEARCH, {"sender": "private filter"})
        response = self.plugin.execute(req)
        key = load_pem_public_key((self.home / "signing.pub.pem").read_bytes())
        self.assertTrue(
            verify(response, req, key, self.plugin.config.installation)["verified"]
        )
        with self.assertRaises(PermissionError):
            self.plugin.execute(req)
        self.assertEqual(self.peer.lines.count("EXAMINE INBOX"), 1)
        with self.assertRaises(ValueError):
            verify(
                response, request_for(SEARCH, {}), key, self.plugin.config.installation
            )
        response["observation"]["more"] = True
        with self.assertRaises(ValueError):
            verify(response, req, key, self.plugin.config.installation)
        cli = os.environ.get("SIGIL_CLIENT")
        if cli:
            subprocess.run(
                [
                    sys.executable,
                    cli,
                    "verify",
                    "--public-key",
                    str(self.home / "signing.pub.pem"),
                    "--expect-request-id",
                    req.request_id,
                ],
                input=json.dumps(response["receipt"]).encode(),
                check=True,
                stdout=subprocess.DEVNULL,
            )
        for path in self.home.glob("audit.sqlite3*"):
            for marker in (
                b"private filter",
                b"demo@example.org",
                b"bridge-test-only",
                b"Untrusted",
                BODY.strip(),
            ):
                self.assertNotIn(marker, path.read_bytes())

    def test_session_policy(self):
        self.plugin.allow_files = False
        self.serve()
        self.assertEqual(set(exchange(self.home)), {SEARCH, READ, BRIEF})
        with self.assertRaises(PermissionError):
            exchange(
                self.home, request_for(FILE, dict(handle="0" * 64, attachment_index=1))
            )
        self.assertFalse(self.peer.lines)

    def test_wrong_local_token(self):
        self.serve()
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(self.home / "reader.sock"))
            self.assertEqual(len(s.recv(32)), 32)
            s.sendall(b"x" * 32 + b"list\n")
            self.assertEqual(s.recv(4096), b"")
        self.assertFalse(self.peer.lines)

    def test_wrong_certificate(self):
        other = make_cert()[0]
        self.plugin.bridge.cert = other.decode()
        with self.assertRaises(ValueError):
            self.plugin.execute(request_for(SEARCH, {}))
        self.assertNotIn("LOGIN [redacted]", self.peer.lines)

    def test_read_write_refused(self):
        self.peer.mode = b"READ-WRITE"
        with self.assertRaises(ValueError):
            self.plugin.execute(request_for(SEARCH, {}))
        self.assertFalse(any("UID " in x for x in self.peer.lines))

    def test_stale_handle(self):
        first = self.plugin.execute(request_for(SEARCH, {}))
        handle = first["observation"]["matches"][0]["handle"]
        self.peer.validity += 1
        with self.assertRaises(ValueError):
            self.plugin.execute(request_for(READ, {"handle": handle}))
        self.assertFalse(any("BODY.PEEK[1]" in x for x in self.peer.lines))

    def test_reject_unsafe_commands(self):
        for command, args in [
            ("STORE", ()),
            ("EXPUNGE", ()),
            ("CLOSE", ()),
            ("SELECT", ("INBOX",)),
            ("UID", ("MOVE", "1", "Trash")),
            ("UID", ("STORE", "1", "+FLAGS")),
            ("UID", ("FETCH", "1", "(UID BODY[])")),
            ("EXAMINE", ("Sent",)),
            ("UID", ("SEARCH", "UNSEEN\r\nA UID STORE")),
        ]:
            self.assertFalse(permitted(command, args, True))
        for args in [
            {"days": 0},
            {"days": 8},
            {"limit": 11},
            {"folder": "Sent"},
            {"sender": "x\r\nSTORE"},
        ]:
            with self.assertRaises(ValueError):
                request_for(SEARCH, args)

    def test_mcp(self):
        self.serve()
        asyncio.run(exercise_mcp(self, self.home))
        self.assertTrue(any("UID SEARCH UNSEEN" in x for x in self.peer.lines))
        self.assertTrue(any("BODY.PEEK[2]" in x for x in self.peer.lines))
        self.assertFalse(self.peer.denied)
        self.assertEqual(self.peer.lines.count("EXAMINE INBOX"), 4)


async def exercise_mcp(self, home):
    cmd = StdioServerParameters(
        command=sys.executable,
        args=["-m", "sigil_mail.cli", "--home", str(home), "stdio"],
    )
    async with stdio_client(cmd) as (rx, tx), ClientSession(rx, tx) as mcp:
        await mcp.initialize()
        tools = (await mcp.list_tools()).tools
        self.assertEqual({t.name for t in tools}, set(TOOLS))
        self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
        for tool in ("proton_send", "proton_delete", "proton_mark_read"):
            self.assertTrue((await mcp.call_tool(tool, {})).isError)

        async def read(op, args):
            result = await mcp.call_tool(op, args)
            self.assertFalse(result.isError)
            self.assertTrue(result.structuredContent["verified"])
            return result.structuredContent["untrusted_email_data"]

        search = await read(SEARCH, dict(unread_only=True, days=0))
        handle = search["matches"][0]["handle"]
        item = await read(READ, dict(handle=handle))
        self.assertEqual(item["text"], BODY.decode().strip())
        self.assertEqual(item["attachments"][0]["index"], 1)
        file = await read(FILE, dict(handle=handle, attachment_index=1))
        self.assertEqual(file["text"], "Untrusted attachment")
        batch = await read(BRIEF, {})
        self.assertEqual(batch["messages"][0]["text"], item["text"])
