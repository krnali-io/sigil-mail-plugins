"""Private operator socket. Only the authenticated gateway may connect to it."""

import json
import os
import socketserver
import tempfile
import fcntl
from pathlib import Path
from .common import canonical, load_local, private, sha
from .profiles import load_profile
from .models import Model
from . import keys

ROOT = Path.home() / ".local" / "share" / "sigil-mail" / "control"


def write(folder, name, data):
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, folder / name)


def read(folder, name):
    return private(private(folder, True) / name).read_bytes()


def enabled(folder):
    return read(folder, "enabled") == b"yes"


def authorize_session(folder, config):
    if not enabled(folder):
        raise PermissionError("Plugin disabled")
    name = config.installation + ".json"
    path = folder / name
    digest = sha(read(folder, name))
    profile = load_profile(
        path,
        private(folder / "gateway.pem"),
        read(folder, "gateway.id").decode(),
        config.installation,
    )
    if profile.provider != config.provider or sha(read(folder, name)) != digest:
        raise PermissionError("Profile mismatch")
    epoch = read(folder, "epoch")

    def check():
        if (
            not enabled(folder)
            or read(folder, "epoch") != epoch
            or sha(read(folder, name)) != digest
        ):
            raise PermissionError("Plugin disabled or changed. Restart the operator.")

    return profile, check


class Manager:
    def __init__(self, folder, accounts, gateway, key, store=None, transport=None):
        self.folder = folder
        self.accounts = {a.installation: a.provider for a in map(load_local, accounts)}
        if len(self.accounts) != len(accounts):
            raise ValueError("Duplicate account")
        self.store = store
        self.transport = transport
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        private(folder, True)
        for name, value in [
            ("gateway.id", gateway.encode()),
            ("gateway.pem", key.read_bytes()),
        ]:
            if (folder / name).exists() and read(folder, name) != value:
                raise PermissionError("Gateway mismatch")
            write(folder, name, value)
        if not (folder / "enabled").exists():
            write(folder, "enabled", b"no")
        write(folder, "epoch", os.urandom(24))

    def apply(self, request):
        op = request["action"]
        folder = self.folder
        model = folder / "model.json"
        if op == "enable" or op == "disable":
            write(folder, "epoch", os.urandom(24))
            write(folder, "enabled", b"yes" if op == "enable" else b"no")
        elif op == "profile":
            if not enabled(folder):
                raise ValueError("Disabled")
            data = canonical(request["profile"])
            with tempfile.NamedTemporaryFile(dir=folder) as temp:
                temp.write(data)
                temp.flush()
                mid = request["profile"]["payload"]["mailbox_id"]
                item = load_profile(
                    Path(temp.name),
                    folder / "gateway.pem",
                    read(folder, "gateway.id").decode(),
                    mid,
                )
                if self.accounts[mid] != item.provider:
                    raise PermissionError("Wrong mailbox")
                write(folder, mid + ".json", data)
        elif op in ("connect", "disconnect", "status"):
            provider = request["provider"]
            if provider not in keys.PROVIDERS:
                raise ValueError("Unknown provider")
            store = self.store if self.store is not None else keys.vault()
            if op == "connect":
                keys.verify_save(provider, request["key"], store, self.transport)
            if op == "disconnect" and store.get_password(keys.SERVICE, provider):
                store.delete_password(keys.SERVICE, provider)
            return {"connected": bool(store.get_password(keys.SERVICE, provider))}
        elif op == "model":
            cfg = Model.model_validate(request["model"])
            cfg.endpoint()
            if (
                cfg.provider in keys.PROVIDERS
                and not self.apply({"action": "status", "provider": cfg.provider})[
                    "connected"
                ]
            ):
                raise ValueError("Connect the provider first")
            write(folder, "model.json", canonical(cfg.model_dump(exclude_none=True)))
        elif op != "list":
            raise ValueError("Invalid command")
        rows = []
        for mid, provider in self.accounts.items():
            state = "unconfigured"
            if (folder / (mid + ".json")).exists():
                try:
                    p = load_profile(
                        folder / (mid + ".json"),
                        folder / "gateway.pem",
                        read(folder, "gateway.id").decode(),
                        mid,
                    )
                    state = "configured" if provider == p.provider else "invalid"
                except Exception:
                    state = "expired or invalid"
            rows.append({"id": mid, "provider": provider, "state": state})
        return {
            "enabled": enabled(folder),
            "accounts": rows,
            "model": json.loads(read(folder, "model.json")) if model.exists() else None,
        }


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            self.connection.settimeout(8)
            data = self.rfile.readline(8193)
            if len(data) > 8192 or not data.endswith(b"\n"):
                raise ValueError()
            value = self.server.manager.apply(json.loads(data))
        except Exception:
            value = {"error": True}
        self.wfile.write(canonical(value) + b"\n")


def manage(folder, accounts, gateway, key):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(folder, True)
    with (folder / "manager.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = folder / "gateway.sock"
        if path.is_socket():
            path.unlink()
        manager = Manager(folder, accounts, gateway, key)
        with socketserver.UnixStreamServer(str(path), Handler) as server:
            os.chmod(path, 0o600)
            server.manager = manager
            print("Sigil Mail control socket ready", path, flush=True)
            server.serve_forever()
