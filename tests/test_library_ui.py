import re
import sqlite3
from datetime import datetime

import pytest

from shelfspace.analytics import Analytics
from shelfspace.analytics_storage import project
from shelfspace.backups import migrate_file
from shelfspace.models import CustomList, External, Genre, Item, TVDetails, Title, db
from tests.test_shelfspace import add, app, client, identifier, image, submit

DIALOG = {"X-Shelfspace-Dialog": "1"}


def test_upgrade_preserves_existing_copies(app, tmp_path):
    path = tmp_path / "old-library.sqlite3"
    with app.app_context():
        migrate_file(path, "0006")
        with sqlite3.connect(path) as conn:
            conn.execute("INSERT INTO media_titles(id,media_type,title) VALUES (5,'tv','Station')")
            conn.execute("INSERT INTO collection_items(id,title_id,ownership_status,progress,progress_percent) "
                         "VALUES (10,5,'owned','Watching',37)")
            conn.execute("INSERT INTO television_ownership VALUES (10,'Multiple seasons','1, 3')")
        migrate_file(path, "head")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT * FROM television_ownership").fetchall() == [(10, "Multiple seasons", "1, 3")]
        assert conn.execute("SELECT id,progress,progress_percent,watch_position_seconds,watch_duration_seconds "
                            "FROM collection_items").fetchall() == [(10, "Watching", 37, None, None)]
        assert conn.execute("SELECT count(*) FROM tv_seasons").fetchone() == (0,)
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_discovery_scope_and_playback(app, client, submit):
    with app.app_context():
        genres = [Genre(name=f"Genre {index}") for index in range(10)]
        for index, genre in enumerate(genres):
            db.session.add(Item(title=Title(title=f"Film {index}", media_type="movie", genres=[genre])))
        db.session.add(Item(title=Title(title="Another", media_type="movie", genres=[genres[-1]])))
        db.session.add(Item(title=Title(title="Wishlist only", media_type="movie"), ownership_status="wishlist"))
        db.session.add(Item(title=Title(title="Test series", media_type="tv"), progress="Watching", progress_percent=80))
        db.session.add_all([CustomList(name="Older", position=0, updated_at=datetime(2020, 1, 1)),
                            CustomList(name="Newer", position=5, updated_at=datetime(2025, 1, 1))])
        db.session.commit()
    home = client.get("/home").text
    assert 'class="watch-tile"' in home and "Test series" in home
    assert home.count('class="category hue-') == 8
    assert home.index('title="Genre 9 · 2"') < home.index('title="Genre 0 · 1"')
    assert "Wishlist only" not in home
    assert home.index(">Wishlist</strong>") < home.index("Newer") < home.index("Older")
    assert "Test series" not in client.get("/collection/owned/movie").text
    assert "Film 0" not in client.get("/collection/owned/tv").text
    with app.app_context():
        movie = db.session.get(Item, 1)
        movie.watch_position_seconds, movie.watch_duration_seconds = 25, 100
        db.session.commit()
    assert 'class="watch-tile"' in client.get("/home").text
    assert 'class="watch-tile"' in client.get("/browse/tv").text
    assert 'class="watch-tile"' not in client.get("/collection/owned/tv").text
    for feature in ("music", "sports"):
        page = client.get("/" + feature)
        assert "Manage " in page.text and 'href="/home"' in page.text


@pytest.mark.parametrize(("kind", "options"), [
    ("sports", ["Unwatched", "Watching", "Watched"]),
    ("music", ["Not listened", "Listening", "Listened"]),
    ("game", ["Unplayed", "In Progress", "Completed"]),
    ("movie", ["Unwatched", "In Progress", "Watched"]),
    ("tv", ["Unwatched", "In Progress", "Watched"]),
])
def test_preview_and_details(client, submit, kind, options):
    link = add(submit, "Long title " * 12, kind)
    for status, value in zip(options, (0, 50, 100)):
        response = submit(link + "/personal", {"progress": status}, headers={"Accept": "application/json"})
        assert response.json == {"value": value}
        preview = client.get(link, headers=DIALOG).text
        select = preview.split('<select name="progress">')[1].split("</select>")[0]
        assert re.findall(r"<option[^>]*>([^<]+)", select) == options
        assert f'class="meter" value="{value}"' in preview and "More info…" in preview
        assert "Delete item" not in preview and "Manual progress" not in preview
    full = client.get(link).text
    assert "Delete item" in full and "Manage lists" in full
    for view in (preview, full):
        assert ("data-play=" in view) == (kind in {"movie", "tv"})


def test_tv_seasons_per_copy_and_legacy_selections(app, client, submit):
    first = add(submit, "Weather Station", "tv", tv_scope="Individual season", tv_selection="1")
    second = add(submit, "Weather Station", "tv", edition="Another edition")
    with app.app_context():
        db.session.get(Item, identifier(first)).title.tv = TVDetails(
            seasons=3, season_info=[{"season_number": 1, "episode_count": 6}])
        db.session.commit()
    assert client.get(first + "/season/1").text.count('class="episode"') == 6
    assert client.get(first).text.count('class="season-card missing"') == 2
    assert client.get(first + "/season/2").status_code == 404
    assert submit(first + "/seasons", {"number": 2, "progress": "In Progress"}).status_code == 302
    assert submit(first + "/seasons", {"number": 4}).status_code == 400
    assert submit(first + "/seasons", {"number": 2, "edit":"yes", "episode_count":8, "progress":"In Progress"}).status_code == 302
    assert client.get(first + "/season/2").text.count('class="episode"') == 8
    assert client.get(second + "/season/2").status_code == 404
    assert submit(first + "/seasons", {"number": -1}).status_code == 400
    assert submit(first + "/seasons", {"number": 2, "edit":"yes", "episode_count": -2}).status_code == 400
    assert submit(second + "/seasons", {"number": 1, "episode_count": 6}).status_code == 302
    with app.app_context():
        assert project(Analytics().owned_video())["media"]["tv"]["episodes"] == 14
    assert client.get(first + "/download").json[0]["owned_seasons"][0]["number"] == 2
    assert submit(first + "/seasons", {"number": 2, "edit": "yes", "progress": "Watched"}).status_code == 302
    assert 'class="meter" value="100"' in client.get(first).text
    wish = add(submit, "Future", "tv", status="wishlist")
    assert submit(wish + "/seasons", {"number": 1}).status_code == 400
    assert client.get(wish + "/season/1").status_code == 404


def test_episode_enrichment_and_offline_fallback(app, client, submit, monkeypatch):
    link = add(submit, "Weather Station", "tv")
    with app.app_context():
        item = db.session.get(Item, identifier(link))
        item.title.tv.seasons = 2
        item.title.tv.season_info = [{"season_number":2, "episode_count":3}]
        item.title.external.append(External(provider="tvmaze", provider_id="72", media_type="tv"))
        db.session.commit()
    adapter = app.extensions["providers"].adapters["tvmaze"]
    calls = {"shows/72/seasons": [{"id": 10, "number": 1, "image": {"medium": "https://static.tvmaze.com/poster.jpg"}}],
             "seasons/10/episodes": [{"number": 1, "name": "Pilot", "summary": "<p>First night</p>",
                                       "image": {"medium": "https://static.tvmaze.com/images/one.jpg"}}]}
    monkeypatch.setattr(adapter, "get", calls.__getitem__)
    monkeypatch.setattr(app.extensions["providers"], "download",
                        lambda _, url: image("purple" if "poster" in url else "orange"))
    assert submit(link + "/seasons", {"number": 1}).status_code == 302
    page = client.get(link + "/season/1").text
    assert "Pilot" in page and "First night" in page
    for url in (link, link + "/season/1"):
        html = client.get(url).text
        assert "/api/metadata/thumbnail/" not in html
        picture = re.search(r'class="provider-still" src="(/art/[0-9]+)"', html)[1]
        assert client.get(picture).mimetype == "image/webp"
    assert submit(link + "/seasons", {"number": 2}).status_code == 302
    assert client.get(link + "/season/2").text.count('class="episode"') == 3


def test_movie_flags_and_favourites_first(client, submit):
    link = add(submit, "Example")
    sprite = client.get("/static/flags.svg").text
    for language, country, flag, code in [
        ("en", "United States", "🇺🇸", "US"), ("en", "GB", "🇬🇧", "GB"), ("ja", "US", "🇯🇵", "JP"),
        ("Korean", "KR", "🇰🇷", "KR"), ("de", "", "🇩🇪", "DE"), ("es", "", "🇪🇸", "ES"),
        ("English (UK)", "", "🇬🇧", "GB"), ("en_US", "", "🇺🇸", "US"),
    ]:
        submit(link + "/edit", {"original_language": language, "country": country, "classification": "15"})
        page = client.get(link).text
        assert flag in page and 'data-rating="15"' in page
        assert f'flags.svg#flag-{code}"' in page and f'<symbol id="flag-{code}"' in sprite
    submit(link + "/lists", {"new_list": "Night screenings"})
    submit(link + "/favourite", {"favourite": "yes"})
    page = client.get(link).text
    assert page.index(">Favourites</strong>") < page.index("Night screenings")


def test_landing_and_console_isolation(app, client, submit):
    a = add(submit, "Local game", "game", platform_id=1, progress="Playing")
    b = add(submit, "Local rival", "game", platform_id=2, progress="Completed")
    add(submit, "Without platform", "game")
    add(submit, "Wish only", "game", status="wishlist", platform_id=1)
    submit(a + "/artwork", {"image": (image("purple"), "a.png")})
    submit(b + "/artwork", {"image": (image("orange"), "b.png")})
    page = client.get("/browse/game").text
    assert "Currently Playing" in page and "Continue Watching" not in page
    playing = page.split('class="section continue"')[1].split("</section>")[0]
    assert "Local game" in playing and "Local rival" not in playing
    assert "Search collection" not in page and page.count('class="blade tone-game"') == 3
    with app.app_context():
        for i, link in enumerate([a, b], 1):
            own = db.session.get(Item, identifier(link))
            tile = page.split(f'/console/{i}"')[1].split("</a>")[0]
            assert f"/art/{own.thumbnail_id}" in tile and tile.count("<img") == 1
    for query in ("", "?platform=2", "?q=Local", "?fragment=1&offset=0", "?sort=release"):
        page = client.get("/collection/owned/game/console/1" + query).text
        assert "Local game" in page and "Local rival" not in page and "Wish only" not in page
        assert 'name="platform"' not in page
    assert "Without platform" in client.get("/collection/owned/game/console/0").text
    for kind in ("movie", "tv"):
        page = client.get("/browse/" + kind).text
        assert f'href="/collection/owned/{kind}"' in page
        assert "Search collection" not in page and page.count('class="blade tone-') == 1
        assert "Search collection" in client.get("/collection/owned/" + kind).text


def test_wishlist_seasons_and_no_progress(app, client, submit):
    from shelfspace.models import Format
    with app.app_context():
        dvd = db.session.scalar(db.select(Format.id).filter_by(name="DVD"))
    links = [add(submit, "North", "tv", status="wishlist", format_id=dvd, wish_season=n,
                 progress="Watching") for n in (1, 2)]
    page = client.get("/collection/wishlist/tv").text
    assert "DVD, S01" in page and "DVD, S02" in page
    assert "case-consumption" not in page and 'name="consumption"' not in page
    for path, headers in [(links[1], DIALOG), (links[1], {}), (links[1]+"/edit", {})]:
        page = client.get(path, headers=headers).text
        assert "data-status" not in page and 'name="progress"' not in page and "<progress " not in page
    assert "DVD, S02" in client.get(links[1], headers=DIALOG).text
    assert submit(links[1] + "/edit", {"wish_season":"3"}).status_code == 302
    assert "DVD, S03" in client.get("/collection/wishlist/tv").text
    assert submit(links[1] + "/move").status_code == 302
    assert client.get(links[1] + "/season/3").status_code == 200


def test_more_info_combines_seasons_without_merging_copies(client, submit):
    show = add(submit, "Moonlight", "tv", release_year=2010, tv_scope="Individual season", tv_selection="1")
    wish = add(submit, "Moonlight", "tv", release_year=2010, status="wishlist", wish_season=2)
    other = add(submit, "Moonlight", "tv", release_year=2010, edition="Box set", tv_scope="Individual season",
                tv_selection="3")
    remake = add(submit, "Moonlight", "tv", release_year=2025, status="wishlist", wish_season=5)
    for path in (wish, other):
        preview = client.get(path, headers=DIALOG).text
        assert f'href="{show}">More info' in preview
        assert f'href="{path}">Manage ' in preview
    assert f'href="{remake}">More info' in client.get(remake, headers=DIALOG).text
    page = client.get(show).text
    assert f'href="{show}/season/1"' in page and f'href="{other}/season/3"' in page
    assert f'class="season-card wishlisted" href="{wish}"' in page
    assert 'Wishlisted' in page and 'Season 02' in page and 'Season 05' not in page
    assert client.get(show + "/season/3").status_code == 404
    assert submit(wish + "/move").status_code == 302
    page = client.get(show).text
    assert f'href="{wish}/season/2"' in page and "Wishlisted" not in page
    assert f'href="{show}">More info' in client.get(wish, headers=DIALOG).text


def test_quick_seasons_and_wishlist_entries(app, client, submit):
    from shelfspace.models import Format
    with app.app_context():
        dvd = db.session.scalar(db.select(Format.id).filter_by(name="DVD"))
    show = add(submit, "Starlight", "tv", format_id=dvd)
    submit(show + "/season-count", {"seasons": 3})
    quick, remove = show + "/seasons/quick", show + "/seasons/remove"
    for number, destination in [(0, "owned"), (4, "wishlist"), (2, "invalid")]:
        assert submit(quick, {"number": number, "destination": destination}).status_code == 400
    assert submit(quick, {"number": 2, "destination": "wishlist"}).location == show + "#season-2"
    submit(quick, {"number": 2, "destination": "wishlist"})
    submit(quick, {"number": 2, "destination": "owned"})
    assert client.get("/collection/wishlist/tv").text.count("DVD, S02") == 1
    assert client.get(show + "/season/2").status_code == 404
    wish = int(re.search(r'data-wishlist="(\d+)"', client.get(show).text)[1])
    assert submit(quick, {"number": 1, "destination": "owned"}).status_code == 302
    assert client.get(show + "/season/1").status_code == 200
    submit(quick, {"number": 1, "destination": "wishlist"})
    assert "DVD, S01" not in client.get("/collection/wishlist/tv").text
    assert submit(remove, {"number": 2, "destination": "wishlist", "copy_id": identifier(show)}).status_code == 409
    assert submit(remove, {"number": 2, "destination": "wishlist", "copy_id": wish}).status_code == 302
    assert "Starlight" not in client.get("/collection/wishlist/tv").text
    assert client.get(show + "/season/1").status_code == 200
    assert submit(remove, {"number": 1, "destination": "owned", "copy_id": identifier(show)}).status_code == 302
    assert client.get(show + "/season/1").status_code == 404
    assert client.get(show).text.count('class="season-card missing"') == 3


def test_quick_remove_only_the_selected_copy(client, submit):
    show = add(submit, "Summer", "tv", tv_scope="Complete series")
    submit(show + "/season-count", {"seasons": 3})
    wish = add(submit, "Summer", "tv", status="wishlist", wish_season=2)
    another = add(submit, "Other", "tv", tv_scope="Individual season", tv_selection=2)
    remove = show + "/seasons/remove"
    assert submit(remove, {"number": 2, "destination": "owned", "copy_id": identifier(another)}).status_code == 409
    assert submit(remove, {"number": 2, "destination": "owned", "copy_id": identifier(show)}).status_code == 302
    assert client.get(show + "/season/2").status_code == 404
    assert client.get(another + "/season/2").status_code == 200
    assert client.get(show + "/season/1").status_code == client.get(show + "/season/3").status_code == 200
    assert f'class="season-card wishlisted" href="{wish}"' in client.get(show).text
    assert submit(wish + "/seasons/remove", {"number": 2, "destination": "wishlist",
                                             "copy_id": identifier(wish)}).location == show + "#seasons"
    assert 'data-quick-season="2"' in client.get(show).text


def test_quick_add_from_wishlist_only_show(client, submit):
    wish = add(submit, "Winter", "tv", status="wishlist", wish_season=3)
    quick = wish + "/seasons/quick"
    assert submit(quick, {"number": 1, "destination": "wishlist"}).status_code == 302
    owned = submit(quick, {"number": 2, "destination": "owned"}).location.split("#")[0]
    assert owned != wish and client.get(owned + "/season/2").status_code == 200
    assert client.get(owned).text.count('class="season-card wishlisted"') == 2
    assert f'href="{owned}">More info' in client.get(wish, headers=DIALOG).text


def test_manual_episode_edits_and_season_limits(client, submit):
    link = add(submit, "Manual series", "tv")
    assert submit(link + "/seasons", {"number":1}).status_code == 400
    submit(link + "/season-count", {"seasons":"2"})
    assert submit(link + "/seasons", {"number":0}).status_code == 400
    assert submit(link + "/seasons", {"number":3}).status_code == 400
    submit(link + "/seasons", {"number":2, "progress":"In Progress"})
    submit(link + "/seasons", {"number":2, "edit":"yes", "episode_count":2,
                                "progress":"In Progress", "image":(image("purple"), "poster.png")})
    assert 'class="provider-still" src="/art/' in client.get(link).text
    submit(link + "/season/2/episode/1", {"title":"A pilot", "summary":"Chapter one",
                                         "image":(image("green"), "still.png")})
    page = client.get(link + "/season/2").text
    assert "Episode 01 · A pilot" in page and "Chapter one" in page
    assert 'class="provider-still" src="/art/' in page
    assert submit(link + "/season/2/episode/3", {"title":"No"}).status_code == 404


def test_distinct_generic_artwork(app, client, submit):
    from shelfspace.analytics_fun import fun_dashboard
    for index in range(12):
        link = add(submit, f"Screen {index}", "movie", release_year=2020)
        submit(link + "/edit", {"genres":"Action, Comedy, Drama", "director":"Director"})
        submit(link + "/artwork", {"image":(image((index*18,60,100)), "art.png")})
    for url in ("/home", "/browse/movie"):
        grid = client.get(url).text.split('class="category-grid"')[1].split("</div>")[0]
        art = re.findall(r"/art/([0-9]+)", grid)
        assert len(art) == len(set(art)) == 3
    with app.app_context():
        data = fun_dashboard()
        groups = [*data["celebration_art"].values(), *(r[2] for r in data["ranks"]),data["personality"]["art"]]
        assets = [row.backdrop or row.cover for rows in groups for row in rows]
        assert len(assets) == len(set(assets)) and len(assets) >= 5


def test_manual_show_matches_only_unique_title_and_year(app, client, submit, monkeypatch):
    link = add(submit, "North", "tv", release_year=2020)
    submit(link + "/season-count", {"seasons":2})
    adapter = app.extensions["providers"].adapters["tvmaze"]
    rows = [{"id":"1", "title":"North", "release_year":1980},
            {"id":"2", "title":"North", "release_year":2020}]
    monkeypatch.setattr(adapter, "search", lambda *_: rows)
    fetched = []
    def season(identifier, number, language):
        fetched.append(identifier)
        return None, [{"number":1, "title":"First contact"}]
    monkeypatch.setattr(adapter, "season", season)
    assert submit(link + "/seasons", {"number":1}).status_code == 302
    assert "First contact" in client.get(link + "/season/1").text
    app.extensions["providers"].clear()
    rows.append({"id":"3", "title":"North", "release_year":2020})
    assert submit(link + "/seasons", {"number":2}).status_code == 302
    assert fetched == ["2"]
