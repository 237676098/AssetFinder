from assetfinder.indexing.fingerprint import file_stats, fingerprint_files
from assetfinder.indexing.scanner import DiscoveredAsset


def test_fingerprint_changes_with_content_and_is_stable(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(b"one")
    asset = DiscoveredAsset("image", p, (), "a")
    first = fingerprint_files(file_stats(asset))
    assert fingerprint_files(file_stats(asset)) == first
    p.write_bytes(b"two")
    assert fingerprint_files(file_stats(asset)) != first


def test_composite_includes_related_files(tmp_path):
    primary = tmp_path / "hero.json"
    related = tmp_path / "hero.atlas"
    primary.write_bytes(b"{}")
    related.write_bytes(b"atlas")
    asset = DiscoveredAsset("spine", primary, (related,), "hero")
    first = fingerprint_files(file_stats(asset))
    related.write_bytes(b"atlas changed")
    assert fingerprint_files(file_stats(asset)) != first