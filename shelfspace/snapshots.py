"""Shared SQLite online snapshot support for backup and transfer."""

import sqlite3
from contextlib import closing


def copy_database(source, destination):
    source_url = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source_url, uri=True, timeout=15)) as original, closing(
        sqlite3.connect(destination, timeout=15)
    ) as target:
        target.execute("PRAGMA synchronous=FULL")
        original.backup(target, pages=256)
