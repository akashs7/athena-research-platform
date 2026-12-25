$Host.UI.RawUI.WindowTitle = 'Athena - PostgreSQL setup'
Write-Host 'Connecting once to home-server. Complete Cloudflare login if prompted.' -ForegroundColor Cyan
Get-Content "$PSScriptRoot/setup-postgres.sh" | ssh -o ConnectionAttempts=1 -o ConnectTimeout=150 home-server "sed 's/\r$//' | bash -se" 2>&1 | ForEach-Object {
    $line = "$_"
    Write-Host $line
    if ($line -notmatch 'https:|token=') { Add-Content "$env:TEMP/athena-pg-progress.log" $line }
}
Write-Host "SSH exit code: $LASTEXITCODE"
