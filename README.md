# SKEMTRON Pharmacy Management System

Commercial, offline-first pharmacy financial and management platform.

## Current status

The application includes a local API, SQLite database, Alembic migrations, and a
responsive React interface. The Medicine Catalog and Purchase Order modules manage
medicine reference data and saved order drafts; they do not post inventory movements.

## Requirements

- Windows 10 or later
- Python 3.12 (development and packaging only)
- Node.js 24 LTS or later
- Git

## Web application

```powershell
cd apps\web
npm install
npm run dev
```

The web application is available at `http://localhost:5173`.

## Medicine catalog and purchase orders

The **Purchase Orders** section supports medicine lookup by brand, generic name,
active ingredient, strength, dosage form, and pack size. It supports keyboard
selection, editable pack quantities, merged duplicate lines, saved drafts, and
formatted Excel export. The separate **Medicines** section supports manual
catalog maintenance, database export, and preview-before-import for Excel,
Word, ZIP, and RAR files. Medicine records and purchase-order drafts persist in
the application database and are included in its existing database backups.

Uploads are parsed in memory with per-file and expanded-archive size limits.
Encrypted and multi-volume RAR archives are not supported. Import previews
identify duplicate catalog records before confirmation.

## Backend

```powershell
py -3.12 -m venv .venv
.\\.venv\\Scripts\\python -m pip install --upgrade pip
.\\.venv\\Scripts\\python -m pip install -r backend\requirements.txt
.\\.venv\\Scripts\\python -m alembic -c backend\alembic.ini upgrade head
.\\.venv\\Scripts\\python -m uvicorn app.main:app --app-dir backend --reload
```

The API is available at `http://127.0.0.1:8000`, with documentation at
`http://127.0.0.1:8000/docs`.

## Verification

```powershell
.\\.venv\\Scripts\\python.exe -m pytest -q backend/tests

cd apps\web
npm run build
npx playwright install chromium
npm run test:e2e

cd ..\desktop
npm install
npm run dist
```

The Windows desktop build packages its own backend runtime. The first
`npm run dist` creates a Python 3.12 build environment and installs the
dependencies listed in `backend\build-requirements.txt`; installed users do not
need Python or an internet connection to run the application.
The build host must also have Tesseract OCR installed in
`C:\Program Files\Tesseract-OCR`; the installer bundles the OCR engine,
English/orientation data, and third-party license notices. OCR supports image
files and PDF invoices up to 20 pages.

## Production configuration

Set `SKEMTRON_AUTH_SECRET` to a cryptographically random value before starting outside
local mode. Set `SKEMTRON_ENVIRONMENT=production` and `SKEMTRON_DATABASE_URL` to the
managed PostgreSQL connection URL.

Copy `.env.example` to `.env`, set all required values, and start the service:

```powershell
docker compose --env-file .env up --build
```
