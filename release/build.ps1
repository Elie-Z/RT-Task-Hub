<#
  Builds the files for a GitHub release in dist\release:
    RTEM-Task-Hub-Setup-<version>.exe    installer
    RT-Task-Hub-<version>-portable.zip   what installed copies update themselves from
    SHA256SUMS.txt                       checksums, which the launcher verifies

  The product was first called RT Task Hub. The ZIP and the folder in it keep that name,
  because launchers that are already installed look for it.

  Run from anywhere:  powershell -ExecutionPolicy Bypass -File release\build.ps1
  Needs .venv with requirements-dev.txt installed, and Inno Setup 6.
  -AllowUncommitted  builds a test version from uncommitted files.
  -IncludeLogo       adds branding\sidebar-logo.png. The files are public once released, so
                     only use this with the company's permission.
#>
param([switch]$AllowUncommitted, [switch]$IncludeLogo)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$env:PYTHONPATH = $Root
$Python = "$Root\.venv\Scripts\python.exe"

function Assert-Success($step) { if ($LASTEXITCODE) { throw "$step failed" } }

if (-not $AllowUncommitted -and (git status --porcelain)) {
    throw "There are uncommitted changes. A release must match a commit."
}
$Version = & $Python -c "import taskhub; print(taskhub.__version__)"
Assert-Success "Reading the version"
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "'$Version' is not a MAJOR.MINOR.PATCH version" }

foreach ($folder in "build", "dist") {
    if (Test-Path $folder) { Remove-Item $folder -Recurse -Force }
}
New-Item -ItemType Directory build, dist\release | Out-Null
& $Python release\make_icon.py build\icon.ico
Assert-Success "Creating the icon"

$common = "--noconfirm", "--windowed", "--log-level", "WARN", "--icon", "$Root\build\icon.ico",
    "--workpath", "build", "--specpath", "build"
$logo = @()
if ($IncludeLogo) { $logo = "--add-data", "$Root\branding\sidebar-logo.png;branding" }
& $Python -m PyInstaller @common @logo --name TaskHub --distpath build\app --exclude-module tkinter `
    --add-data "$Root\taskhub\ui\assets;taskhub\ui\assets" main.py
Assert-Success "Packaging the application"
& $Python -m PyInstaller @common --name "RTEM Task Hub" --distpath build\launcher --onefile `
    --exclude-module PySide6 launcher.py
Assert-Success "Packaging the launcher"

$product = "dist\RT Task Hub"
New-Item -ItemType Directory "$product\app" | Out-Null
Copy-Item "build\launcher\RTEM Task Hub.exe" $product
Copy-Item build\app\TaskHub "$product\app\$Version" -Recurse

$zip = "dist\release\RT-Task-Hub-$Version-portable.zip"
& $Python -c "import shutil, sys; shutil.make_archive(sys.argv[1][:-4], 'zip', 'dist', 'RT Task Hub')" $zip
Assert-Success "Creating the ZIP"

$compiler = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $compiler) { throw "Inno Setup 6 was not found" }
& $compiler /Q "/DAppVersion=$Version" release\installer.iss
Assert-Success "Creating the installer"

$sums = Get-ChildItem dist\release -File | ForEach-Object {
    "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $($_.Name)`n"
}
[IO.File]::WriteAllText("$Root\dist\release\SHA256SUMS.txt", -join $sums)
Get-Content dist\release\SHA256SUMS.txt
