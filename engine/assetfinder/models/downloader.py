import hashlib
import logging
import os
from pathlib import Path
from typing import Callable

import httpx

from ..core.tasks import TaskCanceled, TaskContext, TaskPaused
from .manifest import ModelManifest

logger = logging.getLogger(__name__)

CHUNK_SIZE = 64 * 1024


class IntegrityError(RuntimeError):
    pass


def _sha256(path: Path, task: TaskContext | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            if task is not None:
                task.checkpoint()
            digest.update(chunk)
    return digest.hexdigest()


def _part_path(target: Path) -> Path:
    return target.with_name(target.name + ".part")


class ModelDownloader:
    """按清单下载模型文件，支持镜像回退、断点续传、暂停与校验。"""

    def __init__(self, models_dir: Path, manifest: ModelManifest) -> None:
        self._models_dir = Path(models_dir)
        self._manifest = manifest

    @property
    def _target_dir(self) -> Path:
        return self._models_dir / self._manifest.id

    def download(
        self,
        task: TaskContext,
        on_progress: Callable[[int, int], None],
    ) -> Path:
        self._target_dir.mkdir(parents=True, exist_ok=True)
        for index, model_file in enumerate(self._manifest.files):
            self._download_file(task, index, model_file, on_progress)
        return self._target_dir

    def _download_file(
        self,
        task: TaskContext,
        index: int,
        model_file,
        on_progress: Callable[[int, int], None],
    ) -> None:
        target = self._target_dir / model_file.name
        part = _part_path(target)
        task.set_item(model_file.name)

        if target.is_file() and target.stat().st_size == model_file.size:
            task.set_step("verify")
            if _sha256(target, task) == model_file.sha256:
                on_progress(index, model_file.size)
                return
            target.unlink()

        target.parent.mkdir(parents=True, exist_ok=True)
        last_error: Exception | None = None

        for url in model_file.urls:
            task.checkpoint()
            while True:
                task.set_step("download")
                try:
                    self._download_from(url, index, model_file, part, task, on_progress)
                    break
                except TaskPaused:
                    task.wait_until_resumed()
                except TaskCanceled:
                    raise
                except Exception as exc:
                    last_error = exc
                    logger.warning("模型镜像失败：%s（%s）", url, exc)
                    break

            actual = part.stat().st_size if part.is_file() else 0
            if actual != model_file.size:
                last_error = RuntimeError(
                    f"下载不完整：{model_file.name} {actual}/{model_file.size}"
                )
                continue
            task.set_step("verify")
            if _sha256(part, task) != model_file.sha256:
                raise IntegrityError(f"文件校验失败：{model_file.name}")
            os.replace(part, target)
            return

        if last_error is not None:
            raise last_error
        raise RuntimeError(f"没有可用的下载源：{model_file.name}")

    def _download_from(
        self,
        url: str,
        index: int,
        model_file,
        part: Path,
        task: TaskContext,
        on_progress: Callable[[int, int], None],
    ) -> None:
        start = part.stat().st_size if part.is_file() else 0
        headers = {"Range": f"bytes={start}-"} if start else {}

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
                    task.poll()
                    handle.write(chunk)
                    downloaded += len(chunk)
                    on_progress(index, downloaded)