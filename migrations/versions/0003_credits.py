"""Normalise title credits and companies."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SOURCES = (
    ("movie_details", "director", "people", "media_credits", "person_id", "director"),
    ("movie_details", "cast", "people", "media_credits", "person_id", "cast"),
    ("tv_details", "cast", "people", "media_credits", "person_id", "cast"),
    ("movie_details", "production", "companies", "media_companies", "company_id", "production"),
    ("tv_details", "production", "companies", "media_companies", "company_id", "production"),
    ("game_details", "developers", "companies", "media_companies", "company_id", "developer"),
    ("game_details", "publishers", "companies", "media_companies", "company_id", "publisher"),
)


def upgrade():
    for entity, link, foreign_key in (("people", "media_credits", "person_id"),
                                      ("companies", "media_companies", "company_id")):
        op.create_table(entity,
                        sa.Column("id", sa.Integer, primary_key=True),
                        sa.Column("name", sa.String(collation="NOCASE"), nullable=False, unique=True))
        op.create_table(link,
                        sa.Column("title_id", sa.Integer, sa.ForeignKey("media_titles.id", ondelete="CASCADE"), primary_key=True),
                        sa.Column(foreign_key, sa.Integer, sa.ForeignKey(f"{entity}.id", ondelete="CASCADE"), primary_key=True),
                        sa.Column("role", sa.String, primary_key=True),
                        sa.Column("position", sa.Integer, nullable=False))
        op.create_index(f"ix_{link}_{foreign_key}", link, [foreign_key])

    connection = op.get_bind()
    for source, field, entity, link, foreign_key, role in SOURCES:
        rows = connection.execute(sa.text(f'SELECT title_id, "{field}" FROM {source} WHERE "{field}" IS NOT NULL'))
        for title_id, values in rows.fetchall():
            for position, name in enumerate(dict.fromkeys(part.strip() for part in values.split(",") if part.strip())):
                connection.execute(sa.text(f"INSERT OR IGNORE INTO {entity}(name) VALUES (:name)"), {"name": name})
                connection.execute(sa.text(
                    f"INSERT OR IGNORE INTO {link}(title_id, {foreign_key}, role, position) "
                    f"SELECT :title, id, :role, :position FROM {entity} WHERE name = :name"),
                    {"title": title_id, "role": role, "position": position, "name": name})


def downgrade():
    op.drop_table("media_companies")
    op.drop_table("media_credits")
    op.drop_table("companies")
    op.drop_table("people")
