"""Recoverable activation for a validated Transfer collection."""

import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from pathlib import Path
from zipfile import ZipFile

from flask import current_app

from .analytics_storage import StorageAnalysis
from .backups import database_file, make_backup, schema_head
from .models import db
from .snapshots import copy_database
from .transfer_archive import DB_NAME, DIGEST, file_entry, require_space, stream_digest, verify_artwork
from .transfer_data import DATABASE_LIMIT, MIB, TransferError, check_integrity, inspect_collection, inspect_database

MARKER = "transfer-pending.json"
ROLLBACK = "transfer-rollback.sqlite3"
RECOVERY_NAME = re.compile(r"pre-transfer-[0-9a-f]{32}\.zip")


def durable_replace(source, destination):
    if os.name == "nt":
        import ctypes

        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        move.restype = ctypes.c_int
        if not move(str(source), str(destination), 0x1 | 0x8):  # Replace existing and write through.
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        source.replace(destination)
        for directory in {source.parent, destination.parent}:
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)


def sync_file(path):
    with path.open("r+b") as file:
        os.fsync(file.fileno())


def clear_marker(root):
    durable_replace(root / MARKER, root / "temporary" / "transfer-finished")
    try:
        (root / "temporary" / "transfer-finished").unlink(missing_ok=True)
    except OSError:
        pass


def recovery_database(archive_path, destination, digest=None):
    with ZipFile(archive_path) as archive:
        member = archive.getinfo("shelfspace.sqlite3")
        if not 0 < member.file_size <= DATABASE_LIMIT:
            raise TransferError("The pre-import recovery database exceeds the supported size.")
        with archive.open(member) as source, destination.open("wb") as output:
            actual = stream_digest(source, member.file_size, output)
    if digest is not None and actual != digest:
        raise TransferError("The pre-import recovery database failed verification.")
    with inspect_database(destination) as connection:
        check_integrity(connection, schema_head())
    return actual


def read_marker(marker):
    with marker.open("rb") as file:
        raw = file.read(1025)
    if len(raw) > 1024:
        raise TransferError("The interrupted Transfer marker is invalid.")
    record = json.loads(raw)
    if (not isinstance(record, dict) or not isinstance(record.get("backup"), str)
            or not RECOVERY_NAME.fullmatch(record["backup"]) or not isinstance(record.get("database_sha256"), str)
            or not DIGEST.fullmatch(record["database_sha256"])
            or ("local_sha256" in record and (not isinstance(record["local_sha256"], str)
                                             or not DIGEST.fullmatch(record["local_sha256"])))):
        raise TransferError("The interrupted Transfer marker is invalid.")
    return record


def recover_pending(root, database):
    """Roll back an interrupted activation before the app can open its collection."""
    marker = root / MARKER
    if not marker.exists():
        return None
    record = read_marker(marker)
    backup = root / "backups" / record["backup"]
    # The same path is reused after repeated interruptions to avoid accumulating large copies.
    rollback = root / "temporary" / ROLLBACK
    if not rollback.is_file() or file_entry(rollback, "").sha256 != record.get("local_sha256", record["database_sha256"]):
        recovery_database(backup, rollback, record["database_sha256"])
    else:
        with inspect_database(rollback) as connection:
            check_integrity(connection, schema_head())
    copy_database(rollback, database)
    with inspect_database(database) as connection:
        check_integrity(connection, schema_head())
    clear_marker(root)
    try:
        rollback.unlink(missing_ok=True)
    except OSError:
        pass
    return backup.name


def create_recovery(root, stage):
    landing = stage / "previous.zip"
    make_backup(landing)
    with ZipFile(landing) as archive:
        if archive.testzip() is not None:
            raise TransferError("The pre-import recovery backup failed verification.")
    old_db = stage / "previous.sqlite3"
    digest = recovery_database(landing, old_db)
    # The recovery ZIP is portable. Keep private integration state only in
    # the short-lived, separately verified rollback copy until activation commits.
    from .jellyfin import config
    if config():
        copy_database(database_file(), old_db)
    sync_file(old_db)
    durable_replace(old_db, root / "temporary" / ROLLBACK)
    backup = root / "backups" / f"pre-transfer-{uuid.uuid4().hex}.zip"
    sync_file(landing)
    durable_replace(landing, backup)
    return backup, digest


def write_marker(root, stage, backup, digest):
    temporary = stage / "pending.json"
    temporary.write_text(json.dumps({"backup": backup.name, "database_sha256": digest,
                                     "local_sha256": file_entry(root / "temporary" / ROLLBACK, "").sha256}), encoding="ascii")
    sync_file(temporary)
    durable_replace(temporary, root / MARKER)


def install_artwork(root, stage, artwork):
    for relative, expected in artwork.items():
        destination = root / relative
        if destination.exists() or destination.is_symlink():
            verify_artwork(destination, expected, decode=False)
            continue
        with (stage / "artwork" / relative).open("rb") as source, tempfile.NamedTemporaryFile(
            dir=stage, delete=False
        ) as output:
            temporary = Path(output.name)
            shutil.copyfileobj(source, output, MIB)
            output.flush()
            os.fsync(output.fileno())
        durable_replace(temporary, destination)


def check_activation(root, stage, preview):
    snapshot = stage / DB_NAME
    if file_entry(snapshot, DB_NAME) != preview.staged_database:
        raise TransferError("The staged collection changed. Validate the archive again.")
    assets, _ = inspect_collection(snapshot, schema_head(), stage)
    for relative, expected in assets.items():
        verify_artwork(stage / "artwork" / relative, expected, decode=False)

    selected = database_file()
    with inspect_database(selected) as live:
        previous_art_bytes = live.execute("SELECT COALESCE(SUM(size),0) FROM artwork_assets").fetchone()[0]
    # Budget for the verified backup, SQLite snapshots and WAL, and copied artwork.
    require_space(root, 3 * selected.stat().st_size + previous_art_bytes + 3 * preview.staged_database.size
                  + sum(asset[1] for asset in assets.values()) + 32 * MIB)
    return assets


def activate(root, stage, preview):
    assets = check_activation(root, stage, preview)
    database = database_file()
    backup, digest = create_recovery(root, stage)
    db.session.remove()
    db.engine.dispose()

    try:
        write_marker(root, stage, backup, digest)
        install_artwork(root, stage, assets)
        copy_database(stage / DB_NAME, database)
        with inspect_database(database) as connection:
            check_integrity(connection, schema_head())
        clear_marker(root)
    except (OSError, sqlite3.Error, TransferError) as error:
        if (root / MARKER).exists():
            try:
                recover_pending(root, database)
            except Exception:
                current_app.extensions["profile_access"].recovery_needed = True
                raise TransferError("Import stopped. Restart Shelfspace to recover the previous collection.") from error
        raise TransferError("Import could not finish. Your previous collection is intact.") from error
    finally:
        db.engine.dispose()
    try:
        (root / "temporary" / ROLLBACK).unlink(missing_ok=True)
    except OSError:
        pass
    current_app.extensions["providers"].clear()
    current_app.extensions["storage_analysis"] = StorageAnalysis(root)
    return backup.name
