"""Local SQL aggregates shared by the collection dashboards."""
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import JSON, Integer, and_, case, cast, func, select

from .config import COLLECTIONS as MEDIA
from .models import (
    Artwork, Company, Credit, CustomList, Format, GameDetails, Genre, Item, MediaCompany, Membership,
    MovieDetails, Person, Platform, Season, TVDetails, TelevisionOwnership, Title, TitleArtwork, db, media_genres,
)

RELEASE_YEAR = func.coalesce(cast(func.strftime("%Y", Title.release_date), Integer), Title.release_year)
DECADE = cast(RELEASE_YEAR / 10, Integer) * 10
COMMUNITY = case((and_(Title.community_rating_scale > 0, Title.community_rating >= 0,
                        Title.community_rating <= Title.community_rating_scale),
                  5.0 * Title.community_rating / Title.community_rating_scale))
PURCHASE = and_(Item.purchase_price_minor_units >= 0, func.length(Item.purchase_currency) == 3)
PHYSICAL_FORMATS = ("physical", "vhs", "betamax", "laserdisc", "video cd", "dvd",
                    "blu-ray", "hd-dvd", "4k ultra hd blu-ray")
STYLE = case(
    (Format.id.is_(None), "Unspecified"),
    (func.lower(Format.name) == "digital", "Digital"),
    (func.lower(Format.name).in_(PHYSICAL_FORMATS), "Physical"),
    else_="Unclassified format",
)

HEALTH = {
    "cover": ("Cover artwork", None, func.coalesce(Item.cover_id, Title.cover_id).is_not(None)),
    "release": ("Release information", None, RELEASE_YEAR.is_not(None)),
    "description": ("Description", None, func.length(func.trim(Title.description)) > 0),
    "genre": ("Genre", None, Title.genres.any()),
    "community": ("Community rating", None, COMMUNITY.is_not(None)),
    "personal": ("Personal rating", None, Item.personal_rating.is_not(None)),
    "platform": ("Platform", "game", Item.platform_id.is_not(None)),
    "format": ("Media format", None, Item.format_id.is_not(None)),
    "movie_runtime": ("Movie runtime", "movie", Title.runtime_minutes > 0),
    "tv_runtime": ("Episode runtime", "tv", Title.runtime_minutes > 0),
    "seasons": ("Series season count", "tv", TVDetails.seasons > 0),
    "episodes": ("Series episode count", "tv", TVDetails.episodes > 0),
    "studio": ("Developer or publisher", "game", Title.companies.any(MediaCompany.role.in_(("developer", "publisher")))),
    "director": ("Director", "movie", Title.credits.any(Credit.role == "director")),
    "purchase": ("Recorded purchase price and currency", "owned", PURCHASE),
}


MEDIA_RANKINGS = {
    "developer": ("Developers", ("game",), lambda name: company_match("developer", name)),
    "publisher": ("Publishers", ("game",), lambda name: company_match("publisher", name)),
    "director": ("Directors", ("movie", "sports", "music"), lambda name: credit_match("director", name)),
    "cast": ("Actors", ("movie", "tv", "sports", "music"), lambda name: credit_match("cast", name)),
    "production": ("Production companies", ("movie", "sports", "music"), lambda name: company_match("production", name)),
    "runtime": ("Movie runtime", ("movie",), lambda value: Title.runtime_minutes == value),
    "country": ("Countries", ("movie",), lambda name: Title.movie.has(MovieDetails.country == name)),
    "network": ("Networks or production companies", ("tv",), lambda name: Title.tv.has(TVDetails.production == name)),
    "series_status": ("Series status", ("tv",), lambda name: Title.tv.has(TVDetails.status == name)),
}


def company_match(role, name):
    return Title.companies.any((MediaCompany.role == role) & MediaCompany.company.has(Company.name == name))


def credit_match(role, name):
    return Title.credits.any((Credit.role == role) & Credit.person.has(Person.name == name))


def title_backdrop():
    return (select(TitleArtwork.asset_id).join(Artwork).where(
        TitleArtwork.title_id == Title.id, Artwork.role == "backdrop",
    ).order_by(TitleArtwork.asset_id).limit(1).correlate(Title).scalar_subquery())


def valid_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class Scope:
    media: str = "all"
    ownership: str = "owned"
    platform: int | None = None
    format: int | None = None
    decade: int | None = None
    start: date | None = None
    end: date | None = None
    count: str = "entries"
    medium: str | None = None

    @classmethod
    def from_args(cls, args):
        media = args.get("media", "all")
        owner = args.get("ownership", "owned")
        return cls(media if media in MEDIA else "all", owner if owner in ("owned", "wishlist", "all") else "owned",
                   args.get("platform", type=int) if media in ("all", "game") else None,
                   args.get("format", type=int), args.get("decade", type=int),
                   valid_date(args.get("start")), valid_date(args.get("end")),
                   "entries" if args.get("count") == "entries" else "titles",
                   args.get("medium") if args.get("medium") in ("physical", "digital") else None)

    def criteria(self):
        filters = []
        if self.media in MEDIA:
            filters.append(Title.media_type == self.media)
        if self.ownership != "all":
            filters.append(Item.ownership_status == self.ownership)
        for column, value in ((Item.platform_id, self.platform), (Item.format_id, self.format),
                              (DECADE, self.decade)):
            if value is not None:
                filters.append(column == value)
        if self.medium:
            names = PHYSICAL_FORMATS if self.medium == "physical" else ("digital",)
            filters.append(Item.format.has(func.lower(Format.name).in_(names)))
        if self.start:
            filters.append(Item.added_at >= self.start.isoformat())
        if self.end:
            filters.append(func.date(Item.added_at) <= self.end.isoformat())
        return filters


def _distinct(query):
    return func.count(func.distinct(query))


def ratio(part, whole):
    return round(100 * part / whole, 1) if whole else None


class Analytics:
    def __init__(self, scope=None):
        self.scope = scope or Scope()
        self.filters = self.scope.criteria()
        self.count = _distinct(Item.title_id) if self.scope.count == "titles" else func.count(Item.id)

    def query(self, *columns):
        return select(*columns).select_from(Item).join(Title).where(*self.filters)

    def rows(self, query):
        return db.session.execute(query).all()

    def overview(self):
        row = db.session.execute(self.query(
            func.count(Item.id).label("entries"), _distinct(Item.title_id).label("titles"),
            _distinct(case((Title.media_type == "game", Item.platform_id))).label("platforms"),
            _distinct(Item.format_id).label("formats"),
            func.count(case((Item.ownership_status == "wishlist", Item.id))).label("wishlist"),
        )).one()
        return dict(row._mapping) | {
            "copies": row.entries - row.titles,
            "lists": db.session.scalar(select(func.count(CustomList.id))),
            "media": dict(self.rows(self.query(Title.media_type, self.count).group_by(Title.media_type))),
            "wishlist_all": db.session.scalar(select(func.count(Item.id)).where(Item.ownership_status == "wishlist")),
        }

    def grouped(self, label, *, join=None, filters=(), limit=None):
        count = self.count.label("total")
        query = self.query(label, count)
        if join is not None:
            query = query.outerjoin(join)
        query = query.where(*filters).group_by(label).order_by(count.desc(), label)
        return self.rows(query.limit(limit) if limit else query)

    def platform_counts(self):
        count = self.count.label("total")
        return self.rows(self.query(Platform.name, count, Platform.id, Platform.logo_id, Platform.visible)
                         .outerjoin(Platform).where(Title.media_type == "game")
                         .group_by(Platform.id).order_by(count.desc(), Platform.name))

    def format_counts(self):
        count = self.count.label("total")
        return self.rows(self.query(Format.name, count, Format.id, Format.visible).outerjoin(Format)
                         .group_by(Format.id).order_by(count.desc(), Format.name))

    def style_counts(self):
        return self.grouped(STYLE, join=Format)

    def title_styles(self):
        styles = self.query(
            func.count(func.distinct(STYLE)).label("styles"),
            func.min(STYLE).label("style"),
        ).outerjoin(Format).group_by(Title.id).subquery()
        label = case((styles.c.styles > 1, "Mixed formats"), else_=styles.c.style)
        count = func.count()
        return self.rows(select(label, count).group_by(label).order_by(count.desc(), label))

    def genres(self, kind=None, limit=12):
        count = self.count.label("total")
        query = (self.query(Genre.name, count).join(media_genres, media_genres.c.title_id == Title.id)
                 .join(Genre, Genre.id == media_genres.c.genre_id))
        if kind:
            query = query.where(Title.media_type == kind)
        return self.rows(query.group_by(Genre.id).order_by(count.desc(), Genre.name).limit(limit))

    def credits(self, role, kind=None, limit=5):
        entity, association = (Person, Credit) if role in ("director", "cast") else (Company, MediaCompany)
        foreign_key = Credit.person_id if entity is Person else MediaCompany.company_id
        count = self.count.label("total")
        query = (self.query(entity.name, count).join(association, association.title_id == Title.id)
                 .join(entity, entity.id == foreign_key).where(association.role == role))
        if kind:
            query = query.where(Title.media_type == kind)
        return self.rows(query.group_by(entity.id).order_by(count.desc(), entity.name).limit(limit))

    def details_grouped(self, column, model, limit=8, kind=None):
        filters = [func.length(func.trim(column)) > 0]
        if kind:
            filters.append(Title.media_type == kind)
        return self.grouped(column, join=model, filters=filters, limit=limit)

    def release(self):
        valid = RELEASE_YEAR.between(1, 9999)
        rows = self.rows(self.query(RELEASE_YEAR, func.count(Item.id), _distinct(Item.title_id))
                         .where(valid).group_by(RELEASE_YEAR).order_by(RELEASE_YEAR))
        media_rows = self.rows(self.query(RELEASE_YEAR, Title.media_type, self.count)
                               .where(valid).group_by(RELEASE_YEAR, Title.media_type).order_by(RELEASE_YEAR))
        decades = self.grouped(DECADE, filters=(valid,))
        missing = db.session.scalar(self.query(self.count).where(~valid | RELEASE_YEAR.is_(None)))
        eligible = self.query(Title.title, func.min(Item.id).label("id"), RELEASE_YEAR.label("year"),
                              Title.release_date, func.max(func.coalesce(Item.cover_id, Title.cover_id)).label("cover"))
        eligible = eligible.where(valid).group_by(Title.id)
        earliest = db.session.execute(eligible.order_by(RELEASE_YEAR, Title.release_date.asc().nulls_last(),
                                                       Title.title, Title.id).limit(1)).first()
        latest = db.session.execute(eligible.order_by(RELEASE_YEAR.desc(), Title.release_date.desc().nulls_last(),
                                                     Title.title, Title.id).limit(1)).first()
        dates = db.session.execute(self.query(func.min(Title.release_date), func.max(Title.release_date))).one()
        return dict(years=rows, media=media_rows, decades=decades, missing=missing, oldest=earliest,
                    newest=latest, exact_dates=dates)

    def growth(self, today=None):
        today = today or date.today()
        month = func.strftime("%Y-%m", Item.added_at)
        start = today.replace(day=1)
        week = today - timedelta(days=today.weekday())
        year = today.replace(month=1, day=1)
        totals = db.session.execute(self.query(
            *(func.count(case((and_(func.date(Item.added_at) >= day.isoformat(),
                                    func.date(Item.added_at) <= today.isoformat()), Item.id)))
              for day in (week, start, year)),
            func.min(Item.added_at), func.max(Item.added_at))).one()
        rows = self.rows(self.query(month, Title.media_type, func.count(Item.id))
                         .where(month.is_not(None)).group_by(month, Title.media_type).order_by(month))
        monthly = {}
        for period, _, count in rows:
            monthly[period] = monthly.get(period, 0) + count
        peak = max(monthly.values(), default=0)
        return dict(peak=peak, busiest=[period for period, count in monthly.items() if count == peak], week=totals[0], month=totals[1], year=totals[2], first=totals[3], last=totals[4], rows=rows)

    def ratings(self):
        # A community rating belongs to a canonical title; personal ratings belong to copies.
        sample = self.query(Title.id, COMMUNITY.label("rating")).where(COMMUNITY.is_not(None))
        if self.scope.count == "titles":
            sample = sample.distinct()
        community = sample.subquery()
        ratings = db.session.execute(select(func.avg(community.c.rating), func.count()).select_from(community)).one()
        personal = db.session.execute(self.query(func.avg(Item.personal_rating), func.count(Item.personal_rating))).one()
        buckets = self.rows(self.query(func.round(Item.personal_rating, 0), func.count(Item.id))
                            .where(Item.personal_rating.is_not(None)).group_by(func.round(Item.personal_rating, 0)))
        community_bins = self.rows(select(func.round(community.c.rating, 0), func.count())
                                   .group_by(func.round(community.c.rating, 0)))
        paired = db.session.execute(self.query(func.avg(Item.personal_rating), func.avg(COMMUNITY), func.count(Item.id))
                                    .where(Item.personal_rating.is_not(None), COMMUNITY.is_not(None))).one()
        return dict(community=ratings, personal=personal, buckets=buckets, community_bins=community_bins, paired=paired)

    def ranking(self, kind=None, metric="community", low=False, limit=5):
        rating = {"community": COMMUNITY, "personal": func.max(Item.personal_rating), "runtime": Title.runtime_minutes}[metric]
        query = self.query(Title.title, func.min(Item.id).label("id"), rating.label("rating"),
                           Title.community_rating_count.label("votes"), RELEASE_YEAR.label("year"),
                           func.min(Platform.name).label("platform"),
                           func.max(func.coalesce(Item.cover_id, Title.cover_id)).label("cover")).outerjoin(Platform)
        if kind:
            query = query.where(Title.media_type == kind)
        query = query.group_by(Title.id).having(rating.is_not(None))
        if metric == "community":
            query = query.having(Title.community_rating_count >= 5)
        if metric == "runtime":
            query = query.having(rating > 0)
        return self.rows(query.order_by(rating.asc() if low else rating.desc(),
                                        Title.community_rating_count.desc(), Title.title, Title.id).limit(limit))

    def finances(self):
        owned = self.query(Item.purchase_currency.label("currency"), func.sum(Item.purchase_price_minor_units).label("total"),
                           func.avg(Item.purchase_price_minor_units).label("average"),
                           func.max(Item.purchase_price_minor_units).label("maximum"),
                           func.count(Item.id).label("priced_count")).where(Item.ownership_status == "owned", PURCHASE)
        target = (self.query(Item.target_currency, func.sum(Item.target_price_minor_units), func.count(Item.id))
                  .where(Item.ownership_status == "wishlist", Item.target_price_minor_units >= 0,
                         func.length(Item.target_currency) == 3).group_by(Item.target_currency))
        spending = self.rows(owned.group_by(Item.purchase_currency).order_by(Item.purchase_currency))
        groups = self.rows(self.query(Item.purchase_currency, Title.media_type, Platform.name,
                                      func.sum(Item.purchase_price_minor_units))
                           .outerjoin(Platform).where(Item.ownership_status == "owned", PURCHASE)
                           .group_by(Item.purchase_currency, Title.media_type, Platform.id)
                           .order_by(Item.purchase_currency, Title.media_type, Platform.name))
        denominator = db.session.scalar(self.query(func.count(Item.id)).where(Item.ownership_status == "owned"))
        return dict(owned=spending, groups=groups, target=self.rows(target), denominator=denominator,
                    priced=sum(row.priced_count for row in spending))

    def applicable(self, scope_filter):
        if scope_filter == "owned":
            return Item.ownership_status == "owned"
        return Title.media_type == scope_filter if scope_filter else True

    def health(self):
        columns = []
        for _, scope, condition in HEALTH.values():
            applies = self.applicable(scope)
            columns.extend((func.count(case((applies, Item.id))), func.count(case((and_(applies, condition), Item.id)))))
        values = db.session.execute(self.query(*columns).outerjoin(TVDetails)).one()
        return [(key, name, values[i * 2 + 1], values[i * 2], ratio(values[i * 2 + 1], values[i * 2]))
                for i, (key, (name, _, _)) in enumerate(HEALTH.items()) if values[i * 2]]

    def incomplete(self, field):
        _, scope, condition = HEALTH[field]
        return self.rows(self.query(Item.id, Title.title, Title.media_type)
                         .outerjoin(TVDetails).where(self.applicable(scope), func.coalesce(condition, False) == False)
                         .order_by(Title.title, Item.id).limit(100))

    def runtimes(self):
        movies = self.query(Title.id, Title.runtime_minutes.label("minutes")).where(
            Title.media_type == "movie", Title.runtime_minutes > 0)
        if self.scope.count == "titles":
            movies = movies.distinct()
        movies = movies.subquery()
        movie = db.session.execute(select(func.count(), func.sum(movies.c.minutes), func.avg(movies.c.minutes))).one()

        tv = (self.query(Title.id, Title.runtime_minutes.label("minutes"), TVDetails.seasons, TVDetails.episodes)
              .outerjoin(TVDetails).where(Title.media_type == "tv").distinct().subquery())
        television = db.session.execute(select(func.count(), func.sum(case((tv.c.seasons > 0, tv.c.seasons))),
                                               func.sum(case((tv.c.episodes > 0, tv.c.episodes))),
                                               func.avg(case((tv.c.minutes > 0, tv.c.minutes))))).one()
        return movie, television

    def owned_video(self):
        # Aggregate per copy to avoid multiplying a title by the number of seasons.
        saved = (select(func.json_group_object(Season.number, Season.episode_count, type_=JSON))
                 .where(Season.item_id == Item.id).correlate(Item).scalar_subquery())
        return self.rows(self.query(Item.id, Title.id.label("title_id"), Title.media_type, Title.runtime_minutes,
                                    Format.name.label("format"), TelevisionOwnership.scope, TelevisionOwnership.selection,
                                    TVDetails.seasons, TVDetails.episodes, TVDetails.season_info,
                                    saved.label("saved_seasons"))
                         .outerjoin(Format).outerjoin(TelevisionOwnership).outerjoin(TVDetails)
                         .where(Item.ownership_status == "owned", Title.media_type.in_(("movie", "tv")))
                         .order_by(Title.id, Item.id))

    def random_pick(self, media="all", pending=False, excluded=()):
        query = self.query(Item.id, Title.title, Title.media_type, RELEASE_YEAR.label("year"),
                           func.coalesce(Item.cover_id, Title.cover_id).label("cover"), Item.progress,
                           Title.description, Platform.name.label("platform"), Title.runtime_minutes.label("runtime"),
                           Item.progress_percent,
                           (Item.personal_rating * 2).label("personal"), (COMMUNITY * 2).label("community"),
                           title_backdrop().label("backdrop"), Title).outerjoin(Platform)
        query = query.where(Item.ownership_status == "owned")
        if media in MEDIA:
            query = query.where(Title.media_type == media)
        if pending:
            query = query.where(Item.progress.in_(("Unplayed", "Unwatched", "Not listened")))
        query = query.order_by(func.random()).limit(1)
        if excluded:
            row = db.session.execute(query.where(Title.id.not_in(
                select(Item.title_id).where(Item.id.in_(excluded))))).first()
            if row is not None:
                return row
        return db.session.execute(query).first()

    def lowest_popularity_gem(self):
        return db.session.execute(self.query(Item.id, Title.title, COMMUNITY.label("rating"),
                                              Title.community_rating_count.label("votes"),
                                              func.coalesce(Item.cover_id, Title.cover_id).label("cover"))
                                  .where(COMMUNITY >= 4, Title.community_rating_count.between(5, 100))
                                  .order_by(COMMUNITY.desc(), Title.community_rating_count, Title.title, Item.id)
                                  .limit(1)).first()

    def variety(self):
        genres = db.session.scalar(self.query(_distinct(Genre.id)).join(media_genres, media_genres.c.title_id == Title.id)
                                    .join(Genre, Genre.id == media_genres.c.genre_id))
        mixed = select(Membership.list_id).join(Item, Item.id == Membership.item_id).join(Title).group_by(
            Membership.list_id).having(_distinct(Title.media_type) > 1)
        return genres, db.session.scalar(select(func.count()).select_from(mixed.subquery()))
