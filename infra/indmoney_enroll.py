"""Local enrollment helper. No network, credential storage or broker login."""
import getpass
import re
import sys
import time
import warnings

import pyotp


def authenticator(key):
    secret = "".join(key.split()).upper().rstrip("=")
    if not re.fullmatch("[A-Z2-7]{16,256}", secret):
        raise ValueError("Expected a Base32 setup key")
    generator = pyotp.TOTP(secret, digits=6, interval=30)
    generator.byte_secret()
    return generator


def main():
    if not sys.stdin.isatty() or not sys.stdout.isatty() or len(sys.argv) != 1:
        raise SystemExit("Interactive terminal required.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    print("INDmoney - local enrollment only. Nothing is saved or sent.")
    print("Keep the INDstocks setup page open. If it expired, start a new setup.")
    print("Use the manual key next to the current QR code. Keep it in your authenticator.")
    print("Enter the displayed six digits on the INDstocks page only.")
    print("After confirmation press Ctrl+C to clear and close this window.\n")
    while True:
        try:
            generator = authenticator(getpass.getpass("Setup key (hidden): "))
            break
        except ValueError:
            print("Invalid key format. Use the Base32 setup key, not a URL or six-digit code.")
    try:
        end = time.monotonic() + 300
        while time.monotonic() < end:
            now = int(time.time())
            print(f"\rConfirmation code: {generator.at(now)}     Refresh in {30-now%30:02d}s", end="", flush=True)
            time.sleep(.25)
    finally:
        print("\r" + " "*70 + "\r", end="", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError, getpass.GetPassWarning):
        pass
