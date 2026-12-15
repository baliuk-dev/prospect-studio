"""Alembic environment: reads the database URL from application settings.

Stage 11.1: before a migration changes an existing SQLite database, a backup of the
database is written automatically (storage/backups/prospect-...-pre-migration.zip, the
path is printed). The migration does not run if the backup fails.

Only the commands that can change the schema get a copy: ``upgrade`` and ``downgrade``
when alembic's own plan for them contains at least one real migration step. Read-only
commands (``current``, ``history``, ``show``, ``check``...) start this file without a
target revision and are never touched; ``stamp`` only rewrites the version number; an
``upgrade head`` of a database that is already at head has an empty plan. Skipped as well
for a new empty database, in offline ``--sql`` mode, with BACKUP_BEFORE_MIGRATION=false,
or when the caller sets config.attributes["skip_backup"] (the app's own restore, tests'
tools).
"""
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine import make_url

import app.models  # noqa: F401  (registers all models on Base.metadata)
from app.core.config import get_settings
from app.database.base import Base

config = context.config
target_metadata = Base.metadata


def get_url() -> str:
    """URL from alembic config (used by tests) or from application settings."""
    override = config.get_main_option("sqlalchemy.url")
    if override:
        return override
    settings = get_settings()
    settings.ensure_directories()
    return settings.effective_database_url


def _changes_schema(opts: dict) -> bool:
    """True only for the commands that may migrate: alembic passes a target revision
    ("destination_rev") to upgrade, downgrade and stamp and to nothing else, so
    context.get_revision_argument() is never needed (it fails for current/history)."""
    return ("destination_rev" in opts and not opts.get("dont_mutate")
            and not opts.get("as_sql") and callable(opts.get("fn")))


def _planned_migration(migration_context, opts: dict):
    """(current heads, steps that change the schema) of the running command.

    Uses the command's own plan function: the same one alembic calls right after this,
    so "head", "-1", "+2", "base" and branch names are resolved exactly as alembic does.
    """
    heads = tuple(migration_context.get_current_heads())
    if not heads:
        return heads, []  # a new database (no version yet): nothing to protect
    steps = [step for step in opts["fn"](heads, migration_context)
             if not step.info.is_stamp]
    return heads, steps


def backup_before_migration(migration_context, connection, url: str) -> None:
    try:
        _backup_before_migration(migration_context, connection, url)
    finally:
        # End the read transaction opened by the checks: alembic commits only a
        # transaction it begins itself.
        connection.commit()


def _backup_before_migration(migration_context, connection, url: str) -> None:
    opts = getattr(migration_context, "opts", None) or {}
    if not _changes_schema(opts) or config.attributes.get("skip_backup"):
        return
    settings = get_settings()
    if not settings.backup_before_migration:
        return
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite") or parsed.database in (None, "", ":memory:"):
        return
    path = Path(parsed.database).resolve()
    if not path.exists():
        return
    heads, steps = _planned_migration(migration_context, opts)
    if not steps:
        return  # already at the target, or only a stamp: the schema stays the same
    from app.services.backups.archive import BackupError, apply_retention, create_backup

    current = ", ".join(heads)
    target = ", ".join(steps[-1].info.destination_revision_ids) or "base"
    directory = settings.backups_dir if settings.sqlite_path == path else path.parent / "backups"
    connection.commit()  # end the read transaction before the snapshot
    try:
        info = create_backup(path, directory, "pre-migration", app_version=settings.app_version,
                             note=f"Перед міграцією з {current} до {target}")
    except (BackupError, OSError) as exc:
        raise SystemExit(
            f"Не вдалося створити резервну копію перед міграцією: {exc}\n"
            "Міграцію НЕ виконано, база не змінена. Звільни місце на диску або перевір "
            "права на папку storage\\backups і повтори. Пропустити копію (не рекомендовано): "
            "set BACKUP_BEFORE_MIGRATION=false") from exc
    apply_retention(directory, {"pre-migration": settings.backup_keep_pre_migration})
    print(f"Резервна копія бази перед міграцією ({current} -> {target}): {info.path}")


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {}) or {}
    url = get_url()
    section["sqlalchemy.url"] = url
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
                compare_type=True,
            )
            backup_before_migration(context.get_context(), connection, url)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        # release every pooled DBAPI connection even when a migration fails, so the
        # database file is not left locked (Windows: PermissionError, WinError 32)
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
