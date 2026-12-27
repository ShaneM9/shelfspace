import hashlib
import io
import json
import re
import sqlite3
import stat
import subprocess
import sys
import threading
import warnings
from contextlib import closing
from dataclasses import replace
from itertools import product
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest
from PIL import Image

from shelfspace import create_app
from shelfspace.analytics import Analytics, Scope
from shelfspace.backups import migrate_file
from shelfspace.editions import Edition
from shelfspace.models import (CustomList, External, Format, Item, Membership, Override, Platform,
                               ProviderField, Setting, Title, Usage, db)
from shelfspace import transfer_activation, transfer_archive
from shelfspace.transfer_activation import MARKER
from shelfspace.transfer_archive import DB_NAME
from shelfspace.version import VERSIONS

TRANSFER = "/settings/transfer"
SECRET = "private-token-must-not-survive"


@pytest.fixture
def profiles(tmp_path):
    tracked = []

    def make(name, edition=Edition.DESKTOP):
        app = create_app({"DATA_DIR": tmp_path / name, "TESTING": True}, edition=edition)
        tracked.append(app)
        return app, app.test_client()

    yield make
    for app in tracked:
        with app.app_context():
            db.engine.dispose()
        for handler in app.logger.handlers[:]:
            if str(getattr(handler, "baseFilename", "")).startswith(str(tmp_path)):
                handler.close()
                app.logger.removeHandler(handler)


def submit(client, url, **fields):
    token = re.search(rb'name="csrf-token" content="([^"]+)"', client.get(TRANSFER).data)[1].decode()
    return client.post(url, data={"csrf": token, **fields})


def export(app, client):
    assert submit(client, TRANSFER + "/export").status_code == 303
    assert b"ready to download" in client.get(TRANSFER).data
    draft = app.extensions["transfer_export"]
    response = client.get(TRANSFER + "/download/" + draft.token)
    assert response.status_code == 200 and ".shelfspace" in response.headers["Content-Disposition"]
    data = response.data
    response.close()
    return data


def preview(app, client, payload):
    assert submit(client, TRANSFER + "/preview", archive=(io.BytesIO(payload), "test.shelfspace")).status_code == 303
    return app.extensions.get("transfer_import")


def entry(client, title, kind="movie", **fields):
    response = submit(client, "/item/new?" + ("kind=" + kind + "&status=" + fields.pop("status", "owned")),
                      title=title, **fields)
    assert response.status_code == 302
    return int(response.location.rsplit("/", 1)[-1])


def snapshot_rows(app):
    with app.app_context():
        return [tuple(row) for row in db.session.execute(db.text(
            "SELECT id,title_id,ownership_status,progress_percent,notes,favourite FROM collection_items ORDER BY id"
        ))]


def collection(app, client):
    owner = entry(client, "A game", "game", progress="Playing", progress_percent="42", notes="My note")
    movie = entry(client, "A film", purchase_url=f"https://example.com/movie?auth={SECRET}")
    tv = entry(client, "A series", "tv", progress="Watching", tv_scope="Season", tv_selection="2")
    assert submit(client, f"/item/{tv}/season-count", seasons="3").status_code == 302
    assert submit(client, f"/item/{tv}/seasons", number="3", progress="Watched").status_code == 302
    assert submit(client, f"/item/{tv}/seasons", number="3", edit="yes", episode_count="12", progress="Watched").status_code == 302
    wish = entry(client, "A wishlist film", status="wishlist")
    image = io.BytesIO()
    Image.new("RGB", (64, 80), "purple").save(image, "PNG")
    image.seek(0)
    assert submit(client, f"/item/{movie}/artwork", image=(image, "cover.png")).status_code == 302
    with app.app_context():
        game = db.session.get(Item, owner)
        art = db.session.get(Item, movie).cover
        art.attribution = {"provider": "Wikidata", "credit": "A creator", "source": "https://example.com/art",
                           "license": "CC BY", "license_url": "https://example.com/license", "token": SECRET}
        game.favourite = True
        game.platform = Platform(name="Custom platform", mappings={"igdb": 333, "token": SECRET})
        db.session.get(Item, movie).format = Format(name="Custom format")
        game.title.overrides.append(Override(field="storyline", value="Custom storyline"))
        game.title.game.storyline = "Custom storyline"
        game.title.provider_fields.append(ProviderField(field="franchise", provider="wikidata",
                                                        provider_id="Q123", source_url="https://wikidata.org/wiki/Q123"))
        game.title.external.append(External(provider="wikidata", provider_id="Q123", media_type="game",
                                           identifiers={"IMDb": "tt123456", "api_key": SECRET}))
        shelf = CustomList(name="Personal picks")
        shelf.memberships.append(Membership(item=game))
        db.session.add_all((shelf, Setting(key="currency", value="EUR"), Setting(key="tmdb_enabled", value=True),
                           Setting(key="motion", value=False), Setting(key="image_quality", value=53), Setting(key="provider_order_game", value=["wikidata", "igdb"]),
                           Setting(key="analytics_achievement:platform-18-10", value="2025-05-04T14:20:00+00:00"),
                           Setting(key="server_mount", value="C:/private/media"), Setting(key="api_token", value=SECRET),
                           Usage(provider="wikidata", last_status=SECRET, requests=10)))
        db.session.commit()
        return owner, movie, tv, wish, art.id


@pytest.mark.parametrize(("origin", "destination"), list(product(Edition, repeat=2)))
def test_complete_transfer(profiles, origin, destination, tmp_path, monkeypatch):
    monkeypatch.setitem(VERSIONS, "desktop", "0.4.1")
    monkeypatch.setitem(VERSIONS, "server", "0.8.0-rc.2")
    source, client = profiles("origin", origin)
    target, receiver = profiles("destination", destination)
    assert VERSIONS[origin].encode() in client.get("/about").data
    assert VERSIONS[destination].encode() in receiver.get("/about").data
    assert f"Shelfspace/{VERSIONS[origin]}" in source.extensions["providers"].adapters["wikidata"].user_agent
    owner, movie, tv, wish, art = collection(source, client)
    still = io.BytesIO()
    Image.new("RGB", (80, 64), "orange").save(still, "PNG")
    still.seek(0)
    assert submit(client, f"/item/{tv}/season/3/episode/1", title="Opening night", image=(still, "scene.png")).status_code == 302
    from shelfspace.season_artwork import save_picture
    with source.app_context():
        season, = db.session.get(Item, tv).seasons
        season.provider = "tvmaze"
        season.poster = "https://static.tvmaze.com/poster.jpg"
        poster_image = io.BytesIO()
        Image.new("RGB", (64, 84), "blue").save(poster_image, "PNG")
        poster_image.seek(0)
        save_picture(season, 0, season.poster, poster_image, {"image_quality": 82})
        db.session.commit()
    before_rows = snapshot_rows(source)
    entry(receiver, "Previous collection")
    with source.app_context():
        expected_analytics = Analytics(Scope()).overview()
    archive = export(source, client)
    assert export(source, client)
    assert snapshot_rows(source) == before_rows
    with source.app_context():
        assert db.session.get(Setting, "api_token").value == SECRET
        assert db.session.get(Usage, "wikidata").requests == 10
    with ZipFile(io.BytesIO(archive)) as verified:
        data = verified.read(DB_NAME)
        assert SECRET.encode() not in data and b"C:/private/media" not in data
        manifest = json.loads(verified.read("manifest.json"))
        assert manifest["source_edition"] == origin.value
        assert manifest["source_version"] == VERSIONS[origin]

    ready = preview(target, receiver, archive)
    assert ready.preview.counts == {"game": 1, "movie": 1, "tv": 1, "sports": 0, "music": 0, "wishlist": 1, "lists": 1}
    assert ready.preview.artwork_count == 4
    assert b"Archive validated" in receiver.get(TRANSFER).data
    assert b"Previous collection" in receiver.get("/home").data
    foreign = target.test_client()
    assert foreign.get(TRANSFER).data.find(b"Archive validated") < 0
    assert submit(foreign, TRANSFER + "/activate", token=ready.token, confirm="replace").status_code == 303
    assert submit(receiver, TRANSFER + "/activate", token=ready.token).status_code == 303
    assert b"Previous collection" in receiver.get("/home").data
    assert submit(receiver, TRANSFER + "/activate", token=ready.token, confirm="replace").status_code == 303
    assert b"Collection imported" in receiver.get(TRANSFER).data
    assert b"Previous collection" not in receiver.get("/home").data
    assert snapshot_rows(target) == before_rows
    episode_page = receiver.get(f"/item/{tv}/season/3").text
    assert "Opening night" in episode_page and 'class="provider-still" src="/art/' in episode_page
    with target.app_context():
        assert db.session.get(Item, owner).title.game.storyline == "Custom storyline"
        assert db.session.get(Item, owner).title.external[0].identifiers == {"IMDb": "tt123456"}
        assert db.session.get(Item, owner).title.provider_fields[0].source_url == "https://wikidata.org/wiki/Q123"
        assert db.session.get(Item, owner).platform.mappings == {"igdb": 333}
        assert db.session.get(Item, movie).format.name == "Custom format"
        assert db.session.get(Item, movie).purchase_url == "https://example.com/movie"
        assert db.session.get(Item, tv).television.selection == "2"
        season, = db.session.get(Item, tv).seasons
        assert (season.number, season.episode_count, season.progress) == (3, 12, "Watched")
        poster, = season.artwork
        assert poster.episode == 0 and receiver.get(f"/art/{poster.asset_id}").status_code == 200
        assert db.session.get(Item, wish).ownership_status == "wishlist"
        assert db.session.scalar(db.select(CustomList)).memberships[0].item_id == owner
        assert db.session.get(Setting, "currency").value == "EUR"
        assert db.session.get(Setting, "motion").value is False
        assert db.session.get(Setting, "image_quality").value == 53
        assert db.session.get(Setting, "analytics_achievement:platform-18-10").value.startswith("2025")
        assert db.session.get(Setting, "server_mount") is None
        assert db.session.get(Setting, "api_token") is None
        assert db.session.get(Usage, "wikidata") is None
        assert Analytics(Scope()).overview() == expected_analytics
    assert receiver.get(f"/art/{art}").data == client.get(f"/art/{art}").data
    assert receiver.get("/analytics/stats").status_code == 200
    assert receiver.get("/analytics/fun").status_code == 200
    backup, = (tmp_path / "destination" / "backups").glob("pre-transfer-*.zip")
    with ZipFile(backup) as recovery:
        assert recovery.testzip() is None
        assert b"Previous collection" in recovery.read("shelfspace.sqlite3")
    assert not ready.directory.exists()


def rebuild(payload, mutate=None, *, compression=ZIP_STORED, extra=()):
    with ZipFile(io.BytesIO(payload)) as archive:
        source = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(source.pop("manifest.json"))
    if mutate:
        mutate(manifest, source)
    output = io.BytesIO()
    with ZipFile(output, "w", compression) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for path, data in source.items():
            archive.writestr(path, data)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for name, data in extra:
                archive.writestr(name, data)
    return output.getvalue()


def attach(manifest, source, path, data):
    source[path] = data
    manifest["entries"].append({"path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})


def update_db(manifest, source, path):
    source[DB_NAME] = path.read_bytes()
    database = next(row for row in manifest["entries"] if row["path"] == DB_NAME)
    database.update(size=len(source[DB_NAME]), sha256=hashlib.sha256(source[DB_NAME]).hexdigest())


def test_archive_rejection_and_extensions(profiles, tmp_path):
    app, client = profiles("source")
    collection(app, client)
    payload = export(app, client)
    target, receiver = profiles("target")
    entry(receiver, "Preserve this")
    symlink = ZipInfo("extensions/example/link.json")
    symlink.create_system = 3
    symlink.external_attr = (stat.S_IFLNK | 0o777) << 16

    def optional(manifest, source):
        manifest["extensions"] = [{"id": "example", "version": 2, "required": False}]
        attach(manifest, source, "extensions/example/addition.json", b'{"hello":"world"}')

    def required(manifest, source):
        optional(manifest, source)
        manifest["extensions"][0]["required"] = True

    def compressed(manifest, source):
        optional(manifest, source)
        # The database's limit is high enough to reach the directory expansion-ratio check.
        data = b"\0" * (2 * 1024 * 1024)
        source[DB_NAME] = data
        manifest["entries"][0].update(size=len(data), sha256=hashlib.sha256(data).hexdigest())

    cases = [
        (b"plain text", b"Choose a .shelfspace archive"),
        (rebuild(payload, lambda m, s: m.update(version=2)), b"version is unsupported"),
        (rebuild(payload, lambda m, s: m.update(created_at="yesterday")), b"invalid export date"),
        (rebuild(payload, lambda m, s: m.update(schema="9999")), b"unsupported collection database revision"),
        (rebuild(payload, lambda m, s: m["entries"][0].update(sha256="0" * 64)), b"checksum check"),
        (rebuild(payload, lambda m, s: m["entries"][0].update(size=transfer_archive.DATABASE_LIMIT + 1)), b"size limit"),
        (rebuild(payload, lambda m, s: attach(m, s, "../outside", b"other")), b"unsafe path"),
        (rebuild(payload, lambda m, s: attach(m, s, "C:/Windows/config", b"other")), b"unsafe path"),
        (rebuild(payload, extra=[(DB_NAME, b"duplicate")]), b"duplicate paths"),
        (rebuild(payload, extra=[(DB_NAME.upper(), b"collision")]), b"duplicate paths"),
        (rebuild(payload, extra=[(symlink, b"../target")]), b"unsupported entries"),
        (rebuild(payload, lambda m, s: s.pop(next(name for name in s if name.startswith("artwork/")))),
         b"do not match the manifest"),
        (rebuild(payload, required), b"requires an unsupported"),
        (rebuild(payload, compressed, compression=ZIP_DEFLATED), b"excessive compression"),
    ]
    for data, message in cases:
        assert preview(target, receiver, data) is None
        assert message in receiver.get(TRANSFER).data
        assert not list((tmp_path / "target" / "temporary").glob("transfer-import-*"))

    ready = preview(target, receiver, rebuild(payload, optional))
    assert ready.preview.ignored_extensions == ("example (v2)",)
    assert not (ready.directory / "extensions").exists()
    assert submit(receiver, TRANSFER + "/cancel", token=ready.token).status_code == 303
    assert not ready.directory.exists()
    assert b"Preserve this" in receiver.get("/home").data


@pytest.mark.parametrize("revision", ["0004", "0005", "0006", "0007", "0008", "0009", "0010"])
def test_older_revisions_and_failed_migration(profiles, tmp_path, monkeypatch, revision):
    from shelfspace import transfer_data

    origin, client = profiles("source")
    target, receiver = profiles("target")
    entry(receiver, "Previous title")
    database = tmp_path / "old.sqlite3"
    with origin.app_context():
        migrate_file(database, revision)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("INSERT INTO media_titles(id, media_type, title) VALUES (50,'game','Vintage game')")
        connection.execute("INSERT INTO collection_items(id, title_id, ownership_status, progress) VALUES (60,50,'owned',?)",
                           ("Playing" if revision >= "0006" else "In progress",))
        connection.commit()

    def old_manifest(manifest, source):
        manifest["schema"] = revision
        update_db(manifest, source, database)

    archive = rebuild(export(origin, client), old_manifest)
    real_migrate = transfer_data.migrate_file

    def fail_migration(path, target_revision):
        if path.name == DB_NAME:
            raise sqlite3.OperationalError("simulated migration failure")
        return real_migrate(path, target_revision)

    with monkeypatch.context() as patch:
        patch.setattr(transfer_data, "migrate_file", fail_migration)
        assert preview(target, receiver, archive) is None
        assert b"Previous title" in receiver.get("/home").data
    ready = preview(target, receiver, archive)
    assert b"Updated in staging" in receiver.get(TRANSFER).data
    submit(receiver, TRANSFER + "/activate", token=ready.token, confirm="replace")
    with target.app_context():
        assert db.session.get(Item, 60).title.id == 50
        assert db.session.get(Item, 60).progress == "Playing"


@pytest.mark.parametrize("intrusion", [
    "CREATE TRIGGER unexpected AFTER INSERT ON app_settings BEGIN SELECT 1; END",
    "CREATE VIEW unexpected AS SELECT * FROM collection_items",
    "CREATE TABLE credential_cache (token TEXT)",
    """INSERT INTO app_settings VALUES ('accent', '"arbitrary"')""",
    """INSERT INTO app_settings VALUES ('client_secret', '"do not import"')""",
    "INSERT INTO provider_usage(provider, requests) VALUES ('wikidata', 1)",
    "INSERT INTO collection_items(id,title_id,ownership_status) VALUES (100,999,'owned')",
    "UPDATE collection_items SET added_at = 'bad date'",
])
def test_invalid_database_rejected(profiles, tmp_path, intrusion):
    app, client = profiles("source")
    entry(client, "Test title")
    payload = export(app, client)
    target, receiver = profiles("target")
    database = tmp_path / "mutated.sqlite3"
    with ZipFile(io.BytesIO(payload)) as archive:
        database.write_bytes(archive.read(DB_NAME))
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(intrusion)
        connection.commit()
    invalid = rebuild(payload, lambda manifest, source: update_db(manifest, source, database))
    assert preview(target, receiver, invalid) is None


def test_session_expiry_disk_space_and_missing_artwork(profiles, monkeypatch):
    app, client = profiles("source")
    _, _, _, _, art = collection(app, client)
    payload = export(app, client)
    target, receiver = profiles("target")

    with monkeypatch.context() as patch:
        patch.setattr(transfer_archive.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
        # The admission check runs before parsing the multipart stream.
        assert submit(receiver, TRANSFER + "/preview", archive=(io.BytesIO(payload), "test.shelfspace")).status_code == 507

    ready = preview(target, receiver, payload)
    target.extensions["transfer_import"] = replace(ready, expires=0)
    submit(receiver, TRANSFER + "/activate", token=ready.token, confirm="replace")
    assert b"expired" in receiver.get(TRANSFER).data
    assert not ready.directory.exists()

    with app.app_context():
        from shelfspace.models import Artwork
        selected = db.session.get(Artwork, art)
        (app.config["DATA_DIR"] / selected.path).unlink()
    submit(client, TRANSFER + "/export")
    assert b"Required collection artwork is missing" in client.get(TRANSFER).data
    assert client.get(TRANSFER + "/download/" + app.extensions["transfer_export"].token).status_code == 200


def test_changed_preview_and_concurrent_request(profiles, monkeypatch):
    source, client = profiles("origin")
    collection(source, client)
    payload = export(source, client)
    target, receiver = profiles("target")
    entry(receiver, "Previous copy")
    ready = preview(target, receiver, payload)
    with (ready.directory / DB_NAME).open("ab") as database:
        database.write(b"mutation")
    submit(receiver, TRANSFER + "/activate", token=ready.token, confirm="replace")
    assert b"staged collection changed" in receiver.get(TRANSFER).data
    assert b"Previous copy" in receiver.get("/home").data

    ready = preview(target, receiver, payload)
    inside = threading.Event()
    release = threading.Event()
    install = transfer_activation.install_artwork

    def pause(root, stage, assets):
        inside.set()
        assert release.wait(10)
        return install(root, stage, assets)

    monkeypatch.setattr(transfer_activation, "install_artwork", pause)
    result = []
    worker = threading.Thread(target=lambda: result.append(
        submit(receiver, TRANSFER + "/activate", token=ready.token, confirm="replace").status_code
    ))
    worker.start()
    try:
        assert inside.wait(10)
        other_browser = target.test_client()
        assert other_browser.get("/home").status_code == 503
        assert other_browser.post("/settings/restore").status_code == 503
        assert other_browser.get("/health").status_code == 200
    finally:
        release.set()
        worker.join(10)
    assert result == [303]
    assert b"A game" in receiver.get("/home").data


@pytest.mark.parametrize("boundary", ["after_backup", "after_marker", "after_artwork", "after_database", "after_commit"])
def test_hard_interruption_recovers(profiles, tmp_path, boundary):
    source, client = profiles("origin")
    collection(source, client)
    payload = tmp_path / "fixture.shelfspace"
    payload.write_bytes(export(source, client))
    target, receiver = profiles("target")
    entry(receiver, "Previous collection")
    script = """
import os, sys
from pathlib import Path
from shelfspace import create_app, transfer_activation as activation
from shelfspace.transfer_archive import stage_import

root, payload, boundary = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
app = create_app({"DATA_DIR": root})
stage = root / "temporary" / "transfer-import-interrupted"
stage.mkdir()
mapping = {"after_backup":"create_recovery", "after_marker":"write_marker", "after_artwork":"install_artwork",
           "after_database":"copy_database", "after_commit":"clear_marker"}
name = mapping[boundary]
original = getattr(activation, name)
def stop(*args):
    result = original(*args)
    os._exit(77)
setattr(activation, name, stop)
with app.app_context():
    with payload.open("rb") as file:
        candidate = stage_import(file, stage)
    activation.activate(root, stage, candidate)
"""
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path / "target"), str(payload), boundary],
                            capture_output=True, timeout=30)
    assert result.returncode == 77, result.stderr.decode()
    pending = tmp_path / "target" / MARKER
    assert pending.exists() is (boundary in {"after_marker", "after_artwork", "after_database"})
    restarted, browser = profiles("target")
    if boundary == "after_commit":
        assert b"A game" in browser.get("/home").data
        assert b"Previous collection" not in browser.get("/home").data
    else:
        assert b"Previous collection" in browser.get("/home").data
    if boundary in {"after_marker", "after_artwork", "after_database"}:
        assert b"recovered your previous collection" in browser.get(TRANSFER).data
    assert not pending.exists()
    assert not list((tmp_path / "target" / "temporary").glob("transfer-import-*"))


def test_larger_collection(profiles, tmp_path):
    import random
    from time import perf_counter

    from shelfspace.models import Artwork

    source, client = profiles("source", Edition.SERVER)
    target, receiver = profiles("target")
    rng = random.Random(42)
    root = tmp_path / "source"
    with source.app_context():
        titles = [dict(id=number, media_type=("game", "movie", "tv")[number % 3],
                       title=f"Synthetic title {number}", description="Representative collection notes. " * 12)
                  for number in range(1, 10_001)]
        db.session.execute(db.insert(Title), titles)
        db.session.execute(db.insert(Item), [dict(id=number, title_id=number, ownership_status="owned")
                                             for number in range(1, 10_001)])
        for number in range(1, 161):
            image = Image.frombytes("RGB", (256, 384), rng.randbytes(256 * 384 * 3))
            stream = io.BytesIO()
            image.save(stream, "WEBP", quality=82)
            data = stream.getvalue()
            digest = hashlib.sha256(data).hexdigest()
            relative = f"covers/{digest}.webp"
            (root / relative).write_bytes(data)
            db.session.add(Artwork(id=number, path=relative, digest=digest, role="cover",
                                   width=256, height=384, size=len(data)))
        db.session.flush()
        db.session.execute(db.update(Item).where(Item.id <= 160).values(cover_id=Item.id))
        db.session.commit()
    start_time = perf_counter()
    archive = export(source, client)
    exported = perf_counter()
    ready = preview(target, receiver, archive)
    checked = perf_counter()
    assert ready.preview.artwork_count == 160
    assert sum(ready.preview.counts[kind] for kind in ("game", "movie", "tv")) == 10_000
    submit(receiver, TRANSFER + "/activate", token=ready.token, confirm="replace")
    activated = perf_counter()
    assert len(snapshot_rows(target)) == 10_000
    print(f"10,000 titles plus 160 covers: {len(archive) / 2**20:.1f} MiB, "
          f"export {exported-start_time:.2f}s, preview {checked-exported:.2f}s, activate {activated-checked:.2f}s.")


def test_runtime_activation_error_rolls_back(profiles, monkeypatch, tmp_path):
    origin, client = profiles("origin")
    entry(client, "Incoming title")
    target, receiver = profiles("target")
    entry(receiver, "Original title")
    ready = preview(target, receiver, export(origin, client))
    copy = transfer_activation.copy_database

    def fail_after_copy(source, destination):
        copy(source, destination)
        if source.name == DB_NAME:
            raise sqlite3.OperationalError("write interrupted")

    monkeypatch.setattr(transfer_activation, "copy_database", fail_after_copy)
    submit(receiver, TRANSFER + "/activate", token=ready.token, confirm="replace")
    assert b"previous collection is intact" in receiver.get(TRANSFER).data
    assert b"Original title" in receiver.get("/home").data
    assert not (tmp_path / "target" / MARKER).exists()


def test_offline_app_cannot_open_a_running_profile(profiles, tmp_path):
    from shelfspace.instance import instance_lock

    profiles("existing")
    root = tmp_path / "existing"
    with instance_lock(root / "instance.lock") as acquired:
        assert acquired
        with pytest.raises(RuntimeError, match="Stop the running Shelfspace"):
            create_app({"DATA_DIR": root, "TESTING": True})
