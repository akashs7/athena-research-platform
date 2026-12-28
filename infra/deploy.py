"""Package Athena application services and deploy over the home-server SSH alias."""
import argparse
import io
from pathlib import Path
import subprocess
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
        for pattern in ("config/settings.py", "config/sessions.json", "paper/*.py",
                        "research/*.py", "data_platform/features/*.py", "data_platform/storage/*.py"):
            for path in sorted(ROOT.glob(pattern)):
                if tracked is not None and path.relative_to(ROOT).as_posix() not in tracked:
                    continue
                for folder in ("recorder", "worker"):
                    tar.add(path, folder+"/src/"+path.relative_to(ROOT).as_posix())
        for name in ("data_platform/groww_client.py", "scripts/nifty_session.py",
                     "scripts/recorder_service.py"):
            tar.add(ROOT/name, "recorder/src/"+name)
        tar.add(ROOT/"infra/Dockerfile.recorder", "recorder/src/Dockerfile")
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
    subprocess.run(["ssh", "-T", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=60",
                    "-o", "ServerAliveInterval=20", "home-server", REMOTE + revision],
                   input=payload, check=True)


if __name__ == "__main__":
    main()
