param([switch]$Preview)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Create .venv and install requirements first.' }
Push-Location $PSScriptRoot
try {
    & $python privacy_guard.py sources
    if ($LASTEXITCODE -ne 0) { throw 'Source privacy check failed.' }
    & $python -m PyInstaller --version
    if ($LASTEXITCODE -ne 0) { throw 'Install PyInstaller with pip install pyinstaller.' }
    New-Item -ItemType Directory -Path '.build' -Force | Out-Null
    $dist = if ($Preview) { 'release/preview' } else { 'release' }
    & $python -m PyInstaller --noconfirm --onedir --windowed --icon "$PSScriptRoot\assets\Obliviate.ico" --add-data "$PSScriptRoot\assets\Obliviate.ico;assets" --add-data "$PSScriptRoot\assets\Obliviate-52.png;assets" --name Obliviate --distpath $dist --workpath .build/work --specpath .build main.py
    if ($LASTEXITCODE -ne 0) { throw 'Portable build failed.' }
    $output = Join-Path $dist 'Obliviate'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.txt') -Destination $output -Force
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'LICENSE') -Destination (Join-Path $output 'LICENSE.txt') -Force
    & $python windows_notices.py $output
    if ($LASTEXITCODE -ne 0) { throw 'License notices missing.' }
    $archive = Join-Path $dist 'Obliviate-Windows.zip'
    & $python privacy_guard.py package $dist
    if ($LASTEXITCODE -ne 0) { throw 'Release privacy check failed. Do not distribute.' }
    Write-Host "Portable build: $output"
} finally {
    Pop-Location
}



