from collections.abc import Generator
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import PROJECT_ROOT, settings


class Base(DeclarativeBase):
    pass


def resolve_database_url(database_url: str | URL, project_root: Path = PROJECT_ROOT) -> URL:
    url = make_url(database_url) if isinstance(database_url, str) else database_url
    if url.get_backend_name() != "sqlite" or url.database in (None, "", ":memory:"):
        return url

    database_path = Path(url.database).expanduser()
    if not database_path.is_absolute():
        database_path = project_root / database_path
    return url.set(database=str(database_path.resolve()))


database_url = resolve_database_url(settings.database_url)
if database_url.get_backend_name() == "sqlite" and database_url.database not in (None, "", ":memory:"):
    Path(database_url.database).parent.mkdir(parents=True, exist_ok=True)

connect_args = {"check_same_thread": False} if database_url.get_backend_name() == "sqlite" else {}
engine = create_engine(database_url, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_storage_directory() -> Path:
    if engine.url.get_backend_name() == "sqlite" and engine.url.database not in (None, "", ":memory:"):
        directory = Path(engine.url.database).parent
    else:
        directory = settings.data_directory
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def get_backup_directory() -> Path:
    storage_directory = get_storage_directory()
    if (
        engine.url.get_backend_name() == "sqlite"
        and storage_directory.name.casefold() == "data"
    ):
        storage_directory = storage_directory.parent
    directory = storage_directory / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def get_backup_directories() -> list[Path]:
    directories = [get_backup_directory()]
    for legacy_directory in (
        PROJECT_ROOT / "backups",
        PROJECT_ROOT / "backend" / "backups",
    ):
        legacy_directory = legacy_directory.resolve()
        if legacy_directory not in directories and legacy_directory.is_dir():
            directories.append(legacy_directory)
    return directories


def create_verified_database_backup() -> Path | None:
    if engine.url.get_backend_name() != "sqlite" or engine.url.database in (None, "", ":memory:"):
        return None

    database_path = Path(engine.url.database)
    if not database_path.is_file():
        return None

    with closing(sqlite3.connect(database_path, timeout=10)) as source:
        integrity = source.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise RuntimeError("The existing database failed its integrity check; migration was stopped")

        backup_directory = get_backup_directory()
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = backup_directory / f"pre-migration-{timestamp}.db"
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix=f".{backup_path.stem}-",
                suffix=".tmp",
                dir=backup_directory,
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)

            with closing(sqlite3.connect(temporary_path, timeout=10)) as destination:
                source.backup(destination)
                backup_integrity = destination.execute("PRAGMA integrity_check").fetchone()
                if not backup_integrity or backup_integrity[0] != "ok":
                    raise RuntimeError("The database backup failed its integrity check; migration was stopped")

            temporary_path.replace(backup_path)
            return backup_path
        finally:
            if temporary_path and temporary_path.exists():
                temporary_path.unlink()


def copy_verified_database(source_path: str | Path, destination_path: str | Path) -> None:
    source_path = Path(source_path).expanduser().resolve()
    destination_path = Path(destination_path).expanduser().resolve()
    if source_path == destination_path:
        raise ValueError("Source and destination databases must be different files")
    if not source_path.is_file():
        raise FileNotFoundError("The source database does not exist")
    if destination_path.exists():
        raise FileExistsError("The destination database already exists")

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with closing(sqlite3.connect(source_path, timeout=10)) as source:
            integrity = source.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise RuntimeError("The source database failed its integrity check")

            with tempfile.NamedTemporaryFile(
                prefix=f".{destination_path.name}-",
                suffix=".tmp",
                dir=destination_path.parent,
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)

            with closing(sqlite3.connect(temporary_path, timeout=10)) as destination:
                source.backup(destination)
                backup_integrity = destination.execute("PRAGMA integrity_check").fetchone()
                if not backup_integrity or backup_integrity[0] != "ok":
                    raise RuntimeError("The copied database failed its integrity check")

        os.link(temporary_path, destination_path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session
