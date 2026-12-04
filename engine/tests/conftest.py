import json

import pytest
from PIL import Image

from assetfinder.config import load_settings
from assetfinder.core.db import Database


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSETFINDER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ASSETFINDER_TOKEN", "test-token")
    monkeypatch.setenv("ASSETFINDER_PORT", "0")
    return load_settings()


@pytest.fixture
def db(settings):
    database = Database(settings.db_path)
    database.initialize()
    return database


@pytest.fixture
def sample_tree(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    Image.new("RGB", (64, 64), "red").save(root / "a.png")
    Image.new("RGB", (64, 64), "blue").save(root / "b.jpg")

    frames = [Image.new("RGBA", (16, 16), (value * 60, 0, 0, 255)) for value in range(3)]
    frames[0].save(root / "anim.png", save_all=True, append_images=frames[1:], duration=100)

    (root / "hero.atlas").write_text(
        "hero.png\n"
        "size: 32,32\n"
        "format: RGBA8888\n"
        "filter: Linear,Linear\n"
        "repeat: none\n"
        "body\n"
        "  rotate: false\n"
        "  xy: 0, 0\n"
        "  size: 16, 16\n"
        "  orig: 16, 16\n"
        "  offset: 0, 0\n",
        encoding="utf-8",
    )
    Image.new("RGBA", (32, 32), (0, 128, 0, 255)).save(root / "hero.png")
    (root / "hero.json").write_text(
        json.dumps(
            {
                "skeleton": {"version": "4.1.0"},
                "animations": {"idle": {}, "run": {}},
                "skins": [{"name": "default"}],
                "slots": [{"name": "body"}],
            }
        ),
        encoding="utf-8",
    )
    return root