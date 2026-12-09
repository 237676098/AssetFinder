import hashlib
import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable

import httpx

from .manifest import ModelManifest

logger = logging.getLogger(__name__)

CHUNK_SIZE = 64 * 1024


class DownloadPaused(RuntimeError):
    pass


class IntegrityError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _part_path(target: Path) -> Path:
    return target.with_name(target.name + ".part")


class ModelDownloader:
    """按清单下载模型文件，支持镜像回退、断点续传与暂停。"""

    def __init__(
        self,
        models_dir: Path,
        manifest: ModelManifest,
        on_progress: Callable[[dict], None],
    ) -> None:
        self._models_dir = Path(models_dir)
        self._manifest = manifest
        self._on_progress = on_progress

    @property
    def _target_dir(self) -> Path:
        return self._models_dir / self._manifest.id

    def _download_from(
        self,
        url: str,
        model_file,
        part: Path,
        pause_event: threading.Event,
    ) -> None:
        start = part.stat().st_size if part.is_file() else 0
        headers = {"Range": f"bytes={start}-"} if start else {}
        started = time.monotonic()

        with httpx.stream(
            "GET",
            url,
            headers=headers,
            follow_redirects=True,
            timeout=120.0,
        ) as response:
            if response.status_code == 404:
                raise RuntimeError(f"HTTP 404：{url}")
            if response.status_code not in {200, 206}:
                raise RuntimeError(f"HTTP {response.status_code}：{url}")

            # 服务器不支持 Range 时，旧片段不可继续拼，重新完整下载。
            if start and response.status_code == 200:
                part.unlink(missing_ok=True)
                start = 0

            with part.open("ab") as handle:
                downloaded = start
                for chunk in response.iter_bytes(CHUNK_SIZE):
                    if pause_event.is_set():
                        handle.flush()
                        raise DownloadPaused("下载已暂停")
                    handle.write(chunk)
                    downloaded += len(chunk)
                    elapsed = max(0.001, time.monotonic() - started)
                    self._on_progress(
                        {
                            "file": model_file.name,
                            "downloaded": downloaded,
                            "total": model_file.size,
                            "speed": (downloaded - start) / elapsed,
                            "url": url,
                        }
                    )

    def _download_file(
        self, model_file, pause_event: threading.Event
    ) -> None:
        target = self._target_dir / model_file.name
        part = _part_path(target)

        if target.is_file() and target.stat().st_size == model_file.size:
            if _sha256(target) == model_file.sha256:
                self._on_progress(
                    {
                        "file": model_file.name,
                        "downloaded": model_file.size,
                        "total": model_file.size,
                        "speed": 0.0,
                        "url": "",
                    }
                )
                return
            target.unlink()

        target.parent.mkdir(parents=True, exist_ok=True)
        last_error: Exception | None = None

        for url in model_file.urls:
            if pause_event.is_set():
                raise DownloadPaused("下载已暂停")
            try:
                self._download_from(url, model_file, part, pause_event)
            except DownloadPaused:
                raise
            except Exception as exc:
                last_error = exc
                logger.warning("模型镜像失败：%s（%s）", url, exc)
                continue

            actual = part.stat().st_size if part.is_file() else 0
            if actual != model_file.size:
                last_error = RuntimeError(
                    f"下载不完整：{model_file.name} {actual}/{model_file.size}"
                )
                continue
            if _sha256(part) != model_file.sha256:
                raise IntegrityError(f"文件校验失败：{model_file.name}")
            os.replace(part, target)
            return

        if last_error is not None:
            raise last_error
        raise RuntimeError(f"没有可用的下载源：{model_file.name}")

    def download(self, pause_event: threading.Event) -> Path:
        if pause_event.is_set():
            raise DownloadPaused("下载已暂停")
        self._target_dir.mkdir(parents=True, exist_ok=True)
        for model_file in self._manifest.files:
            self._download_file(model_file, pause_event)
        return self._target_dir