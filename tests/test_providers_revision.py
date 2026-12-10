import io
import json
import re
from zipfile import ZipFile

from sqlalchemy import select

from shelfspace.backups import database_file, migrate_file
from shelfspace.models import External, Item, Setting, db
from shelfspace.open_providers import Wikidata
from shelfspace.providers import ProviderError

from test_shelfspace import add, app, client, identifier, image, submit


def result(key, title, kind="tv", **kwargs):
    return {"id": key, "title": title, "type": kind, "thumb": None, **kwargs}


def enable(app, **settings):
    with app.app_context():
        for key, value in settings.items():
            db.session.merge(Setting(key=key, value=value))
        db.session.commit()


def test_first_launch_provider_order_and_fallback(app, client, submit, monkeypatch):
    service = app.extensions["providers"]
    tvmaze = service.adapters["tvmaze"]
    wikidata = service.adapters["wikidata"]
    choices = client.get("/api/metadata/providers/tv").json["providers"]
    assert [entry["id"] for entry in choices] == ["tvmaze", "wikidata"]
    assert b"Permission pending" in client.get("/settings").data
    calls = []
    monkeypatch.setattr(tvmaze, "search", lambda *args: calls.append("tvmaze") or [
        result("7", "Moonlight"), result("7", "Moonlight"),
    ])
    monkeypatch.setattr(wikidata, "search", lambda *args: calls.append("wikidata") or [
        result("Q7", "Moonlight"),
    ])
    base = "/api/metadata/search?kind=tv&q=Moonlight"
    assert [row["provider"] for row in client.get(base).json["results"]] == ["tvmaze"]
    assert calls == ["tvmaze"]
    both = client.get(base + "&provider=all").json["results"]
    assert [(row["provider"], row["id"]) for row in both] == [("tvmaze", "7"), ("wikidata", "Q7")]
    assert both[0]["selection"] != both[1]["selection"]
    submit("/settings/provider-order", {"rank_tv_tvmaze": 2, "rank_tv_wikidata": 1})
    assert [row["provider"] for row in client.get(base).json["results"]] == ["wikidata"]

    def unavailable(*_):
        raise ProviderError("Temporary outage")

    service.clear()
    monkeypatch.setattr(wikidata, "search", unavailable)
    search = client.get(base).json
    assert search["results"][0]["provider"] == "tvmaze"
    assert "Temporary outage" in search["warnings"][0]
    assert client.get(base + "&provider=tmdb").status_code == 502
    assert client.get(base + "&provider=launchbox").status_code == 502


def test_tvmaze_import_and_independent_commons_cover(app, client, submit, monkeypatch):
    service = app.extensions["providers"]
    tvmaze = service.adapters["tvmaze"]
    wikidata = service.adapters["wikidata"]
    poster = "https://static.tvmaze.com/uploads/images/original_untouched/1/1.jpg"
    commons = "https://upload.wikimedia.org/wikipedia/commons/a/a3/Example.jpg"
    details_calls = []
    urls = []
    monkeypatch.setattr(tvmaze, "search", lambda *_: [result("7", "Moonlight") | {"thumb": poster}])
    monkeypatch.setattr(tvmaze.http, "request", lambda *_args, **_kwargs: image("#113388").getvalue())

    def details(*_):
        details_calls.append(True)
        return {"title": "Moonlight", "description": "TVmaze plot", "community_rating": 8,
                "community_rating_scale": 10}, {"cover": poster}, "https://www.tvmaze.com/shows/7"

    def download(adapter, url):
        urls.append((adapter.name, url))
        return image("#446688")

    monkeypatch.setattr(tvmaze, "details", details)
    monkeypatch.setattr(service, "download", download)
    monkeypatch.setattr(wikidata, "search", lambda *_: [result("Q7", "Moonlight")])
    monkeypatch.setattr(wikidata, "artwork", lambda *_: [{
        "url": commons, "thumb": commons, "role": "cover", "width": 640, "height": 800,
        "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "credit": "Example Photographer", "source": "https://commons.wikimedia.org/wiki/File:Example.jpg",
    }])
    search_result = client.get("/api/metadata/search?kind=tv&q=Moonlight").json["results"][0]
    selection = search_result["selection"]
    assert client.get(search_result["thumbnail"]).mimetype == "image/webp"
    assert not details_calls
    location = add(submit, "Moonlight", "tv", selection=selection, metadata_only="yes", notes="My own note")
    assert details_calls and not urls
    choice = client.get("/api/metadata/search?kind=tv&provider=wikidata&q=Moonlight").json["results"][0]["selection"]
    options = client.get(location + "/provider-artwork", query_string={"selection": choice})
    assert options.status_code == 200 and b"Example Photographer" in options.data
    assert not urls
    token = re.search(rb'name="image" value="([^"]+)"', options.data)[1].decode()
    assert submit(location + "/provider-artwork", {"image": token}).status_code == 302
    assert urls == [("wikidata", commons)]
    with app.app_context():
        item = db.session.get(Item, identifier(location))
        assert item.title.description == "TVmaze plot"
        assert item.notes == "My own note"
        assert item.cover.source == "wikidata"
        assert item.cover.attribution["credit"] == "Example Photographer"
        assert set(row.provider for row in item.title.provider_fields) == {"tvmaze"}
        assert len(item.title.external) == 1
    export = client.get(location + "/download").json[0]
    assert export["metadata_attribution"]["description"]["license"] == "CC BY-SA 4.0"
    assert export["artwork_attribution"]["credit"] == "Example Photographer"


def test_provider_change_keeps_overrides(app, client, submit, monkeypatch):
    service = app.extensions["providers"]
    wikidata = service.adapters["wikidata"]
    monkeypatch.setattr(wikidata, "search", lambda *_: [result("Q111", "Changed title", "movie")])
    monkeypatch.setattr(wikidata, "details", lambda *_: (
        {"title": "Changed title", "description": "Remote description", "director": "Remote director",
         "external_ids": {"IMDb": "tt123"}}, {}, "https://www.wikidata.org/wiki/Q111",
    ))
    location = add(submit, "Manual title", notes="My notes")
    submit(location + "/edit", {"description": "Personal description", "title": "Chosen title"})
    choice = client.get("/api/metadata/search?kind=movie&q=Changed").json["results"][0]["selection"]
    page = client.get(location + "/metadata", query_string={"selection": choice})
    assert page.data.count(b"Manually edited") == 2
    preview = re.search(rb'name="preview" value="([^"]+)"', page.data)[1].decode()
    submit(location + "/metadata", {"preview": preview, "field": ["director", "external_ids"]})
    with app.app_context():
        item = db.session.get(Item, identifier(location))
        assert item.title.title == "Chosen title"
        assert item.title.description == "Personal description"
        assert item.title.movie.director == "Remote director"
        assert item.title.external[0].identifiers == {"IMDb": "tt123"}


def dat(title, region="USA"):
    return f'clrmamepro (\n)\ngame (\n name "{title} ({region})"\n region "{region}"\n)\n'.encode()


def test_libretro_conditional_refresh_and_offline_search(app, client, submit, monkeypatch):
    adapter = app.extensions["providers"].adapters["libretro"]
    replies = iter([(dat("Pokémon Park") + dat("Pokémon Park", "Japan"), {"ETag": '"one"'}),
                    (None, {"ETag": '"one"'}), (dat("Updated Park"), {"ETag": '"two"'})])
    seen = []

    def fetch(*args, **kwargs):
        seen.append(kwargs["headers"])
        return next(replies)

    monkeypatch.setattr(adapter.http, "request", fetch)
    for _ in range(2):
        response = submit("/settings/libretro-catalogue", {"platform": "NES"}, follow_redirects=True)
        assert b"catalogue is up to date" in response.data
    assert seen[1] == {"If-None-Match": '"one"'}
    matched = client.get("/api/metadata/search?provider=libretro&kind=game&q=Pokemon+Park&platform=NES").json["results"]
    assert {row["region"] for row in matched} == {"USA", "Japan"}
    assert all(row["platforms"] == "NES" for row in matched)
    entry = add(submit, "Pokemon Park", "game", selection=matched[0]["selection"])
    submit("/settings/libretro-catalogue", {"platform": "NES"})
    assert len(seen) == 3
    assert client.get("/api/metadata/search?provider=libretro&kind=game&q=Updated+Park").json["results"]
    assert client.get(entry).status_code == 200
    with app.app_context():
        assert adapter.path != database_file()
    assert adapter.path.name == "libretro-catalogue.sqlite3"


def test_wikidata_filters_media_types_and_commons_licenses(monkeypatch):
    provider = Wikidata()

    def q(item):
        return {"mainsnak": {"datavalue": {"value": {"id": item}}}}

    film = {"claims": {"P31": [q("Q11424")]}}
    game = {"claims": {"P31": [q("Q7889")]}}

    def get(endpoint, **params):
        if params.get("action") == "wbsearchentities":
            return {"search": [{"id": "Q1", "label": "Shared name"}, {"id": "Q2", "label": "Shared name"}]}
        return {"query": {"pages": {
            "1": {"imageinfo": [file("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/")]},
            "2": {"imageinfo": [file("Copyrighted", "")]},
        }}}

    def file(license_name, license_url):
        return {"url": "https://upload.wikimedia.org/wikipedia/commons/1/11/File.png",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Example.png",
                "extmetadata": {"LicenseShortName": {"value": license_name},
                                "LicenseUrl": {"value": license_url}, "Artist": {"value": "<b>Artist</b>"}}}

    monkeypatch.setattr(provider, "get", get)
    monkeypatch.setattr(provider, "entities", lambda ids, *args: {key: {"Q1": film, "Q2": game}[key] for key in ids})
    assert [row["id"] for row in provider.search("movie", "Shared name", "en")] == ["Q1"]
    assert [row["id"] for row in provider.search("game", "Shared name", "en")] == ["Q2"]
    film["claims"]["P18"] = [{"mainsnak": {"datavalue": {"value": "Example.png"}}}]
    choices = provider.artwork("movie", "Q1", "en")
    assert len(choices) == 1 and choices[0]["credit"] == "Artist"


def test_restore_previous_schema_archive(app, client, submit):
    entry = add(submit, "Existing entry")
    from sqlite3 import connect
    with app.app_context():
        database_path = database_file()
        legacy = database_path.parent / "old.sqlite3"
        migrate_file(legacy, "0004")
        with connect(legacy) as target:
            target.execute("INSERT INTO media_titles(id, media_type, title) VALUES (1, 'movie', 'Existing entry')")
            target.execute("INSERT INTO collection_items(id, title_id, ownership_status, added_at) "
                           "VALUES (1, 1, 'owned', '2026-12-06 12:00:00')")
        target.close()
    previous = io.BytesIO()
    with ZipFile(previous, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"application": "Shelfspace", "schema": "0004", "format": 1, "assets": {}}))
        archive.write(database_path.parent / "old.sqlite3", "shelfspace.sqlite3")
    previous.seek(0)
    add(submit, "Later entry")
    response = submit("/settings/restore", {"backup": (previous, "previous.zip"), "confirm": "yes"}, follow_redirects=True)
    assert b"Backup restored" in response.data
    assert client.get(entry).status_code == 200
    assert b"Later entry" not in client.get("/home").data


def test_game_import_reuses_company_for_multiple_roles(app, client, submit, monkeypatch):
    from shelfspace.models import Company

    provider = app.extensions["providers"].adapters["wikidata"]
    monkeypatch.setattr(provider, "search", lambda *_: [result("Q123", "Test Game", "game")])
    monkeypatch.setattr(provider, "details", lambda *_: (
        {"title": "Test Game", "developers": "Example Studio", "publishers": "EXAMPLE STUDIO"},
        {}, "https://www.wikidata.org/wiki/Q123",
    ))
    query = "/api/metadata/search?kind=game&provider=wikidata&q=Test+Game"
    token = client.get(query).json["results"][0]["selection"]
    location = add(submit, "Test Game", "game", selection=token)

    with app.app_context():
        item = db.session.get(Item, identifier(location))
        assert {credit.role for credit in item.title.companies} == {"developer", "publisher"}
        assert len({credit.company_id for credit in item.title.companies}) == 1
        assert db.session.scalar(select(db.func.count(Company.id))) == 1


def test_shelf_sort_initial_paging_and_favourites(app, client, submit):
    zebra = add(submit, "The Zebra")
    apple = add(submit, "The Apple")
    numbered = add(submit, "2 Fast")
    for i in range(12):
        add(submit, f"Middle {i:02}")
    shelf = "/collection/owned/movie"
    url = shelf + "?per_page=12"
    first_page = client.get(url).data
    assert b"of 2" in first_page and b"The Apple" in first_page and b"The Zebra" not in first_page
    assert b"The Zebra" in client.get(url + "&page=999").data
    assert client.get(url + "&browse_ids=1").json["ids"][:2] == [identifier(numbered), identifier(apple)]
    assert client.get(shelf + "?letter=a&browse_ids=1").json["ids"] == [identifier(apple)]
    assert client.get(shelf + "?letter=%23&browse_ids=1").json["ids"] == [identifier(numbered)]
    assert client.get("/api/search?letter=Z").json["Movies"][0]["title"] == "The Zebra"
    enable(app, ignore_title_article=False)
    assert client.get(shelf + "?letter=A&browse_ids=1").json["ids"] == []
    submit(zebra + "/favourite", {"favourite": "yes"})
    assert client.get("/lists/favourites/movie?browse_ids=1").json["ids"] == [identifier(zebra)]
    assert client.get("/lists/favourites/game?browse_ids=1").json["ids"] == []
    submit(zebra + "/favourite", {"favourite": "no"})
    assert client.get("/lists/favourites/movie?browse_ids=1").json["ids"] == []


def test_hidden_choices_and_cover_preferences(app, client, submit):
    from shelfspace.models import Format, Platform

    with app.app_context():
        platform = db.session.scalar(select(Platform).where(Platform.name == "NES"))
        media_format = db.session.scalar(select(Format).where(Format.name == "DVD"))
        platform_id, format_id = platform.id, media_format.id
    game = add(submit, "Hidden Platform Game", "game", platform_id=platform_id)
    movie = add(submit, "Hidden Format Film", format_id=format_id)
    with app.app_context():
        db.session.get(Platform, platform_id).visible = False
        db.session.get(Format, format_id).visible = False
        db.session.commit()
    platform_option = f'<option value="{platform_id}"'.encode()
    assert not re.search(platform_option + rb'[^>]*>NES</option>', client.get("/item/new").data)
    assert b">DVD</option>" not in client.get(movie + "/edit").data
    assert b"Hidden Platform Game" not in client.get("/home").data
    assert client.get("/api/search?q=Hidden").json == {}
    submit(movie + "/edit", {"format_id": "", "notes": "Keep this edition"})
    with app.app_context():
        assert db.session.get(Item, identifier(movie)).format_id == format_id
    submit(game + "/edit", {"platform_id": "0", "notes": "Platform removed"})
    with app.app_context():
        assert db.session.get(Item, identifier(game)).platform_id is None
    assert b"Keep current assignment" in client.get(movie + "/edit").data
    assert submit("/settings/provider/igdb/artwork", {}).status_code == 302
    with app.app_context():
        assert db.session.get(Setting, "igdb_native_artwork").value is False
