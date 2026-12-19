import io
import re
from pathlib import Path
from zipfile import ZipFile

import pytest
import requests
from alembic import command
from alembic.config import Config
from PIL import Image
from sqlalchemy import select

from shelfspace import create_app
from shelfspace.models import Artwork, CustomList, External, Format, Item, Membership, Platform, Setting, Title, db
from shelfspace.providers import Gate, Transport, image_url_allowed, retry_delay


@pytest.fixture
def app(tmp_path):
    result = create_app({"TESTING": True, "DATA_DIR": tmp_path})
    yield result
    with result.app_context():
        db.engine.dispose()
    for handler in result.logger.handlers[:]:
        if str(getattr(handler, "baseFilename", "")).startswith(str(tmp_path)):
            handler.close()
            result.logger.removeHandler(handler)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def submit(client):
    page = client.get("/home")
    token = re.search(rb'name="csrf-token" content="([^"]+)"', page.data)[1].decode()

    def post(url, data=None, **kwargs):
        return client.post(url, data={"csrf": token, **(data or {})}, **kwargs)
    return post


def image(color):
    stream = io.BytesIO()
    Image.new("RGBA", (400, 600), color).save(stream, "PNG")
    stream.seek(0)
    return stream


def add(submit, title, kind="movie", **kwargs):
    response = submit("/item/new", {"title": title, "kind": kind, **kwargs})
    assert response.status_code == 302, response.get_data(as_text=True)
    return response.location


def identifier(location):
    return int(location.rsplit("/", 1)[-1])


def test_initialise_and_migrate(app, client):
    with app.app_context():
        assert db.session.scalar(select(Platform).where(Platform.name == "Dreamcast")) is None
        assert len(db.session.scalars(select(Platform)).all()) == 35
        assert db.session.scalar(db.text("PRAGMA foreign_keys")) == 1
        assert db.session.scalar(db.text("PRAGMA journal_mode")) == "wal"
        assert db.session.scalar(db.text("SELECT version_num FROM alembic_version")) == "0009"
    assert client.get("/health").json["application"] == "Shelfspace"
    assert client.get("/settings").status_code == 200
    restarted = create_app({"TESTING": True, "DATA_DIR": app.config["DATA_DIR"]})
    with restarted.app_context():
        assert len(db.session.scalars(select(Platform)).all()) == 35
        db.engine.dispose()
    config = Config(str(Path("migrations/alembic.ini").resolve()))
    with app.app_context():
        command.upgrade(config, "head")
        command.check(config)


def test_manual_edit_formats_platforms_and_duplicates(app, client, submit):
    with app.app_context():
        ps = db.session.scalar(select(Platform).where(Platform.name == "PlayStation")).id
        dvd = db.session.scalar(select(Format).where(Format.name == "DVD")).id
        vhs = db.session.scalar(select(Format).where(Format.name == "VHS")).id
    game = add(submit, "Europa", "game", platform_id=ps)
    movie = add(submit, "Cities Below", format_id=dvd, release_year=1986)
    other = add(submit, "Cities Below", format_id=vhs, edition="Rental", release_year=1986)
    tv = add(submit, "Weather Station", "tv")
    assert submit("/item/new", {"title": "Europa", "kind": "game", "platform_id": ps}).status_code == 422
    add(submit, "Europa", "game", platform_id=ps, confirm_duplicate="yes")
    assert submit(movie + "/edit", {"title": "The Cities Below", "edition": "Special",
                                   "notes": "My copy", "genres": "Drama, Science Fiction",
                                   "personal_rating": "4.5", "purchase_price_minor_units": "8.99"}).status_code == 302
    assert submit(tv + "/edit", {"tv_scope": "Complete series", "tv_selection": "Seasons 1–3"}).status_code == 302
    assert b"Seasons" in client.get(tv).data
    assert b"The Cities Below" in client.get(other).data
    assert b"Cities Below" in client.get(f"/collection/owned/movie?format={vhs}&sort=genre").data
    assert b"Rental" not in client.get(f"/collection/owned/movie?format={dvd}").data
    assert b"Europa" in client.get(f"/collection/owned/game?platform={ps}").data
    assert submit(f"/settings/platform/{ps}", {"name": "PlayStation", "position": 0, "ratio": 1}).status_code == 302
    assert b"Europa" not in client.get("/collection/owned/game").data
    assert client.get(game).status_code == 200
    with app.app_context():
        record = db.session.get(Item, identifier(movie))
        assert record.purchase_price_minor_units == 899
        assert record.notes == "My copy"
        assert record.title_id == db.session.get(Item, identifier(other)).title_id


def test_lists_and_wishlist_transition(app, client, submit):
    game = add(submit, "Wanted game", "game", status="wishlist", notes="Keep this", edition="Desired")
    movie = add(submit, "Owned movie")
    result = submit("/lists/new", {"name": "Mixed shelf", "description": "Cross-media"})
    list_id = identifier(result.location)
    for entry in (game, movie):
        assert submit(entry + "/lists", {"list_id": list_id}).status_code == 302
    assert b"Wanted game" in client.get(result.location).data
    assert b"Owned movie" in client.get(result.location).data
    assert client.get(game + "/move").status_code == 200
    assert submit(game + "/move", {"edition": "Purchased", "purchase_price_minor_units": "10.00"}).status_code == 302
    assert b"Wanted game" not in client.get("/collection/wishlist/game").data
    assert b"Wanted game" in client.get("/collection/owned/game").data
    assert b"Keep this" in client.get(game).data
    assert b"Wanted game" in client.get(result.location).data
    assert submit(game + "/lists", {"list_id": list_id, "action": "remove"}).status_code == 302
    assert b"Wanted game" not in client.get(result.location).data
    assert submit(f"/lists/{list_id}/duplicate").status_code == 302
    assert submit(f"/lists/{list_id}/delete").status_code == 302
    assert client.get(movie).status_code == 200


def test_artwork_reference_and_invalid_upload(app, client, submit):
    first = add(submit, "Artwork title")
    second = add(submit, "Another title")
    for item in (first, second):
        submit(item + "/artwork", {"image": (image("#bada55"), "cover.png")})
    result = submit("/lists/new", {"name": "Art shelf"})
    list_id = identifier(result.location)
    submit(first + "/lists", {"list_id": list_id})
    submit(f"/lists/{list_id}/edit", {"name": "Art shelf", "cover_item": identifier(first)})
    with app.app_context():
        cover = db.session.get(Item, identifier(first)).cover_id
        assert cover == db.session.get(Item, identifier(second)).cover_id
        assert db.session.get(CustomList, list_id).cover_id == cover
    submit(first + "/artwork", {"image": (image("#ff0000"), "replacement.png")})
    response = submit(first + "/artwork", {"image": (io.BytesIO(b"<svg/>"), "invalid.svg")}, follow_redirects=True)
    assert b"valid image" in response.data
    submit(second + "/delete")
    assert client.get(f"/art/{cover}").status_code == 200
    submit(f"/lists/{list_id}/delete")
    assert client.get(f"/art/{cover}").status_code == 404
    with app.app_context():
        assert len(db.session.scalars(select(Artwork)).all()) == 2


def test_provider_confirmation_refresh_and_failure(app, client, submit, monkeypatch):
    service = app.extensions["providers"]
    adapter = service.adapters["tmdb"]
    with app.app_context():
        db.session.merge(Setting(key="tmdb_enabled", value=True))
        db.session.commit()
    calls = []
    remote = {"title": "Provider movie", "description": "Initial", "director": "Test Director"}

    def search(*args):
        return [{"id": "8", "title": remote["title"], "type": "movie", "thumb": None}]

    def details(*args):
        calls.append(args)
        return remote.copy(), {"cover": "https://image.tmdb.org/t/p/w780/cover.jpg"}, "https://www.themoviedb.org/movie/8"

    monkeypatch.setattr(adapter, "search", search)
    monkeypatch.setattr(adapter, "details", details)
    monkeypatch.setattr(service, "download", lambda *args: image("#654321"))
    result = client.get("/api/metadata/search?kind=movie&provider=tmdb&q=Provider").json["results"][0]
    assert not calls
    assert submit("/item/new", {"title": "Provider movie", "kind": "movie", "selection": "invalid"}).status_code == 422
    item = add(submit, "Provider movie", selection=result["selection"])
    assert len(calls) == 1
    with app.app_context():
        assert db.session.scalar(select(External)).provider_id == "8"
        assert db.session.get(Item, identifier(item)).title.cover_id
    submit(item + "/edit", {"description": "My own description", "notes": "Personal notes"})
    remote.update(description="Remote changed", director="New Director")
    metadata = client.get(item + "/metadata")
    assert b"Manually edited" in metadata.data
    token = re.search(rb'name="preview" value="([^"]+)"', metadata.data)[1].decode()
    assert submit(item + "/metadata", {"preview": token, "field": "director"}).status_code == 302
    result = client.get(item).data
    assert b"My own description" in result and b"New Director" in result and b"Personal notes" in result
    from shelfspace.providers import ProviderError

    def fail(*args):
        raise ProviderError("Offline test")

    monkeypatch.setattr(adapter, "search", fail)
    assert client.get("/api/metadata/search?kind=movie&provider=tmdb&q=offline").status_code == 502
    assert client.get(item).status_code == 200


def test_rate_and_retry(app, monkeypatch):
    moment = [0.0]
    sleeps = []
    from shelfspace import providers

    def sleep(delay):
        sleeps.append(delay)
        moment[0] += delay

    monkeypatch.setattr(providers.time, "monotonic", lambda: moment[0])
    monkeypatch.setattr(providers.time, "sleep", sleep)
    gate = Gate(5, 2)
    with gate:
        pass
    with gate:
        pass
    assert sleeps == [0, .2]
    assert retry_delay("5", 0) == 5
    assert image_url_allowed("https://image.tmdb.org/t/p/w500/cover.jpg")
    assert not image_url_allowed("https://image.tmdb.org@127.0.0.1/test")

    class Response:
        headers = {"Retry-After": "1"}

        def __init__(self, code):
            self.status_code = code

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def iter_content(self, _):
            yield b'{"ok":true}'

    replies = iter([Response(429), Response(200)])
    monkeypatch.setattr(requests, "request", lambda *args, **kwargs: next(replies))
    with app.app_context():
        assert Transport("tmdb", 5, 2).request("GET", "https://api.themoviedb.org/3/configuration") == {"ok": True}
    assert 1 in sleeps


def test_backup_restore_and_traversal(app, client, submit):
    original = add(submit, "Original collection")
    submit(original + "/artwork", {"image": (image("#123456"), "cover.png")})
    response = submit("/settings/backup")
    backup = response.data
    assert response.status_code == 200
    response.close()
    with ZipFile(io.BytesIO(backup)) as archive:
        assert "manifest.json" in archive.namelist()
        assert any(path.startswith("artwork/covers/") for path in archive.namelist())
    add(submit, "Added after backup")
    assert submit("/settings/restore", {"backup": (io.BytesIO(backup), "backup.zip"), "confirm": "yes"}).status_code == 302
    assert b"Added after backup" not in client.get("/home").data
    assert b"Original collection" in client.get(original).data
    with app.app_context():
        assert list((app.config["DATA_DIR"] / "backups").glob("pre-restore-*.zip"))
    tampered = io.BytesIO(backup)
    with ZipFile(tampered, "a") as archive:
        archive.writestr("../escape.txt", "invalid")
    tampered.seek(0)
    result = submit("/settings/restore", {"backup": (tampered, "tampered.zip"), "confirm": "yes"}, follow_redirects=True)
    assert b"could not be restored" in result.data
    assert not (app.config["DATA_DIR"].parent / "escape.txt").exists()


def test_request_security(client, submit):
    assert client.post("/item/new", data={"title": "No token"}).status_code == 403
    assert submit("/item/new", {"title": "Wrong origin"}, headers={"Origin": "https://example.com"}).status_code == 403
    assert client.get("/", headers={"Host": "example.com"}).status_code == 400
    assert client.get("/art/../../shelfspace.sqlite3").status_code == 404
    assert client.get("/api/metadata/thumbnail/game/99").status_code == 404


def test_demo_removes_only_demo_items(app, client, submit):
    own = add(submit, "Personal entry")
    runner = app.test_cli_runner()
    assert runner.invoke(args=["demo"]).exit_code == 0
    assert b"Signal from Europa" in client.get("/collection/owned/game").data
    assert runner.invoke(args=["demo", "--remove"]).exit_code == 0
    assert client.get(own).status_code == 200
    assert b"Signal from Europa" not in client.get("/collection/owned/game").data


def test_upgrade_existing_title(app):
    from shelfspace.models import Credit, Person
    config = Config(str(Path("migrations/alembic.ini").resolve()))
    with app.app_context():
        command.downgrade(config, "0002")
        with db.engine.begin() as connection:
            connection.execute(db.text("INSERT INTO media_titles(id, media_type, title) VALUES (90, 'movie', 'Archive')"))
            connection.execute(db.text('INSERT INTO movie_details(title_id, "cast") VALUES (90, :cast)'),
                               {"cast": "Ada Example, Pat Example"})
        command.upgrade(config, "head")
        rows = db.session.scalars(select(Person.name).join(Credit).where(Credit.title_id == 90)
                                  .order_by(Credit.position)).all()
        assert rows == ["Ada Example", "Pat Example"]
        assert db.session.get(Title, 90).title == "Archive"


def test_tmdb_expiry_preserves_independent_data(app, client, submit, monkeypatch):
    from datetime import timedelta
    from shelfspace.models import ProviderField, now

    service = app.extensions["providers"]
    adapter = service.adapters["tmdb"]
    with app.app_context():
        db.session.merge(Setting(key="tmdb_enabled", value=True))
        db.session.commit()
    monkeypatch.setattr(adapter, "search", lambda *args: [
        {"id": "42", "title": "Provider title", "type": "movie", "thumb": None},
    ])
    monkeypatch.setattr(adapter, "details", lambda *args: (
        {"title": "Provider title", "description": "Provider description", "genres": "Mystery",
         "director": "Remote Director", "release_date": "2004-04-12", "release_year": 2004},
        {"cover": "https://image.tmdb.org/t/p/w780/cover.jpg"}, "https://www.themoviedb.org/movie/42",
    ))
    monkeypatch.setattr(service, "download", lambda *args: image("#abcdef"))
    selected = client.get("/api/metadata/search?kind=movie&provider=tmdb&q=independent").json["results"][0]["selection"]
    location = add(submit, "Provider title", selection=selected, local_title="My typed label", notes="My copy notes")
    submit(location + "/edit", {"director": "My credit", "release_year": "2005"})
    submit(location + "/artwork", {"image": (image("#123456"), "my-cover.png")})
    with app.app_context():
        old = now() - timedelta(days=1)
        db.session.execute(db.update(ProviderField).values(expires_at=old))
        db.session.execute(db.update(External).values(expires_at=old))
        db.session.execute(db.update(Artwork).where(Artwork.source == "tmdb").values(expires_at=old))
        db.session.commit()
    app.extensions["retention_checked"] = 0
    result = client.get(location)
    assert b"My typed label" in result.data
    assert b"My copy notes" in result.data and b"My credit" in result.data
    assert b"2005" in result.data
    assert b"Provider description" not in result.data and b"Remote Director" not in result.data
    with app.app_context():
        item = db.session.get(Item, identifier(location))
        assert item.title.cover is None and item.cover.source is None
        assert not item.title.genres and not item.title.external
        assert item.title.release_year == 2005
        assert not db.session.scalars(select(Artwork).where(Artwork.source == "tmdb")).all()


def test_legacy_restore_rejects_extra_schema_before_integrity_checks(client, submit, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from zipfile import ZipFile

    location = add(submit, "Keep this title")
    legitimate = submit("/settings/backup")
    with ZipFile(io.BytesIO(legitimate.data)) as backup:
        fixture = tmp_path / "fixture.sqlite3"
        fixture.write_bytes(backup.read("shelfspace.sqlite3"))
        manifest = backup.read("manifest.json")
    legitimate.close()
    with closing(sqlite3.connect(fixture)) as database:
        database.execute("CREATE VIEW unexpected AS SELECT key FROM app_settings")
        database.commit()

    upload = io.BytesIO()
    with ZipFile(upload, "w") as archive:
        archive.writestr("manifest.json", manifest)
        archive.write(fixture, "shelfspace.sqlite3")
    upload.seek(0)
    statements = []
    connect = sqlite3.connect

    def trace_staged_db(path, *args, **kwargs):
        connection = connect(path, *args, **kwargs)
        if "/temporary/" in str(path) and "shelfspace.sqlite3" in str(path):
            connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(sqlite3, "connect", trace_staged_db)
    response = submit("/settings/restore", {"backup": (upload, "legacy.zip"), "confirm": "yes"})
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert any("The backup could not be restored." in message for _, message in session["_flashes"])
    assert client.get(location).status_code == 200
    assert "PRAGMA trusted_schema=OFF" in statements
    assert any("FROM sqlite_schema" in statement for statement in statements)
    assert not any("quick_check" in statement or "foreign_key_check" in statement for statement in statements)
