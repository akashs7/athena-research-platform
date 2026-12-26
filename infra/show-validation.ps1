$Host.UI.RawUI.WindowTitle = 'Athena - paper worker and validation rollout'
Set-Location "$PSScriptRoot/.."
$log = 'data/validation-deploy.log'
'Starting paper-only rollout' | Set-Content $log
& .venv\Scripts\python.exe -u infra\deploy_validation.py 2>&1 | ForEach-Object {
    $line = "$_"
    Write-Host $line
    if ($line -notmatch 'https:|token=') { Add-Content $log $line }
}
$exit = "SSH exit: $LASTEXITCODE"
Write-Host $exit
Add-Content $log $exit
