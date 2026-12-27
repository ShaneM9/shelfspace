"""User-defined collection categories and the collection where a list was created."""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "collection_categories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("media_type", sa.String, nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("name_key", sa.String, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.UniqueConstraint("media_type", "name_key"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "item_categories",
        sa.Column("item_id", sa.Integer, sa.ForeignKey("collection_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("collection_categories.id", ondelete="CASCADE"),
                  primary_key=True),
    )
    op.create_index("ix_item_categories_category_id", "item_categories", ["category_id"])
    op.add_column("custom_lists", sa.Column("origin_kind", sa.String))


def downgrade():
    for query in ("SELECT 1 FROM collection_categories", "SELECT 1 FROM custom_lists WHERE origin_kind IS NOT NULL",
                  "SELECT 1 FROM media_titles WHERE media_type IN ('sports','music')"):
        if op.get_bind().scalar(sa.text(query + " LIMIT 1")):
            raise RuntimeError("This downgrade would discard collection data.")
    op.drop_column("custom_lists", "origin_kind")
    op.drop_table("item_categories")
    op.drop_table("collection_categories")
