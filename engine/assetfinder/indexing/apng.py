import struct
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class ApngMeta:
    frames: int
    duration_ms: int
    loops: int


def is_apng(path: Path) -> bool:
    try:
        with Path(path).open("rb") as handle:
            if handle.read(8) != PNG_SIGNATURE:
                return False
            while True:
                length_bytes = handle.read(4)
                if len(length_bytes) != 4:
                    return False
                length = struct.unpack(">I", length_bytes)[0]
                chunk_type = handle.read(4)
                if len(chunk_type) != 4:
                    return False
                if chunk_type == b"acTL":
                    return True
                if chunk_type in (b"IDAT", b"IEND"):
                    return False
                handle.seek(length + 4, 1)
    except OSError:
        return False


def read_apng_meta(path: Path) -> ApngMeta:
    with Image.open(path) as image:
        frames = int(getattr(image, "n_frames", 1))
        duration_ms = 0
        for index in range(frames):
            image.seek(index)
            duration_ms += int(image.info.get("duration", 0) or 0)
        loops = int(image.info.get("loop", 0) or 0)
    return ApngMeta(frames=frames, duration_ms=duration_ms, loops=loops)