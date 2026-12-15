from dataclasses import dataclass
from enum import Enum
from typing import Literal


class Edition(str, Enum):
    DESKTOP = "desktop"
    SERVER = "server"


CapabilityState = Literal["available", "disabled", "reserved"]


@dataclass(frozen=True)
class Capabilities:
    """Edition policy. Reserved features have no operational implementation."""

    collection: CapabilityState = "available"
    analytics: CapabilityState = "available"
    data_portability: CapabilityState = "available"
    desktop_lifecycle: CapabilityState = "disabled"
    browser_credential_management: CapabilityState = "disabled"
    server_administration: CapabilityState = "disabled"
    network_access: CapabilityState = "disabled"
    user_authentication: CapabilityState = "disabled"
    media_server_integration: CapabilityState = "disabled"
    integrated_playback: CapabilityState = "disabled"
    remote_playback: CapabilityState = "disabled"


@dataclass(frozen=True)
class EditionProfile:
    name: str
    data_folder: str
    capabilities: Capabilities


EDITIONS = {
    Edition.DESKTOP: EditionProfile("Shelfspace", "Shelfspace", Capabilities(
        desktop_lifecycle="available", browser_credential_management="available",
    )),
    Edition.SERVER: EditionProfile("Shelfspace: Server Edition", "Shelfspace SE", Capabilities(
        server_administration="available", network_access="reserved", user_authentication="reserved",
        media_server_integration="reserved", integrated_playback="reserved", remote_playback="reserved",
    )),
}

LOOPBACK_HOSTS = ("127.0.0.1", "::1")
TRUSTED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]
