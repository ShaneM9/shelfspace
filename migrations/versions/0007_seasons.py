"""Add per-copy TV seasons and separate playback positions without touching earlier records."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "tv_seasons",
        sa.Column("item_id", sa.Integer, sa.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("number", sa.Integer, primary_key=True),
        sa.Column("episode_count", sa.Integer),
        sa.Column("progress", sa.String),
        sa.Column("provider", sa.String),
        sa.Column("poster", sa.String),
        sa.Column("episodes", sa.JSON),
        sa.Column("expires_at", sa.DateTime),
    )
    for table in ("game_details", "tv_details"):
        op.add_column(table, sa.Column("classification", sa.String, nullable=True))
    for field in ("watch_position_seconds", "watch_duration_seconds"):
        op.add_column("collection_items", sa.Column(field, sa.Integer, nullable=True))


def downgrade():
    connection = op.get_bind()
    if (connection.scalar(sa.text("SELECT 1 FROM tv_seasons LIMIT 1")) or
            connection.scalar(sa.text("SELECT 1 FROM collection_items WHERE watch_position_seconds IS NOT NULL "
                                      "OR watch_duration_seconds IS NOT NULL LIMIT 1"))):
        raise RuntimeError("This downgrade would discard seasons or playback data.")
    for table in ("game_details", "tv_details"):
        if connection.scalar(sa.text(f"SELECT 1 FROM {table} WHERE classification IS NOT NULL LIMIT 1")):
            raise RuntimeError("This downgrade would discard age classifications.")
    for table in ("game_details", "tv_details"):
        op.drop_column(table, "classification")
    op.drop_table("tv_seasons")
    for field in ("watch_position_seconds", "watch_duration_seconds"):
        op.drop_column("collection_items", field)
