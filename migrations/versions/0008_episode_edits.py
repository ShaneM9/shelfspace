"""Keep local TV artwork and episode edits independent of provider expiry."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "tv_season_edits",
        sa.Column("item_id", sa.Integer, sa.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("season", sa.Integer, primary_key=True),
        sa.Column("episode", sa.Integer, primary_key=True),
        sa.Column("title", sa.String),
        sa.Column("summary", sa.Text),
        sa.Column("image_id", sa.Integer, sa.ForeignKey("artwork_assets.id", ondelete="RESTRICT")),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM tv_season_edits LIMIT 1")):
        raise RuntimeError("This downgrade would discard saved artwork or episode edits.")
    op.drop_table("tv_season_edits")
