"""Product release contract and cross-edition discovery, without a live registry."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

import release
from shelfspace.update_catalog import ASSET, DESKTOP_PROVENANCE, SERVER_PROVENANCE, Source, UpdateError
from shelfspace.version import PRODUCT_VERSION, VERSIONS, desktop_asset, product_version, server_asset
from tests.test_update_catalog import Releases, asset, encoded

ROOT = Path(__file__).resolve().parents[1]


def test_product_version_guard(monkeypatch):
    assert product_version("v" + PRODUCT_VERSION) == PRODUCT_VERSION
    for tag in ("desktop-v" + PRODUCT_VERSION, "server-v" + PRODUCT_VERSION, "v1.2.3-extra", "v01.0.0"):
        with pytest.raises(ValueError):
            product_version(tag)
    monkeypatch.setitem(VERSIONS, "desktop", "1.0.0")
    with pytest.raises(ValueError):
        product_version()


@pytest.mark.parametrize("version", ["1.4.0", "1.4.0-beta.2"])
@pytest.mark.parametrize("schema", ["0009", "0010", "0011"])
def test_release_round_trip(tmp_path, monkeypatch, version, schema):
    # Exercise the actual packager and both consumers with one synthetic publication.
    monkeypatch.setitem(release.versions["product_version"].__globals__, "PRODUCT_VERSION", version)
    for edition in ("server", "desktop"):
        monkeypatch.setitem(release.versions["VERSIONS"], edition, version)
    releases = Releases(Source("Example/Shelfspace"))
    record = releases.release(version)
    previous = record["tag_name"]
    tag = "v" + version
    meta = json.loads(releases.bodies[releases.source.asset_url(previous, ASSET)])
    record.update(tag_name=tag, assets=[])
    (tmp_path / desktop_asset(version)).write_bytes(b"MZfixture")
    for name in (SERVER_PROVENANCE, DESKTOP_PROVENANCE):
        (tmp_path / name).write_bytes(encoded({"dsseEnvelope": {}, "verificationMaterial": {}}))
    release.assemble(tmp_path, releases.source.repo, meta["revision"], meta["digest"], schema, tag)
    manifest = json.loads((tmp_path / "release.json").read_bytes())
    assert manifest["image"] == releases.source.image + "@" + meta["digest"]
    with ZipFile(tmp_path / server_asset(version)) as package:
        assert set(package.namelist()) == set(release.FILES)
        for name in ("compose.yaml", ".env.example"):
            text = package.read(name).decode()
            assert manifest["image"] in text and "shelfspace-se:local" not in text
            for key in ("SHELFSPACE_TMDB_TOKEN", "SHELFSPACE_IGDB_CLIENT_ID", "SHELFSPACE_IGDB_CLIENT_SECRET"):
                for variable in (key, key + "_FILE"):
                    expected = f"{variable}=" if name == ".env.example" else f"      {variable}: ${{{variable}:-}}"
                    assert expected in text.splitlines()
    lines = (tmp_path / "SHA256SUMS.txt").read_text().splitlines()
    assert len(lines) == 6
    for line in lines:
        digest, name = line.split("  ")
        assert hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == digest
    for file in tmp_path.iterdir():
        data = file.read_bytes()
        record["assets"].append(asset(file.name, data))
        releases.bodies[releases.source.asset_url(tag, file.name)] = data
    for edition in ("desktop", "server"):
        for channel in ("stable", "beta"):
            result, issue = releases.catalog.check("1.0.0", channel, "0009", edition=edition)
            assert not issue
            if channel == "stable" and "-" in version:
                assert result is None
            else:
                assert result.version == version and result.notes_url.endswith("/" + tag)
                if edition == "desktop":
                    assert result.download.endswith("/" + tag + "/" + desktop_asset(version))
                else:
                    assert result.image == manifest["image"]
        assert releases.catalog.check(version, "beta", "0009", edition=edition) == (None, None)
    assert releases.catalog.exact(version).tag == tag
    assert releases.catalog.check("1.0.0", "beta", schema)[0].version == version
    assert releases.catalog.check("1.0.0", "beta", f"{int(schema)+1:04}")[0] is None
    original = record["assets"]
    for name, edition in [(ASSET, "server"), (server_asset(version), "server"),
                          (desktop_asset(version), "desktop"), (DESKTOP_PROVENANCE, "desktop")]:
        record["assets"] = [a for a in original if a["name"] != name]
        result, issue = releases.catalog.check("1.0.0", "beta", "0009", edition=edition)
        assert result is None and issue
    record["assets"] = original
    releases.bodies[releases.source.asset_url(tag, ASSET)] = b"corrupt"
    with pytest.raises(UpdateError):
        releases.catalog.exact(version)


def test_release_workflow_boundary():
    workflows = ROOT / ".github/workflows"
    publish = (workflows / "server-publish.yml").read_text()
    assert "tags:" in publish and "'v*'" in publish and "workflow_dispatch:" not in publish
    assert "needs: [verify-tag, desktop, validate]" in publish
    assert "git merge-base --is-ancestor HEAD refs/remotes/origin/main" in publish
    assert publish.count("gh release create") == 1
    assert publish.index("gh release create") < publish.index("imagetools create")
    assert "--prerelease --latest=false" in publish
    assert "!contains(needs.verify-tag.outputs.version, '-')" in publish
    for path in workflows.glob("*.yml"):
        if path.name != "server-publish.yml":
            content = path.read_text()
            assert "docker push" not in content and "gh release create" not in content
            assert ": write" not in content
            if path.name.endswith("publish.yml"):
                assert "workflow_call:" in content and "push:" not in content


def test_deployment_input_validation(tmp_path):
    for repository in ("bad path", "user/../other", "owner/Repo:latest"):
        with pytest.raises(ValueError):
            release.image_name(repository)
    with pytest.raises(ValueError):
        release.assemble(tmp_path, "Example/Project", "b" * 40, "latest", "0009", "v" + PRODUCT_VERSION)
