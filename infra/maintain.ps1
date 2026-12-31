param([switch]$RestoreOnly)
$Host.UI.RawUI.WindowTitle = 'Athena - database integration and backups'
$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot/.."
$log = "$PSScriptRoot/../data/maintenance.log"
New-Item -Force -ItemType Directory data | Out-Null
$archive = [IO.Path]::GetTempFileName()
tar.exe -czf $archive alembic.ini migrations/env.py migrations/versions/0001_baseline.py migrations/versions/0002_index_anomalies.py migrations/versions/0003_context_snapshots.py migrations/versions/0004_broker_snapshots.py migrations/versions/0005_article_versions.py migrations/versions/0006_depth_events.py migrations/versions/0007_indmoney_depth.py migrations/versions/0008_research_technical.py migrations/versions/0009_indmoney_history.py config/settings.py data_platform/storage/db.py data_platform/storage/models.py infra/maintenance.yaml infra/backup.sh infra/verify_postgres.py
if ($LASTEXITCODE) { throw 'Packaging failed' }
$payload = [Convert]::ToBase64String([IO.File]::ReadAllBytes($archive),[Base64FormattingOptions]::InsertLineBreaks)
Remove-Item -LiteralPath $archive
$script = (Get-Content -Raw infra/deploy-maintenance.sh).Replace('PAYLOAD',$payload)
if ($RestoreOnly) {
    $script = "RESTORE_ONLY=1" + [Environment]::NewLine + $script
}
$ErrorActionPreference='Continue'
'Connecting once to home-server. Complete Cloudflare login if prompted.' | Tee-Object -FilePath $log
$script | ssh -o ConnectionAttempts=1 -o ConnectTimeout=150 home-server "sed 's/\r$//' | bash -se" 2>&1 | ForEach-Object {
    $line = "$_"
    Write-Host $line
    if ($line -notmatch 'https:|token=') { Add-Content -Encoding Unicode $log $line }
}
"SSH exit code: $LASTEXITCODE" | Tee-Object -FilePath $log -Append
