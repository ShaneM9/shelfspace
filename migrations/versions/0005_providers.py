"""Track metadata and artwork provenance across providers."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("artwork_assets", sa.Column("attribution", sa.JSON))
    op.add_column("external_metadata", sa.Column("identifiers", sa.JSON))
    with op.batch_alter_table("provider_fields") as batch:
        batch.alter_column("expires_at", existing_type=sa.DateTime(), nullable=True)
        batch.add_column(sa.Column("provider", sa.String, nullable=False, server_default="tmdb"))
        batch.add_column(sa.Column("provider_id", sa.String))
        batch.add_column(sa.Column("source_url", sa.String))
    conn = op.get_bind()
    conn.execute(sa.text("""
        UPDATE provider_fields
        SET provider_id = (SELECT provider_id FROM external_metadata e
                           WHERE e.title_id = provider_fields.title_id AND e.provider = 'tmdb'),
            source_url = (SELECT source_url FROM external_metadata e
                          WHERE e.title_id = provider_fields.title_id AND e.provider = 'tmdb')
    """))
    conn.execute(sa.text("""
        INSERT OR IGNORE INTO provider_fields (title_id, field, provider, provider_id, source_url)
        SELECT e.title_id, fields.field, e.provider, e.provider_id, e.source_url
        FROM external_metadata e
        CROSS JOIN (SELECT 'title' AS field UNION SELECT 'original_title' UNION SELECT 'description'
                    UNION SELECT 'release_date' UNION SELECT 'release_year' UNION SELECT 'genres'
                    UNION SELECT 'storyline' UNION SELECT 'franchise' UNION SELECT 'modes'
                    UNION SELECT 'developers' UNION SELECT 'publishers' UNION SELECT 'platform_releases'
                    UNION SELECT 'links' UNION SELECT 'community_rating' UNION SELECT 'community_rating_scale'
                    UNION SELECT 'community_rating_count') fields
        WHERE e.provider = 'igdb' AND NOT EXISTS (
            SELECT 1 FROM metadata_overrides o WHERE o.title_id = e.title_id AND o.field = fields.field
        )
    """))


def downgrade():
    op.execute("DELETE FROM provider_fields WHERE expires_at IS NULL")
    with op.batch_alter_table("provider_fields") as batch:
        batch.drop_column("source_url")
        batch.drop_column("provider_id")
        batch.drop_column("provider")
        batch.alter_column("expires_at", existing_type=sa.DateTime(), nullable=False)
    op.drop_column("external_metadata", "identifiers")
    op.drop_column("artwork_assets", "attribution")
