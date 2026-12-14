"""Install only the Python runtime from the published Sigil image into local user data."""

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

IMAGE = "registry.krnali.io/krnali-releases/sigil-gateway@sha256:803855eb830aeb48eb44b94a7b46815cebe5eafd8d133ccf37e5e2a49f93c66a"
RELEASE = "0.3.0"
ROOT = Path.home() / ".local" / "share" / "sigil-mail" / RELEASE
FILES = {
    "__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "adapters.py": "c7cbfc38067c4aec4788c6589d47a7326b577673d09abcf289bb4afa5130f6d1",
    "app.py": "76ad107dc4e7e5d5938f7ad355fed96fa7d52de90f02e1a31dd2a0bdc94833ba",
    "approvals.py": "a97a65eea54905b980351b239be9c7e8c2fbef9840760ea82d4f4b6c6db49b38",
    "gateway.py": "4e775cfb9f3a2b0b689df7c87a013155388a2ca9d29e0907d8a98d9675fd6d84",
    "mail_control.py": "e0e409102df7ebbf5f0e9070057536bf50945f981e50b8e9fa0c72f69bf083dc",
    "plugin_profiles.py": "897397fc3233d6501d945e133cf78d32dce8f1908daf379b4df8f03f3e971c8e",
    "portal.py": "511c254f1e2ce4304c25bfed5511e20f2f1fe434a7c0f5f47e97fa8bfc852c1e",
    "portal_dist/assets/archivo-var-E0tuGl4L.woff2": "8f704806dbedeaaeca334b11ec348bc3ac3a439d6431544b3afb54f534ee4967",
    "portal_dist/assets/ibm-plex-mono-400-DMJ8VG8y.woff2": "08949f728dc52d528e69b1667d15c89a5686a4ee9a296ff90983985f99c380f7",
    "portal_dist/assets/ibm-plex-mono-500-DSY6xOcd.woff2": "01d285447409c8a588692162439a038b8cbd7871309ee20267b0d2d91c6e8e22",
    "portal_dist/assets/ibm-plex-mono-600-BgSNZQsw.woff2": "0d1f0b8d0722224e32e9f28261bdc86c79115be73444ae5eceb73976a1bcdf83",
    "portal_dist/assets/index-BMK9hQuZ.css": "49c49f5a97bb021acb3b17b561f9e45a8a2655001314488fea08c48ca1858a97",
    "portal_dist/assets/index-Bh-WFAGG.js": "9d3efeb820128cc89a734067a43edcdf85e932b32f9981eb2aa6c0f54c9c6bb7",
    "portal_dist/assets/krnali-logo-DzegCz-u.png": "bed39f882256d665451ed69e330a802726671ce64bf589aa45e8ed8201b1c654",
    "portal_dist/index.html": "89219cc9ccfa902d8aad62ccc31f550f8faefba366d1176dc1956876f9d444ac",
    "release_gateway.py": "2f5642b4c733c6dedfd3f2755467eab59c03b09b2c194521730df795ec6e9462",
}


def verify_modules(root):
    for name, digest in FILES.items():
        path = root / "sigil_operations" / name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Sigil runtime integrity check failed")


def install(root=ROOT):
    if root.exists():
        raise ValueError("Runtime destination already exists")
    crane = shutil.which("crane")
    if not crane:
        raise RuntimeError("Install crane to fetch the public Sigil runtime")
    root.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / "runtime"
        pkg = stage / "sigil_operations"
        pkg.mkdir(parents=True)
        members = {"app/sigil_operations/" + name for name in FILES}
        # Only the pinned modules and dashboard assets. Neither extract arbitrary paths nor run image commands.
        with subprocess.Popen(
            [crane, "export", "--platform=linux/amd64", IMAGE, "-"],
            env={**os.environ, "DOCKER_CONFIG": tmp},
            stdout=subprocess.PIPE,
        ) as proc:
            try:
                with tarfile.open(fileobj=proc.stdout, mode="r|*") as archive:
                    for part in archive:
                        name = part.name.removeprefix("./").removeprefix("/")
                        if name not in members:
                            continue
                        if not part.isfile() or part.size > 1_000_000:
                            raise ValueError("Unexpected Sigil package file")
                        dest = pkg / name.removeprefix("app/sigil_operations/")
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with dest.open("xb") as out:
                            shutil.copyfileobj(archive.extractfile(part), out)
                        members.remove(name)
                proc.stdout.read()
                if proc.wait() or members:
                    raise RuntimeError("Incomplete Sigil runtime")
            finally:
                if proc.poll() is None:
                    proc.kill()
        verify_modules(stage)
        (stage / "image.ref").write_text(IMAGE + "\n")
        stage.rename(root)


def activate(root=ROOT):
    if (root / "image.ref").read_text().strip() != IMAGE:
        raise ValueError("Unexpected Sigil release")
    for item in (
        root,
        root / "sigil_operations",
        *(root / "sigil_operations" / name for name in FILES),
    ):
        stat = item.lstat()
        if item.is_symlink() or stat.st_uid != os.getuid() or stat.st_mode & 0o022:
            raise PermissionError("Insecure runtime permissions")
    verify_modules(root)
    sys.path.insert(0, str(root))
    sys.dont_write_bytecode = True
    from sigil_operations.approvals import Ledger
    from sigil_operations.release_gateway import signed_record

    return Ledger, signed_record
