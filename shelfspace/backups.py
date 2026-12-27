import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from contextlib import closing

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from flask import current_app

from .config import ROLES
from .models import db
from .provider_info import PROVIDERS
from .snapshots import copy_database

ASSET_PATH = re.compile(r"(?:%s)/[0-9a-f]{64}\.webp" % "|".join(ROLES.values()))
MAX_RESTORE = 8 * 1024 ** 3


MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
SUPPORTED_SCHEMAS = ("0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011")
SCHEMA_SQL = "SELECT type, name, tbl_name, sql FROM sqlite_schema"


def schema_head():
    return ScriptDirectory(str(MIGRATIONS)).get_current_head()


def migrate_file(path, target):
    config = Config(str(MIGRATIONS / "alembic.ini"))
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            config.attributes["connection"] = connection
            command.upgrade(config, target)
    finally:
        engine.dispose()



def database_file():
    return Path(db.engine.url.database)


def revision(connection):
    result = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    return result[0] if result else None


LOCAL_TABLES = ("jellyfin_matches", "jellyfin_media", "jellyfin_config")


def strip_local(connection):
    if revision(connection) >= "0011":
        connection.execute("PRAGMA secure_delete=ON")
        for table in LOCAL_TABLES:
            connection.execute(f"DELETE FROM {table}")


def portable_snapshot(path):
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        strip_local(connection)
        connection.commit()
        connection.execute("VACUUM")


def make_backup(destination):
    root = current_app.config["DATA_DIR"]
    with tempfile.TemporaryDirectory(dir=root / "temporary") as tmp:
        snapshot = Path(tmp) / "shelfspace.sqlite3"
        copy_database(database_file(), snapshot)
        portable_snapshot(snapshot)
        with closing(sqlite3.connect(snapshot)) as target:
            assets = list(target.execute("SELECT path, digest FROM artwork_assets"))
            version = revision(target)
            attributions = [
                {"field": field, "title_id": title_id, "provider": PROVIDERS[provider].name,
                 "source": url or PROVIDERS[provider].website, "license": PROVIDERS[provider].license,
                 "license_url": PROVIDERS[provider].license_url, "modified": "Normalized by Shelfspace"}
                for title_id, field, provider, url in target.execute(
                    "SELECT title_id, field, provider, source_url FROM provider_fields")
                if provider in PROVIDERS
            ]
            image_credits = {path: json.loads(credit) for path, credit in target.execute(
                "SELECT path, attribution FROM artwork_assets WHERE attribution IS NOT NULL") if credit}
        manifest = {"application": "Shelfspace", "format": 1, "schema": version,
                    "assets": {path: digest for path, digest in assets},
                    "metadata_attribution": attributions, "artwork_attribution": image_credits}
        with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
            archive.write(snapshot, snapshot.name)
            archive.writestr("manifest.json", json.dumps(manifest))
            for path, digest in assets:
                source_path = root / path
                if not ASSET_PATH.fullmatch(path) or not source_path.is_file():
                    raise ValueError("A referenced artwork file is missing.")
                with source_path.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                        raise ValueError("A referenced artwork file has changed.")
                archive.write(source_path, f"artwork/{path}")


def restore(upload, pre_restore):
    root = current_app.config["DATA_DIR"]
    with tempfile.TemporaryDirectory(dir=root / "temporary") as tmp, ZipFile(upload) as archive:
        folder = Path(tmp)
        files = archive.infolist()
        names = {entry.filename for entry in files}
        if len(names) != len(files) or sum(entry.file_size for entry in files) > MAX_RESTORE:
            raise ValueError("The backup contains duplicate paths or exceeds the restore limit.")
        if "manifest.json" not in names or archive.getinfo("manifest.json").file_size > 64 * 1024 ** 2:
            raise ValueError("The backup manifest is missing or invalid.")
        manifest = json.loads(archive.read("manifest.json"))
        if (not isinstance(manifest, dict) or manifest.get("application") != "Shelfspace"
                or manifest.get("format") != 1 or manifest.get("schema") not in SUPPORTED_SCHEMAS):
            raise ValueError("The backup uses an unsupported schema or format.")
        archive_schema = manifest["schema"]
        assets = manifest.get("assets")
        if not isinstance(assets, dict) or any(not ASSET_PATH.fullmatch(path) or
                not isinstance(digest, str) or path.rsplit("/", 1)[1] != digest + ".webp"
                for path, digest in assets.items()):
            raise ValueError("The backup contains invalid artwork paths.")
        if names != {"manifest.json", "shelfspace.sqlite3"} | {f"artwork/{path}" for path in assets}:
            raise ValueError("The contents of the backup do not match its manifest.")

        snapshot = folder / "shelfspace.sqlite3"
        with archive.open(snapshot.name) as source, snapshot.open("wb") as target:
            shutil.copyfileobj(source, target)
        expected_schema = database_file()
        if archive_schema != schema_head():
            expected_schema = folder / "expected.sqlite3"
            migrate_file(expected_schema, archive_schema)
        with closing(sqlite3.connect(expected_schema.resolve().as_uri() + "?mode=ro", uri=True)) as expected:
            expected_objects = set(expected.execute(SCHEMA_SQL))
        with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            source.execute("PRAGMA trusted_schema=OFF")
            source.execute("PRAGMA query_only=ON")
            # Reject imported schema objects before asking SQLite to inspect their contents.
            objects = source.execute(SCHEMA_SQL + " LIMIT ?", (len(expected_objects) + 1,))
            if set(objects) != expected_objects:
                raise ValueError("The backup database schema differs from this installation.")
            versions = source.execute("SELECT version_num FROM alembic_version LIMIT 2").fetchall()
            if versions != [(archive_schema,)] or source.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise ValueError("The backup database failed validation.")
            if source.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("The backup has invalid database references.")
            if dict(source.execute("SELECT path, digest FROM artwork_assets")) != assets:
                raise ValueError("The backup database and artwork manifest disagree.")
        if archive_schema != schema_head():
            migrate_file(snapshot, schema_head())
        for path, digest in assets.items():
            entry = archive.getinfo(f"artwork/{path}")
            if entry.file_size > 20 * 1024 * 1024:
                raise ValueError("The backup contains an oversized artwork file.")
            content = archive.read(entry)
            if hashlib.sha256(content).hexdigest() != digest:
                raise ValueError("The backup contains damaged artwork.")
            staged = folder / digest
            staged.write_bytes(content)

        portable_snapshot(snapshot)
        make_backup(pre_restore)
        for path, digest in assets.items():
            dest = root / path
            if not dest.exists():
                shutil.copyfile(folder / digest, dest)
            elif hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
                raise ValueError("Existing artwork conflicts with the backup.")
        db.session.remove()
        copy_database(snapshot, database_file())
        db.engine.dispose()
