from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import UniqueConstraint

db = SQLAlchemy()


def now():
    return datetime.utcnow()


class JellyfinConfig(db.Model):
    __tablename__ = "jellyfin_config"
    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.JSON, nullable=False)


class DigitalMedia(db.Model):
    __tablename__ = "jellyfin_media"
    id = db.Column(db.String, primary_key=True)
    kind = db.Column(db.String, nullable=False, index=True)
    library = db.Column(db.String, nullable=False)
    series = db.Column(db.String, index=True)
    title = db.Column(db.String, nullable=False)
    year = db.Column(db.Integer)
    info = db.Column(db.JSON, nullable=False)


class DigitalMatch(db.Model):
    __tablename__ = "jellyfin_matches"
    item_id = db.Column(db.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True)
    state = db.Column(db.String, nullable=False, index=True)
    details = db.Column(db.JSON, nullable=False)


class Artwork(db.Model):
    __tablename__ = "artwork_assets"
    id = db.Column(db.Integer, primary_key=True)
    path = db.Column(db.String, unique=True, nullable=False)
    digest = db.Column(db.String(64), nullable=False, index=True)
    role = db.Column(db.String, nullable=False)
    width = db.Column(db.Integer, nullable=False)
    height = db.Column(db.Integer, nullable=False)
    size = db.Column(db.Integer, nullable=False)
    source = db.Column(db.String)
    source_url = db.Column(db.String)
    attribution = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=now)
    expires_at = db.Column(db.DateTime)
    __table_args__ = (UniqueConstraint("digest", "role"),)


def art_fk():
    return db.Column(db.ForeignKey("artwork_assets.id", ondelete="RESTRICT"))


class Platform(db.Model):
    __tablename__ = "platforms"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String, unique=True, nullable=False)
    position = db.Column(db.Integer, default=0)
    visible = db.Column(db.Boolean, default=True)
    icon = db.Column(db.String, default="▣")
    accent = db.Column(db.String)
    ratio = db.Column(db.Float, default=.73)
    mappings = db.Column(db.JSON, default=dict)
    logo_id = art_fk()
    logo = db.relationship(Artwork)


class Format(db.Model):
    __tablename__ = "formats"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String, unique=True, nullable=False)
    visible = db.Column(db.Boolean, default=True)
    ratio = db.Column(db.Float, default=.69)


media_genres = db.Table(
    "media_genres",
    db.Column("title_id", db.ForeignKey("media_titles.id", ondelete="CASCADE"), primary_key=True),
    db.Column("genre_id", db.ForeignKey("genres.id", ondelete="CASCADE"), primary_key=True),
)


class Genre(db.Model):
    __tablename__ = "genres"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(collation="NOCASE"), unique=True, nullable=False)


class Title(db.Model):
    __tablename__ = "media_titles"
    id = db.Column(db.Integer, primary_key=True)
    media_type = db.Column(db.String, nullable=False, index=True)
    title = db.Column(db.String(collation="NOCASE"), nullable=False, index=True)
    local_label = db.Column(db.String)
    original_title = db.Column(db.String)
    description = db.Column(db.Text)
    release_date = db.Column(db.Date)
    release_year = db.Column(db.Integer, index=True)
    runtime_minutes = db.Column(db.Integer)
    community_rating = db.Column(db.Float)
    community_rating_scale = db.Column(db.Integer)
    community_rating_count = db.Column(db.Integer)
    original_language = db.Column(db.String)
    created_at = db.Column(db.DateTime, default=now)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
    cover_id = art_fk()
    thumbnail_id = art_fk()
    cover = db.relationship(Artwork, foreign_keys=[cover_id])
    thumbnail = db.relationship(Artwork, foreign_keys=[thumbnail_id])
    genres = db.relationship(Genre, secondary=media_genres, order_by=Genre.name)
    game = db.relationship("GameDetails", uselist=False, cascade="all, delete-orphan")
    movie = db.relationship("MovieDetails", uselist=False, cascade="all, delete-orphan")
    tv = db.relationship("TVDetails", uselist=False, cascade="all, delete-orphan")
    external = db.relationship("External", cascade="all, delete-orphan")
    overrides = db.relationship("Override", cascade="all, delete-orphan")
    provider_fields = db.relationship("ProviderField", cascade="all, delete-orphan")
    gallery = db.relationship("TitleArtwork", cascade="all, delete-orphan")
    credits = db.relationship("Credit", cascade="all, delete-orphan", order_by="Credit.position")
    companies = db.relationship("MediaCompany", cascade="all, delete-orphan", order_by="MediaCompany.position")


def title_fk():
    return db.Column(db.ForeignKey("media_titles.id", ondelete="CASCADE"), primary_key=True)


class GameDetails(db.Model):
    title_id = title_fk()
    classification = db.Column(db.String)
    storyline = db.Column(db.Text)
    franchise = db.Column(db.String)
    modes = db.Column(db.String)
    developers = db.Column(db.String)
    publishers = db.Column(db.String)
    platform_releases = db.Column(db.JSON)
    links = db.Column(db.JSON)


class MovieDetails(db.Model):
    title_id = title_fk()
    director = db.Column(db.String)
    cast = db.Column(db.String)
    production = db.Column(db.String)
    country = db.Column(db.String)
    classification = db.Column(db.String)


class TVDetails(db.Model):
    __tablename__ = "tv_details"
    title_id = title_fk()
    classification = db.Column(db.String)
    last_air_date = db.Column(db.Date)
    status = db.Column(db.String)
    seasons = db.Column(db.Integer)
    episodes = db.Column(db.Integer)
    cast = db.Column(db.String)
    production = db.Column(db.String)
    season_info = db.Column(db.JSON)


class TitleArtwork(db.Model):
    title_id = title_fk()
    asset_id = db.Column(db.ForeignKey("artwork_assets.id", ondelete="RESTRICT"), primary_key=True)
    asset = db.relationship(Artwork)


class Category(db.Model):
    __tablename__ = "collection_categories"
    id = db.Column(db.Integer, primary_key=True)
    media_type = db.Column(db.String, nullable=False)
    name = db.Column(db.String, nullable=False)
    name_key = db.Column(db.String, nullable=False)
    position = db.Column(db.Integer, nullable=False)
    __table_args__ = (UniqueConstraint("media_type", "name_key"), {"sqlite_autoincrement": True})


item_categories = db.Table(
    "item_categories",
    db.Column("item_id", db.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True),
    db.Column("category_id", db.ForeignKey("collection_categories.id", ondelete="CASCADE"),
              primary_key=True, index=True),
)


class Item(db.Model):
    __tablename__ = "collection_items"
    id = db.Column(db.Integer, primary_key=True)
    title_id = db.Column(db.ForeignKey("media_titles.id", ondelete="RESTRICT"), nullable=False, index=True)
    ownership_status = db.Column(db.String, nullable=False, index=True, default="owned")
    platform_id = db.Column(db.ForeignKey("platforms.id"), index=True)
    format_id = db.Column(db.ForeignKey("formats.id"), index=True)
    edition = db.Column(db.String)
    region = db.Column(db.String)
    condition = db.Column(db.String)
    is_complete_in_box = db.Column(db.Boolean)
    includes_manual = db.Column(db.Boolean)
    digital_storefront = db.Column(db.String)
    purchase_date = db.Column(db.Date)
    purchase_price_minor_units = db.Column(db.Integer)
    purchase_currency = db.Column(db.String(3))
    target_price_minor_units = db.Column(db.Integer)
    target_currency = db.Column(db.String(3))
    wishlist_priority = db.Column(db.String)
    purchase_url = db.Column(db.String)
    personal_rating = db.Column(db.Float)
    notes = db.Column(db.Text)
    progress = db.Column(db.String)
    watch_position_seconds = db.Column(db.Integer)
    watch_duration_seconds = db.Column(db.Integer)
    progress_percent = db.Column(db.Integer)
    progress_source = db.Column(db.String)
    progress_updated_at = db.Column(db.DateTime, index=True)
    progress_started_on = db.Column(db.Date)
    progress_completed_on = db.Column(db.Date)
    progress_last_on = db.Column(db.Date)
    progress_notes = db.Column(db.Text)
    favourite = db.Column(db.Boolean, default=False)
    demo = db.Column(db.Boolean, default=False)
    added_at = db.Column(db.DateTime, default=now)
    acquired_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
    cover_id = art_fk()
    thumbnail_id = art_fk()
    cover = db.relationship(Artwork, foreign_keys=[cover_id])
    thumbnail = db.relationship(Artwork, foreign_keys=[thumbnail_id])
    title = db.relationship(Title)
    platform = db.relationship(Platform)
    format = db.relationship(Format)
    seasons = db.relationship("Season", cascade="all, delete-orphan", order_by="Season.number")
    television = db.relationship("TelevisionOwnership", uselist=False, cascade="all, delete-orphan")
    categories = db.relationship(Category, secondary=item_categories, passive_deletes=True,
                                 order_by=(Category.position, Category.id))
    memberships = db.relationship("Membership", back_populates="item", passive_deletes=True)

    @property
    def wish_season(self):
        if self.ownership_status != "wishlist" or self.title.media_type != "tv" or not self.television:
            return None
        from .analytics_storage import selected_seasons
        scope = self.television.scope
        if scope == "Season":
            scope = "Individual season"
        numbers = selected_seasons(scope, self.television.selection)
        if numbers:
            return ", ".join(f"S{number:02}" for number in sorted(numbers))

    @property
    def preview(self):
        return (self.thumbnail or self.cover) if self.cover else self.title.thumbnail or self.title.cover

    @property
    def front(self):
        return self.cover or self.title.cover

    def native_artwork_ratio(self, prefs):
        art = self.front
        if art and art.width and art.height and prefs.get(f"{art.source}_native_artwork"):
            return art.width / art.height
        return None

    @property
    def ratio(self):
        if self.title.media_type == "game" and self.platform:
            return self.platform.ratio
        return self.format.ratio if self.format else .69


class Season(db.Model):
    __tablename__ = "tv_seasons"
    item_id = db.Column(db.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True)
    number = db.Column(db.Integer, primary_key=True)
    episode_count = db.Column(db.Integer)
    progress = db.Column(db.String)
    provider = db.Column(db.String)
    poster = db.Column(db.String)
    episodes = db.Column(db.JSON)
    expires_at = db.Column(db.DateTime)
    artwork = db.relationship("SeasonArtwork", cascade="all, delete-orphan", passive_deletes=True)


class SeasonArtwork(db.Model):
    """Provider image for a season (episode zero) or an episode."""
    __tablename__ = "tv_season_artwork"
    item_id = db.Column(db.Integer, primary_key=True)
    season = db.Column(db.Integer, primary_key=True)
    episode = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.ForeignKey("artwork_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    asset = db.relationship(Artwork)
    __table_args__ = (db.ForeignKeyConstraint(["item_id", "season"], ["tv_seasons.item_id", "tv_seasons.number"],
                                             ondelete="CASCADE"),)


class SeasonEdit(db.Model):
    """Episode zero holds the season poster, including for legacy ownership selections."""
    __tablename__ = "tv_season_edits"
    item_id = db.Column(db.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True)
    season = db.Column(db.Integer, primary_key=True)
    episode = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String)
    summary = db.Column(db.Text)
    image_id = art_fk()
    image = db.relationship(Artwork)


class TelevisionOwnership(db.Model):
    item_id = db.Column(db.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True)
    scope = db.Column(db.String)
    selection = db.Column(db.String)


class External(db.Model):
    __tablename__ = "external_metadata"
    id = db.Column(db.Integer, primary_key=True)
    title_id = db.Column(db.ForeignKey("media_titles.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = db.Column(db.String, nullable=False)
    provider_id = db.Column(db.String, nullable=False)
    media_type = db.Column(db.String, nullable=False)
    retrieved_at = db.Column(db.DateTime, default=now)
    refreshed_at = db.Column(db.DateTime)
    expires_at = db.Column(db.DateTime)
    source_url = db.Column(db.String)
    identifiers = db.Column(db.JSON)
    __table_args__ = (UniqueConstraint("provider", "provider_id", "media_type"),)

    @property
    def source_kind(self):
        # The existing unique key scopes provider IDs by collection and provider catalogue.
        return self.media_type.rsplit(":", 1)[-1]


class Override(db.Model):
    __tablename__ = "metadata_overrides"
    title_id = title_fk()
    field = db.Column(db.String, primary_key=True)
    value = db.Column(db.JSON)


class ProviderField(db.Model):
    __tablename__ = "provider_fields"
    title_id = title_fk()
    field = db.Column(db.String, primary_key=True)
    expires_at = db.Column(db.DateTime, index=True)
    provider = db.Column(db.String, nullable=False, server_default="tmdb")
    provider_id = db.Column(db.String)
    source_url = db.Column(db.String)


class Person(db.Model):
    __tablename__ = "people"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(collation="NOCASE"), nullable=False, unique=True)


class Company(db.Model):
    __tablename__ = "companies"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(collation="NOCASE"), nullable=False, unique=True)


class Credit(db.Model):
    __tablename__ = "media_credits"
    title_id = title_fk()
    person_id = db.Column(db.ForeignKey("people.id", ondelete="CASCADE"), primary_key=True, index=True)
    role = db.Column(db.String, primary_key=True)
    position = db.Column(db.Integer, nullable=False)
    person = db.relationship(Person)


class MediaCompany(db.Model):
    __tablename__ = "media_companies"
    title_id = title_fk()
    company_id = db.Column(db.ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True, index=True)
    role = db.Column(db.String, primary_key=True)
    position = db.Column(db.Integer, nullable=False)
    company = db.relationship(Company)


class CustomList(db.Model):
    __tablename__ = "custom_lists"
    origin_kind = db.Column(db.String)
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String, nullable=False)
    description = db.Column(db.Text)
    position = db.Column(db.Integer, default=0)
    demo = db.Column(db.Boolean, default=False)
    cover_id = art_fk()
    cover = db.relationship(Artwork)
    created_at = db.Column(db.DateTime, default=now)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
    memberships = db.relationship("Membership", back_populates="custom_list", cascade="all, delete-orphan")


class Membership(db.Model):
    __tablename__ = "custom_list_items"
    list_id = db.Column(db.ForeignKey("custom_lists.id", ondelete="CASCADE"), primary_key=True)
    item_id = db.Column(db.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True, index=True)
    position = db.Column(db.Integer, default=0)
    added_at = db.Column(db.DateTime, default=now)
    custom_list = db.relationship(CustomList, back_populates="memberships")
    item = db.relationship(Item, back_populates="memberships")


class Setting(db.Model):
    __tablename__ = "app_settings"
    key = db.Column(db.String, primary_key=True)
    value = db.Column(db.JSON, nullable=False)


class Usage(db.Model):
    __tablename__ = "provider_usage"
    provider = db.Column(db.String, primary_key=True)
    requests = db.Column(db.Integer, default=0)
    failures = db.Column(db.Integer, default=0)
    last_status = db.Column(db.String)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
