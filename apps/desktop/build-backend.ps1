$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$backendDirectory = Join-Path $repoRoot "backend"
$venvDirectory = Join-Path $backendDirectory ".venv"
$python = Join-Path $venvDirectory "Scripts\python.exe"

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
    "--collect-all", "cryptography",
    "--hidden-import", "jwt",
    (Join-Path $backendDirectory "desktop_launcher.py")
)

& $python -m PyInstaller @pyinstallerArguments
if ($LASTEXITCODE -ne 0) {
    throw "Unable to package the SKEMTRON backend."
}
