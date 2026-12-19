"""Edition-aware release discovery from public GitHub and GHCR endpoints."""

import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .version import SEMVER, desktop_asset, server_asset

REPO = "ShaneM9/shelfspace"
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
ASSET = "shelfspace-server-update.json"
SERVER_PROVENANCE = "shelfspace-server-provenance.sigstore.json"
DESKTOP_PROVENANCE = "shelfspace-desktop-provenance.sigstore.json"
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
SCHEMA = re.compile(r"[0-9]{4}")
REVISION = re.compile(r"[a-f0-9]{40}")
UPDATER_PROTOCOL = 1
CHANNELS = ("stable", "beta")
ACCEPT_MANIFEST = ", ".join((
    "application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))


class UpdateError(RuntimeError):
    pass


class ReleaseNotFound(UpdateError):
    pass


def version_key(version):
    match = SEMVER.fullmatch(version) if isinstance(version, str) and len(version) <= 64 else None
    if not match:
        raise ValueError("Invalid release version.")
    suffix = (match[4] or "").split(".") if match[4] else []
    if any(item.isdecimal() and len(item) > 1 and item.startswith("0") for item in suffix):
        raise ValueError("Invalid release version.")
    identifiers = tuple((0, int(item)) if item.isdecimal() else (1, item) for item in suffix)
    return (*map(int, match.groups()[:3]), not suffix, identifiers)


@dataclass(frozen=True)
class Source:
    repo: str = REPO

    def __post_init__(self):
        if not isinstance(self.repo, str) or not REPOSITORY.fullmatch(self.repo):
            raise ValueError("The updates repository must be a GitHub owner/name.")

    @property
    def image(self):
        return "ghcr.io/" + self.repo.lower()

    @property
    def api(self):
        return f"https://api.github.com/repos/{self.repo}"

    def tag_url(self, tag):
        return f"https://github.com/{self.repo}/releases/tag/{tag}"

    def asset_url(self, tag, name):
        return f"https://github.com/{self.repo}/releases/download/{tag}/{name}"


class ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        old = urlsplit(req.full_url)
        allowed = ((old.hostname == "github.com" and target.hostname == "release-assets.githubusercontent.com")
                   or (old.hostname == "ghcr.io" and "/blobs/" in old.path
                       and target.hostname == "pkg-containers.githubusercontent.com"))
        if (not allowed or target.scheme != "https" or target.port not in (None, 443)
                or target.username is not None):
            raise UpdateError("An update source attempted an unexpected redirect.")
        request = super().redirect_request(req, fp, code, msg, headers, newurl)
        request.remove_header("Authorization")
        return request


def fetch(url, limit, *, headers=None):
    try:
        with build_opener(ReleaseRedirect()).open(Request(url, headers={
            "User-Agent": "Shelfspace update discovery", **(headers or {}),
        }), timeout=6) as response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise UpdateError("The update response exceeded its size limit.")
            return data
    except HTTPError as error:
        if error.code == 429 or error.headers.get("X-RateLimit-Remaining") == "0":
            raise UpdateError("The update source is rate-limited. Try again later.") from None
        if error.code == 404 and "/releases/tags/" in url:
            raise ReleaseNotFound("This release tag does not exist.") from None
        raise UpdateError("The update source or registry could not provide this release.") from None
    except (URLError, TimeoutError, OSError):
        raise UpdateError("Could not reach the update source. Check the connection and try again.") from None


def json_body(content):
    try:
        return json.loads(content)
    except (ValueError, RecursionError):
        raise UpdateError("The update source returned invalid metadata.") from None


@dataclass(frozen=True)
class Release:
    version: str
    channel: str
    digest: str
    revision: str
    min_schema: str
    max_schema: str
    published: str
    notes: str
    source: Source = Source()
    provenance: bytes = b""
    product_tag: bool = False

    @property
    def image(self):
        return f"{self.source.image}@{self.digest}"

    @property
    def tag(self):
        return f"v{self.version}" if self.product_tag else f"server-v{self.version}"

    @property
    def notes_url(self):
        return self.source.tag_url(self.tag)

    def compatible(self, schema):
        return self.min_schema <= schema <= self.max_schema


def parse_release(meta, record, source=Source()):
    version = meta["version"]
    stable = version_key(version)[3]
    channel = "stable" if stable else "beta"
    tag = record["tag_name"]
    if (type(meta.get("format")) is not int or meta["format"] != 1
            or meta["edition"] != "server" or meta["platform"] != "linux/amd64"
            or meta["repository"] != source.image or meta["channel"] != channel
            or type(meta["updater_protocol"]) is not int or meta["updater_protocol"] != UPDATER_PROTOCOL
            or tag not in (f"v{version}", f"server-v{version}") or record["draft"] is not False or record["prerelease"] is not (not stable)
            or meta["notes_url"] != source.tag_url(tag)
            or not DIGEST.fullmatch(meta["digest"]) or not REVISION.fullmatch(meta["revision"])
            or not SCHEMA.fullmatch(meta["min_profile_schema"]) or not SCHEMA.fullmatch(meta["max_profile_schema"])
            or meta["min_profile_schema"] > meta["max_profile_schema"]):
        raise ValueError("The release metadata does not match the supported Server distribution.")
    published, notes = release_details(record)
    return Release(version, channel, meta["digest"], meta["revision"],
                   meta["min_profile_schema"], meta["max_profile_schema"], published, notes, source, product_tag=tag.startswith("v"))


def release_details(record):
    published = record["published_at"]
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", published):
        raise ValueError("Invalid release timestamp.")
    datetime.fromisoformat(published.replace("Z", "+00:00"))
    notes = record.get("body") or ""
    return published, notes[:7500] if isinstance(notes, str) else ""


@dataclass(frozen=True)
class DesktopRelease:
    version: str
    channel: str
    published: str
    notes: str
    notes_url: str
    download: str
    provenance_url: str


class Catalogue:
    def __init__(self, source=Source(), get=fetch):
        self.source = source
        self.get = get

    def asset(self, record, name, limit):
        candidates = [asset for asset in record["assets"] if isinstance(asset, dict) and asset.get("name") == name]
        if len(candidates) != 1:
            raise ValueError("The release is missing a unique required asset.")
        asset = candidates[0]
        if (not DIGEST.fullmatch(asset["digest"]) or type(asset["size"]) is not int
                or not 0 < asset["size"] <= limit or asset["state"] != "uploaded"):
            raise ValueError("Invalid release asset.")
        return asset

    def read_asset(self, record, name, limit):
        asset = self.asset(record, name, limit)
        data = self.get(self.source.asset_url(record["tag_name"], name), limit)
        if len(data) != asset["size"] or "sha256:" + hashlib.sha256(data).hexdigest() != asset["digest"]:
            raise ValueError("The download does not match GitHub's asset digest.")
        return data

    def read_release(self, record, *, include_provenance=False):
        metadata = self.read_asset(record, ASSET, 8192)
        release = parse_release(json_body(metadata), record, self.source)
        if release.product_tag:
            self.asset(record, server_asset(release.version), 32 * 1024 * 1024)
        bundle = self.read_asset(record, SERVER_PROVENANCE, 128 * 1024)
        content = json_body(bundle)
        if (not isinstance(content, dict) or not isinstance(content.get("dsseEnvelope"), dict)
                or not isinstance(content.get("verificationMaterial"), dict)):
            raise ValueError("The publisher provenance bundle is invalid.")
        return replace(release, provenance=bundle) if include_provenance else release

    def exact(self, version):
        try:
            version_key(version)
            tag = f"v{version}"
            try:
                raw = self.get(f"{self.source.api}/releases/tags/{tag}", 256 * 1024)
            except ReleaseNotFound:
                tag = f"server-v{version}"
                raw = self.get(f"{self.source.api}/releases/tags/{tag}", 256 * 1024)
            record = json_body(raw)
            if record["tag_name"] != tag:
                raise ValueError("The release tag did not match the request.")
            return self.read_release(record, include_provenance=True)
        except (KeyError, ValueError, TypeError, AttributeError):
            raise UpdateError("The requested Server release has invalid or incompatible metadata.") from None

    def desktop_release(self, record, version):
        tag = record["tag_name"]
        if tag not in (f"v{version}", f"desktop-v{version}") or record["draft"] is not False:
            raise ValueError("Invalid Desktop release tag.")
        stable = version_key(version)[3]
        name = desktop_asset(version)
        self.asset(record, name, 512 * 1024 * 1024)
        self.asset(record, DESKTOP_PROVENANCE, 128 * 1024)
        if record["prerelease"] is not (not stable):
            raise ValueError("The Desktop release channel does not match its tag.")
        published, notes = release_details(record)
        return DesktopRelease(version, "stable" if stable else "beta", published, notes,
                              self.source.tag_url(tag), self.source.asset_url(tag, name),
                              self.source.asset_url(tag, DESKTOP_PROVENANCE))

    def check(self, current, channel, schema=None, *, edition="server"):
        if edition not in {"desktop", "server"} or channel not in CHANNELS:
            raise ValueError("Unsupported update scope.")
        records = json_body(self.get(f"{self.source.api}/releases?per_page=50", 2 * 1024 * 1024))
        if not isinstance(records, list):
            raise UpdateError("GitHub returned an invalid release list.")
        candidates = []
        prefix = f"{edition}-v"
        for record in records[:50]:
            if not isinstance(record, dict) or record.get("draft") is not False:
                continue
            tag = record.get("tag_name")
            if not isinstance(tag, str) or not tag.startswith(("v", prefix)):
                continue
            version = tag[1:] if tag.startswith("v") else tag.removeprefix(prefix)
            try:
                key = version_key(version)
            except ValueError:
                continue
            if key > version_key(current) and (key[3] or channel == "beta"):
                candidates.append((key, version, record))
        issue = None
        for _, version, record in sorted(candidates, key=lambda item: item[0], reverse=True)[:5]:
            try:
                if edition == "desktop":
                    return self.desktop_release(record, version), None
                release = self.read_release(record)
                if release.compatible(schema):
                    self.verify_registry(release)
                    return release, None
                issue = "A newer release requires a different profile schema."
            except UpdateError as error:
                issue = str(error)
            except (KeyError, TypeError, ValueError, AttributeError):
                issue = "A newer release had missing or invalid metadata and was skipped."
        return None, issue

    def verify_registry(self, release):
        query = urlencode({"service": "ghcr.io", "scope": f"repository:{self.source.repo.lower()}:pull"})
        token = json_body(self.get(f"https://ghcr.io/token?{query}", 16 * 1024))
        if not isinstance(token, dict) or not isinstance(token.get("token"), str):
            raise UpdateError("GHCR did not provide anonymous access to this release.")
        headers = {"Authorization": "Bearer " + token["token"], "Accept": ACCEPT_MANIFEST}
        root = f"https://ghcr.io/v2/{self.source.repo.lower()}"

        def descriptor(kind, digest):
            if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
                raise UpdateError("GHCR returned an invalid descriptor.")
            body = self.get(f"{root}/{kind}/{digest}", 512 * 1024, headers=headers)
            if "sha256:" + hashlib.sha256(body).hexdigest() != digest:
                raise UpdateError("The registry response did not match the published digest.")
            result = json_body(body)
            if not isinstance(result, dict):
                raise UpdateError("GHCR returned invalid image metadata.")
            return result

        manifest = descriptor("manifests", release.digest)
        if "manifests" in manifest:
            entries = manifest["manifests"]
            if not isinstance(entries, list):
                raise UpdateError("GHCR returned an invalid image index.")
            amd64 = [item for item in entries if isinstance(item, dict) and isinstance(item.get("platform"), dict)
                     and item["platform"].get("os") == "linux" and item["platform"].get("architecture") == "amd64"]
            if len(amd64) != 1:
                raise UpdateError("The image does not contain exactly one Linux AMD64 build.")
            manifest = descriptor("manifests", amd64[0].get("digest"))
        info = manifest.get("config")
        if not isinstance(info, dict):
            raise UpdateError("The registry did not provide an image configuration.")
        config = descriptor("blobs", info.get("digest"))
        image_config = config.get("config")
        labels = image_config.get("Labels") if isinstance(image_config, dict) else None
        if (not isinstance(labels, dict) or config.get("os") != "linux" or config.get("architecture") != "amd64"
                or labels.get("org.opencontainers.image.version") != release.version
                or labels.get("org.opencontainers.image.revision") != release.revision):
            raise UpdateError("The image version, source revision or architecture did not match.")
