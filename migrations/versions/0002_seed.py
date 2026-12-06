"""Seed the built-in platforms and media formats."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

PLATFORMS = (
    "Atari 2600|Commodore 64|ZX Spectrum|Amiga|NES|SNES|Nintendo 64|GameCube|Wii|Wii U|"
    "Nintendo Switch|Game Boy|Game Boy Color|Game Boy Advance|Nintendo DS|Nintendo 3DS|"
    "Sega Master System|Sega Mega Drive / Genesis|Sega Saturn|Sega Dreamcast|Sega Game Gear|"
    "PlayStation|PlayStation 2|PlayStation 3|PlayStation 4|PlayStation 5|PSP|PlayStation Vita|"
    "Xbox|Xbox 360|Xbox One|Xbox Series X/S|PC|Arcade|Other"
).split("|")
FORMATS = ("Physical", "Digital", "VHS", "Betamax", "LaserDisc", "Video CD", "DVD",
           "Blu-ray", "HD-DVD", "4K Ultra HD Blu-ray", "Other")
RATIOS = {"SNES": 1.38, "Nintendo 64": 1.38, "Game Boy": 1, "PlayStation": 1,
          "Sega Dreamcast": 1.08, "Nintendo Switch": .61, "LaserDisc": 1, "VHS": .58}
IGDB = [59, 15, 25, 16, 18, 19, 4, 21, 5, 41, 130, 33, 22, 24, 20, 37, 64,
        29, 32, 23, 35, 7, 8, 9, 48, 167, 38, 46, 11, 12, 49, 169, 6, 52, None]


def upgrade():
    platform = sa.table("platforms", sa.column("name", sa.String), sa.column("position", sa.Integer),
                        sa.column("visible", sa.Boolean), sa.column("ratio", sa.Float),
                        sa.column("icon", sa.String), sa.column("mappings", sa.JSON))
    formats = sa.table("formats", sa.column("name", sa.String), sa.column("visible", sa.Boolean),
                       sa.column("ratio", sa.Float))
    op.bulk_insert(platform, [{"name": name, "position": idx, "visible": True,
                              "ratio": RATIOS.get(name, .73), "icon": "▣",
                              "mappings": {"igdb": IGDB[idx]} if IGDB[idx] else {}}
                             for idx, name in enumerate(PLATFORMS)])
    op.bulk_insert(formats, [{"name": name, "visible": True, "ratio": RATIOS.get(name, .69)}
                            for name in FORMATS])


def downgrade():
    # Seeded rows may already be referenced by personal collection entries.
    pass
