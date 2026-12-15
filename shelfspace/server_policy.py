"""Explicit production network and resource policy for Shelfspace SE."""

import ipaddress
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

MIB = 1024 ** 2
SECURITY_DB = "security.sqlite3"
COLLECTION_DB = "shelfspace.sqlite3"


def integer_option(env, name, default, lower, upper):
    try:
        value = int(env.get(name) or default)
    except ValueError:
        value = 0
    if not lower <= value <= upper:
        raise ValueError(f"{name} must be between {lower} and {upper}.")
    return value


def origin_for(value, *, allow_path=False):
    url = urlsplit(value)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
            or (not allow_path and (url.path not in {"", "/"} or url.query or url.fragment)) or url.port == 0
            or not value.isascii() or any(character.isspace() for character in value) or "\\" in value):
        raise ValueError("Use an absolute HTTP or HTTPS origin with a valid host and port.")
    hostname = url.hostname
    if ":" in hostname:
        address = ipaddress.IPv6Address(hostname)
        if address.scope_id:
            raise ValueError("An IPv6 origin must use an address without a scope ID.")
        hostname = f"[{address}]"
    elif not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*", hostname):
        raise ValueError("Use an ASCII DNS name or an IP address.")
    default_port = 443 if url.scheme == "https" else 80
    authority = hostname if url.port in {None, default_port} else f"{hostname}:{url.port}"
    return f"{url.scheme}://{authority}", hostname


@dataclass(frozen=True)
class ServerPolicy:
    public_origin: str
    hostname: str
    trusted_proxy: str | None
    session_seconds: int
    upload_bytes: int
    channel_seconds: int
    log_level: str

    @property
    def secure(self):
        return self.public_origin.startswith("https://")

    @property
    def authority(self):
        return self.public_origin.split("://", 1)[1]

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        configured = env.get("SHELFSPACE_PUBLIC_URL", "")
        if not configured:
            raise ValueError("Set SHELFSPACE_PUBLIC_URL to the browser origin before starting production.")
        origin, hostname = origin_for(configured)
        proxy = env.get("SHELFSPACE_TRUSTED_PROXY") or None
        if proxy:
            peer = ipaddress.ip_address(proxy)
            if peer.is_unspecified or peer.is_multicast or getattr(peer, "scope_id", None):
                raise ValueError("SHELFSPACE_TRUSTED_PROXY must be one specific proxy IP address.")
            proxy = str(peer)
        if origin.startswith("https://") != bool(proxy):
            raise ValueError("HTTPS production requires one trusted TLS proxy. Direct HTTP uses no trusted proxy.")
        level = env.get("SHELFSPACE_LOG_LEVEL", "INFO").upper()
        if level not in {"INFO", "WARNING", "ERROR"}:
            raise ValueError("SHELFSPACE_LOG_LEVEL must be INFO, WARNING or ERROR.")
        return cls(origin, hostname, proxy,
                   integer_option(env, "SHELFSPACE_SESSION_HOURS", 8, 1, 24) * 3600,
                   integer_option(env, "SHELFSPACE_UPLOAD_MIB", 768, 16, 768) * MIB,
                   integer_option(env, "SHELFSPACE_CHANNEL_TIMEOUT", 120, 30, 300), level)

    def permits_request(self, request, *, health=False):
        if health:
            # The in-container health probe reaches the backend directly.
            return request.host.lower() == self.authority
        try:
            seen_origin, _ = origin_for(request.host_url)
        except ValueError:
            return False
        return seen_origin == self.public_origin

    def permits_mutation(self, request):
        origin = request.headers.get("Origin")
        if origin:
            return origin == self.public_origin
        referer = request.headers.get("Referer")
        if not referer:
            return False
        try:
            source, _ = origin_for(referer, allow_path=True)
        except ValueError:
            return False
        return source == self.public_origin

    def waitress_options(self):
        options = {
            "clear_untrusted_proxy_headers": True, "max_request_body_size": self.upload_bytes + MIB,
            "max_request_header_size": 32 * 1024, "threads": 4, "connection_limit": 16,
            "inbuf_overflow": 64 * 1024, "outbuf_overflow": MIB, "channel_timeout": self.channel_seconds,
            "expose_tracebacks": False, "asyncore_loop_timeout": .5,
        }
        if self.trusted_proxy:
            options.update(trusted_proxy=self.trusted_proxy, trusted_proxy_count=1,
                           trusted_proxy_headers={"x-forwarded-proto"})
        return options


def profile_path():
    configured = os.environ.get("SHELFSPACE_DATA_DIR")
    if not configured:
        raise ValueError("Set SHELFSPACE_DATA_DIR to a persistent profile directory.")
    root = Path(configured).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("The configured Shelfspace profile directory is missing. Check the persistent mount.")
    return root


def require_existing_profile(root):
    for name in (SECURITY_DB, COLLECTION_DB):
        path = root / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"The profile is missing {name}. Check the persistent mount or initialise a new profile explicitly.")


def install_logging(level):
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(message)s")
