"""Operator CLI. No Bridge secrets in arguments or environment variables."""

import argparse
import asyncio
import getpass
import json
import logging
import secrets
import os
import sys
import warnings
from pathlib import Path

from . import runtime
from .common import (
    HOME,
    PRINCIPAL,
    CloudProfile,
    load_local,
    initialize,
    private,
    save_profile,
)
from .plugin import Plugin, terminal_review
from .profiles import load_profile
from .transport import exchange, service, stdio


def main():
    os.umask(0o077)
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    warnings.simplefilter("error", getpass.GetPassWarning)
    parser = argparse.ArgumentParser(prog="sigil-mail", description=__doc__)
    parser.add_argument(
        "--home", type=Path, default=HOME, help="Private directory for this mailbox"
    )
    actions = parser.add_subparsers(dest="action", required=True)
    install = actions.add_parser(
        "install-runtime",
        help="Fetch the pinned Sigil Read-Only Python runtime using crane",
    )
    install.add_argument(
        "--sigil-kit",
        type=Path,
        help="Verify the pinned runtime matches the image.ref in an existing Sigil release kit",
    )
    init = actions.add_parser("init", help="Create a new private mail profile")
    init.add_argument(
        "--provider", choices=["proton", "gmail", "outlook"], default="proton"
    )
    init.add_argument("--client-id", help="OAuth desktop application ID")
    init.add_argument(
        "--cert",
        type=Path,
        help="Bridge public certificate in PEM format",
    )
    init.add_argument("--port", default=1143, type=int)
    init.add_argument("--tls", choices=["starttls", "ssl"], default="starttls")
    serve = actions.add_parser(
        "serve", help="Run the Sigil mail plugin in an operator terminal"
    )
    serve.add_argument(
        "--session-reads",
        action="store_true",
        help="Approve INBOX reads until this process exits",
    )
    serve.add_argument(
        "--attachments",
        action="store_true",
        help="Offer attachment previews for this session",
    )
    serve.add_argument(
        "--policy",
        type=Path,
        help="Signed profile downloaded from the Sigil operator dashboard",
    )
    serve.add_argument(
        "--gateway-key",
        type=Path,
        help="Gateway signing.pub.pem from the independent installer",
    )
    serve.add_argument("--gateway-id", help="Expected Sigil installation ID")
    actions.add_parser(
        "profile-id",
        help="Show the local mailbox profile ID for the operator dashboard",
    )
    actions.add_parser("stdio", help="Start the requester from a local MCP client")
    actions.add_parser("check", help="List allowed tools without reading mail")
    actions.add_parser(
        "history", help="Show recent read decisions without mail content"
    )
    actions.add_parser(
        "receipt", help="Export a signed receipt to stdout"
    ).add_argument("request_id")
    ask = actions.add_parser(
        "ask", help="Use a shared model configuration with this mailbox"
    )
    from .manager import ROOT

    ask.add_argument("--config", type=Path, default=ROOT / "model.json")
    serve.add_argument("--managed", type=Path, nargs="?", const=ROOT)
    ui = actions.add_parser(
        "dashboard", help="Start the Sigil dashboard on this computer"
    )
    ui.add_argument("--directory", type=Path, default=ROOT)
    ui.add_argument("--account", type=Path, action="append", required=True)
    manager = actions.add_parser(
        "manage", help="Enable local dashboard management via a private socket"
    )
    manager.add_argument("--directory", type=Path, default=ROOT)
    manager.add_argument("--account", type=Path, action="append", default=[])
    manager.add_argument("--gateway-key", type=Path, required=True)
    manager.add_argument("--gateway-id", required=True)
    from .keys import PROVIDERS, manage

    for name in ("connect", "status", "disconnect"):
        command = actions.add_parser(
            name, help="Manage a shared model provider key in the system keychain"
        )
        command.add_argument("--provider", choices=sorted(PROVIDERS), required=True)
    args = parser.parse_args()
    home = args.home.expanduser().absolute()
    try:
        if args.action in {"connect", "status", "disconnect"}:
            manage(args.action, args.provider)
            return
        if args.action == "dashboard":
            runtime.activate()
            from .dashboard import serve as start_dashboard

            start_dashboard(args.directory, args.account)
            return
        if args.action == "manage":
            from .manager import manage as start_manager

            start_manager(
                args.directory, args.account, args.gateway_id, args.gateway_key
            )
            return
        if args.action == "install-runtime":
            if args.sigil_kit:
                pin = (args.sigil_kit / "image.ref").read_text().strip()
                if pin != runtime.IMAGE:
                    parser.exit(
                        1,
                        "Unsupported Sigil image. This preview requires the official 0.3.0 image.ref.\n",
                    )
            if not runtime.ROOT.exists():
                runtime.install()
            runtime.activate()
            print("Sigil Read-Only", runtime.RELEASE, "runtime ready")
        elif args.action == "stdio":
            asyncio.run(stdio(home))
        elif args.action == "check":
            print("Available read tools", ", ".join(exchange(home)))
        elif args.action == "ask":
            from .models import ask

            asyncio.run(ask(home, args.config))
        elif args.action == "profile-id":
            print(load_local(home).installation)
        elif args.action == "init":
            runtime.activate()
            if args.provider == "proton":
                if not args.cert or args.client_id:
                    parser.error("Proton needs --cert only")
                initialize(
                    home,
                    input("Bridge IMAP username > ").strip(),
                    args.port,
                    args.tls,
                    args.cert.read_bytes(),
                )
            else:
                if not args.client_id or args.cert:
                    parser.error("Gmail and Outlook need --client-id only")
                username = input("Account sign-in email > ").strip().lower()
                if "@" not in username:
                    parser.error("Enter the account address")
                cfg = CloudProfile(
                    provider=args.provider,
                    username=username,
                    client_id=args.client_id,
                    installation="mail-" + secrets.token_hex(8),
                )
                save_profile(home, cfg, {})
            print("Created private mail profile", home)
            print("Mail profile ID", load_local(home).installation)
        elif args.action == "serve":
            backend = runtime.activate()
            private(home, True)
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise RuntimeError("Use a private terminal")
            local = load_local(home)
            policy = None
            check = None
            if args.managed:
                if any(
                    (
                        args.policy,
                        args.gateway_key,
                        args.gateway_id,
                        args.attachments,
                        args.session_reads,
                    )
                ):
                    parser.error("Use --managed without local overrides")
                from .manager import authorize_session

                policy, check = authorize_session(args.managed, local)
                args.session_reads = policy.review == "session"
                args.attachments = policy.access == "attachments"
                print("Verified managed profile", policy.model_dump_json(by_alias=True))
            elif any((args.policy, args.gateway_key, args.gateway_id)):
                if (
                    not all((args.policy, args.gateway_key, args.gateway_id))
                    or args.session_reads
                    or args.attachments
                ):
                    parser.error(
                        "Use --policy, --gateway-key and --gateway-id together without local access flags"
                    )

                policy = load_profile(
                    args.policy, args.gateway_key, args.gateway_id, local.installation
                )
                if policy.provider != local.provider:
                    raise PermissionError("Wrong mailbox provider")
                print("Verified signed profile", policy.model_dump_json(by_alias=True))
                if (
                    input("Type APPLY to use these settings for this session > ")
                    != "APPLY"
                ):
                    parser.exit(1, "Cancelled.\n")
                args.session_reads = policy.review == "session"
                args.attachments = policy.access == "attachments"
            if local.provider == "proton":
                password = getpass.getpass("Bridge-generated IMAP password > ")
            else:
                from .cloud import authorize

                password = authorize(local)
            plugin = Plugin(
                home,
                backend,
                password,
                None if args.session_reads else terminal_review,
                args.attachments,
                policy,
            )
            plugin.managed_check = check
            try:
                plugin.check()
                with plugin.bridge.connect():
                    print("Read-only INBOX connection verified")
                with service(plugin) as server, server.lock:
                    print(
                        "Session approvals enabled"
                        if args.session_reads
                        else "Review each read here"
                    )
                    print("Attachment previews", "on" if args.attachments else "off")
                    print("Ready. Press Ctrl-C to stop.")
                    server.serve_forever()
            finally:
                plugin.ledger.close()
        else:
            ledger, _ = runtime.activate()
            db = ledger(private(home / "audit.sqlite3"))
            try:
                if args.action == "receipt":
                    receipt = db.get(PRINCIPAL, args.request_id)["receipt"]
                    if not receipt:
                        raise ValueError("No signed receipt")
                    print(json.dumps(receipt))
                else:
                    for row in db.recent(50):
                        outcome = (
                            (row.get("receipt") or {})
                            .get("payload", {})
                            .get("outcome", row["state"])
                        )
                        print(
                            row["created_at"],
                            row["request_id"],
                            row["intent"]["operation"],
                            outcome,
                        )
            finally:
                db.close()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit(130) from None
    except Exception as exc:
        if isinstance(exc, FileNotFoundError) and not runtime.ROOT.exists():
            parser.exit(
                1, "Install Sigil Read-Only with sigil-mail install-runtime first.\n"
            )
        hints = {
            "connect": "Check your provider key, permission to list models and unlocked system keychain.",
            "ask": "Check the model ID, key, read permission and running mail service.",
            "install-runtime": "Check crane, the published image and your runtime directory.",
            "init": "Use a fresh profile and check provider settings.",
            "serve": "Check the mailbox, OAuth consent or Bridge connection, policy and terminal.",
            "check": "Start sigil-mail serve in a private terminal first.",
        }
        parser.exit(
            1,
            f"{type(exc).__name__}. {hints.get(args.action, 'Check the private profile and service.')}\n",
        )


if __name__ == "__main__":
    main()
