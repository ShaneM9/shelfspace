"""Build an unpack-and-run source distribution for Shelfspace SE."""

from pathlib import Path
from runpy import run_path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
SERVER_VERSION = run_path(str(ROOT / "shelfspace/version.py"))["version_for"]("server")
INCLUDE = (
    "server.py", "requirements-common.txt", "requirements-server.txt", "LICENSE", "THIRD_PARTY.md",
    "SERVER_EDITION.md", "INSTALL.md", "JELLYFIN.md", "DESKTOP.md", "STAGE_5A.md", "DATABASE_SCHEMA.md", "README.md", "API_SETUP.md", "ANALYTICS.md",
    "DEVELOPMENT_STATUS.md", "STAGE_5B.md", "STAGE_5C.md", "TRANSFER.md", "RELEASING.md",
    "SECURITY_ASSESSMENT.md", "STAGE_5D_RUNBOOK.md", "STAGE_5C_1.md", "shelfspace/*.py", "shelfspace/static/*.css", "shelfspace/static/*.js",
    "shelfspace/static/*.svg", "shelfspace/static/logo.ico", "shelfspace/static/chart-license.txt", "shelfspace/templates/*.html",
    "migrations/alembic.ini", "migrations/env.py", "migrations/script.py.mako", "migrations/versions/*.py",
)
DESKTOP_ONLY = ROOT / "shelfspace/desktop_credentials.py"


def build(destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        for pattern in INCLUDE:
            for path in sorted(ROOT.glob(pattern)):
                if path.is_file() and path != DESKTOP_ONLY:
                    archive.write(path, path.relative_to(ROOT).as_posix())


if __name__ == "__main__":
    target = ROOT / "dist" / f"shelfspace-server-{SERVER_VERSION}.zip"
    build(target)
    print(target)
