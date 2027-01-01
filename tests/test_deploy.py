"""Exercise the deployment package and server control flow without Docker or SSH."""
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from unittest.mock import Mock

import pytest


@pytest.fixture
def deploy(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"infra"))
    import deploy
    return deploy


def test_package(deploy):
    with tarfile.open(fileobj=io.BytesIO(deploy.bundle())) as tar:
        names = set(tar.getnames())
        assert {"recorder/src/scripts/indmoney_history.py", "recorder/src/scripts/indmoney_metrics.py",
                "recorder/src/scripts/indmoney_backfill.py", "recorder/src/scripts/indmoney_constituents.py",
                "recorder/src/research/indmoney_quality.py", "recorder/src/research/nifty_roster.py",
                "worker/src/research/breadth.py",
                "worker/src/research/historical_dataset.py",
                "worker/src/research/historical_parquet.py"} <= names
        assert {"recorder/src/data_platform/storage/indmoney_events.py",
                "worker/src/paper/event_quality.py", "worker/src/research/session_quality.py"} <= names
        assert {"worker/src/research/articles.py", "worker/src/research/article_study.py",
                "worker/src/research/tuning.py"} <= names
        assert {"recorder/src/scripts/indmoney_service.py", "recorder/src/data_platform/indmoney.py",
                "worker/src/paper/cross_broker.py"} <= names
        assert not any("credentials.json" in n or "/private/" in n for n in names)
        for prefix in ("worker/src/", "monitor/src/runtime/"):
            assert prefix+"research/context.py" in names
            assert prefix+"data_platform/sentiment_client.py" in names
        assert {"monitor/src/studio.js", "monitor/src/charts.js", "monitor/src/favicon.svg"} <= names
        assert {"worker/src/paper/validation.py", "worker/src/paper/operations.py", "worker/src/research/quotes.py",
                "monitor/src/runtime/research/explorer.py", "monitor/src/runtime/research/quotes.py", "recorder/src/config/sessions.json",
                "recorder/src/scripts/recorder_service.py", "rollout.sh"} <= names
        assert not any(".env" in n or "/data/" in n or n.endswith((".key", ".log")) for n in names)
        assert b"\r" not in tar.extractfile("rollout.sh").read()


@pytest.mark.parametrize("status,expected", [(101, "Upgrade succeeded"), (302, "Service Auth"),
                                             (403, "Service Auth"), (502, "connector health")])
def test_access_diagnostics(deploy, monkeypatch, capsys, status, expected):
    client = Mock()
    monkeypatch.setattr(deploy.http.client, "HTTPSConnection", client)
    response = client.return_value.getresponse.return_value
    response.status = status
    response.getheader.return_value = "1234567890abcdef-BOM"
    deploy.diagnose_access(dict(SSH_HOST="ssh.example.org", TUNNEL_SERVICE_TOKEN_ID="private-id",
                                TUNNEL_SERVICE_TOKEN_SECRET="private-secret"))
    error = capsys.readouterr().err
    assert str(status) in error and expected in error and "1234567890abcdef-BOM" in error
    assert "private-" not in error
    client.return_value.request.assert_called_once()
    client.return_value.close.assert_called_once()


@pytest.mark.parametrize("failure", ["none", "guard", "build", "health", "calendar_after_switch"])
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
            if project == "recorder":
                (folder/"src/config").mkdir()
                calendar = folder/"src/config/sessions.json"
                expired = failure == "guard" and base == stage
                calendar.write_text('{"2000-01-01":[]}' if expired else '{"2099-01-01":["09:15","15:30"]}')
    script = (deploy.ROOT/"infra/rollout.sh").read_text()
    # Shell functions stand in for remote programs. No daemon or credentials involved.
    fake = """
python3() { "$TEST_PYTHON" "$@"; }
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
curl() {
    if [[ $failure == calendar_after_switch ]]; then
        echo '{}' > recorder/src/config/sessions.json
    fi
    echo 401
}
"""
    result = subprocess.run([bash, "-c", "failure="+failure+"\n"+fake+script, "bash", "release", "abc"],
                            cwd=tmp_path, capture_output=True, text=True,
                            env=dict(os.environ, TEST_PYTHON=Path(sys.executable).as_posix()))
    assert (result.returncode == 0) == (failure == "none"), result.stderr
    for name in ("recorder", "worker", "monitor"):
        expected = "new" if failure == "none" else "old"
        assert (tmp_path/name/"src/version").read_text() == expected
        assert (tmp_path/name/"compose.yaml").read_text() == expected
    if failure in ("guard", "calendar_after_switch"):
        assert "Expired trading calendar" in result.stderr
    if failure in ("health", "calendar_after_switch"):
        assert "Restoring previous" in result.stdout
    if failure == "none":
        assert (tmp_path/"calls").read_text().count("--force-recreate") == 3
