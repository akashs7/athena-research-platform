param(
    [Parameter(Mandatory)][ValidateSet('Groww','INDmoney')][string]$Broker,
    [switch]$Update,
    [switch]$Check
)
$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = "Athena - $Broker private setup"
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
$options = @($Broker)
if ($Update) { $options += '--update' }
if ($Check) { $options += '--check' }
& $python -I (Join-Path $PSScriptRoot 'setup_broker.py') @options
if ($LASTEXITCODE -ne 0) { throw "$Broker setup did not complete." }
