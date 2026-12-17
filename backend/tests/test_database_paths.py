import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine

import app.database as database
import app.migration_runner as migration_runner
from app.database import Base
from app import models


def test_relative_sqlite_url_is_anchored_to_project_root(tmp_path):
    resolved = database.resolve_database_url("sqlite:///./data/skemtron.db", tmp_path)

    assert Path(resolved.database) == (tmp_path / "data" / "skemtron.db").resolve()


def test_absolute_sqlite_url_is_preserved(tmp_path):
    database_path = (tmp_path / "persistent" / "skemtron.db").resolve()
    resolved = database.resolve_database_url(f"sqlite:///{database_path.as_posix()}", tmp_path)

    assert Path(resolved.database) == database_path


def test_pre_migration_backup_is_integrity_checked_and_complete(tmp_path, monkeypatch):
    database_path = tmp_path / "skemtron.db"
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE persisted_records (value TEXT NOT NULL)")
        connection.execute("INSERT INTO persisted_records VALUES ('retained')")

    test_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    monkeypatch.setattr(database, "engine", test_engine)
    backup_path = database.create_verified_database_backup()

    assert backup_path is not None
    with sqlite3.connect(backup_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT value FROM persisted_records").fetchone()[0] == "retained"
    test_engine.dispose()


def test_workspace_database_copy_is_verified_and_does_not_replace_existing_files(tmp_path):
    source_path = tmp_path / "source.db"
    destination_path = tmp_path / "app-data" / "skemtron.db"
    with sqlite3.connect(source_path) as connection:
        connection.execute("CREATE TABLE persisted_records (value TEXT NOT NULL)")
        connection.execute("INSERT INTO persisted_records VALUES ('retained')")

    database.copy_verified_database(source_path, destination_path)

    with sqlite3.connect(destination_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT value FROM persisted_records").fetchone()[0] == "retained"
    with pytest.raises(FileExistsError):
        database.copy_verified_database(source_path, destination_path)


def test_storage_and_backup_directories_follow_database_location(tmp_path, monkeypatch):
    database_path = tmp_path / "store" / "skemtron.db"
    test_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    monkeypatch.setattr(database, "engine", test_engine)

    assert database.get_storage_directory() == database_path.parent
    assert database.get_backup_directory() == database_path.parent / "backups"
    test_engine.dispose()


def test_complete_unversioned_schema_is_backed_up_before_being_stamped(tmp_path, monkeypatch):
    database_path = tmp_path / "existing.db"
    test_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    Base.metadata.create_all(test_engine)
    monkeypatch.setattr(database, "engine", test_engine)
    monkeypatch.setattr(migration_runner, "engine", test_engine)

    backup_path = migration_runner.upgrade_database(
        Path(__file__).resolve().parents[1] / "alembic.ini",
    )

    assert backup_path is not None
    assert backup_path.is_file()
    with test_engine.connect() as connection:
        assert connection.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar_one() == migration_runner.ScriptDirectory.from_config(
            migration_runner.Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        ).get_current_head()
    test_engine.dispose()
