# 📺 Shelfspace

Catalogue games, movies, TV shows, sports and music releases, including multiple editions and individual seasons. Browse shelves, track progress, build lists and explore your collection with analytics. Manual entry and local search work offline. Metadata lookups and update checks use the network.

Use the optional [Jellyfin integration](JELLYFIN.md) to find digital copies, review matches and inspect television coverage. Playback remains a future stage.

## Choose an edition

| | Desktop Edition | Server Edition |
| --- | --- | --- |
| Best for | One person's Windows PC | A browser on your trusted network |
| Download | `Shelfspace-<version>-windows-amd64.exe` | `Shelfspace-SE-v<version>.zip` plus the Linux AMD64 image |
| Runs on | Windows x64 with a local browser | A Docker host with Compose and persistent storage |
| Access | Local loopback, no sign-in | One provisioned owner, HTTPS for LAN access |
| Installation | [Desktop guide](DESKTOP.md) | [Docker quick start](INSTALL.md) and [server configuration](SERVER_EDITION.md) |

Both editions use [one version](shelfspace/version.py). Find the matching files under [GitHub Releases](https://github.com/ShaneM9/shelfspace/releases) once published. Server images use `ghcr.io/shanem9/shelfspace:<version>`. The deployment ZIP pins a specific digest. Prereleases have their own tags and do not advance `latest`. You can build locally from this checkout.

## First launch and upgrades

- **Desktop** — Verify the release checksum and run the executable. Shelfspace opens your local browser. To upgrade, exit Shelfspace, back up the complete profile and replace the executable. Keep using the same Windows account and data location.
- **Server** — Extract the ZIP, copy `.env.example` to `.env` and prepare the persistent directory for UID 10001. Follow [installation](INSTALL.md) to pull the image, provision the owner once and start the service. The default address is [localhost](http://localhost:8766). To upgrade, back up the stopped profile and configuration, then [replace the image](SERVER_EDITION.md#updates-and-rollback).
- **Moving between editions** — Use [Shelfspace Transfer](TRANSFER.md). Each installation keeps its own profile and credentials. A transfer replaces a collection after validation and confirmation. There is no automatic sync.
- **Existing beta users** — Install the first unified build manually. Older update clients only understand the former edition tags. Further compatible releases appear under **Settings → Software Updates**. Choose Beta for prereleases.

## 🎮 Add your first title

1. Choose **Add item**, pick Games, Movies, TV Shows, Sports or Music, and enter a title. Choose **Save manually** for offline entry, or **Search for metadata** and select a match.
2. Add the platform, format or edition you own. You can keep multiple copies of the same title.
3. Open **More info…** to upload a cover, add notes, edit metadata or place the item in a list. On the Wishlist you can specify a TV season, then use **Move to collection** after buying it.

Choose **Movies**, **TV Shows** or **Games** on Home or in the side menu. Under **Your Library**, open the media tile or choose a console. Console searches and filters stay on that platform. Mark a title **In Progress** to put it into **Continue Watching** or **Currently Playing**.

For **Sports** and **Music**, use **Manage sports & events** or **Manage artists** to organise the tiles. Tick any number of categories in Add or Edit, or create one while saving. Adding from a tile preselects it. Removing a category keeps its items. With no remaining assignment, an owned copy appears under **Uncategorised**. The collection link shows every visible copy. The lists link shows lists created there and shared lists containing items from that collection.

Choose **Watching** or **Listening** on a title to show it on its landing page. These controls track status only. Both collections search the enabled movie and TV providers and retain your chosen collection when you select a result. You can also enter a release date, description, genres and cover manually.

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

In Desktop Edition on Windows, your collection, settings and artwork live in `%LOCALAPPDATA%\Shelfspace`. On Linux and macOS, the default is `$XDG_DATA_HOME/Shelfspace` when set, or `~/.local/share/Shelfspace`. Set `SHELFSPACE_DATA_DIR` before launch to use a different folder. Desktop provider credentials use the operating system credential store. For Server, see [complete backup and recovery](SERVER_EDITION.md#complete-backup-and-recovery).

Use **Settings → Backup and restore** to create a portable ZIP. Before restoring, Shelfspace saves a copy of your current collection in the data directory's `backups` folder. Backups include collection data and referenced artwork and omit credentials. This beta restores archives from schema revisions `0004` through `0011`. Libretro indexes can be downloaded again separately.

## 🧪 Beta status and roadmap

This beta's automated tests and Edge smoke tests cover the core collection and provider workflows on Windows. [Development status and known limits](DEVELOPMENT_STATUS.md)

- **Release support:** Verify on a separate Windows 10 machine and evaluate a signed installer.
- **Retro catalogues:** Expand tested Libretro platform coverage and add artwork only when the applicable permissions are established. LaunchBox remains disabled pending permission for third-party catalogue use.
- **Metadata:** Improve matching for sparsely classified Wikidata titles and expand testing of licensed Commons artwork.
- **Ownership:** Support currency-specific decimal places for purchase and wishlist prices.

## 🛠️ Development and testing

Start from `main` on a short-lived branch. Use Python 3.11 in a virtual environment and point `SHELFSPACE_DATA_DIR` at a new, disposable directory for each edition. Keep real profiles outside the checkout. See [builds, tests and releases](RELEASING.md) and the [Server preview](SERVER_EDITION.md#run-the-loopback-preview).

```powershell
.\setup.ps1 -Dev
.\.venv\Scripts\python.exe -m pytest -q
```

To launch directly from source on Windows, run `wscript.exe .\launch.vbs` after setup. For source development on another platform, create a virtual environment, install `requirements-dev.txt` and run `python launcher.py`. Pass `--no-browser` to start without opening the browser.

To try the demo collection, run `python -m flask --app shelfspace demo` in the virtual environment. Use `python -m flask --app shelfspace demo --remove` to remove the demo entries. For the optional Windows browser smoke test, install Playwright in the virtual environment and run `python tests/browser_smoke.py` with Edge installed. Set `SHELFSPACE_SMOKE_PACKAGED=1` to test the packaged build.

## 📄 License and acknowledgements

Shelfspace's source code is available under the [MIT License](LICENSE). Provider data, artwork and trademarks retain their own terms. See the [third-party acknowledgements](THIRD_PARTY.md) and the [database schema](DATABASE_SCHEMA.md).
