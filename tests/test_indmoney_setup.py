import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from infra import setup_broker as setup


def test_broker_values_ignore_dotenv(tmp_path, monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr("platform.system", lambda: "Windows")
    for name in ("GROWW_API_KEY", "GROWW_TOTP_SECRET", "INGESTION_SYMBOLS"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    path.write_text("GROWW_API_KEY=stale\nGROWW_TOTP_SECRET=stale\nINGESTION_SYMBOLS=TEST\n")
    local = Settings(_env_file=path)
    assert local.groww_api_key is local.groww_totp_secret is None
    assert local.symbols == ["TEST"]
    monkeypatch.setenv("GROWW_API_KEY", "mounted-key")
    server = Settings(_env_file=path)
    assert server.groww_api_key == "mounted-key" and "mounted-key" not in repr(server)


def test_credentials_stdin_only(monkeypatch):
    data = setup.credentials("example-id", "jbsw y3dp ehpk 3pxp", "0123")
    assert json.loads(data)["INDMONEY_MPIN"] == "0123"
    assert json.loads(data)["INDMONEY_TOTP_SECRET"] == "JBSWY3DPEHPK3PXP"
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda command, **kw: calls.append((command, kw)))
    setup.provision(data)
    command, options = calls[0]
    assert options["input"] == data
    assert "StrictHostKeyChecking=yes" in command
    assert all(value not in str(command) for value in json.loads(data).values())
    changed = setup.credentials("new-id", "JBSWY3DPEHPK3PXQ")
    setup.provision(changed, update=True)
    assert calls[-1][0][-1].endswith(" --update")
    assert "INDMONEY_MPIN" not in json.loads(changed)
    groww = setup.credentials("example-key", "jbsw y3dp ehpk 3pxp", groww=True)
    assert json.loads(groww) == {"GROWW_API_KEY": "example-key", "GROWW_TOTP_SECRET": "JBSWY3DPEHPK3PXP"}
    setup.provision(groww, groww=True, update=True)
    command, options = calls[-1]
    assert command[-1].endswith(" --groww --update")
    assert options["input"] == groww
    assert all(value not in str(command) for value in json.loads(groww).values())
    with pytest.raises(ValueError):
        setup.credentials("example-id", "123456", "0123")


@pytest.mark.parametrize("confirmation", ["SAVE", ""])
def test_groww_confirmation(monkeypatch, confirmation):
    calls = []
    answers = iter(["example-key", "JBSWY3DPEHPK3PXP"])
    monkeypatch.setattr(sys, "argv", ["setup_broker.py", "Groww", "--update"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(setup.getpass, "getpass", lambda prompt: next(answers))
    monkeypatch.setattr("builtins.input", lambda prompt: confirmation)
    monkeypatch.setattr(setup, "provision", lambda payload=b"", **kw: calls.append((payload, kw)))
    setup.main()
    options = {"groww": True, "update": True}
    expected = [(b"", options)]
    if confirmation:
        expected.append((setup.credentials("example-key", "JBSWY3DPEHPK3PXP", groww=True), options))
    assert calls == expected


@pytest.mark.skipif(os.name != "posix", reason="Server permissions require POSIX")
def test_private_first_install(tmp_path):
    root = tmp_path / "athena-postgres"
    root.mkdir(mode=0o700)
    target = root / "indmoney/private/credentials.json"
    data = setup.credentials("example-id", "JBSWY3DPEHPK3PXP", "0123")
    def install(payload, *args):
        return subprocess.run([sys.executable, "-I", "-c", setup.INSTALL, *args], input=payload,
                              env=dict(os.environ, HOME=str(tmp_path)), capture_output=True)
    assert install(b"").returncode == 0 and not target.exists()
    result = install(data)
    assert result.returncode == 0 and target.read_bytes() == data
    assert target.stat().st_mode & 0o777 == 0o600
    assert target.parent.stat().st_mode & 0o777 == 0o700
    assert install(data.replace(b"0123", b"9999")).returncode != 0
    assert target.read_bytes() == data and b"0123" not in result.stdout + result.stderr
    assert install(data, "--update").returncode != 0 and target.read_bytes() == data
    changed = setup.credentials("new-id", "JBSWY3DPEHPK3PXQ")
    assert install(changed, "--update").returncode == 0
    assert json.loads(target.read_bytes()) == dict(json.loads(changed), INDMONEY_MPIN="0123")
    assert target.stat().st_mode & 0o777 == 0o600
    original = target.read_bytes()
    private = root / "recorder/private"
    key = private / "GROWW_API_KEY"
    secret = private / "GROWW_TOTP_SECRET"
    groww = setup.credentials("example-key", "JBSWY3DPEHPK3PXP", groww=True)
    assert install(groww, "--groww", "--update").returncode != 0
    assert install(groww, "--groww").returncode == 0
    assert private.stat().st_mode & 0o777 == 0o700
    replacement = setup.credentials("replacement", "JBSWY3DPEHPK3PXQ", groww=True)
    assert install(replacement, "--groww").returncode != 0
    assert key.read_text() == "example-key"
    assert install(replacement, "--groww", "--update").returncode == 0
    for name, value in json.loads(replacement).items():
        assert (private / name).read_text() == value
        assert (private / name).stat().st_mode & 0o777 == 0o600
    secret.unlink()
    assert install(groww, "--groww", "--update").returncode != 0
    secret.symlink_to(target)
    assert install(groww, "--groww", "--update").returncode != 0
    assert key.read_text() == "replacement" and target.read_bytes() == original
