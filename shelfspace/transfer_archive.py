"""Shelfspace Transfer v1 ZIP validation and bounded streaming I/O."""

import hashlib
import json
import re
import shutil
import stat
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from PIL import Image

from .backups import ASSET_PATH, schema_head
from .editions import Edition
from .transfer_data import (ART_LIMIT, DATABASE_LIMIT, MAX_ENTRIES, MIB, SCHEMAS, TransferError,
                            check_schema, inspect_collection, inspect_database, normalise, prepare_collection)
from .snapshots import copy_database
from .version import version_for

ARCHIVE_LIMIT = 768 * MIB
EXPANDED_LIMIT = 2 * 1024 * MIB
MANIFEST_LIMIT = 4 * MIB
DIRECTORY_LIMIT = 8 * MIB
DB_NAME = "collection.sqlite3"
FORMAT = "shelfspace-transfer"
VERSION = 1
DIGEST = re.compile(r"[0-9a-f]{64}")
EXT_NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")
EXT_FILE = re.compile(r"extensions/([a-z][a-z0-9-]{0,62})/[a-z0-9][a-z0-9_-]{0,63}\.json")
RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])")


@dataclass(frozen=True)
class Entry:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Preview:
    manifest: dict
    counts: dict
    artwork_count: int
    size: int
    ignored_extensions: tuple
    staged_database: Entry


def require_space(location, size):
    if shutil.disk_usage(location).free < size:
        raise TransferError("There is not enough free space to complete Shelfspace Transfer.")


def stream_digest(source, expected_size, destination=None):
    hasher = hashlib.sha256()
    total = 0
    while chunk := source.read(MIB):
        total += len(chunk)
        if total > expected_size:
            raise TransferError("An archive entry exceeds its declared size.")
        hasher.update(chunk)
        if destination is not None:
            destination.write(chunk)
    if total != expected_size:
        raise TransferError("An archive entry has an incorrect size.")
    return hasher.hexdigest()


def file_entry(path, name):
    size = path.stat().st_size
    with path.open("rb") as source:
        return Entry(name, size, stream_digest(source, size))


def verify_artwork(path, data, *, decode=True):
    digest, size, width, height = data
    if path.is_symlink() or not path.is_file():
        raise TransferError("Required collection artwork is missing.")
    if path.stat().st_size != size or file_entry(path, "").sha256 != digest:
        raise TransferError("Collection artwork failed its checksum check.")
    if not decode:
        return
    with Image.open(path, formats=["WEBP"]) as image:
        if image.size != (width, height) or getattr(image, "n_frames", 1) != 1:
            raise TransferError("Collection artwork has invalid dimensions or frames.")
        image.load()


def archive_size(stream):
    stream.seek(0, 2)
    length = stream.tell()
    if not 22 <= length <= ARCHIVE_LIMIT:
        raise TransferError("Choose a .shelfspace archive up to 768 MiB.")
    # Bound the central directory before zipfile allocates it. Format 1 uses plain, single-disk ZIP.
    stream.seek(max(0, length - 42))
    footer = stream.read()
    signature, disk, dir_disk, disk_count, count, size, offset, comment = struct.unpack("<4s4H2IH", footer[-22:])
    if (signature != b"PK\x05\x06" or disk or dir_disk or comment or count != disk_count
            or not 2 <= count <= MAX_ENTRIES or size > DIRECTORY_LIMIT
            or offset + size != length - 22 or footer[:-22].startswith(b"PK\x06\x07")):
        raise TransferError("The ZIP directory is unsupported or exceeds the Transfer limits.")
    stream.seek(0)
    if stream.read(4) != b"PK\x03\x04":
        raise TransferError("The file does not begin with a ZIP entry.")
    return length


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise TransferError("The manifest contains duplicate fields.")
        result[key] = value
    return result


def parse_manifest(raw):
    try:
        manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise TransferError("The archive manifest is not valid UTF-8 JSON.") from error
    if (not isinstance(manifest, dict) or manifest.get("format") != FORMAT
            or type(manifest.get("version")) is not int or manifest["version"] != VERSION):
        raise TransferError("This Shelfspace Transfer format or version is unsupported.")
    if not isinstance(manifest.get("schema"), str) or manifest["schema"] not in SCHEMAS:
        raise TransferError("This archive uses an unsupported collection database revision.")
    if not isinstance(manifest.get("source_edition"), str) or manifest["source_edition"] not in {edition.value for edition in Edition}:
        raise TransferError("The archive has an invalid source edition.")
    if (not isinstance(manifest.get("source_version"), str)
            or not re.fullmatch(r"[0-9A-Za-z.+-]{1,64}", manifest["source_version"])):
        raise TransferError("The archive has an invalid application version.")
    date = manifest.get("created_at")
    if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", date):
        raise TransferError("The archive has an invalid export date.")
    try:
        datetime.fromisoformat(date.replace("Z", "+00:00"))
    except ValueError as error:
        raise TransferError("The archive has an invalid export date.") from error

    declared_extensions = manifest.get("extensions", [])
    if not isinstance(declared_extensions, list):
        raise TransferError("The archive has an invalid extension list.")
    ignored = {}
    for extension in declared_extensions:
        if (not isinstance(extension, dict) or not isinstance(extension.get("id"), str)
                or not EXT_NAME.fullmatch(extension["id"]) or RESERVED.fullmatch(extension["id"])
                or extension["id"] in ignored or type(extension.get("version")) is not int
                or not 0 < extension["version"] <= 2**31 - 1 or type(extension.get("required")) is not bool):
            raise TransferError("The archive has an invalid extension declaration.")
        if extension["required"]:
            raise TransferError("The archive requires an unsupported Shelfspace extension.")
        ignored[extension["id"]] = extension["version"]

    members = manifest.get("entries")
    if not isinstance(members, list) or not 1 <= len(members) < MAX_ENTRIES:
        raise TransferError("The archive has an invalid content list.")
    entries = {}
    for row in members:
        if (not isinstance(row, dict) or not isinstance(row.get("path"), str) or row["path"] in entries
                or type(row.get("size")) is not int or not isinstance(row.get("sha256"), str)
                or not DIGEST.fullmatch(row["sha256"])):
            raise TransferError("The archive contains a duplicate or invalid content declaration.")
        name = row["path"]
        if name == DB_NAME:
            limit = DATABASE_LIMIT
        elif name.startswith("artwork/") and ASSET_PATH.fullmatch(name[8:]):
            limit = ART_LIMIT
            if name.rsplit("/", 1)[1] != row["sha256"] + ".webp":
                raise TransferError("An artwork path disagrees with its checksum.")
        elif (match := EXT_FILE.fullmatch(name)) and match[1] in ignored and not RESERVED.fullmatch(name.split("/")[-1][:-5]):
            limit = MIB
        else:
            raise TransferError("The archive contains an unsupported or unsafe path.")
        if not 0 < row["size"] <= limit:
            raise TransferError("An archive entry exceeds its size limit.")
        entries[name] = Entry(name, row["size"], row["sha256"])
    if DB_NAME not in entries:
        raise TransferError("The archive is missing its collection database.")
    return manifest, entries, tuple(f"{key} (v{value})" for key, value in ignored.items())


def inspect_archive(upload, stage=None):
    size = archive_size(upload)
    with ZipFile(upload) as archive:
        members = archive.infolist()
        names = {item.filename.casefold() for item in members}
        if len(names) != len(members) or sum(item.file_size for item in members) > EXPANDED_LIMIT:
            raise TransferError("The archive has duplicate paths or exceeds the expanded size limit.")
        for item in members:
            mode = stat.S_IFMT(item.external_attr >> 16)
            if (mode not in {0, stat.S_IFREG} or item.is_dir() or item.orig_filename != item.filename
                    or item.external_attr & 0x400 or item.flag_bits & 1 or item.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                    or (item.file_size > MIB and item.file_size > 250 * max(item.compress_size, 1))):
                raise TransferError("The archive contains unsupported entries or excessive compression.")
        try:
            header = archive.getinfo("manifest.json")
        except KeyError as error:
            raise TransferError("The archive is missing manifest.json.") from error
        if not 0 < header.file_size <= MANIFEST_LIMIT:
            raise TransferError("The archive manifest exceeds its size limit.")
        manifest, entries, ignored = parse_manifest(archive.read(header))
        if {item.filename for item in members} != {"manifest.json", *entries}:
            raise TransferError("The archive contents do not match the manifest.")
        if stage is not None:
            require_space(stage, sum(entry.size for entry in entries.values()) + 3 * entries[DB_NAME].size + 16 * MIB)
        for name, entry in entries.items():
            info = archive.getinfo(name)
            if info.file_size != entry.size:
                raise TransferError("An archive entry disagrees with its declared size.")
            with archive.open(info) as source:
                if stage is not None and not name.startswith("extensions/"):
                    destination = stage / name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with destination.open("xb") as output:
                        actual = stream_digest(source, entry.size, output)
                else:
                    actual = stream_digest(source, entry.size)
            if actual != entry.sha256:
                raise TransferError("An archive entry failed its SHA-256 checksum check.")
    return manifest, entries, ignored, size


def stage_import(upload, stage):
    manifest, entries, ignored, size = inspect_archive(upload, stage)
    database = stage / DB_NAME
    assets, counts = prepare_collection(database, manifest["schema"], stage)
    expected = {f"artwork/{path}" for path in assets}
    if expected != {name for name in entries if name.startswith("artwork/")}:
        raise TransferError("The archive artwork does not match the collection database.")
    for path, data in assets.items():
        verify_artwork(stage / "artwork" / path, data)
    return Preview(manifest, counts, len(assets), size, ignored, file_entry(database, DB_NAME))


def build_archive(root, database, directory, edition):
    size = database.stat().st_size
    if size > DATABASE_LIMIT:
        raise TransferError("The collection database exceeds the Transfer limit.")
    require_space(directory, 4 * size + 16 * MIB)
    snapshot = directory / DB_NAME
    copy_database(database, snapshot)
    # Compare schema before changing any copied tables. Unexpected schema objects stay out of the archive.
    with inspect_database(snapshot) as db:
        check_schema(db, schema_head(), directory)
    normalise(snapshot, remove_orphans=True)
    assets, _ = inspect_collection(snapshot, schema_head(), directory)
    files = [(snapshot, file_entry(snapshot, DB_NAME))]
    for path, data in assets.items():
        source = root / path
        verify_artwork(source, data)
        files.append((source, Entry(f"artwork/{path}", data[1], data[0])))
    total = sum(entry.size for _, entry in files)
    if total > ARCHIVE_LIMIT - DIRECTORY_LIMIT:
        raise TransferError("The collection is too large for a single Transfer archive.")
    require_space(directory, total + DIRECTORY_LIMIT)
    manifest = {
        "format": FORMAT, "version": VERSION, "source_version": version_for(edition), "source_edition": edition.value,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "schema": schema_head(),
        "entries": [vars(entry) for _, entry in files], "extensions": [],
    }
    target = directory / "collection.shelfspace"
    with ZipFile(target, "w", ZIP_STORED, allowZip64=False) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=True))
        for path, entry in files:
            archive.write(path, entry.path)
    with target.open("rb") as upload:
        inspect_archive(upload)
    return target
