"""Collection experience regressions using isolated profile databases."""
import re
import sqlite3
from time import perf_counter

import pytest
from sqlalchemy import select

from shelfspace import create_app
from shelfspace.backups import migrate_file
from shelfspace.models import Artwork, Item, Platform, Title, db
from shelfspace.routes import blade_covers
from tests.test_shelfspace import add, app, client, identifier, submit


def card_ids(response):
    return [int(value) for value in re.findall(rb'data-browse-item="(\d+)"', response.data)]


def test_personal_progress_validates_and_survives_restart(app, client, submit):
    game = add(submit, "Playing Game", "game", progress="In progress")
    movie = add(submit, "Watching Film", "movie", progress="Watching")
    show = add(submit, "Watching Series", "tv", status="wishlist", progress="Watching")
    assert submit(game + "/favourite", {"favourite": "yes"}).status_code == 302
    response = submit(game + "/personal", {"progress": "Playing", "progress_percent": "0",
                      "personal_rating": "4.5", "progress_started_on": "2026-10-01", "progress_notes": "At the intro"})
    assert response.status_code == 302
    assert submit(game + "/personal", {"progress_percent": "101", "personal_rating": "2"}).status_code == 422
    assert submit(movie + "/personal", {"progress": "Playing"}).status_code == 422
    assert submit(show + "/personal", {"progress": "Up to date"}).status_code == 302
    assert submit(movie + "/personal", {"progress_percent": "25"}).status_code == 302
    assert submit(movie + "/personal", {"progress": "Watched"}).status_code == 302
    assert card_ids(client.get("/collection/owned/progress")) == [identifier(game)]
    assert card_ids(client.get("/collection/owned/movie?consumption=Watched")) == [identifier(movie)]
    assert b"Playing Game" in client.get("/home").data
    assert client.get("/analytics/pick?media=game").json["item"]["progress_percent"] == 0
    restarted = create_app({"TESTING": True, "DATA_DIR": app.config["DATA_DIR"]})
    with restarted.app_context():
        game_copy = db.session.get(Item, identifier(game))
        assert (game_copy.progress, game_copy.progress_percent, game_copy.progress_source) == ("Playing", 0, "manual")
        assert game_copy.progress_updated_at and game_copy.progress_started_on.isoformat() == "2026-10-01"
        assert game_copy.favourite and game_copy.personal_rating == 4.5 and game_copy.progress_notes == "At the intro"
        assert db.session.get(Item, identifier(movie)).progress_percent == 25
        assert db.session.get(Item, identifier(show)).ownership_status == "wishlist"
        db.engine.dispose()
    assert submit(game + "/personal", {"progress_percent": ""}).status_code == 302
    assert client.get("/analytics/pick?media=game").json["item"]["progress_percent"] is None


def test_migration_leaves_legacy_ratings_and_unknown_progress_intact(app, tmp_path):
    database = tmp_path / "previous.sqlite3"
    with app.app_context():
        migrate_file(database, "0005")
    with sqlite3.connect(database) as connection:
        connection.executemany("INSERT INTO media_titles (id, media_type, title) VALUES (?, ?, ?)",
                               [(1, "game", "Older Game"), (2, "tv", "Older TV"), (3, "movie", "Older Movie")])
        connection.executemany("INSERT INTO collection_items "
                               "(title_id, ownership_status, progress, personal_rating, favourite) VALUES (?, ?, ?, ?, ?)",
                               [(1, "owned", "In progress", 4, 1), (2, "owned", "Watched", 5, 0),
                                (3, "wishlist", None, None, 0)])
    with app.app_context():
        migrate_file(database, "head")
    with sqlite3.connect(database) as connection:
        rows = connection.execute("SELECT progress, progress_percent, progress_updated_at, personal_rating, favourite, "
                                  "ownership_status FROM collection_items ORDER BY title_id").fetchall()
    assert rows == [("Playing", None, None, 4, 1, "owned"), ("Completed", None, None, 5, 0, "owned"),
                    (None, None, None, None, 0, "wishlist")]


def test_blade_artwork_prioritises_favourites_and_preserves_category(app, client):
    with app.app_context():
        ids = []
        for number, media, ownership, favourite in [(1,"game","owned",False),(2,"game","owned",True),
                                                    (3,"game","wishlist",True),(4,"movie","owned",True)]:
            cover = Artwork(path=f"covers/{number}.webp", digest=str(number)*64, role="cover",
                            width=400, height=600, size=100)
            db.session.add(Item(title=Title(title=f"Artwork {number}", media_type=media, cover=cover),
                                ownership_status=ownership, favourite=favourite, personal_rating=5 if number == 1 else None))
            db.session.flush()
            ids.append(cover.id)
        db.session.commit()
        assert blade_covers("owned", "collage", Title.media_type)["game"] == [ids[1], ids[0]]
        assert blade_covers("owned", "static", Title.media_type)["game"] == [ids[1]]
        assert blade_covers("owned", "minimal", Title.media_type)["game"] == []
        assert blade_covers("wishlist", "collage", Title.media_type)["game"] == [ids[2]]
    assert b"blade-collage" in client.get("/home").data


@pytest.mark.parametrize("volume", [1000, 5000, 10000])
def test_bounded_shelf_batches(app, client, volume):
    with app.app_context():
        platforms = db.session.scalars(select(Platform).order_by(Platform.id).limit(3)).all()
        platforms[2].visible = False
        db.session.execute(db.insert(Title), [{"id": i, "title": f"Library Game {i:05}", "media_type": "game"}
                                              for i in range(1, volume + 1)])
        db.session.execute(db.insert(Item), [{"id": i, "title_id": i, "ownership_status": "owned",
                                              "platform_id": platforms[(i - 1) % 3].id} for i in range(1, volume + 1)])
        db.session.commit()
        jump = platforms[1].id
    url = "/collection/owned/game"
    started = perf_counter()
    initial = client.get(url)
    first = perf_counter() - started
    started = perf_counter()
    second = client.get(url + "?fragment=1&offset=48")
    subsequent = perf_counter() - started
    left, right = card_ids(initial), card_ids(second)
    assert len(left) == len(right) == 48 and not set(left) & set(right)
    assert left == sorted(left) and right == sorted(right)
    assert all((item - 1) % 3 == 0 for item in left + right)
    assert all((item - 1) % 3 == 1 for item in card_ids(client.get(url + f"?platform={jump}")))
    assert b'data-more="0"' in client.get(url + "?fragment=1&offset=10000").data
    assert len(initial.data) < 100_000 and len(second.data) < 60_000
    assert first < 5 and subsequent < 5
    print(f"{volume:,} entries: initial {first:.3f}s; subsequent {subsequent:.3f}s")
