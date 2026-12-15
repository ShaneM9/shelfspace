"""Preflight and snapshot an existing collection before a startup upgrade."""

import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from alembic.script import ScriptDirectory


def prepare_upgrade(database: Path, migrations: Path, backup_directory: Path) -> None:
    if not database.is_file() or database.stat().st_size == 0:
        return

    scripts = ScriptDirectory(str(migrations))
    head = scripts.get_current_head()
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as source:
        tables = {name for name, in source.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )}
        if not tables:
            return
        versions = source.execute("SELECT version_num FROM alembic_version").fetchall() if "alembic_version" in tables else []
        known = {script.revision for script in scripts.walk_revisions()}
        if len(versions) != 1 or versions[0][0] not in known:
            raise RuntimeError("Unsupported Shelfspace database revision. Open this collection with a compatible version.")
        if versions[0][0] == head:
            return

        with NamedTemporaryFile(prefix="pre-migration-", suffix=".sqlite3", dir=backup_directory, delete=False) as file:
            backup = Path(file.name)
        try:
            with closing(sqlite3.connect(backup)) as target:
                source.backup(target)
        except BaseException:
            backup.unlink(missing_ok=True)
            raise
