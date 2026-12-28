$Host.UI.RawUI.WindowTitle = 'Athena - market reconciliation'
Set-Location "$PSScriptRoot/.."
$log = 'data/reconciliation-deploy.log'
'Starting validator-only rollout' | Set-Content $log
& .venv\Scripts\python.exe -u infra\deploy_reconciliation.py 2>&1 | ForEach-Object {
    $line = "$_"
    Write-Host $line
    if ($line -notmatch 'https:|token=') { Add-Content $log $line }
}
$exit = "SSH exit: $LASTEXITCODE"
Write-Host $exit
Add-Content $log $exit
