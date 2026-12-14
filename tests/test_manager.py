import os
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from .fake_bridge import bridge
from sigil_mail import runtime
from sigil_mail.manager import Manager, authorize_session
from sigil_mail.common import initialize, load_local, request_for, SEARCH
from sigil_mail.plugin import Plugin


class Managed(unittest.TestCase):
    @unittest.skipUnless(
        os.getenv("SIGIL_DASHBOARD_FIXTURES"), "requires browser exports"
    )
    def test_running_session_disabled(self):
        fixtures = Path(os.environ["SIGIL_DASHBOARD_FIXTURES"])
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        peer = self.enterContext(bridge(root))
        peer.uids = b"47"
        home = root / "mail"
        with patch(
            "sigil_mail.common.secrets.token_hex", return_value="0123456789abcdef"
        ):
            initialize(
                home, "demo@example.org", peer.server_address[1], "starttls", peer.pem
            )
        folder = root / "control"
        manager = Manager(folder, [home], "warehouse-lab", fixtures / "gateway.pub.pem")
        profile = json.loads((fixtures / "session.json").read_bytes())
        cfg = load_local(home)
        self.assertFalse(manager.apply({"action": "list"})["enabled"])
        with self.assertRaises(PermissionError):
            authorize_session(folder, cfg)
        manager.apply({"action": "enable"})
        manager.apply({"action": "profile", "profile": profile})
        policy, check = authorize_session(folder, cfg)
        plugin = Plugin(
            home, runtime.activate(), "bridge-test-only", None, True, policy
        )
        self.addCleanup(plugin.ledger.close)
        plugin.managed_check = check
        plugin.execute(request_for(SEARCH, {}))
        count = len(peer.lines)
        for action in ["disable", "enable"]:
            manager.apply({"action": action})
            with self.assertRaises(PermissionError):
                plugin.execute(request_for(SEARCH, {}))
            self.assertEqual(len(peer.lines), count)
        plugin.policy, plugin.managed_check = authorize_session(folder, cfg)
        plugin.execute(request_for(SEARCH, {}))
        self.assertGreater(len(peer.lines), count)
        manager.apply(
            {
                "action": "profile",
                "profile": json.loads((fixtures / "headers.json").read_bytes()),
            }
        )
        with self.assertRaises(PermissionError):
            plugin.tools()
