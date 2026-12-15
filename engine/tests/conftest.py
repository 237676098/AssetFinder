import json

import pytest
from assetfinder.config import load_settings
from assetfinder.core.db import Database
from assetfinder.core.lancedb_store import VectorStore
from assetfinder.core.tasks import TaskCenter
from PIL import Image


@pytest.fixture
def task_center():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    yield center
    center.shutdown()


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


def basis(index: int, dim: int = 512) -> list[float]:
    vector = [0.0] * dim
    vector[index] = 1.0
    return vector


class FakeEmbedder:
    ready = True

    def __init__(self) -> None:
        self.text_vectors: dict[str, list[float]] = {}
        self.image_vector = basis(0)
        self.default = basis(0)

    def encode_text(self, text: str) -> list[float]:
        return self.text_vectors.get(text, self.default)

    def encode_image(self, image) -> list[float]:
        return self.image_vector

    def load(self) -> None:
        pass


@pytest.fixture
def fake_embedder():
    return FakeEmbedder()


@pytest.fixture
def vector_store(settings):
    return VectorStore(settings.lance_dir)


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
        "  offset: 0, 0\n  index: -1\n",
        encoding="utf-8",
    )
    Image.new("RGBA", (32, 32), (0, 128, 0, 255)).save(root / "hero.png")
    (root / "hero.json").write_text(
        json.dumps(
            {
                "skeleton": {"spine": "3.8.99", "width": 32, "height": 32},
                "bones": [{"name": "root"}],
                "slots": [{"name": "body", "bone": "root", "attachment": "body"}],
                "skins": [
                    {
                        "name": "default",
                        "attachments": {
                            "body": {
                                "body": {"x": 0, "y": 0, "width": 16, "height": 16}
                            }
                        },
                    }
                ],
                "animations": {"idle": {"duration": 1}}, 
            }
        ),
        encoding="utf-8",
    )
    return root
