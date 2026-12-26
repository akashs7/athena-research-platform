$Host.UI.RawUI.WindowTitle = 'Athena - Research Lab dashboard'
Set-Location "$PSScriptRoot/.."
$log = 'data/lab-deploy.log'
'Starting Research Lab deployment' | Set-Content $log
& .venv\Scripts\python.exe -u infra\deploy_lab.py 2>&1 | ForEach-Object {
    $line = "$_"
    Write-Host $line
    if ($line -notmatch 'https:|token=') { Add-Content $log $line }
}
$exit = "SSH exit: $LASTEXITCODE"
Write-Host $exit
Add-Content $log $exit
