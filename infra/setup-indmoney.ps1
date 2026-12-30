param([switch]$Update)
$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = 'Athena - INDmoney private setup'
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
$options = @()
if ($Update) { $options += '--update' }
& $python -I (Join-Path $PSScriptRoot 'setup_indmoney.py') @options
if ($LASTEXITCODE -ne 0) { throw 'INDmoney setup did not complete.' }
