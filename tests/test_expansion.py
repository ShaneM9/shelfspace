"""Stage 5F integration tests. No real profile, provider calls or credentials."""
import re
import sqlite3
from contextlib import closing
from itertools import product

import pytest
from sqlalchemy import event

from shelfspace.backups import migrate_file
from shelfspace.editions import Edition
from shelfspace.models import Category, CustomList, External, Item, Setting, Title, db
from shelfspace.providers import ProviderError
from tests.test_collection_experience import card_ids
from tests.test_editions import make_app
from tests.test_shelfspace import add, app, client, identifier, image, submit
from tests.test_transfer import TRANSFER, entry, export, preview, profiles, submit as transfer_post


@pytest.mark.parametrize(("kind", "active", "heading"), [
    ("sports", "Watching", "Currently Watching"), ("music", "Listening", "Currently Listening To")
])
def test_categories_and_shelves(app, client, submit, kind, active, heading):
    landing = "/browse/" + kind
    manage = landing + "/categories"
    library = "/collection/owned/" + kind
    other = "music" if kind == "sports" else "sports"
    assert heading in client.get(landing).text
    assert "category-fields" in client.get("/item/new?kind=" + kind).text
    assert submit(manage, {"action": "create", "name": "  Live   2026 "}).status_code == 302
    assert submit(manage, {"action": "create", "name": "live 2026"}).status_code == 422
    assert submit(manage, {"action": "create", "name": " "}).status_code == 422
    assert submit(f"/browse/{other}/categories", {"action": "create", "name": "Live 2026"}).status_code == 302
    assert submit(f"/browse/{other}/categories", {"action": "delete", "id": 1}).status_code == 404
    assert submit("/item/new", {"title": "Wrong", "kind": kind, "category_id": "2"}).status_code == 422
    link = add(submit, "First release", kind, category_id="1", new_category="Highlights",
               description="A concert or event", release_date="2026-01-02", image=(image("green"), "a.png"),
               progress=active, progress_percent="27", genres="Live")
    second = add(submit, "Second release", kind)
    wish = add(submit, "Gift", kind, status="wishlist", category_id="1")
    first_id = identifier(link)
    assert card_ids(client.get(library + "/category/0")) == [identifier(second)]
    assert card_ids(client.get(library + "/category/1?consumption=active&q=first&sort=added")) == [first_id]
    assert card_ids(client.get(library + "/category/3?year=2026")) == [first_id]
    assert client.get(library + "/category/2").status_code == 404
    assert card_ids(client.get("/collection/wishlist/" + kind)) == [identifier(wish)]
    assert client.get("/api/search?q=First").json[kind.title()][0]["url"] == link
    assert client.get("/analytics/year?media=" + kind + "&year=2026").json["items"][0]["id"] == first_id
    for tab in ("overview", "catalogue", "media", "ratings", "storage", "health"):
        assert client.get("/analytics/stats?tab=" + tab).status_code == 200
    assert kind.title() in client.get("/analytics/fun").text
    assert submit(link + "/favourite", {"favourite": "yes"}).status_code == 302
    assert card_ids(client.get("/lists/favourites/" + kind)) == [first_id]
    assert submit("/lists/new", {"name": "My picks", "origin_kind": kind}).status_code == 302
    assert "My picks" in client.get(landing + "/lists").text
    assert "My picks" not in client.get(f"/browse/{other}/lists").text
    assert submit(link + "/lists", {"list_id": "1"}).status_code == 302
    assert card_ids(client.get("/lists/1")) == [first_id]
    assert submit(manage, {"action": "rename", "id": 1, "name": "HIGHLIGHTS"}).status_code == 422
    assert submit(manage, {"action": "rename", "id": 1, "name": "Vintage"}).status_code == 302
    assert submit(manage, {"action": "up", "id": 3}).status_code == 302
    with app.app_context():
        item = db.session.get(Item, first_id)
        assert item.title.description == "A concert or event"
        assert [row.name for row in item.categories] == ["Highlights", "Vintage"]
        art = f"/art/{item.thumbnail_id}"
    page = client.get(landing).text
    assert page.index("Highlights") < page.index("Vintage")
    assert page.count(art) == 2 and 'value="27"' in page
    assert submit(link + "/edit", {"category_id": "1", "title": "Updated"}).status_code == 302
    assert client.get(landing).text.count(art) == 1
    assert submit(manage, {"action": "delete", "id": 1}).status_code == 302
    tiles = client.get(landing).text.split('class="blades"')[1]
    assert "Vintage" not in tiles and art in tiles.split("/category/0")[1]
    assert first_id in card_ids(client.get(library + "/category/0"))
    assert "Updated" in client.get(link).text and card_ids(client.get("/lists/1")) == [first_id]
    assert submit(link + "/edit", {"category_id": "3", "new_category": "New"}).status_code == 302
    assert len(client.get(link + "/download").json[0]["categories"]) == 2
    assert submit(link + "/move", {}).status_code == 302
    assert first_id in card_ids(client.get("/collection/wishlist/" + kind))
    assert submit(link + "/delete", {}).status_code == 302
    assert client.get(link).status_code == 404


def test_metadata_namespaces_and_refresh(app, client, submit, monkeypatch):
    service = app.extensions["providers"]
    adapter = service.adapters["tmdb"]
    calls = []
    with app.app_context():
        db.session.add_all([Setting(key="tmdb_enabled", value=True),
                            Setting(key="provider_order_movie", value=["tmdb"]),
                            Setting(key="provider_order_tv", value=["tmdb"])])
        db.session.commit()

    def search(source, *args):
        calls.append(source)
        return [{"id": "42", "title": "Same ID", "thumb": "https://image.tmdb.org/t.jpg"}]

    def details(source, identifier, language):
        fields = {"director": "Director"} if source == "movie" else {"seasons": 2, "season_info": [{"season_number": 1}]}
        return fields | {"title": "Same ID", "description": source}, {"cover": "https://image.tmdb.org/c.jpg"}, "https://example.org/title"

    monkeypatch.setattr(adapter, "search", search)
    monkeypatch.setattr(adapter, "details", details)
    monkeypatch.setattr(adapter, "artwork", lambda source, *_: [
        {"role": "cover", "url": "https://image.tmdb.org/c.jpg", "credit": "From " + source}])
    monkeypatch.setattr(service, "download", lambda *_: image("blue"))
    monkeypatch.setattr(service, "thumbnail", lambda *_: b"thumbnail")
    links = []
    for kind in ("movie", "sports", "music", "tv"):
        results = client.get("/api/metadata/search?kind=" + kind + "&q=Same").json["results"]
        assert [row["type"] for row in results] == ([kind] if kind in ("movie", "tv") else ["movie", "tv"])
        for row in results:
            assert client.get(row["thumbnail"]).data == b"thumbnail"
            token = row["selection"]
            if kind == "sports":
                assert submit("/item/new", {"kind": "music", "selection": token}).status_code == 422
            link = add(submit, "Local", kind, selection=token)
            links.append((link, kind, row["type"]))
            assert submit("/item/new", {"kind": kind, "selection": token}).status_code == 422
    assert calls == ["movie", "tv"]
    for link, kind, source in links:
        assert submit(link + "/edit", {"description": "Override"}).status_code == 302
        response = client.get(link + "/metadata")
        preview_token = re.search(r'name="preview" value="([^"]+)"', response.text)[1]
        assert submit(link + "/metadata", {"preview": preview_token, "field": "description"}).status_code == 302
        choices = client.get(link + "/provider-artwork")
        assert "From " + source in choices.text
        choice = re.search(r'name="image" value="([^"]+)"', choices.text)[1]
        assert submit(link + "/provider-artwork", {"image": choice}).status_code == 302
        with app.app_context():
            title = db.session.get(Item, identifier(link)).title
            assert title.cover and title.media_type == kind and title.description == source
            assert title.external[0].source_kind == source and title.external[0].provider_id == "42"
            if source == "tv":
                assert title.tv.seasons == 2 and title.tv.season_info[0]["season_number"] == 1
            else:
                assert title.movie.director == "Director"


def test_provider_partial_failure_and_manual_fallback(app, client, submit, monkeypatch):
    adapters = app.extensions["providers"].adapters

    def unavailable(*_):
        raise ProviderError("Unavailable")

    monkeypatch.setattr(adapters["wikidata"], "search", unavailable)
    monkeypatch.setattr(adapters["tvmaze"], "search", lambda *_: [{"id": "12", "title": "Live"}])
    data = client.get("/api/metadata/search?kind=music&q=Live").json
    assert data["results"][0]["type"] == "tv" and data["warnings"]
    with app.app_context():
        db.session.add_all([Setting(key=key + "_enabled", value=False) for key in ("wikidata", "tvmaze")])
        db.session.commit()
    assert client.get("/api/metadata/providers/sports").json == {"providers": []}
    assert "manually" in client.get("/api/metadata/search?kind=sports&q=Live").json["error"]
    assert add(submit, "Live", "sports", description="Offline")


@pytest.mark.parametrize(("origin", "destination"), list(product(Edition, repeat=2)))
def test_category_transfer_and_restart(profiles, origin, destination):
    source, sender = profiles("from", origin)
    target, receiver = profiles("to", destination)
    music = entry(sender, "Concert", "music", new_category="Duo", progress="Listening", progress_percent="34",
                  image=(image("blue"), "cover.png"))
    sport = entry(sender, "Final", "sports", new_category="Cup", progress="Watching")
    transfer_post(sender, f"/item/{music}/edit", category_id="1", new_category="Guest")
    transfer_post(sender, "/browse/music/categories", action="up", id="3")
    transfer_post(sender, f"/item/{music}/lists", new_list="Replay")
    transfer_post(sender, f"/item/{sport}/lists", list_id="1")
    with source.app_context():
        item = db.session.get(Item, music)
        item.title.external.append(External(provider="tmdb", media_type="music:tv", provider_id="42"))
        db.session.commit()
        cover = item.cover_id
    ready = preview(target, receiver, export(source, sender))
    assert ready.preview.counts["music"] == ready.preview.counts["sports"] == 1
    transfer_post(receiver, TRANSFER + "/activate", token=ready.token, confirm="replace")
    with target.app_context():
        db.engine.dispose()
    restarted, browser = profiles("to", destination)
    with restarted.app_context():
        item = db.session.get(Item, music)
        assert [(c.id, c.name, c.position) for c in item.categories] == [(3, "Guest", 1), (1, "Duo", 2)]
        assert item.progress == "Listening" and item.progress_percent == 34
        assert item.cover_id == cover and item.title.external[0].provider_id == "42"
        assert item.title.external[0].source_kind == "tv"
        event_item = db.session.get(Item, sport)
        assert event_item.progress == "Watching" and event_item.categories[0].id == 2
        assert {m.item_id for m in db.session.get(CustomList, 1).memberships} == {music, sport}
    response = browser.get(f"/art/{cover}")
    assert response.status_code == 200
    response.close()


def test_category_query_count(app, client):
    with app.app_context():
        engine = db.engine
        db.session.add(Item(title=Title(title="Live", media_type="sports"), progress="Watching"))
        db.session.commit()
    client.get("/browse/sports")
    sql = []

    def count(*args):
        sql.append(args[2])

    def reads():
        sql.clear()
        event.listen(engine, "before_cursor_execute", count)
        try:
            assert client.get("/browse/sports").status_code == 200
            return len(sql)
        finally:
            event.remove(engine, "before_cursor_execute", count)

    initial = reads()
    with app.app_context():
        item = db.session.get(Item, 1)
        item.categories = [Category(media_type="sports", name=str(n), name_key=str(n), position=n) for n in range(100)]
        db.session.commit()
    assert reads() == initial


@pytest.mark.parametrize("edition", list(Edition))
@pytest.mark.parametrize("baseline", ["0009", "0010"])
def test_beta_upgrade(make_app, tmp_path, edition, baseline):
    root = tmp_path / "previous"
    root.mkdir()
    database = root / "shelfspace.sqlite3"
    with make_app(edition).app_context():
        migrate_file(database, baseline)
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript("""
            INSERT INTO media_titles(id,media_type,title) VALUES(4,'game','Original'),(6,'music','Legacy');
            INSERT INTO artwork_assets(id,path,digest,role,width,height,size) VALUES(8,'covers/test.webp','abc','cover',1,1,1);
            INSERT INTO collection_items(id,title_id,ownership_status,progress,cover_id) VALUES(7,4,'owned','Playing',8);
            INSERT INTO external_metadata(title_id,media_type,provider,provider_id) VALUES(4,'game','igdb','123');
            INSERT INTO custom_lists(id,name) VALUES(2,'Picks');
            INSERT INTO custom_list_items(list_id,item_id) VALUES(2,7);
            INSERT INTO app_settings(key,value) VALUES('currency','"EUR"');
        """)
        if baseline == "0010":
            connection.executescript("""
                INSERT INTO collection_items(id,title_id,ownership_status) VALUES(9,6,'owned');
                INSERT INTO collection_categories(id,media_type,name,name_key,position) VALUES(8,'music','Live','live',0);
                INSERT INTO item_categories(item_id,category_id) VALUES(9,8);
            """)
    upgraded = make_app(edition, root)
    with upgraded.app_context():
        item = db.session.get(Item, 7)
        assert item.title.id == 4 and item.title.external[0].provider_id == "123"
        assert item.progress == "Playing" and item.cover.id == 8 and item.memberships[0].list_id == 2
        assert db.session.get(Setting, "currency").value == "EUR"
        assert db.session.get(Title, 6).media_type == "music"
        if baseline == "0010":
            assert db.session.get(Item, 9).categories[0].name == "Live"
        else:
            assert not db.session.scalars(db.select(Category)).all()
        assert not db.session.execute(db.text("PRAGMA foreign_key_check")).all()
    assert len(list((root / "backups").glob("pre-migration-*"))) == 1


def test_failed_category_upgrade_is_atomic(make_app, tmp_path):
    from sqlalchemy.exc import OperationalError
    root = tmp_path / "conflict"
    root.mkdir()
    database = root / "shelfspace.sqlite3"
    with make_app(Edition.DESKTOP).app_context():
        migrate_file(database, "0009")
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript("""
            INSERT INTO media_titles(id,media_type,title) VALUES(4,'movie','Original');
            CREATE INDEX ix_item_categories_category_id ON media_titles(id);
        """)
    with pytest.raises(OperationalError, match="already exists"):
        make_app(Edition.SERVER, root)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == ("0009",)
        assert connection.execute("SELECT title FROM media_titles").fetchone() == ("Original",)
        assert not connection.execute("PRAGMA table_info(collection_categories)").fetchall()
        assert not connection.execute("PRAGMA table_info(item_categories)").fetchall()
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_mixed_list_lifecycle_and_export(client, submit):
    links = [add(submit, kind.title(), kind, new_category="Live") for kind in ("sports", "music")]
    assert submit("/lists/new", {"name": "Events"}).status_code == 302
    for link in links:
        assert submit(link + "/lists", {"list_id": 1}).status_code == 302
    assert submit("/lists/1/edit", {"name": "Highlights", "position_1": "5", "position_2": "1",
                                    "image": (image("brown"), "art.png")}).status_code == 302
    for kind in ("sports", "music"):
        assert "Highlights" in client.get("/browse/" + kind + "/lists").text
    assert card_ids(client.get("/lists/1")) == [2, 1]
    rows = client.get("/export/json").json
    assert [row["media_type"] for row in rows] == ["sports", "music"]
    assert all(row["categories"][0]["name"] == "Live" and row["lists"] == ["Highlights"] for row in rows)
    assert submit(links[1] + "/lists", {"list_id": 1, "action": "remove"}).status_code == 302
    assert "Highlights" not in client.get("/browse/music/lists").text
    assert submit("/lists/1/delete").status_code == 302
    assert all(client.get(link).status_code == 200 for link in links)
