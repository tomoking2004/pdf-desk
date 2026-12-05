# Build PDF Desk into a standalone exe (to distribute and carry around).
#  1. Find the conda environment "pdf-desk" (create it if it does not exist).
#  2. Install the dependencies listed in pyproject.toml, and PyInstaller, into it.
#  3. Make dist\PDFDesk.exe (this one file runs on a PC without Python).
# Intermediate files go outside OneDrive (%LOCALAPPDATA%\PDFDesk\build).
$ErrorActionPreference = "Stop"
$env:PYTHONDONTWRITEBYTECODE = "1"  # The build must not leave __pycache__ in the repository.
$env:PYTHONUTF8 = "1"               # Files are UTF-8; the default encoding of a Japanese Windows is not.
$root = Split-Path $PSScriptRoot -Parent
$package = Join-Path $root "pdf_desk"
$work = Join-Path $env:LOCALAPPDATA "PDFDesk\build"
$envName = "pdf-desk"
$name = "PDFDesk"

# conda is often not on PATH, so the usual install folders are looked at too.
$conda = (Get-Command conda.exe -ErrorAction SilentlyContinue).Source
if (-not $conda) {
    $conda = "anaconda3", "miniconda3", "miniforge3" |
        ForEach-Object { Join-Path $env:USERPROFILE "$_\Scripts\conda.exe" } |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $conda) { throw "conda が見つかりません。Anaconda・Miniconda・Miniforge のどれかを入れてください。" }

function Find-EnvPrefix {
    # A line of "conda env list" is the name, an asterisk on the active one, and the folder.
    $line = & $conda env list | Where-Object { $_ -match "^$envName\s" } | Select-Object -First 1
    if ($line) { ($line -replace "^$envName\s+\*?\s*", "").Trim() }
}
$prefix = Find-EnvPrefix
if (-not $prefix) {
    Write-Host "conda 環境を作成しています: $envName"
    & $conda create -y -q -n $envName -c conda-forge python=3.13
    if ($LASTEXITCODE -ne 0) { throw "conda 環境の作成に失敗しました。" }
    $prefix = Find-EnvPrefix
}
$python = Join-Path $prefix "python.exe"
# The environment is not activated here, so the packer is shown where its DLLs are.
$env:PATH = "$prefix\Library\bin;$prefix\Scripts;$env:PATH"

Write-Host "パッケージを入れています..."
# Only the dependencies are installed, not the project itself: an editable install would leave files in the repository.
$read = "import sys, tomllib; p = tomllib.load(open(sys.argv[1], 'rb'))['project']; " +
    "print('\n'.join(p['dependencies'] + p['optional-dependencies']['build']))"
$requirements = & $python -c $read "$root\pyproject.toml"
if ($LASTEXITCODE -ne 0 -or -not $requirements) { throw "pyproject.toml から依存パッケージを読めませんでした。" }
& $python -m pip install --quiet --no-warn-script-location @requirements
if ($LASTEXITCODE -ne 0) { throw "パッケージのインストールに失敗しました。" }

# The name and the version shown in the exe's properties, from their one place (APP_NAME and __version__ in
# pdf_desk\__init__.py).
$named = Select-String -Path "$package\__init__.py" -Pattern '^APP_NAME = "(.+)"'
if (-not $named) { throw "pdf_desk\__init__.py に APP_NAME が見つかりません。" }
$product = $named.Matches[0].Groups[1].Value
$found = Select-String -Path "$package\__init__.py" -Pattern '^__version__ = "(\d+)\.(\d+)\.(\d+)"'
if (-not $found) { throw "pdf_desk\__init__.py に __version__ が見つかりません。" }
$parts = $found.Matches[0].Groups[1..3] | ForEach-Object { $_.Value }
$numbers = $parts -join ", "
$text = $parts -join "."
New-Item -ItemType Directory -Force $work | Out-Null
$versionFile = Join-Path $work "version.txt"
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($numbers, 0), prodvers=($numbers, 0)),
  kids=[
    StringFileInfo([StringTable('041104B0', [
      StringStruct('FileDescription', '$product'),
      StringStruct('ProductName', '$product'),
      StringStruct('FileVersion', '$text'),
      StringStruct('ProductVersion', '$text'),
      StringStruct('OriginalFilename', '$name.exe')])]),
    VarFileInfo([VarStruct('Translation', [0x0411, 1200])])
  ]
)
"@ | Set-Content -Encoding utf8 $versionFile

Write-Host "exe を作成しています（数分かかります）..."
# pywebview and PyMuPDF bring their own PyInstaller hooks (the WebView2 DLLs, the page scripts, MuPDF's data),
# so only this app's own UI files are added by hand.
& $python -m PyInstaller --noconfirm --clean --log-level WARN `
    --onefile --windowed --name $name --icon "$package\ui\icon.ico" --version-file $versionFile `
    --paths "$root" --add-data "$package\ui;pdf_desk\ui" `
    --distpath "$root\dist" --workpath $work --specpath $work `
    "$package\__main__.py"
if ($LASTEXITCODE -ne 0) { throw "exe の作成に失敗しました。" }

Write-Host ""
Write-Host "完了しました: $root\dist\$name.exe" -ForegroundColor Green
