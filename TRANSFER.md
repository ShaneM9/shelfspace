# Shelfspace Transfer

Use **Settings → Backup and restore → Shelfspace Transfer** to move a collection between installations of either edition. An empty Home shelf also links to the import screen.

1. On the old installation, select **Prepare export**. When verification finishes, select **Download .shelfspace archive**.
2. On the new installation, choose the archive and select **Validate archive**. Review the source edition, date, compatibility and collection counts. You can cancel without changing the collection.
3. Select **Replace the current collection**, then **Replace collection**. Keep Shelfspace running while it creates and verifies a recovery backup and activates the import. The completion message gives the name of the previous collection's backup.
4. Check the collection, artwork and analytics. Configure optional provider credentials on the destination and reinstall any Libretro catalogues you still use.

Export and preview are private to the current browser session and remain available for 30 minutes. Large collections can take longer to process. Leave enough disk space for the upload, staging and the verified recovery backup.

## Jellyfin and replacement

Transfer and portable ZIP backups exclude Jellyfin settings, sessions, selected libraries, cached recordings, manual links and exclusions. Successful replacement clears the destination connection and attempts to remove its saved token. Revoke old sessions in Jellyfin. [Connect and refresh again](JELLYFIN.md) on the destination. A complete stopped profile backup can contain private connection data and must be kept secure.

## Moving from Desktop to a NAS

Once the NAS has a compatible Server Edition deployment, save a Desktop export and open Transfer in the new Server Edition, using its configured persistent profile. Upload the archive from your browser and review the preview before confirming. Check lists, progress, artwork and analytics before retiring the original Desktop profile. You do not need to retrieve stored artwork or metadata again for the move. Normal provider retention still applies after import.

Use the authenticated [Server Edition Docker runtime](SERVER_EDITION.md) for LAN access. The source preview remains loopback-only. UGREEN volume paths and deployment are Stage 5E work.

## Transfer archives and backups

- A **.shelfspace archive** preserves the collection, referenced artwork, progress, compatible preferences and earned achievement timestamps. Saved links keep public destinations and lose query strings and fragments. Review personal notes and other free text before sharing an archive because they remain part of the collection.
- A **legacy ZIP backup** remains available under Backup and restore. Use it to restore an existing ZIP or a pre-Transfer recovery backup. The ZIP keeps the existing backup semantics.
- A **full deployment backup** will also need the persistent profile and separately managed deployment configuration, secrets and any media storage. Transfer excludes passwords, provider credentials, local mount settings, logs and rebuildable caches.

Transfer format 1 accepts database revisions 0004 through 0011. Stage 6A writes 0011. Both beta.1 (0009) and beta.2 (0010) upgrade in staging. Older applications reject 0011 archives. Upgrade the destination first. Compatible older databases are upgraded before replacement. For a newer or unsupported revision, use a compatible Shelfspace release to inspect the collection. See [Stage 5B](https://github.com/ShaneM9/shelfspace/blob/main/STAGE_5B.md) for format and resource limits.

## Interrupted import

Restart Shelfspace on the same profile. If activation had started and had not finished, Shelfspace automatically restores the verified previous database before opening the application. The Transfer page confirms that recovery and names the ZIP. The import preview is cleared on restart.

If startup reports that it could not recover the previous collection, keep the profile intact and make a separate copy before trying recovery again. Ensure the profile has free space and is writable, then restart with the same Shelfspace release. Keep `transfer-pending.json`, the matching `backups/pre-transfer-*.zip` and the temporary rollback copy if present. If the profile remains inaccessible, use the recovery ZIP through **Backup and restore** on a separate disposable profile to verify it before using it as your new profile. Keep the original profile until the recovered collection and artwork have been checked.
