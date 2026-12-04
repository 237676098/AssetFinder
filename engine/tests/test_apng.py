from PIL import Image

from assetfinder.indexing.apng import is_apng, read_apng_meta


def test_acTL_detected(tmp_path):
    p = tmp_path / "a.png"
    frames = [Image.new("RGBA", (8, 8), (i * 40, 0, 0, 255)) for i in range(3)]
    frames[0].save(p, save_all=True, append_images=frames[1:], duration=80, loop=0)
    assert is_apng(p) is True
    meta = read_apng_meta(p)
    assert meta.frames == 3
    assert meta.duration_ms == 240
    assert meta.loops == 0


def test_plain_png_is_not_apng(tmp_path):
    p = tmp_path / "a.png"
    Image.new("RGB", (4, 4)).save(p)
    assert is_apng(p) is False