import pytest

from shelfspace.version import VERSIONS, version_for, version_for_tag, windows_file_version


def test_independent_release_tags(monkeypatch):
    monkeypatch.setitem(VERSIONS, "desktop", "1.6.4")
    monkeypatch.setitem(VERSIONS, "server", "0.9.2-beta.3")
    assert version_for_tag("desktop", "desktop-v1.6.4") == "1.6.4"
    assert version_for_tag("server", "server-v0.9.2-beta.3") == "0.9.2-beta.3"
    assert windows_file_version() == (1, 6, 4, 0)
    for tag in ("server-v1.6.4", "desktop-v0.9.2-beta.3", "v1.6.4"):
        with pytest.raises(ValueError, match="Expected the tag desktop-v1.6.4"):
            version_for_tag("desktop", tag)
    with pytest.raises(ValueError, match="Expected the tag server-v0.9.2-beta.3"):
        version_for_tag("server", "desktop-v0.9.2-beta.3")

    monkeypatch.setitem(VERSIONS, "desktop", "1.7.0-rc.2")
    assert version_for_tag("desktop", "desktop-v1.7.0-rc.2") == "1.7.0-rc.2"
    assert windows_file_version() == (1, 7, 0, 2)


@pytest.mark.parametrize("invalid", ["01.0.0", "1.0", "1.0.0-beta.01", "1.0.0+", "1.0.0-alpha..1"])
def test_version_validation_rejects_invalid_values(monkeypatch, invalid):
    monkeypatch.setitem(VERSIONS, "server", invalid)
    with pytest.raises(ValueError, match="Invalid server"):
        version_for("server")
