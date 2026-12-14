"""Loopback-only Sigil operator UI with a colocated Mail manager."""

import os
import secrets
import socket
import socketserver
import sys
import threading
import tempfile
import fcntl
from pathlib import Path
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from .common import canonical, private, sha
from .manager import Manager, Handler, write, read


def serve(folder, accounts):
    if not sys.stdout.isatty() or not sys.stdin.isatty():
        raise PermissionError("Use a private terminal")
    from sigil_operations.release_gateway import create_app

    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(folder, True)
    with (
        (folder / "manager.lock").open("a") as lock,
        socket.socket() as listener,
        tempfile.TemporaryDirectory() as work,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        seed = folder / "dashboard.seed"
        if not seed.exists():
            write(folder, seed.name, os.urandom(32))
        key = Ed25519PrivateKey.from_private_bytes(read(folder, seed.name))
        pub = Path(work) / "dashboard.pem"
        pub.write_bytes(
            key.public_key().public_bytes(
                Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
            )
        )
        gateway = "sigil-mail"
        manager = Manager(folder, accounts, gateway, pub)
        path = folder / "gateway.sock"
        if path.is_socket():
            path.unlink()
        listener.bind(("127.0.0.1", 0))
        host = "127.0.0.1:" + str(listener.getsockname()[1])
        origin = "http://" + host
        password = secrets.token_urlsafe(24)
        config = {
            "installation": gateway,
            "lease_namespace": "unused",
            "adapters": [],
            "targets": [],
            "hosts": [host],
            "approval_ttl_seconds": 300,
            "principals": [
                {
                    "id": "disabled",
                    "target_ids": [],
                    "token_sha256": sha(os.urandom(32)),
                }
            ],
            "approvers": [{"id": "operator", "token_sha256": sha(password.encode())}],
        }
        settings = Path(work) / "config"
        settings.write_bytes(canonical(config))
        os.environ.update(
            SIGIL_GATEWAY_CONFIG=str(settings),
            SIGIL_STATE_DIR=work,
            SIGIL_SIGNING_SEED_FILE=str(seed),
            SIGIL_PORTAL_ORIGIN=origin,
            SIGIL_MAIL_OPERATOR="operator",
            SIGIL_MAIL_SOCKET=str(path),
        )
        with socketserver.UnixStreamServer(str(path), Handler) as server:
            os.chmod(path, 0o600)
            server.manager = manager
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                from starlette.middleware.trustedhost import TrustedHostMiddleware

                app = create_app()
                app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
                print("Local dashboard", origin + "/portal#/plugins")
                print("User operator")
                print("Temporary dashboard password", password, flush=True)
                uvicorn.Server(
                    uvicorn.Config(
                        app, access_log=False, log_level="warning", proxy_headers=False
                    )
                ).run(sockets=[listener])
            finally:
                server.shutdown()
                worker.join()
                path.unlink(missing_ok=True)
