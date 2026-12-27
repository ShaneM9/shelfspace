import io
import re
import sqlite3
from contextlib import closing
from zipfile import ZipFile

import pytest
from PIL import Image
from sqlalchemy.exc import OperationalError

from build_server import build
from server import parse_args
from shelfspace import create_app
from shelfspace.backups import migrate_file
from shelfspace.config import data_directory
from shelfspace.editions import Edition
from shelfspace.models import db


@pytest.fixture
def make_app(tmp_path):
    apps = []

    def make(edition, directory=None):
        app = create_app({"TESTING": True, "DATA_DIR": directory or tmp_path / edition.value}, edition=edition)
        apps.append(app)
        return app

    yield make
    for app in apps:
        with app.app_context():
            db.engine.dispose()
        for handler in app.logger.handlers[:]:
            if str(getattr(handler, "baseFilename", "")).startswith(str(tmp_path)):
                handler.close()
                app.logger.removeHandler(handler)


def post(client, url, **data):
    token = re.search(rb'name="csrf-token" content="([^"]+)"', client.get("/home").data)[1].decode()
    return client.post(url, data={"csrf": token, **data})


def test_edition_boundaries(make_app, monkeypatch):
    monkeypatch.setenv("SHELFSPACE_TMDB_TOKEN", "test-secret-must-stay-server-side")
    desktop = make_app(Edition.DESKTOP)
    server = make_app(Edition.SERVER)
    with desktop.test_client() as client:
        assert b"Exit Shelfspace" in client.get("/home").data
        assert b"Server runtime" not in client.get("/about").data
        assert client.get("/health").json["application"] == "Shelfspace"
        called = []
        desktop.config["SHUTDOWN"] = lambda: called.append(True)
        assert post(client, "/exit").status_code == 200
        assert called

    with server.test_client() as client:
        assert b"Exit Shelfspace" not in client.get("/home").data
        assert b"Shelfspace: Server Edition" in client.get("/about").data
        assert client.get("/health").json["application"] == "Shelfspace: Server Edition"
        server.config["SHUTDOWN"] = lambda: pytest.fail("Server called the desktop shutdown hook")
        assert post(client, "/exit").status_code == 404
        assert client.get("/home", headers={"Host": "example.test"}).status_code == 400
        assert client.post("/settings/provider/tmdb", data={"enabled": "yes"}).status_code == 403
        assert client.post("/settings/provider/tmdb", headers={"Origin": "https://example.test"}).status_code == 403
        assert post(client, "/settings/provider/tmdb", action="remove").status_code == 403
        assert post(client, "/settings/provider/tmdb", token="injected").status_code == 403
        assert post(client, "/settings/provider/tmdb", enabled="yes").status_code == 302
        settings = client.get("/settings").data
        assert b"Configured" in settings
        assert b"test-secret-must-stay-server-side" not in settings
        assert b'name="client_secret"' not in settings
        assert b'name="token"' not in settings
        assert b"Remove credentials" not in settings

    capabilities = server.config["EDITION_PROFILE"].capabilities
    assert capabilities.collection == capabilities.analytics == capabilities.data_portability == "available"
    assert capabilities.server_administration == "available"
    assert capabilities.network_access == capabilities.user_authentication == "reserved"
    assert capabilities.media_server_integration == "available"
    assert capabilities.integrated_playback == capabilities.remote_playback == "reserved"


def test_runtime_configuration(tmp_path, monkeypatch):
    monkeypatch.delenv("SHELFSPACE_DATA_DIR", raising=False)
    monkeypatch.delenv("SHELFSPACE_HOST", raising=False)
    monkeypatch.delenv("SHELFSPACE_PORT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert data_directory() == tmp_path / "Shelfspace"
    assert data_directory(Edition.SERVER) == tmp_path / "Shelfspace SE"
    assert vars(parse_args([])) == {"host": "127.0.0.1", "port": 8766}
    assert vars(parse_args(["--host", "::1", "--port", "8090"])) == {"host": "::1", "port": 8090}
    for host in ("0.0.0.0", "::", "192.168.0.2"):
        monkeypatch.setenv("SHELFSPACE_HOST", host)
        with pytest.raises(SystemExit):
            parse_args([])
    assert parse_args(["--host", "127.0.0.1"]).host == "127.0.0.1"
    monkeypatch.delenv("SHELFSPACE_HOST")
    for port in ("0", "65536", "bad"):
        monkeypatch.setenv("SHELFSPACE_PORT", port)
        with pytest.raises(SystemExit):
            parse_args([])
    monkeypatch.setenv("SHELFSPACE_DATA_DIR", str(tmp_path / "profile"))
    assert data_directory(Edition.SERVER) == data_directory() == tmp_path / "profile"


def test_portable_backup_between_editions(make_app):
    desktop = make_app(Edition.DESKTOP).test_client()
    server = make_app(Edition.SERVER).test_client()
    items = {}
    for kind in ("game", "movie", "tv"):
        result = post(desktop, "/item/new", title=f"Transfer {kind}", kind=kind)
        assert result.status_code == 302
        items[kind] = result.location

    cover = io.BytesIO()
    Image.new("RGB", (30, 40), "purple").save(cover, "PNG")
    cover.seek(0)
    assert post(desktop, items["movie"] + "/artwork", image=(cover, "cover.png")).status_code == 302

    backup = post(desktop, "/settings/backup")
    assert backup.status_code == 200
    assert post(server, "/settings/restore", backup=(io.BytesIO(backup.data), "desktop.zip"), confirm="yes").status_code == 302
    backup.close()

    for kind, location in items.items():
        assert f"Transfer {kind}".encode() in server.get(f"/collection/owned/{kind}").data
        assert server.get(location).status_code == 200
    artwork = re.search(rb'/art/\d+', server.get(items["movie"]).data)[0].decode()
    assert server.get(artwork).mimetype == "image/webp"
    assert server.get("/analytics/stats").status_code == 200
    assert server.get("/analytics/fun").status_code == 200

    backup = post(server, "/settings/backup")
    assert backup.status_code == 200
    assert post(desktop, "/settings/restore", backup=(io.BytesIO(backup.data), "server.zip"), confirm="yes").status_code == 302
    backup.close()
    assert desktop.get(artwork).mimetype == "image/webp"


def test_startup_snapshots_old_data_and_refuses_unknown_revision(make_app, tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    database = profile / "shelfspace.sqlite3"
    with make_app(Edition.DESKTOP).app_context():
        migrate_file(database, "0005")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("INSERT INTO app_settings (key, value) VALUES ('currency', '\"EUR\"')")
        connection.commit()

    app = make_app(Edition.SERVER, profile)
    assert b"EUR" in app.test_client().get("/settings").data
    snapshot, = (profile / "backups").glob("pre-migration-*.sqlite3")
    with closing(sqlite3.connect(snapshot)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == ("0005",)
        assert connection.execute("SELECT value FROM app_settings WHERE key = 'currency'").fetchone() == ('"EUR"',)

    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == ("0011",)
        connection.execute("UPDATE alembic_version SET version_num = '9999'")
        connection.commit()
    with pytest.raises(RuntimeError, match="Unsupported Shelfspace database revision"):
        make_app(Edition.DESKTOP, profile)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == ("9999",)


def test_failed_upgrade_keeps_previous_schema(make_app, tmp_path):
    profile = tmp_path / "migration-conflict"
    profile.mkdir()
    database = profile / "shelfspace.sqlite3"
    with make_app(Edition.DESKTOP).app_context():
        migrate_file(database, "0005")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE INDEX ix_collection_items_progress_updated_at ON collection_items (id)")
        connection.commit()

    with pytest.raises(OperationalError, match="already exists"):
        make_app(Edition.SERVER, profile)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == ("0005",)
        assert not any(row[1] == "progress_percent" for row in connection.execute("PRAGMA table_info(collection_items)"))
        assert connection.execute("PRAGMA quick_check").fetchone() == ("ok",)
    assert len(list((profile / "backups").glob("pre-migration-*.sqlite3"))) == 1


def test_server_distribution(tmp_path):
    target = tmp_path / "server.zip"
    build(target)
    with ZipFile(target) as archive:
        names = set(archive.namelist())
        assert {"server.py", "SERVER_EDITION.md", "requirements-common.txt", "requirements-server.txt",
                "shelfspace/templates/home.html", "shelfspace/static/app.css", "migrations/versions/0006_progress.py"} <= names
        assert {"launcher.py", "Shelfspace.spec", "shelfspace/desktop_credentials.py", "requirements.txt"}.isdisjoint(names)
        assert b"keyring" not in archive.read("requirements-common.txt")
