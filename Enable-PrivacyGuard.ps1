$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $root = git rev-parse --show-toplevel 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'No Git repository. Run after initializing Git.' }
    $allowed = @($PSScriptRoot, (Resolve-Path ../..).Path)
    if ((Resolve-Path $root).Path -notin $allowed) { throw 'Unexpected repository root.' }
    $current = git config --get core.hooksPath
    if ($current -and $current -ne '.githooks') { throw 'Existing hook configuration found. Integrate manually.' }
    if (Test-Path (git rev-parse --git-path hooks/pre-commit)) {
        if (-not $current) { throw 'Existing pre-commit hook. Integrate manually.' }
    }
    if (-not (Test-Path (Join-Path $root '.githooks/pre-commit'))) { throw 'Hook missing.' }
    git config --local core.hooksPath .githooks
    if ($LASTEXITCODE -ne 0) { throw 'Could not enable repository hooks.' }
    Write-Host 'Obliviate pre-commit check enabled.'
} finally { Pop-Location }
