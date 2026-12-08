import json

from assetfinder.indexing.cocos import (
    cocos_skeleton_uuid,
    prefab_premultiplied_alpha,
)


def _write_prefab(path, entries):
    path.write_text(json.dumps(entries), encoding="utf-8")


def test_prefab_pma_map_and_skeleton_uuid(tmp_path):
    skeleton = tmp_path / "hero.json"
    skeleton.write_text("{}", encoding="utf-8")
    (tmp_path / "hero.json.meta").write_text(
        json.dumps({"uuid": "hero-uuid"}), encoding="utf-8"
    )
    _write_prefab(
        tmp_path / "scene.prefab",
        [
            {
                "__type__": "sp.Skeleton",
                "premultipliedAlpha": True,
                "_N$skeletonData": {"__uuid__": "hero-uuid"},
            },
            {
                "__type__": "sp.Skeleton",
                "premultipliedAlpha": False,
                "_N$skeletonData": {"__uuid__": "other-uuid"},
            },
        ],
    )

    mapping = prefab_premultiplied_alpha(tmp_path)
    assert mapping == {"hero-uuid": True, "other-uuid": False}
    assert cocos_skeleton_uuid(skeleton) == "hero-uuid"


def test_conflicting_prefab_flags_are_ignored(tmp_path):
    _write_prefab(
        tmp_path / "a.prefab",
        [
            {
                "__type__": "sp.Skeleton",
                "premultipliedAlpha": True,
                "_N$skeletonData": {"__uuid__": "same"},
            }
        ],
    )
    _write_prefab(
        tmp_path / "b.prefab",
        [
            {
                "__type__": "sp.Skeleton",
                "premultipliedAlpha": False,
                "_N$skeletonData": {"__uuid__": "same"},
            }
        ],
    )
    assert prefab_premultiplied_alpha(tmp_path) == {}