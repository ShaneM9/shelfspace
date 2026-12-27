import re
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import joinedload

from .config import CATEGORY_LABELS
from .models import (Company, Credit, Format, GameDetails, Genre, Item, MediaCompany, MovieDetails,
                     Override, Person, Platform, Title,
                     TVDetails, TelevisionOwnership, db)

COMMON = {
    "title": ("Title", "text"), "original_title": ("Original title", "text"),
    "description": ("Description", "textarea"), "release_date": ("Release date", "date"),
    "release_year": ("Release year", "number"), "runtime_minutes": ("Runtime in minutes", "number"),
    "genres": ("Genres (comma separated)", "text"), "original_language": ("Original language", "text"),
    "community_rating": ("Community rating", "decimal"), "community_rating_scale": ("Rating scale", "number"),
    "community_rating_count": ("Rating count", "number"),
}
DETAILS = {
    "game": (GameDetails, {"classification": ("Age classification", "text"),
        "storyline": ("Storyline", "textarea"), "franchise": ("Franchise", "text"),
        "modes": ("Game modes", "text"), "developers": ("Developers", "text"), "publishers": ("Publishers", "text")}),
    "movie": (MovieDetails, {"director": ("Director", "text"), "cast": ("Cast", "text"),
        "production": ("Production companies", "text"), "country": ("Country", "text"),
        "classification": ("Age classification", "text")}),
    "tv": (TVDetails, {"classification": ("Age classification", "text"),
        "cast": ("Cast", "text"), "production": ("Networks or production companies", "text"),
        "last_air_date": ("Last air date", "date"), "status": ("Series status", "text"),
        "seasons": ("Seasons", "number"), "episodes": ("Episodes", "number")}),
}
OWNERSHIP = {
    "edition": ("Edition", "text"), "region": ("Region", "text"), "condition": ("Condition", "text"),
    "digital_storefront": ("Digital storefront", "text"), "purchase_date": ("Purchase date", "date"),
    "purchase_price_minor_units": ("Purchase price", "money"), "purchase_currency": ("Purchase currency", "text"),
    "target_price_minor_units": ("Target price", "money"), "target_currency": ("Target currency", "text"),
    "wishlist_priority": ("Wishlist priority", "text"), "purchase_url": ("Purchase link", "url"),
    "personal_rating": ("Personal rating out of 5", "decimal"), "notes": ("Notes", "textarea"),
}
SORTS = {"title": "Title", "release": "Release date", "added": "Date added",
         "community": "Community rating", "personal": "Personal rating",
         "format": "Platform / format", "genre": "Genre"}

SORTS.update(progress="Last progress update", completed="Completion date", started="Date started")


def scalar(value, kind):
    value = str(value or "").strip() if value != 0 else "0"
    if not value:
        return None
    try:
        if kind == "date":
            return date.fromisoformat(value)
        if kind in {"decimal", "money", "number"}:
            amount = Decimal(value)
            if not amount.is_finite() or not 0 <= amount <= 10_000_000:
                raise ValueError
            if kind == "decimal":
                return float(amount)
            multiplier = 100 if kind == "money" else 1
            if amount * multiplier != int(amount * multiplier):
                raise ValueError
            return int(amount * multiplier)
        if kind == "url":
            url = urlsplit(value)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
                raise ValueError
            if any(ord(char) < 33 for char in value) or "\\" in value:
                raise ValueError
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ValueError("Enter a valid value.") from exc
    return value[:10000 if kind == "textarea" else 1000]


def change_fields(target, data, fields):
    for name, (label, kind) in fields.items():
        if name in data:
            try:
                setattr(target, name, scalar(data[name], kind))
            except ValueError as exc:
                raise ValueError(f"{label} has an invalid value.") from exc


def set_genres(title, value):
    names = dict.fromkeys(word.strip()[:100] for word in value.split(",") if word.strip())
    records = []
    for name in names:
        genre = db.session.scalar(select(Genre).where(Genre.name == name))
        if genre is None:
            genre = Genre(name=name)
            db.session.add(genre)
        if genre not in records:
            records.append(genre)
    title.genres = records


def detail_groups(kind):
    """Reuse the existing detail rows. Shared video fields have a single owner."""
    if kind in CATEGORY_LABELS:
        yield "movie", DETAILS["movie"][1]
        yield "tv", {k: v for k, v in DETAILS["tv"][1].items() if k not in DETAILS["movie"][1]}
    else:
        yield kind, DETAILS[kind][1]


def detail_fields(kind):
    return {name: value for _, fields in detail_groups(kind) for name, value in fields.items()}


def extra_values(title):
    return {name: getattr(detail, name) for key, _ in detail_groups(title.media_type)
            if (detail := getattr(title, key)) is not None
            for name in ("platform_releases", "links", "season_info") if hasattr(detail, name)}


def field_values(title):
    values = {name: getattr(title, name) for name in COMMON if name != "genres"}
    values["genres"] = ", ".join(genre.name for genre in title.genres)
    for key, fields in detail_groups(title.media_type):
        detail = getattr(title, key)
        values.update({name: getattr(detail, name, None) for name in fields})
    return values


CREDIT_FIELDS = {
    "director": ("credits", Person, Credit, "person", "director"),
    "cast": ("credits", Person, Credit, "person", "cast"),
    "production": ("companies", Company, MediaCompany, "company", "production"),
    "developers": ("companies", Company, MediaCompany, "company", "developer"),
    "publishers": ("companies", Company, MediaCompany, "company", "publisher"),
}


def sync_credits(title, field, value, matched_records):
    group, entity, association, relation, role = CREDIT_FIELDS[field]
    links = getattr(title, group)
    existing = {getattr(link, relation).name.casefold(): link for link in links if link.role == role}
    wanted = {}
    for text in (value or "").split(","):
        name = text.strip()
        if name:
            wanted.setdefault(name.casefold(), name)
    for key, link in existing.items():
        if key not in wanted:
            links.remove(link)
    for position, (key, name) in enumerate(wanted.items()):
        if key in existing:
            existing[key].position = position
            continue
        record_key = (entity, key)
        if record_key not in matched_records:
            record = db.session.scalar(select(entity).where(entity.name == name))
            matched_records[record_key] = record if record is not None else entity(name=name)
        record = matched_records[record_key]
        links.append(association(role=role, position=position, **{relation: record}))


def apply_metadata(title, data, manual=False):
    before = field_values(title)
    change_fields(title, data, {key: val for key, val in COMMON.items() if key != "genres"})
    if not title.title:
        raise ValueError("Enter a title.")
    if (title.release_date and "release_date" in data and "release_year" not in data
            and not any(override.field == "release_year" for override in title.overrides)):
        title.release_year = title.release_date.year
    if title.release_year is not None and not 1 <= title.release_year <= 9999:
        raise ValueError("Enter a valid release year.")
    if "genres" in data:
        set_genres(title, data["genres"] or "")
    matched_records = {}
    for key, fields in detail_groups(title.media_type):
        detail = getattr(title, key)
        if detail is None:
            if key != title.media_type and not any(data.get(name) for name in fields):
                if key != "tv" or not data.get("season_info"):
                    continue
            detail = DETAILS[key][0]()
            setattr(title, key, detail)
        change_fields(detail, data, fields)
        for field in fields:
            if field in CREDIT_FIELDS and field in data and before[field] != getattr(detail, field):
                sync_credits(title, field, getattr(detail, field), matched_records)
        for field in ("platform_releases", "links", "season_info"):
            if hasattr(detail, field) and field in data and not manual:
                setattr(detail, field, data[field])
    if manual:
        after = field_values(title)
        overrides = {override.field: override for override in title.overrides}
        provenance = {row.field: row for row in title.provider_fields}
        for field, value in after.items():
            if before[field] != value:
                if field in provenance:
                    title.provider_fields.remove(provenance[field])
                if field == "title":
                    title.local_label = value
                override = overrides.get(field)
                if override is None:
                    override = Override(field=field)
                    title.overrides.append(override)
                override.value = value.isoformat() if isinstance(value, date) else value


def apply_ownership(item, data):
    change_fields(item, data, OWNERSHIP)
    for name, model in (("platform", Platform), ("format", Format)):
        if f"{name}_id" in data:
            selected = scalar(data[f"{name}_id"], "number")
            current = getattr(item, name)
            if not data[f"{name}_id"] and current is not None and not current.visible:
                continue
            record = db.session.get(model, selected) if selected else None
            if record is not None and not record.visible:
                raise ValueError(f"Select a visible {name}.")
            if selected and record is None:
                raise ValueError(f"Select a valid {name}.")
            if name == "platform" and item.title.media_type != "game":
                record = None
            setattr(item, name, record)
    if item.personal_rating is not None and not 0 <= item.personal_rating <= 5:
        raise ValueError("Enter a personal rating between zero and five.")
    for field in ("purchase_currency", "target_currency"):
        value = getattr(item, field)
        if value and not re.fullmatch("[A-Za-z]{3}", value):
            raise ValueError("Enter a three-letter currency code.")
        if value:
            setattr(item, field, value.upper())
    for field in ("is_complete_in_box", "includes_manual"):
        if field in data:
            setattr(item, field, {"yes": True, "no": False}.get(data[field]))
    from .progress import save_progress
    save_progress(item, data)
    if item.title.media_type == "tv" and "wish_season" in data:
        number = scalar(data.get("wish_season"), "number")
        if number is not None:
            total = item.title.tv.seasons if item.title.tv else None
            if total and number > total:
                raise ValueError("Choose a season within the show's season count.")
            if not 1 <= number <= 999:
                raise ValueError("Choose a season between 1 and 999.")
            item.television = item.television or TelevisionOwnership()
            item.television.scope = "Individual season"
            item.television.selection = str(number)
        elif item.wish_season:
            item.television.scope = item.television.selection = None
    elif item.title.media_type == "tv" and "tv_scope" in data:
        item.television = item.television or TelevisionOwnership()
        item.television.scope = scalar(data["tv_scope"], "text")
        item.television.selection = scalar(data.get("tv_selection"), "text")


def existing_title(media_type, name, year):
    query = select(Title).where(Title.media_type == media_type, Title.title == name)
    if year:
        return db.session.scalar(query.where(Title.release_year == year).order_by(Title.id).limit(1))
    matches = db.session.scalars(query.order_by(Title.id).limit(2)).all()
    if len(matches) == 1:
        return matches[0]
    return db.session.scalar(query.where(Title.release_year.is_(None)).order_by(Title.id).limit(1))


def eager_items():
    return select(Item).options(
        joinedload(Item.title).joinedload(Title.cover),
        joinedload(Item.title).joinedload(Title.thumbnail),
        joinedload(Item.cover), joinedload(Item.thumbnail), joinedload(Item.television),
        joinedload(Item.platform).joinedload(Platform.logo), joinedload(Item.format),
    )


def title_match(query):
    return or_(Title.title.icontains(query, autoescape=True), Title.original_title.icontains(query, autoescape=True))


def title_sort_key(ignore_article):
    title = func.ltrim(Title.title)
    if ignore_article:
        title = case((func.lower(func.substr(title, 1, 4)) == "the ", func.ltrim(func.substr(title, 5))), else_=title)
    return title.collate("NOCASE")


def order_items(query, key, ignore_article=True):
    genre = (select(func.min(Genre.name)).select_from(Title.genres.property.secondary)
             .join(Genre).where(Title.genres.property.secondary.c.title_id == Title.id)
             .correlate(Title).scalar_subquery())
    format_name = func.coalesce(Platform.name, Format.name)
    rating = Title.community_rating / func.nullif(Title.community_rating_scale, 0)
    order = {"release": Title.release_date.desc().nulls_last(),
             "added": Item.added_at.desc(), "community": rating.desc().nulls_last(),
             "personal": Item.personal_rating.desc().nulls_last(),
             "progress": Item.progress_updated_at.desc().nulls_last(),
             "completed": Item.progress_completed_on.desc().nulls_last(),
             "started": Item.progress_started_on.desc().nulls_last(),
             "format": format_name.asc().nulls_last(), "genre": genre.asc().nulls_last()}
    if key in order:
        query = query.order_by(order[key])
    return query.order_by(title_sort_key(ignore_article).asc(), Item.id.asc())
