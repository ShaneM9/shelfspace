from pathlib import Path
from runpy import run_path

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

root = Path(SPECPATH)
release_versions = run_path(str(root / "shelfspace/version.py"))
app_version = release_versions["version_for"]("desktop")
binary_version = release_versions["windows_file_version"]()
windows_version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=binary_version, prodvers=binary_version, mask=0x3F,
                      flags=0x02 if "-" in app_version else 0, OS=0x40004, fileType=0x01,
                      subtype=0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "Shelfspace"),
            StringStruct("FileVersion", app_version),
            StringStruct("ProductName", "Shelfspace"),
            StringStruct("ProductVersion", app_version),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

data_files = [
    (str(path), path.parent.relative_to(root).as_posix())
    for pattern in ("shelfspace/templates/*.html", "shelfspace/static/*.css",
                    "shelfspace/static/*.js", "shelfspace/static/chart-license.txt", "shelfspace/static/*.svg", "shelfspace/static/*.ico",
                    "migrations/versions/*.py", "migrations/env.py", "migrations/alembic.ini",
                    "migrations/script.py.mako", "LICENSE", "THIRD_PARTY.md")
    for path in sorted(root.glob(pattern))
]

a = Analysis(
    ["launcher.py"],
    datas=data_files,
    excludes=["shelfspace.production", "shelfspace.server_policy", "shelfspace.server_security"],
    hiddenimports=collect_submodules("keyring.backends") + ["sqlalchemy.dialects.sqlite"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Shelfspace",
          console=False, icon="shelfspace/static/logo.ico", version=windows_version)
