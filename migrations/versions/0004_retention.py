"""Track provider field and artwork expiry."""
from datetime import datetime, timedelta

from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

COMMON = ("title", "original_title", "description", "release_date", "release_year", "runtime_minutes",
          "community_rating", "community_rating_scale", "community_rating_count", "original_language", "genres")
DETAILS = {
    "movie": ("director", "cast", "production", "country", "classification"),
    "tv": ("last_air_date", "status", "seasons", "episodes", "cast", "production", "season_info"),
}


def upgrade():
    op.add_column("media_titles", sa.Column("local_label", sa.String, nullable=True))
    op.create_table("provider_fields",
                    sa.Column("title_id", sa.Integer, sa.ForeignKey("media_titles.id", ondelete="CASCADE"), primary_key=True),
                    sa.Column("field", sa.String, primary_key=True),
                    sa.Column("expires_at", sa.DateTime, nullable=False))
    op.create_index("ix_provider_fields_expires_at", "provider_fields", ["expires_at"])
    connection = op.get_bind()
    mappings = connection.execute(sa.text(
        "SELECT id, title_id, media_type, retrieved_at, refreshed_at FROM external_metadata WHERE provider = 'tmdb'"
    )).mappings().all()
    for mapping in mappings:
        date = mapping["refreshed_at"] or mapping["retrieved_at"]
        expires_at = datetime.fromisoformat(date) + timedelta(days=180) if date else datetime.utcnow()
        connection.execute(sa.text("UPDATE external_metadata SET expires_at = :expiry WHERE id = :id"),
                           {"expiry": expires_at, "id": mapping["id"]})
        overridden = set(connection.execute(sa.text(
            "SELECT field FROM metadata_overrides WHERE title_id = :title"), {"title": mapping["title_id"]}).scalars())
        for field in COMMON + DETAILS.get(mapping["media_type"], ()):
            if field not in overridden:
                connection.execute(sa.text(
                    "INSERT INTO provider_fields (title_id, field, expires_at) VALUES (:title, :field, :expiry)"),
                    {"title": mapping["title_id"], "field": field, "expiry": expires_at})
    connection.execute(sa.text("""
        UPDATE artwork_assets SET expires_at = datetime(created_at, '+180 days')
        WHERE source = 'tmdb' AND expires_at IS NULL
    """))


def downgrade():
    op.drop_table("provider_fields")
    op.drop_column("media_titles", "local_label")
