import json

import pytest
from assetfinder.core.tasks import TaskCanceled
from assetfinder.indexing.scanner import discover_workspace
from PIL import Image


def _write_spine(directory, include_skel=False):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "hero.atlas").write_text(
        "hero.png\n"
        "size: 32,32\n"
        "format: RGBA8888\n"
        "filter: Linear,Linear\n"
        "repeat: none\n"
        "body\n"
        "  rotate: false\n"
        "  xy: 0, 0\n"
        "  size: 8, 8\n"
        "  orig: 8, 8\n"
        "  offset: 0, 0\n",
        encoding="utf-8",
    )
    Image.new("RGBA", (32, 32)).save(directory / "hero.png")
    (directory / "hero.json").write_text(
        json.dumps(
            {
                "skeleton": {"version": "4.1.0"},
                "animations": {"idle": {}},
                "skins": [],
                "slots": [],
            }
        ),
        encoding="utf-8",
    )
    if include_skel:
        version = b"4.1.0"
        (directory / "hero.skel").write_bytes(bytes([len(version)]) + version + b"\x00")
    return directory


def test_classifies_images_by_extension(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "a.png")
    Image.new("RGB", (4, 4)).save(tmp_path / "b.jpg")
    frames = [Image.new("RGBA", (4, 4)) for _ in range(2)]
    frames[0].save(tmp_path / "anim.png", save_all=True, append_images=frames[1:])
    got = {(asset.kind, asset.display_name) for asset in discover_workspace(tmp_path, [])}
    # 发现阶段不打开 PNG 文件，APNG 由索引阶段识别。
    assert ("image", "a") in got and ("image", "b") in got
    assert ("image", "anim") in got


def test_spine_grouping_excludes_atlas_png_as_standalone(tmp_path):
    _write_spine(tmp_path)
    assets = discover_workspace(tmp_path, [])
    assert [asset.kind for asset in assets] == ["spine"]
    spine = assets[0]
    assert spine.primary_path.name == "hero.json"
    assert {path.name for path in spine.related_paths} == {"hero.atlas", "hero.png", "hero.json"}


def test_json_preferred_over_skel(tmp_path):
    _write_spine(tmp_path, include_skel=True)
    assets = discover_workspace(tmp_path, [])
    assert len(assets) == 1
    assert assets[0].primary_path.name == "hero.json"
    assert {path.name for path in assets[0].related_paths} == {
        "hero.json",
        "hero.skel",
        "hero.atlas",
        "hero.png",
    }


def test_atlas_without_skeleton_is_not_spine(tmp_path):
    (tmp_path / "hero.atlas").write_text(
        "hero.png\nsize: 32,32\nformat: RGBA8888\nfilter: Linear,Linear\nrepeat: none\n",
        encoding="utf-8",
    )
    Image.new("RGBA", (32, 32)).save(tmp_path / "hero.png")
    assets = discover_workspace(tmp_path, [])
    assert [asset.kind for asset in assets] == ["image"]
    assert assets[0].display_name == "hero"


def test_exclude_glob_and_hidden_dir(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "keep.png")
    (tmp_path / ".cache").mkdir()
    Image.new("RGB", (4, 4)).save(tmp_path / ".cache" / "skip.png")
    Image.new("RGB", (4, 4)).save(tmp_path / "skip_me.png")
    got = {asset.display_name for asset in discover_workspace(tmp_path, ["skip_*.png"])}
    assert got == {"keep"}


def test_symlink_skipped(tmp_path):
    target = tmp_path / "real"
    target.mkdir()
    Image.new("RGB", (4, 4)).save(target / "a.png")
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable on this machine")
    assert discover_workspace(tmp_path, []) == discover_workspace(target, [])

def test_atlas_txt_suffix(tmp_path):
    (tmp_path / "xuexibaogao.atlas.txt").write_text(
        "xuexibaogao.png\n"
        "size: 32,32\n"
        "format: RGBA8888\n"
        "filter: Linear,Linear\n"
        "repeat: none\n"
        "btn\n"
        "  rotate: false\n"
        "  xy: 0, 0\n"
        "  size: 16,16\n"
        "  orig: 16,16\n"
        "  offset: 0,0\n",
        encoding="utf-8",
    )
    Image.new("RGBA", (32, 32)).save(tmp_path / "xuexibaogao.png")
    (tmp_path / "xuexibaogao.json").write_text(
        json.dumps({"skeleton": {"version": "3.8.99"}, "animations": {}, "skins": [], "slots": []}),
        encoding="utf-8",
    )
    assets = discover_workspace(tmp_path, [])
    assert [asset.kind for asset in assets] == ["spine"]
    assert assets[0].primary_path.name == "xuexibaogao.json"
    assert {path.name for path in assets[0].related_paths} >= {
        "xuexibaogao.atlas.txt",
        "xuexibaogao.png",
    }


def test_cocos_metadata_files_are_ignored(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "keep.png")
    (tmp_path / "keep.png.meta").write_text("{}", encoding="utf-8")
    (tmp_path / "effect.prefab").write_text("{}", encoding="utf-8")
    (tmp_path / "clip.anim").write_text("{}", encoding="utf-8")
    (tmp_path / "clip.mp4").write_bytes(b"not indexed")
    assets = discover_workspace(tmp_path, [])
    assert [asset.display_name for asset in assets] == ["keep"]


def test_discover_reports_scanned_count_and_checkpoints(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "a.png")
    scanned = []
    checks = []

    assets = discover_workspace(
        tmp_path,
        [],
        on_scan=scanned.append,
        checkpoint=lambda: checks.append(1),
    )

    assert assets
    assert scanned and scanned[-1] >= 1
    assert checks


def test_discover_stops_when_checkpoint_raises(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "a.png")

    def cancel():
        raise TaskCanceled

    with pytest.raises(TaskCanceled):
        discover_workspace(tmp_path, [], checkpoint=cancel)
