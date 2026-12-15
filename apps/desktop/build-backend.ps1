$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$backendDirectory = Join-Path $repoRoot "backend"
$venvDirectory = Join-Path $backendDirectory ".venv"
$python = Join-Path $venvDirectory "Scripts\python.exe"
$tesseractSource = Join-Path $env:ProgramFiles "Tesseract-OCR"
$tesseractExecutable = Join-Path $tesseractSource "tesseract.exe"
$tesseractRuntime = Join-Path $PSScriptRoot "tesseract-runtime"
$thirdPartyLicenseDirectory = Join-Path $PSScriptRoot "third-party-licenses"
$pythonSitePackages = Join-Path $venvDirectory "Lib\site-packages"

if (-not (Test-Path $tesseractExecutable)) {
    throw "Tesseract OCR must be installed at $tesseractSource to build the desktop package."
}

if (-not (Test-Path $python)) {
    & py -3.12 -m venv $venvDirectory
    if ($LASTEXITCODE -ne 0) {
        throw "Python 3.12 is required to create the backend build environment."
    }
}

Push-Location $backendDirectory
try {
    & $python -m pip install -r "build-requirements.txt"
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to install backend build requirements."
    }
}
finally {
    Pop-Location
}

$tessdataSource = Join-Path $tesseractSource "tessdata"
foreach ($languageData in @("eng.traineddata", "osd.traineddata")) {
    if (-not (Test-Path (Join-Path $tessdataSource $languageData))) {
        throw "Required Tesseract language data is missing: $languageData"
    }
}
New-Item -ItemType Directory -Force -Path (Join-Path $tesseractRuntime "tessdata") | Out-Null
Copy-Item -Path $tesseractExecutable -Destination $tesseractRuntime -Force
Get-ChildItem -Path $tesseractSource -Filter "*.dll" -File |
    Copy-Item -Destination $tesseractRuntime -Force
Copy-Item -Path (Join-Path $tessdataSource "eng.traineddata"), (Join-Path $tessdataSource "osd.traineddata") `
    -Destination (Join-Path $tesseractRuntime "tessdata") -Force
Copy-Item -Path (Join-Path $tesseractSource "doc\LICENSE") `
    -Destination (Join-Path $tesseractRuntime "LICENSE-TESSERACT.txt") -Force

$pdfiumDistribution = Get-ChildItem -Path $pythonSitePackages -Directory -Filter "pypdfium2-*.dist-info" |
    Select-Object -First 1
if (-not $pdfiumDistribution) {
    throw "PDFium license files were not found in $pythonSitePackages"
}
$pdfiumLicenses = Join-Path $pdfiumDistribution.FullName "licenses"
if (-not (Test-Path $pdfiumLicenses)) {
    throw "PDFium license files were not found at $pdfiumLicenses"
}
$pdfiumLicenseDestination = Join-Path $thirdPartyLicenseDirectory "pypdfium2"
New-Item -ItemType Directory -Force -Path $pdfiumLicenseDestination | Out-Null
Copy-Item -Path (Join-Path $pdfiumLicenses "*") -Destination $pdfiumLicenseDestination -Recurse -Force

$pyinstallerArguments = @(
    "--noconfirm",
    "--clean",
    "--onedir",
    "--name", "SKEMTRONBackend",
    "--distpath", (Join-Path $PSScriptRoot "backend-runtime"),
    "--workpath", (Join-Path $PSScriptRoot "backend-build"),
    "--specpath", (Join-Path $PSScriptRoot "backend-build"),
    "--paths", $backendDirectory,
    "--add-data", "$(Join-Path $backendDirectory 'alembic');alembic",
    "--add-data", "$(Join-Path $backendDirectory 'alembic.ini');.",
    "--collect-submodules", "app",
    "--collect-all", "uvicorn",
    "--collect-all", "fastapi",
    "--collect-all", "sqlalchemy",
    "--collect-all", "pydantic_settings",
    "--collect-all", "psycopg",
    "--collect-all", "argon2",
    "--collect-all", "apscheduler",
    "--collect-all", "reportlab",
    "--collect-all", "openpyxl",
    "--collect-all", "pytesseract",
    "--collect-all", "pypdfium2",
    "--collect-all", "pypdfium2_raw",
    "--collect-all", "cryptography",
    "--hidden-import", "jwt",
    (Join-Path $backendDirectory "desktop_launcher.py")
)

& $python -m PyInstaller @pyinstallerArguments
if ($LASTEXITCODE -ne 0) {
    throw "Unable to package the SKEMTRON backend."
}
