import os
import sys
from pathlib import Path

backend_directory = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
os.chdir(backend_directory)
sys.path.insert(0, str(backend_directory))

from app.migration_runner import upgrade_database

upgrade_database(backend_directory / "alembic.ini")

from app.main import app
import uvicorn

uvicorn.run(
    app,
    host="127.0.0.1",
    port=int(os.environ.get("SKEMTRON_API_PORT", "8000")),
    log_level="info",
)
