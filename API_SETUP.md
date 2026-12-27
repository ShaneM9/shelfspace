# Metadata providers

Settings → **Metadata Providers** lists availability, supported fields, artwork, connection checks and attribution. Choose a preferred order independently for games, movies and TV. In the search dialog, choose **Preferred**, an enabled provider, or **All enabled**. Preferred moves to the next provider when the first one is unavailable or has no matches. All enabled returns separate results for each provider.

Sports and Music use both the movie and television preferences. Preferred searches each catalogue in its own priority order. The result label shows which catalogue supplied the record. A single-provider search uses only the catalogues supported by that provider. If one search fails, the other can still return results. The collection you chose stays the same when refreshing a title or choosing artwork. You can switch back to manual entry before saving.

Manual entry, uploads and local collection search work without provider configuration. Selecting a search result is always required. You can save the result as metadata only, review a provider change on an existing item, or use **Change artwork → Find provider artwork** to choose a cover separately.

## Credential-free providers

| Provider | Default and setup | Terms and limitations |
| --- | --- | --- |
| TVmaze | Enabled. First choice for television. | Public API data is CC BY-SA 4.0. Shelfspace attributes TVmaze, records source URLs and includes attribution in exports. TVmaze permits local image caching. Individual artwork can have separate rights. |
| Wikidata | Enabled for games, movies and television. First choice for movies. | Structured data is CC0. Shelfspace uses bounded entity reads and type checks. A file from Wikimedia Commons is offered only when its individual license and required credit can be verified. Available fields depend on the item. |
| Libretro | Enabled for games. In Settings, select a supported platform and download its index once. | Libretro's metadata repository is CC BY-SA 4.0. Downloaded platform indexes are stored separately from the collection and search offline. Cover, screenshot and title-screen downloads are unavailable pending documented permission for that artwork. |
| LaunchBox | Disabled. | A public ZIP exists, and RomM and OpenBoxGL describe catalogue integrations. Public availability and those implementations do not establish permission for Shelfspace to fetch or use the catalogue or images. The LaunchBox download, extraction, indexing and refresh workflows are pending that permission. |

[TVmaze API and licensing](https://www.tvmaze.com/api) · [Wikidata licensing](https://www.wikidata.org/wiki/Wikidata:Licensing) · [Wikimedia API access policy](https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy) · [Commons reuse requirements](https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia) · [Libretro database license](https://github.com/libretro/libretro-database/blob/master/LICENSE) · [Libretro thumbnail repositories](https://github.com/libretro-thumbnails/libretro-thumbnails) · [LaunchBox Games Database](https://gamesdb.launchbox-app.com/) · [RomM provider guide](https://docs.romm.app/latest/Getting-Started/Metadata-Providers/) · [OpenBox metadata guide](https://openboxgl.github.io/guides/metadata-and-media/)

TVmaze requests are paced at one per second, below its documented allowance of at least twenty in ten seconds per IP. Wikidata and Libretro requests are also paced at one per second. Libretro platform refreshes are user-initiated and use ETag and Last-Modified validators when supplied. A failed refresh preserves the previous index. Searches use short-lived in-memory results and thumbnail caches.

For redistribution, retain the source, creator, license and modification notices in exported data. Apply CC BY-SA 4.0 to adapted TVmaze and Libretro data when sharing it. Apply each Commons file's individual terms to that file and its resized or converted versions. The license on structured metadata does not automatically cover posters or other images. [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)

## Optional authenticated providers

### IGDB

1. Sign in to Twitch and enable two-factor authentication.
2. Register a confidential application in the Twitch Developer Console. Use a localhost redirect URL if requested.
3. Copy the client ID and generate a client secret.
4. In **Settings → Metadata Providers → IGDB**, enter both values, enable the provider and save. Use **Test saved connection**.

Shelfspace obtains and renews an in-memory Twitch application token. The local limiter allows three requests per second and two concurrent requests, below IGDB's published limit of four and eight. IGDB permits local caching. Game covers may represent a title across platforms or editions. [Twitch Developer Console](https://dev.twitch.tv/console/apps) · [IGDB API and FAQ](https://api-docs.igdb.com/)

### TMDB

1. Open the API section in your TMDB account settings and complete developer registration.
2. Copy the **API Read Access Token**.
3. In **Settings → Metadata Providers → TMDB**, enter the token, enable the provider and save. Use **Test saved connection**.

Shelfspace serialises TMDB requests at fewer than three per second and uses TMDB image configuration. An image rate-limit response stops the artwork download. Imported fields and art have a 180-day cache lifetime. Refreshing extends retention for fields and images actually updated. Expiry preserves independent personal edits and uploads. The storage maintenance controls can clear TMDB cache earlier. Manage any copies in exported archives within the provider's retention terms. [TMDB API settings](https://www.themoviedb.org/settings/api) · [Rate limiting](https://developer.themoviedb.org/docs/rate-limiting) · [TMDB API terms](https://www.themoviedb.org/api-terms-of-use) · [Public transcription of TMDB cache terms](https://apis.io/api-terms/tmdb/tmdb-terms-of-service/)

Keyring holds personal credentials in the operating system credential store. When saving new credentials, the password fields remain blank on return. Removing credentials also disables that provider. No developer-hosted proxy or shared key is used.
