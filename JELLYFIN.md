# Connect a digital library

Jellyfin is optional in both editions. Shelfspace can show which physical copies have a digital counterpart. It never streams a file, changes a play count, imports an entire library into your collection or edits Jellyfin media. Continue Watching and personal progress still use Shelfspace data.

## First connection

1. Choose a regular Jellyfin user with access only to the libraries you want to see. Leave administration and media deletion off. Use a distinct account for Shelfspace if you want to revoke it independently.
2. Open **Settings → Jellyfin**. On Server sign in as the Shelfspace owner first. Every owner session uses this one Jellyfin identity. On Desktop the connection belongs to the local profile.
3. Enter the final HTTP or HTTPS base address, username and password. For example, use `https://media.example.org/jellyfin` if your reverse proxy serves Jellyfin under that prefix. Omit web interface paths, query parameters, fragments and embedded credentials. Choose **Save and connect**.
4. Check the returned server, version and username. Select one or more visible video libraries, then **Save and refresh**. Start small on a busy server. You can navigate away while it runs. Reopen Settings or select **Check progress** to see the result. The counts cover non-game copies including wishlist entries. Review links open owned shelves.
5. Open an item and inspect **Digital Library**. Choose **Manage associations** to review candidates or link other recordings. Use **Filters → Digital Library** on a shelf or list. Run another refresh after adding titles, changing metadata or changing Jellyfin permissions.

The client accepts 10.11.x and 12.0.x through 12.4.x. The real integration check used 10.11.10. The 12.x target is based on the published API contract. Use a patched server. Servers requiring interactive single sign-on, Quick Connect or proxy challenges in place of ordinary Jellyfin password authentication are outside this implementation.

## Address and security

- Desktop connects directly from the machine running Shelfspace. A local Jellyfin installation can use a loopback address. Another host needs a name or LAN address reachable from that PC.
- Server connects from the Shelfspace container. Its `localhost` points back to that container. For two containers on the same NAS, join both to a shared user-defined Docker network and use the Jellyfin service's DNS name and container port, for example `http://jellyfin:8096`. Alternatively use a reachable host DNS name and published port or an HTTPS reverse proxy. A separate host works the same way. No media mount, Docker socket, extra privileges or host networking is needed.
- Use HTTPS on both the browser-to-Shelfspace and Shelfspace-to-Jellyfin connections. HTTP sends the password at login and the reusable token on subsequent requests without transport encryption. Anyone able to read the traffic could impersonate the account. Limit plain HTTP to a trusted, isolated path. Use a trusted certificate valid for the supplied hostname. Fix trust in the runtime or proxy if certificate checks fail. Redirects are refused.
- Only enter a trusted Jellyfin endpoint. The application can reach private hosts by design. Restrict outbound traffic to intended services if you need a network allowlist. Keep request bodies and Authorization headers out of proxy logs.
- The password is exchanged for a user session token. Desktop uses the operating system keyring. Server creates a private `jellyfin-*.token` file with mode 0600 on Linux under the persistent profile. Protect the directory and full backups, including any preview profile on Windows where permissions depend on the directory ACL. The token carries the user's permissions. No API key, extra Compose setting or new environment variable is required.
- Use **Test connection** to check a saved login and update the list of visible libraries. This does not rescan media. Use **Sign in again** for a revoked or expired session. **Disable** hides the feature and keeps the cache. **Disconnect and clear** removes local settings, links, decisions and cache and attempts logout. Revoke any leftover session in Jellyfin if the server was unreachable. Disconnect before changing the account, server or base URL.

## Reading the results

| Label | Meaning |
| --- | --- |
| Digital | A linked video was returned, or all regular episode numbers in a comparable expected season map were represented. Browser playback is untested. |
| Partial | Some regular episodes were found against a reliable expected map, or a set of links has mixed availability. |
| Linked | There is an association but completeness is uncertain. An empty series is never a complete series. |
| Review | The candidates need a decision. |
| No association | Shelfspace has no link yet. There may still be a digital copy. Unlinked covers have no badge. |
| Missing | A previously linked item was absent after a successful refresh. Permissions, library selection or a new item ID could explain this. |
| Cached | The last discovery is older than seven days, the integration was re-enabled or there was a failed or interrupted check. The previous result remains available. |

Automatic matching prefers compatible external IDs, then an unambiguous normalised title or original title and year. Shared ID conflicts, similar names and missing years can produce suggestions. Distinct TMDB movie and TV catalogues remain separate. Sports and Music keep their Shelfspace categories even when Jellyfin lists a recording as a movie or series.

Search by title or Jellyfin item ID. Check library, year, duration, provider IDs, series and episode numbers. **Link** adds a recording, including another disc or edition. **Replace all** swaps every link on that copy. **Remove link** and **Reject** exclude that candidate from later matching. **Excluded matches → Reconsider** makes it eligible again. Decisions affect only Shelfspace. Separate Jellyfin records can be selected individually. A grouped item can display a version count when supplied. Individual streams inside it are outside this stage.

For series, **Inspect episodes** shows the available rows, including season zero, ranges and alternate records. Regular ranges count distinct episode numbers once. Specials are counted separately. Unknown numbers, mismatched ordering and missing estimates limit coverage comparisons. Shelfspace compares against known series metadata, independent of which physical seasons you own. It cannot infer an OVA's place in the story or detect all silent numbering differences.

## Maintenance and recovery

Refresh is manual. It reads complete selected libraries in pages, so allow time and free space for the staged cache. Wait for it to finish before a Transfer, restore or software installation. A failed refresh keeps the previous snapshot. Check credentials, network, certificate, selected libraries and free space, then retry. If the library changes during paging or exceeds 250,000 returned rows, try fewer libraries. No job resumes automatically after restart.

Transfer and portable ZIP backups omit all Jellyfin data, including manual decisions. Replacement also removes the destination connection. Sign in and match again. Revoke obsolete sessions in Jellyfin after changing installations. To preserve installation state for disaster recovery, back up the complete stopped profile securely and retain the original operating system keyring on Desktop. See [Transfer](TRANSFER.md) and [Server recovery](SERVER_EDITION.md#complete-backup-and-recovery).
