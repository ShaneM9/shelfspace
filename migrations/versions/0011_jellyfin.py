"""Installation-local discovery snapshot and per-copy decisions."""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"


def upgrade():
    op.create_table("jellyfin_config", sa.Column("id", sa.Integer, primary_key=True),
                    sa.Column("data", sa.JSON, nullable=False))
    op.create_table("jellyfin_media", sa.Column("id", sa.String, primary_key=True),
                    sa.Column("kind", sa.String, nullable=False),
                    sa.Column("library", sa.String, nullable=False),
                    sa.Column("series", sa.String),
                    sa.Column("title", sa.String, nullable=False),
                    sa.Column("year", sa.Integer),
                    sa.Column("info", sa.JSON, nullable=False))
    for key in ("series", "kind"):
        op.create_index("ix_jellyfin_media_" + key, "jellyfin_media", [key])
    op.create_table("jellyfin_matches",
                    sa.Column("item_id", sa.Integer, sa.ForeignKey("collection_items.id", ondelete="CASCADE"),
                              primary_key=True),
                    sa.Column("state", sa.String, nullable=False),
                    sa.Column("details", sa.JSON, nullable=False))
    op.create_index("ix_jellyfin_matches_state", "jellyfin_matches", ["state"])


def downgrade():
    for table in ("jellyfin_matches", "jellyfin_media", "jellyfin_config"):
        op.drop_table(table)
