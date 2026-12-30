"""Interactive provisioning and broker credential rotation. No broker login."""
import base64
import binascii
import getpass
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import warnings

SSH = ["ssh.exe" if sys.platform == "win32" else "ssh", "-T",
       "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes",
       "-o", "ConnectTimeout=60", "home-server"]

# Static code only in the SSH command. The JSON travels through stdin.
INSTALL = Path(__file__).with_name("broker_store.py").read_text(encoding="utf-8")


def provision(payload=b"", *, update=False, groww=False):
    command = "python3 -I -c " + shlex.quote(INSTALL)
    if groww:
        command += " --groww"
    if update:
        command += " --update"
    subprocess.run([*SSH, command], input=payload, check=True, timeout=120)


def credentials(client, secret, mpin=None, *, groww=False):
    client = client.strip()
    secret = "".join(secret.split()).upper().rstrip("=")
    if not client or len(client) > (8192 if groww else 256) or not client.isascii() or not client.isprintable():
        raise ValueError("Check your API key or Client ID.")
    if not re.fullmatch(r"[A-Z2-7]{16,256}", secret):
        raise ValueError("Enter the reusable Base32 setup key, not a six-digit OTP or QR URL.")
    try:
        base64.b32decode(secret + "=" * (-len(secret) % 8))
    except binascii.Error:
        raise ValueError("Check your Base32 setup key.") from None
    if groww:
        return json.dumps(dict(GROWW_API_KEY=client, GROWW_TOTP_SECRET=secret)).encode("ascii")
    data = dict(INDMONEY_CLIENT_ID=client, INDMONEY_TOTP_SECRET=secret)
    if mpin is not None:
        if not re.fullmatch(r"[0-9]{4,8}", mpin):
            raise ValueError("Check your numeric MPIN.")
        data["INDMONEY_MPIN"] = mpin
    return json.dumps(data).encode("ascii")


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("broker", choices=["groww", "indmoney"], type=str.lower)
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--check", action="store_true", help="Check destination only")
    args = parser.parse_args()
    groww = args.broker == "groww"
    options = dict(update=args.update, groww=groww)
    if args.check:
        provision(**options)
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("Interactive terminal required.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    print("Athena |", "Update" if args.update else "Provision", args.broker, "on home-server")
    print("Server files are owner-only, unencrypted at rest and accessible to administrators.")
    print("Hidden input. Ctrl+C cancels. No login or trading.")
    if groww:
        print("Rotate outside recording hours. Restart the standby recorder after updating.")
    elif args.update:
        print("Existing MPIN will be preserved.")
    provision(**options)
    client = getpass.getpass("Groww API key: " if groww else "INDstocks Client ID: ")
    secret = getpass.getpass("TOTP setup key (Base32, not six-digit OTP): ")
    mpin = getpass.getpass("INDstocks MPIN: ") if not groww and not args.update else None
    payload = credentials(client, secret, mpin, groww=groww)
    if input("Type SAVE to apply or press Enter to cancel: ").strip() == "SAVE":
        provision(payload, **options)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError, getpass.GetPassWarning):
        raise SystemExit("Cancelled. No further action taken.") from None
    except (OSError, subprocess.SubprocessError):
        raise SystemExit("SSH setup did not complete normally. Check server status before retrying.") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
