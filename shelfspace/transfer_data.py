"""Sanitise machine-local state and validate the portable collection database."""

import ipaddress
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy import Boolean, Date, DateTime, Float, Integer, JSON, String

from .analytics_fun import ACHIEVEMENTS, PREFIX
from .backups import ASSET_PATH, SUPPORTED_SCHEMAS, migrate_file, schema_head
from .catalogue import SORTS
from .config import CATEGORY_LABELS, COLLECTIONS, ROLES
from .models import db as models
from .provider_info import DEFAULT_ORDERS

SCHEMAS = SUPPORTED_SCHEMAS
MIB = 1024 ** 2
DATABASE_LIMIT = 512 * MIB
ART_LIMIT = 20 * MIB
MAX_ENTRIES = 20_000
BOOLEAN_PREFS = frozenset("""
    ignore_title_article igdb_native_artwork tmdb_native_artwork confirm motion shelf_edges labels ratings
    formats hide_empty list_ownership keep_orphan_titles high_res backdrops screenshots
    igdb_enabled tmdb_enabled tvmaze_enabled wikidata_enabled libretro_enabled
""".split())
CHOICES = {
    "progress_indicators": {"both", "status", "bar", "hidden"},
    "blade_artwork": {"collage", "static", "minimal"},
    "startup": {"home", *COLLECTIONS, "wishlist", "lists"},
    "sort": SORTS,
    "view": {"shelf", "grid"},
    "cover_size": {"small", "medium", "large"},
}
PATTERNS = {"accent": r"#[0-9a-fA-F]{6}", "currency": r"[A-Z]{3}", "language": r"[a-z]{2}(?:-[A-Z]{2})?"}
NUMERIC_PREFS = {"image_quality": (50, 95), "screenshot_limit": (0, 10)}
# Only declared URL fields are rewritten. Collection notes remain user content.
URL_COLUMNS = (
    ("collection_items", "purchase_url"), ("artwork_assets", "source_url"),
    ("external_metadata", "source_url"), ("provider_fields", "source_url"),
)
ART_REFERENCES = """
    SELECT cover_id FROM collection_items UNION SELECT thumbnail_id FROM collection_items
    UNION SELECT cover_id FROM media_titles UNION SELECT thumbnail_id FROM media_titles
    UNION SELECT logo_id FROM platforms UNION SELECT cover_id FROM custom_lists
    UNION SELECT asset_id FROM title_artwork
"""
SCHEMA_QUERY = "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"


class TransferError(ValueError):
    pass


@contextmanager
def inspect_database(path):
    if path.stat().st_size > DATABASE_LIMIT:
        raise TransferError("The collection database exceeds the Transfer limit.")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16 * MIB)
        deadline = time.monotonic() + 60
        db.set_progress_handler(lambda: time.monotonic() >= deadline, 10_000)
        yield db
    finally:
        db.close()


def check_integrity(db, expected_revision):
    versions = db.execute("SELECT version_num FROM alembic_version LIMIT 2").fetchall()
    if versions != [(expected_revision,)] or db.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",):
        raise TransferError("The collection database failed its integrity or revision check.")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise TransferError("The collection database has broken references.")


def check_values(connection):
    # SQLite column affinities alone do not prevent BLOBs, malformed dates or invalid JSON.
    for table in models.metadata.sorted_tables:
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table.name})")}
        invalid = []
        for column in table.columns:
            if column.name not in columns:
                continue  # A supported older revision can have fewer columns.
            name = f'"{column.name}"'
            kind = column.type
            if isinstance(kind, JSON):
                valid = f"typeof({name}) IN ('text', 'integer', 'real') AND json_valid({name})"
            elif isinstance(kind, Boolean):
                valid = f"typeof({name}) = 'integer' AND {name} IN (0, 1)"
            elif isinstance(kind, Integer):
                valid = f"typeof({name}) = 'integer'"
            elif isinstance(kind, Float):
                valid = f"typeof({name}) IN ('integer', 'real') AND abs({name}) <= 1.7976931348623157e308"
            elif isinstance(kind, DateTime):
                valid = f"typeof({name}) = 'text' AND datetime({name}) IS NOT NULL"
            elif isinstance(kind, Date):
                valid = f"typeof({name}) = 'text' AND date({name}) IS NOT NULL"
            elif isinstance(kind, String):
                valid = f"typeof({name}) = 'text'"
            else:
                continue
            invalid.append(f"({name} IS NOT NULL AND NOT ({valid}))")
        if invalid and connection.execute(f"SELECT 1 FROM {table.name} WHERE {' OR '.join(invalid)} LIMIT 1").fetchone():
            raise TransferError("The collection contains values Shelfspace cannot read.")


def check_schema(db, expected_revision, scratch):
    expected = scratch / f"expected-{expected_revision}.sqlite3"
    if not expected.exists():
        migrate_file(expected, expected_revision)
    with inspect_database(expected) as reference:
        reference_objects = reference.execute(SCHEMA_QUERY).fetchall()
    if db.execute(SCHEMA_QUERY + " LIMIT ?", (len(reference_objects) + 1,)).fetchall() != reference_objects:
        raise TransferError("The collection database does not match the expected Shelfspace schema.")
    check_integrity(db, expected_revision)
    check_values(db)
    if db.execute("SELECT 1 FROM media_titles WHERE media_type NOT IN ('game','movie','tv','sports','music') LIMIT 1").fetchone():
        raise TransferError("The collection has an unsupported media category.")
    if expected_revision >= "0010":
        from .categories import category_name
        for kind, name, key in db.execute("SELECT media_type, name, name_key FROM collection_categories"):
            if kind not in CATEGORY_LABELS or category_name(name) != (name, key):
                raise TransferError("Invalid collection category.")
        if db.execute("""SELECT 1 FROM item_categories m JOIN collection_categories c ON c.id=m.category_id
                          JOIN collection_items i ON i.id=m.item_id JOIN media_titles t ON t.id=i.title_id
                          WHERE t.media_type<>c.media_type LIMIT 1""").fetchone():
            raise TransferError("A category belongs to a different collection.")
        if db.execute("""SELECT 1 FROM external_metadata e JOIN media_titles t ON t.id=e.title_id
                          WHERE (t.media_type IN ('sports','music')
                                 AND e.media_type NOT IN (t.media_type||':movie', t.media_type||':tv'))
                             OR (t.media_type NOT IN ('sports','music') AND e.media_type LIKE '%:%') LIMIT 1""").fetchone():
            raise TransferError("A provider link belongs to a different collection.")
        if db.execute("""SELECT 1 FROM custom_lists WHERE origin_kind NOT IN ('sports','music') LIMIT 1""").fetchone():
            raise TransferError("Invalid list collection.")
    if db.execute("SELECT 1 FROM collection_items WHERE ownership_status NOT IN ('owned','wishlist') LIMIT 1").fetchone():
        raise TransferError("The collection has an unsupported ownership status.")


MILESTONES = {PREFIX + row[0] for row in ACHIEVEMENTS}
DYNAMIC_MILESTONE = re.compile(
    r"analytics_achievement:(?:platform-[1-9][0-9]*-(?:10|25|50|100|250)"
    r"|family-(?:nintendo|playstation|sega|xbox|classic|pc)-(?:25|50|100))"
)


def setting_valid(key, value):
    if key in BOOLEAN_PREFS:
        return type(value) is bool
    if key in CHOICES:
        return isinstance(value, str) and value in CHOICES[key]
    if key in PATTERNS:
        return isinstance(value, str) and re.fullmatch(PATTERNS[key], value) is not None
    if key in NUMERIC_PREFS:
        low, high = NUMERIC_PREFS[key]
        return type(value) is int and low <= value <= high
    if key.startswith("provider_order_"):
        supported = DEFAULT_ORDERS.get(key.removeprefix("provider_order_"))
        return (supported is not None and isinstance(value, list)
                and all(isinstance(name, str) and name in supported for name in value)
                and len(value) == len(set(value)))
    if (key in MILESTONES or DYNAMIC_MILESTONE.fullmatch(key)) and isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\+00:00|Z)", value):
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False
        return True
    return False


def decode_setting(encoded):
    # SQLite NUMERIC affinity may return JSON numbers as native scalars.
    return encoded if type(encoded) in {int, float} else json.loads(encoded)


def preferences_to_remove(db):
    for key, encoded in db.execute("SELECT key, CASE WHEN length(value) <= 8192 THEN value END FROM app_settings"):
        try:
            value = decode_setting(encoded)
        except (ValueError, TypeError, RecursionError):
            yield key
        else:
            if not setting_valid(key, value):
                yield key


def portable_url(value):
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if (parts.scheme not in {"http", "https"} or not host or "." not in host
                or parts.username or parts.password or host.endswith((".local", ".localhost"))):
            return None
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            if not ip.is_global:
                return None
        return parts._replace(query="", fragment="").geturl()
    except (ValueError, TypeError):
        return None


def known_fields(value, fields):
    data = value if isinstance(value, dict) else {}
    return {key: data[key] for key in fields if key in data}


def public_credit(value):
    credit = known_fields(value, ("provider", "source", "credit", "license", "license_url", "modified"))
    for key in ("source", "license_url"):
        if key in credit:
            credit[key] = portable_url(credit[key]) if isinstance(credit[key], str) and credit[key] else None
    return {key: item for key, item in credit.items() if item is None or isinstance(item, str)}


def external_ids(value):
    identifiers = known_fields(value, ("IMDb", "TMDB movie", "TMDB TV", "IGDB"))
    return {key: identifier for key, identifier in identifiers.items()
            if isinstance(identifier, str) and re.fullmatch(r"(?:tt)?[0-9]{1,20}", identifier)}


def platform_mapping(value):
    identifier = value.get("igdb") if isinstance(value, dict) else None
    return {"igdb": identifier} if type(identifier) is int and identifier > 0 else {}


def records(value, fields):
    return [known_fields(row, fields) for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def public_links(value):
    return ([url for link in value if isinstance(link, str) and (url := portable_url(link))]
            if isinstance(value, list) else [])


def clean_episode_data(db):
    from .providers import image_url_allowed

    def clean_image(value):
        return value if isinstance(value, str) and image_url_allowed(value) else None

    for key, poster, raw in db.execute("SELECT rowid, poster, episodes FROM tv_seasons"):
        episodes = decode_setting(raw) if raw is not None else None
        if episodes is not None:
            episodes = records(episodes, ("title", "summary", "number", "image"))
            for entry in episodes:
                entry["image"] = clean_image(entry.get("image"))
        db.execute("UPDATE tv_seasons SET poster=?, episodes=? WHERE rowid=?",
                   (clean_image(poster), json.dumps(episodes) if episodes is not None else None, key))


def art_references(connection):
    references = ART_REFERENCES
    if connection.execute("PRAGMA table_info(tv_season_edits)").fetchone():
        references += " UNION SELECT image_id FROM tv_season_edits"
    if connection.execute("PRAGMA table_info(tv_season_artwork)").fetchone():
        references += " UNION SELECT asset_id FROM tv_season_artwork"
    return references


def normalise(path, *, remove_orphans=False):

    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA foreign_keys=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16 * MIB)
        deadline = time.monotonic() + 60
        db.set_progress_handler(lambda: time.monotonic() >= deadline, 10_000)
        if db.execute("SELECT COUNT(*) FROM app_settings").fetchone()[0] > 100_000:
            raise TransferError("The collection has too many settings for one Transfer archive.")
        db.executemany("DELETE FROM app_settings WHERE key=?", [(key,) for key in preferences_to_remove(db)])
        db.execute("DELETE FROM provider_usage")
        from .backups import strip_local
        strip_local(db)
        for table, column in URL_COLUMNS:
            for identifier, link in db.execute(f"SELECT rowid, {column} FROM {table} WHERE {column} IS NOT NULL"):
                safe = portable_url(link)
                if safe != link:
                    db.execute(f"UPDATE {table} SET {column}=? WHERE rowid=?", (safe, identifier))
        if db.execute("PRAGMA table_info(tv_seasons)").fetchone():
            clean_episode_data(db)
        transforms = (
            ("game_details", "links", public_links),
            ("game_details", "platform_releases", lambda value: records(value, ("platform", "date"))),
            ("tv_details", "season_info", lambda value: records(value, ("name", "season_number", "air_date", "episode_count"))),
            ("artwork_assets", "attribution", public_credit),
            ("external_metadata", "identifiers", external_ids),
            ("platforms", "mappings", platform_mapping),
        )
        for table, column, transform in transforms:
            for identifier, encoded in db.execute(f"SELECT rowid, {column} FROM {table} WHERE {column} IS NOT NULL"):
                value = decode_setting(encoded)
                if value is not None and (portable := transform(value)) != value:
                    db.execute(f"UPDATE {table} SET {column}=? WHERE rowid=?", (json.dumps(portable), identifier))
        if remove_orphans:
            db.execute(f"DELETE FROM artwork_assets WHERE id NOT IN ({art_references(db)} EXCEPT SELECT NULL)")
        db.commit()
        db.execute("VACUUM")


def read_artwork(db):
    assets = {}
    total_pixels = 0
    for path, digest, role, size, width, height in db.execute(
        f"SELECT path, digest, role, size, width, height FROM artwork_assets LIMIT {MAX_ENTRIES}"
    ):
        if (not isinstance(path, str) or not ASSET_PATH.fullmatch(path)
                or path != f"{ROLES.get(role)}/{digest}.webp"
                or type(size) is not int or not 0 < size <= ART_LIMIT
                or type(width) is not int or type(height) is not int or not (0 < width <= 1600 and 0 < height <= 1600)):
            raise TransferError("The collection contains an invalid artwork record.")
        total_pixels += width * height
        if total_pixels > 4_000_000_000:
            raise TransferError("The collection artwork exceeds the Transfer pixel limit.")
        assets[path] = (digest, size, width, height)
    if len(assets) >= MAX_ENTRIES:
        raise TransferError("The collection has too many artwork files for one Transfer archive.")
    return assets


def inspect_collection(path, revision, scratch):
    with inspect_database(path) as db:
        check_schema(db, revision, scratch)
        from .backups import LOCAL_TABLES
        if revision >= "0011" and any(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in LOCAL_TABLES):
            raise TransferError("The archive contains installation-specific integration data.")
        if next(preferences_to_remove(db), None) is not None or db.execute("SELECT 1 FROM provider_usage LIMIT 1").fetchone():
            raise TransferError("The archive contains invalid preferences or non-portable settings.")
        if db.execute(f"SELECT 1 FROM artwork_assets WHERE id NOT IN ({art_references(db)} EXCEPT SELECT NULL) LIMIT 1").fetchone():
            raise TransferError("The archive contains unreferenced artwork.")
        counts = dict.fromkeys(COLLECTIONS, 0)
        counts.update(db.execute("""SELECT media_type, COUNT(*) FROM collection_items JOIN media_titles
                                    ON media_titles.id=collection_items.title_id
                                    WHERE ownership_status='owned' GROUP BY media_type"""))
        counts["wishlist"] = db.execute("SELECT COUNT(*) FROM collection_items WHERE ownership_status='wishlist'").fetchone()[0]
        counts["lists"] = db.execute("SELECT COUNT(*) FROM custom_lists").fetchone()[0]
        return read_artwork(db), counts


def prepare_collection(path, revision, scratch):
    inspect_collection(path, revision, scratch)
    if revision != schema_head():
        migrate_file(path, schema_head())
    # Remove discarded pages, operational history and any non-portable URL components.
    normalise(path)
    return inspect_collection(path, schema_head(), scratch)
