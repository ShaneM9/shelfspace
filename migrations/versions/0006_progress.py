"""Add optional, manually recorded collection progress."""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TABLE = "collection_items"
FIELDS = (
    ("progress_percent", sa.Integer),
    ("progress_source", sa.String),
    ("progress_updated_at", sa.DateTime),
    ("progress_started_on", sa.Date),
    ("progress_completed_on", sa.Date),
    ("progress_last_on", sa.Date),
    ("progress_notes", sa.Text),
)


def upgrade():
    for name, kind in FIELDS:
        op.add_column(TABLE, sa.Column(name, kind, nullable=True))
    op.create_index("ix_collection_items_progress_updated_at", TABLE, ["progress_updated_at"])
    connection = op.get_bind()
    for media, old, new in (("game", "In progress", "Playing"), ("tv", "Watched", "Completed")):
        connection.execute(sa.text("""
            UPDATE collection_items SET progress = :new
            WHERE progress = :old AND title_id IN (
                SELECT id FROM media_titles WHERE media_type = :media
            )
        """), dict(media=media, old=old, new=new))


def downgrade():
    op.drop_index("ix_collection_items_progress_updated_at", table_name=TABLE)
    for name, _ in reversed(FIELDS):
        op.drop_column(TABLE, name)
