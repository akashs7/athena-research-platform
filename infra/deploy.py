"""Package Athena application services and deploy over the home-server SSH alias."""
import argparse
import base64
import http.client
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

from lab_bundle import add_lab

ROOT = Path(__file__).resolve().parents[1]
REMOTE = """set -eu
umask 077
cd "$HOME/athena-postgres"
exec 9>.deploy.lock
flock -n 9 || { echo 'Another deployment is running'; exit 1; }
release=$(mktemp -d "$PWD/release.XXXXXXXX")
tar -xzf - -C "$release"
bash "$release/rollout.sh" "$release" """


def bundle(tracked=None):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for folder, source in (("recorder", "infra/recorder.yaml"),
                               ("worker", "infra/worker.yaml"),
                               ("monitor", "monitor/compose.yaml")):
            tar.add(ROOT/source, folder+"/compose.yaml")
        for pattern in ("config/settings.py", "config/sessions.json", "paper/*.py", "data_platform/sentiment_client.py",
                        "research/*.py", "data_platform/features/*.py", "data_platform/storage/*.py"):
            for path in sorted(ROOT.glob(pattern)):
                if tracked is not None and path.relative_to(ROOT).as_posix() not in tracked:
                    continue
                for folder in ("recorder", "worker"):
                    tar.add(path, folder+"/src/"+path.relative_to(ROOT).as_posix())
        for name in ("data_platform/groww_client.py", "data_platform/indmoney.py",
                     "scripts/indmoney_service.py", "scripts/indmoney_metrics.py", "scripts/nifty_session.py",
                     "scripts/recorder_service.py", "scripts/indmoney_history.py",
                     "scripts/indmoney_backfill.py", "scripts/indmoney_constituents.py"):
            tar.add(ROOT/name, "recorder/src/"+name)
        tar.add(ROOT/"infra/Dockerfile.recorder", "recorder/src/Dockerfile")
        tar.add(ROOT/"infra/Dockerfile.validation", "worker/src/Dockerfile.validation")
        add_lab(tar, "monitor/src")
        for name in ("app.py", "analytics.py", "index.html", "login.html", "Dockerfile"):
            tar.add(ROOT/"monitor"/name, "monitor/src/"+name)
        script = (ROOT/"infra/rollout.sh").read_bytes().replace(b"\r\n", b"\n")
        info = tarfile.TarInfo("rollout.sh")
        info.size = len(script)
        tar.addfile(info, io.BytesIO(script))
        for item in tar.getmembers():
            if not item.isfile():
                raise ValueError("Unexpected non-file: "+item.name)
    return data.getvalue()


def diagnose_access(env):
    """Check the same SSH WebSocket route without following redirects or logging headers."""
    connection = http.client.HTTPSConnection(env["SSH_HOST"], timeout=12)
    try:
        connection.request("GET", "/", headers={
            "CF-Access-Client-Id": env["TUNNEL_SERVICE_TOKEN_ID"],
            "CF-Access-Client-Secret": env["TUNNEL_SERVICE_TOKEN_SECRET"],
            "Connection": "Upgrade", "Upgrade": "websocket",
            "Sec-WebSocket-Version": "13",
            "Sec-WebSocket-Key": base64.b64encode(os.urandom(16)).decode("ascii"),
        })
        response = connection.getresponse()
        ray = response.getheader("CF-Ray") or ""
        if not re.fullmatch(r"[a-fA-F0-9]{12,32}-[A-Z]{3}", ray):
            ray = "unavailable"
        code = response.status
        if code == 101:
            detail = "Upgrade succeeded on retry. Check cloudflared and SSH errors above."
        elif code in (301, 302, 303, 307, 308, 401, 403):
            detail = "Check Access logs, service token, SSH app Service Auth policy and edge rules."
        elif code >= 500:
            detail = "Check tunnel connector health and the SSH origin address and port."
        else:
            detail = "Verify SSH_HOST is the SSH tunnel hostname and WebSockets are enabled."
        print(f"Cloudflare SSH probe HTTP {code}, Ray ID {ray}. {detail}", file=sys.stderr)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        print(f"Cloudflare SSH probe failed ({type(exc).__name__}). Check DNS and TLS.", file=sys.stderr)
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="rebuild and replace application containers")
    args = parser.parse_args()
    tracked = None
    if args.apply:
        paths = ["config", "data_platform", "paper", "research", "scripts", "infra", "monitor"]
        changes = subprocess.check_output(["git", "status", "--porcelain", "-uno", "--", *paths], cwd=ROOT)
        if changes:
            raise SystemExit("Commit tracked application changes before deployment.")
        tracked = set(subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines())
    payload = bundle(tracked)
    print(f"Prepared {len(payload):,} bytes for recorder, worker, validation and web.", flush=True)
    if not args.apply:
        print("Preview only. No SSH connection or server changes.")
        return
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    print("Deploying", revision, flush=True)
    env = os.environ.copy()
    actions = env.get("GITHUB_ACTIONS") == "true"
    if actions:
        for name in ("TUNNEL_SERVICE_TOKEN_ID", "TUNNEL_SERVICE_TOKEN_SECRET"):
            env[name] = env.get(name, "").strip()
            if not env[name] or not env[name].isascii() or any(c.isspace() for c in env[name]):
                raise SystemExit(f"Invalid {name}. Paste only the token value.")
    result = subprocess.run(["ssh", "-T", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=60",
                             "-o", "ServerAliveInterval=20", "home-server", REMOTE + revision],
                            input=payload, env=env)
    if result.returncode == 255 and actions and env.get("SSH_HOST"):
        diagnose_access(env)
    if result.returncode:
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
