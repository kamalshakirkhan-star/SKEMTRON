import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config


backend_directory = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
os.chdir(backend_directory)
sys.path.insert(0, str(backend_directory))

from app import models
from app.database import Base

alembic_config = Config(str(backend_directory / "alembic.ini"))
command.upgrade(alembic_config, "head")

from app.main import app
import uvicorn

uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")
