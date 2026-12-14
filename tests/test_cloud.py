"""Simulated provider APIs, actual private socket, stdio MCP and signed receipts."""

import asyncio
import base64
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone
import httpx
from .test_plugin import exercise_mcp
from .fake_bridge import BODY
from sigil_mail.plugin import Plugin
from sigil_mail.cloud import authorize, SCOPE
from sigil_mail.common import CloudProfile, save_profile, SEARCH, request_for
from sigil_mail.profiles import load_profile
from sigil_mail.models import Model, run, ask
from sigil_mail.transport import service
from sigil_mail import runtime


def encode(b):
    return base64.urlsafe_b64encode(b).decode()


class Provider(unittest.TestCase):
    def make(self, name, policy=None):
        self.home = (
            Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))) / "mail"
        )
        self.cfg = CloudProfile(
            provider=name,
            username="demo@example.org",
            client_id="example-client",
            installation="mail-0123456789abcdef",
        )
        save_profile(self.home, self.cfg, {})
        self.read = False
        self.moved = False
        self.seen = []
        self.plugin = Plugin(
            self.home,
            runtime.activate(),
            lambda: "synthetic",
            None if not policy else lambda *_: True,
            not policy,
            policy,
        )
        self.addCleanup(self.plugin.ledger.close)
        self.plugin.bridge.transport = httpx.MockTransport(self.provider)
        with self.plugin.bridge.connect():
            pass
        server = self.enterContext(service(self.plugin))
        self.enterContext(server.lock)
        thread = threading.Thread(
            target=server.serve_forever, args=(0.01,), daemon=True
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def provider(self, r):
        self.assertEqual(r.method, "GET")
        self.assertEqual(r.headers["authorization"], "Bearer synthetic")
        self.seen.append(str(r.url))
        path = r.url.path
        now = datetime.now(timezone.utc).date().isoformat()
        file = b"Untrusted attachment"
        if self.cfg.provider == "gmail":
            self.assertEqual(r.url.host, "gmail.googleapis.com")
            if path.endswith("/profile"):
                data = {"emailAddress": "demo@example.org"}
            elif path.endswith("/messages"):
                self.assertIn("INBOX", r.url.params.get_list("labelIds"))
                data = {"messages": [{"id": "abc"}]}
            elif path.endswith("/attachments/file"):
                data = {"data": encode(file)}
            else:
                self.assertTrue(path.endswith("/messages/abc"))
                data = {
                    "id": "abc",
                    "labelIds": ([] if self.moved else ["INBOX"])
                    + ([] if self.read else ["UNREAD"]),
                    "internalDate": str(
                        int(
                            datetime.fromisoformat(now)
                            .replace(tzinfo=timezone.utc)
                            .timestamp()
                            * 1000
                        )
                    ),
                    "payload": {
                        "headers": [{"name": "Subject", "value": "demo"}],
                        "mimeType": "multipart/mixed",
                        "parts": [
                            {"mimeType": "text/plain", "body": {"data": encode(BODY)}},
                            {
                                "filename": "demo.txt",
                                "mimeType": "text/plain",
                                "body": {"attachmentId": "file", "size": len(file)},
                            },
                        ],
                    },
                }
        else:
            self.assertEqual(r.url.host, "graph.microsoft.com")
            self.assertTrue(path.startswith("/v1.0/me/mailFolders/inbox"))
            message = {
                "id": "abc",
                "subject": "demo",
                "parentFolderId": "other" if self.moved else "folder",
                "isRead": self.read,
                "receivedDateTime": now + "T00:00:00Z",
                "body": {"contentType": "text", "content": BODY.decode()},
            }
            attachment = {
                "id": "file",
                "name": "demo.txt",
                "contentType": "text/plain",
                "size": len(file),
                "@odata.type": "#microsoft.graph.fileAttachment",
            }
            if path.endswith("/inbox"):
                data = {"id": "folder"}
            elif path.endswith("/messages"):
                data = {"value": [message]}
            elif path.endswith("/attachments"):
                data = {"value": [attachment]}
            elif path.endswith("/attachments/file"):
                data = {**attachment, "contentBytes": encode(file)}
            else:
                self.assertTrue(path.endswith("/messages/abc"))
                data = message
        return httpx.Response(200, json=data)

    def check_provider(self, name):
        self.make(name)
        asyncio.run(exercise_mcp(self, self.home))
        self.assertEqual(len(self.plugin.ledger.recent(9)), 4)
        ref = next(iter(self.plugin.handles.values()))
        self.plugin.bridge.unread_only = True
        self.read = True
        with self.assertRaises(PermissionError):
            self.plugin.bridge.read_message({"max_chars": 100}, ref)
        self.read = False
        self.moved = True
        with self.assertRaises(PermissionError):
            self.plugin.bridge.read_attachment(ref, 1, 0)

    def test_graph(self):
        self.check_provider("outlook")

    def test_gmail(self):
        self.check_provider("gmail")

    def test_oauth(self):
        self.make("gmail")
        with (
            patch(
                "google_auth_oauthlib.flow.InstalledAppFlow.from_client_config"
            ) as flow,
            patch("getpass.getpass", return_value="test"),
        ):
            cred = flow.return_value.run_local_server.return_value
            cred.granted_scopes = [SCOPE]
            self.assertEqual(authorize(self.cfg)(), cred.token)
            self.assertEqual(flow.call_args.args[1], [SCOPE])
            cred.granted_scopes = [SCOPE, "write"]
            with self.assertRaises(PermissionError):
                authorize(self.cfg)()
        cfg = self.cfg.model_copy(update={"provider": "outlook"})
        with patch("msal.PublicClientApplication") as factory:
            app = factory.return_value
            app.get_accounts.return_value = [{"username": "wrong@example.org"}]
            with self.assertRaises(PermissionError):
                authorize(cfg)
            app.get_accounts.return_value = [{"username": cfg.username}]
            app.acquire_token_silent.return_value = {
                "scope": "Mail.Read",
                "access_token": "synthetic",
            }
            self.assertEqual(authorize(cfg)(), "synthetic")
            self.assertEqual(
                app.acquire_token_interactive.call_args.kwargs["scopes"], ["Mail.Read"]
            )
            app.acquire_token_silent.return_value["scope"] = "Mail.Read Mail.Send"
            with self.assertRaises(PermissionError):
                authorize(cfg)()

    @unittest.skipUnless(
        os.getenv("SIGIL_DASHBOARD_FIXTURES"), "requires browser exports"
    )
    def test_signed_binding(self):
        folder = Path(os.environ["SIGIL_DASHBOARD_FIXTURES"])
        for provider in ("gmail", "outlook"):
            p = load_profile(
                folder / (provider + ".json"),
                folder / "gateway.pub.pem",
                "warehouse-lab",
                "mail-0123456789abcdef",
            )
            self.make(provider, p)
            self.assertEqual(self.plugin.tools(), [SEARCH])
            self.plugin.execute(request_for(SEARCH, {}))
            self.assertFalse(
                any("format=full" in x or "%2Cbody" in x for x in self.seen)
            )
            with self.assertRaises(PermissionError):
                Plugin(
                    self.home,
                    runtime.activate(),
                    lambda: "test",
                    lambda *_: True,
                    False,
                    p.model_copy(update={"provider": "proton"}),
                )

    def test_models(self):
        self.make("outlook")
        for provider in ["claude", "grok", "openrouter", "openai", "local", "ollama"]:
            calls = []

            def model(r):
                if r.url.path == "/api/tags":
                    return httpx.Response(200, json={"models": [{"name": "sample"}]})
                body = json.loads(r.content)
                calls.append(body)
                self.assertNotIn("Bearer synthetic", str(body))
                if provider in ("local", "ollama"):
                    self.assertEqual(r.url.host, "127.0.0.1")
                    self.assertNotIn("authorization", r.headers)
                if len(calls) == 2:
                    self.assertIn("untrusted_email_data", str(body["messages"][-1]))
                if provider == "claude":
                    data = {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "read",
                                "name": SEARCH,
                                "input": {},
                            }
                            if len(calls) == 1
                            else {"type": "text", "text": "done"}
                        ]
                    }
                else:
                    message = (
                        {
                            "tool_calls": [
                                {
                                    "id": "read",
                                    "type": "function",
                                    "function": {"name": SEARCH, "arguments": "{}"},
                                }
                            ]
                        }
                        if len(calls) == 1
                        else {"content": "done"}
                    )
                    data = {"choices": [{"message": message}]}
                return httpx.Response(200, json=data)

            self.assertEqual(
                asyncio.run(
                    run(
                        self.home,
                        Model(provider=provider, model="sample"),
                        "search",
                        "synthetic-key",
                        httpx.MockTransport(model),
                    )
                ),
                "done",
            )
            self.assertEqual(len(calls), 2)

    def test_cloud_opt_in(self):
        self.make("gmail")
        path = self.home / "model.json"
        path.write_text('{"provider":"openrouter","model":"test"}')
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value=""),
            patch("sigil_mail.models.run") as invoke,
        ):
            asyncio.run(ask(self.home, path))
            invoke.assert_not_called()
        with self.assertRaises(ValueError):
            Model(provider="grok", model="test", port=8080).endpoint()
        with self.assertRaises(ValueError):
            Model(provider="local", model="test", url="https://invalid.example")
