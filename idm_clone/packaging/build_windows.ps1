# Build UVI.exe on Windows.
#
#   .\packaging\build_windows.ps1
#
# PyInstaller cannot cross-compile, so this must run on the target OS. Run it
# from a normal (non-admin) PowerShell or cmd window.
#
# Produces dist\UVI.exe as a single self-contained file. No Python needs to be
# installed on the machine that runs the result.

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Root = Split-Path -Parent $PSScriptRoot
$Version = if ($env:UVI_VERSION) { $env:UVI_VERSION } else { "1.0.0" }

Set-Location $Root
Write-Host "==> UVI $Version" -ForegroundColor Cyan

function Find-Python {
    foreach ($candidate in @("python", "py -3.12", "py -3")) {
        $found = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($found) { return $candidate }
    }
    throw "No Python 3 found. Install Python 3.12 from python.org and tick 'Add python.exe to PATH'."
}

$Python = Find-Python
Write-Host "    interpreter: $Python" -ForegroundColor DarkGray
& $Python --version

Write-Host "==> Installing build requirements"
& $Python -m pip install --upgrade pip | Out-Null
& $Python -m pip install -r requirements.txt pyinstaller

if (-not (Test-Path "packaging\icons\16x16\apps\uvi.png")) {
    Write-Host "==> Rendering icons"
    $env:QT_QPA_PLATFORM = "offscreen"
    & $Python packaging\make_icons.py
    Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue
}

Write-Host "==> Freezing (several minutes)"
if (Test-Path "dist\UVI") { Remove-Item -Recurse -Force "dist\UVI" }
& $Python -m PyInstaller --noconfirm --distpath dist --workpath build\uvi packaging\uvi.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

$Exe = "dist\UVI\UVI.exe"
if (-not (Test-Path $Exe)) { throw "Expected $Exe to exist after the build" }

Write-Host "==> Verifying the bundle"
$Report = Join-Path $HOME ".uvi\selftest.json"
if (Test-Path $Report) { Remove-Item -Force $Report }
& $Exe --selftest
if ($LASTEXITCODE -ne 0) { throw "Self-test failed with exit code $LASTEXITCODE" }

# A windowed build cannot write to stdout, so the report is left on disk.
$Deadline = (Get-Date).AddSeconds(10)
while (-not (Test-Path $Report) -and (Get-Date) -lt $Deadline) {
    Start-Sleep -Milliseconds 250
}
if (Test-Path $Report) {
    Write-Host "    self-test report:"
    Get-Content $Report | ForEach-Object { Write-Host "      $_" }
} else {
    Write-Warning "No selftest.json appeared; the exe started but wrote no report."
}

$Size = [math]::Round((Get-Item $Exe).Length / 1MB, 1)
Write-Host ""
Write-Host "==> Built $Exe ($Size MB)" -ForegroundColor Green
Write-Host ""
Write-Host "Two things to know before you ship it:" -ForegroundColor Yellow
Write-Host "  1. PySide6's Qt DLLs are MSVC builds and need the Visual C++ runtime."
Write-Host "     PyInstaller does not bundle it. On a clean Windows machine UVI.exe"
Write-Host "     can fail with 'VCRUNTIME140.dll is missing'. Either install the"
Write-Host "     Microsoft Visual C++ Redistributable, or wrap the exe in an"
Write-Host "     installer that does it. Test on a clean VM to be sure."
Write-Host "  2. ffmpeg is a declared dependency, not bundled. Windows has no package"
Write-Host "     manager, so either ship ffmpeg next to the exe in packaging\ffmpeg\"
Write-Host "     (the spec bundles it automatically) or require it on PATH."
