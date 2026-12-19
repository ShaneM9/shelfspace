"""Persist provider images separately from user uploads."""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "tv_season_artwork",
        sa.Column("item_id", sa.Integer, primary_key=True),
        sa.Column("season", sa.Integer, primary_key=True),
        sa.Column("episode", sa.Integer, primary_key=True),
        sa.Column("asset_id", sa.Integer, sa.ForeignKey("artwork_assets.id", ondelete="CASCADE"), nullable=False),
        sa.ForeignKeyConstraint(["item_id", "season"], ["tv_seasons.item_id", "tv_seasons.number"],
                                ondelete="CASCADE"),
    )
    op.create_index("ix_tv_season_artwork_asset_id", "tv_season_artwork", ["asset_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM tv_season_artwork LIMIT 1")):
        raise RuntimeError("This downgrade would discard offline season artwork.")
    op.drop_table("tv_season_artwork")
