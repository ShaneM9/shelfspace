# 📺 Shelfspace

**Your collection. Your universe.** · **0.2.0-beta.1**

[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Python 3.11 or newer](https://img.shields.io/badge/python-3.11%2B-blue)
[![Version 0.2.0 beta 1](https://img.shields.io/badge/version-0.2.0--beta.1-violet)](shelfspace/version.py)

Catalogue the games, movies and TV you own or want. Keep multiple editions of a title, browse your virtual shelves, and curate mixed-media lists. Your collection lives on your computer, and manual entry, browsing and local search work offline.

Shelfspace is the desktop edition and runs offline for local collection management. [Shelfspace: Server Edition](SERVER_EDITION.md) provides a separate, loopback-only browser preview using the same collection tools. See the [Stage 5A report](STAGE_5A.md) for the architecture and portability roadmap.

## Move a collection

Use [Shelfspace Transfer](TRANSFER.md) to export a .shelfspace archive and validate it before replacing a collection on Desktop or Server Edition. The existing ZIP backup and restore options are also available in Settings.

## 🎬 Current features

- Add and track your games, movies and tv shows - add your DVDs, Blu-rays, carts, and use the built-in API connections to grab publicly-available data and images
- View your collections in a shelf-like layout
- Create and curate: Custom lists and a wishlist feature, and add titles to your favourites
- Analytics dashboards to track your collection visually, see how big it is on-disk, estimate space requirements for digitizing content, and see what data is missing
- It's a Wrap! Fun insights into your collecting habits, preferences, and see how your scoring and tastes compare to the community as a whole
- Fully-realised settings and options to tailor the app to you
- Simple SQLite database keeps track of everything for you

## 🍿 Coming soon!

- NAS integration
- Docker-based running, in cohort with Jellyfin for media playback in-app
- Of course we will continue to improve UI and navigation as we go... modal interactions, search functionality and filters, pagination methods, artwork options, screenshot viewers, better artwork representation on homepage blades

We've got big plans for Shelfspace. Heck, the intention is to use it as our daily-driver - our "Netflix-at-home" - with way better content, and no corpo ads to ruin the experience! - so you'll see all kinds of things popping up in the coming months.

## 🚀 Get started on Windows

Build `Shelfspace.exe` locally on Windows with Python 3.11 or newer available as `python`. Open PowerShell in the Shelfspace folder, where `Shelfspace.spec` is located, and paste this block.

```powershell
python -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw 'Could not install the build dependencies.' }
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm Shelfspace.spec
if ($LASTEXITCODE -ne 0) { throw 'Shelfspace build failed.' }
```

When the build finishes, launch it from the same folder with:

```powershell
Start-Process -FilePath .\dist\Shelfspace.exe
```

The executable is a single file you can copy to your desktop. You can also run `.\create-shortcut.ps1 -Packaged` to create a desktop shortcut. Shelfspace opens in your default browser. Use **Exit Shelfspace** in the footer to stop it.

## 🎮 Add your first title

1. Choose **Add item**, pick Games, Movies or TV, and enter a title. Choose **Save manually** for offline entry, or **Search for metadata** and select a match.
2. Add the platform, format or edition you own. You can keep multiple copies of the same title.
3. Open the item to upload or choose a cover, add notes, or place it in a list. From **Wishlist**, use **Move to collection** after you buy an item.

Press `/` to search your collection. Use **Settings** to adjust your shelves, manage providers and back up your data.

## 📊 Analytics

Open **Analytics Dashboards** on Home. **Stats for Nerds** shows collection composition, release history, catalogue growth, ratings, recorded spending, and metadata coverage. It also separates actual Shelfspace storage from configurable estimates for playable video. **Just for Fun** offers collection insights, top fives, achievements, and a local random picker.

Analytics work offline and default to owned, unique titles. Switch to collection entries to count each edition or copy. Chart data is available as a table under each chart. [How analytics are calculated](ANALYTICS.md)

## 🔎 Metadata and cover art

TVmaze searches television and Wikidata searches games, films and TV without an account. For retro games, open **Settings → Metadata Providers → Libretro** and download the index for a supported platform. Installed indexes can be searched offline. IGDB and TMDB are optional and use your own credentials. You can choose artwork separately from metadata. [Provider setup, permissions and attribution](API_SETUP.md)

## 💾 Data and backups

On Windows, your collection, settings and artwork live in `%LOCALAPPDATA%\Shelfspace`. On Linux and macOS, the default is `$XDG_DATA_HOME/Shelfspace` when set, or `~/.local/share/Shelfspace`. Set `SHELFSPACE_DATA_DIR` before launch to use a different folder. Provider credentials are stored in the operating system credential store.

Use **Settings → Backup and restore** to create a portable ZIP. Before restoring, Shelfspace saves a copy of your current collection in the data directory's `backups` folder. Backups include collection data and referenced artwork and omit credentials. This beta restores archives from schema `0004` and `0005`. Libretro indexes can be downloaded again separately.

## 🧪 Beta status and roadmap

This beta's automated tests and Edge smoke tests cover the core collection and provider workflows on Windows. [Development status and known limits](DEVELOPMENT_STATUS.md)

- **Release support:** Verify on a separate Windows 10 machine and evaluate a signed installer.
- **Backups:** Extend restore compatibility beyond the two supported schema revisions.
- **Retro catalogues:** Expand tested Libretro platform coverage and add artwork only when the applicable permissions are established. LaunchBox remains disabled pending permission for third-party catalogue use.
- **Metadata:** Improve matching for sparsely classified Wikidata titles and expand testing of licensed Commons artwork.
- **Ownership:** Support currency-specific decimal places for purchase and wishlist prices.

## 🛠️ Development and testing

```powershell
.\setup.ps1 -Dev
.\.venv\Scripts\python.exe -m pytest -q
```

To launch directly from source on Windows, run `wscript.exe .\launch.vbs` after setup. For source development on another platform, create a virtual environment, install `requirements-dev.txt` and run `python launcher.py`. Pass `--no-browser` to start without opening the browser.

To try the demo collection, run `python -m flask --app shelfspace demo` in the virtual environment. Use `python -m flask --app shelfspace demo --remove` to remove the demo entries. For the optional Windows browser smoke test, install Playwright in the virtual environment and run `python tests/browser_smoke.py` with Edge installed. Set `SHELFSPACE_SMOKE_PACKAGED=1` to test the packaged build.

## 📄 License and acknowledgements

Shelfspace's source code is available under the [MIT License](LICENSE). Provider data, artwork and trademarks retain their own terms. See the [third-party acknowledgements](THIRD_PARTY.md) and the [database schema](DATABASE_SCHEMA.md).
