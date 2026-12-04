import os

import pytest
from PIL import Image

from assetfinder.search.embedder import ClipEmbedder, ModelNotReady

REAL_MODEL = os.environ.get("ASSETFINDER_TEST_MODEL")


def test_embedder_missing_model_raises(tmp_path):
    embedder = ClipEmbedder(tmp_path / "nope.pt")
    assert embedder.ready is False
    with pytest.raises(ModelNotReady):
        embedder.load()


@pytest.mark.skipif(not REAL_MODEL, reason="ASSETFINDER_TEST_MODEL not set")
def test_embedder_encodes_text_and_image():
    embedder = ClipEmbedder(REAL_MODEL)
    embedder.load()
    assert embedder.ready is True
    image_vector = embedder.encode_image(Image.new("RGB", (64, 64), "red"))
    text_vector = embedder.encode_text("红色的方块")
    assert len(image_vector) == 512 and len(text_vector) == 512
    assert abs(sum(value * value for value in image_vector) - 1.0) < 1e-3