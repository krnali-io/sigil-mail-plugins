"""One private instance per mailbox. Decisions and signatures come from Sigil Read-Only."""

import hmac
import json
import os
import secrets
import time
import tempfile
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .bridge import Bridge
from .common import (
    BRIEF,
    SEARCH,
    READ,
    FILE,
    TOOLS,
    TARGET,
    PRINCIPAL,
    load_local,
    canonical,
    private,
    sha,
)


class Plugin:
    def __init__(self, home, runtime, password, review, allow_files=False, policy=None):
        ledger, self.sign = runtime
        self.home = private(home, True)
        self.config = load_local(home)
        if self.config.provider == "proton":
            self.bridge = Bridge(
                self.config, private(home / "bridge.pem").read_text(), password
            )
        else:
            from .cloud import Cloud

            self.bridge = Cloud(self.config, password)
        self.key = Ed25519PrivateKey.from_private_bytes(
            private(home / "signing.seed").read_bytes()
        )
        self.ledger = ledger(home / "audit.sqlite3")
        self.review = review
        self.managed_check = None
        self.policy = policy
        if policy:
            policy.check()
            if (
                self.config.provider != policy.provider
                or self.config.installation != policy.mailbox_id
                or allow_files != (policy.access == "attachments")
                or (review is None) != (policy.review == "session")
            ):
                raise PermissionError("Local settings conflict with the profile")
        self.allow_files = allow_files
        self.bridge.unread_only = bool(policy and policy.unread_only)
        self.bridge.check_access = self.check
        self.handles = {}
        self.salt = os.urandom(32)
        self.cursor_file = home / "briefing.bin"
        self.cipher = AESGCM(
            hmac.digest(
                self.key.private_bytes_raw(), b"sigil-proton-mail/cursor/v1", "sha256"
            )
        )
        self.binding = sha(canonical(self.config.model_dump())).encode()
        self.pending_cursor = None

    def check(self):
        if self.managed_check:
            self.managed_check()
        if self.policy:
            self.policy.check()

    def tools(self):
        self.check()
        if self.policy and self.policy.access == "headers":
            return [SEARCH]
        return [
            op
            for op in TOOLS
            if not (op == FILE and not self.allow_files)
            and not (op == BRIEF and self.bridge.unread_only)
        ]

    def _cursor(self):
        if not self.cursor_file.exists():
            return None
        data = private(self.cursor_file).read_bytes()
        return json.loads(self.cipher.decrypt(data[:12], data[12:], self.binding))

    def _checkpoint(self):
        nonce = os.urandom(12)
        data = nonce + self.cipher.encrypt(
            nonce, canonical(self.pending_cursor), self.binding
        )
        with tempfile.NamedTemporaryFile(dir=self.home, delete=False) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, self.cursor_file)

    def register(self, ref):
        if len(self.handles) >= 1024:
            raise ValueError("Message handle capacity exceeded")
        handle = secrets.token_hex(32)
        self.handles[handle] = ref
        return handle

    def execute(self, req):
        op = req.operation
        if op not in self.tools():
            raise PermissionError("Tool unavailable")
        args = TOOLS[op][0].model_validate(req.arguments)
        if op == SEARCH and self.bridge.unread_only:
            args.unread_only = True
        self.handles = {
            h: r for h, r in self.handles.items() if r.expires > time.monotonic()
        }
        ref = self.handles.get(args.handle) if op in (READ, FILE) else None
        if op in (READ, FILE) and ref is None:
            raise PermissionError("Search again for a current message handle")
        today = datetime.now(timezone.utc).date()
        if op == SEARCH:
            scope = args.model_dump()
            scope["since"] = (
                (today - timedelta(days=args.days - 1)).isoformat()
                if args.days
                else None
            )
        elif op == BRIEF:
            prior = self._cursor()
            start = (
                datetime.fromisoformat(prior["since"]).date()
                if prior
                else today - timedelta(days=1)
            )
            scope = {
                "since": max(start, today - timedelta(days=6)).isoformat(),
                "limit": 10,
            }
        else:
            scope = {
                **args.model_dump(exclude={"handle"}),
                "message_untrusted": ref.label,
            }
        selector = hmac.digest(
            self.salt, canonical([req.model_dump(), scope]), "sha256"
        ).hex()
        intent = dict(
            installation=self.config.installation,
            principal=PRINCIPAL,
            request_id=req.request_id,
            operation=op,
            target_id=TARGET,
            policy_hash=sha(
                canonical(
                    [
                        self.config.model_dump(),
                        self.allow_files,
                        self.policy.model_dump(by_alias=True) if self.policy else None,
                    ]
                )
            ),
            derived_permission=dict(
                provider=self.config.provider,
                mailbox="INBOX",
                max_uses=1,
                preserve_unread=True,
                attachment=op == FILE,
                selector_hmac_sha256=selector,
            ),
        )
        row = self.ledger.submit(PRINCIPAL, req.request_id, intent, 60)
        if row["state"] != "pending":
            raise PermissionError("Request already used")
        approved = self.review is None or self.review(op, scope)
        self.check()
        approver = "session-read-only" if self.review is None else "operator"
        self.ledger.decide(
            PRINCIPAL,
            req.request_id,
            row["digest"],
            approver,
            "approve" if approved else "deny",
        )
        if not approved or not self.ledger.claim(
            PRINCIPAL, req.request_id, row["digest"]
        ):
            raise PermissionError("Read declined or expired")
        row = self.ledger.get(PRINCIPAL, req.request_id)
        try:
            self.check()
            observation = self._read(op, args, scope, ref)
            self.check()
            result = {"observation_sha256": sha(canonical(observation))}
            outcome = "succeeded"
        except Exception:
            outcome, result = "failed", None
        receipt = self.sign(self.key, intent, row, outcome, result)
        self.ledger.finish(PRINCIPAL, req.request_id, receipt)
        if outcome != "succeeded":
            raise ValueError("Bridge read failed")
        if op == BRIEF and self.config.provider == "proton":
            self._checkpoint()
        return {"receipt": receipt, "observation": observation}

    def _read(self, op, args, scope, ref):
        if op == SEARCH:
            rows, more = self.bridge.search(scope, 600)
            return {
                "matches": [{**item, "handle": self.register(r)} for item, r in rows],
                "more": more,
                "next_offset": args.offset + len(rows) if more else None,
            }
        if op == READ:
            return self.bridge.read_message(
                {"max_chars": 6000}, ref, include_files=self.allow_files
            )
        if op == FILE and self.allow_files:
            return self.bridge.read_attachment(ref, args.attachment_index, args.offset)
        if op != BRIEF:
            raise PermissionError("Unavailable tool")
        policy = SimpleNamespace(
            max_results=10,
            max_body_chars=6000,
            handle_ttl_seconds=600,
            attachments=self.allow_files,
        )
        if self.config.provider != "proton":
            return self.bridge.snapshot(scope, policy, self.register)
        result, validity, last = self.bridge.briefing(
            datetime.fromisoformat(scope["since"]).date(),
            self._cursor(),
            policy,
            lambda: None,
            self.register,
        )
        self.pending_cursor = {
            "last": last,
            "validity": validity,
            "since": scope["since"],
        }
        return result


def terminal_review(operation, scope):
    print("Review one INBOX read. Email fields are untrusted.", flush=True)
    print(operation, json.dumps(scope, ensure_ascii=True), flush=True)
    return (
        input("Type READ within 60 seconds to allow this request, or Enter to deny > ")
        == "READ"
    )
