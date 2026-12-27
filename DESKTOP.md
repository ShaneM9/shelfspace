# Shelfspace Desktop Edition

## Install on Windows x64

Choose a version under [GitHub Releases](https://github.com/ShaneM9/shelfspace/releases) and download its Windows executable and `SHA256SUMS.txt`. In PowerShell run `Get-FileHash -Algorithm SHA256 .\Shelfspace-<version>-windows-amd64.exe` with the actual filename and compare the matching line. For independent provenance verification see [Releasing](RELEASING.md). The executable runs on its own. It can be renamed `Shelfspace.exe` for a shortcut.

Run the file under your normal Windows account. The launcher serves the UI on loopback, opens your browser and reuses the running instance. Closing a browser tab can leave Shelfspace running. Use **Exit Shelfspace** before moving files or backing up. No Docker service or Server owner account is required.

## Data, updates and recovery

The default profile is `%LOCALAPPDATA%\Shelfspace`. A custom `SHELFSPACE_DATA_DIR` takes precedence. Keep that folder separate from the executable and from any Server profile. Provider credentials belong to the operating system credential store.

**Settings → Software Updates** checks for newer compatible Windows builds. Stable skips prereleases. Beta includes them. Use the release page directly for the first upgrade from an edition-tagged client or another build with the same version.

1. Export a [Transfer archive](TRANSFER.md) for portability. Exit the application and take a separate copy of the entire profile, including artwork. Keep the previous executable.
2. Verify the new executable, replace the old one and start it under the same account. Compatible migrations run on launch. Check **About**, a title, artwork, settings and lists.
3. If startup or verification fails, exit completely and preserve the failed profile. Restore the full prior copy into a separate folder and point `SHELFSPACE_DATA_DIR` at it before running the old executable. Revert the override when returning to your normal profile. Never downgrade a migrated database in place.

## Local build

From the repository root on Windows with Python 3.11 x64, run the following in PowerShell.

```powershell
.\setup.ps1 -Dev
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm Shelfspace.spec
```

For optional digital availability, see [Jellyfin setup](JELLYFIN.md). Desktop connects directly and uses its system credential store.

The local output is `dist\Shelfspace.exe`. Release automation verifies the Windows version resource and tests a standalone copy before renaming it.
