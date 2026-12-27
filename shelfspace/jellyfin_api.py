"""Small, read-only Jellyfin client. Only login and logout can POST."""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from urllib.parse import quote, urlencode, urlsplit

from .version import PRODUCT_VERSION

PAGE = 200
MAX_ITEMS = 250_000
KINDS = ("Movie", "Series", "Season", "Episode", "MusicVideo", "Video")
INVALID = "Configuration invalid"
OFFLINE = "Temporarily unreachable"
AUTH = "Authentication failed"
BAD_DATA = "Incomplete response"
IDENTITY = "Server or user changed"


class Problem(Exception):
    def __init__(self, message="Check the Jellyfin URL, version and reverse proxy. Refresh again.", status=BAD_DATA):
        super().__init__(message)
        self.status = status


def endpoint(value):
    try:
        if (not value or len(value) > 500 or re.search(r"[\s\\@?#%\x00-\x1f]", value)
                or not value.isascii()):
            raise ValueError
        url = urlsplit(value)
        host = url.hostname
        if (url.scheme not in ("http", "https") or not host or url.port in (0, 22, 25, 53, 111, 135, 139, 445, 2375, 2376, 3306, 5432, 6379, 11211)
                or url.netloc.endswith(":") or not re.fullmatch(r"[A-Za-z0-9.:-]+", host)
                or host.rstrip(".").lower() in {"metadata", "metadata.google.internal"}
                or not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*/?", url.path)
                or set(url.path.split("/")) & {".", ".."}):
            raise ValueError
        return url
    except ValueError:
        raise Problem("Use an HTTP or HTTPS server URL with an optional base path, without credentials or query parameters.", INVALID) from None


def address(url):
    # Resolve once per operation. Connect to this numeric address, retaining
    # the original hostname for Host and certificate verification (no rebind).
    port = url.port or (443 if url.scheme == "https" else 80)
    rows = socket.getaddrinfo(url.hostname, port, type=socket.SOCK_STREAM)
    for row in rows:
        ip = ipaddress.ip_address(row[4][0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if (ip.is_link_local or ip.is_multicast or ip.is_unspecified or
                (ip.is_reserved and not ip.is_loopback) or str(ip) in {"100.100.100.200", "168.63.129.16"}
                or (ip.version == 6 and (ip.sixtofour or ip.teredo))):
            raise Problem("Use a public, LAN or local Jellyfin host. This network destination is blocked.", INVALID)
    return rows[0][4][0], port


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise Problem()
    return value.replace("-", "").lower() if re.fullmatch(r"[A-Fa-f0-9-]{32,36}", value) else value


def label(value, required=False):
    if isinstance(value, str) and value.strip():
        return " ".join(value.split())[:300]
    if required:
        raise Problem()
    return ""


def number(value, limit=1_000_000):
    return value if type(value) is int and 0 <= value <= limit else None


def media(row, library, server):
    kind = row.get("Type")
    if kind not in KINDS or (row.get("ServerId") and identifier(row["ServerId"]) != server):
        raise Problem()
    if row.get("LocationType") in ("Virtual", "Offline") or row.get("IsMissing"):
        return None
    ids = row.get("ProviderIds") or {}
    if not isinstance(ids, dict):
        raise Problem()
    providers = {k.lower(): str(v).lower() for k, v in ids.items()
                 if k.lower() in ("tmdb", "imdb", "tvdb") and re.fullmatch(r"(?:tt)?[0-9]{1,16}", str(v))}
    info = dict(original=label(row.get("OriginalTitle")), providers=providers,
                runtime=round((number(row.get("RunTimeTicks"), 10**15) or 0) / 600_000_000),
                versions=number(row.get("MediaSourceCount")), season=number(row.get("ParentIndexNumber")),
                index=number(row.get("IndexNumber")), end=number(row.get("IndexNumberEnd")),
                order=label(row.get("DisplayOrder")), series_name=label(row.get("SeriesName")),
                season_id=identifier(row["SeasonId"]) if row.get("SeasonId") else None)
    return dict(id=identifier(row.get("Id")), library=library, kind=kind,
                series=identifier(row["SeriesId"]) if row.get("SeriesId") else None,
                title=label(row.get("Name")) or "Untitled", year=number(row.get("ProductionYear"), 9999), info=info)


class Client:
    def __init__(self, url, device, token="", seconds=30):
        self.url = endpoint(url)
        self.device, self.token = device, token
        self.target = None
        self.deadline = time.monotonic() + seconds

    def request(self, path, query=None, body=None):
        conn = None
        try:
            if time.monotonic() >= self.deadline:
                raise TimeoutError
            url = self.url
            if self.target is None:
                self.target = address(url)
            host, port = self.target
            conn = http.client.HTTPConnection(url.hostname, port, timeout=5)
            sock = socket.create_connection((host, port), timeout=5)
            conn.sock = sock
            if url.scheme == "https":
                conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=url.hostname)
            conn.sock.settimeout(12)
            header = (f'MediaBrowser Client="Shelfspace", Device="Shelfspace", DeviceId="{self.device}", '
                      f'Version="{PRODUCT_VERSION}", Token="{quote(self.token, safe="")}"')
            target = url.path.rstrip("/") + path + (("?" + urlencode(query)) if query else "")
            conn.request("POST" if body is not None else "GET", target,
                         json.dumps(body).encode() if body is not None else None,
                         {"Authorization": header, "Accept": "application/json", "Host": url.netloc,
                          "Content-Type": "application/json", "Connection": "close"})
            with conn.getresponse() as response:
                if response.status in (401, 403):
                    raise Problem("Check the Jellyfin account and permissions, then sign in again.", AUTH)
                if response.status >= 500 or response.status == 429:
                    raise Problem("Jellyfin is busy or unavailable. Retry later.", OFFLINE)
                if path == "/Sessions/Logout" and response.status == 204:
                    return {}
                if response.status != 200:
                    raise Problem("Check the base URL. Use the final address directly, without redirects.", INVALID)
                raw = bytearray()
                while block := response.read1(65536):
                    if time.monotonic() > self.deadline:
                        raise TimeoutError
                    raw.extend(block)
                    if len(raw) > 8 * 1024 * 1024:
                        raise Problem()
                if self.token and self.token.encode() in raw:
                    raise Problem()
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise Problem()
                return result
        except ssl.SSLError:
            raise Problem("Verify the HTTPS certificate, its hostname and trusted issuer.", INVALID) from None
        except (http.client.HTTPException, OSError):
            raise Problem("Check the Jellyfin host, port and network. A request failed or timed out.", OFFLINE) from None
        except (ValueError, RecursionError):
            raise Problem() from None
        finally:
            if conn:
                conn.close()

    def public(self, expected=None):
        info = self.request("/System/Info/Public")
        server = identifier(info.get("Id"))
        version = label(info.get("Version"), True)
        if expected and server != expected:
            raise Problem("The server identity changed. Verify the address, then disconnect before switching.", IDENTITY)
        if not re.fullmatch(r"(?:10\.11|12\.[0-4])\.\d+(?:[-+][\w.-]+)?", version):
            raise Problem("Use a supported Jellyfin 10.11 or 12.0–12.4 server.", INVALID)
        return dict(server=server, name=label(info.get("ServerName")) or "Jellyfin", version=version)

    def login(self, username, password, server):
        result = self.request("/Users/AuthenticateByName", body={"Username": username, "Pw": password})
        user = result.get("User")
        token = result.get("AccessToken")
        if (not isinstance(user, dict) or not isinstance(token, str) or not 1 <= len(token) <= 2048
                or (result.get("ServerId") and identifier(result["ServerId"]) != server)):
            raise Problem()
        self.token = token
        return identifier(user.get("Id"))

    def libraries(self, user):
        me = self.request("/Users/Me")
        if identifier(me.get("Id")) != user:
            raise Problem("The account changed. Disconnect before switching Jellyfin users.", IDENTITY)
        views = self.request("/UserViews", dict(userId=user, includeExternalContent="false"))
        rows = views.get("Items")
        if not isinstance(rows, list) or len(rows) > 500 or any(not isinstance(v, dict) for v in rows):
            raise Problem()
        if len({identifier(v.get("Id")) for v in rows}) != len(rows):
            raise Problem()
        libraries = {identifier(v.get("Id")): label(v.get("Name"), True) for v in rows
                     if str(v.get("CollectionType")).lower() not in
                     ("music", "books", "photos", "livetv", "playlists", "boxsets", "channels")}
        return dict(username=label(me.get("Name"), True), libraries=libraries)

    def pages(self, server, user, libraries):
        remaining = MAX_ITEMS
        for library in libraries:
            start, total = 0, None
            while total is None or start < total:
                result = self.request("/Items", dict(userId=user, parentId=library, recursive="true",
                    includeItemTypes=",".join(KINDS), fields="ProviderIds,OriginalTitle,MediaSourceCount",
                    enableImages="false", enableUserData="false", enableTotalRecordCount="true",
                    startIndex=start, limit=PAGE, sortBy="SortName", sortOrder="Ascending"))
                rows = result.get("Items")
                count = number(result.get("TotalRecordCount"), MAX_ITEMS)
                if (count is None or not isinstance(rows, list) or len(rows) > PAGE
                        or count > remaining or (total is not None and total != count)
                        or start + len(rows) > count or (not rows and start < count)
                        or any(not isinstance(row, dict) for row in rows)):
                    raise Problem("Library paging was incomplete or exceeded the limit. Retry with fewer libraries.")
                total = count
                start += len(rows)
                yield [media(row, library, server) for row in rows]
            remaining -= total
