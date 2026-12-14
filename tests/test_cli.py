"""Exercise the actual operator and requester commands using a private mock INBOX."""

import asyncio
import json
import os
import pty
import select
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from sigil_mail import runtime
from sigil_mail.common import SEARCH, request_for
from sigil_mail.transport import exchange
from .fake_bridge import bridge


class Terminal(unittest.TestCase):
    def test_bad_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sigil"
            shutil.copytree(runtime.ROOT, root)
            (root / "sigil_operations" / "app.py").write_text(
                "raise RuntimeError('should never execute')"
            )
            with self.assertRaises(ValueError):
                runtime.activate(root)

    def test_operator(self):
        self.operator()

    @unittest.skipUnless(
        os.getenv("SIGIL_DASHBOARD_FIXTURES"), "requires live dashboard downloads"
    )
    def test_operator_with_dashboard(self):
        self.operator(Path(os.environ["SIGIL_DASHBOARD_FIXTURES"]))

    def operator(self, fixtures=None):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        peer = self.enterContext(bridge(root))
        peer.uids = b"47"
        home = root / "profile"
        cmd = ["sigil-mail", "--home", str(home)]
        subprocess.run(
            cmd
            + [
                "init",
                "--port",
                str(peer.server_address[1]),
                "--cert",
                str(root / "test.pem"),
            ],
            input=b"demo@example.org\n",
            check=True,
            capture_output=True,
        )
        options = ["--session-reads"]
        if fixtures:
            # Associate only the synthetic account with the browser fixture ID.
            local = json.loads((home / "profile.json").read_bytes())
            local["installation"] = "mail-0123456789abcdef"
            (home / "profile.json").write_text(json.dumps(local))
            options = [
                "--policy",
                str(fixtures / "session.json"),
                "--gateway-key",
                str(fixtures / "gateway.pub.pem"),
                "--gateway-id",
                "warehouse-lab",
            ]
        master, slave = pty.openpty()
        try:
            proc = subprocess.Popen(
                cmd + ["serve"] + options,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                start_new_session=True,
            )
            try:

                def wait_for(needle):
                    deadline = time.monotonic() + 15
                    output = b""
                    while time.monotonic() < deadline and proc.poll() is None:
                        if select.select([master], [], [], 0.1)[0]:
                            output += os.read(master, 4096)
                            if needle in output:
                                return
                    self.fail("Operator did not reach expected prompt")

                if fixtures:
                    wait_for(b"Type APPLY")
                    os.write(master, b"APPLY\n")
                wait_for(b"IMAP password")
                os.write(master, b"bridge-test-only\n")
                wait_for(b"Ready.")
                check = subprocess.check_output(cmd + ["check"])
                self.assertIn(b"mail_search_headers", check)
                if fixtures:
                    self.assertIn(b"attachment", check)
                else:
                    self.assertNotIn(b"attachment", check)
                self.assertFalse(any("UID " in x for x in peer.lines))
                if fixtures:
                    from .test_plugin import exercise_mcp

                    asyncio.run(exercise_mcp(self, home))
                result = exchange(
                    home, request_for(SEARCH, {"days": 0, "unread_only": True})
                )
                self.assertTrue(result["verified"])
                self.assertIn(b"succeeded", subprocess.check_output(cmd + ["history"]))
                receipt = json.loads(
                    subprocess.check_output(cmd + ["receipt", result["request_id"]])
                )
                self.assertEqual(receipt["payload"]["request_id"], result["request_id"])
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                proc.wait(timeout=10)
        finally:
            os.close(slave)
            os.close(master)
