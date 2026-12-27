from datetime import timedelta

from flask import current_app
from sqlalchemy import delete, exists, select, update

from .catalogue import apply_metadata
from .images import cleanup
from .models import Artwork, CustomList, External, Item, Platform, ProviderField, Season, SeasonArtwork, SeasonEdit, Title, TitleArtwork, db, now

TMDB_LIFETIME = timedelta(days=180)


def expiry(provider):
    return now() + TMDB_LIFETIME if provider == "tmdb" else None


def mark_fields(title, payload, expires_at, provider, provider_id, source_url):
    existing = {row.field: row for row in title.provider_fields}
    for field in payload:
        row = existing.get(field)
        if row is None:
            row = ProviderField(field=field)
            title.provider_fields.append(row)
        row.expires_at = expires_at
        row.provider = provider
        row.provider_id = provider_id
        row.source_url = source_url


def expire():
    moment = now()
    stale = db.session.scalars(select(ProviderField).where(ProviderField.expires_at <= moment)).all()
    grouped = {}
    for row in stale:
        grouped.setdefault(row.title_id, []).append(row)
    for title_id, rows in grouped.items():
        title = db.session.get(Title, title_id)
        overrides = {row.field: row.value for row in title.overrides}
        values = {}
        for row in rows:
            value = overrides.get(row.field)
            if row.field == "title" and not value:
                value = title.local_label or {
                    "movie": "Untitled movie", "tv": "Untitled TV series",
                }.get(title.media_type, f"Untitled {title.media_type} release")
            values[row.field] = value
            title.provider_fields.remove(row)
        # Preserve a manually recorded or freshly refreshed year independently of its date.
        if "release_year" in values and "release_date" not in values and title.release_date:
            values.pop("release_year")
        apply_metadata(title, values)

    expired_links = exists().where(Season.item_id == SeasonArtwork.item_id, Season.number == SeasonArtwork.season,
                                   Season.expires_at <= moment)
    removed = db.session.execute(delete(SeasonArtwork).where(expired_links).execution_options(synchronize_session=False))
    db.session.execute(update(Season).where(Season.expires_at <= moment).values(
        provider=None, episodes=None, poster=None, expires_at=None))
    expired_art = select(Artwork.id).where(Artwork.expires_at <= moment)
    has_expired_art = db.session.scalar(expired_art.limit(1)) is not None
    if has_expired_art:
        db.session.execute(delete(SeasonArtwork).where(SeasonArtwork.asset_id.in_(expired_art)))
        for model, columns in ((Title, ("cover_id", "thumbnail_id")), (Item, ("cover_id", "thumbnail_id")),
                               (SeasonEdit, ("image_id",)), (Platform, ("logo_id",)), (CustomList, ("cover_id",))):
            for column in columns:
                db.session.execute(update(model).where(getattr(model, column).in_(expired_art)).values({column: None}))
        db.session.execute(delete(TitleArtwork).where(TitleArtwork.asset_id.in_(expired_art)))
    db.session.execute(delete(External).where(External.expires_at <= moment))
    db.session.commit()
    if stale:
        from .models import Company, Credit, Genre, MediaCompany, Person, media_genres
        for model, linked_id in ((Person, Credit.person_id), (Company, MediaCompany.company_id),
                                 (Genre, media_genres.c.genre_id)):
            db.session.execute(delete(model).where(~exists().where(linked_id == model.id)))
        db.session.commit()
    if has_expired_art or removed.rowcount:
        cleanup()


def expire_if_due():
    import time
    app = current_app
    if app.extensions.get("retention_checked", 0) <= time.monotonic():
        with app.extensions["storage_lock"]:
            if app.extensions.get("retention_checked", 0) <= time.monotonic():
                expire()
                app.extensions["retention_checked"] = time.monotonic() + 60
