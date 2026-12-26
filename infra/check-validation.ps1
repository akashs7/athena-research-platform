$Host.UI.RawUI.WindowTitle = 'Athena - read-only validation checks'
Set-Location "$PSScriptRoot/.."
$log = 'data/validation-check.log'
'Checking database reads and replay with no forward writes' | Set-Content $log
$check = @'
from paper.validation import audit, database
from paper.worker import status, select
from research.signal_model import SignalModel
from sqlalchemy.orm import Session
from datetime import datetime, timezone
market, ledger = database("athena_market"), database("athena_paper")
with Session(market) as session:
    SignalModel.load(session,"NIFTY",as_of=datetime.now(timezone.utc))
print("Model snapshot query passed")
day="2026-12-28"
result=audit(market,ledger,day,{day:["09:15","09:16"]})
assert result["deterministic"]
print("One-minute dry run passed; not market evidence.")
with ledger.connect() as conn:
    info=conn.scalar(select(status.c.info))
    print("Mode:",info["mode"],"heartbeat:",info["heartbeat"])
    assert info["mode"]=="pause"
'@
$check | ssh.exe -T home-server 'cd "$HOME/athena-postgres/worker" && docker compose exec -T validation python -B -u -' 2>&1 | ForEach-Object {
    $line = "$_"
    Write-Host $line
    if ($line -notmatch 'https:|token=|password|postgresql:') { Add-Content $log $line }
}
$exit = "SSH exit: $LASTEXITCODE"
Write-Host $exit
Add-Content $log $exit
