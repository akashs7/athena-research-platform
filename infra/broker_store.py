"""Sent as static Python over SSH. Read the private payload from stdin only."""
import fcntl
import json
import os
from pathlib import Path
import stat
import sys
import tempfile


def check(path, directory=True, private=True):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & (0o077 if private else 0o022)):
        raise SystemExit("Unsafe path, permissions or owner. Nothing saved.")


def install():
    groww = "--groww" in sys.argv[1:]
    update = "--update" in sys.argv[1:]
    root = Path.home() / "athena-postgres"
    private = root / ("recorder" if groww else "indmoney") / "private"
    names = ("GROWW_API_KEY", "GROWW_TOTP_SECRET") if groww else ("credentials.json",)
    check(root, private=False)
    os.umask(0o077)
    # Serialize provisioning, including the existence checks.
    lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(lock, fcntl.LOCK_EX)
    for folder in (private.parent, private):
        if os.path.lexists(folder):
            check(folder, private=folder == private)
    for name in names:
        target = private / name
        if update:
            if not os.path.lexists(target):
                raise SystemExit("Missing credentials. Use first-time setup.")
            check(target, directory=False)
        elif os.path.lexists(target):
            raise SystemExit("Credentials already exist. Use explicit update mode.")
    raw = sys.stdin.buffer.read(16385)
    if not raw:
        print("Server ready for update." if update else "Server ready for first-time setup.")
        return
    if len(raw) > 16384:
        raise SystemExit("Unexpected input length.")
    data = json.loads(raw)
    fields = set(names) if groww else {"INDMONEY_CLIENT_ID", "INDMONEY_TOTP_SECRET"}
    if not groww and not update:
        fields.add("INDMONEY_MPIN")
    if set(data) != fields or not all(isinstance(v, str) and v.strip() for v in data.values()):
        raise SystemExit("Unexpected input fields.")
    if groww:
        files = {name: data[name].encode("ascii") for name in names}
    else:
        if update:
            old = json.loads((private / names[0]).read_bytes())
            if not old.get("INDMONEY_MPIN"):
                raise SystemExit("Existing MPIN missing. Nothing changed.")
            old.update(data)
            raw = json.dumps(old).encode("ascii")
        files = {names[0]: raw}
    for folder in (private.parent, private):
        folder.mkdir(mode=0o700, exist_ok=True)
        check(folder, private=folder == private)
    with tempfile.TemporaryDirectory(dir=private) as folder:
        stage = Path(folder)
        for name, content in files.items():
            with (stage / name).open("xb") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            if update:
                os.link(private / name, stage / (name + ".old"))
        installed = []
        try:
            for name in names:
                if update:
                    os.replace(stage / name, private / name)
                else:
                    os.link(stage / name, private / name)
                installed.append(name)
        except BaseException:
            for name in installed:
                if update:
                    os.replace(stage / (name + ".old"), private / name)
                else:
                    (private / name).unlink()
            raise
    print("Saved owner-only credentials on home-server. No login or orders attempted.")
    if update and not groww:
        print("Existing MPIN preserved.")


if __name__ == "__main__":
    install()
