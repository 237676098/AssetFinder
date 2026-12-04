import threading
import time
import uuid
from pathlib import Path

from PIL import Image

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
THUMB_SIZE = 64


class ImageQueryCache:
    def __init__(
        self,
        tmp_dir: Path,
        ttl_seconds: float = 3600,
        max_bytes: int = MAX_UPLOAD_BYTES,
    ) -> None:
        self._tmp_dir = Path(tmp_dir)
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        self._ttl = ttl_seconds
        self._max_bytes = max_bytes
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[Image.Image, list[float] | None, float, Path]] = {}

    def put(self, image: Image.Image, vector: list[float] | None = None) -> str:
        if image.width * image.height * 4 > self._max_bytes:
            raise ValueError("图片解码后过大")
        self.cleanup()
        query_id = uuid.uuid4().hex
        thumb = image.convert("RGB")
        scale = min(THUMB_SIZE / thumb.width, THUMB_SIZE / thumb.height, 1.0)
        size = (max(1, round(thumb.width * scale)), max(1, round(thumb.height * scale)))
        thumb = thumb.resize(size, Image.Resampling.LANCZOS)
        thumb_path = self._tmp_dir / f"{query_id}.webp"
        thumb.save(thumb_path, "WEBP", quality=80)
        with self._lock:
            self._entries[query_id] = (
                image.convert("RGB").copy(),
                vector,
                time.time() + self._ttl,
                thumb_path,
            )
        return query_id

    def _entry(self, query_id: str):
        with self._lock:
            entry = self._entries.get(query_id)
        if entry is None:
            return None
        if time.time() >= entry[2]:
            return None
        return entry

    def get(self, query_id: str) -> Image.Image | None:
        entry = self._entry(query_id)
        return entry[0] if entry is not None else None

    def get_vector(self, query_id: str) -> list[float] | None:
        entry = self._entry(query_id)
        return entry[1] if entry is not None else None

    def thumb_path(self, query_id: str) -> Path | None:
        entry = self._entry(query_id)
        if entry is None or not entry[3].is_file():
            return None
        return entry[3]

    def cleanup(self) -> int:
        now = time.time()
        removed = 0
        with self._lock:
            expired = [key for key, entry in self._entries.items() if now >= entry[2]]
            entries = [self._entries.pop(key) for key in expired]
        for _, _, _, thumb_path in entries:
            thumb_path.unlink(missing_ok=True)
            removed += 1
        return removed