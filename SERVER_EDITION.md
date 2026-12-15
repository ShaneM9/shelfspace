# Shelfspace: Server Edition

Shelfspace is the desktop collection manager. Shelfspace: Server Edition (SE) runs the same collection manager in a browser from a foreground process. Stage 5A provides a local preview with collection management, artwork, metadata, analytics, lists, wishlists and the existing ZIP backup and restore. Media-server integration, playback and authentication are reserved.

## Run or build the local preview

Use Python 3.11 or newer. From the checkout, or from the directory where you extracted the Server Edition archive:

```console
python -m pip install -r requirements-server.txt
python server.py
```

Open [Shelfspace SE on localhost](http://127.0.0.1:8766). Stop it with Ctrl+C in its terminal. Set `SHELFSPACE_HOST` or pass `--host` to choose `127.0.0.1` or `::1`. Set `SHELFSPACE_PORT` or pass `--port` to change the port. Command-line options take precedence. SE rejects other bind addresses, including wildcards. Use the preview directly on a trusted computer. A reverse proxy, SSH tunnel or port forward would bypass the local-access design. Authentication, LAN and internet access are outside the Stage 5A deployment scope.

Run `python build_server.py` in the checkout to create `dist/shelfspace-server-<version>.zip`. The ZIP contains source, templates, static assets, migrations and dependency instructions. Install its requirements in a virtual environment after extracting it. The desktop executable is built independently with `python -m PyInstaller --noconfirm Shelfspace.spec`. Future release tags are planned as `desktop-vX.Y.Z` and `server-vX.Y.Z`. Server container builds and GHCR publication are planned for Stage 5C.

## Profiles and providers

The default desktop profile remains `%LOCALAPPDATA%\Shelfspace` on Windows and `$XDG_DATA_HOME/Shelfspace` or `~/.local/share/Shelfspace` on Unix-like systems. SE uses `Shelfspace SE` under the same parent. Set `SHELFSPACE_DATA_DIR` to an explicit persistent profile path for either launcher. Use separate directories for the two editions and back them up separately. Both launchers respect the same instance lock when pointed at the same directory. Run one process per profile on local storage that supports SQLite locking.

Public metadata providers and locally installed catalogue indexes work as on Desktop. Desktop continues to use OS Keyring for optional provider credentials. SE reads optional credentials from the server process environment:

- `SHELFSPACE_IGDB_CLIENT_ID` and `SHELFSPACE_IGDB_CLIENT_SECRET`
- `SHELFSPACE_TMDB_TOKEN`

Enable each configured provider in Settings. The browser receives only status and preference data. Keep these values out of shell history, logs, source control and archives.

## Contributors

- Keep collection models, workflows and storage in the shared Flask package. Jinja templates, styles, scripts and browser endpoints serve both editions.
- Put desktop lifecycle and OS integration in `launcher.py` and the desktop adapters. Put service startup and deployment policy in `server.py` or future server-side adapters. Both runtimes reuse the same profile lock, app factory and migrations.
- Declare policy in the typed profiles in `shelfspace/editions.py`. `available` means the edition implements the capability. A specific action can still need runtime prerequisites. Desktop Exit needs its launcher callback, for example. `reserved` means planned, so it should have no advertised controls or usable endpoint. `disabled` means outside the edition's scope. Server browser access currently means loopback only. Server administration currently means runtime information in About and process-level configuration.
- Enforce capability restrictions on the server when a route or action is called. Use the same policy in shared templates to hide unsupported actions. Shared collection functionality should remain independent of edition unless its operating assumptions differ.
- The Server bundle omits the desktop launcher, Windows metadata, PyInstaller tooling and Keyring adapter. The desktop executable omits Server's launcher and build tool. Both share Waitress and the core runtime dependencies.

See [database compatibility](DATABASE_SCHEMA.md), [the Stage 5A report and Transfer proposal](STAGE_5A.md), and the [existing desktop instructions](README.md).

## Import a collection

Use [Shelfspace Transfer](TRANSFER.md) to bring an existing Desktop or Server collection into SE. Import replaces the selected profile after archive validation and a verified recovery backup. Keep the original profile until your collection and artwork are checked. Provider environment secrets and deployment configuration are managed separately.
