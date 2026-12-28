"""Exercise the deployment package and server control flow without Docker or SSH."""
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

import pytest


@pytest.fixture
def deploy(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"infra"))
    import deploy
    return deploy


def test_package(deploy):
    with tarfile.open(fileobj=io.BytesIO(deploy.bundle())) as tar:
        names = set(tar.getnames())
        assert {"worker/src/paper/validation.py", "worker/src/research/quotes.py",
                "monitor/src/runtime/research/quotes.py", "recorder/src/config/sessions.json",
                "recorder/src/scripts/recorder_service.py", "rollout.sh"} <= names
        assert not any(".env" in n or "/data/" in n or n.endswith((".key", ".log")) for n in names)
        assert b"\r" not in tar.extractfile("rollout.sh").read()


@pytest.mark.parametrize("failure", ["none", "guard", "build", "health"])
def test_rollout(tmp_path, deploy, failure):
    bash = "C:/Program Files/Git/bin/bash.exe" if sys.platform == "win32" else shutil.which("bash")
    if not bash or not Path(bash).exists():
        pytest.skip("Bash unavailable")
    stage = tmp_path/"release"
    stage.mkdir()
    for project in ("recorder", "worker", "monitor"):
        for base, content in [(tmp_path, "old"), (stage, "new")]:
            folder = base/project
            (folder/"src").mkdir(parents=True)
            (folder/"compose.yaml").write_text(content)
            (folder/"src/version").write_text(content)
    script = (deploy.ROOT/"infra/rollout.sh").read_text()
    # Shell functions stand in for remote programs. No daemon or credentials involved.
    fake = """
python3() { cat >/dev/null; [[ $failure != guard ]]; }
docker() {
    echo "$*" >> calls
    if [[ $1 == build && $failure == build ]]; then return 1; fi
    if [[ $* == *' exec -T worker '* ]]; then cat >/dev/null; fi
    if [[ $* == *' up '* && $failure == health && ! -f failed ]]; then
        touch failed
        return 1
    fi
    return 0
}
curl() { echo 401; }
"""
    result = subprocess.run([bash, "-c", "failure="+failure+"\n"+fake+script, "bash", "release", "abc"],
                            cwd=tmp_path, capture_output=True, text=True)
    assert (result.returncode == 0) == (failure == "none"), result.stderr
    for name in ("recorder", "worker", "monitor"):
        expected = "new" if failure == "none" else "old"
        assert (tmp_path/name/"src/version").read_text() == expected
        assert (tmp_path/name/"compose.yaml").read_text() == expected
    if failure == "health":
        assert "Restoring previous" in result.stdout
    if failure == "none":
        assert (tmp_path/"calls").read_text().count("--force-recreate") == 3
