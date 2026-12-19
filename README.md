# 📺 Shelfspace

**Your collection. Your universe.** · **0.2.0-beta.1**

[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Python 3.11 or newer](https://img.shields.io/badge/python-3.11%2B-blue)
[![Version 0.2.0 beta 1](https://img.shields.io/badge/version-0.2.0--beta.1-violet)](shelfspace/version.py)

[Desktop and Server versions](shelfspace/version.py) now live!

Catalogue the games, movies and TV you own or want. Keep multiple editions of a title, browse your virtual shelves, and curate mixed-media lists. Your collection lives on your computer, and manual entry, browsing and local search work offline.

Use 'Desktop Edition' for local, offline collection management, or host 'Server Edition' on your own machine or NAS to access your collection from a browser.

## First launch

On a new profile, Shelfspace starts with an empty library, wishlist and lists. Built-in formats and platforms are ready to use. Demo titles are optional. Reopening an existing profile keeps its collection. Desktop and Server use separate default profiles.

For a quick local Server Edition preview, install Python 3.11 or newer, run `python -m venv .venv`, activate the environment, then run `python -m pip install -r requirements-server.txt` and `python server.py`. Open [Shelfspace on this computer](http://127.0.0.1:8766). For network deployment and owner sign-in, follow the Docker instructions below.

## 🎬 Current features

- Add and track your games, movies and tv shows - add your DVDs, Blu-rays, carts, and use the built-in API connections to grab publicly-available data and images
- Create and curate: Custom lists and a wishlist feature, and add titles to your favourites
- Stats for Nerds! Analytics dashboards to track your collection visually, see how big it is on-disk, estimate space requirements for digitizing content, and see what data is missing
- Just for Fun! Interesting insights into your collecting habits, preferences, and see how your scoring and tastes compare to the community as a whole
- Fully-realised settings and options to tailor the app to you, back-up your collection, and import/export between Desktop and Server editions 
- Simple, lightweight SQLite database keeps track of everything for you
- Check for compatible Stable or Beta releases in **Settings → Software Updates**. Desktop Edition links to the Windows executable, and Server Edition supports owner-confirmed installation through the optional Shelfspace Updater.
- Use [Shelfspace Transfer](TRANSFER.md) to export a `.shelfspace` archive and validate it before replacing a collection on either Desktop or Server Edition. The existing ZIP backup and restore options are also available in Settings. To move to Server Edition just export your library and import it into your new server profile.

## 🍿 Coming soon!

- Jellyfin in Shelfspace: Server Edition for media playback in-app, and to track progress.
<<<<<<< HEAD
- Multiple user accounts for Server Edition.
- Improved visuals within Shelfspace Transfer, allowing you to see that, yes, it is actually doing something! Also some general UI/UX improvements to sort out any wonky bits
- Improved modal layouts for Desktop collections, better consistency with layout where titles have long names etc.
- Improved modal layout for Server Edition focusing on streaming content, with collection and title info nicely tucked away, but still readily available.
- Of course we will continue to improve UI and navigation as we go... modal interactions, search functionality and filters, pagination methods, artwork options, screenshot viewers, better artwork representation on homepage blades
=======
- Multiple user accounts for Server Edition - the whole family can track their collections, or just connect everyone to the same collection and track your watch-stats independently.
- Improved visuals within Shelfspace Transfer, allowing you to see that, yes, it is actually doing something!
- Improved modal layouts for Desktop collections; better consistency with layout where titles have long names etc.
- "Series" splits for TV shows, with enhanced collection tracking and progress recording
- Improved modal layout for Server Edition focusing on streaming your content, with collection and title info nicely tucked away, but still readily available.
- Of course we will continue to tweak UI and navigation as we go... modal interactions, search functionality and filters, pagination methods, artwork options, screenshot viewers, better artwork representation on homepage blades
>>>>>>> f7a3fe841b05fdff751ba0bb4653918a0ec23899

We've got big plans for Shelfspace. Heck, the intention is to use it as our daily-driver - our "Netflix-at-home" - just with way better content ;) and no corpo ads to ruin the experience! You'll see all kinds of things popping up in the coming months.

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

The executable is a single file you can copy to your desktop. To keep the executable in `dist`, create a Windows shortcut to it. Shelfspace opens in your default browser. Use **Exit Shelfspace** in the footer to stop it.

## 🖥️ Server Edition

Host your collection on a machine you control and open Shelfspace in a browser from your private network. The production edition runs in Docker and stores your profile in a directory on the host, so even when recreating the container your collection and owner account persist.

### Current features

- Track TV seasons, save episode details and artwork offline, and add missing seasons directly to your wishlist.
- Catalogue games, movies and TV with the same shelves, artwork, lists, wishlist, progress tracking and analytics as Desktop. Manual entry, browsing and local search work offline. Online metadata and artwork lookup use the configured providers.
- Sign in with the owner account created during Docker setup. The service runs as a non-root user with a read-only container filesystem and a persistent profile mount.
- Move a Desktop collection to the NAS with **Settings → Backup and restore → Shelfspace Transfer**. Preview and validate the archive on Server Edition before confirming replacement. Configure optional provider credentials separately. [Shelfspace Transfer guide](TRANSFER.md)
- Check Stable and Beta releases in **Settings → Software Updates**. Update manually with Docker Compose, or provision the optional host updater for owner-confirmed installation with a pre-update profile backup and automatic recovery after a failed upgrade. [Shelfspace Updater guide](STAGE_5C_1.md)

### Current limitations

- Production targets Linux AMD64 with Docker Compose and supports one owner account. The Python source preview is for use on the same machine. Docker deployment has been tested on Linux AMD64. UGOS Pro compatibility on the UGREEN NASync DXP2800 GT still needs on-device validation.
- Shelfspace currently catalogues and tracks media. In-app playback, streaming and Jellyfin integration are planned for future releases.
- Production uploads default to a 768 MiB limit. Large Transfer archives also need temporary space for validation and recovery. [Server configuration and limits](SERVER_EDITION.md#configuration)

### Deploy to your NAS via Docker

1. **Prepare the NAS.** Confirm Linux AMD64, a working Docker Compose installation and a local filesystem that supports SQLite locking. Start with an empty test profile. In a new project directory with `compose.yaml` and `.env.example`, run the following as the NAS administrator. If you use another profile directory, set `SHELFSPACE_PROFILE_PATH` to its actual NAS path and give it the same permissions.

   ```bash
   cp .env.example .env
   sudo install -d -m 0700 -o 10001 -g 10001 ./data
   ```

2. **Choose an image and create the owner.** When a Server image is available from GitHub Container Registry, set `SHELFSPACE_IMAGE` in `.env` to `ghcr.io/shanem9/shelfspace@sha256:<published-digest>` using the digest for that release. For a local build, use the full source tree, keep the default `shelfspace-se:local` image and run `docker compose -f compose.yaml -f compose.build.yaml build shelfspace` in place of the pull command. The one-time `init` step prompts for the owner password. [Release and image guide](RELEASING.md)

   ```bash
   docker compose config --quiet
   docker compose pull shelfspace
   docker compose run --rm shelfspace init
   docker compose up -d shelfspace
   docker compose ps
   ```

3. **Connect from your browser.** The example publishes on the NAS's loopback interface at port `8766`. For other devices on your LAN, use an HTTPS reverse proxy, set `SHELFSPACE_PUBLIC_URL` to the exact browser URL and set `SHELFSPACE_TRUSTED_PROXY` to the proxy IP as seen by Shelfspace. Sign in at that URL with the owner password. [Private HTTPS setup](SERVER_EDITION.md#lan-access-and-https)
4. **Verify a backup before importing your collection.** Stop Shelfspace before backing up the full profile so the collection and owner databases are copied consistently. Save the Compose settings and any provider secrets separately. Keep a copy off the NAS and rehearse restoration into a separate profile. [NAS deployment and recovery runbook](STAGE_5D_RUNBOOK.md)

## 🎮 Add your first title

1. Choose **Add item**, pick Games, Movies or TV, and enter a title. Choose **Save manually** for offline entry, or **Search for metadata** and select a match.
2. Add the platform, format or edition you own. You can keep multiple copies of the same title.
3. Open **More info…** to upload a cover, add notes, edit metadata or place the item in a list. On the Wishlist you can specify a TV season, then use **Move to collection** after buying it.

Choose **Movies**, **TV Shows** or **Games** on Home or in the side menu. Under **Your Library**, open the media tile or choose a console. Console searches and filters stay on that platform. Mark a title **In Progress** to put it into **Continue Watching** or **Currently Playing**.

**More info…** opens the first owned copy of a TV show. Its season row shows all copies of the same title. Owned seasons open in colour with their own progress. A centred bookmark marks a wishlisted season and opens its wishlist entry. Use **Manage** in the preview to edit a specific copy.

Select a grey season tile to add it to your collection as unwatched or create a season-specific wishlist entry. The bin on a season tile lets you confirm removal from your collection or wishlist. Removing an owned season clears its progress and episode edits and keeps the show.

For the full picker, choose **Add season** beside **Seasons**. If there is no season total, enter it first. Shelfspace checks enabled TVmaze and TMDB connections for episode details and artwork. Linked provider IDs take priority. For unlinked shows with a release year, Shelfspace can search by title and use a unique matching year and name. Once saved, season details, posters and episode stills load from your device even if you disable the provider or restart Shelfspace. Open a season to edit the poster, episode count or status, or choose **Edit episode** to correct its title, summary or image.

Choose **Season details → Refresh season** to check for new episodes and update provider artwork. Use **Settings → Storage and maintenance → Download missing TV artwork** to save previously linked images without looking up the shows again. You can stop after a season and resume later. When no image is available, Shelfspace falls back to the series cover. TMDB imports expire after 180 days. Refresh them manually before expiry to keep them available. Your uploads and manual edits are independent of this cache.

Press `/` to search your collection. Use **Settings** to adjust your shelves, manage providers and back up your data.

## 📊 Analytics

Open **Analytics Dashboards** on Home. **Stats for Nerds** shows collection composition, release history, catalogue growth, ratings, recorded spending, and metadata coverage. It also separates actual Shelfspace storage from configurable estimates for playable video. **Just for Fun** offers collection insights, top fives, achievements, and a local random picker.

Analytics work offline and default to owned, unique titles. Switch to collection entries to count each edition or copy. Chart data is available as a table under each chart. [How analytics are calculated](ANALYTICS.md)

## 🔎 Metadata and cover art

TVmaze searches television and Wikidata searches games, films and TV without an account. For retro games, open **Settings → Metadata Providers → Libretro** and download the index for a supported platform. Installed indexes can be searched offline. IGDB and TMDB are optional and use your own credentials - just Google them and set up an account to use. You can choose artwork separately from metadata. [Provider setup, permissions and attribution](API_SETUP.md)

## 💾 Data and backups

On Windows, your collection, settings and artwork live in `%LOCALAPPDATA%\Shelfspace`. On Linux and macOS, the default is `$XDG_DATA_HOME/Shelfspace` when set, or `~/.local/share/Shelfspace`. Set `SHELFSPACE_DATA_DIR` before launch to use a different folder. Provider credentials are stored in the operating system credential store.

Use **Settings → Backup and restore** to create a portable ZIP. Before restoring, Shelfspace saves a copy of your current collection in the data directory's `backups` folder. Backups include collection data and referenced artwork and omit credentials. This beta restores archives from schema revisions `0004` through `0009`. Libretro indexes can be downloaded again separately.

## 🧪 Beta status and roadmap

This beta's automated tests and Edge smoke tests cover the core collection and provider workflows on Windows. [Development status and known limits](DEVELOPMENT_STATUS.md)

- **Release support:** Verify on a separate Windows 10 machine and evaluate a signed installer.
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
