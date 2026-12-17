from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from app import models  # noqa: F401
from app.config import settings
from app.database import Base, create_verified_database_backup, engine


def schema_matches_current_models() -> bool:
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    if not set(Base.metadata.tables).issubset(existing_tables):
        return False

    if engine.url.get_backend_name() == "sqlite":
        with engine.connect() as connection:
            existing_indexes = {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                )
            }
    else:
        existing_indexes = {
            index["name"]
            for table_name in Base.metadata.tables
            for index in inspector.get_indexes(table_name)
        }

    for table_name, table in Base.metadata.tables.items():
        existing_columns = {column["name"] for column in inspector.get_columns(table_name)}
        if not {column.name for column in table.columns}.issubset(existing_columns):
            return False
        expected_indexes = {index.name for index in table.indexes if index.name}
        if not expected_indexes.issubset(existing_indexes):
            return False
    return True


def upgrade_database(config_path: str | Path) -> Path | None:
    config = Config(str(config_path))
    scripts = ScriptDirectory.from_config(config)
    expected_heads = set(scripts.get_heads())

    with engine.connect() as connection:
        current_heads = set(MigrationContext.configure(connection).get_current_heads())

    if current_heads == expected_heads:
        return None

    existing_tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
    has_existing_data_schema = bool(existing_tables)

    if schema_matches_current_models():
        if (
            engine.url.get_backend_name() != "sqlite"
            and has_existing_data_schema
            and not settings.postgres_backup_confirmed
        ):
            raise RuntimeError(
                "PostgreSQL schema stamping requires a verified database backup; "
                "set SKEMTRON_POSTGRES_BACKUP_CONFIRMED=true only after verification"
            )
        backup_path = create_verified_database_backup()
        command.stamp(config, "head")
        return backup_path

    if (
        engine.url.get_backend_name() != "sqlite"
        and has_existing_data_schema
        and not settings.postgres_backup_confirmed
    ):
        raise RuntimeError(
            "PostgreSQL migrations require a verified database backup; "
            "set SKEMTRON_POSTGRES_BACKUP_CONFIRMED=true only after verification"
        )

    backup_path = create_verified_database_backup()
    command.upgrade(config, "head")
    return backup_path
